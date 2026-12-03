# KAN-RV

Kolmogorov–Arnold network (KAN) inference on a small RISC-V core, done three
ways and measured on the same benchmarks:

- a scalar RV32IMC kernel;
- an RVV (Zve64x) kernel;
- four custom instructions (`kan.wtab`, `kan.bas`, `kan.edge`, `kan.node`)
  executed by a functional unit attached to the cv32e40x core through the
  CORE-V-XIF.

Every implementation computes the same 32-bit fixed-point arithmetic as a
Python golden model, and every run checks its outputs against that model bit
for bit on the full test set.

## Results

Three trained KANs (pykan, B-splines with G = 5, k = 3):

| benchmark | task | network | test samples |
|---|---|---|---|
| airfoil | UCI Airfoil Self-Noise, regression | [5, 8, 1] | 301 |
| wine | UCI Wine Quality (red), regression | [11, 4, 1] | 320 |
| toyfn | f(x₁, x₂) = exp(sin(πx₁) + x₂²) | [2, 5, 1] | 600 |

**Cycles per inference on cv32e40x** (Verilator, single-cycle memory),
scalar kernel against the custom-instruction kernel on the core with the
functional unit:

| benchmark | scalar | KAN-RV | speedup | table load (once per model) |
|---|---|---|---|---|
| airfoil | 22,713 | 2,174 | 10.45× | 17,342 cycles |
| wine | 24,445 | 2,227 | 10.98× | 18,089 cycles |
| toyfn | 10,150 | 989 | 10.26× | 10,807 cycles |

![cycles per inference](results/figures/cycles_per_inference.png)

**Where the scalar kernel spends its cycles.** Basis evaluation and the
coefficient MAC together take 87–91 % of the profiled cycles:

![scalar breakdown](results/figures/scalar_breakdown.png)

**Instructions retired per inference** on Spike, for the scalar kernel, the
four RVV optimization steps and the custom instructions (Spike counts a
vector instruction once regardless of its length; see
[docs/rvv-iterations.md](docs/rvv-iterations.md)):

![instructions per inference](results/figures/instret_per_inference.png)

**Fixed-point format.** Values are int32 with 16 fraction bits, basis values
use 14, and knot-span reciprocals are stored as `round(2^28 / span)`. Across
the sweep of 8–20 fraction bits the test-set R² never moves by more than
0.001 from the float model; the format was chosen at the bottom of the
maximum-error curve:

![format sweep](results/figures/qsweep_error.png)

All tables, including the full sweep and the RVV instruction mix, are in
[results/summary.md](results/summary.md).

### Functional unit

- 10⁶ random operations each of `kan.bas`, `kan.edge` and `kan.node`
  (plus 1,280,500 `kan.wtab` table writes) on random models: 0 mismatches
  against the C++ reference model.
- Instruction traces from the Python spec for every test sample of all
  three benchmarks: 0 mismatches.
- Latency in cycles, random operands: `kan.bas` 14–50 (mean 42.5),
  `kan.edge` 4–12 (mean 8.6), `kan.node` 4, `kan.wtab` 1. On the benchmark
  traces every `kan.bas` takes 50 and `kan.edge` 10–12.
- One shared 34 × 34-bit multiplier; the model tables live in the unit's own
  memory (2,513 words).
- The same scalar binaries run on the core with and without the unit retire
  the same number of instructions; the cycle count differs by one cycle per
  run (out of 6–8 million).

**FPGA implementation** (Vivado 2023.2, Artix-7 xc7a100t, out of context,
routed under a 20 ns constraint; f_max = 1 / (20 ns − WNS)):

| configuration | LUTs | FFs | BRAM tiles | DSPs | f_max |
|---|---|---|---|---|---|
| cv32e40x | 4,297 | 2,441 | 0 | 3 | 50.8 MHz |
| cv32e40x + KAN-RV unit | 6,288 | 3,738 | 5 | 7 | 30.4 MHz |

The unit adds 1,991 LUTs and 1,297 flip-flops. Its longest path runs from
the interval-index register through the multiplier and the carry chains
after it into the result register, in one cycle (58 logic levels; see
`results/raw/phase5/20261204_vivado/core_kanfu/timing_paths.rpt`).

## Repository layout

| path | contents |
|---|---|
| `sw/golden/` | float and fixed-point golden models, the executable ISA spec (`kanrv_isa.py`), property tests |
| `sw/mapping/` | training, export from pykan, C header generation |
| `sw/kernels/` | scalar, RVV and KAN-RV kernels and the shared benchmark driver |
| `toolchain/spike/` | Spike extension for the custom instructions |
| `hw/kanfu/` | functional unit RTL, X-IF adapter, unit testbench |
| `hw/tb/verilator/` | cv32e40x testbench |
| `hw/fpga/` | Vivado synthesis top and script |
| `hw/core/` | cv32e40x 0.10.0 (git submodule) |
| `scripts/` | build, run and campaign scripts, figure generation |
| `results/raw/` | every log and CSV the numbers come from |
| `docs/` | ISA specification, measurement protocol, quantization report, RVV notes |

## Reproducing

Tools: RISC-V GCC 16.1, Spike 1.1.1-dev, Verilator 5.024, Python 3.12
(`requirements.lock`), Vivado 2023.2 for the FPGA numbers. Exact versions
are in [docs/environment.md](docs/environment.md).

```bash
git submodule update --init hw/core
python -m venv .venv && .venv/bin/pip install -r requirements.lock

# train the benchmarks and check the golden models (Phase 1)
bash scripts/phase1_train.sh <tag>
bash scripts/phase1_verify.sh <tag>

# simulators
bash toolchain/spike/build.sh
bash scripts/tb_build.sh base
bash scripts/tb_build.sh kanfu
bash hw/kanfu/tb/build.sh

# one run: VARIANT BENCH TARGET [PROFILE]
bash scripts/kernel_run.sh kanrv airfoil rtl

# a campaign over all benchmarks, logged to results/raw/<phase>/<tag>/
bash scripts/campaign.sh phase2 <tag> scalar:spike:0 scalar:rtl:0 scalar:rtl:1

python scripts/make_figures.py
```

The measurement method is described in
[docs/measurement-protocol.md](docs/measurement-protocol.md), the
instructions in [docs/isa-spec.md](docs/isa-spec.md).

The datasets are not included; `sw/mapping/train_benchmarks.py` downloads
the two UCI datasets and generates the toy function.
