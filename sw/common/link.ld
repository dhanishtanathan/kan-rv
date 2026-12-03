/* Linker script for KAN-RV bare-metal test programs.
 * RAM base 0x80000000 matches both Spike's default DRAM base and the
 * Verilator TB RAM (hw/tb), so one binary layout serves both simulators.
 */
OUTPUT_ARCH("riscv")
ENTRY(_start)

MEMORY
{
    RAM (rwxa) : ORIGIN = 0x80000000, LENGTH = 4M
}

SECTIONS
{
    .text.init : { *(.text.init) } > RAM

    .tohost ALIGN(64) : { *(.tohost) } > RAM

    .text : { *(.text*) } > RAM

    .rodata : { *(.rodata*) *(.srodata*) } > RAM

    .data : {
        *(.data*)
        . = ALIGN(8);
        __global_pointer$ = . + 0x800;
        *(.sdata*)
    } > RAM

    .bss (NOLOAD) : {
        . = ALIGN(4);
        _bss_start = .;
        *(.sbss*)
        *(.bss*)
        *(COMMON)
        . = ALIGN(4);
        _bss_end = .;
    } > RAM

    . = ALIGN(16);
    _end = .;

    _stack_top = ORIGIN(RAM) + LENGTH(RAM);
}
