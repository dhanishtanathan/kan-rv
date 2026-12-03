#!/usr/bin/env bash
# Build and run one kernel on Spike or on cv32e40x in Verilator.
# Usage: kernel_run.sh VARIANT BENCH TARGET [PROFILE] [LIMIT]
# Prints the program's console output (parsed by scripts/parse_bench.py)
# followed by a RUN line with the simulator exit code and wall time.
set -uo pipefail
VARIANT="$1"; BENCH="$2"; TARGET="$3"; PROFILE="${4:-0}"; LIMIT="${5:-0}"
export PATH="$HOME/tools/riscv/bin:$HOME/tools/bin:$PATH"
HERE="$(cd "$(dirname "$0")" && pwd)"
ELF=$(bash "$HERE/kernel_build.sh" "$VARIANT" "$BENCH" "$TARGET" "$PROFILE" "$LIMIT" 2>/dev/null | tail -1)
[ -f "$ELF" ] || { echo "BUILD FAILED"; bash "$HERE/kernel_build.sh" "$VARIANT" "$BENCH" "$TARGET" "$PROFILE" "$LIMIT"; exit 3; }
t0=$(date +%s.%N)
case "$TARGET" in
    spike)
        ISA=rv32imc_zicsr
        [ "$VARIANT" = rvv ] && ISA="rv32imc_zicsr_zve64x_zvl128b"
        [ "$VARIANT" = kanrv ] && ISA="rv32imc_zicsr_xkanrv"
        EXT=""
        [ "$VARIANT" = kanrv ] && EXT="--extlib=$HOME/build/kanrv/spike_ext/libkanrv.so"
        # shellcheck disable=SC2086
        spike $EXT --isa="$ISA" "$ELF"; rc=$? ;;
    rtl)
        TB="${KAN_TB:-$HOME/build/kanrv/tb_base/obj_dir/tb_cv32e40x}"
        "$TB" +firmware="${ELF%.elf}.hex" +max_cycles=2000000000; rc=$? ;;
esac
t1=$(date +%s.%N)
echo "RUN variant=${KAN_LABEL:-$VARIANT} bench=$BENCH target=$TARGET profile=$PROFILE limit=$LIMIT exit=$rc wall_s=$(echo "$t1 - $t0" | bc)"
exit $rc
