// Reference C++ model of the KAN-RV functional unit, shared by the Spike
// extension (kanrv.cc) and the RTL testbench (hw/kanfu/tb). Semantics:
// docs/isa-spec.md. Results are defined for well-formed tables (see there).
#ifndef KANRV_MODEL_H
#define KANRV_MODEL_H

#include <cstdint>
#include <cstring>

#ifndef KAN_VAL_F
#error "build with -DKAN_VAL_F=<frozen val_f>"
#endif
#ifndef KAN_BAS_F
#define KAN_BAS_F 14
#endif
#ifndef KAN_REC_F
#define KAN_REC_F 28
#endif

namespace kanrv {

constexpr int K = 3;
constexpr int N_KNOTS = 12;
constexpr int N_COEF = N_KNOTS - K - 1;
constexpr int MAX_INP = 32, MAX_EDGE = 64, MAX_NODE = 16, SILU_N = 513;

enum { R_KNOT, R_RECIP, R_COEF, R_SB, R_SP, R_NODE, R_SILU, R_COUNT };
constexpr int REGION_SIZE[R_COUNT] = {
    MAX_INP * N_KNOTS, MAX_INP * K * (N_KNOTS - 1), MAX_EDGE * N_COEF,
    MAX_EDGE, MAX_EDGE, MAX_NODE * 4, SILU_N};

inline int32_t sat32(int64_t v) {
  if (v > INT32_MAX) return INT32_MAX;
  if (v < INT32_MIN) return INT32_MIN;
  return static_cast<int32_t>(v);
}
inline int64_t rsr(int64_t v, int s) { return (v + (int64_t(1) << (s - 1))) >> s; }

struct unit_t {
  int32_t tab[R_COUNT][MAX_INP * K * (N_KNOTS - 1)];  // largest region
  int32_t base = 0;
  int m = -1;
  int32_t bas[K + 1] = {0, 0, 0, 0};

  void reset() {
    std::memset(tab, 0, sizeof(tab));
    base = 0;
    m = -1;
    for (auto &b : bas) b = 0;
  }

  void wtab(uint32_t a, int32_t d) {
    uint32_t region = (a >> 12) & 0xF, index = a & 0xFFF;
    if (region < R_COUNT && index < uint32_t(REGION_SIZE[region]))
      tab[region][index] = d;
  }

  int32_t silu(int32_t x) const {
    const int f = KAN_VAL_F, shift = f - 5;
    if (x >= (8 << f)) return x;
    if (x < -(8 << f)) return 0;
    int32_t pos = x + (8 << f);
    int32_t idx = pos >> shift;
    int32_t frac = pos - (idx << shift);
    int32_t lo = tab[R_SILU][idx], hi = tab[R_SILU][idx + 1];
    if (shift == 0) return lo;
    return sat32(lo + rsr((int64_t(hi) - lo) * frac, shift));
  }

  int32_t bas_op(int32_t x, uint32_t inp) {
    inp &= MAX_INP - 1;
    const int32_t *kn = &tab[R_KNOT][inp * N_KNOTS];
    base = silu(x);
    for (auto &b : bas) b = 0;
    m = -1;
    if (x < kn[0] || x >= kn[N_KNOTS - 1]) return m;
    int mm = 0;
    while (mm < N_KNOTS - 2 && x >= kn[mm + 1]) mm++;
    m = mm;
    int32_t B[K + 2] = {0, 0, 0, 1 << KAN_BAS_F, 0};
    for (int j = 1; j <= K; j++) {
      const int32_t *rj = &tab[R_RECIP][(inp * K + j - 1) * (N_KNOTS - 1)];
      for (int t = K - j; t <= K; t++) {
        int i = m - K + t;
        int64_t acc = 0;
        int32_t bl = B[t], br = B[t + 1];
        if (bl && i >= 0 && i + j <= N_KNOTS - 1 && rj[i]) {
          int64_t u = rsr((int64_t(x) - kn[i]) * rj[i], KAN_REC_F - KAN_BAS_F);
          acc += rsr(u * bl, KAN_BAS_F);
        }
        if (br && i + 1 >= 0 && i + j + 1 <= N_KNOTS - 1 && rj[i + 1]) {
          int64_t u = rsr((int64_t(kn[i + j + 1]) - x) * rj[i + 1],
                          KAN_REC_F - KAN_BAS_F);
          acc += rsr(u * br, KAN_BAS_F);
        }
        B[t] = static_cast<int32_t>(acc);
      }
    }
    for (int t = 0; t <= K; t++) bas[t] = B[t];
    return m;
  }

  int32_t edge_op(int32_t acc, uint32_t e) {
    e &= MAX_EDGE - 1;
    int32_t spl = 0;
    if (m >= 0) {
      const int32_t *c = &tab[R_COEF][e * N_COEF];
      int64_t s = 0;
      int lo = m - K > 0 ? m - K : 0, hi = m < N_COEF - 1 ? m : N_COEF - 1;
      for (int t = lo; t <= hi; t++) s += int64_t(bas[t - m + K]) * c[t];
      spl = sat32(rsr(s, KAN_BAS_F));
    }
    int32_t a = sat32(rsr(int64_t(tab[R_SB][e]) * base, KAN_VAL_F));
    a = sat32(int64_t(a) + sat32(rsr(int64_t(tab[R_SP][e]) * spl, KAN_VAL_F)));
    return sat32(int64_t(acc) + a);
  }

  int32_t node_op(int32_t s, uint32_t n) {
    n &= MAX_NODE - 1;
    const int32_t *p = &tab[R_NODE][n * 4];
    int32_t v = sat32(rsr(int64_t(p[0]) * s, KAN_VAL_F) + p[1]);
    return sat32(rsr(int64_t(p[2]) * v, KAN_VAL_F) + p[3]);
  }
};

}  // namespace kanrv

#endif
