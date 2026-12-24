from __future__ import annotations

import csv
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from scorecal.balancer import CalibrationError, calibrate
from scorecal.detect import rebuild_wide_candidate
from scorecal.service import analyze_file, finalize


def _write_workbook(path: Path, rows: list[list], *, merged_title: bool = False) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "评分表"
    for row in rows:
        ws.append(row)
    if merged_title and rows:
        width = max(len(r) for r in rows)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
    wb.save(path)
    wb.close()


def _base_rows():
    return [
        ["2026 校园歌手大赛评分表", None, None, None, None, None, None],
        ["序号", "姓名", "评委A", "评委B", "评委C", "总分", "排名"],
        [1, "张三", 88, 90, 85, 263, 2],
        [2, "李四", 92, 94, 90, 276, 1],
        [3, "王五", 78, 82, 75, 235, 4],
        [4, "赵六", 84, 85, 81, 250, 3],
    ]


def test_end_to_end_workbook_and_report(tmp_path: Path) -> None:
    src = tmp_path / "评分表.xlsx"
    _write_workbook(src, _base_rows(), merged_title=True)
    original_bytes = src.read_bytes()

    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is not None
    final = finalize(analysis, analysis.detection.auto_candidate)

    assert final.output_path.exists()
    assert final.output_path.parent == tmp_path
    assert final.output_path.name == "评分表_均衡结果.xlsx"
    assert src.read_bytes() == original_bytes  # original is never touched

    wb = load_workbook(final.output_path, data_only=False)
    assert wb.sheetnames == ["均衡结果"]
    main = wb["均衡结果"]
    assert [main.cell(1, c).value for c in range(1, 6)] == [
        "排名", "选手", "均衡分", "原始平均分", "评委人数",
    ]
    # Only one clean table: no extra sheets, notes, filters, fills or merging.
    assert main.max_row == 5
    assert main.max_column == 5
    assert main.auto_filter.ref is None
    assert main.freeze_panes is None
    assert len(main.merged_cells.ranges) == 0
    assert main.cell(6, 1).value is None
    names = [main.cell(r, 2).value for r in range(2, 6)]
    assert set(names) == {"张三", "李四", "王五", "赵六"}
    # Main table is sorted by rank; rank 1's holder is the strongest contestant.
    assert main.cell(2, 1).value == 1
    assert main.cell(2, 2).value == "李四"
    # Displayed with exactly two decimals.
    for r in range(2, 6):
        assert round(float(main.cell(r, 3).value), 2) == float(main.cell(r, 3).value)
        assert main.cell(r, 5).value == 3

    # Only font size and spacing are adjusted; no decorative cell styling.
    for row in main.iter_rows(min_row=1, max_row=5, max_col=5):
        for cell in row:
            assert cell.fill.fill_type is None
            assert cell.border.left.style is None
            assert cell.border.right.style is None
            assert cell.border.top.style is None
            assert cell.border.bottom.style is None
            assert cell.font.bold is False
    assert main.cell(1, 1).font.sz == 12
    assert main.cell(2, 1).font.sz == 11
    assert main.row_dimensions[1].height == 24
    assert main.row_dimensions[2].height == 22
    assert main.column_dimensions["B"].width >= 16
    wb.close()


def test_collision_creates_a_new_file_instead_of_overwriting(tmp_path: Path) -> None:
    src = tmp_path / "scores.xlsx"
    _write_workbook(src, _base_rows())
    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is not None
    first = finalize(analysis, analysis.detection.auto_candidate)
    first_bytes = first.output_path.read_bytes()
    second = finalize(analysis, analysis.detection.auto_candidate)
    assert second.output_path != first.output_path
    assert second.output_path.name == "scores_均衡结果(2).xlsx"
    assert first.output_path.read_bytes() == first_bytes


def test_preview_style_missing_resolution(tmp_path: Path) -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["李四", 92, "缺席", 90],
        ["王五", 78, 82, 75],
        ["赵六", 84, "弃权", 81],
    ]
    src = tmp_path / "missing.xlsx"
    _write_workbook(src, rows)
    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is None
    candidate = analysis.detection.candidates[0]
    assert candidate.layout == "wide"
    missing = candidate.missing_cells()
    assert len(missing) == 2
    excluded_judges = {j for _, j in missing}
    final = finalize(analysis, candidate, exclude_judges=excluded_judges)
    assert len(final.calibration.judges) == 2
    assert final.output_path.exists()
    assert final.excluded_judges == ["评委2"]
    assert len(final.calibration.contestants) == 4


def test_user_can_ignore_unknown_numeric_column(tmp_path: Path) -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3", "业务量"],
        ["张三", 88, 90, 85, 12],
        ["李四", 92, 94, 90, 8],
        ["王五", 78, 82, 75, 15],
        ["赵六", 84, 85, 81, 9],
    ]
    src = tmp_path / "unknown.xlsx"
    _write_workbook(src, rows)
    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is None
    cand = analysis.detection.candidates[0]
    assert cand.wide is not None
    judge_cols = [c.index for c in cand.wide.columns if c.header.startswith("评委")]
    edited = rebuild_wide_candidate(analysis.sheets, cand.wide, cand.wide.name_col, judge_cols)
    final = finalize(analysis, edited)
    assert len(final.calibration.judges) == 3
    assert final.output_path.exists()


def test_csv_input(tmp_path: Path) -> None:
    src = tmp_path / "scores.csv"
    with src.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["姓名", "评委1", "评委2", "评委3"])
        for row in [
            ["张三", 88, 90, 85],
            ["李四", 92, 94, 90],
            ["王五", 78, 82, 75],
        ]:
            writer.writerow(row)
    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is not None
    final = finalize(analysis, analysis.detection.auto_candidate)
    assert final.output_path.name == "scores_均衡结果.xlsx"


def test_xls_input(tmp_path: Path) -> None:
    xlwt = pytest.importorskip("xlwt")
    src = tmp_path / "legacy.xls"
    book = xlwt.Workbook()
    sheet = book.add_sheet("成绩")
    for r, row in enumerate([
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["李四", 92, 94, 90],
        ["王五", 78, 82, 75],
    ]):
        for c, value in enumerate(row):
            sheet.write(r, c, value)
    book.save(str(src))
    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is not None
    final = finalize(analysis, analysis.detection.auto_candidate)
    assert final.output_path.exists()


def test_duplicate_contests_and_missing_after_edit_require_confirmation(tmp_path: Path) -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["张三", 92, 94, 90],
        ["王五", 78, 82, 75],
    ]
    src = tmp_path / "dup.xlsx"
    _write_workbook(src, rows)
    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is None
    assert analysis.detection.candidates


def test_english_output_headers_sheet_and_filename(tmp_path: Path) -> None:
    src = tmp_path / "评分表.xlsx"
    _write_workbook(src, _base_rows())
    analysis = analyze_file(src)
    assert analysis.detection.auto_candidate is not None
    final = finalize(analysis, analysis.detection.auto_candidate, output_language="en")
    assert final.output_path.name == "评分表_balanced_results.xlsx"
    assert final.output_language == "en"
    wb = load_workbook(final.output_path)
    assert wb.sheetnames == ["Balanced Results"]
    ws = wb["Balanced Results"]
    assert [ws.cell(1, c).value for c in range(1, 6)] == [
        "Rank", "Contestant", "Balanced Score", "Original Average", "Judges",
    ]
    assert ws.cell(2, 2).value == "李四"
    assert ws.cell(2, 3).font.sz == 11
    wb.close()


def test_finalize_validates_bounds_then_compresses_scores(tmp_path: Path) -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3"],
        ["A", 100, 100, 100],
        ["B", 95, 98, 96],
        ["C", 90, 92, 91],
        ["D", 85, 86, 88],
        ["E", 80, 81, 79],
        ["F", 70, 60, 65],
    ]
    src = tmp_path / "extreme.xlsx"
    _write_workbook(src, rows)
    analysis = analyze_file(src)
    candidate = analysis.detection.auto_candidate
    assert candidate is not None
    raw_scores = [[float(v) for v in row[1:]] for row in rows[1:]]
    unbounded = calibrate([row[0] for row in rows[1:]], ["评委1", "评委2", "评委3"], raw_scores)
    assert max(c.balanced for c in unbounded.contestants) > 100

    with pytest.raises(CalibrationError) as exc_info:
        finalize(analysis, candidate, score_min=70, score_max=100)
    assert exc_info.value.message.key == "error.bounds_below_raw"

    final = finalize(analysis, candidate, score_min=0, score_max=100)
    assert final.calibration.compressed is True
    values = [c.balanced for c in final.calibration.contestants]
    assert max(values) <= 100
    assert min(values) >= 0
    assert [c.rank for c in final.calibration.contestants] == [
        c.rank for c in unbounded.contestants
    ]
    wb = load_workbook(final.output_path)
    ws = wb["均衡结果"]
    displayed = [ws.cell(r, 3).value for r in range(2, 8)]
    assert max(displayed) <= 100
    assert min(displayed) >= 0
    wb.close()
