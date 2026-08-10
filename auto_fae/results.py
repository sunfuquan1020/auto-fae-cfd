"""Collect case results into a table and write CSV/JSON summaries.

Results land in pandas, which is the point of the whole exercise: once the
numbers are a DataFrame, curve fitting, optimisation and plotting are one line
each instead of an afternoon of clicking.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd

from .backends.base import CaseResult

#: Columns that lead the summary table when present.
PREFERRED_ORDER = (
    "case", "status", "backend",
    "max_von_mises_mpa", "safety_factor", "max_displacement_mm",
    "max_disp_x_mm", "max_disp_y_mm", "compliance_nmm", "mass_kg",
    "reaction_x_n", "reaction_y_n", "n_nodes", "n_elements", "solve_time_s",
)


@dataclass
class ResultSet:
    """Every case result of one study, plus helpers to persist them."""

    results: list[CaseResult] = field(default_factory=list)

    def add(self, result: CaseResult) -> None:
        self.results.append(result)

    def extend(self, results: Iterable[CaseResult]) -> None:
        self.results.extend(results)

    def __len__(self) -> int:
        return len(self.results)

    @property
    def succeeded(self) -> list[CaseResult]:
        return [result for result in self.results if result.ok]

    @property
    def failed(self) -> list[CaseResult]:
        return [result for result in self.results if not result.ok]

    @property
    def parameter_columns(self) -> list[str]:
        """Sweep parameter columns, in first-seen order."""
        columns: list[str] = []
        for result in self.results:
            for key in result.parameters:
                if key not in columns:
                    columns.append(key)
        return columns

    def to_dataframe(self) -> pd.DataFrame:
        """One row per case: name, status, sweep parameters, then metrics."""
        rows: list[dict[str, Any]] = []
        for result in self.results:
            row: dict[str, Any] = {
                "case": result.name,
                "status": result.status,
                "backend": result.backend,
            }
            row.update(result.parameters)
            row.update(result.metrics)
            if result.message:
                row["message"] = result.message
            rows.append(row)

        frame = pd.DataFrame(rows)
        return frame if frame.empty else frame[_ordered_columns(frame.columns, self.parameter_columns)]

    def save(self, outdir: str | Path) -> dict[str, Path]:
        """Write ``summary.csv`` and ``results.json`` into ``outdir``."""
        outdir = Path(outdir)
        outdir.mkdir(parents=True, exist_ok=True)

        csv_path = outdir / "summary.csv"
        self.to_dataframe().to_csv(csv_path, index=False)

        json_path = outdir / "results.json"
        json_path.write_text(
            json.dumps([result.to_dict() for result in self.results], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return {"csv": csv_path, "json": json_path}


def _ordered_columns(columns: Sequence[str], parameters: Sequence[str]) -> list[str]:
    lead = [name for name in ("case", "status", "backend") if name in columns]
    params = [name for name in parameters if name in columns]
    metrics = [name for name in PREFERRED_ORDER if name in columns and name not in lead]
    rest = [name for name in columns if name not in lead + params + metrics]
    return lead + params + metrics + rest
