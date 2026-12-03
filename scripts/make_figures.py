"""Regenerate the figures and summary tables from results/raw/.

Usage: python scripts/make_figures.py
Writes results/figures/*.png and results/summary.md. Reads only files under
results/raw/; nothing is typed in by hand.
"""

import csv
import glob
import os
import re
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RAW = os.path.join(ROOT, "results", "raw")
FIG = os.path.join(ROOT, "results", "figures")
BENCHES = ["airfoil", "wine", "toyfn"]
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
INK, INK2, GRID = "#1f1f1f", "#6b6b6b", "#e6e6e6"

plt.rcParams.update({
    "font.size": 9, "axes.edgecolor": INK2, "axes.labelcolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "axes.axisbelow": True, "legend.frameon": False,
    "savefig.dpi": 160, "savefig.bbox": "tight",
})


def rows(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def runs(pattern):
    out = []
    for p in sorted(glob.glob(os.path.join(RAW, pattern))):
        out += rows(p)
    return out


def total(rs, bench, variant, target, profile="0"):
    for r in rs:
        if (r["bench"], r["variant"], r["target"], r["profile"], r["kind"]) == \
                (bench, variant, target, profile, "TOTAL"):
            return int(r["cycles"]), int(r["instret"]), int(r["samples"]), \
                int(r["mismatches"])
    return None


def kv(r, kind):
    for x in r:
        if x["kind"] == kind:
            return x
    return None


# ---------------------------------------------------------------- data
qs = rows(os.path.join(RAW, "phase1", "cp1_2_qsweep_20261204.csv"))
p2 = runs("phase2/20261204/runs.csv")
p3 = runs("phase3/20261204/runs.csv")
p4 = runs("phase4/20261204/runs.csv") + runs("phase4/20261204_it4/runs.csv")
p5 = runs("phase5/20261204_core/runs.csv")
mix = rows(os.path.join(RAW, "phase4", "20261204_mix", "mix.csv"))
RVV = ["rvv_it1", "rvv_it2", "rvv_it3", "rvv_it4"]

os.makedirs(FIG, exist_ok=True)

# ---------------------------------------------------------------- fig 1
fig, ax = plt.subplots(figsize=(5.2, 3.0))
for i, b in enumerate(BENCHES):
    pts = sorted((int(r["val_f"]), float(r["max_abs_diff_vs_float"]))
                 for r in qs if r["benchmark"] == b and r["rec_f"] == "28")
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=SERIES[i], lw=2, marker="o", ms=4, label=b)
ax.set_yscale("log")
ax.set_xlabel("fraction bits (val_f), rec_f = 28")
ax.set_ylabel("max |fixed − float| on test set")
ax.axvline(16, color=INK2, lw=0.8, ls="--")
ax.text(16.15, ax.get_ylim()[1] * 0.55, "frozen", color=INK2, fontsize=8)
ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3)
fig.savefig(os.path.join(FIG, "qsweep_error.png"))
plt.close(fig)

# ---------------------------------------------------------------- fig 2
REG = ["silu", "interval", "basis", "mac", "node"]
fig, ax = plt.subplots(figsize=(5.8, 2.2))
shares = {}
for yi, b in enumerate(BENCHES):
    reg = {r["region"]: int(r["cycles"]) for r in p2
           if r["bench"] == b and r["target"] == "rtl" and r["profile"] == "1"
           and r["kind"] == "REGION"}
    tot = sum(reg.values())
    shares[b] = {k: reg[k] / tot for k in REG}
    left = 0.0
    for ri, k in enumerate(REG):
        w = 100 * shares[b][k]
        ax.barh(yi, w, left=left, color=SERIES[ri], height=0.6,
                edgecolor="white", linewidth=2, label=k if yi == 0 else None)
        if w > 7:
            ax.text(left + w / 2, yi, f"{w:.0f}%", ha="center", va="center",
                    color="white", fontsize=8)
        left += w
ax.set_yticks(range(len(BENCHES)), BENCHES)
ax.invert_yaxis()
ax.set_xlim(0, 100)
ax.set_xlabel("share of profiled cycles, scalar kernel on cv32e40x (%)")
ax.grid(axis="y", visible=False)
ax.legend(ncol=5, loc="lower center", bbox_to_anchor=(0.5, 1.0))
fig.savefig(os.path.join(FIG, "scalar_breakdown.png"))
plt.close(fig)

# ---------------------------------------------------------------- fig 3
fig, ax = plt.subplots(figsize=(5.2, 3.0))
w = 0.36
for bi, b in enumerate(BENCHES):
    c_s, _, n, _ = total(p2, b, "scalar", "rtl")
    c_k, _, _, _ = total(p5, b, "kanrv", "rtl")
    for j, (v, c, lab) in enumerate([(c_s / n, SERIES[0], "scalar"),
                                     (c_k / n, SERIES[1], "KAN-RV FU")]):
        x = bi + (j - 0.5) * w
        ax.bar(x, v, w * 0.92, color=c, label=lab if bi == 0 else None)
        ax.text(x, v, f"{v:,.0f}", ha="center", va="bottom", fontsize=8,
                color=INK)
ax.set_xticks(range(len(BENCHES)), BENCHES)
ax.set_ylabel("cycles per inference (cv32e40x RTL)")
ax.grid(axis="x", visible=False)
ax.legend()
fig.savefig(os.path.join(FIG, "cycles_per_inference.png"))
plt.close(fig)

# ---------------------------------------------------------------- fig 4
VARS = ["scalar"] + RVV + ["kanrv"]
LBL = ["scalar", "RVV 1", "RVV 2", "RVV 3", "RVV 4", "KAN-RV"]
fig, axs = plt.subplots(1, 3, figsize=(8.4, 2.8), sharey=False)
for ax, b in zip(axs, BENCHES):
    vals = []
    for v in VARS:
        src = p2 if v == "scalar" else p3 if v == "kanrv" else p4
        _, ir, n, _ = total(src, b, v, "spike")
        vals.append(ir / n)
    cols = [SERIES[0] if v.startswith("rvv") else INK2 for v in VARS]
    ax.bar(range(len(VARS)), vals, 0.7, color=cols)
    for i, v in enumerate(vals):
        ax.text(i, v, f"{v:,.0f}", ha="center", va="bottom", fontsize=7,
                color=INK)
    ax.set_xticks(range(len(VARS)), LBL, rotation=45, ha="right")
    ax.set_title(b, color=INK, fontsize=9)
    ax.grid(axis="x", visible=False)
axs[0].set_ylabel("instructions retired per inference (Spike)")
fig.tight_layout()
fig.savefig(os.path.join(FIG, "instret_per_inference.png"))
plt.close(fig)

# ---------------------------------------------------------------- tables
L = ["# Results summary", "",
     "Generated by `scripts/make_figures.py` from `results/raw/`. "
     "Per-inference values are totals divided by the number of test samples.",
     ""]

L += ["## Fixed-point format sweep (rec_f = 28)", "",
      "| val_f | " + " | ".join(f"{b} max err | {b} ΔR²" for b in BENCHES) + " |",
      "|---|" + "---|---|" * len(BENCHES)]
for vf in range(8, 21):
    cells = []
    for b in BENCHES:
        r = next(r for r in qs if r["benchmark"] == b and r["rec_f"] == "28"
                 and int(r["val_f"]) == vf)
        cells += [f"{float(r['max_abs_diff_vs_float']):.2e}",
                  f"{float(r['dr2']):+.5f}"]
    L.append(f"| {vf} | " + " | ".join(cells) + " |")
L.append("")

L += ["## Cycles on cv32e40x (Verilator RTL)", "",
      "| benchmark | samples | scalar cycles/inf | scalar CPI | KAN-RV cycles/inf "
      "| KAN-RV table load (cycles) | speedup | mismatches |",
      "|---|---|---|---|---|---|---|---|"]
for b in BENCHES:
    cs, is_, n, ms = total(p2, b, "scalar", "rtl")
    ck, ik, _, mk = total(p5, b, "kanrv", "rtl")
    setup = next(int(r["cycles"]) for r in p5 if r["bench"] == b and
                 r["variant"] == "kanrv" and r["kind"] == "SETUP")
    L.append(f"| {b} | {n} | {cs / n:,.0f} | {cs / is_:.3f} | {ck / n:,.0f} | "
             f"{setup:,} | {cs / ck:.2f}× | {ms + mk} |")
L.append("")

L += ["## Scalar cycle breakdown (profiled RTL run)", "",
      "| benchmark | " + " | ".join(REG) + " |",
      "|---|" + "---|" * len(REG)]
for b in BENCHES:
    L.append(f"| {b} | " + " | ".join(f"{100 * shares[b][k]:.1f}%" for k in REG)
             + " |")
L.append("")

L += ["## Instructions retired per inference (Spike)", "",
      "| benchmark | " + " | ".join(LBL) + " |", "|---|" + "---|" * len(LBL)]
for b in BENCHES:
    cells = []
    for v in VARS:
        src = p2 if v == "scalar" else p3 if v == "kanrv" else p4
        _, ir, n, mm = total(src, b, v, "spike")
        cells.append(f"{ir / n:,.0f}" + ("" if mm == 0 else f" ({mm} mism.)"))
    L.append(f"| {b} | " + " | ".join(cells) + " |")
L.append("")

L += ["## RVV instruction mix (20 samples, whole program)", "",
      "| iteration | benchmark | vector instr | vsetvl | writes m1 | m2 | m4 | m8 "
      "| elements written |", "|---|---|---|---|---|---|---|---|---|"]
for r in mix:
    L.append(f"| {r['label']} | {r['bench']} | {int(r['instr_vector']):,} | "
             f"{int(r['instr_vsetvl']):,} | {int(r['vreg_writes_m1']):,} | "
             f"{int(r['vreg_writes_m2']):,} | {int(r['vreg_writes_m4']):,} | "
             f"{int(r['vreg_writes_m8']):,} | {int(r['elements_written']):,} |")
L.append("")

viv = sorted(glob.glob(os.path.join(RAW, "phase5", "*_vivado", "*",
                                    "summary.txt")))
if viv:
    L += ["## FPGA implementation (Vivado, out of context)", "",
          "| configuration | LUTs | FFs | BRAM tiles | DSPs | WNS (ns) "
          "| f_max (MHz) |", "|---|---|---|---|---|---|---|"]
    for s in viv:
        d = os.path.dirname(s)
        sm = dict(re.findall(r"(\w+)=(\S+)", open(s).read()))
        rpt = open(os.path.join(d, "util_routed.rpt")).read()

        def used(name):
            m = re.search(r"\|\s*" + re.escape(name) + r"\s*\|\s*([\d.]+)", rpt)
            return m.group(1) if m else "?"
        L.append(f"| {os.path.basename(d)} | {used('Slice LUTs')} | "
                 f"{used('Slice Registers')} | {used('Block RAM Tile')} | "
                 f"{used('DSPs')} | {float(sm['wns_ns']):.3f} | "
                 f"{float(sm['fmax_mhz']):.1f} |")
    L.append("")

with open(os.path.join(ROOT, "results", "summary.md"), "w", newline="\n",
          encoding="utf-8") as fh:
    fh.write("\n".join(L))
print("wrote results/figures/*.png and results/summary.md")
