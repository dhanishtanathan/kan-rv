#!/usr/bin/env bash
# CP-0.1: hello.c compiles with the pinned RISC-V toolchain and runs on Spike.
# Evidence log: results/raw/phase0/cp0_1_hello_spike.log
set -euo pipefail

export PATH="$HOME/tools/riscv/bin:$HOME/tools/bin:$PATH"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SW="$REPO/sw"
OUT="$REPO/results/raw/phase0"
BUILD="$HOME/build/kanrv/phase0"
mkdir -p "$OUT" "$BUILD"
LOG="$OUT/cp0_1_hello_spike.log"

{
    echo "=== CP-0.1: hello.c -> riscv32-unknown-elf-gcc -> Spike ==="
    echo "date-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "gcc: $(riscv32-unknown-elf-gcc --version | head -1)"
    echo "spike: $(spike --help 2>&1 | head -1)"
    echo

    CFLAGS="-march=rv32gcv -mabi=ilp32f -O2 -g -ffreestanding -nostartfiles -nostdlib -Wall -Wextra"
    echo "--- compile ---"
    echo "CFLAGS: $CFLAGS"
    riscv32-unknown-elf-gcc $CFLAGS -DCONSOLE_HTIF -I"$SW/common" \
        "$SW/common/crt0.S" "$SW/common/console_htif.c" \
        "$SW/common/console_util.c" "$SW/tests/hello/hello.c" \
        -T "$SW/common/link.ld" -lgcc -o "$BUILD/hello_spike.elf"
    riscv32-unknown-elf-size "$BUILD/hello_spike.elf"
    riscv32-unknown-elf-objdump -d "$BUILD/hello_spike.elf" \
        > "$BUILD/hello_spike.dis"
    echo "compile: OK"
    echo

    echo "--- run: spike --isa=rv32gcv hello_spike.elf ---"
    set +e
    spike --isa=rv32gcv "$BUILD/hello_spike.elf"
    rc=$?
    set -e
    echo "spike exit code: $rc"
    if [ "$rc" -eq 0 ]; then
        echo "CP-0.1 RESULT: PASS (program printed banner and exited 0)"
    else
        echo "CP-0.1 RESULT: FAIL (nonzero exit; trap handler encodes mcause|0x80)"
    fi
    exit "$rc"
} 2>&1 | tee "$LOG"
