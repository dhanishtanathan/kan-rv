/* HTIF console for Spike (pk-less bare metal).
 *
 * Uses the fesvr syscall proxy: a 64-bit-slot magic memory block holding
 * {SYS_write, fd, buf, len} whose address is written to `tohost`; fesvr
 * performs the write on the host and acks via `fromhost`. Exit is the
 * standard (code << 1) | 1 write to `tohost`.
 *
 * This file is the only place 64-bit arithmetic is required (HTIF registers
 * are architecturally 64-bit even on RV32), so only Spike builds need libgcc.
 */
#include <stdint.h>
#include "console.h"

volatile uint64_t tohost   __attribute__((section(".tohost"), aligned(8)));
volatile uint64_t fromhost __attribute__((section(".tohost"), aligned(8)));

static volatile uint64_t magicmem[8] __attribute__((aligned(64)));

static void htif_syscall(uint64_t num, uint64_t arg0, uint64_t arg1,
                         uint64_t arg2)
{
    magicmem[0] = num;
    magicmem[1] = arg0;
    magicmem[2] = arg1;
    magicmem[3] = arg2;
    __asm__ volatile("fence" ::: "memory");
    tohost = (uint32_t)(uintptr_t)magicmem;
    while (fromhost == 0)
        ;
    fromhost = 0;
}

void console_write(const char *s, unsigned n)
{
    htif_syscall(64 /* SYS_write */, 1 /* stdout */, (uintptr_t)s, n);
}

void console_putc(char c) { console_write(&c, 1); }

void console_puts(const char *s)
{
    unsigned n = 0;
    while (s[n])
        n++;
    console_write(s, n);
}

void console_exit(int code)
{
    tohost = (((uint64_t)(uint32_t)code) << 1) | 1;
    for (;;)
        ;
}
