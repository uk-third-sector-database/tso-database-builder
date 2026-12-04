import pandas as pd
import pytest

from handler.all_companies_house import (
    api_scrape_iteration,
    extract_sic_codes,
    iteration_rank,
    main_process,
    sic_codes_lookup,
)
from spine.add_cso_type import (
    MATCH_SOURCE_REGISTERS,
    add_cso_type_to_spine,
    group_registers,
    prepare_primary_sic,
)


def test_extract_sic_codes_keeps_token_order_and_legacy_codes():
    value = "82990 - current activity, 8899, None, 94120"
    assert extract_sic_codes(value) == ["82990", "8899", "94120"]


def test_api_refresh_uses_daily_iteration_precision():
    path = "ch_adv_scrape_api_refresh_2026-07-18.csv"

    assert api_scrape_iteration(path) == "18/07/2026"
    assert iteration_rank("18/07/2026") > iteration_rank("07/2026")
    assert iteration_rank("07/2026") > iteration_rank("2022")


def test_ch_preparation_does_not_write_unused_cic_sidecar(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    main_process(tmp_path / "ch.all.csv")

    assert not (tmp_path / "all_CICs.txt").exists()


def test_sic_lookup_uses_latest_snapshot_and_own_codes_first(tmp_path):
    ch_file = tmp_path / "ch.csv"
    matches_file = tmp_path / "matches.csv"
    output_file = tmp_path / "sic.csv"

    pd.DataFrame([
        {"uid": "GB-COH-A", "SIC": "11111", "iteration": "01/2025"},
        {"uid": "GB-COH-A", "SIC": "22222", "iteration": "07/2026"},
        {
            "uid": "GB-COH-A",
            "SIC": "3333, 44444 - latest activity, 44444",
            "iteration": "18/07/2026",
        },
        {"uid": "GB-COH-B", "SIC": "66666, None", "iteration": "07/2026"},
        {"uid": "GB-COH-P", "SIC": "55555", "iteration": "07/2026"},
        {"uid": "GB-COH-U", "SIC": "7777", "iteration": "07/2026"},
        {"uid": "GB-COH-N", "SIC": "None", "iteration": "07/2026"},
    ]).to_csv(ch_file, index=False)

    pd.DataFrame([
        {"uid": "GB-COH-P", "orgB_uid": "GB-COH-A"},
        {"uid": "GB-COH-P", "orgB_uid": "GB-COH-A"},
        {"uid": "GB-COH-P", "orgB_uid": "GB-COH-B"},
        {"uid": "", "orgB_uid": "GB-COH-U"},
    ]).to_csv(matches_file, index=False)

    sic_codes_lookup(ch_file, matches_file, output_file)

    assert pd.read_csv(output_file, dtype=str).to_dict("records") == [
        {"uid": "GB-COH-P", "SIC": "55555"},
        {"uid": "GB-COH-P", "SIC": "3333"},
        {"uid": "GB-COH-P", "SIC": "44444"},
        {"uid": "GB-COH-P", "SIC": "66666"},
        {"uid": "GB-COH-U", "SIC": "7777"},
    ]


def test_sic_lookup_rejects_ambiguous_absorbing_parent(tmp_path):
    ch_file = tmp_path / "ch.csv"
    matches_file = tmp_path / "matches.csv"
    output_file = tmp_path / "sic.csv"

    pd.DataFrame([
        {"uid": "GB-COH-A", "SIC": "82990", "iteration": "07/2026"},
    ]).to_csv(ch_file, index=False)
    pd.DataFrame([
        {"uid": "GB-CHC-1", "orgB_uid": "GB-COH-A"},
        {"uid": "GB-CHC-2", "orgB_uid": "GB-COH-A"},
    ]).to_csv(matches_file, index=False)

    with pytest.raises(RuntimeError, match="GB-COH-A"):
        sic_codes_lookup(ch_file, matches_file, output_file)


def test_primary_sic_skips_legacy_four_digit_code():
    sic_raw = pd.DataFrame([
        {"uid": "GB-COH-1", "SIC": "9491"},
        {"uid": "GB-COH-1", "SIC": "94910"},
        {"uid": "GB-COH-2", "SIC": "01110"},
    ])

    result = prepare_primary_sic(sic_raw)

    assert result.to_dict("records") == [
        {"uid": "GB-COH-1", "primary_sic": 94910, "sic_div": 94},
        {"uid": "GB-COH-2", "primary_sic": 1110, "sic_div": 1},
    ]


MATCHES_HEADER = ["uid", "orgA_id_in_source", "orgA_source", "orgA_uid",
                  "orgB_id_in_source", "orgB_source", "orgB_uid", "match_type"]


def write_matches(path, rows=()):
    pd.DataFrame(list(rows), columns=MATCHES_HEADER).to_csv(path, index=False)
    return path


def no_matches(tmp_path):
    """A matches file with no rows: no main record has anything linked."""
    return write_matches(tmp_path / "matches.csv")


def link(uid, source_a, org_a, source_b, org_b, match_type="ftc"):
    return [uid, org_a, source_a, org_a, org_b, source_b, org_b, match_type]


def test_cso_subtype_uses_first_five_digit_code(tmp_path):
    spine_file = tmp_path / "spine.csv"
    sic_file = tmp_path / "sic.csv"
    output_file = tmp_path / "classified.csv"

    pd.DataFrame([
        {
            "uid": "GB-COH-1",
            "organisationname": "Generic Limited",
            "source_register": "Companies House",
            "is_cic": False,
        }
    ]).to_csv(spine_file, index=False)
    pd.DataFrame([
        {"uid": "GB-COH-1", "SIC": "9491"},
        {"uid": "GB-COH-1", "SIC": "94910"},
    ]).to_csv(sic_file, index=False)

    add_cso_type_to_spine(spine_file, sic_file, output_file,
                          no_matches(tmp_path))

    result = pd.read_csv(output_file)
    assert result.loc[0, "cso_subtype"] == "Religious Organisation"


def test_cso_subtype_preserves_first_matching_rule(tmp_path):
    spine_file = tmp_path / "spine.csv"
    sic_file = tmp_path / "sic.csv"
    output_file = tmp_path / "classified.csv"

    pd.DataFrame([
        {
            "uid": "GB-COH-1",
            "organisationname": "Alpha School",
            "source_register": "Companies House",
            "is_cic": False,
        }
    ]).to_csv(spine_file, index=False)
    pd.DataFrame([
        {"uid": "GB-COH-1", "SIC": "94910"},
    ]).to_csv(sic_file, index=False)

    add_cso_type_to_spine(spine_file, sic_file, output_file,
                          no_matches(tmp_path))

    result = pd.read_csv(output_file)
    assert result.loc[0, "cso_subtype"] == "Education Institution"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Alpha School", "Education Institution"),
        ("Alpha Football Club", "Sports Club"),
        ("Alpha Church", "Religious Organisation"),
        ("City of Alpha Choir", "Arts Organisation"),
        ("Alpha Guarantee Company", "Other Company Limited By Guarantee"),
    ],
)
def test_cso_subtype_name_rules_work_without_five_digit_sic(
    tmp_path, name, expected
):
    spine_file = tmp_path / "spine.csv"
    sic_file = tmp_path / "sic.csv"
    output_file = tmp_path / "classified.csv"

    pd.DataFrame([
        {
            "uid": "GB-COH-1",
            "organisationname": name,
            "source_register": "Companies House",
            "is_cic": False,
        }
    ]).to_csv(spine_file, index=False)
    # Four-digit legacy SIC values remain published provenance but are
    # deliberately excluded from the SIC-2007 subtype rules.
    pd.DataFrame([
        {"uid": "GB-COH-1", "SIC": "9491"},
    ]).to_csv(sic_file, index=False)

    add_cso_type_to_spine(spine_file, sic_file, output_file,
                          no_matches(tmp_path))

    result = pd.read_csv(output_file)
    assert result.loc[0, "cso_subtype"] == expected


PROPERTY = "Property Management Company"


@pytest.mark.parametrize(
    ("name", "sic", "is_property"),
    [
        # controls: still property management
        ("Acme Management Company Limited", "98000", True),
        ("X Court RTM", "68320", True),
        ("CLT EOT Limited", "68100", True),
        ("Alpha Residents Limited", "68320", True),
        # 1. membership organisation (division 94): the name alone is
        # still enough, whatever the SIC division
        ("Acme Management Company Limited", "94990", True),
        # 2. community land trusts, whatever the SIC code
        ("Alpha Community Land Trust Limited", "68100", False),
        ("Luxulyan CLT Limited", "68209", False),
        ("Middlesbrough CLT Ltd", "98000", False),
        # 3. residents', tenants' and community associations
        ("Alpha Residents Association Limited", "98000", False),
        ("Alpha Court Residents' Association Management Company Limited",
         "68320", False),
        ("Alpha Resident\u2019s Association", "68320", False),
        ("Alpha Tenants' Association Limited", "68201", False),
        ("Alpha Tenants and Residents Freehold Limited", "68320", False),
        ("Alpha Tenants & Residents Limited", "68320", False),
        ("Alpha Community Association Estate Management", "68320", False),
        # 4. no usable five-digit SIC code: the name alone still decides
        ("WILLOW MEWS FLAT MANAGEMENT COMPANY LTD", None, True),
        ("WILLOW MEWS FLAT MANAGEMENT COMPANY LTD", " ", True),
        ("WILLOW MEWS FLAT MANAGEMENT COMPANY LTD", "9800", True),
        ("67 SOUTHVIEW DRIVE RTM COMPANY LIMITED", None, True),
        ("67 SOUTHVIEW DRIVE RTM COMPANY LIMITED", " ", True),
        ("67 SOUTHVIEW DRIVE RTM COMPANY LIMITED", "9800", True),
        ("Alpha Residents Association Limited", None, False),
    ],
)
def test_property_management_subtype_exceptions(tmp_path, name, sic, is_property):
    spine_file = tmp_path / "spine.csv"
    sic_file = tmp_path / "sic.csv"
    output_file = tmp_path / "classified.csv"

    pd.DataFrame([
        {
            "uid": "GB-COH-1",
            "organisationname": name,
            "source_register": "Companies House",
            "is_cic": False,
        }
    ]).to_csv(spine_file, index=False)
    pd.DataFrame([{"uid": "GB-COH-1", "SIC": sic}]).to_csv(
        sic_file, index=False)

    add_cso_type_to_spine(spine_file, sic_file, output_file,
                          no_matches(tmp_path))

    result = pd.read_csv(output_file)
    assert (result.loc[0, "cso_subtype"] == PROPERTY) == is_property


# ---------------------------------------------------------------------------
# classification looks at every record linked to the main record
# ---------------------------------------------------------------------------


def classify_group_example(tmp_path, match_rows, cli_default=False):
    """Seven Companies House main records, all dormant by SIC code, that
    differ only in what the matches file links to them."""
    base = tmp_path / "TSCS_spine"
    spine_file = str(base) + ".spine.csv"
    sic_file = str(base) + ".SIC_codes.csv"
    names = {
        "GB-COH-1": "Workplace Co-operative Limited",
        "GB-COH-2": "Town Homes Limited",
        "GB-COH-3": "Sleepy Limited",
        "GB-COH-4": "Charity Arm Limited",
        "GB-COH-5": "Community Interest Venture CIC",
        "GB-COH-6": "Merged Company Limited",
        "GB-COH-7": "Friendly Neighbour Limited",
    }
    pd.DataFrame([
        {"uid": uid, "organisationname": name,
         "source_register": "Companies House",
         "is_cic": uid == "GB-COH-5"}
        for uid, name in names.items()
    ]).to_csv(spine_file, index=False)
    pd.DataFrame(
        [{"uid": uid, "SIC": "99999"} for uid in names]
    ).to_csv(sic_file, index=False)
    matches_file = write_matches(str(base) + ".matches.csv", match_rows)
    if cli_default:
        add_cso_type_to_spine(spine_file, sic_file)
    else:
        add_cso_type_to_spine(spine_file, sic_file, None, matches_file)
    result = pd.read_csv(spine_file).set_index("uid")
    return result[["cso_type", "cso_subtype"]].apply(tuple, axis=1).to_dict()


GROUP_MATCH_ROWS = [
    # a co-operative absorbed into the company
    link("GB-COH-1", "CH", "GB-COH-1", "CoOps", "GB-COOP-R1",
         "companyid - coop mutual"),
    # a registered housing provider absorbed into the company
    link("GB-COH-2", "CH", "GB-COH-2", "socialhousingengland", "GB-SHPE-1",
         "name - housing"),
    # a charity AND a registered society absorbed: charity comes first
    link("GB-COH-4", "CH", "GB-COH-4", "mutuals", "GB-MPR-1",
         "companyid - coop mutual"),
    link("GB-COH-4", "CH", "GB-COH-4", "OSCR", "GB-SC-SC1", "oscr"),
    # a CIC stays a CIC whatever is linked to it
    link("GB-COH-5", "CH", "GB-COH-5", "ccew", "GB-CHC-5", "ftc"),
    # another Companies House record and a care regulator record: no change
    link("GB-COH-6", "CH", "GB-COH-6", "CH", "GB-COH-66",
         "companyid - companyid"),
    link("GB-COH-6", "CH", "GB-COH-6", "carequalitycommission", "GB-CQC-6",
         "companyid - cqc"),
    # a blank-uid row is an association between two separate organisations,
    # not a merge, so it does not change either one's type
    link("", "CH", "GB-COH-7", "CoOps", "GB-COOP-R7", "name - housing"),
    link("", "CH", "GB-COH-7", "scottishhousingregulator", "GB-SHR-7",
         "name - housing"),
]


def test_classification_uses_the_registers_of_every_linked_record(tmp_path):
    result = classify_group_example(tmp_path, GROUP_MATCH_ROWS)

    assert result == {
        "GB-COH-1": ("Co-operative / Mutual", "Co-operative / Mutual"),
        "GB-COH-2": ("Other", "Housing Association"),
        "GB-COH-3": ("Other", "Dormant Company"),
        "GB-COH-4": ("Charity", "Charity"),
        "GB-COH-5": ("CIC", "CIC"),
        "GB-COH-6": ("Other", "Dormant Company"),
        "GB-COH-7": ("Other", "Dormant Company"),
    }


def test_without_links_only_the_main_records_own_register_counts(tmp_path):
    result = classify_group_example(tmp_path, [])

    assert set(result.values()) - {("CIC", "CIC")} == {
        ("Other", "Dormant Company")}


def test_add_cso_type_finds_the_matches_file_beside_the_spine(tmp_path):
    result = classify_group_example(tmp_path, GROUP_MATCH_ROWS,
                                    cli_default=True)

    assert result["GB-COH-1"] == (
        "Co-operative / Mutual", "Co-operative / Mutual")


def test_add_cso_type_stops_when_there_is_no_matches_file(tmp_path):
    spine_file = tmp_path / "TSCS_spine.spine.csv"
    sic_file = tmp_path / "TSCS_spine.SIC_codes.csv"
    pd.DataFrame([{"uid": "GB-COH-1", "organisationname": "A",
                   "source_register": "Companies House", "is_cic": False}]
                 ).to_csv(spine_file, index=False)
    pd.DataFrame([{"uid": "GB-COH-1", "SIC": "99999"}]).to_csv(
        sic_file, index=False)

    with pytest.raises(FileNotFoundError, match="no matches file"):
        add_cso_type_to_spine(str(spine_file), str(sic_file))
    assert "cso_type" not in pd.read_csv(spine_file).columns


def test_an_unknown_source_code_in_the_matches_file_stops_the_run():
    matches = pd.DataFrame(
        [link("GB-COH-1", "CH", "GB-COH-1", "newregister", "GB-NEW-1")],
        columns=MATCHES_HEADER, dtype=str)

    with pytest.raises(ValueError, match="newregister"):
        group_registers(matches)


def test_every_source_code_the_release_allows_has_a_register_name():
    from spine.release import SOURCE_UID_PREFIX

    assert set(MATCH_SOURCE_REGISTERS) == set(SOURCE_UID_PREFIX)
