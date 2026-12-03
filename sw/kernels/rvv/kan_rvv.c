/* RVV (Zve64x) KAN inference kernel (Phase 4 baseline).
 *
 * Bit-identical to the fixed-point golden model. The fixed-point idioms map
 * exactly onto RVV fixed-point instructions with vxrm = rnu
 * (round-to-nearest-up: add half an LSB, then shift):
 *   sat32(rnd(a*b, s))     ->  vnclip.wx(vwmul(a, b), s)
 *   sat32(rnd(a*b, s) + c) ->  vnclip.wx(vwmul(a, b) + (c << s), s)
 *   rnd(p, s)              ->  vssra(p, s)  (p known to fit in 32 bits)
 *   sat32(a + b)           ->  vsadd(a, b)
 * Where an intermediate is narrowed to 32 bits, the golden model's value is
 * provably in range (basis values <= ~2^14, span-normalised distances
 * <= ~2^14); see docs/measurement-protocol.md.
 *
 * KAN_RVV_ITER selects the optimization step (results/raw/phase4/):
 *   1  inputs vectorized for SiLU, interval search and basis (LMUL=1,
 *      strip-mined, strided knot loads); MAC vectorized over the outputs of
 *      one input at a time.
 *   2  as 1, but MAC and edge scaling run over all edges of a layer at once
 *      (LMUL=4) with per-edge gathers; accumulation into the output nodes
 *      stays in input order, as the saturating sums require.
 *   3  as 2, plus LMUL=4 for the input stage (a whole layer's inputs in one
 *      strip) and knots transposed at set-up for unit-stride loads.
 *   4  as 3, with the input stage at LMUL=2: LMUL=4 runs out of vector
 *      registers in the basis recursion and the compiler spills.
 */
#include <riscv_vector.h>

#include "kan.h"
#include "kan_model.h"
#include "prof.h"

#ifndef KAN_RVV_ITER
#define KAN_RVV_ITER 4
#endif

#define K KAN_K
#define NK 12            /* knots per input (G=5, k=3) */
#define NR (NK - 1)      /* reciprocal row length */
#define NC (NK - K - 1)  /* coefficients per edge */
#define RNU __RISCV_VXRM_RNU
#define BAS KAN_BAS_F
#define VF KAN_VAL_F

#define CAT_(a, b) a##b
#define CAT(a, b) CAT_(a, b)

/* ---- input-stage element types at LMUL "LM" (mask MB, widened LW) ---- */
#if KAN_RVV_ITER >= 4
#define LM m2
#define LW m4
#define MB b16
#define MBN 16
#elif KAN_RVV_ITER == 3
#define LM m4
#define LW m8
#define MB b8
#define MBN 8
#else
#define LM m1
#define LW m2
#define MB b32
#define MBN 32
#endif
#define VI CAT(CAT(vint32, LM), _t)
#define VU CAT(CAT(vuint32, LM), _t)
#define VW CAT(CAT(vint64, LW), _t)
#define VB CAT(CAT(vbool, MBN), _t)
#define IOP(op) CAT(CAT(__riscv_, op), CAT(_i32, LM))
#define UOP(op) CAT(CAT(__riscv_, op), CAT(_u32, LM))
#define WOP(op) CAT(CAT(__riscv_, op), CAT(_i64, LW))
#define MOP(op) CAT(CAT(__riscv_, op), CAT(CAT(_i32, LM), CAT(_, MB)))
#define MM(op) CAT(CAT(__riscv_, op), MB)
#define SETVL(n) CAT(__riscv_vsetvl_e32, LM)(n)
#define TOU(v) CAT(CAT(CAT(__riscv_vreinterpret_v_i32, LM), _u32), LM)(v)

/* per-layer scratch: basis values, interval and SiLU result per input */
static int32_t g_bas[KAN_MAX_WIDTH][K + 1];
static int32_t g_m[KAN_MAX_WIDTH];
static int32_t g_base[KAN_MAX_WIDTH];
#if KAN_RVV_ITER >= 2
static int32_t g_a[KAN_MAX_WIDTH * KAN_MAX_WIDTH];      /* per-edge terms */
static uint32_t g_e_in[KAN_DEPTH][KAN_MAX_WIDTH * KAN_MAX_WIDTH];
#endif
#if KAN_RVV_ITER >= 3
static int32_t g_knT[KAN_DEPTH][NK][KAN_MAX_WIDTH];      /* [j][input] */
#endif

void kan_setup(void)
{
    __asm__ volatile("csrwi vxrm, 0");  /* rnu */
    for (int l = 0; l < KAN_DEPTH; l++) {
        const kan_layer_t *L = &kan_layers[l];
        (void)L;
#if KAN_RVV_ITER >= 2
        for (int e = 0; e < L->in_dim * L->out_dim; e++)
            g_e_in[l][e] = (uint32_t)(e / L->out_dim);
#endif
#if KAN_RVV_ITER >= 3
        for (int i = 0; i < L->in_dim; i++)
            for (int j = 0; j < NK; j++)
                g_knT[l][j][i] = L->grid[i * NK + j];
#endif
    }
}

/* ------------------------- input stage -------------------------------- */

static VI silu_v(VI x, size_t vl)
{
    const int sh = VF - 5;
    VB hi = MOP(vmsge_vx)(x, 8 << VF, vl);
    VB lo = MOP(vmslt_vx)(x, -(8 << VF), vl);
    VB out = MM(vmor_mm_)(hi, lo, vl);
    VI pos = IOP(vadd_vx)(x, 8 << VF, vl);
    pos = IOP(vmerge_vxm)(pos, 0, out, vl);          /* keep gathers in range */
    VI idx = IOP(vsra_vx)(pos, sh, vl);
    VI frac = IOP(vsub_vv)(pos, IOP(vsll_vx)(idx, sh, vl), vl);
    VU off = UOP(vsll_vx)(TOU(idx), 2, vl);
    VI l0 = CAT(__riscv_vluxei32_v_i32, LM)(kan_silu_lut, off, vl);
    VI l1 = CAT(__riscv_vluxei32_v_i32, LM)(kan_silu_lut + 1, off, vl);
    VW p = CAT(__riscv_vwmul_vv_i64, LW)(IOP(vsub_vv)(l1, l0, vl), frac, vl);
    VI r = IOP(vsadd_vv)(l0, IOP(vnclip_wx)(p, sh, RNU, vl), vl);
    r = IOP(vmerge_vxm)(r, 0, lo, vl);
    return IOP(vmerge_vvm)(r, x, hi, vl);
}

/* One Cox-de Boor term: rnd(rnd((dist) * recip, rec-bas) * b, bas), zero
 * where the index guard fails. kidx/ridx are element indices (clamped). */
static VI cdb_term(const int32_t *grid, const int32_t *recj, VU kidx, VU ridx,
                   VI vx, VI b, VB valid, int sign, size_t vl)
{
    VI kn = CAT(__riscv_vluxei32_v_i32, LM)(grid, UOP(vsll_vx)(kidx, 2, vl), vl);
    VI r = CAT(__riscv_vluxei32_v_i32, LM)(recj, UOP(vsll_vx)(ridx, 2, vl), vl);
    VI d = sign > 0 ? IOP(vsub_vv)(vx, kn, vl) : IOP(vsub_vv)(kn, vx, vl);
    VI u = IOP(vnclip_wx)(CAT(__riscv_vwmul_vv_i64, LW)(d, r, vl),
                          KAN_REC_F - BAS, RNU, vl);
    VI c = IOP(vssra_vx)(IOP(vmul_vv)(u, b, vl), BAS, RNU, vl);
    return IOP(vmerge_vxm)(c, 0, MM(vmnot_m_)(valid, vl), vl);
}

/* New basis value at triangle position t of level j from its two parents
 * (bl = B[t], br = B[t+1]); has_l/has_r skip terms known to be zero. */
static VI cdb_node(const kan_layer_t *L, VU lanes, VI vm, VB inr, VI vx,
                   int j, int t, VI bl, VI br, int has_l, int has_r, size_t vl)
{
    const int32_t *recj = L->recip + (j - 1) * L->in_dim * NR;
    VU kbase = UOP(vmul_vx)(lanes, NK, vl);
    VU rbase = UOP(vmul_vx)(lanes, NR, vl);
    VI vi = IOP(vadd_vx)(vm, t - K, vl);  /* i = m - K + t */
    VI acc = IOP(vmv_v_x)(0, vl);
    if (has_l) {  /* i >= 0 && i + j <= NK-1 */
        VB v = MM(vmand_mm_)(inr, MM(vmand_mm_)(MOP(vmsge_vx)(vi, 0, vl),
                             MOP(vmsle_vx)(vi, NK - 1 - j, vl), vl), vl);
        VU ic = TOU(IOP(vmerge_vxm)(vi, 0, MM(vmnot_m_)(v, vl), vl));
        acc = cdb_term(L->grid, recj, UOP(vadd_vv)(kbase, ic, vl),
                       UOP(vadd_vv)(rbase, ic, vl), vx, bl, v, +1, vl);
    }
    if (has_r) {  /* i + 1 >= 0 && i + j + 1 <= NK-1 */
        VB v = MM(vmand_mm_)(inr, MM(vmand_mm_)(MOP(vmsge_vx)(vi, -1, vl),
                             MOP(vmsle_vx)(vi, NK - 2 - j, vl), vl), vl);
        VU ic = TOU(IOP(vmerge_vxm)(vi, 0, MM(vmnot_m_)(v, vl), vl));
        VU kk = UOP(vadd_vx)(UOP(vadd_vv)(kbase, ic, vl), (uint32_t)(j + 1), vl);
        VU rr = UOP(vadd_vx)(UOP(vadd_vv)(rbase, ic, vl), 1u, vl);
        acc = IOP(vadd_vv)(acc, cdb_term(L->grid, recj, kk, rr, vx, br, v,
                                         -1, vl), vl);
    }
    return acc;
}

static void input_stage(int l, const kan_layer_t *L, const int32_t *x)
{
    for (int i0 = 0; i0 < L->in_dim;) {
        size_t vl = SETVL((size_t)(L->in_dim - i0));
        PROF_BEGIN();
        VI vx = IOP(vle32_v)(x + i0, vl);
        IOP(vse32_v)(g_base + i0, silu_v(vx, vl), vl);
        PROF_END(R_SILU);

#if KAN_RVV_ITER >= 3
#define KNOT(j) IOP(vle32_v)(&g_knT[l][j][i0], vl)
#else
#define KNOT(j) IOP(vlse32_v)(L->grid + i0 * NK + (j), NK * 4, vl)
#endif
        (void)l;
        VB inr = MM(vmand_mm_)(MOP(vmsge_vv)(vx, KNOT(0), vl),
                               MOP(vmslt_vv)(vx, KNOT(NK - 1), vl), vl);
        VI vm = IOP(vmv_v_x)(0, vl);
        for (int j = 1; j <= NK - 2; j++)
            vm = CAT(IOP(vadd_vx), _mu)(MOP(vmsge_vv)(vx, KNOT(j), vl), vm,
                                        vm, 1, vl);
        vm = IOP(vmerge_vxm)(vm, -1, MM(vmnot_m_)(inr, vl), vl);
        IOP(vse32_v)(g_m + i0, vm, vl);
#undef KNOT
        PROF_END(R_INTERVAL);

        VU lanes = UOP(vadd_vx)(CAT(__riscv_vid_v_u32, LM)(vl), (uint32_t)i0, vl);
        VI z = IOP(vmv_v_x)(0, vl);
        VI b3 = IOP(vmerge_vxm)(z, 1 << BAS, inr, vl);
        VI b2 = z, b1 = z, b0 = z;
        /* level 1 */
        b2 = cdb_node(L, lanes, vm, inr, vx, 1, 2, b2, b3, 0, 1, vl);
        b3 = cdb_node(L, lanes, vm, inr, vx, 1, 3, b3, z, 1, 0, vl);
        /* level 2 */
        b1 = cdb_node(L, lanes, vm, inr, vx, 2, 1, b1, b2, 0, 1, vl);
        b2 = cdb_node(L, lanes, vm, inr, vx, 2, 2, b2, b3, 1, 1, vl);
        b3 = cdb_node(L, lanes, vm, inr, vx, 2, 3, b3, z, 1, 0, vl);
        /* level 3 */
        b0 = cdb_node(L, lanes, vm, inr, vx, 3, 0, b0, b1, 0, 1, vl);
        b1 = cdb_node(L, lanes, vm, inr, vx, 3, 1, b1, b2, 1, 1, vl);
        b2 = cdb_node(L, lanes, vm, inr, vx, 3, 2, b2, b3, 1, 1, vl);
        b3 = cdb_node(L, lanes, vm, inr, vx, 3, 3, b3, z, 1, 0, vl);
        CAT(__riscv_vsse32_v_i32, LM)(&g_bas[i0][0], 16, b0, vl);
        CAT(__riscv_vsse32_v_i32, LM)(&g_bas[i0][1], 16, b1, vl);
        CAT(__riscv_vsse32_v_i32, LM)(&g_bas[i0][2], 16, b2, vl);
        CAT(__riscv_vsse32_v_i32, LM)(&g_bas[i0][3], 16, b3, vl);
        PROF_END(R_BASIS);
        i0 += (int)vl;
    }
}

/* ------------------------- edge stage --------------------------------- */

#if KAN_RVV_ITER == 1
/* MAC over the outputs of one input at a time (LMUL=1). */
static void edge_stage(int l, const kan_layer_t *L, int32_t *s)
{
    (void)l;
    const int od = L->out_dim;
    for (int i = 0; i < L->in_dim; i++) {
        PROF_BEGIN();
        const int m = g_m[i];
        const int32_t base = g_base[i];
        for (int o0 = 0; o0 < od;) {
            size_t vl = __riscv_vsetvl_e32m1((size_t)(od - o0));
            const int e0 = i * od + o0;
            vint32m1_t spl = __riscv_vmv_v_x_i32m1(0, vl);
            if (m >= 0) {
                const int lo = m - K > 0 ? m - K : 0;
                const int hi = m < NC - 1 ? m : NC - 1;
                vint64m2_t acc = __riscv_vmv_v_x_i64m2(0, vl);
                for (int t = lo; t <= hi; t++) {
                    vint32m1_t c = __riscv_vlse32_v_i32m1(
                        L->coef + e0 * NC + t, NC * 4, vl);
                    acc = __riscv_vwmacc_vx_i64m2(acc, g_bas[i][t - m + K],
                                                  c, vl);
                }
                spl = __riscv_vnclip_wx_i32m1(acc, BAS, RNU, vl);
            }
            vint32m1_t sb = __riscv_vle32_v_i32m1(L->sb + e0, vl);
            vint32m1_t sp = __riscv_vle32_v_i32m1(L->sp + e0, vl);
            vint32m1_t a = __riscv_vnclip_wx_i32m1(
                __riscv_vwmul_vx_i64m2(sb, base, vl), VF, RNU, vl);
            vint32m1_t t2 = __riscv_vnclip_wx_i32m1(
                __riscv_vwmul_vv_i64m2(sp, spl, vl), VF, RNU, vl);
            a = __riscv_vsadd_vv_i32m1(a, t2, vl);
            vint32m1_t sv = __riscv_vle32_v_i32m1(s + o0, vl);
            __riscv_vse32_v_i32m1(s + o0, __riscv_vsadd_vv_i32m1(sv, a, vl),
                                  vl);
            o0 += (int)vl;
        }
        PROF_END(R_MAC);
    }
}
#else
/* All edges of the layer at once (LMUL=4), then in-order accumulation. */
static void edge_stage(int l, const kan_layer_t *L, int32_t *s)
{
    const int od = L->out_dim, ne = L->in_dim * od;
    PROF_BEGIN();
    for (int e0 = 0; e0 < ne;) {
        size_t vl = __riscv_vsetvl_e32m4((size_t)(ne - e0));
        vuint32m4_t ein = __riscv_vle32_v_u32m4(&g_e_in[l][e0], vl);
        vuint32m4_t ein4 = __riscv_vsll_vx_u32m4(ein, 2, vl);
        vint32m4_t m = __riscv_vluxei32_v_i32m4(g_m, ein4, vl);
        vint32m4_t base = __riscv_vluxei32_v_i32m4(g_base, ein4, vl);
        vuint32m4_t eid = __riscv_vadd_vx_u32m4(__riscv_vid_v_u32m4(vl),
                                                (uint32_t)e0, vl);
        vuint32m4_t cb = __riscv_vmul_vx_u32m4(eid, NC, vl);
        vuint32m4_t bb = __riscv_vsll_vx_u32m4(ein, 4, vl); /* *(K+1)*4 */
        vint64m8_t acc = __riscv_vmv_v_x_i64m8(0, vl);
        for (int tt = 0; tt <= K; tt++) {
            vint32m4_t t = __riscv_vadd_vx_i32m4(m, tt - K, vl);
            vbool8_t ok = __riscv_vmand_mm_b8(
                __riscv_vmsge_vx_i32m4_b8(t, 0, vl),
                __riscv_vmsle_vx_i32m4_b8(t, NC - 1, vl), vl);
            ok = __riscv_vmand_mm_b8(ok, __riscv_vmsge_vx_i32m4_b8(m, 0, vl),
                                     vl);
            vint32m4_t tc = __riscv_vmerge_vxm_i32m4(
                t, 0, __riscv_vmnot_m_b8(ok, vl), vl);
            vuint32m4_t coff = __riscv_vsll_vx_u32m4(
                __riscv_vadd_vv_u32m4(cb, __riscv_vreinterpret_v_i32m4_u32m4(tc),
                                      vl), 2, vl);
            vint32m4_t c = __riscv_vluxei32_v_i32m4(L->coef, coff, vl);
            vint32m4_t b = __riscv_vluxei32_v_i32m4(&g_bas[0][tt], bb, vl);
            c = __riscv_vmerge_vxm_i32m4(c, 0, __riscv_vmnot_m_b8(ok, vl), vl);
            acc = __riscv_vwmacc_vv_i64m8(acc, b, c, vl);
        }
        vint32m4_t spl = __riscv_vnclip_wx_i32m4(acc, BAS, RNU, vl);
        vint32m4_t sb = __riscv_vle32_v_i32m4(L->sb + e0, vl);
        vint32m4_t sp = __riscv_vle32_v_i32m4(L->sp + e0, vl);
        vint32m4_t a = __riscv_vnclip_wx_i32m4(
            __riscv_vwmul_vv_i64m8(sb, base, vl), VF, RNU, vl);
        vint32m4_t t2 = __riscv_vnclip_wx_i32m4(
            __riscv_vwmul_vv_i64m8(sp, spl, vl), VF, RNU, vl);
        __riscv_vse32_v_i32m4(g_a + e0, __riscv_vsadd_vv_i32m4(a, t2, vl), vl);
        e0 += (int)vl;
    }
    /* saturating sums must follow input order: s[o] += a[i][o], i = 0.. */
    for (int o0 = 0; o0 < od;) {
        size_t vl = __riscv_vsetvl_e32m4((size_t)(od - o0));
        vint32m4_t sv = __riscv_vle32_v_i32m4(s + o0, vl);
        for (int i = 0; i < L->in_dim; i++)
            sv = __riscv_vsadd_vv_i32m4(
                sv, __riscv_vle32_v_i32m4(g_a + i * od + o0, vl), vl);
        __riscv_vse32_v_i32m4(s + o0, sv, vl);
        o0 += (int)vl;
    }
    PROF_END(R_MAC);
}
#endif

/* ------------------------- node stage --------------------------------- */

static void node_stage(const kan_layer_t *L, const int32_t *s, int32_t *y)
{
    PROF_BEGIN();
    for (int o0 = 0; o0 < L->out_dim;) {
        size_t vl = __riscv_vsetvl_e32m1((size_t)(L->out_dim - o0));
        vint32m1_t sv = __riscv_vle32_v_i32m1(s + o0, vl);
        vint64m2_t w = __riscv_vwmul_vv_i64m2(
            __riscv_vle32_v_i32m1(L->sn_s + o0, vl), sv, vl);
        w = __riscv_vadd_vv_i64m2(w, __riscv_vsll_vx_i64m2(
            __riscv_vsext_vf2_i64m2(__riscv_vle32_v_i32m1(L->sn_b + o0, vl),
                                    vl), VF, vl), vl);
        vint32m1_t v = __riscv_vnclip_wx_i32m1(w, VF, RNU, vl);
        w = __riscv_vwmul_vv_i64m2(__riscv_vle32_v_i32m1(L->nd_s + o0, vl), v,
                                   vl);
        w = __riscv_vadd_vv_i64m2(w, __riscv_vsll_vx_i64m2(
            __riscv_vsext_vf2_i64m2(__riscv_vle32_v_i32m1(L->nd_b + o0, vl),
                                    vl), VF, vl), vl);
        __riscv_vse32_v_i32m1(y + o0, __riscv_vnclip_wx_i32m1(w, VF, RNU, vl),
                              vl);
        o0 += (int)vl;
    }
    PROF_END(R_NODE);
}

void kan_infer(const int32_t *x_in, int32_t *y_out)
{
    int32_t buf_a[KAN_MAX_WIDTH], buf_b[KAN_MAX_WIDTH];
    const int32_t *x = x_in;
    int32_t *y = buf_a;
    for (int l = 0; l < KAN_DEPTH; l++) {
        const kan_layer_t *L = &kan_layers[l];
        int32_t s[KAN_MAX_WIDTH];
        for (int o = 0; o < L->out_dim; o++) s[o] = 0;
        input_stage(l, L, x);
        edge_stage(l, L, s);
        node_stage(L, s, y);
        x = y;
        y = (y == buf_a) ? buf_b : buf_a;
    }
    for (int o = 0; o < KAN_OUT_DIM; o++) y_out[o] = x[o];
}
