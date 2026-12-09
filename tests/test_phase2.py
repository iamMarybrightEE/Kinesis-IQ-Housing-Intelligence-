"""Offline tests for phase 2: PDF parser, periods, PDF measures, indicators, context readers.

No network and no downloaded data: order text below is synthetic (no real names)."""
import sqlite3

import pytest

from etl.db import init_db, upsert_events
from etl.events import make_event
from etl.pipelines import ltb_order_details as det
from etl.pipelines import rental_demolition, shelter_occupancy, sr311_tenant
from measures import library  # noqa: F401
from measures.registry import REGISTRY
from measures.series import periods

L1_EVICTION = """Order under Section 69
File Number: LTB-L-000001-26
A Landlord applied for an order to terminate the tenancy and evict the Tenant because the Tenant
did not pay the rent that the Tenant owes.
This application was heard by videoconference on March 10, 2026.
Only the Landlord's Agent attended the hearing.
As of 10:49 a.m., the Tenant was not present or represented at the hearing.
Determinations:
1. The lawful rent is therefore $1,303.04. It is due on the 1st day of each month.
2. The rent arrears owing to March 31, 2026 are $8,015.23.
It is ordered that:
1. The tenancy between the Landlord and the Tenant is terminated unless the Tenant voids this order.
"""

CONDITIONS = """A Landlord applied for an order to terminate the tenancy because the Tenant substantially
interfered with the reasonable enjoyment of the residential complex.
This application was heard by videoconference on May 1, 2026. The Landlord and the Tenant attended the hearing.
It is ordered that:
1. The tenancy between the Landlord and the Tenant continues if the Tenant meets the conditions set out below.
"""

AGI = """Monterey Inc. applied for an order permitting the rent charged to be increased by more than the guideline.
A Case Management Hearing took place by videoconference on February 10, 2026.
It is ordered that:
1. The Landlord may increase the rents charged by 8.50% for the units set out in Schedule 1.
File Number: LTB-L-990003-24
Schedule 1 - Units affected by this Order:
815 Example Road, Scarborough, Ontario, M1K 9Z7
101
103
201
B1
File Number: LTB-L-990003-24
Order Page 5 of 6
Schedule 2 - Tenants who are Affected by this Order:
Doe, Jane
"""

DENIED_SET_ASIDE = """This order was issued without a hearing being held.
It is ordered that:
1. The motion to set aside Order LTB-L-990004-26, issued on January 30, 2026, is denied.
"""


def test_parser_reads_l1_eviction():
    r = det.parse(L1_EVICTION, ["L1"])
    assert r["outcome"] == "eviction" and r["voidable"] is True
    assert r["arrears"] == 8015.23 and r["rent"] == 1303.04
    assert r["hearing"] == "video" and r["tenantpresent"] is False
    assert r["grounds"] == ["nonpayment"]


def test_parser_conditions_and_grounds():
    r = det.parse(CONDITIONS, ["L2"])
    assert r["outcome"] == "conditions"
    assert "interference" in r["grounds"] and r["tenantpresent"] is True


def test_parser_counts_units_without_storing_them():
    r = det.parse(AGI, ["L5"])
    assert r["units"] == 4 and r["agi"] == 8.5 and r["outcome"] == "rentincrease"
    # only numbers, booleans, lists of category words and the parser tag come out
    for k, v in r.items():
        assert isinstance(v, (int, float, bool, list, type(None))) or k in ("hearing", "outcome", "parser")
    assert set(r["grounds"]) <= set(det.GROUNDS) and r["outcome"] in det.OUTCOMES


def test_denied_set_aside_is_not_set_aside():
    assert det.parse(DENIED_SET_ASIDE, ["L4"])["outcome"] == "review"


def test_money_with_comma_decimal():
    assert det._money("1,330,40") == 1330.40
    assert det._money("8,015.23") == 8015.23


def test_periods_are_complete_and_local():
    ps = periods("2026-01-01", "2026-04-01", "month")
    assert [p["label"] for p in ps] == ["2026-01", "2026-02", "2026-03"]
    assert ps[0]["start"] == "2026-01-01T05:00:00Z"
    wk = periods("2026-01-01", "2026-01-20", "week")   # Jan 1 is a Thursday: first full week starts Jan 5
    assert wk[0]["local_start"] == "2026-01-05" and len(wk) == 2


def _detail(doc, weight, **payload):
    return {"payload": {"documentid": doc, "applications": ["L1"], "multiunit": False, "parsed": True,
                        "weight": weight, **payload}}


def test_detail_share_is_weighted():
    rows = [_detail("a", 1.0, tenantpresent=False), _detail("b", 3.0, tenantpresent=True)]
    r = REGISTRY["ltb_detail_share"].calculator(rows, {}, {**REGISTRY["ltb_detail_share"].default_params,
                                                           "field": "tenantpresent", "value": False})
    assert r.value == 0.25 and r.diagnostics["pdfs_used"] == 2


def test_units_affected_sums_schedule_counts():
    rows = [{"payload": {"multiunit": True, "parsed": True, "units": 28, "agi": 8.5, "applications": ["L5"]}},
            {"payload": {"multiunit": True, "parsed": True, "units": None, "applications": ["L5"]}}]
    r = REGISTRY["ltb_units_affected"].calculator(rows, {}, {"applications": ["L5"]})
    assert r.value == 28 and r.diagnostics["orders_schedule_unread"] == 1


def test_context_readers_map_to_schema():
    ev, st = sr311_tenant.transform([{"Creation Date": "2026-01-01 00:21:51.0000000", "Status": "Completed",
                                      "First 3 Chars of Postal Code": "M4L", "Ward": "Beaches-East York (19)",
                                      "Service Request Type": "Adequate Heat", "Intersection Street 1": "",
                                      "Intersection Street 2": ""},
                                     {"Service Request Type": "Stray - Confined"}])
    assert len(ev) == 1 and ev[0]["site_id"] == "ward_19" and ev[0]["payload"]["kind"] == "heat"
    ev, _ = shelter_occupancy.transform([
        {"OCCUPANCY_DATE": "2026-01-01", "SECTOR": "Families", "CAPACITY_TYPE": "Room Based Capacity",
         "OCCUPIED_ROOMS": "132", "CAPACITY_ACTUAL_ROOM": "149", "PROGRAM_AREA": "Temporary Refugee Response"},
        {"OCCUPANCY_DATE": "2026-01-01", "SECTOR": "Families", "CAPACITY_TYPE": "Room Based Capacity",
         "OCCUPIED_ROOMS": "18", "CAPACITY_ACTUAL_ROOM": "51", "PROGRAM_AREA": "Base Shelter"}])
    p = ev[0]["payload"]
    assert p["occupied"] == 150 and p["capacity"] == 200 and p["rate"] == 0.75 and p["refugee"] == 132
    row = {"RH File Number": "20 1 RH", "City Council Approval Date": "2023-02-07", "(Post 2018) Ward": "20",
           "Total Rental Homes for Demolition": "33", "Affordable Rental Homes for Demolition": "10",
           "Total Rental Homes Replaced": "33", "Type": "Demolition"}
    ev, st = rental_demolition.transform([row, dict(row)])
    assert len(ev) == 1 and st["dropped_repeat_file_kept_first_approval"] == 1


def test_acceleration_indicator_detects_a_faster_pace():
    from measures.indicators import compute
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    init_db(con)
    evs = []
    # Baseline Jan-Apr: 1 order a day; window May: 3 a day.
    import datetime as dt
    d = dt.date(2026, 1, 1)
    i = 0
    while d < dt.date(2026, 6, 1):
        for _ in range(3 if d.month == 5 else 1):
            i += 1
            evs.append(make_event(source="ltb_orders", source_key=f"D{i}", anon_id="x", site_id="ward_01",
                                  event_time=f"{d.isoformat()}T05:00:00Z", modality="ltb_order",
                                  payload={"applications": ["L1"], "doctype": "Order", "eviction": True,
                                           "nonpayment": True, "multiunit": False, "documentid": f"D{i}"}))
        d += dt.timedelta(days=1)
    upsert_events(con, evs)
    r = compute(con, "acceleration", {"start": "2026-05-01T04:00:00Z", "end": "2026-06-01T04:00:00Z"},
                {"count": "eviction", "resolution": "month", "baseline_periods": 4})
    assert r.diagnostics["status"] == "accelerating"
    assert r.value == pytest.approx(3.0, rel=0.05)


def _daily_orders(start, end, per_day=lambda d: 1):
    import datetime as dt
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    init_db(con)
    evs, d, i = [], start, 0
    while d < end:
        for _ in range(per_day(d)):
            i += 1
            evs.append(make_event(source="ltb_orders", source_key=f"D{i}", anon_id="x", site_id="ward_01",
                                  event_time=f"{d.isoformat()}T05:00:00Z", modality="ltb_order",
                                  payload={"applications": ["L1"], "doctype": "Order", "eviction": True,
                                           "nonpayment": True, "multiunit": False, "documentid": f"D{i}"}))
        d += dt.timedelta(days=1)
    upsert_events(con, evs)
    return con


def test_hotspots_split_areas_from_single_buildings():
    from analysis.hotspots import cluster
    pts = []
    # an area: 40 orders over 8 addresses within ~100 m
    for i in range(40):
        pts.append({"lat": 43.70 + (i % 8) * 0.0001, "lon": -79.40, "ward": "ward_01",
                    "ward_name": "A", "nbhd": "Alpha"})
    # one building: 30 orders at one address, 5 km away
    for _ in range(30):
        pts.append({"lat": 43.75, "lon": -79.40, "ward": "ward_02", "ward_name": "B", "nbhd": "Beta"})
    # scattered noise
    for i in range(10):
        pts.append({"lat": 43.60 + i * 0.01, "lon": -79.50, "ward": "ward_03", "ward_name": "C", "nbhd": "Gamma"})
    r = cluster(pts, eps_m=250, min_samples=25)
    assert r["area_hotspots"] == 1 and r["areas"][0]["neighbourhoods"] == ["Alpha"]
    assert r["single_building_concentrations"] == 1 and r["orders_in_single_buildings"] == 30
    assert "lat" not in r["areas"][0] and "lon" not in r["areas"][0]


def test_other_pods_says_missing_without_their_data(tmp_path, monkeypatch):
    from analysis import other_pods
    monkeypatch.setattr(other_pods, "OTHER", tmp_path / "none")
    written = {}
    monkeypatch.setattr(other_pods, "write_result", lambda n, o: written.setdefault(n, o))
    out = other_pods.main()
    assert out["status"] == "missing" and written["other_pods"]["status"] == "missing"


def test_api_change_computes_the_percentage_so_the_dashboard_only_displays_it(monkeypatch):
    from types import SimpleNamespace
    import api.app as app
    vals = {"2026-05-01": 92.0, "2026-01-01": 120.0}     # window 92 days, baseline 120 days
    monkeypatch.setattr(app, "_run", lambda key, ctx, p: SimpleNamespace(value=vals[ctx["start"][:10]]))
    monkeypatch.setattr(app, "toronto_to_utc", lambda d: d)
    args = dict(key="eviction", start="2026-05-01", end="2026-08-01", baseline_start="2026-01-01", baseline_end="2026-05-01")
    assert app.change(**args, per_day=True)["change_pct"] == 0.0         # 1 a day in both windows
    assert app.change(**args)["change_pct"] == round((92 / 120 - 1) * 100, 1)


def test_ensemble_weights_use_only_forecasts_whose_targets_had_ended():
    import pandas as pd
    from analysis.forecast import HORIZON, MEMBERS, add_ensemble
    rows = []
    for o in (16, 17, 16 + HORIZON):
        for m_err in [0]:
            r = {"origin": o, "actual": 10.0}
            r.update({m: 10.0 for m in MEMBERS})
            r["gbm"] = 20.0 if o == 16 else 10.0    # gbm was badly wrong at the first origin only
            rows.append(r)
    P, w = add_ensemble(pd.DataFrame(rows))
    first = P[P.origin == 16]["ensemble"].iloc[0]
    assert first == sum([10, 10, 10, 10, 20]) / 5          # no past yet: equal weights
    assert P[P.origin == 17]["ensemble"].iloc[0] == 10.0   # origin 16's target has not ended: still equal, all 10
    assert w["gbm"] < min(w[m] for m in MEMBERS if m != "gbm")   # by the last origin gbm's past error counts
