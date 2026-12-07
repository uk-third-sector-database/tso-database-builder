from .build_public_spine import *
import pytest
from handler.base_definitions import public_spine_entry_creator, sub_spine_entry_creator, extra_csv_entry_creator, match_csv_entry_creator, MATCHES_CSV_FIELDS, SUB_SPINE_CSV_FIELDS, SPINE_CSV_FIELDS, EXTRA_DETAILS_CSV_FIELDS
import tempfile


def build_spine_for_test(files):
    # the external linkage files (dkane sameas / oscr linkage) are not part of these fixtures:
    # point at clearly-nonexistent paths and allow them to be missing, so every test runs with
    # empty linkage tables regardless of what is on the machine
    return process_csvs_to_build_spine(files,
                                       allow_missing_linkage=True,
                                       sameas_file='no_such_sameas_fixture.csv',
                                       oscr_links_file='no_such_oscr_linkage_fixture.csv')


def expected_public_spine_row(overrides):
    # the published spine writes is_cic as the literal string "False" (or "True"):
    # to_main_csv() fills a blank is_cic with "False". Expected main rows therefore use
    # "False" unless a test overrides it.
    entry = public_spine_entry_creator({"is_cic" : "False"})
    entry.update(**overrides)
    return entry


def assert_files_basically_same(a,b,ignore=False):
    def filter_na_lines(line):
        return not line.startswith('n/a')
    
    a_lines = a.split('\n')
    b_lines = b.split('\n')
    
    if ignore:
        compare_pairs = [(a_line,b_line) for a_line,b_line in zip(filter(filter_na_lines,a_lines),filter(filter_na_lines,b_lines))]
    else:
        compare_pairs = zip(a.split('\n'),b.split('\n'))
    for a_line, b_line in compare_pairs:
        assert a_line.strip() == b_line.strip()


def write_csv(file_name, data, fieldnames):
    with open(file_name, mode='w+', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in data:
            if any(field.strip() for field in row.values()):
                filtered_row = {key: row[key] for key in fieldnames if key in row}
                writer.writerow(filtered_row)
    # print(f'Data saved to {file_name}')
    return file_name

def write_expected_data_to_tmp_file(data, supplementarydata, matchesdata):
    with tempfile.NamedTemporaryFile(mode='w', delete=False, newline='', suffix='.csv') as tmp_file:
#        base_name = tmp_file.name.strip('.csv')
        base_name, file_ext = os.path.splitext(tmp_file.name)
        main_file = write_csv(tmp_file.name, data, SPINE_CSV_FIELDS)
        supplementary_file = write_csv(f'{base_name}.supplementary.csv', supplementarydata, EXTRA_DETAILS_CSV_FIELDS)
        matches_file = write_csv(f'{base_name}.matches.csv', matchesdata, MATCHES_CSV_FIELDS)
    
    return main_file, supplementary_file, matches_file

def write_input_data_to_tmp_file(data, supplementarydata, fieldnames):
    with tempfile.NamedTemporaryFile(mode='w', delete=False, newline='', suffix='.csv') as tmp_file:
        #base_name = tmp_file.name.strip('.csv')
        base_name, file_ext = os.path.splitext(tmp_file.name)
        
        main_file = write_csv(tmp_file.name, data, fieldnames)
        supplementary_file = write_csv(f'{base_name}.supplementary.csv', supplementarydata, EXTRA_DETAILS_CSV_FIELDS)
        print(f'{base_name}.supplementary.csv')
        
    return main_file

@pytest.fixture
def setup_base_oscr_orgs():
    b = sub_spine_entry_creator({
        "uid" : "GB-SC-101",
        "organisationname" : "101 Trust Fund",
        "normalisedname" : "101 TRUST FUND",
        "fulladdress" : "1 Trust Fund Lane",
        "city" : "Dundee",
        "postcode" : "LL1 1LL",
        "companyid" : "",
        "registerdate" : "23/06/1961",
        "removeddate" : "23/06/2019",
        "source" : "oscr",
        "id_in_source" : "101",})

    b1 = sub_spine_entry_creator({
        "uid" : "GB-SC-102",
        "organisationname" : "The Charity group",
        "normalisedname" : "THE CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Edinburgh",
        "postcode" : "EH1 1EH",
        "companyid" : "",
        "registerdate" : "01/06/1998",
        "removeddate" : "",
        "source" : "oscr",
        "id_in_source" : "102",})
    
    b2 = sub_spine_entry_creator({
        "uid" : "GB-SC-103",
        "organisationname" : "The 41st Charity group",
        "normalisedname" : "THE 41ST CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Glasgow",
        "postcode" : "G1 1EH",
        "companyid" : "",
        "registerdate" : "01/12/1999",
        "removeddate" : "",
        "source" : "oscr",
        "id_in_source" : "103",})
    
    b['crossborder']='1'
    b1['crossborder']=''
    b2['crossborder']=''

    return [b,b1,b2]

@pytest.fixture
def setup_base_ccew_orgs():
    b = sub_spine_entry_creator({
       "uid" : "GB-CHC-1001",
       "organisationname" : "101 Trust Fund",
       "normalisedname" : "101 TRUST FUND",
       "fulladdress" : "1 Trust Fund Lane",
       "city" : "Dundee",
       "postcode" : "LL1 1LL",
       "companyid" : "1234",
       "registerdate" : "23/06/1961",
       "removeddate" : "23/06/2019",
       "source" : "ccew",
       "id_in_source" : "1001",})
    
    b1 = sub_spine_entry_creator({
       "uid" : "GB-CHC-1002",
       "organisationname" : "The Charity group",
       "normalisedname" : "THE CHARITY GROUP",
       "fulladdress" : "High Street House",
       "city" : "Edinburgh",
       "postcode" : "EH1 1EH",
       "companyid" : "",
       "registerdate" : "01/06/1998",
       "removeddate" : "",
       "source" : "ccew",
       "id_in_source" : "1002",})
   
    b2 = sub_spine_entry_creator({
       "uid" : "GB-CHC-1003",
       "organisationname" : "The 51st Charity group",
       "normalisedname" : "THE 51ST CHARITY GROUP",
       "fulladdress" : "High Street House",
       "city" : "Glasgow",
       "postcode" : "G1 1EH",
       "companyid" : "",
       "registerdate" : "01/12/1990",
       "removeddate" : "",
       "source" : "ccew",
       "id_in_source" : "1003",})
    
    b['cqc_reg'] = ''
    b1['cqc_reg'] = ''
    b2['cqc_reg'] = ''
    
    return [b,b1,b2]
    
# add a @pytest.mark.parametrize() to run this with different inputs/expectations
# change a SC entry so it has to go to extras
# change a CHC entry so the match is multiple
# 

def test_oscr_merge_in(setup_base_ccew_orgs,setup_base_oscr_orgs):
    oscr_datarows = setup_base_oscr_orgs
    ccew_datarows = setup_base_ccew_orgs
    oscr_extras = [extra_csv_entry_creator({})]
    ccew_extras = [extra_csv_entry_creator({})]
    
    oscr_file = write_input_data_to_tmp_file(oscr_datarows,oscr_extras,SUB_SPINE_CSV_FIELDS+['crossborder'])
    ccew_file = write_input_data_to_tmp_file(ccew_datarows,ccew_extras,SUB_SPINE_CSV_FIELDS)
    
    main_orgs = build_spine_for_test([ccew_file,oscr_file])
    

    # Write out to temporary files in a temp directory
    with tempfile.TemporaryDirectory() as temp_dir:
        print(temp_dir)
        main_file = f"{temp_dir}/main.csv"
        extra_file = f"{temp_dir}/extra.csv"
        match_file = f"{temp_dir}/match.csv"
        main_orgs.write_out(main_file, extra_file, match_file)
        # Read the contents of the temporary files
        with open(main_file) as main_csv_file:
            main_csv = main_csv_file.read()
            print(f'main_csv, output of process_csvs_to_build_spine: {main_csv}')
        with open(extra_file) as extra_csv_file:
            extra_csv = extra_csv_file.read()
        with open(match_file) as match_csv_file:
            match_csv = match_csv_file.read()

    expected_main_rows = [
    expected_public_spine_row({
        "uid" : "GB-CHC-1001",
        "organisationname" : "101 Trust Fund",
        "normalisedname" : "101 TRUST FUND",
        "fulladdress" : "1 Trust Fund Lane",
        "city" : "Dundee",
        "postcode" : "LL1 1LL",
        "registerdate" : "23/06/1961",
        "removeddate" : "23/06/2019",}),
    expected_public_spine_row({
        "uid" : "GB-CHC-1002",
        "organisationname" : "The Charity group",
        "normalisedname" : "THE CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Edinburgh",
        "postcode" : "EH1 1EH",
        "registerdate" : "01/06/1998",
        }),
    expected_public_spine_row({
        "uid" : "GB-CHC-1003",
        "organisationname" : "The 51st Charity group",
        "normalisedname" : "THE 51ST CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Glasgow",
        "postcode" : "G1 1EH",
        "registerdate" : "01/12/1990",
        }),
    expected_public_spine_row({"uid" : "GB-SC-102",
        "organisationname" : "The Charity group",
        "normalisedname" : "THE CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Edinburgh",
        "postcode" : "EH1 1EH",
        "companyid" : "",
        "registerdate" : "01/06/1998",
        "removeddate" : "",
        }),
    expected_public_spine_row({
        "uid" : "GB-SC-103",
        "organisationname" : "The 41st Charity group",
        "normalisedname" : "THE 41ST CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Glasgow",
        "postcode" : "G1 1EH",
        "registerdate" : "01/12/1999",
        }),]


    expected_extra_rows = []#extra_csv_entry_creator({})]

    expected_main_csv,expected_extra_csv,b = write_expected_data_to_tmp_file(expected_main_rows,expected_extra_rows,[])

    with open(expected_main_csv) as csv_file:
        expected_main_csv = csv_file.read()

    assert_files_basically_same(main_csv, expected_main_csv)

    with open(expected_extra_csv) as csv_file:
        expected_extra_csv = csv_file.read()

    assert_files_basically_same(extra_csv, expected_extra_csv)
    

def test_oscr_merge_extras(setup_base_ccew_orgs,setup_base_oscr_orgs):
    oscr_datarows = setup_base_oscr_orgs
    ccew_datarows = setup_base_ccew_orgs

    # edit OSCR to create a link with additional data
    oscr_datarows[0]['city'] = 'Perth'
    oscr_datarows[0]['postcode'] = 'PL1 1LL'
    print(f'oscr_datarows = {oscr_datarows}')
    oscr_extras = [extra_csv_entry_creator({})]
    ccew_extras = [extra_csv_entry_creator({})]
    
    oscr_file = write_input_data_to_tmp_file(oscr_datarows,oscr_extras,SUB_SPINE_CSV_FIELDS+['crossborder'])
    ccew_file = write_input_data_to_tmp_file(ccew_datarows,ccew_extras,SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccew_file,oscr_file])
    print('STORES: ')
    print(f'_store = {main_orgs._store}')
    print(f'byname = {main_orgs.byname}')
    print(f'bycompanyid = {main_orgs.bycompanyid}')
    print(f'bysourceid = {main_orgs.bysourceid}')

    print(f'\n\nMainOrgs =  {[(i.uid,i.matched_orgs) for i in main_orgs._store.values()]}')

    # Write out to temporary files in a temp directory
    with tempfile.TemporaryDirectory() as temp_dir:
        print(temp_dir)
        main_file = f"{temp_dir}/main.csv"
        extra_file = f"{temp_dir}/extra.csv"
        match_file = f"{temp_dir}/match.csv"

        # function being tested:
        main_orgs.write_out(main_file, extra_file, match_file)
        
        # Read the contents of the temporary files
        with open(main_file) as main_csv_file, open(extra_file) as extra_csv_file, open(match_file) as match_csv_file:
            main_csv = main_csv_file.read()
            extra_csv = extra_csv_file.read()
            match_csv = match_csv_file.read()

        
        
        
    expected_main_rows = [
    expected_public_spine_row({
        "uid" : "GB-CHC-1001",
        "organisationname" : "101 Trust Fund",
        "normalisedname" : "101 TRUST FUND",
        "fulladdress" : "1 Trust Fund Lane",
        "city" : "Dundee",
        "postcode" : "LL1 1LL",
        "registerdate" : "23/06/1961",
        "removeddate" : "23/06/2019",
        }),
    expected_public_spine_row({
        "uid" : "GB-CHC-1002",
        "organisationname" : "The Charity group",
        "normalisedname" : "THE CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Edinburgh",
        "postcode" : "EH1 1EH",
        "registerdate" : "01/06/1998",
        }),
    expected_public_spine_row({
        "uid" : "GB-CHC-1003",
        "organisationname" : "The 51st Charity group",
        "normalisedname" : "THE 51ST CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Glasgow",
        "postcode" : "G1 1EH",
        "registerdate" : "01/12/1990",
        }),
    expected_public_spine_row({"uid" : "GB-SC-102",
        "organisationname" : "The Charity group",
        "normalisedname" : "THE CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Edinburgh",
        "postcode" : "EH1 1EH",
        "companyid" : "",
        "registerdate" : "01/06/1998",
        "removeddate" : "",
        }),
    expected_public_spine_row({
        "uid" : "GB-SC-103",
        "organisationname" : "The 41st Charity group",
        "normalisedname" : "THE 41ST CHARITY GROUP",
        "fulladdress" : "High Street House",
        "city" : "Glasgow",
        "postcode" : "G1 1EH",
        "registerdate" : "01/12/1999",
        })]
    
    expected_extra_rows = [extra_csv_entry_creator({"uid" : "GB-SC-101",
                                                "city" : "Perth",
                                                "fulladdress" : "1 Trust Fund Lane",
                                                "postcode" : "PL1 1LL",
                                                "source" : "oscr",})]
    
    expected_match_row = [match_csv_entry_creator({"uid" : 'GB-CHC-1001',
    "orgA_id_in_source" : "1001",
    "orgA_source" : "ccew",
    "orgA_uid" : "GB-CHC-1001",
    "orgB_id_in_source" : "101",
    "orgB_source" : "oscr",
    "orgB_uid" : "GB-SC-101",
    'match_type' : "name - crossborder",})]

    expected_main_csv, expected_extra_csv, expected_matches_csv = write_expected_data_to_tmp_file(expected_main_rows,expected_extra_rows,expected_match_row)
    print(f' expected_MAIN_csv = {expected_main_csv}')
    print(f' expected_EXTRAS_csv = {expected_extra_csv}')
    print(f' expected_MATCHES_csv = {expected_matches_csv}')
    with open(expected_main_csv) as csv_file:
        expected_main_csv = csv_file.read()

    assert main_csv == expected_main_csv

    with open(expected_extra_csv) as csv_file:
        expected_extra_csv = csv_file.read()

    print(' extra_csv = ', extra_csv)
    assert_files_basically_same(extra_csv, expected_extra_csv)

    
    with open(expected_matches_csv) as csv_file:
        expected_matches_csv = csv_file.read()
    
    assert_files_basically_same(match_csv, expected_matches_csv)


@pytest.mark.parametrize('reg_dateA,reg_dateB,expected_primary_date,expected_extra_date,expected_extra_source',
[('01/01/2010','','01/01/2010','',''),
('01/01/2010','01/04/2010','01/01/2010','01/04/2010','oscr'),
('01/01/2010','01/04/2009','01/04/2009','01/01/2010','ccew')
])
def test_merge_dates(reg_dateA, reg_dateB, expected_primary_date, expected_extra_date, expected_extra_source):
    baserow = sub_spine_entry_creator({
        "uid" : "GB-CHC-001",
        "organisationname" : "org",
        "normalisedname" : "ORG",
        "registerdate" : reg_dateA,
        "source" : "ccew",
        "id_in_source" : "001",})
    if reg_dateB:
        new_row = sub_spine_entry_creator({
            "uid" : "GB-SC-44",
            "organisationname" : "org",
            "normalisedname" : "ORG",
            "registerdate" : reg_dateB,
            "source" : "oscr",
            "crossborder" : '1',
            "id_in_source" : "44",})
        if expected_extra_source == 'oscr': uid = "GB-SC-44"
        else: uid =  "GB-CHC-001"
        expected_extra = extra_csv_entry_creator({"uid" : uid,
          "registerdate" : expected_extra_date,
            "source" : expected_extra_source,})
    else:
        new_row = sub_spine_entry_creator({})
        expected_extra = extra_csv_entry_creator({})

    expected_main = expected_public_spine_row({
        "uid" : "GB-CHC-001",
        "organisationname" : "org",
        "normalisedname" : "ORG",
        "registerdate" : expected_primary_date,
        })

    base_file = write_input_data_to_tmp_file([baserow],[],SUB_SPINE_CSV_FIELDS)
    print(f'base_file = {base_file}')
    new_file = write_input_data_to_tmp_file([new_row],[],SUB_SPINE_CSV_FIELDS+['crossborder'])

    expected_main_csv, expected_extra_csv, expected_matches_csv = write_expected_data_to_tmp_file([expected_main],[expected_extra],[])
    print(f'expected_main_csv = {expected_main_csv}')
    with open(expected_main_csv) as csv_file: expected_main_csv = csv_file.read()
    with open(expected_extra_csv) as csv_file: expected_extra_csv = csv_file.read()

    
    main_orgs = build_spine_for_test([base_file,new_file])
    print('STORES after process_csvs_to_build_spine: ')
    print(f'_store = {main_orgs._store}')
    print(f'byname = {main_orgs.byname}')
    print(f'bycompanyid = {main_orgs.bycompanyid}')
    print(f'bysourceid = {main_orgs.bysourceid}')
    
    # Write out to temporary files in a temp directory
    with tempfile.TemporaryDirectory() as temp_dir:
        main_file = f"{temp_dir}/main.csv"
        extra_file = f"{temp_dir}/extra.csv"
        match_file = f"{temp_dir}/match.csv"

        # function being tested:
        main_orgs.write_out(main_file, extra_file, match_file)
        print('\n\nSTORES after write_out: ')
        print(f'_store = {main_orgs._store}')
        print(f'byname = {main_orgs.byname}')
        print(f'bycompanyid = {main_orgs.bycompanyid}')
        print(f'bysourceid = {main_orgs.bysourceid}')
        
        # Read the contents of the temporary files
        with open(main_file) as main_csv_file, open(extra_file) as extra_csv_file, open(match_file) as match_csv_file:
            main_csv = main_csv_file.read()
            extra_csv = extra_csv_file.read()
            match_csv = match_csv_file.read()

        
        
    
    assert main_csv == expected_main_csv
    assert_files_basically_same(extra_csv, expected_extra_csv)

def test_sort_extras():
    baserow = sub_spine_entry_creator({
        "uid" : "GB-CHC-001",
        "organisationname" : "org",
        "normalisedname" : "ORG",
        "registerdate" : '01/01/1990',
        "source" : "ccew",
        "id_in_source" : "001",})        
    new_row = sub_spine_entry_creator({
        "uid" : "GB-SC-44",
        "organisationname" : "org",
        "normalisedname" : "ORG",
        "registerdate" : '01/01/1991',
        "source" : "oscr",
        "crossborder" : '1',
        "id_in_source" : "44",})
    
    expected_main = expected_public_spine_row({
        "uid" : "GB-CHC-001",
        "organisationname" : "org",
        "normalisedname" : "ORG",
        "registerdate" : '01/01/1990',
        }),
    expected_extra = extra_csv_entry_creator(
        {"uid" : "GB-SC-44",
        "registerdate" : '01/01/1991',
        "source" : "oscr",})

    base_file = write_input_data_to_tmp_file([baserow],[],SUB_SPINE_CSV_FIELDS)
    new_file = write_input_data_to_tmp_file([new_row],[],SUB_SPINE_CSV_FIELDS+['crossborder'])

        
    main_orgs = build_spine_for_test([base_file,new_file])
    print('STORES after process_csvs_to_build_spine: ')
    print(f'_store = {main_orgs._store}')
    print(f'byname = {main_orgs.byname}')
    print(f'bycompanyid = {main_orgs.bycompanyid}')
    print(f'bysourceid = {main_orgs.bysourceid}')
    
    expected_extra = ExtraInfo(
        uid = "GB-SC-44",
        registerdate = '01/01/1991',
        source = "oscr",)

    main_orgs._store["GB-CHC-001"].sort_matches()
    main_orgs._store["GB-CHC-001"].sort_extras()
    print('STORES after sort_extras: ')
    print(f'_store = {main_orgs._store}')
    assert main_orgs._store["GB-CHC-001"].extras == [expected_extra]
    


def test_extras_no_change():
    baserow = sub_spine_entry_creator({
    "uid" : "GB-SC-44",
    "organisationname" : "org",
    "normalisedname" : "ORG",
    "registerdate" : '01/01/1990',
    "source" : "oscr",
    "id_in_source" : "44",})  
    extra = extra_csv_entry_creator(
    {"uid" : "GB-SC-44",
    "registerdate" : '01/01/1991',
    "source" : "oscr",})      

    base_file = write_input_data_to_tmp_file([baserow],[extra],SUB_SPINE_CSV_FIELDS)
    supp_file = base_file.replace('.csv','.supplementary.csv')

    main_orgs = build_spine_for_test([base_file])
    with tempfile.TemporaryDirectory() as temp_dir:
        main_file = f"{temp_dir}/main.csv"
        extra_file = f"{temp_dir}/extra.csv"
        match_file = f"{temp_dir}/match.csv"

        main_orgs.write_out(main_file, extra_file, match_file)

        with open(main_file) as main_csv_file, open(extra_file) as extra_csv_file, open(base_file) as expected_main_file, open(supp_file) as expected_supp_file:
            main_csv = main_csv_file.read()
            extra_csv = extra_csv_file.read()


            expected_supp = expected_supp_file.read()
    
    assert_files_basically_same(extra_csv, expected_supp)

# (a commented-out xfail marker used to sit here: the per-uid compression it referred to is
# now implemented in build_public_spine.compress_extras_per_uid, applied in sort_extras)
def test_sort_extras_compressed(setup_base_ccew_orgs):
    '''supplementary file should have data compressed, so that all data for a given uid is on one line, unless the course provided more than one entry for a given field'''
    
    # one organisation:
    ccew_row = setup_base_ccew_orgs[0]
    print(ccew_row)
    # supplementary data:
    ccew_extras = [extra_csv_entry_creator({"uid" : "GB-CHC-1001",
                    "organisationname" : "1001 Trust Fund"}),
                extra_csv_entry_creator({"uid" : "GB-CHC-1001",
                    "fulladdress" : "An old address",
                    "city" : "Dundee",
                    "postcode" : "LL1 1LJ",}),
                extra_csv_entry_creator({"uid" : "GB-CHC-1001",
                    "registerdate" : "23/07/1961"}),
                extra_csv_entry_creator({"uid" : "GB-CHC-1001",
                    "removeddate" : "01/01/2019"})]
    
    # expected spine file:
    expected_spine = expected_public_spine_row({**ccew_row})
    print(expected_spine)
    # expected supplementary file:
    expected_supp = extra_csv_entry_creator({"uid" : "GB-CHC-1001",
                                            "organisationname" : "1001 Trust Fund",
                                            "fulladdress" : "An old address",
                                            "city" : "Dundee",
                                            "postcode" : "LL1 1LJ", # matches the input extra above (a previous expectation had a typo, 'LL1 1LLJ')
                                            "registerdate" : "23/07/1961",
                                            "removeddate" : "01/01/2019"})
    
    # write input data to files:
    ccew_file = write_input_data_to_tmp_file([ccew_row],ccew_extras,SUB_SPINE_CSV_FIELDS)
    supp_file = ccew_file.replace('.csv','.supplementary.csv')

    # process:
    main_orgs = build_spine_for_test([ccew_file])
    print(main_orgs)
    assert len(main_orgs._store["GB-CHC-1001"].extras) == len(ccew_extras)

    # write expected data to files:
    expected_main_csv, expected_extra_csv, _ = write_expected_data_to_tmp_file([expected_spine],[expected_supp],[])
    print(f'expected_main_csv = {expected_main_csv}')
    with open(expected_main_csv) as csv_file: expected_main_csv = csv_file.read()
    with open(expected_extra_csv) as csv_file: expected_extra_csv = csv_file.read()

    # do the write_out process - this is what we're testing
    with tempfile.TemporaryDirectory() as temp_dir:
        main_file = f"{temp_dir}/main.csv"
        extra_file = f"{temp_dir}/extra.csv"
        match_file = f"{temp_dir}/match.csv"
        main_orgs.write_out(main_file, extra_file, match_file)
        with open(main_file) as main_csv_file, open(extra_file) as extra_csv_file:
            main_csv = main_csv_file.read()
            extra_csv = extra_csv_file.read()

    assert_files_basically_same(extra_csv, expected_extra_csv)



def test_build_subspine_list(setup_base_oscr_orgs):

    oscr_datarows = setup_base_oscr_orgs
        
    oscr_file = write_input_data_to_tmp_file(oscr_datarows,[],SUB_SPINE_CSV_FIELDS+['crossborder'])

    # build list:
    l = convert_csv_to_list_of_subspine_orgs(oscr_file)

    expected_l = [SubSpineOrg(**row) for row in oscr_datarows]

    assert expected_l == l


# repeat CIS tests for CQC (@pytest.mark.parameterise)
@pytest.mark.parametrize('basesource,mergesource,basename,mergename,match_expected',
[('oscr','CareInspectorateScot','ORG','ORG',True),
('ccew','CareInspectorateScot','ORG','ORG',False),

])
def test_CIS_link(basesource,mergesource,basename,mergename,match_expected):
    baserow = sub_spine_entry_creator({
        "uid" : "GB-SC-001",
        "organisationname" : "org",
        "normalisedname" : basename,
        "registerdate" : '01/01/1990',
        "source" : basesource,
        "id_in_source" : "001",})
    cis_row = sub_spine_entry_creator({
            "uid" : "GB-CIS-44",
            "organisationname" : "org",
            "normalisedname" : mergename,
            "registerdate" : '01/01/1991',
            "source" : mergesource,
            "id_in_source" : "44",})


    expected_main = expected_public_spine_row({
        "uid" : "GB-SC-001",
        "organisationname" : "org",
        "normalisedname" : basename,
        "registerdate" : '01/01/1990',
        })
    if match_expected:
        expected_extra = extra_csv_entry_creator({"uid" : "GB-CIS-44",
            "registerdate" : '01/01/1991',
            "source" : "CareInspectorateScot",})
        expected_match = match_csv_entry_creator({
            "uid" : 'GB-SC-001',
            "orgA_id_in_source" : "001",
            "orgA_source" : basesource,
            "orgA_uid" : 'GB-SC-001',
            "orgB_id_in_source" : "44",
            "orgB_source" : mergesource,
            "orgB_uid" : "GB-CIS-44",
            'match_type' : "name - care",})
    else:
        expected_match = match_csv_entry_creator({})
        expected_extra = extra_csv_entry_creator({})
    

    base_file = write_input_data_to_tmp_file([baserow],[],SUB_SPINE_CSV_FIELDS)
    new_file = write_input_data_to_tmp_file([cis_row],[],SUB_SPINE_CSV_FIELDS)

    expected_main_csv, expected_extra_csv, expected_matches_csv = write_expected_data_to_tmp_file([expected_main],[expected_extra],[expected_match])
    print(f'expected_main_csv = {expected_main_csv}')
    with open(expected_main_csv) as csv_file: expected_main_csv = csv_file.read()
    with open(expected_extra_csv) as csv_file: expected_extra_csv = csv_file.read()
    with open(expected_matches_csv) as csv_file: expected_match_csv = csv_file.read()

    
    main_orgs = build_spine_for_test([base_file,new_file])
    print('STORES after process_csvs_to_build_spine: ')
    print(f'_store = {main_orgs._store}')
    print(f'byname = {main_orgs.byname}')
    print(f'bycompanyid = {main_orgs.bycompanyid}')
    print(f'bysourceid = {main_orgs.bysourceid}')
    
    # Write out to temporary files in a temp directory
    with tempfile.TemporaryDirectory() as temp_dir:
        main_file = f"{temp_dir}/main.csv"
        extra_file = f"{temp_dir}/extra.csv"
        match_file = f"{temp_dir}/match.csv"

        # function being tested:
        main_orgs.write_out(main_file, extra_file, match_file)
        print('\n\nSTORES after write_out: ')
        print(f'_store = {main_orgs._store}')
        print(f'byname = {main_orgs.byname}')
        print(f'bycompanyid = {main_orgs.bycompanyid}')
        print(f'bysourceid = {main_orgs.bysourceid}')
        
        # Read the contents of the temporary files
        with open(main_file) as main_csv_file, open(extra_file) as extra_csv_file, open(match_file) as match_csv_file:
            main_csv = main_csv_file.read()
            extra_csv = extra_csv_file.read()
            match_csv = match_csv_file.read()

        
        
    
    assert main_csv == expected_main_csv
    assert_files_basically_same(extra_csv, expected_extra_csv)
    assert_files_basically_same(match_csv, expected_match_csv)

@pytest.mark.parametrize('ccew_remdate,oscr_remdate',
[('01/02/2019',''),
('','01/02/2019')])
def test_degreg_date(setup_base_ccew_orgs,setup_base_oscr_orgs,ccew_remdate,oscr_remdate):
    # when there's a match, only fill spine dereg date if all matched orgs have also been deregistered
    
    oscr_datarow = [setup_base_oscr_orgs[0]]
    ccew_datarow = [setup_base_ccew_orgs[0]]
    ccew_datarow[0]['removeddate'] =  ccew_remdate
    oscr_datarow[0]['removeddate'] = oscr_remdate
    oscr_extras = [extra_csv_entry_creator({})]
    ccew_extras = [extra_csv_entry_creator({})]
    
    oscr_file = write_input_data_to_tmp_file(oscr_datarow,oscr_extras,SUB_SPINE_CSV_FIELDS+['crossborder'])
    ccew_file = write_input_data_to_tmp_file(ccew_datarow,ccew_extras,SUB_SPINE_CSV_FIELDS)
    
    main_orgs = build_spine_for_test([ccew_file,oscr_file])
    

    # Write out to temporary files in a temp directory
    with tempfile.TemporaryDirectory() as temp_dir:
        print(temp_dir)
        main_file = f"{temp_dir}/main.csv"
        extra_file = f"{temp_dir}/extra.csv"
        match_file = f"{temp_dir}/match.csv"
        main_orgs.write_out(main_file, extra_file, match_file)
        # Read the contents of the temporary files
        with open(main_file) as main_csv_file:
            main_csv = main_csv_file.read()
            print(f'main_csv, output of process_csvs_to_build_spine: {main_csv}')
        with open(extra_file) as extra_csv_file:
            extra_csv = extra_csv_file.read()
        with open(match_file) as match_csv_file:
            match_csv = match_csv_file.read()

    expected_main_rows = [
    expected_public_spine_row({
        "uid" : "GB-CHC-1001",
        "organisationname" : "101 Trust Fund",
        "normalisedname" : "101 TRUST FUND",
        "fulladdress" : "1 Trust Fund Lane",
        "city" : "Dundee",
        "postcode" : "LL1 1LL",
        "registerdate" : "23/06/1961",
        # A final organisation is active while either consolidated regulator
        # record is active, irrespective of which register supplies its UID.
        "removeddate" : "",}),
    ]


    expected_extra_rows = []#extra_csv_entry_creator({})]

    expected_main_csv,expected_extra_csv,b = write_expected_data_to_tmp_file(expected_main_rows,expected_extra_rows,[])

    with open(expected_main_csv) as csv_file:
        expected_main_csv = csv_file.read()

    assert_files_basically_same(main_csv, expected_main_csv)

        



def test_empty_extras():
    e = ExtraInfo(uid='1')
    assert e.isempty() == True


def test_current_status_ignores_historical_supplementary_removal():
    row = sub_spine_entry_creator({
        "uid": "GB-COH-00000001",
        "organisationname": "Restored Company",
        "normalisedname": "RESTORED COMPANY",
        "source": "CH",
        "source_register": "Companies House",
        "id_in_source": "00000001",
        "removeddate": "",
    })
    org = SubSpineOrg(
        **row,
        extras=[
            ExtraInfo(
                uid=row["uid"],
                source=row["source"],
                source_register=row["source_register"],
                removeddate="07/03/2023",
            )
        ],
    )

    assert org.removed() is False


def test_active_matched_org_with_removal_history_blanks_parent_removal():
    parent_row = sub_spine_entry_creator({
        "uid": "GB-COH-00000001",
        "organisationname": "Parent Company",
        "normalisedname": "PARENT COMPANY",
        "source": "CH",
        "source_register": "Companies House",
        "id_in_source": "00000001",
        "removeddate": "07/03/2023",
    })
    active_row = sub_spine_entry_creator({
        "uid": "GB-SC-SC000001",
        "organisationname": "Active Partner",
        "normalisedname": "ACTIVE PARTNER",
        "source": "OSCR",
        "source_register": "Scottish Charity Register",
        "id_in_source": "SC000001",
        "removeddate": "",
    })
    active_partner = SubSpineOrg(
        **active_row,
        extras=[
            ExtraInfo(
                uid=active_row["uid"],
                source=active_row["source"],
                source_register=active_row["source_register"],
                removeddate="01/02/2020",
            )
        ],
    )
    parent = CoreOrganisation(**parent_row)
    parent.matched_orgs = [(active_partner, "ftc")]

    parent.sort_extras()

    assert parent.removeddate == ""
    assert any(
        extra.uid == parent.uid and extra.removeddate == "07/03/2023"
        for extra in parent.extras
    )


def test_ccew_status_is_authoritative_for_cio_shadow_record():
    ccew_row = sub_spine_entry_creator({
        "uid": "GB-CHC-1001",
        "organisationname": "Removed CIO",
        "normalisedname": "REMOVED CIO",
        "source": "ccew",
        "source_register": "Charity Commission for England and Wales",
        "id_in_source": "1001-0",
        "removeddate": "07/03/2023",
    })
    cio_row = sub_spine_entry_creator({
        "uid": "GB-COH-CE000001",
        "organisationname": "Removed CIO",
        "normalisedname": "REMOVED CIO",
        "source": "CH",
        "source_register": "Companies House",
        "id_in_source": "CE000001",
        "removeddate": "",
    })
    parent = CoreOrganisation(**ccew_row)
    parent.matched_orgs = [
        (SubSpineOrg(**cio_row), "companyid - id_in_source")
    ]

    parent.sort_extras()

    assert parent.removeddate == "07/03/2023"


def _society_parent(removeddate):
    return CoreOrganisation(**sub_spine_entry_creator({
        "uid": "GB-MPR-17815R",
        "organisationname": "Grasmere Club Limited",
        "normalisedname": "GRASMERE CLUB LIMITED",
        "source": "mutuals",
        "source_register": "Mutuals Public Register",
        "id_in_source": "17815R",
        "removeddate": removeddate,
    }))


def _live_link(uid, source, source_register, id_in_source):
    return SubSpineOrg(**sub_spine_entry_creator({
        "uid": uid,
        "organisationname": "Grasmere Club Limited",
        "normalisedname": "GRASMERE CLUB LIMITED",
        "source": source,
        "source_register": source_register,
        "id_in_source": id_in_source,
        "removeddate": "",
    }))


def test_fca_deregistration_is_authoritative_for_a_society():
    # live society-number Companies House mirror, Co-operatives UK and housing
    # records do not keep an FCA-deregistered society open
    parent = _society_parent("19/08/2024")
    parent.matched_orgs = [
        (_live_link("GB-COH-IP17815R", "CH", "Companies House", "IP17815R"), "ftc"),
        (_live_link("GB-COOP-R010095", "CoOps", "Co-operatives", "R010095"),
         "companyid - coop mutual"),
        (_live_link("GB-SHPE-L0001", "socialhousingengland", "Social Housing England",
                    "L0001"), "name - housing"),
    ]

    parent.sort_extras()

    assert parent.removeddate == "19/08/2024"


@pytest.mark.parametrize("number", ["RS007840", "SP2696RS", "NP000256", "NO000004"])
def test_every_society_number_prefix_is_a_mirror(number):
    parent = _society_parent("05/09/2022")
    parent.matched_orgs = [
        (_live_link("GB-COH-" + number, "CH", "Companies House", number), "ftc"),
    ]

    parent.sort_extras()

    assert parent.removeddate == "05/09/2022"


def test_society_converted_to_a_live_company_stays_open():
    parent = _society_parent("19/08/2024")
    parent.matched_orgs = [
        (_live_link("GB-COH-05123456", "CH", "Companies House", "05123456"), "ftc"),
    ]

    parent.sort_extras()

    assert parent.removeddate == ""
    assert any(extra.removeddate == "19/08/2024" for extra in parent.extras)


def test_society_rule_does_not_touch_a_live_society_or_other_leads():
    live_society = _society_parent("")
    live_society.matched_orgs = [
        (_live_link("GB-COH-IP17815R", "CH", "Companies House", "IP17815R"), "ftc"),
    ]
    live_society.sort_extras()
    assert live_society.removeddate == ""

    # a removed charity lead is still held open by a live society-number record:
    # the exception belongs to FCA-led organisations only
    charity = CoreOrganisation(**sub_spine_entry_creator({
        "uid": "GB-CHC-1001",
        "organisationname": "Removed Charity",
        "normalisedname": "REMOVED CHARITY",
        "source": "ccew",
        "source_register": "Charity Commission for England and Wales",
        "id_in_source": "1001-0",
        "removeddate": "07/03/2023",
    }))
    charity.matched_orgs = [
        (_live_link("GB-COH-IP17815R", "CH", "Companies House", "IP17815R"),
         "companyid - id_in_source"),
    ]
    charity.sort_extras()
    assert charity.removeddate == ""


def test_absorbed_uid_is_not_rematerialised_by_another_association():
    def core(uid):
        return CoreOrganisation(**sub_spine_entry_creator({
            "uid": uid,
            "organisationname": uid,
            "normalisedname": uid,
            "source": "ccew",
            "source_register": "Charity Commission for England and Wales",
            "id_in_source": uid.removeprefix("GB-CHC-") + "-0",
        }))

    child_row = sub_spine_entry_creator({
        "uid": "GB-CHC-3",
        "organisationname": "Child",
        "normalisedname": "CHILD",
        "source": "ccew",
        "source_register": "Charity Commission for England and Wales",
        "id_in_source": "3-0",
    })
    child = SubSpineOrg(**child_row)
    association_parent = core("GB-CHC-1")
    absorbing_parent = core("GB-CHC-2")
    association_parent.matched_orgs = [
        (child, "companyid - companyid")
    ]
    absorbing_parent.matched_orgs = [(child, "ftc")]
    organisations = MainOrgList()
    organisations.add_to_stores(association_parent)
    organisations.add_to_stores(absorbing_parent)

    organisations.sort_matches()

    assert "GB-CHC-3" not in organisations._store


def test_same_source_status_conflict_stops_the_build(monkeypatch):
    removed_row = sub_spine_entry_creator({
        "uid": "GB-CHC-1",
        "organisationname": "Earlier Removed Charity",
        "normalisedname": "EARLIER REMOVED CHARITY",
        "source": "ccew",
        "source_register": "Charity Commission for England and Wales",
        "id_in_source": "1-0",
        "removeddate": "01/01/2020",
    })
    active_row = sub_spine_entry_creator({
        "uid": "GB-CHC-2",
        "organisationname": "Current Active Charity",
        "normalisedname": "CURRENT ACTIVE CHARITY",
        "source": "ccew",
        "source_register": "Charity Commission for England and Wales",
        "id_in_source": "2-0",
        "removeddate": "",
    })
    removed = CoreOrganisation(**removed_row)
    incoming = SubSpineOrg(**active_row)
    organisations = MainOrgList()
    organisations.add_to_stores(removed)

    monkeypatch.setattr(
        SubSpineOrg,
        "matches",
        lambda self, *_args, **_kwargs: [(removed, "ftc")],
    )

    with pytest.raises(RuntimeError, match="has no removal date"):
        organisations.merge([incoming])


def test_missing_linkage_files():
    # a missing external linkage file must be a hard error naming the file, unless the
    # caller explicitly opts out with allow_missing_linkage=True (empty linkage tables)
    row = sub_spine_entry_creator({
        "uid" : "GB-CHC-900",
        "organisationname" : "org",
        "normalisedname" : "ORG",
        "source" : "ccew",
        "id_in_source" : "900",})
    base_file = write_input_data_to_tmp_file([row],[],SUB_SPINE_CSV_FIELDS)

    with pytest.raises(RuntimeError, match='no_such_sameas_fixture.csv'):
        process_csvs_to_build_spine([base_file],
                                    sameas_file='no_such_sameas_fixture.csv',
                                    oscr_links_file='no_such_oscr_linkage_fixture.csv')

    main_orgs = process_csvs_to_build_spine([base_file],
                                            allow_missing_linkage=True,
                                            sameas_file='no_such_sameas_fixture.csv',
                                            oscr_links_file='no_such_oscr_linkage_fixture.csv')
    assert list(main_orgs._store.keys()) == ['GB-CHC-900']

    from spine import build_public_spine as bps
    assert bps.ftc_dict == {}
    assert bps.oscr_linkage_lookup == {}


def test_name_rule_matches_only_qualifying_candidates():
    # regression test for the over-merge fix: three same-name organisations are in the spine
    # (oscr + ccew + Companies House), then a careinspectoratescot record of the same name
    # arrives. The 'name - care' rule qualifies only the OSCR organisation, so the record must
    # merge into it alone - not into every organisation sharing the name.
    base_rows = [
        sub_spine_entry_creator({
            "uid" : "GB-SC-301",
            "organisationname" : "Shared Name",
            "normalisedname" : "SHARED NAME",
            "source" : "oscr",
            "id_in_source" : "301",}),
        sub_spine_entry_creator({
            "uid" : "GB-CHC-302",
            "organisationname" : "Shared Name",
            "normalisedname" : "SHARED NAME",
            "source" : "ccew",
            "id_in_source" : "302",}),
        sub_spine_entry_creator({
            "uid" : "GB-COH-303",
            "organisationname" : "Shared Name",
            "normalisedname" : "SHARED NAME",
            "source" : "CH",
            "id_in_source" : "303",}),
    ]
    cis_row = sub_spine_entry_creator({
        "uid" : "GB-CIS-304",
        "organisationname" : "Shared Name",
        "normalisedname" : "SHARED NAME",
        "source" : "careinspectoratescot",
        "id_in_source" : "304",})

    base_file = write_input_data_to_tmp_file(base_rows,[],SUB_SPINE_CSV_FIELDS)
    cis_file = write_input_data_to_tmp_file([cis_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([base_file,cis_file])

    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-CIS-304' for m,mt in org.matched_orgs)]
    assert len(absorbed_into) == 1
    assert absorbed_into[0].uid == 'GB-SC-301'
    # the same-name ccew and Companies House organisations are untouched
    assert main_orgs._store['GB-CHC-302'].matched_orgs == []
    assert main_orgs._store['GB-COH-303'].matched_orgs == []
    # the record was merged, not added as its own spine organisation
    assert 'GB-CIS-304' not in main_orgs._store


def test_same_name_record_merged_into_one_org_only():
    # regression test for the multi-merge fix (reviewer's scenario): two CCEW charities and a
    # Companies House company all named "COMMUNITY ASSOCIATION" are in the spine; a
    # socialhousingengland record of the same name arrives. It must be merged into at most one
    # CCEW organisation (the best match), never into the Companies House record, and the other
    # CCEW organisation keeps an association-only match row (blank uid, not absorbed).
    ccew_rows = [
        sub_spine_entry_creator({
            "uid" : "GB-CHC-2001",
            "organisationname" : "Community Association",
            "normalisedname" : "COMMUNITY ASSOCIATION",
            "source" : "ccew",
            "id_in_source" : "2001",}),
        sub_spine_entry_creator({
            "uid" : "GB-CHC-2002",
            "organisationname" : "Community Association",
            "normalisedname" : "COMMUNITY ASSOCIATION",
            "source" : "ccew",
            "id_in_source" : "2002",}),
    ]
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-2003",
        "organisationname" : "Community Association",
        "normalisedname" : "COMMUNITY ASSOCIATION",
        "source" : "CH",
        "id_in_source" : "2003",})
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-2004",
        "organisationname" : "Community Association",
        "normalisedname" : "COMMUNITY ASSOCIATION",
        "source" : "socialhousingengland",
        "id_in_source" : "2004",})

    ccew_file = write_input_data_to_tmp_file(ccew_rows,[],SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS)
    she_file = write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccew_file,ch_file,she_file])

    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-SHPE-2004' for m,mt in org.matched_orgs)]
    # merged into exactly one organisation, and it is a CCEW charity
    assert len(absorbed_into) == 1
    assert absorbed_into[0].uid == 'GB-CHC-2001'
    # never merged into the Companies House record
    assert not any(m.uid == 'GB-SHPE-2004' for m,mt in main_orgs._store['GB-COH-2003'].matched_orgs)
    # the record does not become its own spine organisation
    assert 'GB-SHPE-2004' not in main_orgs._store
    # the other CCEW organisation keeps an association-only match row (blank uid)
    other_ccew = [org for org in main_orgs._store.values()
                  if org.source.lower() == 'ccew' and org.uid != absorbed_into[0].uid]
    assert len(other_ccew) == 1
    assert any(r.orgB_uid == 'GB-SHPE-2004' and r.uid == '' and r.match_type == 'name - housing'
               for r in other_ccew[0].sorted_matches)


def test_ftc_equal_rule_tie_uses_uid_not_set_order(tmp_path):
    base_rows = [
        sub_spine_entry_creator({
            "uid": "GB-CHC-100",
            "organisationname": "Candidate 100",
            "normalisedname": "CANDIDATE 100",
            "source": "ccew",
            "id_in_source": "100",
        }),
        sub_spine_entry_creator({
            "uid": "GB-CHC-200",
            "organisationname": "Candidate 200",
            "normalisedname": "CANDIDATE 200",
            "source": "ccew",
            "id_in_source": "200",
        }),
    ]
    incoming = sub_spine_entry_creator({
        "uid": "GB-COH-900",
        "organisationname": "Incoming Company",
        "normalisedname": "INCOMING COMPANY",
        "source": "CH",
        "id_in_source": "900",
    })
    base_file = write_input_data_to_tmp_file(
        base_rows, [], SUB_SPINE_CSV_FIELDS
    )
    incoming_file = write_input_data_to_tmp_file(
        [incoming], [], SUB_SPINE_CSV_FIELDS
    )
    oscr_links = write_csv(
        str(tmp_path / "oscr-links.csv"),
        [],
        ["org_id_a", "org_id_b", "source"],
    )

    edges = [
        {
            "org_id_a": "GB-COH-900",
            "org_id_b": "GB-CHC-200",
            "source": "manual",
        },
        {
            "org_id_a": "GB-COH-900",
            "org_id_b": "GB-CHC-100",
            "source": "manual",
        },
    ]

    winners = []
    for index, edge_order in enumerate((edges, list(reversed(edges)))):
        sameas = write_csv(
            str(tmp_path / f"sameas-{index}.csv"),
            edge_order,
            ["org_id_a", "org_id_b", "source"],
        )
        main_orgs = process_csvs_to_build_spine(
            [base_file, incoming_file],
            sameas_file=sameas,
            oscr_links_file=oscr_links,
        )
        absorbed_into = [
            org.uid for org in main_orgs._store.values()
            if any(m.uid == "GB-COH-900" for m, _ in org.matched_orgs)
        ]
        assert absorbed_into == ["GB-CHC-100"]
        winners.append(absorbed_into[0])

    assert winners == ["GB-CHC-100", "GB-CHC-100"]


# ---------------------------------------------------------------------------
# CQC identifier-based matching (CQC API data carries Companies House and
# charity numbers - see acquire/cqc_api.py and handler/careQC.py)
# ---------------------------------------------------------------------------

def make_cqc_row(**overrides):
    row = sub_spine_entry_creator({
        "uid" : "GB-CQC-1-101601999",
        "organisationname" : "Sunrise Care Provider",
        "normalisedname" : "SUNRISE CARE PROVIDER",
        "source" : "carequalitycommission",
        "id_in_source" : "1-101601999",})
    row['charitynumber'] = ''
    row.update(**overrides)
    return row


def write_spine_and_read(main_orgs):
    with tempfile.TemporaryDirectory() as temp_dir:
        main_orgs.write_out(f"{temp_dir}/main.csv", f"{temp_dir}/extra.csv", f"{temp_dir}/match.csv")
        with open(f"{temp_dir}/main.csv") as f: main_csv = f.read()
        with open(f"{temp_dir}/match.csv") as f: match_csv = f.read()
    return main_csv, match_csv


def test_cqc_companyid_match():
    # a CQC provider carrying a Companies House number links to the Companies House
    # organisation via the 'companyid - cqc' rule, even though the names differ
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-04378206",
        "organisationname" : "Sunrise Care Ltd",
        "normalisedname" : "SUNRISE CARE LTD",
        "source" : "CH",
        "id_in_source" : "04378206",})
    cqc_row = make_cqc_row(companyid='04378206')

    ch_file = write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS)
    cqc_file = write_input_data_to_tmp_file([cqc_row],[],SUB_SPINE_CSV_FIELDS+['charitynumber'])

    main_orgs = build_spine_for_test([ch_file,cqc_file])

    ch_org = main_orgs._store['GB-COH-04378206']
    assert [(m.uid,mt) for m,mt in ch_org.matched_orgs] == [('GB-CQC-1-101601999','companyid - cqc')]
    # the CQC record was merged, not added as its own organisation
    assert 'GB-CQC-1-101601999' not in main_orgs._store

    main_csv, match_csv = write_spine_and_read(main_orgs)
    assert 'GB-CQC' not in main_csv          # CQC records are match-only, never spine rows
    match_rows = [r for r in csv.DictReader(match_csv.splitlines())]
    assert any(r['match_type'] == 'companyid - cqc' and r['uid'] == 'GB-COH-04378206'
               and r['orgB_uid'] == 'GB-CQC-1-101601999' for r in match_rows)


def test_cqc_companyid_match_when_company_absorbed_into_charity():
    # the production build order ingests ccew before CH, so a company matching a charity
    # (via 'companyid - id_in_source') is absorbed into the charity and GB-COH-<number>
    # is no longer a spine entry of its own. A CQC provider carrying that company number
    # must still link - to the charity that absorbed the company.
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-5001",
        "organisationname" : "Helping Hands",
        "normalisedname" : "HELPING HANDS",
        "companyid" : "05001000",
        "source" : "ccew",
        "id_in_source" : "5001",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-05001000",
        "organisationname" : "Helping Hands Ltd",
        "normalisedname" : "HELPING HANDS LTD",
        "source" : "CH",
        "id_in_source" : "05001000",})
    cqc_row = make_cqc_row(companyid='05001000')

    ccew_file = write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS)
    cqc_file = write_input_data_to_tmp_file([cqc_row],[],SUB_SPINE_CSV_FIELDS+['charitynumber'])

    main_orgs = build_spine_for_test([ccew_file,ch_file,cqc_file])

    # the company was absorbed into the charity first
    assert 'GB-COH-05001000' not in main_orgs._store
    ccew_org = main_orgs._store['GB-CHC-5001']
    assert ('GB-COH-05001000','companyid - id_in_source') in [(m.uid,mt) for m,mt in ccew_org.matched_orgs]
    # and the CQC provider then linked to the charity through the company number
    assert ('GB-CQC-1-101601999','companyid - cqc') in [(m.uid,mt) for m,mt in ccew_org.matched_orgs]
    assert 'GB-CQC-1-101601999' not in main_orgs._store

    main_csv, match_csv = write_spine_and_read(main_orgs)
    assert 'GB-CQC' not in main_csv
    match_rows = [r for r in csv.DictReader(match_csv.splitlines())]
    assert any(r['match_type'] == 'companyid - cqc' and r['uid'] == 'GB-CHC-5001'
               and r['orgB_uid'] == 'GB-CQC-1-101601999' for r in match_rows)


def test_cqc_charityno_match():
    # a CQC provider carrying a charity number links to the CCEW charity via the
    # 'charityno - cqc' rule, even though the names differ
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-1103190",
        "organisationname" : "The Sunshine Charity",
        "normalisedname" : "THE SUNSHINE CHARITY",
        "source" : "ccew",
        "id_in_source" : "1103190",})
    cqc_row = make_cqc_row(charitynumber='1103190')

    ccew_file = write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS)
    cqc_file = write_input_data_to_tmp_file([cqc_row],[],SUB_SPINE_CSV_FIELDS+['charitynumber'])

    main_orgs = build_spine_for_test([ccew_file,cqc_file])

    ccew_org = main_orgs._store['GB-CHC-1103190']
    assert [(m.uid,mt) for m,mt in ccew_org.matched_orgs] == [('GB-CQC-1-101601999','charityno - cqc')]
    assert 'GB-CQC-1-101601999' not in main_orgs._store

    main_csv, match_csv = write_spine_and_read(main_orgs)
    assert 'GB-CQC' not in main_csv
    match_rows = [r for r in csv.DictReader(match_csv.splitlines())]
    assert any(r['match_type'] == 'charityno - cqc' and r['uid'] == 'GB-CHC-1103190'
               and r['orgB_uid'] == 'GB-CQC-1-101601999' for r in match_rows)


def test_cqc_name_only_still_uses_name_rule():
    # a CQC provider with neither number falls back to the name rules as before
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-3001",
        "organisationname" : "Rose Cottage Care",
        "normalisedname" : "ROSE COTTAGE CARE",
        "source" : "ccew",
        "id_in_source" : "3001",})
    ccew_row['cqc_reg'] = '1'
    cqc_row = make_cqc_row(
        organisationname="Rose Cottage Care",
        normalisedname="ROSE COTTAGE CARE")

    ccew_file = write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS+['cqc_reg'])
    cqc_file = write_input_data_to_tmp_file([cqc_row],[],SUB_SPINE_CSV_FIELDS+['charitynumber'])

    main_orgs = build_spine_for_test([ccew_file,cqc_file])

    ccew_org = main_orgs._store['GB-CHC-3001']
    matched = [(m.uid,mt) for m,mt in ccew_org.matched_orgs]
    assert ('GB-CQC-1-101601999','name - cqc') in matched
    assert 'GB-CQC-1-101601999' not in main_orgs._store


def test_cqc_same_name_best_candidate_and_never_a_spine_row():
    # a name-only CQC provider whose name is shared by TWO charities follows the standard
    # same-name behaviour: merged into exactly one (the best match), with the runner-up
    # keeping an association-only match row (blank uid). And no CQC record ever becomes a
    # public spine row - whether matched or wholly unmatched.
    ccew_rows = []
    for i in ('4001','4002'):
        r = sub_spine_entry_creator({
            "uid" : f"GB-CHC-{i}",
            "organisationname" : "United Charities",
            "normalisedname" : "UNITED CHARITIES",
            "source" : "ccew",
            "id_in_source" : i,})
        r['cqc_reg'] = '1'
        ccew_rows.append(r)
    cqc_same_name = make_cqc_row(
        organisationname="United Charities",
        normalisedname="UNITED CHARITIES")
    cqc_unmatched = make_cqc_row(
        uid="GB-CQC-1-999",
        id_in_source="1-999",
        organisationname="Wholly Unmatched Care",
        normalisedname="WHOLLY UNMATCHED CARE",
        companyid='09999999')  # a company number matching nothing in the spine

    ccew_file = write_input_data_to_tmp_file(ccew_rows,[],SUB_SPINE_CSV_FIELDS+['cqc_reg'])
    cqc_file = write_input_data_to_tmp_file([cqc_same_name,cqc_unmatched],[],SUB_SPINE_CSV_FIELDS+['charitynumber'])

    main_orgs = build_spine_for_test([ccew_file,cqc_file])

    # merged into exactly one organisation, and it is a CCEW charity
    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-CQC-1-101601999' for m,mt in org.matched_orgs)]
    assert len(absorbed_into) == 1
    assert absorbed_into[0].uid == 'GB-CHC-4001'
    # the CQC record does not become its own store entry via a name match
    assert 'GB-CQC-1-101601999' not in main_orgs._store
    # the runner-up charity keeps an association-only match row (blank uid)
    runner_up = [org for org in main_orgs._store.values()
                 if org.source.lower() == 'ccew' and org.uid != absorbed_into[0].uid]
    assert len(runner_up) == 1
    assert any(r.orgB_uid == 'GB-CQC-1-101601999' and r.uid == '' and r.match_type == 'name - cqc'
               for r in runner_up[0].sorted_matches)

    main_csv, match_csv = write_spine_and_read(main_orgs)
    # the match-only invariant: no CQC record in the public spine, ever - the matched
    # provider was absorbed, and the wholly unmatched provider is excluded at write-out
    assert 'GB-CQC' not in main_csv
    assert 'carequalitycommission' not in main_csv.lower()
    # the name link is recorded in the matches file
    assert 'name - cqc' in match_csv


# ---------------------------------------------------------------------------
# Association-only (companyid - companyid) handling: regression tests for the
# RNIB/UCLH wrong cross-border match
# (docs/spine-docs/rnib-wrong-match-investigation-2026-07-19.md).
# ---------------------------------------------------------------------------

def ccew_assoc_entry(uid, name, companyid):
    return sub_spine_entry_creator({
        "uid": uid,
        "organisationname": name,
        "normalisedname": name,
        "source": "ccew",
        "source_register": "Charity Commission for England and Wales",
        "id_in_source": uid.removeprefix("GB-CHC-") + "-0",
        "companyid": companyid,
    })


def test_association_only_endpoint_stays_matchable_by_name():
    # Miniature RNIB/UCLH scenario. Two unrelated CCEW charities share a
    # company number, which creates an association-only link. The second
    # charity must remain a matchable organisation in its own right, so that
    # a later cross-border OSCR record with its exact name absorbs into it
    # and not into the association partner.
    ccew_file = write_input_data_to_tmp_file(
        [ccew_assoc_entry("GB-CHC-1", "UCLH CHARITY", "55555555"),
         ccew_assoc_entry("GB-CHC-2", "RNIB CHARITY", "55555555")],
        [], SUB_SPINE_CSV_FIELDS)
    oscr_row = sub_spine_entry_creator({
        "uid": "GB-SC-SC1",
        "organisationname": "RNIB Charity",
        "normalisedname": "RNIB CHARITY",
        "source": "oscr",
        "source_register": "Scottish Charity Register",
        "id_in_source": "SC1",
    })
    oscr_row["crossborder"] = "1"
    oscr_file = write_input_data_to_tmp_file(
        [oscr_row], [], SUB_SPINE_CSV_FIELDS + ["crossborder"])

    m = build_spine_for_test([ccew_file, oscr_file])

    # the association endpoint is a standalone organisation during the build
    assert "GB-CHC-2" in m._store
    twin = m._store["GB-CHC-2"]
    assert any(x.uid == "GB-SC-SC1" and mt == "name - crossborder"
               for x, mt in twin.matched_orgs)
    stranger = m._store["GB-CHC-1"]
    assert not any(x.uid == "GB-SC-SC1" for x, _ in stranger.matched_orgs)

    # write-out must keep the twin's absorption: the association partner's
    # re-materialisation pass must not clobber the standalone store entry
    m.sort_matches()
    assert "GB-SC-SC1" not in m._store
    assert any(x.uid == "GB-SC-SC1"
               for x, _ in m._store["GB-CHC-2"].matched_orgs)


def test_parent_not_indexed_under_association_partner_keys():
    # An organisation must not be findable under the names/ids of its
    # association-only partners; it must remain findable under the keys of
    # records it genuinely absorbed (mergers depend on that).
    parent = CoreOrganisation(**ccew_assoc_entry("GB-CHC-1", "PARENT", "11110001"))
    assoc = SubSpineOrg(**ccew_assoc_entry("GB-CHC-2", "ASSOC PARTNER", "22220002"))
    absorbed = SubSpineOrg(**ccew_assoc_entry("GB-CHC-3", "ABSORBED TWIN", "33330003"))
    parent.matched_orgs = [(assoc, "companyid - companyid"), (absorbed, "ftc")]
    m = MainOrgList()

    m.add_to_stores(parent)

    assert "ASSOC PARTNER" not in m.byname
    assert "22220002" not in m.bycompanyid
    assert "2-0" not in m.bysourceid
    assert [o.uid for o in m.byname["ABSORBED TWIN"]] == ["GB-CHC-1"]
    assert [o.uid for o in m.bycompanyid["33330003"]] == ["GB-CHC-1"]


def test_placeholder_companyid_shared_by_four_is_suppressed():
    # A company number held by four or more distinct organisations of the
    # same source is register junk (e.g. CCEW's literal 12345678) and must
    # not produce companyid - companyid links at all.
    rows = [ccew_assoc_entry(f"GB-CHC-{i}", f"CHARITY NUMBER {i}", "12345678")
            for i in range(1, 5)]
    f = write_input_data_to_tmp_file(rows, [], SUB_SPINE_CSV_FIELDS)

    m = build_spine_for_test([f])

    assert len(m._store) == 4
    for org in m._store.values():
        assert org.matched_orgs == []


def test_small_companyid_clusters_still_link():
    # Two- and three-charity clusters are plausibly genuine re-registrations
    # of the same corporate body and must keep their association links.
    pair = [ccew_assoc_entry("GB-CHC-1", "OLD REGISTRATION", "07770001"),
            ccew_assoc_entry("GB-CHC-2", "NEW REGISTRATION", "07770001")]
    f = write_input_data_to_tmp_file(pair, [], SUB_SPINE_CSV_FIELDS)
    m = build_spine_for_test([f])
    assert any(x.uid == "GB-CHC-2" and mt == "companyid - companyid"
               for x, mt in m._store["GB-CHC-1"].matched_orgs)

    trio = [ccew_assoc_entry(f"GB-CHC-{i}", f"REREG {i}", "07770002")
            for i in (1, 2, 3)]
    f = write_input_data_to_tmp_file(trio, [], SUB_SPINE_CSV_FIELDS)
    m = build_spine_for_test([f])
    assert any(mt == "companyid - companyid"
               for _, mt in m._store["GB-CHC-1"].matched_orgs)


def test_socialhousingengland_matches_mutual_by_name():
    # Registered-society housing providers (e.g. co-operatives) appear on the FCA Mutuals
    # Public Register, not the charity register, and the RSH register carries no company
    # number to join on. The 'name - housing' rule must therefore treat a same-name mutual
    # as an eligible counterpart. Real-world case: "Stirchley Co-operative Development
    # Limited" is both GB-MPR-4496 (mutuals) and GB-SHPE-5234 (socialhousingengland).
    # mutuals is loaded before the housing registers in the real build, so order the files
    # the same way here.
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-4496",
        "organisationname" : "Stirchley Co-operative Development Limited",
        "normalisedname" : "STIRCHLEY CO OPERATIVE DEVELOPMENT LIMITED",
        "source" : "mutuals",
        "id_in_source" : "4496",})
    # an unrelated mutual with a different name must NOT be pulled in
    other_mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-9999",
        "organisationname" : "Somewhere Else Society Limited",
        "normalisedname" : "SOMEWHERE ELSE SOCIETY LIMITED",
        "source" : "mutuals",
        "id_in_source" : "9999",})
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-5234",
        "organisationname" : "Stirchley Co-operative Development Limited",
        "normalisedname" : "STIRCHLEY CO OPERATIVE DEVELOPMENT LIMITED",
        "source" : "socialhousingengland",
        "id_in_source" : "5234",})

    mutuals_file = write_input_data_to_tmp_file([mutual_row, other_mutual_row], [], SUB_SPINE_CSV_FIELDS)
    she_file = write_input_data_to_tmp_file([she_row], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([mutuals_file, she_file])

    # the housing record is absorbed into exactly one organisation: the same-name mutual,
    # via the 'name - housing' rule
    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-SHPE-5234' for m, mt in org.matched_orgs)]
    assert len(absorbed_into) == 1
    assert absorbed_into[0].uid == 'GB-MPR-4496'
    assert any(m.uid == 'GB-SHPE-5234' and mt == 'name - housing'
               for m, mt in absorbed_into[0].matched_orgs)
    # it did not become its own standalone spine organisation
    assert 'GB-SHPE-5234' not in main_orgs._store
    # the unrelated mutual is untouched
    assert main_orgs._store['GB-MPR-9999'].matched_orgs == []


def test_scottishhousingregulator_matches_mutual_by_name():
    # Same rule, Scottish side: a Scottish Housing Regulator provider that is a registered
    # society must match its same-name Mutuals Public Register record via 'name - housing'.
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-2302RS",
        "organisationname" : "Yorkhill Housing Association Ltd",
        "normalisedname" : "YORKHILL HOUSING ASSOCIATION LTD",
        "source" : "mutuals",
        "id_in_source" : "2302RS",})
    shr_row = sub_spine_entry_creator({
        "uid" : "GB-SHR-209",
        "organisationname" : "Yorkhill Housing Association Ltd",
        "normalisedname" : "YORKHILL HOUSING ASSOCIATION LTD",
        "source" : "scottishhousingregulator",
        "id_in_source" : "209",})

    mutuals_file = write_input_data_to_tmp_file([mutual_row], [], SUB_SPINE_CSV_FIELDS)
    shr_file = write_input_data_to_tmp_file([shr_row], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([mutuals_file, shr_file])

    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-SHR-209' for m, mt in org.matched_orgs)]
    assert len(absorbed_into) == 1
    assert absorbed_into[0].uid == 'GB-MPR-2302RS'
    assert any(m.uid == 'GB-SHR-209' and mt == 'name - housing'
               for m, mt in absorbed_into[0].matched_orgs)
    assert 'GB-SHR-209' not in main_orgs._store


    
	
	
	
	
	
	



# ---------------------------------------------------------------------------
# 'name - ni charity': a Northern Irish company and its CCNI charity registration
# ---------------------------------------------------------------------------

def _ccni_charity(uid, name, normalised, **overrides):
    row = {
        "uid" : uid,
        "organisationname" : name,
        "normalisedname" : normalised,
        "source" : "ccni",
        "source_register" : "Charity Commission for Northern Ireland",
        "id_in_source" : uid.rsplit('-', 1)[-1],}
    row.update(overrides)
    return sub_spine_entry_creator(row)


def _ni_company(uid, name, normalised, **overrides):
    row = {
        "uid" : uid,
        "organisationname" : name,
        "normalisedname" : normalised,
        "source" : "ch",
        "source_register" : "Companies House",
        "id_in_source" : uid.removeprefix('GB-COH-'),}
    row.update(overrides)
    return sub_spine_entry_creator(row)


def test_ni_company_matches_ccni_charity_by_name():
    # CCNI publishes a company number for only part of its register, so for most
    # Northern Irish charitable companies a shared normalised name is the only
    # evidence available. Real-world case: GB-COH-NI652013 / GB-NIC-107323.
    # CCNI is loaded before Companies House in the real build; order the files the
    # same way here.
    charity = _ccni_charity('GB-NIC-107323', 'Oak Counselling Services Ltd',
                            'OAK COUNSELLING SERVICES LTD',
                            registerdate='10/02/2020', removeddate='29/01/2024')
    company = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD',
                          registerdate='10/02/2020')
    other_charity = _ccni_charity('GB-NIC-100001', 'Somewhere Else Trust',
                                  'SOMEWHERE ELSE TRUST')

    ccni_file = write_input_data_to_tmp_file([charity, other_charity], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccni_file, ch_file])

    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-COH-NI652013' for m, mt in org.matched_orgs)]
    assert len(absorbed_into) == 1
    # the charity survives as the spine organisation, the company is the matched record
    assert absorbed_into[0].uid == 'GB-NIC-107323'
    assert any(m.uid == 'GB-COH-NI652013' and mt == 'name - ni charity'
               for m, mt in absorbed_into[0].matched_orgs)
    assert 'GB-COH-NI652013' not in main_orgs._store
    assert main_orgs._store['GB-NIC-100001'].matched_orgs == []

    # the match row records the charity as orgA and the company as orgB
    main_orgs.sort_matches()
    match_rows = main_orgs._store['GB-NIC-107323'].to_match_csv()
    ni_rows = [r for r in match_rows if r['match_type'] == 'name - ni charity']
    assert len(ni_rows) == 1
    assert ni_rows[0]['uid'] == 'GB-NIC-107323'
    assert ni_rows[0]['orgA_uid'] == 'GB-NIC-107323'
    assert ni_rows[0]['orgB_uid'] == 'GB-COH-NI652013'


def test_ni_rule_leaves_a_removed_charity_active_when_its_company_is_live():
    # A charity removed from the CCNI register whose company is still on the
    # Companies House register is an active organisation: consolidation moves the
    # charity removal date into supplementary history and blanks it on the spine
    # row. This is what keeps the population source-alignment gate satisfied when an
    # active Companies House record is absorbed into a removed charity.
    charity = _ccni_charity('GB-NIC-107323', 'Oak Counselling Services Ltd',
                            'OAK COUNSELLING SERVICES LTD',
                            registerdate='10/02/2020', removeddate='29/01/2024')
    company = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD',
                          registerdate='10/02/2020')

    ccni_file = write_input_data_to_tmp_file([charity], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccni_file, ch_file])
    main_orgs.sort_extras()

    parent = main_orgs._store['GB-NIC-107323']
    assert parent.removeddate == ''
    assert any(x.removeddate == '29/01/2024' for x in parent.extras)


def test_non_ni_company_does_not_match_ccni_charity_by_name():
    charity = _ccni_charity('GB-NIC-107323', 'Oak Counselling Services Ltd',
                            'OAK COUNSELLING SERVICES LTD')
    company = _ni_company('GB-COH-07654321', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD')

    ccni_file = write_input_data_to_tmp_file([charity], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccni_file, ch_file])

    assert main_orgs._store['GB-NIC-107323'].matched_orgs == []
    assert 'GB-COH-07654321' in main_orgs._store


def test_two_ccni_charities_with_the_same_name_block_the_ni_rule():
    # The name no longer identifies one charity, so there is no safe counterpart.
    charity_a = _ccni_charity('GB-NIC-107323', 'Oak Counselling Services Ltd',
                              'OAK COUNSELLING SERVICES LTD')
    charity_b = _ccni_charity('GB-NIC-107324', 'Oak Counselling Services Ltd',
                              'OAK COUNSELLING SERVICES LTD')
    company = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD')

    ccni_file = write_input_data_to_tmp_file([charity_a, charity_b], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccni_file, ch_file])

    assert main_orgs._store['GB-NIC-107323'].matched_orgs == []
    assert main_orgs._store['GB-NIC-107324'].matched_orgs == []
    assert 'GB-COH-NI652013' in main_orgs._store


def test_two_ni_companies_with_the_same_name_block_the_ni_rule():
    # Incomer-side half of the one-to-one guard: two NI companies share the name,
    # so neither can be assigned to the single charity that holds it.
    charity = _ccni_charity('GB-NIC-107323', 'Oak Counselling Services Ltd',
                            'OAK COUNSELLING SERVICES LTD')
    company_a = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                            'OAK COUNSELLING SERVICES LTD')
    company_b = _ni_company('GB-COH-NI652014', 'Oak Counselling Services Ltd',
                            'OAK COUNSELLING SERVICES LTD')

    ccni_file = write_input_data_to_tmp_file([charity], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company_a, company_b], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccni_file, ch_file])

    assert main_orgs._store['GB-NIC-107323'].matched_orgs == []
    assert 'GB-COH-NI652013' in main_orgs._store
    assert 'GB-COH-NI652014' in main_orgs._store


def test_ccew_charity_is_not_matched_by_the_ni_rule():
    # Only CCNI charities are eligible counterparts, whatever the name says.
    charity = sub_spine_entry_creator({
        "uid" : "GB-CHC-1234567",
        "organisationname" : "Oak Counselling Services Ltd",
        "normalisedname" : "OAK COUNSELLING SERVICES LTD",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "1234567",})
    company = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD')

    ccew_file = write_input_data_to_tmp_file([charity], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccew_file, ch_file])

    assert main_orgs._store['GB-CHC-1234567'].matched_orgs == []
    assert 'GB-COH-NI652013' in main_orgs._store


def test_companyid_rule_outranks_the_ni_name_rule():
    # When CCNI does publish the company number both rules point at the same charity.
    # MATCHTYPE_ORDER must make the identifier rule the absorbing one, and the record
    # must be absorbed exactly once.
    assert (MATCHTYPE_RANK['companyid - id_in_source']
            < MATCHTYPE_RANK['name - ni charity'])

    charity = _ccni_charity('GB-NIC-107323', 'Oak Counselling Services Ltd',
                            'OAK COUNSELLING SERVICES LTD',
                            companyid='NI652013')
    company = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD')

    ccni_file = write_input_data_to_tmp_file([charity], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccni_file, ch_file])

    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-COH-NI652013' for m, mt in org.matched_orgs)]
    assert len(absorbed_into) == 1
    assert absorbed_into[0].uid == 'GB-NIC-107323'
    assert 'GB-COH-NI652013' not in main_orgs._store

    main_orgs.sort_matches()
    rows = [r for r in main_orgs._store['GB-NIC-107323'].to_match_csv()
            if r['orgB_uid'] == 'GB-COH-NI652013']
    # The pair keeps one row per rule that found it - the established behaviour for
    # any pair two rules agree on - and the stronger identifier rule sorts first.
    # What matters is that there is a single absorption: every row names the same
    # parent and none is an association-only (blank uid) row.
    assert rows[0]['match_type'] == 'companyid - id_in_source'
    assert {r['match_type'] for r in rows} == {'companyid - id_in_source',
                                               'name - ni charity'}
    assert all(r['uid'] == 'GB-NIC-107323' for r in rows)



def test_ni_rule_counts_a_ccni_charity_already_absorbed_by_another_register(tmp_path):
    # A CCNI charity linked by the Find That Charity table to a CCEW charity is
    # absorbed into that CCEW parent, and the parent is then indexed under the
    # charity's name while keeping source 'ccew'. Counting only x.source would see
    # one visible CCNI holder of the name and fire the rule; the name in fact
    # belongs to two Northern Irish charities, so it must not fire.
    ccew_parent = sub_spine_entry_creator({
        "uid" : "GB-CHC-500",
        "organisationname" : "Different Ccew Name",
        "normalisedname" : "DIFFERENT CCEW NAME",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "500",})
    charity_a = _ccni_charity('GB-NIC-107323', 'Oak Counselling Services Ltd',
                              'OAK COUNSELLING SERVICES LTD')
    charity_b = _ccni_charity('GB-NIC-107324', 'Oak Counselling Services Ltd',
                              'OAK COUNSELLING SERVICES LTD')
    company = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD')

    ccew_file = write_input_data_to_tmp_file([ccew_parent], [], SUB_SPINE_CSV_FIELDS)
    ccni_file = write_input_data_to_tmp_file([charity_a, charity_b], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    sameas = write_csv(
        str(tmp_path / "sameas.csv"),
        [{"org_id_a": "GB-NIC-107324", "org_id_b": "GB-CHC-500", "source": "manual"}],
        ["org_id_a", "org_id_b", "source"],
    )
    oscr_links = write_csv(
        str(tmp_path / "oscr-links.csv"), [], ["org_id_a", "org_id_b", "source"],
    )

    main_orgs = process_csvs_to_build_spine(
        [ccew_file, ccni_file, ch_file],
        sameas_file=sameas,
        oscr_links_file=oscr_links,
    )

    # the fixture works: charity B really was absorbed into the CCEW parent
    assert 'GB-NIC-107324' not in main_orgs._store
    assert any(m.uid == 'GB-NIC-107324' and mt == 'ftc'
               for m, mt in main_orgs._store['GB-CHC-500'].matched_orgs)
    # and the NI company is left standalone: two charities hold the name
    assert 'GB-COH-NI652013' in main_orgs._store
    assert main_orgs._store['GB-NIC-107323'].matched_orgs == []
    assert not any(mt == 'name - ni charity'
                   for m, mt in main_orgs._store['GB-CHC-500'].matched_orgs)


def test_ni_rules_pointing_at_different_charities_absorb_only_once():
    # Charity A publishes the company number; charity B happens to share the
    # company's name. The identifier rule wins the absorption, and the name rule
    # leaves B an association-only row rather than a second absorption.
    charity_a = _ccni_charity('GB-NIC-107323', 'Alpha Charity',
                              'ALPHA CHARITY', companyid='NI652013')
    charity_b = _ccni_charity('GB-NIC-107324', 'Oak Counselling Services Ltd',
                              'OAK COUNSELLING SERVICES LTD')
    company = _ni_company('GB-COH-NI652013', 'Oak Counselling Services Ltd',
                          'OAK COUNSELLING SERVICES LTD')

    ccni_file = write_input_data_to_tmp_file([charity_a, charity_b], [], SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccni_file, ch_file])

    absorbed_into = [org for org in main_orgs._store.values()
                     if any(m.uid == 'GB-COH-NI652013' for m, mt in org.matched_orgs)]
    assert len(absorbed_into) == 1
    assert absorbed_into[0].uid == 'GB-NIC-107323'
    assert 'GB-COH-NI652013' not in main_orgs._store
    # B is untouched as an organisation and keeps its own spine row
    assert main_orgs._store['GB-NIC-107324'].matched_orgs == []

    main_orgs.sort_matches()
    a_rows = [r for r in main_orgs._store['GB-NIC-107323'].to_match_csv()
              if r['orgB_uid'] == 'GB-COH-NI652013']
    assert len(a_rows) == 1
    assert a_rows[0]['uid'] == 'GB-NIC-107323'
    assert a_rows[0]['match_type'] == 'companyid - id_in_source'

    b_rows = list(main_orgs._store['GB-NIC-107324'].to_match_csv())
    assert len(b_rows) == 1
    assert b_rows[0]['uid'] == ''
    assert b_rows[0]['orgA_uid'] == 'GB-NIC-107324'
    assert b_rows[0]['orgB_uid'] == 'GB-COH-NI652013'
    assert b_rows[0]['match_type'] == 'name - ni charity'
# ---------------------------------------------------------------------------
# "Bridge merge": an incoming record that matches TWO spine organisations from
# different registers is treated as proof that those two are the same body, and
# they are folded into one (instead of one absorbing the record while the other
# keeps a blank-uid association row). Real case: Clyde Valley Housing
# Association is both OSCR GB-SC-SC037244 and Mutuals GB-MPR-2489RS, bridged by
# Scottish Housing Regulator record GB-SHR-291 via 'name - housing'.
# The rule is deliberately narrow: three-way fan-outs and same-register
# fan-outs (one Social Housing England "United Charities" record would otherwise
# fuse 53 distinct CCEW charities) must NOT merge.
# ---------------------------------------------------------------------------

def write_spine_and_read_all(main_orgs):
    with tempfile.TemporaryDirectory() as temp_dir:
        main_orgs.write_out(f"{temp_dir}/main.csv", f"{temp_dir}/extra.csv", f"{temp_dir}/match.csv")
        with open(f"{temp_dir}/main.csv") as f: main_csv = f.read()
        with open(f"{temp_dir}/extra.csv") as f: extra_csv = f.read()
        with open(f"{temp_dir}/match.csv") as f: match_csv = f.read()
    return main_csv, extra_csv, match_csv


def _rows(csv_text):
    return list(csv.DictReader(csv_text.splitlines()))


def test_bridge_merge_match_type_is_ranked_last():
    # 'merge via bridge' is not a candidate rule, so its rank must never compete with a
    # real rule: it sits last in MATCHTYPE_ORDER purely to keep match_info_sort_key total.
    assert MATCHTYPE_ORDER[-1] == BRIDGE_MERGE_MATCH_TYPE == 'merge via bridge'
    assert MATCHTYPE_RANK['companyid - companyid'] < MATCHTYPE_RANK[BRIDGE_MERGE_MATCH_TYPE]


def test_bridge_merge_clyde_valley_shape():
    # OSCR charity + Mutuals society with the same name, bridged by a Scottish Housing
    # Regulator record matching both by 'name - housing': one spine organisation results.
    oscr_row = sub_spine_entry_creator({
        "uid" : "GB-SC-SC037244",
        "organisationname" : "Clyde Valley Housing Association Limited",
        "normalisedname" : "CLYDE VALLEY HOUSING ASSOCIATION LIMITED",
        "source" : "OSCR",
        "source_register" : "Scottish Charity Register",
        "id_in_source" : "SC037244",})
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-2489RS",
        "organisationname" : "Clyde Valley Housing Association Limited",
        "normalisedname" : "CLYDE VALLEY HOUSING ASSOCIATION LIMITED",
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : "2489RS",})
    shr_row = sub_spine_entry_creator({
        "uid" : "GB-SHR-291",
        "organisationname" : "Clyde Valley Housing Association Limited",
        "normalisedname" : "CLYDE VALLEY HOUSING ASSOCIATION LIMITED",
        "source" : "scottishhousingregulator",
        "source_register" : "Scottish Housing Regulator",
        "id_in_source" : "291",})

    oscr_file = write_input_data_to_tmp_file([oscr_row],[],SUB_SPINE_CSV_FIELDS)
    mutuals_file = write_input_data_to_tmp_file([mutual_row],[],SUB_SPINE_CSV_FIELDS)
    shr_file = write_input_data_to_tmp_file([shr_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([oscr_file, mutuals_file, shr_file])

    # OSCR is loaded before mutuals, so the OSCR organisation survives
    assert sorted(main_orgs._store) == ['GB-SC-SC037244']
    assert set(main_orgs.merged_uid_aliases) == {'GB-MPR-2489RS'}

    survivor = main_orgs._store['GB-SC-SC037244']
    assert sorted((m.uid, mt) for m, mt in survivor.matched_orgs) == [
        ('GB-MPR-2489RS', 'merge via bridge'),
        ('GB-SHR-291', 'name - housing'),
    ]

    main_csv, _, match_csv = write_spine_and_read_all(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-SC-SC037244']
    match_rows = _rows(match_csv)
    assert {(r['uid'], r['orgA_uid'], r['orgB_uid'], r['match_type']) for r in match_rows} == {
        ('GB-SC-SC037244', 'GB-SC-SC037244', 'GB-MPR-2489RS', 'merge via bridge'),
        ('GB-SC-SC037244', 'GB-SC-SC037244', 'GB-SHR-291', 'name - housing'),
    }
    # nothing was written as an association-only (blank uid) link
    assert not [r for r in match_rows if r['uid'] == '']


def test_bridge_merge_blocked_by_same_register_fan_out():
    # Two CCEW charities that happen to share a name plus one Social Housing England
    # record: the two charities are NOT the same body, so the existing behaviour must
    # stand - one absorption plus one blank-uid association row.
    ccew_a = sub_spine_entry_creator({
        "uid" : "GB-CHC-2001",
        "organisationname" : "United Charities",
        "normalisedname" : "UNITED CHARITIES",
        "source" : "ccew",
        "id_in_source" : "2001",})
    ccew_b = sub_spine_entry_creator({
        "uid" : "GB-CHC-2002",
        "organisationname" : "United Charities",
        "normalisedname" : "UNITED CHARITIES",
        "source" : "ccew",
        "id_in_source" : "2002",})
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-2003",
        "organisationname" : "United Charities",
        "normalisedname" : "UNITED CHARITIES",
        "source" : "socialhousingengland",
        "id_in_source" : "2003",})

    ccew_file = write_input_data_to_tmp_file([ccew_a, ccew_b],[],SUB_SPINE_CSV_FIELDS)
    she_file = write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccew_file, she_file])

    assert sorted(main_orgs._store) == ['GB-CHC-2001', 'GB-CHC-2002']
    assert set(main_orgs.merged_uid_aliases) == set()
    # the housing record is absorbed into the lowest-uid candidate only
    assert [(m.uid, mt) for m, mt in main_orgs._store['GB-CHC-2001'].matched_orgs] == [
        ('GB-SHPE-2003', 'name - housing')]
    assert main_orgs._store['GB-CHC-2002'].matched_orgs == []

    main_csv, _, match_csv = write_spine_and_read_all(main_orgs)
    assert sorted(r['uid'] for r in _rows(main_csv)) == ['GB-CHC-2001', 'GB-CHC-2002']
    match_rows = _rows(match_csv)
    # the runner-up keeps an association-only (blank uid) row, as before
    assert [(r['orgA_uid'], r['orgB_uid'], r['match_type'])
            for r in match_rows if r['uid'] == ''] == [
        ('GB-CHC-2002', 'GB-SHPE-2003', 'name - housing')]
    assert not [r for r in match_rows if r['match_type'] == 'merge via bridge']


def test_bridge_merge_blocked_by_three_way_fan_out():
    # A bridge that fans out to THREE organisations proves nothing (the real failure
    # case was five unrelated OSCR "Ladybird Playgroup" charities reached by a single
    # Care Inspectorate record). NOTE: no single rule can reach ccew, oscr and mutuals
    # at once, so the three-way case is staged here as one OSCR charity and two mutuals
    # societies sharing a name, reached by one Scottish Housing Regulator record.
    oscr_row = sub_spine_entry_creator({
        "uid" : "GB-SC-SC3001",
        "organisationname" : "Ladybird Playgroup",
        "normalisedname" : "LADYBIRD PLAYGROUP",
        "source" : "OSCR",
        "id_in_source" : "SC3001",})
    mutual_a = sub_spine_entry_creator({
        "uid" : "GB-MPR-3002",
        "organisationname" : "Ladybird Playgroup",
        "normalisedname" : "LADYBIRD PLAYGROUP",
        "source" : "mutuals",
        "id_in_source" : "3002",})
    mutual_b = sub_spine_entry_creator({
        "uid" : "GB-MPR-3003",
        "organisationname" : "Ladybird Playgroup",
        "normalisedname" : "LADYBIRD PLAYGROUP",
        "source" : "mutuals",
        "id_in_source" : "3003",})
    shr_row = sub_spine_entry_creator({
        "uid" : "GB-SHR-3004",
        "organisationname" : "Ladybird Playgroup",
        "normalisedname" : "LADYBIRD PLAYGROUP",
        "source" : "scottishhousingregulator",
        "id_in_source" : "3004",})

    oscr_file = write_input_data_to_tmp_file([oscr_row],[],SUB_SPINE_CSV_FIELDS)
    mutuals_file = write_input_data_to_tmp_file([mutual_a, mutual_b],[],SUB_SPINE_CSV_FIELDS)
    shr_file = write_input_data_to_tmp_file([shr_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([oscr_file, mutuals_file, shr_file])

    assert sorted(main_orgs._store) == ['GB-MPR-3002', 'GB-MPR-3003', 'GB-SC-SC3001']
    assert set(main_orgs.merged_uid_aliases) == set()
    _, _, match_csv = write_spine_and_read_all(main_orgs)
    match_rows = _rows(match_csv)
    assert not [r for r in match_rows if r['match_type'] == 'merge via bridge']
    # two runners-up, two association-only rows
    assert sorted(r['orgA_uid'] for r in match_rows if r['uid'] == '') == [
        'GB-MPR-3003', 'GB-SC-SC3001']


def test_bridge_merge_blocked_by_association_only_evidence():
    # A record sharing a company number with two organisations is association-only
    # evidence ('companyid - companyid'): it never absorbs and never bridges.
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-6001",
        "organisationname" : "Alpha Relief",
        "normalisedname" : "ALPHA RELIEF",
        "companyid" : "06000001",
        "source" : "ccew",
        "id_in_source" : "6001",})
    oscr_row = sub_spine_entry_creator({
        "uid" : "GB-SC-SC6002",
        "organisationname" : "Beta Relief",
        "normalisedname" : "BETA RELIEF",
        "companyid" : "06000001",
        "source" : "OSCR",
        "id_in_source" : "SC6002",})
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-6003",
        "organisationname" : "Gamma Relief Society Limited",
        "normalisedname" : "GAMMA RELIEF SOCIETY LIMITED",
        "companyid" : "06000001",
        "source" : "mutuals",
        "id_in_source" : "6003",})

    ccew_file = write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS)
    oscr_file = write_input_data_to_tmp_file([oscr_row],[],SUB_SPINE_CSV_FIELDS)
    mutuals_file = write_input_data_to_tmp_file([mutual_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccew_file, oscr_file, mutuals_file])

    assert sorted(main_orgs._store) == ['GB-CHC-6001', 'GB-MPR-6003', 'GB-SC-SC6002']
    assert set(main_orgs.merged_uid_aliases) == set()
    _, _, match_csv = write_spine_and_read_all(main_orgs)
    assert not [r for r in _rows(match_csv) if r['match_type'] == 'merge via bridge']


def test_bridge_merge_blocked_when_names_differ_and_evidence_is_name_only():
    # Two differently named organisations reached by one name-rule bridge are not
    # proven to be the same body. Here the CCEW charity is reachable under the housing
    # name only because it earlier absorbed a same-named Companies House company.
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-8002",
        "organisationname" : "Alpha Trust",
        "normalisedname" : "ALPHA TRUST",
        "companyid" : "08002000",
        "source" : "ccew",
        "id_in_source" : "8002",})
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-8001",
        "organisationname" : "Riverside Housing Society Limited",
        "normalisedname" : "RIVERSIDE HOUSING SOCIETY LIMITED",
        "source" : "mutuals",
        "id_in_source" : "8001",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-08002000",
        "organisationname" : "Riverside Housing Society Limited",
        "normalisedname" : "RIVERSIDE HOUSING SOCIETY LIMITED",
        "source" : "CH",
        "id_in_source" : "08002000",})
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-8003",
        "organisationname" : "Riverside Housing Society Limited",
        "normalisedname" : "RIVERSIDE HOUSING SOCIETY LIMITED",
        "source" : "socialhousingengland",
        "id_in_source" : "8003",})

    ccew_file = write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS)
    mutuals_file = write_input_data_to_tmp_file([mutual_row],[],SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS)
    she_file = write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([ccew_file, mutuals_file, ch_file, she_file])

    # the company was absorbed into the charity, so the charity is now findable under
    # the company's name as well as its own - two candidates with different names
    assert sorted(main_orgs._store) == ['GB-CHC-8002', 'GB-MPR-8001']
    assert set(main_orgs.merged_uid_aliases) == set()
    _, _, match_csv = write_spine_and_read_all(main_orgs)
    match_rows = _rows(match_csv)
    assert not [r for r in match_rows if r['match_type'] == 'merge via bridge']
    assert [(r['orgA_uid'], r['orgB_uid'], r['match_type'])
            for r in match_rows if r['uid'] == ''] == [
        ('GB-MPR-8001', 'GB-SHPE-8003', 'name - housing')]


def test_bridge_merge_on_identifier_evidence_when_names_differ():
    # Different names are acceptable when BOTH links are identifier-based. A
    # co-operatives record carrying a registration number held by both a Mutuals
    # society and a Companies House company links to each by 'companyid - coop mutual'.
    # Mutuals is loaded before Companies House, so the mutual survives.
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-30014R",
        "organisationname" : "Greenway Workers Society Limited",
        "normalisedname" : "GREENWAY WORKERS SOCIETY LIMITED",
        "source" : "mutuals",
        "id_in_source" : "30014R",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-30014R",
        "organisationname" : "Greenway Trading Limited",
        "normalisedname" : "GREENWAY TRADING LIMITED",
        "source" : "CH",
        "id_in_source" : "30014R",})
    coop_row = sub_spine_entry_creator({
        "uid" : "GB-COOP-7788",
        "organisationname" : "Greenway Co-operative",
        "normalisedname" : "GREENWAY CO OPERATIVE",
        "companyid" : "30014R",
        "source" : "CoOps",
        "id_in_source" : "7788",})

    mutuals_file = write_input_data_to_tmp_file([mutual_row],[],SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS)
    coops_file = write_input_data_to_tmp_file([coop_row],[],SUB_SPINE_CSV_FIELDS)

    main_orgs = build_spine_for_test([mutuals_file, ch_file, coops_file])

    assert sorted(main_orgs._store) == ['GB-MPR-30014R']
    assert set(main_orgs.merged_uid_aliases) == {'GB-COH-30014R'}
    survivor = main_orgs._store['GB-MPR-30014R']
    assert sorted((m.uid, mt) for m, mt in survivor.matched_orgs) == [
        ('GB-COH-30014R', 'merge via bridge'),
        ('GB-COOP-7788', 'companyid - coop mutual'),
    ]
    _, _, match_csv = write_spine_and_read_all(main_orgs)
    assert ('GB-MPR-30014R', 'GB-COH-30014R', 'merge via bridge') in {
        (r['uid'], r['orgB_uid'], r['match_type']) for r in _rows(match_csv)}


def test_bridge_merge_survivor_precedence_ccew_over_oscr():
    # A CQC provider carrying both a company number (whose company was absorbed into a
    # CCEW charity) and a Scottish charity number bridges a CCEW and an OSCR
    # organisation. CCEW is loaded first, so CCEW survives. The two charities share a
    # name: CQC-cited identifiers alone are not enough for differently named pairs
    # (see bridge_evidence_is_strong_enough).
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-4001",
        "organisationname" : "Northern Care Trust",
        "normalisedname" : "NORTHERN CARE TRUST",
        "companyid" : "04001000",
        "source" : "ccew",
        "id_in_source" : "4001",})
    oscr_row = sub_spine_entry_creator({
        "uid" : "GB-SC-SC040011",
        "organisationname" : "Northern Care Trust",
        "normalisedname" : "NORTHERN CARE TRUST",
        "source" : "OSCR",
        "id_in_source" : "SC040011",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-04001000",
        "organisationname" : "Northern Care Trust Limited",
        "normalisedname" : "NORTHERN CARE TRUST LIMITED",
        "source" : "CH",
        "id_in_source" : "04001000",})
    cqc_row = make_cqc_row(companyid='04001000', charitynumber='SC040011')

    ccew_file = write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS)
    oscr_file = write_input_data_to_tmp_file([oscr_row],[],SUB_SPINE_CSV_FIELDS)
    ch_file = write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS)
    cqc_file = write_input_data_to_tmp_file([cqc_row],[],SUB_SPINE_CSV_FIELDS+['charitynumber'])

    main_orgs = build_spine_for_test([ccew_file, oscr_file, ch_file, cqc_file])

    assert sorted(main_orgs._store) == ['GB-CHC-4001']
    assert set(main_orgs.merged_uid_aliases) == {'GB-SC-SC040011'}
    survivor = main_orgs._store['GB-CHC-4001']
    links = sorted((m.uid, mt) for m, mt in survivor.matched_orgs)
    assert ('GB-SC-SC040011', 'merge via bridge') in links
    assert ('GB-COH-04001000', 'companyid - id_in_source') in links
    # the bridging CQC record is absorbed with its ORIGINAL match types
    assert ('GB-CQC-1-101601999', 'companyid - cqc') in links
    assert ('GB-CQC-1-101601999', 'charityno - cqc') in links

    main_csv, _, match_csv = write_spine_and_read_all(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-CHC-4001']
    assert 'GB-CQC' not in main_csv
    # no runner-up association row was written for the bridging record: the only
    # blank-uid row here is the unrelated, pre-existing 'companyid - companyid' link
    # (the CQC record's company number is also the charity's company number)
    assert {r['match_type'] for r in _rows(match_csv) if r['uid'] == ''} == {
        'companyid - companyid'}


def test_bridge_merge_does_not_chain():
    # After a CCEW charity absorbs a mutual by bridge merge, the charity is still live
    # and can be a party to a later bridge merge; the organisation already merged away
    # can never be one again. (The later records are staged as extra input files.)
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-7001",
        "organisationname" : "Greenfield Housing",
        "normalisedname" : "GREENFIELD HOUSING",
        "source" : "ccew",
        "id_in_source" : "7001",})
    mutual_b = sub_spine_entry_creator({
        "uid" : "GB-MPR-7002",
        "organisationname" : "Greenfield Housing",
        "normalisedname" : "GREENFIELD HOUSING",
        "source" : "mutuals",
        "id_in_source" : "7002",})
    she_first = sub_spine_entry_creator({
        "uid" : "GB-SHPE-7003",
        "organisationname" : "Greenfield Housing",
        "normalisedname" : "GREENFIELD HOUSING",
        "source" : "socialhousingengland",
        "id_in_source" : "7003",})
    mutual_c = sub_spine_entry_creator({
        "uid" : "GB-MPR-7004",
        "organisationname" : "Greenfield Housing",
        "normalisedname" : "GREENFIELD HOUSING",
        "source" : "mutuals",
        "id_in_source" : "7004",})
    she_second = sub_spine_entry_creator({
        "uid" : "GB-SHPE-7005",
        "organisationname" : "Greenfield Housing",
        "normalisedname" : "GREENFIELD HOUSING",
        "source" : "socialhousingengland",
        "id_in_source" : "7005",})

    files = [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([mutual_b],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([she_first],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([mutual_c],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([she_second],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert sorted(main_orgs._store) == ['GB-CHC-7001']
    assert set(main_orgs.merged_uid_aliases) == {'GB-MPR-7002', 'GB-MPR-7004'}
    survivor = main_orgs._store['GB-CHC-7001']
    links = sorted((m.uid, mt) for m, mt in survivor.matched_orgs)
    assert links == [
        ('GB-MPR-7002', 'merge via bridge'),
        ('GB-MPR-7004', 'merge via bridge'),
        ('GB-SHPE-7003', 'name - housing'),
        ('GB-SHPE-7005', 'name - housing'),
    ]
    # the first loser appears exactly once, and never as a merge party a second time
    assert sum(1 for m, mt in survivor.matched_orgs
               if m.uid == 'GB-MPR-7002' and mt == BRIDGE_MERGE_MATCH_TYPE) == 1
    _, _, match_csv = write_spine_and_read_all(main_orgs)
    assert not [r for r in _rows(match_csv) if r['uid'] == '']


def test_bridge_merge_consolidates_status_and_cic_flag(tmp_path):
    # A merged-in organisation is an absorbed record like any other: if it is active,
    # the survivor must be active too (its own removal date moves to supplementary),
    # and its is_cic flag must reach the survivor.
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-30015R",
        "organisationname" : "Greenway Workers Society Limited",
        "normalisedname" : "GREENWAY WORKERS SOCIETY LIMITED",
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : "30015R",
        "removeddate" : "01/01/2020",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-30015R",
        "organisationname" : "Greenway Trading Limited",
        "normalisedname" : "GREENWAY TRADING LIMITED",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "30015R",
        "is_cic" : "True",})
    coop_row = sub_spine_entry_creator({
        "uid" : "GB-COOP-7799",
        "organisationname" : "Greenway Co-operative",
        "normalisedname" : "GREENWAY CO OPERATIVE",
        "companyid" : "30015R",
        "source" : "CoOps",
        "id_in_source" : "7799",})

    files = [
        write_input_data_to_tmp_file([mutual_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([coop_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert sorted(main_orgs._store) == ['GB-MPR-30015R']
    main_csv, extra_csv, _ = write_release_output_and_validate(main_orgs, tmp_path)
    spine_rows = _rows(main_csv)
    assert len(spine_rows) == 1
    assert spine_rows[0]['uid'] == 'GB-MPR-30015R'
    # the active merged-in company keeps the survivor active ...
    assert spine_rows[0]['removeddate'] == ''
    assert spine_rows[0]['is_cic'] == 'True'
    # ... and the survivor's own removal date is preserved in supplementary
    supplementary = _rows(extra_csv)
    assert any(r['uid'] == 'GB-MPR-30015R' and r['removeddate'] == '01/01/2020'
               for r in supplementary)
    # re-parenting the merged-in organisation's details must not duplicate rows:
    # one supplementary row per organisation involved, and no repeats
    assert sorted(r['uid'] for r in supplementary) == [
        'GB-COH-30015R', 'GB-COOP-7799', 'GB-MPR-30015R']
    fingerprints = [tuple(sorted(row.items())) for row in supplementary]
    assert len(fingerprints) == len(set(fingerprints))
# ---------------------------------------------------------------------------
# Bridge merge: re-parenting the loser's own match rows. A merged-away uid is no
# longer a spine row, so every match row it owned has to be re-pointed at the
# survivor, and re-parenting must not leave the same link recorded twice. These
# tests run the real release validator over the written output.
# ---------------------------------------------------------------------------

def write_release_output_and_validate(main_orgs, tmp_path):
    """Write the build's three CSVs under their release filenames, add what the later
    pipeline steps supply (cso_type/cso_subtype on the spine, and a SIC file), run the
    real release validator over the result, and hand back the written CSVs.

    write_out() is not idempotent - it appends to each organisation's match rows - so a
    test must write the output exactly once and read everything from that one write.
    """
    from spine import release as release_mod

    out_dir = tmp_path / 'release'
    out_dir.mkdir()
    staged_spine = out_dir / 'staged-spine.tmp'
    main_orgs.write_out(str(staged_spine),
                        str(out_dir / release_mod.SUPPLEMENTARY_FILENAME),
                        str(out_dir / release_mod.MATCHES_FILENAME))

    with open(staged_spine, newline='', encoding='utf-8') as f:
        spine_rows = list(csv.DictReader(f))
    os.remove(staged_spine)
    with open(out_dir / release_mod.SPINE_FILENAME, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(
            f, fieldnames=release_mod.CSV_HEADERS[release_mod.SPINE_FILENAME])
        writer.writeheader()
        for row in spine_rows:
            is_cic = row['is_cic'] == 'True'
            row['cso_type'] = 'CIC' if is_cic else 'Other'
            row['cso_subtype'] = ('CIC' if is_cic
                                  else 'Other Company Limited By Guarantee')
            writer.writerow(row)
    with open(out_dir / release_mod.SIC_FILENAME, 'w', newline='', encoding='utf-8') as f:
        sic_writer = csv.writer(f)
        sic_writer.writerow(['uid', 'SIC'])
        for row in spine_rows:
            sic_writer.writerow([row['uid'], '99999'])

    release_mod.validate_release(out_dir)

    texts = []
    for name in (release_mod.SPINE_FILENAME, release_mod.SUPPLEMENTARY_FILENAME,
                 release_mod.MATCHES_FILENAME):
        with open(out_dir / name, encoding='utf-8') as f:
            texts.append(f.read())
    return tuple(texts)


def _assert_match_table_is_sane(match_csv, main_csv):
    """The two release-contract properties this change can break."""
    spine_uids = {r['uid'] for r in _rows(main_csv)}
    rows = _rows(match_csv)
    for row in rows:
        assert row['orgA_uid'] in spine_uids, row
        assert row['orgA_uid'] != row['orgB_uid'], row
    keys = [(tuple(sorted((r['orgA_uid'], r['orgB_uid']))), r['match_type'])
            for r in rows]
    assert len(keys) == len(set(keys)), 'repeated endpoint pair + match type'


def test_bridge_merge_repoints_the_losers_association_rows(tmp_path):
    # The loser had been the runner-up for a housing record, so it owned a blank-uid
    # association row naming ITSELF as orgA. After the merge that uid is not a spine
    # row, so the row must be re-pointed at the survivor or release validation fails.
    # the charity shares its name with the two OSCR charities, because a CQC-cited
    # company number and charity number alone cannot fuse differently named bodies
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-4001",
        "organisationname" : "Braeside Housing Association",
        "normalisedname" : "BRAESIDE HOUSING ASSOCIATION",
        "companyid" : "04001000",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "4001",})
    oscr_keeper = sub_spine_entry_creator({
        "uid" : "GB-SC-SC040010",
        "organisationname" : "Braeside Housing Association",
        "normalisedname" : "BRAESIDE HOUSING ASSOCIATION",
        "source" : "OSCR",
        "source_register" : "Scottish Charity Register",
        "id_in_source" : "SC040010",})
    oscr_loser = sub_spine_entry_creator({
        "uid" : "GB-SC-SC040011",
        "organisationname" : "Braeside Housing Association",
        "normalisedname" : "BRAESIDE HOUSING ASSOCIATION",
        "source" : "OSCR",
        "source_register" : "Scottish Charity Register",
        "id_in_source" : "SC040011",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-04001000",
        "organisationname" : "Braeside Trading Limited",
        "normalisedname" : "BRAESIDE TRADING LIMITED",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "04001000",})
    shr_row = sub_spine_entry_creator({
        "uid" : "GB-SHR-5000",
        "organisationname" : "Braeside Housing Association",
        "normalisedname" : "BRAESIDE HOUSING ASSOCIATION",
        "source" : "scottishhousingregulator",
        "source_register" : "Scottish Housing Regulator",
        "id_in_source" : "5000",})
    cqc_row = make_cqc_row(companyid='04001000', charitynumber='SC040011')

    files = [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([oscr_keeper, oscr_loser],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([shr_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([cqc_row],[],SUB_SPINE_CSV_FIELDS+['charitynumber']),
    ]
    main_orgs = build_spine_for_test(files)

    assert set(main_orgs.merged_uid_aliases) == {'GB-SC-SC040011'}
    assert main_orgs.merged_uid_aliases['GB-SC-SC040011'] == 'GB-CHC-4001'

    main_csv, _, match_csv = write_release_output_and_validate(main_orgs, tmp_path)
    _assert_match_table_is_sane(match_csv, main_csv)
    # the runner-up row now belongs to the survivor, with the survivor's own source
    # and id_in_source on the orgA side
    assert [(r['orgA_uid'], r['orgA_source'], r['orgA_id_in_source'],
             r['orgB_uid'], r['match_type'])
            for r in _rows(match_csv)
            if r['uid'] == '' and r['orgB_uid'] == 'GB-SHR-5000'] == [
        ('GB-CHC-4001', 'ccew', '4001', 'GB-SHR-5000', 'name - housing')]


def test_bridge_merge_does_not_duplicate_a_link_it_now_absorbs(tmp_path):
    # Before the merge the survivor held a blank-uid runner-up row for a housing record
    # that the LOSER had absorbed. Re-parenting brings the absorption across, so the
    # old association row would repeat the same endpoint pair and match type.
    oscr_row = sub_spine_entry_creator({
        "uid" : "GB-SC-SC1",
        "organisationname" : "Highland Housing Association",
        "normalisedname" : "HIGHLAND HOUSING ASSOCIATION",
        "companyid" : "1R",
        "source" : "OSCR",
        "source_register" : "Scottish Charity Register",
        "id_in_source" : "SC1",})
    mutual_absorber = sub_spine_entry_creator({
        "uid" : "GB-MPR-1",
        "organisationname" : "Highland Housing Association",
        "normalisedname" : "HIGHLAND HOUSING ASSOCIATION",
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : "1R",})
    mutual_other = sub_spine_entry_creator({
        "uid" : "GB-MPR-2",
        "organisationname" : "Highland Housing Association",
        "normalisedname" : "HIGHLAND HOUSING ASSOCIATION",
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : "2R",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-1R",
        "organisationname" : "Highland Trading Limited",
        "normalisedname" : "HIGHLAND TRADING LIMITED",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "1R",})
    shr_row = sub_spine_entry_creator({
        "uid" : "GB-SHR-9",
        "organisationname" : "Highland Housing Association",
        "normalisedname" : "HIGHLAND HOUSING ASSOCIATION",
        "source" : "scottishhousingregulator",
        "source_register" : "Scottish Housing Regulator",
        "id_in_source" : "9",})
    coop_row = sub_spine_entry_creator({
        "uid" : "GB-COOP-55",
        "organisationname" : "Highland Co-operative",
        "normalisedname" : "HIGHLAND CO OPERATIVE",
        "companyid" : "1R",
        "source" : "CoOps",
        "source_register" : "Co-operatives",
        "id_in_source" : "55",})

    files = [
        write_input_data_to_tmp_file([oscr_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([mutual_absorber, mutual_other],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([shr_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([coop_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert main_orgs.merged_uid_aliases == {'GB-MPR-1': 'GB-SC-SC1'}
    main_csv, _, match_csv = write_release_output_and_validate(main_orgs, tmp_path)
    _assert_match_table_is_sane(match_csv, main_csv)
    # the housing record is now absorbed by the survivor, exactly once, and the stale
    # association row for the same link has gone
    housing_rows = [r for r in _rows(match_csv)
                    if r['orgB_uid'] == 'GB-SHR-9' and r['orgA_uid'] == 'GB-SC-SC1']
    assert [(r['uid'], r['match_type']) for r in housing_rows] == [
        ('GB-SC-SC1', 'name - housing')]


def test_bridge_merge_reparents_a_losers_child_and_its_runner_up_row(tmp_path):
    # The loser arrives at the merge with BOTH an absorbed sub-organisation of its own
    # and a blank-uid runner-up row. The child must move to the survivor exactly once,
    # and the runner-up row must move with its orgA side rewritten.
    oscr_row = sub_spine_entry_creator({
        "uid" : "GB-SC-SC1",
        "organisationname" : "Highland Housing Association",
        "normalisedname" : "HIGHLAND HOUSING ASSOCIATION",
        "companyid" : "1R",
        "source" : "OSCR",
        "source_register" : "Scottish Charity Register",
        "id_in_source" : "SC1",})
    mutual_ben_nevis = sub_spine_entry_creator({
        "uid" : "GB-MPR-0",
        "organisationname" : "Ben Nevis Co-operative",
        "normalisedname" : "BEN NEVIS CO OPERATIVE",
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : "0R",})
    mutual_loser = sub_spine_entry_creator({
        "uid" : "GB-MPR-1",
        "organisationname" : "Highland Housing Association",
        "normalisedname" : "HIGHLAND HOUSING ASSOCIATION",
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : "1R",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-1R",
        "organisationname" : "Highland Trading Limited",
        "normalisedname" : "HIGHLAND TRADING LIMITED",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "1R",})
    # absorbed by the loser on the loser's own registration number, and giving it a
    # second indexed name (loaded before the Companies House record, so that at this
    # point the number identifies the mutual alone)
    coop_child = sub_spine_entry_creator({
        "uid" : "GB-COOP-7",
        "organisationname" : "Ben Nevis Co-operative",
        "normalisedname" : "BEN NEVIS CO OPERATIVE",
        "companyid" : "1R",
        "source" : "CoOps",
        "source_register" : "Co-operatives",
        "id_in_source" : "7",})
    shr_row = sub_spine_entry_creator({
        "uid" : "GB-SHR-9",
        "organisationname" : "Ben Nevis Co-operative",
        "normalisedname" : "BEN NEVIS CO OPERATIVE",
        "source" : "scottishhousingregulator",
        "source_register" : "Scottish Housing Regulator",
        "id_in_source" : "9",})
    coop_bridge = sub_spine_entry_creator({
        "uid" : "GB-COOP-8",
        "organisationname" : "Highland Co-operative",
        "normalisedname" : "HIGHLAND CO OPERATIVE",
        "companyid" : "1R",
        "source" : "CoOps",
        "source_register" : "Co-operatives",
        "id_in_source" : "8",})

    files = [
        write_input_data_to_tmp_file([oscr_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([mutual_ben_nevis, mutual_loser],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([coop_child],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([shr_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([coop_bridge],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert main_orgs.merged_uid_aliases == {'GB-MPR-1': 'GB-SC-SC1'}
    main_csv, _, match_csv = write_release_output_and_validate(main_orgs, tmp_path)
    _assert_match_table_is_sane(match_csv, main_csv)

    rows = _rows(match_csv)
    # the loser's absorbed child is now the survivor's, recorded once (the co-op also
    # shares the survivor's company number, which keeps its own association-only row)
    child_rows = [r for r in rows if r['orgB_uid'] == 'GB-COOP-7' and r['uid']]
    assert [(r['uid'], r['orgA_uid'], r['match_type']) for r in child_rows] == [
        ('GB-SC-SC1', 'GB-SC-SC1', 'companyid - coop mutual')]
    # the loser's runner-up row moved across, re-pointed at the survivor
    assert [(r['orgA_uid'], r['orgA_source'], r['orgB_uid'], r['match_type'])
            for r in rows if r['uid'] == '' and r['orgB_uid'] == 'GB-SHR-9'] == [
        ('GB-SC-SC1', 'OSCR', 'GB-SHR-9', 'name - housing')]


def test_ftc_link_to_a_merged_away_uid_resolves_to_the_survivor(tmp_path):
    # The Find that Charity same-as table names organisations by uid. After a bridge
    # merge the loser's uid is gone from the spine, so a later same-as row pointing at
    # it must be redirected to the survivor instead of matching nothing.
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-9100",
        "organisationname" : "Carol Housing Trust",
        "normalisedname" : "CAROL HOUSING TRUST",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "9100",})
    mutual_row = sub_spine_entry_creator({
        "uid" : "GB-MPR-9101",
        "organisationname" : "Carol Housing Trust",
        "normalisedname" : "CAROL HOUSING TRUST",
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : "9101",})
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-9102",
        "organisationname" : "Carol Housing Trust",
        "normalisedname" : "CAROL HOUSING TRUST",
        "source" : "socialhousingengland",
        "source_register" : "Social Housing England",
        "id_in_source" : "9102",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-9103",
        "organisationname" : "Carol Trading Limited",
        "normalisedname" : "CAROL TRADING LIMITED",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "9103",})

    files = [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([mutual_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    sameas = write_csv(str(tmp_path / 'sameas.csv'),
                       [{"org_id_a" : "GB-COH-9103",
                         "org_id_b" : "GB-MPR-9101",
                         "source" : "manual"}],
                       ["org_id_a", "org_id_b", "source"])
    oscr_links = write_csv(str(tmp_path / 'oscr-links.csv'), [],
                           ["org_id_a", "org_id_b", "source"])

    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=oscr_links)

    assert main_orgs.merged_uid_aliases == {'GB-MPR-9101': 'GB-CHC-9100'}
    assert sorted(main_orgs._store) == ['GB-CHC-9100']
    # the same-as row named the merged-away mutual; the company is absorbed into the
    # organisation that now holds it
    assert ('GB-COH-9103', 'ftc') in [
        (m.uid, mt) for m, mt in main_orgs._store['GB-CHC-9100'].matched_orgs]

    main_csv, _, match_csv = write_release_output_and_validate(main_orgs, tmp_path)
    _assert_match_table_is_sane(match_csv, main_csv)
# ---------------------------------------------------------------------------
# Identifier collisions across registers, and how much identifier evidence a
# bridge merge needs when the two organisations are not named the same.
# ---------------------------------------------------------------------------

def test_coop_company_number_does_not_match_a_scottish_charity_number():
    # A Scottish charity number and a Scottish company number share the SCnnnnnn format,
    # so an index keyed on the raw value returns both. The co-op rule must pick the
    # Companies House company and leave the charity alone. Real case: co-op
    # GB-COOP-R009306 linked both CITY CABS (EDINBURGH) LIMITED (GB-COH-SC033518) and
    # the unrelated charity '2nd Inchinnan Brownie Unit' (GB-SC-SC033518); in the v1.2
    # release that showed up as a blank-uid row, and a bridge merge would act on it.
    oscr_row = sub_spine_entry_creator({
        "uid" : "GB-SC-SC033518",
        "organisationname" : "2nd Inchinnan Brownie Unit",
        "normalisedname" : "2ND INCHINNAN BROWNIE UNIT",
        "source" : "OSCR",
        "source_register" : "Scottish Charity Register",
        "id_in_source" : "SC033518",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-SC033518",
        "organisationname" : "City Cabs (Edinburgh) Limited",
        "normalisedname" : "CITY CABS EDINBURGH LIMITED",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "SC033518",})
    coop_row = sub_spine_entry_creator({
        "uid" : "GB-COOP-R009306",
        "organisationname" : "City Cabs (Edinburgh)",
        "normalisedname" : "CITY CABS EDINBURGH",
        "companyid" : "SC033518",
        "source" : "CoOps",
        "source_register" : "Co-operatives",
        "id_in_source" : "R009306",})

    files = [
        write_input_data_to_tmp_file([oscr_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([coop_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    # the co-op joined the company only
    assert [(m.uid, mt) for m, mt in main_orgs._store['GB-COH-SC033518'].matched_orgs] == [
        ('GB-COOP-R009306', 'companyid - coop mutual')]
    # the charity is untouched, and nothing was merged
    assert main_orgs._store['GB-SC-SC033518'].matched_orgs == []
    assert main_orgs.merged_uid_aliases == {}
    assert sorted(main_orgs._store) == ['GB-COH-SC033518', 'GB-SC-SC033518']

    _, match_csv = write_spine_and_read(main_orgs)
    assert not [r for r in _rows(match_csv)
                if 'GB-SC-SC033518' in (r['orgA_uid'], r['orgB_uid'])]


def _cqc_bridge_build(charity_name, charity_normalised, company_name, company_normalised):
    """A CCEW charity and a separate Companies House company, bridged by one CQC
    provider record that cites the charity number and the company number."""
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-290874",
        "organisationname" : charity_name,
        "normalisedname" : charity_normalised,
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "290874",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-08516620",
        "organisationname" : company_name,
        "normalisedname" : company_normalised,
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "08516620",})
    cqc_row = make_cqc_row(companyid='08516620', charitynumber='290874')
    return [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([cqc_row],[],SUB_SPINE_CSV_FIELDS+['charitynumber']),
    ]


def test_cqc_identifiers_alone_do_not_merge_differently_named_organisations():
    # A CQC provider return routinely cites a charity number and the company number of
    # that charity's corporate trustee or trading subsidiary. Those are related bodies,
    # not the same body, so this evidence must not fuse them: the old behaviour (one
    # absorption plus a blank-uid row) stands.
    main_orgs = build_spine_for_test(_cqc_bridge_build(
        "Age Concern Hampshire", "AGE CONCERN HAMPSHIRE",
        "Age Concern Hampshire Corporate Trustee Limited",
        "AGE CONCERN HAMPSHIRE CORPORATE TRUSTEE LIMITED"))

    assert main_orgs.merged_uid_aliases == {}
    assert sorted(main_orgs._store) == ['GB-CHC-290874', 'GB-COH-08516620']
    _, match_csv = write_spine_and_read(main_orgs)
    rows = _rows(match_csv)
    assert not [r for r in rows if r['match_type'] == 'merge via bridge']
    # the provider record is absorbed by the stronger-ranked link only; the charity
    # keeps an association-only row
    assert [(r['orgA_uid'], r['match_type']) for r in rows if r['uid'] == ''] == [
        ('GB-CHC-290874', 'charityno - cqc')]
    assert [(r['uid'], r['orgB_uid'], r['match_type']) for r in rows if r['uid']] == [
        ('GB-COH-08516620', 'GB-CQC-1-101601999', 'companyid - cqc')]


def test_cqc_identifiers_merge_when_the_names_match():
    # Same evidence, same names: the pair is the same body and is merged, CCEW surviving.
    main_orgs = build_spine_for_test(_cqc_bridge_build(
        "Age Concern Hampshire", "AGE CONCERN HAMPSHIRE",
        "Age Concern Hampshire", "AGE CONCERN HAMPSHIRE"))

    assert main_orgs.merged_uid_aliases == {'GB-COH-08516620': 'GB-CHC-290874'}
    assert sorted(main_orgs._store) == ['GB-CHC-290874']


def test_cqc_identifiers_merge_when_names_differ_only_by_the_or_limited():
    # core_name() sets aside THE / LTD / LIMITED and punctuation, so these count as the
    # same name. Everything else in the name still has to agree.
    assert core_name('THE DISABILITIES TRUST') == core_name('Disabilities Trust Ltd.')
    assert core_name('AGE CONCERN HAMPSHIRE') != core_name(
        'AGE CONCERN HAMPSHIRE CORPORATE TRUSTEE LIMITED')

    main_orgs = build_spine_for_test(_cqc_bridge_build(
        "The Disabilities Trust", "THE DISABILITIES TRUST",
        "Disabilities Trust Limited", "DISABILITIES TRUST LIMITED"))

    assert main_orgs.merged_uid_aliases == {'GB-COH-08516620': 'GB-CHC-290874'}
    assert sorted(main_orgs._store) == ['GB-CHC-290874']


def test_differently_named_pair_merges_when_a_register_declares_the_identifier(tmp_path):
    # Differently named organisations may still be merged when at least one side is
    # identified by the registers themselves rather than by the provider's return: here
    # the same-as table links the provider record to the charity.
    files = _cqc_bridge_build(
        "Tageero", "TAGEERO",
        "Thames Homecare Ltd", "THAMES HOMECARE LTD")
    sameas = write_csv(str(tmp_path / 'sameas.csv'),
                       [{"org_id_a" : "GB-CQC-1-101601999",
                         "org_id_b" : "GB-CHC-290874",
                         "source" : "manual"}],
                       ["org_id_a", "org_id_b", "source"])
    oscr_links = write_csv(str(tmp_path / 'oscr-links.csv'), [],
                           ["org_id_a", "org_id_b", "source"])

    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=oscr_links)

    assert main_orgs.merged_uid_aliases == {'GB-COH-08516620': 'GB-CHC-290874'}
    assert sorted(main_orgs._store) == ['GB-CHC-290874']
    links = sorted((m.uid, mt) for m, mt
                   in main_orgs._store['GB-CHC-290874'].matched_orgs)
    assert ('GB-COH-08516620', 'merge via bridge') in links
    assert ('GB-CQC-1-101601999', 'ftc') in links
def test_coop_number_reaches_a_company_already_absorbed_into_a_charity():
    # Behaviour change introduced with the co-op rule narrowing, pinned here. A co-op's
    # registered number can equal the number of a Companies House company that a CCEW
    # charity has already absorbed ('companyid - id_in_source'). The co-op is reached
    # through the charity and is now absorbed into it, so the charity is the only spine
    # organisation. In the v1.2 release the co-op stayed a spine row of its own with
    # nothing but the association-only company-number link (about 42 real cases, e.g.
    # the co-operative learning trusts).
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-1145678",
        "organisationname" : "Meadow Co-operative Learning Trust",
        "normalisedname" : "MEADOW CO OPERATIVE LEARNING TRUST",
        "companyid" : "07654321",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "1145678",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-07654321",
        "organisationname" : "Meadow Co-operative Learning Trust",
        "normalisedname" : "MEADOW CO OPERATIVE LEARNING TRUST",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "07654321",})
    coop_row = sub_spine_entry_creator({
        "uid" : "GB-COOP-R123456",
        "organisationname" : "Meadow Co-operative Learning Trust",
        "normalisedname" : "MEADOW CO OPERATIVE LEARNING TRUST",
        "companyid" : "07654321",
        "source" : "CoOps",
        "source_register" : "Co-operatives",
        "id_in_source" : "R123456",})

    files = [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([coop_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    # one spine organisation: the co-op no longer stands alone
    assert sorted(main_orgs._store) == ['GB-CHC-1145678']
    assert main_orgs.merged_uid_aliases == {}

    main_csv, match_csv = write_spine_and_read(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-CHC-1145678']
    assert sorted((r['uid'], r['orgA_uid'], r['orgB_uid'], r['match_type'])
                  for r in _rows(match_csv)) == [
        # the association-only company-number row the co-op already had
        ('', 'GB-CHC-1145678', 'GB-COOP-R123456', 'companyid - companyid'),
        # the company the charity absorbed
        ('GB-CHC-1145678', 'GB-CHC-1145678', 'GB-COH-07654321',
         'companyid - id_in_source'),
        # and the co-op, now absorbed through that company's number
        ('GB-CHC-1145678', 'GB-CHC-1145678', 'GB-COOP-R123456',
         'companyid - coop mutual'),
    ]


def test_holds_record_from_ignores_association_only_partners():
    # An absorbed record identifies the organisation that holds it; an association-only
    # 'companyid - companyid' partner keeps its own identity and must not, exactly as in
    # add_to_stores() / remove_from_stores().
    charity = SubSpineOrg(**sub_spine_entry_creator({
        "uid" : "GB-CHC-2200",
        "organisationname" : "Sample Charity",
        "normalisedname" : "SAMPLE CHARITY",
        "source" : "ccew",
        "id_in_source" : "2200",})).to_core_org()
    company = SubSpineOrg(**sub_spine_entry_creator({
        "uid" : "GB-COH-09990001",
        "organisationname" : "Sample Charity Trading Limited",
        "normalisedname" : "SAMPLE CHARITY TRADING LIMITED",
        "source" : "CH",
        "id_in_source" : "09990001",}))

    charity.matched_orgs.append((company, 'companyid - id_in_source'))
    assert holds_record_from(charity, ('mutuals', 'ch'), id_in_source='09990001')

    charity.matched_orgs[:] = [(company, 'companyid - companyid')]
    assert not holds_record_from(charity, ('mutuals', 'ch'), id_in_source='09990001')


# ---------------------------------------------------------------------------
# 'society number - companies house': a Companies House society record joined to its
# Mutuals Public Register society by number.
# ---------------------------------------------------------------------------

def _fca_society(number, name='Riverside Allotment Society Limited', **overrides):
    return sub_spine_entry_creator({
        "uid" : f"GB-MPR-{number}",
        "organisationname" : name,
        "normalisedname" : name.upper(),
        "source" : "mutuals",
        "source_register" : "Mutuals Public Register",
        "id_in_source" : number,
        **overrides,})


def _ch_society(number, name='Riverside Allotments Ltd', **overrides):
    # deliberately not the society's name: the rule links on the number alone
    return sub_spine_entry_creator({
        "uid" : f"GB-COH-{number}",
        "organisationname" : name,
        "normalisedname" : name.upper(),
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : number,
        **overrides,})


@pytest.mark.parametrize("ch_number,fca_number", [
    ("IP27793R", "27793R"),
    ("IP032442", "32442R"),
    ("RS009808", "9808"),
])
def test_ch_society_number_joins_its_fca_society(ch_number, fca_number):
    # FCA (mutuals) loads before Companies House, so the Companies House record is
    # absorbed into the FCA organisation, which stays the spine row.
    files = [
        write_input_data_to_tmp_file([_fca_society(fca_number)],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society(ch_number)],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert sorted(main_orgs._store) == [f'GB-MPR-{fca_number}']
    assert [(m.uid, mt) for m, mt in main_orgs._store[f'GB-MPR-{fca_number}'].matched_orgs] == [
        (f'GB-COH-{ch_number}', 'society number - companies house')]
    assert main_orgs.merged_uid_aliases == {}

    main_csv, _ = write_spine_and_read(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == [f'GB-MPR-{fca_number}']


@pytest.mark.parametrize("ch_number,fca_number", [
    ("RS009808", "9808R"),  # RS numbers carry no R on the FCA side
    ("IP27793R", "27793"),  # IP numbers always do
    ("IP000000", "0R"),     # the FCA's test society is never linked
])
def test_ch_society_number_needs_the_exact_fca_form(ch_number, fca_number):
    files = [
        write_input_data_to_tmp_file([_fca_society(fca_number)],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society(ch_number)],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert sorted(main_orgs._store) == sorted([f'GB-MPR-{fca_number}', f'GB-COH-{ch_number}'])
    assert all(org.matched_orgs == [] for org in main_orgs._store.values())


@pytest.mark.parametrize("ch_number", ["SP001234", "NP001234", "SP001234R", "NP001234R"])
def test_other_society_prefixes_are_not_linked_by_number(ch_number):
    # Scottish (SP) and Northern Irish (NP) society numbers are left alone, even when an
    # FCA society carries the same digits with or without the R.
    assert fca_number_from_ch_number(ch_number) is None
    files = [
        write_input_data_to_tmp_file([_fca_society("1234R"),
                                      _fca_society("1234", name="Other Society Limited")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society(ch_number)],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert f'GB-COH-{ch_number}' in main_orgs._store
    assert all(org.matched_orgs == [] for org in main_orgs._store.values())


def test_ch_society_number_defers_to_an_ftc_link_to_a_mutual(tmp_path):
    # RS009788 is FCA 9788R (an older society), which the same-as table records. The
    # number form would point at 9788, an unrelated society, so the rule must stay silent.
    files = [
        write_input_data_to_tmp_file([_fca_society("9788R"),
                                      _fca_society("9788", name="Newfield Energy Society Limited")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("RS009788")],[],SUB_SPINE_CSV_FIELDS),
    ]
    sameas = write_csv(str(tmp_path / 'sameas.csv'),
                       [{"org_id_a" : "GB-COH-RS009788",
                         "org_id_b" : "GB-MPR-9788R",
                         "source" : "manual"}],
                       ["org_id_a", "org_id_b", "source"])
    oscr_links = write_csv(str(tmp_path / 'oscr-links.csv'), [],
                           ["org_id_a", "org_id_b", "source"])

    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=oscr_links)

    assert sorted(main_orgs._store) == ['GB-MPR-9788', 'GB-MPR-9788R']
    assert [(m.uid, mt) for m, mt in main_orgs._store['GB-MPR-9788R'].matched_orgs] == [
        ('GB-COH-RS009788', 'ftc')]
    assert main_orgs._store['GB-MPR-9788'].matched_orgs == []
    _, match_csv = write_spine_and_read(main_orgs)
    assert not [r for r in _rows(match_csv)
                if r['match_type'] == 'society number - companies house'
                or 'GB-MPR-9788' in (r['orgA_uid'], r['orgB_uid'])]


def test_link_to_an_absorbed_ch_society_lands_on_its_fca_organisation(tmp_path):
    # Once the Companies House record is absorbed into its FCA society it is no longer a
    # spine row, so a later same-as row naming its uid must be followed to the
    # organisation that holds it instead of matching nothing.
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-4410",
        "organisationname" : "Riverside Homes",
        "normalisedname" : "RIVERSIDE HOMES",
        "source" : "socialhousingengland",
        "source_register" : "Social Housing England",
        "id_in_source" : "4410",})
    files = [
        write_input_data_to_tmp_file([_fca_society("27793R")],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("IP27793R")],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    sameas = write_csv(str(tmp_path / 'sameas.csv'),
                       [{"org_id_a" : "GB-SHPE-4410",
                         "org_id_b" : "GB-COH-IP27793R",
                         "source" : "manual"}],
                       ["org_id_a", "org_id_b", "source"])
    oscr_links = write_csv(str(tmp_path / 'oscr-links.csv'), [],
                           ["org_id_a", "org_id_b", "source"])

    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=oscr_links)

    assert sorted(main_orgs._store) == ['GB-MPR-27793R']
    assert main_orgs.merged_uid_aliases == {}
    assert sorted((m.uid, mt) for m, mt in main_orgs._store['GB-MPR-27793R'].matched_orgs) == [
        ('GB-COH-IP27793R', 'society number - companies house'),
        ('GB-SHPE-4410', 'ftc'),
    ]
    assert main_orgs.absorbed_uid_holders == {'GB-COH-IP27793R': 'GB-MPR-27793R'}


def test_link_to_a_record_absorbed_by_an_ordinary_rule_is_not_redirected(tmp_path):
    # The redirect is limited to society-number absorptions. A same-as row naming a
    # company that a charity absorbed by 'companyid - id_in_source' still matches nothing.
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-1170001",
        "organisationname" : "Hillside Trust",
        "normalisedname" : "HILLSIDE TRUST",
        "companyid" : "07700001",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "1170001",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-07700001",
        "organisationname" : "Hillside Trust",
        "normalisedname" : "HILLSIDE TRUST",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "07700001",})
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-4420",
        "organisationname" : "Valley Homes",
        "normalisedname" : "VALLEY HOMES",
        "source" : "socialhousingengland",
        "source_register" : "Social Housing England",
        "id_in_source" : "4420",})
    files = [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    sameas = write_csv(str(tmp_path / 'sameas.csv'),
                       [{"org_id_a" : "GB-SHPE-4420",
                         "org_id_b" : "GB-COH-07700001",
                         "source" : "manual"}],
                       ["org_id_a", "org_id_b", "source"])
    oscr_links = write_csv(str(tmp_path / 'oscr-links.csv'), [],
                           ["org_id_a", "org_id_b", "source"])

    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=oscr_links)

    assert main_orgs.absorbed_uid_holders == {}
    assert sorted(main_orgs._store) == ['GB-CHC-1170001', 'GB-SHPE-4420']
    assert [(m.uid, mt) for m, mt in main_orgs._store['GB-CHC-1170001'].matched_orgs] == [
        ('GB-COH-07700001', 'companyid - id_in_source')]


def _main_registerdate(main_orgs, uid):
    main_csv, _ = write_spine_and_read(main_orgs)
    return {r['uid']: r['registerdate'] for r in _rows(main_csv)}[uid]


def test_placeholder_ch_society_date_never_beats_a_real_date():
    files = [
        write_input_data_to_tmp_file([_fca_society("27793R", registerdate="24/07/1963")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("IP27793R", registerdate="01/01/1900")],
                                     [],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)
    assert _main_registerdate(main_orgs, 'GB-MPR-27793R') == '24/07/1963'


def test_placeholder_ch_society_date_kept_when_no_other_date():
    files = [
        write_input_data_to_tmp_file([_fca_society("27793R")],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("IP27793R", registerdate="01/01/1981")],
                                     [],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)
    assert _main_registerdate(main_orgs, 'GB-MPR-27793R') == '01/01/1981'


def test_ordinary_company_dated_1981_is_not_a_placeholder():
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-1170002",
        "organisationname" : "Brookside Trust",
        "normalisedname" : "BROOKSIDE TRUST",
        "companyid" : "01500002",
        "registerdate" : "05/05/1990",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "1170002",})
    ch_row = sub_spine_entry_creator({
        "uid" : "GB-COH-01500002",
        "organisationname" : "Brookside Trust",
        "normalisedname" : "BROOKSIDE TRUST",
        "registerdate" : "01/01/1981",
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : "01500002",})
    files = [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)
    assert _main_registerdate(main_orgs, 'GB-CHC-1170002') == '01/01/1981'


def test_ch_society_registered_after_the_fca_society_was_removed_is_not_linked():
    # IP02805R (registered 1994) reuses the number of FCA 2805R (removed 1985)
    files = [
        write_input_data_to_tmp_file([_fca_society("2805R", removeddate="01/06/1985")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("IP02805R", registerdate="01/03/1994")],
                                     [],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)
    assert sorted(main_orgs._store) == ['GB-COH-IP02805R', 'GB-MPR-2805R']
    assert all(org.matched_orgs == [] for org in main_orgs._store.values())


def test_placeholder_dated_ch_society_still_links_to_a_removed_fca_society():
    # 01/01/1981 is a dummy date, so it is no evidence against an FCA society removed
    # in 1975
    files = [
        write_input_data_to_tmp_file([_fca_society("2805R", removeddate="01/06/1975")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("IP02805R", registerdate="01/01/1981")],
                                     [],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)
    assert sorted(main_orgs._store) == ['GB-MPR-2805R']
    assert [(m.uid, mt) for m, mt in main_orgs._store['GB-MPR-2805R'].matched_orgs] == [
        ('GB-COH-IP02805R', 'society number - companies house')]


def test_name_housing_ignores_a_name_borrowed_from_an_absorbed_company():
    # Torus62 shape: FCA 7826 'GGHTHP' holds Companies House RS007826 'TORUS62 LIMITED'.
    # The housing record 'Torus62' must match only the charity and FCA 7973, which carry
    # the name on their own register records, so the two are bridge-merged.
    ccew_row = sub_spine_entry_creator({
        "uid" : "GB-CHC-1158510",
        "organisationname" : "Torus62",
        "normalisedname" : "TORUS62",
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : "1158510",})
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-4430",
        "organisationname" : "Torus62",
        "normalisedname" : "TORUS62",
        "source" : "socialhousingengland",
        "source_register" : "Social Housing England",
        "id_in_source" : "4430",})
    files = [
        write_input_data_to_tmp_file([ccew_row],[],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_fca_society("7973", name="Torus62"),
                                      _fca_society("7826", name="GGHTHP Limited")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("RS007826", name="Torus62 Limited",
                                                  normalisedname="TORUS62")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    main_orgs = build_spine_for_test(files)

    assert [(m.uid, mt) for m, mt in main_orgs._store['GB-MPR-7826'].matched_orgs] == [
        ('GB-COH-RS007826', 'society number - companies house')]
    assert main_orgs.merged_uid_aliases == {'GB-MPR-7973': 'GB-CHC-1158510'}
    assert sorted(main_orgs._store) == ['GB-CHC-1158510', 'GB-MPR-7826']
    assert ('GB-SHPE-4430', 'name - housing') in [
        (m.uid, mt) for m, mt in main_orgs._store['GB-CHC-1158510'].matched_orgs]


def test_name_housing_counts_a_name_from_a_company_joined_by_ftc(tmp_path):
    # Only society-number joins are excluded. A Companies House record that the same-as
    # table placed in the society carries good evidence of a rename (Clyde Valley,
    # Dunedin Canmore, Coin Street), so its name still lets the housing record match.
    she_row = sub_spine_entry_creator({
        "uid" : "GB-SHPE-4440",
        "organisationname" : "Coin Street Homes",
        "normalisedname" : "COIN STREET HOMES",
        "source" : "socialhousingengland",
        "source_register" : "Social Housing England",
        "id_in_source" : "4440",})
    files = [
        write_input_data_to_tmp_file([_fca_society("25567R", name="Old Street Housing Society")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([_ch_society("SP001823RS", name="Coin Street Homes")],
                                     [],SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([she_row],[],SUB_SPINE_CSV_FIELDS),
    ]
    sameas = write_csv(str(tmp_path / 'sameas.csv'),
                       [{"org_id_a" : "GB-COH-SP001823RS",
                         "org_id_b" : "GB-MPR-25567R",
                         "source" : "manual"}],
                       ["org_id_a", "org_id_b", "source"])
    oscr_links = write_csv(str(tmp_path / 'oscr-links.csv'), [],
                           ["org_id_a", "org_id_b", "source"])

    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=oscr_links)

    assert sorted(main_orgs._store) == ['GB-MPR-25567R']
    assert sorted((m.uid, mt) for m, mt in main_orgs._store['GB-MPR-25567R'].matched_orgs) == [
        ('GB-COH-SP001823RS', 'ftc'),
        ('GB-SHPE-4440', 'name - housing'),
    ]


# ---------------------------------------------------------------------------
# Speed-up of the build (Dec 2026): these changes must not alter any output.
# The tests below pin the pieces whose behaviour the speed-up relies on.
# ---------------------------------------------------------------------------

_EXTRA_FIELDS_COMPARED = ['uid', 'organisationname', 'normalisedname', 'fulladdress',
                          'city', 'postcode', 'registerdate', 'removeddate',
                          'source_register']


def _original_extra_info_eq(a, b):
    # the comparison ExtraInfo.__eq__ made before the speed-up
    return a.model_dump(exclude="source") == b.model_dump(exclude="source")


def test_extra_info_eq_and_hash_agree():
    base = dict(uid='GB-CHC-1', organisationname='A', normalisedname='A',
                fulladdress='1 High St', city='Town', postcode='AB1 2CD',
                registerdate='01/02/2003', removeddate='04/05/2006',
                source='ccew', source_register='CCEW')
    rows = [ExtraInfo(**base), ExtraInfo(**base), ExtraInfo(**{**base, 'source': 'oscr'}),
            ExtraInfo(uid='GB-CHC-1'), ExtraInfo(uid='GB-CHC-1', source='x')]
    # one row differing from `base` in each compared field in turn
    rows += [ExtraInfo(**{**base, field: 'different'}) for field in _EXTRA_FIELDS_COMPARED]

    for a in rows:
        for b in rows:
            assert (a == b) == _original_extra_info_eq(a, b)
            assert (a != b) == (not _original_extra_info_eq(a, b))
            if a == b:
                assert hash(a) == hash(b)
            assert (a == b) == (a.eq_key() == b.eq_key())

    # `source` is ignored, every other field counts
    assert rows[0] == rows[2] and hash(rows[0]) == hash(rows[2])
    assert all(rows[0] != other for other in rows[5:])
    # rows can now be kept in a set, and membership agrees with a list scan
    as_set = set(rows)
    assert len(as_set) == 2 + len(_EXTRA_FIELDS_COMPARED)
    probe = ExtraInfo(**{**base, 'source': 'anything'})
    assert (probe in as_set) and (probe in rows)
    # the key covers every field except `source`: a new field must be added to it
    assert set(_EXTRA_FIELDS_COMPARED) == set(ExtraInfo.model_fields) - {'source'}
    # an edited row compares by its new values (the key is not cached)
    edited = ExtraInfo(**base)
    edited.city = 'Elsewhere'
    assert edited != rows[0] and edited.eq_key() != rows[0].eq_key()
    # comparison with another kind of record still uses the original comparison
    org = SubSpineOrg(**sub_spine_entry_creator({"uid": "GB-CHC-1"}))
    assert (rows[3] == org) == (rows[3].model_dump(exclude="source") == org.model_dump(exclude="source"))


def _original_lenient_parse_date(date_str):
    # the function that was nested in CoreOrganisation.sort_extras()
    try:
        return datetime.strptime(date_str, '%d/%m/%Y') if date_str else None
    except ValueError:
        return None


def _original_strict_parse_date(date_str):
    # the function nested in MainOrgList.merge() / check_removal_dates(): kept
    # separate, because an unreadable date stops the build there
    if date_str:
        return datetime.strptime(date_str, '%d/%m/%Y')
    return None


@pytest.mark.parametrize("value", [
    '', None, '01/01/1981', '31/12/1999', '29/02/2000', '1/2/2003', '01/02/03',
    '29/02/2001', '31/04/2010', '2020-01-31', '01-02-2003', '01/02/2003 ', ' 01/02/2003',
    '00/00/0000', 'not a date', '32/01/2000', '01/13/2000', '0', 'nan', '01/01/0001',
    '31/12/9999', '01/01/10000',
])
def test_parse_spine_date_matches_the_function_it_replaced(value):
    assert parse_spine_date(value) == _original_lenient_parse_date(value)
    # the strict reader agrees wherever it does not raise
    try:
        strict = _original_strict_parse_date(value)
    except ValueError:
        assert parse_spine_date(value) is None
    else:
        assert parse_spine_date(value) == strict
    # ... and the strict reader now used in merge() behaves as the one it replaced
    try:
        expected = _original_strict_parse_date(value)
    except ValueError:
        with pytest.raises(ValueError):
            parse_spine_date_strict(value)
    else:
        assert parse_spine_date_strict(value) == expected
    # asking twice gives the same answer (readable dates are remembered)
    assert parse_spine_date(value) == _original_lenient_parse_date(value)


@pytest.mark.parametrize("reader", [parse_spine_date, parse_spine_date_strict])
def test_date_readers_reject_non_text_as_before(reader):
    for original in (_original_lenient_parse_date, _original_strict_parse_date):
        with pytest.raises(TypeError):
            original(20200131)
    with pytest.raises(TypeError):
        reader(20200131)
    assert reader(0) is None and reader('') is None and reader(None) is None


def _original_extra_info_sort_key(value):
    if isinstance(value, dict):
        get_value = value.get
    else:
        get_value = lambda field, default='': getattr(value, field, default)
    return tuple(
        '' if get_value(field, '') is None else str(get_value(field, ''))
        for field in EXTRA_INFO_SORT_FIELDS
    )


def _original_isempty(extra):
    fields = list(type(extra).model_fields.keys())
    fields.remove('uid')
    fields.remove('source')
    fields.remove('source_register')
    return all(getattr(extra, field) == '' for field in fields)


def test_extra_info_sort_key_and_isempty_are_unchanged():
    class Partial:          # an object lacking most of the sort fields
        uid = 'GB-CHC-3'
        city = None

    full = dict(uid='GB-CHC-1', organisationname='A', normalisedname='A',
                fulladdress='1 High St', city='Town', postcode='AB1 2CD',
                registerdate='01/02/2003', removeddate='04/05/2006',
                source='ccew', source_register='CCEW')
    rows = [ExtraInfo(**full), ExtraInfo(uid='GB-CHC-2'), ExtraInfo(uid='', source='x'),
            ExtraInfo(uid='GB-CHC-2', source_register='CCEW'),
            ExtraInfo(uid='GB-CHC-2', removeddate='01/01/2001')]
    rows += [ExtraInfo(uid='GB-CHC-2', **{field: 'x'})
             for field in ExtraInfo.model_fields if field != 'uid']
    odd = ExtraInfo(uid='GB-CHC-2')
    odd.city = None          # not produced by the build, but the key must still agree
    odd.postcode = 12
    values = rows + [odd, full, {'uid': 'GB-CHC-9'}, {'uid': None, 'city': 5}, {}, Partial(),
                     SubSpineOrg(**sub_spine_entry_creator({"uid": "GB-CHC-1"}))]
    for value in values:
        assert extra_info_sort_key(value) == _original_extra_info_sort_key(value)
        assert type(extra_info_sort_key(value)) is tuple
    for row in rows + [odd]:
        assert row.isempty() == _original_isempty(row)
    assert sorted(rows, key=extra_info_sort_key) == sorted(rows, key=_original_extra_info_sort_key)


def test_index_list_holds_agrees_with_in():
    def core(uid, name='SAME NAME', **overrides):
        return SubSpineOrg(**sub_spine_entry_creator(
            {"uid": uid, "normalisedname": name, **overrides})).to_core_org()

    a, a_twin, b = core('GB-CHC-1'), core('GB-CHC-1'), core('GB-CHC-2')
    a_changed = core('GB-CHC-1', city='Elsewhere')
    a_absorbed = core('GB-CHC-1')
    a_absorbed.matched_orgs.append(
        (SubSpineOrg(**sub_spine_entry_creator({"uid": "GB-SC-9"})), 'ftc'))
    everything = [a, a_twin, b, a_changed, a_absorbed]
    for probe in everything:
        for entries in ([], [a], [b], [b, a], [a_twin], [a_changed, b],
                        [a_absorbed], [b, a_changed, a_absorbed], everything):
            assert index_list_holds(entries, probe) == (probe in entries)


def test_primary_list_from_same_as_file_is_unchanged(tmp_path, monkeypatch):
    # With rule R1 (merger chains) switched off, the primary list is built exactly as
    # the original loop built it. (With R1 on it is the chains' final recipients: see
    # test_primary_list_is_the_final_recipients_of_merger_chains.)
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R1')
    # merger chains, repeats, a non-merger row, a non-charity merger row and a blank source
    rows = [("GB-CHC-1", "GB-CHC-2", "Register of Mergers"),
            ("GB-CHC-2", "GB-CHC-3", "Register of Mergers"),
            ("GB-CHC-4", "GB-CHC-3", "register of MERGERS"),
            ("GB-CHC-3", "GB-CHC-5", "Register of Mergers"),
            ("GB-CHC-6", "GB-CHC-7", "manual"),
            ("GB-SC-SC000001", "GB-CHC-8", "Register of Mergers"),
            ("GB-CHC-9", "GB-CHC-3", "Register of Mergers"),
            ("GB-CHC-3", "GB-CHC-9", "Register of Mergers"),
            ("GB-CHC-10", "GB-CHC-11", ""),
            ("GB-CHC-5", "GB-CHC-5", "Register of Mergers"),
            ("GB-CHC-12", "GB-CHC-2", "Register of Mergers")]
    sameas = write_csv(str(tmp_path / 'sameas.csv'),
                       [{"org_id_a": a, "org_id_b": b, "source": s} for a, b, s in rows],
                       ["org_id_a", "org_id_b", "source"])

    # the list as the original loop built it
    expected = []
    for x, y, source in rows:
        if (x.split('-')[1] == 'CHC' and y.split('-')[1] == 'CHC'
                and source and 'merger' in source.lower()):
            if x in expected:
                expected.remove(x)
            expected.append(y)

    _, primary = read_dkane_sameas(sameas)
    assert primary == expected
    assert isinstance(primary, list)


def test_supplementary_file_matches_the_write_reread_rewrite_route(tmp_path):
    # values that pandas alters on the way through: 'NA' (read as missing), a number
    # with leading zeros, a comma, a quote, a line break, and an exact duplicate row
    def charity(n, **overrides):
        return sub_spine_entry_creator({
            "uid": f"GB-CHC-{n}", "organisationname": f"Charity {n}",
            "normalisedname": f"CHARITY {n}", "source": "ccew",
            "source_register": "CCEW", "id_in_source": str(n), **overrides})

    def extra(n, **overrides):
        return extra_csv_entry_creator({"uid": f"GB-CHC-{n}", "source": "ccew",
                                        "source_register": "CCEW", **overrides})

    supplementary = [
        extra(1, organisationname='NA', normalisedname='NA'),
        extra(1, fulladdress='007', city='Town, "The" Old', postcode='AB1 2CD'),
        extra(2, organisationname='Line\nbreak', normalisedname='LINE BREAK'),
        extra(2, registerdate='01/02/2003'),
        extra(3, organisationname='Other name', normalisedname='OTHER NAME'),
        extra(3, organisationname='Other name', normalisedname='OTHER NAME'),
    ]
    files = [write_input_data_to_tmp_file([charity(1), charity(2), charity(3), charity(4)],
                                          supplementary, SUB_SPINE_CSV_FIELDS)]
    sameas = write_csv(str(tmp_path / 'sameas.csv'), [], ["org_id_a", "org_id_b", "source"])
    oscr_links = write_csv(str(tmp_path / 'oscr-links.csv'), [],
                           ["org_id_a", "org_id_b", "source"])
    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=oscr_links)
    out = [str(tmp_path / name) for name in ('s.csv', 'x.csv', 'm.csv')]
    main_orgs.write_out(*out)
    with open(out[1], 'rb') as f:
        written = f.read()

    # the original route: csv rows to a file, read back by pandas, de-duplicated, rewritten
    reference = str(tmp_path / 'reference.csv')
    with open(reference, "w+", newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=EXTRA_DETAILS_CSV_FIELDS)
        writer.writeheader()
        for org in main_orgs._store.values():
            for row in org.to_extras_csv():
                writer.writerow({key: row[key] for key in EXTRA_DETAILS_CSV_FIELDS if key in row})
    df = pd.read_csv(reference)
    df.drop_duplicates(inplace=True)
    df.to_csv(reference, index=False)
    with open(reference, 'rb') as f:
        expected = f.read()

    assert written == expected
    assert written.count(b'\n') > 2      # the file is not just a header


# ---------------------------------------------------------------------------
# v1.4 rules R1, R3, R4 and the shared "absorb one main record into another"
# step used by the pair rules R5-R8 (their candidate-finding is tested in
# test_pair_rules.py). Switches: spine/rule_switches.py.
# ---------------------------------------------------------------------------

MERGER_SOURCE = "Charity Commission Register of Mergers"


def _ccew(number, name, **overrides):
    row = sub_spine_entry_creator({
        "uid" : f"GB-CHC-{number}",
        "organisationname" : name,
        "normalisedname" : name.upper(),
        "source" : "ccew",
        "source_register" : "Charity Commission for England and Wales",
        "id_in_source" : f"{number}-0",})
    row.update(**overrides)
    return row


def _company(number, name, **overrides):
    row = sub_spine_entry_creator({
        "uid" : f"GB-COH-{number}",
        "organisationname" : name,
        "normalisedname" : name.upper(),
        "source" : "CH",
        "source_register" : "Companies House",
        "id_in_source" : number,})
    row.update(**overrides)
    return row


def _write_sameas(tmp_path, rows, name='sameas.csv'):
    return write_csv(str(tmp_path / name),
                     [{"org_id_a": a, "org_id_b": b, "source": s} for a, b, s in rows],
                     ["org_id_a", "org_id_b", "source"])


def _empty_links(tmp_path):
    return write_csv(str(tmp_path / 'oscr-links.csv'), [],
                     ["org_id_a", "org_id_b", "source"])


def _write_reference_dir(tmp_path, companies=(), api=(), cios=()):
    """A miniature raw-data folder holding the three files the pair rules read.
    companies: (number, is_cic, companytype); api: (number, status, cessation yyyy-mm-dd);
    cios: (charity number, registration yyyy-mm-dd)."""
    root = tmp_path / 'raw_data'
    (root / 'CompaniesHouse').mkdir(parents=True)
    (root / 'ccew').mkdir()
    (root / 'FTC_data').mkdir()
    with open(root / 'CH.all.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['uid', 'is_cic', 'companytype'])
        for number, is_cic, company_type in companies:
            w.writerow([f'GB-COH-{number}', is_cic, company_type])
    with open(root / 'CompaniesHouse' / 'ch_adv_scrape_api_refresh_2026-07-18.csv', 'w',
              newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['company_number', 'company_status', 'company_type', 'date_of_cessation'])
        for number, status, cessation in api:
            w.writerow([number, status, '', cessation])
    with open(root / 'ccew' / 'ccew-publicextract.jul2026.csv', 'w', newline='',
              encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['registered_charity_number', 'linked_charity_number', 'charity_type',
                    'charity_is_cio', 'date_of_registration'])
        for number, registered in cios:
            w.writerow([number, '0', 'CIO', 'True', registered + 'T00:00:00'])
    return str(root)


# ---- R1: merger chains -----------------------------------------------------

def test_merger_chain_final_recipients_follows_chains_and_keeps_both_branches():
    finals = merger_chain_final_recipients([
        ("A", "B"), ("B", "C"),          # chain: A and B both end at C
        ("D", "E"), ("D", "F"),          # one charity, two recipients
        ("G", "G"),                      # a self-reference is ignored
        ("X", "Y"), ("Y", "X"),          # a closed loop has no final recipient
    ])
    assert finals["A"] == {"C"} and finals["B"] == {"C"}
    assert finals["D"] == {"E", "F"}
    assert "G" not in finals
    assert finals["X"] == set() and finals["Y"] == set()


def test_primary_list_is_the_final_recipients_of_merger_chains(tmp_path):
    rows = [("GB-CHC-1093336", "GB-CHC-297806", MERGER_SOURCE),
            ("GB-CHC-1000270", "GB-CHC-1093336", MERGER_SOURCE),
            ("GB-CHC-5", "GB-CHC-6", MERGER_SOURCE),
            ("GB-CHC-5", "GB-CHC-7", MERGER_SOURCE),
            ("GB-CHC-8", "GB-CHC-9", "manual")]
    links, primary = read_dkane_sameas(_write_sameas(tmp_path, rows))
    assert primary == ["GB-CHC-297806", "GB-CHC-6", "GB-CHC-7"]
    # every charity in a chain is linked straight to its final recipient
    assert "GB-CHC-297806" in links["GB-CHC-1000270"]
    assert "GB-CHC-1000270" in links["GB-CHC-297806"]
    # a non-merger row adds nothing to the primary list
    assert "GB-CHC-9" not in primary


def _homeless_oxfordshire_inputs():
    # as the CCEW sub-spine is sorted: live charity first, then most recently removed
    return [
        _ccew("297806", "HOMELESS OXFORDSHIRE LIMITED", registerdate="20/10/1987",
              postcode="OX1 1UL", companyid="02164150"),
        _ccew("1000270", "LUTHER STREET", registerdate="31/08/1990",
              removeddate="07/05/2009", postcode="OX1 1TD"),
        _ccew("1093336", "OXFORD HOMELESS MEDICAL FUND", registerdate="07/08/2002",
              removeddate="12/12/2007", postcode="OX1 1TD"),
    ]


@pytest.mark.parametrize("sameas_rows", [
    [("GB-CHC-1000270", "GB-CHC-1093336", MERGER_SOURCE),
     ("GB-CHC-1093336", "GB-CHC-297806", MERGER_SOURCE)],
    # the row order that used to leave the middle charity as the main record
    [("GB-CHC-1093336", "GB-CHC-297806", MERGER_SOURCE),
     ("GB-CHC-1000270", "GB-CHC-1093336", MERGER_SOURCE)],
])
def test_homeless_oxfordshire_chain_ends_under_the_final_recipient(tmp_path, sameas_rows):
    files = [write_input_data_to_tmp_file(_homeless_oxfordshire_inputs(), [],
                                          SUB_SPINE_CSV_FIELDS)]
    main_orgs = process_csvs_to_build_spine(
        files, sameas_file=_write_sameas(tmp_path, sameas_rows),
        oscr_links_file=_empty_links(tmp_path))

    main_csv, match_csv = write_spine_and_read(main_orgs)
    main_rows = _rows(main_csv)
    assert [r['uid'] for r in main_rows] == ['GB-CHC-297806']
    assert main_rows[0]['organisationname'] == 'HOMELESS OXFORDSHIRE LIMITED'
    assert main_rows[0]['removeddate'] == ''
    assert {(r['uid'], r['orgB_uid'], r['match_type']) for r in _rows(match_csv)} == {
        ('GB-CHC-297806', 'GB-CHC-1000270', 'ftc'),
        ('GB-CHC-297806', 'GB-CHC-1093336', 'ftc')}


def test_homeless_oxfordshire_without_rule_r1_stays_under_the_middle_charity(
        tmp_path, monkeypatch):
    # documents what the rule changes: with R1 off, the accident of row order decides
    # (R10 off as well: on its own it too keeps the live charity as the main record -
    # see test_homeless_oxfordshire_stays_main_under_r10_alone)
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R1,R10')
    sameas = _write_sameas(tmp_path, [
        ("GB-CHC-1093336", "GB-CHC-297806", MERGER_SOURCE),
        ("GB-CHC-1000270", "GB-CHC-1093336", MERGER_SOURCE)])
    files = [write_input_data_to_tmp_file(_homeless_oxfordshire_inputs(), [],
                                          SUB_SPINE_CSV_FIELDS)]
    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=_empty_links(tmp_path))
    main_csv, _ = write_spine_and_read(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-CHC-1093336']


def test_homeless_oxfordshire_stays_main_under_r10_alone(tmp_path, monkeypatch):
    # R1 off, R10 on: row order would hand the group to the removed middle charity,
    # but the live, incorporated charity is not displaced by a removed one
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R1')
    sameas = _write_sameas(tmp_path, [
        ("GB-CHC-1093336", "GB-CHC-297806", MERGER_SOURCE),
        ("GB-CHC-1000270", "GB-CHC-1093336", MERGER_SOURCE)])
    files = [write_input_data_to_tmp_file(_homeless_oxfordshire_inputs(), [],
                                          SUB_SPINE_CSV_FIELDS)]
    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=_empty_links(tmp_path))
    main_csv, _ = write_spine_and_read(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-CHC-297806']


def _crossroads_build(tmp_path, company_name="Redbridge Crossroads - Caring for Carers"):
    """The Crossroads pattern. A charitable company is on the charity register
    (1005208) and at Companies House (02647932) under one name, and a CQC provider
    record cites both numbers. The Register of Mergers says the charity transferred to
    East Midlands Crossroads (1051649), so with R1 the charity sits inside 1051649."""
    ccew_rows = [
        _ccew("1051649", "EAST MIDLANDS CROSSROADS CARING FOR CARERS",
              registerdate="22/12/1995", postcode="NG5 1AP"),
        _ccew("1005208", "REDBRIDGE CROSSROADS CARING FOR CARERS",
              registerdate="24/10/1991", removeddate="21/04/2020", postcode="RM6 4XH"),
    ]
    ch_row = _company("02647932", company_name,
                      normalisedname=company_name.upper().replace(" - ", " "),
                      registerdate="23/09/1991", removeddate="17/03/2020")
    cqc_row = make_cqc_row(uid="GB-CQC-1-119227578", id_in_source="1-119227578",
                           organisationname="Redbridge Crossroads - Caring for Carers",
                           normalisedname="REDBRIDGE CROSSROADS CARING FOR CARERS",
                           companyid="02647932", charitynumber="1005208")
    files = [
        write_input_data_to_tmp_file(ccew_rows, [], SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row], [], SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([cqc_row], [], SUB_SPINE_CSV_FIELDS + ['charitynumber']),
    ]
    sameas = _write_sameas(tmp_path, [("GB-CHC-1005208", "GB-CHC-1051649", MERGER_SOURCE)])
    return process_csvs_to_build_spine(files, sameas_file=sameas,
                                       oscr_links_file=_empty_links(tmp_path))


def test_company_follows_its_transferred_charity_into_the_final_recipient(tmp_path):
    main_orgs = _crossroads_build(tmp_path)

    main_csv, match_csv = write_spine_and_read(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-CHC-1051649']
    assert main_orgs.merged_uid_aliases == {'GB-COH-02647932': 'GB-CHC-1051649'}
    links = {(r['uid'], r['orgB_uid'], r['match_type']) for r in _rows(match_csv)}
    assert ('GB-CHC-1051649', 'GB-CHC-1005208', 'ftc') in links
    assert ('GB-CHC-1051649', 'GB-COH-02647932', 'merge via bridge') in links
    # the bridging CQC record sits on the final recipient too, with its own match types
    assert ('GB-CHC-1051649', 'GB-CQC-1-119227578', 'companyid - cqc') in links
    assert ('GB-CHC-1051649', 'GB-CQC-1-119227578', 'name - care') in links
    assert not [r for r in _rows(match_csv) if r['uid'] == '']


def test_company_does_not_follow_when_the_evidence_would_not_have_merged_it(tmp_path):
    # same evidence test as an ordinary bridge merge: a differently named company cited
    # by the CQC record (a trustee company, say) stays a separate main record
    main_orgs = _crossroads_build(
        tmp_path, company_name="Redbridge Crossroads Corporate Trustee Limited")

    main_csv, match_csv = write_spine_and_read(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-CHC-1051649', 'GB-COH-02647932']
    assert not [r for r in _rows(match_csv) if r['match_type'] == 'merge via bridge']


def test_company_following_its_charity_is_under_the_r1_switch(tmp_path, monkeypatch):
    # With R1 off the old row-order rule still puts 1005208 under 1051649 in this
    # two-charity chain, but the company is not carried along with it.
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R1')
    main_orgs = _crossroads_build(tmp_path)

    main_csv, match_csv = write_spine_and_read(main_orgs)
    assert [r['uid'] for r in _rows(main_csv)] == ['GB-CHC-1051649', 'GB-COH-02647932']
    assert not [r for r in _rows(match_csv) if r['match_type'] == 'merge via bridge']


# ---- R10: main record among charities joined by an 'ftc' link ---------------

def _r10_build(tmp_path, ccew_rows, sameas_rows, **kwargs):
    files = [write_input_data_to_tmp_file(ccew_rows, [], SUB_SPINE_CSV_FIELDS)]
    main_orgs = process_csvs_to_build_spine(
        files, sameas_file=_write_sameas(tmp_path, sameas_rows),
        oscr_links_file=_empty_links(tmp_path), **kwargs)
    main_csv, match_csv = write_spine_and_read(main_orgs)
    return _rows(main_csv), _rows(match_csv)


# Find that Charity lists each of these mergers the wrong way round: the row says the
# charity still on the register transferred to the removed one. (live, removed)
R10_REVERSED_MERGERS = [
    (("1077722", "FAMILY LIVES"), ("1120107", "BULLYING UK")),
    (("1174402", "CYNTHIA SPENCER HOSPICE"), ("1002926", "CYNTHIA SPENCER HOSPICE APPEAL")),
]


def _reversed_merger(live, removed):
    # as the CCEW sub-spine is sorted: the live charity first
    ccew_rows = [_ccew(*live, registerdate="01/02/2000"),
                 _ccew(*removed, registerdate="01/02/1995", removeddate="03/04/2018")]
    sameas_rows = [(f"GB-CHC-{live[0]}", f"GB-CHC-{removed[0]}", MERGER_SOURCE)]
    return ccew_rows, sameas_rows


@pytest.mark.parametrize("live, removed", R10_REVERSED_MERGERS)
def test_r10_live_charity_beats_a_removed_final_recipient(tmp_path, live, removed):
    main_rows, match_rows = _r10_build(tmp_path, *_reversed_merger(live, removed))
    assert [r['uid'] for r in main_rows] == [f'GB-CHC-{live[0]}']
    assert main_rows[0]['removeddate'] == ''
    assert main_rows[0]['registerdate'] == '01/02/1995'     # earliest date, unchanged
    assert [(r['uid'], r['orgB_uid'], r['match_type']) for r in match_rows] == [
        (f'GB-CHC-{live[0]}', f'GB-CHC-{removed[0]}', 'ftc')]


@pytest.mark.parametrize("live, removed", R10_REVERSED_MERGERS)
def test_r10_off_keeps_the_removed_final_recipient_as_main(tmp_path, monkeypatch,
                                                           live, removed):
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R10')
    main_rows, _ = _r10_build(tmp_path, *_reversed_merger(live, removed))
    assert [r['uid'] for r in main_rows] == [f'GB-CHC-{removed[0]}']


def _dogs_trust(tmp_path):
    # both on the register; 1167663 is a CIO (no company number), 227523 unincorporated.
    # Newest registration first, as the sub-spine is sorted. The merger row makes the
    # unincorporated charity the "final recipient".
    ccew_rows = [_ccew("1167663", "DOGS TRUST", registerdate="09/06/2016"),
                 _ccew("227523", "DOGS TRUST LEGACY", registerdate="13/03/1964")]
    sameas_rows = [("GB-CHC-1167663", "GB-CHC-227523", MERGER_SOURCE)]
    reference_dir = _write_reference_dir(tmp_path, cios=[("1167663", "2016-06-09")])
    return ccew_rows, sameas_rows, reference_dir


def test_r10_cio_beats_an_unincorporated_charity_when_both_are_live(tmp_path):
    ccew_rows, sameas_rows, reference_dir = _dogs_trust(tmp_path)
    main_rows, _ = _r10_build(tmp_path, ccew_rows, sameas_rows,
                              pair_rule_reference_dir=reference_dir)
    assert [r['uid'] for r in main_rows] == ['GB-CHC-1167663']


def test_r10_off_leaves_dogs_trust_under_the_merger_recipient(tmp_path, monkeypatch):
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R10')
    ccew_rows, sameas_rows, reference_dir = _dogs_trust(tmp_path)
    main_rows, _ = _r10_build(tmp_path, ccew_rows, sameas_rows,
                              pair_rule_reference_dir=reference_dir)
    assert [r['uid'] for r in main_rows] == ['GB-CHC-227523']


def test_r10_incorporated_charity_loaded_second_takes_over(tmp_path, monkeypatch):
    # a plain same-as row (no merger): load order would leave the unincorporated
    # charity as main; the one with a company number takes over, and what the first
    # had already absorbed moves with it
    ccew_rows = [_ccew("300", "NEW TRUST", registerdate="01/01/2020"),
                 _ccew("200", "OLD FUND", registerdate="01/01/2010",
                       removeddate="01/01/2015"),
                 _ccew("100", "OLD TRUST LIMITED", registerdate="01/01/1990",
                       companyid="01234567")]
    ccew_rows = [ccew_rows[0], ccew_rows[2], ccew_rows[1]]     # live first
    sameas_rows = [("GB-CHC-300", "GB-CHC-100", "manual"),
                   ("GB-CHC-300", "GB-CHC-200", "manual")]
    main_rows, match_rows = _r10_build(tmp_path, ccew_rows, sameas_rows)
    assert [r['uid'] for r in main_rows] == ['GB-CHC-100']
    assert {(r['uid'], r['orgB_uid']) for r in match_rows} == {
        ('GB-CHC-100', 'GB-CHC-300'), ('GB-CHC-100', 'GB-CHC-200')}

    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R10')
    main_rows, _ = _r10_build(tmp_path, ccew_rows, sameas_rows)
    assert [r['uid'] for r in main_rows] == ['GB-CHC-300']


@pytest.mark.parametrize("removed_order", [("500", "400"), ("400", "500")])
def test_r10_whole_merger_group_ends_under_the_live_charity(tmp_path, removed_order):
    # live 300 and removed 400 both "transferred" to removed 500. Whichever removed
    # charity is read first, all three end as one record under the live one, as they
    # ended as one record under 500 before.
    removed = {"500": _ccew("500", "RECIPIENT", removeddate="01/01/2019"),
               "400": _ccew("400", "OTHER GIVER", removeddate="01/01/2019")}
    ccew_rows = [_ccew("300", "LIVE GIVER")] + [removed[n] for n in removed_order]
    main_rows, match_rows = _r10_build(tmp_path, ccew_rows, [
        ("GB-CHC-300", "GB-CHC-500", MERGER_SOURCE),
        ("GB-CHC-400", "GB-CHC-500", MERGER_SOURCE)])
    assert [r['uid'] for r in main_rows] == ['GB-CHC-300']
    assert main_rows[0]['removeddate'] == ''
    assert {(r['uid'], r['orgB_uid'], r['match_type']) for r in match_rows} == {
        ('GB-CHC-300', 'GB-CHC-400', 'ftc'), ('GB-CHC-300', 'GB-CHC-500', 'ftc')}


def test_r10_no_difference_leaves_the_r1_choice(tmp_path):
    # both live, both unincorporated: the Register-of-Mergers recipient stays main
    ccew_rows = [_ccew("300", "GIVER", registerdate="01/01/2020"),
                 _ccew("100", "RECEIVER", registerdate="01/01/1990")]
    main_rows, _ = _r10_build(tmp_path, ccew_rows,
                              [("GB-CHC-300", "GB-CHC-100", MERGER_SOURCE)])
    assert [r['uid'] for r in main_rows] == ['GB-CHC-100']


def _reversed_crossroads_build(tmp_path, cqc_names):
    """The Crossroads pattern with the merger row the wrong way round: the Register of
    Mergers row makes the REMOVED charity 1005208 the final recipient of the live
    charity 1051649. A company and a CQC provider record name the charity `cqc_names`
    ((number, name)); the company carries that charity's name."""
    ccew_rows = [
        _ccew("1051649", "EAST MIDLANDS CROSSROADS CARING FOR CARERS",
              registerdate="22/12/1995", postcode="NG5 1AP"),
        _ccew("1005208", "REDBRIDGE CROSSROADS CARING FOR CARERS",
              registerdate="24/10/1991", removeddate="21/04/2020", postcode="RM6 4XH"),
    ]
    number, name = cqc_names
    ch_row = _company("02647932", name, registerdate="23/09/1991")
    cqc_row = make_cqc_row(uid="GB-CQC-1-119227578", id_in_source="1-119227578",
                           organisationname=name, normalisedname=name.upper(),
                           companyid="02647932", charitynumber=number)
    files = [
        write_input_data_to_tmp_file(ccew_rows, [], SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([ch_row], [], SUB_SPINE_CSV_FIELDS),
        write_input_data_to_tmp_file([cqc_row], [], SUB_SPINE_CSV_FIELDS + ['charitynumber']),
    ]
    sameas = _write_sameas(tmp_path, [("GB-CHC-1051649", "GB-CHC-1005208", MERGER_SOURCE)])
    main_orgs = process_csvs_to_build_spine(files, sameas_file=sameas,
                                            oscr_links_file=_empty_links(tmp_path))
    main_csv, match_csv = write_spine_and_read(main_orgs)
    links = {(r['uid'], r['orgB_uid'], r['match_type']) for r in _rows(match_csv)}
    return [r['uid'] for r in _rows(main_csv)], links


@pytest.mark.parametrize("cqc_names", [
    ("1051649", "EAST MIDLANDS CROSSROADS CARING FOR CARERS"),   # the live transferor
    ("1005208", "REDBRIDGE CROSSROADS CARING FOR CARERS"),       # the removed recipient
])
def test_r10_bridge_merged_company_follows_its_charity_to_the_new_main(tmp_path, cqc_names):
    main_uids, links = _reversed_crossroads_build(tmp_path, cqc_names)
    assert main_uids == ['GB-CHC-1051649']
    assert ('GB-CHC-1051649', 'GB-CHC-1005208', 'ftc') in links
    assert ('GB-CHC-1051649', 'GB-COH-02647932', 'merge via bridge') in links


def test_r10_off_company_follows_its_charity_to_the_r1_final_recipient(tmp_path, monkeypatch):
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R10')
    main_uids, links = _reversed_crossroads_build(
        tmp_path, ("1051649", "EAST MIDLANDS CROSSROADS CARING FOR CARERS"))
    assert main_uids == ['GB-CHC-1005208']
    assert ('GB-CHC-1005208', 'GB-COH-02647932', 'merge via bridge') in links


# ---- R3: Find that Charity correction list ---------------------------------

def _write_corrections(tmp_path, rows):
    return write_csv(str(tmp_path / 'corrections.csv'), rows, LINK_CORRECTION_FIELDS)


def test_link_correction_replace_and_drop(tmp_path):
    sameas = _write_sameas(tmp_path, [
        ("GB-CHC-1009261", "GB-CHC-802834", MERGER_SOURCE),
        ("GB-CHC-1", "GB-CHC-2", "manual"),
        ("GB-CHC-3", "GB-CHC-4", "manual")])
    corrections = _write_corrections(tmp_path, [
        {"org_id_a": "GB-CHC-1009261", "org_id_b": "GB-CHC-802834", "action": "replace",
         "replacement_id": "GB-CHC-802384", "reason": "transposed digits", "source_doc": "x"},
        {"org_id_a": "GB-CHC-1", "org_id_b": "GB-CHC-2", "action": "drop",
         "replacement_id": "", "reason": "wrong", "source_doc": "x"}])

    links, primary = read_dkane_sameas(sameas, corrections_file=corrections)
    assert links["GB-CHC-1009261"] == {"GB-CHC-802384"}
    assert "GB-CHC-802834" not in links
    assert "GB-CHC-1" not in links and "GB-CHC-2" not in links
    assert links["GB-CHC-3"] == {"GB-CHC-4"}
    # the corrected merger row also decides the primary charity
    assert primary == ["GB-CHC-802384"]

    uncorrected, _ = read_dkane_sameas(sameas)
    assert uncorrected["GB-CHC-1009261"] == {"GB-CHC-802834"}


def test_link_correction_with_a_bad_action_stops_the_build(tmp_path):
    corrections = _write_corrections(tmp_path, [
        {"org_id_a": "GB-CHC-1", "org_id_b": "GB-CHC-2", "action": "swap",
         "replacement_id": "", "reason": "", "source_doc": ""}])
    with pytest.raises(ValueError, match="action must be"):
        read_link_corrections(corrections)


def test_shipped_correction_list_is_readable_and_holds_the_depaul_fix():
    rows = read_link_corrections(FTC_CORRECTIONS_FILE)
    assert {(r['org_id_a'], r['org_id_b'], r['action'], r['replacement_id'])
            for r in rows} >= {
        ('GB-CHC-1009261', 'GB-CHC-802834', 'replace', 'GB-CHC-802384'),
        ('GB-CHC-1082066', 'GB-CHC-802834', 'replace', 'GB-CHC-802384')}


def test_rule_r3_switch_stops_the_shipped_list_being_applied(tmp_path, monkeypatch):
    sameas = _write_sameas(tmp_path, [("GB-CHC-1009261", "GB-CHC-802834", MERGER_SOURCE)])
    import spine.build_public_spine as build_module
    load_linkage_tables(sameas_file=sameas, oscr_links_file=_empty_links(tmp_path))
    assert build_module.ftc_dict["GB-CHC-1009261"] == {"GB-CHC-802384"}
    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R3')
    load_linkage_tables(sameas_file=sameas, oscr_links_file=_empty_links(tmp_path))
    assert build_module.ftc_dict["GB-CHC-1009261"] == {"GB-CHC-802834"}
    load_linkage_tables(allow_missing_linkage=True, sameas_file='no_such.csv',
                        oscr_links_file='no_such.csv')


# ---- R4: postcode fill -----------------------------------------------------

CCEW_REGISTER = "Charity Commission for England and Wales"


def _runnymede(extras):
    return CoreOrganisation(
        uid="GB-CHC-1063609", organisationname="THE RUNNYMEDE TRUST",
        normalisedname="THE RUNNYMEDE TRUST",
        fulladdress="BK 207, BRICKFIELDS, 37 CREMER ST", city="", postcode="",
        companyid="03409935", registerdate="25/07/1997", removeddate="", source="ccew",
        source_register=CCEW_REGISTER, id_in_source="1063609-0", extras=extras)


def test_blank_postcode_is_filled_from_the_row_repeating_the_main_address():
    org = _runnymede([
        ExtraInfo(uid="GB-CHC-1063609", fulladdress="7 PLOUGH YARD, SHOREDITCH, LONDON",
                  postcode="EC2A 3LP", source_register=CCEW_REGISTER),
        ExtraInfo(uid="GB-CHC-1063609",
                  fulladdress="BK 207, BRICKFIELDS, 37 CREMER ST, LONDON",
                  city="LONDON", postcode="E2 8HD", source_register=CCEW_REGISTER),
    ])
    org.sort_extras()
    assert org.postcode == "E2 8HD"
    assert org.city == "LONDON"
    # the other address keeps its own postcode in the supplementary rows
    assert "EC2A 3LP" in {x.postcode for x in org.extras}


def test_repeated_address_is_recognised_despite_stray_punctuation():
    org = _runnymede([
        ExtraInfo(uid="GB-CHC-1063609", fulladdress="7 PLOUGH YARD, SHOREDITCH, LONDON",
                  postcode="EC2A 3LP", source_register=CCEW_REGISTER),
        ExtraInfo(uid="GB-CHC-1063609",
                  fulladdress="BK 207,, BRICKFIELDS,37 CREMER ST, LONDON",
                  postcode="E2 8HD", source_register=CCEW_REGISTER),
    ])
    org.sort_extras()
    assert org.postcode == "E2 8HD"


def test_blank_postcode_falls_back_to_the_first_own_row_with_a_postcode():
    org = _runnymede([
        ExtraInfo(uid="GB-CHC-1063609", fulladdress="STRUTT AND PARKER, ST ALBANS",
                  postcode="AL1 3NA", source_register=CCEW_REGISTER),
        ExtraInfo(uid="GB-CHC-1063609", fulladdress="15 LONDON ROAD, ST ALBANS",
                  postcode="AL1 1LA", source_register=CCEW_REGISTER),
    ])
    org.sort_extras()
    assert org.postcode == "AL1 1LA"     # first in the stable (alphabetical) row order


def test_postcode_is_never_taken_from_an_absorbed_records_rows():
    org = _runnymede([
        ExtraInfo(uid="GB-COH-03409935", fulladdress="1 COMPANY STREET",
                  postcode="ZZ1 1ZZ", source_register="Companies House"),
    ])
    org.sort_extras()
    assert org.postcode == ""


def test_existing_postcode_is_left_alone_and_rule_r4_can_be_switched_off(monkeypatch):
    extras = [ExtraInfo(uid="GB-CHC-1063609", fulladdress="7 PLOUGH YARD",
                        postcode="EC2A 3LP", source_register=CCEW_REGISTER)]
    kept = _runnymede(list(extras))
    kept.postcode = "N1 1AA"
    kept.sort_extras()
    assert kept.postcode == "N1 1AA"

    monkeypatch.setenv('SPINE_DISABLE_RULES', 'R4')
    off = _runnymede(list(extras))
    off.sort_extras()
    assert off.postcode == ""


# ---- the shared absorb step, and R5-R8 end to end ---------------------------

def test_absorb_main_record_moves_everything_and_keeps_the_match_table_sane(tmp_path):
    # a charity and a company that are separate main records; the company has already
    # absorbed a co-op record. Folding the company into the charity must carry the
    # co-op across and leave one main row.
    charity = _ccew("500", "Alpha Trust", postcode="AB1 2CD")
    company = _company("00000500", "Alpha Trustee Limited", postcode="AB1 2CD",
                       removeddate="01/02/2020")
    coop = sub_spine_entry_creator({
        "uid" : "GB-COOP-R1", "organisationname" : "Alpha Co-op",
        "normalisedname" : "ALPHA CO OP", "source" : "coops",
        "source_register" : "Co-operatives UK", "id_in_source" : "R1",
        "companyid" : "00000500"})
    files = [write_input_data_to_tmp_file([charity], [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file([company], [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file([coop], [], SUB_SPINE_CSV_FIELDS)]
    main_orgs = build_spine_for_test(files)
    assert sorted(main_orgs._store) == ['GB-CHC-500', 'GB-COH-00000500']

    survivor = main_orgs._store['GB-CHC-500']
    loser = main_orgs._store['GB-COH-00000500']
    main_orgs.remove_from_stores(survivor)
    main_orgs.absorb_main_record(survivor, loser, 'name - trustee company')
    main_orgs.add_to_stores(survivor)

    assert sorted(main_orgs._store) == ['GB-CHC-500']
    assert main_orgs.merged_uid_aliases == {'GB-COH-00000500': 'GB-CHC-500'}
    main_csv, match_csv = write_spine_and_read(main_orgs)
    _assert_match_table_is_sane(match_csv, main_csv)
    assert {(r['uid'], r['orgB_uid'], r['match_type']) for r in _rows(match_csv)} == {
        ('GB-CHC-500', 'GB-COH-00000500', 'name - trustee company'),
        ('GB-CHC-500', 'GB-COOP-R1', 'companyid - coop mutual')}
    # the charity is live, so the company's removal date does not close it
    assert _rows(main_csv)[0]['removeddate'] == ''


def _pair_rule_build(tmp_path, monkeypatch=None, disable=''):
    """One small build exercising all four pair rules."""
    if monkeypatch is not None:
        monkeypatch.setenv('SPINE_DISABLE_RULES', disable)
    ccew_rows = [
        # R6: charity + its trustee company at the same postcode
        _ccew("600", "Quintin Hogg Trust", postcode="WC2A 3LH"),
        # R7: charity named with a company by a CQC provider, same postcode
        _ccew("700", "Harbour Care", postcode="PL1 1AA"),
        # R8: a CIO registered the day its CIC was removed
        _ccew("800", "Canal Arts", postcode="B1 1BB", registerdate="01/03/2020"),
        # R5: a charity with a Co-operatives UK twin
        _ccew("900", "Redditch Co-operative Homes", postcode="B70 6QG"),
    ]
    company_rows = [
        _company("06000000", "Quintin Hogg Trustee Company", postcode="WC2A 3LH"),
        _company("07000000", "Harbour Residential Services Limited", postcode="PL1 1AA"),
        _company("08000000", "Canal Arts C.I.C.", normalisedname="CANAL ARTS CIC",
                 postcode="B9 9ZZ", removeddate="01/03/2020", is_cic="True"),
    ]
    coop_rows = [sub_spine_entry_creator({
        "uid" : "GB-COOP-R001334", "organisationname" : "Redditch Co-operative Homes",
        "normalisedname" : "REDDITCH CO OPERATIVE HOMES", "postcode" : "B70 6QG",
        "source" : "coops", "source_register" : "Co-operatives UK",
        "id_in_source" : "R001334"})]
    cqc_rows = [make_cqc_row(uid="GB-CQC-1-7", id_in_source="1-7",
                             organisationname="Harbour Care Homes",
                             normalisedname="HARBOUR CARE HOMES",
                             companyid="07000000", charitynumber="700")]
    files = [write_input_data_to_tmp_file(ccew_rows, [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file(company_rows, [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file(coop_rows, [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file(cqc_rows, [],
                                          SUB_SPINE_CSV_FIELDS + ['charitynumber'])]
    reference_dir = _write_reference_dir(
        tmp_path,
        companies=[("06000000", "False", "private-limited-guarant-nsc"),
                   ("07000000", "False", "private-limited-guarant-nsc"),
                   ("08000000", "True", "community-interest-company")],
        api=[("08000000", "converted-closed", "2020-03-01")],
        cios=[("800", "2020-03-01")])
    main_orgs = process_csvs_to_build_spine(
        files, sameas_file=_write_sameas(tmp_path, []),
        oscr_links_file=_empty_links(tmp_path), pair_rule_reference_dir=reference_dir)
    main_csv, match_csv = write_spine_and_read(main_orgs)
    _assert_match_table_is_sane(match_csv, main_csv)
    return main_orgs, _rows(main_csv), _rows(match_csv)


def test_pair_rules_fold_each_pair_under_the_right_main_record(tmp_path):
    main_orgs, main_rows, match_rows = _pair_rule_build(tmp_path)
    assert sorted(r['uid'] for r in main_rows) == [
        'GB-CHC-600', 'GB-CHC-700', 'GB-CHC-800', 'GB-CHC-900']
    absorbed = {(r['uid'], r['orgB_uid'], r['match_type'])
                for r in match_rows if r['uid']}
    assert ('GB-CHC-900', 'GB-COOP-R001334', 'name - coop') in absorbed
    assert ('GB-CHC-600', 'GB-COH-06000000', 'name - trustee company') in absorbed
    assert ('GB-CHC-700', 'GB-COH-07000000',
            'charity and company numbers - cqc') in absorbed
    assert ('GB-CHC-800', 'GB-COH-08000000', 'cic converted to cio') in absorbed
    assert [e['outcome'] for e in main_orgs.pair_rule_log] == ['merged'] * 4
    # the CIO stays the main record and stays open
    cio = next(r for r in main_rows if r['uid'] == 'GB-CHC-800')
    assert cio['organisationname'] == 'Canal Arts' and cio['removeddate'] == ''
    # ... and is not flagged a CIC because of the company it converted from
    assert cio['is_cic'] == 'False'


@pytest.mark.parametrize("rule, kept_apart", [
    ("R5", "GB-COOP-R001334"), ("R6", "GB-COH-06000000"),
    ("R7", "GB-COH-07000000"), ("R8", "GB-COH-08000000")])
def test_each_pair_rule_has_its_own_switch(tmp_path, monkeypatch, rule, kept_apart):
    _, main_rows, match_rows = _pair_rule_build(tmp_path, monkeypatch, disable=rule)
    main_uids = {r['uid'] for r in main_rows}
    assert kept_apart in main_uids
    assert len(main_uids) == 5       # only the switched-off pair stays apart


def test_pair_rules_are_skipped_quietly_when_nothing_needs_the_reference_files(tmp_path):
    # no charity/company pair at all: the reference folder is never opened, so a build
    # pointed at a folder without the files still succeeds
    files = [write_input_data_to_tmp_file([_ccew("1", "Solo Charity")], [],
                                          SUB_SPINE_CSV_FIELDS)]
    main_orgs = process_csvs_to_build_spine(
        files, sameas_file=_write_sameas(tmp_path, []),
        oscr_links_file=_empty_links(tmp_path),
        pair_rule_reference_dir=str(tmp_path / 'nowhere'))
    assert main_orgs.pair_rule_log == []


def test_missing_reference_files_stop_the_build_when_a_rule_needs_them(tmp_path):
    files = [write_input_data_to_tmp_file(
                 [_ccew("600", "Quintin Hogg Trust", postcode="WC2A 3LH")], [],
                 SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file(
                 [_company("06000000", "Quintin Hogg Trustee Company",
                           postcode="WC2A 3LH")], [], SUB_SPINE_CSV_FIELDS)]
    with pytest.raises(RuntimeError, match="reference file"):
        process_csvs_to_build_spine(
            files, sameas_file=_write_sameas(tmp_path, []),
            oscr_links_file=_empty_links(tmp_path),
            pair_rule_reference_dir=str(tmp_path / 'nowhere'))


def test_a_pair_whose_record_was_already_absorbed_is_skipped_not_merged_twice(tmp_path):
    from spine.pair_rules import ProposedMerge
    files = [write_input_data_to_tmp_file(
                 [_ccew("1", "One"), _ccew("2", "Two")], [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file(
                 [_company("00000003", "Three Limited")], [], SUB_SPINE_CSV_FIELDS)]
    main_orgs = build_spine_for_test(files)
    log = main_orgs.apply_pair_merges([
        ProposedMerge('R6', 'name - trustee company', 'GB-CHC-1', 'GB-COH-00000003'),
        ProposedMerge('R8', 'cic converted to cio', 'GB-CHC-2', 'GB-COH-00000003')])
    assert [e['outcome'].split(':')[0] for e in log] == ['merged', 'skipped']
    assert sorted(main_orgs._store) == ['GB-CHC-1', 'GB-CHC-2']


# ---- R9: company numbers read from charity accounts --------------------------

def _write_accounts_file(tmp_path, rows):
    path = tmp_path / 'accounts_matches.csv'
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['uid', 'orgA_id_in_source', 'orgA_source', 'orgA_uid',
                    'orgB_id_in_source', 'orgB_source', 'orgB_uid', 'match_type',
                    'charity_number', 'company_number'])
        for source, charity_number, company_number in rows:
            # the uid columns deliberately name an OLD release's records: they must
            # not be used
            w.writerow(['GB-CHC-OLD', '', source, 'GB-CHC-OLD', company_number, 'CH',
                        'GB-COH-OLD', 'companyid - accounts regex', charity_number,
                        company_number])
    return [str(path)]


def _accounts_build(tmp_path, monkeypatch=None, disable=''):
    if monkeypatch is not None:
        monkeypatch.setenv('SPINE_DISABLE_RULES', disable)
    ccew_rows = [_ccew("10", "Alpha Charity"), _ccew("20", "Beta Charity"),
                 _ccew("30", "Gamma Charity", companyid="00000030"),
                 _ccew("40", "Delta Charity"),
                 _ccew("50", "Epsilon Charity", companyid="00000050")]
    oscr_rows = [sub_spine_entry_creator({
        "uid" : "GB-SC-SC000060", "organisationname" : "Zeta Charity",
        "normalisedname" : "ZETA CHARITY", "source" : "OSCR",
        "source_register" : "Scottish Charity Register", "id_in_source" : "SC000060"})]
    company_rows = [_company("00000010", "Alpha Trading Limited"),
                    _company("00000030", "Gamma Limited"),       # joins 30 by its number
                    _company("00000050", "Epsilon Limited"),     # joins 50 by its number
                    _company("SC000061", "Zeta Limited")]
    files = [write_input_data_to_tmp_file(ccew_rows, [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file(oscr_rows, [], SUB_SPINE_CSV_FIELDS),
             write_input_data_to_tmp_file(company_rows, [], SUB_SPINE_CSV_FIELDS)]
    accounts = _write_accounts_file(tmp_path, [
        ("ccew", "10", "00000010"),       # two main records: merged
        ("ccew", "20", "00000099"),       # no Companies House record: number only
        ("ccew", "30", "00000030"),       # already one record
        ("ccew", "40", "00000050"),       # company already under another charity
        ("OSCR", "SC000060", "SC000061"), # Scottish charity
        ("ccew", "999", "00000010"),      # charity not in the build
    ])
    main_orgs = process_csvs_to_build_spine(
        files, sameas_file=_write_sameas(tmp_path, []),
        oscr_links_file=_empty_links(tmp_path), allow_missing_linkage=True,
        accounts_company_number_files=accounts)
    main_csv, match_csv = write_spine_and_read(main_orgs)
    _assert_match_table_is_sane(match_csv, main_csv)
    return main_orgs, _rows(main_csv), _rows(match_csv)


def test_accounts_company_number_folds_the_company_into_the_charity(tmp_path):
    main_orgs, main_rows, match_rows = _accounts_build(tmp_path)
    assert sorted(r['uid'] for r in main_rows) == [
        'GB-CHC-10', 'GB-CHC-20', 'GB-CHC-30', 'GB-CHC-40', 'GB-CHC-50', 'GB-SC-SC000060']
    absorbed = {(r['uid'], r['orgB_uid'], r['match_type']) for r in match_rows if r['uid']}
    assert ('GB-CHC-10', 'GB-COH-00000010', 'companyid - accounts regex') in absorbed
    assert ('GB-SC-SC000060', 'GB-COH-SC000061', 'companyid - accounts regex') in absorbed
    # the company already under charity 50 stays there
    assert ('GB-CHC-50', 'GB-COH-00000050', 'companyid - id_in_source') in absorbed
    outcomes = {e['detail']: e['outcome'] for e in main_orgs.pair_rule_log}
    assert outcomes['accounts of GB-CHC-10'] == 'merged'
    assert outcomes['accounts of GB-SC-SC000060'] == 'merged'
    assert outcomes['accounts of GB-CHC-20'].startswith('not merged: no Companies House record')
    assert outcomes['accounts of GB-CHC-30'] == 'not merged: the two are already one record'
    assert outcomes['accounts of GB-CHC-40'] == (
        'skipped: company already absorbed into a different main record (GB-CHC-50)')
    # the pair whose charity is not in the build is not logged
    assert len(main_orgs.pair_rule_log) == 5


def test_rule_r9_can_be_switched_off(tmp_path, monkeypatch):
    main_orgs, main_rows, _ = _accounts_build(tmp_path, monkeypatch, disable='R9')
    assert 'GB-COH-00000010' in {r['uid'] for r in main_rows}
    assert main_orgs.pair_rule_log == []


def test_shipped_accounts_files_are_readable():
    from spine.pair_rules import read_accounts_company_numbers
    pairs = read_accounts_company_numbers(ACCOUNTS_COMPANY_NUMBER_FILES)
    assert len(pairs) > 2000
    assert {p[0].split('-')[1] for p in pairs} == {'CHC', 'NIC', 'SC'}
    assert all(c.startswith('GB-COH-') for _, c in pairs)
