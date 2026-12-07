"""Time backend.analysis.analyze() on dataset 1 and print its findings table.

    python -m ml.time_analyze
"""
import sys
import time

from . import engine  # noqa: F401  (paths)
from backend import analysis, main

b = main.Building(name="Dataset 1")
for i in range(2):
    t = time.time()
    r = analysis.analyze(engine.HOURLY, engine.EQUIPMENT, b)
    print(f"analyze(): {time.time() - t:.1f} s", file=sys.stderr)
for e in r["episodes"]:
    print(e["start_date"], e["end_date"], e["part_of_day"], e["excess_kwh"], e["cause_class"],
          [(c["code"], c["p"]) for c in e["causes"]])
print("total", round(sum(e["excess_kwh"] for e in r["episodes"])))
