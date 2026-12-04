"""
Add cso_type and cso_subtype fields to the TSCS Spine dataset.

This is the final post-processing step of the spine build: it takes the
built spine CSV plus the SIC codes lookup and appends the two
classification columns documented in the Organisation Register guidance.
Classification logic was ported from dcms-report/dcms-report-v3.R (Step 2).
The July 2026 review found that the earlier vectorised implementation allowed
later rules to overwrite earlier rules even though the documented method is
first-match-wins. The corrected implementation below enforces that priority;
its one-off subtype delta is therefore a deliberate methodology correction,
not an attempt to reproduce the affected v1.0 subtype values.

Do not reorder the subtype rules: classification uses sequential masking
(first matching rule wins), so rule order is part of the method.

Which registers count: a main record stands for a group of linked records -
itself plus every record the matches file links to it (the rows whose ``uid``
is the main record's uid). The register tests below look at the registers of
the WHOLE group, not only the main record's own ``source_register``. Before
December 2026 only the main record's own register was used, so a Companies
House main record that had absorbed a co-operative, a registered society or
a registered housing provider was typed "Other" (and could then be subtyped
Dormant or Property Management and withheld from publication).

cso_type (4 categories, first match wins):
  - CIC: any org flagged is_cic == True
  - Charity: any record in the group is from CCEW, OSCR, or CCNI
  - Co-operative / Mutual: any record in the group is from Co-operatives or
    the Mutuals Public Register
  - Other: everything else

cso_subtype (15 categories):
  - Charity, CIC, Co-operative / Mutual pass through unchanged.
  - "Other" is disaggregated using SIC codes + name patterns into:
    Housing Association, Dormant Company, Property Management Company,
    Education Institution, Sports Club, Religious Organisation,
    Arts Organisation, Health Organisation, Social Services Organisation,
    Professional / Trade Body, Membership Organisation,
    Other Company Limited By Guarantee (residual).
"""

import os
from typing import Dict, FrozenSet, Optional

import numpy as np
import pandas as pd

from spine.release_io import (
    read_matches,
    read_sic,
    read_spine_for_classification,
    write_spine,
)

CHARITY_REGISTERS = frozenset({
    "Charity Commission for England and Wales",
    "Scottish Charity Register",
    "Charity Commission for Northern Ireland",
})
COOP_REGISTERS = frozenset({"Co-operatives", "Mutuals Public Register"})
HOUSING_REGISTERS = frozenset(
    {"Social Housing England", "Scottish Housing Regulator"}
)

# The matches file names each record's register by a short source code; the
# spine names it in full (``source_register``). This is the translation.
MATCH_SOURCE_REGISTERS = {
    "ccew": "Charity Commission for England and Wales",
    "OSCR": "Scottish Charity Register",
    "ccni": "Charity Commission for Northern Ireland",
    "CH": "Companies House",
    "CoOps": "Co-operatives",
    "mutuals": "Mutuals Public Register",
    "scottishhousingregulator": "Scottish Housing Regulator",
    "socialhousingengland": "Social Housing England",
    "careinspectoratescot": "Care Inspectorate Scotland",
    "carequalitycommission": "Care Quality Commission",
}

# uid sets, one per register family: the main records whose group of linked
# records includes at least one record from that family.
GroupRegisters = Dict[str, FrozenSet[str]]

NO_LINKED_RECORDS: GroupRegisters = {
    "charity": frozenset(), "coop": frozenset(), "housing": frozenset(),
}


def group_registers(matches: pd.DataFrame) -> GroupRegisters:
    """Which main records have a charity, co-operative/mutual or housing
    register record linked to them.

    ``matches`` is the matches table (text cells). Only rows with a filled-in
    ``uid`` count: those are the records merged into that main record. Rows
    with a blank ``uid`` are looser associations between two separate
    organisations and are ignored. A source code that is not in
    ``MATCH_SOURCE_REGISTERS`` stops the run rather than being skipped.
    """
    linked = matches[matches["uid"].astype(str).str.strip() != ""]
    records = pd.concat(
        [
            linked[["uid", "orgA_source"]].set_axis(["uid", "source"], axis=1),
            linked[["uid", "orgB_source"]].set_axis(["uid", "source"], axis=1),
        ],
        ignore_index=True,
    )
    unknown = sorted(set(records["source"]) - set(MATCH_SOURCE_REGISTERS))
    if unknown:
        raise ValueError(
            "add-cso-type: the matches file uses source code(s) with no "
            "known register name: %s" % ", ".join(repr(u) for u in unknown))
    register = records["source"].map(MATCH_SOURCE_REGISTERS)

    def mains_with(registers) -> FrozenSet[str]:
        return frozenset(records.loc[register.isin(registers), "uid"])

    return {
        "charity": mains_with(CHARITY_REGISTERS),
        "coop": mains_with(COOP_REGISTERS),
        "housing": mains_with(HOUSING_REGISTERS),
    }


def _in_group(spine: pd.DataFrame, registers, linked_uids) -> pd.Series:
    """True where the main record itself, or a record linked to it, is from
    one of ``registers``."""
    return (spine["source_register"].isin(registers)
            | spine["uid"].isin(linked_uids))


def add_cso_type(
    spine: pd.DataFrame, groups: Optional[GroupRegisters] = None
) -> pd.DataFrame:
    """Add cso_type column using vectorized conditions.

    ``groups`` is the result of ``group_registers``; without it only the main
    record's own register is used.
    """
    if groups is None:
        groups = NO_LINKED_RECORDS
    is_cic = spine["is_cic"]

    conditions = [
        is_cic,
        _in_group(spine, CHARITY_REGISTERS, groups["charity"]),
        _in_group(spine, COOP_REGISTERS, groups["coop"]),
    ]
    choices = ["CIC", "Charity", "Co-operative / Mutual"]

    spine["cso_type"] = np.select(conditions, choices, default="Other")
    return spine


def add_cso_subtype(
    spine: pd.DataFrame,
    sic_primary: pd.DataFrame,
    groups: Optional[GroupRegisters] = None,
) -> pd.DataFrame:
    """Add cso_subtype column using vectorized conditions.

    For Charity, CIC, Co-operative / Mutual: subtype == type.
    For Other: disaggregate using SIC + name patterns. The Housing
    Association rule also fires when any record in the main record's group
    is from a housing regulator's register (``groups``, see
    ``group_registers``).
    """
    if groups is None:
        groups = NO_LINKED_RECORDS
    # Join SIC data
    spine = spine.merge(sic_primary[["uid", "primary_sic", "sic_div"]], on="uid", how="left")

    name_upper = spine["organisationname"].fillna("").str.upper()
    in_housing_register = _in_group(
        spine, HOUSING_REGISTERS, groups["housing"])
    sic = spine["primary_sic"]
    div = spine["sic_div"]
    is_other = spine["cso_type"] == "Other"

    # Start with cso_type as default subtype
    subtype = spine["cso_type"].copy()

    # Apply classification rules with sequential masking: first match wins.
    # The "unclassified" mask narrows as each rule fires.
    unclassified = is_other.copy()

    rules: list[tuple[str, pd.Series]] = [
        # Housing Association
        (
            "Housing Association",
            unclassified
            & (
                in_housing_register
                | name_upper.str.contains(
                    r"HOUSING ASSOCIATION|HOUSING SOCIETY|ALMSHOUSE",
                    na=False,
                    regex=True,
                )
            ),
        ),
        # Dormant Company
        ("Dormant Company", unclassified & (sic == 99999)),
        # Property Management Company. Owner decisions (December 2026):
        # community land trusts and residents', tenants' and community
        # associations never get this subtype, whatever their SIC code or
        # other name words. Otherwise a division-68 SIC code or a
        # property-style name is enough, whatever the SIC division.
        (
            "Property Management Company",
            unclassified
            & ~name_upper.str.contains(
                r"COMMUNITY LAND TRUST|\bCLT (?:LTD|LIMITED)\b"
                r"|(?:RESIDENT|TENANT)['\u2019]?S['\u2019]? ASSOCIATION"
                r"|TENANTS (?:AND|&) RESIDENTS|COMMUNITY ASSOCIATION",
                na=False,
                regex=True,
            )
            & (
                (div == 68)
                | name_upper.str.contains(
                    r"MANAGEMENT COMPANY|MANAGEMENT LIMITED|\bRTM\b|RIGHT TO MANAGE|FREEHOLD|COMMONHOLD|ESTATE MANAGEMENT",
                    na=False,
                    regex=True,
                )
            ),
        ),
        # Education Institution
        (
            "Education Institution",
            unclassified
            & (
                (div == 85)
                | name_upper.str.contains(
                    r"\bSCHOOL\b|ACADEMY TRUST|MULTI.ACADEMY|\bMAT\b|UNIVERSITY|STUDENTS.UNION|COLLEGE OF|NURSERY SCHOOL|PRE.SCHOOL|PLAYGROUP",
                    na=False,
                    regex=True,
                )
            ),
        ),
        # Sports Club
        (
            "Sports Club",
            unclassified
            & (
                (div == 93)
                | name_upper.str.contains(
                    r"FOOTBALL CLUB|CRICKET CLUB|RUGBY CLUB|TENNIS CLUB|GOLF CLUB|SWIMMING CLUB|BOWLING CLUB|ATHLETICS CLUB|HOCKEY CLUB|SAILING CLUB|ROWING CLUB|BOXING CLUB|GYMNASTICS|SPORTS CLUB|CYCLING CLUB",
                    na=False,
                    regex=True,
                )
            ),
        ),
        # Religious Organisation
        (
            "Religious Organisation",
            unclassified
            & (
                (sic == 94910)
                | name_upper.str.contains(
                    r"\bCHURCH\b|\bMOSQUE\b|\bSYNAGOGUE\b|\bTEMPLE\b|\bGURDWARA\b|\bCHAPEL\b|PARISH COUNCIL OF|PAROCHIAL CHURCH|DIOCESAN|METHODIST|BAPTIST|QUAKER|ISLAMIC CENTRE|CHRISTIAN FELLOWSHIP|GOSPEL HALL",
                    na=False,
                    regex=True,
                )
            ),
        ),
        # Arts Organisation
        (
            "Arts Organisation",
            unclassified
            & (
                div.isin({90, 91})
                | name_upper.str.contains(
                    r"\bTHEATRE\b|\bMUSEUM\b|\bGALLERY\b|ARTS CENTRE|ARTS COUNCIL|ORCHESTRA|CHOIR|CHORAL|DRAMA GROUP|FILM SOCIETY|MUSIC SOCIETY|LITERARY|HERITAGE TRUST|CONSERVATION TRUST",
                    na=False,
                    regex=True,
                )
            ),
        ),
        # Health Organisation
        ("Health Organisation", unclassified & div.isin({86, 87})),
        # Social Services Organisation
        ("Social Services Organisation", unclassified & (div == 88)),
        # Professional / Trade Body
        (
            "Professional / Trade Body",
            unclassified & sic.isin({94110, 94120, 94200}),
        ),
        # Membership Organisation
        ("Membership Organisation", unclassified & (div == 94)),
    ]

    for label, rule_mask in rules:
        # ``rules`` is constructed before this loop, so every stored mask was
        # evaluated against the initial unclassified set. Narrow it again here
        # to preserve the documented first-match-wins precedence. SIC columns
        # use pandas' nullable dtypes, so a missing five-digit SIC can produce
        # ``pd.NA`` here. Treat that as "this SIC condition did not match";
        # otherwise the unknown value poisons ``unclassified`` and prevents
        # later name-only rules from firing.
        mask = (unclassified & rule_mask).fillna(False)
        subtype = subtype.where(~mask, label)
        unclassified = unclassified & ~mask

    # Residual Other
    subtype = subtype.where(
        ~unclassified, "Other Company Limited By Guarantee"
    )

    spine["cso_subtype"] = subtype

    # Drop temporary SIC columns
    spine = spine.drop(columns=["primary_sic", "sic_div"])
    return spine


def prepare_primary_sic(sic_raw: pd.DataFrame) -> pd.DataFrame:
    """Choose the first SIC-2007 (five-digit) code for each uid.

    Four-digit legacy codes remain useful provenance in the published SIC
    lookup but must not be interpreted as SIC-2007 divisions.
    """
    candidates = sic_raw[["uid", "SIC"]].copy()
    candidates["primary_sic"] = pd.to_numeric(
        candidates["SIC"].astype(str).str.extract(
            r"^\s*(\d{5})(?!\d)", expand=False
        ),
        errors="coerce",
    )
    candidates = candidates[candidates["primary_sic"].notna()].copy()
    candidates["sic_div"] = (
        candidates["primary_sic"] // 1000
    ).astype("Int64")
    return candidates.drop_duplicates(subset="uid", keep="first")[
        ["uid", "primary_sic", "sic_div"]
    ]


def classify_spine(
    spine: pd.DataFrame, sic_raw: pd.DataFrame, matches: pd.DataFrame
) -> pd.DataFrame:
    """Append cso_type and cso_subtype to a spine table held in memory.

    ``spine`` is the built spine as read by
    ``release_io.read_spine_for_classification``; ``sic_raw`` is the SIC
    lookup as read by ``release_io.read_sic``; ``matches`` is the built
    matches table as read by ``release_io.read_matches`` (it says which
    records are linked to each main record). Returns the classified table.
    """
    groups = group_registers(matches)
    # Extract the first five-digit SIC-2007 code per uid. Legacy four-digit
    # codes are retained in the lookup but are not valid inputs to these rules.
    sic_primary = prepare_primary_sic(sic_raw)

    # Normalise is_cic to boolean
    spine["is_cic"] = spine["is_cic"].astype(str).str.strip().str.lower() == "true"

    # Classify
    print("Classifying cso_type...")
    spine = add_cso_type(spine, groups)

    print("Classifying cso_subtype...")
    spine = add_cso_subtype(spine, sic_primary, groups)

    # Print distributions
    print("\ncso_type distribution:")
    print(spine["cso_type"].value_counts().sort_index())
    print(f"\ncso_subtype distribution:")
    print(spine["cso_subtype"].value_counts().sort_index())
    return spine


def write_classified_spine(spine: pd.DataFrame, out_path: str) -> None:
    """Write the classified spine (same writer whichever command calls it)."""
    print(f"\nWriting {len(spine):,} rows to {out_path}...")
    write_spine(spine, out_path)
    print("Done.")


def default_matches_path(spine_path) -> Optional[str]:
    """The matches file that sits beside a spine file named
    ``<base>.spine.csv`` (``<base>.matches.csv``), or None if the spine file
    is not named that way."""
    spine_path = os.fspath(spine_path)
    suffix = ".spine.csv"
    if not spine_path.endswith(suffix):
        return None
    return spine_path[:-len(suffix)] + ".matches.csv"


def add_cso_type_to_spine(spine_path: str, sic_path: str, out_path: str = None,
                          matches_path: str = None) -> None:
    """Read the built spine, the SIC codes file and the matches file, append
    cso_type and cso_subtype, and write the result.

    If out_path is not given the spine file is rewritten in place, which
    is how the published release was produced. If matches_path is not given
    the matches file beside the spine (``<base>.matches.csv``) is used; the
    run stops if there is none, because classifying without it would
    silently fall back to the main record's own register.
    """
    if out_path is None:
        out_path = spine_path
    if matches_path is None:
        matches_path = default_matches_path(spine_path)
        if matches_path is None or not os.path.exists(matches_path):
            raise FileNotFoundError(
                "add-cso-type: no matches file found beside %s; give its "
                "path (--matches on the command line)" % spine_path)

    print("Loading spine...")
    spine = read_spine_for_classification(spine_path)
    print(f"  {len(spine):,} rows, {len(spine.columns)} columns")

    print("Loading SIC codes...")
    sic_raw = read_sic(sic_path)
    print(f"  {len(sic_raw):,} rows")

    print("Loading matches...")
    matches = read_matches(
        matches_path, usecols=["uid", "orgA_source", "orgB_source"])
    print(f"  {len(matches):,} rows")

    spine = classify_spine(spine, sic_raw, matches)
    write_classified_spine(spine, out_path)
