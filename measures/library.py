"""Pod 1 measures. Import this module to register them.

Preliminary measures for the pipeline reports (section 5). Indicators that
combine several measures (e.g. orders per 1,000 renter households) should be
built from these calculators rather than re-implementing the formulas.
"""
from __future__ import annotations

from .registry import MeasureResult, register


@register(
    "ltb_order_count",
    source="ltb_orders", modality="ltb_order",
    description="Number of LTB orders issued in the window and place. "
                "Optional filters: params.applications keeps orders that include any listed "
                "type; params.flag keeps orders whose payload flag is true (eviction, "
                "nonpayment, rentowed); params.first_decisions_only drops Review and Amended "
                "orders; params.exclude_multiunit drops building-wide orders.",
    applications=None,
    flag=None,
    first_decisions_only=False,
    exclude_multiunit=False,
)
def ltb_order_count(inputs, context, params):
    from etl.pipelines.ltb_orders import FIRST_DECISIONS

    wanted = set(params.get("applications") or [])

    def keep(p):
        if wanted and not wanted & set(p.get("applications") or []):
            return False
        if params.get("flag") and not p.get(params["flag"]):
            return False
        if params.get("first_decisions_only") and p.get("doctype") not in FIRST_DECISIONS:
            return False
        return not (params.get("exclude_multiunit") and p.get("multiunit"))

    n = sum(1 for e in inputs if keep(e["payload"]))
    filters = {k: params[k] for k in ("applications", "flag", "first_decisions_only",
                                      "exclude_multiunit") if params.get(k)}
    return MeasureResult(n, diagnostics={"orders_in_window": len(inputs), "filter": filters or "all"})


@register(
    "ltb_nonpayment_share",
    source="ltb_orders", modality="ltb_order",
    description="Share of LTB orders that include an L1 (non-payment of rent) application.",
)
def ltb_nonpayment_share(inputs, context, params):
    if not inputs:
        return MeasureResult(None, diagnostics={"n": 0, "reason": "no orders in window"})
    k = sum(1 for e in inputs if e["payload"].get("nonpayment"))
    return MeasureResult(round(k / len(inputs), 4), diagnostics={"n": len(inputs), "nonpayment": k})


@register(
    "census_value",
    source="neighbourhood_profiles", modality="census_profile",
    description="Sum (counts) or weighted mean (percentages: tenant shares by renters, "
                "low income and unemployment by population) of a census payload field "
                "for the site. params.field names the payload field. For a ward, each "
                "neighbourhood counts by the share of its address points inside that ward.",
    site_filter=False,
    field="renters",
)
def census_value(inputs, context, params):
    from etl.geo import neighbourhood_ward_weights

    f = params["field"]
    # Each percentage is averaged with weights matching its census denominator:
    # tenant-household shares by renter households; low income (share of people)
    # and unemployment (share of the labour force, not stored) by population.
    pct_weight = {"subsidized": "renters", "rentburden": "renters", "renterneed": "renters",
                  "lowincome": "population", "unemployment": "population"}
    wfield = pct_weight.get(f, "renters")
    site = context.get("site_id")
    if site and not context.get("zone"):
        weights = neighbourhood_ward_weights()
        share = lambda e: weights.get(e["zone"], {}).get(site, 0.0)
    else:
        share = lambda e: 1.0
    vals = [(e["payload"].get(f), e["payload"].get(wfield) or 0, share(e)) for e in inputs]
    vals = [v for v in vals if v[2] > 0]
    present = [v for v in vals if v[0] is not None]
    missing = len(vals) - len(present)
    diag = {"neighbourhoods": len(vals), "missing_count": missing,
            "split_neighbourhoods": sum(1 for v in vals if v[2] < 1)}
    if not present:
        return MeasureResult(None, diagnostics=diag)
    if f in pct_weight:
        wsum = sum(w * s for _, w, s in present)
        value = round(sum(v * w * s for v, w, s in present) / wsum, 2) if wsum else None
        diag["weighting"] = f"{wfield} x share of neighbourhood in site"
    elif f == "medianincome":
        if len(present) == 1 and present[0][2] == 1:
            value = present[0][0]
        else:
            value = None
            diag["reason"] = "medians cannot be summed or averaged across neighbourhoods"
    else:
        value = round(sum(v * s for v, _, s in present), 1)
    if diag["split_neighbourhoods"]:
        diag["note"] = ("neighbourhoods crossing the ward line are split by the share of their "
                        "City address points in the ward (a proxy for where residents live)")
    return MeasureResult(value, confidence=1 - missing / len(vals), diagnostics=diag)


# Pod 1 decision (2026-11-19): two rates, one per project. Both count first decisions
# only (a case is not counted again for its review or amended order) and leave out
# building-wide orders. "all" (every LTB order) is background only.
RATE_KINDS = {
    "eviction": {"flag": "eviction", "first_decisions_only": True, "exclude_multiunit": True},
    "nonpayment": {"flag": "nonpayment", "first_decisions_only": True, "exclude_multiunit": True},
    "all": {},
}


def orders_per_1000_renters(con, context, kind: str):
    """Indicator: LTB orders per 1,000 renter households (2021 census) for a ward,
    a neighbourhood (context["zone"]) or the city.

    kind="eviction" (Project 1: L1, L2 or L4 orders), kind="nonpayment" (Project 3:
    L1 orders, the lead's financial-distress measure) or kind="all" (background).
    Built from the two registered measures; no formula of its own beyond the ratio."""
    from .registry import calculate

    if kind not in RATE_KINDS:
        raise ValueError(f"kind must be one of {sorted(RATE_KINDS)}")
    orders = calculate(con, "ltb_order_count", context, RATE_KINDS[kind])
    renters = calculate(con, "census_value", {"site_id": context.get("site_id"),
                                              "zone": context.get("zone")}, {"field": "renters"})
    if not renters.value:
        return MeasureResult(None, diagnostics={"reason": "no renter households"})
    k, r = orders.value, renters.value
    lo, hi = _poisson_95(k)
    small = k < MIN_ORDERS or r < MIN_RENTERS
    return MeasureResult(
        round(k / r * 1000, 1),
        confidence=0.5 if small else 1.0,
        diagnostics={"kind": kind, "orders": k, "renters": r,
                     "range_95": [round(lo / r * 1000, 1), round(hi / r * 1000, 1)],
                     "low_confidence": small,
                     "period": _order_period(con, context) + " orders over 2021 renter households "
                               "(not annualised)",
                     "census": renters.diagnostics})


# Rates resting on fewer orders or renters than this are flagged low_confidence:
# their 95% range is wide, so ranks between such places should not be read.
MIN_ORDERS = 50
MIN_RENTERS = 1000


def _poisson_95(k: int) -> tuple[float, float]:
    """Approximate 95% range of a Poisson count (Byar's method; no SciPy needed)."""
    import math
    if k <= 0:
        return 0.0, 3.69
    lo = k * (1 - 1 / (9 * k) - 1.96 / (3 * math.sqrt(k))) ** 3
    k1 = k + 1
    hi = k1 * (1 - 1 / (9 * k1) + 1.96 / (3 * math.sqrt(k1))) ** 3
    return lo, hi


def _order_period(con, context) -> str:
    """First and last order date in the window (Toronto local dates)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    sql = "SELECT MIN(event_time), MAX(event_time) FROM events WHERE source='ltb_orders'"
    args = []
    for key, op in (("start", ">="), ("end", "<")):
        if context.get(key):
            sql += f" AND event_time {op} ?"
            args.append(context[key])
    first, last = con.execute(sql, args).fetchone()
    if not first:
        return "no"
    local = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(  # noqa: E731
        ZoneInfo("America/Toronto")).date().isoformat()
    return f"{local(first)} to {local(last)}"
