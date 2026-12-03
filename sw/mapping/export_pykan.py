"""Export a trained pykan (0.2.8) MultKAN into the KAN-RV .npz table format.

The export refuses models that use features outside the frozen hardware
scope: multiplication nodes or an active symbolic branch. This keeps the
golden models' replicated semantics (kan_float.py docstring) sufficient.
"""

import numpy as np
import torch


def export_model(model, path):
    widths = [w[0] for w in model.width]
    for l, w in enumerate(model.width):
        if w[1] != 0:
            raise ValueError(f"layer {l}: mult nodes unsupported (width {w})")
    for l, sym in enumerate(model.symbolic_fun):
        if torch.any(sym.mask != 0):
            raise ValueError(f"layer {l}: symbolic branch active; unsupported")

    out = {
        "k": np.int64(model.act_fun[0].k),
        "depth": np.int64(len(model.act_fun)),
        "widths": np.array(widths, dtype=np.int64),
    }
    for l, lay in enumerate(model.act_fun):
        g = lay.grid.detach().cpu().numpy()
        assert np.all(np.diff(g, axis=1) > 0), f"layer {l}: knots not increasing"
        out[f"l{l}_grid"] = g
        out[f"l{l}_coef"] = lay.coef.detach().cpu().numpy()
        out[f"l{l}_scale_base"] = lay.scale_base.detach().cpu().numpy()
        out[f"l{l}_scale_sp"] = lay.scale_sp.detach().cpu().numpy()
        out[f"l{l}_mask"] = lay.mask.detach().cpu().numpy()
        out[f"l{l}_subnode_scale"] = (
            model.subnode_scale[l].detach().cpu().numpy()
        )
        out[f"l{l}_subnode_bias"] = model.subnode_bias[l].detach().cpu().numpy()
        out[f"l{l}_node_scale"] = model.node_scale[l].detach().cpu().numpy()
        out[f"l{l}_node_bias"] = model.node_bias[l].detach().cpu().numpy()
    np.savez(path, **out)
    return out
