#!/usr/bin/env bash
# Verilate the cv32e40x testbench.
# Usage: tb_build.sh [base|kanfu]
#   base   unmodified core, X-IF tied off   -> ~/build/kanrv/tb_base/
#   kanfu  core + KAN-RV FU on the X-IF      -> ~/build/kanrv/tb_kanfu/
set -euo pipefail
export PATH="$HOME/tools/riscv/bin:$HOME/tools/bin:$PATH"
REPO="$HOME/build/kanrv/repo"
ln -sfn "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)" "$REPO"
CORE="$REPO/hw/core"; TB="$REPO/hw/tb/verilator"
CFG="${1:-base}"
BUILD="$HOME/build/kanrv/tb_$CFG"; mkdir -p "$BUILD"
EXTRA=()
if [ "$CFG" = kanfu ]; then
    # the FU number format is the frozen one (kanfu.sv parameter defaults)
    EXTRA=(-GKANFU=1 "$REPO/hw/kanfu/kanfu.sv" "$REPO/hw/kanfu/kanfu_xif.sv")
fi
sed "s|\${DESIGN_RTL_DIR}|$CORE/rtl|g" "$CORE/cv32e40x_manifest.flist" \
    | grep -vE '/bhv/cv32e40x_(rvfi|wrapper)' \
    | grep -vE '/bhv/include/cv32e40x_rvfi_pkg' > "$BUILD/core.f"
verilator --cc --exe --build -j 8 -O3 -Wno-fatal --top-module tb_top \
    --Mdir "$BUILD/obj_dir" "$TB/cv32e40x_waivers.vlt" -f "$BUILD/core.f" \
    "${EXTRA[@]}" "$TB/tb_top.sv" "$TB/tb_main.cpp" -o tb_cv32e40x > "$BUILD/build.log" 2>&1
tail -3 "$BUILD/build.log"
