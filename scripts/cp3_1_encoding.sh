#!/usr/bin/env bash
# CP-3.1: check the KAN-RV encodings.
#   1. Assemble every instruction with .insn for a spread of registers and
#      compare the words against kanrv_isa.encode().
#   2. Disassemble with the standard RV32IMCV decoder: none of the words may
#      decode as a standard instruction.
# Execution of the same encodings on Spike and on the RTL is covered by the
# Phase 3 and Phase 5 bit-exact runs.
# Usage: cp3_1_encoding.sh TAG   -> results/raw/phase3/cp3_1_encoding_<TAG>.log
set -uo pipefail
TAG="$1"
export PATH="$HOME/tools/riscv/bin:$PATH"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$REPO/results/raw/phase3/cp3_1_encoding_${TAG}.log"
mkdir -p "$(dirname "$LOG")"
[ -e "$LOG" ] && { echo "refusing to overwrite $LOG"; exit 2; }
W=$(mktemp -d)
exec > >(tee "$LOG") 2>&1
echo "=== CP-3.1 encoding check ($TAG) start-utc: $(date -u +%FT%TZ)"

# instruction list: op rd rs1 rs2 over registers 0..31 (shuffled spread)
python3 - "$W" <<'EOF'
import sys
w = sys.argv[1]
regs = [(0, 1, 2), (5, 6, 7), (10, 11, 12), (31, 30, 29), (15, 0, 31), (1, 31, 0)]
ops = ["wtab", "bas", "edge", "node"]
f3 = {"wtab": 0, "bas": 1, "edge": 2, "node": 3}
with open(f"{w}/t.S", "w") as s, open(f"{w}/list.txt", "w") as l:
    s.write(".text\n.globl _start\n_start:\n")
    for op in ops:
        for rd, a, b in regs:
            rd = 0 if op == "wtab" else rd
            s.write(f"  .insn r 0x0b, {f3[op]}, 0, x{rd}, x{a}, x{b}\n")
            l.write(f"{op} {rd} {a} {b}\n")
EOF
riscv32-unknown-elf-as -march=rv32imcv_zicsr "$W/t.S" -o "$W/t.o" || { echo "FAIL assemble"; exit 1; }
riscv32-unknown-elf-objcopy -O binary -j .text "$W/t.o" "$W/t.bin"
od -An -tx4 -v "$W/t.bin" | tr -s ' ' '\n' | grep -v '^$' > "$W/words.txt"

# 1. words vs the Python reference encoder
source "$REPO/.venv/bin/activate"
python3 - "$W" "$REPO" <<'EOF'
import sys
w, repo = sys.argv[1], sys.argv[2]
sys.path.insert(0, f"{repo}/sw/golden")
from kanrv_golden.kanrv_isa import encode
words = [int(x, 16) for x in open(f"{w}/words.txt").read().split()]
lst = [l.split() for l in open(f"{w}/list.txt")]
bad = 0
for (op, rd, a, b), wd in zip(lst, words):
    ref = encode(op, int(rd), int(a), int(b))
    ok = ref == wd
    bad += not ok
    print(f"  kan.{op:<4} x{rd},x{a},x{b}: as=0x{wd:08x} ref=0x{ref:08x} {'ok' if ok else 'MISMATCH'}")
print(f"1. assembler vs reference encoder: {len(words)} words, {bad} mismatches")
open(f"{w}/r1", "w").write(str(bad))
EOF

# 2. standard decoder must not recognise any word
riscv32-unknown-elf-objdump -d -M no-aliases -M numeric "$W/t.o" \
    | grep -E '^\s+[0-9a-f]+:' > "$W/std.txt"
nstd=$(grep -vcE '\.insn' "$W/std.txt" || true)
echo "2. standard RV32IMCV objdump: $(wc -l < "$W/std.txt") words, $nstd decoded as a standard instruction"
sed 's/^/    /' "$W/std.txt" | head -4

bad1=$(cat "$W/r1")
if [ "$bad1" = 0 ] && [ "$nstd" = 0 ]; then res=PASS; else res=FAIL; fi
echo "RESULT $res  end-utc: $(date -u +%FT%TZ)"
rm -rf "$W"
[ "$res" = PASS ]
