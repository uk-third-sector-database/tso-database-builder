
from datetime import datetime

from functools import lru_cache

from .base import DataHandler,fix_dates_set,stable_data_key,cached_strptime
from .base_definitions import sub_spine_entry_creator,extra_csv_entry_creator
from .extra_rows import merge_extra_rows as _merge_extra_rows
from spine.rule_switches import rule_enabled
nulls = (None, '', [], {}, ())

exclude_filters = {
    "organisationname": ['N/A']
}


@lru_cache(maxsize=200000)
def _format_dmy(d):
    '''dd/mm/yyyy text for a date, remembered per distinct date'''
    return d.strftime('%d/%m/%Y')


def normalise_company_number(value):
    """Comparison form of a company number: no spaces, upper case, digits padded to
    eight (SC/NI-style numbers to two letters + six digits); blank or all zeros -> ''.
    Used only to decide whether two numbers are the same, never written out."""
    s = str(value or '').strip().upper().replace(' ', '')
    if not s or set(s) == {'0'}:
        return ''
    if s.isdigit():
        return s.zfill(8)
    if s[:2].isalpha() and s[2:].isdigit():
        return s[:2] + s[2:].zfill(6)
    return s


def is_register_row(row):
    """True for a row that came from a Charity Commission register extract and
    describes the charity itself: its number carries the '-0' suffix. Rows from the
    older base file carry the bare charity number."""
    return str(row.get('id_in_source', '')).endswith('-0')


class CCEWDataHandler(DataHandler):
    fileencoding='utf-8' #'Latin-1'
    tmp_fields = ["primary_name","primary_address","cqc_reg",'iteration']

    def __init__(self):
        # Rule R2 (register wins on company numbers). Every register row with a
        # company number is noted here as the file is read row by row (format_row),
        # as {charity uid: (snapshot date, company number)} for the newest snapshot.
        # combine_org_details_per_source() runs only after the whole file has been
        # read, so by then this says which charity the register gives each number to.
        self.register_company_numbers = {}
        self._register_number_holders = None

    def note_register_row(self, row):
        """Remember the company number a register row gives its charity (rule R2)."""
        if not is_register_row(row) or not row.get('companyid'):
            return
        snapshot = self.iteration_datetime(row.get('iteration', '')) or datetime.min
        held = self.register_company_numbers.get(row['uid'])
        if held is None or snapshot >= held[0]:
            self.register_company_numbers[row['uid']] = (snapshot, row['companyid'])
        self._register_number_holders = None

    def register_number_holders(self):
        """{company number (comparison form): set of charity uids the register gives
        it to}, built once from the register rows noted so far."""
        if self._register_number_holders is None:
            holders = {}
            for uid, (_, number) in self.register_company_numbers.items():
                key = normalise_company_number(number)
                if key:
                    holders.setdefault(key, set()).add(uid)
            self._register_number_holders = holders
        return self._register_number_holders

    def register_wins_company_number(self, uid, rows, base_number):
        """Rule R2: the company number to publish for charity `uid`.

        `base_number` is what the handler chose before this rule (the last non-blank
        number among the charity's rows).
          (a) If the charity's newest register row carries a company number, that
              number is used, whatever the base file says.
          (b) If the register row carries none, the base-file number is kept - UNLESS
              the register gives that very number to a different charity, in which
              case it is dropped (it belongs to the other charity).
        A charity with no register row is left alone, and nothing but the company
        number is touched: a blank register field never overrides anything, and
        register dates are not used here.
        """
        register_rows = [r for r in rows if is_register_row(r)]
        if not register_rows:
            return base_number
        newest = max(self.iteration_datetime(r.get('iteration', '')) or datetime.min
                     for r in register_rows)
        register_numbers = sorted({
            r['companyid'] for r in register_rows
            if r.get('companyid')
            and (self.iteration_datetime(r.get('iteration', '')) or datetime.min) == newest})
        if register_numbers:
            return register_numbers[-1]
        other_holders = self.register_number_holders().get(
            normalise_company_number(base_number), set()) - {uid}
        if base_number and other_holders:
            return ''
        return base_number


    def all_filters(self, row: dict) -> bool:
        # other filters?
        for fieldname, exclude_values in exclude_filters.items():
            if row.get(fieldname) in exclude_values:
                return False
        return True


    def map_date(self, datestr):
        if not datestr:
            return ''
        try:
            d = cached_strptime(datestr,'%d%b%Y')
        except:
            print('error with date',datestr)
        return _format_dmy(d)


    def find_names(self, row) -> list:
        ''' returns name keys which have non-null values'''
        # 
        return ['organisationname']


    def format_row(self,namefield,row) -> dict:
        '''format a row into Sub-Spine format, for given namefield'''
        new_row={}
            
        new_row["uid"] =  'GB-CHC-'+ row['charitynumber'].split('-')[0]  
        new_row["organisationname"] = row[namefield]
        new_row["normalisedname"] = ''
        new_row["companyid"] = row['companyid']   
        new_row["id_in_source"] = row['charitynumber']

        new_row["housenumber"] = row['housenumber']
        new_row["addressline1"] = row["addressline1"]
        new_row["addressline2"] = row["addressline2"]
        new_row["addressline3"] = row["addressline3"]
        new_row["addressline4"] = row["addressline4"]
        new_row["addressline5"] = row["addressline5"]
        new_row["city"] = row['city']
        new_row["postcode"] = row['postcode']
        new_row["source"] = 'ccew'
        new_row['source_register'] = 'Charity Commission for England and Wales'
        new_row["registerdate"] = self.map_date(row['registerdate'])
        new_row["removeddate"]  = self.map_date(row['removeddate'])
        new_row["primary_name"] = row["primary_name"].replace('other','0')
        new_row["primary_address"] = row["primary_address"].replace('other','0')
        new_row["cqc_reg"] = row["cqc_reg"]
        new_row["iteration"] = row['iteration']

        super().sort_address_fields(new_row)
        self.note_register_row(new_row)
        return new_row
        
    def iteration_datetime(self,d):
        if not d:
            return None
        try:
            if len(d)==4:
                iteration = cached_strptime(d, "%Y")
            else:
                iteration = cached_strptime(d, "%m/%Y")
        except ValueError:
            if d=='Other':
                iteration = datetime(2000, 1, 1)
            else:
                return None
        return iteration

    def find_primary_info(self, s):
        """
        Input: a set of tuples ending with (primary_flag, iteration),
               where iteration is a string like '03/2022'.
        Returns:
            - primary: the selected primary record (tuple without flag/iteration)
            - extra_rows: other non-empty rows that are not the primary
        Original (historic) ccew data had 'primary_flag' set to determine the details 
        for the spine. This needs to be superseded if there are more recent data for an org.
        """
        s = list(s)
        candidates = []
        data_width = max((len(item) - 2 for item in s), default=0)
        for item in s:
            *item_data, primary_flag, iteration_str = item
            item_data = tuple(item_data)
            if all(f in nulls for f in item_data):
                continue

            iteration = None
            if iteration_str:
                iteration = self.iteration_datetime(iteration_str)
                if not iteration:
                    print(f'Warning: invalid iteration tag "{iteration_str}" for details {item_data} - treating as oldest')
            if iteration is None:
                # blank or invalid iteration tag: treat as the oldest possible,
                # so any properly dated entry takes precedence
                iteration = datetime(1900, 1, 1)
            candidates.append((iteration, str(primary_flag) == '1', item_data))

        if candidates:
            latest_iteration = max(iteration for iteration, _, _ in candidates)
            latest_candidates = [
                candidate for candidate in candidates
                if candidate[0] == latest_iteration
            ]
            # At the newest iteration, retain the register's primary flag when
            # available. Equal candidates are resolved by their data, not set
            # iteration order.
            flagged_candidates = [
                data for _, is_primary, data in latest_candidates if is_primary
            ]
            primary_pool = flagged_candidates or [
                data for _, _, data in latest_candidates
            ]
            primary = min(primary_pool, key=stable_data_key)
        else:
            primary = tuple('' for _ in range(data_width))

        extra_rows = sorted(
            {data for _, _, data in candidates
             if data != primary and any(f not in nulls for f in data)},
            key=stable_data_key,
        )

        return primary, extra_rows


    def combine_org_details_per_source(self, rows):
        # rows is a list of csv dictionaries. Each item is one row from pre-processed data.
        # all rows share the same uid, however may not share the same id_in_source, 
        # which is what we want to condition our primary selection on if '-0' exists


        # ================ EMBEDDED FUNCTIONS ===========================

        # date selection uses handler.base.fix_dates_set (chronological sort)

        def newest_umbrella_is_active(umbrella_rows):
            """Return current status from the newest primary ``-0`` row.

            A blank removal date on the newest regulator snapshot means the
            charity is active.  Historical rows may still carry genuine
            removal dates from an earlier registration period; those values
            belong in supplementary history and must not mark the current
            umbrella record as removed.
            """
            def iteration_key(row):
                value = row.get('iteration', '')
                if not value:
                    return datetime.min
                return self.iteration_datetime(value) or datetime.min

            newest = max(iteration_key(row) for row in umbrella_rows)
            latest_rows = [
                row for row in umbrella_rows
                if iteration_key(row) == newest
            ]
            primary_rows = [
                row for row in latest_rows
                if str(row.get('primary_name', '')) == '1'
                or str(row.get('primary_address', '')) == '1'
            ]
            status_rows = primary_rows or latest_rows
            return all(not row.get('removeddate') for row in status_rows)

        def create_umbrella_rows(umbrella_rows, cqc_reg, company_id,
                                 current_active):
            # collect most recent data from umbrella_rows for subspine entry,
            # and create extra_csv_entries for any additional (previous) data.

            names = {(r['organisationname'], r['normalisedname'], '', r['iteration']) for r in umbrella_rows}
            addresses = {(r['fulladdress'],r['city'],r['postcode'],'', r['iteration']) for r in umbrella_rows}
            regdates = {r['registerdate'] for r in umbrella_rows}
            remdates = {r['removeddate'] for r in umbrella_rows}

            # take identifiers from the umbrella rows themselves (previously this
            # used the outer loop variable, i.e. whichever row happened to be last)
            base = umbrella_rows[0]
            new_sub_spine_row = sub_spine_entry_creator(
                {'uid' : base['uid'],
                "id_in_source" : base['id_in_source'],
                "companyid" : company_id,
                "source_register" : base['source_register'],
                "source" : base['source'],})
            if cqc_reg: new_sub_spine_row['cqc_reg'] = 1

            return generate_subspine_and_extras(
                new_sub_spine_row, names, addresses, regdates, remdates,
                force_active=current_active,
            )

        def generate_subspine_and_extras(new_sub_spine_row, names, addresses,
                                         regdates, remdates,
                                         force_active=False):

            primary_name, extra_names = self.find_primary_info(names)
            primary_address, extra_addresses = self.find_primary_info(addresses)
            primary_regdate, extra_regdates = fix_dates_set(regdates,0) 
            primary_remdate, extra_remdates = fix_dates_set(remdates,-1)
            if force_active and primary_remdate:
                # The current regulator row is active.  Keep every historical
                # removal value, including the value that ordinary "latest
                # removal" selection would have made primary, as an extra.
                extra_remdates = sorted(
                    set([primary_remdate] + list(extra_remdates)),
                    key=str,
                )
                primary_remdate = ''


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

            new_extra_rows = generate_extra_rows(extra_names,extra_addresses,extra_regdates,extra_remdates)
#            print(f'in generate_subspine_and_extras. {len(new_extra_rows)} rows created.')
            return new_sub_spine_row,new_extra_rows


        def generate_extra_rows(names,addresses,regdates,remdates):   

            new_extras_rows = []
            for name in names:
                new_extras_rows.append(
                    extra_csv_entry_creator({
                    "organisationname" : name[0],
                    "normalisedname" : name[1],
                    }))

            for address in addresses:
                new_extras_rows.append(
                    extra_csv_entry_creator({
                    "fulladdress" : address[0],
                    "city" : address[1],
                    "postcode" : address[2]
                    }))

            for date in regdates:
                new_extras_rows.append(
                    extra_csv_entry_creator({
                    "registerdate" : date,
                }))
            for date in remdates:
                new_extras_rows.append(
                    extra_csv_entry_creator({
                    "removeddate" : date
                }))
            #print(f'in generate_extra_rows. {len(new_extras_rows)} rows created.')
            return new_extras_rows



        def generate_extra_rows_umbrella(names, addresses, regdates, remdates):

            tuple_key = lambda value: tuple(
                '' if part is None else str(part) for part in value
            )
            names = sorted(set(names), key=tuple_key)
            addresses = sorted(set(addresses), key=tuple_key)
            regdates = sorted(set(regdates), key=str)
            remdates = sorted(set(remdates), key=str)

            new_extras_rows = []
            max_len = max(len(names), len(addresses), len(regdates), len(remdates), 1)

            for i in range(max_len):
                row = {}

                if i < len(names):
                    row["organisationname"] = names[i][0]
                    row["normalisedname"] = names[i][1]

                if i < len(addresses):
                    row["fulladdress"] = addresses[i][0]
                    row["city"] = addresses[i][1]
                    row["postcode"] = addresses[i][2]

                if i < len(regdates):
                    row["registerdate"] = regdates[i]

                if i < len(remdates):
                    row["removeddate"] = remdates[i]

                if row:
                    new_extras_rows.append(extra_csv_entry_creator(row))
            return new_extras_rows



        def extras_for_umbrella_org(non_primary_rows,primary_row):
            # takes a set of rows which share the same id_in_source and should be consolidated
            # as original code, keeping names and addressses together and removing duplicates
            names=set()
            addresses=set()
            regdates=set()
            remdates=set()
            pname = (primary_row['organisationname'],primary_row['normalisedname'])
            padd = (primary_row['fulladdress'],primary_row['city'],primary_row['postcode'] )
            preg = primary_row['registerdate']
            pdis = primary_row['removeddate']
            for r in non_primary_rows:
                n = (r['organisationname'],r['normalisedname'])#,r['primary_name'], r['iteration'])
                a = (r['fulladdress'],r['city'],r['postcode'] )#,r['primary_address'], r['iteration'])
                reg = r['registerdate']
                dis = r['removeddate']
                for var in [(n,names,pname),(a,addresses,padd),(reg,regdates,preg),(dis,remdates,pdis)]:
                    if var[0]: 
                        if not var[0] == var[2]:
                            var[1].add(var[0])

            return generate_extra_rows_umbrella(names,addresses,regdates,remdates)




        def merge_extra_rows(new_extra_rows, extra_rows, key_field="normalisedname"):
            '''shared implementation in handler/extra_rows.py; CCEW merges rows that share a normalisedname'''
            return _merge_extra_rows(new_extra_rows, extra_rows, key_field)

        def check_for_old_data(subspine:dict,datarows:list[dict]):
            '''Called if umbrella row AND removed: find datafields from datarows
            for address and dates if they're null in subspine row'''
            null_fields = []
            for field,value in subspine.items():
                if not value: null_fields.append(field)
            
            for field in null_fields:
                collection={}
                for row in datarows:
                    if row[field]:
                        collection[self.iteration_datetime(row['iteration'])]=row[field]
                if collection:
                    most_recent_data, _ = fix_dates_set(collection.keys(),-1) # most recent iteration
                    subspine[field] = collection[most_recent_data]
            #        print(f'added data {subspine[field]} to {field}')
            return subspine

        # ============ END OF EMBEDDED FUNCTIONS =======================================



        # set up defaults
        names = set()
        addresses = set()
        regdates = set()
        remdates = set()
        cqc_reg = False
        company_id = ''
        umbrella_charity_found=False
        charity_removed=False
        umbrella_id = ''
        new_extra_rows = []
        source_id_dict = {}
        uid = rows[0]['uid']
        source = rows[0]['source']
        source_register = rows[0]['source_register']


        # cycle through rows collecting the above information

        for r in rows:
            if r['companyid']: company_id = r['companyid']
            if r['removeddate']: charity_removed=True
            if r['id_in_source'].endswith('-0'): 
                umbrella_charity_found = True
                umbrella_id = r['id_in_source']
            if r['cqc_reg'] == '1': cqc_reg = True

            for field in self.tmp_fields: 
                if not field in r.keys(): r[field] = ''
            source_id_dict.setdefault(r['id_in_source'], []).append(r)

            n = (r['organisationname'],r['normalisedname'],r['primary_name'], r['iteration'])
            a = (r['fulladdress'],r['city'],r['postcode'],r['primary_address'], r['iteration'])
            reg = r['registerdate']
            dis = r['removeddate']

            for var in [(n,names),(a,addresses),(reg,regdates),(dis,remdates)]: 
                if var[0]: var[1].add(var[0])


        if rule_enabled('R2'):
            company_id = self.register_wins_company_number(uid, rows, company_id)

        if umbrella_charity_found: 
            # if there's an umbrella charity, we want to prioritise its name and details for the spine 
            umbrella_rows = source_id_dict[umbrella_id]
            umbrella_current_active = newest_umbrella_is_active(umbrella_rows)
            new_sub_spine_row, extra_rows = create_umbrella_rows(
                umbrella_rows, cqc_reg, company_id, umbrella_current_active
            )
            if charity_removed and not umbrella_current_active:
                # if it's been removed, we might only have its details from older data, which might not have the '-0' tag.
                # here we need to find the old data for new_sub_spine_row, as it might not be in the downloads 
                base_uid = umbrella_id.split('-0')[0]
                if base_uid in source_id_dict.keys():
                    new_sub_spine_row = check_for_old_data(new_sub_spine_row,source_id_dict[umbrella_id.split('-0')[0]])
            new_extra_rows = merge_extra_rows(new_extra_rows, extra_rows)
            #print(f'Extras from creating umbrella row = {len(new_extra_rows)}')
            for id,datarows in source_id_dict.items():
                if id == umbrella_id: continue
                extras_to_merge = extras_for_umbrella_org(datarows,new_sub_spine_row)
                new_extra_rows = merge_extra_rows(new_extra_rows, extras_to_merge)
#                print(f'Extras after umbrella row = {len(new_extra_rows)}')

        else:
            new_sub_spine_row = sub_spine_entry_creator(
                {'uid' : uid,
                "id_in_source" : uid,
                "companyid" : company_id,
                "source_register" : source_register,
                "source" : source,})
            if cqc_reg: new_sub_spine_row['cqc_reg'] = 1

            new_sub_spine_row, extra_rows = generate_subspine_and_extras(new_sub_spine_row,names,addresses,regdates,remdates)
            new_extra_rows = merge_extra_rows(new_extra_rows, extra_rows)

        for entry in new_extra_rows:
            entry['uid'] = uid
            entry['source'] = source
            entry['source_register'] = source_register

        if rule_enabled('R2'):
            # a removed charity's blank fields are refilled from its old rows above
            # (check_for_old_data); a company number the register rule dropped must
            # stay dropped
            new_sub_spine_row['companyid'] = company_id

        return new_sub_spine_row,new_extra_rows







'''

ccew data fields
[for public spine]
uid,charitynumber,organisationname,normalisedname,companyid,housenumber,addressline1,addressline2,addressline3,addressline4,addressline5,
city,localauthority,postcode,registerdate,removeddate,name_origin,address_origin,regdate_origin,remdate_origin,iteration,source,
cqc_reg 

uid,charitynumber,organisationname,normalisedname,companyid,housenumber,addressline1,addressline2,addressline3,addressline4,addressline5,
city,localauthority,postcode,registerdate,removeddate,name_origin,primary_name,address_origin,primary_address,regdate_origin,remdate_origin,iteration,source,cqc_reg

#cqc_reg = should be registered in CQC too

'''
