"""Checks for find_cic_financials (no data files). Snippets marked "real" are verbatim from dev-split
documents; the rest are made up."""
from find_cic_financials import (CA, CR, EMPLOYEES, NCA, TURNOVER, cell_value, cell_year, extract, field_label,
                                 header_years, heading_only, layout_of, to_number)


def value(found: dict, f: str):
    return found[f]["value"] if f in found else None


def test_number_parser():
    assert to_number("(1,860)") == -1860
    assert to_number("9,249)") == -9249  # "(" left in the cell before
    assert to_number("( 6,848 )") == -6848
    assert to_number("1.380") == 1380  # dot misread for a thousands comma
    assert to_number("1.380", money=False) is None
    assert to_number("97,477107,388") is None
    assert to_number("-81") == -81
    assert cell_value("6,815 «") == (6815, "parsed")
    assert cell_value("§5,008") == (55008, "parsed")  # § before a digit is OCR for 5 (Round 5)
    assert cell_value("8286 L") == (8286, "parsed")
    assert cell_value("-") == (0, "nil")
    assert cell_value("2021 £ 2,306") == (2306, "parsed")


def test_merged_year_cells_and_prose_employees():  # real
    doc = ("|CURRENTASSETS|2021 £ 2,306|2020 £ 5,525|\n"
           "|CREDITORS||eS|\n"
           "|Amounts falling due within one year|(1,860)|(14,451)|\n"
           "|NETCURRENTASSETS/(LIABILITIES)|446|(8,926)|\n\n"
           "2. AVERAGE NUMBER OF EMPLOYEES\n"
           "The average number of employees during the year was 4 (2020 - 1).\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (2306, 1860, 446)
    assert all(found[f]["confidence"] == "high" for f in (CA, CR, NCA))
    assert value(found, EMPLOYEES) == 4 and found[EMPLOYEES]["confidence"] == "high"


def test_notes_column_and_unlabelled_subtotal():  # real
    doc = ("||Note|2022 £|2021 £|\n"
           "|Turnover||58,941|46,877|\n"
           "|||165,282|146,823|\n"
           "|Creditors: Amounts falling duewithin oneyear|8|(23,340)|(22,251)|\n"
           "|Net current assets||141,942|124,572|\n")
    found = extract(doc)
    assert value(found, TURNOVER) == 58941
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (165282, 23340, 141942)
    assert found[CA]["status"] == "parsed" and found[CA]["confidence"] == "high"  # identity holds


def test_subtotal_on_creditors_heading_row():  # real (08304388, 2018)
    doc = ("|CURRENT ASSETS|Notes|31.12.18 £|31.12.17 £|\n"
           "|Stocks ||251 |633 |\n"
           "|Debtors|3|3,000|3,000|\n"
           "|Cash at bank||13,353|11,096|\n"
           "|CREDITORS||16,604|14,729,|\n"
           "|Amounts falling due within one year|4|1,645|-|\n"
           "|NET CURRENT ASSETS||14,959|14,729\"|\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (16604, 1645, 14959)


def test_split_brackets():  # real
    found = extract("|Netcurrentassets (liabilities):|(|14,232)|\n")
    assert value(found, NCA) == -14232
    found = extract("|Netcurrentassets (liabilities):|T|5638 (|9,249)|\n")
    assert value(found, NCA) == 5638


def test_template_split_digit_glued_by_default():  # real (15451726, 2025)
    doc = ("||Notes|2025|\n"
           "|---|---|---|\n"
           "|||£|\n"
           "|Total currentassets:|2|9,220|\n"
           "|Creditors: amounts falling duc within one year:|3|(43,452 )|\n"
           "|Netcurrentassets (liabilities):|(|14,232)|\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (29220, 43452, -14232)
    assert all(found[f]["confidence"] == "high" for f in (CA, CR, NCA))


def test_flattened_line():
    found = extract("Current Assets £2989.49 Creditors falling due within one year £0 Net current assets £2989.49\n")
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (2989.49, 0, 2989.49)
    assert found[CR]["status"] == "nil"
    assert all(found[f]["confidence"] == "high" for f in (CA, CR, NCA))


def test_prose_employees():
    found = extract("The average number of persons employed by the company during the year was 0 (2021 - 0).\n")
    assert value(found, EMPLOYEES) == 0 and found[EMPLOYEES]["status"] == "nil"
    found = extract("There are no employees.\n")
    assert value(found, EMPLOYEES) == 0 and found[EMPLOYEES]["confidence"] == "review"
    found = extract("|Averagenumberofemployeesduringtheperiod|46|32|\n")
    assert value(found, EMPLOYEES) == 46


def test_identity_derive():
    doc = ("||2022|2021|\n"
           "|Total current assets|100|90|\n"
           "|Creditors: amounts falling due within one year|(30)|(20)|\n")
    found = extract(doc)
    assert value(found, NCA) == 70
    assert found[NCA]["status"] == "derived" and found[NCA]["confidence"] == "review"


def test_identity_fail_marks_review():
    doc = ("||2022|2021|\n"
           "|Total current assets|100|90|\n"
           "|Creditors: amounts falling due within one year|(30)|(20)|\n"
           "|Net current assets|50|70|\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (100, 30, 50)
    assert all(found[f]["confidence"] == "review" for f in (CA, CR, NCA))


def test_net_current_liabilities_sign():
    doc = ("||2022|2021|\n"
           "|Total current assets|1,000|900|\n"
           "|Creditors: amounts falling due within one year|6,000|5,000|\n"
           "|Net current liabilities|5,000|4,100|\n")
    found = extract(doc)
    assert value(found, NCA) == -5000
    assert found[NCA]["confidence"] == "high"


def test_prior_year_first_heading():
    doc = ("||2021|2022|\n"
           "|Total current assets|90|100|\n")
    assert value(extract(doc), CA) == 100


# ---------- Round 2 regressions (snippets real, dev split, unless marked made up) ----------
def test_first_match_wins_over_later_report():  # 12438544, 2025; the report's last line is made up
    doc = ("#### Contents of the Financial Statements\n\nBalance sheet\n\n### Community Interest Report\n\n"
           "### Profit And Loss Account\n\n||2025|2024|\n|---|---|---|\n||£|£|\n|Turnover:|1,416|12,491|\n\n"
           "## 2. Employees\n\n||2025|2024|\n|---|---|---|\n|Averagenumberofemployeesduringtheperiod|0|0|\n\n"
           "# COMMUNITY INTEREST ANNUAL REPORT\n\nThe average number of employees during the year was 12.\n")
    found = extract(doc)
    assert value(found, TURNOVER) == 1416 and value(found, EMPLOYEES) == 0


def test_letter_o_for_zero_and_l_for_one():
    found = extract("|Total currentassets: O|O|\n|Netcurrentassets (liabilities): �|OO|\n")
    assert value(found, CA) == 0 and value(found, NCA) == 0
    assert cell_value("l6") == (16, "parsed")
    assert cell_value("Nil") == (0, "nil")


def test_space_thousands_separator():
    assert value(extract("|| NETCURRENTASSETS|||71 761||66 799|\n"), NCA) == 71761
    assert cell_value("222 404") == (222404, "parsed")
    assert cell_value("(8 946)") == (-8946, "parsed")


def test_note_and_value_in_one_cell():
    doc = "|CREDITORS|||\n|Amounts falling due within oneyear|7 (5,590)|(4,866)|\n"
    assert value(extract(doc), CR) == 5590
    doc = "|Creditors: amounts falling due within one year|7 (1,151,207)||(451,000)|\n"  # prior year made up
    assert value(extract(doc), CR) == 1151207


def test_unheaded_notes_column():  # 06550222, 2018
    doc = ("|BALANCE SHEE|TAT 31/03/2018 Notes||2018 £|2017 £|\n|---|---|---|---|---|\n"
           "|CURRENT ASSETS|||||\n|Debtors|3|11,150||-|\n|||14,803||2,686|\n"
           "|CREDITORS: Amounts falling due within oneyear|4|9,228||6,396|\n")
    assert value(extract(doc), CR) == 9228
    assert value(extract("|CREDITORS: Amounts falling due within one year|6|3.021,||9,228||\n"), CR) == 3021
    doc = "|CREDITORS|||\n|Amounts falling due within one year ~|8|36,507||65,010|;|\n"
    assert value(extract(doc), CR) == 36507


def test_template_leading_digit_split():
    doc = "|Totalcurrentassets:|2|0,140 2|6,745|\n|Creditors: amounts falling due within one year:|5|(75,252 )|\n"
    assert layout_of(doc) == "online_template" and layout_of("|Total current assets|5|") == "other"
    found = extract(doc)
    assert value(found, CA) == 20140 and value(found, CR) == 75252  # the creditors note 5 is not glued
    assert value(extract("|Totalcurrentassets;|4|9,013|a)|\n"), CA) == 49013
    assert value(extract("|Netcurrent assets (liabilities):|3|0,395 (|626)|\n"), NCA) == 30395
    assert value(extract("|Netcurrent assets (liabilities):|8|,000 �|11,951|\n"), NCA) == 8000
    assert value(extract("|Netcurrentassets (liabilities):|2|17,723 �|168,342|\n"), NCA) == 217723


def test_identity_repair_leading_one():  # CA row real; creditors and net current assets made up to fit
    doc = ("|Total currentassets:|4|5,100 2|0,655|\n"
           "|Creditors: amounts falling due within one year:|3|(5,000 )|\n"
           "|Netcurrent assets (liabilities):|10,100|\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (15100, 5000, 10100)
    assert found[CA]["confidence"] == "review" and found[NCA]["confidence"] == "high"


def test_current_year_with_empty_cells():  # 08041420, 2022: second heading year OCR'd as 2027
    doc = ("||Note||2022 £||2027 £|\n|---|---|---|---|---|---|\n"
           "|||7,002,216||4,357,236||\n"
           "|Creditors: amounts falling due within one year|17|(4,865,973)||(3,021,515)||\n"
           "|Net current assets|||2,136,243||1,335,721|\n")
    for year_end in ("", "2022-03-31"):
        found = extract(doc, year_end)
        assert (value(found, CA), value(found, CR), value(found, NCA)) == (7002216, 4865973, 2136243)


def test_junk_nil_marker_before_numbers():
    assert value(extract("|NETCURRENTASSETS||_|__ 5,430||5.575|\n"), NCA) == 5430
    assert value(extract("|Net current liabilities|_|(38,845)|a|(25,960)|\n"), NCA) == -38845


def test_staff_costs_total_is_not_employees():  # total row real, the rest made up
    doc = ("The average number of employees by category was:\n\n||2023|2022|\n|---|---|---|\n"
           "|Wages and salaries|50,000|11,000|\n||52,193|11,540|\n")
    assert EMPLOYEES not in extract(doc)


def test_employees_ocr_stem_and_as_follows():
    line = "Average number of employces, including directors, during the year was as follows: 7 (2022: 7) ;\n"
    assert value(extract(line), EMPLOYEES) == 7
    found = extract("Average number of employees during the year was as follows:\n\n7 (2022: 7)\n")  # made up
    assert value(found, EMPLOYEES) == 7 and found[EMPLOYEES]["confidence"] == "review"


def test_employees_one_row_tables():
    head = "||2025|2024|\n|---|---|---|\n"
    assert value(extract(head + "|Averagenumberofemployeesduringtheperiod|1|||\n"), EMPLOYEES) == 1
    assert value(extract(head + "|Averagenumberofemployeesduringtheperiod|0|0|\n"), EMPLOYEES) == 0


# ---------- Round 3 regressions (snippets real, dev split, unless marked made up) ----------
def test_creditors_label_split_over_two_rows():
    doc = "|Creditors: amounts falling due||||||\n|within one year|8|( 650)||( 5,040)||\n"  # 05507003, 2022
    assert value(extract(doc), CR) == 650
    doc = "|Creditors: amounts fallingdue||||||\n|within one year||( 936)||( 2,930)||\n"
    assert value(extract(doc), CR) == 936
    doc = ("|||201|8|2017||\n|---|---|---|---|---|---|\n||Notes|£|£|£|£|\n"  # 09821044, 2018
           "|Current assets||||||\n|Debtors|4|12,350||21,494||\n|Cash at bank and in hand||1,257,464||737,261||\n"
           "|||1,269,814||758,755||\n|Creditors:amountsfallingduewithinone||||||\n| year|5|(261,741)||(312,613)||\n"
           "|Net current assets|||1,008,073||446,142|\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (1269814, 261741, 1008073)
    assert all(found[f]["confidence"] == "high" for f in (CA, CR, NCA))


def test_current_assets_from_components():
    doc = ("||Notes|2017|2016|\n|---|---|---|---|\n|||£|£|\n|Current assets||||\n"  # 03391867, 2017
           "|Cash atbank and inhand||13,980|12,155|\n|||13,980|12,155|\n"
           "|Net current assets (liabilities)||13,980|12,155|\n|Total assets less current liabilities||13,980|12,155|\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (13980, 0, 13980)
    assert found[CA]["status"] == "derived" and found[CR]["status"] == "derived"
    doc = ("||Notes|2012 £|\n|---|---|---|\n|Current assets|||\n|Debtors||l|\n"  # SC407358, 2012
           "|Cash at bank and in hand||730|\n|||731|\n|Netcurrent assets (liabilities)||731|\n")
    assert value(extract(doc), CA) == 731
    doc = ("|Current assets|||\n|Debtors||500|\n|Cash at bank||1,500|\n"  # made up: confirmed by two figures
           "|Creditors: amounts falling due within one year||(600)|\n|Net current assets||1,400|\n")
    found = extract(doc)
    assert value(found, CA) == 2000 and found[CA]["status"] == "derived"
    assert all(found[f]["confidence"] == "high" for f in (CA, CR, NCA))


def test_leading_one_repair_only_on_template():  # 11865537, 2020 (layout "other")
    doc = ("||Notes|2020 £|\n|---|---|---|\n|Current Assets||14,000|\n|Prepayments and accrued income||1,000|\n"
           "|Creditors: amounts falling due within one year||(12,600)|\n|Net current assets (liabilities)||2,400|\n")
    found = extract(doc)
    assert value(found, NCA) == 2400 and found[NCA]["confidence"] == "review"


def test_employees_lookahead_counts_not_page_numbers():
    doc = ("The average number of persons, including directors, employed by the company during the year was "
           "as follows: \n\n2019 Number \n\nEmployees 2 \n")  # 11457528, 2019
    assert value(extract(doc), EMPLOYEES) == 2
    doc = ("The average monthly number of persons (excluding directors) employed by the company during the year "
           "was: \n\n<!-- Start of picture text -->\n2020 2019<br>Number Number<br>Total 1 1<br>"
           "<!-- End of picture text -->\n")  # 01619887, 2020
    assert value(extract(doc), EMPLOYEES) == 1
    for junk in ("-6-", "4", "Page 21"):  # page numbers after the label (made up layout)
        assert EMPLOYEES not in extract("The average number of employees during the year was:\n\n" + junk + "\n")


def test_header_quirks_do_not_shift_the_column():
    doc = ("||201|8|20|17|\n|---|---|---|---|---|\n||Note £|£|£|£|\n|Current assets|||||\n"  # 07539715, 2018
           "|Debtors|6 160,911||21,809||\n|Cash at bank and in hand|4,828,747||839,487||\n||1,989,658||861,296||\n"
           "|Creditors: amounts falling due within one year|7 (1,151,207)||(451,375)||\n"
           "|Net current assets||838,451||409,921|\n")
    assert value(extract(doc), CR) == 1151207
    doc = ("|| ~ Lee|Notes|£ ‘|£|¢€|£|\n|CREDITORS .||é|,|||\n"  # 07983000, 2022
           "|Amounts falling due within one year ~|8|36,507||65,010|;|\n")
    assert value(extract(doc), CR) == 36507
    doc = ("|||Notes|2022 £|2021 £|\n|---|---|---|---|\n"  # 11421110, 2022
           "|Creditors: amounts falling due within oneyear|7|(234,525)|(116,064)|\n"
           "|Net current liabilities||(81,959)|(4,075)|\n")
    found = extract(doc)
    assert value(found, NCA) == -81959 and value(found, CR) == 234525


# ---------- Round 4 regressions (snippets real, dev split, unless marked made up) ----------
STAFF_LABEL = "The average monthly number of employees, including the directors, during the year was as follows: \n\n"


def test_staff_breakdown_takes_total_not_first_category():  # 08041420, 2018
    rows = ("||2018 No.|2017 No.|\n|---|---|---|\n|Staffworking directlywith service users|699|569|\n"
            "|Administrative and other staff|40|30|\n")
    found = extract(STAFF_LABEL + rows + "||739|599|\n")  # categories 699 + 40 confirm the total
    assert value(found, EMPLOYEES) == 739 and found[EMPLOYEES]["confidence"] == "high"
    found = extract(STAFF_LABEL + rows + "\nPage 23\n")  # made up: no total row, so the categories are summed
    assert value(found, EMPLOYEES) == 739 and found[EMPLOYEES]["confidence"] == "review"
    costs = ("Staff costs were as follows: \n\n||2018 £|2017 £|\n|---|---|---|\n"
             "|Wages and salaries|13,755,447|12,655,045|\n\n")
    assert value(extract(costs + STAFF_LABEL + rows + "||739|599|\n"), EMPLOYEES) == 739


def test_employees_average_row_under_number_heading():  # 06879295, 2020
    found = extract(STAFF_LABEL + "||2020 No.|2019 No.|\n|---|---|---|\n|Average|232|247|\n")
    assert value(found, EMPLOYEES) == 232 and found[EMPLOYEES]["confidence"] == "high"


def test_employees_flattened_total_line():  # 09023692, 2023
    doc = ("The average monthly number of persons (including directors) employed by the company during the year "
           "was: \n\n2023 2022 \\ . Number Number Total 90 91 \n\nPage 13 \n")
    found = extract(doc)
    assert value(found, EMPLOYEES) == 90 and found[EMPLOYEES]["confidence"] == "review"


def test_creditors_less_than_one_year():
    assert value(extract("|Creditors less than one year||(379)|\n"), CR) == 379  # made up
    rows = ("|CURRENTASSETS ||||\n|Debtors||Nil|Nil|\n|Cash||419|419|\n|||419|419|\n"  # 08126667, 2018
            "|CREDITORS LESS THAN 1 YEAR ||||\n|Trade creditors||Nil|Nil|\n|Other creditors||379|=.379|\n"
            "|||379|379|\n")
    found = extract(rows + "|NET CURRENT ASSETS||40|40|\n")  # net current assets row made up
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (419, 379, 40)
    assert found[CR]["status"] == "derived" and found[CR]["confidence"] == "review"
    found = extract(rows + "|TOTAL NETASSETS||£40|£40|\n")  # real: no net current assets row to confirm it
    assert CR not in found and NCA not in found




def test_small_turnover_is_review():  # real rows from the validator's spot-check
    for row in ("|Turnover|Note 2|2014 £|2013 £|", "|Total Income|6 95|4,000 00|"):
        found = extract(row + "\n")
        assert 0 < value(found, TURNOVER) < 100 and found[TURNOVER]["confidence"] == "review"


# ---------- Round 5 regressions (snippets real, dev split, unless marked made up) ----------
def test_section_sign_and_dollar_read_as_five():
    assert value(extract("|Sales|\u00a74,596|40,752|\n"), TURNOVER) == 54596  # 07982320, 2018
    assert value(extract("|Net current assets (liabilities)||$1,224|51,564|\n"), NCA) == 51224


def test_current_year_merged_into_label():
    assert value(extract("|TURNOVER 12,524|2,852|\n"), TURNOVER) == 12524  # 11191725, 2022
    assert value(extract("|NET CURRENT ASSETS 3,274|2,477|\n"), NCA) == 3274  # made up variant


def test_employee_heading_with_date_cells():  # 06762290, 2018
    doc = ("| Social security costs|1,763,055|1,757,671|\n|Pension costs|2,452,818|2,473,678|\n"
           "||22,461,813|22,417,175|\n"
           "|Average number of persons employed|Year Ended 31 March2018|Year Ended 31 March 2017|\n"
           "|Administration|52|48|\n|Pravision of social care|102|114|\n"
           "|Pravision of community healthcare|428|43]|\n||582|593|\n"
           "||Year Ended 31 March 2018|Year Ended 31 March 2017|\n|Directors’ emoluments|£|£|\n")
    found = extract(doc)
    assert value(found, EMPLOYEES) == 582 and found[EMPLOYEES]["confidence"] == "high"
    assert cell_value("43]") == (431, "parsed")
    assert cell_value("Year Ended 31 March2018") == (None, "")


# ---------- Round 6 regressions (snippets real, dev split, unless marked made up) ----------
def test_thousands_headers_scale_money_not_employees():
    doc = ("||Notes|31-Mar-11 \u00a3000|31-Mar-10 | \u00a3000|\n|---|---|---|---|---|\n"  # 05171613, 2011 header
           "|Turnover|2|23,285|20,100|\n")  # turnover row made up to fit the header
    found = extract(doc)
    assert value(found, TURNOVER) == 23285000 and found[TURNOVER]["raw"].endswith("[x1000]")
    doc = ("||2025 \u00a3000|2024 \u00a3000|\n|---|---|---|\n"  # 08938725, 2025 header
           "|Creditors: amounts falling due within one year|(2,093)|(1,500)|\n"
           "|Averagenumberofemployeesduringtheperiod|46|32|\n")  # made up rows
    found = extract(doc)
    assert value(found, CR) == 2093000 and value(found, EMPLOYEES) == 46


def test_thousands_from_prose_unless_header_says_pounds():  # made up, after 08235117 (2019)
    prose = "The financial statements are rounded to the nearest \u00a3'000.\n\n"
    rows = "|---|---|---|---|\n|Net current assets||9,974|8,000|\n"
    assert value(extract(prose + "||Notes|2019|2018|\n" + rows), NCA) == 9974000
    assert value(extract(prose + "||Notes|2019 \u00a3|2018 \u00a3|\n" + rows), NCA) == 9974
    assert value(extract("||2018 \u00a3|2017 \u00a3|\n|---|---|---|\n|Turnover|5,000|4,000|\n"), TURNOVER) == 5000


def test_turnover_section_heading():  # SC556434, 2018
    doc = "|Turnover ||2018 \u00a3 |\n|---|---|---|\n|Sales||14,882|\n|Costofsales |||\n|Purchases||700|\n"
    found = extract(doc)
    assert value(found, TURNOVER) == 14882 and found[TURNOVER]["confidence"] == "high"
    assert cell_value("2018 \u00a3 ") == (None, "") and cell_value("2020 No.") == (None, "")


def test_spaced_pound_zero_is_a_value_not_thousands():  # 08309178, 2015 (net current assets row made up)
    doc = "|Fixed Assets Tangible fixed|\u00a3 000|\u00a3 0 00|\n|Net current assets||5,430|4,000|\n"
    found = extract(doc)
    assert value(found, NCA) == 5430 and "[x1000]" not in found[NCA]["raw"]
    assert cell_value("\u00a3 000") == (0, "nil")


def test_note_only_income_row_is_not_a_section_heading():  # 09290630, 2018
    doc = ("|||2018|2017|\n||Notes|\u00a3|\u00a3|\n|Income|1||0|\n|Direct costs||10,189|19,982|\n"
           "|Gross Deficit||-10,189|-19,982|\n")
    assert TURNOVER not in extract(doc)


def test_section_total_checked_against_categories():  # 06130470, 2016
    doc = ("|INCOME:|||||\n|Grants & Donations|85,777||113,294||\n|Concessionary Fare Rebates|24,631||41,511||\n"
           "|Interest Received|20||19||\n|Other Income|7,869||4,447||\n||1|18,297||159,271|\n|EXPENDITURE:|||||\n")
    found = extract(doc)
    assert value(found, TURNOVER) == 118297 and found[TURNOVER]["confidence"] == "review"


def test_fund_columns_take_the_total_across_funds():  # 06459516, 2013
    doc = ("||Income|||||\n|-|Grants & donations|2|1868|29637|31505|\n|4775|Sales & fees||5500|-|5500|\n"
           "|4776|Total income||7382|29637|37019|\n")
    assert value(extract(doc), TURNOVER) == 37019


# ---------- Round 7 regressions: turnover coverage (snippets real, dev split, unless marked made up) ----------
def test_turnover_ocr_spellings():  # A; real rows except "Tumnover" (made up) and the "URNOVER" mark (simplified)
    for row, v in (("|Tumover|1|37,119|31,650|", 37119), ("|Tarnover:||82,118|83,443|", 82118),
                   ("|'URNOVER|60,534|38,670|", 60534), ("|Turriover||41,169|5,806|", 41169),
                   ("|Turmover|2|16,345,212|7,837,415|", 16345212), ("|Totaltumover|4529173|", 4529173),
                   ("|Tumnover|12,345|", 12345), ("|Turnover an|2|. 448 836 £|. 446,194|", 448836)):
        found = extract(row + "\n")
        assert value(found, TURNOVER) == v and found[TURNOVER]["confidence"] == "high", row
    for row in ("|Turnover analysis|5,000|4,000|", "|Turnover threshold|85,000|", "|Turnover by class|1,200|"):
        assert TURNOVER not in extract(row + "\n"), row  # made up: longer words are not junk letters


def test_turnover_label_variants():  # B; rows marked real, the rest made up
    for row, v in (("|Turnover /revenue||48,804|85,375|", 48804),  # real
                   ("|Turnover Sales|£ 125,422|£ 174,283|", 125422),  # real
                   ("|Turnover (Revenue)|1,500|", 1500), ("|Turnover/income|2,500|", 2500),
                   ("|Sales income|3,500|", 3500), ("|Fees received|4,500|", 4500),
                   ("|Total incoming resources||17,207.24|", 17207.24),  # real
                   ("|Incoming resources|5,500|", 5500), ("|Gross Income|||12,173||23,684|", 12173),  # real
                   ("|Income and grants|6,500|", 6500), ("|Total Revenue|7,500|", 7500)):
        assert value(extract(row + "\n"), TURNOVER) == v, row
    assert value(extract("Fees received 4,500\n"), TURNOVER) == 4500
    for doc in ("Income from coronavirus (COVID-19) business support grants 15,804\n", "Income funds 12,000\n",
                "Income tax 500\n", "Income and expenditure account 1,000\n", "Income statement 2,000\n",
                "|Income funds|12,000|\n"):
        assert TURNOVER not in extract(doc), doc


def test_turnover_merged_with_next_label():  # C; real rows, the prior-year-first table made up
    for row, v in (("|Turnover Administrative Expenses|1|5700 (5768)|8664 (7990)|", 5700),
                   ("|Turnover Cost of sales|2|32,100,537 (26,708,969)|30,182,653 (25,934,348)|", 32100537),
                   ("|Turnover Grant Income|29,875 1,842|21,137 1000|", 29875)):
        found = extract(row + "\n")
        assert value(found, TURNOVER) == v and found[TURNOVER]["confidence"] == "high", row
    found = extract("||2021|2022|\n|Turnover Cost of sales|1,000 (400)|2,000 (900)|\n")
    assert value(found, TURNOVER) == 2000 and found[TURNOVER]["confidence"] == "high"  # this year's cell is last
    assert TURNOVER not in extract("|Turnover Cost of sales|5,000|4,000|\n")  # one number per cell


def test_value_after_period_heading_in_cell():  # D; real rows (08496240, 2016 and the review sample)
    for row, v in (("|TURNOVER|Note|Period from 1 Aug 15 to 31 Mar 16 £ 268,434|Year to 31 Jul 15 £ 405,682|",
                    268434),
                   ("|TURNOVER|Notes|31.05.14 £ 162,067|31.05.13 £ 138,453|", 162067),
                   ("|Turnover|Note|Year to 31 Octi9 £ 395,398|Year to 31 Oct 18 £ 294 483|", 395398)):
        found = extract(row + "\n")
        assert value(found, TURNOVER) == v and found[TURNOVER]["confidence"] == "high", row
    assert cell_value("Year to 31 Oct 18 £ 294 483") == (294483, "parsed")
    assert cell_value("Year Ended 31 March2018") == (None, "")  # a heading alone stays a heading
    assert not heading_only(["Turnover", "Year to 31 May 21 £ 12,088"], 1)


def test_turnover_heading_row_value_on_next_row():  # E; real
    found = extract("|TURNOVER|Note|2015 £|2014 £|\n||1|98,854|79,898|\n")
    assert value(found, TURNOVER) == 98854 and found[TURNOVER]["confidence"] == "high"


def test_turnover_heading_line_value_on_next_line():  # F; headings real, value lines made up except £25,539.23
    found = extract("##### Turnover\n\n98,854 79,898\n")
    assert value(found, TURNOVER) == 98854 and found[TURNOVER]["confidence"] == "high"
    assert value(extract("TURNOVER\n£ 12,345\n"), TURNOVER) == 12345
    assert value(extract("###### Turnover\n£25,539.23\n"), TURNOVER) == 25539.23
    for doc in ("Turnover\nPage 4\n12,345\n", "Turnover\n\n2021 2020\n", "Turnover\n\n\n\n12,345\n", "Turnover\n4\n"):
        assert TURNOVER not in extract(doc), doc


def test_turnover_after_heading_words_on_run_on_line():  # G; real lines, the last made up
    found = extract("2022 Notes £ Turnover: 79828 Cost of sales: 79205 Gross profit or (loss): 623\n")
    assert value(found, TURNOVER) == 79828 and found[TURNOVER]["confidence"] == "high"
    found = extract("YE 31/05/2012 Sales £6,597 Expenses Room Hire 1236 Equipment 125\n")
    assert value(found, TURNOVER) == 6597 and found[TURNOVER]["confidence"] == "high"  # Sales high since Round 7b
    assert TURNOVER not in extract("Staff turnover was 1,000 last year\n")


def test_dash_this_year_is_nil_on_plain_line():  # H; real, the second made up
    found = extract("2023 2022 £ £ Turnover/income - 413 Less Expenses: Admin Expenses - 0 "
                    "Gross Profit/(Loss) - 413\n")
    assert value(found, TURNOVER) == 0 and found[TURNOVER]["status"] == "nil"
    assert found[TURNOVER]["confidence"] == "review"
    assert value(extract("Turnover - 2,997\n"), TURNOVER) == 0


def test_number_joined_to_letters_is_not_a_value():  # I; after a real policy sentence, the rest made up
    for doc in ("Turnover 1s partly attributable to grants received in the year.\n",
                "Turnover 1n the year came from sales.\n", "Turnover ls partly attributable to grants.\n"):
        assert TURNOVER not in extract(doc), doc


def test_plain_line_turnover_confidence():  # J; made up
    for line, conf in (("Turnover 12,345\n", "high"), ("Turnover: £ 50,000\n", "high"),
                       ("Turnover was £12,345\n", "review"), ("Sales 12,345\n", "high"),  # Sales: Round 7b
                       ("Turnover/sales 12,345\n", "review"), ("Turnover £0\n", "review"),
                       ("Turnover 45\n", "review")):
        assert extract(line)[TURNOVER]["confidence"] == conf, line


def test_zero_total_over_zero_rows_is_high():  # K; made up
    found = extract("|Turnover|||\n|Grants|-|-|\n|Donations|-|-|\n||0|0|\n")
    assert value(found, TURNOVER) == 0 and found[TURNOVER]["status"] == "nil"
    assert found[TURNOVER]["confidence"] == "high"


# ---------- Round 7 fixes from validation on real documents ----------
def test_cost_of_sales_ends_turnover_section():  # real (first letters lost); the second doc made up
    doc = "| radingaccount|||\n|urnover /sales||\n|ost of sales|10,698|\n|rossProfit|(99)|\n"
    assert TURNOVER not in extract(doc)  # "ostofsales" ends the section before any income row
    found = extract("|Turnover|||\n|Other|5,000|\n")  # one row without an income word
    assert value(found, TURNOVER) == 5000 and found[TURNOVER]["confidence"] == "review"


def test_year_and_ampersand_before_merged_value():  # real
    found = extract("|Turnover: Grossprofitor(loss):|Notes|2013 & 347,795 \"347,795,|2012 � 232,961 \"732,961|\n")
    assert value(found, TURNOVER) == 347795 and found[TURNOVER]["confidence"] == "high"


def test_trailing_o_label_with_value_cell():  # real
    found = extract("|Turnover a OO|�363.64.�|ens ()|\n")
    assert value(found, TURNOVER) == 363.64 and found[TURNOVER]["status"] == "parsed"


def test_period_heading_value_cells_set_prior_year_first():  # real
    found = extract("|Income|Year to 30 June 2016 £ 5686.41|30 June 2017 £ 55842.55|\n", "2017-06-30")
    assert value(found, TURNOVER) == 55842.55 and found[TURNOVER]["confidence"] == "high"


# ---------- Round 7b (snippets real, dev split) ----------
def test_junk_before_merged_year_heading():  # 1
    found = extract("|. Turnover vo|. 2023 £ 53,740|2022 £ 56,090|\n")
    assert value(found, TURNOVER) == 53740 and found[TURNOVER]["confidence"] == "high"
    assert value(extract("|. Turnover Ss  |' 2020 £ 45,115.|£ 2019 48,832:|\n"), TURNOVER) == 45115
    found = extract("|Tumover|. 2020 £ -|\n")
    assert value(found, TURNOVER) == 0 and found[TURNOVER]["status"] == "nil"


def test_letter_joined_before_number_is_not_a_value():  # 2: "A788" is OCR for 1788
    assert value(extract("Turnover A788 ew ey 4,863\n"), TURNOVER) != 788


def test_junk_before_dash_is_nil():  # 3
    found = extract("Turnover co . . - 904\n")
    assert value(found, TURNOVER) == 0 and found[TURNOVER]["status"] == "nil"


def test_letter_o_cell_before_two_number_cell():  # 4
    assert value(extract("|TURNOVER - £ B|o|55,199 2957|\n"), TURNOVER) == 55199


def test_statement_run_into_one_table_cell():  # 5: read as a plain line; "181,38]" is 181,381
    found = extract("| . 7 2022 2021 - ; Notes £ £ TURNOVER . . 181,38] 54,568 Cost of sales 14,459 3,521 GROSS "
                    "SURPLUS , 166,922 51,047 Administrative expenses 157,832 92,811 | | 9,090 (41,764) Other "
                    "operating income |\n")
    assert value(found, TURNOVER) == 181381 and found[TURNOVER]["confidence"] == "high"


def test_revenue_reserve_is_not_turnover():  # 6
    assert TURNOVER not in extract("Revenue Reserve (223 71)\n")


def test_pence_after_a_space():  # 7
    for line, v in (("## TOTALINCOME 4919 89", 4919.89), ("Total Income 21,818 53", 21818.53),
                    ("Income 1,345 00 5000", 1345.00)):
        assert value(extract(line + "\n"), TURNOVER) == v, line


def test_nil_plain_line_turnover_is_high():  # 8
    for line in ("Turnover - 2,997", "Turnover - 812", "1.1 Turnover £ - 1.1 Turnover £ -"):
        found = extract(line + "\n")
        assert value(found, TURNOVER) == 0 and found[TURNOVER]["status"] == "nil", line
        assert found[TURNOVER]["confidence"] == "high", line


def test_plain_line_income_labels_confidence():  # 9
    for line in ("Total income £776,120", "Total income 643 291", "Sales/Income 3007"):
        assert extract(line + "\n")[TURNOVER]["confidence"] == "high", line
    for line in ("Income Events 386.91 C Garden 46.85", "income £ NCC Grant 1500.00 Donation 390.00 Total 1890.00",
                 "Income of £3,358 has come from various grants",
                 "Income £15,935", "INCOME 718,415 1,145,937"):  # bare Income without expenditure: review (Round 7c)
        found = extract(line + "\n")
        assert TURNOVER not in found or found[TURNOVER]["confidence"] == "review", line


# ---------- Round 7c (snippets real, from the validation of Round 7b plain-line promotions) ----------
def test_bare_income_high_only_beside_expenditure():  # 1
    for line in ("Income £699 Expenses £375 Total Profit £324", "Income 2,596.00 Expenditure 2,173.00"):
        assert extract(line + "\n")[TURNOVER]["confidence"] == "high", line
    found = extract("Income 1,345 00 5000\n")  # a component line; the document's total came later
    assert value(found, TURNOVER) == 1345 and found[TURNOVER]["confidence"] == "review"


def test_narrative_after_plain_line_turnover_is_review():  # 2
    found = extract("Total Income . £190,883 | We have continued to support many local organisations this year as "
                    "part of our ongoing development\n")
    assert value(found, TURNOVER) == 190883 and found[TURNOVER]["confidence"] == "review"


def test_plain_line_money_scaled_in_thousands_document():  # 3; the prose sentence made up
    found = extract("The financial statements are rounded to the nearest £'000.\n\n_ Income£ : 5 200,978 178,253\n")
    assert value(found, TURNOVER) == 200978000 and found[TURNOVER]["raw"].endswith("[x1000]")


def test_plain_line_fund_columns_take_the_total():  # 4; the columns are off by £10 in the document (OCR)
    assert value(extract("TOTAL INCOME £10,588 46 £15,171 00 £25,769 46\n"), TURNOVER) == 25769.46


def test_cash_statement_rows_end_income_section():  # 5; made up
    found = extract("|Income|||\n|Opening bank balance|1,200|\n|Grants|5,000|\n")
    assert value(found, TURNOVER) != 1200
    # before Round 7c both rows were summed (6,200); 7c closed the rows at the balance (nothing found); since
    # Round 7d the balance row is skipped, so Grants is the one income row (an income word: high)
    assert value(found, TURNOVER) == 5000 and found[TURNOVER]["confidence"] == "high"


# ---------- Round 7d (snippets real, from the validation of Round 7c) ----------
def test_receipts_inside_a_label_does_not_end_income_section():  # 2
    doc = ("|Sales|£|\n|---|---|\n|Bar&kitchensales|64023|\n| Gate receipts&programme sales |6481 |\n"
           "|Sponsorship&advertising |2626 |\n|Drawprofit|2630|\n")
    found = extract(doc, "2010-05-31")  # "Drawprofit" still ends the rows ("profit"): the first three are summed
    assert TURNOVER not in found or not (value(found, TURNOVER) == 64023 and found[TURNOVER]["confidence"] == "high")
    found = extract("|Income|||\n|Grants|5,000|\n|Receipts|1,000|\n")  # made up: a "Receipts" row still ends them
    assert value(found, TURNOVER) == 5000


def test_balance_row_skipped_inside_income_section():  # 1
    doc = ("||Jun '20|08 -Jun 2008|\n|---|---|---|\n|Ordinary Income/Expense|||\n|Income|||\n"
           "|Filming andDVD production ||5,05000 |\n|Grants||15,500 00|\n|Opening Balance|| 1,825 00|\n"
           "|Persona! Investment||500 00|\n|Total Income||22,875 00|\n|Expense|||\n")
    found = extract(doc, "2009-06-30")
    assert value(found, TURNOVER) == 22875 and found[TURNOVER]["confidence"] in ("review", "high")


# ---------- Round 8: income statements with no Turnover row (snippets real, dev split, unless marked made up) ----------
def high(found: dict, v: float) -> bool:
    return value(found, TURNOVER) == v and found[TURNOVER]["confidence"] == "high"


def review(found: dict, v: float) -> bool:
    return value(found, TURNOVER) == v and found[TURNOVER]["confidence"] == "review"


def test_plain_income_heading_opens_next_table():  # 1
    doc = "#### INCOME\n|DONATIONS|1621.47|\n|INTEREST|1.19|\n|TOTAL|1622.66|\n#### EXPENDITURE\n|RENT|4305.00|\n"
    assert high(extract(doc), 1622.66)  # the total agrees with the sum of the two rows


def test_statement_heading_row_opens_income_rows():  # 2; the guard table made up
    assert high(extract("|Income Statement|2023|2022|\n|Grants and Funds|32440|18369|\n|Expenditure|31623|18015|\n"),
                32440)  # the sole income row
    doc = ("|Profit and loss account|2022|2021|\n|Turnover|58,941|46,877|\n|Other operating income|1,200|900|\n"
           "|Cost of sales|(10,000)|(8,000)|\n")
    assert high(extract(doc), 58941)  # a Turnover row is the turnover, not one row of a sum (60,141)


def test_income_heading_glued_to_first_income_row():  # 3
    assert high(extract("|INCOME Donations||10,000||10,000|\n|EXPENSES|||||\n"), 10000)
    found = extract("|Income Fees|690||2,115|\n|Grant|5,000||5,000|\n|CostofSales||||\n")
    assert value(found, TURNOVER) == 5690 and found[TURNOVER]["confidence"] == "review"  # two rows, no total


def test_income_merged_with_expenditure_label():  # 4
    assert high(extract("|income Expenditure|104,031 (113,920)|86,382 (80,082)|\n"
                        "|Gross (deficit)/surplus ||(9,889)|6,300|\n"), 104031)


def test_total_income_later_on_plain_line():  # 5
    assert high(extract("Miscellaneous Income 130.00 Total income 130 00 Expense Staffing Reception support "
                        "2,938.72 Total Staffing 2,938.72\n"), 130.00)
    assert high(extract("Profit & Loss otal income £2,201 79) otal expenditure £4,474 89 Depreciation £967 24\n"),
                2201.79)  # "otal": T lost


def test_turnover_in_directors_report_sentence():  # 6; the policy and threshold lines made up
    assert review(extract("Sales turnover in the year under review was £13,707 being the total income for GST UK's "
                          "2nd year of trading.\n"), 13707)  # high until Round 9d
    for doc in ("The company's turnover is recognised at the fair value of £10,000 receivable.\n",
                "The company's turnover is below the VAT registration threshold of £85,000.\n"):
        assert TURNOVER not in extract(doc), doc


def test_turnover_row_labels():  # 7
    for lab in ("salesrevenue", "salesturnover", "totalturnover", "incomereceivable", "incomereceived",
                "totalincomereceived", "grossincome", "totalincomingresources", "revenueincome"):
        assert field_label(lab) == TURNOVER, lab
    for lab in ("tradingincome",  # a component since Round 9d
                "incomestatement", "incomeandexpenditureaccount", "incomefunds", "deferredincome", "accruedincome",
                "otheroperatingincome", "otherincome", "investmentincome", "interestincome"):
        assert field_label(lab) is None, lab


def test_sole_income_row_before_a_cost_row():  # 8; the balance-sheet table made up
    assert high(extract("||2023|2022|\n|Grants|79,306|108,310|\n|Projects expenditure|(40,579)|(52,000)|\n"), 79306)
    assert high(extract("|Donations and Grants received £|147,309|187,273|\n|Cost ofsales|(108,634)|(120,000)|\n"),
                147309)
    assert TURNOVER not in extract("||2023|2022|\n|Debtors|5,000|4,000|\n|Cash at bank|2,000|1,000|\n"
                                   "|Creditors due within one year|(3,000)|(2,000)|\n")
    assert TURNOVER not in extract("|Grants|5,000|\n")  # no stop row after it


# ---------- Round 9: fixes from validating Round 8 (snippets real, dev split, unless marked made up) ----------
def test_pence_cell_is_one_number_not_two_merged_labels():  # 1
    for row in ("|Sales, General and Administrative Expenses|£1,438 94|",
                "|Income received in advance| 4,194 00|||72796|||"):
        assert TURNOVER not in extract(row + "\n"), row
    for lab in ("salesgeneralandadministrativeexpenses", "incomereceivedinadvance"):
        assert field_label(lab) is None, lab
    for row in ("|Income received in advance|4,194 (1,000)|", "|Sales, General and Administrative Expenses|1,438 2,000|"):
        assert TURNOVER not in extract(row + "\n"), row  # made up: two numbers, but one creditor / expense label


def test_notes_heading_row_inside_income_rows():  # 2; the Grants and Expenditure rows made up
    assert TURNOVER not in extract("Income\n|Notes|313 16 £|31315 £|\n")
    assert high(extract("Income\n|Notes|313 16 £|31315 £|\n|Grants|5,000|\n|Expenditure|4,000|\n"), 5000)


def test_thousands_heading_cell_is_not_a_value():  # 3; the rows after the heading made up
    assert cell_value("199 £000") == (None, "") and cell_value("8 £000") == (None, "")
    assert TURNOVER not in extract("Income\n||Note|199 £000|8 £000|1997 £000|£000|\n")
    found = extract("Income\n||Note|199 £000|8 £000|1997 £000|£000|\n|Grants|5|\n|Expenditure|4|\n")
    assert high(found, 5000) and found[TURNOVER]["raw"].endswith("[x1000]")  # still a thousands heading


def test_nil_row_before_any_income_row_is_not_the_total():  # 4
    assert TURNOVER not in extract("|Income|||\n||=||\n")


def test_directors_report_sentence_guards():  # 5; the continuation after "for the year" and the second £216k line made up
    assert TURNOVER not in extract("Turnover also includes grant income of £30,480 The Company has received grants in "
                                   "the year totalling £47,540\n")
    assert TURNOVER not in extract("£2,250 of this amount was included in the tumover for the year and the balance of "
                                   "£750 is deferred\n")
    assert value(extract("Turnover reached £216k\n"), TURNOVER) == 216000
    assert review(extract("The company's turnover reached £216k in the year\n"), 216000)  # sentences: review (9d)
    assert review(extract("The turnover for the year was £21,848\n"), 21848)  # the sentence route, not a line label
    # Round 9c: audit-exemption conditions; the bullet real, the rest made up
    assert value(extract("- Having a turnover of £632,000 or less\n"), TURNOVER) != 632000
    assert value(extract("The company qualifies as a small company as its turnover of £1,200,000 does not exceed the "
                         "threshold\n"), TURNOVER) != 1200000
    assert TURNOVER not in extract("The company had a turnover of £632,000 or less\n")  # a limit after the number
    assert TURNOVER not in extract("We note turnover of £5,000 in the year\n")  # bare "of": nothing says it was had
    assert review(extract("The company had a turnover of £5,000 in the year\n"), 5000)


def test_nil_high_only_on_short_lines():  # 6; the line after "previous year" made up
    found = extract("2022 2021 Lo INCOME Be . \ grants rec'd * 6590 5060 income deferred from previous year "
                    "Total income - 7,590 6,060 Expenditure 3,000 2,500\n")
    assert value(found, TURNOVER) == 0 and found[TURNOVER]["confidence"] == "review"
    for line in ("Turnover - 2,997", "Turnover - 812"):
        found = extract(line + "\n")
        assert value(found, TURNOVER) == 0 and found[TURNOVER]["confidence"] == "high", line


# ---------- Round 9b: statement-name headings in the wrong places (snippets real, dev split, unless marked made up) ----------
def test_contents_page_statement_name_opens_no_income_rows():  # 1; the Debtors and Turnover-heading tables made up
    doc = ("||Income and Expenditure Statement||\n||Notes to the Accounts||\n||AuditExemptionStatement |8||\n"
           "||  Directors' Responsibilities Statements||\n||=||\n|Attachment||CIC34 ||88||\n")
    assert TURNOVER not in extract(doc)  # (a): a valued row that is not an income row cancels the rows
    assert TURNOVER not in extract("#### INCOME\n|Debtors|5,000|\n|Expenditure|4,000|\n")  # (a), plain heading line
    found = extract("|Turnover|||\n|Grants|5,000|\n|Total|4,000|\n")  # (b): one row that does not equal the total
    assert value(found, TURNOVER) == 4000 and found[TURNOVER]["confidence"] == "review"
    assert high(extract("|Turnover|||\n|Grants|5,000|\n|Total|5,000|\n"), 5000)
    assert high(extract("|Turnover|||\n|Grants|5,000|\n||=||\n"), 5000)  # (c): the nil mark is skipped, not the total


def test_statement_name_in_balance_sheet_reserves_opens_no_income_rows():  # 2; all but the first three rows made up
    rows = "|Total Net Assets||0|165.00|\n|Profit and Loss Account||||\n|TotalFunds:||0|165.00|\n"
    assert TURNOVER not in extract(rows)
    assert TURNOVER not in extract("||2022|2023|\n" + rows, "2023-03-31")  # prior year first: 165 is this year's
    assert TURNOVER not in extract("|Income Statement|||\n|Grants|5,000|\n|TotalFunds:|5,000|\n")  # (a)
    assert TURNOVER not in extract("|Profit and loss account|||\n||165|\n")  # (b): a total with no income row above
    assert TURNOVER not in extract("|Net assets|165|\n|Profit and loss account|||\n|Grants|5,000|\n"
                                   "|Expenditure|4,000|\n")  # (c): no income rows opened inside the reserves
    assert high(extract("|Income Statement|2023|2022|\n|Grants and Funds|32440|18369|\n|Expenditure|31623|18015|\n"),
                32440)  # Round 8 rule 2 still holds


# ---------- Round 9d: from hand-checking 100 new turnover fills (snippets real, unless marked made up) ----------
def test_directors_report_sentence_is_review():  # 1
    assert review(extract("our sales turnover was £5,825\n"), 5825)


def test_trading_income_is_a_component_not_turnover():  # 2; the headings made up, the last pair joined into one table
    rows = "|Trading Income|£85,217||£85,217|£66,726|\n|Total Income|£104,717|£40,219|£144,936|£166,876|\n"
    assert high(extract("|Receipts||||\n" + rows), 144936)  # the Total Income row itself
    assert review(extract("|Income||||\n" + rows), 144936)  # a total over one row it does not equal
    assert TURNOVER not in extract("|TradingIncome|_ 390|\"84 oe|\n")
    assert value(extract("|TradingIncome|_ 390|\"84 oe|\n|~ Total Income | |ae 1,710|1,410 ||\n"), TURNOVER) == 1710


def test_account_code_cell_before_label_cell():  # 3; the Income and Expenditure rows made up
    assert high(extract("|Income|||\n||3200|Fee Income ASC|30488.99|\n|Expenditure|||\n"), 30488.99)


def test_pound_year_cells_are_headings():  # 4; the Income, Grants and Expenditure rows made up
    assert cell_value("£ 2008") == (None, "") and cell_value("2008") == (None, "")
    assert TURNOVER not in extract("|Income|||||\n||£|£|£ 2008|£ 2007|\n")
    assert high(extract("|Income|||||\n||£|£|£ 2008|£ 2007|\n|Grants|||5,000|4,000|\n|Expenditure|||||\n"), 5000)


def test_restricted_subtotal_is_never_the_turnover():  # 5; the Income heading and the second table made up
    found = extract("|Income|||\n|Total Restncted Income|17,285 71|\n|Total Income|31,246 95|\n")
    assert abs(value(found, TURNOVER) - 31246.95) <= 1  # table cells drop the pence: 31,246
    assert found[TURNOVER]["confidence"] == "review"  # one category row that does not equal the total
    assert TURNOVER not in extract("|Income|||\n|Unrestricted income|5,000|\n|Expenditure|4,000|\n")


def test_cash_account_with_opening_balance_is_review():  # 6
    line = "Income £15503.13 Expenditure £13869.34\n"
    assert high(extract(line), 15503.13)
    assert review(extract("|OpeningBalance|£9450.06|\n\n" + line), 15503.13)


# ---------- Round 10: financial-year headings (snippets real, unless marked made up) ----------
def test_financial_year_headings_take_the_last_column():  # 1; the heading variants made up
    doc = ("||18/19|19/20|20/21|\n|---|---|---|---|\n|Income Grant Funding|£24080|£24500|£49045|\n"
           "|Expenditure Funding Restricted Activities|£24190.17|£19029.83|£33257.13|\n")
    assert high(extract(doc, "2021-03-31"), 49045)  # the 20/21 column, not the oldest (24,080)
    for cell, y in (("2018/19", 2019), ("18/19", 2019), ("2019-20", 2020), ("2020/2021", 2021), ("20/21", 2021),
                    ("FY 20/21", 2021), ("FY2020/21", 2021), ("2020–21", 2021), ("99/00", 2000)):
        assert cell_year(cell) == y, cell
    assert cell_value("20/21") == (None, "") and heading_only(["", "19/20", "20/21"], 1)


def test_fractions_and_dates_are_not_financial_years():  # 2; made up
    assert header_years(["Debtors", "1/2", "3/4"], 1) is None
    assert header_years(["Turnover", "31/3", "12/2020"], 1) is None
    assert header_years(["Turnover", "18/20"], 1) is None  # not consecutive
