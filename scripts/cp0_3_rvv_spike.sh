#!/usr/bin/env bash
# CP-0.3: RVV test kernel executes correctly on Spike with --isa=rv32gcv.
# Evidence log: results/raw/phase0/cp0_3_rvv_spike.log
set -euo pipefail

export PATH="$HOME/tools/riscv/bin:$HOME/tools/bin:$PATH"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SW="$REPO/sw"
OUT="$REPO/results/raw/phase0"
BUILD="$HOME/build/kanrv/phase0"
mkdir -p "$OUT" "$BUILD"
LOG="$OUT/cp0_3_rvv_spike.log"

{
    echo "=== CP-0.3: RVV smoke kernel -> Spike --isa=rv32gcv ==="
    echo "date-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "gcc: $(riscv32-unknown-elf-gcc --version | head -1)"
    echo "spike: $(spike --help 2>&1 | head -1)"
    echo

    CFLAGS="-march=rv32gcv -mabi=ilp32f -O2 -g -ffreestanding -nostartfiles -nostdlib -Wall -Wextra"
    echo "--- compile ---"
    echo "CFLAGS: $CFLAGS"
    riscv32-unknown-elf-gcc $CFLAGS -DCONSOLE_HTIF -I"$SW/common" \
        "$SW/common/crt0.S" "$SW/common/console_htif.c" \
        "$SW/common/console_util.c" "$SW/tests/rvv_smoke/rvv_smoke.c" \
        -T "$SW/common/link.ld" -lgcc -o "$BUILD/rvv_smoke.elf"
    riscv32-unknown-elf-size "$BUILD/rvv_smoke.elf"
    riscv32-unknown-elf-objdump -d "$BUILD/rvv_smoke.elf" \
        > "$BUILD/rvv_smoke.dis"
    echo "vector instructions present in binary (sample):"
    grep -cE '\bv(setvli|le32|se32|add\.vv|mul\.vx|luxei32|redsum)' \
        "$BUILD/rvv_smoke.dis" || true
    echo "compile: OK"
    echo

    echo "--- run: spike --isa=rv32gcv rvv_smoke.elf ---"
    set +e
    spike --isa=rv32gcv "$BUILD/rvv_smoke.elf"
    rc=$?
    set -e
    echo "spike exit code: $rc"
    if [ "$rc" -eq 0 ]; then
        echo "CP-0.3 RESULT: PASS (all vector idioms matched scalar reference)"
    else
        echo "CP-0.3 RESULT: FAIL"
    fi
    exit "$rc"
} 2>&1 | tee "$LOG"
