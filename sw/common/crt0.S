/* Bare-metal startup for KAN-RV test programs (Spike and Verilator TB).
 *
 * Sets gp/sp, installs a trap handler that exits with (mcause | 0x80) so a
 * wedged run is distinguishable from a pass, enables FS/VS in mstatus (writes
 * to those bits are ignored on cores without F/V, e.g. cv32e40x), zeroes
 * .bss, calls main, and exits with main's return value.
 */
    .section .text.init, "ax", @progbits
    .globl _start
_start:
    .option push
    .option norelax
    la   gp, __global_pointer$
    .option pop
    la   sp, _stack_top

    la   t0, trap_handler
    csrw mtvec, t0

    /* mstatus.FS = 0b11 (bits 14:13), mstatus.VS = 0b11 (bits 10:9) */
    li   t0, (3 << 13) | (3 << 9)
    csrs mstatus, t0

    /* zero .bss */
    la   t0, _bss_start
    la   t1, _bss_end
1:  bgeu t0, t1, 2f
    sw   zero, 0(t0)
    addi t0, t0, 4
    j    1b
2:
    call main
    call console_exit
3:  j    3b

    /* 128-byte alignment: cv32e40x hardwires mtvec[6:0], Spike allows any
     * 4-byte base — this satisfies both. */
    .p2align 7
trap_handler:
    csrr a0, mcause
    ori  a0, a0, 0x80
    call console_exit
1:  j    1b
