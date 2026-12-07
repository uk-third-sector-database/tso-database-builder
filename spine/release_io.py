"""Shared readers and writers for the four release tables.

Every post-build step (check-spine, add-cso-type, seed-supplementary,
suppress-echo-matches, validate-release, source alignment, compare_releases)
reads or writes the spine, matches, supplementary and SIC-codes CSVs. They
used to carry their own copies of the reading/writing code and each re-read
the files from disk. This module is the single place that knows how those
files are read and written, so the steps can hand tables to one another in
memory (``cli.py post-build``) while the bytes on disk stay exactly as before.

Two reading styles exist, and both are deliberate:

* ``read_str_csv`` (and its named aliases) returns every cell as the exact
  text in the file: a blank stays an empty string and values such as "NA" are
  never turned into missing values. This is the style for anything that
  compares, validates or copies rows.
* ``read_spine_for_classification`` lets pandas infer column types, exactly
  as add-cso-type has always done. The spine file is rewritten from that
  table, so keeping the same reader keeps the published bytes unchanged.
  ``spine_as_published`` then gives the text view of that table, i.e. what a
  reader of the rewritten file would see.

Two writing styles exist for the same reason: the spine is written by pandas
(``write_spine``); supplementary and matches are written by Python's csv
module (``write_rows_to_temp``), always with CRLF line endings.
"""

from __future__ import annotations

import csv
import os
import tempfile
from typing import Dict, Iterable, List, Sequence, Tuple

import pandas as pd

ENCODING_IN = "utf-8-sig"   # tolerate a byte-order mark when reading
ENCODING_OUT = "utf-8"


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------


def read_str_csv(path, usecols=None) -> pd.DataFrame:
    """Read a CSV as plain text cells (blank stays '', nothing becomes NaN).

    ``usecols`` may be column names or zero-based positions; only those
    columns are parsed, which is much faster on the large files.
    """
    frame = pd.read_csv(
        path,
        dtype=str,
        keep_default_na=False,
        na_filter=False,
        usecols=usecols,
        encoding=ENCODING_IN,
        low_memory=False,
    )
    frame.columns = [str(column) for column in frame.columns]
    return frame


def read_spine(path, usecols=None) -> pd.DataFrame:
    """The spine file as text cells."""
    return read_str_csv(path, usecols=usecols)


def read_matches(path, usecols=None) -> pd.DataFrame:
    """The matches file as text cells."""
    return read_str_csv(path, usecols=usecols)


def read_supplementary(path, usecols=None) -> pd.DataFrame:
    """The supplementary file as text cells."""
    return read_str_csv(path, usecols=usecols)


def read_sic(path, usecols=None) -> pd.DataFrame:
    """The SIC-codes lookup as text cells."""
    return read_str_csv(path, usecols=usecols)


def read_spine_for_classification(path) -> pd.DataFrame:
    """The built spine with pandas' own type inference (add-cso-type's reader).

    Kept separate from ``read_spine`` on purpose: add-cso-type rewrites the
    spine from this table, and the published bytes depend on this exact call.
    """
    return pd.read_csv(path, low_memory=False)


# ---------------------------------------------------------------------------
# What the publish filter took out of a release
# ---------------------------------------------------------------------------


def absorbed_into_withheld(excluded_uids, prefilter_matches_csv) -> Dict[str, str]:
    """Organisations that left a release only because the main record they
    were absorbed into was withheld by the publish filter.

    Returns uid -> the withheld main record(s) it was absorbed into ("; "
    between them if more than one), read from the pre-filter matches file.
    The withheld main records themselves are not included.
    """
    excluded_uids = set(excluded_uids)
    matches = read_matches(prefilter_matches_csv,
                           usecols=["uid", "orgA_uid", "orgB_uid"])
    rows = matches[matches["uid"].isin(list(excluded_uids))]
    absorbed_into: Dict[str, set] = {}
    for uid, org_a, org_b in zip(rows["uid"], rows["orgA_uid"], rows["orgB_uid"]):
        for member in (org_a, org_b):
            if member and member not in excluded_uids:
                absorbed_into.setdefault(member, set()).add(uid)
    return {member: "; ".join(sorted(uids)) for member, uids in absorbed_into.items()}


def withdrawn_uids_from_files(excluded_csv, prefilter_matches_csv) -> frozenset:
    """The uids the filter took out of a release, rebuilt from its two
    by-products: the review log (excluded main records) and the pre-filter
    matches file (the organisations absorbed into them). Slightly wider than
    publish_filter's ``FilterResult.withdrawn_uids`` only in that an absorbed
    organisation is listed even if another published record still links to it."""
    withdrawn = set(read_spine(excluded_csv, usecols=["uid"])["uid"])
    withdrawn.update(absorbed_into_withheld(withdrawn, prefilter_matches_csv))
    withdrawn.discard("")
    return frozenset(withdrawn)


# ---------------------------------------------------------------------------
# Table <-> rows
# ---------------------------------------------------------------------------


def frame_rows(frame: pd.DataFrame) -> Tuple[List[str], List[List[str]]]:
    """(header, rows) with rows as lists of text cells."""
    return list(frame.columns), frame.to_numpy(dtype=object).tolist()


def rows_frame(header: Sequence[str], rows: Iterable[Sequence[str]]) -> pd.DataFrame:
    """Build a text table from a header and row lists."""
    return pd.DataFrame(list(rows), columns=list(header), dtype=str)


def read_csv_rows(filename) -> Tuple[List[str], List[List[str]]]:
    """Returns (header, rows) with rows as lists of field values."""
    return frame_rows(read_str_csv(filename))


def spine_as_published(spine: pd.DataFrame, written_path=None) -> pd.DataFrame:
    """Text view of a type-inferred spine table, as its written file reads.

    Text columns keep their values (missing becomes blank) and true/false
    columns become 'True'/'False' - which is what ``write_spine`` puts on
    disk. If any column was inferred as a number or holds anything other than
    text, the exact file text cannot be reconstructed safely from memory, so
    the written file is re-read instead (``written_path`` is then required).
    """
    columns = {}
    for name in spine.columns:
        column = spine[name]
        if pd.api.types.is_bool_dtype(column.dtype):
            columns[name] = column.map({True: "True", False: "False"}).astype(object)
            continue
        is_text = pd.api.types.is_string_dtype(column.dtype) or column.dtype == object
        if is_text:
            values = column.astype(object)
            missing = values.isna()
            if (values.map(type).eq(str) | missing).all():
                columns[name] = values.where(~missing, "")
                continue
        if written_path is None:
            raise ValueError(
                "spine column %r is not text; pass written_path so the "
                "written file can be re-read" % name)
        return read_spine(written_path)
    return pd.DataFrame(columns, columns=list(spine.columns), dtype=str)


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def write_spine(spine: pd.DataFrame, path) -> None:
    """Write the classified spine exactly as add-cso-type always has."""
    spine.to_csv(path, index=False)


def write_rows_to_temp(path, header, rows) -> str:
    """Write header+rows with the csv module to a temporary file next to
    ``path`` and return the temporary file's name. The caller moves it into
    place with ``os.replace`` so an interrupted run never leaves a
    half-written release file."""
    out_dir = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(suffix=".csv", dir=out_dir)
    try:
        with os.fdopen(fd, "w", newline="", encoding=ENCODING_OUT) as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    return tmp_path
