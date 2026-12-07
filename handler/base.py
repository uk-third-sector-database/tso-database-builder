import csv
import string
from datetime import datetime
from functools import lru_cache
import re
import pandas as pd
import os

from .base_definitions import SUB_SPINE_CSV_FIELDS,EXTRA_DETAILS_CSV_FIELDS,ORG_ID_MAPPING,sub_spine_entry_creator,extra_csv_entry_creator


def parse_iteration_date(value):
    """Parse supported source snapshot tags at their available precision.

    Bare years and month/year tags represent the first day of the period;
    daily API refresh tags can therefore supersede a bulk snapshot from the
    same month without relying on file or set iteration order.
    """
    if isinstance(value, datetime):
        return value
    return _parse_iteration_text(str(value or '').strip())


@lru_cache(maxsize=4096)
def _parse_iteration_text(value):
    '''Parse one snapshot tag (already converted to stripped text).

    A source file carries only a handful of distinct tags but they are looked
    up millions of times, so each distinct tag is parsed once and the answer
    remembered. The result is a datetime (which cannot be altered in place)
    or None, so handing the same object back each time is safe.'''
    for date_format in ('%d/%m/%Y', '%m/%Y', '%Y'):
        try:
            return datetime.strptime(value, date_format)
        except ValueError:
            continue
    return None


@lru_cache(maxsize=200000)
def cached_strptime(text, date_format):
    '''datetime.strptime, remembering the answer for each distinct text.

    The same few thousand date strings are parsed millions of times in a run.
    A failed parse raises exactly as datetime.strptime does and is not
    remembered, so callers' error handling is unchanged.'''
    return datetime.strptime(text, date_format)


POSTCODE_REGEX = re.compile(r"^(GIR 0AA|[A-Z]{1,2}[0-9][0-9A-Z]? ?[0-9][A-Z]{2})$", re.IGNORECASE)
PARTIAL_POSTCODE_REGEX = re.compile(r"^([A-Z]{1,2}[0-9][0-9A-Z]? ?[0-9]?[A-Z]?)$", re.IGNORECASE)


def stable_data_key(data_tuple):
    '''Sort key that orders detail tuples by their text, treating None as blank.'''
    return tuple('' if value is None else str(value) for value in data_tuple)


def fix_dates_set(datesset, order):
    '''select the earliest (order=0) or latest (order=-1) date from a set of
    dd/mm/yyyy date strings (datetime objects also accepted), comparing
    chronologically rather than as text.
    Returns (primary, extra_dates): the selected date plus all the others.
    Dates that cannot be parsed become extra dates; if nothing parses at all,
    fall back to the previous behaviour of sorting the values as text.'''
    ret = [i for i in datesset if i != '']
    parseable = []
    unparseable = []
    for d in ret:
        if isinstance(d, datetime):
            parseable.append((d, d))
            continue
        try:
            parseable.append((cached_strptime(d, '%d/%m/%Y'), d))
        except (TypeError, ValueError):
            unparseable.append(d)
    if parseable:
        # A set can contain distinct representations of the same date. Include
        # the original value in the key so equal dates do not inherit set order.
        parseable.sort(key=lambda x: (x[0], str(x[1])))
        ordered = [d for _, d in parseable]
        primary = ordered[order]
        extra_dates = [i for i in ordered if i != primary] + sorted(unparseable, key=str)
    elif unparseable:
        unparseable.sort(key=str)
        primary = unparseable[order]
        extra_dates = [i for i in unparseable if i != primary]
    else:
        return '', ''
    return primary, extra_dates


def dict_indexed_by_field(csv_in,fieldname):
    field_dict={}
    with open(csv_in, 'r', newline='', encoding='utf-8-sig') as file:
        reader = csv.DictReader(file)
        for row in reader:
            if not fieldname in row.keys():
                print(f'Error: no field "{fieldname}" in row keys ({row.keys()})')
            
            if not row[fieldname] in field_dict.keys():
                field_dict[row[fieldname]]=[row]
            else:
                field_dict[row[fieldname]].append(row)
    return field_dict

class DataHandler:
    fileencoding = None
    names = None
    tmp_fields = None
        
    def all_filters(self, row: dict) -> bool:
        raise NotImplementedError()

    def transform_row(self, row: dict) -> list[dict]:
        spine_rows = []
        #print(f'self.names = {self.names}')
        for name in self.names:
            #if row[name]:
            # Must allow for null names due to formatting of charity data - extra info on rows with no name
            new_row = self.format_row(name,row)
            if not new_row in spine_rows:
                spine_rows.append(new_row)
        return spine_rows

    
    def map_date(self,datestr):
        raise NotImplementedError()
    
    def sort_address_fields(self,row:dict):
        '''sort address fields into fulladdress field, and sort postcode formatting'''

        def normalise_postcode(postcode):
            '''normalise postcode to upper case, remove spaces and hyphens'''
            postcode = postcode.replace('-',' ').strip()
            postcode = re.sub(r'\s+', ' ', postcode)
            postcode = postcode.upper()
            
            postcode_regex = POSTCODE_REGEX
            partial_pc_regex = PARTIAL_POSTCODE_REGEX
            if not postcode_regex.match(postcode):
                if partial_pc_regex.match(postcode):
                    postcode = postcode
                else:
                    postcode = ''
            return postcode                    
                    
        address_fields = ["housenumber","addressline1",
        "addressline2","addressline3","addressline4","addressline5",
        "addressline6","addressline7","addressline8"]

        
        fulladdress = []

        fulladdress.extend(row[field].strip() 
                           for field in address_fields 
                           if (field in row) and (row[field] != '') 
                           and (row[field] not in fulladdress))


        fulladdress_str = ', '.join(fulladdress)
        
        if "fulladdress" in row:
            row["fulladdress"] = row["fulladdress"].upper()
            
        else:
            row['fulladdress'] = fulladdress_str.upper()

        # Three exact mojibake/control-character prefixes occur in reconstructed
        # legacy OSCR care-of addresses. Normalise only those confirmed leading
        # forms so they deduplicate with the valid current "℅ " address.
        for corrupt_prefix in ('\x84\n ', '\xc2\x84\n ', '\xc2\u201e\u2026 '):
            if row['fulladdress'].startswith(corrupt_prefix):
                row['fulladdress'] = '℅ ' + row['fulladdress'][len(corrupt_prefix):]
                break

        try: row['fulladdress'] = row['fulladdress'].split(row['postcode'].strip())[0]
        except ValueError: pass
        
        row['city']=row['city'].upper()
        
        [row.pop(f, None) for f in address_fields] #remove old address fields

        row['normalisedname'] = normalizer(row['organisationname'])

        if not row['uid']: row['uid'] = 'GB-%s-%s'%(ORG_ID_MAPPING[row['source']],row['charitynumber'])

        # only remove the city if it appears at the END of the address (with optional
        # trailing punctuation/whitespace); a city name appearing mid-address
        # (e.g. '12 GLASGOW ROAD' in GLASGOW) must be left intact
        if row['city']:
            city_at_end = re.search(r'(?<!\w)' + re.escape(row['city']) + r'[\s,\.]*$',
                                    row['fulladdress'], flags=re.IGNORECASE)
            if city_at_end:
                row['fulladdress'] = row['fulladdress'][:city_at_end.start()].strip()

        row['fulladdress'] = row['fulladdress'].replace(' ,',',').strip(', ').strip('.')

        row['postcode'] = normalise_postcode(row['postcode'])



    def find_primary_info(self,details_list):
        '''details_list is list of tuples (fulladdress,city,postcode,iteration) | (name,normname,iteration)
        and primary details are that found in most recent iteration'''
        details_list = list(details_list)
        if not details_list:
            return (), []

        primary = tuple('' for _ in range(len(details_list[0])-1))
        dated_candidates = []
        all_details = set()

        for item in details_list:
            data_tuple = item[:-1]
            if not any(data_tuple):
                continue
            all_details.add(data_tuple)
            iteration = item[-1]
            if not iteration:
                continue
            iteration_date = parse_iteration_date(iteration)
            if iteration_date is not None:
                dated_candidates.append((iteration_date, data_tuple))

        if dated_candidates:
            latest_iteration = max(date for date, _ in dated_candidates)
            # Equal-iteration variants used to be selected by arbitrary set
            # order. The lexical detail tuple is the explicit tie-break.
            primary = min(
                (data for date, data in dated_candidates if date == latest_iteration),
                key=stable_data_key,
            )

        extra_details = sorted(
            (detail for detail in all_details
             if detail != primary and any(detail)),
            key=stable_data_key,
        )
        return primary, extra_details



    def combine_org_details_per_source(self, rows: list):
        ''' use data iteration to find primary address and primary name. 
        Uses earliest date for registration and 
        latest for dissolution (though could change this to use the dates in
        the most recent iteration instead) '''

        # date selection uses the module-level fix_dates_set (chronological sort)

        names = set()
        addresses = set()
        regdates = set()
        removal_history = []
        cic_flag = False

        for r in rows:
            for field in self.tmp_fields:
                if not field in r.keys(): r[field] = ''
            try:
                n = (r['organisationname'],r['normalisedname'],r['iteration'])
                a = (r['fulladdress'],r['city'],r['postcode'],r['iteration'])
                reg = r['registerdate']
                dis = r['removeddate']
                c= r['is_cic']
            except KeyError as e:
                print(f'KeyError searching for names, addresses and/or dates in row {r} : {e}\n')
                return []


            for var in [(n,names),(a,addresses),(reg,regdates)]:
                var[1].add(var[0])
            removal_history.append((
                parse_iteration_date(r['iteration']) or datetime.min,
                dis,
            ))
            if c == 'True': 
                cic_flag = True


        primary_name, extra_names = self.find_primary_info(names)
        primary_address, extra_addresses = self.find_primary_info(addresses)
        primary_regdate, extra_regdates = fix_dates_set(regdates,0) # use earliest registration date

        # Current status comes from the newest source snapshot, rather than
        # from the latest historical removal date. A daily API refresh is more
        # recent than a monthly bulk row from the same month. If duplicate rows
        # at the exact same newest timestamp disagree, retain the nonblank
        # removal status conservatively and deterministically.
        latest_iteration = max(
            (iteration for iteration, _ in removal_history),
            default=datetime.min,
        )
        latest_remdates = {
            removeddate for iteration, removeddate in removal_history
            if iteration == latest_iteration and removeddate
        }
        if latest_remdates:
            primary_remdate, _ = fix_dates_set(latest_remdates, -1)
        else:
            primary_remdate = ''

        all_remdates = {
            removeddate for _, removeddate in removal_history if removeddate
        }

        def removal_date_sort_key(value):
            try:
                return (0, cached_strptime(value, '%d/%m/%Y'))
            except (TypeError, ValueError):
                return (1, str(value))

        extra_remdates = sorted(
            (date for date in all_remdates if date != primary_remdate),
            key=removal_date_sort_key,
        )

        new_sub_spine_row = sub_spine_entry_creator(
            {'uid' : r['uid'],
            "id_in_source" : r['id_in_source'],
            "companyid" : r['companyid'],
            "source" : r['source'],
            "source_register" : r['source_register'],
            'is_cic' : cic_flag})

        if primary_name:
            new_sub_spine_row["organisationname"] =  primary_name[0]
            new_sub_spine_row["normalisedname"] =  primary_name[1]
        if primary_address:
            new_sub_spine_row["fulladdress"] =  primary_address[0]
            new_sub_spine_row["city"] =  primary_address[1]
            new_sub_spine_row["postcode"] =  primary_address[2]
        if primary_regdate:
            new_sub_spine_row["registerdate"] =  primary_regdate 
        if primary_remdate:
            new_sub_spine_row["removeddate"] =  primary_remdate 
        new_extras_rows = []
        for name in extra_names:
            new_extras_rows.append(
                extra_csv_entry_creator({
                "uid" : r['uid'],
                "organisationname" : name[0],
                "normalisedname" : name[1],
                }))
        for address in extra_addresses:
            new_extras_rows.append(
                extra_csv_entry_creator({
                "uid" : r['uid'],
                "fulladdress" : address[0],
                "city" : address[1],
                "postcode" : address[2]
                }))
        for date in extra_regdates:
            new_extras_rows.append(
                extra_csv_entry_creator({
                "uid" : r['uid'],
                "registerdate" : date,
            }))
        for date in extra_remdates:
            new_extras_rows.append(
                extra_csv_entry_creator({
                "uid" : r['uid'],
                "removeddate" : date
            }))

        for entry in new_extras_rows:
            if entry:
                entry["source_register"] = r['source_register']
            
        return new_sub_spine_row, new_extras_rows



def sort_encoding_issue(st:str):
    if not st:
        return ''
    st = st.strip()
    while not st.isascii():
        try:
            st = st.encode('latin-1').decode('utf-8-sig')
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
    return st
    


def iter_csv_rows(filename,DataHandler):
    encoding=DataHandler.fileencoding
    with open(filename, newline="", encoding=encoding) as csvfile:
        reader = csv.DictReader(csvfile)
        DataHandler.names = DataHandler.find_names([sort_encoding_issue(i) for i in reader.fieldnames])
        print(f'names = {DataHandler.names}')
        # The column names are the same on every row, so clean each one once
        # per file. Any key that is not a column name (csv's catch-all key for
        # surplus cells) is still cleaned row by row, as before.
        clean_keys = {k: sort_encoding_issue(k) for k in reader.fieldnames}
        for row in reader:
            row = {(clean_keys[k] if k in clean_keys else sort_encoding_issue(k)):sort_encoding_issue(v)
                   for k,v in row.items()}
            yield row


def normalizer(name):
    ''' normalise entity names'''
    if type(name) is str:
        return _normalise_name_text(name)
    if isinstance(name, str):
        # a specialised text type: use the plain (unremembered) calculation
        return _normalise_name_text.__wrapped__(name)
    return None


@lru_cache(maxsize=1000000)
def _normalise_name_text(name):
    '''The normalisation itself. The result depends only on the text given,
    and the same names recur across monthly snapshots, so each distinct name
    is worked out once and remembered.'''
    name = name.upper()
    name = name.replace(r"\(.*\)", " ")  # remove brackets
    name = name.replace(r"&", "AND")  
    name = name.replace(r"\+", "AND")  
    name = re.sub(r"(?<=\w)'(?=\w)", '', name)
    name = re.sub(r"(?<=\w)\.(?=\w)", '', name)
    for punct in string.punctuation:
        name = name.replace(punct, ' ')

    name = ' '.join(name.split()).strip()
    return name


def do_csv_processing(input_csv_filename, 
                      output_csv_filename, 
                      data_handler: DataHandler):
    '''Called by cli.py process-source. Creates two csv files per source, organising
     the data as primary and supplementary. Calls datahandler-specific functions
     transform_row (per row) to create a temporary intermediate file by processing input data
     row by row, and compress_org_details which performs the sorting algorithm on the input data
     and sends the output to two final files '''

    intermediate_ofile = output_csv_filename.split('.csv')[0] + '.tmp.csv'
    
    processed_rows = 0
    print(f'Processing file {input_csv_filename}')
    
    with open(intermediate_ofile, "w+", encoding='UTF8', newline="") as csvfile:
        writer = csv.DictWriter(
            csvfile, fieldnames=SUB_SPINE_CSV_FIELDS+data_handler.tmp_fields, extrasaction="ignore"
        )
        writer.writeheader()
        for new_row in filter(data_handler.all_filters, iter_csv_rows(input_csv_filename,data_handler)):
            
            transformed_row = data_handler.transform_row(new_row)
            if transformed_row:
                processed_rows += 1

            writer.writerows(transformed_row)
    
    print(f"Intermediate process complete, {processed_rows} lines written to {intermediate_ofile}\n")
    
    compress_org_details(intermediate_ofile,output_csv_filename,data_handler)
    



def compress_org_details(csv_in, 
                         spine_csv_out, 
                         data_handler: DataHandler):
    
    '''run as part of initial processing of an input;
    required as some sources have details across multiple lines, which need to be processed
    on a per-source basis.
    Outputs the two csvs - spine and supplementary - for this source (DataHandler)
    '''
    details_csv_out = spine_csv_out.split('.csv')[0] + '.supplementary.csv'

       # create dictionary key'd by uid
    print(f'Running handler.base.compress_org_details with file {csv_in}\n')
    uid_dict = dict_indexed_by_field(csv_in,'uid')

    # for each uid, if more than one record, find unique names and addresses
    # and write line to csv_out, with additional data to details_csv_out
    with open(spine_csv_out, 'w+', newline='', encoding='utf-8') as spine_csvfile, \
         open(details_csv_out, 'w+', newline='', encoding='utf-8') as details_csvfile:
        tmp_fields = data_handler.tmp_fields
        if 'iteration' in tmp_fields: tmp_fields.remove('iteration')
        spine_writer = csv.DictWriter(spine_csvfile, fieldnames=SUB_SPINE_CSV_FIELDS+tmp_fields, extrasaction='ignore', restval='', quoting=csv.QUOTE_ALL)
        extras_writer = csv.DictWriter(details_csvfile, fieldnames=EXTRA_DETAILS_CSV_FIELDS, extrasaction='ignore', restval='', quoting=csv.QUOTE_ALL)
        
        spine_writer.writeheader()
        extras_writer.writeheader()

        failed_uids = []
        for uid in uid_dict.keys():

            if not uid.split('-')[-1]:
                # uid doesn't have id attached
                for line in uid_dict[uid]:
                    print(f'in handler.base.compress_org_details. Line has truncated uid: {line}')
                    spine_writer.writerow(line)
            elif len(uid_dict[uid]) > 1: # more than one record with this uid - sort primary and secondary data
                try:
                    sub_spine_data,extra_data = data_handler.combine_org_details_per_source(uid_dict[uid])
                    spine_writer.writerows([sub_spine_data])
                    extras_writer.writerows(extra_data)
                except ValueError as e:
                    source = uid_dict[uid][0].get('source', 'unknown')
                    print(f'ERROR: could not consolidate organisation uid={uid} (source={source}, input file {csv_in}): {e}')
                    failed_uids.append(uid)
            else: # only one record with this uid - write directly
                spine_writer.writerow(uid_dict[uid][0])

    print(f'Completed handler.base.compress_org_details - output in {spine_csv_out} and {details_csv_out}')

    if failed_uids:
        raise RuntimeError(
            f'compress_org_details: {len(failed_uids)} organisation(s) failed consolidation and were NOT '
            f'written to {spine_csv_out} (first uids: {", ".join(failed_uids[:5])}). '
            f'A data-prep run must not silently drop organisations - fix the underlying data errors and re-run.')


def sort_csv_by_field(filename, date_field1, date_field2=None):
    '''sorts a csv file by a date field (optionally two date fields), with null values first, new values stored in same filename, old in filename.replace('.csv','.notsorted.csv')'''
    
    sort_columns = [date_field1]
    ascending = [False]

    if date_field2:
        sort_columns.append(date_field2)
        ascending.append(False)


    backupfilename = filename.replace(".csv",".notsorted.csv")
    try:
        # os.replace, not os.rename: on Windows os.rename refuses to
        # overwrite an existing .notsorted.csv backup from a previous run
        os.replace(filename,backupfilename)
        print(f'Original file renamed to {backupfilename}')
    except FileNotFoundError:
        print(f'Error renaming file {filename} to {backupfilename}: file not found')
        return


    print(f'Sorting file {backupfilename} by field {date_field1} {date_field2}\n')
    df = pd.read_csv(backupfilename,dtype=str)

    df[date_field1] = pd.to_datetime(df[date_field1], errors='coerce', dayfirst=True)
    if date_field2:
        df[date_field2] = pd.to_datetime(df[date_field2], errors='coerce', dayfirst=True)

    # Sort the dataframe by the date column (null values first, then most recent)
    #df_sorted = df.sort_values(by=date_field, na_position='first', ascending=False)
    df_sorted = df.sort_values(
    by=sort_columns,
    na_position='first',
    ascending=ascending)

    # Save the sorted dataframe to a new CSV file, with input filename
    ofile = filename#.replace('.csv', '.sorted.csv')
    df_sorted.to_csv(ofile, index=False, date_format='%d/%m/%Y', encoding='UTF8')
    print(f'Sorted file written to {ofile}\n')



    
	
	
	
	
	
	
	
