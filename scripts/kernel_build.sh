#!/usr/bin/env bash
# Build one benchmark kernel for Spike (HTIF console) or the cv32e40x
# Verilator testbench (MMIO console).
#
# Usage: kernel_build.sh VARIANT BENCH TARGET [PROFILE] [LIMIT]
#   VARIANT  scalar | rvv | kanrv     (kernel source sw/kernels/<VARIANT>/)
#   BENCH    airfoil | wine | toyfn
#   TARGET   spike | rtl
#   PROFILE  1 = region probes (KAN_PROFILE), 0 = totals only (default 0)
#   LIMIT    test samples to embed (0 = all, default)
# Output: ~/build/kanrv/kernels/<VARIANT>_<BENCH>_<TARGET>[_prof].{elf,hex,dis}
# Extra compiler flags can be passed in KAN_EXTRA_CFLAGS.
set -euo pipefail
VARIANT="$1"; BENCH="$2"; TARGET="$3"; PROFILE="${4:-0}"; LIMIT="${5:-0}"

export PATH="$HOME/tools/riscv/bin:$HOME/tools/bin:$PATH"
REPO_WIN="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="$HOME/build/kanrv/repo"
mkdir -p "$HOME/build/kanrv"
ln -sfn "$REPO_WIN" "$REPO"
BUILD="$HOME/build/kanrv/kernels"
mkdir -p "$BUILD/gen"

HDR="$BUILD/gen/${BENCH}_${LIMIT}.h"
if [ ! -f "$HDR" ] || [ "$REPO/sw/mapping/exports/${BENCH}_kan.npz" -nt "$HDR" ] \
   || [ "$REPO/sw/golden/kanrv_golden/kan_fixed.py" -nt "$HDR" ]; then
    # shellcheck disable=SC1091
    source "$REPO/.venv/bin/activate"
    python "$REPO/sw/mapping/gen_c_model.py" "$BENCH" "$HDR" --limit "$LIMIT" >&2
fi
mkdir -p "$BUILD/inc_${BENCH}_${LIMIT}"
cp "$HDR" "$BUILD/inc_${BENCH}_${LIMIT}/kan_model.h"

case "$VARIANT" in
    scalar) MARCH=rv32imc_zicsr ;;
    rvv)    MARCH=rv32imc_zicsr_zve64x_zvl128b ;;
    kanrv)  MARCH=rv32imc_zicsr ;;
    *) echo "unknown variant $VARIANT" >&2; exit 2 ;;
esac

LABEL="${KAN_LABEL:-$VARIANT}"
NAME="${LABEL}_${BENCH}_${TARGET}"
DEFS="-DKAN_VARIANT=\"$LABEL\""
if [ "$PROFILE" = "1" ]; then NAME="${NAME}_prof"; DEFS="$DEFS -DKAN_PROFILE"; fi
if [ "$TARGET" = "spike" ]; then
    CONSOLE="$REPO/sw/common/console_htif.c"; LIBS="-lgcc"
else
    CONSOLE="$REPO/sw/common/console_mmio.c"; LIBS="-nostdlib"
fi

# shellcheck disable=SC2086
riscv32-unknown-elf-gcc -march=$MARCH -mabi=ilp32 -O2 -g -ffreestanding \
    -nostartfiles -Wall -Wextra $DEFS ${KAN_EXTRA_CFLAGS:-} \
    -I"$BUILD/inc_${BENCH}_${LIMIT}" -I"$REPO/sw/common" \
    -I"$REPO/sw/kernels/common" -I"$REPO/sw/kernels/$VARIANT" \
    "$REPO/sw/common/crt0.S" "$CONSOLE" "$REPO/sw/common/console_util.c" \
    "$REPO/sw/kernels/common/bench_main.c" "$REPO/sw/kernels/$VARIANT"/*.c \
    -T "$REPO/sw/common/link.ld" $LIBS -o "$BUILD/$NAME.elf"
riscv32-unknown-elf-objdump -d "$BUILD/$NAME.elf" > "$BUILD/$NAME.dis"
if [ "$TARGET" = "rtl" ]; then
    riscv32-unknown-elf-objcopy -O binary "$BUILD/$NAME.elf" "$BUILD/$NAME.bin"
    od -An -tx4 -v "$BUILD/$NAME.bin" > "$BUILD/$NAME.hex"
fi
echo "$BUILD/$NAME.elf"
