"""Shared inputs for the Pod 1 analyses.

Tables are built by calling the registered measures and indicators (never by
re-implementing their formulas), so the analysis, the dashboard and the reports
read the same numbers.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from etl.config import REFERENCE_DIR, ROOT
from measures.indicators import count
from measures.registry import calculate

RESULTS_DIR = ROOT / "reports" / "results"

# Census share variables: name -> (numerator field, denominator field or None if already %).
SHARES = {
    "renterneed": ("renterneed", None),          # % tenant households in core housing need
    "rentburden": ("rentburden", None),          # % tenant households paying 30%+ of income
    "subsidized": ("subsidized", None),          # % tenant households in subsidised housing
    "lowincome": ("lowincome", None),            # % people in low income (LIM-AT)
    "unemployment": ("unemployment", None),      # unemployment rate
    "renters": ("renters", "households"),        # renter share of households
    "loneparent": ("loneparent", "households"),
    "oneperson": ("oneperson", "households"),
    "crowded": ("crowded", "households"),        # not suitable (NOS) housing
    "highrise": ("highrise", "dwellings"),       # apartments in 5+ storey buildings
    "oldbuild": ("oldbuild", "dwellings"),       # built 1960 or before
    "midbuild": ("midbuild", "dwellings"),       # built 1961-1980 (tower era)
    "repairs": ("repairs", "dwellings"),         # major repairs needed
    "recentimmigrants": ("recentimmigrants", "population"),
    "refugees": ("refugees", "population"),
    "nonpermanent": ("nonpermanent", "population"),
    "nolanguage": ("nolanguage", "population"),
    "visibleminority": ("visibleminority", "population"),
    "black": ("black", "population"),
    "indigenous": ("indigenous", "population"),
    "young": ("young", "population"),            # aged 20-24 (student proxy)
    "seniors": ("seniors", "population"),
    "nodegree": ("nodegree", "population"),
}
LABELS = {
    "renterneed": "Tenants in core housing need (%)", "rentburden": "Tenants paying 30%+ of income (%)",
    "subsidized": "Tenants in subsidised housing (%)", "lowincome": "Low income, LIM-AT (%)",
    "unemployment": "Unemployment rate (%)", "renters": "Renter households (%)",
    "loneparent": "Lone-parent households (%)", "oneperson": "One-person households (%)",
    "crowded": "Crowded (not suitable) households (%)", "highrise": "Apartments in 5+ storey buildings (%)",
    "oldbuild": "Dwellings built before 1961 (%)", "midbuild": "Dwellings built 1961-1980 (%)",
    "repairs": "Dwellings needing major repairs (%)", "recentimmigrants": "Immigrated 2016-2021 (%)",
    "refugees": "Immigrants admitted as refugees (% of pop.)", "nonpermanent": "Non-permanent residents (%)",
    "nolanguage": "Neither English nor French (%)", "visibleminority": "Visible minority (%)",
    "black": "Black (%)", "indigenous": "Indigenous identity (%)", "young": "Aged 20-24 (%)",
    "seniors": "Aged 65+ (%)", "nodegree": "No certificate, diploma or degree (%)",
    "medianincome": "Median household income ($)", "rentcost": "Median rent ($/month)",
}


def neighbourhood_table(con) -> pd.DataFrame:
    """One row per neighbourhood: eviction and non-payment order counts (registered
    measure presets), renter households, census shares and the TSNS label."""
    rows = []
    zones = con.execute("SELECT zone, payload, text_input, geo_json FROM events "
                        "WHERE source='neighbourhood_profiles' ORDER BY zone").fetchall()
    for zone, payload, tsns, geo in zones:
        p, g = json.loads(payload), json.loads(geo)
        ctx = {"zone": zone, "site_id": None}
        r = {"zone": zone, "name": g.get("neighbourhood_name"), "ward": g.get("ward_label"),
             "tsns": tsns, "nia": "Improvement Area" in (tsns or ""),
             "eviction": count(con, "eviction", ctx).value,
             "nonpayment": count(con, "nonpayment", ctx).value,
             "all_orders": count(con, "all", ctx).value,
             "agi": count(con, "agi", ctx).value,
             "renters_n": calculate(con, "census_value", ctx, {"field": "renters"}).value,
             "households_n": p.get("households"), "population_n": p.get("population"),
             "medianincome": p.get("medianincome"), "rentcost": p.get("rentcost")}
        for name, (num, den) in SHARES.items():
            v = p.get(num)
            r[name] = None if v is None else (v if den is None else (100 * v / p[den] if p.get(den) else None))
        rows.append(r)
    df = pd.DataFrame(rows)
    df["eviction_rate"] = 1000 * df["eviction"] / df["renters_n"]
    df["nonpayment_rate"] = 1000 * df["nonpayment"] / df["renters_n"]
    return df


def neighbour_pairs() -> dict[str, set[str]]:
    """Queen contiguity between the 158 neighbourhoods (shared boundary or corner)."""
    from shapely.geometry import shape
    from shapely.strtree import STRtree

    gj = json.loads((REFERENCE_DIR / "neighbourhoods_158_4326.geojson").read_text())
    codes = [f"{int(f['properties']['AREA_SHORT_CODE']):03d}" for f in gj["features"]]
    geoms = [shape(f["geometry"]).buffer(0.0002) for f in gj["features"]]  # ~20 m to close slivers
    tree = STRtree(geoms)
    out = {c: set() for c in codes}
    for i, g in enumerate(geoms):
        for j in tree.query(g):
            if j != i and g.intersects(geoms[j]):
                out[codes[i]].add(codes[int(j)])
    return out


def morans_i(values: dict[str, float], nbrs: dict[str, set[str]], perms: int = 999, seed: int = 1) -> dict:
    """Global Moran's I with row-standardised weights and a permutation p-value."""
    keys = [k for k in values if k in nbrs and values[k] is not None and not np.isnan(values[k])]
    idx = {k: i for i, k in enumerate(keys)}
    x = np.array([values[k] for k in keys], dtype=float)
    n = len(x)
    W = np.zeros((n, n))
    for k in keys:
        nb = [idx[m] for m in nbrs[k] if m in idx]
        for j in nb:
            W[idx[k], j] = 1 / len(nb)

    def stat(v):
        z = v - v.mean()
        return (n / W.sum()) * (z @ W @ z) / (z @ z)

    obs = stat(x)
    rng = np.random.default_rng(seed)
    sims = np.array([stat(rng.permutation(x)) for _ in range(perms)])
    p = (1 + np.sum(np.abs(sims - sims.mean()) >= abs(obs - sims.mean()))) / (perms + 1)
    return {"I": round(float(obs), 3), "expected": round(-1 / (n - 1), 3), "p_perm": round(float(p), 4), "n": n}


def write_result(name: str, obj) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{name}.json"

    def default(o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return None if np.isnan(o) else round(float(o), 6)
        if isinstance(o, np.bool_):
            return bool(o)
        raise TypeError(type(o))

    path.write_text(json.dumps(obj, indent=2, default=default, ensure_ascii=False), encoding="utf-8")
    return path
