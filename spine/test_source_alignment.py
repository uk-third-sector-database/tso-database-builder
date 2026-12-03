import csv
import io

import pytest

from spine.source_alignment import (
    SourceAlignmentInputError,
    active_ccew_uids,
    active_companies_house_uids,
    check_source_alignment,
    load_absorption_parents,
    main,
    parse_iteration,
)


def write_csv(path, fields, rows, encoding="utf-8"):
    with path.open("w", newline="", encoding=encoding) as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def make_sources(tmp_path):
    spine = tmp_path / "TSCS_spine.spine.csv"
    write_csv(
        spine,
        ("uid", "removeddate"),
        (
            {"uid": "GB-CHC-1", "removeddate": "01/01/2020"},
            {"uid": "GB-CHC-2", "removeddate": "01/01/2020"},
            {"uid": "GB-SC-SC1", "removeddate": ""},
            {"uid": "GB-NIC-1", "removeddate": "02/02/2020"},
            {"uid": "GB-NIC-2", "removeddate": "02/02/2020"},
            {"uid": "GB-COH-1", "removeddate": "03/03/2020"},
            {"uid": "GB-COH-2", "removeddate": "03/03/2020"},
        ),
    )

    matches = tmp_path / "TSCS_spine.matches.csv"
    write_csv(
        matches,
        ("uid", "orgA_uid", "orgB_uid"),
        (
            # A real consolidation: the active source child resolves to the
            # removed effective parent and must be flagged.
            {
                "uid": "GB-CHC-2",
                "orgA_uid": "GB-CHC-2",
                "orgB_uid": "GB-CHC-3",
            },
            # Association-only: the blank uid must not absorb GB-CHC-999.
            {
                "uid": "",
                "orgA_uid": "GB-CHC-2",
                "orgB_uid": "GB-CHC-999",
            },
        ),
    )

    ccew = tmp_path / "ccew.csv"
    ccew_fields = (
        "registered_charity_number",
        "linked_charity_number",
        "charity_registration_status",
        "date_of_removal",
    )
    write_csv(
        ccew,
        ccew_fields,
        (
            # Active primary: violation.
            {
                "registered_charity_number": "1",
                "linked_charity_number": "0",
                "charity_registration_status": "Registered",
                "date_of_removal": "",
            },
            # Removed primary: not part of the active comparison.
            {
                "registered_charity_number": "2",
                "linked_charity_number": "0",
                "charity_registration_status": "Removed",
                "date_of_removal": "2020-01-01",
            },
            # Active linked branch: not the authoritative primary -0 row.
            {
                "registered_charity_number": "2",
                "linked_charity_number": "1",
                "charity_registration_status": "Registered",
                "date_of_removal": "",
            },
            # Active and genuinely absorbed through a nonblank matches.uid.
            {
                "registered_charity_number": "3",
                "linked_charity_number": "0",
                "charity_registration_status": "Registered",
                "date_of_removal": "",
            },
            # Active and association-linked only: it remains unresolved.
            {
                "registered_charity_number": "999",
                "linked_charity_number": "0",
                "charity_registration_status": "Registered",
                "date_of_removal": "",
            },
        ),
    )

    oscr = tmp_path / "oscr.csv"
    write_csv(
        oscr,
        ("Charity Number", "Charity Status"),
        ({"Charity Number": "SC1", "Charity Status": "Active"},),
    )

    ccni = tmp_path / "ccni.csv"
    write_csv(
        ccni,
        ("Reg charity number", "Status"),
        (
            {"Reg charity number": "1", "Status": "Received: on time"},
            {"Reg charity number": "2", "Status": "Removed"},
        ),
        encoding="latin-1",
    )

    companies_house = tmp_path / "CH.all.csv"
    write_csv(
        companies_house,
        ("uid", "iteration", "removeddate"),
        (
            # A date-specific active refresh outranks a monthly removed row.
            {
                "uid": "GB-COH-1",
                "iteration": "07/2026",
                "removeddate": "01/07/2026",
            },
            {
                "uid": "GB-COH-1",
                "iteration": "18/07/2026",
                "removeddate": "",
            },
            # Equal-date removal wins, so this is not active.
            {
                "uid": "GB-COH-2",
                "iteration": "07/2026",
                "removeddate": "",
            },
            {
                "uid": "GB-COH-2",
                "iteration": "07/2026",
                "removeddate": "03/07/2026",
            },
        ),
    )
    return spine, matches, ccew, oscr, ccni, companies_house


def test_population_gate_resolves_absorbed_but_not_association_only(tmp_path):
    paths = make_sources(tmp_path)

    report = check_source_alignment(
        spine=paths[0],
        matches=paths[1],
        ccew=paths[2],
        oscr=paths[3],
        ccni=paths[4],
        companies_house=paths[5],
    )

    assert not report.passed
    assert report.false_removed_source_count == 4
    assert report.false_removed_count == 4
    assert report.unresolved_count == 1
    by_source = {result.source: result for result in report.results}
    assert by_source["CCEW"].false_removed_links == (
        ("GB-CHC-1", "GB-CHC-1"),
        ("GB-CHC-3", "GB-CHC-2"),
    )
    assert by_source["CCEW"].false_removed_uids == (
        "GB-CHC-1",
        "GB-CHC-2",
    )
    assert by_source["CCEW"].unresolved_source_uids == ("GB-CHC-999",)
    assert by_source["OSCR"].false_removed_uids == ()
    assert by_source["CCNI"].false_removed_uids == ("GB-NIC-1",)
    assert by_source["Companies House"].false_removed_uids == (
        "GB-COH-1",
    )
    assert by_source["CCEW"].active_source_uids == 3
    assert by_source["CCEW"].active_direct_spine_uids == 1
    assert by_source["CCEW"].active_effective_source_uids == 2
    assert by_source["CCEW"].active_effective_parent_uids == 2


def test_absorption_loader_skips_blank_uid_and_rejects_conflicts(tmp_path):
    final = {
        "GB-CHC-1": "",
        "GB-CHC-2": "",
    }
    association = tmp_path / "association.csv"
    write_csv(
        association,
        ("uid", "orgA_uid", "orgB_uid"),
        (
            {
                "uid": "",
                "orgA_uid": "GB-CHC-1",
                "orgB_uid": "GB-CQC-1",
            },
        ),
    )
    assert load_absorption_parents(association, final) == {}

    conflicting = tmp_path / "conflicting.csv"
    write_csv(
        conflicting,
        ("uid", "orgA_uid", "orgB_uid"),
        (
            {
                "uid": "GB-CHC-1",
                "orgA_uid": "GB-CHC-1",
                "orgB_uid": "GB-CHC-999",
            },
            {
                "uid": "GB-CHC-2",
                "orgA_uid": "GB-CHC-2",
                "orgB_uid": "GB-CHC-999",
            },
        ),
    )
    with pytest.raises(SourceAlignmentInputError, match="conflicting parents"):
        load_absorption_parents(conflicting, final)


def test_ch_iteration_parsing_and_conservative_ties(tmp_path):
    assert str(parse_iteration("2022")) == "2022-01-01"
    assert str(parse_iteration("07/2026")) == "2026-07-01"
    assert str(parse_iteration("18/07/2026")) == "2026-07-18"

    path = tmp_path / "CH.all.csv"
    write_csv(
        path,
        ("uid", "iteration", "removeddate"),
        (
            {"uid": "GB-COH-1", "iteration": "2022", "removeddate": ""},
            {
                "uid": "GB-COH-1",
                "iteration": "07/2026",
                "removeddate": "01/07/2026",
            },
            {
                "uid": "GB-COH-1",
                "iteration": "18/07/2026",
                "removeddate": "",
            },
            {"uid": "GB-COH-2", "iteration": "07/2026", "removeddate": ""},
            {
                "uid": "GB-COH-2",
                "iteration": "07/2026",
                "removeddate": "02/07/2026",
            },
        ),
    )

    assert active_companies_house_uids(path) == {"GB-COH-1"}


def test_ch_historical_bootstrap_blank_status_is_not_current_active(tmp_path):
    path = tmp_path / "CH.all.csv"
    write_csv(
        path,
        ("uid", "iteration", "removeddate"),
        (
            {
                "uid": "GB-COH-CE000001",
                "iteration": "2022",
                "removeddate": "",
            },
            {
                "uid": "GB-COH-1",
                "iteration": "07/2026",
                "removeddate": "",
            },
        ),
    )

    assert active_companies_house_uids(path) == {"GB-COH-1"}


def test_ch_ce_cio_status_is_deferred_to_ccew(tmp_path):
    path = tmp_path / "CH.all.csv"
    write_csv(
        path,
        ("uid", "iteration", "removeddate"),
        (
            {
                "uid": "GB-COH-CE000001",
                "iteration": "07/2026",
                "removeddate": "",
            },
            {
                "uid": "GB-COH-1",
                "iteration": "07/2026",
                "removeddate": "",
            },
        ),
    )

    assert active_companies_house_uids(path) == {"GB-COH-1"}


def test_ch_gate_requires_a_monthly_bulk_snapshot(tmp_path):
    path = tmp_path / "CH.all.csv"
    write_csv(
        path,
        ("uid", "iteration", "removeddate"),
        (
            {
                "uid": "GB-COH-1",
                "iteration": "18/07/2026",
                "removeddate": "",
            },
        ),
    )

    with pytest.raises(SourceAlignmentInputError, match="no MM/YYYY"):
        active_companies_house_uids(path)


def test_ccew_rejects_contradictory_current_status(tmp_path):
    path = tmp_path / "ccew.csv"
    write_csv(
        path,
        (
            "registered_charity_number",
            "linked_charity_number",
            "charity_registration_status",
            "date_of_removal",
        ),
        (
            {
                "registered_charity_number": "1",
                "linked_charity_number": "0",
                "charity_registration_status": "Registered",
                "date_of_removal": "2020-01-01",
            },
        ),
    )

    with pytest.raises(
        SourceAlignmentInputError, match="contradictory status/removal"
    ):
        active_ccew_uids(path)


def test_cli_returns_one_for_alignment_failure(tmp_path):
    paths = make_sources(tmp_path)
    stdout = io.StringIO()
    stderr = io.StringIO()
    result = main(
        [
            "--spine",
            str(paths[0]),
            "--matches",
            str(paths[1]),
            "--ccew",
            str(paths[2]),
            "--oscr",
            str(paths[3]),
            "--ccni",
            str(paths[4]),
            "--companies-house",
            str(paths[5]),
        ],
        stdout=stdout,
        stderr=stderr,
    )

    assert result == 1
    assert "Source-alignment gate: FAIL" in stdout.getvalue()
    assert "Total unresolved active source UIDs: 1" in stdout.getvalue()
    assert "Total false-removed active source UIDs: 4" in stdout.getvalue()
    assert "Unique false-removed effective parents: 4" in stdout.getvalue()
    assert stderr.getvalue() == ""


def test_bad_ch_iteration_is_an_input_error(tmp_path):
    path = tmp_path / "CH.all.csv"
    write_csv(
        path,
        ("uid", "iteration", "removeddate"),
        (
            {
                "uid": "GB-COH-1",
                "iteration": "July 2026",
                "removeddate": "",
            },
        ),
    )

    with pytest.raises(SourceAlignmentInputError, match="expected YYYY"):
        active_companies_house_uids(path)


def test_ch_society_record_is_deferred_to_fca_deregistration():
    from spine.source_alignment import _compare_source

    final_spine = {
        "GB-MPR-17815R": "19/08/2024",   # FCA-deregistered society
        "GB-CHC-1": "01/01/2020",        # removed charity
    }
    parents = {
        "GB-COH-IP17815R": "GB-MPR-17815R",
        "GB-COH-05123456": "GB-MPR-17815R",
        "GB-COH-RS000001": "GB-CHC-1",
    }
    result = _compare_source(
        "Companies House", set(parents), final_spine, parents
    )

    assert result.fca_deferred_links == (("GB-COH-IP17815R", "GB-MPR-17815R"),)
    # an ordinary company inside the society, and a society record inside a
    # charity, are still reported as false-removed
    assert result.false_removed_links == (
        ("GB-COH-05123456", "GB-MPR-17815R"),
        ("GB-COH-RS000001", "GB-CHC-1"),
    )

    # the exception belongs to the Companies House comparison only
    other = _compare_source("OSCR", {"GB-COH-IP17815R"}, final_spine, parents)
    assert other.fca_deferred_links == ()


def test_in_memory_check_agrees_with_the_file_based_check(tmp_path):
    from spine.release_io import read_str_csv
    from spine.source_alignment import check_source_alignment_frames

    spine, matches, ccew, oscr, ccni, companies_house = make_sources(tmp_path)
    sources = dict(ccew=ccew, oscr=oscr, ccni=ccni,
                   companies_house=companies_house)

    from_files = check_source_alignment(spine=spine, matches=matches, **sources)
    from_frames = check_source_alignment_frames(
        spine_frame=read_str_csv(spine), matches_frame=read_str_csv(matches),
        spine=spine, matches=matches, **sources)

    assert from_frames == from_files


def test_ch_status_reader_parses_only_the_three_needed_columns(tmp_path):
    from spine.source_alignment import read_companies_house_status

    path = tmp_path / "CH.all.csv"
    write_csv(
        path,
        ("uid", "organisationname", "SIC", "iteration", "removeddate"),
        ({"uid": "GB-COH-00000001", "organisationname": "A, B", "SIC": "1",
          "iteration": "07/2026", "removeddate": ""},),
    )

    frame = read_companies_house_status(path)

    assert sorted(frame.columns) == ["iteration", "removeddate", "uid"]
    assert active_companies_house_uids(path) == {"GB-COH-00000001"}

    write_csv(path, ("uid", "iteration"), ({"uid": "x", "iteration": "2022"},))
    with pytest.raises(SourceAlignmentInputError, match="removeddate"):
        active_companies_house_uids(path)


def test_deliberately_unpublished_records_are_not_unresolved(tmp_path):
    from spine.source_alignment import _compare_source, format_report

    paths = make_sources(tmp_path)
    kwargs = dict(spine=paths[0], matches=paths[1], ccew=paths[2],
                  oscr=paths[3], ccni=paths[4], companies_house=paths[5])

    plain = check_source_alignment(**kwargs)
    withheld = check_source_alignment(
        **kwargs, withheld_uids={"GB-CHC-999", "GB-CHC-1"})

    by_source = {result.source: result for result in withheld.results}
    assert plain.unresolved_count == 1
    assert withheld.unresolved_count == 0
    assert by_source["CCEW"].withheld_source_uids == ("GB-CHC-999",)
    # a record that IS in the spine is still checked in full
    assert ("GB-CHC-1", "GB-CHC-1") in by_source["CCEW"].false_removed_links
    assert "1 active record(s) deliberately not published" in format_report(withheld)
    assert "deliberately not published" not in format_report(plain)

    result = _compare_source(
        "Companies House", {"GB-COH-1", "GB-COH-2"}, {"GB-COH-1": ""}, {},
        frozenset({"GB-COH-2"}))
    assert result.unresolved_source_uids == ()
    assert result.withheld_source_uids == ("GB-COH-2",)


def test_cli_reads_the_filter_by_products(tmp_path):
    paths = make_sources(tmp_path)
    excluded = tmp_path / "TSCS_spine.excluded.csv"
    write_csv(excluded, ("uid",), ({"uid": "GB-COH-77"},))
    prefilter = tmp_path / "TSCS_spine.matches.prefilter.csv"
    write_csv(prefilter, ("uid", "orgA_uid", "orgB_uid"), (
        {"uid": "GB-COH-77", "orgA_uid": "GB-COH-77", "orgB_uid": "GB-CHC-999"},
    ))
    args = ["--spine", str(paths[0]), "--matches", str(paths[1]),
            "--ccew", str(paths[2]), "--oscr", str(paths[3]),
            "--ccni", str(paths[4]), "--companies-house", str(paths[5])]

    out, err = io.StringIO(), io.StringIO()
    assert main(args + ["--excluded", str(excluded)], stdout=out, stderr=err) == 2
    assert "must be given together" in err.getvalue()

    out = io.StringIO()
    main(args + ["--excluded", str(excluded),
                 "--prefilter-matches", str(prefilter)], stdout=out, stderr=err)
    assert "Total unresolved active source UIDs: 0" in out.getvalue()
    assert "deliberately not published" in out.getvalue()
