"""Published benchmark values for the lid-driven cavity.

Source: U. Ghia, K. N. Ghia, C. T. Shin (1982), *High-Re solutions for
incompressible flow using the Navier-Stokes equations and a multigrid method*,
J. Comput. Phys. 48, 387-411 - the standard verification case for a new
incompressible solver.

Only the widely quoted scalar landmarks are stored here (minimum u on the
vertical centreline and the primary vortex centre). They are meant for order-of
-magnitude verification of a run; for a formal validation report use the full
tables in the original paper.
"""

from __future__ import annotations

from dataclasses import dataclass

CITATION = "Ghia, Ghia & Shin (1982), J. Comput. Phys. 48:387-411"


@dataclass(frozen=True)
class CavityBenchmark:
    """Landmark values of the steady cavity solution at one Reynolds number."""

    reynolds: float
    u_min: float          # minimum u on the vertical centreline, / lid velocity
    y_at_u_min: float     # its height, / cavity height
    vortex_x: float       # primary vortex centre, / cavity length
    vortex_y: float


BENCHMARKS: dict[int, CavityBenchmark] = {
    100: CavityBenchmark(100, -0.21090, 0.4531, 0.6172, 0.7344),
    400: CavityBenchmark(400, -0.32726, 0.2813, 0.5547, 0.6055),
    1000: CavityBenchmark(1000, -0.38289, 0.1719, 0.5313, 0.5625),
}

#: A run is compared against a benchmark only if its Reynolds number is this
#: close to a tabulated one (relative).
MATCH_TOLERANCE = 0.02


def lookup(reynolds: float) -> CavityBenchmark | None:
    """Return the benchmark for ``reynolds`` if one is tabulated for it."""
    for value, benchmark in BENCHMARKS.items():
        if abs(reynolds - value) <= MATCH_TOLERANCE * value:
            return benchmark
    return None
