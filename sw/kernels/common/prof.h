/* Region profiling with mcycle/minstret (CP-2.2).
 *
 * Compiled out unless KAN_PROFILE is defined. Each probe reads both
 * counters; the cost of an empty probe pair is measured at start-up
 * (prof_calibrate) and reported, never silently subtracted.
 */
#ifndef KANRV_PROF_H
#define KANRV_PROF_H

#include <stdint.h>

enum { R_SILU, R_INTERVAL, R_BASIS, R_MAC, R_NODE, R_N };

static inline uint32_t rd_mcycle(void)
{
    uint32_t v;
    __asm__ volatile("csrr %0, mcycle" : "=r"(v));
    return v;
}
static inline uint32_t rd_minstret(void)
{
    uint32_t v;
    __asm__ volatile("csrr %0, minstret" : "=r"(v));
    return v;
}

typedef struct { uint32_t cyc, ins, n; } prof_acc_t;
extern prof_acc_t prof[R_N];

#ifdef KAN_PROFILE
#define PROF_BEGIN() uint32_t _pc = rd_mcycle(), _pi = rd_minstret()
#define PROF_END(r)                                   \
    do {                                              \
        uint32_t _ei = rd_minstret(), _ec = rd_mcycle(); \
        prof[r].cyc += _ec - _pc;                     \
        prof[r].ins += _ei - _pi;                     \
        prof[r].n++;                                  \
        _pc = rd_mcycle(); _pi = rd_minstret();       \
    } while (0)
#else
#define PROF_BEGIN() do { } while (0)
#define PROF_END(r) do { } while (0)
#endif

#endif
