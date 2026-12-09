"""Early-warning signals: what to watch, the threshold that makes it actionable, and who
triggers it today.

    python -m analysis.signals        -> reports/results/signals.json

Every signal is computed from registered measures and indicators, and every threshold
is fixed here, before the result is read, with the reason for it. A signal says "look
here"; none says why, and none is a forecast (the back-test shows the data cannot
forecast spikes yet: analysis/forecast.py).

Windows: the latest three complete months of LTB orders against the months before them
(May-Jul 2026 against Jan-Apr 2026 with the current data).
"""
from __future__ import annotations

import json
from collections import defaultdict

from etl.db import connect
from etl.events import toronto_to_utc
from measures.indicators import COUNTS, compute, count
from measures.registry import REGISTRY, calculate
from measures.series import data_window, periods

from .big_picture import _events, _pt
from .common import write_result

WARDS = [f"ward_{i:02d}" for i in range(1, 26)]
Z_FAMILY = 3.1          # |z| for 25 simultaneous ward tests (Bonferroni, two-sided 5%)
Z_SINGLE = 1.96
VULN_HIGH = 1.0         # one SD more vulnerable than the average neighbourhood
EXCESS = 1.5            # orders at least 1.5x what the census predicts ...
EXCESS_MIN = 30         # ... and at least 30 orders, so the ratio is not noise
SCORE_LOW = 70          # RentSafeTO: buildings under 70 have 1.4-2.6x the 90+ order rate
BUILDING_RATE = 5.0     # eviction orders per 100 units in Jan-Jul (about 2x the city's building rate)
BUILDING_MIN_ORDERS = 5 # ... and at least 5 orders, so one order in a small building is not a signal
GROUNDS_RATIO = 1.5     # own-use / renovation evictions at 1.5x their earlier pace ...
GROUNDS_MIN = 20        # ... and at least 20 such orders (weighted) in the window


def _names(con):
    from etl.config import REFERENCE_DIR
    gj = json.loads((REFERENCE_DIR / "wards_4326.geojson").read_text())
    wards = {f"ward_{int(f['properties']['AREA_SHORT_CODE']):02d}": f["properties"]["AREA_NAME"] for f in gj["features"]}
    nb = {}
    for zone, geo in con.execute("SELECT zone, geo_json FROM events WHERE source='neighbourhood_profiles'"):
        nb[zone] = json.loads(geo).get("neighbourhood_name")
    return wards, nb


def windows(con):
    first, end = data_window(con)
    months = periods(first, end, "month")
    recent = months[-3:]
    # Baseline: every day of data before the window (the first, partial month included:
    # the indicators compare pace per day, so a partial month is not a problem).
    return {"window": (recent[0]["local_start"], recent[-1]["local_end"]),
            "baseline": (first.isoformat(), recent[0]["local_start"]),
            "months": [m for m in months]}


def ward_shift(con, w, wn):
    out = []
    for ward in WARDS:
        r = compute(con, "concentration_shift", {"site_id": ward, "start": toronto_to_utc(w["window"][0]),
                                                 "end": toronto_to_utc(w["window"][1])},
                    {"count": "eviction", "baseline_start": w["baseline"][0], "baseline_end": w["baseline"][1]})
        z = r.diagnostics.get("z")
        if z is not None and abs(z) >= Z_FAMILY:
            out.append({"place": ward, "name": wn[ward], "ratio": r.value, "z": z,
                        "direction": "in" if z > 0 else "out"})
    return sorted(out, key=lambda x: -abs(x["z"]))


def sustained_acceleration(con, w, wn):
    """Accelerating (z >= 1.96 against the 4 months before) in each of the last two months."""
    months = w["months"]
    out = []
    for place in [None] + WARDS:
        statuses = []
        for m in months[-2:]:
            r = compute(con, "acceleration", {"site_id": place, "start": m["start"], "end": m["end"]},
                        {"count": "eviction", "resolution": "month", "baseline_periods": 4})
            statuses.append((m["label"], r.diagnostics.get("status"), r.diagnostics.get("z"), r.value))
        if all(s[1] == "accelerating" for s in statuses):
            out.append({"place": place or "toronto", "name": wn.get(place, "Toronto"), "months": statuses})
    return out


def vulnerable_high(con, nn):
    out = []
    for zone in sorted(nn):
        ctx = {"zone": zone, "site_id": None}
        v = compute(con, "vulnerability_index", ctx).value
        rate = compute(con, "eviction_rate", ctx)
        city = compute(con, "eviction_rate", {}).value
        if v is not None and v >= VULN_HIGH and rate.value and rate.value > city and not rate.diagnostics.get("low_confidence"):
            out.append({"place": zone, "name": nn[zone], "vulnerability": v, "eviction_rate": rate.value})
    return sorted(out, key=lambda x: -x["vulnerability"])


def above_expected():
    import csv
    from .common import RESULTS_DIR
    out = []
    with open(RESULTS_DIR / "who_neighbourhood_expected.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            o, e = float(r["eviction"]), float(r["expected"])
            if o >= EXCESS_MIN and e > 0 and o / e >= EXCESS:
                out.append({"place": r["zone"], "name": r["name"], "observed": int(o), "expected": round(e, 1),
                            "ratio": round(o / e, 2)})
    return sorted(out, key=lambda x: -x["ratio"])


def building_watch(con, wn):
    ltb = _events(con, "ltb_orders")
    rs = _events(con, "rentsafeto_evaluations")
    latest = {}
    for e in rs:
        p = e["payload"]
        if p.get("score") is None or not _pt(e["geo_json"]):
            continue
        if p["rsn"] not in latest or e["event_time"] > latest[p["rsn"]]["event_time"]:
            latest[p["rsn"]] = e
    by_pt = defaultdict(list)
    for e in ltb:
        if (k := _pt(e["geo_json"])):
            by_pt[k].append(e)
    key, params = COUNTS["eviction"]
    params = {**REGISTRY[key].default_params, **params}
    calc = REGISTRY[key].calculator
    hits, by_ward = [], defaultdict(lambda: {"buildings": 0})
    for rsn, e in latest.items():
        p = e["payload"]
        units = p.get("units") or 0
        if units < 10 or p["score"] >= SCORE_LOW:
            continue
        n = calc(by_pt.get(_pt(e["geo_json"]), []), {}, params).value
        if n >= BUILDING_MIN_ORDERS and 100 * n / units >= BUILDING_RATE:
            hits.append({"score": p["score"], "units": units, "orders": n, "ward": e["site_id"]})
            b = by_ward[e["site_id"]]
            b["buildings"] += 1
    # Only totals and a count of buildings per ward are published: a building's units or
    # order count would identify it. The inspection team can rebuild the list from the
    # same measures.
    return {"buildings": len(hits), "units": sum(h["units"] for h in hits), "orders": sum(h["orders"] for h in hits),
            "by_ward": sorted([{"place": w, "name": wn.get(w, w), **v} for w, v in by_ward.items()],
                              key=lambda x: -x["buildings"])}


def landlord_grounds(con, w, wn):
    """Own-use (N12) and renovation (N13) eviction orders, read from the order PDFs:
    pace in the window against the baseline, city-wide and by ward. Sample weights are used,
    and the z uses the weights' variance (a weighted sample is noisier than a count)."""
    import math
    ws, we = toronto_to_utc(w["window"][0]), toronto_to_utc(w["window"][1])
    bs, be = toronto_to_utc(w["baseline"][0]), toronto_to_utc(w["baseline"][1])
    from datetime import date
    days = lambda a, b: max(1, (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days)  # noqa: E731
    dw, db = days(*w["window"]), days(*w["baseline"])
    acc = defaultdict(lambda: {"w": 0.0, "w2": 0.0, "b": 0.0, "b2": 0.0, "n": 0})
    for e in _events(con, "ltb_order_details"):
        p = e["payload"]
        if "L2" not in (p.get("applications") or []) or not set(p.get("grounds") or []) & {"ownuse", "renovation"}:
            continue
        wt = float(p.get("weight") or 1.0)
        for place in ("toronto", e["site_id"]):
            a = acc[place]
            if ws <= e["event_time"] < we:
                a["w"] += wt; a["w2"] += wt * wt; a["n"] += 1
            elif bs <= e["event_time"] < be:
                a["b"] += wt; a["b2"] += wt * wt; a["n"] += 1

    def rate(a):
        if not a["w"] or not a["b"]:
            return None, None
        r = (a["w"] / dw) / (a["b"] / db)
        se = math.sqrt(a["w2"] / a["w"] ** 2 + a["b2"] / a["b"] ** 2)
        return round(r, 2), round(math.log(r) / se, 2)

    city_r, city_z = rate(acc["toronto"])
    wards = []
    for ward in WARDS:
        r, z = rate(acc[ward])
        if r and z and r >= GROUNDS_RATIO and z >= Z_FAMILY and acc[ward]["w"] >= GROUNDS_MIN:
            wards.append({"place": ward, "name": wn[ward], "ratio": r, "z": z, "weighted_orders": round(acc[ward]["w"])})
    t = acc["toronto"]
    return {"city": {"ratio": city_r, "z": city_z, "pdfs": t["n"], "weighted_window": round(t["w"]),
                     "fires": bool(city_r and city_z and city_r >= GROUNDS_RATIO and city_z >= Z_SINGLE and t["w"] >= GROUNDS_MIN)},
            "wards": wards,
            "sparse": t["n"] < 200,
            "note": ("Read from a weighted sample of order PDFs: too few orders to test wards until the full PDF run."
                     if t["n"] < 200 else "From the full PDF run.")}


def agi_pressure(con, wn):
    out = []
    for ward in WARDS:
        r = calculate(con, "ltb_units_affected", {"site_id": ward}, {"applications": ["L5"]})
        if r.value:
            out.append({"place": ward, "name": wn[ward], "units": r.value, "orders": r.diagnostics["orders"],
                        "median_agi": r.diagnostics["median_agi_percent"]})
    out.sort(key=lambda x: -x["units"])
    total = sum(x["units"] for x in out)
    return {"total_units": total, "top": out[:5],
            "top5_share": round(sum(x["units"] for x in out[:5]) / total, 3) if total else None}


def main() -> dict:
    con = connect()
    wn, nn = _names(con)
    w = windows(con)
    signals = [
        {"key": "ward_shift", "signal": "A ward's share of the city's eviction orders shifts",
         "warns_of": "Eviction activity moving into (or out of) a ward, before totals change much",
         "threshold": f"|z| >= {Z_FAMILY} on concentration_shift (corrected for 25 wards)",
         "source": "indicator concentration_shift (eviction)", "action": "Look at what changed in the ward: landlords filing, buildings, services",
         "triggered": ward_shift(con, w, wn)},
        {"key": "sustained_acceleration", "signal": "Eviction orders accelerating two months running",
         "warns_of": "A sustained rise, not a one-month blip",
         "threshold": f"acceleration z >= {Z_SINGLE} against the 4 months before, in each of the last 2 months",
         "source": "indicator acceleration (eviction, monthly)", "action": "Check filings and hearings schedule; alert eviction-prevention partners",
         "triggered": sustained_acceleration(con, w, wn)},
        {"key": "vulnerable_high", "signal": "High-vulnerability neighbourhood with an above-city eviction rate",
         "warns_of": "Where the tenants most exposed to eviction already face it most",
         "threshold": f"vulnerability_index >= +{VULN_HIGH} SD and eviction_rate above the city (not low-confidence)",
         "source": "indicators vulnerability_index, eviction_rate", "action": "Prioritise for tenant outreach and hearing support",
         "triggered": vulnerable_high(con, nn)},
        {"key": "above_expected", "signal": "More eviction orders than the neighbourhood's census profile predicts",
         "warns_of": "Something beyond who lives there: specific landlords or buildings",
         "threshold": f"observed / expected >= {EXCESS} and >= {EXCESS_MIN} orders (negative binomial model)",
         "source": "analysis/who.py expected counts", "action": "Look at which buildings and landlords the orders come from",
         "triggered": above_expected()},
        {"key": "building_watch", "signal": "Poor-condition apartment buildings with many eviction orders",
         "warns_of": "Neglect and evictions in the same buildings (Pod 4's strategic-neglect question)",
         "threshold": f"RentSafeTO score < {SCORE_LOW}, >= {BUILDING_RATE:.0f} eviction orders per 100 units and >= {BUILDING_MIN_ORDERS} orders (Jan-Jul)",
         "source": "measures building_score + ltb_order_count, joined on City address points",
         "action": "RentSafeTO inspection priority (counts by ward here; building list stays with the inspection team)",
         "triggered": building_watch(con, wn)},
        {"key": "agi_pressure", "signal": "Above-guideline rent increases concentrated in few wards",
         "warns_of": "Rent pressure on whole buildings (landlord behaviour)",
         "threshold": "Wards holding the most units under L5 orders (descriptive: no history to set a cut-off yet)",
         "source": "measure ltb_units_affected (L5)", "action": "Pair with the non-payment rate to watch for arrears in these wards",
         "triggered": agi_pressure(con, wn)},
        {"key": "landlord_grounds", "signal": "Own-use and renovation evictions speeding up",
         "warns_of": "Landlords moving to no-fault evictions (N12 own use, N13 renovation): a market-pressure behaviour, not tenant arrears",
         "threshold": (f"Pace >= {GROUNDS_RATIO}x the baseline and >= {GROUNDS_MIN} weighted orders; z >= {Z_SINGLE} city-wide, "
                       f">= {Z_FAMILY} for a ward"),
         "source": "order PDFs (ltb_order_details grounds, weighted)",
         "action": "Check renovation-licence applications (City renovictions bylaw) and own-use filings in the flagged area",
         "triggered": landlord_grounds(con, w, wn)},
    ]
    out = {"window": w["window"], "baseline": w["baseline"], "signals": signals,
           "not_a_forecast": "Signals point where to look. They do not predict spikes: the back-test found no skill yet."}
    write_result("signals", out)
    return out


if __name__ == "__main__":
    r = main()
    print(r["window"], r["baseline"])
    for s in r["signals"]:
        t = s["triggered"]
        print("==", s["key"], json.dumps(t)[:600])
