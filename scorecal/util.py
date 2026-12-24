from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable


_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")


def clean_value(value: Any) -> Any:
    """Return a compact cell value: trimmed text, finite number, or None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    if isinstance(value, (datetime, date, time)):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, str):
        text = value.replace("\u3000", " ").replace("\xa0", " ").replace("\u200b", "")
        text = text.strip()
        return text if text else None
    text = str(value).strip()
    return text or None


def text_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def to_number(value: Any) -> float | None:
    """Parse a finite score; return None for notes, blanks, and non-numbers."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, str):
        text = unicodedata.normalize("NFKC", value).strip()
        if not text:
            return None
        # Permit common score annotations such as "88分" and 1,000-style
        # thousands separators, but do not turn arbitrary prose into a score.
        if text.endswith("分"):
            text = text[:-1].strip()
        if "," in text and not re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
            return None
        text = text.replace(",", "")
        if not _NUM_RE.fullmatch(text):
            return None
        try:
            number = float(text)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def display_number(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}"


def round_display(value: float, digits: int = 2) -> float:
    """Round half-up for publication, while ranking uses unrounded scores."""
    quant = Decimal(1).scaleb(-digits)
    return float(Decimal(str(value)).quantize(quant, rounding=ROUND_HALF_UP))


def col_letter(index: int) -> str:
    """Zero-based column index to Excel letters."""
    if index < 0:
        return "?"
    letters = ""
    n = index + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def range_label(sheet: str, row0: int, row1: int, col0: int, col1: int) -> str:
    """A1-style range using zero-based inclusive coordinates."""
    if row1 < row0 or col1 < col0:
        return f"{sheet}!—"
    return f"{sheet}!{col_letter(col0)}{row0 + 1}:{col_letter(col1)}{row1 + 1}"


def make_unique(values: Iterable[str], locators: list[str] | None = None) -> list[str]:
    """Avoid identical display labels without dropping either entry.

    First occurrences keep their label. Later duplicates get a source locator
    (usually a row or column number) so a tied contestant is still identifiable.
    """
    values = list(values)
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    seen: dict[str, int] = {}
    result: list[str] = []
    for i, value in enumerate(values):
        if counts[value] <= 1:
            result.append(value)
            continue
        seen[value] = seen.get(value, 0) + 1
        locator = locators[i] if locators and i < len(locators) else f"第{seen[value]}个"
        result.append(f"{value}（{locator}）")
    return result


def short_list(items: list[str], limit: int = 6) -> str:
    if len(items) <= limit:
        return "、".join(items)
    return "、".join(items[:limit]) + f" 等 {len(items)} 项"

