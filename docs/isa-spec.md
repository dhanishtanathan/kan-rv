# KAN-RV instruction set extension

Four instructions that move B-spline KAN edge evaluation into a tightly
coupled functional unit (FU). They sit in the custom-0 major opcode, use
the R-type format, and read and write only integer registers. The FU keeps
the model tables in its own memory, which software loads once per model.

The executable reference is `sw/golden/kanrv_golden/kanrv_isa.py`. The
Spike model (`toolchain/spike/kanrv.cc`) and the RTL (`hw/kanfu/`) are both
checked against it, and a program built from these instructions reproduces
the fixed-point golden model bit for bit
(`sw/golden/tests/test_kanrv_isa.py`).

## Number format

All values use the frozen format (`FROZEN` in
`sw/golden/kanrv_golden/kan_fixed.py`): 32-bit two's complement Q(val_f)
for inputs, knots, coefficients, scales and biases; Q(bas_f) for basis
values; span reciprocals as `round(2^rec_f / span)` integers. The format is
a hardware parameter, not run-time state. Rounding is round-half-up
(`(v + 2^(s-1)) >> s`); every result that re-enters Q(val_f) saturates to
the int32 range. Spline order k = 3 and 12 knots per input (G = 5) are
fixed.

## Encoding

```
 31      25 24   20 19   15 14  12 11    7 6       0
+----------+-------+-------+------+-------+---------+
| 0000000  |  rs2  |  rs1  | f3   |  rd   | 0001011 |
+----------+-------+-------+------+-------+---------+
```

| funct3 | mnemonic | syntax |
|---|---|---|
| 000 | `kan.wtab` | `kan.wtab rs1, rs2` (rd field ignored, encode as x0) |
| 001 | `kan.bas`  | `kan.bas rd, rs1, rs2` |
| 010 | `kan.edge` | `kan.edge rd, rs1, rs2` |
| 011 | `kan.node` | `kan.node rd, rs1, rs2` |

funct3 values 100–111 and any non-zero funct7 are reserved and raise an
illegal-instruction exception. custom-0 is reserved for vendor extensions
by the base ISA, so no RV32IMCV encoding overlaps (checked by
`scripts/cp3_1_encoding.sh`).

Without a binutils patch, the instructions are emitted with the assembler's
`.insn` directive, for example `.insn r 0x0b, 2, 0, a0, a0, a1` for
`kan.edge a0, a0, a1`. `sw/kernels/kanrv/kanrv.h` wraps each one as an
inline function.

## Architectural state

| State | Size | Written by | Read by |
|---|---|---|---|
| Table memory | 7 regions, 2,513 words (below) | `kan.wtab` | `kan.bas`, `kan.edge`, `kan.node` |
| `BASE` | 32 bits, SiLU of the last `kan.bas` input | `kan.bas` | `kan.edge` |
| `M` | interval index of the last `kan.bas`, or −1 | `kan.bas` | `kan.edge` |
| `B[0..3]` | basis values for indices M−3 … M | `kan.bas` | `kan.edge` |

Reset clears all state to zero and sets M = −1.

Table addresses are `(region << 12) | index`:

| Region | Contents | Words | Index |
|---|---|---|---|
| 0 KNOT | extended knot vector per input | 32 × 12 | `inp*12 + j` |
| 1 RECIP | span reciprocals, span lengths 1–3 | 32 × 3 × 11 | `(inp*3 + j-1)*11 + i` |
| 2 COEF | spline coefficients per edge | 64 × 8 | `edge*8 + t` |
| 3 SB | base (SiLU) scale per edge, edge mask folded in | 64 | `edge` |
| 4 SP | spline scale per edge, edge mask folded in | 64 | `edge` |
| 5 NODE | `sn_s, sn_b, nd_s, nd_b` per node | 16 × 4 | `node*4 + q` |
| 6 SILU | SiLU table over [−8, 8], step 2⁻⁵ | 513 | `v` |

Inputs, edges and nodes are numbered globally across layers, so one table
image holds a whole network of up to 32 inputs, 64 edges and 16 nodes. All
three benchmarks fit (largest: 15 inputs, 48 edges, 5 nodes).

## Well-formed tables

Results are defined when the table memory holds a well-formed model, which
every table image produced by `model_table_writes()` is:

- each input's knots are non-decreasing and span less than 2³¹ LSB;
- each RECIP entry is `round(2^rec_f / span)` for its span, or 0 for an
  empty span;
- the SILU region holds the frozen SiLU table.

Under these conditions every intermediate fits the widths used by the RTL
(33-bit knot distances, 64-bit products and accumulators), and the C, RVV,
Spike and RTL implementations agree with the Python reference exactly. The
random-stimulus tests draw only well-formed tables. Behaviour with other
table contents is not specified.

## Semantics

`sat()` saturates to int32 and `rnd(v, s)` is `(v + 2^(s-1)) >> s` on a
64-bit intermediate.

**`kan.wtab rs1, rs2`** — `TABLE[rs1] = rs2`. Writes to an unmapped region
or past the end of a region are ignored.

**`kan.bas rd, rs1, rs2`** — `x = rs1`, `inp = rs2 mod 32`.

1. `BASE = silu(x)`: identity for x ≥ 8, zero for x < −8, otherwise linear
   interpolation in the SILU region.
2. `M` = the largest m with `KNOT[inp][m] ≤ x < KNOT[inp][m+1]`, or −1 if x
   lies outside `[KNOT[inp][0], KNOT[inp][11])`.
3. If M ≥ 0, evaluate the local Cox–de Boor triangle for the four basis
   functions that are non-zero on interval M, using RECIP instead of
   division, with the index guards that reproduce the dense evaluation's
   zero padding at the grid edges. Otherwise `B = 0`.
4. `rd = M`.

**`kan.edge rd, rs1, rs2`** — `e = rs2 mod 64`.

```
spl = (M < 0) ? 0 : sat(rnd(Σ_{t=max(0,M-3)}^{min(7,M)} B[t-M+3]·COEF[e][t], bas_f))
a   = sat(rnd(SB[e]·BASE, val_f))
a   = sat(a + sat(rnd(SP[e]·spl, val_f)))
rd  = sat(rs1 + a)
```

**`kan.node rd, rs1, rs2`** — `n = rs2 mod 16`, `(ss, sb, ns, nb) = NODE[n]`.

```
v  = sat(rnd(ss·rs1, val_f) + sb)
rd = sat(rnd(ns·v, val_f) + nb)
```

## Usage

One KAN layer with `I` inputs and `O` outputs is `I` × `kan.bas`,
`I·O` × `kan.edge` and `O` × `kan.node`:

```c
for (int i = 0; i < I; i++) {
    kan_bas(x[i], inp0 + i);
    for (int o = 0; o < O; o++)
        s[o] = kan_edge(s[o], edge0 + i * O + o);
}
for (int o = 0; o < O; o++)
    y[o] = kan_node(s[o], node0 + o);
```

`kan.edge` uses the basis latched by the most recent `kan.bas`, so the
inner loop must not interleave inputs. A context switch between `kan.bas`
and the `kan.edge` instructions that depend on it would need the latched
state saved; this extension defines no save/restore and is meant for
code that does not share the unit across threads.

## Hazards

`kan.edge` has a true dependence on the preceding `kan.bas` through the FU
state, not through a register. The RTL holds a `kan.edge` until the
`kan.bas` it follows has completed, so software needs no fences. Writes by
`kan.wtab` take effect before any later FU instruction.
