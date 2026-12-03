/* Minimal bare-metal console API for KAN-RV test programs.
 *
 * Two implementations, selected at link time:
 *   console_htif.c — HTIF tohost/fromhost protocol (Spike runs)
 *   console_mmio.c — memory-mapped char/exit device (Verilator TB runs)
 *
 * Keeping the API identical is what lets the same test source run on both
 * simulators, which Phase 2 depends on (Spike instruction counts vs RTL
 * cycle counts on the same binary logic).
 */
#ifndef KANRV_CONSOLE_H
#define KANRV_CONSOLE_H

void console_putc(char c);
void console_write(const char *s, unsigned n);
void console_puts(const char *s);              /* no trailing newline added */
void console_putu32(unsigned v);               /* decimal */
void console_puthex32(unsigned v);             /* 0x%08x  */
void console_exit(int code) __attribute__((noreturn));

#endif
