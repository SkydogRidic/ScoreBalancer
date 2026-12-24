from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from .i18n import Message


Layout = Literal["wide", "transposed", "long"]


@dataclass
class SheetData:
    """One parsed worksheet (or CSV) as a rectangular matrix."""

    name: str
    rows: list[list[Any]]
    source: Path | None = None
    is_csv: bool = False

    @property
    def n_rows(self) -> int:
        return len(self.rows)

    @property
    def n_cols(self) -> int:
        return max((len(r) for r in self.rows), default=0)

    def value(self, row: int, col: int) -> Any:
        if row < 0 or row >= len(self.rows):
            return None
        current = self.rows[row]
        if col < 0 or col >= len(current):
            return None
        return current[col]


@dataclass
class WideColumn:
    index: int
    header: str
    suggested_role: Literal["name", "judge", "ignore"] = "ignore"
    note: str = ""


@dataclass
class WideContext:
    """Source information that lets the preview edit a wide matrix's roles."""

    sheet_name: str
    header_row: int
    data_rows: list[int]
    columns: list[WideColumn]
    name_col: int
    judge_cols: list[int]


@dataclass
class TableCandidate:
    """A normalized contestant-by-judge score table with provenance."""

    uid: str
    sheet: str
    layout: Layout
    title: str
    contestants: list[str]
    judges: list[str]
    scores: list[list[float | None]]
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    warnings: list[Message] = field(default_factory=list)
    auto_eligible: bool = False
    wide: WideContext | None = None
    source_range: str = ""
    header_row: int = -1
    data_rows: list[int] = field(default_factory=list)
    source_cols: list[int] = field(default_factory=list)

    def missing_cells(self) -> list[tuple[int, int]]:
        return [
            (i, j)
            for i, row in enumerate(self.scores)
            for j, value in enumerate(row)
            if value is None
        ]

    def duplicate_contestants(self) -> list[str]:
        seen: set[str] = set()
        dup: list[str] = []
        for name in self.contestants:
            if name in seen and name not in dup:
                dup.append(name)
            seen.add(name)
        return dup

    def normalized_key(self) -> tuple:
        return (
            tuple(self.contestants),
            tuple(self.judges),
            tuple(tuple(row) for row in self.scores),
        )


@dataclass
class DetectionResult:
    candidates: list[TableCandidate]
    auto_candidate: TableCandidate | None
    notes: list[str] = field(default_factory=list)


@dataclass
class ContestantScore:
    name: str
    original_index: int
    rank: int
    balanced: float
    raw_mean: float
    composite: float
    judge_count: int


@dataclass
class JudgeCalibration:
    judge: str
    n: int
    raw_mean: float
    median: float
    raw_sd: float
    robust_scale: float
    scale_method: str
    min_score: float
    max_score: float
    flags: list[str] = field(default_factory=list)


@dataclass
class CalibrationResult:
    contestants: list[ContestantScore]
    judges: list[JudgeCalibration]
    target_mean: float
    target_sd: float
    composite_sd: float
    raw_mean: float
    warnings: list[str] = field(default_factory=list)
    score_lower: float | None = None
    score_upper: float | None = None
    compressed: bool = False
