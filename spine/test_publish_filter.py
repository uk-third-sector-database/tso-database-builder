"""The publish filter: what is removed, what is kept, and what is written."""

import csv

import pandas as pd
import pytest
from click.testing import CliRunner

from cli import cli
from spine.publish_filter import (
    EXCLUDED_HEADER,
    apply_publish_filter,
    find_shelf_batches,
    format_filter_report,
    publish_filter,
    register_linked_mains,
    withdrawn_uids_from_files,
)
from spine.release import CSV_HEADERS, MATCHES_FILENAME, SIC_FILENAME, \
    SPINE_FILENAME, SUPPLEMENTARY_FILENAME
from spine.release_io import read_str_csv

CH = "Companies House"
CCEW = "Charity Commission for England and Wales"
OTHER = "Other Company Limited By Guarantee"


def frame(header, rows):
    return pd.DataFrame(rows, columns=list(header), dtype=str)


def spine_row(uid, name, postcode="AB1 2CD", registered="01/01/2020",
              removed="", subtype=OTHER, cso_type="Other", register=CH):
    return [uid, name, name, "1 ROAD", "TOWN", postcode, registered, removed,
            register, "False", cso_type, subtype]


def match_row(uid, org_a, org_b, match_type="ftc", source_b="CH"):
    return [uid, org_a[-8:], "CH", org_a, org_b[-8:], source_b, org_b,
            match_type]


def supp_row(uid, name="OLD NAME"):
    return [uid, name, name, "", "", "", "", "", CH, uid[-8:]]


def shelf_rows(n=5, prefix="GB-COH-9000", name="SHELF %d LTD", **kwargs):
    kwargs.setdefault("removed", "01/06/2021")
    return [spine_row("%s%04d" % (prefix, i), name % i, **kwargs)
            for i in range(1, n + 1)]


def tables(spine_rows, match_rows=(), supp_rows=(), sic_rows=()):
    return (frame(CSV_HEADERS[SPINE_FILENAME], spine_rows),
            frame(CSV_HEADERS[MATCHES_FILENAME], list(match_rows)),
            frame(CSV_HEADERS[SUPPLEMENTARY_FILENAME], list(supp_rows)),
            frame(CSV_HEADERS[SIC_FILENAME], list(sic_rows)))


# ---------------------------------------------------------------------------
# shelf-company batch rule
# ---------------------------------------------------------------------------


def batch_uids(spine_rows, match_rows=()):
    spine, matches, _, _ = tables(spine_rows, match_rows)
    return set(find_shelf_batches(spine, matches)["uid"])


def test_shelf_batch_is_caught_and_described():
    spine, matches, _, _ = tables(shelf_rows(5))
    found = find_shelf_batches(spine, matches)

    assert len(found) == 5
    first = found.iloc[0]
    assert first["batch_id"] == "SB001"
    assert first["batch_name_pattern"] == "SHELF # LTD"
    assert first["batch_postcode"] == "AB1 2CD"
    assert first["batch_size"] == "5"
    assert first["batch_first_incorporated"] == "01/01/2020"
    assert first["batch_incorporation_span_days"] == "0"
    assert first["batch_longest_life_days"] == "517"


def test_shelf_rule_needs_at_least_five():
    assert batch_uids(shelf_rows(4)) == set()


def test_shelf_rule_needs_one_postcode():
    rows = shelf_rows(5)
    rows[0][5] = "ZZ9 9ZZ"
    assert batch_uids(rows) == set()


def test_shelf_rule_ignores_blank_postcodes():
    assert batch_uids(shelf_rows(5, postcode="")) == set()


def test_shelf_rule_needs_incorporation_within_31_days():
    rows = shelf_rows(5)
    rows[0][6] = "02/02/2020"                 # 32 days after the others
    rows[0][7] = "01/06/2021"
    assert batch_uids(rows) == set()
    rows[0][6] = "01/02/2020"                 # 31 days: still one batch
    assert len(batch_uids(rows)) == 5


def test_shelf_rule_needs_every_member_dissolved():
    rows = shelf_rows(5)
    rows[2][7] = ""
    assert batch_uids(rows) == set()


def test_shelf_rule_needs_dissolution_within_three_years():
    rows = shelf_rows(5)
    rows[4][7] = "01/01/2023"                 # 1,096 days
    assert batch_uids(rows) == set()
    rows[4][7] = "31/12/2022"                 # 1,095 days
    assert len(batch_uids(rows)) == 5


def test_shelf_rule_needs_no_register_links():
    rows = shelf_rows(5)
    link = match_row("", "GB-CHC-1", rows[3][0])
    assert batch_uids(rows, [link]) == set()


def test_shelf_rule_only_looks_at_companies_house_records():
    assert batch_uids(shelf_rows(5, prefix="GB-COOP-")) == set()


def test_shelf_rule_names_must_differ_only_by_a_number():
    rows = shelf_rows(5)
    rows[0][1] = "SHELF ONE LTD"              # no digit: not a candidate
    assert batch_uids(rows) == set()
    rows[0][1] = "shelf 77 ltd"               # case is ignored
    assert len(batch_uids(rows)) == 5


# ---------------------------------------------------------------------------
# the filter itself
# ---------------------------------------------------------------------------


def example():
    spine_rows = [
        spine_row("GB-CHC-1", "ALPHA TRUST", cso_type="Charity",
                  subtype="Charity", register=CCEW),
        spine_row("GB-COH-00000002", "BETA SPORTS", subtype="Sports Club"),
        spine_row("GB-COH-00000003", "SLEEPY LTD", subtype="Dormant Company"),
        spine_row("GB-COH-00000004", "FLATS MANAGEMENT COMPANY LTD",
                  subtype="Property Management Company"),
    ] + shelf_rows(5) + shelf_rows(
        5, prefix="GB-COH-8000", name="%d ROW RTM COMPANY LIMITED",
        postcode="XY1 1XY", subtype="Property Management Company")
    match_rows = [
        match_row("GB-CHC-1", "GB-CHC-1", "GB-COH-00000010"),
        # an organisation absorbed into the dormant company
        match_row("GB-COH-00000003", "GB-COH-00000003", "GB-COH-00000011"),
        # association rows (blank uid): one to a removed record, one not
        match_row("", "GB-COH-00000002", "GB-COH-00000004", "name - housing"),
        match_row("", "GB-COH-00000004", "GB-COH-00000002", "name - care"),
        match_row("", "GB-COH-00000002", "GB-COH-00000012", "name - care"),
        # absorbed into the property company, but also linked to a kept one
        match_row("GB-COH-00000004", "GB-COH-00000004", "GB-COH-00000013"),
        match_row("", "GB-COH-00000002", "GB-COH-00000013", "name - care"),
    ]
    supp_rows = [
        supp_row("GB-CHC-1"), supp_row("GB-COH-00000010"),
        supp_row("GB-COH-00000003"), supp_row("GB-COH-00000011"),
        supp_row("GB-COH-00000013"), supp_row("GB-COH-90000001"),
    ]
    sic_rows = [
        ["GB-CHC-1", "88990"], ["GB-COH-00000003", "9999"],
        ["GB-COH-00000003", "99999"], ["GB-COH-00000011", "85590"],
        ["GB-COH-00000013", "68209"], ["GB-COH-90000002", "94110"],
        ["GB-COH-80000001", "98000"],
    ]
    return tables(spine_rows, match_rows, supp_rows, sic_rows)


def test_filter_removes_subtypes_and_shelf_batches_from_every_table():
    result = apply_publish_filter(*example())

    assert list(result.spine["uid"]) == ["GB-CHC-1", "GB-COH-00000002"]
    # kept: the charity's absorption row and the two associations that touch
    # no removed record
    assert [tuple(r) for r in result.matches[["uid", "orgA_uid", "orgB_uid"]]
            .itertuples(index=False)] == [
        ("GB-CHC-1", "GB-CHC-1", "GB-COH-00000010"),
        ("", "GB-COH-00000002", "GB-COH-00000012"),
        ("", "GB-COH-00000002", "GB-COH-00000013"),
    ]
    # ...00011 was only in the release through the dormant company and goes;
    # ...00013 is still linked from a published record and stays
    assert list(result.supplementary["uid"]) == [
        "GB-CHC-1", "GB-COH-00000010", "GB-COH-00000013"]
    assert list(result.sic["uid"]) == ["GB-CHC-1", "GB-COH-00000013"]
    assert "GB-COH-00000011" in result.withdrawn_uids
    assert "GB-COH-00000013" not in result.withdrawn_uids

    # nothing published points at a removed record
    published = set(result.spine["uid"])
    assert set(result.matches["orgA_uid"]) <= published
    universe = published | set(result.matches["orgB_uid"])
    assert set(result.supplementary["uid"]) <= universe
    assert set(result.sic["uid"]) <= universe
    remaining = pd.concat([result.matches[c] for c in
                           ("uid", "orgA_uid", "orgB_uid")])
    assert not remaining.isin(set(result.excluded["uid"])).any()


def test_filter_counts_and_review_log():
    result = apply_publish_filter(*example())
    counts = result.counts

    assert counts["spine_removed"] == 12
    assert counts["spine_removed_by_reason"] == {
        "shelf_batch": 5, "subtype": 2, "subtype+shelf_batch": 5}
    assert counts["shelf_records"] == 10 and counts["shelf_batches"] == 2
    assert counts["matches_removed"] == 4
    assert counts["matches_removed_absorption_rows"] == 2
    assert counts["matches_removed_association_rows"] == 2
    assert counts["matches_removed_other_rows"] == 0
    assert counts["supplementary_removed_main_rows"] == 2
    assert counts["supplementary_removed_absorbed_rows"] == 1
    assert counts["sic_removed_main_rows"] == 4
    assert counts["sic_removed_absorbed_rows"] == 1

    log = result.excluded.set_index("uid")
    assert tuple(result.excluded.columns) == EXCLUDED_HEADER
    dormant = log.loc["GB-COH-00000003"]
    assert dormant["reason"] == "subtype"
    assert dormant["primary_sic"] == "99999"      # first five-digit code
    assert dormant["batch_id"] == ""
    shelf = log.loc["GB-COH-90000002"]
    assert (shelf["reason"], shelf["cso_subtype"]) == ("shelf_batch", OTHER)
    assert shelf["primary_sic"] == "94110"
    assert shelf["batch_name_pattern"] == "SHELF # LTD"
    both = log.loc["GB-COH-80000001"]
    assert both["reason"] == "subtype+shelf_batch"
    assert both["batch_id"] in {"SB001", "SB002"} and both["batch_size"] == "5"
    assert log.loc["GB-COH-00000004", "primary_sic"] == ""


def linked_example():
    """Six dormant / property-management companies that differ only in
    their match rows."""
    spine_rows = [
        spine_row("GB-COH-00000021", "CARE HOME LTD",
                  subtype="Dormant Company"),
        spine_row("GB-COH-00000022", "ESTATE MANAGEMENT COMPANY LTD",
                  subtype="Property Management Company"),
        spine_row("GB-COH-00000023", "TWO COMPANIES LTD",
                  subtype="Dormant Company"),
        spine_row("GB-COH-00000024", "NEIGHBOUR LTD",
                  subtype="Dormant Company"),
        spine_row("GB-COH-00000025", "UNLINKED LTD",
                  subtype="Dormant Company"),
        spine_row("GB-COH-00000026", "BETA SPORTS", subtype="Sports Club"),
    ]
    match_rows = [
        # merged with a record on another register: kept
        match_row("GB-COH-00000021", "GB-COH-00000021", "GB-CQC-1-21",
                  "companyid - cqc", source_b="carequalitycommission"),
        match_row("GB-COH-00000022", "GB-COH-00000022", "GB-COH-00000092",
                  "companyid - companyid"),
        match_row("GB-COH-00000022", "GB-COH-00000022", "GB-SHPE-22",
                  "name - housing", source_b="socialhousingengland"),
        # merged only with another Companies House record: still removed
        match_row("GB-COH-00000023", "GB-COH-00000023", "GB-COH-00000093",
                  "companyid - companyid"),
        # a blank-uid association with another register is not a merge:
        # still removed
        match_row("", "GB-COH-00000024", "GB-CQC-1-24", "name - care",
                  source_b="carequalitycommission"),
        match_row("", "GB-COH-00000026", "GB-COH-00000024", "name - care"),
    ]
    supp_rows = [supp_row("GB-CQC-1-21"), supp_row("GB-COH-00000092"),
                 supp_row("GB-COH-00000093"), supp_row("GB-CQC-1-24")]
    return tables(spine_rows, match_rows, supp_rows)


def test_a_record_linked_to_another_register_is_not_removed_for_its_subtype():
    result = apply_publish_filter(*linked_example())

    assert list(result.spine["uid"]) == [
        "GB-COH-00000021", "GB-COH-00000022", "GB-COH-00000026"]
    # the kept records keep the subtype they were given
    assert list(result.spine["cso_subtype"]) == [
        "Dormant Company", "Property Management Company", "Sports Club"]
    assert list(result.excluded["uid"]) == [
        "GB-COH-00000023", "GB-COH-00000024", "GB-COH-00000025"]
    # ... and everything linked to them stays in the release
    assert list(result.matches["uid"]) == ["GB-COH-00000021"] + [
        "GB-COH-00000022"] * 2
    assert list(result.supplementary["uid"]) == [
        "GB-CQC-1-21", "GB-COH-00000092"]
    counts = result.counts
    assert counts["spine_removed"] == 3
    assert counts["subtype_kept_register_linked"] == 2
    assert counts["subtype_kept_register_linked_by_subtype"] == {
        "Dormant Company": 1, "Property Management Company": 1}
    assert ("kept despite subtype, because linked to a record on another "
            "register: 2 (Dormant Company 1; Property Management Company 1)"
            ) in format_filter_report(counts)


def test_register_linked_mains_needs_a_merge_row_across_two_registers():
    _, matches, _, _ = linked_example()

    assert register_linked_mains(matches) == {
        "GB-COH-00000021", "GB-COH-00000022"}


def test_the_register_link_exception_never_meets_the_shelf_rule():
    """The shelf rule needs every member to have no match rows at all, so a
    record kept for its register link can never be a shelf-batch member: one
    linked member takes the whole batch out of the shelf rule, and the other
    members are then judged on subtype alone."""
    spine_rows = shelf_rows(5, subtype="Dormant Company")
    linked = spine_rows[0][0]
    spine, matches, supp, sic = tables(spine_rows, [
        match_row(linked, linked, "GB-CQC-1-1", "companyid - cqc",
                  source_b="carequalitycommission")])

    result = apply_publish_filter(spine, matches, supp, sic)

    assert result.counts["shelf_records"] == 0
    assert list(result.spine["uid"]) == [linked]
    assert set(result.excluded["reason"]) == {"subtype"}


def test_filter_leaves_a_release_with_nothing_to_remove_untouched():
    spine, matches, supp, sic = example()
    spine = spine[spine["uid"].isin(["GB-CHC-1", "GB-COH-00000002"])]
    spine = spine.reset_index(drop=True)
    matches = matches.iloc[[0, 4]].reset_index(drop=True)
    result = apply_publish_filter(spine, matches, supp.iloc[:2], sic.iloc[:1])

    pd.testing.assert_frame_equal(result.spine, spine)
    pd.testing.assert_frame_equal(result.matches, matches)
    assert result.counts["spine_removed"] == 0
    assert result.excluded.empty
    assert result.withdrawn_uids == frozenset()


# ---------------------------------------------------------------------------
# files
# ---------------------------------------------------------------------------


def write_example(folder):
    base = str(folder / "TSCS_spine")
    spine, matches, supp, sic = example()
    spine.to_csv(base + ".spine.csv", index=False)
    for table, suffix in ((matches, ".matches.csv"),
                          (supp, ".supplementary.csv"),
                          (sic, ".SIC_codes.csv")):
        with open(base + suffix, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(table.columns)
            writer.writerows(table.to_numpy().tolist())
    return base


def test_files_keep_the_unfiltered_build_and_write_the_review_log(tmp_path):
    base = write_example(tmp_path)
    suffixes = (".spine.csv", ".matches.csv", ".supplementary.csv",
                ".SIC_codes.csv")
    before = {s: open(base + s, "rb").read() for s in suffixes}

    result = publish_filter(base)

    for suffix in suffixes:
        kept = base + suffix[:-4] + ".prefilter.csv"
        assert open(kept, "rb").read() == before[suffix]
        # every published line is a line of the unfiltered file, in order
        old = iter(before[suffix].splitlines())
        assert all(line in old for line in
                   open(base + suffix, "rb").read().splitlines())
    assert list(read_str_csv(base + ".spine.csv")["uid"]) == [
        "GB-CHC-1", "GB-COH-00000002"]
    log = read_str_csv(base + ".excluded.csv")
    assert tuple(log.columns) == EXCLUDED_HEADER
    assert len(log) == 12
    assert set(log["reason"]) == {"subtype", "shelf_batch",
                                  "subtype+shelf_batch"}
    assert withdrawn_uids_from_files(
        base + ".excluded.csv", base + ".matches.prefilter.csv"
    ) >= result.withdrawn_uids


def test_files_are_not_filtered_twice(tmp_path):
    base = write_example(tmp_path)
    publish_filter(base)
    after_first = open(base + ".spine.csv", "rb").read()

    with pytest.raises(RuntimeError, match="filtered already"):
        publish_filter(base)
    assert open(base + ".spine.csv", "rb").read() == after_first


def test_publish_filter_command(tmp_path):
    base = write_example(tmp_path)

    result = CliRunner().invoke(cli, ["publish-filter", "-o", base])

    assert result.exit_code == 0, result.output
    assert "removed 12 of 14 main records" in result.output
    again = CliRunner().invoke(cli, ["publish-filter", "-o", base])
    assert again.exit_code != 0 and "filtered already" in again.output
