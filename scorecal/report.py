from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .models import CalibrationResult, TableCandidate
from .util import round_display


_FONT_NAME = "Microsoft YaHei"
_HEADER_FONT_SIZE = 12
_BODY_FONT_SIZE = 11

_OUTPUT_SUFFIX = {"zh": "_均衡结果", "en": "_balanced_results"}
_SHEET_NAME = {"zh": "均衡结果", "en": "Balanced Results"}
_HEADERS = {
    "zh": ["排名", "选手", "均衡分", "原始平均分", "评委人数"],
    "en": ["Rank", "Contestant", "Balanced Score", "Original Average", "Judges"],
}


def unique_output_path(source: Path, output_language: str = "zh") -> Path:
    """Return a new .xlsx path beside the source, never overwriting anything."""
    source = Path(source)
    suffix = _OUTPUT_SUFFIX.get(output_language, _OUTPUT_SUFFIX["zh"])
    candidate = source.with_name(f"{source.stem}{suffix}.xlsx")
    if not candidate.exists():
        return candidate
    n = 2
    while True:
        candidate = source.with_name(f"{source.stem}{suffix}({n}).xlsx")
        if not candidate.exists():
            return candidate
        n += 1


def _set_text(cell, value: str) -> None:
    """Write text safely; a name beginning with '=' must not become a formula."""
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"


def write_report(
    output_path: str | Path,
    result: CalibrationResult,
    candidate: TableCandidate,
    source_path: str | Path,
    output_language: str = "zh",
    **_: Any,
) -> Path:
    """Write exactly one plain worksheet: no fills, filters, borders or notes.

    Only the font size and row/column spacing are adjusted for readability.
    The remaining keyword arguments are accepted for call-site compatibility;
    the algorithm details live in the README, not in the output file.
    """
    del candidate, source_path
    output_path = Path(output_path)
    language = "en" if output_language == "en" else "zh"
    wb = Workbook()
    ws = wb.active
    ws.title = _SHEET_NAME[language]

    headers = _HEADERS[language]
    for column, text in enumerate(headers, start=1):
        cell = ws.cell(1, column)
        _set_text(cell, text)
        cell.font = Font(name=_FONT_NAME, size=_HEADER_FONT_SIZE)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for offset, item in enumerate(result.contestants, start=2):
        ws.cell(offset, 1, int(item.rank))
        _set_text(ws.cell(offset, 2), item.name)
        ws.cell(offset, 3, round_display(item.balanced, 2))
        ws.cell(offset, 4, round_display(item.raw_mean, 2))
        ws.cell(offset, 5, int(item.judge_count))
        for column in range(1, 6):
            cell = ws.cell(offset, column)
            cell.font = Font(name=_FONT_NAME, size=_BODY_FONT_SIZE)
            cell.alignment = Alignment(
                horizontal="left" if column == 2 else "center",
                vertical="center",
            )
        ws.cell(offset, 3).number_format = "0.00"
        ws.cell(offset, 4).number_format = "0.00"

    # Spacing only: readable column widths and slightly taller rows. There are
    # deliberately no fills, borders, merged title, filters, freeze panes, or
    # explanatory footnotes.
    longest_name = max((len(str(item.name)) for item in result.contestants), default=2)
    name_width = max(16.0, min(42.0, longest_name * 2.0 + 6.0))
    widths = (
        [8.0, name_width, 16.0, 18.0, 10.0]
        if language == "en"
        else [8.0, name_width, 12.0, 14.0, 11.0]
    )
    for column, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(column)].width = width
    ws.row_dimensions[1].height = 24.0
    for row in range(2, len(result.contestants) + 2):
        ws.row_dimensions[row].height = 22.0

    wb.properties.title = "Balanced Results" if language == "en" else "评分均衡结果"
    wb.properties.creator = "Score Balancer" if language == "en" else "评分均衡器"
    wb.save(output_path)
    return output_path
