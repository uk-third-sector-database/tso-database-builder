"""Checks for find_cic_financials (no data files). Snippets marked "real" are verbatim from dev-split
documents; the rest are made up."""
from find_cic_financials import CA, CR, EMPLOYEES, NCA, TURNOVER, cell_value, extract, layout_of, to_number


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
