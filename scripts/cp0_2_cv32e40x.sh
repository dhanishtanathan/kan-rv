#!/usr/bin/env bash
# CP-0.2: cv32e40x (pinned 0.10.0) lints clean under Verilator and boots
# hello-world through the Phase-0 testbench (hw/tb/verilator).
# Evidence log: results/raw/phase0/cp0_2_cv32e40x.log
set -euo pipefail

export PATH="$HOME/tools/riscv/bin:$HOME/tools/bin:$PATH"
# The Windows repo path contains a space, which Verilator -f files cannot
# handle; a space-free symlink on the WSL side sidesteps it for all tools.
REPO_WIN="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="$HOME/build/kanrv/repo"
mkdir -p "$HOME/build/kanrv"
ln -sfn "$REPO_WIN" "$REPO"
SW="$REPO/sw"
CORE="$REPO/hw/core"
TB="$REPO/hw/tb/verilator"
OUT="$REPO/results/raw/phase0"
BUILD="$HOME/build/kanrv/phase0/rtl"
mkdir -p "$OUT" "$BUILD"
LOG="$OUT/cp0_2_cv32e40x.log"

{
    echo "=== CP-0.2: cv32e40x 0.10.0 -- Verilator lint + hello boot ==="
    echo "date-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "verilator: $(verilator --version)"
    echo "core commit: $(git -C "$CORE" rev-parse HEAD)"
    echo "gcc: $(riscv32-unknown-elf-gcc --version | head -1)"
    echo

    echo "--- resolve manifest (rtl + sim clock gate; rvfi/wrapper excluded:"
    echo "    behavioral tracing only, not part of the synthesizable core) ---"
    RTL_DIR="$CORE/rtl"
    sed "s|\${DESIGN_RTL_DIR}|$RTL_DIR|g" "$CORE/cv32e40x_manifest.flist" \
        | grep -vE '/bhv/cv32e40x_(rvfi|wrapper)' \
        | grep -vE '/bhv/include/cv32e40x_rvfi_pkg' \
        > "$BUILD/core.f"
    grep -c "\.sv" "$BUILD/core.f" | xargs echo "sv files in flist:"
    echo

    echo "--- lint: verilator --lint-only --top-module cv32e40x_core ---"
    echo "waivers: hw/tb/verilator/cv32e40x_waivers.vlt (pinned upstream core"
    echo "only; per-category justifications in the file; project RTL under"
    echo "hw/kanfu and hw/tb gets NO waivers)"
    set +e
    verilator --lint-only --top-module cv32e40x_core \
        "$TB/cv32e40x_waivers.vlt" -f "$BUILD/core.f"
    lint_rc=$?
    set -e
    echo "lint exit code: $lint_rc"
    if [ "$lint_rc" -ne 0 ]; then
        echo "CP-0.2 LINT: FAIL (see messages above)"
    else
        echo "CP-0.2 LINT: CLEAN (zero messages outside the documented waivers)"
    fi
    echo

    echo "--- build hello for RTL (rv32imc_zicsr / ilp32, MMIO console) ---"
    CFLAGS="-march=rv32imc_zicsr -mabi=ilp32 -O2 -g -ffreestanding -nostartfiles -nostdlib -Wall -Wextra"
    echo "CFLAGS: $CFLAGS"
    riscv32-unknown-elf-gcc $CFLAGS -I"$SW/common" \
        "$SW/common/crt0.S" "$SW/common/console_mmio.c" \
        "$SW/common/console_util.c" "$SW/tests/hello/hello.c" \
        -T "$SW/common/link.ld" -o "$BUILD/hello_rtl.elf"
    riscv32-unknown-elf-size "$BUILD/hello_rtl.elf"
    riscv32-unknown-elf-objcopy -O binary "$BUILD/hello_rtl.elf" \
        "$BUILD/hello_rtl.bin"
    od -An -tx4 -v "$BUILD/hello_rtl.bin" > "$BUILD/hello_rtl.hex"
    echo "hex words: $(wc -w < "$BUILD/hello_rtl.hex")"
    echo

    echo "--- verilate + build simulation ---"
    verilator --cc --exe --build -j 8 -Wno-fatal \
        --top-module tb_top --Mdir "$BUILD/obj_dir" \
        "$TB/cv32e40x_waivers.vlt" -f "$BUILD/core.f" \
        "$TB/tb_top.sv" "$TB/tb_main.cpp" \
        -o tb_cv32e40x 2>&1 | tail -15
    echo "sim build: OK"
    echo

    echo "--- run: tb_cv32e40x +firmware=hello_rtl.hex ---"
    set +e
    "$BUILD/obj_dir/tb_cv32e40x" +firmware="$BUILD/hello_rtl.hex"
    rc=$?
    set -e
    echo "sim exit code: $rc"
    echo

    if [ "$lint_rc" -eq 0 ] && [ "$rc" -eq 0 ]; then
        echo "CP-0.2 RESULT: PASS (lint clean AND RTL hello booted, exit 0)"
        exit 0
    else
        echo "CP-0.2 RESULT: FAIL (lint_rc=$lint_rc, sim_rc=$rc)"
        exit 1
    fi
} 2>&1 | tee "$LOG"
