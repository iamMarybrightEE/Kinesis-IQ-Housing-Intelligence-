"""Project 3 - where will eviction orders spike? Ward forecasts, tested before they are trusted.

    python -m analysis.forecast        -> reports/results/forecast.json

Target: eviction orders (registered preset "eviction": L1/L2/L4 first decisions, building-wide
orders left out) per ward in the NEXT 4 WEEKS, from weekly counts (Monday weeks, Toronto time).

Methods compared on the same rolling-origin back-test (train only on windows that ended
before the forecast origin; never on the future):
    last4        last 4 weeks x 1                      (persistence)
    last8        mean of last 8 weeks x 4
    wardmean     ward's mean weekly count so far x 4   (Pod 4's best method)
    nbglm        negative binomial GLM pooled over wards: log(last 4 wk), log(last 12 wk),
                 vulnerability index, log renters (+ optional context signals)
    gbm          gradient boosting with Poisson loss on the same inputs (the ML candidate)
    ensemble     weighted average of the five above; each method's weight is 1 / its mean absolute
                 error on earlier origins only (targets that had ended by the forecast origin), so the
                 weights never use the future. Equal weights until an earlier origin can be scored.

The brief allows ML only with a business reason and only if it predicts better than
standard statistics. gbm is kept in the results only to show whether it does.

Spike: next-4-week count at least 25% above the ward's own pace over the previous 12 weeks.
Spike probabilities come from the negative binomial predictive distribution; their quality is
the Brier score against the base rate (climatology).

Honest limit: 29 weeks of 2026 orders. The back-test has few origins, nothing can be said
about seasonality, and orders arrive after the distress they reflect (see dataset scope).
"""
from __future__ import annotations

import math
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from sklearn.ensemble import HistGradientBoostingRegressor

from etl.db import connect
from measures.indicators import compute, count
from measures.registry import calculate
from measures.series import data_window, periods

from .common import RESULTS_DIR, write_result

HORIZON = 4          # weeks ahead
SPIKE = 1.25         # 25% above own recent pace
WARDS = [f"ward_{i:02d}" for i in range(1, 26)]


def weekly_panel(con, preset: str = "eviction") -> pd.DataFrame:
    first, end = data_window(con)
    weeks = periods(first, end, "week")
    rows = []
    for w in WARDS:
        for i, p in enumerate(weeks):
            rows.append({"ward": w, "t": i, "week": p["label"],
                         "y": count(con, preset, {"site_id": w, "start": p["start"], "end": p["end"]}).value or 0})
    df = pd.DataFrame(rows)
    static = {w: {"vuln": compute(con, "vulnerability_index", {"site_id": w}).value,
                  "renters": calculate(con, "census_value", {"site_id": w}, {"field": "renters"}).value}
              for w in WARDS}
    df["vuln"] = df.ward.map(lambda w: static[w]["vuln"])
    df["log_renters"] = df.ward.map(lambda w: math.log(static[w]["renters"]))
    return df


def add_features(df: pd.DataFrame, context: pd.DataFrame | None = None) -> pd.DataFrame:
    df = df.sort_values(["ward", "t"]).copy()
    g = df.groupby("ward")["y"]
    df["last4"] = g.transform(lambda s: s.rolling(4).sum())
    df["last8"] = g.transform(lambda s: s.rolling(8).mean() * 4)
    df["last12"] = g.transform(lambda s: s.rolling(12).mean() * 4)
    df["wardmean"] = g.transform(lambda s: s.expanding().mean() * 4)
    df["target"] = g.transform(lambda s: s[::-1].rolling(HORIZON).sum()[::-1].shift(-1))
    df["spike"] = (df["target"] >= SPIKE * df["last12"]).astype(float).where(df["target"].notna() & df["last12"].notna())
    if context is not None:
        df = df.merge(context, on=["ward", "t"], how="left")
    return df


def _X(d, ctx_cols):
    X = pd.DataFrame({"l4": np.log1p(d["last4"]), "l12": np.log1p(d["last12"]),
                      "vuln": d["vuln"], "lr": d["log_renters"]})
    for c in ctx_cols:
        X[c] = np.log1p(d[c].fillna(0))
    return sm.add_constant(X, has_constant="add")


def _fit_nb(train, ctx_cols):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return sm.NegativeBinomial(train["target"], _X(train, ctx_cols)).fit(disp=0, maxiter=300)


def _nb_dist(mu, alpha):
    n = 1 / alpha
    p = n / (n + mu)
    return stats.nbinom(n, p)


def backtest(df: pd.DataFrame, ctx_cols: list[str] | None = None, first_origin: int = 16) -> dict:
    ctx_cols = ctx_cols or []
    usable = df.dropna(subset=["last12", "target"])
    origins = sorted(t for t in usable.t.unique() if t >= first_origin)
    preds = []
    for o in origins:
        # Train rows: their 4-week target must have ENDED by the origin week.
        train = usable[usable.t + HORIZON <= o]
        test = usable[usable.t == o]
        if len(train) < 50 or test.empty:
            continue
        nb = _fit_nb(train, ctx_cols)
        alpha = float(nb.params["alpha"])
        mu = nb.predict(_X(test, ctx_cols))
        gbm = HistGradientBoostingRegressor(loss="poisson", max_iter=200, learning_rate=0.05,
                                            max_depth=3, random_state=0)
        gbm.fit(_X(train, ctx_cols).drop(columns="const"), train["target"])
        g = gbm.predict(_X(test, ctx_cols).drop(columns="const"))
        for (_, r), m, gb in zip(test.iterrows(), mu, g):
            dist = _nb_dist(m, alpha)
            thresh = math.ceil(SPIKE * r["last12"])
            preds.append({"origin": int(o), "ward": r["ward"], "actual": r["target"], "spike": r["spike"],
                          "last4": r["last4"], "last8": r["last8"], "wardmean": r["wardmean"],
                          "nbglm": float(m), "gbm": float(gb),
                          "lo80": float(dist.ppf(0.1)), "hi80": float(dist.ppf(0.9)),
                          "p_spike": float(dist.sf(thresh - 1))})
    P = pd.DataFrame(preds)
    P, weights = add_ensemble(P)
    methods = ["last4", "last8", "wardmean", "nbglm", "gbm", "ensemble"]
    scores = {}
    for m in methods:
        err = P[m] - P["actual"]
        scores[m] = {"mae": round(float(err.abs().mean()), 2), "rmse": round(float(np.sqrt((err ** 2).mean())), 2),
                     "mape_pct": round(float((err.abs() / P["actual"].clip(lower=1)).mean() * 100), 1)}
    # Is the best model better than the best baseline more often than chance? (paired, by origin)
    best_base = min(("last4", "last8", "wardmean"), key=lambda m: scores[m]["mae"])
    d = (P["nbglm"] - P["actual"]).abs() - (P[best_base] - P["actual"]).abs()
    by_origin = d.groupby(P["origin"]).mean()
    wil = stats.wilcoxon(by_origin) if len(by_origin) >= 6 and by_origin.abs().sum() > 0 else None
    base_rate = float(P["spike"].mean())
    brier = float(((P["p_spike"] - P["spike"]) ** 2).mean())
    brier_clim = float(((base_rate - P["spike"]) ** 2).mean())
    coverage = float(((P["actual"] >= P["lo80"]) & (P["actual"] <= P["hi80"])).mean())
    return {"origins": [int(x) for x in sorted(P.origin.unique())], "predictions": len(P),
            "scores": scores, "best_baseline": best_base,
            "nbglm_vs_best_baseline": {"mean_abs_error_difference": round(float(d.mean()), 2),
                                       "wilcoxon_p_by_origin": None if wil is None else round(float(wil.pvalue), 4)},
            "ensemble_weights_last_origin": weights,
            "interval_80_coverage": round(coverage, 3),
            "spike": {"definition": f"next {HORIZON} weeks >= {SPIKE:.2f} x own pace over previous 12 weeks",
                      "base_rate": round(base_rate, 3), "brier_nbglm": round(brier, 4),
                      "brier_climatology": round(brier_clim, 4),
                      "skill_vs_climatology": round(1 - brier / brier_clim, 3) if brier_clim else None},
            "_P": P}


MEMBERS = ["last4", "last8", "wardmean", "nbglm", "gbm"]


def add_ensemble(P: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Inverse-error weighted ensemble of the five methods, with past-only weights.

    At origin o, a method's weight is 1 / its MAE over the forecasts made at origins o' whose
    4-week target had ended by o (o' + HORIZON <= o). Before any such origin exists, all methods
    weigh the same."""
    P = P.copy()
    P["ensemble"] = np.nan
    weights = {}
    for o in sorted(P.origin.unique()):
        past = P[P.origin + HORIZON <= o]
        if past.empty:
            w = {m: 1.0 for m in MEMBERS}
        else:
            w = {m: 1 / max(float((past[m] - past["actual"]).abs().mean()), 1e-6) for m in MEMBERS}
        total = sum(w.values())
        w = {m: v / total for m, v in w.items()}
        rows = P.origin == o
        P.loc[rows, "ensemble"] = sum(P.loc[rows, m] * w[m] for m in MEMBERS)
        weights = {m: round(v, 3) for m, v in w.items()}
    return P, weights


def nowcast(df: pd.DataFrame, ctx_cols: list[str] | None = None) -> list[dict]:
    """Forecast the 4 weeks after the last complete week, per ward."""
    ctx_cols = ctx_cols or []
    usable = df.dropna(subset=["last12", "target"])
    nb = _fit_nb(usable, ctx_cols)
    alpha = float(nb.params["alpha"])
    last = df[df.t == df.t.max()].dropna(subset=["last12"])
    mu = nb.predict(_X(last, ctx_cols))
    out = []
    for (_, r), m in zip(last.iterrows(), mu):
        dist = _nb_dist(m, alpha)
        thresh = math.ceil(SPIKE * r["last12"])
        out.append({"ward": r["ward"], "from_week_after": r["week"], "expected": round(float(m), 1),
                    "range_80": [int(dist.ppf(0.1)), int(dist.ppf(0.9))],
                    "recent_pace_4wk": round(float(r["last12"]), 1),
                    "p_spike": round(float(dist.sf(thresh - 1)), 3)})
    return sorted(out, key=lambda x: -x["p_spike"])


def main(context: pd.DataFrame | None = None, ctx_cols: list[str] | None = None) -> dict:
    con = connect()
    out = {"target": f"eviction orders per ward, next {HORIZON} weeks"}
    for preset in ("eviction", "nonpayment"):
        df = add_features(weekly_panel(con, preset), context)
        bt = backtest(df, [])
        P = bt.pop("_P")
        res = {"weeks": int(df.t.max() + 1), "backtest": bt, "nowcast": nowcast(df, [])}
        if ctx_cols:
            bt2 = backtest(df, ctx_cols)
            bt2.pop("_P")
            res["with_context"] = {"signals": ctx_cols, "backtest": bt2}
        if preset == "eviction":
            RESULTS_DIR.mkdir(parents=True, exist_ok=True)
            P.to_csv(RESULTS_DIR / "forecast_backtest_eviction.csv", index=False)
        out[preset] = res
    out["ml_decision"] = _ml_decision(out["eviction"]["backtest"])
    write_result("forecast", out)
    return out


def _ml_decision(bt: dict) -> str:
    s = bt["scores"]
    learned = ("nbglm", "gbm", "ensemble")
    simple = ("last4", "last8", "wardmean")
    best_simple = min(simple, key=lambda m: s[m]["mae"])
    best_learned = min(learned, key=lambda m: s[m]["mae"])
    trained = (f"Two models were trained and validated on a rolling-origin back-test "
               f"({bt['predictions']} ward forecasts, no look-ahead): a negative-binomial GLM "
               f"(MAE {s['nbglm']['mae']}) and gradient boosting (MAE {s['gbm']['mae']}). An ensemble that "
               f"weights all five methods by their past error (weights from earlier origins only) reached "
               f"MAE {s['ensemble']['mae']}. ")
    if s[best_learned]["mae"] < s[best_simple]["mae"] * 0.95:
        return trained + (f"{best_learned} beats the best simple baseline ({best_simple}, MAE "
                          f"{s[best_simple]['mae']}) by more than 5%, so it is the forecaster used.")
    return trained + (f"None beats the simple baseline ({best_simple}, MAE {s[best_simple]['mae']}) by "
                      "the 5% margin set in advance, so no learned model is claimed as an improvement; "
                      "the GLM is kept for what the baseline cannot give, an 80% range and a spike "
                      "probability. The brief accepts ML where it adds predictive value; here it does "
                      "not yet, and the back-test reruns as data accrues.")


if __name__ == "__main__":
    import json
    r = main()
    for k in ("eviction", "nonpayment"):
        print(k, json.dumps(r[k]["backtest"], indent=1)[:1500])
        print(r[k]["nowcast"][:5])
    print(r["ml_decision"])
