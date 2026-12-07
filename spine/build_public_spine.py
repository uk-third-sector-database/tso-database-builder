import csv
import functools
import io
import operator
import pandas as pd
import os
import re
from  pydantic import BaseModel, Field, field_validator, ValidationError
from datetime import datetime
from tqdm import tqdm  

from handler.base_definitions import EXTRA_DETAILS_CSV_FIELDS, SPINE_CSV_FIELDS, MATCHES_CSV_FIELDS, ORG_ID_MAPPING, SAMEAS_FILE, OSCR_LINKS_FILE
from spine import pair_rules
# The on/off switches for rules R1-R8 live in ONE place, spine/rule_switches.py
# (override for a single run with the environment variable SPINE_DISABLE_RULES).
from spine.rule_switches import RULES, rule_enabled, describe_switches

# Rule R3: corrections to the Find that Charity same-as file, applied as it is read.
FTC_CORRECTIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    'corrections', 'ftc_link_corrections.csv')
# Rule R9: company numbers read from charity accounts (high-confidence rows only),
# copied here so the build does not depend on the enhancements folder.
ACCOUNTS_COMPANY_NUMBER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                           'corrections', 'accounts_company_numbers')
ACCOUNTS_COMPANY_NUMBER_FILES = tuple(
    os.path.join(ACCOUNTS_COMPANY_NUMBER_DIR, name) for name in (
        'chc_company_number_matches.csv',
        'ni_company_number_matches_v132.csv',
        'sc_company_number_matches_v132.csv'))
LINK_CORRECTION_FIELDS = ['org_id_a', 'org_id_b', 'action', 'replacement_id', 'reason',
                          'source_doc']


def read_link_corrections(file):
    """Read a link-correction list (rule R3). One row per same-as link to correct:

        org_id_a, org_id_b   the link exactly as the same-as file writes it
        action               'drop'    - remove the link
                             'replace' - keep org_id_a and point the link at
                                         replacement_id instead of org_id_b
        replacement_id       the right identifier (replace only)
        reason, source_doc   why, and where the evidence is written up
    """
    with open(file, newline='', encoding='utf-8-sig') as f:
        rows = [{k: (v or '').strip() for k, v in row.items()} for row in csv.DictReader(f)]
    for n, row in enumerate(rows, start=2):
        missing = [c for c in LINK_CORRECTION_FIELDS if c not in row]
        if missing:
            raise ValueError(f'{file}: missing column(s) {missing}')
        if row['action'] not in ('drop', 'replace'):
            raise ValueError(f"{file} line {n}: action must be 'drop' or 'replace', "
                             f"not {row['action']!r}")
        if row['action'] == 'replace' and not row['replacement_id']:
            raise ValueError(f'{file} line {n}: a replace needs a replacement_id')
        if not row['org_id_a'] or not row['org_id_b']:
            raise ValueError(f'{file} line {n}: org_id_a and org_id_b are both required')
    return rows


def apply_link_corrections(df, corrections, label=''):
    """Apply a correction list to the same-as table `df` (columns org_id_a, org_id_b).
    A correction that matches no row is reported, never silently ignored."""
    for row in corrections:
        hit = (df['org_id_a'] == row['org_id_a']) & (df['org_id_b'] == row['org_id_b'])
        if not hit.any():
            print(f"WARNING: link correction {row['org_id_a']} / {row['org_id_b']} "
                  f"({row['action']}) matched no row of {label}")
            continue
        if row['action'] == 'drop':
            df = df[~hit]
        else:
            df = df.copy()
            df.loc[hit, 'org_id_b'] = row['replacement_id']
        print(f"Link correction applied to {int(hit.sum())} row(s): {row['org_id_a']} / "
              f"{row['org_id_b']} -> {row['action']} {row['replacement_id']}".rstrip())
    return df


def merger_chain_final_recipients(merger_pairs):
    """Rule R1. `merger_pairs` is the (transferring charity, receiving charity) rows of
    the Register of Mergers. Returns {charity: set of FINAL recipients its transfers
    lead to}, following chains to the end: with A -> B and B -> C, both A and B lead
    to C. A charity that transferred to two bodies leads to both. A final recipient is
    a charity that received a transfer and made none itself."""
    transfers_to = {}
    for giver, receiver in merger_pairs:
        if giver != receiver:
            transfers_to.setdefault(giver, set()).add(receiver)

    finals = {}
    for start in transfers_to:
        reached, seen, queue = set(), {start}, [start]
        while queue:
            node = queue.pop()
            onward = transfers_to.get(node)
            if not onward:
                reached.add(node)
                continue
            for nxt in sorted(onward):
                if nxt not in seen:      # a loop in the register is not followed twice
                    seen.add(nxt)
                    queue.append(nxt)
        finals[start] = reached
    return finals


def read_dkane_sameas(file, role='linkage', allow_missing=False, corrections_file=None,
                      with_merger_chains=False):
    """Read a same-as linkage file. Returns (links, primary charities), plus - when
    `with_merger_chains` is set - {transferring charity: set of final recipients} as
    used by rule R1 (empty when R1 is switched off)."""

    def get_org_code(org_id):
        parts = str(org_id).split('-')
        return parts[1] if len(parts) > 1 else None

    wanted_cols = ['org_id_a', 'org_id_b', 'source']

    try:
        # dtype=str + fillna('') so a blank source cell cannot crash the .lower() call below
        df = pd.read_csv(file, usecols=lambda c: c in wanted_cols, dtype=str)
    except OSError as e:
        if allow_missing:
            print(f'WARNING: linkage file {file} ({role}) could not be read - building with no {role} links: {e}')
            return ({}, [], {}) if with_merger_chains else ({}, [])
        raise RuntimeError(
            f'Required linkage file {file} ({role}) could not be read: {e}. '
            f'Building without it would silently drop these links from the spine. '
            f'Pass allow_missing_linkage=True to build anyway with an empty linkage table.'
        ) from e

    # Ensure required columns exist
    for col in wanted_cols:
        if col not in df.columns:
            df[col] = ''

    df = df[wanted_cols].fillna('')

    # Rule R3: correct known-wrong links before anything is read off the table
    if corrections_file:
        df = apply_link_corrections(df, read_link_corrections(corrections_file),
                                    label=str(file))

    df['org_a_code'] = df['org_id_a'].apply(get_org_code)
    df['org_b_code'] = df['org_id_b'].apply(get_org_code)

    codes = set(ORG_ID_MAPPING.values())

    trimmed_df = df[
        df['org_a_code'].isin(codes) &
        df['org_b_code'].isin(codes)
    ]

    ftc_dict = {}

    tuples = list(zip(
        trimmed_df['org_id_a'],
        trimmed_df['org_id_b'],
        trimmed_df['source'],
    ))

    primary_orgs = []
    merger_pairs = []
    # how many times each uid currently sits on primary_orgs: used only to answer
    # "is x on the list?" without scanning it. The list itself (contents, repeats and
    # order) is built exactly as before.
    primary_org_counts = {}

    for x, y, source in tuples:

        x_source = x.split('-')[1]
        y_source = y.split('-')[1]
        if (
            x_source == 'CHC'
            and y_source == 'CHC'
            and source
            and 'merger' in source.lower()
        ):
            if primary_org_counts.get(x):
                primary_orgs.remove(x)
                primary_org_counts[x] -= 1

            primary_orgs.append(y)
            primary_org_counts[y] = primary_org_counts.get(y, 0) + 1
            merger_pairs.append((x, y))

        ftc_dict.setdefault(x, set()).add(y)
        ftc_dict.setdefault(y, set()).add(x)

    finals = {}
    if rule_enabled('R1'):
        # Rule R1 (merger chains). The list above keeps a charity that received a
        # transfer and LATER (in file order) passed everything on only by accident of
        # row order, so some chains ended up under a middle charity. Instead the
        # primary charities are exactly the FINAL recipients of each chain; a charity
        # whose transfers lead to two final recipients leaves both primary.
        # Every charity in a chain is also linked straight to its final recipient(s):
        # the links name organisations by uid, and a middle charity that has been
        # folded into the final recipient is no longer a main record, so a link that
        # stopped at the middle charity would otherwise find nothing.
        finals = merger_chain_final_recipients(merger_pairs)
        primary_orgs = sorted({f for reached in finals.values() for f in reached})
        for giver in sorted(finals):
            for final in sorted(finals[giver]):
                ftc_dict.setdefault(giver, set()).add(final)
                ftc_dict.setdefault(final, set()).add(giver)

    if with_merger_chains:
        return ftc_dict, primary_orgs, finals
    return ftc_dict, primary_orgs


# linkage lookup tables used by SubSpineOrg.matches() and MainOrgList.merge().
# These are populated by load_linkage_tables(), called from process_csvs_to_build_spine(),
# so that importing this module performs no file I/O.
ftc_dict = {}
primary_ccew_orgs_ftc = []
oscr_linkage_lookup = {}
# Rule R1: {transferring charity uid: set of final recipient uids}; empty when R1 is off.
# Used to recognise a charity that sits inside its final recipient because of R1.
merger_final_recipients_ftc = {}


def load_linkage_tables(sameas_file=SAMEAS_FILE, oscr_links_file=OSCR_LINKS_FILE, allow_missing_linkage=False):
    global ftc_dict, primary_ccew_orgs_ftc, oscr_linkage_lookup, merger_final_recipients_ftc
    ftc_dict, primary_ccew_orgs_ftc, merger_final_recipients_ftc = read_dkane_sameas(
        sameas_file, role="Find that Charity same-as links (the 'ftc' match rule)",
        allow_missing=allow_missing_linkage,
        corrections_file=FTC_CORRECTIONS_FILE if rule_enabled('R3') else None,
        with_merger_chains=True)
    oscr_linkage_lookup, _ = read_dkane_sameas(
        oscr_links_file, role="historic OSCR links (the 'oscr' match rule)",
        allow_missing=allow_missing_linkage)



class ExtraInfo(BaseModel):
    uid: str
    organisationname: str = ''
    normalisedname: str = ''
    fulladdress: str = ''
    city: str = ''
    postcode: str = ''
    registerdate: str = ''
    removeddate: str = ''
    source: str = ''
    source_register: str = ''

    def eq_key(self) -> tuple:
        """The values __eq__ compares - every field except `source` - as a tuple, so
        that two rows are equal exactly when their keys are equal and the key can be
        kept in a set for fast "is this row already here?" tests."""
        d = self.__dict__
        return (d['uid'], d['organisationname'], d['normalisedname'], d['fulladdress'],
                d['city'], d['postcode'], d['registerdate'], d['removeddate'],
                d['source_register'])

    def __eq__(self, value: "ExtraInfo") -> bool:
        if type(value) is ExtraInfo and type(self) is ExtraInfo:
            return self.eq_key() == value.eq_key()
        # anything else (never produced by the build): the original comparison
        return self.model_dump(exclude="source") == value.model_dump(exclude="source")

    def isempty(self):
        # every field other than uid / source / source_register is blank
        if type(self) is ExtraInfo:
            d = self.__dict__
            for field in EXTRA_INFO_CONTENT_FIELDS:
                if d[field] != '':
                    return False
            return True
        fields = list(type(self).model_fields.keys())
        fields.remove('uid')
        fields.remove('source')
        fields.remove('source_register')
        return all(getattr(self, field) == '' for field in fields)
    
    def __hash__(self):
        # consistent with __eq__: equal rows hash alike. (Rows are mutable, so a row
        # must not be edited while it sits in a set or is a dict key.)
        return hash(self.eq_key())
    


# the fields ExtraInfo.isempty() inspects, in field order (read off the class, so a new
# field is picked up automatically)
EXTRA_INFO_CONTENT_FIELDS = tuple(
    field for field in ExtraInfo.model_fields
    if field not in ('uid', 'source', 'source_register')
)


EXTRA_INFO_SORT_FIELDS = (
    'uid',
    'source_register',
    'source',
    'organisationname',
    'normalisedname',
    'fulladdress',
    'city',
    'postcode',
    'registerdate',
    'removeddate',
)


_extra_info_sort_values = operator.attrgetter(*EXTRA_INFO_SORT_FIELDS)


def extra_info_sort_key(value):
    """Stable ordering for supplementary rows from sets and merged sources."""
    if isinstance(value, dict):
        get_value = value.get
    else:
        try:
            # the usual case - a row object holding every sort field: read them all
            # in one step. Same key as the general route below.
            values = _extra_info_sort_values(value)
        except AttributeError:
            get_value = lambda field, default='': getattr(value, field, default)
        else:
            return tuple(['' if v is None else str(v) for v in values])
    return tuple(
        '' if get_value(field, '') is None else str(get_value(field, ''))
        for field in EXTRA_INFO_SORT_FIELDS
    )


def consolidate_extras(values):
    # before adding anything to extras, check extras lists for duplicates
    seen_names = set()
    seen_adresses = set()
    seen_reg_dates = set()
    seen_rem_dates = set()
    processed_extras = []
    items = []
    for item in values:
        if isinstance(item, dict):
            item_obj = ExtraInfo(**item)
        else:
            item_obj = item
        items.append(item_obj)

    for item_obj in sorted(items, key=extra_info_sort_key):
        # Store the values themselves, rather than their process-randomised
        # hashes. This also avoids treating a theoretical hash collision as a
        # duplicate.
        address = (item_obj.fulladdress, item_obj.city, item_obj.postcode)
        name = (item_obj.organisationname, item_obj.normalisedname)
        registerdate = item_obj.registerdate
        removeddate = item_obj.removeddate
        
        updates={}
        if address in seen_adresses:
            updates.update({'fulladdress':'' , 'city':'', 'postcode':''})
        else:
            seen_adresses.add(address)
        if name in seen_names:
            updates.update({'organisationname':'', 'normalisedname':''})
        else:   
            seen_names.add(name)
        if registerdate in seen_reg_dates:
            updates.update({'registerdate':''})
        else:
            seen_reg_dates.add(registerdate)
        if removeddate in seen_rem_dates:
            updates.update({'removeddate':''})
        else:
            seen_rem_dates.add(removeddate)

        new_item = item_obj.model_copy(update=updates)
        if not new_item.isempty():
            processed_extras.append(new_item)

    return processed_extras


def compress_extras_per_uid(values):
    '''
    Merge complementary rows for the same uid so that supplementary.csv has as few rows as
    possible: all data for a given uid goes on one line, unless the source provided more than
    one entry for a given field (conflicting values stay on separate rows).
    Only called at the final sort_extras stage (write-out), not at ingest, so intermediate
    processing still sees one row per source entry.
    Fields are merged as groups so that e.g. an address stays together. source_register is
    treated as a group too, so rows from different registers are never merged (provenance).
    '''
    field_groups = [('organisationname', 'normalisedname'),
                    ('fulladdress', 'city', 'postcode'),
                    ('registerdate',),
                    ('removeddate',),
                    ('source_register',)]

    merged = []
    by_uid = {}
    for item in sorted(values, key=extra_info_sort_key):
        placed = False
        for target in by_uid.get(item.uid, []):
            conflict = False
            for group in field_groups:
                item_has = any(getattr(item, f) for f in group)
                target_has = any(getattr(target, f) for f in group)
                if item_has and target_has and any(getattr(item, f) != getattr(target, f) for f in group):
                    conflict = True
                    break
            if not conflict:
                for group in field_groups:
                    if any(getattr(item, f) for f in group) and not any(getattr(target, f) for f in group):
                        for f in group:
                            setattr(target, f, getattr(item, f))
                if item.source and not target.source:
                    target.source = item.source
                placed = True
                break
        if not placed:
            by_uid.setdefault(item.uid, []).append(item)
            merged.append(item)

    return sorted(merged, key=extra_info_sort_key)


    
# precedence of match rules, strongest first: used by sort_matches() and by merge() when an
# incoming record matches more than one organisation and only the best match may absorb it.
# 'companyid - cqc' / 'charityno - cqc' are the identifier-based rules for CQC providers
# fetched from the CQC API (acquire/cqc_api.py), which supply Companies House and charity
# numbers: identifiers are stronger evidence than any name rule.
# 'merge via bridge' is NOT a match rule: no call of SubSpineOrg.matches() can ever
# produce it. It records that two spine organisations were folded into one because an
# incoming record matched both of them (see MainOrgList.bridge_merge_parties). It is
# listed last only so that every match type has a rank and match_info_sort_key stays a
# total order; because it is not a candidate rule, its rank never competes with one.
# 'society number - companies house' joins a Companies House society record to its
# Mutuals Public Register society by number (see fca_number_from_ch_number); it sits with
# the co-op number rule, the other register-declared society-number link.
BRIDGE_MERGE_MATCH_TYPE = 'merge via bridge'
SOCIETY_NUMBER_MATCH_TYPE = 'society number - companies house'

# The four pair-rule types (rules R5-R8, spine/pair_rules.py) are like 'merge via bridge':
# no call of SubSpineOrg.matches() produces them. They record that one main record was
# folded into another after every register had been linked, and under which rule.
MATCHTYPE_ORDER = ['ftc', 'oscr', 'companyid - cqc', 'charityno - cqc', 'name - cqc', 'name - crossborder', 'companyid - coop mutual', SOCIETY_NUMBER_MATCH_TYPE, 'companyid - id_in_source' , 'name - housing', 'name - care', 'name - ni charity', 'companyid - companyid',
                   pair_rules.COOP_MATCH_TYPE, pair_rules.TRUSTEE_COMPANY_MATCH_TYPE,
                   pair_rules.CQC_CORROBORATED_MATCH_TYPE, pair_rules.CIC_TO_CIO_MATCH_TYPE,
                   pair_rules.ACCOUNTS_COMPANY_NUMBER_MATCH_TYPE,
                   BRIDGE_MERGE_MATCH_TYPE]
MATCHTYPE_RANK = {
    matchtype: rank for rank, matchtype in enumerate(MATCHTYPE_ORDER)
}

# The order in which the register files are loaded by the build (RUNBOOK section 4,
# step 5). Earlier registers take precedence over later ones, so this single list also
# decides which of two organisations survives a bridge merge. The two care registers
# never become spine rows at all, but are listed so that every source has a rank.
SOURCE_LOAD_ORDER = [
    'ccew',
    'oscr',
    'ccni',
    'mutuals',
    'ch',
    'coops',
    'scottishhousingregulator',
    'socialhousingengland',
    'careinspectoratescot',
    'carequalitycommission',
]
SOURCE_LOAD_RANK = {source: rank for rank, source in enumerate(SOURCE_LOAD_ORDER)}

# Companies House number prefixes for registered societies (industrial and provident
# societies, registered societies, credit unions): England & Wales, Scotland and
# Northern Ireland (NO = Northern Ireland credit unions, typed industrial-and-provident-
# society by the API, checked 23 Sep 2026). Companies House holds these as mirrors of
# the FCA's (or, for NI, the Department for the Economy's) register and never gives
# them a dissolution date.
SOCIETY_CH_PREFIXES = ('IP', 'RS', 'SP', 'SR', 'NP', 'NR', 'NO')


def is_ordinary_ch_company(org):
    """True when `org` is a Companies House record for an ordinary company, i.e.
    not a registered-society mirror record."""
    return (org.source.lower() == 'ch'
            and not org.id_in_source.upper().startswith(SOCIETY_CH_PREFIXES))


# Dummy incorporation dates that Companies House gives its registered-society mirror
# records: 27% of them carry 01/01/1981 (against 1 of 427,625 ordinary companies), and
# their FCA twins are almost all registered earlier. They are not evidence of when the
# society was registered, so they never beat a real date (see has_placeholder_register_date).
CH_SOCIETY_PLACEHOLDER_REGISTER_DATES = frozenset({'01/01/1900', '01/01/1981'})


def has_placeholder_register_date(org):
    """True when `org` is a Companies House society-number record carrying one of the
    dummy register dates. An ordinary company with the same date is left alone."""
    return (org.source.lower() == 'ch'
            and org.id_in_source.upper().startswith(SOCIETY_CH_PREFIXES)
            and org.registerdate in CH_SOCIETY_PLACEHOLDER_REGISTER_DATES)


@functools.cache
def _read_spine_date(date_str):
    # The one place a dd/mm/yyyy date is read. Results are remembered per distinct
    # string (the registers repeat dates heavily); an unreadable date raises exactly
    # as datetime.strptime does, and failures are not remembered.
    return datetime.strptime(date_str, '%d/%m/%Y')


def parse_spine_date(date_str):
    """A dd/mm/yyyy spine date as a datetime, or None when blank or unreadable."""
    try:
        return _read_spine_date(date_str) if date_str else None
    except ValueError:
        return None


def parse_spine_date_strict(date_str):
    """A dd/mm/yyyy spine date as a datetime, or None when blank. Unlike
    parse_spine_date(), an unreadable date raises ValueError (it stops the build)."""
    if date_str:
        return _read_spine_date(date_str)
    return None


# The Companies House number forms from which a Mutuals Public Register (FCA) society
# number can be read directly, for the 'society number - companies house' rule:
#   IPnnnnnR -> nnnnnR   (IP27793R -> 27793R, IP09904R -> 9904R)
#   IPnnnnnn -> nnnnnnR  (IP032442 -> 32442R)
#   RSnnnnnn -> nnnnnn   (RS009808 -> 9808; these societies carry no R on the FCA side)
# Other society prefixes (SP, NP, SR, NR, NO) and other IP/RS shapes are not used: the
# owner decided to link on the number alone, so only forms that map one-to-one qualify.
CH_SOCIETY_NUMBER_PATTERN = re.compile(r'IP(\d+)R|IP(\d{6})|RS(\d+)')


def fca_number_from_ch_number(ch_number):
    """The FCA society number a Companies House society number stands for, or None.

    Number 0 is excluded: IP000000 (-> '0R') is an FCA test society, not a real one.
    """
    found = CH_SOCIETY_NUMBER_PATTERN.fullmatch(ch_number or '')
    if not found:
        return None
    ip_with_r, ip_six_digits, rs = found.groups()
    number = int(ip_with_r or ip_six_digits or rs)
    if number == 0:
        return None
    return str(number) if rs is not None else f'{number}R'


def find_record_from(org, sources, id_in_source=None, companyid=None):
    """The first of `org` itself and the records it has absorbed that comes from one of
    `sources` AND carries the given identifier, or None.

    Identifier formats are not unique across registers: a Scottish charity number and a
    Scottish company number are both SCnnnnnn, so an index keyed on the raw value can
    return an organisation from any register. A rule that means "the Companies House or
    Mutuals record with this number" must therefore say so, rather than trusting the
    index. Absorbed records count, because a company that has been folded into a charity
    is reached through the charity, which keeps its own source.
    """
    sources = tuple(s.lower() for s in sources)

    def qualifies(record):
        if record.source.lower() not in sources:
            return False
        if id_in_source is not None and record.id_in_source != id_in_source:
            return False
        if companyid is not None and record.companyid != companyid:
            return False
        return True

    if qualifies(org):
        return org
    # Association-only 'companyid - companyid' partners keep their own identity and do
    # not identify the organisation that lists them, exactly as in add_to_stores() /
    # remove_from_stores(). This cannot change any output today - a partner of that rule
    # must carry a companyid, and Companies House and Mutuals records leave companyid
    # blank (they hold their number in id_in_source) - but the rule should not depend on
    # that coincidence.
    return next((m for m, matchtype in getattr(org, 'matched_orgs', [])
                 if matchtype != 'companyid - companyid' and qualifies(m)), None)


def holds_record_from(org, sources, id_in_source=None, companyid=None):
    """True when `org` itself - or a record it has absorbed - comes from one of
    `sources` AND carries the given identifier; see find_record_from()."""
    return find_record_from(org, sources, id_in_source=id_in_source,
                            companyid=companyid) is not None


def carries_name_beyond_society_number_links(org, normalisedname):
    """True when `org` holds `normalisedname` on its own record or on a record absorbed by
    any rule other than 'society number - companies house' (association-only partners
    never count, as in add_to_stores())."""
    return (org.normalisedname == normalisedname
            or any(m.normalisedname == normalisedname
                   for m, matchtype in getattr(org, 'matched_orgs', [])
                   if matchtype not in ('companyid - companyid', SOCIETY_NUMBER_MATCH_TYPE)))


def resolve_merged_uid(uid, aliases, holders=None):
    """Follow bridge-merge aliases, and society-number absorptions, to the organisation
    that now holds `uid`.

    A bridge merge removes the losing organisation's uid from the spine, and the
    'society number - companies house' rule absorbs a Companies House society record into
    its FCA society before it can become a spine row, but the two uid-keyed linkage tables
    (Find that Charity same-as and the historic OSCR linkage) still name such uids. This
    maps a uid onto the organisation that holds it: `aliases` is {merged-away uid:
    survivor uid} and `holders` is {absorbed record uid: holding organisation uid}
    (MainOrgList.absorbed_uid_holders, deliberately limited to society-number
    absorptions - see there). A chain is followed if the holder was itself later merged
    away. Unknown uids come back unchanged, and the `seen` guard makes a malformed cycle
    terminate.
    """
    aliases = aliases or {}
    holders = holders or {}
    seen = set()
    while uid not in seen:
        seen.add(uid)
        if uid in aliases:
            uid = aliases[uid]
        elif uid in holders:
            uid = holders[uid]
        else:
            break
    return uid


def source_load_sort_key(org):
    """Order organisations by register load order, ties broken by uid."""
    return (SOURCE_LOAD_RANK.get(org.source.lower(), len(SOURCE_LOAD_ORDER)), org.uid)


# Match rules that rest on a shared identifier (a company number, a charity number, or
# an external linkage table keyed on identifiers) rather than on a shared name.
IDENTIFIER_GRADE_MATCH_TYPES = frozenset({
    'ftc',
    'oscr',
    'companyid - id_in_source',
    'companyid - coop mutual',
    SOCIETY_NUMBER_MATCH_TYPE,
    'companyid - cqc',
    'charityno - cqc',
})

# The subset of those rules where the identifier is declared by a REGISTER about itself:
# a register publishes its own organisation's company number, or the linkage tables
# assert that two register entries are one organisation. The CQC rules are different in
# kind: they rest on a care provider's own return, which describes the provider and may
# cite a trustee company or a trading subsidiary alongside the charity. That is good
# evidence of a relationship but not of identity, so it cannot on its own justify fusing
# two differently named organisations.
REGISTER_DECLARED_IDENTIFIER_MATCH_TYPES = frozenset({
    'ftc',
    'oscr',
    'companyid - id_in_source',
    'companyid - coop mutual',
    # Companies House mirrors the FCA register's own society number
    SOCIETY_NUMBER_MATCH_TYPE,
})

# Words dropped when comparing two organisation names for the bridge-merge policy only.
# This is NOT the pipeline's name normalisation (handler/base_definitions.py): it is a
# deliberately small comparison form that lets "The X Trust" and "X Trust Limited" count
# as the same name while leaving every other word in place.
CORE_NAME_DROP_WORDS = frozenset({'THE', 'LTD', 'LIMITED'})


def core_name(name):
    """Comparison form of a name: upper case, punctuation removed, and the words
    THE / LTD / LIMITED dropped. Used only by bridge_evidence_is_strong_enough()."""
    cleaned = re.sub(r'[^A-Z0-9 ]+', ' ', (name or '').upper())
    return ' '.join(word for word in cleaned.split()
                    if word not in CORE_NAME_DROP_WORDS)


def bridge_evidence_is_strong_enough(org_a, types_a, org_b, types_b):
    """Evidence policy for a bridge merge (condition 5); change the policy here.

    Two organisations on different registers may be folded together by a record that
    matches both when:

      (a) they already carry the same normalised name (a shared name plus a shared
          third-party record is strong evidence); or
      (b) their names agree once THE / LTD / LIMITED and punctuation are set aside
          (see core_name()); or
      (c) each of them is linked to the bridging record by an identifier rule AND at
          least one of those links is a register-declared identifier.

    The extra condition in (c) is what keeps related-but-distinct bodies apart. A single
    CQC provider record often cites both a charity number and the company number of that
    charity's trustee company or trading subsidiary, which used to be enough to fuse,
    for example, AGE CONCERN HAMPSHIRE with AGE CONCERN HAMPSHIRE CORPORATE TRUSTEE
    LIMITED. Where the names differ, at least one side must therefore be identified by
    the registers themselves rather than by a care provider's return.
    """
    name_a = (org_a.normalisedname or '').strip()
    name_b = (org_b.normalisedname or '').strip()
    if name_a and name_a == name_b:
        return True

    core_a, core_b = core_name(name_a), core_name(name_b)
    if core_a and core_a == core_b:
        return True

    both_sides_have_an_identifier = (
        any(mt in IDENTIFIER_GRADE_MATCH_TYPES for mt in types_a)
        and any(mt in IDENTIFIER_GRADE_MATCH_TYPES for mt in types_b))
    a_register_declared_it = (
        any(mt in REGISTER_DECLARED_IDENTIFIER_MATCH_TYPES for mt in types_a)
        or any(mt in REGISTER_DECLARED_IDENTIFIER_MATCH_TYPES for mt in types_b))
    return both_sides_have_an_identifier and a_register_declared_it


def record_points_at(incoming, absorbed):
    """True when the incoming record names the absorbed record `absorbed` itself: by
    charity number (a CQC provider's return), by normalised name, by company number, or
    by a same-as link. Used only to pick out WHICH charity inside a merger-chain main
    record a bridging record is about (see MainOrgList.transferor_named_by)."""
    charitynumber = (getattr(incoming, 'charitynumber', '') or '').strip()
    if charitynumber and absorbed.uid in ('GB-CHC-' + charitynumber,
                                          'GB-SC-' + charitynumber):
        return True
    if incoming.normalisedname and incoming.normalisedname == absorbed.normalisedname:
        return True
    if absorbed.companyid and absorbed.companyid in (incoming.companyid,
                                                     incoming.id_in_source):
        return True
    return absorbed.uid in ftc_dict.get(incoming.uid, ())


def match_candidate_sort_key(candidate):
    """Order (organisation, match type) candidates by rule then stable uid."""
    org, matchtype = candidate
    return (
        MATCHTYPE_RANK.get(matchtype, len(MATCHTYPE_ORDER)),
        org.uid,
        matchtype,
    )


class MatchInfo(BaseModel):
    uid: str
    orgA_id_in_source : str
    orgA_source : str
    orgA_uid : str
    orgB_id_in_source : str
    orgB_source : str
    orgB_uid : str
    match_type : str


def match_info_sort_key(match):
    return (
        MATCHTYPE_RANK.get(match.match_type, len(MATCHTYPE_ORDER)),
        match.orgA_uid,
        match.orgB_uid,
        match.orgA_source,
        match.orgB_source,
        match.orgA_id_in_source,
        match.orgB_id_in_source,
        match.uid,
        match.match_type,
    )



class CoreOrganisation(BaseModel): # orgs for public spine
    uid: str
    organisationname: str
    normalisedname: str
    fulladdress: str
    city: str
    postcode: str
    companyid: str
    registerdate: str
    removeddate: str
    source: str
    source_register: str
    id_in_source: str
    cqc_reg: str = ""
    crossborder: str = ""
    is_cic: str = "False"

    extras: list[ExtraInfo] =  Field(default_factory=list)

    matched_orgs: list =  Field(default_factory=list) # list of (SubSpineOrg,matchtype:str) tuples
    sorted_matches: list[MatchInfo] =  Field(default_factory=list)

    @field_validator('extras', mode='before')
    def validate_extras(cls,values):
        return consolidate_extras(values)


    def to_extra_info(self) -> ExtraInfo:
        return ExtraInfo(**self.model_dump())

    # NOTE: is_cic propagation from matched orgs happens per-instance in sort_matches();
    # a former validator here mutated the *class* attribute (cls.is_cic), which was unsafe
    # and redundant, so it has been removed.


    def to_main_csv(self):
        self.is_cic = self.is_cic if self.is_cic else 'False'
        return self.model_dump(exclude={"extras","matched_orgs","sorted_matches"})
        
    def to_extras_csv(self):
        for x in sorted(self.extras, key=extra_info_sort_key):
            if not x.isempty():
                yield x.model_dump()


    def to_match_csv(self):
        for m in sorted(self.sorted_matches, key=match_info_sort_key):
            yield m.model_dump()


    def sort_matches(self):
        '''
        decide what goes in main spine and what's in extras.
        all matches considered to create single organisation other than matchtype = 'companyid - companyid' which occurs
        when two organisations are mapped to the same companyid, which creates a link in the match table but not an identical
        organisation UNLESS also in the ftc mappings.
        self.matches is a list of (CoreOrganisation,matchtype) tuples
        matchtype is one of MATCHTYPE_ORDER (identifier rules such as 'companyid - cqc' /
        'charityno - cqc' included)
        '''

        matchtype_order = MATCHTYPE_ORDER
#
        if len(self.matched_orgs)==0:
            return

        new_main_rows = []
        assured_matched_orgs = []
        # Fast membership tests. self.extras and assured_matched_orgs stay ordered
        # lists, filled exactly as before; these only answer "already there?".
        # - extras_seen holds the comparison key of every row in self.extras.
        # - assured_by_uid groups assured_matched_orgs by uid: two records can only be
        #   equal if their uids are, so only same-uid records need the full comparison.
        extras_seen = {x.eq_key() for x in self.extras}
        assured_by_uid = {}

        for matchtype in matchtype_order:
            
            matched_orgs = sorted(
                (item[0] for item in self.matched_orgs if item[1] == matchtype),
                key=lambda org: org.uid,
            )
            if not matched_orgs:
                continue


            for matched_org in matched_orgs:
                # if matched_org has is_cic flag set to True, set is_cic flag for this org:
                # (not across a 'cic converted to cio' link, rule R8: that link says the
                # body stopped being a CIC when it became this CIO, and the later
                # classification step types every is_cic record as a CIC)
                if (matched_org.is_cic == 'True'
                        and matchtype != pair_rules.CIC_TO_CIO_MATCH_TYPE):
                    self.is_cic = 'True'

                if not matchtype == 'companyid - companyid':
                    assured_matched_orgs.append(matched_org)
                    assured_by_uid.setdefault(matched_org.uid, []).append(matched_org)
                    e = matched_org.to_extra_info()
                    key = e.eq_key()
                    if key not in extras_seen:
                        extras_seen.add(key)
                        self.extras.append(e)
                    for e in matched_org.extras:
                        key = e.eq_key()
                        if key not in extras_seen:
                            extras_seen.add(key)
                            self.extras.append(e)
                    self.sorted_matches.append(MatchInfo(uid = self.uid, 
                        orgA_id_in_source = self.id_in_source,
                        orgA_source = self.source,
                        orgA_uid = self.uid,
                        orgB_id_in_source = matched_org.id_in_source,
                        orgB_source = matched_org.source,
                        orgB_uid = matched_org.uid,
                        match_type = matchtype))

                else:
                    if not matched_org in assured_by_uid.get(matched_org.uid, ()):
                        if not matched_org.source.lower() in ['careinspectoratescot','carequalitycommission']:
                            new_main_rows.append(matched_org)

                    self.sorted_matches.append(MatchInfo(uid = '', 
                        orgA_id_in_source = self.id_in_source,
                        orgA_source = self.source,
                        orgA_uid = self.uid,
                        orgB_id_in_source = matched_org.id_in_source,
                        orgB_source = matched_org.source,
                        orgB_uid = matched_org.uid,
                        match_type = matchtype))

        return new_main_rows


#
    def fill_blank_postcode(self):
        """Rule R4. If this main record has no postcode, take one from its OWN
        supplementary address rows: rows carrying this record's uid and register,
        never the rows of records it has absorbed. The city is filled from the same
        row if the main city is blank. Returns the row used, or None.

        Supplementary rows carry no date, so "most recent" can only be judged from
        the address: a row that repeats the main record's address (the register
        extract's current address, here with its postcode attached) is the current
        one and is preferred. Addresses are compared on their letters and digits
        only, so stray commas and spaces do not hide a repeat, and the row may carry
        extra closing words (a town or county). Failing that the first own row with
        a postcode is used, in the supplementary file's stable sort order.
        """
        def letters_and_digits(text):
            return re.sub(r'[^A-Z0-9]', '', (text or '').upper())

        if self.postcode:
            return None
        own_rows = sorted(
            (x for x in self.extras
             if x.uid == self.uid and x.postcode
             and x.source_register in ('', self.source_register)),
            key=extra_info_sort_key)
        if not own_rows:
            return None
        address = letters_and_digits(self.fulladdress)
        same_address = [x for x in own_rows
                        if address and letters_and_digits(x.fulladdress).startswith(address)]
        chosen = (same_address or own_rows)[0]
        self.postcode = chosen.postcode
        if not self.city and chosen.city:
            self.city = chosen.city
        return chosen

    def sort_extras(self):
        """ 
        1. Find earliest register date & latest removed date 
        2. Remove duplicates 
        3. Consolidate extras 
        """

        # lenient date reader: blank or unreadable -> None
        parse_date = parse_spine_date

        if rule_enabled('R4'):
            self.fill_blank_postcode()

        def fix_dates_set(dates, order):
            """ Get earliest (order=0) or latest (order=-1) date from a set. """
            valid_dates = sorted(filter(None, dates))
            return valid_dates[order] if valid_dates else None


        def add_or_update_date(extra_info_list, uid, source, datefield, date, source_register):
            """
            Update an existing ExtraInfo with matching uid if possible.
            Otherwise create and append a new ExtraInfo.
            """

            for extra in extra_info_list:
                if extra.uid == uid:
                    # Found matching uid
                    if not getattr(extra, datefield, None):
                        setattr(extra, datefield, date)
                        return extra_info_list
                    else:
                        # Already has a register/removal date → create new object
                        break
                    
            # If no matching uid found OR existing one already had register/removal date
            new_obj = ExtraInfo(
                uid=uid,
                source=source,
                source_register=source_register,
                **{datefield: date}
            )
            extra_info_list.append(new_obj)

            return extra_info_list


        def find_dates(orgs, reg_dates, rem_dates):
            """ Collect all valid register & removal dates. Companies House society
            placeholder register dates go to placeholder_registerdates instead. """
            for o in orgs:
                if type(o) == tuple:
                    o = o[0]
                reg_date = parse_date(o.registerdate)
                rem_date = parse_date(o.removeddate)
                if reg_date:
                    # extras carry no id_in_source, so they are recognised by the uid
                    # of the society record they came from
                    if (o.uid in placeholder_uids
                            and o.registerdate in CH_SOCIETY_PLACEHOLDER_REGISTER_DATES):
                        placeholder_registerdates.add(reg_date)
                    else:
                        reg_dates.add(reg_date)
                if rem_date: rem_dates.add(rem_date)

        # Track dates
        registerdates, removeddates = set(), set()
        placeholder_registerdates = set()
        all_orgs_removed = bool(self.removeddate)

        # Association-only company-number links are not consolidations and
        # must not affect the final organisation's dates or status.
        consolidated_matches = [
            match for match in self.matched_orgs
            if match[1] != 'companyid - companyid'
        ]

        # Check whether every consolidated register record is currently
        # removed. Historical removals in supplementary rows do not determine
        # current status. Two exceptions, both where one register is the
        # authority for the organisation's legal form:
        # - Companies House CE-number records: CCEW is authoritative for CIO
        #   status.
        # - A society the FCA Mutuals Public Register has deregistered (v1.3.1,
        #   owner decision 22-23 Sep 2026): the FCA is authoritative for its
        #   ending, so a live linked record does not keep it open - UNLESS that
        #   record is an ordinary Companies House company (the society most
        #   likely converted into it, a genuine continuation). Companies House
        #   society-number records only mirror the FCA and never carry a
        #   dissolution date; Co-operatives UK and the housing and care
        #   registers rarely or never record an ending.
        fca_society_ended = self.source.lower() == 'mutuals' and bool(self.removeddate)
        for matched_org, _ in consolidated_matches:
            if not matched_org.removed():
                is_cio_shadow = (
                    self.source.lower() == 'ccew'
                    and matched_org.source.lower() == 'ch'
                    and matched_org.id_in_source.upper().startswith('CE')
                )
                if is_cio_shadow:
                    continue
                if fca_society_ended and not is_ordinary_ch_company(matched_org):
                    continue
                all_orgs_removed = False

        # Companies House society records whose register date is a dummy one
        # (CH_SOCIETY_PLACEHOLDER_REGISTER_DATES): it may never beat a real date
        placeholder_uids = {m.uid for m, _ in consolidated_matches
                            if has_placeholder_register_date(m)}
        if has_placeholder_register_date(self):
            placeholder_uids.add(self.uid)

        # Collect dates from matched orgs and extras
        find_dates(consolidated_matches, registerdates, removeddates)
        find_dates(self.extras, registerdates, removeddates)

        # Update register date: the earliest real date across the organisation's records
        # (its own included); only when there is none does the earliest placeholder count,
        # exactly as before
        orgregdate = parse_date(self.registerdate)
        if orgregdate:
            if self.uid in placeholder_uids:
                placeholder_registerdates.add(orgregdate)
            else:
                registerdates.add(orgregdate)
        earliest_register = (fix_dates_set(registerdates, 0)
                             or fix_dates_set(placeholder_registerdates, 0))

        if earliest_register and ((not orgregdate) or (earliest_register != orgregdate)):
            # there's a registration date that's not in the spine org, or is earlier than that of the spine org: replace and store alternative in extras
            if orgregdate:
                self.extras = add_or_update_date(self.extras, self.uid, self.source, 'registerdate', self.registerdate, self.source_register)
                #self.extras.append(ExtraInfo(uid=self.uid, source=self.source, registerdate=self.registerdate, source_register=self.source_register))
            self.registerdate = earliest_register.strftime('%d/%m/%Y')

        # Update removed date
        if all_orgs_removed:
            latest_removed = fix_dates_set(removeddates, -1)
            orgremdate = parse_date(self.removeddate)

            if latest_removed and (not orgremdate or latest_removed > orgremdate):
                if orgremdate:
                    self.extras = add_or_update_date(self.extras, self.uid, self.source, 'removeddate', self.removeddate, self.source_register)
                    #self.extras.append(ExtraInfo(uid=self.uid, source=self.source, removeddate=self.removeddate, source_register=self.source_register))
                self.removeddate = latest_removed.strftime('%d/%m/%Y')
        else:
            if self.removeddate:
                self.extras = add_or_update_date(self.extras, self.uid, self.source, 'removeddate', self.removeddate, self.source_register)
                self.removeddate = ''

        # Remove redundant fields from extras
        for x in self.extras:
            if (self.organisationname, self.normalisedname) == (x.organisationname, x.normalisedname):
                x.organisationname = x.normalisedname = ''
            if (self.fulladdress, self.city, self.postcode) == (x.fulladdress, x.city, x.postcode):
                x.fulladdress = x.city = x.postcode = ''
            if self.postcode == x.postcode:
                x.postcode = ''
            if self.registerdate == x.registerdate:
                x.registerdate = ''
            if self.removeddate == x.removeddate:
                x.removeddate = ''
        
        # consolidate extras per uid so that supplementary.csv has as few rows as possible.
        # consolidate_extras blanks values duplicated across rows (its return value was
        # previously discarded, so it had no effect); compress_extras_per_uid then merges
        # complementary rows for the same uid onto a single line.
        self.extras = sorted(
            compress_extras_per_uid(consolidate_extras(self.extras)),
            key=extra_info_sort_key,
        )



class SubSpineOrg(BaseModel):  # sub spine format (per source)
    uid: str
    organisationname: str
    normalisedname: str
    fulladdress: str
    city: str
    postcode: str
    companyid: str
    registerdate: str
    removeddate: str
    source: str
    source_register: str
    id_in_source: str
    crossborder: str = ""
    cqc_reg: str = ""
    is_cic: str = ""
    # charity number reported by the source itself (currently only populated by the CQC
    # API data, via handler/careQC.py): used by the 'charityno - cqc' match rule
    charitynumber: str = ""

    extras: list[ExtraInfo] = Field(default_factory=list)


    def to_extra_info(self) -> ExtraInfo:
        return ExtraInfo(**self.model_dump())

    @field_validator('extras', mode='before')
    def validate_extras(cls,values):
        return consolidate_extras(values)

    def to_core_org(self) -> CoreOrganisation:
        kwargs = self.model_dump()
        return CoreOrganisation(**kwargs)
    
    def removed(self) -> bool:
        """Return the organisation's current status from its primary row.

        Supplementary removal dates are historical variants. In particular,
        a restored company or re-registered charity can be active now while
        retaining a genuine earlier removal in ``extras``.
        """
        return bool(self.removeddate)


#    @profile
    def matches(self, byname:dict, bycompanyid:dict, bysourceid:dict, spinelist:dict,
                ni_ch_name_counts:dict|None=None, merged_uid_aliases:dict|None=None,
                absorbed_uid_holders:dict|None=None):

        matches_here = []
        
        if self.companyid and (self.companyid in bycompanyid):
            match = bycompanyid[self.companyid]
            matches_here.extend([(i, 'companyid - companyid') for i in match])

        if self.normalisedname in byname:
            match = byname[self.normalisedname]
            # each name rule only ever matches the *qualifying* candidates, not every org that
            # happens to share the name (previously all of `match` was extended in, which
            # over-merged unrelated same-name organisations).
            if self.source.lower() == 'carequalitycommission': # the CQC handler emits source 'carequalitycommission' (a former comparison to 'cqc' never matched)
                candidates = [x for x in match if x.cqc_reg == '1'] # cqc_reg is the CCEW flag 'should be registered with CQC too'
                matches_here.extend((x, 'name - cqc') for x in candidates)

            if self.crossborder=='1': # crossborder is the OSCR flag 'should be registered with CCEW too'
                candidates = [x for x in match if x.source.lower() == 'ccew']
                matches_here.extend((x, 'name - crossborder') for x in candidates)

            if self.source.lower() == 'scottishhousingregulator':
                # a Scottish housing provider's counterpart is either an OSCR charity or,
                # for registered-society providers, a Mutuals Public Register society: such
                # providers are on the FCA mutuals register, not the charity register, so
                # mutuals must be an eligible 'name - housing' counterpart too. mutuals is
                # loaded before the housing registers, so it is already in the store here.
                candidates = [x for x in match if x.source.lower() in ('oscr', 'mutuals')
                              and carries_name_beyond_society_number_links(
                                  x, self.normalisedname)]
                matches_here.extend((x, 'name - housing') for x in candidates)

            if self.source.lower() == 'socialhousingengland':
                # an English housing provider's counterpart is either a CCEW charity or,
                # for registered-society providers, a Mutuals Public Register society
                # (see the Scottish note above for why mutuals is included).
                # For both housing registers, a name carried only by a record joined by the
                # 'society number - companies house' rule does not count. Real case: FCA
                # 7826 'GGHTHP Limited' holds Companies House RS007826 'TORUS62 LIMITED'
                # (7826 transferred to Torus62 Limited, FCA 7973, in 2019); on that name the
                # housing record 'Torus62' became a third candidate and cancelled the bridge
                # merge of charity 1158510 with FCA 7973. Names from records joined by other
                # rules still count: they are good evidence of a rename or a Ltd/Limited
                # variant (Clyde Valley, Dunedin Canmore, Coin Street). Whether borrowed
                # names should count in general is deferred to the next main release.
                candidates = [x for x in match if x.source.lower() in ('ccew', 'mutuals')
                              and carries_name_beyond_society_number_links(
                                  x, self.normalisedname)]
                matches_here.extend((x, 'name - housing') for x in candidates)

            if self.source.lower() == 'careinspectoratescot':
                candidates = [x for x in match if x.source.lower() == 'oscr']
                matches_here.extend((x, 'name - care') for x in candidates)

            if self.source.lower() == 'carequalitycommission':
                candidates = [x for x in match if x.source.lower() == 'ccew']
                matches_here.extend((x, 'name - care') for x in candidates)

            if (self.source.lower() == 'ch'
                    and self.id_in_source.upper().startswith('NI')):
                # A Northern Irish company and its CCNI charity registration, joined
                # from the Companies House side (as 'name - housing' is). CCNI records
                # a company number for only about a fifth of its register, so for the
                # rest a shared normalised name is the only available evidence.
                # A shared name is weak evidence, so this rule fires only when the name
                # picks out exactly ONE organisation on each side:
                #   - exactly one CCNI-sourced organisation already holds the name, and
                #   - this is the only NI-prefixed Companies House record holding it.
                # The second test cannot be read off byname (the incoming record is not
                # in the indexes yet, and an already-absorbed NI company is hidden
                # inside its parent), so merge() precomputes a per-name census of the
                # incoming Companies House batch and passes it in.
                # A stored organisation holds the name for CCNI either in its own
                # right, or because it absorbed a CCNI charity earlier: an 'ftc' or
                # 'oscr' link can put a CCNI charity under a CCEW/OSCR parent, and
                # add_to_stores() then indexes that parent under the charity's name
                # while the parent keeps its own source. Counting only x.source would
                # miss it and wrongly leave one visible holder. matched_orgs entries
                # are (organisation, matchtype) tuples.
                candidates = [
                    x for x in match
                    if x.source.lower() == 'ccni'
                    or any(m.source.lower() == 'ccni'
                           for m, _ in getattr(x, 'matched_orgs', []))
                ]
                incoming_ni_holders = (ni_ch_name_counts or {}).get(self.normalisedname, 1)
                if len(candidates) == 1 and incoming_ni_holders <= 1:
                    matches_here.extend((x, 'name - ni charity') for x in candidates)


        if self.companyid in bysourceid:
            match = bysourceid[self.companyid]
            # A co-operative's company number identifies a Companies House company or a
            # Mutuals Public Register society - never a charity. Both rules previously
            # linked EVERY organisation the index returned for the number as soon as one
            # of them qualified, which let a Scottish charity number collide with an
            # identically formatted Scottish company number (the co-op GB-COOP-R009306
            # linked both CITY CABS (EDINBURGH) LIMITED and the unrelated OSCR charity
            # '2nd Inchinnan Brownie Unit', GB-SC-SC033518; in v1.2 that surfaced as a
            # harmless blank-uid row, but it is exactly the evidence a bridge merge
            # would act on). Only the organisations that actually hold the number on a
            # qualifying record are matched now.
            if self.source.lower() == 'coops':
                candidates = [x for x in match
                              if holds_record_from(x, ('mutuals', 'ch'),
                                                   id_in_source=self.companyid)]
                matches_here.extend((x, 'companyid - coop mutual') for x in candidates)
            elif (self.source.lower() == 'mutuals'
                    and any(holds_record_from(x, ('coops',), id_in_source=self.companyid)
                            for x in match)):
                candidates = [x for x in match
                              if holds_record_from(x, ('coops', 'ch'),
                                                   id_in_source=self.companyid)]
                matches_here.extend((x, 'companyid - coop mutual') for x in candidates)

        # A Companies House society record and its Mutuals Public Register society, joined
        # on the society number (IP27793R -> FCA 27793R, RS009808 -> FCA 9808). Without this
        # the pair linked only when the Find that Charity table listed it. bysourceid also
        # holds absorbed records, so a society already folded into a charity is reached
        # through that charity; holds_record_from() keeps only organisations that hold the
        # Mutuals record itself (a bare '9808' can also be another register's number).
        # The rule only fills gaps: it stays silent when the record's own same-as links
        # already name a Mutuals society. Older societies' RS numbers often map to nnnnR on
        # the FCA side (RS009788 is FCA 9788R), which the same-as table knows and the number
        # form cannot, so the number could otherwise pick an unrelated society 9788.
        # Numbers are also reused: a Companies House record registered (on a real date,
        # not a placeholder) after the FCA society was removed is a different society
        # (IP02805R, registered 1994, is not FCA 2805R, removed 1985).
        if (self.source.lower() == 'ch'
                and not any(u.startswith('GB-MPR-') for u in ftc_dict.get(self.uid, ()))):
            fca_number = fca_number_from_ch_number(self.id_in_source)
            if fca_number:
                ch_registered = (None if has_placeholder_register_date(self)
                                 else parse_spine_date(self.registerdate))
                for x in bysourceid.get(fca_number, []):
                    society = find_record_from(x, ('mutuals',), id_in_source=fca_number)
                    if society is None:
                        continue
                    society_removed = parse_spine_date(society.removeddate)
                    if ch_registered and society_removed and ch_registered > society_removed:
                        continue
                    matches_here.append((x, SOCIETY_NUMBER_MATCH_TYPE))

        # identifier-based rules for CQC providers (CQC API data): a provider's
        # Companies House number / charity number identifies the spine organisation
        # directly, which is far stronger evidence than a shared name.
        if self.source.lower() == 'carequalitycommission':
            if self.companyid and self.companyid in bysourceid:
                # the Companies House organisation itself (uid GB-COH-<number>), found
                # either directly or through an organisation that absorbed it; the uid
                # check stops id_in_source collisions with other registers (e.g. an
                # OSCR charity number that looks like a Scottish company number)
                coh_uid = 'GB-COH-' + self.companyid
                candidates = [x for x in bysourceid[self.companyid]
                              if x.uid == coh_uid
                              or any(m.uid == coh_uid for m, _ in getattr(x, 'matched_orgs', []))]
                matches_here.extend((x, 'companyid - cqc') for x in candidates)
            if self.charitynumber:
                # the charity organisation itself (uid GB-CHC-<number>, or GB-SC-<number>
                # for a Scottish charity number), found either directly or - as for the
                # companyid rule above - through an organisation that absorbed it; the uid
                # check stops id_in_source collisions with other registers
                chc_uid = ('GB-SC-' if self.charitynumber.upper().startswith('SC')
                           else 'GB-CHC-') + self.charitynumber
                if chc_uid in spinelist:
                    matches_here.append((spinelist[chc_uid], 'charityno - cqc'))
                elif self.charitynumber in bysourceid:
                    candidates = [x for x in bysourceid[self.charitynumber]
                                  if any(m.uid == chc_uid for m, _ in getattr(x, 'matched_orgs', []))]
                    matches_here.extend((x, 'charityno - cqc') for x in candidates)

        if self.id_in_source in bycompanyid:
            match = bycompanyid[self.id_in_source]
            if self.source.lower() == 'ch':
                # companies house counterpart to charity
                matches_here.extend([(i, 'companyid - id_in_source') for i in match])
            if (self.source.lower() == 'mutuals'
                    and any(holds_record_from(x, ('coops',), companyid=self.id_in_source)
                            for x in match)):
                # same narrowing as above, from the mutuals side
                candidates = [x for x in match
                              if holds_record_from(x, ('coops', 'ch'),
                                                   companyid=self.id_in_source)]
                matches_here.extend((x, 'companyid - coop mutual') for x in candidates)
            
        # find matches in dkane _sameas csv. Both linkage tables name organisations by
        # uid, so a uid that a bridge merge folded into another organisation, or that the
        # society-number rule absorbed into one, has to be resolved to the organisation
        # that now holds it, or the link would silently match nothing.
        if self.uid in ftc_dict:
            matched_uids = ftc_dict[self.uid]
            for m in matched_uids:
                target = resolve_merged_uid(m, merged_uid_aliases, absorbed_uid_holders)
                if target in spinelist:
                    matches_here.append((spinelist[target],'ftc'))

        # find matches using historic oscr data
        if self.uid in oscr_linkage_lookup:
            matched_uids = oscr_linkage_lookup[self.uid]
            for m in matched_uids:
                target = resolve_merged_uid(m, merged_uid_aliases, absorbed_uid_holders)
                if target in spinelist:
                    matches_here.append((spinelist[target],'oscr')) 

        # Index and linkage-table paths can identify the same candidate more
        # than once. Deduplicate before applying the explicit (rule rank, uid)
        # ordering used by the absorbing decision.
        unique_matches = {}
        for org, matchtype in matches_here:
            unique_matches.setdefault((org.uid, matchtype), (org, matchtype))
        return sorted(unique_matches.values(), key=match_candidate_sort_key)




# A company number held by this many (or more) distinct organisations of a
# single source is register junk (e.g. CCEW's literal '12345678', held by five
# unrelated charities in the July 2026 extract) and must not drive
# 'companyid - companyid' links. Genuine re-registration chains observed in the
# data span two or, rarely, three charities, so four is the safe cut-off.
PLACEHOLDER_COMPANYID_CLUSTER_SIZE = 4


def index_list_holds(entries, org):
    """Exactly `org in entries` for a list of organisations, but quicker.

    `in` asks, for each entry in turn, "is it this very object, or equal to it?".
    Equality between two organisations compares every field (their absorbed records
    and supplementary rows included), which is slow, and two organisations can only be
    equal if their uids are. So the full comparison is run only against entries with
    the same uid; the answer is the same.
    """
    uid = org.uid
    for entry in entries:
        if entry is org or (entry.uid == uid and entry == org):
            return True
    return False


class MainOrgList:
    def __init__(self):
        self._store: dict[str, CoreOrganisation] = {}
        self.byname: dict[str, list[CoreOrganisation]] = {}
        self.bycompanyid: dict[str, list[CoreOrganisation]] = {}
        self.bysourceid: dict[str, list[CoreOrganisation]] = {}
        # companyid values identified as placeholder junk (see merge()):
        # never indexed, so no companyid rule can fire on them
        self.suppressed_companyids: set[str] = set()
        # organisations folded into another organisation by a bridge merge, as
        # {merged-away uid: surviving uid}. They are no longer live CoreOrganisations,
        # so they can never be a party to another merge (merges never chain), and the
        # uid-keyed linkage tables are redirected through this map.
        self.merged_uid_aliases: dict[str, str] = {}
        # Companies House society records absorbed by the 'society number - companies
        # house' rule, as {absorbed uid: holding organisation uid}, kept in step with the
        # indexes by add_to_stores() / remove_from_stores(). It lets the uid-keyed linkage
        # tables still reach such a record (see resolve_merged_uid). It is limited to that
        # rule on purpose: redirecting links to EVERY absorbed record caused 172 unrelated
        # consolidations (some from errors in the same-as data) and split 5 organisations,
        # because the redirected link added candidates that the 'charityno - cqc' rule
        # cannot see and that stop a bridge merge (which needs exactly two).
        self.absorbed_uid_holders: dict[str, str] = {}
        # CQC provider records that gave both a company number and a charity number,
        # as (cqc uid, provider name, company number, charity number): read by pair
        # rule R7 (spine/pair_rules.py).
        self.cqc_number_pairs: list[tuple] = []
        # what the pair rules (R5-R8) did, one dict per proposed pair
        self.pair_rule_log: list[dict] = []
        # the pair rules' reference data (pair_rules.ReferenceData), set by
        # process_csvs_to_build_spine: rule R10 reads the Commission's CIO list from it
        self.reference: pair_rules.ReferenceData | None = None
        self._cio_list_usable: bool | None = None    # None = not looked at yet


    def __iter__(self):
        return iter(self._store)

#    @profile
    def report(self):
        sourcedict = {}
        matchdict = {}
        all_uids = set()
        for uid in self._store:
            all_uids.add(uid)
            source = self._store[uid].source
            if source in sourcedict:
                sourcedict[source] += 1
            else:
                sourcedict[source] = 1
            matches = self._store[uid].matched_orgs
            for m,matchtype in matches:
                all_uids.add(m.uid)
                if not m.source in matchdict:
                    matchdict[m.source] = 1
                else:
                    matchdict[m.source] += 1
        return sourcedict,matchdict,len(list(all_uids))
    
    def add_to_stores(self, org):
        
        def add_to_dict(dictionary, key, org):
            if key:
                if key not in dictionary:
                    dictionary[key] = [org]
                elif not index_list_holds(dictionary[key], org):
                    dictionary[key].append(org)


        if isinstance(org, SubSpineOrg):
            new_core_org = org.to_core_org()
            org = new_core_org

        self._store[org.uid] = org
        add_to_dict(self.byname, org.normalisedname, org)
        if (org.companyid and org.companyid != '0' * len(org.companyid)
                and org.companyid not in self.suppressed_companyids):
            add_to_dict(self.bycompanyid, org.companyid, org)
        add_to_dict(self.bysourceid, org.id_in_source, org)

        # also add the keys for anything in org.matched_orgs, EXCEPT
        # association-only partners: a 'companyid - companyid' partner keeps
        # its own identity (it is stored standalone by merge()), so this
        # organisation must not become findable under the partner's keys
        # (that is how RNIB's Scottish record was absorbed into UCLH).
        if isinstance(org, CoreOrganisation):

            for m,matchtype in org.matched_orgs:
                if matchtype == 'companyid - companyid':
                    continue
                add_to_dict(self.byname, m.normalisedname, org)
                if (m.companyid and m.companyid != '0' * len(m.companyid)
                        and m.companyid not in self.suppressed_companyids):
                    add_to_dict(self.bycompanyid, m.companyid, org)
                add_to_dict(self.bysourceid, m.id_in_source, org)
                if matchtype == SOCIETY_NUMBER_MATCH_TYPE and m.uid != org.uid:
                    self.absorbed_uid_holders[m.uid] = org.uid

    def remove_from_stores(self, org):
        # remove only this organisation from each index list (other organisations can share
        # a name/companyid key); drop the key only once its list is empty.
        def remove_from_dict(dictionary, key):
            if key and key in dictionary:
                dictionary[key] = [x for x in dictionary[key] if x.uid != org.uid]
                if not dictionary[key]:
                    del dictionary[key]
        remove_from_dict(self.byname, org.normalisedname)
        remove_from_dict(self.bycompanyid, org.companyid)
        remove_from_dict(self.bysourceid, org.id_in_source)
        # add_to_stores also indexes the org under its matched orgs' keys
        # (association-only partners excluded there), so remove those too
        if isinstance(org, CoreOrganisation):
            for m,matchtype in org.matched_orgs:
                if matchtype == 'companyid - companyid':
                    continue
                remove_from_dict(self.byname, m.normalisedname)
                remove_from_dict(self.bycompanyid, m.companyid)
                remove_from_dict(self.bysourceid, m.id_in_source)
                if self.absorbed_uid_holders.get(m.uid) == org.uid:
                    del self.absorbed_uid_holders[m.uid]
        self._store.pop(org.uid, None)


    def transferor_named_by(self, incoming, org):
        """Rule R1 follow-on. The charities that sit inside main record `org` because
        the Register of Mergers makes `org` their final recipient, and that the
        incoming record names itself (record_points_at), in uid order. Empty when R1
        is off, when there is no incoming record, or when `org` holds no such charity.

        Rule R10 can leave a merger chain under a charity other than its final
        recipient (a live transferor instead of a removed recipient). With R10 on, a
        charity inside `org` therefore also counts when it is in the same chain the
        other way round: it is a final recipient of `org`, or the two transferred to
        the same final recipient."""
        if incoming is None or not rule_enabled('R1'):
            return []
        finals = merger_final_recipients_ftc
        r10_on = rule_enabled('R10')
        found = {}
        for m, matchtype in org.matched_orgs:
            if (matchtype == 'ftc'
                    and m.uid != org.uid
                    and m.source.lower() == org.source.lower()
                    and (org.uid in finals.get(m.uid, ())
                         or (r10_on and (m.uid in finals.get(org.uid, ())
                                         or finals.get(m.uid, set())
                                         & finals.get(org.uid, set()))))
                    and record_points_at(incoming, m)):
                found.setdefault(m.uid, m)
        return [found[uid] for uid in sorted(found)]


    def is_cio(self, uid):
        """True when the Charity Commission's register extract lists charity `uid` as a
        charitable incorporated organisation. This is the pair rules' own CIO list
        (pair_rules.ReferenceData.cio_registered, as used by rule R8), not a second
        one. If the reference files are not there, the answer is False for every
        charity and a warning is printed once (rules R6-R8 stop the build over the
        same missing files when they have pairs to check)."""
        if self.reference is None:
            return False
        if self._cio_list_usable is None:
            present = all(path and os.path.exists(path)
                          for path in self.reference.paths().values())
            if not present:
                print('WARNING: rule R10 cannot read the Charity Commission CIO list '
                      f'under {self.reference.raw_data_dir!r}: a charity counts as '
                      'incorporated only if its register record has a company number.')
            self._cio_list_usable = present and self.reference.available()
        return self._cio_list_usable and uid in self.reference.cio_registered


    def r10_prefers(self, a, b):
        """Rule R10: True when charity record `a` should be the main record rather
        than `b`, judged on each one's OWN register record:
          (1) a charity still on the register beats a removed one;
          (2) if both are on the register, an incorporated one (a company number on
              its register record, or a CIO) beats an unincorporated one.
        False when neither test separates them (the existing choice then stands)."""
        # SubSpineOrg.removed() is the one definition of "removed"; a main record
        # carries the same removeddate field, still its own at this point of the build
        a_removed, b_removed = SubSpineOrg.removed(a), SubSpineOrg.removed(b)
        if a_removed != b_removed:
            return b_removed
        if a_removed:
            return False

        def incorporated(org):
            companyid = org.companyid
            return bool((companyid and companyid != '0' * len(companyid)
                         and companyid not in self.suppressed_companyids)
                        or self.is_cio(org.uid))
        return incorporated(a) and not incorporated(b)


    def r10_main_record_choice(self, incoming, matched_org, takeover):
        """Rule R10. `matched_org` is what an incoming record matched, and `takeover`
        the existing choice: the list of matches it takes over as the new main record
        (it is a Register-of-Mergers final recipient, rule R1), or None when it is to
        be absorbed. Returns (takeover, matched_org) as they stand after R10.

        R10 looks only at the charity main records on the incoming charity's own
        register that an 'ftc' link (a Find that Charity same-as row or a Register of
        Mergers row) joins it to:
          - An incoming record that would take over does not, when one of them is
            preferred to it (r10_prefers) - e.g. a removed "final recipient" does not
            displace a charity still on the register. The preferred one becomes the
            main record of the whole group instead: the others are folded into it
            here, and the incoming record is then absorbed into it in the usual way.
          - An incoming record that would be absorbed takes them over instead when it
            is preferred to every one of them.
        Whatever a main record had already absorbed moves with it. A charity that R10
        puts inside another is noted in merged_uid_aliases, so that same-as and merger
        rows naming it still reach the record that holds it."""
        if not pair_rules.is_charity_main(incoming):
            return takeover, matched_org
        group = {}
        for m, mt in matched_org:
            if (mt == 'ftc' and pair_rules.is_charity_main(m)
                    and m.source.lower() == incoming.source.lower()):
                group.setdefault(m.uid, m)
        if not group:
            return takeover, matched_org
        mains = [group[uid] for uid in sorted(group)]

        if takeover is not None:
            preferred = [m for m in mains if self.r10_prefers(m, incoming)]
            if not preferred:
                return takeover, matched_org
            winner = preferred[0]
            for m in preferred[1:]:
                if self.r10_prefers(m, winner):
                    winner = m
            for m in mains:
                if m is not winner:
                    self.absorb_main_record(winner, m, 'ftc')
            self.add_to_stores(winner)
            self.merged_uid_aliases[incoming.uid] = winner.uid
            print(f'R10: {winner.uid} stays the main record; {incoming.uid} joins it')
            return None, [(winner, 'ftc')] + [(m, mt) for m, mt in matched_org
                                              if m.uid not in group]

        # ponytail: only when these charities are everything the record would be
        # absorbed into; a record that also matched some other main record keeps the
        # existing choice. Widen if such cases turn up in a build.
        absorbing_uids = {m.uid for m, mt in matched_org if mt != 'companyid - companyid'}
        if (absorbing_uids == set(group)
                and all(self.r10_prefers(incoming, m) for m in mains)):
            print(f'R10: {incoming.uid} becomes the main record over '
                  f'{", ".join(sorted(group))}')
            return [(m, 'ftc') for m in mains], matched_org
        return None, matched_org


    def bridge_merge_parties(self, absorbing, incoming=None):
        """Decide whether an incoming record is a "bridge" proving that two spine
        organisations are the same body.

        ``absorbing`` is the list of (stored organisation, match type) candidates for one
        incoming record, with the association-only 'companyid - companyid' links already
        removed by the caller. A bridge merge is allowed only when ALL of these hold:

          1. the candidates resolve to exactly TWO distinct stored organisations;
          2. those two organisations come from different registers;
          3. neither link is association-only ('companyid - companyid'); every other
             rule, including the name rules, is an acceptable bridge (the Clyde Valley
             Housing Association case is a 'name - housing' bridge, and the known
             failure cases are excluded by conditions 1 and 2 instead);
          4. both organisations are still live CoreOrganisations - one already folded
             into another can never be a merge party again, so merges cannot chain;
          5. the evidence clears bridge_evidence_is_strong_enough().

        Rule R1 follow-on (needs `incoming`, the bridging record): with R1 a
        transferring charity sits inside its final recipient, so a bridging record
        that names that charity and its own company (the same charitable company on
        two registers) now finds the final recipient where the charity used to be,
        and the names no longer agree. When condition 5 fails for the two main
        records, it is therefore tried again with the transferring charity the
        incoming record names standing in for the final recipient - the SAME test,
        on the charity the evidence is actually about. If it passes, the other record
        follows its charity into the final recipient, which always survives.

        Returns (survivor, loser, types_by_uid), or None if no merge should happen.
        """
        if not absorbing:
            return None

        # deterministic: candidates are keyed by uid and re-read in sorted uid order, and
        # each one's match types keep the (rule rank, uid) order they arrived in
        orgs_by_uid: dict[str, CoreOrganisation] = {}
        types_by_uid: dict[str, list[str]] = {}
        for org, matchtype in absorbing:
            orgs_by_uid.setdefault(org.uid, org)
            types = types_by_uid.setdefault(org.uid, [])
            if matchtype not in types:
                types.append(matchtype)

        # 1. exactly two distinct stored organisations
        if len(orgs_by_uid) != 2:
            return None
        candidates = [orgs_by_uid[uid] for uid in sorted(orgs_by_uid)]
        org_a, org_b = candidates

        # 2. different registers
        if org_a.source.lower() == org_b.source.lower():
            return None

        # 3. association-only evidence never bridges. The caller already filters
        # 'companyid - companyid' out of `absorbing`; this keeps the rule correct if a
        # future caller does not.
        for types in types_by_uid.values():
            if any(mt == 'companyid - companyid' for mt in types):
                return None

        # 4. only two live organisations may be combined
        for org in candidates:
            if org.uid in self.merged_uid_aliases:
                return None
            if self._store.get(org.uid) is not org:
                return None

        # 5. same name, or identifier-grade evidence on both sides
        if not bridge_evidence_is_strong_enough(org_a, types_by_uid[org_a.uid],
                                                org_b, types_by_uid[org_b.uid]):
            # Rule R1 follow-on: retry with the absorbed transferring charity that the
            # incoming record names in place of the final recipient that now holds it
            for holder, other in ((org_a, org_b), (org_b, org_a)):
                for charity in self.transferor_named_by(incoming, holder):
                    if bridge_evidence_is_strong_enough(
                            charity, types_by_uid[holder.uid],
                            other, types_by_uid[other.uid]):
                        print(f'Bridge merge follows merger chain: {other.uid} pairs '
                              f'with {charity.uid}, now held by {holder.uid}')
                        return holder, other, types_by_uid
            return None

        # the earlier-loaded register survives (explicit sort, never an unordered min)
        survivor, loser = sorted(candidates, key=source_load_sort_key)
        return survivor, loser, types_by_uid


    def absorb_main_record(self, survivor, loser, match_type):
        """Absorb main record `loser` into main record `survivor` with match type
        `match_type`. This is the ONE place two existing main records are combined:
        bridge merges and the pair rules R5-R8 both come through here.

        The loser leaves the spine: it is removed from every index and becomes a matched
        (absorbed) sub-organisation of the survivor. Everything it had absorbed, its
        supplementary rows and its association rows move to the survivor. The caller
        re-indexes the survivor (add_to_stores) when it has finished with it.
        """
        # drop the loser from every index FIRST, while its own matched_orgs still
        # describe the keys it was indexed under
        self.remove_from_stores(loser)
        self.merged_uid_aliases[loser.uid] = survivor.uid

        # re-parent the loser's matched organisations onto the survivor
        existing_links = {(m.uid, mt) for m, mt in survivor.matched_orgs}
        for m, mt in sorted(loser.matched_orgs, key=match_candidate_sort_key):
            if (m.uid, mt) not in existing_links:
                survivor.matched_orgs.append((m, mt))
                existing_links.add((m.uid, mt))

        # re-parent the loser's supplementary rows
        for extra in loser.extras:
            if extra not in survivor.extras:
                survivor.extras.append(extra)

        # Re-parent the association-only (blank uid) match rows the loser had already
        # accumulated. Their orgA side must be rewritten to the survivor: the loser's uid
        # is no longer a spine row, and release validation requires every orgA_uid to be
        # one. A row that now points from the survivor back at itself is dropped.
        for match_row in loser.sorted_matches:
            rewritten = match_row.model_copy(update={
                'uid': survivor.uid if match_row.uid else '',
                'orgA_uid': survivor.uid,
                'orgA_source': survivor.source,
                'orgA_id_in_source': survivor.id_in_source,
            })
            if rewritten.orgA_uid == rewritten.orgB_uid:
                continue
            if rewritten not in survivor.sorted_matches:
                survivor.sorted_matches.append(rewritten)

        # the loser itself becomes a matched organisation of the survivor
        reverted_loser = SubSpineOrg(**loser.__dict__)
        if (reverted_loser.uid, match_type) not in existing_links:
            survivor.matched_orgs.append((reverted_loser, match_type))

        # Re-parenting can leave the survivor holding an association-only row for a link
        # it now also absorbs (or two association-only rows for the same link). Release
        # validation rejects a repeated unordered endpoint pair + match type, so drop any
        # association row whose (other endpoint, match type) is now covered by a real
        # absorption, and keep only one association row per remaining link.
        absorbed_links = {(m.uid, mt) for m, mt in survivor.matched_orgs}
        kept_rows = []
        seen_association_links = set()
        for match_row in survivor.sorted_matches:
            if not match_row.uid:
                link = (match_row.orgB_uid, match_row.match_type)
                if link in absorbed_links or link in seen_association_links:
                    continue
                seen_association_links.add(link)
            kept_rows.append(match_row)
        survivor.sorted_matches = kept_rows


    def apply_bridge_merge(self, survivor, loser, bridge_org, types_by_uid):
        """Fold `loser` into `survivor`, the two organisations bridged by `bridge_org`,
        with match type 'merge via bridge' (see absorb_main_record). The bridging
        record's uid is deliberately NOT written into the match type - it is
        recoverable because the bridge's own match rows sit on the survivor.
        """
        self.absorb_main_record(survivor, loser, BRIDGE_MERGE_MATCH_TYPE)

        bridge_types = ', '.join(sorted(
            set(types_by_uid[survivor.uid]) | set(types_by_uid[loser.uid]),
            key=lambda mt: (MATCHTYPE_RANK.get(mt, len(MATCHTYPE_ORDER)), mt),
        ))
        print(f'Bridge merge: {loser.uid} -> {survivor.uid} '
              f'via {bridge_org.uid} ({bridge_types})')


    def apply_pair_merges(self, proposals):
        """Apply the pairs proposed by the pair rules (R5-R8), in the order given.

        Every proposal was read off the same snapshot, so an earlier merge can overtake
        a later one. A proposal is skipped (and logged) when the record to be absorbed
        is no longer a main record, and a survivor that has itself been absorbed in the
        meantime is followed to the record that now holds it. Association-only links
        between the two records are dropped: a record cannot be associated with itself.
        Returns the log, one dict per proposal.
        """
        log = []
        for proposal in proposals:
            entry = {'rule': proposal.rule, 'match_type': proposal.match_type,
                     'survivor_uid': proposal.survivor_uid,
                     'absorbed_uid': proposal.absorbed_uid,
                     'detail': proposal.detail, 'outcome': ''}
            log.append(entry)
            if proposal.skip_reason:
                entry['outcome'] = proposal.skip_reason
                continue
            survivor_uid = resolve_merged_uid(proposal.survivor_uid, self.merged_uid_aliases)
            entry['survivor_uid'] = survivor_uid
            survivor = self._store.get(survivor_uid)
            loser = self._store.get(proposal.absorbed_uid)
            if loser is None or proposal.absorbed_uid in self.merged_uid_aliases:
                now_under = resolve_merged_uid(proposal.absorbed_uid, self.merged_uid_aliases)
                if now_under == survivor_uid:
                    entry['outcome'] = 'not merged: the two are already one record'
                else:
                    entry['outcome'] = ('skipped: record to absorb is no longer a main '
                                        f'record (now under {now_under})')
                continue
            if survivor is None:
                entry['outcome'] = 'skipped: surviving record is not a main record'
                continue
            if survivor is loser:
                entry['outcome'] = 'skipped: the two are already one record'
                continue

            # an association-only link between the two would become a self-link
            for a, b in ((survivor, loser), (loser, survivor)):
                a.matched_orgs = [(m, mt) for m, mt in a.matched_orgs
                                  if not (mt == 'companyid - companyid' and m.uid == b.uid)]
                a.sorted_matches = [row for row in a.sorted_matches
                                    if not (not row.uid and row.orgB_uid == b.uid)]

            self.remove_from_stores(survivor)   # its index keys are about to change
            self.absorb_main_record(survivor, loser, proposal.match_type)

            # A record that one of the pair had absorbed may be named by the other in
            # an association-only (blank uid) row: it had matched both and could join
            # only one. Now both are one record, that link is an absorbed link too
            # (as it is after a bridge merge), not an association with itself.
            absorbed_by_uid = {}
            for m, mt in survivor.matched_orgs:
                if mt != 'companyid - companyid':
                    absorbed_by_uid.setdefault(m.uid, m)
            links = {(m.uid, mt) for m, mt in survivor.matched_orgs}
            kept_rows = []
            for row in survivor.sorted_matches:
                if (not row.uid and row.match_type != 'companyid - companyid'
                        and row.orgB_uid in absorbed_by_uid):
                    if (row.orgB_uid, row.match_type) not in links:
                        survivor.matched_orgs.append(
                            (absorbed_by_uid[row.orgB_uid], row.match_type))
                        links.add((row.orgB_uid, row.match_type))
                    continue
                kept_rows.append(row)
            survivor.sorted_matches = kept_rows

            self.add_to_stores(survivor)
            entry['outcome'] = 'merged'
            print(f'Pair merge ({proposal.rule}, {proposal.match_type}): '
                  f'{loser.uid} -> {survivor.uid}')
        self.pair_rule_log.extend(log)
        return log


    def merge(self, orgs: list[SubSpineOrg]):
        '''merge SubSpineOrgs onto MainOrgList (self): check for matches'''

        # CQC provider records naming both a company and a charity number: kept for
        # pair rule R7, which needs them after every register has been linked
        for org in orgs:
            if (org.source.lower() == 'carequalitycommission'
                    and org.companyid and org.charitynumber):
                self.cqc_number_pairs.append(
                    (org.uid, org.organisationname, org.companyid, org.charitynumber))

        # Placeholder-companyid census for this source batch: a company number
        # held by PLACEHOLDER_COMPANYID_CLUSTER_SIZE or more distinct
        # organisations of one source cannot be a genuine shared corporate
        # identity and is suppressed from the companyid index entirely.
        companyid_holders: dict[str, set[str]] = {}
        for org in orgs:
            if org.companyid and org.companyid != '0' * len(org.companyid):
                companyid_holders.setdefault(org.companyid, set()).add(org.uid)
        newly_suppressed = {
            cid for cid, holders in companyid_holders.items()
            if len(holders) >= PLACEHOLDER_COMPANYID_CLUSTER_SIZE
        }
        if newly_suppressed:
            self.suppressed_companyids |= newly_suppressed
            print('Suppressed placeholder companyid value(s) for this source: '
                  + ', '.join(sorted(newly_suppressed)))

        # Census of NI-prefixed Companies House records per normalised name in this
        # source batch. The 'name - ni charity' rule may only fire when the name
        # identifies one organisation on each side; the incoming record's own side
        # cannot be counted from the indexes, because it is not stored yet and any
        # earlier NI company on the same name is hidden inside the parent it joined.
        # The census covers ONE call of merge(), i.e. one input file, so the guard
        # assumes every Companies House record arrives in a single file (CH_all),
        # as spine_bash_script.sh loads them. Splitting Companies House across
        # several files would let a second NI company on a name escape the guard.
        ni_ch_name_holders: dict[str, set[str]] = {}
        for org in orgs:
            if (org.source.lower() == 'ch' and org.normalisedname
                    and org.id_in_source.upper().startswith('NI')):
                ni_ch_name_holders.setdefault(org.normalisedname, set()).add(org.uid)
        ni_ch_name_counts = {
            name: len(holders) for name, holders in ni_ch_name_holders.items()
        }

        # The Register of Mergers "primary" uids as a set, for fast membership tests. It
        # is rebuilt from the list on every call so the list stays the single source of
        # truth (which uids are on it is decided in read_dkane_sameas).
        primary_ccew_uids = set(primary_ccew_orgs_ftc)
        r10_on = rule_enabled('R10')

        def check_removal_dates(subspine_org, matched_orgs):
            ''' 
            if any matched orgs are from the same source as subspine_org, check for removal dates:
            the primary org is the one without a removal date, or with the most recent removal date.
            '''

            # strict date reader: blank -> None, unreadable -> ValueError
            parse_date = parse_spine_date_strict
            
            org_merging_on_remdate = parse_date(subspine_org.removeddate)


            # This guard only ever compares the incoming record with candidates from the
            # SAME source, so a bridge merge cannot make it misfire: a bridge merge
            # requires its two organisations to come from different registers, and a
            # merged-in organisation never reappears as a candidate (it leaves the
            # indexes altogether).
            # These are linkage invariants, not advisory diagnostics. Letting
            # the build continue would choose a demonstrably stale same-source
            # primary while merely printing "ERROR:" into a long progress log.
            for m,matchtype in matched_orgs:
                matched_coreorg_remdate = parse_date(m.removeddate)
                if m.source == subspine_org.source:
                    # two cases which are problematic: 
                    # 1. org_merging_on_remdate is later than matched_coreorg_remdate, and 
                    # 2. null org_merging_on_remdate but not null matched_coreorg_remdate (meaning that the org merging on is still active while the matched org is not)
                    if matched_coreorg_remdate:
                        if not org_merging_on_remdate:
                            raise RuntimeError(
                                f'{subspine_org.normalisedname} '
                                f'({subspine_org.uid}) has no removal date, '
                                f'but {m.normalisedname} ({m.uid}, '
                                f'{m.removeddate}) does in source {m.source}'
                            )
                        elif org_merging_on_remdate and (org_merging_on_remdate > matched_coreorg_remdate):
                            raise RuntimeError(
                                f'{subspine_org.normalisedname} '
                                f'({subspine_org.uid}) has a later removal '
                                f'date ({subspine_org.removeddate}) than '
                                f'{m.normalisedname} ({m.uid}, '
                                f'{m.removeddate}) in source {m.source}'
                            )

        
        for this_subspine_org in tqdm(orgs, desc='Processing orgs'):
            # does this_subspine_org match anything already in the spine (MainList (self))?
            matched_org = this_subspine_org.matches(self.byname, self.bycompanyid, self.bysourceid, self._store,
                                                    ni_ch_name_counts, self.merged_uid_aliases,
                                                    self.absorbed_uid_holders)
            if matched_org:
                #print('\nmatch: ',this_subspine_org.uid,this_subspine_org.normalisedname,' \n   to: ',matched_org)
                check_removal_dates(this_subspine_org, matched_org)
                # check if this org should be primary rather than matched: `takeover`
                # is the list of matches it takes over as the new main record, or None
                takeover = matched_org if this_subspine_org.uid in primary_ccew_uids else None
                r10_takeover = False
                if r10_on:
                    r1_takeover = takeover is not None
                    takeover, matched_org = self.r10_main_record_choice(
                        this_subspine_org, matched_org, takeover)
                    r10_takeover = takeover is not None and not r1_takeover
                if takeover is not None:
                    #print(f"primary org found ({this_subspine_org.uid})")
                    # this is the primary org in the match
                    new_coreorg = this_subspine_org.to_core_org()

                    # need to attach any matches so far to new_coreorg, instead of matched_org
                    for m,matchtype in takeover:
                        new_coreorg.matched_orgs.extend([i for i in m.matched_orgs if i not in new_coreorg.matched_orgs])
                        reverted_m = SubSpineOrg(**m.__dict__)  # need to downgrade matched coreorg to subspine, and put it as a match in new_coreorg.
                        # (an add_to_stores(reverted_m) call used to sit here. It had no
                        # lasting effect: reverted_m has m's uid, name, companyid and
                        # id_in_source, and remove_from_stores(m) deletes every entry
                        # with that uid under exactly those keys, and the uid's row.)
                        self.remove_from_stores(m)
                        new_coreorg.matched_orgs.append((reverted_m,matchtype))
                        self.add_to_stores(new_coreorg)

                    if r10_takeover:
                        # links naming a displaced charity now lead to the new main
                        # record; a main record that merely shares the company number
                        # keeps its association-only link, as in the branch below
                        taken_uids = {m.uid for m, _ in takeover}
                        for uid in sorted(taken_uids):
                            self.merged_uid_aliases[uid] = new_coreorg.uid
                        for m, matchtype in matched_org:
                            if m.uid not in taken_uids:
                                m.matched_orgs.append((this_subspine_org, matchtype))
                                self.add_to_stores(m)
                
                else:
                    # merge the incoming record into ONE organisation only - the best match by
                    # match-rule priority (MATCHTYPE_ORDER, ties broken by the order the rules
                    # produced them). Previously the record was absorbed into EVERY matched
                    # organisation, duplicating its details across several organisations.
                    # 'companyid - companyid' matches keep their association-only behaviour.
                    absorbing = [(m,mt) for m,mt in matched_org if mt != 'companyid - companyid']
                    associations = [(m,mt) for m,mt in matched_org if mt == 'companyid - companyid']

                    # "Bridge merge": when this record matches exactly two organisations
                    # from different registers on strong enough evidence, that is proof
                    # the two are one and the same body, so they are folded into a single
                    # organisation instead of one absorbing the record while the other
                    # keeps a blank-uid association row.
                    bridge = self.bridge_merge_parties(absorbing, this_subspine_org)

                    if bridge is not None:
                        survivor, loser, types_by_uid = bridge
                        self.apply_bridge_merge(survivor, loser, this_subspine_org,
                                                types_by_uid)
                        # absorb the incomer into the survivor exactly as normal, keeping
                        # its ORIGINAL match types: both links now point at the survivor
                        incoming_types = sorted(
                            set(types_by_uid[survivor.uid]) | set(types_by_uid[loser.uid]),
                            key=lambda mt: (MATCHTYPE_RANK.get(mt, len(MATCHTYPE_ORDER)), mt),
                        )
                        for mt in incoming_types:
                            survivor.matched_orgs.append((this_subspine_org, mt))
                        self.add_to_stores(survivor)
                        # no blank-uid association row is written for this incomer

                    elif absorbing:
                        best_org, _ = min(absorbing, key=match_candidate_sort_key)
                        for m,mt in absorbing:
                            if m.uid == best_org.uid:
                                # absorb into the single best-matched organisation, keeping
                                # every matchtype that pointed at it
                                m.matched_orgs.append((this_subspine_org,mt))
                            else:
                                # runner-up organisations keep a record of the link WITHOUT
                                # absorbing the record: an association-only match row with
                                # blank uid, mirroring the 'companyid - companyid' behaviour
                                m.sorted_matches.append(MatchInfo(uid = '',
                                    orgA_id_in_source = m.id_in_source,
                                    orgA_source = m.source,
                                    orgA_uid = m.uid,
                                    orgB_id_in_source = this_subspine_org.id_in_source,
                                    orgB_source = this_subspine_org.source,
                                    orgB_uid = this_subspine_org.uid,
                                    match_type = mt))
                        self.add_to_stores(best_org)

                    for matched_coreorg,matchtype in associations:
                        matched_coreorg.matched_orgs.append((this_subspine_org,matchtype))
                        self.add_to_stores(matched_coreorg)

                    if not absorbing:
                        # association-only incomer: it stays a standalone
                        # organisation in the output, so it must also stay a
                        # standalone, matchable organisation during the build
                        # (previously it vanished from the indexes until
                        # write-out, so later records with its exact name
                        # were routed to its association partner instead).
                        self.add_to_stores(this_subspine_org)

            else:
                # no matches: add this as a new org in the spine
                self.add_to_stores(this_subspine_org)



    # NOTE: a restore_from_csv() method was removed here: it was never called, referenced a
    # nonexistent attribute (new_org.id), and could not work in principle because the public
    # spine CSV omits fields that CoreOrganisation requires (companyid, source, id_in_source).

    def sort_matches(self):
        # A source record can be an association-only match of one parent and
        # a true absorbed match of another. CoreOrganisation.sort_matches()
        # sees one parent at a time, so compute the global absorbed set first:
        # an endpoint absorbed anywhere must never be re-materialised as a
        # standalone spine row by another parent's association.
        absorbed_uids = {
            matched_org.uid
            for org in self._store.values()
            for matched_org, matchtype in org.matched_orgs
            if matchtype != 'companyid - companyid'
        }
        new_store_items = []
        for org in tqdm(self._store.values(), desc='Sorting matches'):
            for_store = org.sort_matches()
            if for_store:
                # never re-materialise an endpoint that is absorbed anywhere,
                # nor one that already lives in the store standalone (merge()
                # stores association-only incomers; re-adding the parent's
                # naked copy here would discard everything the standalone
                # organisation has absorbed since)
                new_store_items.extend(
                    item for item in for_store
                    if item.uid not in absorbed_uids
                    and item.uid not in self._store
                )

        for s in new_store_items:
            self.add_to_stores(s)

    def sort_extras(self):
        for org in tqdm(self._store.values(), desc='Sorting extras'):
            org.sort_extras()


    def write_out(self, filename_main: str, filename_extras: str, filename_matches: str):

        self.sort_matches()
        print('\n\nsort_matches complete.')

        self.sort_extras()
        print('\n\nsort_extras complete.')


        # The supplementary rows are collected in memory (same csv text as the file that
        # used to be written first), then read by pandas, de-duplicated and written to
        # disk once at the end - instead of written, re-read and rewritten.
        # newline='' is required by the csv module: without it, Windows doubles every line ending
        with open(filename_main, "w+", newline='', encoding='utf-8') as out_main:
            with io.StringIO(newline='') as out_extras:
                with open(filename_matches, 'w+', newline='', encoding='utf-8') as out_matches:

                    main_csv = csv.DictWriter(out_main, fieldnames=SPINE_CSV_FIELDS)
                    extras_csv = csv.DictWriter(out_extras, fieldnames=EXTRA_DETAILS_CSV_FIELDS)
                    matches_csv = csv.DictWriter(out_matches,fieldnames=MATCHES_CSV_FIELDS)
                    for csv_x in [main_csv,extras_csv,matches_csv]:
                        csv_x.writeheader()

                    for org in tqdm(self._store.values(), desc='Writing to files'):

                        if not org.source.lower() in ['careinspectoratescot','carequalitycommission']:
                        
                            for row in [org.to_main_csv()]:
                                filtered_row = {key: row[key] for key in SPINE_CSV_FIELDS if key in row}
                                main_csv.writerow(filtered_row)

                            for row in org.to_extras_csv():
                                filtered_row = {key: row[key] for key in EXTRA_DETAILS_CSV_FIELDS if key in row}
                                extras_csv.writerow(filtered_row)

                            for row in org.to_match_csv():
                                matches_csv.writerow(row)

                # remove duplicates from supplementary.csv. pandas reads the text
                # exactly as it read the intermediate file, so its handling of
                # blanks, numbers and quoting - and therefore the output - is the same.
                out_extras.seek(0)
                df = pd.read_csv(out_extras)

        df.drop_duplicates(inplace=True)
        df.to_csv(filename_extras, index=False)
        print(f'\nFiles written to {filename_main}, {filename_matches}, {filename_extras}\n')



def convert_csv_to_list_of_subspine_orgs(csv_file: str) -> list[SubSpineOrg]:
    
    file_root, _ = os.path.splitext(csv_file)
    supp_file = file_root + '.supplementary.csv'
    
    extras_dict = {}
    if os.path.exists(supp_file):
        with open(supp_file, newline='', encoding='utf-8-sig') as supp_csv:
            csv_reader = csv.DictReader(supp_csv)
            for row in csv_reader:
                uid = row['uid']
                if not uid in extras_dict:
                    extras_dict[uid] = [ExtraInfo(**row)]
                else:
                    extras_dict[uid].append(ExtraInfo(**row))
    else:
        print(f'Missing supplementary file {supp_file}')

    orglist = []
    with open(csv_file, newline='', encoding='utf-8-sig') as in_csv:
        csv_reader = csv.DictReader(in_csv)
        for row in csv_reader:
            if any(field.strip() for field in row.values()):
                try:
                    neworg = SubSpineOrg(**row)
                except (ValidationError, TypeError) as e:
                    # skip the bad row entirely so a stale neworg from a previous
                    # iteration can never be reused
                    print(f'Skipping invalid row in file {csv_file}: {e} : row = {row}')
                    continue
                if neworg.uid in extras_dict:
                    neworg.extras = extras_dict[neworg.uid]
                orglist.append(neworg)

    print(f'PROCESS: Files ingested: {len(orglist)} organisations, of which {len([x for x in orglist if x.extras])} have supplementary information')
    return orglist


def apply_pair_rules(main_orgs, reference_dir, allow_missing_reference=False,
                     accounts_company_number_files=ACCOUNTS_COMPANY_NUMBER_FILES,
                     reference=None):
    """Run the pair rules that are switched on (R5-R9) over the linked main records:
    find the pairs (spine/pair_rules.py), then fold each one together
    (MainOrgList.apply_pair_merges). Called once, after the last register has been
    linked and before anything is written."""
    if not any(rule_enabled(code) for code in pair_rules.PAIR_RULE_MATCH_TYPES):
        return []
    if reference is None:
        reference = pair_rules.ReferenceData(reference_dir,
                                             allow_missing=allow_missing_reference)
    accounts_pairs = (pair_rules.read_accounts_company_numbers(accounts_company_number_files)
                      if rule_enabled('R9') else ())
    proposals = pair_rules.propose_merges(main_orgs, reference, rule_enabled, accounts_pairs)
    log = main_orgs.apply_pair_merges(proposals)
    for code in pair_rules.PAIR_RULE_MATCH_TYPES:
        if rule_enabled(code):
            mine = [e for e in log if e['rule'] == code]
            print(f"PAIR RULE {code}: {len(mine)} pair(s) proposed, "
                  f"{sum(e['outcome'] == 'merged' for e in mine)} merged")
    return log


def process_csvs_to_build_spine(csv_file_list_order, allow_missing_linkage=False,
                                sameas_file=SAMEAS_FILE, oscr_links_file=OSCR_LINKS_FILE,
                                pair_rule_reference_dir=None,
                                accounts_company_number_files=ACCOUNTS_COMPANY_NUMBER_FILES):
    print('Rule switches for this build (spine/rule_switches.py):\n' + describe_switches())
    # load the external linkage tables up front: by default a missing file is a hard error
    # (a build without them silently loses the 'ftc' and 'oscr' links), unless the caller
    # explicitly opts out with allow_missing_linkage=True
    load_linkage_tables(sameas_file=sameas_file, oscr_links_file=oscr_links_file,
                        allow_missing_linkage=allow_missing_linkage)

    # Rules R5-R8 (and R10's CIO test) read reference files from the raw-data folder,
    # which by default is the one that holds the same-as file's FTC_data folder
    # (../raw_data). Nothing is read until a rule first needs it.
    if pair_rule_reference_dir is None:
        pair_rule_reference_dir = os.path.dirname(os.path.dirname(sameas_file))

    main_orgs = MainOrgList()
    main_orgs.reference = pair_rules.ReferenceData(pair_rule_reference_dir,
                                                   allow_missing=allow_missing_linkage)
    progress = []
    for csv_file in csv_file_list_order:
        print(f'\n\n------------------ PROCESS: Processing file {csv_file} ------------------')

        base_orgs = convert_csv_to_list_of_subspine_orgs(csv_file)

        print(f'\nFile contained {len(base_orgs)} organisations \n\n')
        main_orgs.merge(base_orgs)
        source_dict, match_dict, unique_uids = main_orgs.report()
        if base_orgs:
            progress.append((base_orgs[0].source,source_dict,match_dict,unique_uids))

        print(f'BUILD PROGRESS:\n Cumulative total of {unique_uids} organisations now processed.\n')
        print(f'Orgs merged into main spine: {len(main_orgs._store.keys())} organisations, of which {len([x for x in main_orgs._store.keys() if main_orgs._store[x].matched_orgs])} have matched orgs\n\n')
        print(f'Sources now in the main spine: {source_dict}\nSources from which matches were found: {match_dict}\n')

    print('For plotting:\n reports = [')  
    for t in progress:
        print(f'{t},')
    print(']')

    # Rules R5-R8: fold pairs of main records together.
    apply_pair_rules(main_orgs, pair_rule_reference_dir,
                     allow_missing_reference=allow_missing_linkage,
                     accounts_company_number_files=accounts_company_number_files,
                     reference=main_orgs.reference)

    return main_orgs

