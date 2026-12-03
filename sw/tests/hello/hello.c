/* CP-0.1 / CP-0.2 smoke test: toolchain -> simulator sanity. */
#include "console.h"

int main(void)
{
    console_puts("Hello, KAN-RV: rv32 toolchain and simulator are alive.\n");
    return 0;
}
