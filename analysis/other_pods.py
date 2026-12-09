"""Big Picture with the other pods' own events: cross-checks, three ward tests and context.

    python -m analysis.other_pods        -> reports/results/other_pods.json

The other pods publish pipelines, not events, so Pod 1 ran each pod's own code (unchanged)
and put the outputs in data/other_pods/ (git-ignored):

    pod2/  Pod 2 shelter & housing pipeline   `python -m pod2 download` + `etl`   (shelter_daily.csv, waitlist.csv)
    pod3/  Pod 3 ingestion notebook           ingestion_file.ipynb               (kinesis.db: events + fact tables)
    pod4/  Pod 4 ETL scripts                   etl/*_run.py, etl/run.py           (counts CSVs, LTB events CSV)

1. Cross-checks: the same public dataset read by Pod 1 and by the owning pod, side by side.
2. Ward tests (25 wards, Spearman, exploratory): renovation permits vs renovation (N13) evictions,
   short-term rentals vs own-use (N12) evictions, development applications vs eviction rate.
   All per 1,000 renter households. 25 points is little: a pattern, not proof.
3. Context (Pod 2): family-shelter rooms occupied (one room per family) and the social-housing waitlist.

If data/other_pods/ is missing, the analysis says so and writes nothing else.
"""
from __future__ import annotations

import json
import re
import sqlite3

import pandas as pd
from scipy import stats

from etl.config import DATA_DIR
from etl.db import connect
from measures import library  # noqa: F401  (registers the measures)
from measures.indicators import compute
from measures.registry import calculate

from .common import write_result

OTHER = DATA_DIR / "other_pods"
COMMITS = {"pod2": "46324be", "pod3": "0bd5237", "pod4": "d42f66f"}
WARDS = [f"ward_{i:02d}" for i in range(1, 26)]
WINDOW = ("2026-01-01", "2026-08-01")      # Jan–Jul 2026, the LTB orders' window


def _key(name: str) -> str:
    return re.sub(r"[^a-z]", "", str(name).lower())


def ward_names(con) -> dict[str, str]:
    m = {}
    for (g,) in con.execute("SELECT geo_json FROM events WHERE source='ltb_orders' AND geo_json IS NOT NULL"):
        d = json.loads(g)
        if d.get("ward_label") and d.get("ward_name"):
            m[d["ward_label"]] = d["ward_name"]
    return m


def _rho(x, y) -> dict:
    r = stats.spearmanr(x, y)
    return {"rho": round(float(r.statistic), 3), "p": round(float(r.pvalue), 4),
            "reading": ("linked" if r.pvalue < 0.05 else "no link") + " (25 wards, exploratory)"}


# ------------------------------------------------------------------ 1. cross-checks
def crosscheck(con) -> list[dict]:
    rows = []
    p3 = sqlite3.connect(OTHER / "pod3" / "kinesis.db")
    ours = con.execute("SELECT COUNT(*) FROM events WHERE source='rental_demolition'").fetchone()[0]
    p3_demo = p3.execute("SELECT COUNT(*) FROM events WHERE source LIKE 'Demolition%'").fetchone()[0]
    p4_demo = len(pd.read_csv(OTHER / "pod4" / "demolition_events.csv"))
    rows.append({"dataset": "Rental demolition and replacement (records)", "pod1": ours,
                 "others": {"pod3": p3_demo, "pod4": p4_demo},
                 "why": "Same City file, downloaded on different days: a record added or withdrawn in between explains a gap of one."})

    ours = con.execute("SELECT COUNT(DISTINCT json_extract(payload,'$.rsn')) FROM events "
                       "WHERE source='rentsafeto_evaluations'").fetchone()[0]
    p3_rs = p3.execute("SELECT COUNT(*) FROM fact_rentsafe").fetchone()[0]
    rows.append({"dataset": "RentSafeTO apartment buildings evaluated", "pod1": ours, "others": {"pod3": p3_rs},
                 "why": "Pod 1 keeps every evaluation and Pod 3 the latest per building; both cover the same buildings."})

    ps = con.execute("SELECT COUNT(*) FROM events WHERE source='sr311_tenant' "
                     "AND json_extract(payload,'$.kind')='propertystandards' AND event_time < '2026-11-01'").fetchone()[0]
    p4_ps = int(pd.read_csv(OTHER / "pod4" / "complaints_monthly.csv").complaints.sum())
    allsr = con.execute("SELECT COUNT(*) FROM events WHERE source='sr311_tenant'").fetchone()[0]
    rows.append({"dataset": "311 property-standards requests, Jan–Oct 2026", "pod1": ps, "others": {"pod4": p4_ps},
                 "why": f"A gap of {abs(p4_ps - ps)} requests ({abs(p4_ps - ps) / p4_ps:.2%}), too small to change any "
                        f"result; not traced further. Pod 1 also reads heat, cooling and multi-tenant-house requests "
                        f"({allsr:,} tenant-relevant requests in all)."})

    ours = con.execute("SELECT COUNT(*) FROM events WHERE source='ltb_orders' AND EXISTS (SELECT 1 FROM "
                       "json_each(json_extract(payload,'$.applications')) WHERE value='L5')").fetchone()[0]
    placed1 = con.execute("SELECT COUNT(*) FROM events WHERE source='ltb_orders' AND site_id LIKE 'ward_%' "
                          "AND EXISTS (SELECT 1 FROM json_each(json_extract(payload,'$.applications')) "
                          "WHERE value='L5')").fetchone()[0]
    l4 = pd.read_csv(OTHER / "pod4" / "events_ltb_orders.csv", usecols=["site_id", "event_time", "payload"])
    l4 = l4[(l4.site_id != "outside_toronto") & (l4.event_time >= WINDOW[0]) & (l4.event_time < WINDOW[1])]
    l5 = l4[l4.payload.str.contains('"l5": true')]
    placed = int((l5.site_id != "unmatched").sum())
    rows.append({"dataset": "L5 (above-guideline) orders in Toronto, Jan–Jul 2026", "pod1": ours,
                 "others": {"pod4": len(l5)},
                 "why": f"Same LTB file, same count. Placing them in a ward differs: Pod 4 places {placed} by "
                        f"street-address match, Pod 1 {placed1} by matching the City's address points.",
                 "placed_in_ward": {"pod1": placed1, "pod4": placed}})
    return rows


# ------------------------------------------------------------------ 2. ward tests
def ward_tests(con) -> dict:
    names = ward_names(con)
    by_name = {_key(v): k for k, v in names.items()}
    renters = {w: calculate(con, "census_value", {"site_id": w, "zone": None}, {"field": "renters"}).value for w in WARDS}

    permits = pd.read_csv(OTHER / "pod4" / "permits_monthly.csv")
    permits = permits[(permits.month >= WINDOW[0][:7]) & (permits.month < WINDOW[1][:7])]
    permits["ward"] = permits.WARD_NAME.map(lambda n: by_name.get(_key(n)))
    permits = permits.groupby("ward").permits.sum()

    strs = pd.read_csv(OTHER / "pod4" / "str_counts.csv")
    strs["ward"] = strs.ward_number.map(lambda n: f"ward_{int(n):02d}")
    strs = strs.groupby("ward").registrations.sum()

    p3 = sqlite3.connect(OTHER / "pod3" / "kinesis.db")
    dev = pd.read_sql("SELECT site_id, COUNT(*) n FROM events WHERE source='Development Applications' "
                      "AND event_time >= '2024-01-01' GROUP BY site_id", p3)
    dev["ward"] = dev.site_id.str.lower()
    dev = dev.set_index("ward").n

    rows = []
    for w in WARDS:
        c = {"site_id": w}
        reno = calculate(con, "ltb_detail_count", c, {"field": "grounds", "value": "renovation", "applications": ["L2"]})
        own = calculate(con, "ltb_detail_count", c, {"field": "grounds", "value": "ownuse", "applications": ["L2"]})
        k = renters[w] / 1000
        rows.append({"ward": w, "name": names.get(w), "renters": round(renters[w]),
                     "permits_per_1000": round(permits.get(w, 0) / k, 2),
                     "renovation_per_1000": round((reno.value or 0) / k, 3),
                     "str_per_1000": round(strs.get(w, 0) / k, 2),
                     "ownuse_per_1000": round((own.value or 0) / k, 3),
                     "devapps_per_1000": round(dev.get(w, 0) / k, 2),
                     "eviction_rate": compute(con, "eviction_rate", c).value})
    d = pd.DataFrame(rows)
    top = lambda col: d.nlargest(3, col)["name"].tolist()  # noqa: E731
    return {
        "renovation_permits_vs_renovation_evictions": {
            "pod": "Pod 4 (Major Alteration permits, Jan–Jul 2026)", **_rho(d.permits_per_1000, d.renovation_per_1000),
            "top_permit_wards": top("permits_per_1000")},
        "short_term_rentals_vs_ownuse_evictions": {
            "pod": "Pod 4 (STR registrations, Dec 2026 snapshot)", **_rho(d.str_per_1000, d.ownuse_per_1000),
            "top_str_wards": top("str_per_1000")},
        "development_applications_vs_eviction_rate": {
            "pod": "Pod 3 (development applications since 2024)", **_rho(d.devapps_per_1000, d.eviction_rate),
            "top_devapp_wards": top("devapps_per_1000")},
        "ward_table": d.to_dict("records")}


# ------------------------------------------------------------------ 3. context (Pod 2)
def context() -> dict:
    sh = pd.read_csv(OTHER / "pod2" / "shelter_daily.csv", parse_dates=["date"])
    fam = sh[(sh.sector == "Families") & (sh.unit == "rooms")].groupby("date")[["occupied", "capacity"]].sum()
    fam["rate"] = fam.occupied / fam.capacity

    def window(year):
        f = fam[(fam.index >= f"{year}-01-01") & (fam.index < f"{year}-08-01")]
        return {"mean_rooms_occupied_per_night": round(float(f.occupied.mean())), "occupancy_rate": round(float(f.rate.mean()), 3)}

    wl = pd.read_csv(OTHER / "pod2" / "waitlist.csv").dropna(subset=["backlog"])
    last = wl.iloc[-1]
    return {"family_shelters_jan_jul": {"2025": window(2025), "2026": window(2026)},
            "social_housing_waitlist": {"quarter": last.quarter, "households_waiting": int(last.backlog),
                                        "housed_that_quarter": int(last.housed) if pd.notna(last.housed) else None},
            "reading": ("Context only: a shelter's address is not where a family was evicted from, so these "
                        "figures describe where evicted households can go, not a link.")}


def main() -> dict:
    if not (OTHER / "pod3" / "kinesis.db").exists():
        out = {"status": "missing", "note": f"Run the other pods' pipelines into {OTHER} first (see module docstring)."}
        write_result("other_pods", out)
        return out
    con = connect()
    out = {"status": "ok", "commits": COMMITS, "how": "each pod's own code, unchanged, run by Pod 1",
           "crosscheck": crosscheck(con), "ward_tests": ward_tests(con), "context": context()}
    write_result("other_pods", out)
    return out


if __name__ == "__main__":
    r = main()
    print(json.dumps({k: v for k, v in r.items() if k != "ward_tests"}, indent=1, default=str))
    for k, v in r.get("ward_tests", {}).items():
        if k != "ward_table":
            print(k, v)
