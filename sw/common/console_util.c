/* Number-printing helpers shared by both console backends.
 * 32-bit arithmetic only (RV32IM div/rem — no libgcc dependency).
 */
#include "console.h"

void console_putu32(unsigned v)
{
    char buf[10];
    int i = 0;
    if (v == 0) {
        console_putc('0');
        return;
    }
    while (v) {
        buf[i++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (i)
        console_putc(buf[--i]);
}

void console_puthex32(unsigned v)
{
    static const char d[] = "0123456789abcdef";
    console_puts("0x");
    for (int s = 28; s >= 0; s -= 4)
        console_putc(d[(v >> s) & 0xf]);
}
