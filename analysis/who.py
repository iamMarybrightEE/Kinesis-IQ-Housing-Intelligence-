"""Project 1 - who is evicted: neighbourhood eviction rates against census breakdowns.

    python -m analysis.who            -> reports/results/who.json

Three steps, each reported with its uncertainty:
 1. Screening: Spearman correlation of each census share with the eviction and
    non-payment rates (neighbourhoods with 1,000+ renter households), 2,000-draw
    bootstrap 95% ranges.
 2. Model: negative binomial regression of eviction-order counts on standardised
    census shares with log(renter households) as the exposure, so the coefficients
    are rate ratios per one standard deviation. Univariate for every field, then one
    multivariable model with a pre-declared, low-collinearity set (VIF reported).
    Overdispersion is tested against Poisson.
 3. Checks: Moran's I of the model residuals (do neighbouring areas still look alike
    after the census fields?), and the rent-burden paradox (high rent burden, low
    eviction) tested against the young-adult (student) share.

All results are associations across neighbourhoods. They do not show why any
household was evicted (ecological fallacy) and nothing here is causal.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from statsmodels.stats.outliers_influence import variance_inflation_factor

from etl.db import connect

from .common import LABELS, SHARES, morans_i, neighbour_pairs, neighbourhood_table, write_result

# Declared before fitting (one field per theme, chosen to keep VIF low):
# housing need, family structure, labour market, race, newcomer status, building stock,
# students, social housing.
MODEL_SET = ["renterneed", "loneparent", "unemployment", "black", "refugees", "highrise",
             "young", "subsidized"]
MIN_RENTERS = 1000


def spearman_screen(df: pd.DataFrame, target: str, draws: int = 2000, seed: int = 11) -> list[dict]:
    rng = np.random.default_rng(seed)
    d = df[df.renters_n >= MIN_RENTERS]
    out = []
    for f in list(SHARES) + ["medianincome", "rentcost"]:
        sub = d[[f, target]].dropna()
        rho = stats.spearmanr(sub[f], sub[target]).statistic
        boots = []
        for _ in range(draws):
            s = sub.iloc[rng.integers(0, len(sub), len(sub))]
            boots.append(stats.spearmanr(s[f], s[target]).statistic)
        lo, hi = np.nanpercentile(boots, [2.5, 97.5])
        out.append({"field": f, "label": LABELS.get(f, f), "rho": round(float(rho), 3),
                    "range_95": [round(float(lo), 3), round(float(hi), 3)], "n": len(sub),
                    "clear": bool(lo > 0 or hi < 0)})
    return sorted(out, key=lambda r: -abs(r["rho"]))


def _nb(y, X, exposure):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = sm.NegativeBinomial(y, X, exposure=exposure).fit(disp=0, maxiter=500)
    return m


def _irr_table(m, names):
    ci = m.conf_int()
    rows = []
    for n in names:
        rows.append({"field": n, "label": LABELS.get(n, n), "irr_per_sd": round(float(np.exp(m.params[n])), 3),
                     "range_95": [round(float(np.exp(ci.loc[n, 0])), 3), round(float(np.exp(ci.loc[n, 1])), 3)],
                     "p": round(float(m.pvalues[n]), 4)})
    return rows


def nb_models(df: pd.DataFrame, target: str = "eviction") -> dict:
    d = df[(df.renters_n > 0)].copy()
    fields = [f for f in SHARES if f != "renters"] + ["renters"]
    z = (d[fields] - d[fields].mean()) / d[fields].std()
    y, expo = d[target].astype(float), d["renters_n"].astype(float)
    uni = []
    for f in fields:
        X = sm.add_constant(z[[f]])
        m = _nb(y, X, expo)
        uni += _irr_table(m, [f])
    uni = sorted(uni, key=lambda r: -abs(np.log(r["irr_per_sd"])))

    X = sm.add_constant(z[MODEL_SET])
    multi = _nb(y, X, expo)
    vif = {f: round(float(variance_inflation_factor(X.values, i)), 2)
           for i, f in enumerate(X.columns) if f != "const"}
    pois = sm.GLM(y, X, family=sm.families.Poisson(), exposure=expo).fit()
    # Likelihood-ratio test of NB against Poisson (alpha = 0 on the boundary: halve p).
    lr = 2 * (multi.llf - pois.llf)
    p_over = 0.5 * stats.chi2.sf(lr, 1)
    null = _nb(y, np.ones((len(y), 1)), expo)
    pseudo_r2 = 1 - multi.llf / null.llf
    resid = (y - multi.predict(X, exposure=expo)) / np.sqrt(
        multi.predict(X, exposure=expo) * (1 + multi.params["alpha"] * multi.predict(X, exposure=expo)))
    d["pearson_resid"] = resid
    d["expected"] = multi.predict(X, exposure=expo)
    return {"target": target, "neighbourhoods": int(len(d)), "univariate": uni,
            "multivariable": {"fields": MODEL_SET, "irr": _irr_table(multi, MODEL_SET), "vif": vif,
                              "alpha": round(float(multi.params["alpha"]), 4),
                              "overdispersion_lr": round(float(lr), 1), "overdispersion_p": float(p_over),
                              "mcfadden_r2": round(float(pseudo_r2), 3), "aic": round(float(multi.aic), 1),
                              "poisson_aic": round(float(pois.aic), 1)},
            "_frame": d}


def rent_burden_check(df: pd.DataFrame) -> dict:
    d = df[df.renters_n >= MIN_RENTERS].dropna(subset=["rentburden", "young", "eviction_rate"])
    rho_by = stats.spearmanr(d.rentburden, d.young).statistic
    # Partial Spearman: rank-residualise both on young share.
    r = d[["rentburden", "young", "eviction_rate", "renterneed"]].rank()

    def resid(a, b):
        A = sm.add_constant(r[b])
        return sm.OLS(r[a], A).fit().resid

    part = stats.pearsonr(resid("rentburden", ["young"]), resid("eviction_rate", ["young"]))
    part2 = stats.pearsonr(resid("rentburden", ["young", "renterneed"]),
                           resid("eviction_rate", ["young", "renterneed"]))
    top = d.sort_values("rentburden", ascending=False).head(10)
    return {"rho_rentburden_young": round(float(rho_by), 3),
            "partial_rho_given_young": round(float(part.statistic), 3), "partial_p_given_young": round(float(part.pvalue), 4),
            "partial_rho_given_young_and_need": round(float(part2.statistic), 3),
            "partial_p_given_young_and_need": round(float(part2.pvalue), 4),
            "top10_rentburden": [{"zone": z, "name": n, "rentburden": round(rb, 1), "young": round(y, 1),
                                  "eviction_rate": round(e, 1)}
                                 for z, n, rb, y, e in top[["zone", "name", "rentburden", "young", "eviction_rate"]].values]}


def main() -> dict:
    con = connect()
    df = neighbourhood_table(con)
    nb_e = nb_models(df, "eviction")
    nb_n = nb_models(df, "nonpayment")
    frame = nb_e.pop("_frame")
    nb_n.pop("_frame")
    nbrs = neighbour_pairs()
    small = df[df.renters_n >= MIN_RENTERS]
    nia = df[df.renters_n > 0].groupby("nia").apply(
        lambda g: pd.Series({"neighbourhoods": len(g), "orders": g.eviction.sum(), "renters": g.renters_n.sum()}),
        include_groups=False)
    nia["rate"] = 1000 * nia.orders / nia.renters
    excess = frame.assign(ratio=frame.eviction / frame.expected).query("renters_n >= @MIN_RENTERS")
    out = {
        "question": "Which neighbourhood characteristics go with higher eviction-order rates?",
        "data": {"neighbourhoods": int(len(df)), "with_1000_renters": int(len(small)),
                 "orders_eviction": int(df.eviction.sum()), "orders_nonpayment": int(df.nonpayment.sum()),
                 "period": "LTB orders Jan-Jul 2026 over 2021 census renter households"},
        "spearman_eviction": spearman_screen(df, "eviction_rate"),
        "spearman_nonpayment": spearman_screen(df, "nonpayment_rate"),
        "nb_eviction": nb_e, "nb_nonpayment": nb_n,
        "spatial": {"rate_morans_i": morans_i(dict(zip(small.zone, small.eviction_rate)), nbrs),
                    "residual_morans_i": morans_i(dict(zip(frame.zone, frame.pearson_resid)), nbrs)},
        "rent_burden_check": rent_burden_check(df),
        "nia_comparison": {("nia" if k else "other"): {"neighbourhoods": int(v.neighbourhoods),
                                                         "rate_per_1000": round(float(v.rate), 1)}
                           for k, v in nia.iterrows()},
        "higher_than_expected": [
            {"zone": z, "name": n, "observed": int(o), "expected": round(float(e), 1), "ratio": round(float(o / e), 2)}
            for z, n, o, e in excess.sort_values("ratio", ascending=False).head(10)[
                ["zone", "name", "eviction", "expected"]].values],
        "lower_than_expected": [
            {"zone": z, "name": n, "observed": int(o), "expected": round(float(e), 1), "ratio": round(float(o / e), 2)}
            for z, n, o, e in excess.sort_values("ratio").head(10)[["zone", "name", "eviction", "expected"]].values],
        "caveats": ["Neighbourhood-level associations; they do not describe individual households.",
                    "2021 census shares against 2026 orders; neighbourhoods have changed since.",
                    "Orders, not filings: settled or withdrawn applications are missing.",
                    "Not causal: unmeasured factors (landlord type, building ownership) can drive both."],
    }
    frame[["zone", "name", "eviction", "expected", "pearson_resid"]].to_csv(
        write_result("who", out).with_name("who_neighbourhood_expected.csv"), index=False)
    return out


if __name__ == "__main__":
    import json
    r = main()
    print(json.dumps({k: r[k] for k in ("data", "spatial", "rent_burden_check", "nia_comparison")}, indent=2))
    print(json.dumps(r["nb_eviction"]["multivariable"], indent=2))
    for row in r["spearman_eviction"][:12]:
        print(row["field"], row["rho"], row["range_95"])
