"""Accuracy of the order-PDF extraction, measured on 60 random orders checked by reading each one.

    python -m analysis.hand_check     -> reports/results/hand_check.json

Inputs (git-ignored, data/nlp/review/):
- nlp_review_sheet_claude.csv: the 60 orders of `python -m etl.run nlp-review`, each field marked
  y/n against the order text, with a short reason for each n (no names);
- nlp_review_truth.json: the checked value of every field (the extracted value where it was right,
  the correct value where it was wrong).

"before" is the accuracy of the parser that was checked. "after" scores the values now in the
database against the same checked values, once they come from a newer parser. The fixes were
written from these same 60 orders, so "after" is optimistic; a fresh sample measures it fairly.
Only counts are written.
"""
from __future__ import annotations

import csv
import json
from collections import Counter

from etl.config import DATA_DIR
from etl.db import connect
from etl.pipelines.ltb_order_details import PARSER, SOURCE

from .common import write_result

REVIEW = DATA_DIR / "nlp" / "review"


def _norm(f: str, v):
    if v is None or v == "":
        return None
    if f == "grounds":
        return sorted(v)
    if f in ("arrears", "rent", "agi"):
        return round(float(v), 2)
    if f == "units":
        return int(v)
    return v


def _score(per_field: Counter, n: int, fields: list[str]) -> dict:
    right = sum(per_field[f] for f in fields)
    return {"orders": n, "fields_checked": n * len(fields), "fields_correct": right,
            "pct_correct": round(100 * right / (n * len(fields)), 1) if n else None,
            "by_field_pct": {f: round(100 * per_field[f] / n, 1) for f in fields} if n else {}}


def main() -> dict:
    sheet, truth_path = REVIEW / "nlp_review_sheet_claude.csv", REVIEW / "nlp_review_truth.json"
    if not sheet.exists() or not truth_path.exists():
        out = {"status": "not done", "how": "python -m etl.run nlp-review, then mark the sheet"}
        write_result("hand_check", out)
        return out
    rows = list(csv.DictReader(open(sheet, encoding="utf-8")))
    t = json.load(open(truth_path, encoding="utf-8"))
    fields, truth = t["fields"], t["truth"]

    before = Counter()
    full_before = 0
    for r in rows:
        ok = [r[f + "_ok"] == "y" for f in fields]
        before.update(f for f, good in zip(fields, ok) if good)
        full_before += all(ok)

    con = connect()
    now = {}
    for (p,) in con.execute(f"SELECT payload FROM events WHERE source=? AND json_extract(payload,'$.documentid') "
                            f"IN ({','.join('?' * len(truth))})", (SOURCE, *truth)):
        d = json.loads(p)
        now[d["documentid"]] = d
    parsers = Counter(d.get("parser") for d in now.values())
    after, full_after, wrong_after = Counter(), 0, Counter()
    for doc, tv in truth.items():
        d = now.get(doc, {})
        ok = [_norm(f, d.get(f)) == _norm(f, tv[f]) for f in fields]
        after.update(f for f, good in zip(fields, ok) if good)
        wrong_after.update(f for f, good in zip(fields, ok) if not good)
        full_after += all(ok)

    out = {
        "checked": t["checked"], "by": t["by"],
        "sample": "60 random parsed orders (python -m etl.run nlp-review, seed 7)",
        "before": {**_score(before, len(rows), fields), "parser": "rules-v5-ner", "orders_all_fields_right": full_before},
        "after": ({**_score(after, len(truth), fields), "parser": PARSER, "orders_all_fields_right": full_after,
                   "fields_still_wrong": dict(wrong_after)}
                  if parsers.get(PARSER) == len(truth) else
                  {"status": f"waiting for the full re-read with {PARSER}", "parsers_in_db": dict(parsers)}),
        "caveat": ("The fixes were written from these 60 orders, so 'after' is optimistic. The check was done by "
                   "Claude reading the masked text of each order, not by a person; a team member's check of a "
                   "fresh sample is the independent measure."),
    }
    write_result("hand_check", out)
    return out


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
