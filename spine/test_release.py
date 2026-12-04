import csv
import hashlib
import zipfile

import pytest

from spine.release import (
    CSV_HEADERS,
    GUIDANCE_HTML_FILENAME,
    GUIDANCE_PDF_FILENAME,
    INTERNAL_DIRNAME,
    INTERNAL_FILENAMES,
    LICENCE_FILENAME,
    MATCHES_FILENAME,
    PAYLOAD_FILENAMES,
    SIC_FILENAME,
    SPINE_FILENAME,
    SUPPLEMENTARY_FILENAME,
    TRANSPORT_ZIP_FILENAME,
    ReleasePackagingError,
    ReleaseValidationError,
    prepare_release,
    validate_release,
)


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def make_valid_release(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    write_csv(
        data_dir / SPINE_FILENAME,
        CSV_HEADERS[SPINE_FILENAME],
        [
            [
                "GB-CHC-1",
                "ALPHA TRUST",
                "ALPHA TRUST",
                "1 HIGH STREET",
                "LONDON",
                "E1 1AA",
                "01/02/2003",
                "",
                "Charity Commission for England and Wales",
                "False",
                "Charity",
                "Charity",
            ],
            [
                "GB-COH-00000002",
                "BETA CIC",
                "BETA CIC",
                "2 HIGH STREET",
                "LEEDS",
                "LS1 1AA",
                "29/02/2024",
                "05/06/2025",
                "Companies House",
                "True",
                "CIC",
                "CIC",
            ],
        ],
    )
    write_csv(
        data_dir / MATCHES_FILENAME,
        CSV_HEADERS[MATCHES_FILENAME],
        [
            [
                "GB-CHC-1",
                "1-0",
                "ccew",
                "GB-CHC-1",
                "SC000003",
                "OSCR",
                "GB-SC-SC000003",
                "name - crossborder",
            ],
            [
                "",
                "00000002",
                "CH",
                "GB-COH-00000002",
                "CQC-9",
                "carequalitycommission",
                "GB-CQC-CQC-9",
                "companyid - cqc",
            ],
        ],
    )
    write_csv(
        data_dir / SUPPLEMENTARY_FILENAME,
        CSV_HEADERS[SUPPLEMENTARY_FILENAME],
        [
            [
                "GB-SC-SC000003",
                "ALPHA TRUST SCOTLAND",
                "ALPHA TRUST SCOTLAND",
                "3 HIGH STREET",
                "EDINBURGH",
                "EH1 1AA",
                "03/04/2005",
                "",
                "Office of the Scottish Charity Regulator",
                "SC000003",
            ]
        ],
    )
    write_csv(
        data_dir / SIC_FILENAME,
        CSV_HEADERS[SIC_FILENAME],
        [
            ["GB-CHC-1", "88990"],
            ["GB-CQC-CQC-9", "1234"],
        ],
    )
    return data_dir


def make_guidance_files(tmp_path):
    guidance_dir = tmp_path / "guidance"
    guidance_dir.mkdir()
    html = guidance_dir / GUIDANCE_HTML_FILENAME
    html.write_text(
        "<!doctype html><title>TSCS guidance</title>"
        "<p>Spine 2; matches 2; supplementary 1; SIC 2; "
        "active 1; removed 1.</p>\n",
        "utf-8",
    )
    pdf = guidance_dir / GUIDANCE_PDF_FILENAME
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    licence = guidance_dir / LICENCE_FILENAME
    licence.write_text("Open licence terms.\n", "utf-8")
    return html, pdf, licence


def read_csv_rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def test_validate_release_reports_logical_counts_hashes_and_uid_universe(
    tmp_path,
):
    data_dir = make_valid_release(tmp_path)

    result = validate_release(data_dir)

    assert result.files[SPINE_FILENAME].rows == 2
    assert result.files[MATCHES_FILENAME].rows == 2
    assert result.files[SUPPLEMENTARY_FILENAME].rows == 1
    assert result.files[SIC_FILENAME].rows == 2
    assert result.metrics["spine_uids"] == 2
    assert result.metrics["release_uids"] == 4
    assert result.metrics["active_spine_rows"] == 1
    assert result.metrics["removed_spine_rows"] == 1
    assert result.metrics["four_digit_sic_rows"] == 1
    assert result.metrics["five_digit_sic_rows"] == 1
    expected_hash = hashlib.sha256(
        (data_dir / SPINE_FILENAME).read_bytes()
    ).hexdigest()
    assert result.files[SPINE_FILENAME].sha256 == expected_hash
    assert any("blank optional uid" in warning for warning in result.warnings)


def test_validate_release_handles_embedded_newlines_as_one_logical_row(
    tmp_path,
):
    data_dir = make_valid_release(tmp_path)
    rows = read_csv_rows(data_dir / SUPPLEMENTARY_FILENAME)
    rows[1][3] = "LINE ONE\nLINE TWO"
    write_csv(
        data_dir / SUPPLEMENTARY_FILENAME,
        CSV_HEADERS[SUPPLEMENTARY_FILENAME],
        rows[1:],
    )

    result = validate_release(data_dir)

    assert result.files[SUPPLEMENTARY_FILENAME].rows == 1


def test_validate_release_warns_when_removal_predates_registration(tmp_path):
    data_dir = make_valid_release(tmp_path)
    rows = read_csv_rows(data_dir / SPINE_FILENAME)
    rows[1][7] = "31/12/2002"
    write_csv(
        data_dir / SPINE_FILENAME,
        CSV_HEADERS[SPINE_FILENAME],
        rows[1:],
    )

    result = validate_release(data_dir)

    assert result.metrics["removed_before_registered_rows"] == 1
    assert any(
        "removeddate earlier than registerdate" in warning
        for warning in result.warnings
    )


def test_validate_release_rejects_structure_dates_and_references(tmp_path):
    data_dir = make_valid_release(tmp_path)

    spine_rows = read_csv_rows(data_dir / SPINE_FILENAME)
    spine_rows[1][6] = "31/02/2024"
    write_csv(
        data_dir / SPINE_FILENAME,
        CSV_HEADERS[SPINE_FILENAME],
        spine_rows[1:],
    )

    match_rows = read_csv_rows(data_dir / MATCHES_FILENAME)
    match_rows.append(
        [
            "GB-CHC-1",
            "SC000003",
            "OSCR",
            "GB-SC-SC000003",
            "1-0",
            "ccew",
            "GB-CHC-1",
            "name - crossborder",
        ]
    )
    write_csv(
        data_dir / MATCHES_FILENAME,
        CSV_HEADERS[MATCHES_FILENAME],
        match_rows[1:],
    )

    supplementary_rows = read_csv_rows(
        data_dir / SUPPLEMENTARY_FILENAME
    )
    supplementary_rows.append(
        [
            "GB-CHC-999",
            "OUTSIDE",
            "OUTSIDE",
            "",
            "",
            "",
            "",
            "",
            "Test",
            "",
        ]
    )
    write_csv(
        data_dir / SUPPLEMENTARY_FILENAME,
        CSV_HEADERS[SUPPLEMENTARY_FILENAME],
        supplementary_rows[1:],
    )

    sic_rows = read_csv_rows(data_dir / SIC_FILENAME)
    sic_rows.append(["GB-CHC-1", "12345, 67890"])
    write_csv(
        data_dir / SIC_FILENAME,
        CSV_HEADERS[SIC_FILENAME],
        sic_rows[1:],
    )

    with pytest.raises(ReleaseValidationError) as exc_info:
        validate_release(data_dir)

    message = str(exc_info.value)
    assert "impossible registerdate" in message
    assert "not a spine uid" in message
    assert "repeats the unordered endpoint pair and match_type" in message
    assert "outside the release uid universe" in message
    assert "one nonblank 4- or 5-digit code" in message


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("cso_type", "", "blank cso_type"),
        ("cso_type", "Company", "expected one of"),
        ("cso_subtype", "", "blank cso_subtype"),
        ("cso_subtype", "Registered charity", "expected one of"),
        ("cso_subtype", "CIC", "must pass through"),
        ("is_cic", "yes", "expected 'True' or 'False'"),
        ("source_register", "Unknown register", "expected one of"),
    ],
)
def test_validate_release_enforces_cso_classification(
    tmp_path, field, value, message
):
    data_dir = make_valid_release(tmp_path)
    rows = read_csv_rows(data_dir / SPINE_FILENAME)
    rows[1][CSV_HEADERS[SPINE_FILENAME].index(field)] = value
    write_csv(
        data_dir / SPINE_FILENAME,
        CSV_HEADERS[SPINE_FILENAME],
        rows[1:],
    )

    with pytest.raises(ReleaseValidationError, match=message):
        validate_release(data_dir)


def test_validate_release_rejects_unknown_match_type(tmp_path):
    data_dir = make_valid_release(tmp_path)
    rows = read_csv_rows(data_dir / MATCHES_FILENAME)
    rows[1][-1] = "manual guess"
    write_csv(
        data_dir / MATCHES_FILENAME,
        CSV_HEADERS[MATCHES_FILENAME],
        rows[1:],
    )

    with pytest.raises(ReleaseValidationError, match="match_type"):
        validate_release(data_dir)


@pytest.mark.parametrize(
    ("filename", "bad_header"),
    [
        (SPINE_FILENAME, ("uid",)),
        (MATCHES_FILENAME, tuple(reversed(CSV_HEADERS[MATCHES_FILENAME]))),
        (SUPPLEMENTARY_FILENAME, CSV_HEADERS[SUPPLEMENTARY_FILENAME][:-1]),
        (SIC_FILENAME, ("SIC", "uid")),
    ],
)
def test_validate_release_rejects_noncanonical_headers(
    tmp_path, filename, bad_header
):
    data_dir = make_valid_release(tmp_path)
    write_csv(data_dir / filename, bad_header, [])

    with pytest.raises(ReleaseValidationError, match="header is"):
        validate_release(data_dir)


def test_validate_release_rejects_width_duplicate_uid_and_duplicate_sic(
    tmp_path,
):
    data_dir = make_valid_release(tmp_path)

    with (data_dir / SPINE_FILENAME).open(
        "a", encoding="utf-8", newline=""
    ) as handle:
        csv.writer(handle).writerow(["GB-CHC-1"])
    with (data_dir / SIC_FILENAME).open(
        "a", encoding="utf-8", newline=""
    ) as handle:
        csv.writer(handle).writerow(["GB-CHC-1", "88990"])

    with pytest.raises(ReleaseValidationError) as exc_info:
        validate_release(data_dir)

    message = str(exc_info.value)
    assert "has 1 field(s); expected 12" in message
    assert "duplicates uid/SIC pair" in message

    # A complete duplicate spine row exercises the uid uniqueness check.
    spine_rows = read_csv_rows(data_dir / SPINE_FILENAME)
    write_csv(
        data_dir / SPINE_FILENAME,
        CSV_HEADERS[SPINE_FILENAME],
        [spine_rows[1], spine_rows[1]],
    )
    with pytest.raises(ReleaseValidationError, match="duplicates spine uid"):
        validate_release(data_dir)


def test_validate_release_rejects_exact_duplicate_supplementary_row(tmp_path):
    data_dir = make_valid_release(tmp_path)
    rows = read_csv_rows(data_dir / SUPPLEMENTARY_FILENAME)
    write_csv(
        data_dir / SUPPLEMENTARY_FILENAME,
        CSV_HEADERS[SUPPLEMENTARY_FILENAME],
        [rows[1], rows[1]],
    )

    with pytest.raises(ReleaseValidationError, match="exact duplicate"):
        validate_release(data_dir)


def test_prepare_release_is_deterministic_and_uses_exact_member_whitelist(
    tmp_path,
):
    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    # This must never leak into either payload directory or transport ZIP.
    (data_dir / "TSCS_spine.matches.preecho.csv").write_text(
        "not,published\n", "utf-8"
    )

    first = prepare_release(
        data_dir, html, pdf, licence, tmp_path / "release-one"
    )
    second = prepare_release(
        data_dir, html, pdf, licence, tmp_path / "release-two"
    )

    expected_directory_members = set(PAYLOAD_FILENAMES) | {
        TRANSPORT_ZIP_FILENAME
    }
    assert {path.name for path in first.output_dir.iterdir()} == (
        expected_directory_members
    )
    with zipfile.ZipFile(first.transport_zip) as archive:
        assert archive.namelist() == list(PAYLOAD_FILENAMES)
    assert first.transport_zip.read_bytes() == second.transport_zip.read_bytes()


def test_prepare_release_rejects_stale_guidance_counts(tmp_path):
    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    html.write_text("<!doctype html><p>Old release: 999,999</p>\n", "utf-8")

    with pytest.raises(ReleasePackagingError, match="guidance HTML is stale"):
        prepare_release(
            data_dir, html, pdf, licence, tmp_path / "stale-release"
        )


def test_prepare_release_refuses_overwrite_and_can_omit_zip(tmp_path):
    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    output_dir = tmp_path / "release"

    result = prepare_release(
        data_dir,
        html,
        pdf,
        licence,
        output_dir,
        create_zip=False,
    )
    assert result.transport_zip is None
    assert {path.name for path in output_dir.iterdir()} == set(
        PAYLOAD_FILENAMES
    )

    with pytest.raises(ReleasePackagingError, match="refusing to overwrite"):
        prepare_release(data_dir, html, pdf, licence, output_dir)


def test_match_type_lists_cannot_drift():
    # MATCHTYPE_ORDER (the build's rule precedence) and MATCH_TYPES (the release
    # validator's allowed values) are maintained by hand in two modules. A match
    # type added to one and not the other either loses its precedence or fails
    # release validation, so they must always hold exactly the same names.
    from spine.build_public_spine import MATCHTYPE_ORDER
    from spine.release import MATCH_TYPES

    assert set(MATCHTYPE_ORDER) == set(MATCH_TYPES)
    assert len(MATCHTYPE_ORDER) == len(set(MATCHTYPE_ORDER))



def test_validate_release_frames_agrees_with_the_file_based_check(tmp_path):
    from spine.release import validate_release_frames
    from spine.release_io import read_str_csv

    data_dir = make_valid_release(tmp_path)
    frames = {name: read_str_csv(data_dir / name) for name in CSV_HEADERS}

    assert validate_release_frames(data_dir, frames) == validate_release(data_dir)

    # the same faults are reported, against the same logical row numbers
    spine_rows = read_csv_rows(data_dir / SPINE_FILENAME)
    spine_rows[2][10] = "Charity"  # is_cic True but cso_type not CIC
    write_csv(data_dir / SPINE_FILENAME, spine_rows[0], spine_rows[1:])
    frames[SPINE_FILENAME] = read_str_csv(data_dir / SPINE_FILENAME)
    with pytest.raises(ReleaseValidationError) as from_files:
        validate_release(data_dir)
    with pytest.raises(ReleaseValidationError) as from_frames:
        validate_release_frames(data_dir, frames)
    assert from_frames.value.errors == from_files.value.errors

    with pytest.raises(ReleaseValidationError, match="no in-memory table"):
        validate_release_frames(data_dir, {})


# ---------------------------------------------------------------------------
# records that are built but not published
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "subtype", ["Dormant Company", "Property Management Company"]
)
def test_validate_release_rejects_unpublished_subtypes(tmp_path, subtype):
    data_dir = make_valid_release(tmp_path)
    rows = read_csv_rows(data_dir / SPINE_FILENAME)
    header = CSV_HEADERS[SPINE_FILENAME]
    rows[2][header.index("is_cic")] = "False"
    rows[2][header.index("cso_type")] = "Other"
    rows[2][header.index("cso_subtype")] = subtype
    write_csv(data_dir / SPINE_FILENAME, header, rows[1:])

    with pytest.raises(ReleaseValidationError, match="expected one of"):
        validate_release(data_dir)

    rows[2][header.index("cso_subtype")] = "Sports Club"
    write_csv(data_dir / SPINE_FILENAME, header, rows[1:])
    validate_release(data_dir)


@pytest.mark.parametrize(
    "subtype", ["Dormant Company", "Property Management Company"]
)
def test_validate_release_allows_those_subtypes_for_a_register_linked_record(
    tmp_path, subtype
):
    """The publish filter keeps a dormant / property-management record that
    is merged with a record on another register; validation accepts exactly
    that case and nothing wider."""
    data_dir = make_valid_release(tmp_path)
    rows = read_csv_rows(data_dir / SPINE_FILENAME)
    header = CSV_HEADERS[SPINE_FILENAME]
    rows[2][header.index("is_cic")] = "False"
    rows[2][header.index("cso_type")] = "Other"
    rows[2][header.index("cso_subtype")] = subtype
    write_csv(data_dir / SPINE_FILENAME, header, rows[1:])
    matches = read_csv_rows(data_dir / MATCHES_FILENAME)

    def write_matches(uid, source_b, org_b):
        linked = list(matches[2])
        linked[0] = uid
        linked[4:7] = [org_b.split("-", 2)[2], source_b, org_b]
        write_csv(data_dir / MATCHES_FILENAME,
                  CSV_HEADERS[MATCHES_FILENAME], [matches[1], linked])

    # merged with a care-regulator record: allowed
    write_matches("GB-COH-00000002", "carequalitycommission", "GB-CQC-CQC-9")
    result = validate_release(data_dir)
    assert result.metrics["withheld_subtype_rows_published"] == 1

    # only associated with it (blank uid): not allowed
    write_matches("", "carequalitycommission", "GB-CQC-CQC-9")
    with pytest.raises(ReleaseValidationError, match="another register"):
        validate_release(data_dir)

    # merged, but only with another Companies House record: not allowed
    write_matches("GB-COH-00000002", "CH", "GB-COH-00000009")
    with pytest.raises(ReleaseValidationError, match="another register"):
        validate_release(data_dir)


def test_prepare_release_never_packages_the_filter_by_products(tmp_path):
    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    for name in (
        "TSCS_spine.excluded.csv",
        "TSCS_spine.spine.prefilter.csv",
        "TSCS_spine.matches.prefilter.csv",
        "TSCS_spine.supplementary.prefilter.csv",
        "TSCS_spine.SIC_codes.prefilter.csv",
    ):
        (data_dir / name).write_text("uid\nGB-COH-INTERNAL\n", "utf-8")

    # other working files of the build are not release material at all
    (data_dir / "TSCS_spine.matches.preecho.csv").write_text(
        "uid\nGB-COH-INTERNAL\n", "utf-8"
    )

    package = prepare_release(
        data_dir, html, pdf, licence, tmp_path / "release"
    )

    # beside the payload there is only the "internal" folder ...
    assert {path.name for path in package.output_dir.iterdir()} == set(
        PAYLOAD_FILENAMES
    ) | {TRANSPORT_ZIP_FILENAME, INTERNAL_DIRNAME}
    # ... and the ZIP holds the seven payload files and nothing else
    with zipfile.ZipFile(package.transport_zip) as archive:
        assert archive.namelist() == list(PAYLOAD_FILENAMES)
        for member in archive.namelist():
            assert b"GB-COH-INTERNAL" not in archive.read(member)


def test_prepare_release_copies_the_filter_by_products_to_internal(tmp_path):
    from spine.release import format_package_report

    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    for name in INTERNAL_FILENAMES:
        (data_dir / name).write_text("uid\n%s\n" % name, "utf-8")
    (data_dir / "TSCS_spine.matches.preecho.csv").write_text("x\n", "utf-8")

    package = prepare_release(
        data_dir, html, pdf, licence, tmp_path / "release"
    )

    internal = package.output_dir / INTERNAL_DIRNAME
    assert sorted(path.name for path in internal.iterdir()) == sorted(
        INTERNAL_FILENAMES
    )
    for name in INTERNAL_FILENAMES:
        assert (internal / name).read_bytes() == (data_dir / name).read_bytes()
    assert [path.name for path in package.internal_files] == list(
        INTERNAL_FILENAMES
    )
    assert package.internal_missing == ()
    assert set(INTERNAL_FILENAMES) == {
        "TSCS_spine.spine.prefilter.csv",
        "TSCS_spine.matches.prefilter.csv",
        "TSCS_spine.supplementary.prefilter.csv",
        "TSCS_spine.SIC_codes.prefilter.csv",
        "TSCS_spine.excluded.csv",
    }
    report = format_package_report(package)
    assert "Internal files (not for publication, not in the ZIP)" in report
    assert "not found" not in report


def test_prepare_release_reports_missing_internal_files(tmp_path):
    from spine.release import format_package_report

    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    (data_dir / "TSCS_spine.excluded.csv").write_text("uid\n", "utf-8")

    package = prepare_release(
        data_dir, html, pdf, licence, tmp_path / "release", create_zip=False
    )

    internal = package.output_dir / INTERNAL_DIRNAME
    assert [path.name for path in internal.iterdir()] == [
        "TSCS_spine.excluded.csv"
    ]
    assert len(package.internal_missing) == 4
    assert "TSCS_spine.spine.prefilter.csv" in format_package_report(package)

    # with none of them present no folder is made
    (tmp_path / "bare").mkdir()
    bare = make_valid_release(tmp_path / "bare")
    package = prepare_release(
        bare, html, pdf, licence, tmp_path / "bare-release", create_zip=False
    )
    assert not (package.output_dir / INTERNAL_DIRNAME).exists()
    assert len(package.internal_missing) == 5


# ---------------------------------------------------------------------------
# known-case checks
# ---------------------------------------------------------------------------


def write_known_cases(tmp_path, monkeypatch, rows):
    import spine.release as release

    path = tmp_path / "known_cases.csv"
    write_csv(path, release.KNOWN_CASES_HEADER, rows)
    monkeypatch.setattr(release, "KNOWN_CASES_PATH", path)
    return path


def test_known_cases_pass_and_are_counted_in_the_report(tmp_path, monkeypatch):
    from spine.release import format_validation_report

    data_dir = make_valid_release(tmp_path)
    write_known_cases(tmp_path, monkeypatch, [
        ["GB-CHC-1", "yes", "Alpha  Trust", "e1 1aa", "name/postcode checked"],
        ["GB-COH-00000002", "yes", "", "", "presence only"],
        ["GB-SC-SC000003", "no", "", "", "absorbed, so not a main record"],
    ])

    result = validate_release(data_dir)

    assert result.metrics["known_cases_checked"] == 3
    assert "known-case checks: all 3 passed" in format_validation_report(result)


def test_known_case_failures_are_reported_in_plain_words(tmp_path, monkeypatch):
    data_dir = make_valid_release(tmp_path)
    write_known_cases(tmp_path, monkeypatch, [
        ["GB-CHC-404", "yes", "MISSING TRUST", "", "must exist"],
        ["GB-CHC-1", "no", "", "", "must be absorbed"],
        ["GB-COH-00000002", "yes", "GAMMA CIC", "LS1 1AB", "details"],
    ])

    with pytest.raises(ReleaseValidationError) as caught:
        validate_release(data_dir)

    errors = caught.value.errors
    assert len(errors) == 3
    assert all(e.startswith("known-case check FAILED: ") for e in errors)
    assert "GB-CHC-404 must be a main record but is not in the spine" in errors[0]
    assert "[must exist]" in errors[0]
    assert "GB-CHC-1 must not be a main record" in errors[1]
    assert "name is 'BETA CIC', expected 'GAMMA CIC'" in errors[2]
    assert "postcode is 'LS1 1AA', expected 'LS1 1AB'" in errors[2]


def test_known_cases_are_also_checked_on_tables_in_memory(tmp_path, monkeypatch):
    from spine.release import validate_release_frames
    from spine.release_io import read_str_csv

    data_dir = make_valid_release(tmp_path)
    frames = {name: read_str_csv(data_dir / name) for name in CSV_HEADERS}
    write_known_cases(tmp_path, monkeypatch, [["GB-CHC-1", "no", "", "", ""]])

    with pytest.raises(ReleaseValidationError, match="known-case check FAILED"):
        validate_release_frames(data_dir, frames)


def test_an_unreadable_known_case_list_fails_validation(tmp_path, monkeypatch):
    import spine.release as release

    data_dir = make_valid_release(tmp_path)
    write_known_cases(tmp_path, monkeypatch, [["GB-CHC-1", "maybe", "", "", ""]])
    with pytest.raises(ReleaseValidationError, match="expected_present of yes or no"):
        validate_release(data_dir)

    monkeypatch.setattr(release, "KNOWN_CASES_PATH", tmp_path / "absent.csv")
    with pytest.raises(ReleaseValidationError, match="known-case list could not be read"):
        validate_release(data_dir)


def test_the_shipped_known_case_list_is_readable():
    from pathlib import Path

    import spine.release as release

    path = Path(release.__file__).resolve().parent / "checks" / "known_cases.csv"
    cases = {case["uid"]: case for case in release.load_known_cases(path)}

    assert cases["GB-CHC-297806"]["expected_present"] == "yes"
    assert cases["GB-CHC-297806"]["expected_name"] == "HOMELESS OXFORDSHIRE LIMITED"
    assert cases["GB-CHC-297806"]["expected_postcode"] == "OX1 1UL"
    assert cases["GB-CHC-1093336"]["expected_present"] == "no"


def _flaky_rename(monkeypatch, failures):
    """Make Path.rename raise PermissionError `failures` times, without waiting."""
    from pathlib import Path

    real_rename = Path.rename
    calls = []

    def rename(self, target):
        calls.append(target)
        if len(calls) <= failures:
            raise PermissionError(5, "Access is denied")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    monkeypatch.setattr("spine.release.time.sleep", lambda seconds: None)
    return calls


def test_prepare_release_retries_rename_when_files_are_briefly_locked(
    tmp_path, monkeypatch
):
    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    output_dir = tmp_path / "release"
    calls = _flaky_rename(monkeypatch, failures=2)

    prepare_release(data_dir, html, pdf, licence, output_dir, create_zip=False)

    assert len(calls) == 3
    assert {path.name for path in output_dir.iterdir()} == set(
        PAYLOAD_FILENAMES
    )


def test_prepare_release_reraises_a_persistent_rename_lock(
    tmp_path, monkeypatch
):
    data_dir = make_valid_release(tmp_path)
    html, pdf, licence = make_guidance_files(tmp_path)
    output_dir = tmp_path / "release"
    _flaky_rename(monkeypatch, failures=10**6)

    with pytest.raises(PermissionError):
        prepare_release(data_dir, html, pdf, licence, output_dir)

    assert not output_dir.exists()
    assert list(tmp_path.glob(".release.tmp-*")) == []
