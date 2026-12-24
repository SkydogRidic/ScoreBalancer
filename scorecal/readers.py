from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from .i18n import UserFacingError, msg
from .models import SheetData
from .util import clean_value


class WorkbookReadError(UserFacingError):
    """A problem the user can understand and fix (wrong file, locked, etc.)."""


SUPPORTED_EXTENSIONS = {".xlsx", ".xlsm", ".xls", ".csv"}


def _pad_rows(rows: list[list[Any]]) -> list[list[Any]]:
    width = max((len(r) for r in rows), default=0)
    if width == 0:
        return []
    return [list(r) + [None] * (width - len(r)) for r in rows]


def _read_openpyxl(path: Path) -> list[SheetData]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - bundled build has openpyxl
        raise WorkbookReadError(msg("error.openpyxl_missing")) from exc
    try:
        wb = load_workbook(path, data_only=True, read_only=False)
    except Exception as exc:
        raise WorkbookReadError(
            msg("error.open_excel", filename=path.name, detail=str(exc))
        ) from exc
    try:
        sheets: list[SheetData] = []
        for ws in wb.worksheets:
            rows = [[clean_value(v) for v in row] for row in ws.iter_rows(values_only=True)]
            # Fill merged cells from their top-left value. This makes merged
            # titles and group headers visible to the detector.
            for merged in list(ws.merged_cells.ranges):
                top_left = ws.cell(merged.min_row, merged.min_col).value
                top_left = clean_value(top_left)
                for r in range(merged.min_row - 1, min(merged.max_row, len(rows))):
                    for c in range(merged.min_col - 1, min(merged.max_col, max((len(x) for x in rows), default=0))):
                        if c < len(rows[r]):
                            rows[r][c] = top_left
            sheets.append(SheetData(name=ws.title, rows=_pad_rows(rows), source=path))
        return sheets
    finally:
        wb.close()


def _read_xlrd(path: Path) -> list[SheetData]:
    try:
        import xlrd
    except ImportError as exc:
        raise WorkbookReadError(msg("error.xlrd_missing")) from exc
    try:
        book = xlrd.open_workbook(str(path), on_demand=True)
    except Exception as exc:
        raise WorkbookReadError(
            msg("error.open_excel", filename=path.name, detail=str(exc))
        ) from exc
    try:
        sheets: list[SheetData] = []
        for si in range(book.nsheets):
            ws = book.sheet_by_index(si)
            rows: list[list[Any]] = []
            for r in range(ws.nrows):
                row: list[Any] = []
                for c in range(ws.ncols):
                    cell = ws.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_EMPTY:
                        value: Any = None
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        value = clean_value(cell.value)
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        value = "TRUE" if cell.value else "FALSE"
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        value = None
                    else:
                        value = clean_value(cell.value)
                    row.append(value)
                rows.append(row)
            # xlrd merged_cells items are (rlo, rhi, clo, chi), end-exclusive.
            for rlo, rhi, clo, chi in ws.merged_cells:
                top_left = clean_value(ws.cell_value(rlo, clo)) if rlo < ws.nrows and clo < ws.ncols else None
                for r in range(rlo, min(rhi, ws.nrows)):
                    for c in range(clo, min(chi, ws.ncols)):
                        if r < len(rows) and c < len(rows[r]):
                            rows[r][c] = top_left
            sheets.append(SheetData(name=ws.name, rows=_pad_rows(rows), source=path))
        return sheets
    finally:
        book.release_resources()


def _read_csv(path: Path) -> list[SheetData]:
    raw = path.read_bytes()
    text: str | None = None
    for encoding in ("utf-8-sig", "gb18030", "utf-16", "big5"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    sample = text[:8192]
    delimiter = ","
    try:
        sniffed = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        delimiter = sniffed.delimiter
    except csv.Error:
        if sample.count("\t") > sample.count(","):
            delimiter = "\t"
    try:
        rows = [
            [clean_value(cell) for cell in row]
            for row in csv.reader(io.StringIO(text), delimiter=delimiter)
        ]
    except csv.Error as exc:
        raise WorkbookReadError(
            msg("error.read_csv", filename=path.name, detail=str(exc))
        ) from exc
    return [SheetData(name=path.stem, rows=_pad_rows(rows), source=path, is_csv=True)]


def read_workbook(path: str | Path) -> list[SheetData]:
    path = Path(path)
    if not path.exists():
        raise WorkbookReadError(msg("error.file_missing", path=str(path)))
    if not path.is_file():
        raise WorkbookReadError(msg("error.not_a_file"))
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise WorkbookReadError(msg("error.unsupported_type"))
    try:
        if ext in (".xlsx", ".xlsm"):
            sheets = _read_openpyxl(path)
        elif ext == ".xls":
            sheets = _read_xlrd(path)
        else:
            sheets = _read_csv(path)
    except WorkbookReadError:
        raise
    except PermissionError as exc:
        raise WorkbookReadError(
            msg("error.permission_denied", filename=path.name)
        ) from exc
    except Exception as exc:
        raise WorkbookReadError(
            msg("error.read_generic", filename=path.name, detail=str(exc))
        ) from exc
    if not sheets or all(not any(v is not None for row in s.rows for v in row) for s in sheets):
        raise WorkbookReadError(msg("error.empty_workbook"))
    return sheets
