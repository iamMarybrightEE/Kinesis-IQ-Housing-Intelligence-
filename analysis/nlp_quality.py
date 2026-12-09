"""How well the order-PDF extraction works: coverage from the database plus the spot checks.

    python -m analysis.nlp_quality     -> reports/results/nlp_quality.json

Coverage is computed from the detail events (share of PDFs where each field was read).
Accuracy comes from two spot checks done while the rules were built (2026-11-30): the
extracted values of random orders were compared with the order text (names masked).
They were AI-assisted checks, recorded here as such; the team's own check uses the sheet
from `python -m etl.run nlp-review` and should replace these figures when done.
"""
from __future__ import annotations

import json
from collections import Counter

from etl.db import connect

from .common import write_result

# Spot checks (document id -> what was wrong, or "" when everything checked was right).
CHECK_ROUND_1 = {  # rules-v2, seed 2026; led to the operative-section rules of v3
    "parser": "rules-v2", "orders": 15, "outcome_correct": 10, "tenantpresent_correct": 13,
    "arrears_found_correct": "6 of 6",
    "errors": {"review order 1": "tenancy continues on conditions, labelled money",
               "review order 2": "tenancy continues on conditions, labelled money",
               "review order 3": "standard eviction labelled review (review wording elsewhere in text)",
               "review order 4": "eviction denied on payment conditions, labelled money",
               "review order 5": "review that replaced the order with an eviction, labelled review",
               "review order 6": "tenant attended, attendance not read"},
}
CHECK_ROUND_2 = {  # rules-v3, independent seed 77; led to the set-aside and arrears fixes of v4
    "parser": "rules-v3", "orders": 15, "outcome_correct": 14, "tenantpresent_correct": 13,
    "arrears_found_correct": "7 of 7 (2 stated amounts missed)",
    "errors": {"review order 7": "denied set-aside motion labelled setaside (fixed in v4: review)",
               "review order 8": "tenant absence at an earlier hearing read as presence",
               "review order 9": "arrears stated as '$X for arrears' missed (fixed in v4)"},
    "dropped_field": "owed (total payable): 3 of 6 values wrong, removed in v4",
}


def _hand_check():
    """The 60-order check (analysis/hand_check.py), if it has been run."""
    from .common import RESULTS_DIR
    p = RESULTS_DIR / "hand_check.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else "not done: python -m etl.run nlp-review"


def main() -> dict:
    con = connect()
    rows = [json.loads(r[0]) for r in con.execute(
        "SELECT payload FROM events WHERE source='ltb_order_details'")]
    parsed = [p for p in rows if p.get("parsed")]
    l1 = [p for p in parsed if "L1" in (p.get("applications") or []) and not p.get("multiunit")]
    l1_decided = [p for p in l1 if p.get("outcome") in ("eviction", "paymentplan", "money", "conditions")]
    multi = [p for p in parsed if p.get("multiunit")]
    granted = [p for p in multi if p.get("outcome") == "rentincrease"]

    def share(items, field):
        return round(sum(1 for p in items if p.get(field) is not None) / len(items), 3) if items else None

    out = {
        "pdfs": len(rows), "parsed": len(parsed),
        "no_text_layer": sum(1 for p in rows if p.get("parsed") is False),
        "read_by_ocr": sum(1 for p in parsed if p.get("ocr")),
        "scanned": sum(1 for p in rows if p.get("parsed") is False or p.get("ocr")),
        "parser": Counter(p.get("parser") for p in parsed).most_common(),
        "mode": Counter(p.get("stratum") for p in rows).most_common(),
        "coverage": {
            "hearing_read": share(parsed, "hearing"),
            "tenantpresent_read_when_hearing": share([p for p in parsed if p.get("hearing") not in (None, "none")], "tenantpresent"),
            "arrears_read_l1_decided": share(l1_decided, "arrears"),
            "rent_read_l1": share(l1, "rent"),
            "units_read_multiunit_granted": share(granted, "units"),
            "outcome_other_share": round(sum(1 for p in parsed if p.get("outcome") == "other") / len(parsed), 3) if parsed else None,
            "french_orders": sum(1 for p in parsed if p.get("french")),
        },
        "spot_checks": [CHECK_ROUND_1, CHECK_ROUND_2],
        "human_review": _hand_check(),
        "privacy": "names and units masked (etl/redact.py) before the rules read the text; text is parsed "
                   "in memory only; payload holds numbers and fixed category words; unit numbers are counted, "
                   "never stored",
    }
    write_result("nlp_quality", out)
    return out


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
