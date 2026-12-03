"""The KAN-RV instruction semantics reproduce the fixed-point golden model.

A program of kan.bas / kan.edge / kan.node instructions over a unit loaded
with kan.wtab must equal KanFixed.forward_q bit for bit, on random synthetic
models and, when the trained exports exist, on every benchmark test sample.
"""

import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from kanrv_golden import kanrv_isa as isa  # noqa: E402
from kanrv_golden.kan_fixed import FROZEN, KanFixed, quant  # noqa: E402
from kanrv_golden.kan_float import KanFloat  # noqa: E402
from test_golden import synth_model  # noqa: E402

EXPORTS = os.path.join(os.path.dirname(__file__), "..", "..", "mapping",
                       "exports")


def loaded_unit(kfx):
    unit = isa.KanRvUnit(kfx.cfg)
    writes, bases = isa.model_table_writes(kfx)
    for a, d in writes:
        unit.execute(isa.F3["wtab"], a, d)
    return unit, bases


@pytest.mark.parametrize("seed", range(4))
def test_program_matches_golden_synthetic(tmp_path, seed):
    rng = np.random.default_rng(500 + seed)
    kf = synth_model(str(tmp_path), rng, widths=(3, 4, 2))
    kfx = KanFixed(kf, FROZEN)
    unit, bases = loaded_unit(kfx)
    grid0 = kf.layers[0]["grid"]
    xs = np.vstack([rng.uniform(-2.5, 2.5, size=(60, 3)), np.zeros((1, 3)),
                    grid0[:, :].T[:, :3]])
    for x in xs:
        xq = [quant(v, FROZEN.val_f) for v in x]
        assert isa.run_program(unit, kfx, bases, xq) == kfx.forward_q(xq)


@pytest.mark.parametrize("bench", ["airfoil", "wine", "toyfn"])
def test_program_matches_golden_benchmarks(bench):
    p = os.path.join(EXPORTS, f"{bench}_kan.npz")
    if not os.path.exists(p):
        pytest.skip("trained exports not present")
    kfx = KanFixed(KanFloat(p), FROZEN)
    unit, bases = loaded_unit(kfx)
    d = np.load(os.path.join(EXPORTS, f"{bench}_data.npz"))
    for x in d["test_x"]:
        xq = [quant(v, FROZEN.val_f) for v in x]
        assert isa.run_program(unit, kfx, bases, xq) == kfx.forward_q(xq)


def test_encoding_fields_round_trip():
    for op, f3 in isa.F3.items():
        for rd, rs1, rs2 in [(1, 2, 3), (31, 0, 17), (10, 11, 12)]:
            w = isa.encode(op, rd, rs1, rs2)
            assert w & 0x7F == isa.OPCODE
            assert (w >> 7) & 0x1F == rd
            assert (w >> 12) & 0x7 == f3
            assert (w >> 15) & 0x1F == rs1
            assert (w >> 20) & 0x1F == rs2
            assert w >> 25 == 0
            assert w & 0x3 == 0x3  # 32-bit encoding, not compressed


def test_wtab_ignores_out_of_map_writes():
    unit = isa.KanRvUnit(FROZEN)
    before = {r: list(v) for r, v in unit.tab.items()}
    unit.wtab((7 << 12) | 5, 123)           # unmapped region
    unit.wtab((isa.R_SB << 12) | 0xFFF, 9)  # index past region end
    assert unit.tab == before
