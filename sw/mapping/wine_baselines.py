"""Reference yardsticks for the Wine benchmark (not used for any selection).

Same 80/20 split and train-statistics standardization as
train_benchmarks.py. Reports the R2 of predicting the training mean (0 by
construction on the train side) and of ordinary least squares, on the
5-fold validation protocol of tune_wine.py and on the test split.
Output: results/raw/phase1/wine_baselines_<tag>.csv
"""
import argparse
import csv
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from train_benchmarks import load_benchmark  # noqa: E402

RESULTS = os.path.join(HERE, "..", "..", "results", "raw", "phase1")


def r2(p, y):
    return 1.0 - np.sum((p - y) ** 2) / np.sum((y - y.mean()) ** 2)


def ols(Xa, ya, Xb):
    A = np.c_[Xa, np.ones(len(Xa))]
    w, *_ = np.linalg.lstsq(A, ya, rcond=None)
    return np.c_[Xb, np.ones(len(Xb))] @ w


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    args = ap.parse_args()
    rng = np.random.default_rng(0)
    X, y = load_benchmark("wine", rng)
    idx = rng.permutation(len(X))
    tr, te = idx[: int(0.8 * len(X))], idx[int(0.8 * len(X)):]
    xm, xs = X[tr].mean(0), X[tr].std(0)
    ym, ys = y[tr].mean(), y[tr].std()
    Xs, Ys = (X - xm) / xs, (y - ym) / ys
    folds = np.array_split(np.random.default_rng(1).permutation(len(tr)), 5)
    rows = []
    for clip in (None, 3.0):
        Xc = Xs if clip is None else np.clip(Xs, -clip, clip)
        Xt, Yt = Xc[tr], Ys[tr]
        cv = []
        for f in range(5):
            fi = np.concatenate([folds[j] for j in range(5) if j != f])
            cv.append(r2(ols(Xt[fi], Yt[fi], Xt[folds[f]]), Yt[folds[f]]))
        test = r2(ols(Xt, Yt, Xc[te]), Ys[te])
        rows.append(["ols", clip, f"{np.mean(cv):.4f}", f"{np.std(cv):.4f}",
                     f"{test:.4f}"])
    rows.append(["train_mean", None, "", "",
                 f"{r2(np.zeros(len(te)), Ys[te]):.4f}"])
    out = os.path.join(RESULTS, f"wine_baselines_{args.tag}.csv")
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["model", "clip", "cv5_val_r2_mean", "cv5_val_r2_sd",
                    "test_r2"])
        w.writerows(rows)
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
