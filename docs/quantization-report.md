# Phase 1 quantization report (CP-1.1 / CP-1.2)

All numbers come from `results/raw/phase1/` (run tag `20261204`). The
frozen format is `FROZEN` in `sw/golden/kanrv_golden/kan_fixed.py`.

## Reference chain

1. **pykan 0.2.8 float inference** (torch float32) — the external truth.
2. **Float golden model** (`sw/golden/kanrv_golden/kan_float.py`, NumPy
   float64) — replicates pykan's dense Cox–de Boor + silu-base edge
   activation + subnode/node affines. CP-1.1 compares 1 → 2.
3. **Fixed-point golden model** (`kan_fixed.py`) — the frozen hardware
   semantics. CP-1.2 sweeps its Q-format against 2 and against test labels.

## CP-1.1 — float golden vs pykan

- Tolerance: **2×10⁻⁴ absolute** on standardized outputs. Rationale: pykan
  computes in float32, the golden model in float64; the tolerance bounds
  accumulation differences without hiding structural errors (a wrong basis
  index or knot convention produces errors orders of magnitude larger).
- Result: PASS on all benchmarks (`cp1_1_float_match_20261204.csv`;
  max |Δ| 8.2×10⁻⁷ airfoil, 2.1×10⁻⁷ wine, 9.5×10⁻⁷ toyfn).

## Benchmarks

| name | source | net (width, G, k) | notes |
|---|---|---|---|
| airfoil | UCI Airfoil Self-Noise, 1503×5 | [5,8,1], G=5, k=3 | regression, SPL dB |
| wine | UCI Wine Quality red, 1599×11 | [11,4,1], G=5, k=3, Adam lr 1e-2, λ=1e-2, 42 steps, inputs clipped to ±3σ | settings chosen by 5-fold CV on the training split (`wine_tuning_*.csv`); test R² 0.3892 vs OLS 0.3868 |
| toyfn | f(x₁,x₂)=exp(sin(πx₁)+x₂²), 3000×2 | [2,5,1], G=5, k=3 | KAN-paper toy function |

Features/labels z-scored on train statistics; 80/20 split, seed 0; grids
left adaptive (non-uniform knots — interval location remains a real
workload for the kernels).

## Fixed-point semantics (candidate for freeze)

- Values/knots/coefficients/scales: int32 Q(val_f), two's complement.
- Basis values: int32 Q(14), unitless.
- Knot-span reciprocals: precomputed integers `R = round(2^28 / Δt_q)`
  (no runtime division anywhere — the hardware-realistic choice).
- Rounding: round-half-up `(v + 2^(s-1)) >> s` at every rescale.
- Saturation: sat32 at every re-entry into Q(val_f).
- Spline evaluation: interval search over extended knots, guarded local
  Cox–de Boor triangle (k+1 = 4 basis values), 4-tap coefficient MAC.
  Out-of-grid x ⇒ spline term 0 (matches pykan's dense zero padding).
- SiLU base path: 513-entry LUT over [−8, 8), step 2⁻⁵, linear
  interpolation; x ≥ 8 → x, x < −8 → 0. Deliberate tail approximation,
  |error| ≤ 2.7×10⁻³ at the seams, ~10⁻⁵ inside the LUT; counted in every
  CP-1.2 number.

## CP-1.2 — Q-format sweep

Sweep: val_f ∈ {8, …, 20}, bas_f = 14, rec_f ∈ {26, 28, 30}.
Metrics per benchmark (test split): max |y_fixed − y_float|, RMSE and R²
of both models vs labels, ΔR² = R²_float − R²_fixed.

Criterion: ΔR² < 0.01 on every benchmark. Every swept format meets it (worst
|ΔR²| 0.00088), so the choice is made on maximum output error instead:

| val_f (rec_f 28) | airfoil | wine | toyfn |
|---|---|---|---|
| 8 | 6.24e-2 | 2.88e-2 | 4.98e-2 |
| 12 | 7.53e-3 | 1.27e-3 | 3.09e-3 |
| 14 | 2.06e-3 | 6.21e-4 | 8.81e-4 |
| 16 | 1.66e-3 | 5.41e-4 | 8.25e-4 |
| 18 | 5.72e-3 | 7.74e-4 | 2.94e-3 |
| 20 | 2.15e-2 | 4.29e-3 | 4.51e-3 |

Error rises again above val_f ≈ 16 because the span reciprocals keep only
about rec_f − val_f significant bits. Frozen: val_f 16, bas_f 14, rec_f 28.
Full table: `cp1_2_qsweep_20261204.csv`.

## CP-1.3 — property tests

`sw/golden/tests/test_golden.py` (seeded randomized trials): independent
scipy.interpolate.BSpline cross-check of the basis core; partition of
unity; ≤ k+1 local support; out-of-grid zero; knot-boundary, zero and
negative inputs; interval-search invariants; LUT accuracy incl. tails;
exact rounding/saturation semantics (the contract the C kernels must
reproduce bit-for-bit). 47 tests pass; log `results/raw/phase1/cp1_3_pytest_20261204.log`.
