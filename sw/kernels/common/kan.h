/* KAN-RV kernel interface.
 *
 * Tables come from a generated model header (sw/mapping/gen_c_model.py),
 * which also defines KAN_VAL_F, KAN_BAS_F, KAN_REC_F, KAN_K and the
 * dimensions. Every kernel implementation (scalar, RVV, KAN-RV) provides
 * kan_infer() and must reproduce the fixed-point golden model
 * (sw/golden/kanrv_golden/kan_fixed.py) bit for bit.
 */
#ifndef KANRV_KAN_H
#define KANRV_KAN_H

#include <stdint.h>

typedef struct {
    int in_dim, out_dim, n_knots, n_coef;
    const int32_t *grid;   /* [in][n_knots], Q(val_f)                      */
    const int32_t *recip;  /* [k][in][n_knots-1], round(2^rec_f / span)    */
    const int32_t *coef;   /* [in][out][n_coef], Q(val_f)                  */
    const int32_t *sb;     /* [in][out] base scale (edge mask folded in)   */
    const int32_t *sp;     /* [in][out] spline scale (edge mask folded in) */
    const int32_t *sn_s, *sn_b, *nd_s, *nd_b; /* [out] affines            */
} kan_layer_t;

static inline int32_t kan_sat32(int64_t v)
{
    if (v > INT32_MAX) return INT32_MAX;
    if (v < INT32_MIN) return INT32_MIN;
    return (int32_t)v;
}

/* Round-half-up arithmetic right shift, s >= 1. */
static inline int64_t kan_rsr(int64_t v, int s)
{
    return (v + ((int64_t)1 << (s - 1))) >> s;
}

#endif
