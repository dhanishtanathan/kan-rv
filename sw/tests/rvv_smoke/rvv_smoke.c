/* CP-0.3: RVV 1.0 smoke test on Spike (--isa=rv32gcv).
 *
 * Exercises the three vector idioms the Phase-4 RVV baseline will rely on,
 * each self-checked against a scalar reference:
 *   1. strip-mined elementwise arithmetic (vsetvl loop, LMUL=2)
 *   2. indexed gather (vluxei32) — the KAN coefficient-table access pattern
 *   3. sum reduction (vredsum)
 */
#include <stdint.h>
#include <riscv_vector.h>
#include "console.h"

#define N 173 /* deliberately not a multiple of any VLMAX */

static int32_t a[N], b[N], c[N];
static int32_t table[256];
static uint32_t idx[N];
static int32_t gathered[N];

static int failures;

static void check(const char *name, int ok)
{
    console_puts(name);
    console_puts(ok ? ": PASS\n" : ": FAIL\n");
    if (!ok)
        failures++;
}

int main(void)
{
    unsigned long vlenb;
    __asm__ volatile("csrr %0, vlenb" : "=r"(vlenb));
    console_puts("rvv_smoke: VLEN = ");
    console_putu32((unsigned)(vlenb * 8));
    console_puts(" bits\n");

    for (int i = 0; i < N; i++) {
        a[i] = i * 7 - 300;
        b[i] = 1000 - i * 13;
        idx[i] = (uint32_t)((i * 37) & 0xff);
    }
    for (int i = 0; i < 256; i++)
        table[i] = i * i - 5 * i + 1;

    /* 1: c = 3*a + b, strip-mined */
    for (size_t i = 0, vl; i < N; i += vl) {
        vl = __riscv_vsetvl_e32m2(N - i);
        vint32m2_t va = __riscv_vle32_v_i32m2(&a[i], vl);
        vint32m2_t vb = __riscv_vle32_v_i32m2(&b[i], vl);
        vint32m2_t vc =
            __riscv_vadd_vv_i32m2(__riscv_vmul_vx_i32m2(va, 3, vl), vb, vl);
        __riscv_vse32_v_i32m2(&c[i], vc, vl);
    }
    int ok = 1;
    for (int i = 0; i < N; i++)
        if (c[i] != 3 * a[i] + b[i])
            ok = 0;
    check("elementwise 3a+b   ", ok);

    /* 2: gathered[i] = table[idx[i]] via indexed load (byte offsets) */
    for (size_t i = 0, vl; i < N; i += vl) {
        vl = __riscv_vsetvl_e32m2(N - i);
        vuint32m2_t vi = __riscv_vle32_v_u32m2(&idx[i], vl);
        vuint32m2_t voff = __riscv_vmul_vx_u32m2(vi, 4, vl);
        vint32m2_t vg = __riscv_vluxei32_v_i32m2(table, voff, vl);
        __riscv_vse32_v_i32m2(&gathered[i], vg, vl);
    }
    ok = 1;
    for (int i = 0; i < N; i++)
        if (gathered[i] != table[idx[i]])
            ok = 0;
    check("indexed gather     ", ok);

    /* 3: sum reduction of c[] */
    int32_t ref = 0;
    for (int i = 0; i < N; i++)
        ref += c[i];
    vint32m1_t acc = __riscv_vmv_s_x_i32m1(0, 1);
    for (size_t i = 0, vl; i < N; i += vl) {
        vl = __riscv_vsetvl_e32m2(N - i);
        vint32m2_t vc = __riscv_vle32_v_i32m2(&c[i], vl);
        acc = __riscv_vredsum_vs_i32m2_i32m1(vc, acc, vl);
    }
    int32_t vsum = __riscv_vmv_x_s_i32m1_i32(acc);
    console_puts("reduction: vector = ");
    console_putu32((unsigned)vsum);
    console_puts(", scalar = ");
    console_putu32((unsigned)ref);
    console_putc('\n');
    check("sum reduction      ", vsum == ref);

    console_puts(failures == 0 ? "CP-0.3 RESULT: PASS\n"
                               : "CP-0.3 RESULT: FAIL\n");
    return failures == 0 ? 0 : 1;
}
