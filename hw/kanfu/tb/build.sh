#!/usr/bin/env bash
# Verilate the KAN-RV functional unit testbench.
# Output: ~/build/kanrv/kanfu_tb/obj_dir/tb_kanfu
set -euo pipefail
export PATH="$HOME/tools/bin:$PATH"
REPO="$HOME/build/kanrv/repo"
ln -sfn "$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)" "$REPO"
BUILD="$HOME/build/kanrv/kanfu_tb"; mkdir -p "$BUILD"
read -r VAL_F BAS_F REC_F < <(cd "$REPO/sw/golden" && \
    "$REPO/.venv/bin/python" -c "from kanrv_golden.kan_fixed import FROZEN as F; print(F.val_f, F.bas_f, F.rec_f)")
verilator --cc --exe --build -j 8 -O3 -Wall \
    -GVAL_F="$VAL_F" -GBAS_F="$BAS_F" -GREC_F="$REC_F" \
    -CFLAGS "-O2 -std=c++17 -I$REPO/toolchain/spike -DKAN_VAL_F=$VAL_F -DKAN_BAS_F=$BAS_F -DKAN_REC_F=$REC_F" \
    --top-module kanfu --Mdir "$BUILD/obj_dir" \
    "$REPO/hw/kanfu/kanfu.sv" "$REPO/hw/kanfu/tb/tb_kanfu.cpp" -o tb_kanfu \
    > "$BUILD/build.log" 2>&1 || { tail -30 "$BUILD/build.log"; exit 1; }
echo "built $BUILD/obj_dir/tb_kanfu (val_f=$VAL_F bas_f=$BAS_F rec_f=$REC_F)"
