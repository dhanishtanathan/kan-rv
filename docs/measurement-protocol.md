# Measurement protocol

How every number in `results/` is produced, and what each one means.

## Programs

Each kernel variant is built from `sw/kernels/<variant>/` together with the
shared driver `sw/kernels/common/bench_main.c` and a model header generated
from the trained export (`sw/mapping/gen_c_model.py`). The header holds the
model in the frozen fixed-point format, every test sample of the
benchmark, and the output the fixed-point golden model produces for it.

The driver:

1. enables all counters (`mcountinhibit = 0`);
2. runs `kan_setup()` and reads `mcycle`/`minstret` around it (SETUP line).
   Only the KAN-RV kernel has a set-up step: it loads the FU tables with
   `kan.wtab`;
3. runs `kan_infer()` on every test sample, reading the counters once before
   the first sample and once after the last (TOTAL line);
4. compares every output word with the golden value. A run counts as
   bit-exact only when `mismatches=0`; the program's exit code is the number
   of mismatching samples.

The output check runs inside the timed loop, so TOTAL includes one
comparison per output per sample. It is the same code in every variant.

Build: `riscv32-unknown-elf-gcc` 16.1, `-O2`, `-march=rv32imc_zicsr` for the
scalar and KAN-RV kernels and `rv32imc_zicsr_zve64x_zvl128b` for RVV
(`scripts/kernel_build.sh`).

## Targets

**Spike** (`scripts/kernel_run.sh VARIANT BENCH spike`). Functional
reference. Spike retires one instruction per cycle, so its "cycles" are
instructions; it is used for bit-exactness and for instruction counts, never
for timing. The KAN-RV instructions are added with an extension library
(`toolchain/spike/kanrv.cc`), loaded with `--extlib` and `_xkanrv` in the ISA
string.

**cv32e40x in Verilator** (`... rtl`). Cycle counts. The testbench
(`hw/tb/verilator/`) connects the unmodified core to a single-cycle OBI RAM:
grant in the request cycle, read data one cycle later, no wait states. Cycle
counts therefore reflect the core pipeline with ideal memory. The testbench
is built twice (`scripts/tb_build.sh`): `base` with the X-IF tied off, and
`kanfu` with the KAN-RV FU attached through the X-IF.

## Region profile (scalar kernel)

Builds with `PROFILE=1` define `KAN_PROFILE`, which brackets the five
phases of the kernel (SiLU, interval search, basis, coefficient MAC and edge
combine, node affines) with `mcycle`/`minstret` reads (`prof.h`). The probes
add work, so profiled runs report more cycles than plain runs (3.7 % on
airfoil). The cost of an empty probe pair is measured at start-up and
printed as the CALIB line: 384 cycles for 64 probes, 6 cycles each. Region
numbers are reported as measured, without subtracting probe cost. On
airfoil that cost is about 11 % of the SiLU region and 9 % of the interval
region, which are short and probed once per input, and under 2 % of the
basis, MAC and node regions. Totals in the summary
tables come from the plain runs.

## RVV kernels

The RVV kernel reproduces the golden arithmetic with RVV fixed-point
instructions under `vxrm = rnu`:

| golden operation | RVV |
|---|---|
| `sat32(rnd(a·b, s))` | `vnclip.wx(vwmul(a, b), s)` |
| `sat32(rnd(a·b, s) + c)` | `vnclip.wx(vwmul(a, b) + (c << s), s)` |
| `rnd(p, s)` for `p` that fits in 32 bits | `vssra(p, s)` |
| `sat32(a + b)` | `vsadd(a, b)` |

Narrowing to 32 bits is used only where the golden value is known to fit.
In the basis recursion the products are a basis value (about 2¹⁴ at most,
since the basis functions are non-negative and sum to one in Q14) times a
span-normalised distance `(x − t_i)/(t_{i+j} − t_i)`, which lies in [0, 1]
inside the support where the guarded recursion evaluates it (about 2¹⁴ at most
in Q14). Their rounded products fit in 32 bits with margin. Every RVV run is
checked bit for bit against the golden output on every test sample.

Spike counts one retired instruction per vector instruction whatever its
LMUL and vl, so instruction counts understate the work of wide vector
instructions. `scripts/rvv_mix.py` reads Spike's commit log and reports,
for 20 samples per benchmark, how many vector instructions ran, how many
vector-register writes happened at each LMUL, and the total number of
elements written. These counts cover the whole program, including start-up
and console output, which are the same for every iteration.

## KAN-RV functional unit

The FU RTL (`hw/kanfu/kanfu.sv`) is tested on its own by
`hw/kanfu/tb/tb_kanfu.cpp` in two modes:

- **random**: random well-formed models loaded through `kan.wtab` (a new
  model every 2,000 `kan.bas`), random operands, and every response compared
  with the C++ reference model `toolchain/spike/kanrv_model.h` (the same code
  the Spike extension runs);
- **trace**: instruction traces written from the Python executable spec
  (`scripts/gen_fu_trace.py`) for the full test set of each benchmark,
  replayed against the RTL.

Latency is measured from request to response, in cycles.

In the core, the FU sits behind the CORE-V-XIF adapter
(`hw/kanfu/kanfu_xif.sv`). Core+FU cycle counts come from the same driver
and testbench as the scalar runs.

## FPGA implementation

`hw/fpga/synth.tcl` runs Vivado 2023.2 out of context on an Artix-7
xc7a100tcsg324-1: synthesis, placement, physical optimisation and routing
of `hw/fpga/fpga_top.sv`, once for the core alone and once for the core with
the FU, under the same 20 ns clock constraint. The core's clock gate is
mapped to a `BUFGCE`. Utilization comes from the routed design. f_max is
computed as `1 / (T − WNS)` from the routed worst setup slack at that
constraint.

## Results layout

`results/raw/` is append-only: every run writes a new tag directory or file,
and failed runs are kept next to the runs that replaced them. Each campaign
directory holds one console log per run, a `campaign.log` with start and end
times, and `runs.csv` parsed from the logs (`scripts/parse_bench.py`).
`scripts/make_figures.py` builds `results/summary.md` and
`results/figures/` from those files only.
