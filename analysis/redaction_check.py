"""Does PII masking (etl/redact.py) change what the rules extract, and does anything leak?

    python -m analysis.redaction_check [N]       -> reports/results/redaction_check.json

On N random cached order PDFs (default 300):
- the rules run on the raw text and on the masked text; every field is compared;
- leakage: after masking, (a) spaCy finds no PERSON left, (b) none of the party names found
  in the order's own "Between:" block survives anywhere, (c) no "Unit 123"-style id survives.
  Kept layout lines (page footers, file numbers, schedule headings) are checked apart: spaCy
  tags "Order Page" there, which is counted as layout_line_tags_kept, not as a name left.
Only counts are written. No text, name or unit number is printed or saved.
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

from etl.db import connect
from etl.pipelines.ltb_order_details import PDF_DIR, parse, pdf_text
from etl.redact import LAYOUT_LINE, UNIT_WORD, party_names, persons_left, redact, shapes_left

from .common import write_result

FIELDS = ("outcome", "hearing", "tenantpresent", "arrears", "rent", "agi", "units", "grounds", "consent",
          "voidable", "maintenance", "french")


def main(n: int = 300, seed: int = 11) -> dict:
    con = connect()
    apps = {}
    for (p,) in con.execute("SELECT payload FROM events WHERE source='ltb_orders'"):
        d = json.loads(p)
        apps[d["documentid"]] = d.get("applications") or []
    files = sorted(PDF_DIR.glob("*.pdf"))
    random.Random(seed).shuffle(files)
    same, differ, leaks, masked = Counter(), Counter(), Counter(), Counter()
    docs = 0
    for f in files:
        if docs >= n:
            break
        try:
            raw, _ = pdf_text(f.read_bytes())
        except Exception:
            continue
        if len(raw.strip()) < 200:
            continue
        docs += 1
        a = apps.get(f.stem, [])
        red, c = redact(raw)
        masked.update(c)
        before, after = parse(raw, a), parse(red, a)
        for k in FIELDS:
            (same if before.get(k) == after.get(k) else differ)[k] += 1
        # leakage checks on the masked text
        # Page footers, file numbers and schedule headings are kept on purpose (etl/redact.py LAYOUT_LINE);
        # spaCy still tags words like "Order Page" there, so those tags are counted apart from real text.
        layout = [(m.start(), m.end()) for m in LAYOUT_LINE.finditer(red)]
        found = persons_left(red)
        left = [(s, e) for s, e in found if not any(a <= s and e <= b for a, b in layout)]
        leaks["person_entities_left"] += len(left)
        leaks["docs_with_person_left"] += bool(left)
        leaks["layout_line_tags_kept"] += len(found) - len(left)
        tenants, landlords = party_names(raw)
        full = [x for x in tenants + landlords if " " in x]
        leaks["party_full_names_left"] += sum(
            1 for x in full if re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, x.split())) + r"(?!\w)", red, re.I))
        single = [x for x in tenants if " " not in x]   # surnames / given names, exact case
        leaks["tenant_single_names_left"] += sum(
            1 for x in single if re.search(r"(?<![\w\[])" + re.escape(x) + r"(?![\w\]])", red))
        leaks["docs_with_party_names_found"] += bool(tenants or landlords)
        leaks["name_shapes_left"] += shapes_left(red)
        leaks["unit_ids_left"] +=sum(1 for m in UNIT_WORD.finditer(red) if "[UNIT]" not in m.group(0))
    out = {"docs": docs, "seed": seed,
           "fields_identical_pct": {k: round(100 * same[k] / docs, 1) for k in FIELDS},
           "fields_changed": dict(differ),
           "leaks": dict(leaks),
           "masked_per_doc": {k: round(v / docs, 2) for k, v in masked.items()},
           "reading": ("Masking must not change the extraction (identical % near 100) and must leave no "
                       "PERSON entity, party full name or unit id in the text the rules read. A PERSON left "
                       "by spaCy's second pass is usually a false positive (a legal term or street name); "
                       "it is counted, not hidden.")}
    write_result("redaction_check", out)
    return out


if __name__ == "__main__":
    print(json.dumps(main(int(sys.argv[1]) if len(sys.argv) > 1 else 300), indent=1))
