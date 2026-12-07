"""Find Companies House numbers for unlinked charities in the text of their latest accounts.

One script for three charity registers, chosen with --jurisdiction:

  ni   Northern Ireland (CCNI, uids GB-NIC-...)       documents from the Braw corpus API
  sc   Scotland (OSCR, uids GB-SC-SC......)            documents from a local folder of OSCR accounts
  chc  England and Wales (CCEW, uids GB-CHC-...)       the latest accounts across the local corpus copy
                                                       and the corpus API (newer ones are downloaded)

For each charity on the Spine with no charity-to-company link, the script reads the latest accounts,
picks out anything that looks like a company number, looks every number up on the Companies House
public data API (cached), and scores each (charity, number) pair. Everything that differs between
registers (number pattern, keywords, where the documents come from, scoring rules) sits in the
"per-jurisdiction settings" section; everything else exists once.

Usage: python find_company_numbers.py --jurisdiction {ni,sc,chc} [--limit 50] [--release-dir ...]
"""
from __future__ import annotations

import argparse
import base64
import difflib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
RELEASE_DIR = Path(r"C:\Users\diarm\Dropbox\cso-spine\code\release-v1.3.2-Oct2026")
# Same key source as code/companies-house (line "COH_API_KEYS=key1,key2,..."); a plain
# one-key-per-line file (the collection repo's coh-api-keys.txt format) also works.
CH_KEYS = Path(r"C:\Users\diarm\Dropbox\cso-spine\.env")
API_KEYS = Path(r"C:\Users\diarm\Braw Data\web-apps - Documents\braw-charity-accounts-api\.api-keys.local.json")
CORPUS_ROOT = Path(r"D:\braw-corpus\markdown")  # local corpus copy (read-only); corpus_index.csv lists the files
OUT_DIR = SCRIPT_DIR / "output"

BASE = "https://corpusapi.brawdata.com"
CATALOGUE_YEARS = range(2000, 2028)
CORPUS_ATTEMPTS = 3  # per request, for server/network errors (429s wait and retry without limit)
PROGRESS_EVERY = 100

CH_BASE = "https://api.company-information.service.gov.uk"
CH_KEY_GAP = 0.5  # seconds between uses of one key: CH allows 600 requests / 5 min per key
CH_429_PAUSE = 300  # a key that gets a 429 is rested for one full 5-minute window
CH_MAX_ATTEMPTS = 5  # per number, on top of 429 key rotations
CH_WORKERS = 1  # lookups at once. Keep at 1: on 2026-12-03, 8 at once (about 15 requests a second from
# one machine) got the whole machine refused (HTTP 403) by Companies House after ~3,200 lookups,
# even though every key was inside its own limit.
CH_MIN_GAP = 0.25  # seconds between any two lookups, whichever key is used (at most 4 a second)

NAME_SIMILARITY_HIGH = 0.85
KEYWORD_WINDOW = 100  # chars before a mention searched for a keyword
SNIPPET_HALF = 60  # snippet ~120 chars around the first mention
DROP_NAME_TOKENS = {"LIMITED", "LTD", "THE", "CIC", "COMPANY", "CLG"}
SUBSIDIARY_WORDS = {"TRADING", "ENTERPRISES", "SERVICES"}  # in company name only: likely a subsidiary
MATCH_TYPE = "companyid - accounts regex"
CONFIDENCE_ORDER = {"high": 0, "review": 1, "medium": 2, "low": 3}
REVIEW_TIERS = ("review", "medium")  # written to {jurisdiction}_review.csv
CONTEXT_ORDER = {"company": 0, "charity": 1, "other": 2, "none": 3}  # per-number aggregate: first present wins
MARKDOWN_NOISE_RE = re.compile(r"\*\*|~~")

_last_request = 0.0
_corpus_gap = 1.05  # seconds between corpus API requests; set from the jurisdiction settings in main()


# =====================================================================================
# Shared: API clients
# =====================================================================================
def get(path: str, key: str, raw: bool = False):
    """GET from the corpus API: paced, waits out 429s (Retry-After), retries server/network errors."""
    global _last_request
    req = urllib.request.Request(BASE + path, headers={"X-API-Key": key})
    errors = 0
    while True:
        wait = _corpus_gap - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(int(e.headers.get("Retry-After") or 10))
                continue
            if e.code < 500:
                raise
            errors += 1
            if errors >= CORPUS_ATTEMPTS:
                raise
        except (urllib.error.URLError, TimeoutError):
            errors += 1
            if errors >= CORPUS_ATTEMPTS:
                raise
        time.sleep(5 * errors)
    return data.decode("utf-8") if raw else json.loads(data)


def load_ch_keys(path: Path) -> list[str]:
    """Companies House keys from a .env line COH_API_KEYS=k1,k2,... or a one-key-per-line file."""
    lines = [s.strip() for s in path.read_text(encoding="utf-8").splitlines() if s.strip() and not s.startswith("#")]
    env = [s.split("=", 1)[1] for s in lines if s.startswith("COH_API_KEYS=")]
    raw = env[0] if env else ",".join(s for s in lines if "=" not in s)
    keys = [k.strip().strip("\"'") for k in raw.split(",") if k.strip().strip("\"'")]
    if not keys:
        raise SystemExit(f"no Companies House API keys found in {path}")
    return keys


def ch_get(number: str, keys: list[str], free_at: list[float], lock: threading.Lock | None = None) -> dict | None:
    """GET /company/{number} (basic auth: key as username, blank password); None on 404.

    Uses whichever key is free soonest, so keys rotate round-robin; free_at[i] is when key i may
    next be used (0.5s pacing, rested 5 min after a 429). 5xx/network errors back off and retry.
    The lock lets several lookups run at once while each key keeps its own pacing.
    """
    lock = lock or threading.Lock()
    errors = 0
    last: Exception = RuntimeError("no attempt made")
    for _ in range(CH_MAX_ATTEMPTS + 2 * len(keys)):
        with lock:
            i = min(range(len(keys)), key=free_at.__getitem__)
            start = max(free_at[i], time.monotonic())
            free_at[i] = start + CH_KEY_GAP
            for j in range(len(keys)):  # overall pacing across keys
                free_at[j] = max(free_at[j], start + CH_MIN_GAP)
        wait = start - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        auth = base64.b64encode(f"{keys[i]}:".encode()).decode()
        req = urllib.request.Request(f"{CH_BASE}/company/{number}",
                                     headers={"Authorization": f"Basic {auth}", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429:
                with lock:
                    free_at[i] = time.monotonic() + CH_429_PAUSE
                continue
            if e.code < 500:
                raise
            last = e
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
        errors += 1
        if errors >= CH_MAX_ATTEMPTS:
            raise last
        time.sleep(5 * errors)
    raise RuntimeError("rate limited (429) on every key repeatedly")


# =====================================================================================
# Shared: safe file writes (write to a temporary file, then swap it in)
# =====================================================================================
def write_text_atomic(path: Path, text: str) -> None:
    # the temporary name carries the thread id so parallel writers never share a file
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_csv_atomic(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


# =====================================================================================
# Shared: name / postcode cleaning, keyword context
# =====================================================================================
def normalise_name(name: str) -> str:
    """Uppercase, & -> AND, drop punctuation and legal-form/filler tokens, collapse spaces."""
    s = re.sub(r"[^A-Z0-9 ]", " ", str(name).upper().replace("&", " AND "))
    return " ".join(t for t in s.split() if t not in DROP_NAME_TOKENS)


def subsidiary_name(charity_name: str, company_name: str) -> bool:
    """True when the company name has a subsidiary word (e.g. "(TRADING)") that the charity name lacks."""
    company_words = SUBSIDIARY_WORDS & set(normalise_name(company_name).split())
    return bool(company_words - set(normalise_name(charity_name).split()))


def normalise_postcode(pc) -> str:
    return re.sub(r"\s", "", str(pc or "")).upper()


def mention_context(before: str, groups: tuple[tuple[str, tuple[str, ...]], ...]) -> str:
    """Label of whichever keyword ends closest to the number ('none' if no keyword).

    groups is ((label, keywords), ...); when two keywords end at the same place the earlier group wins.
    """
    best_end, ctx = -1, "none"
    for label, kws in groups:
        for k in kws:
            i = before.rfind(k)
            if i >= 0 and i + len(k) > best_end:
                best_end, ctx = i + len(k), label
    return ctx


def collect_mentions(clean: str, hits: list[tuple[str, int, int, object]], context_key: str,
                     merge: Callable[[object, object], object], default: object) -> list[dict]:
    """One dict per distinct number: mention count, snippet round the first mention, combined context."""
    found: dict[str, dict] = {}
    for number, start, end, ctx in hits:
        if number not in found:
            snippet = " ".join(clean[max(0, start - SNIPPET_HALF):end + SNIPPET_HALF].split())
            found[number] = {"number": number, "n_mentions": 0, context_key: default, "snippet": snippet}
        found[number]["n_mentions"] += 1
        found[number][context_key] = merge(found[number][context_key], ctx)
    return list(found.values())


def best_context(a, b):
    return min(a, b, key=CONTEXT_ORDER.__getitem__)


def parse_date(s) -> datetime | None:
    """Spine dates are dd/mm/yyyy, Companies House dates yyyy-mm-dd; None if blank or unreadable."""
    s = str(s or "").strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def date_flag(registered, removed, incorporated, dissolved) -> str:
    """Plain-language note when the company's dates do not overlap the charity's (information only)."""
    reg, rem, inc, dis = (parse_date(x) for x in (registered, removed, incorporated, dissolved))
    notes = []
    if dis is not None and reg is not None and dis < reg:
        notes.append("company dissolved before charity registered")
    if inc is not None and rem is not None and inc > rem:
        notes.append("company incorporated after charity removed")
    return "; ".join(notes)


# =====================================================================================
# Per-jurisdiction: Northern Ireland
# =====================================================================================
NI_KEYWORDS = ("company", "registered number", "registration number", "reg. no", "reg no",
               "limited by guarantee", "companies house")
# Modern NI form: "NI" (or OCR "Nl") + 5-6 digits; the C in "NIC101307" blocks charity numbers.
# 1-4 digit shorthand like "NI 4978" is deliberately skipped (too many false positives such as
# years, "NI 2025").
NI_RE = re.compile(r"(?<![A-Za-z0-9])N[Il]\s*[:.\-]?\s*(\d{5,6})(?!\d)")
# Old NI form: "R0" + 6 digits, optional single space after R (e.g. R0000304).
OLD_NI_RE = re.compile(r"(?<![A-Za-z0-9])R ?0(\d{6})(?!\d)")


def extract_ni(text: str) -> list[dict]:
    """One dict per distinct normalised NI company number; keyword_context = any keyword just before a mention."""
    clean = MARKDOWN_NOISE_RE.sub("  ", text)
    raw: list[tuple[str, int, int]] = []
    raw += [("NI" + m.group(1).zfill(6), m.start(), m.end()) for m in NI_RE.finditer(clean)]
    raw += [("R0" + m.group(1), m.start(), m.end()) for m in OLD_NI_RE.finditer(clean)]
    hits = [(n, s, e, any(k in clean[max(0, s - KEYWORD_WINDOW):s].lower() for k in NI_KEYWORDS))
            for n, s, e in sorted(raw, key=lambda h: h[1])]
    return collect_mentions(clean, hits, "keyword_context", lambda a, b: bool(a) | bool(b), False)


def own_number_ni(company_number: str, charity_number: str) -> bool:
    """True when the 'company number' is just the charity number with an NI/R0 prefix (e.g. NI110229 vs 110229)."""
    digits = re.sub(r"^(NI|R0)", "", str(company_number)).lstrip("0")
    return digits == str(charity_number).lstrip("0")


def confidence_ni(r) -> str:
    if not r.in_ch_register or r.linked_to_other_charity or r.folded_into or r.is_own_charity_number:
        return "low"
    specific = r.n_distinct_numbers_in_doc == 1 or r.keyword_context
    return tier_from_evidence(r, specific)


# =====================================================================================
# Per-jurisdiction: Scotland
# =====================================================================================
# Lower-case; the keyword ending closest before a number decides its context.
# "registration number" / "reg no" (in the NI list) are dropped: "Charity Registration Number"
# is common in Scottish accounts and would otherwise read as company context.
SC_KEYWORDS = ("company", "company number", "company no", "company registration", "registered in scotland",
               "registered number", "limited by guarantee", "companies house")
SC_CHARITY_KEYWORDS = ("charity", "charitable", "oscr", "scottish charity", "scio", "charity number",
                       "charity no", "registered charity")
SC_CONTEXT_GROUPS = (("company", SC_KEYWORDS), ("charity", SC_CHARITY_KEYWORDS))
SC_CHARITY_NUMBER_PREFIX = "SC0"  # every Scottish charity number starts SC0; most company numbers SC1-SC9
NON_COMPANY_TYPES = {"scottish-partnership", "limited-partnership"}  # CH types capped at medium
# "SC" + 6 characters of [0-9O] (OCR prints zero as letter O, e.g. "SCO00003"), not preceded by a
# letter/digit and not followed by a digit; at least one real digit required (see extract_sc).
SC_RE = re.compile(r"(?<![A-Za-z0-9])SC\s*[:.\-]?\s*([0-9O]{6})(?![0-9])")


def extract_sc(text: str) -> list[dict]:
    """One dict per distinct normalised SC number (company or charity); number_context company/charity/none."""
    clean = MARKDOWN_NOISE_RE.sub("  ", text)
    hits = []
    for m in SC_RE.finditer(clean):
        if not any(c.isdigit() for c in m.group(1)):
            continue
        number = "SC" + m.group(1).replace("O", "0")
        ctx = mention_context(clean[max(0, m.start() - KEYWORD_WINDOW):m.start()].lower(), SC_CONTEXT_GROUPS)
        if ctx == "charity" and not number.startswith(SC_CHARITY_NUMBER_PREFIX):
            ctx = "none"  # cannot be a charity number, so a charity word nearby says nothing
        hits.append((number, m.start(), m.end(), ctx))
    return collect_mentions(clean, hits, "number_context", best_context, "none")


def own_number_sc(company_number: str, charity_number: str) -> bool:
    """True when the 'company number' is the charity's own number (both "SC" + 6 digits)."""
    return str(company_number) == str(charity_number)


def add_columns_sc(df: pd.DataFrame, charity_numbers: set[str]) -> None:
    df["sc0_prefix"] = df["company_number"].str.startswith(SC_CHARITY_NUMBER_PREFIX)
    df["is_other_charity_number"] = [sc0 and n in charity_numbers and not own for n, own, sc0 in
                                     zip(df["company_number"], df["is_own_charity_number"], df["sc0_prefix"])]


def confidence_sc(r) -> str:
    if not r.in_ch_register or r.linked_to_other_charity or r.folded_into or r.is_own_charity_number:
        return "low"
    # charity-based rules apply only to SC0 numbers: anything else cannot be a charity number
    if r.sc0_prefix and (r.number_context == "charity"
                         or (r.is_other_charity_number and r.number_context != "company")):
        return "low"
    if r.ch_company_type in NON_COMPANY_TYPES:
        return "medium"
    # a lone SC0 number in Scottish accounts is usually the charity number, so it needs company context
    specific = r.number_context == "company" or not r.sc0_prefix
    return tier_from_evidence(r, specific)


# =====================================================================================
# Per-jurisdiction: England and Wales
# =====================================================================================
# English/Welsh company numbers are 8 bare digits, which also describes bank account numbers and
# much else in a set of accounts. So a mention only becomes a candidate when a company word is the
# nearest keyword in the 100 characters before it. Three kinds of keyword compete; ties go to the
# earlier group, so "charity registration number 1143702" reads as charity, not company.
CHC_COMPANY_KEYWORDS = ("company", "company number", "company no", "company registration", "company reg",
                        "registered number", "registered in england", "limited by guarantee", "companies house")
CHC_CHARITY_KEYWORDS = ("charity", "charitable", "charity commission", "charity number", "charity no",
                        "registered charity", "charity registered number", "charity registration number",
                        "charity reg")
CHC_OTHER_KEYWORDS = ("account number", "account no", "a/c", "sort code", "iban", "vat", "telephone", "tel:",
                      "tel.", "tel no", "phone", "fax", "hmrc", "paye", "utr", "membership no", "firm number")
CHC_GROUPS_ALL = (("charity", CHC_CHARITY_KEYWORDS), ("other", CHC_OTHER_KEYWORDS),
                  ("company", CHC_COMPANY_KEYWORDS))
# a number written with all 8 digits or a company prefix cannot be a CCEW charity number (6-7 digits),
# so charity words near it are ignored
CHC_GROUPS_NO_CHARITY = CHC_GROUPS_ALL[1:]
# 6-8 bare digits, not part of a longer number, a decimal, a thousands-separated figure or a
# space-separated run of digits (phone numbers). 6-7 digits = leading zeros dropped; padded to 8.
CHC_DIGITS_RE = re.compile(r"(?<![A-Za-z0-9£$])(?<!\d[,. ])(\d{6,8})(?![0-9A-Za-z])(?![,.]\d)")
# Scottish, Northern Irish and LLP forms: SC / NI / OC + 6 digits.
CHC_PREFIX_RE = re.compile(r"(?<![A-Za-z0-9])(SC|NI|OC)\s*[:.\-]?\s*(\d{6})(?!\d)")
CHC_NON_COMPANY_TYPES = NON_COMPANY_TYPES | {"llp"}  # a charity is never itself a partnership
# in the company name only: a corporate trustee / nominee company is a separate body from the trust it
# serves (e.g. "HOLLYBANK TRUSTEES LIMITED" for Hollybank Trust), so a would-be high goes to review
CHC_TRUSTEE_WORDS = {"TRUSTEE", "TRUSTEES", "NOMINEE", "NOMINEES"}


def extract_chc(text: str) -> list[dict]:
    """One dict per distinct number that has a company word as the nearest keyword before a mention."""
    clean = MARKDOWN_NOISE_RE.sub("  ", text)
    raw: list[tuple[str, int, int, bool]] = []  # (number, start, end, could be a charity number)
    prefixed_spans = []
    for m in CHC_PREFIX_RE.finditer(clean):
        number = m.group(1) + m.group(2)
        raw.append((number, m.start(), m.end(), number.startswith(SC_CHARITY_NUMBER_PREFIX)))
        prefixed_spans.append((m.start(), m.end()))
    for m in CHC_DIGITS_RE.finditer(clean):
        if any(s <= m.start() < e for s, e in prefixed_spans):
            continue  # the digits of "SC 123456" are not a number in their own right
        raw.append((m.group(1).zfill(8), m.start(), m.end(), len(m.group(1)) < 8))
    hits = []
    for number, start, end, maybe_charity in sorted(raw, key=lambda h: h[1]):
        before = clean[max(0, start - KEYWORD_WINDOW):start].lower()
        ctx = mention_context(before, CHC_GROUPS_ALL if maybe_charity else CHC_GROUPS_NO_CHARITY)
        if ctx == "company":
            hits.append((number, start, end, ctx))
    return collect_mentions(clean, hits, "number_context", best_context, "none")


def own_number_chc(company_number: str, charity_number: str) -> bool:
    """True when the 'company number' is the charity's own number with leading zeros (01143702 vs 1143702)."""
    return str(company_number).lstrip("0") == str(charity_number).lstrip("0")


def confidence_chc(r) -> str:
    if not r.in_ch_register or r.linked_to_other_charity or r.folded_into or r.is_own_charity_number:
        return "low"
    if r.ch_company_type in CHC_NON_COMPANY_TYPES:
        return "medium"
    tier = tier_from_evidence(r, r.number_context == "company")
    if tier == "high" and (CHC_TRUSTEE_WORDS & set(normalise_name(r.ch_company_name).split())
                           ) - set(normalise_name(r.charity_name).split()):
        return "review"
    return tier


# =====================================================================================
# Per-jurisdiction settings
# =====================================================================================
@dataclass(frozen=True)
class Settings:
    code: str                    # ni / sc / chc: also the output file prefix
    label: str                   # for messages
    uid_prefix: str              # Spine uid prefix; the charity number is what follows it
    link_source: str             # orgA_source of this register's rows in TSCS_spine.matches.csv
    corpus_jurisdiction: str     # jurisdiction code in the corpus (doc_id prefix)
    work_dir: Path               # default folder for documents and caches
    doc_source: str              # "api_catalogue" / "local_folder" / "local_corpus_plus_api"
    corpus_gap: float            # seconds between corpus API requests
    context_column: str          # name of the context column produced by `extract`
    extract: Callable[[str], list[dict]]
    own_number: Callable[[str, str], bool]
    lookup_own_number: bool      # look the charity's own number up on Companies House?
    confidence: Callable[[object], str]
    add_columns: Callable[[pd.DataFrame, set[str]], None] | None = None
    id_in_source: Callable[[str], str] = str  # charity number -> orgA_id_in_source form


JURISDICTIONS = {
    "ni": Settings(
        code="ni", label="NI", uid_prefix="GB-NIC-", link_source="ccni", corpus_jurisdiction="GB-NIC",
        work_dir=SCRIPT_DIR.parent / "ni-company-numbers" / "work", doc_source="api_catalogue",
        corpus_gap=1.05, context_column="keyword_context", extract=extract_ni, own_number=own_number_ni,
        lookup_own_number=True, confidence=confidence_ni),
    "sc": Settings(
        code="sc", label="Scottish", uid_prefix="GB-SC-", link_source="OSCR", corpus_jurisdiction="GB-SC",
        work_dir=SCRIPT_DIR.parent / "sc-company-numbers" / "work", doc_source="local_folder",
        corpus_gap=1.05, context_column="number_context", extract=extract_sc, own_number=own_number_sc,
        lookup_own_number=False, confidence=confidence_sc, add_columns=add_columns_sc),
    "chc": Settings(
        code="chc", label="English/Welsh", uid_prefix="GB-CHC-", link_source="ccew",
        corpus_jurisdiction="GB-CHC", work_dir=SCRIPT_DIR / "work", doc_source="local_corpus_plus_api",
        corpus_gap=0.55,  # under 120 requests a minute
        context_column="number_context", extract=extract_chc, own_number=own_number_chc,
        lookup_own_number=False, confidence=confidence_chc,
        id_in_source=lambda n: f"{n}-0"),  # the release writes CCEW main records as "{number}-0"
}


# =====================================================================================
# Shared: Spine release
# =====================================================================================
def load_charity_ch_links(cfg: Settings, release_dir: Path) -> pd.DataFrame:
    """This register's existing charity-to-company links in the release."""
    m = pd.read_csv(release_dir / "TSCS_spine.matches.csv", dtype=str, keep_default_na=False)
    m = m[(m["orgA_source"] == cfg.link_source) & (m["orgB_source"] == "CH")].copy()
    m["orgB_id_in_source"] = m["orgB_id_in_source"].str.strip().str.upper()
    return m


def load_charity_numbers(cfg: Settings, release_dir: Path) -> set[str]:
    """Every charity number of this register on the Spine, linked or not."""
    uid = pd.read_csv(release_dir / "TSCS_spine.spine.csv", dtype=str, keep_default_na=False, usecols=["uid"])["uid"]
    return set(uid[uid.str.startswith(cfg.uid_prefix)].str[len(cfg.uid_prefix):])


def load_targets(cfg: Settings, release_dir: Path, links: pd.DataFrame) -> pd.DataFrame:
    """This register's charities on the Spine with no charity-to-company link."""
    spine = pd.read_csv(release_dir / "TSCS_spine.spine.csv", dtype=str, keep_default_na=False,
                        usecols=["uid", "organisationname", "postcode", "registerdate", "removeddate"])
    t = spine[spine["uid"].str.startswith(cfg.uid_prefix) & ~spine["uid"].isin(set(links["orgA_uid"]))].copy()
    t["charity_number"] = t["uid"].str[len(cfg.uid_prefix):]
    return t[["uid", "charity_number", "organisationname", "postcode", "removeddate", "registerdate"]]


def spine_presence(release_dir: Path) -> tuple[set[str], dict[str, set[str]]]:
    """(company numbers with their own Spine row, company number -> Spine org uids it is folded into).

    supplementary.csv carries only each record's own uid (id_in_source is blank), so the absorbing
    organisation comes from matches.csv: orgA_uid (always a Spine row) absorbs the orgB_uid company.
    """
    spine = pd.read_csv(release_dir / "TSCS_spine.spine.csv", dtype=str, keep_default_na=False,
                        usecols=["uid"])["uid"]
    own = set(spine[spine.str.startswith("GB-COH-")].str[len("GB-COH-"):])
    m = pd.read_csv(release_dir / "TSCS_spine.matches.csv", dtype=str, keep_default_na=False,
                    usecols=["orgA_uid", "orgB_uid"])
    m = m[m["orgB_uid"].str.startswith("GB-COH-") & (m["orgA_uid"] != m["orgB_uid"])]
    folded = m.groupby(m["orgB_uid"].str[len("GB-COH-"):])["orgA_uid"].agg(set).to_dict()
    return own, folded


# =====================================================================================
# Shared: documents (the latest accounts per charity)
# =====================================================================================
def load_api_catalogue(cfg: Settings, key: str, work_dir: Path) -> pd.DataFrame:
    """The corpus API's list of every document for this register, cached to work/catalogue_<register>.csv."""
    path = work_dir / f"catalogue_{cfg.corpus_jurisdiction.lower().replace('-', '_')}.csv"
    if path.exists():
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    rows: list[dict] = []
    for y in CATALOGUE_YEARS:
        rows += get(f"/catalogue/year/{y}?jurisdiction={cfg.corpus_jurisdiction}", key)["accounts"]
    cols = ["doc_id", "jurisdiction", "charity_number", "year_end_date", "file_size"]
    cat = pd.DataFrame(rows).reindex(columns=cols).astype(str)
    # charity number taken from doc_id ("GB-NIC/101307/2025-03-31") so it matches the Spine's form
    cat["charity_number"] = cat["doc_id"].str.split("/").str[1]
    write_csv_atomic(cat, path)
    return cat


def load_folder_catalogue(cfg: Settings, work_dir: Path) -> pd.DataFrame:
    """Catalogue of work/docs/, from file names {charity_number}_{year_end_date}.md (e.g. SC000003_2025-07-31)."""
    rows = [p.stem.split("_", 1) for p in (work_dir / "docs").glob("*.md")]
    cat = pd.DataFrame(rows, columns=["charity_number", "year_end_date"])
    cat["doc_id"] = cfg.corpus_jurisdiction + "/" + cat["charity_number"] + "/" + cat["year_end_date"]
    return cat


def load_corpus_index(cfg: Settings, corpus_root: Path) -> pd.DataFrame:
    """This register's rows of the local corpus index, with the full path of each file."""
    idx = pd.read_csv(corpus_root / "corpus_index.csv", dtype=str, keep_default_na=False,
                      usecols=["file_path", "jurisdiction", "charity_number", "year_end_date"])
    idx = idx[idx["jurisdiction"] == cfg.corpus_jurisdiction].copy()
    idx["doc_id"] = cfg.corpus_jurisdiction + "/" + idx["charity_number"] + "/" + idx["year_end_date"]
    idx["doc_file"] = str(corpus_root) + os.sep + idx["file_path"].str.replace("/", os.sep, regex=False)
    return idx[["charity_number", "year_end_date", "doc_id", "doc_file"]]


def latest_docs(catalogue: pd.DataFrame, targets: pd.DataFrame) -> pd.DataFrame:
    """Most recent accounts per charity, inner-joined to targets."""
    keep = [c for c in ("charity_number", "doc_id", "year_end_date", "doc_file") if c in catalogue.columns]
    latest = (catalogue.sort_values(["charity_number", "year_end_date"])
              .drop_duplicates("charity_number", keep="last")[keep])
    return targets.merge(latest, on="charity_number", how="inner")


def flat_doc_path(work_dir: Path, charity_number: str, year_end_date: str) -> str:
    return str(work_dir / "docs" / f"{charity_number}_{year_end_date}.md")


def fetch_docs(docs: pd.DataFrame, key: str, work_dir: Path) -> tuple[int, int]:
    """Fetch each listed document's text to its doc_file (resumable). Returns (fetched_this_run, failures)."""
    (work_dir / "docs").mkdir(parents=True, exist_ok=True)
    failures: list[dict] = []
    fetched = 0
    for i, r in enumerate(docs.itertuples(index=False), 1):
        path = Path(r.doc_file)
        if not path.exists():
            try:
                write_text_atomic(path, get(f"/accounts/{r.doc_id}?format=raw", key, raw=True))
                fetched += 1
            except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError) as e:
                failures.append({"doc_id": r.doc_id, "error": f"{type(e).__name__}: {e}"})
        if i % PROGRESS_EVERY == 0:
            print(f"  docs {i:,}/{len(docs):,} (new {fetched:,}, failed {len(failures):,})", flush=True)
    write_csv_atomic(pd.DataFrame(failures, columns=["doc_id", "error"]), work_dir / "fetch_failures.csv")
    return fetched, len(failures)


def downloaded_catalogue(cfg: Settings, folder: Path) -> pd.DataFrame:
    """Documents already downloaded to work/docs/<register>/, named <register>-<number>-<year end>.md."""
    rows = []
    for p in folder.glob(f"{cfg.corpus_jurisdiction}-*.md"):
        number, year_end = p.stem[len(cfg.corpus_jurisdiction) + 1:].split("-", 1)
        rows.append({"charity_number": number, "year_end_date": year_end,
                     "doc_id": f"{cfg.corpus_jurisdiction}/{number}/{year_end}", "doc_file": str(p)})
    return pd.DataFrame(rows, columns=["charity_number", "year_end_date", "doc_id", "doc_file"])


def download_latest(cfg: Settings, wanted: dict[str, str], key: str, work_dir: Path) -> tuple[int, int]:
    """Download the corpus API's latest accounts for each charity in wanted ({charity number: year end}).

    The year end comes from the API's yearly catalogue. If the API no longer has that document (404),
    the charity's own list of accounts is asked for and its last entry downloaded instead.
    Resumable: a charity whose file for that year end (or a later one) is already in
    work/docs/<register>/ is skipped; failures are listed in work/fetch_failures.csv and retried on
    the next run. Returns (downloaded, failures).
    """
    folder = work_dir / "docs" / cfg.corpus_jurisdiction
    folder.mkdir(parents=True, exist_ok=True)
    have = downloaded_catalogue(cfg, folder).groupby("charity_number")["year_end_date"].max().to_dict()
    todo = [(n, y) for n, y in wanted.items() if have.get(n, "") < y]
    print(f"  to download: {len(todo):,} (already downloaded: {len(wanted) - len(todo):,})", flush=True)
    failures: list[dict] = []
    fetched = 0
    for i, (n, year_end) in enumerate(todo, 1):
        try:
            try:
                text = get(f"/accounts/{cfg.corpus_jurisdiction}/{n}/{year_end}?format=raw", key, raw=True)
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                accounts = get(f"/catalogue/charity/{cfg.corpus_jurisdiction}/{n}", key)["accounts"]
                year_end = max(a["year_end_date"] for a in accounts)  # the last entry
                text = get(f"/accounts/{cfg.corpus_jurisdiction}/{n}/{year_end}?format=raw", key, raw=True)
            write_text_atomic(folder / f"{cfg.corpus_jurisdiction}-{n}-{year_end}.md", text)
            fetched += 1
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, KeyError, ValueError) as e:
            failures.append({"doc_id": f"{cfg.corpus_jurisdiction}/{n}", "error": f"{type(e).__name__}: {e}"})
        if i % PROGRESS_EVERY == 0:
            print(f"  downloads {i:,}/{len(todo):,} (new {fetched:,}, failed {len(failures):,})", flush=True)
    write_csv_atomic(pd.DataFrame(failures, columns=["doc_id", "error"]), work_dir / "fetch_failures.csv")
    return fetched, len(failures)


def api_newer_than_local(api_latest: pd.DataFrame, local_latest: pd.DataFrame) -> dict[str, str]:
    """{charity number: API year end} where the API's latest accounts are newer than the latest local
    ones, or there are no local ones. Both inputs have one row per charity (the output of latest_docs)."""
    local_year = dict(zip(local_latest["charity_number"], local_latest["year_end_date"]))
    return {n: y for n, y in zip(api_latest["charity_number"], api_latest["year_end_date"])
            if y > local_year.get(n, "")}


def newest_per_charity(local: pd.DataFrame, downloaded: pd.DataFrame) -> pd.DataFrame:
    """One document per charity: the later year end of the local and the downloaded one (a tie goes to
    the local copy). doc_origin records which was used."""
    both = pd.concat([local.assign(doc_origin="local corpus"), downloaded.assign(doc_origin="corpus API")],
                     ignore_index=True)
    # stable sort: for equal year ends the local row (first in `both`) stays first and is the one kept
    both = both.sort_values("year_end_date", ascending=False, kind="stable")
    return both.drop_duplicates("charity_number", keep="first").sort_index().reset_index(drop=True)


def gather_docs(cfg: Settings, targets: pd.DataFrame, a: argparse.Namespace) -> tuple[pd.DataFrame, dict]:
    """The latest accounts document for each target that has one, with its file path (doc_file).

    Returns (documents, counts for the run summary). --limit is applied before anything is downloaded.
    """
    info: dict = {}
    if cfg.doc_source == "api_catalogue":  # NI: catalogue and documents from the corpus API
        key = json.loads(a.api_keys.read_text())["prod"]  # never printed or logged
        docs = latest_docs(load_api_catalogue(cfg, key, a.work_dir), targets)
        info["targets_with_doc"] = len(docs)
        docs = docs.head(a.limit) if a.limit else docs
        docs["doc_file"] = [flat_doc_path(a.work_dir, c, y) for c, y in zip(docs["charity_number"], docs["year_end_date"])]
        info["docs_fetched_this_run"], info["fetch_failures"] = fetch_docs(docs, key, a.work_dir)
        info["docs_fetched"] = sum(Path(p).exists() for p in docs["doc_file"])
    elif cfg.doc_source == "local_folder":  # SC: only the files already in work/docs/
        catalogue = load_folder_catalogue(cfg, a.work_dir)
        docs = latest_docs(catalogue, targets)
        info["targets_with_doc"] = len(docs)
        info["cached_docs"] = len(catalogue)
        docs = docs.head(a.limit) if a.limit else docs
        docs["doc_file"] = [flat_doc_path(a.work_dir, c, y) for c, y in zip(docs["charity_number"], docs["year_end_date"])]
    else:  # CHC: the latest accounts across the local corpus copy and the corpus API
        local = latest_docs(load_corpus_index(cfg, a.corpus_root), targets)
        info["targets_with_local_doc"] = len(local)
        folder = a.work_dir / "docs" / cfg.corpus_jurisdiction
        if not a.no_download and not a.limit:  # a trial run (--limit) downloads nothing
            key = json.loads(a.api_keys.read_text())["prod"]  # never printed or logged
            # one request per year lists every document the API holds (cached; delete
            # work/catalogue_gb_chc.csv to refresh), which saves asking about each charity separately
            api_latest = latest_docs(load_api_catalogue(cfg, key, a.work_dir), targets)
            wanted = api_newer_than_local(api_latest, local)
            has_local = set(local["charity_number"])
            info["targets_without_local_doc_on_api"] = sum(n not in has_local for n in wanted)
            info["targets_with_newer_doc_on_api"] = sum(n in has_local for n in wanted)
            print(f"targets whose latest accounts are on the corpus API only: {len(wanted):,} "
                  f"(no local document: {info['targets_without_local_doc_on_api']:,}; "
                  f"local document is older: {info['targets_with_newer_doc_on_api']:,})", flush=True)
            info["docs_fetched_this_run"], info["fetch_failures"] = download_latest(cfg, wanted, key, a.work_dir)
        downloaded = latest_docs(downloaded_catalogue(cfg, folder), targets) if folder.exists() else local.head(0)
        docs = newest_per_charity(local, downloaded)
        info["targets_with_doc"] = len(docs)
        info["targets_with_downloaded_doc"] = int((docs["doc_origin"] == "corpus API").sum())
        info["targets_using_local_doc"] = int((docs["doc_origin"] == "local corpus").sum())
        docs = docs.head(a.limit) if a.limit else docs
    return docs, info


# =====================================================================================
# Shared: extraction, Companies House lookup, scoring
# =====================================================================================
def extract_all(cfg: Settings, docs: pd.DataFrame) -> pd.DataFrame:
    """One row per (charity, distinct number) across all documents."""
    rows: list[dict] = []
    for i, r in enumerate(docs.itertuples(index=False), 1):
        path = Path(r.doc_file)
        if not path.exists():
            continue
        found = cfg.extract(path.read_text(encoding="utf-8", errors="replace"))
        for f in found:
            rows.append({"uid": r.uid, "charity_number": r.charity_number, "charity_name": r.organisationname,
                         "charity_postcode": r.postcode, "charity_removeddate": r.removeddate,
                         "doc_id": r.doc_id, "year_end_date": r.year_end_date, "company_number": f["number"],
                         "n_mentions": f["n_mentions"], cfg.context_column: f[cfg.context_column],
                         "n_distinct_numbers_in_doc": len(found), "snippet": f["snippet"],
                         "charity_registerdate": r.registerdate})
        if i % 5000 == 0:
            print(f"  read {i:,}/{len(docs):,} documents ({len(rows):,} candidate rows)", flush=True)
    cols = ["uid", "charity_number", "charity_name", "charity_postcode", "charity_removeddate", "doc_id",
            "year_end_date", "company_number", "n_mentions", cfg.context_column, "n_distinct_numbers_in_doc",
            "snippet", "charity_registerdate"]
    return pd.DataFrame(rows, columns=cols)


def lookup_companies_house(numbers: set[str], keys: list[str], work_dir: Path) -> tuple[pd.DataFrame, int, int]:
    """Company profile for every candidate number via the CH API, cached to work/ch_profiles/.

    Resumable: cached numbers (including 404s, cached as _not_found) are never re-requested.
    Returns (register details for numbers found, lookups made this run, failures).
    """
    cache = work_dir / "ch_profiles"
    cache.mkdir(parents=True, exist_ok=True)
    todo = sorted(n for n in numbers if not (cache / f"{n}.json").exists())
    free_at = [0.0] * len(keys)
    lock = threading.Lock()
    failures: list[dict] = []
    done = [0, 0]  # attempted, fetched
    refused = threading.Event()  # set on HTTP 403: Companies House is refusing this machine, so stop asking

    def one(n: str) -> None:
        try:
            if refused.is_set():
                raise RuntimeError("not requested: Companies House refused an earlier lookup (HTTP 403)")
            profile = ch_get(n, keys, free_at, lock) or {"_not_found": True, "company_number": n}
            write_text_atomic(cache / f"{n}.json", json.dumps(profile))
            ok = True
        except urllib.error.HTTPError as e:
            ok = False
            error = f"{type(e).__name__}: {e}"
            if e.code == 403:
                refused.set()
                print("  Companies House refused a lookup (HTTP 403); remaining lookups skipped - re-run later", flush=True)
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError, ValueError) as e:
            ok = False
            error = f"{type(e).__name__}: {e}"
        with lock:
            done[0] += 1
            if ok:
                done[1] += 1
            else:
                failures.append({"company_number": n, "error": error})
            if done[0] % (PROGRESS_EVERY * 10 if len(todo) > 5000 else PROGRESS_EVERY) == 0:
                print(f"  CH lookups {done[0]:,}/{len(todo):,} (new {done[1]:,}, failed {len(failures):,})", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, min(CH_WORKERS, len(keys)))) as pool:
        list(pool.map(one, todo))
    fetched = done[1]
    failures.sort(key=lambda f: f["company_number"])
    write_csv_atomic(pd.DataFrame(failures, columns=["company_number", "error"]), work_dir / "ch_lookup_failures.csv")

    cols = ["ch_company_name", "company_number", "ch_status", "ch_incorporation_date", "ch_dissolution_date",
            "ch_postcode", "ch_address", "ch_company_type"]
    address_keys = ("address_line_1", "address_line_2", "locality", "region", "postal_code")
    rows: list[dict] = []
    for n in sorted(numbers):
        path = cache / f"{n}.json"
        if not path.exists():
            continue
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("_not_found"):
            continue
        office = d.get("registered_office_address") or {}
        rows.append({"ch_company_name": d.get("company_name", ""), "company_number": n,
                     "ch_status": d.get("company_status", ""), "ch_incorporation_date": d.get("date_of_creation", ""),
                     "ch_dissolution_date": d.get("date_of_cessation", ""),
                     "ch_postcode": office.get("postal_code", ""),
                     "ch_address": ", ".join(str(office.get(k) or "").strip() for k in address_keys
                                             if str(office.get(k) or "").strip()),
                     "ch_company_type": d.get("type", "")})
    return pd.DataFrame(rows, columns=cols), fetched, len(failures)


def tier_from_evidence(r, specific: bool) -> str:
    """high / review / medium for a number that is on the register and not ruled out (same for all registers)."""
    if specific and r.name_similarity >= NAME_SIMILARITY_HIGH:
        return "review" if r.subsidiary_name else "high"  # e.g. "X (TRADING) LIMITED" for charity X
    if specific and r.postcode_match:
        return "review"  # postcode only: renames/abbreviations, but also subsidiaries/corporate trustees
    return "medium"


def score(cfg: Settings, cands: pd.DataFrame, ch: pd.DataFrame, links: pd.DataFrame,
          own_rows: set[str], folded: dict[str, set[str]], charity_numbers: set[str] | None = None) -> pd.DataFrame:
    """Join register details, compute name/postcode/other-link/Spine evidence and confidence."""
    already_linked = links.groupby("orgB_id_in_source")["orgA_uid"].agg(set).to_dict()
    df = cands.merge(ch, on="company_number", how="left")
    df["is_own_charity_number"] = [cfg.own_number(n, c) for n, c in zip(df["company_number"], df["charity_number"])]
    if cfg.add_columns:
        cfg.add_columns(df, charity_numbers or set())
    df["in_ch_register"] = df["company_number"].isin(set(ch["company_number"]))
    df["name_similarity"] = [round(difflib.SequenceMatcher(None, normalise_name(a), normalise_name(b)).ratio(), 3)
                             if reg else 0.0 for a, b, reg in zip(df["charity_name"], df["ch_company_name"].fillna(""),
                                                                   df["in_ch_register"])]
    df["subsidiary_name"] = [bool(reg) and subsidiary_name(a, b) for a, b, reg in
                             zip(df["charity_name"], df["ch_company_name"].fillna(""), df["in_ch_register"])]
    df["postcode_match"] = [bool(normalise_postcode(a)) and normalise_postcode(a) == normalise_postcode(b)
                            for a, b in zip(df["charity_postcode"], df["ch_postcode"].fillna(""))]
    df["linked_to_other_charity"] = [",".join(sorted(already_linked.get(n, set()) - {u}))
                                     for n, u in zip(df["company_number"], df["uid"])]
    df["company_spine_row"] = df["company_number"].isin(own_rows)
    df["folded_into"] = [",".join(sorted(folded.get(n, set()) - {u}))
                         for n, u in zip(df["company_number"], df["uid"])]
    df["implication"] = ["dedup: company has own Spine row" if own
                         else "conflict: folded into other Spine org" if fold
                         else "enrich: company not on Spine" if reg else ""
                         for own, fold, reg in zip(df["company_spine_row"], df["folded_into"], df["in_ch_register"])]

    df["confidence"] = [cfg.confidence(r) for r in df.itertuples(index=False)]
    n_high = df[df["confidence"] == "high"].groupby("uid")["uid"].transform("size")
    df.loc[n_high[n_high > 1].index, "confidence"] = "medium"  # ambiguous: >1 high number for one charity
    # information only (does not change the tier): do the company's dates overlap the charity's?
    blank = pd.Series("", index=df.index)
    df["date_flag"] = [date_flag(*x) for x in zip(
        df.get("charity_registerdate", blank), df.get("charity_removeddate", blank),
        df.get("ch_incorporation_date", blank).fillna(""), df.get("ch_dissolution_date", blank).fillna(""))]
    df = df.sort_values(["confidence", "uid"], key=lambda s: s.map(CONFIDENCE_ORDER) if s.name == "confidence" else s)
    return df.reset_index(drop=True)


def to_matches_schema(cfg: Settings, scored: pd.DataFrame, legacy: bool = False) -> pd.DataFrame:
    """High-confidence rows in TSCS_spine.matches.csv layout, plus plain charity and company numbers.

    legacy=True gives the original 8 columns only, with the bare charity number as orgA_id_in_source.
    """
    h = scored[scored["confidence"] == "high"]
    id_in_source = h["charity_number"] if legacy else h["charity_number"].map(cfg.id_in_source)
    m = pd.DataFrame({"uid": h["uid"], "orgA_id_in_source": id_in_source, "orgA_source": cfg.link_source,
                      "orgA_uid": h["uid"], "orgB_id_in_source": h["company_number"], "orgB_source": "CH",
                      "orgB_uid": "GB-COH-" + h["company_number"], "match_type": MATCH_TYPE})
    if not legacy:
        m["charity_number"] = h["charity_number"]
        m["company_number"] = h["company_number"]
    return m


# =====================================================================================
# Main
# =====================================================================================
def main() -> None:
    ap = argparse.ArgumentParser(description="Find company numbers in unlinked charities' latest accounts.")
    ap.add_argument("--jurisdiction", required=True, choices=sorted(JURISDICTIONS))
    ap.add_argument("--release-dir", type=Path, default=RELEASE_DIR, help="folder with TSCS_spine.spine/matches.csv")
    ap.add_argument("--ch-keys", type=Path, default=CH_KEYS, help="Companies House API keys file")
    ap.add_argument("--api-keys", type=Path, default=API_KEYS, help="corpus API keys file (ni, chc)")
    ap.add_argument("--corpus-root", type=Path, default=CORPUS_ROOT, help="local corpus copy (chc)")
    ap.add_argument("--work-dir", type=Path, default=None, help="documents and caches (default depends on jurisdiction)")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--suffix", default="", help="added to output file names, e.g. _v132")
    ap.add_argument("--limit", type=int, default=None, help="process only the first N targets with a document")
    ap.add_argument("--no-download", action="store_true", help="chc: use only documents already on disk")
    ap.add_argument("--legacy-matches", action="store_true",
                    help="write the matches file with the original 8 columns only (for comparing with old runs)")
    a = ap.parse_args()
    cfg = JURISDICTIONS[a.jurisdiction]
    a.work_dir = a.work_dir or cfg.work_dir
    a.work_dir.mkdir(parents=True, exist_ok=True)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    global _corpus_gap
    _corpus_gap = cfg.corpus_gap
    ch_keys = load_ch_keys(a.ch_keys)  # never printed or logged
    timings: dict[str, float] = {}
    t0 = time.monotonic()

    def lap(step: str) -> None:
        nonlocal t0
        timings[step] = round(time.monotonic() - t0, 1)
        t0 = time.monotonic()

    links = load_charity_ch_links(cfg, a.release_dir)
    targets = load_targets(cfg, a.release_dir, links)
    print(f"targets ({cfg.label} charities with no company link): {len(targets):,}", flush=True)
    lap("load_targets_s")
    docs, doc_info = gather_docs(cfg, targets, a)
    n_with_doc = doc_info.pop("targets_with_doc")
    print(f"targets with a document: {n_with_doc:,}; processing {len(docs):,}", flush=True)
    lap("documents_s")

    cands = extract_all(cfg, docs)
    lap("extract_s")
    # where set, the charity's own number is never its company number, so it is not looked up
    lookup = {n for n, c in zip(cands["company_number"], cands["charity_number"])
              if cfg.lookup_own_number or not cfg.own_number(n, c)}
    print(f"candidate rows: {len(cands):,}; looking up {len(lookup):,} numbers on Companies House "
          f"({len(ch_keys)} keys)...", flush=True)
    ch, ch_fetched, ch_failed = lookup_companies_house(lookup, ch_keys, a.work_dir)
    lap("companies_house_s")
    scored = score(cfg, cands, ch, links, *spine_presence(a.release_dir), load_charity_numbers(cfg, a.release_dir))
    matches = to_matches_schema(cfg, scored, legacy=a.legacy_matches)
    lap("score_s")

    stem = f"{cfg.code}_company_number"
    write_csv_atomic(scored, a.out_dir / f"{stem}_candidates{a.suffix}.csv")
    write_csv_atomic(matches, a.out_dir / f"{stem}_matches{a.suffix}.csv")
    write_csv_atomic(scored[scored["confidence"].isin(REVIEW_TIERS)], a.out_dir / f"{cfg.code}_review{a.suffix}.csv")
    summary = {
        "jurisdiction": cfg.code,
        "release_dir": str(a.release_dir),
        "targets": len(targets),
        "targets_with_doc": n_with_doc,
        "targets_without_doc": len(targets) - n_with_doc,
        "processed": len(docs),
        **doc_info,
        "docs_with_any_number": int(cands["uid"].nunique()),
        "candidate_rows": len(scored),
        "ch_lookups_this_run": ch_fetched,
        "ch_lookup_failures": ch_failed,
        "in_register": int(scored["in_ch_register"].sum()),
        "by_confidence": {c: int((scored["confidence"] == c).sum()) for c in CONFIDENCE_ORDER},
        **{f"{c}_by_implication": {k: int(v) for k, v in
                                   scored.loc[scored["confidence"] == c, "implication"].value_counts().items()}
           for c in ("high", "review", "medium")},
        "charities_with_high": int(matches["uid"].nunique()),
        "high_with_date_flag": int(((scored["confidence"] == "high") & (scored["date_flag"] != "")).sum()),
        "timings": timings,
    }
    write_text_atomic(a.out_dir / f"{cfg.code}_run_summary{a.suffix}.json", json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
