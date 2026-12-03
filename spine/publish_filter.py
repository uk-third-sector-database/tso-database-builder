'''Remove records that are built but deliberately not published.

The build keeps every organisation it finds. The published release leaves
three groups of main records out:

* cso_subtype "Dormant Company";
* cso_subtype "Property Management Company";
* numbered shelf-company batches (see ``find_shelf_batches``).

One exception to the two subtype rules: a main record that the matches file
links to a record on ANOTHER register (a row whose ``uid`` is that main
record and whose two ends come from different registers) is never removed
for its subtype. Being on a second register - a regulator's list, the
co-operatives list - is direct evidence that it is a real organisation, so
it is published with whatever subtype it was given. The shelf-company rule
needs no such exception: it only ever catches records with no links at all.

This step runs after classification, seeding and echo suppression, i.e. on
the four tables exactly as an unfiltered release would publish them. Running
it last means the earlier steps (which compare the build with the prior
release) are unaffected, and the complete internal build is kept on disk:
each of the four files is first renamed to ``<name>.prefilter.csv`` and the
filtered table is then written under the published name.

What is removed, so that nothing published points at a removed record:

* spine: the excluded main records;
* matches: every row whose ``uid`` is an excluded record (the organisations
  absorbed into it), and every blank-uid association row with an excluded
  record at either end;
* supplementary and SIC codes: rows of the excluded records, and rows of
  organisations that were only in the release through a removed match row.

The excluded main records are listed in ``<out>.excluded.csv`` with the
reason, for manual review. That file is an internal review log: release
packaging copies a fixed list of files and never includes it.

Standalone use (post-build runs this step itself):
    python cli.py publish-filter -o <out>/TSCS_spine
'''

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List

import pandas as pd

from spine.add_cso_type import prepare_primary_sic
from spine.release_io import (
    frame_rows,
    read_matches,
    read_sic,
    read_spine,
    read_supplementary,
    write_rows_to_temp,
    write_spine,
)

EXCLUDED_SUBTYPES = ("Dormant Company", "Property Management Company")

REASON_SUBTYPE = "subtype"
REASON_SHELF = "shelf_batch"
REASON_BOTH = "subtype+shelf_batch"

# Shelf-company batch rule (owner's analysis of 12 November 2026).
SHELF_MIN_BATCH_SIZE = 5
SHELF_MAX_INCORPORATION_SPAN_DAYS = 31
SHELF_MAX_LIFE_DAYS = 3 * 365
DATE_FORMAT = "%d/%m/%Y"

EXCLUDED_HEADER = (
    "uid",
    "organisationname",
    "postcode",
    "cso_type",
    "cso_subtype",
    "primary_sic",
    "reason",
    "batch_id",
    "batch_name_pattern",
    "batch_postcode",
    "batch_size",
    "batch_first_incorporated",
    "batch_incorporation_span_days",
    "batch_longest_life_days",
)

PREFILTER_SUFFIX = ".prefilter.csv"
FILE_SUFFIXES = {
    "spine": ".spine.csv",
    "matches": ".matches.csv",
    "supplementary": ".supplementary.csv",
    "sic": ".SIC_codes.csv",
}
EXCLUDED_SUFFIX = ".excluded.csv"


# ---------------------------------------------------------------------------
# Shelf-company batches
# ---------------------------------------------------------------------------


def find_shelf_batches(spine: pd.DataFrame, matches: pd.DataFrame) -> pd.DataFrame:
    '''Main records that belong to a numbered shelf-company batch.

    A batch is a set of Companies House main records (uid GB-COH-...) that
    * have a digit in the name and a non-blank postcode;
    * share one postcode and one name once every run of digits is replaced
      by '#' (so the names differ only by a number);
    * number at least 5;
    * were incorporated within 31 days of one another;
    * have no register links (none appears as either end of a match row);
    * are all dissolved, each within 3 years (1,095 days) of incorporation.

    ``spine`` and ``matches`` are text tables. Returns one row per member:
    uid plus the batch columns of ``EXCLUDED_HEADER``, ordered by batch.
    '''
    columns = ["uid", "batch_id", "batch_name_pattern", "batch_postcode",
               "batch_size", "batch_first_incorporated",
               "batch_incorporation_span_days", "batch_longest_life_days"]
    linked = set(matches["orgA_uid"]) | set(matches["orgB_uid"])
    candidates = spine[
        spine["uid"].str.startswith("GB-COH-")
        & spine["organisationname"].str.contains(r"\d")
        & (spine["postcode"] != "")
    ][["uid", "organisationname", "postcode", "registerdate", "removeddate"]].copy()
    if candidates.empty:
        return pd.DataFrame(columns=columns)
    candidates["stem"] = (candidates["organisationname"].str.upper()
                          .str.replace(r"\d+", "#", regex=True).str.strip())
    keys = ["stem", "postcode"]
    candidates["n"] = candidates.groupby(keys)["uid"].transform("size")
    candidates = candidates[candidates["n"] >= SHELF_MIN_BATCH_SIZE].copy()
    if candidates.empty:
        return pd.DataFrame(columns=columns)
    candidates["registered"] = pd.to_datetime(
        candidates["registerdate"], format=DATE_FORMAT, errors="coerce")
    candidates["dissolved"] = pd.to_datetime(
        candidates["removeddate"], format=DATE_FORMAT, errors="coerce")
    candidates["life"] = (candidates["dissolved"] - candidates["registered"]).dt.days
    candidates["linked"] = candidates["uid"].isin(linked)

    groups = candidates.groupby(keys).agg(
        n=("uid", "size"),
        span=("registered", lambda s: (s.max() - s.min()).days),
        first=("registered", "min"),
        dissolved=("dissolved", "count"),
        longest_life=("life", "max"),
        linked=("linked", "sum"),
    ).reset_index()
    batches = groups[
        (groups["span"] <= SHELF_MAX_INCORPORATION_SPAN_DAYS)
        & (groups["linked"] == 0)
        & (groups["dissolved"] == groups["n"])
        & (groups["longest_life"] <= SHELF_MAX_LIFE_DAYS)
    ].sort_values(["n", "stem", "postcode"], ascending=[False, True, True])
    batches = batches.reset_index(drop=True)
    if batches.empty:
        return pd.DataFrame(columns=columns)
    batches["batch_id"] = ["SB%03d" % (i + 1) for i in range(len(batches))]

    members = candidates[["uid", "stem", "postcode"]].merge(
        batches, on=keys, how="inner")
    members = members.sort_values(["batch_id", "uid"])
    return pd.DataFrame({
        "uid": members["uid"].to_numpy(),
        "batch_id": members["batch_id"].to_numpy(),
        "batch_name_pattern": members["stem"].to_numpy(),
        "batch_postcode": members["postcode"].to_numpy(),
        "batch_size": members["n"].astype(int).astype(str).to_numpy(),
        "batch_first_incorporated":
            members["first"].dt.strftime(DATE_FORMAT).to_numpy(),
        "batch_incorporation_span_days":
            members["span"].astype(int).astype(str).to_numpy(),
        "batch_longest_life_days":
            members["longest_life"].astype(int).astype(str).to_numpy(),
    }, columns=columns)


def register_linked_mains(matches: pd.DataFrame) -> set:
    '''Main records linked to a record on another register: the ``uid`` of
    every matches row that has one and whose two ends come from different
    registers. (In a row with a ``uid``, end A is the main record itself.)'''
    rows = matches[(matches["uid"] != "")
                   & (matches["orgA_source"] != matches["orgB_source"])]
    return set(rows["uid"])


# ---------------------------------------------------------------------------
# The filter
# ---------------------------------------------------------------------------


@dataclass
class FilterResult:
    spine: pd.DataFrame
    matches: pd.DataFrame
    supplementary: pd.DataFrame
    sic: pd.DataFrame
    excluded: pd.DataFrame          # the review log, EXCLUDED_HEADER columns
    counts: Dict[str, object]
    # Every uid that left the release: the excluded main records plus the
    # organisations that were in it only through a removed match row.
    withdrawn_uids: frozenset


def _primary_sic_text(sic: pd.DataFrame) -> Dict[str, str]:
    primary = prepare_primary_sic(sic)
    return dict(zip(primary["uid"], primary["primary_sic"].astype(int).astype(str)))


def apply_publish_filter(spine: pd.DataFrame, matches: pd.DataFrame,
                         supplementary: pd.DataFrame,
                         sic: pd.DataFrame) -> FilterResult:
    '''Pure step over the four text tables; nothing is read or written.'''

    by_subtype = spine["cso_subtype"].isin(EXCLUDED_SUBTYPES)
    # kept despite the subtype: linked to a record on another register
    kept_linked = by_subtype & spine["uid"].isin(register_linked_mains(matches))
    by_subtype = by_subtype & ~kept_linked
    subtype_uids = set(spine.loc[by_subtype, "uid"])
    batch_members = find_shelf_batches(spine, matches)
    shelf_uids = set(batch_members["uid"])
    excluded_uids = subtype_uids | shelf_uids

    # --- spine
    spine_drop = spine["uid"].isin(excluded_uids)
    kept_spine = spine[~spine_drop].reset_index(drop=True)

    # --- matches
    uid_excluded = matches["uid"].isin(excluded_uids)
    end_excluded = (matches["orgA_uid"].isin(excluded_uids)
                    | matches["orgB_uid"].isin(excluded_uids))
    blank_uid = matches["uid"] == ""
    association_drop = blank_uid & end_excluded & ~uid_excluded
    # A row that names an excluded record at one end under a different,
    # published uid cannot occur in a valid build (a main record is never
    # also absorbed); it is removed and counted so it cannot go unnoticed.
    other_drop = end_excluded & ~uid_excluded & ~blank_uid
    matches_drop = uid_excluded | end_excluded
    kept_matches = matches[~matches_drop].reset_index(drop=True)

    # --- uids that are no longer anywhere in the release
    still_in_release = set(kept_spine["uid"])
    for column in ("orgA_uid", "orgB_uid"):
        still_in_release.update(kept_matches[column])
    touched = set(excluded_uids)
    for column in ("orgA_uid", "orgB_uid"):
        touched.update(matches.loc[matches_drop, column])
    touched.discard("")
    withdrawn = touched - still_in_release
    absorbed_withdrawn = withdrawn - excluded_uids

    def drop_rows(table):
        in_excluded = table["uid"].isin(excluded_uids)
        in_absorbed = table["uid"].isin(absorbed_withdrawn)
        kept = table[~(in_excluded | in_absorbed)].reset_index(drop=True)
        return kept, int(in_excluded.sum()), int(in_absorbed.sum())

    kept_supplementary, supp_main, supp_absorbed = drop_rows(supplementary)
    kept_sic, sic_main, sic_absorbed = drop_rows(sic)

    # --- review log
    excluded = spine.loc[spine_drop, ["uid", "organisationname", "postcode",
                                      "cso_type", "cso_subtype"]].copy()
    primary = _primary_sic_text(sic)
    excluded["primary_sic"] = excluded["uid"].map(primary).fillna("")
    in_subtype = excluded["uid"].isin(subtype_uids)
    in_shelf = excluded["uid"].isin(shelf_uids)
    excluded["reason"] = REASON_SUBTYPE
    excluded.loc[in_shelf, "reason"] = REASON_SHELF
    excluded.loc[in_shelf & in_subtype, "reason"] = REASON_BOTH
    excluded = excluded.merge(batch_members, on="uid", how="left").fillna("")
    excluded = excluded[list(EXCLUDED_HEADER)].astype(str)

    def rows_by_reason(table):
        reason = dict(zip(excluded["uid"], excluded["reason"]))
        found = table["uid"].map(reason).dropna()
        return {k: int(v) for k, v in found.value_counts().sort_index().items()}

    counts: Dict[str, object] = {
        "spine_before": len(spine),
        "spine_removed": int(spine_drop.sum()),
        "spine_removed_by_reason":
            {k: int(v) for k, v in
             excluded["reason"].value_counts().sort_index().items()},
        "spine_removed_by_subtype":
            {k: int(v) for k, v in
             excluded["cso_subtype"].value_counts().sort_index().items()},
        "subtype_kept_register_linked": int(kept_linked.sum()),
        "subtype_kept_register_linked_by_subtype":
            {k: int(v) for k, v in spine.loc[kept_linked, "cso_subtype"]
             .value_counts().sort_index().items()},
        "shelf_batches": int(batch_members["batch_id"].nunique()),
        "shelf_records": len(shelf_uids),
        "matches_before": len(matches),
        "matches_removed": int(matches_drop.sum()),
        "matches_removed_absorption_rows": int(uid_excluded.sum()),
        "matches_removed_association_rows": int(association_drop.sum()),
        "matches_removed_other_rows": int(other_drop.sum()),
        "matches_removed_by_reason": rows_by_reason(matches[uid_excluded]),
        "absorbed_organisations_withdrawn": len(absorbed_withdrawn),
        "supplementary_before": len(supplementary),
        "supplementary_removed": supp_main + supp_absorbed,
        "supplementary_removed_main_rows": supp_main,
        "supplementary_removed_absorbed_rows": supp_absorbed,
        "supplementary_removed_by_reason": rows_by_reason(supplementary),
        "sic_before": len(sic),
        "sic_removed": sic_main + sic_absorbed,
        "sic_removed_main_rows": sic_main,
        "sic_removed_absorbed_rows": sic_absorbed,
        "sic_removed_by_reason": rows_by_reason(sic),
    }
    return FilterResult(kept_spine, kept_matches, kept_supplementary, kept_sic,
                        excluded, counts, frozenset(withdrawn))


def withdrawn_uids_from_files(excluded_csv, prefilter_matches_csv) -> frozenset:
    '''The uids the filter took out of a release, rebuilt from its two
    by-products: the review log (excluded main records) and the pre-filter
    matches file (the organisations absorbed into them). Slightly wider than
    ``FilterResult.withdrawn_uids`` only in that an absorbed organisation is
    listed even if another published record still links to it.'''
    excluded = set(read_spine(excluded_csv, usecols=["uid"])["uid"])
    matches = read_matches(prefilter_matches_csv,
                           usecols=["uid", "orgA_uid", "orgB_uid"])
    absorbed = matches[matches["uid"].isin(excluded)]
    withdrawn = set(excluded)
    withdrawn.update(absorbed["orgA_uid"])
    withdrawn.update(absorbed["orgB_uid"])
    withdrawn.discard("")
    return frozenset(withdrawn)


# ---------------------------------------------------------------------------
# Reporting and writing
# ---------------------------------------------------------------------------


def format_filter_report(counts) -> str:
    def breakdown(mapping):
        return "; ".join("%s %s" % (k, format(v, ",")) for k, v in mapping.items()) or "none"

    lines: List[str] = [
        "publish-filter: removed %s of %s main records (%s)" % (
            format(counts["spine_removed"], ","),
            format(counts["spine_before"], ","),
            breakdown(counts["spine_removed_by_reason"])),
        "publish-filter: by subtype: %s" % breakdown(
            counts["spine_removed_by_subtype"]),
        "publish-filter: kept despite subtype, because linked to a record on "
        "another register: %s (%s)" % (
            format(counts["subtype_kept_register_linked"], ","),
            breakdown(counts["subtype_kept_register_linked_by_subtype"])),
        "publish-filter: shelf-company rule caught %s records in %s batches" % (
            format(counts["shelf_records"], ","), counts["shelf_batches"]),
        "publish-filter: matches rows removed %s of %s (%s absorbed into a "
        "removed record [%s]; %s blank-uid association rows; %s other)" % (
            format(counts["matches_removed"], ","),
            format(counts["matches_before"], ","),
            format(counts["matches_removed_absorption_rows"], ","),
            breakdown(counts["matches_removed_by_reason"]),
            format(counts["matches_removed_association_rows"], ","),
            format(counts["matches_removed_other_rows"], ",")),
        "publish-filter: supplementary rows removed %s of %s (%s of removed "
        "records [%s]; %s of organisations absorbed into them)" % (
            format(counts["supplementary_removed"], ","),
            format(counts["supplementary_before"], ","),
            format(counts["supplementary_removed_main_rows"], ","),
            breakdown(counts["supplementary_removed_by_reason"]),
            format(counts["supplementary_removed_absorbed_rows"], ",")),
        "publish-filter: SIC rows removed %s of %s (%s of removed records "
        "[%s]; %s of organisations absorbed into them)" % (
            format(counts["sic_removed"], ","),
            format(counts["sic_before"], ","),
            format(counts["sic_removed_main_rows"], ","),
            breakdown(counts["sic_removed_by_reason"]),
            format(counts["sic_removed_absorbed_rows"], ",")),
    ]
    return "\n".join(lines)


def filter_paths(outfile_base: str) -> Dict[str, str]:
    paths = {key: outfile_base + suffix for key, suffix in FILE_SUFFIXES.items()}
    paths["excluded"] = outfile_base + EXCLUDED_SUFFIX
    return paths


def prefilter_path(path: str) -> str:
    return path[:-len(".csv")] + PREFILTER_SUFFIX


def ensure_not_filtered(outfile_base: str) -> None:
    '''Refuse to run where a .prefilter.csv file already exists: filtering
    again would overwrite the kept copy of the complete build.'''
    paths = filter_paths(outfile_base)
    for key in FILE_SUFFIXES:
        backup = prefilter_path(paths[key])
        if os.path.exists(backup):
            raise RuntimeError(
                "publish-filter: backup %s already exists - these files "
                "appear to have been filtered already. Remove the "
                ".prefilter.csv files to re-run." % backup)


def write_filtered_release(outfile_base: str, result: FilterResult) -> None:
    '''Keeps each of the four files as <name>.prefilter.csv, writes the
    filtered tables under the published names and writes the review log.
    Every new file is written in full to a temporary file first, so an
    interrupted run never leaves a half-written file.'''
    paths = filter_paths(outfile_base)
    ensure_not_filtered(outfile_base)

    temporary: Dict[str, str] = {}
    try:
        # the spine keeps the writer every other step uses for it
        spine_tmp = paths["spine"] + ".filter-tmp"
        temporary["spine"] = spine_tmp
        write_spine(result.spine, spine_tmp)
        for key, table in (("matches", result.matches),
                           ("supplementary", result.supplementary),
                           ("sic", result.sic),
                           ("excluded", result.excluded)):
            header, rows = frame_rows(table)
            temporary[key] = write_rows_to_temp(paths[key], header, rows)
        for key in FILE_SUFFIXES:
            os.replace(paths[key], prefilter_path(paths[key]))
            os.replace(temporary.pop(key), paths[key])
        os.replace(temporary.pop("excluded"), paths["excluded"])
    finally:
        for leftover in temporary.values():
            if os.path.exists(leftover):
                os.remove(leftover)

    print(format_filter_report(result.counts))
    print("publish-filter: unfiltered files kept as *%s; removed main records "
          "listed for review in %s" % (PREFILTER_SUFFIX, paths["excluded"]))


def publish_filter(outfile_base: str) -> FilterResult:
    '''File-based wrapper: read the four files, filter, write.'''
    paths = filter_paths(outfile_base)
    result = apply_publish_filter(
        read_spine(paths["spine"]),
        read_matches(paths["matches"]),
        read_supplementary(paths["supplementary"]),
        read_sic(paths["sic"]))
    write_filtered_release(outfile_base, result)
    return result
