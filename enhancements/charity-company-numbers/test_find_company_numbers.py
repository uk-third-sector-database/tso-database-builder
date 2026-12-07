"""Checks for number extraction, keyword context, name cleaning and tiers (no network, no data files).

Run: python -m pytest -q test_find_company_numbers.py
"""
import pandas as pd

from find_company_numbers import (JURISDICTIONS, api_newer_than_local, date_flag, newest_per_charity, normalise_name,
                                  score, to_matches_schema)

NI, SC, CHC = JURISDICTIONS["ni"], JURISDICTIONS["sc"], JURISDICTIONS["chc"]
NO_LINKS = pd.DataFrame(columns=["orgB_id_in_source", "orgA_uid"])


def numbers(cfg, text: str) -> list[str]:
    return [d["number"] for d in cfg.extract(text)]


# ---------- shared ----------
def test_name_normaliser():
    assert normalise_name("The Antrim Foodbank Ltd") == normalise_name("ANTRIM FOODBANK LIMITED")
    assert normalise_name("The Leith Foodbank Ltd") == normalise_name("LEITH FOODBANK LIMITED")


def test_date_flag():
    assert date_flag("01/02/2010", "", "2001-05-01", "2005-01-01") == "company dissolved before charity registered"
    assert date_flag("01/02/2010", "01/02/2015", "2016-05-01", "") == "company incorporated after charity removed"
    assert date_flag("01/02/2010", "", "2001-05-01", "") == ""


# ---------- Northern Ireland ----------
def test_ni_keyword_registration_number():
    (hit,) = NI.extract("Company Registration Number: NI049781")
    assert hit["number"] == "NI049781"
    assert hit["keyword_context"] is True


def test_ni_five_digit_padded():
    assert numbers(NI, "a Company Limited by Guarantee (NI 49781)") == ["NI049781"]


def test_ni_charity_numbers_not_matched():
    assert numbers(NI, "NIC101307") == []
    assert numbers(NI, "NIC 101307") == []


def test_ni_markdown_strike_noise():
    assert numbers(NI, "Company Number ~~:~~ NI031517") == ["NI031517"]


def test_ni_ocr_lowercase_l():
    assert numbers(NI, "Nl612345") == ["NI612345"]


def test_ni_old_r0_form():
    assert numbers(NI, "R0000304") == ["R0000304"]


def test_ni_preceded_by_letter():
    assert numbers(NI, "XN 48265") == []


def test_ni_years_not_matched():
    assert numbers(NI, "year ended 31 March 2025") == []
    assert numbers(NI, "NI 2025") == []


def test_ni_repeat_mentions_collapse():
    found = NI.extract("Company number NI049781. Registered as NI 49781 in Belfast.")
    assert len(found) == 1
    assert found[0]["n_mentions"] == 2


def test_ni_own_charity_number():
    assert NI.own_number("NI110229", "110229") is True
    assert NI.own_number("NI049781", "101307") is False


def test_ni_subsidiary_name():
    rows = [("GB-NIC-100005", "Robert Gordon's College", "NI600005", "ROBERT GORDON'S COLLEGE (TRADING) LIMITED"),
            ("GB-NIC-100006", "Glasgow Trading Trust", "NI600006", "GLASGOW TRADING TRUST LIMITED")]
    cands = pd.DataFrame([{"uid": u, "charity_number": u[len("GB-NIC-"):], "charity_name": name,
                           "charity_postcode": "BT1 1AA", "company_number": n, "keyword_context": True,
                           "n_distinct_numbers_in_doc": 1} for u, name, n, _ in rows])
    ch = pd.DataFrame([{"ch_company_name": co, "company_number": n, "ch_postcode": "BT1 1AA"} for _, _, n, co in rows])
    scored = score(NI, cands, ch, NO_LINKS, set(), {}).set_index("company_number")
    assert scored.loc["NI600005", "name_similarity"] >= 0.85
    assert scored.loc["NI600005", "subsidiary_name"] and scored.loc["NI600005", "confidence"] == "review"
    assert not scored.loc["NI600006", "subsidiary_name"] and scored.loc["NI600006", "confidence"] == "high"


# ---------- Scotland ----------
def test_sc_keyword_company_context():
    (hit,) = SC.extract("Company Registration Number: SC123456")
    assert hit["number"] == "SC123456"
    assert hit["number_context"] == "company"


def test_sc_ocr_letter_o():
    assert numbers(SC, "Charity No: SCO00003") == ["SC000003"]


def test_sc_all_letter_o_not_matched():
    assert numbers(SC, "SCOOOOOO") == []


def test_sc_spacing():
    assert numbers(SC, "SC 012345") == ["SC012345"]


def test_sc_preceded_by_letter():
    assert numbers(SC, "XSC123456") == []


def test_sc_one_real_digit_needed():
    assert numbers(SC, "SCOOOOO1") == ["SC000001"]


def test_sc_seven_digits_not_matched():
    assert numbers(SC, "SC1234567") == []


def test_sc_markdown_noise():
    assert numbers(SC, "Company Number ~~:~~ **SC031517**") == ["SC031517"]


def test_sc_nearest_keyword_wins():
    found = {d["number"]: d["number_context"] for d in
             SC.extract("Company No. SC123456 Charity No. SC012345")}
    assert found == {"SC123456": "company", "SC012345": "charity"}


def test_sc_charity_word_ignored_for_non_sc0():
    (hit,) = SC.extract("Charity No SC123456")
    assert hit["number_context"] == "none"  # charity numbers always start SC0


def test_sc_no_keyword_none():
    (hit,) = SC.extract("Pencaitland Playgroup SC000003")
    assert hit["number_context"] == "none"


def test_sc_repeat_mentions_collapse():
    found = SC.extract("Company number SC049781. Registered as SC 049781 in Edinburgh.")
    assert len(found) == 1
    assert found[0]["n_mentions"] == 2
    assert found[0]["number_context"] == "company"


def test_sc_own_charity_number():
    assert SC.own_number("SC000003", "SC000003") is True
    assert SC.own_number("SC123456", "SC000003") is False


def test_sc_tiers():
    rows = [("GB-SC-SC000001", "Alpha Trust", "SC100001", "company"),
            ("GB-SC-SC000002", "Beta Trust", "SC010002", "charity"),
            ("GB-SC-SC000003", "Gamma Trust", "SC010003", "none"),   # SC0 with no keyword: not specific
            ("GB-SC-SC000004", "Delta Trust", "SC123456", "none")]   # not SC0: a company number by form
    cands = pd.DataFrame([{"uid": u, "charity_number": u[len("GB-SC-"):], "charity_name": name,
                           "charity_postcode": "EH1 1AA", "charity_removeddate": "", "doc_id": "",
                           "year_end_date": "2025-03-31", "company_number": n, "n_mentions": 1,
                           "number_context": ctx, "n_distinct_numbers_in_doc": 1, "snippet": ""}
                          for u, name, n, ctx in rows])
    ch = pd.DataFrame([{"ch_company_name": name.upper() + " LIMITED", "company_number": n, "ch_status": "active",
                        "ch_incorporation_date": "", "ch_dissolution_date": "", "ch_postcode": "EH1 1AA",
                        "ch_address": "", "ch_company_type": "private-limited-guarant-nsc"}
                       for _, name, n, _ in rows])
    scored = score(SC, cands, ch, NO_LINKS, set(), {}, set())
    tier = dict(zip(scored["company_number"], scored["confidence"]))
    assert tier["SC100001"] == "high"
    assert tier["SC010002"] == "low"
    assert tier["SC010003"] != "high"
    assert tier["SC123456"] == "high"


def test_sc_subsidiary_name():
    rows = [("GB-SC-SC000005", "Robert Gordon's College", "SC100005", "ROBERT GORDON'S COLLEGE (TRADING) LIMITED"),
            ("GB-SC-SC000006", "Glasgow Trading Trust", "SC100006", "GLASGOW TRADING TRUST LIMITED")]
    cands = pd.DataFrame([{"uid": u, "charity_number": u[len("GB-SC-"):], "charity_name": name,
                           "charity_postcode": "EH1 1AA", "company_number": n, "number_context": "company"}
                          for u, name, n, _ in rows])
    ch = pd.DataFrame([{"ch_company_name": co, "company_number": n, "ch_postcode": "EH1 1AA",
                        "ch_company_type": "private-limited-guarant-nsc"} for _, _, n, co in rows])
    scored = score(SC, cands, ch, NO_LINKS, set(), {}, set()).set_index("company_number")
    assert scored.loc["SC100005", "name_similarity"] >= 0.85
    assert scored.loc["SC100005", "subsidiary_name"] and scored.loc["SC100005", "confidence"] == "review"
    assert not scored.loc["SC100006", "subsidiary_name"] and scored.loc["SC100006", "confidence"] == "high"


# ---------- England and Wales ----------
def test_chc_eight_digits_with_company_word():
    assert numbers(CHC, "Company number: 07654321") == ["07654321"]
    assert numbers(CHC, "Registered Company No. **07654321** (England and Wales)") == ["07654321"]


def test_chc_no_keyword_not_a_candidate():
    assert numbers(CHC, "Total funds 12345678") == []
    assert numbers(CHC, "Sort code 20-00-00 account number 12345678") == []


def test_chc_bank_account_after_company_word():
    assert numbers(CHC, "The company's bank account number 12345678") == []


def test_chc_short_forms_padded():
    assert numbers(CHC, "Company number 1234567") == ["01234567"]
    assert numbers(CHC, "Company no: 987654") == ["00987654"]
    assert numbers(CHC, "Company no: 98765") == []  # 5 digits: out of scope


def test_chc_charity_number_not_a_candidate():
    assert numbers(CHC, "Registered charity number 1143702") == []
    assert numbers(CHC, "Charity registration number: 1143702") == []
    assert numbers(CHC, "Company number 07654321 Charity number 1143702") == ["07654321"]


def test_chc_charity_word_ignored_for_eight_digits():
    # 8 digits cannot be a charity number, so the company word further back still counts
    assert numbers(CHC, "Company and charity numbers: 07654321") == ["07654321"]


def test_chc_money_and_long_numbers_not_matched():
    assert numbers(CHC, "Company turnover 1,234,567 and 12345678.50 and 123456789") == []
    assert numbers(CHC, "Company telephone 020 7946 0123456") == []


def test_chc_prefixed_forms():
    assert numbers(CHC, "Company number SC123456") == ["SC123456"]
    assert numbers(CHC, "Company No. NI 012345") == ["NI012345"]
    assert numbers(CHC, "registered number OC345678") == ["OC345678"]
    assert numbers(CHC, "Scottish charity number SC012345") == []  # SC0 + charity word


def test_chc_own_charity_number():
    assert CHC.own_number("01143702", "1143702") is True
    assert CHC.own_number("07654321", "1143702") is False


def test_chc_tiers_and_matches_schema():
    rows = [("GB-CHC-1000001", "Alpha Trust", "07000001", "ALPHA TRUST LIMITED", "AB1 1AA"),
            ("GB-CHC-1000002", "Beta Trust", "07000002", "BETA TRUST (TRADING) LIMITED", "AB1 1AA"),
            ("GB-CHC-1000003", "Gamma Trust", "07000003", "SMITH AND JONES AUDIT LLP", "ZZ9 9ZZ"),
            ("GB-CHC-1000004", "Delta Trust", "07000004", "DELTA TRUST", "AB1 1AA"),      # linked elsewhere
            ("GB-CHC-1000005", "Epsilon Trust", "01000005", "EPSILON TRUST", "AB1 1AA"),  # own number
            ("GB-CHC-1000006", "Hollybank Trust", "07000006", "HOLLYBANK TRUSTEES LIMITED", "AB1 1AA")]
    cands = pd.DataFrame([{"uid": u, "charity_number": u[len("GB-CHC-"):], "charity_name": name,
                           "charity_postcode": "AB1 1AA", "company_number": n, "number_context": "company"}
                          for u, name, n, _, _ in rows])
    ch = pd.DataFrame([{"ch_company_name": co, "company_number": n, "ch_postcode": pc,
                        "ch_company_type": "private-limited-guarant-nsc"} for _, _, n, co, pc in rows])
    links = pd.DataFrame([{"orgB_id_in_source": "07000004", "orgA_uid": "GB-CHC-999999"}])
    scored = score(CHC, cands, ch, links, set(), {})
    tier = dict(zip(scored["company_number"], scored["confidence"]))
    assert tier == {"07000001": "high", "07000002": "review", "07000003": "medium",
                    "07000004": "low", "01000005": "low", "07000006": "review"}  # last: corporate trustee
    m = to_matches_schema(CHC, scored)
    assert list(m.columns) == ["uid", "orgA_id_in_source", "orgA_source", "orgA_uid", "orgB_id_in_source",
                               "orgB_source", "orgB_uid", "match_type", "charity_number", "company_number"]
    assert m.iloc[0].tolist() == ["GB-CHC-1000001", "1000001-0", "ccew", "GB-CHC-1000001", "07000001", "CH",
                                  "GB-COH-07000001", "companyid - accounts regex", "1000001", "07000001"]


# ---------- choosing the latest document across the local corpus copy and the corpus API ----------
def _docs(rows):
    return pd.DataFrame(rows, columns=["charity_number", "year_end_date", "doc_file"])


def test_api_newer_than_local():
    local = _docs([("1", "2023-03-31", "L1"), ("2", "2024-03-31", "L2"), ("3", "2022-12-31", "L3")])
    api = _docs([("1", "2024-03-31", ""), ("2", "2024-03-31", ""), ("3", "2021-12-31", ""), ("4", "2020-12-31", "")])
    # 1: API newer; 2: same year end (local kept); 3: local newer; 4: no local document
    assert api_newer_than_local(api, local) == {"1": "2024-03-31", "4": "2020-12-31"}


def test_newest_per_charity():
    local = _docs([("1", "2023-03-31", "L1"), ("2", "2024-03-31", "L2"), ("3", "2022-12-31", "L3")])
    down = _docs([("1", "2024-03-31", "D1"), ("2", "2024-03-31", "D2"), ("3", "2021-12-31", "D3"),
                  ("4", "2020-12-31", "D4")])
    got = newest_per_charity(local, down).set_index("charity_number")
    assert got["doc_file"].to_dict() == {"1": "D1", "2": "L2", "3": "L3", "4": "D4"}
    assert got.loc["1", "doc_origin"] == "corpus API" and got.loc["2", "doc_origin"] == "local corpus"
    assert len(newest_per_charity(local, down.head(0))) == 3
