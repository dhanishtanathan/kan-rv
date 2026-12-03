"""CP-1.3 property tests for the golden models.

Hypothesis-style: seeded randomized trials over knot vectors, coefficients
and inputs (the hypothesis package is not a pinned dependency; seeds make
every run reproducible). Covers: independent scipy cross-check of the
B-spline core, partition of unity / local support, knot-boundary inputs,
zero/negative inputs, out-of-grid inputs, LUT accuracy, and the exact
rounding/saturation semantics the C kernels must replicate.
"""

import os
import sys

import numpy as np
import pytest
from scipy.interpolate import BSpline

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kanrv_golden.kan_float import KanFloat, b_batch, silu  # noqa: E402
from kanrv_golden.kan_fixed import (  # noqa: E402
    I32_MAX,
    I32_MIN,
    FixedConfig,
    KanFixed,
    quant,
    rshift_round,
    sat32,
)

K = 3


def random_knots(rng, g):
    """Strictly increasing extended knot vector (G=g intervals + 2k ext)."""
    core = np.sort(rng.uniform(-1.5, 1.5, size=g + 1))
    core += np.arange(g + 1) * 1e-3  # enforce strict monotonicity
    h = (core[-1] - core[0]) / g
    left = core[0] - h * np.arange(K, 0, -1)
    right = core[-1] + h * np.arange(1, K + 1)
    return np.concatenate([left, core, right])


def synth_model(tmp_path, rng, widths=(3, 4, 2), g=5):
    """Build a random synthetic KAN export npz and return KanFloat."""
    out = {"k": np.int64(K), "depth": np.int64(len(widths) - 1),
           "widths": np.array(widths, dtype=np.int64)}
    for l in range(len(widths) - 1):
        i_d, o_d = widths[l], widths[l + 1]
        grid = np.stack([random_knots(rng, g) for _ in range(i_d)])
        n_coef = grid.shape[1] - K - 1
        out[f"l{l}_grid"] = grid
        out[f"l{l}_coef"] = rng.uniform(-1, 1, size=(i_d, o_d, n_coef))
        out[f"l{l}_scale_base"] = rng.uniform(-0.5, 0.5, size=(i_d, o_d))
        out[f"l{l}_scale_sp"] = rng.uniform(-1, 1, size=(i_d, o_d))
        out[f"l{l}_mask"] = np.ones((i_d, o_d))
        out[f"l{l}_subnode_scale"] = rng.uniform(0.5, 1.5, size=o_d)
        out[f"l{l}_subnode_bias"] = rng.uniform(-0.2, 0.2, size=o_d)
        out[f"l{l}_node_scale"] = rng.uniform(0.5, 1.5, size=o_d)
        out[f"l{l}_node_bias"] = rng.uniform(-0.2, 0.2, size=o_d)
    path = os.path.join(tmp_path, "synth.npz")
    np.savez(path, **out)
    return KanFloat(path)


# ---------- float golden core vs scipy (independent implementation) ----------

@pytest.mark.parametrize("seed", range(10))
def test_bspline_core_matches_scipy(seed):
    rng = np.random.default_rng(seed)
    g = int(rng.integers(3, 12))
    knots = random_knots(rng, g)
    n_coef = len(knots) - K - 1
    # core region only: scipy and pykan agree there; edge conventions differ
    xs = rng.uniform(knots[K], knots[-K - 1] - 1e-9, size=64)
    ours = b_batch(xs[:, None], knots[None, :], K)[:, 0, :]
    for i in range(n_coef):
        c = np.zeros(n_coef)
        c[i] = 1.0
        ref = BSpline(knots, c, K)(xs)
        assert np.max(np.abs(ours[:, i] - ref)) < 1e-9


@pytest.mark.parametrize("seed", range(5))
def test_partition_of_unity_and_local_support(seed):
    rng = np.random.default_rng(100 + seed)
    knots = random_knots(rng, 7)
    xs = rng.uniform(knots[K], knots[-K - 1] - 1e-9, size=200)
    bas = b_batch(xs[:, None], knots[None, :], K)[:, 0, :]
    assert np.max(np.abs(bas.sum(axis=1) - 1.0)) < 1e-9
    assert np.all((bas > 1e-12).sum(axis=1) <= K + 1)
    assert np.all(bas >= -1e-12)


def test_outside_grid_is_zero():
    rng = np.random.default_rng(7)
    knots = random_knots(rng, 5)
    xs = np.array([knots[0] - 1.0, knots[-1] + 1e-6, knots[-1] + 5.0])
    bas = b_batch(xs[:, None], knots[None, :], K)[:, 0, :]
    assert np.all(bas == 0.0)


# ---------- fixed-point semantics (contract for the C kernels) ----------

def test_rounding_and_saturation_semantics():
    assert rshift_round(3, 1) == 2       # 1.5 -> 2 (round half up)
    assert rshift_round(-3, 1) == -1     # -1.5 -> -1 (toward +inf on ties)
    assert rshift_round(5, 2) == 1       # 1.25 -> 1
    assert rshift_round(-5, 2) == -1     # -1.25 -> -1
    assert sat32(I32_MAX + 5) == I32_MAX
    assert sat32(I32_MIN - 5) == I32_MIN
    assert quant(1e9, 20) == I32_MAX
    assert quant(-1e9, 20) == I32_MIN
    assert quant(0.5, 8) == 128
    assert quant(-0.5, 8) == -128


@pytest.mark.parametrize("seed", range(6))
def test_fixed_tracks_float(tmp_path, seed):
    rng = np.random.default_rng(200 + seed)
    kf = synth_model(str(tmp_path), rng)
    kfx = KanFixed(kf, FixedConfig(val_f=16))
    grid0 = kf.layers[0]["grid"]
    xs = np.vstack(
        [
            rng.uniform(-1.5, 1.5, size=(40, 3)),
            np.zeros((1, 3)),                       # zero input
            -np.abs(rng.uniform(0.1, 1.4, (5, 3))),  # negative inputs
            np.stack([grid0[i, K + 1] for i in range(3)])[None, :],  # knots
        ]
    )
    yf = kf.forward(xs)
    yx = kfx.forward(xs)
    assert np.all(np.isfinite(yx))
    assert np.max(np.abs(yf - yx)) < 5e-3  # val_f=16, 2-layer error budget


def test_fixed_spline_zero_outside_grid(tmp_path):
    rng = np.random.default_rng(42)
    kf = synth_model(str(tmp_path), rng, widths=(2, 2))
    kfx = KanFixed(kf, FixedConfig(val_f=16))
    layer = kfx.layers[0]
    lo = int(layer["grid"][0][0]) - (1 << 16)
    hi = int(layer["grid"][0][-1]) + (1 << 10)
    assert kfx.spline_edge(layer, 0, 0, lo) == 0
    assert kfx.spline_edge(layer, 0, 0, hi) == 0


@pytest.mark.parametrize("seed", range(4))
def test_fixed_interval_search(tmp_path, seed):
    rng = np.random.default_rng(300 + seed)
    kf = synth_model(str(tmp_path), rng, widths=(2, 2))
    kfx = KanFixed(kf, FixedConfig(val_f=14))
    knots = [int(v) for v in kfx.layers[0]["grid"][0]]
    for x in rng.integers(knots[0], knots[-1] - 1, size=50):
        m = kfx.interval(knots, int(x))
        assert knots[m] <= x < knots[m + 1]
    assert kfx.interval(knots, knots[0]) == 0
    assert kfx.interval(knots, knots[-1]) == -1  # half-open on the right
    assert kfx.interval(knots, knots[0] - 1) == -1


def test_silu_lut_accuracy_and_tails(tmp_path):
    rng = np.random.default_rng(1)
    kf = synth_model(str(tmp_path), rng, widths=(2, 2))
    kfx = KanFixed(kf, FixedConfig(val_f=16))
    f = 16
    xs = np.linspace(-10, 10, 2001)
    for x in xs:
        xq = quant(x, f)
        got = kfx.silu_q(xq) / (1 << f)
        ref = silu(np.array([x]))[0]
        if xq >= (8 << f):
            assert got == xq / (1 << f)     # identity tail (spec: x >= 8)
            assert abs(got - ref) < 2.8e-3  # documented seam error bound
        elif xq < -(8 << f):
            assert got == 0.0               # zero tail
            assert abs(got - ref) < 2.8e-3
        else:
            assert abs(got - ref) < 1e-3    # LUT + interpolation region


def test_basis_fixed_partition_of_unity(tmp_path):
    rng = np.random.default_rng(9)
    kf = synth_model(str(tmp_path), rng, widths=(2, 2))
    kfx = KanFixed(kf, FixedConfig(val_f=16))
    layer = kfx.layers[0]
    knots = [int(v) for v in layer["grid"][0]]
    recips = {j: layer["recips"][j][0] for j in layer["recips"]}
    one = 1 << kfx.cfg.bas_f
    for x in rng.integers(knots[K], knots[-K - 1], size=100):
        m = kfx.interval(knots, int(x))
        bas = kfx.basis_local(knots, recips, m, int(x))
        assert abs(sum(bas.values()) - one) <= 8  # a few LSBs of rounding


# ---------- added 2026-12-03 for CP-1.3 coverage ----------

@pytest.mark.parametrize("val_f", [12, 13, 14, 15, 16])
def test_fixed_every_knot_and_neighbours(tmp_path, val_f):
    """Inputs exactly on every extended knot and one LSB either side.

    Scoped to val_f <= 16: with rec_f = 28 the span reciprocals carry only
    rec_f - val_f bits, and at val_f = 20 the error just left of a knot
    reached 1.6e-2 (found while writing this test, 2026-12-03; see
    docs/quantization-report.md). That is a Q-format property CP-1.2 measures,
    not a defect this test should hide or tolerate.
    """
    rng = np.random.default_rng(400 + val_f)
    kf = synth_model(str(tmp_path), rng, widths=(3, 4, 2))
    kfx = KanFixed(kf, FixedConfig(val_f=val_f))
    lsb = 1.0 / (1 << val_f)
    g = kfx.layers[0]["grid"]  # quantized knots, shared exactly by inputs
    n_knots = g.shape[1]
    for j in range(n_knots):
        for d in (-1, 0, 1):
            xq = [int(g[i, j]) + d for i in range(3)]
            x = np.array([[v * lsb for v in xq]])
            yx = np.array(kfx.forward_q(xq)) * lsb
            yf = kf.forward(x)[0]
            assert np.max(np.abs(yx - yf)) < 5e-3 + 2e3 * lsb, (j, d)


def test_fixed_forward_saturates_at_rails(tmp_path):
    """Huge node scales drive the output into sat32; it must clamp, not wrap."""
    rng = np.random.default_rng(77)
    kf = synth_model(str(tmp_path), rng, widths=(2, 2))
    # scales must themselves fit Q11.20 (+-2048), or quant() saturates them
    kf.layers[0]["node_scale"] = np.array([1500.0, -1500.0])
    kf.layers[0]["node_bias"] = np.array([2000.0, -2000.0])  # push past rails
    kfx = KanFixed(kf, FixedConfig(val_f=20))  # range +-2048
    hit_hi = hit_lo = False
    for x in rng.uniform(-1.5, 1.5, size=(200, 2)):
        xq = [quant(v, 20) for v in x]
        y = kfx.forward_q(xq)
        assert all(I32_MIN <= v <= I32_MAX for v in y)
        yf = kf.forward(x[None, :])[0]
        for v, f in zip(y, yf):
            if f * (1 << 20) > 1.05 * I32_MAX:
                assert v == I32_MAX
                hit_hi = True
            elif f * (1 << 20) < 1.05 * I32_MIN:
                assert v == I32_MIN
                hit_lo = True
    assert hit_hi and hit_lo  # the test actually exercised both rails


def test_fixed_zero_and_negative_inputs_sign_symmetry(tmp_path):
    """Zero input is exact-quantized; negative inputs take the same path."""
    rng = np.random.default_rng(5)
    kf = synth_model(str(tmp_path), rng, widths=(2, 3, 1))
    kfx = KanFixed(kf, FixedConfig(val_f=16))
    assert kfx.silu_q(0) == 0
    for x in [np.zeros(2), -np.full(2, 1e-5), -np.array([0.7, 1.3]),
              -np.array([1.49, 0.01])]:
        yx = kfx.forward(x[None, :])
        yf = kf.forward(x[None, :])
        assert np.max(np.abs(yx - yf)) < 5e-3


def test_silu_at_int32_rails(tmp_path):
    rng = np.random.default_rng(3)
    kf = synth_model(str(tmp_path), rng, widths=(2, 2))
    kfx = KanFixed(kf, FixedConfig(val_f=16))
    assert kfx.silu_q(I32_MAX) == I32_MAX   # identity tail, no overflow
    assert kfx.silu_q(I32_MIN) == 0         # zero tail
    assert kfx.silu_q((8 << 16) - 1) <= (8 << 16)  # last LUT cell, in range
