/* Benchmark driver shared by every kernel variant.
 *
 * Runs kan_infer() over every test sample in the generated model header,
 * compares each output word with the golden model's expected value, and
 * reports mismatches plus mcycle/minstret totals. Exit code = number of
 * mismatching samples (0 means bit-identical), capped at 255.
 *
 * Output lines are parsed by scripts/parse_bench.py:
 *   KANRV bench=<name> variant=<v> samples=<n> mismatches=<m>
 *   TOTAL cycles=<c> instret=<i>
 *   SETUP cycles=<c> instret=<i>                 (model load, not in TOTAL)
 *   CALIB cycles=<c> instret=<i> probes=<p>      (KAN_PROFILE builds)
 *   REGION <name> cycles=<c> instret=<i> probes=<p>
 */
#include "console.h"
#include "kan.h"
#include "kan_model.h"
#include "prof.h"

#ifndef KAN_VARIANT
#define KAN_VARIANT "unknown"
#endif

void kan_infer(const int32_t *x_in, int32_t *y_out);

/* Model load (table writes for the KAN-RV unit). Kernels without set-up
 * state use this empty default. Timed separately from inference. */
__attribute__((weak)) void kan_setup(void) { }

prof_acc_t prof[R_N];
static const char *const region_names[R_N] = {
    "silu", "interval", "basis", "mac", "node"};

static void kv(const char *k, uint32_t v)
{
    console_puts(k);
    console_putu32(v);
}

int main(void)
{
    /* enable all counters (cv32e40x resets some inhibited) */
    __asm__ volatile("csrw mcountinhibit, zero");

#ifdef KAN_PROFILE
    /* probe cost: the same begin/end sequence around nothing */
    prof_acc_t calib = {0, 0, 0};
    for (int r = 0; r < 64; r++) {
        PROF_BEGIN();
        PROF_END(R_SILU);
    }
    calib = prof[R_SILU];
    prof[R_SILU].cyc = prof[R_SILU].ins = prof[R_SILU].n = 0;
#endif

    uint32_t sc0 = rd_mcycle(), si0 = rd_minstret();
    kan_setup();
    uint32_t sc1 = rd_mcycle(), si1 = rd_minstret();

    unsigned mismatches = 0;
    int32_t y[KAN_OUT_DIM];
    uint32_t c0 = rd_mcycle(), i0 = rd_minstret();
    for (int s = 0; s < KAN_N_SAMPLES; s++) {
        kan_infer(&kan_inputs[s * KAN_IN_DIM], y);
        int bad = 0;
        for (int o = 0; o < KAN_OUT_DIM; o++)
            if (y[o] != kan_expected[s * KAN_OUT_DIM + o]) bad = 1;
        if (bad && mismatches < 4) {
            kv("MISMATCH sample=", (uint32_t)s);
            console_puts(" got=");
            console_puthex32((uint32_t)y[0]);
            console_puts(" want=");
            console_puthex32((uint32_t)kan_expected[s * KAN_OUT_DIM]);
            console_puts("\n");
        }
        mismatches += bad;
    }
    uint32_t c1 = rd_mcycle(), i1 = rd_minstret();

    console_puts("KANRV bench=");
    console_puts(kan_bench_name);
    console_puts(" variant=" KAN_VARIANT);
    kv(" samples=", KAN_N_SAMPLES);
    kv(" mismatches=", mismatches);
    console_puts("\n");
    kv("TOTAL cycles=", c1 - c0);
    kv(" instret=", i1 - i0);
    console_puts("\n");
    kv("SETUP cycles=", sc1 - sc0);
    kv(" instret=", si1 - si0);
    console_puts("\n");
#ifdef KAN_PROFILE
    kv("CALIB cycles=", calib.cyc);
    kv(" instret=", calib.ins);
    kv(" probes=", calib.n);
    console_puts("\n");
    for (int r = 0; r < R_N; r++) {
        console_puts("REGION ");
        console_puts(region_names[r]);
        kv(" cycles=", prof[r].cyc);
        kv(" instret=", prof[r].ins);
        kv(" probes=", prof[r].n);
        console_puts("\n");
    }
#endif
    return mismatches > 255 ? 255 : (int)mismatches;
}
