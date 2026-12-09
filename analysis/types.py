"""Project 1 - neighbourhood types: consensus clustering of tenant vulnerability and eviction.

    python -m analysis.types          -> reports/results/types.json

Features (standardised): eviction rate (log), the six vulnerability fields, rent burden,
subsidised share, high-rise share and 1961-1980 stock. Only neighbourhoods with 1,000+
renter households are clustered (their rates are stable); the others are assigned to the
nearest type and flagged.

Stability (same method as Pod 3's ward typology, praised by the partner): for each k,
k-means is run on 500 random 90% subsamples; a co-association matrix (how often two
neighbourhoods land together) is cut with average-linkage clustering into k consensus
types; each subsample is compared with the consensus by the adjusted Rand index (ARI).
k is the value with the best mean ARI among k = 3..7 (ties: higher silhouette).
"""
from __future__ import annotations

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score

from etl.db import connect

from .common import LABELS, neighbourhood_table, write_result

FEATURES = ["log_eviction_rate", "renterneed", "loneparent", "unemployment", "crowded", "refugees",
            "black", "rentburden", "subsidized", "highrise", "midbuild"]
RESAMPLES, FRACTION, SEED = 500, 0.9, 42


def consensus(X: np.ndarray, k: int, rng) -> tuple[np.ndarray, float, float]:
    n = len(X)
    together = np.zeros((n, n))
    sampled = np.zeros((n, n))
    runs = []
    for _ in range(RESAMPLES):
        idx = rng.choice(n, int(FRACTION * n), replace=False)
        lab = KMeans(k, n_init=4, random_state=int(rng.integers(1e9))).fit_predict(X[idx])
        same = lab[:, None] == lab[None, :]
        together[np.ix_(idx, idx)] += same
        sampled[np.ix_(idx, idx)] += 1
        runs.append((idx, lab))
    co = np.divide(together, sampled, out=np.zeros_like(together), where=sampled > 0)
    np.fill_diagonal(co, 1)
    final = fcluster(linkage(squareform(1 - co, checks=False), "average"), k, "maxclust") - 1
    aris = [adjusted_rand_score(final[idx], lab) for idx, lab in runs]
    # assignment confidence: mean co-association with own type
    conf = np.array([co[i, final == final[i]].mean() for i in range(n)])
    return final, float(np.mean(aris)), float(np.std(aris)), conf


def name_type(profile: dict) -> str:
    """Plain-language name from the type's mean z-scores (rules fixed before reading results
    would be ideal; these were set after one look at the profiles and are reported as such)."""
    e = profile["log_eviction_rate"]
    v = np.mean([profile[f] for f in ("renterneed", "loneparent", "unemployment", "crowded", "refugees", "black")])
    if e > 0.8 and v > 0.8:
        return "High vulnerability, high eviction"
    if profile["rentburden"] > 0.6 and profile["highrise"] > 0.6 and e < 0:
        return "Condo core: high rent burden, low eviction"
    if e > 0 and profile["midbuild"] > 0.3:
        return "Tower-era rental, above-average eviction"
    if v < -0.4:
        return "Lower vulnerability, near-average eviction"
    return "Near city average"


def main() -> dict:
    con = connect()
    df = neighbourhood_table(con)
    df["log_eviction_rate"] = np.log1p(df["eviction_rate"])
    core = df[df.renters_n >= 1000].dropna(subset=FEATURES).reset_index(drop=True)
    mu, sd = core[FEATURES].mean(), core[FEATURES].std()
    X = ((core[FEATURES] - mu) / sd).values
    rng = np.random.default_rng(SEED)
    trials = []
    for k in range(3, 8):
        lab, ari, ari_sd, conf = consensus(X, k, rng)
        sil = silhouette_score(X, lab) if len(set(lab)) > 1 else -1
        trials.append({"k": k, "mean_ari": round(ari, 3), "sd_ari": round(ari_sd, 3),
                       "silhouette": round(float(sil), 3), "min_confidence": round(float(conf.min()), 3),
                       "_lab": lab, "_conf": conf})
    best = max(trials, key=lambda t: (round(t["mean_ari"], 2), t["silhouette"]))
    lab, conf = best["_lab"], best["_conf"]
    core["type"] = lab
    core["confidence"] = conf
    types = []
    for t in sorted(set(lab)):
        g = core[core.type == t]
        prof = {f: round(float(((g[f] - mu[f]) / sd[f]).mean()), 2) for f in FEATURES}
        types.append({"type": int(t), "name": name_type(prof), "neighbourhoods": int(len(g)),
                      "eviction_rate": round(float(1000 * g.eviction.sum() / g.renters_n.sum()), 1),
                      "renters": int(g.renters_n.sum()), "profile_z": prof,
                      "examples": g.sort_values("renters_n", ascending=False).name.head(6).tolist()})
    # Assign small neighbourhoods to the nearest type centroid (flagged).
    cents = {t["type"]: np.array([t["profile_z"][f] for f in FEATURES]) for t in types}
    rest = df[~df.zone.isin(core.zone)].copy()
    assign = []
    for _, r in rest.iterrows():
        v = ((r[FEATURES] - mu) / sd).values.astype(float)
        if np.isnan(v).any():
            continue
        t = min(cents, key=lambda c: np.linalg.norm(v - cents[c]))
        assign.append({"zone": r.zone, "name": r["name"], "type": int(t), "assigned": "nearest centroid (under 1,000 renters)"})
    names = {t["type"]: t["name"] for t in types}
    members = [{"zone": z, "name": n, "type": int(t), "type_name": names[int(t)], "confidence": round(float(c), 3)}
               for z, n, t, c in core[["zone", "name", "type", "confidence"]].values]
    members += [{**a, "type_name": names[a["type"]], "confidence": None} for a in assign]
    out = {"method": "consensus k-means, 500 x 90% subsamples, average-linkage on co-association",
           "features": {f: LABELS.get(f, "Eviction orders per 1,000 renters (log)") for f in FEATURES},
           "k_search": [{k: v for k, v in t.items() if not k.startswith("_")} for t in trials],
           "chosen_k": best["k"], "mean_ari": best["mean_ari"], "sd_ari": best["sd_ari"],
           "weakly_assigned": int((conf < 0.7).sum()),
           "types": sorted(types, key=lambda t: -t["eviction_rate"]), "members": members,
           "caveat": "A descriptive grouping for planning conversations, not a validated segmentation."}
    write_result("types", out)
    return out


if __name__ == "__main__":
    import json
    r = main()
    print(json.dumps({k: r[k] for k in ("k_search", "chosen_k", "mean_ari", "sd_ari", "weakly_assigned")}, indent=1))
    for t in r["types"]:
        print(t["type"], t["name"], t["neighbourhoods"], t["eviction_rate"], t["examples"][:4])
        print("   ", {k: v for k, v in t["profile_z"].items() if abs(v) >= 0.5})
