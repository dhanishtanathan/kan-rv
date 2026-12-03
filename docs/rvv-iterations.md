# RVV kernel: optimization steps

`sw/kernels/rvv/kan_rvv.c` keeps every step behind `KAN_RVV_ITER` so each
one can be rebuilt and re-measured. All four are bit-exact against the golden
model on every test sample of all three benchmarks (Zve64x, VLEN = 128,
Spike). Measurements: `results/raw/phase4/20261204/`, `20261204_it4/` and
`20261204_mix/`.

Instructions retired per inference on Spike:

| benchmark (layer widths) | scalar | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| airfoil [5, 8, 1] | 17,347 | 4,104 | 3,249 | 3,037 | 2,652 |
| wine [11, 4, 1] | 18,843 | 3,911 | 3,230 | 3,001 | 3,384 |
| toyfn [2, 5, 1] | 7,877 | 2,791 | 2,404 | 2,763 | 2,365 |

Spike counts a vector instruction once regardless of LMUL, so these numbers
favour wide register groups. The instruction mix table in
`results/summary.md` gives the LMUL of every vector-register write and the
number of elements written.

## Step 1 — vectorize across inputs

The input stage (SiLU, interval search, Cox–de Boor basis) runs on a strip
of inputs at LMUL = 1. The interval search compares the input vector with
each knot and counts, so it has no data-dependent branches. Knots are read
with strided loads straight from the per-input knot table. The coefficient
MAC is vectorized over the outputs of one input at a time.

## Step 2 — vectorize the edge stage across all edges

With LMUL = 1 the MAC ran on one input's outputs, a handful of elements.
Step 2 evaluates the spline MAC and the base/spline scaling for all
`in × out` edges of a layer at LMUL = 4, gathering each edge's basis values
and interval index by its input number (an index table built at set-up).
The per-edge terms are then accumulated into the output nodes in input
order, as the saturating sums require. 14–21 % fewer instructions than
step 1.

## Step 3 — whole layer in one strip, transposed knots

The input stage moves to LMUL = 4, so a whole layer's inputs fit in one
strip, and the knot table is transposed at set-up so that knot `j` of all
inputs is one unit-stride load. airfoil and wine improve by 6–7 %. toyfn gets
15 % worse. The disassembly shows why: at LMUL = 4 the basis recursion holds
more live register groups than the 32 vector registers provide, and the
compiler inserts whole-register spills and fills: 84 `vs<n>r`/`vl<n>re`
instructions in the program text, against 2 in step 2
(`results/raw/phase4/20261204_spills.log`). toyfn has 2 and 5 inputs per layer, so one
strip saves little and the spill traffic dominates.

## Step 4 — input stage at LMUL = 2

LMUL = 2 halves the register-group size and cuts the spill/fill instructions
in the program text to 33. airfoil drops another 13 % and toyfn becomes the best of the four.
wine, with 11 inputs in its first layer, now needs two strips of 8 and is
13 % slower than step 3.

No single LMUL is best for every layer width at VLEN = 128: step 4 is best
on airfoil and toyfn, step 3 on wine. Step 4 is the default build.
