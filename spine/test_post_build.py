"""post-build must leave exactly the same files as the separate commands."""

import csv
from pathlib import Path

import pandas as pd
from click.testing import CliRunner

from cli import cli
from handler.all_companies_house import sic_codes_lookup
from spine.add_cso_type import add_cso_type_to_spine
from spine.release import (
    CSV_HEADERS,
    MATCHES_FILENAME,
    SPINE_FILENAME,
    SUPPLEMENTARY_FILENAME,
    format_validation_report,
    validate_release,
)
from spine.publish_filter import publish_filter, withdrawn_uids_from_files
from spine.release_io import (
    read_csv_rows,
    read_spine,
    read_spine_for_classification,
    spine_as_published,
    write_spine,
)
from spine.seed_supplementary import seed_supplementary
from spine.source_alignment import check_source_alignment, format_report
from spine.suppress_echo_matches import suppress_echo_matches
from spine.verify_build import verify_representation

CCEW = "Charity Commission for England and Wales"
CH = "Companies House"


def _write(path, header, rows, encoding="utf-8"):
    with open(path, "w", encoding=encoding, newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    return str(path)


def _make_build(root):
    """A miniature build-spine output plus everything the later steps read.

    The values are chosen to be awkward on purpose: commas, quotes and a line
    break inside fields, a literal 'NA', leading zeros and blanks.
    """
    out = root / "out"
    prior = root / "prior"
    raw = root / "raw"
    for folder in (out, prior, raw):
        folder.mkdir(parents=True)

    infile = _write(out / "source.spine.csv", ["uid", "source"], [
        ["GB-CHC-1", "ccew"],
        ["GB-COH-00000002", "CH"],
        ["GB-COH-00000003", "CH"],
        ["GB-SC-SC000004", "OSCR"],
        ["GB-NIC-100005", "ccni"],
        ["GB-COH-00000006", "CH"],
        ["GB-CQC-CQC-9", "carequalitycommission"],
    ])
    _write(out / SPINE_FILENAME, CSV_HEADERS[SPINE_FILENAME][:10], [
        ["GB-CHC-1", "ALPHA TRUST", "ALPHA TRUST", "1 HIGH STREET", "LONDON",
         "E1 1AA", "01/02/2003", "", CCEW, "False"],
        ["GB-COH-00000002", "BETA CIC", "BETA CIC", "2 HIGH STREET", "LEEDS",
         "LS1 1AA", "29/02/2024", "", CH, "True"],
        ["GB-SC-SC000004", "GAMMA, TRUST", "GAMMA TRUST", "", "", "",
         "03/04/2005", "", "Scottish Charity Register", "False"],
        ["GB-NIC-100005", "DELTA", "DELTA", "5 MAIN ST", "NA", "BT1 1AA",
         "04/05/2006", "", "Charity Commission for Northern Ireland", "False"],
        ["GB-COH-00000006", 'ST MARY\'S "OLD" CHURCH', "ST MARYS OLD CHURCH",
         "THE HALL\nCHURCH LANE", "YORK", "0123", "05/06/2007", "", CH,
         "False"],
    ])
    match_header = CSV_HEADERS[MATCHES_FILENAME]
    link = ["GB-CHC-1", "1", "ccew", "GB-CHC-1", "00000003", "CH",
            "GB-COH-00000003"]
    _write(out / MATCHES_FILENAME, match_header, [
        link + ["ftc"],
        link + ["companyid - id_in_source"],
        ["", "00000002", "CH", "GB-COH-00000002", "CQC-9",
         "carequalitycommission", "GB-CQC-CQC-9", "companyid - cqc"],
    ])
    _write(prior / MATCHES_FILENAME, match_header, [link + ["ftc"]])

    supp_header = CSV_HEADERS[SUPPLEMENTARY_FILENAME]

    def supp(uid, name, address, register, source_id):
        return [uid, name, name, address, "", "", "", "", register, source_id]

    _write(out / SUPPLEMENTARY_FILENAME, supp_header, [
        supp("GB-CHC-1", "ALPHA TRUST", "1 HIGH STREET", CCEW, "1"),
        supp("GB-COH-00000003", "ALPHA TRUST LTD", "1 HIGH STREET", CH,
             "00000003"),
    ])
    _write(prior / SUPPLEMENTARY_FILENAME, supp_header, [
        supp("GB-CHC-1", "ALPHA TRUST", "1 HIGH STREET", CCEW, "1"),
        supp("GB-CHC-1", "ALPHA, OLD NAME", "OLD\r\nADDRESS", CCEW, "1"),
        supp("GB-CHC-999", "GONE", "NOWHERE", CCEW, "999"),
        supp("GB-COH-00000003", "ALPHA (1990) LTD", "", CH, "00000003"),
    ])

    ch_all = _write(raw / "CH.all.csv",
                    ["uid", "name", "SIC", "iteration", "removeddate"], [
        ["GB-COH-00000002", "BETA CIC", "88990 - Other social work", "07/2026", ""],
        ["GB-COH-00000003", "ALPHA TRUST LTD", "85590, 8899", "07/2026", ""],
        ["GB-COH-00000006", "ST MARY", "94910", "2022", ""],
        ["GB-COH-00000006", "ST MARY", "94910", "07/2026", ""],
    ])
    ccew = _write(raw / "ccew.csv",
                  ["registered_charity_number", "linked_charity_number",
                   "charity_registration_status", "date_of_removal"],
                  [["1", "0", "Registered", ""]])
    oscr = _write(raw / "oscr.csv", ["Charity Number", "Charity Status"],
                  [["SC000004", "Active"]])
    ccni = _write(raw / "ccni.csv", ["Reg charity number", "Status"],
                  [["100005", "Received: on time"]], encoding="latin-1")
    return {
        "out": out, "prior": prior, "infile": infile, "ch_all": ch_all,
        "ccew": ccew, "oscr": oscr, "ccni": ccni,
        "base": str(out / "TSCS_spine"),
    }


def _run_separately(build):
    """The steps as spine_bash_script.sh ran them: one after another, each
    reading its inputs from disk."""
    base = build["base"]
    verify_representation([build["infile"]], base)
    sic_codes_lookup(build["ch_all"], base + ".matches.csv",
                     base + ".SIC_codes.csv")
    add_cso_type_to_spine(base + ".spine.csv", base + ".SIC_codes.csv")
    seed_supplementary(base + ".supplementary.csv", base + ".spine.csv",
                       base + ".matches.csv",
                       str(build["prior"] / SUPPLEMENTARY_FILENAME))
    suppress_echo_matches(base + ".matches.csv",
                          str(build["prior"] / MATCHES_FILENAME))
    publish_filter(base)
    validation = format_validation_report(validate_release(build["out"]))
    alignment = format_report(check_source_alignment(
        spine=Path(base + ".spine.csv"), matches=Path(base + ".matches.csv"),
        ccew=Path(build["ccew"]), oscr=Path(build["oscr"]),
        ccni=Path(build["ccni"]), companies_house=Path(build["ch_all"]),
        withheld_uids=withdrawn_uids_from_files(
            base + ".excluded.csv", base + ".matches.prefilter.csv")))
    return validation, alignment


def _post_build_args(build, *extra):
    return ["post-build", build["infile"], "-o", build["base"],
            "--ch-all", build["ch_all"],
            "--prior-release-dir", str(build["prior"]),
            "--ccew", build["ccew"], "--oscr", build["oscr"],
            "--ccni", build["ccni"], *extra]


def _csv_bytes(folder):
    return {path.name: path.read_bytes() for path in sorted(folder.glob("*.csv"))}


def _check_same_as_separate_steps(tmp_path, *extra):
    serial = _make_build(tmp_path / "serial")
    combined = _make_build(tmp_path / "combined")

    validation, alignment = _run_separately(serial)
    result = CliRunner().invoke(cli, _post_build_args(combined, *extra))
    assert result.exit_code == 0, result.output

    expected = _csv_bytes(serial["out"])
    assert _csv_bytes(combined["out"]) == expected
    assert {"TSCS_spine.SIC_codes.csv", "TSCS_spine.supplementary.preseed.csv",
            "TSCS_spine.matches.preecho.csv",
            "TSCS_spine.matches.suppressed-echo.csv",
            "TSCS_spine.spine.prefilter.csv",
            "TSCS_spine.matches.prefilter.csv",
            "TSCS_spine.supplementary.prefilter.csv",
            "TSCS_spine.SIC_codes.prefilter.csv",
            "TSCS_spine.excluded.csv"} <= set(expected)
    # nothing in the miniature build is withheld from publication
    for name in ("spine", "matches", "supplementary", "SIC_codes"):
        assert (expected["TSCS_spine.%s.csv" % name]
                == expected["TSCS_spine.%s.prefilter.csv" % name])
    # one echo row suppressed, two prior supplementary rows seeded
    assert len(read_csv_rows(combined["base"] + ".matches.csv")[1]) == 2
    assert len(read_csv_rows(combined["base"] + ".supplementary.csv")[1]) == 4

    def localise(text, build):
        return text.replace(str(build["out"].resolve()), "<out>").replace(
            str(build["out"]), "<out>")

    saved_validation = (combined["out"] / "release-validation.txt").read_text()
    saved_alignment = (combined["out"] / "source-alignment.txt").read_text()
    assert localise(saved_validation, combined) == localise(validation, serial) + "\n"
    assert localise(saved_alignment, combined) == localise(alignment, serial) + "\n"
    assert validation.splitlines()[1] in result.output


def test_post_build_matches_the_separate_commands_byte_for_byte(tmp_path):
    _check_same_as_separate_steps(tmp_path)


def test_post_build_validating_from_disk_gives_the_same_result(tmp_path):
    _check_same_as_separate_steps(tmp_path, "--validate-from-disk")


def _add_unpublished_companies(build):
    """A dormant company (active at Companies House, with an absorbed
    company and historical rows) and a property management company."""
    base = build["base"]

    def append(path, rows):
        with open(path, "a", encoding="utf-8", newline="") as handle:
            csv.writer(handle).writerows(rows)

    append(build["infile"], [["GB-COH-00000007", "CH"], ["GB-COH-00000008", "CH"],
                             ["GB-COH-00000009", "CH"]])
    append(base + ".spine.csv", [
        ["GB-COH-00000007", "SLEEPY LTD", "SLEEPY LTD", "7 LOW ROAD", "HULL",
         "HU1 1AA", "06/07/2008", "", CH, "False"],
        ["GB-COH-00000008", "THE FLATS MANAGEMENT COMPANY LIMITED",
         "THE FLATS MANAGEMENT COMPANY LIMITED", "8 LOW ROAD", "HULL",
         "HU1 1AB", "07/08/2009", "", CH, "False"],
    ])
    append(base + ".matches.csv", [
        ["GB-COH-00000007", "00000007", "CH", "GB-COH-00000007", "00000009",
         "CH", "GB-COH-00000009", "name - crossborder"],
        ["", "00000002", "CH", "GB-COH-00000002", "00000008", "CH",
         "GB-COH-00000008", "name - housing"],
    ])
    append(base + ".supplementary.csv", [
        ["GB-COH-00000007", "SLEEPY OLD NAME", "SLEEPY OLD NAME", "", "", "",
         "", "", CH, "00000007"],
        ["GB-COH-00000009", "SLEEPY TWO", "SLEEPY TWO", "", "", "", "", "",
         CH, "00000009"],
    ])
    append(build["ch_all"], [
        ["GB-COH-00000007", "SLEEPY LTD", "99999 - Dormant Company", "07/2026", ""],
        ["GB-COH-00000008", "THE FLATS", "98000", "07/2026", ""],
        ["GB-COH-00000009", "SLEEPY TWO", "99999", "07/2026", ""],
    ])


def test_post_build_withholds_unpublished_records_and_keeps_the_full_build(tmp_path):
    plain = _make_build(tmp_path / "plain")
    build = _make_build(tmp_path / "filtered")
    _add_unpublished_companies(build)

    result = CliRunner().invoke(cli, _post_build_args(build))
    assert result.exit_code == 0, result.output
    assert CliRunner().invoke(cli, _post_build_args(plain)).exit_code == 0

    base = build["base"]
    # published: exactly what the build without those companies publishes
    for name in ("spine", "matches", "supplementary"):
        assert (Path("%s.%s.csv" % (base, name)).read_bytes()
                == Path("%s.%s.csv" % (plain["base"], name)).read_bytes())
    published = "".join(
        Path("%s.%s.csv" % (base, name)).read_text(encoding="utf-8")
        for name in ("spine", "matches", "supplementary", "SIC_codes"))
    for uid in ("GB-COH-00000007", "GB-COH-00000008", "GB-COH-00000009"):
        assert uid not in published
    # the full internal build is kept
    kept = read_spine(base + ".spine.prefilter.csv")
    assert {"Dormant Company", "Property Management Company"} <= set(
        kept["cso_subtype"])
    assert len(read_csv_rows(base + ".matches.prefilter.csv")[1]) == 4
    # review log
    header, rows = read_csv_rows(base + ".excluded.csv")
    log = {row[0]: dict(zip(header, row)) for row in rows}
    assert set(log) == {"GB-COH-00000007", "GB-COH-00000008"}
    assert log["GB-COH-00000007"]["reason"] == "subtype"
    assert log["GB-COH-00000007"]["primary_sic"] == "99999"
    # both reports cover the published files and explain the difference
    assert "removed 2 of 7 main records" in result.output
    validation = (build["out"] / "release-validation.txt").read_text()
    assert "TSCS_spine.spine.csv: 5 logical rows" in validation
    alignment = (build["out"] / "source-alignment.txt").read_text()
    assert "Source-alignment gate: PASS" in alignment
    assert "3 active record(s) deliberately not published" in alignment


def test_post_build_refuses_to_filter_twice(tmp_path):
    build = _make_build(tmp_path)
    Path(build["base"] + ".spine.prefilter.csv").write_text("uid\n")
    before = _csv_bytes(build["out"])

    result = CliRunner().invoke(cli, _post_build_args(build))

    assert result.exit_code != 0
    assert "filtered already" in result.output
    # stopped before any file was rewritten
    assert _csv_bytes(build["out"]) == before


def test_post_build_stops_before_writing_when_an_input_uid_is_missing(tmp_path):
    build = _make_build(tmp_path)
    with open(build["infile"], "a", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerow(["GB-CHC-404", "ccew"])
    before = _csv_bytes(build["out"])

    result = CliRunner().invoke(cli, _post_build_args(build))

    assert result.exit_code != 0
    assert "GB-CHC-404" in result.output
    assert _csv_bytes(build["out"]) == before


def test_post_build_exits_one_and_saves_the_report_when_alignment_fails(tmp_path):
    build = _make_build(tmp_path)
    # an active charity the spine does not hold at all
    with open(build["ccew"], "a", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerow(["777", "0", "Registered", ""])

    result = CliRunner().invoke(cli, _post_build_args(build))

    assert result.exit_code == 1
    assert "GB-CHC-777" in (build["out"] / "source-alignment.txt").read_text()


def test_spine_as_published_equals_rereading_the_written_file(tmp_path):
    build = _make_build(tmp_path)
    path = build["base"] + ".spine.csv"
    spine = read_spine_for_classification(path)
    spine["is_cic"] = spine["is_cic"].astype(str).str.lower() == "true"
    write_spine(spine, path)

    pd.testing.assert_frame_equal(
        spine_as_published(spine, path), read_spine(path), check_dtype=False)
    # the awkward cells survive: a literal NA is blanked by the classification
    # reader (as it always has been) and the text view agrees with the file
    reread = read_spine(path)
    assert reread.loc[3, "city"] == ""
    assert reread.loc[4, "postcode"] == "0123"


def test_spine_as_published_rereads_when_a_column_is_not_text(tmp_path):
    path = tmp_path / "s.csv"
    _write(path, ["uid", "postcode"], [["GB-CHC-1", "0123"], ["GB-CHC-2", ""]])
    spine = read_spine_for_classification(path)  # postcode inferred as number
    write_spine(spine, path)

    pd.testing.assert_frame_equal(
        spine_as_published(spine, path), read_spine(path), check_dtype=False)
