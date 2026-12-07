"""Candidate-finding for the rules that fold one existing main record into another
(rules R5-R8). This module only PROPOSES pairs; the folding itself is done once, by
MainOrgList.absorb_main_record() in build_public_spine.py.

    R5  Co-operatives UK name rule        match type 'name - coop'
    R6  trustee company (rule 1b)         match type 'name - trustee company'
    R7  CQC-corroborated pair (rule 1c)   match type 'charity and company numbers - cqc'
    R8  CIC converted to CIO (rule 2)     match type 'cic converted to cio'
    R9  company number in the accounts    match type 'companyid - accounts regex'

All four are read off one snapshot of the main records taken after every register
has been linked and before anything is written. R6-R8 reproduce the definitions of
the analysis that the owner approved (rules 1b, 1c and 2 tiers T1, T2 and T3); the
same-name-twin rule (1a) and tiers T3b, T5 and N are deliberately NOT applied.

Nothing here imports the build module: main records are read through their plain
attributes, so the rules can be tested on small hand-made records.
"""
import csv
import glob
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

COOP_MATCH_TYPE = 'name - coop'
TRUSTEE_COMPANY_MATCH_TYPE = 'name - trustee company'
CQC_CORROBORATED_MATCH_TYPE = 'charity and company numbers - cqc'
CIC_TO_CIO_MATCH_TYPE = 'cic converted to cio'
ACCOUNTS_COMPANY_NUMBER_MATCH_TYPE = 'companyid - accounts regex'

# rule code -> match type written to the matches file, in the order the rules are applied
PAIR_RULE_MATCH_TYPES = {
    'R5': COOP_MATCH_TYPE,
    'R6': TRUSTEE_COMPANY_MATCH_TYPE,
    'R7': CQC_CORROBORATED_MATCH_TYPE,
    'R8': CIC_TO_CIO_MATCH_TYPE,
    'R9': ACCOUNTS_COMPANY_NUMBER_MATCH_TYPE,
}

# Rule R9: which charity-uid prefix each register's rows carry in the accounts files
ACCOUNTS_FILE_CHARITY_PREFIX = {'ccew': 'GB-CHC-', 'oscr': 'GB-SC-', 'ccni': 'GB-NIC-'}

ASSOCIATION_ONLY_MATCH_TYPE = 'companyid - companyid'
CARE_SOURCES = ('careinspectoratescot', 'carequalitycommission')
CHARITY_UID_PREFIXES = ('GB-CHC-', 'GB-SC-', 'GB-NIC-')
SOCIETY_CH_PREFIXES = ('IP', 'RS', 'SP', 'SR', 'NP', 'NR', 'NO')


# ---------------------------------------------------------------------------
# small text helpers (the analysis's own definitions)
# ---------------------------------------------------------------------------

def core_name(name):
    """Upper case, punctuation to spaces, and the words THE / LTD / LIMITED dropped."""
    cleaned = re.sub(r'[^A-Z0-9 ]+', ' ', (name or '').upper())
    return ' '.join(w for w in cleaned.split() if w not in {'THE', 'LTD', 'LIMITED'})


def postcode_key(postcode):
    """A postcode for comparison: upper case, no spaces."""
    return (postcode or '').upper().replace(' ', '')


def normalise_company_number(value):
    """Digits-only numbers padded to eight; anything else upper-cased, spaces removed."""
    x = (value or '').strip().upper().replace(' ', '')
    return x.zfill(8) if x.isdigit() and 0 < len(x) <= 8 else x


def parse_date(text):
    """dd/mm/yyyy -> datetime, or None."""
    try:
        return datetime.strptime(text, '%d/%m/%Y')
    except (TypeError, ValueError):
        return None


def coop_clean_name(name):
    """Rule R5's cleaned name: upper case, '&' -> 'AND', punctuation removed, a leading
    THE and any trailing LIMITED / LTD / CIC / CIO dropped."""
    text = (name or '').upper().replace('&', ' AND ')
    text = re.sub(r'[^A-Z0-9 ]+', '', text)
    words = text.split()
    if words and words[0] == 'THE':
        words = words[1:]
    while words and words[-1] in {'LIMITED', 'LTD', 'CIC', 'CIO'}:
        words = words[:-1]
    return ' '.join(words)


CIC_CIO_PHRASES = ('COMMUNITY INTEREST COMPANY', 'CHARITABLE INCORPORATED ORGANISATION',
                   'C I C', 'C I O')


def cic_cio_name_key(name):
    """Rule R8's name key: core_name() with the CIC / CIO wording taken out."""
    c = core_name(name)
    for phrase in CIC_CIO_PHRASES:
        c = c.replace(phrase, ' ')
    return ' '.join(w for w in c.split() if w not in {'CIC', 'CIO'})


TRUSTEE_WORD = re.compile(r'\bTRUSTEES?\b')
TRUSTEE_DROP_WORDS = {'TRUSTEE', 'TRUSTEES', 'CORPORATE', 'COMPANY', 'CO', 'INCORPORATED',
                      'CORPORATION'}
TRUSTEE_NAME_TAILS = (' CHARITABLE TRUST', ' TRUST', ' CHARITY', ' FUND', ' FOUNDATION')
CIC_IN_NAME = re.compile(r'\bCIC\b|COMMUNITY INTEREST COMPANY')


def name_with_and_without_tail(name):
    """A name, plus the name with one closing 'TRUST' / 'CHARITY' / 'FUND' /
    'FOUNDATION' / 'CHARITABLE TRUST' removed (when more than three characters remain)."""
    out = {name}
    for tail in TRUSTEE_NAME_TAILS:
        if name.endswith(tail) and len(name) > len(tail) + 3:
            out.add(name[:-len(tail)])
    return out


# ---------------------------------------------------------------------------
# the snapshot of main records the rules read
# ---------------------------------------------------------------------------

@dataclass
class MainRecord:
    uid: str
    organisationname: str
    normalisedname: str
    postcode: str
    registerdate: str
    removeddate: str
    source: str
    is_cic: bool                 # the record, or any record linked to it, is flagged CIC
    own_postcodes: frozenset     # its main postcode plus its OWN supplementary postcodes
    own_removal_dates: frozenset  # its main removal date plus its OWN supplementary ones
    absorbed_uids: frozenset     # records already folded into it (not association-only)
    has_any_link: bool           # appears in any match row at all, on either side


@dataclass
class Snapshot:
    records: dict                       # uid -> MainRecord (care registers excluded)
    holder_of: dict                     # any uid (main or absorbed) -> main record uid
    cqc_number_pairs: list = field(default_factory=list)
    # (cqc uid, provider name, company number, charity number) for every CQC provider
    # record that gave both numbers


def take_snapshot(main_orgs):
    """Read the main records out of a MainOrgList (anything with the same attributes
    will do). Care-register records never become main records, so they are left out."""
    store = main_orgs._store
    linked_to = set()
    for org in store.values():
        for m, _ in org.matched_orgs:
            linked_to.add(m.uid)
        for row in org.sorted_matches:
            linked_to.add(row.orgB_uid)

    records, holder_of = {}, {}
    for uid, org in store.items():
        if org.source.lower() in CARE_SOURCES:
            continue
        holder_of[uid] = uid
    for uid, org in store.items():
        if uid not in holder_of:
            continue
        absorbed = [m for m, mt in org.matched_orgs if mt != ASSOCIATION_ONLY_MATCH_TYPE]
        for m in absorbed:
            holder_of.setdefault(m.uid, uid)
        own_extras = [x for x in org.extras if x.uid == uid]
        records[uid] = MainRecord(
            uid=uid,
            organisationname=org.organisationname,
            normalisedname=org.normalisedname,
            postcode=org.postcode,
            registerdate=org.registerdate,
            removeddate=org.removeddate,
            source=org.source.lower(),
            is_cic=(str(org.is_cic) == 'True'
                    or any(str(m.is_cic) == 'True' for m, _ in org.matched_orgs)),
            own_postcodes=frozenset(
                postcode_key(p) for p in [org.postcode] + [x.postcode for x in own_extras]
                if p),
            own_removal_dates=frozenset(
                d for d in [org.removeddate] + [
                    x.removeddate for x in own_extras
                    if x.source_register in ('', org.source_register)]
                if d),
            absorbed_uids=frozenset(m.uid for m in absorbed),
            has_any_link=bool(org.matched_orgs or org.sorted_matches or uid in linked_to),
        )
    return Snapshot(records=records, holder_of=holder_of,
                    cqc_number_pairs=list(getattr(main_orgs, 'cqc_number_pairs', [])))


def is_charity_main(record):
    return record.uid.startswith(CHARITY_UID_PREFIXES)


def looks_like_ordinary_company(record):
    """A Companies House main record that is not a society mirror and not a CE-numbered
    CIO. (Whether Companies House types it as a CIO needs the reference data - see
    is_company_main.)"""
    if not record.uid.startswith('GB-COH-'):
        return False
    number = record.uid[7:]
    return not number.startswith(SOCIETY_CH_PREFIXES) and not number.startswith('CE')


def is_company_main(record, reference):
    return looks_like_ordinary_company(record) and record.uid not in reference.cio_company_uids


# ---------------------------------------------------------------------------
# reference files (read only when a rule actually has candidates to check)
# ---------------------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}


def _newest_ccew_extract(folder):
    """The newest ccew-publicextract.<mon><year>.csv in `folder`, or None."""
    dated = []
    for path in glob.glob(os.path.join(folder, 'ccew-publicextract.*.csv')):
        tag = os.path.basename(path)[len('ccew-publicextract.'):-len('.csv')].lower()
        found = re.fullmatch(r'([a-z]{3})(\d{4})', tag)
        if found and found.group(1) in _MONTHS:
            dated.append(((int(found.group(2)), _MONTHS[found.group(1)]), path))
    return max(dated)[1] if dated else None


def _newest_api_refresh(folder):
    paths = sorted(glob.glob(os.path.join(folder, 'ch_adv_scrape_api_refresh_*.csv')))
    return paths[-1] if paths else None


class ReferenceData:
    """Facts the pair rules need that the sub-spine files do not carry:

      - Companies House company type and CIC flag, every snapshot (CH.all.csv);
      - Companies House status and cessation date from the newest API refresh
        (CompaniesHouse/ch_adv_scrape_api_refresh_*.csv);
      - which charities are CIOs and when the Commission registered them
        (the newest ccew/ccew-publicextract.<mon><year>.csv).

    Files are read on first use and only the columns needed. A missing file raises,
    unless `allow_missing` is set, in which case the rules that need it are skipped
    (available() returns False) and a warning is printed.
    """

    def __init__(self, raw_data_dir, allow_missing=False):
        self.raw_data_dir = raw_data_dir
        self.allow_missing = allow_missing
        self._loaded = False
        self._available = False
        self.cio_company_uids = set()
        self.ever_cic_uids = set()
        self.converted_closed_uids = set()
        self.cessation_dates = {}     # company uid -> set of datetimes
        self.cio_registered = {}      # charity uid -> datetime the Commission registered the CIO

    def paths(self):
        root = self.raw_data_dir
        return {
            'Companies House all-snapshots file': os.path.join(root, 'CH.all.csv'),
            'Companies House API refresh': _newest_api_refresh(
                os.path.join(root, 'CompaniesHouse')),
            'Charity Commission register extract': _newest_ccew_extract(
                os.path.join(root, 'ccew')),
        }

    def available(self):
        if not self._loaded:
            self._load()
        return self._available

    def _load(self):
        self._loaded = True
        paths = self.paths()
        missing = [label for label, path in paths.items()
                   if not path or not os.path.exists(path)]
        if missing:
            message = (f'Pair-rule reference file(s) not found under {self.raw_data_dir!r}: '
                       f'{", ".join(missing)}. Rules R6 (trustee company), R7 (CQC-corroborated pair) and R8 (CIC to '
                       f'CIO) cannot be applied without them.')
            if self.allow_missing:
                print(f'WARNING: {message} Skipping those rules.')
                return
            raise RuntimeError(message + ' Switch the rules off with SPINE_DISABLE_RULES='
                               'R6,R7,R8 or pass allow_missing_linkage=True to build without.')

        with open(paths['Companies House all-snapshots file'], newline='',
                  encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                company_type = row.get('companytype', '')
                if ('Charitable Incorporated' in company_type
                        or 'charitable-incorporated' in company_type):
                    self.cio_company_uids.add(row['uid'])
                if row.get('is_cic') == 'True' or 'ommunity' in company_type:
                    self.ever_cic_uids.add(row['uid'])
                if 'converted-or-closed' in company_type:
                    self.converted_closed_uids.add(row['uid'])

        with open(paths['Companies House API refresh'], newline='',
                  encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                uid = 'GB-COH-' + row['company_number']
                if row.get('company_status') == 'converted-closed':
                    self.converted_closed_uids.add(uid)
                if row.get('date_of_cessation'):
                    self.cessation_dates.setdefault(uid, set()).add(
                        datetime.strptime(row['date_of_cessation'], '%Y-%m-%d'))

        with open(paths['Charity Commission register extract'], newline='',
                  encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                if row.get('linked_charity_number') != '0':
                    continue
                if row.get('charity_type') != 'CIO' and row.get('charity_is_cio') != 'True':
                    continue
                if row.get('date_of_registration'):
                    self.cio_registered['GB-CHC-' + row['registered_charity_number']] = \
                        datetime.strptime(row['date_of_registration'][:10], '%Y-%m-%d')
        self._available = True
        print(f'Pair-rule reference data read from {self.raw_data_dir}: '
              f'{len(self.cio_registered)} CIO registrations, '
              f'{len(self.ever_cic_uids)} companies ever flagged CIC, '
              f'{len(self.converted_closed_uids)} converted-closed companies.')


# ---------------------------------------------------------------------------
# the rules
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProposedMerge:
    rule: str            # 'R5' .. 'R8'
    match_type: str
    survivor_uid: str    # the record that stays a main record
    absorbed_uid: str    # the record folded into it
    detail: str = ''
    # set when the rule already knows the pair cannot be merged: the pair is then only
    # logged, with this text as its outcome
    skip_reason: str = ''


def share_a_postcode(a, b):
    return bool(a.own_postcodes & b.own_postcodes)


def find_coop_name_pairs(snapshot):
    """R5. A Co-operatives UK main record with no link to anything, whose cleaned name
    and postcode are those of exactly one main record from another register - and which
    is the only such co-op for that record - is folded into that record."""
    coops, others = defaultdict(list), defaultdict(list)
    for record in snapshot.records.values():
        key = (coop_clean_name(record.organisationname), postcode_key(record.postcode))
        if not key[0] or not key[1]:
            continue
        if record.source == 'coops':
            if record.uid.startswith('GB-COOP-') and not record.has_any_link:
                coops[key].append(record)
        else:
            others[key].append(record)
    return [
        ProposedMerge('R5', COOP_MATCH_TYPE, others[key][0].uid, coops[key][0].uid,
                      f'cleaned name {key[0]!r}, postcode {key[1]}')
        for key in sorted(coops)
        if len(coops[key]) == 1 and len(others.get(key, ())) == 1
    ]


def find_trustee_company_pairs(snapshot, reference):
    """R6 (rule 1b). A company with TRUSTEE(S) in its name whose name, once TRUSTEE /
    CORPORATE / COMPANY / CO / INCORPORATED / CORPORATION are dropped, is a charity's
    name (or that name less a closing TRUST / CHARITY / FUND / FOUNDATION), where the two
    share a postcode (main or own supplementary) and the company pairs with exactly ONE
    charity in this way. The charity stays the main record."""
    charities_by_name = defaultdict(set)
    for record in snapshot.records.values():
        if is_charity_main(record):
            for name in name_with_and_without_tail(core_name(record.normalisedname)):
                if name:
                    charities_by_name[name].add(record.uid)

    pairs = set()
    for company in snapshot.records.values():
        if not looks_like_ordinary_company(company):
            continue
        if not TRUSTEE_WORD.search(company.normalisedname):
            continue
        stem = ' '.join(w for w in core_name(company.normalisedname).split()
                        if w not in TRUSTEE_DROP_WORDS)
        for name in name_with_and_without_tail(stem):
            for charity_uid in charities_by_name.get(name, ()):
                if share_a_postcode(snapshot.records[charity_uid], company):
                    pairs.add((charity_uid, company.uid))
    if not pairs or not reference.available():
        return []

    pairs = {(p, c) for p, c in pairs if is_company_main(snapshot.records[c], reference)}
    charities_per_company = defaultdict(int)
    for _, c in pairs:
        charities_per_company[c] += 1
    return [ProposedMerge('R6', TRUSTEE_COMPANY_MATCH_TYPE, p, c, 'trustee company')
            for p, c in sorted(pairs) if charities_per_company[c] == 1]


def find_cqc_corroborated_pairs(snapshot, reference):
    """R7 (rule 1c). A CQC provider record gives a charity number AND a company number;
    the charity and the company are separate main records; they share a postcode (main
    or own supplementary) or have the same name bar THE / LTD / LIMITED; and the charity
    does not already hold a Companies House company. The charity stays the main record."""
    found = {}
    for cqc_uid, provider_name, company_number, charity_number in snapshot.cqc_number_pairs:
        company_number = normalise_company_number(company_number)
        charity_number = (charity_number or '').strip().upper()
        if not company_number or not charity_number or company_number == '00000000':
            continue
        if charity_number.startswith('SC'):
            charity_uid = 'GB-SC-' + charity_number
        elif charity_number.isdigit():
            charity_uid = 'GB-CHC-' + charity_number
        else:
            continue
        p = snapshot.holder_of.get(charity_uid)
        c = snapshot.holder_of.get('GB-COH-' + company_number)
        if p is None or c is None or p == c:
            continue
        charity, company = snapshot.records[p], snapshot.records[c]
        if not is_charity_main(charity) or not looks_like_ordinary_company(company):
            continue
        same_name = core_name(charity.normalisedname) == core_name(company.normalisedname)
        if not (share_a_postcode(charity, company) or same_name):
            continue
        holds_a_company = any(u.startswith('GB-COH-') and not u[7:].startswith('CE')
                              for u in charity.absorbed_uids)
        if holds_a_company:
            continue
        found.setdefault((p, c), []).append(cqc_uid)
    if not found or not reference.available():
        return []
    return [ProposedMerge('R7', CQC_CORROBORATED_MATCH_TYPE, p, c,
                          'CQC provider(s) ' + '; '.join(sorted(set(ids))))
            for (p, c), ids in sorted(found.items())
            if is_company_main(snapshot.records[c], reference)]


def classify_cic_to_cio(same_name, days, same_postcode, converted_closed):
    """The analysis's tier for one CIO / company pair. `days` is the CIO's registration
    date minus the company's removal date (None when the company has no removal date)."""
    if days is None:
        return 'N' if same_name else None
    if same_name and days == 0:
        return 'T1'
    if same_name and abs(days) <= 31:
        return 'T2'
    if not same_name and days == 0 and same_postcode and converted_closed:
        return 'T3'
    if not same_name and days == 0 and same_postcode:
        return 'T3b'
    if same_name:
        return 'T5'
    return None


def find_cic_to_cio_pairs(snapshot, reference):
    """R8 (rule 2). A CIO (per the Commission's register) and a company that was ever a
    CIC or that Companies House marks 'converted-closed':

      T1  same name key, CIO registered the day the company was removed;
      T2  same name key, within 31 days;
      T3  names differ, company marked converted-closed, same day, shared postcode.

    T1 and T2 apply only when the CIO has exactly one candidate company and the company
    exactly one candidate CIO (counting every tier, including the ones not applied);
    T3 applies as it stands. The CIO stays the main record.
    """
    charities = [r for r in snapshot.records.values() if r.uid.startswith('GB-CHC-')]
    companies = [r for r in snapshot.records.values() if looks_like_ordinary_company(r)]
    if not charities or not companies:
        return []

    # cheap first look, before any reference file is read: is there any charity /
    # company pair with the same name key or the same main postcode at all?
    by_key, by_postcode = defaultdict(list), defaultdict(list)
    for company in companies:
        key = cic_cio_name_key(company.normalisedname)
        if key:
            by_key[key].append(company)
        if company.postcode:
            by_postcode[postcode_key(company.postcode)].append(company)

    def candidates_for(charity):
        key = cic_cio_name_key(charity.normalisedname)
        seen = {}
        for company in by_key.get(key, ()) if key else ():
            seen[company.uid] = company
        if charity.postcode:
            for company in by_postcode.get(postcode_key(charity.postcode), ()):
                seen[company.uid] = company
        return key, seen

    if not any(candidates_for(charity)[1] for charity in charities):
        return []
    if not reference.available():
        return []

    def relevant(company):
        return (is_company_main(company, reference)
                and (company.uid in reference.ever_cic_uids or company.is_cic
                     or bool(CIC_IN_NAME.search(company.normalisedname))
                     or company.uid in reference.converted_closed_uids))

    tiers = {}
    for charity in charities:
        registered = reference.cio_registered.get(charity.uid)
        if registered is None:
            continue
        key, found = candidates_for(charity)
        for company in found.values():
            if not relevant(company):
                continue
            removal_dates = {parse_date(d) for d in company.own_removal_dates}
            removal_dates |= reference.cessation_dates.get(company.uid, set())
            removal_dates.discard(None)
            days = (min(((registered - d).days for d in removal_dates), key=abs)
                    if removal_dates else None)
            tier = classify_cic_to_cio(
                same_name=(key == cic_cio_name_key(company.normalisedname)),
                days=days,
                same_postcode=share_a_postcode(charity, company),
                converted_closed=company.uid in reference.converted_closed_uids)
            if tier:
                tiers[(charity.uid, company.uid)] = (tier, days)

    cios_per_company, companies_per_cio = defaultdict(int), defaultdict(int)
    for p, c in tiers:
        cios_per_company[c] += 1
        companies_per_cio[p] += 1

    proposals = []
    for (p, c), (tier, days) in sorted(tiers.items()):
        one_to_one = cios_per_company[c] == 1 and companies_per_cio[p] == 1
        if (tier in ('T1', 'T2') and one_to_one) or tier == 'T3':
            proposals.append(ProposedMerge(
                'R8', CIC_TO_CIO_MATCH_TYPE, p, c,
                f'tier {tier}, CIO registered {days:+d} days from company removal'))
    return proposals


def read_accounts_company_numbers(files):
    """Rule R9 input: the high-confidence (charity, company number) pairs read from
    charity accounts, as (charity uid, company uid) in file order, without repeats.
    The pair is keyed on the charity's own number and the company number - never on
    the uid columns, which name main records of an earlier release."""
    pairs, seen = [], set()
    for path in files:
        with open(path, newline='', encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                prefix = ACCOUNTS_FILE_CHARITY_PREFIX.get(row['orgA_source'].strip().lower())
                charity_number = row['charity_number'].strip()
                company_number = row['company_number'].strip().upper()
                if prefix is None:
                    raise ValueError(f"{path}: unknown charity register "
                                     f"{row['orgA_source']!r}")
                if not charity_number or not company_number:
                    continue
                pair = (prefix + charity_number, 'GB-COH-' + company_number)
                if pair not in seen:
                    seen.add(pair)
                    pairs.append(pair)
    return pairs


def find_accounts_company_number_pairs(snapshot, accounts_pairs):
    """R9. The charity's accounts state a company number: the Companies House record
    with that number is folded into the main record that holds the charity (a
    charity/company link just like 'companyid - id_in_source').

    Nothing is merged, and the pair is only logged, when the company has no
    Companies House record in the build (the pair only tells us a number), when the
    two are already one record, or when the company is already absorbed into a
    DIFFERENT main record. Pairs whose charity is not in the build are counted in
    the build log only."""
    proposals, charity_missing = [], 0
    for charity_uid, company_uid in accounts_pairs:
        holder = snapshot.holder_of.get(charity_uid)
        if holder is None:
            charity_missing += 1
            continue
        company_holder = snapshot.holder_of.get(company_uid)
        if company_holder is None:
            reason = 'not merged: no Companies House record for this number in the build'
        elif company_holder == holder:
            reason = 'not merged: the two are already one record'
        elif company_holder != company_uid:
            reason = ('skipped: company already absorbed into a different main record '
                      f'({company_holder})')
        else:
            reason = ''
        proposals.append(ProposedMerge(
            'R9', ACCOUNTS_COMPANY_NUMBER_MATCH_TYPE, holder, company_uid,
            f'accounts of {charity_uid}', skip_reason=reason))
    if charity_missing:
        print(f'PAIR RULE R9: {charity_missing} accounts pair(s) name a charity that is '
              f'not in this build')
    return proposals


def propose_merges(main_orgs, reference, enabled, accounts_pairs=()):
    """Every pair the enabled rules propose, read off ONE snapshot of the main records,
    in the order they are to be applied (R5, R6, R7, R8, R9). `enabled` is a function
    taking a rule code."""
    snapshot = take_snapshot(main_orgs)
    proposals = []
    if enabled('R5'):
        proposals += find_coop_name_pairs(snapshot)
    if enabled('R6'):
        proposals += find_trustee_company_pairs(snapshot, reference)
    if enabled('R7'):
        proposals += find_cqc_corroborated_pairs(snapshot, reference)
    if enabled('R8'):
        proposals += find_cic_to_cio_pairs(snapshot, reference)
    if enabled('R9'):
        proposals += find_accounts_company_number_pairs(snapshot, accounts_pairs)
    return proposals
