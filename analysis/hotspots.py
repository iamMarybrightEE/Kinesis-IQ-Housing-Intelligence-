"""Eviction-order hotspots: DBSCAN on the orders' City address points.

    python -m analysis.hotspots        -> reports/results/hotspots.json

Ward and neighbourhood maps answer "which area has a high rate"; boundaries can split
a hotspot in two or hide it inside a large ward. DBSCAN (haversine distance) finds
places where eviction orders sit close together whatever the boundaries.

- Points: eviction orders (the registered "eviction" preset: L1/L2/L4, first decisions)
  with an address point. Orders at one address share one point.
- eps 250 m, min_samples 25 orders. A cluster is an AREA hotspot when it spans at least
  3 distinct addresses; a cluster on 1-2 addresses is a single-building concentration
  and is counted separately (one large landlord's filing wave, not an area).
- Robustness: the same run at eps 150 m and 400 m.

Output names wards and neighbourhoods only: no coordinates, streets or addresses.
"""
from __future__ import annotations

import json
from collections import Counter

import numpy as np
from sklearn.cluster import DBSCAN

from etl.db import connect
from measures.indicators import COUNTS
from measures.registry import REGISTRY

from .common import write_result

EARTH_M = 6_371_000
EPS_M = 250
MIN_SAMPLES = 25
MIN_ADDRESSES = 3


def eviction_points(con) -> list[dict]:
    calc = REGISTRY["ltb_order_count"].calculator
    key, params = COUNTS["eviction"]
    params = {**REGISTRY[key].default_params, **params}
    pts = []
    for payload, geo in con.execute("SELECT payload, geo_json FROM events WHERE source='ltb_orders'"):
        g = json.loads(geo) if geo else {}
        if g.get("latitude") is None:
            continue
        e = {"payload": json.loads(payload), "geo_json": g}
        if calc([e], {}, params).value:
            pts.append({"lat": g["latitude"], "lon": g["longitude"], "ward": g.get("ward_label"),
                        "ward_name": g.get("ward_name"), "nbhd": g.get("neighbourhood_name")})
    return pts


def cluster(pts: list[dict], eps_m: float = EPS_M, min_samples: int = MIN_SAMPLES) -> dict:
    X = np.radians([[p["lat"], p["lon"]] for p in pts])
    labels = DBSCAN(eps=eps_m / EARTH_M, min_samples=min_samples, metric="haversine",
                    algorithm="ball_tree").fit_predict(X)
    areas, buildings = [], []
    for lab in sorted(set(labels) - {-1}):
        members = [p for p, l in zip(pts, labels) if l == lab]
        addresses = len({(round(p["lat"], 6), round(p["lon"], 6)) for p in members})
        wards = Counter(p["ward"] for p in members)
        nbhds = Counter(p["nbhd"] for p in members)
        row = {"orders": len(members), "addresses": addresses,
               "ward": wards.most_common(1)[0][0],
               "ward_name": Counter(p["ward_name"] for p in members).most_common(1)[0][0],
               "neighbourhoods": [n for n, _ in nbhds.most_common(3)],
               "spans_wards": len(wards) > 1}
        (areas if addresses >= MIN_ADDRESSES else buildings).append(row)
    areas.sort(key=lambda r: -r["orders"])
    n = len(pts)
    in_areas = sum(r["orders"] for r in areas)
    in_buildings = sum(r["orders"] for r in buildings)
    by_ward = Counter()
    for r in areas:
        by_ward[r["ward"]] += r["orders"]
    return {"eps_m": eps_m, "min_samples": min_samples, "orders": n,
            "area_hotspots": len(areas), "orders_in_area_hotspots": in_areas,
            "share_in_area_hotspots": round(in_areas / n, 3),
            "single_building_concentrations": len(buildings),
            "orders_in_single_buildings": in_buildings,
            "share_in_single_buildings": round(in_buildings / n, 3),
            "hotspots_spanning_ward_boundaries": sum(r["spans_wards"] for r in areas),
            "area_hotspot_orders_by_ward": dict(by_ward.most_common()),
            "areas": areas}


def main() -> dict:
    con = connect()
    pts = eviction_points(con)
    main_run = cluster(pts)
    runs = {e: cluster(pts, e) for e in (150, 400)}
    robust = {f"eps_{e}m": {k: v for k, v in r.items() if k != "areas"} for e, r in runs.items()}

    def top_nbhds(run, k=10):
        return [r["neighbourhoods"][0] for r in run["areas"][:k]]
    stable = [n for n in top_nbhds(main_run)
              if all(n in {x for r in run["areas"] for x in r["neighbourhoods"]} for run in runs.values())]
    top = main_run["areas"][:3]
    out = {"method": (f"DBSCAN, haversine, eps {EPS_M} m, min_samples {MIN_SAMPLES} eviction orders; "
                      f"area hotspot = cluster over >= {MIN_ADDRESSES} distinct addresses"),
           "main": main_run, "robustness": robust,
           "stable_top_neighbourhoods": stable,
           "reading": (f"{main_run['area_hotspots']} area hotspots hold "
                       f"{main_run['share_in_area_hotspots']:.0%} of eviction orders with an address; "
                       f"{main_run['single_building_concentrations']} single-building concentrations hold "
                       f"{main_run['share_in_single_buildings']:.0%}. Largest: "
                       + "; ".join(f"{r['neighbourhoods'][0]} ({r['ward_name']}, {r['orders']:,} orders, "
                                   f"{r['addresses']} addresses)" for r in top) + ". "
                       f"The share inside clusters depends on eps ({robust['eps_150m']['share_in_area_hotspots']:.0%} "
                       f"at 150 m, {robust['eps_400m']['share_in_area_hotspots']:.0%} at 400 m), so it is not a "
                       f"finding; the finding is which places recur: {len(stable)} of the 10 largest hotspots' "
                       "neighbourhoods are hotspots at every eps."),
           "privacy": "No coordinates, streets or addresses are written; only ward and neighbourhood names."}
    write_result("hotspots", out)
    return out


if __name__ == "__main__":
    r = main()
    print(r["reading"])
    print({k: {kk: vv for kk, vv in v.items() if kk != "area_hotspot_orders_by_ward"} for k, v in r["robustness"].items()})
