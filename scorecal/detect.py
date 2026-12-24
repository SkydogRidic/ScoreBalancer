from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from .i18n import Message, msg
from .models import (
    DetectionResult,
    SheetData,
    TableCandidate,
    WideColumn,
    WideContext,
)
from .util import col_letter, make_unique, range_label, text_value, to_number


# Headers that describe derived statistics or ordering, not a judge's score.
_AGGREGATE_RE = re.compile(
    r"总[分成]?绩?|总评[成绩分]?|合计|小计|汇总|总计|平均分?|均分|加权|折算|"
    r"最后得分|最终得分|最终成绩|综合成绩|标准分|名次|排名|标准差|方差|极差"
)
_ID_RE = re.compile(
    r"序号|编号|学号|工号|考号|准考证|签号|抽签|组号|号码|证件号|身份证|手机号|"
    r"^(?:id|no\.?)$",
    re.IGNORECASE,
)
_META_RE = re.compile(
    r"班级|学校|学院|年级|专业|性别|年龄|电话|手机|邮箱|地址|备注|说明|评语|"
    r"奖项|等级|荣誉|是否|日期|时间|单位|部门|职务|指导老师|指导教师|导师|教练|"
    r"赛场|考场|赛区|地区"
)
_NAME_RE = re.compile(
    r"姓名|名字|选手(?!编号|序号|号签|号)|参赛者|参赛人员|参赛人|参赛选手|"
    r"参赛队(?:伍)?|代表队|队员|成员|学生姓名|人员姓名|选手姓名|选手名|选手名称|"
    r"歌手|表演者|节目名称|作品名称|团队名称|队伍名称"
)
_JUDGE_RE = re.compile(
    r"评委|评审|评分人|评分员|打分人|评委员|裁判|教师|老师|专家|给分人|评定人|"
    r"评分(?:\d+|[A-Za-z]|[一二三四五六七八九十]+)|"
    r"打分(?:\d+|[A-Za-z]|[一二三四五六七八九十]+)"
)
_SCORE_RE = re.compile(r"得分|分数|评分|打分|成绩|分值|给分|得分值")
_JUDGE_VALUE_RE = re.compile(r"评委|评审|老师|教师|裁判|专家|评分人|评分员|打分人")
_SUMMARY_ROW_RE = re.compile(
    r"^[\s　]*(?:平均分?|均分|合计|总计|小计|汇总|总[分计]|总成绩|最高分?|最低分?|"
    r"标准差|方差|名次|排名|统计|极差)[\s　]*(?:分|值|成绩|得分)?[\s　]*$"
)
_MISSING_MARK_RE = re.compile(
    r"^(?:缺席|弃权|弃评|弃赛|未评|未评[分价]?|未打[分评]?|无|暂无|待定|—|–|-|/|\\|N/?A|null)$",
    re.IGNORECASE,
)


@dataclass
class _ColumnProfile:
    index: int
    header: str
    nonempty: int = 0
    numeric_count: int = 0
    text_count: int = 0
    values: list[float] | None = None
    unique_numeric: int = 0

    @property
    def numeric_ratio(self) -> float:
        return self.numeric_count / self.nonempty if self.nonempty else 0.0

    @property
    def text_ratio(self) -> float:
        return self.text_count / self.nonempty if self.nonempty else 0.0


def _is_summary_label(value: Any) -> bool:
    return bool(_SUMMARY_ROW_RE.match(text_value(value)))


def _header_role_hints(header: str) -> tuple[bool, bool, bool]:
    """Return (name_hint, judge_hint, score_hint) for a header cell."""
    if _AGGREGATE_RE.search(header) or _ID_RE.search(header) or _META_RE.search(header):
        # "最终得分" is deliberately an aggregate; "得分" alone is a score.
        if _SCORE_RE.search(header) and not _AGGREGATE_RE.search(header):
            return bool(_NAME_RE.search(header)), bool(_JUDGE_RE.search(header)), True
        return (
            bool(_NAME_RE.search(header)),
            bool(_JUDGE_RE.search(header)),
            bool(_SCORE_RE.search(header)),
        )
    return (
        bool(_NAME_RE.search(header)),
        bool(_JUDGE_RE.search(header)),
        bool(_SCORE_RE.search(header)),
    )


def _profile_column(sheet: SheetData, header_row: int, row_start: int, row_end: int, col: int) -> _ColumnProfile:
    header = text_value(sheet.value(header_row, col))
    values: list[float] = []
    nonempty = 0
    numeric_count = 0
    text_count = 0
    for r in range(row_start, row_end + 1):
        value = sheet.value(r, col)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        # "缺席", "弃权", "—" and similar markers mean "no score", not a text
        # score. Excluding them from the denominator keeps a judge column
        # recognisable when some contestants are absent.
        if isinstance(value, str) and _row_is_missing_marker(value):
            continue
        nonempty += 1
        number = to_number(value)
        if number is not None:
            numeric_count += 1
            values.append(number)
        else:
            text_count += 1
    return _ColumnProfile(
        index=col,
        header=header,
        nonempty=nonempty,
        numeric_count=numeric_count,
        text_count=text_count,
        values=values,
        unique_numeric=len(set(values)),
    )


def _is_meta_header(header: str) -> bool:
    return bool(_META_RE.search(header) or _ID_RE.search(header))


def _looks_like_id_profile(profile: _ColumnProfile, row_count: int) -> bool:
    if not (_ID_RE.search(profile.header) or not profile.header):
        return False
    if profile.numeric_count < 2 or not profile.values:
        return False
    if any(abs(v - round(v)) > 1e-9 for v in profile.values):
        return False
    if profile.unique_numeric < max(2, int(row_count * 0.9)):
        return False
    return True


def _fill_constant_columns(profiles: dict[int, _ColumnProfile], cols: list[int]) -> list[int]:
    return cols


def _row_has_any(sheet: SheetData, row: int) -> bool:
    return any(v is not None for v in sheet.rows[row])


def _blocks(sheet: SheetData) -> list[tuple[int, int]]:
    blocks: list[tuple[int, int]] = []
    r = 0
    n = len(sheet.rows)
    while r < n:
        while r < n and not _row_has_any(sheet, r):
            r += 1
        if r >= n:
            break
        start = r
        while r < n and _row_has_any(sheet, r):
            r += 1
        blocks.append((start, r - 1))
    return blocks


def _header_row_candidates(sheet: SheetData, start: int, end: int) -> list[int]:
    """Rows that could plausibly be a table header.

    Data rows in long tables contain several text cells, so only rows with no
    numeric cells (or with multiple role keywords) are considered. This keeps
    the search small and avoids treating every data row as a header.
    """
    candidates: list[int] = []
    for r in range(start, end):
        text_values: list[str] = []
        numeric_count = 0
        for c in range(sheet.n_cols):
            value = sheet.value(r, c)
            if value is None:
                continue
            if to_number(value) is not None and not isinstance(value, str):
                numeric_count += 1
            elif to_number(value) is not None:
                numeric_count += 1
            else:
                text_values.append(text_value(value))
        if len(text_values) < 2:
            continue
        # A title merged across many columns repeats one value; it can still be
        # a header for a very unusual table, but offers no role evidence.
        distinct = set(text_values)
        if len(distinct) == 1 and numeric_count == 0:
            continue
        hints = 0
        for text in distinct:
            name_h, judge_h, score_h = _header_role_hints(text)
            hints += int(name_h) + int(judge_h) + int(score_h)
        early = r - start <= 4
        if numeric_count == 0:
            if hints > 0 or early:
                candidates.append(r)
        elif hints >= 2 and len(text_values) >= 3 and numeric_count <= len(text_values):
            candidates.append(r)
    return candidates


def _data_rows_below(sheet: SheetData, header_row: int, block_end: int) -> range:
    return range(header_row + 1, block_end + 1)


def _row_is_missing_marker(value: Any) -> bool:
    text = text_value(value)
    return bool(text and _MISSING_MARK_RE.match(text))


def _strip_derived_numeric_columns(
    sheet: SheetData,
    header_row: int,
    block_end: int,
    judge_cols: list[int],
) -> list[int]:
    """Drop columns that are row-wise sums/averages of the other score columns.

    Header labels normally catch these columns ("总分", "平均分"). This extra
    check handles an unlabelled or oddly labelled derived column.
    """
    if len(judge_cols) < 3:
        return judge_cols
    keep: list[int] = []
    for col in judge_cols:
        others = [c for c in judge_cols if c != col]
        total_rows = 0
        sum_matches = 0
        avg_matches = 0
        for r in range(header_row + 1, block_end + 1):
            value = to_number(sheet.value(r, col))
            other_values = [to_number(sheet.value(r, c)) for c in others]
            if value is None or any(v is None for v in other_values):
                continue
            total_rows += 1
            row_sum = sum(other_values)  # type: ignore[arg-type]
            row_avg = row_sum / len(other_values)
            tol = 1e-6 * max(1.0, abs(value))
            if abs(value - row_sum) <= tol or abs(value - row_avg) <= tol:
                sum_matches += 1
                avg_matches += 1
        # Require strong, repeated evidence. A real judge can occasionally
        # coincide with an average, but not across nearly every contestant.
        if total_rows >= 3 and (sum_matches >= total_rows * 0.8 or avg_matches >= total_rows * 0.8):
            continue
        keep.append(col)
    return keep


def _unassigned_numeric_columns(
    sheet: SheetData,
    header_row: int,
    data_rows: list[int],
    name_col: int,
    judge_cols: list[int],
) -> list[int]:
    if not data_rows:
        return []
    result: list[int] = []
    for c in range(sheet.n_cols):
        if c == name_col or c in judge_cols:
            continue
        header = text_value(sheet.value(header_row, c))
        if _AGGREGATE_RE.search(header) or _ID_RE.search(header) or _META_RE.search(header):
            continue
        values = [to_number(sheet.value(r, c)) for r in data_rows]
        numeric = [v for v in values if v is not None]
        nonempty = sum(1 for r in data_rows if sheet.value(r, c) is not None)
        if nonempty >= 2 and len(numeric) >= max(2, int(nonempty * 0.7)):
            # Constant, clearly non-score counters are not useful judges.
            if len(set(numeric)) == 1 and not _JUDGE_RE.search(header):
                continue
            result.append(c)
    return result


def _judge_hint_fraction(headers: list[str]) -> float:
    if not headers:
        return 0.0
    return sum(1 for h in headers if _JUDGE_RE.search(h)) / len(headers)


def _name_hint_fraction(headers: list[str]) -> float:
    if not headers:
        return 0.0
    return sum(1 for h in headers if _NAME_RE.search(h)) / len(headers)


def _judge_value_hint_fraction(values: list[str]) -> float:
    if not values:
        return 0.0
    return sum(1 for v in values if _JUDGE_VALUE_RE.search(v)) / len(values)


def _wide_candidates(sheet: SheetData, start: int, end: int, header_rows: list[int]) -> list[TableCandidate]:
    candidates: list[TableCandidate] = []
    width = sheet.n_cols
    for h in header_rows:
        data_range = _data_rows_below(sheet, h, end)
        if data_range.stop <= data_range.start:
            continue
        available_cols = [
            c
            for c in range(width)
            if any(sheet.value(r, c) is not None for r in range(h, end + 1))
        ]
        if len(available_cols) < 3:
            continue
        profiles = {c: _profile_column(sheet, h, h + 1, end, c) for c in available_cols}
        name_candidates: list[int] = []
        judge_initial: list[int] = []
        for c in available_cols:
            p = profiles[c]
            if p.nonempty == 0:
                continue
            if _is_meta_header(p.header) or _AGGREGATE_RE.search(p.header):
                # A metadata column cannot be a judge or a contestant identity.
                # (A name header never matches these patterns.)
                continue
            name_hint, judge_hint, _score_hint = _header_role_hints(p.header)
            if p.nonempty >= 2 and (name_hint or p.text_ratio >= 0.6):
                name_candidates.append(c)
            if p.numeric_count >= 2 and p.numeric_ratio >= 0.7:
                if not judge_hint and p.unique_numeric <= 1:
                    continue
                if _looks_like_id_profile(p, end - h):
                    continue
                judge_initial.append(c)
        if not name_candidates or len(judge_initial) < 2:
            continue

        # Prefer obvious name columns first, then text-heavy columns left-to-right.
        name_candidates.sort(
            key=lambda c: (
                not bool(_NAME_RE.search(profiles[c].header)),
                -profiles[c].text_ratio,
                c,
            )
        )
        # Keep the search bounded for unusually wide "notes" sheets while
        # retaining every header-hinted name candidate.
        name_candidates = name_candidates[:6]

        seen_for_header: set[tuple] = set()
        for name_col in name_candidates:
            judge_cols = [c for c in judge_initial if c != name_col]
            judge_cols = _strip_derived_numeric_columns(sheet, h, end, judge_cols)
            if len(judge_cols) < 2:
                continue
            judge_headers = [profiles[c].header or f"列{col_letter(c)}" for c in judge_cols]
            # Duplicate headers are ambiguous: give each source column a
            # distinct locator so neither judge is silently discarded.
            header_counts = Counter(judge_headers)
            judge_headers = make_unique(
                judge_headers,
                [f"{col_letter(c)}列" for c in judge_cols],
            )
            if header_counts and max(header_counts.values(), default=0) > 1:
                duplicate_header = True
            else:
                duplicate_header = False

            rows_used: list[int] = []
            raw_names: list[str] = []
            matrix: list[list[float | None]] = []
            seen_data = False
            skipped_incomplete_rows: list[int] = []
            for r in data_range:
                name = text_value(sheet.value(r, name_col))
                if not name:
                    continue
                if _is_summary_label(name):
                    continue
                raw_scores = [sheet.value(r, c) for c in judge_cols]
                nonempty_scores = [v for v in raw_scores if v is not None]
                numeric_scores = [to_number(v) for v in raw_scores]
                numeric_count = sum(1 for v in numeric_scores if v is not None)
                nonnumeric_nonempty = [
                    v for v in nonempty_scores if to_number(v) is None
                ]
                has_missing_marker = any(_row_is_missing_marker(v) for v in nonnumeric_nonempty)
                if seen_data and numeric_count == 0 and len(nonempty_scores) >= 1:
                    header_like = sum(
                        1
                        for v in nonnumeric_nonempty
                        if _JUDGE_RE.search(text_value(v)) or _NAME_RE.search(text_value(v))
                    )
                    if header_like >= 1 or not has_missing_marker:
                        # Another table's header or a textual footer begins here.
                        break
                if numeric_count == 0:
                    # Keep a real contestant whose every score is marked
                    # absent/abstained so the preview can show the gap and let
                    # the user decide whom to exclude.
                    all_marked_missing = bool(nonnumeric_nonempty) and all(
                        _row_is_missing_marker(v) for v in nonnumeric_nonempty
                    )
                    if all_marked_missing and name:
                        rows_used.append(r)
                        raw_names.append(name)
                        matrix.append([None] * len(judge_cols))
                        seen_data = True
                    continue
                rows_used.append(r)
                raw_names.append(name)
                matrix.append(numeric_scores)
                seen_data = True
            if len(rows_used) < 2:
                continue

            # The data rows may be followed by a footnote row. Only rows with a
            # name and at least one score were kept, so notes without scores are
            # naturally ignored.
            missing = sum(1 for row in matrix for v in row if v is None)
            duplicate_names = [n for n, c in Counter(raw_names).items() if c > 1]
            contestants = make_unique(raw_names, [f"第{r + 1}行" for r in rows_used])
            unassigned = _unassigned_numeric_columns(
                sheet, h, rows_used, name_col, judge_cols
            )
            warnings: list[Message] = []
            if missing:
                warnings.append(msg("warn.missing_scores", count=missing))
            if duplicate_names:
                warnings.append(msg("warn.duplicate_contestants", names=duplicate_names[:5]))
            if unassigned:
                warnings.append(
                    msg(
                        "warn.unassigned_numeric",
                        names=[
                            profiles[c].header or f"列{col_letter(c)}"
                            for c in unassigned[:5]
                        ],
                    )
                )
            if duplicate_header:
                warnings.append(msg("warn.duplicate_judge_headers"))
            unhinted_judges = [
                profiles[c].header or f"列{col_letter(c)}"
                for c in judge_cols
                if not _JUDGE_RE.search(profiles[c].header)
            ]
            if unhinted_judges:
                displayed = unhinted_judges[:6] + (["…"] if len(unhinted_judges) > 6 else [])
                warnings.append(
                    msg("warn.unhinted_judges", names=displayed)
                )
            if skipped_incomplete_rows:
                warnings.append(
                    msg("warn.skipped_incomplete_rows", count=len(skipped_incomplete_rows))
                )

            name_hint = bool(_NAME_RE.search(profiles[name_col].header))
            name_judge_hint = bool(_JUDGE_RE.search(profiles[name_col].header))
            name_text_ratio = profiles[name_col].text_ratio
            judge_hint_frac = _judge_hint_fraction(judge_headers)
            contestant_judge_hint_frac = _judge_value_hint_fraction(raw_names)
            unassigned_plausible = bool(unassigned)

            score = 0.50
            score += 0.14 if name_hint else (
                0.07 if name_text_ratio >= 0.6 and not name_judge_hint else 0.0
            )
            score += 0.17 * judge_hint_frac
            score += 0.04 if len(judge_cols) >= 3 else 0.0
            score += 0.05 if missing == 0 else 0.0
            score += 0.04 if not duplicate_names else 0.0
            score += 0.04 if not unassigned_plausible else 0.0
            score += 0.02 if len(rows_used) >= 3 else 0.0
            if name_judge_hint and not name_hint:
                score -= 0.18
            if judge_hint_frac == 0 and _name_hint_fraction(judge_headers) >= 0.5:
                score -= 0.10
            if contestant_judge_hint_frac >= 0.5 and len(raw_names) >= 2:
                score -= 0.08
            score = max(0.0, min(1.0, score))

            orientation_clear = not (
                (name_judge_hint and not name_hint)
                or (contestant_judge_hint_frac >= 0.5 and len(raw_names) >= 2)
            )
            auto = (
                score >= 0.82
                and name_hint
                and judge_hint_frac >= 0.999
                and missing == 0
                and not duplicate_names
                and not unassigned_plausible
                and not duplicate_header
                and orientation_clear
                and (name_hint or name_text_ratio >= 0.6)
            )

            core_cols = sorted([name_col] + judge_cols)
            source_range = range_label(sheet.name, h, rows_used[-1], core_cols[0], core_cols[-1])
            wide_columns = [
                WideColumn(
                    index=c,
                    header=profiles[c].header or f"列{col_letter(c)}",
                    suggested_role=(
                        "name"
                        if c == name_col
                        else "judge"
                        if c in judge_cols
                        else "ignore"
                    ),
                    note=(
                        "已作为姓名列"
                        if c == name_col
                        else "已作为评委列"
                        if c in judge_cols
                        else "被识别为汇总、编号或元数据"
                        if _is_meta_header(profiles[c].header) or _AGGREGATE_RE.search(profiles[c].header)
                        else "可能是干扰列"
                        if c in unassigned
                        else ""
                    ),
                )
                for c in available_cols
            ]
            context = WideContext(
                sheet_name=sheet.name,
                header_row=h,
                data_rows=rows_used,
                columns=wide_columns,
                name_col=name_col,
                judge_cols=judge_cols,
            )
            key = (
                tuple(contestants),
                tuple(judge_headers),
                tuple(tuple(row) for row in matrix),
            )
            if key in seen_for_header:
                continue
            seen_for_header.add(key)
            reasons = [
                f"第 {h + 1} 行作为表头",
                f"「{profiles[name_col].header or '未命名列'}」作为姓名列",
                f"{len(judge_cols)} 个数值列作为评委列",
            ]
            candidates.append(
                TableCandidate(
                    uid="",
                    sheet=sheet.name,
                    layout="wide",
                    title="行=选手，列=评委",
                    contestants=contestants,
                    judges=judge_headers,
                    scores=matrix,
                    score=score,
                    reasons=reasons,
                    warnings=warnings,
                    auto_eligible=auto,
                    wide=context,
                    source_range=source_range,
                    header_row=h,
                    data_rows=rows_used,
                    source_cols=core_cols,
                )
            )
    return candidates


def _transposed_candidates(sheet: SheetData, start: int, end: int, header_rows: list[int]) -> list[TableCandidate]:
    candidates: list[TableCandidate] = []
    width = sheet.n_cols
    for h in header_rows:
        data_range = _data_rows_below(sheet, h, end)
        if data_range.stop <= data_range.start:
            continue
        available_cols = [
            c
            for c in range(width)
            if any(sheet.value(r, c) is not None for r in range(h, end + 1))
        ]
        profiles = {c: _profile_column(sheet, h, h + 1, end, c) for c in available_cols}

        for label_col in available_cols:
            label_profile = profiles[label_col]
            label_header = label_profile.header
            if _AGGREGATE_RE.search(label_header) or _ID_RE.search(label_header):
                continue
            if label_profile.nonempty < 2 or label_profile.text_ratio < 0.5:
                continue

            contestant_cols: list[int] = []
            for c in available_cols:
                if c == label_col:
                    continue
                p = profiles[c]
                if not p.header:
                    continue
                if _AGGREGATE_RE.search(p.header) or _is_meta_header(p.header):
                    continue
                if p.numeric_count < 2 or p.numeric_ratio < 0.7:
                    continue
                if not _JUDGE_RE.search(p.header) and p.unique_numeric <= 1:
                    continue
                if _looks_like_id_profile(p, end - h):
                    continue
                contestant_cols.append(c)
            if len(contestant_cols) < 2:
                continue

            # Prefer contestant columns from left to right; keep the candidate
            # generation independent of column order but stable.
            contestant_cols = sorted(contestant_cols)
            judge_rows: list[int] = []
            judge_labels: list[str] = []
            matrix: list[list[float | None]] = []
            for r in range(h + 1, end + 1):
                label = text_value(sheet.value(r, label_col))
                if not label or _is_summary_label(label):
                    continue
                vals = [to_number(sheet.value(r, c)) for c in contestant_cols]
                if all(v is None for v in vals):
                    continue
                judge_rows.append(r)
                judge_labels.append(label)
                matrix.append(vals)
            if len(judge_rows) < 2:
                continue

            # Matrix currently has judge rows x contestant columns. Transpose to
            # the normalized contestant-by-judge orientation.
            scores = [
                [matrix[j][i] for j in range(len(judge_rows))]
                for i in range(len(contestant_cols))
            ]
            raw_contestants = [profiles[c].header for c in contestant_cols]
            duplicate_contestants = [n for n, c in Counter(raw_contestants).items() if c > 1]
            contestants = make_unique(
                raw_contestants,
                [f"{col_letter(c)}列" for c in contestant_cols],
            )
            duplicates_judge = [n for n, c in Counter(judge_labels).items() if c > 1]
            judges = make_unique(
                judge_labels,
                [f"第{r + 1}行" for r in judge_rows],
            )
            missing = sum(1 for row in scores for v in row if v is None)
            unassigned = _unassigned_numeric_columns(
                sheet, h, judge_rows, label_col, contestant_cols
            )
            warnings: list[Message] = []
            if missing:
                warnings.append(msg("warn.missing_scores", count=missing))
            if duplicate_contestants:
                warnings.append(
                    msg("warn.duplicate_contestants", names=duplicate_contestants[:5])
                )
            if duplicates_judge:
                warnings.append(
                    msg("warn.duplicate_judges", names=duplicates_judge[:5])
                )
            if unassigned:
                warnings.append(
                    msg(
                        "warn.unassigned_numeric",
                        names=[
                            profiles[c].header or f"列{col_letter(c)}"
                            for c in unassigned[:5]
                        ],
                    )
                )

            label_judge_hint = bool(_JUDGE_RE.search(label_header))
            judge_hint_frac = _judge_value_hint_fraction(judge_labels)
            name_hint_cols = _name_hint_fraction(raw_contestants)

            score = 0.50
            score += 0.15 if label_judge_hint else 0.05
            score += 0.15 * judge_hint_frac
            score += 0.03 if len(set(raw_contestants)) == len(raw_contestants) else 0.0
            score += 0.04 if len(judge_rows) >= 3 else 0.0
            score += 0.05 if missing == 0 else 0.0
            score += 0.04 if not duplicates_judge else 0.0
            score += 0.04 if not unassigned else 0.0
            if not label_judge_hint and name_hint_cols >= 0.5:
                score -= 0.10
            score = max(0.0, min(1.0, score))
            auto = (
                score >= 0.82
                and missing == 0
                and not duplicate_contestants
                and not duplicates_judge
                and not unassigned
                and label_judge_hint
                and judge_hint_frac >= 0.5
            )

            used_cols = sorted([label_col] + contestant_cols)
            source_range = range_label(
                sheet.name, h, judge_rows[-1], used_cols[0], used_cols[-1]
            )
            candidates.append(
                TableCandidate(
                    uid="",
                    sheet=sheet.name,
                    layout="transposed",
                    title="行=评委，列=选手",
                    contestants=contestants,
                    judges=judges,
                    scores=scores,
                    score=score,
                    reasons=[
                        f"第 {h + 1} 行作为表头",
                        f"「{label_header or '未命名列'}」列作为评委姓名列",
                        f"{len(contestant_cols)} 列作为选手列",
                    ],
                    warnings=warnings,
                    auto_eligible=auto,
                    source_range=source_range,
                    header_row=h,
                    data_rows=judge_rows,
                    source_cols=used_cols,
                )
            )
    return candidates


def _long_candidates(sheet: SheetData, start: int, end: int, header_rows: list[int]) -> list[TableCandidate]:
    candidates: list[TableCandidate] = []
    width = sheet.n_cols
    for h in header_rows:
        data_range = _data_rows_below(sheet, h, end)
        if data_range.stop <= data_range.start:
            continue
        available_cols = [
            c
            for c in range(width)
            if any(sheet.value(r, c) is not None for r in range(h, end + 1))
        ]
        profiles = {c: _profile_column(sheet, h, h + 1, end, c) for c in available_cols}

        name_like: list[int] = []
        judge_like: list[int] = []
        score_like: list[int] = []
        for c in available_cols:
            p = profiles[c]
            if not p.header:
                continue
            if _AGGREGATE_RE.search(p.header) or _is_meta_header(p.header):
                continue
            name_h, judge_h, score_h = _header_role_hints(p.header)
            if p.numeric_count >= 2 and p.numeric_ratio >= 0.7:
                if name_h or judge_h:
                    # e.g. "选手编号" is already filtered by _ID_RE; a truly
                    # name-shaped numeric column is treated as a possible score.
                    pass
                score_like.append(c)
            elif p.text_ratio >= 0.5 and p.nonempty >= 2:
                if judge_h:
                    judge_like.append(c)
                else:
                    name_like.append(c)
        if not (name_like and judge_like and score_like):
            continue

        # Restrict obviously redundant combinations when there are many text
        # columns (for example a wide sheet with many named judges). Header
        # hints sort the right columns first, but keep alternatives for preview.
        name_like.sort(
            key=lambda c: (
                not bool(_NAME_RE.search(profiles[c].header)),
                c,
            )
        )
        judge_like.sort(
            key=lambda c: (
                not bool(_JUDGE_RE.search(profiles[c].header)),
                c,
            )
        )
        score_like.sort(
            key=lambda c: (
                not bool(_SCORE_RE.search(profiles[c].header)),
                c,
            )
        )
        name_like = name_like[:4]
        judge_like = judge_like[:4]
        score_like = score_like[:4]

        seen_keys: set[tuple] = set()
        for name_col in name_like:
            for judge_col in judge_like:
                if judge_col == name_col:
                    continue
                for score_col in score_like:
                    if score_col in (name_col, judge_col):
                        continue
                    contestants_order: list[str] = []
                    judges_order: list[str] = []
                    contestant_index: dict[str, int] = {}
                    judge_index: dict[str, int] = {}
                    matrix: list[list[float | None]] = []
                    conflict = False
                    duplicate_same = 0
                    incomplete_rows = 0
                    for r in data_range:
                        nlabel = text_value(sheet.value(r, name_col))
                        jlabel = text_value(sheet.value(r, judge_col))
                        raw_score = sheet.value(r, score_col)
                        if not nlabel and not jlabel and raw_score is None:
                            continue
                        if _is_summary_label(nlabel) or _is_summary_label(jlabel):
                            continue
                        if not nlabel or not jlabel:
                            if to_number(raw_score) is not None:
                                incomplete_rows += 1
                            continue
                        number = to_number(raw_score)
                        if number is None and not _row_is_missing_marker(raw_score):
                            # A footnote or annotation row, not a score record.
                            continue
                        if nlabel not in contestant_index:
                            contestant_index[nlabel] = len(contestants_order)
                            contestants_order.append(nlabel)
                            matrix.append([None] * len(judges_order))
                        if jlabel not in judge_index:
                            judge_index[jlabel] = len(judges_order)
                            judges_order.append(jlabel)
                            for existing in matrix:
                                existing.append(None)
                        ci = contestant_index[nlabel]
                        ji = judge_index[jlabel]
                        old = matrix[ci][ji]
                        if old is not None:
                            if number is None:
                                continue
                            if abs(old - number) <= 1e-9:
                                duplicate_same += 1
                            else:
                                conflict = True
                                break
                        else:
                            matrix[ci][ji] = number
                    if conflict:
                        continue
                    if len(contestants_order) < 2 or len(judges_order) < 2:
                        continue
                    # Drop empty-array rows accidentally introduced by the
                    # duplicate-insertion logic; every order item has a row.
                    missing = sum(1 for row in matrix for v in row if v is None)
                    contestants = make_unique(
                        contestants_order,
                        [f"第{i + 1}条记录" for i in range(len(contestants_order))],
                    )
                    judges = make_unique(
                        judges_order,
                        [f"第{i + 1}条记录" for i in range(len(judges_order))],
                    )
                    duplicate_contestants = [n for n, c in Counter(contestants_order).items() if c > 1]
                    duplicate_judges = [n for n, c in Counter(judges_order).items() if c > 1]
                    if duplicate_contestants or duplicate_judges:
                        # Cannot distinguish a repeated name in a long table
                        # without an ID; do not silently merge them.
                        continue
                    unassigned_numeric = [
                        c
                        for c in score_like
                        if c not in (score_col, name_col, judge_col)
                    ]
                    warnings: list[Message] = []
                    if missing:
                        warnings.append(msg("warn.missing_records", count=missing))
                    if duplicate_same:
                        warnings.append(
                            msg("warn.duplicate_records", count=duplicate_same)
                        )
                    if incomplete_rows:
                        warnings.append(
                            msg("warn.incomplete_long_rows", count=incomplete_rows)
                        )
                    if unassigned_numeric:
                        warnings.append(
                            msg(
                                "warn.unassigned_numeric",
                                names=[
                                    profiles[c].header or f"列{col_letter(c)}"
                                    for c in unassigned_numeric[:5]
                                ],
                            )
                        )
                    name_h = bool(_NAME_RE.search(profiles[name_col].header))
                    judge_h = bool(_JUDGE_RE.search(profiles[judge_col].header))
                    score_h = bool(_SCORE_RE.search(profiles[score_col].header))
                    distinct_judge_ratio = len(judges_order) / max(1, sum(1 for r in data_range if text_value(sheet.value(r, judge_col))))
                    score_val = 0.45
                    score_val += 0.14 if name_h else 0.04
                    score_val += 0.14 if judge_h else (0.04 if len(judges_order) < len(contestants_order) else 0.0)
                    score_val += 0.14 if score_h else 0.04
                    score_val += 0.04 if len(judges_order) >= 3 else 0.0
                    score_val += 0.03 if len(contestants_order) >= 3 else 0.0
                    score_val += 0.04 if missing == 0 else 0.0
                    score_val += 0.02 if (duplicate_same == 0 and incomplete_rows == 0) else 0.0
                    # A column that is almost entirely unique and is used as a
                    # judge label is weak evidence for a long layout.
                    if judge_h and distinct_judge_ratio > 0.8 and len(judges_order) > 2:
                        score_val -= 0.04
                    if not judge_h and not name_h:
                        score_val -= 0.04
                    score_val = max(0.0, min(1.0, score_val))
                    auto = (
                        score_val >= 0.85
                        and missing == 0
                        and not unassigned_numeric
                        and duplicate_same == 0
                        and incomplete_rows == 0
                        and name_h
                        and judge_h
                        and score_h
                    )
                    used_cols = sorted([name_col, judge_col, score_col])
                    source_range = range_label(
                        sheet.name, h, data_range.stop - 1, used_cols[0], used_cols[-1]
                    )
                    key = (
                        tuple(contestants),
                        tuple(judges),
                        tuple(tuple(row) for row in matrix),
                    )
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    candidates.append(
                        TableCandidate(
                            uid="",
                            sheet=sheet.name,
                            layout="long",
                            title="长表：每行是一条评分记录",
                            contestants=contestants,
                            judges=judges,
                            scores=matrix,
                            score=score_val,
                            reasons=[
                                f"第 {h + 1} 行作为表头",
                                f"「{profiles[name_col].header}」作为选手列",
                                f"「{profiles[judge_col].header}」作为评委列",
                                f"「{profiles[score_col].header}」作为分数列",
                            ],
                            warnings=warnings,
                            auto_eligible=auto,
                            source_range=source_range,
                            header_row=h,
                            data_rows=list(range(h + 1, end + 1)),
                            source_cols=used_cols,
                        )
                    )
    return candidates


def detect_tables(sheets: list[SheetData]) -> DetectionResult:
    """Find and rank all plausible score tables across all worksheets."""
    raw: list[TableCandidate] = []
    notes: list[str] = []
    for sheet in sheets:
        if sheet.n_cols < 3:
            continue
        for start, end in _blocks(sheet):
            header_rows = _header_row_candidates(sheet, start, end)
            if not header_rows:
                continue
            raw.extend(_wide_candidates(sheet, start, end, header_rows))
            raw.extend(_transposed_candidates(sheet, start, end, header_rows))
            raw.extend(_long_candidates(sheet, start, end, header_rows))

    # De-duplicate candidates that normalize to the same table.
    by_key: dict[tuple, TableCandidate] = {}
    for candidate in raw:
        key = candidate.normalized_key()
        if key not in by_key or candidate.score > by_key[key].score:
            by_key[key] = candidate
    candidates = sorted(
        by_key.values(),
        key=lambda c: (-c.score, c.sheet, c.header_row, c.layout),
    )
    for i, candidate in enumerate(candidates):
        candidate.uid = f"t{i + 1}"
        if len(candidate.contestants) < 3 or len(candidate.judges) < 3:
            candidate.auto_eligible = False
            size_warning = msg(
                "warn.small_sample",
                contestants=len(candidate.contestants),
                judges=len(candidate.judges),
            )
            if size_warning not in candidate.warnings:
                candidate.warnings.append(size_warning)

    # Keep the preview list manageable without hiding genuinely different reads.
    if len(candidates) > 12:
        candidates = candidates[:12]

    auto: TableCandidate | None = None
    if candidates:
        top = candidates[0]
        second_score = candidates[1].score if len(candidates) > 1 else 0.0
        if (
            top.auto_eligible
            and top.score >= 0.82
            and (len(candidates) == 1 or top.score - second_score >= 0.075)
        ):
            auto = top
        elif len(candidates) > 1:
            notes.append("发现多个可能的评分表或识别方式，请确认。")
        else:
            notes.append("识别结果需要你确认。")
    else:
        notes.append("没有找到可用的评分表。")
    return DetectionResult(candidates=candidates, auto_candidate=auto, notes=notes)


def rebuild_wide_candidate(
    sheets: list[SheetData],
    context: WideContext,
    name_col: int,
    judge_cols: list[int],
    title: str = "行=选手，列=评委",
) -> TableCandidate:
    """Rebuild a wide candidate after the user edits roles in the preview."""
    sheet = next((s for s in sheets if s.name == context.sheet_name), None)
    if sheet is None:
        raise ValueError("找不到工作表。")
    if context.header_row < 0 or context.header_row >= sheet.n_rows:
        raise ValueError("表头行无效。")
    columns_by_index = {col.index: col for col in context.columns}
    if name_col not in columns_by_index:
        raise ValueError("姓名列无效。")
    if len(judge_cols) < 2:
        raise ValueError("至少需要选择 2 个评委列。")
    if any(c not in columns_by_index for c in judge_cols) or name_col in judge_cols:
        raise ValueError("评委列选择无效。")
    header_row = context.header_row
    data_rows = list(context.data_rows)
    if len(data_rows) < 2:
        raise ValueError("至少需要 2 名选手。")

    raw_names: list[str] = []
    kept_rows: list[int] = []
    matrix: list[list[float | None]] = []
    for r in data_rows:
        name = text_value(sheet.value(r, name_col))
        if not name:
            continue
        raw_names.append(name)
        kept_rows.append(r)
        matrix.append([to_number(sheet.value(r, c)) for c in judge_cols])
    if len(raw_names) < 2:
        raise ValueError("所选姓名列的数据不足 2 行。")
    contestants = make_unique(raw_names, [f"第{r + 1}行" for r in kept_rows])
    raw_headers = [
        columns_by_index[c].header or f"列{col_letter(c)}" for c in judge_cols
    ]
    judges = make_unique(raw_headers, [f"{col_letter(c)}列" for c in judge_cols])
    scores = matrix
    missing = sum(1 for row in scores for v in row if v is None)
    duplicate_names = [n for n, c in Counter(raw_names).items() if c > 1]
    warnings: list[Message] = []
    if missing:
        warnings.append(msg("warn.missing_scores", count=missing))
    if duplicate_names:
        warnings.append(msg("warn.duplicate_contestants", names=duplicate_names))
    used_cols = sorted([name_col] + judge_cols)
    refreshed_columns: list[WideColumn] = []
    for col in context.columns:
        if col.index == name_col:
            role, note = "name", "已作为姓名列"
        elif col.index in judge_cols:
            role, note = "judge", "已作为评委列"
        else:
            role, note = "ignore", "未参与本次计算"
        refreshed_columns.append(
            WideColumn(index=col.index, header=col.header, suggested_role=role, note=note)
        )
    context2 = WideContext(
        sheet_name=context.sheet_name,
        header_row=context.header_row,
        data_rows=kept_rows,
        columns=refreshed_columns,
        name_col=name_col,
        judge_cols=list(judge_cols),
    )
    return TableCandidate(
        uid="edited",
        sheet=sheet.name,
        layout="wide",
        title=title,
        contestants=contestants,
        judges=judges,
        scores=scores,
        score=0.0,
        reasons=["用户在预览中确认或调整了列角色。"],
        warnings=warnings,
        auto_eligible=False,
        wide=context2,
        source_range=range_label(
            sheet.name, header_row, kept_rows[-1], used_cols[0], used_cols[-1]
        ),
        header_row=header_row,
        data_rows=kept_rows,
        source_cols=used_cols,
    )


def remove_missing(
    contestant_names: list[str],
    judge_names: list[str],
    scores: list[list[float | None]],
    exclude_contestants: set[int],
    exclude_judges: set[int],
) -> tuple[list[str], list[str], list[list[float | None]]]:
    """Apply the user's preview choices; keep every non-excluded row/column."""
    c_order = [i for i in range(len(contestant_names)) if i not in exclude_contestants]
    j_order = [j for j in range(len(judge_names)) if j not in exclude_judges]
    return (
        [contestant_names[i] for i in c_order],
        [judge_names[j] for j in j_order],
        [[scores[i][j] for j in j_order] for i in c_order],
    )
