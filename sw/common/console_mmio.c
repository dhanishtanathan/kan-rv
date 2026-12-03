/* MMIO console for the Verilator testbench (hw/tb).
 *
 * Device map (must match hw/tb/tb_top.sv):
 *   0x1000_0000  write-only  putchar (low byte)
 *   0x1000_0008  write-only  exit    (bit31 = done, [15:0] = exit code)
 *
 * 32-bit stores only — RTL builds link with -nostdlib and no libgcc.
 */
#include <stdint.h>
#include "console.h"

#define MMIO_PUTC (*(volatile uint32_t *)0x10000000u)
#define MMIO_EXIT (*(volatile uint32_t *)0x10000008u)

void console_putc(char c) { MMIO_PUTC = (uint32_t)(uint8_t)c; }

void console_write(const char *s, unsigned n)
{
    while (n--)
        console_putc(*s++);
}

void console_puts(const char *s)
{
    while (*s)
        console_putc(*s++);
}

void console_exit(int code)
{
    MMIO_EXIT = 0x80000000u | ((uint32_t)code & 0xffffu);
    for (;;)
        ;
}
