"""Fixed-point golden model for KAN-RV.

Bit-exact integer semantics; every later artifact (scalar C kernels, RVV
kernels, Spike custom instructions, RTL functional unit) must reproduce this
model exactly. Python ints are used for arithmetic so overflow behavior is
fully explicit (sat32 at defined points, int64-range intermediates).

Number formats (per FixedConfig):
  values / knots / coefs / scales / biases : int32, Q(val_f) two's complement
  basis values                             : int32, Q(bas_f), unitless [0,1]
  span reciprocals                         : integer R = round(2^rec_f / dt)
                                             where dt = knots_q[i+j]-knots_q[i]
Rounding: round-half-up via (v + 2^(s-1)) >> s (floor shift), everywhere.
Saturation: sat32 after every multiply-accumulate that re-enters Q(val_f).

Spline evaluation is the hardware algorithm, not the dense one:
  1. reject x outside the extended knot range (spline term = 0, matching
     pykan's dense zero-padding semantics),
  2. linear interval search over the extended knots,
  3. local Cox-de Boor triangle (k+1 basis values) with index-bound guards
     that reproduce dense zero-padding at the grid edges,
  4. 4-tap coefficient MAC (k = 3).
SiLU base path: 512-entry LUT over [-8, 8), step 2^-5, linear interpolation;
x >= 8 -> x, x < -8 -> 0. The tails are a deliberate approximation with
absolute error <= 2.7e-3 (worst at the seams, |8*sigmoid(-8)|); LUT-region
interpolation error is ~1e-5. Included in every CP-1.2 measurement.
"""

from dataclasses import dataclass

import numpy as np

I32_MIN = -(1 << 31)
I32_MAX = (1 << 31) - 1
SILU_LO = -8.0
SILU_HI = 8.0
SILU_STEP_BITS = 5  # step = 2^-5


@dataclass(frozen=True)
class FixedConfig:
    val_f: int  # fraction bits of values/knots/coefs/scales
    bas_f: int = 14  # fraction bits of basis values
    rec_f: int = 28  # fraction bits of span reciprocals


def sat32(v):
    return I32_MIN if v < I32_MIN else (I32_MAX if v > I32_MAX else v)


def rshift_round(v, s):
    """Round-half-up arithmetic right shift (s >= 1)."""
    return (v + (1 << (s - 1))) >> s


def quant(v, f):
    """Float -> Q(f) int with round-half-up and saturation."""
    q = int(np.floor(float(v) * (1 << f) + 0.5))
    return sat32(q)


def quant_arr(a, f):
    return np.vectorize(lambda v: quant(v, f), otypes=[object])(
        np.asarray(a, dtype=np.float64)
    )


def _build_silu_lut(val_f):
    n = int((SILU_HI - SILU_LO) * (1 << SILU_STEP_BITS))  # 512
    xs = SILU_LO + np.arange(n + 1) / (1 << SILU_STEP_BITS)
    ys = xs / (1.0 + np.exp(-xs))
    return [quant(y, val_f) for y in ys]


class KanFixed:
    """Quantize a KanFloat model's tables and run fixed-point inference."""

    def __init__(self, kfloat, cfg):
        self.cfg = cfg
        self.k = kfloat.k
        self.silu_lut = _build_silu_lut(cfg.val_f)
        self.layers = []
        for p in kfloat.layers:
            grid_q = quant_arr(p["grid"], cfg.val_f)
            in_dim, n_knots = grid_q.shape
            # reciprocal tables per span length j = 1..k; 0 marks degenerate
            recips = {}
            for j in range(1, self.k + 1):
                r = np.zeros((in_dim, n_knots - j), dtype=object)
                for i_in in range(in_dim):
                    for i in range(n_knots - j):
                        dt = int(grid_q[i_in, i + j]) - int(grid_q[i_in, i])
                        r[i_in, i] = (
                            ((1 << cfg.rec_f) + dt // 2) // dt if dt > 0 else 0
                        )
                recips[j] = r
            # fold the 0/1 edge mask into both scale tables (exact)
            m = p["mask"]
            self.layers.append(
                {
                    "grid": grid_q,
                    "recips": recips,
                    "coef": quant_arr(p["coef"], cfg.val_f),
                    "sb": quant_arr(p["scale_base"] * m, cfg.val_f),
                    "sp": quant_arr(p["scale_sp"] * m, cfg.val_f),
                    "sn_s": quant_arr(p["subnode_scale"], cfg.val_f),
                    "sn_b": quant_arr(p["subnode_bias"], cfg.val_f),
                    "nd_s": quant_arr(p["node_scale"], cfg.val_f),
                    "nd_b": quant_arr(p["node_bias"], cfg.val_f),
                }
            )

    # ---- primitive ops (each maps to one candidate custom instruction) ----

    def silu_q(self, x_q):
        f = self.cfg.val_f
        if x_q >= (8 << f):
            return x_q
        if x_q < -(8 << f):
            return 0
        shift = f - SILU_STEP_BITS
        pos = x_q + (8 << f)
        idx = pos >> shift
        frac = pos - (idx << shift)
        lo, hi = self.silu_lut[idx], self.silu_lut[idx + 1]
        if shift == 0:
            return lo
        return sat32(lo + rshift_round((hi - lo) * frac, shift))

    def interval(self, knots, x_q):
        """Largest m with knots[m] <= x_q < knots[m+1]; -1 if outside."""
        if x_q < knots[0] or x_q >= knots[-1]:
            return -1
        m = 0
        for i in range(len(knots) - 1):
            if x_q >= knots[i]:
                m = i
        return m

    def basis_local(self, knots, recips, m, x_q):
        """Guarded local Cox-de Boor: {basis_index: B_q} at interval m."""
        cfg = self.cfg
        n_knots = len(knots)
        cur = {m: 1 << cfg.bas_f}
        for j in range(1, self.k + 1):
            nxt = {}
            for i in range(m - j, m + 1):
                acc = 0
                bl = cur.get(i, 0)
                if bl and 0 <= i and i + j <= n_knots - 1:
                    r = recips[j][i]
                    if r:
                        u = rshift_round(
                            (x_q - knots[i]) * r, cfg.rec_f - cfg.bas_f
                        )
                        acc += rshift_round(u * bl, cfg.bas_f)
                br = cur.get(i + 1, 0)
                if br and 0 <= i + 1 and i + j + 1 <= n_knots - 1:
                    r = recips[j][i + 1]
                    if r:
                        u = rshift_round(
                            (knots[i + j + 1] - x_q) * r,
                            cfg.rec_f - cfg.bas_f,
                        )
                        acc += rshift_round(u * br, cfg.bas_f)
                nxt[i] = acc
            cur = nxt
        return cur

    def spline_edge(self, layer, i_in, i_out, x_q):
        knots = [int(v) for v in layer["grid"][i_in]]
        m = self.interval(knots, x_q)
        if m < 0:
            return 0
        recips = {j: layer["recips"][j][i_in] for j in layer["recips"]}
        bas = self.basis_local(knots, recips, m, x_q)
        n_coef = len(knots) - self.k - 1
        acc = 0
        for i in range(max(0, m - self.k), min(n_coef - 1, m) + 1):
            acc += bas.get(i, 0) * int(layer["coef"][i_in, i_out, i])
        return sat32(rshift_round(acc, self.cfg.bas_f))

    # ---- full forward ----

    def forward_q(self, x_q):
        """One sample; x_q: list of Q(val_f) ints -> list of Q(val_f) ints."""
        f = self.cfg.val_f
        for layer in self.layers:
            in_dim = layer["grid"].shape[0]
            out_dim = layer["coef"].shape[1]
            base = [self.silu_q(x_q[i]) for i in range(in_dim)]
            y = []
            for o in range(out_dim):
                s = 0
                for i in range(in_dim):
                    a = sat32(
                        rshift_round(int(layer["sb"][i, o]) * base[i], f)
                    )
                    spl = self.spline_edge(layer, i, o, x_q[i])
                    a = sat32(
                        a + sat32(rshift_round(int(layer["sp"][i, o]) * spl, f))
                    )
                    s = sat32(s + a)
                s = sat32(
                    rshift_round(int(layer["sn_s"][o]) * s, f)
                    + int(layer["sn_b"][o])
                )
                s = sat32(
                    rshift_round(int(layer["nd_s"][o]) * s, f)
                    + int(layer["nd_b"][o])
                )
                y.append(s)
            x_q = y
        return x_q

    def forward(self, x):
        """Batch float in -> float out (quantize / run / dequantize)."""
        f = self.cfg.val_f
        out = []
        for row in np.atleast_2d(np.asarray(x, dtype=np.float64)):
            xq = [quant(v, f) for v in row]
            yq = self.forward_q(xq)
            out.append([v / (1 << f) for v in yq])
        return np.array(out)


# Frozen number format, chosen from cp1_2_qsweep_20261204.csv (see
# docs/quantization-report.md). Every kernel, the Spike model and the RTL
# use exactly this configuration.
FROZEN = FixedConfig(val_f=16, bas_f=14, rec_f=28)
