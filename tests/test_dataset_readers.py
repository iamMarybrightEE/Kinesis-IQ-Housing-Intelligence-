"""Focused ingestion tests for the phase-2 readers (RentSafeTO, 311, shelter, demolitions)
and for the shared rate formula. Offline: synthetic rows, a stub geocoder, no downloads."""
import sqlite3

import pytest

from etl.db import init_db, upsert_events
from etl.geo import ADDRESS_INDEX, NBHD_WARD_WEIGHTS
from etl.events import validate_event
from etl.pipelines import rental_demolition, rentsafeto_evaluations, shelter_occupancy, sr311_tenant
from measures import library  # noqa: F401
from measures.indicators import INDICATORS, compute
from measures.library import rate_per
from measures.registry import REGISTRY


class StubResolver:
    """KING ST W resolves to an address point; anything else is unresolved."""

    def from_address(self, a):
        ok = a.street == "KING ST W"
        return {"street": a.street if ok else None, "postal_prefix": a.postal_prefix,
                "neighbourhood_code": "077" if ok else None, "neighbourhood_name": None,
                "ward_code": "10" if ok else None, "ward_name": None, "ward_label": "ward_10" if ok else None,
                "longitude": -79.38 if ok else None, "latitude": 43.65 if ok else None,
                "resolution": "address_point" if ok else "unresolved"}

    def from_point(self, lon, lat):
        return {"longitude": lon, "latitude": lat, "ward_code": "04", "ward_label": "ward_04",
                "neighbourhood_code": "085"}


def _rs(rsn, addr, date="2025-03-04", **kw):
    return {"RSN": rsn, "SITE ADDRESS": addr, "EVALUATION COMPLETED ON": date,
            "CURRENT BUILDING EVAL SCORE": "71", "CONFIRMED UNITS": "120", "CONFIRMED STOREYS": "14",
            "YEAR BUILT": "1968", "PROPERTY TYPE": "PRIVATE ", "LONGITUDE": "", "LATITUDE": "", **kw}


# ------------------------------------------------------------------ RentSafeTO
def test_rentsafeto_maps_and_resolves_offline():
    ev, st = rentsafeto_evaluations.transform([
        _rs("100", "10 KING ST W"),
        _rs("200", "5 NOWHERE AVE", LONGITUDE="-79.45", LATITUDE="43.66"),   # falls back to publisher point
        _rs("300", "6 NOWHERE AVE"),                                         # no point at all
        _rs("", "7 KING ST W"),                                              # no RSN: dropped
    ], StubResolver())
    assert st["rows_read"] == 4 and st["dropped_no_rsn_or_date"] == 1 and st["events_built"] == 3
    a, b, c = ev
    assert a["site_id"] == "ward_10" and a["zone"] == "077" and a["payload"]["score"] == 71
    assert a["payload"]["propertytype"] == "private" and a["event_time"] == "2025-03-04T05:00:00Z"
    assert b["geo_json"]["resolution"] == "publisher_point" and b["site_id"] == "ward_04"
    assert c["site_id"] == "toronto_unresolved" and c["geo_json"]["longitude"] is None
    for e in ev:  # coordinates only ever as a pair
        assert (e["geo_json"].get("longitude") is None) == (e["geo_json"].get("latitude") is None)
        validate_event(e)


def test_rentsafeto_ids_are_deterministic_per_evaluation():
    one, _ = rentsafeto_evaluations.transform([_rs("100", "10 KING ST W")], StubResolver())
    two, _ = rentsafeto_evaluations.transform([_rs("100", "10 KING ST W")], StubResolver())
    later, _ = rentsafeto_evaluations.transform([_rs("100", "10 KING ST W", date="2026-01-09")], StubResolver())
    assert one[0]["event_id"] == two[0]["event_id"] != later[0]["event_id"]
    assert one[0]["anon_id"] == later[0]["anon_id"]   # same building, new evaluation


# ------------------------------------------------------------------ 311
def _sr(created="2026-02-01 10:00:00.0000000", kind="Property Standards and Maintenance Violations", ward="Etobicoke North (1)"):
    return {"Creation Date": created, "Status": "Completed", "First 3 Chars of Postal Code": "m9v",
            "Ward": ward, "Service Request Type": kind, "Intersection Street 1": "", "Intersection Street 2": ""}


def test_311_identical_rows_get_distinct_stable_ids():
    rows = [_sr(), _sr(), _sr(ward="Unknown")]
    ev, st = sr311_tenant.transform(rows)
    again, _ = sr311_tenant.transform(rows)
    assert [e["event_id"] for e in ev] == [e["event_id"] for e in again]
    assert len({e["event_id"] for e in ev}) == 3
    assert st["no_ward"] == 1 and ev[2]["site_id"] == "toronto_unresolved"
    assert ev[0]["geo_json"]["postal_prefix"] == "M9V" and ev[0]["event_time"] == "2026-02-01T15:00:00Z"
    assert "longitude" not in ev[0]["geo_json"]   # 311 has no address: no coordinates invented


# ------------------------------------------------------------------ shelter
def test_shelter_rate_is_sum_over_sum_and_invalid_rows_are_counted():
    base = {"OCCUPANCY_DATE": "2026-03-01", "SECTOR": "Men", "CAPACITY_TYPE": "Bed Based Capacity",
            "PROGRAM_AREA": "Base Shelter"}
    ev, st = shelter_occupancy.transform([
        {**base, "OCCUPIED_BEDS": "9", "CAPACITY_ACTUAL_BED": "10"},
        {**base, "OCCUPIED_BEDS": "1", "CAPACITY_ACTUAL_BED": "10"},
        {**base, "OCCUPIED_BEDS": "", "CAPACITY_ACTUAL_BED": "10"},
    ])
    p = ev[0]["payload"]
    assert p["rate"] == 0.5 and p["programs"] == 2 and p["invalid"] == 1   # not mean(0.9, 0.1) by luck
    assert st["program_rows_invalid"] == 1 and ev[0]["site_id"] == "toronto" and ev[0]["geo_json"] is None


# ------------------------------------------------------------------ demolitions
def test_demolition_keeps_the_first_council_approval():
    later = {"RH File Number": "20 1 RH", "City Council Approval Date": "2024-05-01", "(Post 2018) Ward": "20",
             "Total Rental Homes for Demolition": "1,033", "Affordable Rental Homes for Demolition": "10",
             "Total Rental Homes Replaced": "33", "Type": "Demolition"}
    first = {**later, "City Council Approval Date": "2023-02-07"}
    bad_ward = {**later, "RH File Number": "21 2 RH", "(Post 2018) Ward": "44"}
    ev, st = rental_demolition.transform([later, first, bad_ward])
    assert st["dropped_repeat_file_kept_first_approval"] == 1 and len(ev) == 2
    assert ev[0]["event_time"].startswith("2023-02-07") and ev[0]["site_id"] == "ward_20"
    assert ev[0]["payload"]["demolished"] == 1033   # "1,033" read with its thousands comma
    assert ev[1]["site_id"] == "toronto_unresolved"


# ------------------------------------------------------------------ shared rate formula
def test_rate_per_is_the_one_formula_with_a_range():
    r = rate_per(25, 1000, 100)
    assert r.value == 2.5 and r.diagnostics["range_95"][0] < 2.5 < r.diagnostics["range_95"][1]
    assert rate_per(3, 0, 100).value is None


def test_orders_per_100_units_measure_uses_the_order_filters():
    m = REGISTRY["ltb_orders_per_100_units"]
    orders = [{"payload": {"applications": ["L1"], "eviction": True, "doctype": "Order", "multiunit": False}},
              {"payload": {"applications": ["T2"], "eviction": False, "doctype": "Order", "multiunit": False}}]
    r = m.calculator(orders, {}, {**m.default_params, "flag": "eviction", "units": 50})
    assert r.value == 2.0 and r.diagnostics["orders"] == 1 and r.diagnostics["units"] == 50
    assert m.calculator(orders, {}, {**m.default_params}).value is None   # no units, no rate


@pytest.mark.skipif(not (NBHD_WARD_WEIGHTS.exists() or ADDRESS_INDEX.exists()),
                    reason="needs the address index from `python -m etl.run geo-setup`")
def test_service_request_rate_indicator(tmp_path):
    con = sqlite3.connect(tmp_path / "t.sqlite")
    con.row_factory = sqlite3.Row
    init_db(con)
    ev, _ = sr311_tenant.transform([_sr(created=f"2026-02-0{i} 10:00:00.0000000") for i in range(1, 5)])
    from etl.pipelines import neighbourhood_profiles  # noqa: F401  (census events come from fixtures below)
    from etl.events import make_event
    census = make_event(source="neighbourhood_profiles", source_key="001", anon_id="x", site_id="ward_01",
                        zone="001", event_time="2021-05-11T04:00:00Z", modality="census_profile",
                        text_input="n", payload={"renters": 2000}, geo_json=None)
    upsert_events(con, ev + [census])
    assert "service_request_rate" in INDICATORS
    r = compute(con, "service_request_rate", {"site_id": "ward_01"})
    assert r.diagnostics["requests"] == 4
    if r.diagnostics["renters"]:   # census_value may split neighbourhoods by address weights
        assert r.value == round(4 / r.diagnostics["renters"] * 1000, 2)


def test_detail_share_not_in_gives_the_remainder_so_the_ui_never_subtracts():
    m = REGISTRY["ltb_detail_share"]
    rows = [{"payload": {"outcome": o, "applications": ["L1"], "multiunit": False, "weight": 1, "parsed": True}}
            for o in ["eviction", "eviction", "paymentplan", "dismissed", "withdrawn"]]
    p = {**m.default_params, "field": "outcome", "applications": ["L1"]}
    named = sum(m.calculator(rows, {}, {**p, "value": v}).value for v in ["eviction", "paymentplan"])
    rest = m.calculator(rows, {}, {**p, "not_in": ["eviction", "paymentplan"]}).value
    assert rest == 0.4 and round(named + rest, 4) == 1.0
