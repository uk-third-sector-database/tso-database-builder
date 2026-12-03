import pandas as pd

from spine.compare_releases import MATCH_COLS, new_match_types, section_match_rows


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
