"""Phase 1: hyperparameter search for the Wine benchmark KAN.

The retrained Wine model ([11,4,1], lamb=1e-3, 40 LBFGS steps) scored test
R2 = -0.15: training loss fell while held-out loss rose from the first step
(phase1_train.log), i.e. it overfit. This script searches the training
settings. Width [11,4,1], G=5 and k=3 are fixed
decisions and are NOT searched.

Searched: optimizer (LBFGS / Adam), lamb, number of steps, input clipping
(none / +-3 sd), training seed.

Selection protocol (no test leakage):
  * The 80/20 train/test split is the one train_benchmarks.py uses
    (rng seed 0), so the test set is identical and is never loaded here.
  * The 80 % training part is split into K folds (rng seed 1). For each
    configuration the model is trained on K-1 folds and scored on the held-out
    fold, which pykan sees as its "test" set. pykan uses that set only for
    logging, so one run gives the held-out RMSE after every step. pykan's grid
    update schedule depends only on the step index (every 5 steps up to 50),
    not on the total step count, so the model after s steps of a 200-step run
    is the model a run of s steps would produce.
  * The score of (config, steps) is the mean held-out R2 over folds and
    seeds. The best is chosen by that mean alone. A configuration with any
    failed run (pykan raises when training diverges) is excluded.

Output: results/raw/phase1/wine_tuning_<tag>.csv (one row per
config x seed x fold x step) and a summary printed to stdout.
"""

import argparse
import collections
import csv
import itertools
import os
import sys
import time

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from train_benchmarks import load_benchmark  # noqa: E402

from kan import KAN  # noqa: E402

RESULTS = os.path.join(HERE, "..", "..", "results", "raw", "phase1")

CONFIGS = []
for clip, lamb in itertools.product([None, 3.0], [0.0, 1e-3, 1e-2, 1e-1]):
    CONFIGS.append({"opt": "LBFGS", "lr": 1.0, "steps": 30, "lamb": lamb,
                    "clip": clip})
for clip, lamb in itertools.product([None, 3.0], [0.0, 1e-2]):
    CONFIGS.append({"opt": "Adam", "lr": 1e-2, "steps": 200, "lamb": lamb,
                    "clip": clip})


def wine_train_split():
    """Exactly train_benchmarks.py's split; returns the training part only."""
    rng = np.random.default_rng(0)
    X, y = load_benchmark("wine", rng)
    idx = rng.permutation(len(X))
    tr = idx[: int(0.8 * len(X))]
    return X[tr], y[tr]


def select(paths):
    """Pick (config, steps) by mean held-out R2 over folds and seeds."""
    runs = collections.defaultdict(dict)  # cfg -> (seed, fold) -> {step: r2}
    for p in paths:
        with open(p) as fh:
            for r in csv.DictReader(fh):
                key = (int(r["seed"]), int(r["fold"]))
                runs[int(r["cfg"])].setdefault(key, {})[int(r["step"])] = \
                    float(r["val_r2"])
    best = None
    print("\nselection over", ", ".join(os.path.basename(p) for p in paths))
    for ci in sorted(runs):
        mat = np.array([[v[s] for s in sorted(v)] for v in runs[ci].values()])
        if not np.all(np.isfinite(mat)):
            n_bad = int(np.sum(~np.all(np.isfinite(mat), axis=1)))
            print(f"  cfg {ci:2d} {CONFIGS[ci]}: EXCLUDED, {n_bad}/{len(mat)} "
                  f"runs failed")
            continue
        mean = mat.mean(0)
        sb = int(np.argmax(mean))
        print(f"  cfg {ci:2d} {CONFIGS[ci]}: best mean val R2 {mean[sb]:.4f} "
              f"(sd {mat[:, sb].std():.4f}, n={len(mat)}) at step {sb + 1}")
        if best is None or mean[sb] > best[2]:
            best = (ci, sb + 1, mean[sb])
    ci, steps, score = best
    print(f"SELECTED cfg {ci}: {CONFIGS[ci]} steps={steps} "
          f"mean val R2={score:.4f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--start-cfg", type=int, default=0,
                    help="resume: skip configs below this index")
    ap.add_argument("--select-from", nargs="*", default=[],
                    help="earlier wine_tuning_*.csv files to include in the "
                         "final selection (resumed searches)")
    args = ap.parse_args()

    torch.set_num_threads(8)
    os.makedirs(RESULTS, exist_ok=True)
    Xtr, ytr = wine_train_split()
    # standardize on the full training part, as train_benchmarks.py does
    xm, xs = Xtr.mean(0), Xtr.std(0) + 1e-12
    ym, ys = ytr.mean(), ytr.std() + 1e-12
    Xs, Ys = (Xtr - xm) / xs, (ytr - ym) / ys
    folds = np.array_split(np.random.default_rng(1).permutation(len(Xs)),
                           args.folds)

    out = os.path.join(RESULTS, f"wine_tuning_{args.tag}.csv")
    if os.path.exists(out):
        sys.exit(f"refusing to overwrite {out}")
    fh = open(out, "w", newline="")
    w = csv.writer(fh)
    w.writerow(["cfg", "opt", "lr", "lamb", "clip", "seed", "fold", "step",
                "val_rmse", "val_r2"])
    t_all = time.time()
    for ci, c in enumerate(CONFIGS):
        if ci < args.start_cfg:
            continue
        t0 = time.time()
        Xc = Xs if c["clip"] is None else np.clip(Xs, -c["clip"], c["clip"])
        runs = []
        for seed, f in itertools.product(range(args.seeds), range(args.folds)):
            va = folds[f]
            fi = np.concatenate([folds[j] for j in range(args.folds) if j != f])
            ds = {
                "train_input": torch.tensor(Xc[fi], dtype=torch.float32),
                "train_label": torch.tensor(Ys[fi, None], dtype=torch.float32),
                "test_input": torch.tensor(Xc[va], dtype=torch.float32),
                "test_label": torch.tensor(Ys[va, None], dtype=torch.float32),
            }
            model = KAN(width=[11, 4, 1], grid=5, k=3, seed=seed,
                        auto_save=False, device="cpu")
            var = float(np.var(Ys[va]))
            try:
                res = model.fit(ds, opt=c["opt"], lr=c["lr"],
                                steps=c["steps"], lamb=c["lamb"], log=10**9)
                rmse = np.array(res["test_loss"], dtype=np.float64)
            except Exception as exc:  # pykan raises when training diverges
                print(f"[cfg {ci:2d}] seed {seed} fold {f}: FAILED "
                      f"({type(exc).__name__}: {exc})", flush=True)
                rmse = np.full(c["steps"], np.nan)
            r2 = 1.0 - rmse**2 / var
            runs.append(r2)
            for s in range(c["steps"]):
                w.writerow([ci, c["opt"], c["lr"], c["lamb"], c["clip"], seed,
                            f, s + 1, f"{rmse[s]:.6f}", f"{r2[s]:.6f}"])
        fh.flush()
        mean = np.array(runs).mean(0)
        sb = int(np.nanargmax(mean)) if np.any(np.isfinite(mean)) else 0
        print(f"[cfg {ci:2d}] {c}  best mean val R2={mean[sb]:.4f} at "
              f"step {sb + 1}; final-step {mean[-1]:.4f}; "
              f"{time.time() - t0:.0f} s", flush=True)
    fh.close()
    print(f"wrote {out}; search wall time {time.time() - t_all:.0f} s")
    select([out] + list(args.select_from))


if __name__ == "__main__":
    main()
