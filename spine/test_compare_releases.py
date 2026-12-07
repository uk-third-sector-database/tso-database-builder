import pandas as pd

from spine.compare_releases import (
    MATCH_COLS,
    new_match_types,
    read_withheld_uids,
    section_match_rows,
    section_spine_uids_removed,
)


def _matches(rows):
    return pd.DataFrame(
        [["GB-CHC-1", "1", "ccew", "GB-CHC-1", b_id, "CH", "GB-COH-" + b_id, match_type]
         for b_id, match_type in rows],
        columns=MATCH_COLS,
        dtype=str,
    )


def _release(rows):
    spine = pd.DataFrame(
        [["GB-CHC-1", "ALPHA", "ALPHA", "Charity Commission for England and Wales"]],
        columns=["uid", "organisationname", "normalisedname", "source_register"],
        dtype=str,
    )
    return {"spine": spine, "matches": _matches(rows)}


def test_new_match_types_come_from_the_two_matches_files():
    prior = _matches([("1", "ftc"), ("2", "name - ni charity")])
    new = _matches([("1", "ftc"), ("2", "name - ni charity"),
                    ("3", "society number - companies house"),
                    ("4", "society number - companies house")])

    assert new_match_types(prior, new) == ["society number - companies house"]
    assert new_match_types(new, prior) == []


def test_report_lists_only_genuinely_new_match_types(tmp_path):
    prior = _release([("1", "ftc"), ("2", "name - ni charity")])
    new = _release([("1", "ftc"), ("2", "name - ni charity"),
                    ("3", "society number - companies house"),
                    ("5", "ftc")])

    text = section_match_rows(prior, new, str(tmp_path))
    section = text.split("### New match types introduced by this release")[1]
    table = section.split("### Pre-existing match types")[0]

    assert "| society number - companies house | 1 |" in table
    # already in the prior release, so not "new" (the old fixed list said it was)
    assert "name - ni charity" not in table
    assert "Pre-existing-type rows added: **1**; removed: **0**" in section


def test_report_says_so_when_no_match_type_is_new(tmp_path):
    release = _release([("1", "ftc")])

    text = section_match_rows(release, release, str(tmp_path))

    assert "None: every match type in the new release was already present" in text


def _spine(uids):
    columns = ["uid", "organisationname", "normalisedname", "postcode", "source_register",
               "registerdate", "removeddate", "cso_type"]
    return pd.DataFrame([[uid, uid, uid, "", "Companies House", "", "", "Other"] for uid in uids],
                        columns=columns, dtype=str)


def test_withheld_uids_are_not_reported_as_lost(tmp_path):
    # packaged release: the publish filter's log sits in internal/
    release_dir = tmp_path / "release"
    (release_dir / "internal").mkdir(parents=True)
    (release_dir / "internal" / "TSCS_spine.excluded.csv").write_text(
        "uid,organisationname,reason\nGB-COH-2,DORMANT LTD,subtype\n", encoding="utf-8")
    # build directory: the log sits beside the release files
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    (build_dir / "TSCS_spine.excluded.csv").write_text(
        "uid,organisationname,reason\nGB-COH-2,DORMANT LTD,shelf_batch\n", encoding="utf-8")

    assert read_withheld_uids(str(release_dir)) == {"GB-COH-2": "subtype"}
    assert read_withheld_uids(str(build_dir)) == {"GB-COH-2": "shelf_batch"}
    assert read_withheld_uids(str(tmp_path)) == {}

    prior = {"spine": _spine(["GB-CHC-1", "GB-COH-2", "GB-COH-3"])}
    new = {"spine": _spine(["GB-CHC-1"]), "matches": _matches([]),
           "withheld": read_withheld_uids(str(release_dir))}
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    text, out = section_spine_uids_removed(prior, new, str(out_dir))

    status = dict(zip(out["uid"], out["status"]))
    assert status == {"GB-COH-2": "withheld by publish filter", "GB-COH-3": "LOST"}
    explanation = dict(zip(out["uid"], out["explanation"]))
    assert explanation["GB-COH-2"] == "withheld by publish filter (subtype)"
    assert "**WARNING: 1 LOST uid(s)**" in text
    assert "1 uid(s) were deliberately withheld by the publish filter" in text


def test_uids_absorbed_into_a_withheld_record_are_not_reported_as_lost(tmp_path):
    internal = tmp_path / "internal"
    internal.mkdir()
    (internal / "TSCS_spine.excluded.csv").write_text(
        "uid,organisationname,reason\nGB-COH-2,DORMANT LTD,subtype\n", encoding="utf-8")
    # before the filter ran, GB-COH-4 had been absorbed into the withheld GB-COH-2
    (internal / "TSCS_spine.matches.prefilter.csv").write_text(
        "uid,orgA_uid,orgB_uid,match_type\n"
        "GB-COH-2,GB-COH-2,GB-COH-4,ftc\n"
        "GB-CHC-1,GB-CHC-1,GB-COH-5,ftc\n", encoding="utf-8")

    withheld = read_withheld_uids(str(tmp_path))
    assert withheld == {"GB-COH-2": "subtype",
                        "GB-COH-4": "absorbed into withheld record GB-COH-2"}

    prior = {"spine": _spine(["GB-CHC-1", "GB-COH-2", "GB-COH-4"])}
    new = {"spine": _spine(["GB-CHC-1"]), "matches": _matches([]), "withheld": withheld}
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    text, out = section_spine_uids_removed(prior, new, str(out_dir))

    assert set(out["status"]) == {"withheld by publish filter"}
    explanation = dict(zip(out["uid"], out["explanation"]))
    assert explanation["GB-COH-4"] == (
        "withheld by publish filter (absorbed into withheld record GB-COH-2)")
    assert "**No LOST uids**" in text
    assert "or the publish filter's log" in text


def test_withheld_log_is_read_for_the_new_release_only(tmp_path, monkeypatch):
    import spine.compare_releases as cr

    monkeypatch.setattr(cr, "read_release_csv", lambda directory, filename, usecols=None: None)
    assert "withheld" not in cr.load_release(str(tmp_path))
