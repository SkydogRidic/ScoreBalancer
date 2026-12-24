from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .balancer import (
    CalibrationError,
    apply_score_bounds,
    calibrate,
    validate_score_bounds,
)
from .detect import remove_missing
from .i18n import msg
from .models import CalibrationResult, DetectionResult, SheetData, TableCandidate
from .readers import read_workbook
from .report import unique_output_path, write_report


LOGGER = logging.getLogger("scorecal")


@dataclass
class Analysis:
    source_path: Path
    sheets: list[SheetData]
    detection: DetectionResult


@dataclass
class FinalResult:
    output_path: Path
    calibration: CalibrationResult
    candidate: TableCandidate
    excluded_contestants: list[str]
    excluded_judges: list[str]
    output_language: str = "zh"


def analyze_file(path: str | Path) -> Analysis:
    source_path = Path(path)
    sheets = read_workbook(source_path)
    detection = DetectionResult([], None)
    from .detect import detect_tables

    detection = detect_tables(sheets)
    return Analysis(source_path=source_path, sheets=sheets, detection=detection)


def finalize(
    analysis: Analysis,
    candidate: TableCandidate,
    exclude_contestants: set[int] | None = None,
    exclude_judges: set[int] | None = None,
    *,
    output_path: str | Path | None = None,
    extra_warnings: Iterable[str] = (),
    score_min: float = 0.0,
    score_max: float = 100.0,
    output_language: str = "zh",
) -> FinalResult:
    exclude_contestants = exclude_contestants or set()
    exclude_judges = exclude_judges or set()
    contestants, judges, scores = remove_missing(
        candidate.contestants,
        candidate.judges,
        candidate.scores,
        exclude_contestants,
        exclude_judges,
    )
    excluded_c_names = [
        candidate.contestants[i]
        for i in sorted(exclude_contestants)
        if 0 <= i < len(candidate.contestants)
    ]
    excluded_j_names = [
        candidate.judges[j]
        for j in sorted(exclude_judges)
        if 0 <= j < len(candidate.judges)
    ]
    if len(contestants) < 2:
        raise CalibrationError(msg("error.after_exclusion_contestants"))
    if len(judges) < 2:
        raise CalibrationError(msg("error.after_exclusion_judges"))
    validate_score_bounds(scores, score_min, score_max)
    result = calibrate(contestants, judges, scores)
    result = apply_score_bounds(result, score_min, score_max)
    if result.warnings:
        LOGGER.info(
            "Calibration notes for %s: %s",
            analysis.source_path,
            " | ".join(result.warnings),
        )
    out_path = (
        Path(output_path)
        if output_path is not None
        else unique_output_path(analysis.source_path, output_language)
    )
    if out_path.resolve() == analysis.source_path.resolve():
        raise CalibrationError(msg("error.output_overwrite"))
    write_report(
        out_path,
        result,
        candidate,
        analysis.source_path,
        excluded_contestants=excluded_c_names,
        excluded_judges=excluded_j_names,
        extra_warnings=extra_warnings,
        output_language=output_language,
    )
    return FinalResult(
        output_path=out_path,
        calibration=result,
        candidate=candidate,
        excluded_contestants=excluded_c_names,
        excluded_judges=excluded_j_names,
        output_language=output_language,
    )
