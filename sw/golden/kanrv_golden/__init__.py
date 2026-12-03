"""KAN-RV golden models.

kan_float — float64 NumPy replica of pykan 0.2.8 inference (the reference
            semantics; CP-1.1 checks it against pykan itself).
kan_fixed — fixed-point golden model with hardware-realistic algorithm
            (interval search, guarded local Cox-de Boor with precomputed
            reciprocal tables, silu LUT, explicit saturation). Every
            later artifact (C kernels, RVV kernels, Spike
            model, RTL) must match it bit-identically.
"""

from . import kan_float, kan_fixed  # noqa: F401
