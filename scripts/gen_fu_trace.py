"""Write a KAN-RV instruction trace from the Python executable spec.

Usage: gen_fu_trace.py BENCH OUT [--limit N]

Loads the benchmark's frozen-format model through kan.wtab and runs the
inference program (kanrv_isa.run_program) on the test samples. Every
instruction is written as one line "op rs1 rs2 expected_rd" (op in decimal,
the rest in hex), which hw/kanfu/tb/tb_kanfu.cpp replays against the RTL.
The program outputs are also checked against KanFixed.forward_q here.
"""

import argparse
import os
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "sw", "golden"))
from kanrv_golden import kanrv_isa as isa  # noqa: E402
from kanrv_golden.kan_fixed import FROZEN, KanFixed, quant  # noqa: E402
from kanrv_golden.kan_float import KanFloat  # noqa: E402

EXPORTS = os.path.join(ROOT, "sw", "mapping", "exports")


class TracingUnit(isa.KanRvUnit):
    def __init__(self, cfg, fh):
        super().__init__(cfg)
        self.fh = fh
        self.n = 0

    def _log(self, f3, a, b, rd):
        self.fh.write(f"{f3} {isa.u32(a):x} {isa.u32(b):x} {isa.u32(rd):x}\n")
        self.n += 1
        return rd

    def wtab(self, a, data):
        super().wtab(a, data)
        self._log(isa.F3["wtab"], a, data, 0)

    def bas_op(self, x, inp):
        return self._log(isa.F3["bas"], x, inp, super().bas_op(x, inp))

    def edge_op(self, acc, edge):
        return self._log(isa.F3["edge"], acc, edge, super().edge_op(acc, edge))

    def node_op(self, s, node):
        return self._log(isa.F3["node"], s, node, super().node_op(s, node))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bench")
    ap.add_argument("out")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    kfx = KanFixed(KanFloat(os.path.join(EXPORTS, f"{a.bench}_kan.npz")), FROZEN)
    xs = np.load(os.path.join(EXPORTS, f"{a.bench}_data.npz"))["test_x"]
    if a.limit:
        xs = xs[:a.limit]
    bad = 0
    with open(a.out, "w", newline="\n") as fh:
        unit = TracingUnit(kfx.cfg, fh)
        writes, bases = isa.model_table_writes(kfx)
        for ad, d in writes:
            unit.execute(isa.F3["wtab"], ad, d)
        for x in xs:
            xq = [quant(v, FROZEN.val_f) for v in x]
            bad += isa.run_program(unit, kfx, bases, xq) != kfx.forward_q(xq)
    print(f"{a.bench}: {len(xs)} samples, {unit.n} instructions, "
          f"{bad} program/golden mismatches -> {a.out}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
