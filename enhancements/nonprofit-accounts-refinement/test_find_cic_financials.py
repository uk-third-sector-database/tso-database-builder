"""Checks for find_cic_financials (no data files). Snippets marked "real" are verbatim from dev-split
documents; the rest are made up."""
from find_cic_financials import CA, CR, EMPLOYEES, NCA, TURNOVER, accounts_lines, cell_value, extract, to_number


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
    assert cell_value("§5,008") == (5008, "parsed")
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


def test_glued_note_digit_repaired_by_identity():  # real (15451726, 2025)
    doc = ("||Notes|2025|\n"
           "|---|---|---|\n"
           "|||£|\n"
           "|Total currentassets:|2|9,220|\n"
           "|Creditors: amounts falling duc within one year:|3|(43,452 )|\n"
           "|Netcurrentassets (liabilities):|(|14,232)|\n")
    found = extract(doc)
    assert (value(found, CA), value(found, CR), value(found, NCA)) == (29220, 43452, -14232)
    assert found[CA]["confidence"] == "review" and found[CR]["confidence"] == "high"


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


def test_cic34_cut():
    doc = ("Our Community Interest Company Report is attached.\n"  # passing mention: no cut
           "|Net current assets||500|\n\n"
           "# COMMUNITY INTEREST ANNUAL REPORT\n"
           "|Numberof ex-homeless employees|30|\n"
           "The average number of employees during the year was 12.\n")
    assert len(accounts_lines(doc)) == 3
    found = extract(doc)
    assert value(found, NCA) == 500
    assert EMPLOYEES not in found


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
