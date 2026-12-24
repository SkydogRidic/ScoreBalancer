from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


Language = str  # "zh" or "en"
SUPPORTED_LANGUAGES = ("zh", "en")


@dataclass(frozen=True)
class Message:
    """A translatable message with named parameters.

    List/tuple parameters are joined with a language-appropriate separator when
    formatted, so detection can keep e.g. column-name lists structured.
    """

    key: str
    params: dict[str, Any] = field(default_factory=dict)


def msg(key: str, **params: Any) -> Message:
    return Message(key, params)


class UserFacingError(Exception):
    """An error whose text is chosen when the user-facing language is known."""

    def __init__(self, message: Message):
        self.message = message
        super().__init__(message.key)

    def localized(self, language: Language) -> str:
        return format_message(self.message, language)

    def __str__(self) -> str:  # readable Chinese in developer logs/tracebacks
        return format_message(self.message, "zh")


_T: dict[str, tuple[str, str]] = {
    # Window chrome, labels, actions
    "app.title": ("评分均衡器 {version} — 确认评分表", "Score Balancer {version} — Confirm Score Sheet"),
    "app.heading": ("确认评分表", "Confirm Score Sheet"),
    "label.min": ("最低分", "Minimum score"),
    "label.max": ("满分", "Full score"),
    "label.ui_language": ("界面语言", "Interface language"),
    "label.output_language": ("输出语言", "Output language"),
    "action.start": ("开始均衡", "Balance Scores"),
    "action.cancel": ("取消", "Cancel"),
    "action.choose_another": ("重新选择文件", "Choose Another File"),
    "action.adjust_columns": ("调整列角色…", "Adjust Columns…"),
    "action.use_columns": ("使用所选列", "Use Selected Columns"),
    "action.back": ("返回预览", "Back to Preview"),
    "action.confirm_balance": ("确认并开始均衡", "Confirm and Balance"),
    # Recognized table and preview
    "candidate.option": (
        "方案 {number}：工作表「{sheet}」 · {layout}",
        "Option {number}: Sheet \"{sheet}\" · {layout}",
    ),
    "layout.wide": ("行=选手，列=评委", "Contestants in rows · Judges in columns"),
    "layout.transposed": ("行=评委，列=选手", "Judges in rows · Contestants in columns"),
    "layout.long": ("长表：每行一条评分", "Long format: one score per row"),
    "table.contestant": ("选手", "Contestant"),
    "summary.counts": (
        "识别出 {contestants} 名选手 × {judges} 位评委。",
        "Recognized {contestants} contestants × {judges} judges.",
    ),
    "summary.no_missing": ("没有发现空评分。", "No missing scores found."),
    "summary.missing_cells": ("有 {count} 处空缺（{cells}）。", "{count} missing score(s): {cells}."),
    "summary.missing_more": ("；… 共 {count} 处", "; … {count} total"),
    "summary.cell_sep": ("；", "; "),
    # Role editor
    "role.title": ("调整列角色", "Adjust Column Roles"),
    "role.heading": (
        "选择哪一列是选手姓名，并勾选哪些列是评委评分。",
        "Choose which column contains contestant names, then tick the judge-score columns.",
    ),
    "role.name_column": ("姓名列：", "Name column:"),
    "role.judges_frame": (
        "勾选评委列（未勾选且不是姓名列的列会被忽略）",
        "Tick judge columns (unticked columns other than the name column are ignored)",
    ),
    "role.note": (
        "说明：被忽略的列仍保留在原始表格里，只是不参与本次计算。",
        "Ignored columns remain in the original sheet; they are not used in this calculation.",
    ),
    "role.invalid_title": ("列角色无效", "Invalid Column Roles"),
    "role.name_required": ("请选择姓名列。", "Choose a name column."),
    "role.not_enough_judges_title": ("评委列不足", "Not Enough Judge Columns"),
    "role.not_enough_judges": ("请至少勾选 2 个评委列。", "Select at least 2 judge columns."),
    "role.note.name": ("已作为姓名列", "Used as name column"),
    "role.note.judge": ("已作为评委列", "Used as judge column"),
    "role.note.summary": ("被识别为汇总、编号或元数据", "Identified as summary, ID, or metadata"),
    "role.note.distractor": ("可能是干扰列", "Possibly a distractor"),
    "role.note.not_used": ("未参与本次计算", "Not used in this calculation"),
    # Missing-value dialog
    "missing.title": ("处理空缺评分", "Resolve Missing Scores"),
    "missing.heading": (
        "发现 {count} 个空评分或非数字评分。程序不会自动补 0 或猜测分数。",
        "Found {count} blank or non-numeric score(s). The program will not fill them with 0 or guess.",
    ),
    "missing.desc": (
        "请勾选要剔除的整名选手和/或整位评委。只有剩余数据不再有空的评分单元格时才能计算。",
        "Tick whole contestants and/or whole judges to exclude. Calculation can continue only when no blank score cells remain.",
    ),
    "missing.group_contestants": (
        "涉及缺分的选手  ·  勾选 = 剔除",
        "Contestants with missing scores · Ticked = exclude",
    ),
    "missing.group_judges": (
        "涉及缺分的评委  ·  勾选 = 剔除",
        "Judges with missing scores · Ticked = exclude",
    ),
    "missing.positions": ("缺失位置", "Missing entries"),
    "missing.contestant": ("选手", "Contestant"),
    "missing.judge": ("评委", "Judge"),
    "missing.default_note": (
        "默认已勾选所有涉及缺分的选手；如果你更想剔除某些评委，可以取消对应选手，再勾选评委。",
        "All affected contestants are ticked by default. To exclude judges instead, untick contestants and tick judges.",
    ),
    "missing.remaining_title": ("仍有空缺未处理", "Missing Scores Remain"),
    "missing.remaining_body": (
        "仍有 {count} 个空评分。请继续勾选要剔除的选手或评委，或者返回预览重新识别。",
        "There are still {count} blank score(s). Tick more contestants or judges to exclude, or go back to the preview and check the recognition.",
    ),
    "missing.contestants_title": ("选手不足", "Not Enough Contestants"),
    "missing.contestants_body": (
        "剔除后不足 2 名选手，无法排名。请少剔除一些选手，或返回预览重新识别。",
        "Excluding these would leave fewer than 2 contestants, so ranking is not possible. Exclude fewer contestants or go back to the preview.",
    ),
    "missing.judges_title": ("评委不足", "Not Enough Judges"),
    "missing.judges_body": (
        "剔除后不足 2 位评委，无法校准。请少剔除一些评委，或返回预览重新识别。",
        "Excluding these would leave fewer than 2 judges, so calibration is not possible. Exclude fewer judges or go back to the preview.",
    ),
    # Score bounds
    "error.bounds_not_number": ("{field}必须是有效数字。", "{field} must be a valid number."),
    "error.bounds_order": ("最低分必须小于满分。", "Minimum score must be less than full score."),
    "error.bounds_below_raw": (
        "最低分不能高于原表参与计算的最低原始分 {actual}。",
        "Minimum score cannot be higher than the lowest raw score being used ({actual}).",
    ),
    "error.bounds_above_raw": (
        "满分不能低于原表参与计算的最高原始分 {actual}。",
        "Full score cannot be lower than the highest raw score being used ({actual}).",
    ),
    "error.bounds_center_outside": (
        "原表平均分不在最低分和满分之间，无法在不截断的情况下压缩。",
        "The raw grand mean is outside the minimum–full-score range; it cannot be compressed without clipping.",
    ),
    # Dialogs and top-level errors
    "dialog.open_title": ("选择评分表", "Choose a Score Sheet"),
    "dialog.type_all": ("Excel 或 CSV 评分表", "Excel or CSV score sheet"),
    "dialog.type_excel": ("Excel 工作簿", "Excel workbook"),
    "dialog.type_csv": ("CSV 文件", "CSV file"),
    "dialog.type_any": ("所有文件", "All files"),
    "error.read_title": ("无法读取表格", "Could Not Read the Workbook"),
    "error.read_unexpected_title": ("读取表格时出错", "Error Reading the Workbook"),
    "error.compute_title": ("无法完成均衡", "Could Not Balance Scores"),
    "error.unexpected_title": ("程序出错", "Unexpected Error"),
    "error.unexpected_body": (
        "发生了未预期的错误：\n{error}\n\n详细信息已写入日志：\n{log_path}",
        "An unexpected error occurred:\n{error}\n\nDetails were written to the log:\n{log_path}",
    ),
    "error.no_table_title": ("没有识别出评分表", "No Score Sheet Found"),
    "error.no_table_body": (
        "没有找到可用的评分表。\n\n请确认表格里有选手列、至少两位评委的分数列，"
        "并且所有评委评了所有选手；表头最好包含“姓名”“评委”等字样。\n\n"
        "程序支持：行=选手/列=评委、行=评委/列=选手、以及评委-选手-分数长表。",
        "No usable score sheet was found.\n\nCheck that the sheet has a contestant column "
        "and score columns for at least two judges, and that every judge scored every contestant. "
        "Headers such as \"Name\" and \"Judge\" help.\n\n"
        "Supported layouts: contestants in rows / judges in columns, judges in rows / contestants "
        "in columns, and a long judge-contestant-score table.",
    ),
    "error.open_failed_title": ("均衡完成", "Balancing Complete"),
    "error.open_failed_body": (
        "已生成结果表格：\n{path}\n\n但无法自动打开它，请手动双击该文件查看。",
        "The result workbook was saved:\n{path}\n\nIt could not be opened automatically. Double-click the file to view it.",
    ),
    "error.fatal_title": ("评分均衡器无法启动", "Score Balancer Could Not Start"),
    "error.fatal_body": (
        "{error}\n\n详细信息已写入日志：\n{log_path}",
        "{error}\n\nDetails were written to the log:\n{log_path}",
    ),
    # Backend: reader errors
    "error.openpyxl_missing": (
        "缺少 openpyxl，无法读取 .xlsx 文件。",
        "openpyxl is unavailable; cannot read .xlsx files.",
    ),
    "error.xlrd_missing": (
        "缺少 xlrd，无法读取旧版 .xls 文件；请另存为 .xlsx 后重试。",
        "xlrd is unavailable; cannot read legacy .xls files. Save as .xlsx and try again.",
    ),
    "error.open_excel": (
        "无法打开 Excel 文件：{filename}\n{detail}",
        "Could not open the Excel file: {filename}\n{detail}",
    ),
    "error.read_csv": (
        "无法读取 CSV 文件：{filename}\n{detail}",
        "Could not read the CSV file: {filename}\n{detail}",
    ),
    "error.file_missing": ("找不到文件：\n{path}", "File not found:\n{path}"),
    "error.not_a_file": (
        "请把一个表格文件拖到程序上，而不是文件夹。",
        "Drop a spreadsheet file onto the program, not a folder.",
    ),
    "error.unsupported_type": (
        "不支持这种文件类型。\n\n请使用 .xlsx、.xlsm、.xls 或 .csv 表格。",
        "Unsupported file type.\n\nUse .xlsx, .xlsm, .xls, or .csv spreadsheets.",
    ),
    "error.permission_denied": (
        "没有权限读取文件；如果它正在 Excel 中打开，请先关闭后重试。\n{filename}",
        "Cannot read the file (permission denied). If it is open in Excel or WPS, close it and try again.\n{filename}",
    ),
    "error.read_generic": (
        "读取表格时出错：{filename}\n{detail}",
        "Error reading the spreadsheet: {filename}\n{detail}",
    ),
    "error.empty_workbook": (
        "这个表格是空的，里面没有可读取的内容。",
        "This workbook is empty; there is nothing to read.",
    ),
    # Backend: calibration and service errors
    "error.calibration_no_scores": ("评委没有可用评分。", "A judge has no usable scores."),
    "error.calibration_two_contestants": (
        "至少需要 2 名选手才能排名。",
        "At least 2 contestants are required for ranking.",
    ),
    "error.calibration_two_judges": (
        "至少需要 2 位评委才能做评委间校准。",
        "At least 2 judges are required for calibration.",
    ),
    "error.calibration_row_mismatch": (
        "评分矩阵的行数与选手数不一致。",
        "The score matrix row count does not match the contestant count.",
    ),
    "error.calibration_col_mismatch": (
        "评分矩阵的列数与评委数不一致。",
        "The score matrix column count does not match the judge count.",
    ),
    "error.calibration_missing_unresolved": (
        "仍有 {count} 个空评分未处理，不能开始计算。",
        "{count} blank score(s) remain unresolved; calculation cannot start.",
    ),
    "error.calibration_nonfinite": (
        "评分中存在非有限数字。",
        "The scores contain a non-finite number.",
    ),
    "error.after_exclusion_contestants": (
        "处理空缺后不足 2 名选手，无法排名。",
        "After resolving missing scores, fewer than 2 contestants remain; ranking is not possible.",
    ),
    "error.after_exclusion_judges": (
        "处理空缺后不足 2 位评委，无法校准。",
        "After resolving missing scores, fewer than 2 judges remain; calibration is not possible.",
    ),
    "error.output_overwrite": (
        "输出文件不能覆盖原始文件。",
        "The output file must not overwrite the original file.",
    ),
    # Detection warnings (stored as Message objects, formatted for display)
    "warn.missing_scores": (
        "有 {count} 个空评分或非数字评分，需要确认处理。",
        "{count} blank or non-numeric score(s) need review.",
    ),
    "warn.missing_records": (
        "有 {count} 个评分记录缺失，需要确认处理。",
        "{count} score record(s) are missing and need review.",
    ),
    "warn.duplicate_contestants": (
        "选手姓名重复：{names}；已用其在表中的位置区分。",
        "Duplicate contestant names: {names}. They are distinguished by their position in the sheet.",
    ),
    "warn.duplicate_judges": (
        "评委姓名重复：{names}；已用其在表中的位置区分。",
        "Duplicate judge names: {names}. They are distinguished by their position in the sheet.",
    ),
    "warn.unassigned_numeric": (
        "发现未作为评委评分的数值列：{names}。请确认是否纳入。",
        "Numeric columns not used as judge scores: {names}. Check whether they should be included.",
    ),
    "warn.duplicate_judge_headers": (
        "有多个评委列标题相同，已用列字母区分。",
        "Several judge columns share the same header; column letters distinguish them.",
    ),
    "warn.unhinted_judges": (
        "以下评委列的标题不含“评委 / 老师 / 评分人”等字样，请确认它们确实是评委列：{names}。",
        "These judge columns have no 'judge' or 'teacher' cue in their headers. "
        "Check that they really are judge-score columns: {names}.",
    ),
    "warn.skipped_incomplete_rows": (
        "有 {count} 行出现了分数但缺少选手姓名，未纳入。",
        "{count} row(s) had scores but no contestant name and were left out.",
    ),
    "warn.duplicate_records": (
        "有 {count} 条完全重复的评分记录已按一条处理。",
        "{count} exactly duplicate score record(s) were treated as one.",
    ),
    "warn.incomplete_long_rows": (
        "有 {count} 行缺选手或评委名称，未纳入。",
        "{count} row(s) lacked a contestant or judge name and were left out.",
    ),
    "warn.small_sample": (
        "参与人数较少（{contestants} 名选手、{judges} 位评委），稳健估计容易不稳定，请确认后再计算。",
        "Small sample ({contestants} contestants, {judges} judges): robust estimates may be unstable. "
        "Confirm before calculating.",
    ),
}


def _index(language: Language) -> int:
    return 1 if language == "en" else 0


def tr(key: str, language: Language, **params: Any) -> str:
    zh, en = _T[key]
    template = en if _index(language) == 1 else zh
    return template.format(**params)


def format_message(message: Message, language: Language) -> str:
    zh, en = _T[message.key]
    template = en if _index(language) == 1 else zh
    values: dict[str, Any] = {}
    for name, value in message.params.items():
        if isinstance(value, (list, tuple)):
            sep = ", " if _index(language) == 1 else "、"
            values[name] = sep.join(str(item) for item in value)
        else:
            values[name] = value
    return template.format(**values)


def settings_path() -> Path:
    override = os.environ.get("SCORECAL_SETTINGS_PATH")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / "ScoreBalancer" / "settings.json"


def detect_system_language() -> Language:
    """Chinese Windows -> zh, everything else -> en."""
    if os.name == "nt":
        try:
            import ctypes

            lcid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
            if (lcid & 0x3FF) == 0x04:  # primary language ID for Chinese
                return "zh"
            return "en"
        except Exception:
            pass
    try:
        import locale

        name = locale.getlocale()[0] or ""
        return "zh" if name.lower().startswith("zh") else "en"
    except Exception:
        return "en"


def load_ui_language() -> Language:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        language = data.get("ui_language")
        if language in SUPPORTED_LANGUAGES:
            return language
    except (OSError, ValueError, AttributeError):
        pass
    return detect_system_language()


def save_ui_language(language: Language) -> None:
    if language not in SUPPORTED_LANGUAGES:
        return
    try:
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError):
            pass
        data["ui_language"] = language
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
