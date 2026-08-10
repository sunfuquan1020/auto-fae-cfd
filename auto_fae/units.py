"""Unit system used throughout auto-fae.

A single consistent unit system avoids the classic "off by 1e6" FEA bug.
We use the standard mm-N-MPa system:

===============  =========  ==================================
Quantity         Unit       Note
===============  =========  ==================================
length           mm         geometry, mesh size, displacement
force            N          concentrated / resultant loads
stress, modulus  MPa        = N/mm^2
pressure         MPa        positive = pushing into the surface
density          kg/m^3     converted internally for mass only
===============  =========  ==================================

Density is the one exception: engineers quote it in kg/m^3, so we accept that
and convert when reporting mass.
"""

from __future__ import annotations

UNIT_SYSTEM = "mm-N-MPa"

#: 1 kg/m^3 expressed in tonne/mm^3 (the mass unit consistent with mm-N-MPa).
KG_PER_M3_TO_TONNE_PER_MM3 = 1.0e-12

#: mm^3 -> m^3
MM3_TO_M3 = 1.0e-9

UNIT_LABELS = {
    "max_von_mises_mpa": "MPa",
    "max_von_mises_elem_mpa": "MPa",
    "max_displacement_mm": "mm",
    "max_disp_x_mm": "mm",
    "max_disp_y_mm": "mm",
    "safety_factor": "-",
    "compliance_nmm": "N·mm",
    "reaction_x_n": "N",
    "reaction_y_n": "N",
    "mass_kg": "kg",
    "n_nodes": "-",
    "n_elements": "-",
    "solve_time_s": "s",
}


def mass_kg(volume_mm3: float, density_kg_m3: float) -> float:
    """Return the mass in kg of ``volume_mm3`` of a material."""
    return volume_mm3 * MM3_TO_M3 * density_kg_m3
