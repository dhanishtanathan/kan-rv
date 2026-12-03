#!/usr/bin/env bash
# Build the KAN-RV Spike extension library (no Spike rebuild needed).
# Usage: build.sh [VAL_F]   (default: the frozen val_f from kan_fixed.py)
# Output: ~/build/kanrv/spike_ext/libkanrv.so
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SPIKE_SRC="${SPIKE_SRC:-$HOME/tools/riscv-isa-sim}"
OUT="$HOME/build/kanrv/spike_ext"; mkdir -p "$OUT"
if [ $# -ge 1 ]; then VAL_F="$1"; BAS_F=14; REC_F=28; else
    read -r VAL_F BAS_F REC_F < <(cd "$REPO/sw/golden" && \
        "$REPO/.venv/bin/python" -c "from kanrv_golden.kan_fixed import FROZEN as F; print(F.val_f, F.bas_f, F.rec_f)")
fi
g++ -std=c++17 -O2 -fPIC -shared -Wall \
    -DKAN_VAL_F="$VAL_F" -DKAN_BAS_F="$BAS_F" -DKAN_REC_F="$REC_F" \
    -I"$SPIKE_SRC/riscv" -I"$SPIKE_SRC/build" -I"$SPIKE_SRC/softfloat" \
    -I"$SPIKE_SRC/fesvr" -I"$SPIKE_SRC" \
    "$REPO/toolchain/spike/kanrv.cc" -o "$OUT/libkanrv.so"
echo "built $OUT/libkanrv.so (val_f=$VAL_F bas_f=$BAS_F rec_f=$REC_F)"
