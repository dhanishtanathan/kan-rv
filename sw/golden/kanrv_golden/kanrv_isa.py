"""Executable specification of the KAN-RV custom instructions.

This is the reference the Spike extension (toolchain/spike/kanrv.cc) and
the functional unit RTL (hw/kanfu/) are checked against. The semantics are
written on top of the fixed-point golden model's primitives, so a program
built from these instructions computes exactly KanFixed.forward_q
(test: sw/golden/tests/test_kanrv_isa.py). See docs/isa-spec.md.

Four R-type instructions in the custom-0 opcode space (0b0001011):

  funct3  mnemonic   operands         effect
  000     kan.wtab   rs1, rs2         TABLE[rs1] = rs2           (rd ignored)
  001     kan.bas    rd, rs1, rs2     latch silu(x), m, basis(x); rd = m
  010     kan.edge   rd, rs1, rs2     rd = sat32(rs1 + edge(rs2))
  011     kan.node   rd, rs1, rs2     rd = node affine rs2 applied to rs1
"""

from .kan_fixed import KanFixed, rshift_round, sat32

OPCODE = 0b0001011
F3 = {"wtab": 0, "bas": 1, "edge": 2, "node": 3}

K = 3
N_KNOTS = 12          # G = 5 intervals + 2k extension knots + 1
N_COEF = N_KNOTS - K - 1
MAX_INP = 32
MAX_EDGE = 64
MAX_NODE = 16
SILU_ENTRIES = 513

# table regions: address = (region << 12) | index
R_KNOT, R_RECIP, R_COEF, R_SB, R_SP, R_NODE, R_SILU = range(7)
REGION_SIZE = {
    R_KNOT: MAX_INP * N_KNOTS,
    R_RECIP: MAX_INP * K * (N_KNOTS - 1),
    R_COEF: MAX_EDGE * N_COEF,
    R_SB: MAX_EDGE,
    R_SP: MAX_EDGE,
    R_NODE: MAX_NODE * 4,
    R_SILU: SILU_ENTRIES,
}


def addr(region, index):
    assert 0 <= index < REGION_SIZE[region]
    return (region << 12) | index


def encode(op, rd, rs1, rs2):
    return (0 << 25) | (rs2 << 20) | (rs1 << 15) | (F3[op] << 12) | (rd << 7) | OPCODE


def u32(v):
    return v & 0xFFFFFFFF


def s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class KanRvUnit:
    """Architectural state and instruction semantics of the functional unit.

    `cfg` is the frozen FixedConfig; it is a hardware parameter, not state.
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.tab = {r: [0] * n for r, n in REGION_SIZE.items()}
        self.base = 0
        self.m = -1
        self.bas = [0] * (K + 1)

    # ---- kan.wtab ----
    def wtab(self, a, data):
        region, index = (a >> 12) & 0xF, a & 0xFFF
        if region in REGION_SIZE and index < REGION_SIZE[region]:
            self.tab[region][index] = s32(data)
        # writes outside the table map are ignored (no trap)

    # ---- helpers reusing the golden primitives ----
    def _silu(self, x):
        f = self.cfg.val_f
        if x >= (8 << f):
            return x
        if x < -(8 << f):
            return 0
        shift = f - 5
        pos = x + (8 << f)
        idx = pos >> shift
        frac = pos - (idx << shift)
        lut = self.tab[R_SILU]
        lo, hi = lut[idx], lut[idx + 1]
        if shift == 0:
            return lo
        return sat32(lo + rshift_round((hi - lo) * frac, shift))

    # ---- kan.bas ----
    def bas_op(self, x, inp):
        x = s32(x)
        inp &= MAX_INP - 1
        knots = self.tab[R_KNOT][inp * N_KNOTS:(inp + 1) * N_KNOTS]
        recips = {}
        for j in range(1, K + 1):
            o = (inp * K + (j - 1)) * (N_KNOTS - 1)
            recips[j] = self.tab[R_RECIP][o:o + N_KNOTS - 1]
        self.base = self._silu(x)
        shim = _Shim(self.cfg)
        m = shim.interval(knots, x)
        self.m = m
        self.bas = [0] * (K + 1)
        if m >= 0:
            b = shim.basis_local(knots, recips, m, x)
            for t in range(K + 1):
                self.bas[t] = b.get(m - K + t, 0)
        return m

    # ---- kan.edge ----
    def edge_op(self, acc, edge):
        f, bf = self.cfg.val_f, self.cfg.bas_f
        edge &= MAX_EDGE - 1
        spl = 0
        if self.m >= 0:
            c = self.tab[R_COEF][edge * N_COEF:(edge + 1) * N_COEF]
            s = 0
            for t in range(max(0, self.m - K), min(N_COEF - 1, self.m) + 1):
                s += self.bas[t - self.m + K] * c[t]
            spl = sat32(rshift_round(s, bf))
        a = sat32(rshift_round(self.tab[R_SB][edge] * self.base, f))
        a = sat32(a + sat32(rshift_round(self.tab[R_SP][edge] * spl, f)))
        return sat32(s32(acc) + a)

    # ---- kan.node ----
    def node_op(self, s, node):
        f = self.cfg.val_f
        node &= MAX_NODE - 1
        sn_s, sn_b, nd_s, nd_b = self.tab[R_NODE][node * 4:node * 4 + 4]
        v = sat32(rshift_round(sn_s * s32(s), f) + sn_b)
        return sat32(rshift_round(nd_s * v, f) + nd_b)

    def execute(self, f3, rs1_val, rs2_val):
        """Return the value written to rd (None for kan.wtab)."""
        if f3 == 0:
            self.wtab(u32(rs1_val), rs2_val)
            return None
        if f3 == 1:
            return self.bas_op(rs1_val, rs2_val)
        if f3 == 2:
            return self.edge_op(rs1_val, rs2_val)
        if f3 == 3:
            return self.node_op(rs1_val, rs2_val)
        raise ValueError("illegal funct3")


class _Shim(KanFixed):
    """Access to KanFixed.interval/basis_local without building a model."""

    def __init__(self, cfg):  # noqa: D401 - deliberately skips KanFixed init
        self.cfg = cfg
        self.k = K


def model_table_writes(kfx):
    """(address, data) pairs that load a KanFixed model into the unit, plus
    the per-layer index bases a program needs: list of (inp0, edge0, node0)."""
    writes, bases = [], []
    inp0 = edge0 = node0 = 0
    for v in range(SILU_ENTRIES):
        writes.append((addr(R_SILU, v), kfx.silu_lut[v]))
    for L in kfx.layers:
        in_dim, n_knots = L["grid"].shape
        out_dim = L["coef"].shape[1]
        assert n_knots == N_KNOTS
        bases.append((inp0, edge0, node0))
        for i in range(in_dim):
            gi = inp0 + i
            for j in range(N_KNOTS):
                writes.append((addr(R_KNOT, gi * N_KNOTS + j), int(L["grid"][i, j])))
            for j in range(1, K + 1):
                for q in range(N_KNOTS - j):
                    a = addr(R_RECIP, (gi * K + j - 1) * (N_KNOTS - 1) + q)
                    writes.append((a, int(L["recips"][j][i, q])))
            for o in range(out_dim):
                ge = edge0 + i * out_dim + o
                for t in range(N_COEF):
                    writes.append((addr(R_COEF, ge * N_COEF + t), int(L["coef"][i, o, t])))
                writes.append((addr(R_SB, ge), int(L["sb"][i, o])))
                writes.append((addr(R_SP, ge), int(L["sp"][i, o])))
        for o in range(out_dim):
            for q, key in enumerate(("sn_s", "sn_b", "nd_s", "nd_b")):
                writes.append((addr(R_NODE, (node0 + o) * 4 + q), int(L[key][o])))
        inp0 += in_dim
        edge0 += in_dim * out_dim
        node0 += out_dim
    assert inp0 <= MAX_INP and edge0 <= MAX_EDGE and node0 <= MAX_NODE
    return writes, bases


def run_program(unit, kfx, bases, x_q):
    """The kernel every KAN-RV implementation runs, at instruction level."""
    x = list(x_q)
    for L, (inp0, edge0, node0) in zip(kfx.layers, bases):
        in_dim = L["grid"].shape[0]
        out_dim = L["coef"].shape[1]
        s = [0] * out_dim
        for i in range(in_dim):
            unit.bas_op(x[i], inp0 + i)
            for o in range(out_dim):
                s[o] = unit.edge_op(s[o], edge0 + i * out_dim + o)
        x = [unit.node_op(s[o], node0 + o) for o in range(out_dim)]
    return x
