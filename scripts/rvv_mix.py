"""Instruction mix of a Spike run from its -l --log-commits trace (stdin).

Usage: spike -l --log-commits ... prog.elf 2>&1 | rvv_mix.py LABEL BENCH

Counts every retired instruction once (from the disassembly lines) and splits
them into vector and scalar by mnemonic. For vector instructions that write a
vector register, Spike's commit line carries the element width, LMUL and vl
("e32 m4 l5"); their vl values are summed as elements written, and the
count of such instructions is broken down by LMUL. Prints one CSV row.
The whole program is counted, including start-up and the result check.
"""

import re
import sys
from collections import Counter

DIS = re.compile(r"^core\s+\d+: 0x[0-9a-f]+ \(0x[0-9a-f]+\) (\S+)")
VCFG = re.compile(r" e(\d+) m(f?\d+) l(\d+) ")


def main():
    label, bench = sys.argv[1], sys.argv[2]
    total = vec = vsetvl = 0
    elems = 0
    lmul = Counter()
    for line in sys.stdin:
        m = DIS.match(line)
        if m:
            total += 1
            mn = m.group(1)
            if mn.startswith("v"):
                vec += 1
                if mn.startswith("vsetvl") or mn.startswith("vsetivl"):
                    vsetvl += 1
            continue
        c = VCFG.search(line)
        if c:
            elems += int(c.group(3))
            lmul["m" + c.group(2)] += 1
    print("label,bench,instr_total,instr_vector,instr_vsetvl,instr_scalar,"
          "vreg_writes_m1,vreg_writes_m2,vreg_writes_m4,vreg_writes_m8,"
          "elements_written")
    print(f"{label},{bench},{total},{vec},{vsetvl},{total - vec},"
          f"{lmul['m1']},{lmul['m2']},{lmul['m4']},{lmul['m8']},{elems}")


if __name__ == "__main__":
    main()
