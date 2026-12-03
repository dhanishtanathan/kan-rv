/* Scalar RV32IMC KAN inference kernel (Phase 2 baseline).
 *
 * Same arithmetic as the fixed-point golden model, restructured the way an
 * optimizing programmer would: the interval search and the Cox-de Boor basis
 * depend only on the input, so they run once per input and are shared by
 * every output node. Accumulation order over inputs is unchanged, so the
 * result is bit-identical to the golden model.
 *
 * Regions (prof.h): SiLU base path, interval search, basis evaluation,
 * coefficient MAC (including the per-edge scale/combine and its table
 * addressing), node affines.
 */
#include "kan.h"
#include "kan_model.h"
#include "prof.h"

#define K KAN_K

static int32_t silu_q(int32_t x)
{
    const int f = KAN_VAL_F;
    const int shift = f - 5;
    if (x >= (8 << f)) return x;
    if (x < -(8 << f)) return 0;
    int32_t pos = x + (8 << f);
    int32_t idx = pos >> shift;
    int32_t frac = pos - (idx << shift);
    int32_t lo = kan_silu_lut[idx], hi = kan_silu_lut[idx + 1];
    return kan_sat32(lo + kan_rsr((int64_t)(hi - lo) * frac, shift));
}

/* Largest m with knots[m] <= x < knots[m+1]; -1 if outside. */
static int interval(const int32_t *kn, int n, int32_t x)
{
    if (x < kn[0] || x >= kn[n - 1]) return -1;
    int m = 0;
    while (m < n - 2 && x >= kn[m + 1]) m++;
    return m;
}

/* Guarded local Cox-de Boor. b[t] is basis index m-K+t, t = 0..K. */
static void basis(const int32_t *kn, const int32_t *rc, int in_dim, int i_in,
                  int n, int m, int32_t x, int32_t *b)
{
    const int rstride = in_dim * (n - 1);
    int32_t B[K + 2];
    for (int t = 0; t < K + 2; t++) B[t] = 0;
    B[K] = 1 << KAN_BAS_F;
    for (int j = 1; j <= K; j++) {
        const int32_t *rj = rc + (j - 1) * rstride + i_in * (n - 1);
        for (int t = K - j; t <= K; t++) {
            int i = m - K + t;
            int64_t acc = 0;
            int32_t bl = B[t], br = B[t + 1];
            if (bl && i >= 0 && i + j <= n - 1) {
                int32_t r = rj[i];
                if (r) {
                    int64_t u = kan_rsr((int64_t)(x - kn[i]) * r,
                                        KAN_REC_F - KAN_BAS_F);
                    acc += kan_rsr(u * bl, KAN_BAS_F);
                }
            }
            if (br && i + 1 >= 0 && i + j + 1 <= n - 1) {
                int32_t r = rj[i + 1];
                if (r) {
                    int64_t u = kan_rsr((int64_t)(kn[i + j + 1] - x) * r,
                                        KAN_REC_F - KAN_BAS_F);
                    acc += kan_rsr(u * br, KAN_BAS_F);
                }
            }
            B[t] = (int32_t)acc;
        }
    }
    for (int t = 0; t <= K; t++) b[t] = B[t];
}

void kan_infer(const int32_t *x_in, int32_t *y_out)
{
    const int f = KAN_VAL_F;
    int32_t buf_a[KAN_MAX_WIDTH], buf_b[KAN_MAX_WIDTH];
    const int32_t *x = x_in;
    int32_t *y = buf_a;

    for (int l = 0; l < KAN_DEPTH; l++) {
        const kan_layer_t *L = &kan_layers[l];
        const int n = L->n_knots, nc = L->n_coef;
        int32_t s[KAN_MAX_WIDTH];
        for (int o = 0; o < L->out_dim; o++) s[o] = 0;

        for (int i = 0; i < L->in_dim; i++) {
            PROF_BEGIN();
            int32_t xi = x[i];
            int32_t base = silu_q(xi);
            PROF_END(R_SILU);
            const int32_t *kn = L->grid + i * n;
            int m = interval(kn, n, xi);
            PROF_END(R_INTERVAL);
            int32_t b[K + 1];
            if (m >= 0) basis(kn, L->recip, L->in_dim, i, n, m, xi, b);
            PROF_END(R_BASIS);
            const int lo = (m - K > 0) ? m - K : 0;
            const int hi = (m < nc - 1) ? m : nc - 1;
            for (int o = 0; o < L->out_dim; o++) {
                const int e = i * L->out_dim + o;
                int32_t spl = 0;
                if (m >= 0) {
                    const int32_t *c = L->coef + e * nc;
                    int64_t acc = 0;
                    for (int t = lo; t <= hi; t++)
                        acc += (int64_t)b[t - m + K] * c[t];
                    spl = kan_sat32(kan_rsr(acc, KAN_BAS_F));
                }
                int32_t a = kan_sat32(kan_rsr((int64_t)L->sb[e] * base, f));
                a = kan_sat32((int64_t)a +
                              kan_sat32(kan_rsr((int64_t)L->sp[e] * spl, f)));
                s[o] = kan_sat32((int64_t)s[o] + a);
            }
            PROF_END(R_MAC);
        }
        PROF_BEGIN();
        for (int o = 0; o < L->out_dim; o++) {
            int32_t v = kan_sat32(kan_rsr((int64_t)L->sn_s[o] * s[o], f) +
                                  L->sn_b[o]);
            y[o] = kan_sat32(kan_rsr((int64_t)L->nd_s[o] * v, f) + L->nd_b[o]);
        }
        PROF_END(R_NODE);
        x = y;
        y = (y == buf_a) ? buf_b : buf_a;
    }
    for (int o = 0; o < KAN_OUT_DIM; o++) y_out[o] = x[o];
}
