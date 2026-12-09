"""Run every Pod 1 analysis and write reports/results/*.json (read by the dashboard API).

    python -m analysis.run              all analyses
    python -m analysis.run who forecast only some

Order matters only for speed; each analysis reads the events table through the
registered measures and indicators.
"""
from __future__ import annotations

import importlib
import sys
import time

ANALYSES = ["who", "types", "forecast", "hotspots", "big_picture", "other_pods", "hand_check", "nlp_quality", "signals"]


def main(argv=None) -> int:
    names = (argv if argv is not None else sys.argv[1:]) or ANALYSES
    for name in names:
        if name not in ANALYSES:
            print(f"unknown analysis {name!r}; choose from {ANALYSES}")
            return 2
        t = time.time()
        importlib.import_module(f"analysis.{name}").main()
        print(f"{name}: done in {time.time() - t:.0f}s -> reports/results/{name}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
