"""CP-1.2: Q-format sweep of the fixed-point golden model.

For each benchmark and each candidate val_f (value/coef/knot fraction bits,
int32 storage), runs the fixed-point model on the test split and reports,
against the float golden model and against the true labels:

  max_abs_diff   max |y_fixed - y_float| (standardized units)
  rmse_float/fixed, r2_float/fixed, dr2 = r2_float - r2_fixed

CP-1.2 criterion: accuracy loss < 1% absolute, read as dr2 < 0.01 on every
benchmark. How the frozen format was chosen from the sweep is recorded in
docs/quantization-report.md.

Output: results/raw/phase1/cp1_2_qsweep_<tag>.csv
"""

import argparse
import csv
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kanrv_golden.kan_float import KanFloat  # noqa: E402
from kanrv_golden.kan_fixed import FixedConfig, KanFixed  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
EXPORTS = os.path.join(HERE, "..", "mapping", "exports")
RESULTS = os.path.join(HERE, "..", "..", "results", "raw", "phase1")

BENCHMARKS = ["airfoil", "wine", "toyfn"]
VAL_F_SWEEP = list(range(8, 21))  # CP-1.2: val_f in {8..20}


def r2(y_pred, y_true):
    ss_res = float(np.sum((y_pred - y_true) ** 2))
    ss_tot = float(np.sum((y_true - y_true.mean()) ** 2))
    return 1.0 - ss_res / ss_tot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True,
                    help="suffix for the evidence CSV (results/raw is "
                         "append-only)")
    ap.add_argument("--rec-f", default="28",
                    help="comma list of span-reciprocal fraction bits; 28 is "
                         "the CP-1.2 baseline, others are a secondary sweep")
    args = ap.parse_args()
    rec_fs = [int(v) for v in args.rec_f.split(",")]
    out = os.path.join(RESULTS, f"cp1_2_qsweep_{args.tag}.csv")
    if os.path.exists(out):
        sys.exit(f"refusing to overwrite {out}")
    os.makedirs(RESULTS, exist_ok=True)
    t_all = time.time()
    rows = []
    for name in BENCHMARKS:
        kfloat = KanFloat(os.path.join(EXPORTS, f"{name}_kan.npz"))
        d = np.load(os.path.join(EXPORTS, f"{name}_data.npz"))
        xt, yt = d["test_x"], d["test_y"]
        y_float = kfloat.forward(xt)[:, 0]
        r2_f = r2(y_float, yt)
        rmse_f = float(np.sqrt(np.mean((y_float - yt) ** 2)))
        for rf, vf in [(rf, vf) for rf in rec_fs for vf in VAL_F_SWEEP]:
            t0 = time.time()
            kfx = KanFixed(kfloat, FixedConfig(val_f=vf, rec_f=rf))
            y_fix = kfx.forward(xt)[:, 0]
            dmax = float(np.max(np.abs(y_fix - y_float)))
            rmse_x = float(np.sqrt(np.mean((y_fix - yt) ** 2)))
            r2_x = r2(y_fix, yt)
            rows.append(
                [name, vf, 14, rf, f"{dmax:.6e}", f"{rmse_f:.6f}",
                 f"{rmse_x:.6f}", f"{r2_f:.6f}", f"{r2_x:.6f}",
                 f"{r2_f - r2_x:.6f}"]
            )
            print(
                f"[{name}] Q{31-vf}.{vf} rec_f={rf}: max|d|={dmax:.3e} "
                f"r2_float={r2_f:.4f} r2_fixed={r2_x:.4f} "
                f"dr2={r2_f - r2_x:+.5f} ({time.time() - t0:.1f} s)",
                flush=True,
            )
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(
            ["benchmark", "val_f", "bas_f", "rec_f", "max_abs_diff_vs_float",
             "rmse_float", "rmse_fixed", "r2_float", "r2_fixed", "dr2"]
        )
        w.writerows(rows)
    print(f"wrote {out}; total {time.time() - t_all:.0f} s")


if __name__ == "__main__":
    main()
