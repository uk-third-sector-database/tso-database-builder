"""Unit tests for the candidate-finding of pair rules R5-R8 (spine/pair_rules.py), on
small hand-made main records. The folding itself is tested in test_build_public_spine.py."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from spine import pair_rules
from spine.pair_rules import (
    classify_cic_to_cio, cic_cio_name_key, coop_clean_name, find_cic_to_cio_pairs,
    find_coop_name_pairs, find_cqc_corroborated_pairs, find_trustee_company_pairs,
    name_with_and_without_tail, take_snapshot)

REGISTERS = {'ccew': 'Charity Commission for England and Wales', 'ch': 'Companies House',
             'coops': 'Co-operatives UK', 'mutuals': 'Mutuals Public Register',
             'oscr': 'Scottish Charity Register'}


def org(uid, name, source, postcode='', normalisedname=None, removeddate='',
        registerdate='', is_cic='False', extras=(), absorbed=()):
    """A stand-in main record with the attributes take_snapshot() reads."""
    return SimpleNamespace(
        uid=uid, organisationname=name,
        normalisedname=name.upper() if normalisedname is None else normalisedname,
        postcode=postcode, registerdate=registerdate, removeddate=removeddate,
        source=source, source_register=REGISTERS[source.lower()], is_cic=is_cic,
        extras=[SimpleNamespace(uid=uid, postcode=p, removeddate=d,
                                source_register=REGISTERS[source.lower()])
                for p, d in extras],
        matched_orgs=[(SimpleNamespace(uid=u, is_cic='False'), mt) for u, mt in absorbed],
        sorted_matches=[])


def snapshot_of(*orgs, cqc=()):
    return take_snapshot(SimpleNamespace(_store={o.uid: o for o in orgs},
                                         cqc_number_pairs=list(cqc)))


class Reference:
    """Stand-in for pair_rules.ReferenceData."""
    def __init__(self, cio_companies=(), ever_cic=(), converted=(), cessation=None,
                 cio_registered=None, is_available=True):
        self.cio_company_uids = set(cio_companies)
        self.ever_cic_uids = set(ever_cic)
        self.converted_closed_uids = set(converted)
        self.cessation_dates = cessation or {}
        self.cio_registered = cio_registered or {}
        self._is_available = is_available

    def available(self):
        return self._is_available


def pairs(proposals):
    return [(p.survivor_uid, p.absorbed_uid) for p in proposals]


# ---- text helpers ----------------------------------------------------------

@pytest.mark.parametrize("raw, cleaned", [
    ("Littleton & Badsey Growers Limited", "LITTLETON AND BADSEY GROWERS"),
    ("Littleton and Badsey Growers Limited", "LITTLETON AND BADSEY GROWERS"),
    ("The Hambledon Village Shop Limited", "HAMBLEDON VILLAGE SHOP"),
    ("Dumfries & Galloway Day Centres' Consortium", "DUMFRIES AND GALLOWAY DAY CENTRES CONSORTIUM"),
    ("unrap community limited", "UNRAP COMMUNITY"),
    ("Something C.I.C.", "SOMETHING"),
    ("Theatre Works CIO", "THEATRE WORKS"),
])
def test_coop_clean_name(raw, cleaned):
    assert coop_clean_name(raw) == cleaned


def test_cic_cio_name_key_drops_the_legal_form_wording():
    assert cic_cio_name_key("CANAL ARTS CIC") == "CANAL ARTS"
    assert cic_cio_name_key("CANAL ARTS COMMUNITY INTEREST COMPANY") == "CANAL ARTS"
    assert cic_cio_name_key("THE CANAL ARTS LIMITED") == "CANAL ARTS"
    assert cic_cio_name_key("CANAL ARTS C I C") == "CANAL ARTS"


def test_name_tails():
    assert name_with_and_without_tail("QUINTIN HOGG TRUST") == {
        "QUINTIN HOGG TRUST", "QUINTIN HOGG"}
    # too little would be left
    assert name_with_and_without_tail("ABC TRUST") == {"ABC TRUST"}


# ---- R5 --------------------------------------------------------------------

def test_coop_twin_at_the_same_postcode_is_proposed():
    snap = snapshot_of(
        org('GB-COOP-R003969', 'Hambledon Village Shop Limited', 'coops', 'GU8 4HF'),
        org('GB-MPR-7122', 'The Hambledon Village Shop Limited', 'mutuals', 'gu8 4hf'))
    found = find_coop_name_pairs(snap)
    assert pairs(found) == [('GB-MPR-7122', 'GB-COOP-R003969')]
    assert found[0].match_type == 'name - coop'


def test_coop_rule_needs_same_postcode_no_existing_link_and_one_to_one():
    coop = org('GB-COOP-R1', 'Wrekin Farmers Limited', 'coops', 'TF6 5DY')
    twin = org('GB-MPR-1', 'Wrekin Farmers Limited', 'mutuals', 'TF6 5DY')
    # a different postcode
    assert find_coop_name_pairs(snapshot_of(
        coop, org('GB-MPR-1', 'Wrekin Farmers Limited', 'mutuals', 'TF1 1AA'))) == []
    # a blank postcode on both sides is not "the same postcode"
    assert find_coop_name_pairs(snapshot_of(
        org('GB-COOP-R1', 'Wrekin Farmers Limited', 'coops', ''),
        org('GB-MPR-1', 'Wrekin Farmers Limited', 'mutuals', ''))) == []
    # the co-op already holds another record: not standalone
    linked = org('GB-COOP-R1', 'Wrekin Farmers Limited', 'coops', 'TF6 5DY',
                 absorbed=[('GB-MPR-9', 'companyid - coop mutual')])
    assert find_coop_name_pairs(snapshot_of(linked, twin)) == []
    # two candidate records on the other side
    assert find_coop_name_pairs(snapshot_of(
        coop, twin, org('GB-CHC-5', 'Wrekin Farmers', 'ccew', 'TF6 5DY'))) == []
    # two co-ops for one record
    assert find_coop_name_pairs(snapshot_of(
        coop, twin, org('GB-COOP-R2', 'Wrekin Farmers Ltd', 'coops', 'TF6 5DY'))) == []
    # another co-op is not "another register"
    assert find_coop_name_pairs(snapshot_of(
        coop, org('GB-COOP-R2', 'Wrekin Farmers Ltd', 'coops', 'TF6 5DY'))) == []


def test_coop_named_in_another_records_association_row_is_not_standalone():
    coop = org('GB-COOP-R1', 'Wrekin Farmers Limited', 'coops', 'TF6 5DY')
    twin = org('GB-MPR-1', 'Wrekin Farmers Limited', 'mutuals', 'TF6 5DY')
    other = org('GB-CHC-9', 'Someone Else', 'ccew', 'ZZ1 1ZZ')
    other.sorted_matches = [SimpleNamespace(uid='', orgB_uid='GB-COOP-R1')]
    assert find_coop_name_pairs(snapshot_of(coop, twin, other)) == []


# ---- R6 --------------------------------------------------------------------

def test_trustee_company_is_proposed_under_its_charity():
    snap = snapshot_of(
        org('GB-CHC-1010404', 'QUINTIN HOGG TRUST', 'ccew', 'WC2A 3LH'),
        org('GB-COH-10281253', 'QUINTIN HOGG TRUSTEE COMPANY', 'CH', 'WC2A 3LH'))
    found = find_trustee_company_pairs(snap, Reference())
    assert pairs(found) == [('GB-CHC-1010404', 'GB-COH-10281253')]
    assert found[0].match_type == 'name - trustee company'


def test_trustee_company_matches_on_a_supplementary_postcode():
    snap = snapshot_of(
        org('GB-CHC-1', 'RAVENSWOOD FOUNDATION', 'ccew', 'HA7 4HB'),
        org('GB-COH-03007790', 'RAVENSWOOD TRUSTEES LIMITED', 'CH', 'N1 1AA',
            extras=[('HA7 4HB', '')]))
    assert pairs(find_trustee_company_pairs(snap, Reference())) == [
        ('GB-CHC-1', 'GB-COH-03007790')]


def test_trustee_company_rule_exclusions():
    charity = org('GB-CHC-1', 'RAVENSWOOD FOUNDATION', 'ccew', 'HA7 4HB')
    company = org('GB-COH-03007790', 'RAVENSWOOD TRUSTEES LIMITED', 'CH', 'HA7 4HB')
    # no shared postcode
    assert find_trustee_company_pairs(snapshot_of(
        charity, org('GB-COH-03007790', 'RAVENSWOOD TRUSTEES LIMITED', 'CH', 'N1 1AA')),
        Reference()) == []
    # the company pairs with two charities: neither is proposed
    second = org('GB-CHC-2', 'RAVENSWOOD', 'ccew', 'HA7 4HB')
    assert find_trustee_company_pairs(snapshot_of(charity, second, company),
                                      Reference()) == []
    # no TRUSTEE in the company name
    assert find_trustee_company_pairs(snapshot_of(
        charity, org('GB-COH-03007790', 'RAVENSWOOD FOUNDATION LIMITED', 'CH', 'HA7 4HB')),
        Reference()) == []
    # Companies House types the company as a CIO
    assert find_trustee_company_pairs(
        snapshot_of(charity, company),
        Reference(cio_companies={'GB-COH-03007790'})) == []
    # society and CE numbers are not ordinary companies
    for number in ('IP12345R', 'CE012345'):
        assert find_trustee_company_pairs(snapshot_of(
            charity, org(f'GB-COH-{number}', 'RAVENSWOOD TRUSTEES LIMITED', 'CH', 'HA7 4HB')),
            Reference()) == []
    # reference files unavailable (and allowed to be): rule skipped
    assert find_trustee_company_pairs(snapshot_of(charity, company),
                                      Reference(is_available=False)) == []


# ---- R7 --------------------------------------------------------------------

def test_cqc_pair_needs_a_shared_postcode_or_the_same_name():
    charity = org('GB-CHC-700', 'HARBOUR CARE', 'ccew', 'PL1 1AA')
    cqc = [('GB-CQC-1-7', 'Harbour Care Homes', '7000000', '700')]   # 7 digits: padded
    same_postcode = org('GB-COH-07000000', 'HARBOUR RESIDENTIAL LIMITED', 'CH', 'PL1 1AA')
    found = find_cqc_corroborated_pairs(snapshot_of(charity, same_postcode, cqc=cqc),
                                        Reference())
    assert pairs(found) == [('GB-CHC-700', 'GB-COH-07000000')]
    assert found[0].match_type == 'charity and company numbers - cqc'

    same_name = org('GB-COH-07000000', 'THE HARBOUR CARE LIMITED', 'CH', 'EX1 1EX')
    assert pairs(find_cqc_corroborated_pairs(
        snapshot_of(charity, same_name, cqc=cqc), Reference())) == [
            ('GB-CHC-700', 'GB-COH-07000000')]

    neither = org('GB-COH-07000000', 'HARBOUR RESIDENTIAL LIMITED', 'CH', 'EX1 1EX')
    assert find_cqc_corroborated_pairs(snapshot_of(charity, neither, cqc=cqc),
                                       Reference()) == []


def test_cqc_pair_not_proposed_when_the_charity_already_holds_a_company():
    charity = org('GB-CHC-700', 'HARBOUR CARE', 'ccew', 'PL1 1AA',
                  absorbed=[('GB-COH-01111111', 'companyid - id_in_source')])
    company = org('GB-COH-07000000', 'HARBOUR RESIDENTIAL LIMITED', 'CH', 'PL1 1AA')
    cqc = [('GB-CQC-1-7', 'Harbour Care Homes', '07000000', '700')]
    assert find_cqc_corroborated_pairs(snapshot_of(charity, company, cqc=cqc),
                                       Reference()) == []
    # a CE-numbered CIO record held by the charity does not count as a company
    charity_cio = org('GB-CHC-700', 'HARBOUR CARE', 'ccew', 'PL1 1AA',
                      absorbed=[('GB-COH-CE012345', 'ftc')])
    assert pairs(find_cqc_corroborated_pairs(
        snapshot_of(charity_cio, company, cqc=cqc), Reference())) == [
            ('GB-CHC-700', 'GB-COH-07000000')]


def test_cqc_pair_follows_scottish_numbers_and_ignores_already_joined_pairs():
    charity = org('GB-SC-SC012345', 'HARBOUR CARE', 'oscr', 'G1 1AA')
    company = org('GB-COH-SC700000', 'HARBOUR RESIDENTIAL LIMITED', 'CH', 'G1 1AA')
    cqc = [('GB-CQC-1-8', 'Harbour', 'SC700000', 'sc012345')]
    assert pairs(find_cqc_corroborated_pairs(
        snapshot_of(charity, company, cqc=cqc), Reference())) == [
            ('GB-SC-SC012345', 'GB-COH-SC700000')]
    joined = org('GB-SC-SC012345', 'HARBOUR CARE', 'oscr', 'G1 1AA',
                 absorbed=[('GB-COH-SC700000', 'companyid - id_in_source')])
    assert find_cqc_corroborated_pairs(snapshot_of(joined, cqc=cqc), Reference()) == []


# ---- R8 --------------------------------------------------------------------

@pytest.mark.parametrize("same_name, days, same_postcode, converted, tier", [
    (True, 0, False, False, 'T1'),
    (True, -31, False, False, 'T2'),
    (True, 31, False, False, 'T2'),
    (True, 32, True, True, 'T5'),
    (False, 0, True, True, 'T3'),
    (False, 0, True, False, 'T3b'),
    (False, 0, False, True, None),
    (False, 1, True, True, None),
    (True, None, True, True, 'N'),
    (False, None, True, True, None),
])
def test_cic_to_cio_tiers(same_name, days, same_postcode, converted, tier):
    assert classify_cic_to_cio(same_name, days, same_postcode, converted) == tier


def _cio_reference(**kwargs):
    kwargs.setdefault('cio_registered', {'GB-CHC-800': datetime(2020, 3, 1)})
    return Reference(**kwargs)


def test_cic_to_cio_same_name_same_day():
    snap = snapshot_of(
        org('GB-CHC-800', 'CANAL ARTS', 'ccew', 'B1 1BB'),
        org('GB-COH-08000000', 'CANAL ARTS CIC', 'CH', 'B9 9ZZ', removeddate='01/03/2020',
            is_cic='True'))
    found = find_cic_to_cio_pairs(snap, _cio_reference())
    assert pairs(found) == [('GB-CHC-800', 'GB-COH-08000000')]
    assert found[0].match_type == 'cic converted to cio'
    assert 'tier T1' in found[0].detail


def test_cic_to_cio_uses_supplementary_and_api_removal_dates():
    charity = org('GB-CHC-800', 'CANAL ARTS', 'ccew', 'B1 1BB')
    # main removal date far away, but an own supplementary row has a close one
    by_extra = org('GB-COH-08000000', 'CANAL ARTS CIC', 'CH', removeddate='01/01/2015',
                   extras=[('', '20/02/2020')])
    found = find_cic_to_cio_pairs(snapshot_of(charity, by_extra), _cio_reference())
    assert 'tier T2' in found[0].detail
    # no removal date in the build at all, but the API refresh has the cessation date
    by_api = org('GB-COH-08000000', 'CANAL ARTS CIC', 'CH')
    found = find_cic_to_cio_pairs(
        snapshot_of(charity, by_api),
        _cio_reference(cessation={'GB-COH-08000000': {datetime(2020, 3, 1)}}))
    assert 'tier T1' in found[0].detail


def test_cic_to_cio_renamed_conversion_needs_converted_closed_same_day_same_postcode():
    charity = org('GB-CHC-800', 'CANAL ARTS', 'ccew', 'B1 1BB')
    company = org('GB-COH-08000000', 'TOWPATH PROJECTS CIC', 'CH', 'B1 1BB',
                  removeddate='01/03/2020')
    converted = _cio_reference(converted={'GB-COH-08000000'})
    assert pairs(find_cic_to_cio_pairs(snapshot_of(charity, company), converted)) == [
        ('GB-CHC-800', 'GB-COH-08000000')]
    # not marked converted-closed: tier T3b, which is not applied
    assert find_cic_to_cio_pairs(snapshot_of(charity, company), _cio_reference()) == []
    # a day apart: nothing
    off_by_one = org('GB-COH-08000000', 'TOWPATH PROJECTS CIC', 'CH', 'B1 1BB',
                     removeddate='02/03/2020')
    assert find_cic_to_cio_pairs(snapshot_of(charity, off_by_one), converted) == []


def test_cic_to_cio_same_name_pairs_must_be_one_to_one_over_every_tier():
    charity = org('GB-CHC-800', 'CANAL ARTS', 'ccew', 'B1 1BB')
    same_day = org('GB-COH-08000000', 'CANAL ARTS CIC', 'CH', removeddate='01/03/2020')
    # a second, still-live CIC of the same name (tier N) breaks one-to-one
    live_twin = org('GB-COH-08000001', 'CANAL ARTS COMMUNITY INTEREST COMPANY', 'CH')
    assert find_cic_to_cio_pairs(snapshot_of(charity, same_day, live_twin),
                                 _cio_reference()) == []
    # a second CIO of the same name registered years later (tier T5) does too
    later = org('GB-CHC-801', 'CANAL ARTS', 'ccew', 'B2 2BB')
    reference = _cio_reference(cio_registered={'GB-CHC-800': datetime(2020, 3, 1),
                                               'GB-CHC-801': datetime(2024, 1, 1)})
    assert find_cic_to_cio_pairs(snapshot_of(charity, later, same_day), reference) == []


def test_cic_to_cio_exclusions():
    same_day = org('GB-COH-08000000', 'CANAL ARTS CIC', 'CH', removeddate='01/03/2020')
    charity = org('GB-CHC-800', 'CANAL ARTS', 'ccew', 'B1 1BB')
    # the charity is not a CIO on the Commission's register
    assert find_cic_to_cio_pairs(snapshot_of(charity, same_day),
                                 _cio_reference(cio_registered={})) == []
    # the company was never a CIC and is not converted-closed
    plain = org('GB-COH-08000000', 'CANAL ARTS LIMITED', 'CH', removeddate='01/03/2020')
    assert find_cic_to_cio_pairs(snapshot_of(charity, plain), _cio_reference()) == []
    # ... but an "ever CIC" flag from the Companies House history brings it in
    assert pairs(find_cic_to_cio_pairs(
        snapshot_of(charity, plain),
        _cio_reference(ever_cic={'GB-COH-08000000'}))) == [('GB-CHC-800', 'GB-COH-08000000')]
    # a Scottish charity is outside this rule
    scottish = org('GB-SC-SC000800', 'CANAL ARTS', 'oscr', 'B1 1BB')
    assert find_cic_to_cio_pairs(snapshot_of(scottish, same_day), _cio_reference()) == []


# ---- reference files -------------------------------------------------------

def test_newest_reference_files_are_chosen(tmp_path):
    (tmp_path / 'ccew').mkdir()
    (tmp_path / 'CompaniesHouse').mkdir()
    for name in ('ccew-publicextract.jan2026.csv', 'ccew-publicextract.jul2026.csv',
                 'ccew-publicextract.dec2025.csv'):
        (tmp_path / 'ccew' / name).write_text('x')
    for name in ('ch_adv_scrape_api_refresh_2026-07-18.csv',
                 'ch_adv_scrape_api_refresh_2026-01-02.csv'):
        (tmp_path / 'CompaniesHouse' / name).write_text('x')
    paths = pair_rules.ReferenceData(str(tmp_path)).paths()
    assert paths['Charity Commission register extract'].endswith('jul2026.csv')
    assert paths['Companies House API refresh'].endswith('2026-07-18.csv')


def test_missing_reference_files_raise_unless_allowed(tmp_path):
    with pytest.raises(RuntimeError, match='reference file'):
        pair_rules.ReferenceData(str(tmp_path)).available()
    assert pair_rules.ReferenceData(str(tmp_path), allow_missing=True).available() is False
