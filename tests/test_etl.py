"""Offline tests: no network, no reference downloads needed."""
import sqlite3

import pytest

from etl.db import init_db, upsert_events
from etl.events import EventError, event_id, make_event, toronto_to_utc
from etl.geo import is_toronto, normalize_street, parse_address
from etl.pipelines import ltb_orders, neighbourhood_profiles as np_
from measures.registry import REGISTRY, load_inputs
from measures import library  # noqa: F401


# ---------------------------------------------------------------- events
def test_event_id_is_deterministic():
    assert event_id("ltb_orders", "DOC-1") == event_id("ltb_orders", "DOC-1")
    assert event_id("ltb_orders", "DOC-1") != event_id("ltb_orders", "DOC-2")
    assert event_id("ltb_orders", "DOC-1") != event_id("other", "DOC-1")


def test_toronto_to_utc_handles_daylight_saving():
    assert toronto_to_utc("2026-01-15") == "2026-01-15T05:00:00Z"   # EST
    assert toronto_to_utc("2026-07-15") == "2026-07-15T04:00:00Z"   # EDT


def _ev(**kw):
    base = dict(source="s", source_key="k", anon_id="a", site_id="ward_01",
                event_time="2026-01-01T05:00:00Z", modality="m")
    return make_event(**{**base, **kw})


def test_payload_keys_must_be_one_lowercase_word():
    with pytest.raises(EventError):
        _ev(payload={"order_date": 1})


def test_coordinates_must_be_a_pair():
    with pytest.raises(EventError):
        _ev(geo_json={"longitude": -79.4, "latitude": None})


def test_upsert_is_idempotent():
    con = sqlite3.connect(":memory:")
    init_db(con)
    assert upsert_events(con, [_ev()]) == {"inserted": 1, "refreshed": 0}
    assert upsert_events(con, [_ev()]) == {"inserted": 0, "refreshed": 1}
    assert con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1


# ---------------------------------------------------------------- geo parsing
@pytest.mark.parametrize("raw,num,street,city,postal,unit", [
    ("1201-150 BELMONT DR, LONDON, ON N6J0A0", "150", "BELMONT DR", "LONDON", "N6J0A0", True),
    ("Main Floor-12 MARCOS BLVD, SCARBOROUGH, ON M1K0A0", "12", "MARCOS BLVD", "SCARBOROUGH", "M1K0A0", True),
    ("310-3000 EGLINTON AVE E, SCARBOROUGH, ON M1J0A0", "3000", "EGLINTON AVE E", "SCARBOROUGH", "M1J0A0", True),
    ("Upper Unit, 100 Pellatt Avenue, Northyork, ON, M9N0A0", "100", "PELLATT AVE", "NORTHYORK", "M9N0A0", True),
    ("900 Kennedy Road, Scarborough, Ontario, M1K 0A0", "900", "KENNEDY RD", "SCARBOROUGH", "M1K0A0", False),
])
def test_parse_address(raw, num, street, city, postal, unit):
    a = parse_address(raw)
    assert (a.number, a.street, a.city, a.postal, a.unit_present) == (num, street, city, postal, unit)


def test_parse_address_without_street_number():
    a = parse_address("Multiple Rental Units/Plusieurs unités de location")
    assert a.key is None and a.postal is None


def test_toronto_filter():
    assert is_toronto(parse_address("1-2 A ST, TORONTO, ON M5V1A1"))
    assert not is_toronto(parse_address("1-2 A ST, LONDON, ON N6J0A0"))


def test_street_normalization_matches_both_spellings():
    assert normalize_street("Eglinton Avenue East") == normalize_street("EGLINTON AVE E")


# ---------------------------------------------------------------- LTB pipeline
HEADER = [
    "File Number/Numéro de dossier", "Applications/Requêtes", "Application Type/Type de requête",
    "Rental Unit Address//Adresse du logement locatif", "Complex Address/Adresse du complexe",
    "Rental Unit Address/Adresse du logement locatif", "Landlord Name/Nom du locateur",
    "Landlord Agent Name/Nom du représentant du locateur", "Tenant Name/Nom du locataire",
    "Former Tenant Name/Nom de l’ancien locataire", "Sub-Tenant Name/Nom du sous-locataire",
    "Occupant Names/Nom de l’occupant", "Co-op Member Name/Nom du membre de la cooperative",
    "Co-op Name/Nom de la cooperative", "Document Type/Type de document",
    "Order Date/Date de l’ordonnance", "Document ID/Identifiant du document",
    "ContentDownload URL/URL de téléchargement du contenu",
]


def _row(doc, addr, apps="L1", name="JANE SECRETNAME"):
    return ["LTB-L-1-26", apps, "L", "", "", addr, "ACME LTD", "", name, "", "", "", "", "",
            "Order", "2026-03-12", doc, "=HYPERLINK(...)"]


def test_ltb_reader_never_reads_name_columns(tmp_path):
    import csv
    p = tmp_path / "ltb.csv"
    with open(p, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows([HEADER, _row("DOC-1", "5-10 KING ST W, TORONTO, ON M5H0A0")])
    rows = list(ltb_orders.read_rows(p))
    assert "JANE SECRETNAME" not in str(rows) and "ACME LTD" not in str(rows)
    assert rows[0]["address"].startswith("5-10 KING")


class StubResolver:
    def from_address(self, a):
        ok = a.street == "KING ST W"
        return {"street": a.street, "postal_prefix": a.postal_prefix,
                "neighbourhood_code": "077" if ok else None, "neighbourhood_name": None,
                "ward_code": "10" if ok else None, "ward_name": None,
                "ward_label": "ward_10" if ok else None, "longitude": None, "latitude": None,
                "resolution": "address_point" if ok else "postal_prefix"}


def test_ltb_transform_filters_and_maps():
    rows = [
        {"file_number": "F1", "applications": "L1;L2", "category": "L", "address": "5-10 KING ST W, TORONTO, ON M5H0A0",
         "address_alt": "", "address_complex": "", "doctype": "Order", "order_date": "2026-03-12", "document_id": "D1"},
        {"file_number": "F1", "applications": "L1", "category": "L", "address": "5-10 KING ST W, TORONTO, ON M5H0A0",
         "address_alt": "", "address_complex": "", "doctype": "Order", "order_date": "2026-03-12", "document_id": "D1"},
        {"file_number": "F2", "applications": "T2", "category": "T", "address": "1-2 A ST, OTTAWA, ON K1A0A1",
         "address_alt": "", "address_complex": "", "doctype": "Order", "order_date": "2026-03-12", "document_id": "D2"},
        {"file_number": "F3", "applications": "L2", "category": "L", "address": "9 NOWHERE RD, TORONTO, ON M4C1A1",
         "address_alt": "", "address_complex": "", "doctype": "Order", "order_date": "2026-03-12", "document_id": "D3"},
    ]
    events, stats = ltb_orders.transform(rows, StubResolver())
    assert stats["dropped_duplicate_document_id"] == 1
    assert stats["dropped_outside_toronto"] == 1
    assert [e["site_id"] for e in events] == ["ward_10", "toronto_unresolved"]
    e = events[0]
    assert e["text_input"] == "L1;L2"
    assert e["payload"]["nonpayment"] is True and e["payload"]["eviction"] is True
    assert e["payload"]["rentowed"] is True
    assert e["zone"] == "077" and events[1]["zone"] is None  # neighbourhood in zone, as for census
    assert e["event_time"] == "2026-03-12T04:00:00Z"
    assert "5-10" not in str(e)  # unit number never stored


# ---------------------------------------------------------------- census pipeline
def test_census_locates_repeated_labels_by_anchor():
    labels = ["Neighbourhood Name", "Total - Age groups of the population - 25%", "  65 years and over",
              "Something else", "  65 years and over"]
    labels += [f"filler {i}" for i in range(3)]
    # only check the seniors rule with a minimal VARIABLES set
    saved = dict(np_.VARIABLES)
    try:
        np_.VARIABLES.clear()
        np_.VARIABLES["seniors"] = saved["seniors"]
        assert np_.locate_rows(labels) == {"seniors": 2}
    finally:
        np_.VARIABLES.clear()
        np_.VARIABLES.update(saved)


def test_census_suppressed_markers():
    assert np_._number("...") == (None, True)
    assert np_._number("x") == (None, True)
    assert np_._number(12.5) == (12.5, False)


# ---------------------------------------------------------------- measures
def test_ltb_order_count_measure():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    init_db(con)
    evs = [_ev(source="ltb_orders", modality="ltb_order", source_key=str(i),
               payload={"applications": apps, "nonpayment": "L1" in apps})
           for i, apps in enumerate([["L1"], ["L2"], ["L1", "L2"]])]
    upsert_events(con, evs)
    m = REGISTRY["ltb_order_count"]
    rows = load_inputs(con, m, {"site_id": "ward_01"})
    assert m.calculator(rows, {}, {"applications": ["L1"]}).value == 2
    assert REGISTRY["ltb_nonpayment_share"].calculator(rows, {}, {}).value == round(2 / 3, 4)


def test_census_value_splits_neighbourhoods_across_wards(monkeypatch):
    import etl.geo
    monkeypatch.setattr(etl.geo, "neighbourhood_ward_weights",
                        lambda refresh=False: {"001": {"ward_01": 1.0},
                                               "002": {"ward_01": 0.25, "ward_02": 0.75}})
    rows = [{"zone": "001", "payload": {"renters": 100, "rentburden": 40.0}},
            {"zone": "002", "payload": {"renters": 400, "rentburden": 20.0}}]
    m = REGISTRY["census_value"]
    assert m.site_filter is False
    assert m.calculator(rows, {"site_id": "ward_01"}, {"field": "renters"}).value == 200  # 100 + 0.25*400
    assert m.calculator(rows, {"site_id": "ward_02"}, {"field": "renters"}).value == 300
    assert m.calculator(rows, {"site_id": None}, {"field": "renters"}).value == 500
    # renter-weighted: (40*100 + 20*100) / 200
    assert m.calculator(rows, {"site_id": "ward_01"}, {"field": "rentburden"}).value == 30.0


def test_zone_filter_in_load_inputs():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    init_db(con)
    upsert_events(con, [_ev(source="ltb_orders", modality="ltb_order", source_key=str(i), zone=z,
                            payload={"applications": ["L1"]}) for i, z in enumerate(["022", "022", "113"])])
    assert len(load_inputs(con, REGISTRY["ltb_order_count"], {"zone": "022"})) == 2


def test_spotcheck_sheet_keeps_checked_results(tmp_path, monkeypatch):
    """validate must not overwrite a sheet a person has filled in, and must return its path."""
    import etl.config
    from etl.validate import ltb_spotcheck_sheet
    monkeypatch.setattr(etl.config, "DATA_DIR", tmp_path)
    sheet = tmp_path / "spotcheck" / "ltb_address_spotcheck.csv"
    sheet.parent.mkdir()
    sheet.write_text("document_id,correct_building_Y_N\nDOC-1,Y\n", encoding="utf-8")
    con = sqlite3.connect(":memory:")
    init_db(con)
    geo = {"longitude": -79.4, "latitude": 43.7}
    upsert_events(con, [_ev(source="ltb_orders", source_key=str(i), geo_json=geo,
                            payload={"documentid": f"DOC-{i}"}) for i in range(20)])
    assert ltb_spotcheck_sheet(con, raw_paths=[]) == sheet
    assert "DOC-1,Y" in sheet.read_text(encoding="utf-8")


def _city_index(path, streets):
    """A minimal stand-in for data/reference/address_index.sqlite."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE addr (key TEXT, muni TEXT, ward_code TEXT, ward_name TEXT,"
                " street TEXT, lon REAL, lat REAL)")
    con.executemany("INSERT INTO addr (key, street) VALUES (?, ?)", [(f"1 {s}", s) for s in streets])
    con.commit()
    con.close()
    return path


def test_pii_scan_finds_names_inside_longer_values(tmp_path, monkeypatch):
    import etl.geo
    from etl.validate import pii_scan_ltb
    monkeypatch.setattr(etl.geo, "ADDRESS_INDEX", _city_index(tmp_path / "idx.sqlite", ["JOHN PERKINS BULL DR"]))
    raw = tmp_path / "ltb.csv"
    raw.write_text("Tenant Name,Landlord Name\nJANE DOE,JOHN PERKINS\n", encoding="utf-8")
    con = sqlite3.connect(":memory:")
    init_db(con)
    upsert_events(con, [
        _ev(source="ltb_orders", source_key="1", text_input="L1", geo_json={"street": "JOHN PERKINS BULL DR"}),
        _ev(source="ltb_orders", source_key="2", text_input="L1 for jane doe"),  # a leak inside text
    ])
    r = pii_scan_ltb(con, [raw])
    assert r["events_containing_a_name"] == 1
    assert r["events_where_a_place_name_equals_a_name"] == 1
    assert r["events_with_unexpected_text"] == 1  # "L1 for jane doe" is not an application code


def test_pii_scan_street_must_be_a_city_street(tmp_path, monkeypatch):
    """A name in a 'street' that is not a City street is a leak, not a coincidence;
    a short name or a lone surname in a non-place field is caught by the vocabulary check."""
    import etl.geo
    from etl.validate import pii_scan_ltb
    monkeypatch.setattr(etl.geo, "ADDRESS_INDEX", _city_index(tmp_path / "idx.sqlite", ["KING ST W"]))
    raw = tmp_path / "ltb.csv"
    raw.write_text("Tenant Name\nJANE DOE\n", encoding="utf-8")
    con = sqlite3.connect(":memory:")
    init_db(con)
    upsert_events(con, [
        _ev(source="ltb_orders", source_key="1", text_input="L1", geo_json={"street": "JANE DOE"}),
        _ev(source="ltb_orders", source_key="2", text_input="L1", payload={"doctype": "Li"}),
    ])
    r = pii_scan_ltb(con, [raw])
    assert r["events_containing_a_name"] == 1 and r["events_where_a_place_name_equals_a_name"] == 0
    assert r["events_with_unexpected_text"] == 1


def test_full_postal_code_scan_catches_every_spelling():
    from etl.validate import _full_postal_codes
    con = sqlite3.connect(":memory:")
    init_db(con)
    upsert_events(con, [
        _ev(source="ltb_orders", source_key="1", geo_json={"street": "KING ST W M5H-0A0"}),
        _ev(source="ltb_orders", source_key="2", text_input="101m5h0a0"),
        _ev(source="ltb_orders", source_key="3", geo_json={"postal_prefix": "M5H"}),
    ])
    assert _full_postal_codes(con, "ltb_orders") == 2


def test_report_samples_mask_unit_and_postal_code():
    from etl.samples import mask_address
    assert mask_address("101-10 SAMPLE DR, SCARBOROUGH, ON M1G0A0") == "[unit]-10 SAMPLE DR, SCARBOROUGH, ON M1G ***"
    assert mask_address("10 SAMPLE DR, TORONTO ON M1G 0A0") == "10 SAMPLE DR, TORONTO, ON M1G ***"
    # Units after or before the street, and lowercase / hyphenated postal codes.
    assert mask_address("10 SAMPLE ST UNIT 12, TORONTO, ON m1g0a0") == "[unit]-10 SAMPLE ST, TORONTO, ON M1G ***"
    assert mask_address("Upper Unit, 10 Sample Street, Toronto, ON, M1G-0A0") == "[unit]-10 SAMPLE ST, TORONTO, ON M1G ***"
    assert mask_address("not an address") == "[address withheld]"


@pytest.mark.parametrize("ltb, city", [
    ("BAMBURGH CIRCLE", "BAMBURGH CRCL"), ("BAMBURGH CIR", "BAMBURGH CRCL"),
    ("GREENBRAE CIRCUIT", "GREENBRAE CRCT"), ("MURRAY ROSS PKY", "MURRAY ROSS PKWY"),
    ("SAINT CLARENS AVE", "ST CLARENS AVE"), ("ST CLARENS AVENUE", "ST CLARENS AVE"),
    ("TABARD GATE", "TABARD GT"), ("LAKESHORE BLVD W", "LAKE SHORE BLVD W"),
    ("LAKESHORE DRIVE", "LAKE SHORE DR"), ("FOREST CREEK PTWAY", "FOREST CREEK PTWY"),
    ("BAY ST BAY ST", "BAY ST"),
])
def test_street_spellings_match_city_address_points(ltb, city):
    assert normalize_street(ltb) == normalize_street(city) == city


def test_multiunit_order_uses_complex_address():
    rows = [{"file_number": "F9", "applications": "L5", "category": "L",
             "address": "Multiple Rental Units/Plusieurs unités d'habitation", "address_alt": "Multiple Rental Units",
             "address_complex": "10 King Street West, Toronto, Ontario, M5H 0A0",
             "doctype": "Order", "order_date": "2026-03-12", "document_id": "D9"}]
    events, stats = ltb_orders.transform(rows, StubResolver())
    assert len(events) == 1 and stats["multiunit_order_building_address"] == 1
    assert events[0]["payload"]["multiunit"] is True and events[0]["site_id"] == "ward_10"


def test_census_percentages_use_matching_denominators(monkeypatch):
    import etl.geo
    monkeypatch.setattr(etl.geo, "neighbourhood_ward_weights", lambda refresh=False: {})
    rows = [{"zone": "001", "payload": {"renters": 100, "population": 1000, "lowincome": 10.0, "rentburden": 40.0}},
            {"zone": "002", "payload": {"renters": 300, "population": 1000, "lowincome": 30.0, "rentburden": 20.0}}]
    m = REGISTRY["census_value"]
    assert m.calculator(rows, {}, {"field": "lowincome"}).value == 20.0    # population-weighted
    assert m.calculator(rows, {}, {"field": "rentburden"}).value == 25.0   # renter-weighted


def test_parse_address_malformed_rows_never_keep_postal_code_or_unit():
    a = parse_address("3-4 - 95 TWENTY FIRST ST, Toronto, ON M8V0A0")
    assert (a.number, a.street, a.unit_present) == ("95", "TWENTY FIRST ST", True)
    b = parse_address("Toronto M5P0A0-101-20 Maxwell Ave Toronto M5P0A0, Toronto, ON M5P0A0")
    assert b.number == "20" and "M5P0A0" not in b.street and "101" not in b.street
    c = parse_address("12-34 THIRTY-SECOND ST, ETOBICOKE, ON M8W3H1")  # hyphenated street name survives
    assert (c.number, c.street) == ("34", "THIRTY-SECOND ST")


@pytest.mark.parametrize("raw, street", [
    ("10 KING ST W UNIT 12, TORONTO, ON M5H0A0", "KING ST W"),
    ("10 MAIN AVE APT 9, TORONTO, ON M4C1A1", "MAIN AVE"),
    ("10 KING ST #9 MCCORMACK ST, TORONTO, ON M6N1A1", "KING ST"),
    ("10 YONGE ST 3RD FLOOR, TORONTO, ON M5E1A1", "YONGE ST"),
    ("10 MANNING AVE 9, TORONTO, ON M6J0A0", "MANNING AVE"),
])
def test_unit_written_after_street_is_never_stored(raw, street):
    a = parse_address(raw)
    assert a.street == street and a.unit_present


@pytest.mark.parametrize("city, ltb", [
    ("QUEEN'S PARK CRES E", "QUEENS PARK CRES E"),   # City keeps the apostrophe
    ("ST JOHN'S RD", "ST JOHNS RD"),
    ("D'ARCY ST", "D ARCY ST"), ("D'ARCY ST", "DARCY ST"),
    ("O'CONNOR DR", "O CONNOR DR"),
])
def test_apostrophe_spellings_match(city, ltb):
    assert normalize_street(city) == normalize_street(ltb)


def test_lakeshore_ave_stays_one_word():
    assert normalize_street("LAKESHORE AVE") == "LAKESHORE AVE"   # Toronto Island street


def test_lone_letter_before_street_joins_house_number():
    a = parse_address("12 A NORWOOD RD, TORONTO, ON M4E0A0")
    assert (a.number, a.street) == ("12A", "NORWOOD RD")
    b = parse_address("12 D ARCY ST, TORONTO, ON M5T0A0")   # D'Arcy, not unit D
    assert (b.number, b.street) == ("12", "DARCY ST")


def test_ltb_drops_rows_outside_2026():
    rows = [{"file_number": "F1", "applications": "L1", "category": "L",
             "address": "5-10 KING ST W, TORONTO, ON M5H0A0", "address_alt": "", "address_complex": "",
             "doctype": "Order", "order_date": d, "document_id": f"D{i}"}
            for i, d in enumerate(["2025-12-31", "2026-01-02", "2027-01-04"])]
    events, stats = ltb_orders.transform(rows, StubResolver())
    assert len(events) == 1 and stats["dropped_outside_order_years"] == 2


def test_ltb_reader_removes_byte_order_mark_inside_cells(tmp_path):
    import csv
    p = tmp_path / "ltb.csv"
    row = _row("DOC-1", "5-10 KING ST W, TORONTO, ON M5H0A0")
    row[0] = "\ufeffLTB-L-1-26"
    with open(p, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows([HEADER, row])
    assert next(ltb_orders.read_rows(p))["file_number"] == "LTB-L-1-26"


def test_spotcheck_sheet_uses_building_address_for_multiunit_orders(tmp_path, monkeypatch):
    import csv
    import etl.config
    from etl.validate import ltb_spotcheck_sheet
    monkeypatch.setattr(etl.config, "DATA_DIR", tmp_path)
    p = tmp_path / "ltb.csv"
    row = _row("DOC-1", "Multiple Rental Units", apps="L5")
    row[3], row[4] = "Multiple Rental Units", "10 King Street West, Toronto, Ontario, M5H 0A0"
    with open(p, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows([HEADER, row])
    con = sqlite3.connect(":memory:")
    init_db(con)
    geo = {"longitude": -79.4, "latitude": 43.7, "ward_name": "W", "neighbourhood_code": "077",
           "neighbourhood_name": "N"}
    upsert_events(con, [_ev(source="ltb_orders", source_key="1", geo_json=geo, payload={"documentid": "DOC-1"})])
    sheet = ltb_spotcheck_sheet(con, raw_paths=[p])   # fewer than 20 placed orders: no crash
    with open(sheet, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["building_address"] == "10 KING ST W, TORONTO"


# ---------------------------------------------------------------- CKAN cache
class _FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        yield b"data"


def _resource(modified):
    return {"id": "r1", "url": "https://example.org/download/file.csv", "package_id": "p",
            "last_modified": modified}


def test_download_refetches_when_portal_copy_is_newer(tmp_path):
    import json
    from etl.ckan import CkanClient
    c = CkanClient("https://example.org")
    calls = []
    c.session.get = lambda *a, **k: calls.append(1) or _FakeResponse()
    path = c.download(_resource("2026-10-06"), dest_dir=tmp_path)
    assert c.download(_resource("2026-10-06"), dest_dir=tmp_path) == path and len(calls) == 1
    c.download(_resource("2026-12-01"), dest_dir=tmp_path)     # publisher replaced the file
    assert len(calls) == 2
    assert json.loads((tmp_path / "file.csv.meta.json").read_text())["last_modified"] == "2026-12-01"


def test_runs_offline_from_saved_listing_and_cache(tmp_path, monkeypatch):
    import requests
    import etl.ckan
    from etl.ckan import CkanClient
    monkeypatch.setattr(etl.ckan, "RAW_DIR", tmp_path)
    online = CkanClient("https://example.org")
    online.action = lambda *a, **k: {"resources": [_resource("2026-10-06")]}
    online.session.get = lambda *a, **k: _FakeResponse()
    path = online.download(online.package("pkg")["resources"][0], dest_dir=tmp_path)

    def down(*a, **k):
        raise requests.ConnectionError("no network")
    offline = CkanClient("https://example.org")
    offline.action = down
    offline.session.get = down
    res = offline.package("pkg")["resources"][0]
    assert offline.download(res, dest_dir=tmp_path) == path


# ---------------------------------------------------------------- Pod 1 decisions (2026-11-19)
def _ltb_row(doc, apps, doctype="Order", address="5-10 KING ST W, TORONTO, ON M5H0A0"):
    return {"file_number": "F" + doc, "applications": apps, "category": "L", "address": address,
            "address_alt": "", "address_complex": "", "doctype": doctype,
            "order_date": "2026-03-12", "document_id": doc}


def test_eviction_flag_excludes_l3_and_rentowed_excludes_l10():
    events, _ = ltb_orders.transform(
        [_ltb_row("D1", "L3"), _ltb_row("D2", "L10"), _ltb_row("D3", "L2;L9"), _ltb_row("D4", "L4")],
        StubResolver())
    flags = {e["payload"]["documentid"]: (e["payload"]["eviction"], e["payload"]["rentowed"]) for e in events}
    assert flags == {"D1": (False, False), "D2": (False, False), "D3": (True, True), "D4": (True, False)}


def test_rate_counts_first_decisions_and_skips_building_wide_orders():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    init_db(con)
    payloads = [
        {"applications": ["L1"], "eviction": True, "nonpayment": True, "doctype": "Order", "multiunit": False},
        {"applications": ["L1"], "eviction": True, "nonpayment": True, "doctype": "ExParte Order", "multiunit": False},
        {"applications": ["L1"], "eviction": True, "nonpayment": True, "doctype": "Review Order", "multiunit": False},
        {"applications": ["L2"], "eviction": True, "nonpayment": False, "doctype": "Amended Order", "multiunit": False},
        {"applications": ["L2"], "eviction": True, "nonpayment": False, "doctype": "Order", "multiunit": False},
        {"applications": ["L5"], "eviction": False, "nonpayment": False, "doctype": "Order", "multiunit": True},
        {"applications": ["T2"], "eviction": False, "nonpayment": False, "doctype": "Order", "multiunit": False},
    ]
    upsert_events(con, [_ev(source="ltb_orders", modality="ltb_order", source_key=str(i), payload=pl)
                        for i, pl in enumerate(payloads)])
    m = REGISTRY["ltb_order_count"]
    rows = load_inputs(con, m, {})
    count = lambda **kw: m.calculator(rows, {}, {**m.default_params, **kw}).value  # noqa: E731
    assert count() == 7
    assert count(**library.RATE_KINDS["eviction"]) == 3      # 2 first-decision L1 + 1 L2
    assert count(**library.RATE_KINDS["nonpayment"]) == 2    # review order not counted twice
    with pytest.raises(ValueError):
        library.orders_per_1000_renters(con, {}, kind="everything")


# ---------------------------------------------------------------- stale events and rate confidence
def test_full_run_removes_events_the_source_no_longer_has():
    from etl.db import remove_stale
    con = sqlite3.connect(":memory:")
    init_db(con)
    upsert_events(con, [_ev(source="ltb_orders", source_key=k) for k in ("A", "B", "C")])
    upsert_events(con, [_ev(source="other", source_key="A")])
    keep = [event_id("ltb_orders", "A"), event_id("ltb_orders", "C")]
    assert remove_stale(con, "ltb_orders", keep) == 1
    assert con.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3   # other source untouched
    with pytest.raises(ValueError):
        remove_stale(con, "ltb_orders", [])        # an empty batch never wipes a source


def test_poisson_range_and_low_confidence_flag():
    from measures.library import MIN_ORDERS, _poisson_95
    lo, hi = _poisson_95(100)
    assert 80 < lo < 82 and 121 < hi < 123        # exact 95% range for 100 is 81.4-121.6
    assert _poisson_95(0) == (0.0, 3.69)
    assert MIN_ORDERS == 50
