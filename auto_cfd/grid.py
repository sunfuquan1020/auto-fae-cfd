"""Uniform staggered (MAC) grid.

Pressure lives at cell centres, u on vertical faces, v on horizontal faces -
the classic arrangement that avoids the checkerboard pressure field a collocated
grid would need Rhie-Chow interpolation to suppress.

::

        v(i, j+1)
    ┌───────▲───────┐
    │               │
  u(i,j)  p(i,j)   u(i+1,j)
    ►               ►
    │               │
    └───────▲───────┘
        v(i, j)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class StaggeredGrid:
    """Cell counts and spacings for a ``length`` x ``height`` rectangle."""

    nx: int
    ny: int
    length: float
    height: float

    @property
    def dx(self) -> float:
        return self.length / self.nx

    @property
    def dy(self) -> float:
        return self.height / self.ny

    @property
    def u_shape(self) -> tuple[int, int]:
        """u sits on the ``nx + 1`` vertical faces of each of ``ny`` rows."""
        return self.nx + 1, self.ny

    @property
    def v_shape(self) -> tuple[int, int]:
        return self.nx, self.ny + 1

    @property
    def p_shape(self) -> tuple[int, int]:
        return self.nx, self.ny

    @property
    def n_cells(self) -> int:
        return self.nx * self.ny

    def cell_centres(self) -> tuple[np.ndarray, np.ndarray]:
        x = (np.arange(self.nx) + 0.5) * self.dx
        y = (np.arange(self.ny) + 0.5) * self.dy
        return x, y

    def corners(self) -> tuple[np.ndarray, np.ndarray]:
        return (
            np.linspace(0.0, self.length, self.nx + 1),
            np.linspace(0.0, self.height, self.ny + 1),
        )

    def u_face_x(self) -> np.ndarray:
        """x coordinates of the u faces."""
        return np.linspace(0.0, self.length, self.nx + 1)

    def v_face_y(self) -> np.ndarray:
        return np.linspace(0.0, self.height, self.ny + 1)
