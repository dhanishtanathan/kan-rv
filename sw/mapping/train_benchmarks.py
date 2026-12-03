"""Phase 1: train the three benchmark KANs, export tables, and run the
CP-1.1 float-golden match check.

Benchmarks (two UCI tabular regressions and one function regression):
  airfoil  — UCI Airfoil Self-Noise (1503 x 5 -> SPL dB)
  wine     — UCI Wine Quality, red (1599 x 11 -> quality)
  toyfn    — f(x1,x2) = exp(sin(pi*x1) + x2^2) on [-1,1]^2 (KAN-paper toy)

Features and labels are z-score standardized on train statistics. Grids are
left adaptive (pykan default grid updates) so knots end up non-uniform —
interval location stays a real workload for the kernels.

Outputs (sw/mapping/exports/):
  <name>_kan.npz    quantization-ready tables (export_pykan format)
  <name>_data.npz   standardized train/test splits + scaler stats
  <name>_sd.pt      torch state_dict (reproducibility)
CP-1.1 evidence: results/raw/phase1/cp1_1_float_match.csv
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.request

import numpy as np
import torch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "golden"))
from kanrv_golden.kan_float import KanFloat  # noqa: E402
from export_pykan import export_model  # noqa: E402

from kan import KAN  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
EXPORTS = os.path.join(HERE, "exports")
RESULTS = os.path.join(HERE, "..", "..", "results", "raw", "phase1")

CP11_ABS_TOL = 2e-4  # float32 (pykan) vs float64 (golden), standardized units

URLS = {
    "airfoil": "https://archive.ics.uci.edu/ml/machine-learning-databases/00291/airfoil_self_noise.dat",
    "wine": "https://archive.ics.uci.edu/ml/machine-learning-databases/wine-quality/winequality-red.csv",
}


def fetch(name):
    os.makedirs(DATA, exist_ok=True)
    dst = os.path.join(DATA, os.path.basename(URLS[name]))
    if not os.path.exists(dst):
        print(f"[data] downloading {URLS[name]}")
        urllib.request.urlretrieve(URLS[name], dst)
    return dst


def load_benchmark(name, rng):
    if name == "airfoil":
        raw = np.loadtxt(fetch("airfoil"))
        X, y = raw[:, :5], raw[:, 5]
    elif name == "wine":
        raw = np.genfromtxt(fetch("wine"), delimiter=";", skip_header=1)
        X, y = raw[:, :11], raw[:, 11]
    elif name == "toyfn":
        X = rng.uniform(-1, 1, size=(3000, 2))
        y = np.exp(np.sin(np.pi * X[:, 0]) + X[:, 1] ** 2)
    else:
        raise ValueError(name)
    return X, y


# wine: [11,8,1] with lamb=0 overfit badly (train 0.42 / test 1.33, R2=-0.66;
# phase1_train.attempt1-wine-overfit.log); [11,4,1] with lamb=1e-3 and 40
# LBFGS steps still overfit (test R2 -0.15, phase1_train.log). The settings
# below were selected by tune_wine.py on validation folds of the training
# split only (wine_tuning_20261203a/20261204b.csv): Adam, lr 1e-2,
# lamb 1e-2, inputs clipped to +-3 sd, 42 steps.
BENCH = {
    "airfoil": {"width": [5, 8, 1], "steps": 40, "lamb": 0.0},
    "wine": {"width": [11, 4, 1], "steps": 42, "lamb": 1e-2, "opt": "Adam",
             "lr": 1e-2, "clip": 3.0},
    "toyfn": {"width": [2, 5, 1], "steps": 40, "lamb": 0.0},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="",
                    help="suffix for the evidence CSV (results/raw is "
                         "append-only, so re-runs must not overwrite)")
    args = ap.parse_args()
    torch.set_num_threads(8)
    os.makedirs(EXPORTS, exist_ok=True)
    os.makedirs(RESULTS, exist_ok=True)
    rows = []
    metrics = {}

    for name, cfgb in BENCH.items():
        print(f"\n=== {name}: width={cfgb['width']} grid=5 k=3 ===")
        rng = np.random.default_rng(0)
        torch.manual_seed(0)
        X, y = load_benchmark(name, rng)
        n = len(X)
        idx = rng.permutation(n)
        n_tr = int(0.8 * n)
        tr, te = idx[:n_tr], idx[n_tr:]
        xm, xs = X[tr].mean(0), X[tr].std(0) + 1e-12
        ym, ys = y[tr].mean(), y[tr].std() + 1e-12
        Xs, ys_ = (X - xm) / xs, (y - ym) / ys
        if cfgb.get("clip") is not None:
            # host-side preprocessing, before quantization: clip standardized
            # features to +-clip sd (train statistics). Stored clipped in
            # <name>_data.npz so every later consumer sees the same inputs.
            Xs = np.clip(Xs, -cfgb["clip"], cfgb["clip"])

        dataset = {
            "train_input": torch.tensor(Xs[tr], dtype=torch.float32),
            "train_label": torch.tensor(
                ys_[tr, None], dtype=torch.float32
            ),
            "test_input": torch.tensor(Xs[te], dtype=torch.float32),
            "test_label": torch.tensor(ys_[te, None], dtype=torch.float32),
        }

        model = KAN(
            width=cfgb["width"], grid=5, k=3, seed=0, auto_save=False,
            device="cpu",
        )
        t_fit = time.time()
        model.fit(dataset, opt=cfgb.get("opt", "LBFGS"),
                  lr=cfgb.get("lr", 1.0), steps=cfgb["steps"],
                  lamb=cfgb["lamb"])
        print(f"[{name}] fit wall time {time.time() - t_fit:.1f} s")

        with torch.no_grad():
            y_pk = model(dataset["test_input"]).cpu().numpy()[:, 0]

        rmse_s = float(np.sqrt(np.mean((y_pk - ys_[te]) ** 2)))
        ss_res = float(np.sum((y_pk - ys_[te]) ** 2))
        ss_tot = float(np.sum((ys_[te] - ys_[te].mean()) ** 2))
        r2 = 1.0 - ss_res / ss_tot
        print(f"[{name}] pykan test RMSE(std)={rmse_s:.4f}  R2={r2:.4f}")

        kan_npz = os.path.join(EXPORTS, f"{name}_kan.npz")
        export_model(model, kan_npz)
        torch.save(model.state_dict(), os.path.join(EXPORTS, f"{name}_sd.pt"))
        np.savez(
            os.path.join(EXPORTS, f"{name}_data.npz"),
            train_x=Xs[tr], train_y=ys_[tr], test_x=Xs[te], test_y=ys_[te],
            x_mean=xm, x_std=xs, y_mean=ym, y_std=ys,
        )

        golden = KanFloat(kan_npz)
        y_np = golden.forward(Xs[te])[:, 0]
        dmax = float(np.max(np.abs(y_np - y_pk)))
        dmean = float(np.mean(np.abs(y_np - y_pk)))
        ok = dmax < CP11_ABS_TOL
        print(
            f"[{name}] CP-1.1 golden-vs-pykan: max|d|={dmax:.3e} "
            f"mean|d|={dmean:.3e} tol={CP11_ABS_TOL:.1e} "
            f"{'PASS' if ok else 'FAIL'}"
        )
        rows.append(
            [name, len(te), f"{dmax:.6e}", f"{dmean:.6e}",
             f"{CP11_ABS_TOL:.1e}", "PASS" if ok else "FAIL",
             f"{rmse_s:.6f}", f"{r2:.6f}"]
        )
        metrics[name] = {
            "rmse_std": rmse_s, "r2": r2, "rmse_orig": rmse_s * float(ys),
            "n_train": int(n_tr), "n_test": int(n - n_tr),
            "width": cfgb["width"], "grid": 5, "k": 3,
            "steps": cfgb["steps"], "lamb": cfgb["lamb"],
            "opt": cfgb.get("opt", "LBFGS"), "lr": cfgb.get("lr", 1.0),
            "clip": cfgb.get("clip"),
        }

    suffix = f"_{args.tag}" if args.tag else ""
    out_csv = os.path.join(RESULTS, f"cp1_1_float_match{suffix}.csv")
    if args.tag and os.path.exists(out_csv):
        sys.exit(f"refusing to overwrite {out_csv}")
    with open(out_csv, "w",
              newline="") as fh:
        w = csv.writer(fh)
        w.writerow(
            ["benchmark", "n_test", "max_abs_diff", "mean_abs_diff",
             "abs_tolerance", "cp1_1", "pykan_test_rmse_std", "pykan_test_r2"]
        )
        w.writerows(rows)
    with open(os.path.join(EXPORTS, "metrics.json"), "w") as fh:
        json.dump(metrics, fh, indent=2)

    n_fail = sum(1 for r in rows if r[5] != "PASS")
    print(f"\nCP-1.1 overall: {'PASS' if n_fail == 0 else f'FAIL ({n_fail})'}")
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
