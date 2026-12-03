"""Parse kernel_run.sh console logs into CSV rows.

Usage: parse_bench.py OUT_CSV LOG [LOG ...]

One row per (log, record). Record types: TOTAL, SETUP, CALIB, REGION. Every row
carries the run's bench, variant, target, profile flag, sample count and
mismatch count, so a row is self-describing.
"""

import csv
import re
import sys

KV = re.compile(r"(\w+)=(\S+)")


def parse(path):
    head, run, rows = {}, {}, []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if line.startswith("KANRV "):
                head = dict(KV.findall(line))
            elif line.startswith("RUN "):
                run = dict(KV.findall(line))
            elif line.startswith(("TOTAL ", "SETUP ", "CALIB ", "REGION ")):
                parts = line.split()
                kind = parts[0]
                region = parts[1] if kind == "REGION" else ""
                rows.append({"kind": kind, "region": region,
                             **dict(KV.findall(line))})
    if not head or not run:
        raise SystemExit(f"{path}: incomplete log (no KANRV or RUN line)")
    out = []
    for r in rows:
        out.append({
            "bench": head["bench"], "variant": head["variant"],
            "target": run["target"], "profile": run["profile"],
            "samples": head["samples"], "mismatches": head["mismatches"],
            "exit": run["exit"], "kind": r["kind"], "region": r["region"],
            "cycles": r.get("cycles", ""), "instret": r.get("instret", ""),
            "probes": r.get("probes", ""), "log": path.split("/")[-1],
        })
    return out


def main():
    rows = []
    for p in sys.argv[2:]:
        try:
            rows += parse(p)
        except SystemExit as e:
            print(f"skipped {e}")
    with open(sys.argv[1], "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {sys.argv[1]}: {len(rows)} rows from {len(sys.argv) - 2} logs")


if __name__ == "__main__":
    main()
