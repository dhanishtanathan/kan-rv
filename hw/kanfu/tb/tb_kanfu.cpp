// Verilator testbench for the KAN-RV functional unit (hw/kanfu/kanfu.sv).
//
// Two modes, both comparing every response with a reference:
//
//   +random=N [+seed=S]  N random operations per instruction (kan.bas,
//                        kan.edge, kan.node) on well-formed random models,
//                        checked against the C++ reference model
//                        (toolchain/spike/kanrv_model.h). A new random model
//                        is loaded through kan.wtab every 2,000 kan.bas.
//   +trace=FILE          replay an instruction trace produced from the Python
//                        executable spec (scripts/gen_fu_trace.py): lines
//                        "op rs1 rs2 expected_rd" in hex.
//
// Prints one RESULT line with counts and mismatches, and one LATENCY line
// per instruction (min/mean/max cycles from request to response).
// Exit code: 0 if no mismatches.

#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <random>
#include <string>

#include "Vkanfu.h"
#include "verilated.h"
#include "kanrv_model.h"

namespace {

struct Lat {
  uint64_t n = 0, sum = 0, mn = UINT64_MAX, mx = 0;
  void add(uint64_t c) {
    n++;
    sum += c;
    if (c < mn) mn = c;
    if (c > mx) mx = c;
  }
};

class Dut {
 public:
  Dut() : top_(std::make_unique<Vkanfu>()) {
    top_->clk_i = 0;
    top_->rst_ni = 0;
    top_->req_valid_i = 0;
    top_->rsp_ready_i = 1;
    for (int i = 0; i < 4; i++) tick();
    top_->rst_ni = 1;
    tick();
  }
  ~Dut() { top_->final(); }

  // Issue one instruction; returns rd and the cycle count to the response.
  uint32_t exec(int op, uint32_t rs1, uint32_t rs2, uint64_t *cycles) {
    top_->req_valid_i = 1;
    top_->req_op_i = op;
    top_->req_rs1_i = rs1;
    top_->req_rs2_i = rs2;
    uint64_t c = 0;
    while (!top_->req_ready_o) { tick(); c++; }
    tick();
    c++;
    top_->req_valid_i = 0;
    while (!top_->rsp_valid_o) { tick(); c++; }
    uint32_t r = top_->rsp_data_o;
    tick();  // response consumed (rsp_ready_i = 1)
    *cycles = c;
    return r;
  }
  uint64_t total_cycles() const { return cyc_; }

 private:
  void tick() {
    top_->clk_i = 1;
    top_->eval();
    top_->clk_i = 0;
    top_->eval();
    cyc_++;
  }
  std::unique_ptr<Vkanfu> top_;
  uint64_t cyc_ = 0;
};

const char *kOpName[4] = {"kan.wtab", "kan.bas", "kan.edge", "kan.node"};

struct Bench {
  Dut dut;
  kanrv::unit_t ref;
  Lat lat[4];
  uint64_t count[4] = {0, 0, 0, 0};
  uint64_t mism[4] = {0, 0, 0, 0};
  int reported = 0;

  Bench() { ref.reset(); }

  void check(int op, uint32_t rs1, uint32_t rs2, uint32_t want) {
    uint64_t c;
    uint32_t got = dut.exec(op, rs1, rs2, &c);
    count[op]++;
    lat[op].add(c);
    if (op != 0 && got != want) {
      mism[op]++;
      if (reported++ < 10)
        std::printf("MISMATCH %s rs1=%08x rs2=%08x got=%08x want=%08x\n",
                    kOpName[op], rs1, rs2, got, want);
    }
  }
  // Run on both the DUT and the C++ reference.
  void both(int op, uint32_t rs1, uint32_t rs2) {
    int32_t a = static_cast<int32_t>(rs1), b = static_cast<int32_t>(rs2);
    uint32_t want = 0;
    switch (op) {
      case 0: ref.wtab(rs1, b); break;
      case 1: want = static_cast<uint32_t>(ref.bas_op(a, rs2)); break;
      case 2: want = static_cast<uint32_t>(ref.edge_op(a, rs2)); break;
      case 3: want = static_cast<uint32_t>(ref.node_op(a, rs2)); break;
    }
    check(op, rs1, rs2, want);
  }
};

uint32_t addr(int region, int index) {
  return (static_cast<uint32_t>(region) << 12) | static_cast<uint32_t>(index);
}

// ---------------------------------------------------------------------------
// random mode
// ---------------------------------------------------------------------------
struct Rng {
  std::mt19937_64 g;
  explicit Rng(uint64_t s) : g(s) {}
  int64_t range(int64_t lo, int64_t hi) {  // inclusive
    return std::uniform_int_distribution<int64_t>(lo, hi)(g);
  }
  bool chance(double p) { return std::uniform_real_distribution<>(0, 1)(g) < p; }
  int32_t any32() { return static_cast<int32_t>(g()); }
  // value mixing small, medium and extreme magnitudes
  int32_t mixed(int f) {
    double p = std::uniform_real_distribution<>(0, 1)(g);
    if (p < 0.05) return chance(0.5) ? INT32_MAX : INT32_MIN;
    if (p < 0.15) return any32();
    if (p < 0.25) return 0;
    return static_cast<int32_t>(range(-(int64_t(4) << f), int64_t(4) << f));
  }
};

int32_t knots[kanrv::MAX_INP][kanrv::N_KNOTS];

void load_random_model(Bench &b, Rng &r) {
  constexpr int f = KAN_VAL_F;
  // SiLU table: the frozen formula (well-formed by construction)
  for (int v = 0; v < kanrv::SILU_N; v++) {
    double xv = -8.0 + v / 32.0;
    double y = xv / (1.0 + std::exp(-xv));
    int64_t q = static_cast<int64_t>(std::floor(y * double(int64_t(1) << f) + 0.5));
    b.both(0, addr(kanrv::R_SILU, v), static_cast<uint32_t>(q));
  }
  for (int i = 0; i < kanrv::MAX_INP; i++) {
    // non-decreasing knots; spans from 0 (empty) to a few units
    int64_t k = r.range(-(int64_t(6) << f), int64_t(2) << f);
    for (int j = 0; j < kanrv::N_KNOTS; j++) {
      knots[i][j] = static_cast<int32_t>(k);
      b.both(0, addr(kanrv::R_KNOT, i * 12 + j), static_cast<uint32_t>(k));
      double p = std::uniform_real_distribution<>(0, 1)(r.g);
      int64_t span = p < 0.04 ? 0 : p < 0.10 ? r.range(1, 8)
                                            : r.range(1, int64_t(1) << (f + 1));
      k += span;
    }
    for (int j = 1; j <= 3; j++)
      for (int q = 0; q < kanrv::N_KNOTS - j; q++) {
        int64_t dt = int64_t(knots[i][q + j]) - knots[i][q];
        int64_t rc = dt > 0 ? ((int64_t(1) << KAN_REC_F) + dt / 2) / dt : 0;
        b.both(0, addr(kanrv::R_RECIP, (i * 3 + j - 1) * 11 + q),
               static_cast<uint32_t>(rc));
      }
  }
  for (int e = 0; e < kanrv::MAX_EDGE; e++) {
    for (int t = 0; t < kanrv::N_COEF; t++)
      b.both(0, addr(kanrv::R_COEF, e * 8 + t), static_cast<uint32_t>(r.mixed(f)));
    b.both(0, addr(kanrv::R_SB, e), static_cast<uint32_t>(r.mixed(f)));
    b.both(0, addr(kanrv::R_SP, e), static_cast<uint32_t>(r.mixed(f)));
  }
  for (int n = 0; n < kanrv::MAX_NODE * 4; n++)
    b.both(0, addr(kanrv::R_NODE, n), static_cast<uint32_t>(r.mixed(f)));
}

int32_t random_x(Rng &r, int inp) {
  const int32_t *kn = knots[inp];
  double p = std::uniform_real_distribution<>(0, 1)(r.g);
  if (p < 0.55) return static_cast<int32_t>(r.range(kn[0], kn[11]));
  if (p < 0.75) return kn[r.range(0, 11)] + static_cast<int32_t>(r.range(-1, 1));
  if (p < 0.85) return static_cast<int32_t>(r.range(kn[0] - 100000, kn[0] - 1));
  if (p < 0.90) return kn[11] + static_cast<int32_t>(r.range(0, 100000));
  return r.mixed(KAN_VAL_F);
}

int run_random(uint64_t n, uint64_t seed) {
  Bench b;
  Rng r(seed);
  uint64_t since_load = 0;
  load_random_model(b, r);
  while (b.count[1] < n || b.count[2] < n || b.count[3] < n) {
    if (since_load++ == 2000) {
      load_random_model(b, r);
      since_load = 0;
    }
    int inp = static_cast<int>(r.range(0, kanrv::MAX_INP - 1));
    // occasionally an out-of-range index (wraps modulo the table size)
    uint32_t inp_field = r.chance(0.02) ? static_cast<uint32_t>(r.any32())
                                        : static_cast<uint32_t>(inp);
    int32_t x = random_x(r, static_cast<int>(inp_field & 31));
    if (b.count[1] < n) b.both(1, static_cast<uint32_t>(x), inp_field);
    int ne = static_cast<int>(r.range(1, 8));
    for (int k = 0; k < ne && b.count[2] < n; k++) {
      uint32_t e = r.chance(0.02) ? static_cast<uint32_t>(r.any32())
                                  : static_cast<uint32_t>(r.range(0, 63));
      b.both(2, static_cast<uint32_t>(r.mixed(KAN_VAL_F)), e);
    }
    if (b.count[3] < n) {
      uint32_t nd = r.chance(0.02) ? static_cast<uint32_t>(r.any32())
                                   : static_cast<uint32_t>(r.range(0, 15));
      b.both(3, static_cast<uint32_t>(r.mixed(KAN_VAL_F)), nd);
    }
  }
  std::printf("RESULT mode=random seed=%" PRIu64 " n_per_insn=%" PRIu64
              " wtab=%" PRIu64 " bas=%" PRIu64 " edge=%" PRIu64
              " node=%" PRIu64 " mismatches=%" PRIu64 " sim_cycles=%" PRIu64
              "\n", seed, n, b.count[0], b.count[1], b.count[2], b.count[3],
              b.mism[1] + b.mism[2] + b.mism[3], b.dut.total_cycles());
  for (int op = 0; op < 4; op++)
    std::printf("LATENCY op=%s n=%" PRIu64 " min=%" PRIu64 " mean=%.3f max=%"
                PRIu64 "\n", kOpName[op], b.lat[op].n, b.lat[op].mn,
                double(b.lat[op].sum) / double(b.lat[op].n), b.lat[op].mx);
  return (b.mism[1] + b.mism[2] + b.mism[3]) ? 1 : 0;
}

// ---------------------------------------------------------------------------
// trace mode
// ---------------------------------------------------------------------------
int run_trace(const char *path) {
  FILE *fp = std::fopen(path, "r");
  if (!fp) { std::printf("cannot open %s\n", path); return 2; }
  Bench b;
  unsigned op, rs1, rs2, want;
  while (std::fscanf(fp, "%u %x %x %x", &op, &rs1, &rs2, &want) == 4)
    b.check(static_cast<int>(op), rs1, rs2, want);
  std::fclose(fp);
  std::printf("RESULT mode=trace file=%s wtab=%" PRIu64 " bas=%" PRIu64
              " edge=%" PRIu64 " node=%" PRIu64 " mismatches=%" PRIu64
              " sim_cycles=%" PRIu64 "\n", path, b.count[0], b.count[1],
              b.count[2], b.count[3], b.mism[1] + b.mism[2] + b.mism[3],
              b.dut.total_cycles());
  for (int o = 0; o < 4; o++)
    std::printf("LATENCY op=%s n=%" PRIu64 " min=%" PRIu64 " mean=%.3f max=%"
                PRIu64 "\n", kOpName[o], b.lat[o].n, b.lat[o].mn,
                double(b.lat[o].sum) / double(b.lat[o].n), b.lat[o].mx);
  return (b.mism[1] + b.mism[2] + b.mism[3]) ? 1 : 0;
}

}  // namespace

int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  if (const char *a = Verilated::commandArgsPlusMatch("trace=")) {
    if (*a) return run_trace(a + 7);
  }
  uint64_t n = 1000, seed = 1;
  if (const char *a = Verilated::commandArgsPlusMatch("random=")) {
    if (*a) n = std::strtoull(a + 8, nullptr, 10);
  }
  if (const char *a = Verilated::commandArgsPlusMatch("seed=")) {
    if (*a) seed = std::strtoull(a + 6, nullptr, 10);
  }
  return run_random(n, seed);
}
