"""Big Picture: Pod 1's LTB events set against other pods' events.

    python -m analysis.big_picture     -> reports/results/big_picture.json

1. Buildings (Pods 3/4, RentSafeTO): eviction orders at the same address point as an
   evaluated apartment building. Are orders per 100 units higher where the building scores
   worse? Negative binomial, exposure = units, controls for age, size and property type.
2. Complaints (Pod 4, 311): ward eviction rate against tenant-relevant 311 requests per
   1,000 renters, and within-ward weekly lead/lag (do complaints come before orders?), with a
   permutation test that shuffles weeks within each ward.
3. Shelters (Pod 2): city-wide weekly eviction orders against family and refugee shelter
   occupancy (week-to-week changes, so shared trends do not create a correlation).
4. Demolitions (Pods 3/4): City-approved rental demolitions by ward against LTB orders
   whose PDF gives demolition / conversion / major-repair grounds (N13).

Each result says how much data it rests on, and when the data is too thin or too coarse to
support a story, the result says so instead of forcing one (brief: analytical honesty).
"""
from __future__ import annotations

import json
import warnings
from collections import defaultdict

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

from etl.db import connect
from measures.indicators import COUNTS, compute, count
from measures.registry import REGISTRY, calculate
from measures.series import data_window, periods

from .common import write_result

WARDS = [f"ward_{i:02d}" for i in range(1, 26)]


def _events(con, source):
    out = []
    for r in con.execute("SELECT site_id, zone, event_time, payload, geo_json FROM events WHERE source=?", (source,)):
        out.append({"site_id": r[0], "zone": r[1], "event_time": r[2], "payload": json.loads(r[3]),
                    "geo_json": json.loads(r[4]) if r[4] else None})
    return out


def _pt(geo):
    if not geo or geo.get("latitude") is None:
        return None
    return (round(geo["latitude"], 6), round(geo["longitude"], 6))


# ------------------------------------------------------------------ 1. buildings
def buildings(con) -> dict:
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
    calc = REGISTRY["ltb_order_count"].calculator
    key, params = COUNTS["eviction"]
    params = {**REGISTRY[key].default_params, **params}
    rate = REGISTRY["ltb_orders_per_100_units"]
    rows = []
    for rsn, e in latest.items():
        p = e["payload"]
        orders = by_pt.get(_pt(e["geo_json"]), [])
        rows.append({"rsn": rsn, "ward": e["site_id"], "score": p["score"], "units": p.get("units") or 0,
                     "yearbuilt": p.get("yearbuilt"), "type": p.get("propertytype") or "unknown",
                     "storeys": p.get("storeys"),
                     "eviction": calc(orders, {}, params).value, "orders": len(orders), "events": orders})
    df = pd.DataFrame(rows)
    df = df[(df.units >= 10) & df.yearbuilt.notna()]
    total_evictions = count(con, "eviction", {}).value
    df["band"] = pd.cut(df.score, [0, 60, 70, 80, 90, 101], right=False,
                        labels=["<60", "60-69", "70-79", "80-89", "90+"])
    def group_rate(g):
        # Registered measure on the group's matched orders, with the group's units.
        events = [e for evs in g.events for e in evs]
        return rate.calculator(events, {}, {**rate.default_params, **params, "units": int(g.units.sum())}).value

    def groups(col, **kw):
        agg = df.groupby(col, **kw).agg(buildings=("rsn", "count"), units=("units", "sum"),
                                        evictions=("eviction", "sum"))
        agg["per_100_units"] = df.groupby(col, **kw)[["events", "units"]].apply(group_rate)
        return agg

    bands = groups("band", observed=True)
    types = groups("type")
    X = pd.DataFrame({"score_10": (df.score - df.score.mean()) / 10,
                      "age_10": (2026 - df.yearbuilt - (2026 - df.yearbuilt).mean()) / 10,
                      "log_units": np.log(df.units) - np.log(df.units).mean()})
    for t in sorted(df.type.unique()):
        if t != "private":
            X[f"type_{t.replace(' ', '')}"] = (df.type == t).astype(float)
    X = sm.add_constant(X)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = sm.NegativeBinomial(df.eviction, X, exposure=df.units).fit(disp=0, maxiter=300)
    ci = m.conf_int()
    coef = {c: {"irr": round(float(np.exp(m.params[c])), 3),
                "range_95": [round(float(np.exp(ci.loc[c, 0])), 3), round(float(np.exp(ci.loc[c, 1])), 3)],
                "p": round(float(m.pvalues[c]), 4)} for c in X.columns if c != "const"}
    return {"buildings_matched": int(len(df)), "units": int(df.units.sum()),
            "eviction_orders_in_these_buildings": int(df.eviction.sum()),
            "share_of_all_eviction_orders": round(float(df.eviction.sum() / total_evictions), 3),
            "buildings_with_any_eviction_order": int((df.eviction > 0).sum()),
            "by_score_band": [{"band": str(b), **{k: (round(float(v), 2) if k == "per_100_units" else int(v))
                                                  for k, v in r.items()}} for b, r in bands.iterrows()],
            "by_property_type": [{"type": t, **{k: (round(float(v), 2) if k == "per_100_units" else int(v))
                                                for k, v in r.items()}} for t, r in types.iterrows()],
            "model": {"what": "eviction orders per unit, negative binomial, exposure = units",
                      "score_10": "rate ratio per 10 points HIGHER score (better condition)", "coefficients": coef},
            "join": "same City address point (identical coordinates) for the LTB order and the building",
            "caveat": ("Association, not cause: older, larger private towers both score lower and house more "
                       "tenants at risk. Orders at addresses with no RentSafeTO building (houses, small "
                       "buildings, condos) are outside this comparison.")}


# ------------------------------------------------------------------ 2. 311 complaints
def complaints(con) -> dict:
    first, end = data_window(con)
    ctx = {"start": None, "end": None}
    rows = []
    for w in WARDS:
        c = {"site_id": w, **ctx}
        sr = compute(con, "service_request_rate", {"site_id": w, "start": periods(first, end, "week")[0]["start"],
                                                    "end": periods(first, end, "week")[-1]["end"]}).value
        rows.append({"ward": w, "eviction_rate": compute(con, "eviction_rate", c).value,
                     "sr_per_1000": sr, "vuln": compute(con, "vulnerability_index", {"site_id": w}).value})
    d = pd.DataFrame(rows)
    rho = stats.spearmanr(d.sr_per_1000, d.eviction_rate)
    # partial on vulnerability
    r = d.rank()
    res = lambda a: sm.OLS(r[a], sm.add_constant(r["vuln"])).fit().resid  # noqa: E731
    part = stats.pearsonr(res("sr_per_1000"), res("eviction_rate"))
    # weekly lead / lag within wards
    weeks = periods(first, end, "week")
    panel = []
    for w in WARDS:
        for i, p in enumerate(weeks):
            c = {"site_id": w, "start": p["start"], "end": p["end"]}
            panel.append({"ward": w, "t": i, "ev": count(con, "eviction", c).value or 0,
                          "sr": calculate(con, "service_request_count", c).value or 0})
    P = pd.DataFrame(panel)
    P["ev_d"] = P.ev - P.groupby("ward").ev.transform("mean")
    P["sr_d"] = P.sr - P.groupby("ward").sr.transform("mean")
    rng = np.random.default_rng(3)
    lags = {}
    for lag in range(-4, 5):
        # lag > 0: complaints this week vs orders `lag` weeks LATER (complaints lead)
        Q = P.copy()
        Q["ev_shift"] = Q.groupby("ward").ev_d.shift(-lag)
        Q = Q.dropna()
        obs = float(np.corrcoef(Q.sr_d, Q.ev_shift)[0, 1])
        sims = []
        for _ in range(500):
            Q["perm"] = Q.groupby("ward").ev_shift.transform(lambda s: rng.permutation(s.values))
            sims.append(np.corrcoef(Q.sr_d, Q.perm)[0, 1])
        lags[lag] = {"r": round(obs, 3), "p_perm": round(float((1 + np.sum(np.abs(sims) >= abs(obs))) / 501), 4)}
    return {"wards": 25, "spearman_ward_rates": {"rho": round(float(rho.statistic), 3), "p": round(float(rho.pvalue), 4)},
            "partial_given_vulnerability": {"r": round(float(part.statistic), 3), "p": round(float(part.pvalue), 4)},
            "weekly_within_ward_lead_lag": lags,
            "reading": "lag > 0 means complaints this week against eviction orders that many weeks later",
            "ward_table": d.round(2).to_dict("records")}


# ------------------------------------------------------------------ 3. shelters
def shelters(con) -> dict:
    first, end = data_window(con)
    rows = []
    for p in periods(first, end, "week"):
        c = {"start": p["start"], "end": p["end"]}
        fam = calculate(con, "shelter_occupancy", c, {"sector": "families"})
        allr = calculate(con, "shelter_occupancy", c)
        rows.append({"week": p["label"], "ev": count(con, "eviction", c).value,
                     "np": count(con, "nonpayment", c).value,
                     "families": fam.diagnostics.get("mean_occupied_per_night"),
                     "refugee": allr.diagnostics.get("mean_refugee_occupied_per_night"),
                     "all": allr.diagnostics.get("mean_occupied_per_night")})
    d = pd.DataFrame(rows).dropna()
    out = {"weeks": int(len(d))}
    for col in ("families", "refugee", "all"):
        dd = d[["ev", col]].diff().dropna()
        r = stats.pearsonr(dd.ev, dd[col])
        out[f"eviction_vs_{col}_weekly_change"] = {"r": round(float(r.statistic), 3), "p": round(float(r.pvalue), 4)}
        # does an eviction rise come before a shelter rise? lag 2-4 weeks
        for lag in (2, 4):
            dl = pd.DataFrame({"ev": d.ev.diff(), "sh": d[col].diff().shift(-lag)}).dropna()
            r2 = stats.pearsonr(dl.ev, dl.sh)
            out[f"eviction_leads_{col}_{lag}w"] = {"r": round(float(r2.statistic), 3), "p": round(float(r2.pvalue), 4)}
    out["series"] = d.round(1).to_dict("records")
    out["reading"] = ("City-wide only: shelter data has no link to where the household was evicted from, "
                      "so no ward-level link can be tested.")
    return out


# ------------------------------------------------------------------ 4. demolitions
def demolitions(con) -> dict:
    rows = []
    for w in WARDS:
        c = {"site_id": w}
        dem = calculate(con, "demolition_units", {"site_id": w, "start": "2017-01-01T05:00:00Z"})
        reno = calculate(con, "ltb_detail_count", c, {"field": "grounds", "value": "renovation", "applications": ["L2"]})
        own = calculate(con, "ltb_detail_count", c, {"field": "grounds", "value": "ownuse", "applications": ["L2"]})
        rows.append({"ward": w, "demolished_since_2017": dem.value, "renovation_orders_est": reno.value,
                     "renovation_pdfs": reno.diagnostics.get("pdfs_matching"), "ownuse_orders_est": own.value,
                     "ownuse_pdfs": own.diagnostics.get("pdfs_matching")})
    d = pd.DataFrame(rows)
    pdfs = int(d.renovation_pdfs.sum())
    rho = stats.spearmanr(d.demolished_since_2017, d.renovation_orders_est) if pdfs >= 10 else None
    return {"renovation_ground_pdfs": pdfs, "ownuse_ground_pdfs": int(d.ownuse_pdfs.sum()),
            "spearman_demolitions_vs_renovation_orders": None if rho is None else
            {"rho": round(float(rho.statistic), 3), "p": round(float(rho.pvalue), 4)},
            "verdict": ("too sparse: fewer than 10 orders give renovation grounds, so no ward pattern can be read"
                        if pdfs < 10 else
                        (f"{'linked' if rho.pvalue < 0.05 else 'no link'}: wards with more approved rental demolitions "
                         f"{'have' if rho.pvalue < 0.05 else 'do not have'} more renovation-ground (N13) eviction orders "
                         f"(rho {rho.statistic:.2f}, p {rho.pvalue:.2f}, {pdfs} orders)")),
            "ward_table": d.to_dict("records")}


def main() -> dict:
    con = connect()
    out = {"buildings_pod3_pod4": buildings(con), "complaints_pod4": complaints(con),
           "shelters_pod2": shelters(con), "demolitions_pod3_pod4": demolitions(con),
           "cross_pod_check_pod4": {
               "note": "Same LTB file as Pod 4 (Jan-Jul 2026).",
               "l5_toronto": {"pod4": 181, "pod1": count(con, "agi", {}).value},
               "l5_placed_in_ward": {"pod4": 151},
               "eviction_orders_placed": {"pod4": 8437, "pod1_definition": "Order documents only, L1/L2/L4"}}}
    # Pod 1 numbers for the cross-check, using Pod 4's definition (Order documents only).
    placed = [w for w in WARDS]
    out["cross_pod_check_pod4"]["l5_placed_in_ward"]["pod1"] = sum(
        count(con, "agi", {"site_id": w}).value for w in placed)
    out["cross_pod_check_pod4"]["eviction_orders_placed"]["pod1"] = sum(
        calculate(con, "ltb_order_count", {"site_id": w}, {"flag": "eviction", "doctypes": ["Order"]}).value
        for w in placed)
    write_result("big_picture", out)
    return out


if __name__ == "__main__":
    r = main()
    b = r["buildings_pod3_pod4"]
    print({k: b[k] for k in ("buildings_matched", "units", "eviction_orders_in_these_buildings", "share_of_all_eviction_orders")})
    print(b["by_score_band"]); print(b["by_property_type"]); print(json.dumps(b["model"]["coefficients"]))
    c = r["complaints_pod4"]
    print(c["spearman_ward_rates"], c["partial_given_vulnerability"], c["weekly_within_ward_lead_lag"])
    s = r["shelters_pod2"]
    print({k: v for k, v in s.items() if k not in ("series", "reading")})
    print({k: v for k, v in r["demolitions_pod3_pod4"].items() if k != "ward_table"})
    print(r["cross_pod_check_pod4"])
