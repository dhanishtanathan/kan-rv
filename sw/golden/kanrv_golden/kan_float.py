"""Float64 NumPy replica of pykan 0.2.8 KAN inference.

Replicates, for sum-node-only networks with the symbolic branch disabled
(verified all-zero at export):

  per layer l:
    edge activation  a_ij = mask_ij * (scale_base_ij * silu(x_i)
                                       + scale_sp_ij * spline_ij(x_i))
    node sum         s_j  = sum_i a_ij
    subnode affine   s_j  = subnode_scale_j * s_j + subnode_bias_j
    node affine      x_j  = node_scale_j   * s_j + node_bias_j

spline_ij uses the dense Cox-de Boor recursion exactly as in
kan/spline.py::B_batch (grid already extended by k on both sides).
"""

import numpy as np


def silu(x):
    return x / (1.0 + np.exp(-x))


def b_batch(x, grid, k):
    """Dense B-spline basis, mirrors pykan B_batch.

    x: (batch, n_spl); grid: (n_spl, n_knots) extended knots.
    Returns (batch, n_spl, n_knots - k - 1).
    """
    xe = x[:, :, None]
    g = grid[None, :, :]
    value = ((xe >= g[:, :, :-1]) & (xe < g[:, :, 1:])).astype(np.float64)
    for kk in range(1, k + 1):
        with np.errstate(divide="ignore", invalid="ignore"):
            value = (
                (xe - g[:, :, : -(kk + 1)])
                / (g[:, :, kk:-1] - g[:, :, : -(kk + 1)])
                * value[:, :, :-1]
                + (g[:, :, kk + 1:] - xe)
                / (g[:, :, kk + 1:] - g[:, :, 1:-kk])
                * value[:, :, 1:]
            )
        value = np.nan_to_num(value)
    return value


class KanFloat:
    """Float64 KAN inference from an exported .npz (sw/mapping export)."""

    def __init__(self, npz_path):
        d = np.load(npz_path)
        self.k = int(d["k"])
        self.depth = int(d["depth"])
        self.layers = []
        for l in range(self.depth):
            self.layers.append(
                {
                    "grid": d[f"l{l}_grid"].astype(np.float64),
                    "coef": d[f"l{l}_coef"].astype(np.float64),
                    "scale_base": d[f"l{l}_scale_base"].astype(np.float64),
                    "scale_sp": d[f"l{l}_scale_sp"].astype(np.float64),
                    "mask": d[f"l{l}_mask"].astype(np.float64),
                    "subnode_scale": d[f"l{l}_subnode_scale"].astype(
                        np.float64
                    ),
                    "subnode_bias": d[f"l{l}_subnode_bias"].astype(np.float64),
                    "node_scale": d[f"l{l}_node_scale"].astype(np.float64),
                    "node_bias": d[f"l{l}_node_bias"].astype(np.float64),
                }
            )

    def forward(self, x):
        """x: (batch, in_dim) float64 -> (batch, out_dim) float64."""
        x = np.asarray(x, dtype=np.float64)
        for p in self.layers:
            base = silu(x)
            bas = b_batch(x, p["grid"], self.k)
            spl = np.einsum("bik,iok->bio", bas, p["coef"])
            act = p["mask"][None, :, :] * (
                p["scale_base"][None, :, :] * base[:, :, None]
                + p["scale_sp"][None, :, :] * spl
            )
            s = act.sum(axis=1)
            s = p["subnode_scale"][None, :] * s + p["subnode_bias"][None, :]
            x = p["node_scale"][None, :] * s + p["node_bias"][None, :]
        return x
