from __future__ import annotations

from scorecal.detect import detect_tables, rebuild_wide_candidate, remove_missing
from scorecal.models import SheetData


def _detect(rows, name="Sheet1"):
    sheets = [SheetData(name, rows)]
    return sheets, detect_tables(sheets)


def test_standard_wide_with_title_and_distractors_is_auto() -> None:
    rows = [
        ["2026 校园歌手大赛评分表", None, None, None, None, None, None, None, None],
        ["序号", "姓名", "评委A", "评委B", "评委C", "评委D", "总分", "排名", "备注"],
        [1, "张三", 88, 90, 85, 87, 350, 2, "正常"],
        [2, "李四", 92, 94, 90, 91, 367, 1, ""],
        [3, "王五", 78, 82, 75, 80, 315, 4, "正常"],
        [4, "赵六", 84, 85, 81, 83, 333, 3, "正常"],
    ]
    _, result = _detect(rows)
    top = result.auto_candidate
    assert top is not None
    assert top.layout == "wide"
    assert top.contestants == ["张三", "李四", "王五", "赵六"]
    assert top.judges == ["评委A", "评委B", "评委C", "评委D"]
    assert top.scores[0] == [88, 90, 85, 87]
    assert top.missing_cells() == []


def test_judge_columns_with_missing_markers_are_still_detected() -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["李四", 92, "缺席", 90],
        ["王五", "缺席", "缺席", "缺席"],
        ["赵六", 84, 85, 81],
    ]
    _, result = _detect(rows)
    assert result.auto_candidate is None  # missing values must open the preview
    top = result.candidates[0]
    assert top.layout == "wide"
    assert top.judges == ["评委1", "评委2", "评委3"]
    assert top.missing_cells() == [(1, 1), (2, 0), (2, 1), (2, 2)]


def test_transposed_layout_is_auto_detected_in_the_right_orientation() -> None:
    rows = [
        ["评委", "张三", "李四", "王五", "赵六"],
        ["评委1", 88, 92, 78, 84],
        ["评委2", 90, 94, 82, 85],
        ["评委3", 85, 90, 75, 81],
        ["总分", 263, 276, 235, 250],
    ]
    _, result = _detect(rows)
    top = result.auto_candidate
    assert top is not None
    assert top.layout == "transposed"
    assert top.contestants == ["张三", "李四", "王五", "赵六"]
    assert top.judges == ["评委1", "评委2", "评委3"]
    assert top.scores[0] == [88, 90, 85]
    assert top.missing_cells() == []


def test_long_layout_is_pivoted_correctly() -> None:
    rows = [
        ["评委", "选手", "分数"],
        ["评委1", "张三", 88], ["评委1", "李四", 92], ["评委1", "王五", 78], ["评委1", "赵六", 84],
        ["评委2", "张三", 90], ["评委2", "李四", 94], ["评委2", "王五", 82], ["评委2", "赵六", 85],
        ["评委3", "张三", 85], ["评委3", "李四", 90], ["评委3", "王五", 75], ["评委3", "赵六", 81],
    ]
    _, result = _detect(rows)
    top = result.auto_candidate
    assert top is not None
    assert top.layout == "long"
    assert top.contestants == ["张三", "李四", "王五", "赵六"]
    assert top.judges == ["评委1", "评委2", "评委3"]
    assert top.scores[0] == [88, 90, 85]
    assert len(top.missing_cells()) == 0


def test_numeric_looking_metadata_is_excluded() -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3", "年龄", "抽签号"],
        ["张三", 88, 90, 85, 18, 4],
        ["李四", 92, 94, 90, 19, 1],
        ["王五", 78, 82, 75, 18, 3],
        ["赵六", 84, 85, 81, 20, 2],
    ]
    _, result = _detect(rows)
    top = result.auto_candidate
    assert top is not None and top.layout == "wide"
    assert top.judges == ["评委1", "评委2", "评委3"]
    assert len(top.judges) == 3


def test_unknown_numeric_column_is_flagged_and_can_be_ignored_in_preview() -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3", "业务量"],
        ["张三", 88, 90, 85, 12],
        ["李四", 92, 94, 90, 8],
        ["王五", 78, 82, 75, 15],
        ["赵六", 84, 85, 81, 9],
    ]
    sheets, result = _detect(rows)
    assert result.auto_candidate is None
    top = result.candidates[0]
    assert top.layout == "wide"
    assert any("业务量" in w.params.get("names", []) for w in top.warnings)
    assert top.wide is not None
    ignored = [c.index for c in top.wide.columns if c.header == "业务量"]
    assert ignored
    kept_judges = [c.index for c in top.wide.columns if c.header in ("评委1", "评委2", "评委3")]
    edited = rebuild_wide_candidate(sheets, top.wide, top.wide.name_col, kept_judges)
    assert edited.judges == ["评委1", "评委2", "评委3"]
    assert edited.missing_cells() == []


def test_no_header_hints_requires_confirmation() -> None:
    rows = [
        ["X", "A", "B", "C"],
        ["张三", 88, 90, 85],
        ["李四", 92, 94, 90],
        ["王五", 78, 82, 75],
        ["赵六", 84, 85, 81],
    ]
    _, result = _detect(rows)
    assert result.auto_candidate is None
    assert result.candidates
    assert any(c.layout == "wide" for c in result.candidates)


def test_duplicate_names_are_disambiguated_and_not_auto() -> None:
    rows = [
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["张三", 92, 94, 90],
        ["王五", 78, 82, 75],
    ]
    _, result = _detect(rows)
    assert result.auto_candidate is None
    top = result.candidates[0]
    assert len(set(top.contestants)) == 3
    assert "张三" in top.contestants[0]
    assert "第3行" in top.contestants[1]


def test_missing_resolution_removes_whole_rows_or_columns() -> None:
    contestants = ["A", "B", "C"]
    judges = ["J1", "J2", "J3"]
    scores = [[80, 90, 70], [85, None, 75], [90, 100, None]]
    c2, j2, s2 = remove_missing(contestants, judges, scores, {1}, set())
    assert c2 == ["A", "C"] and j2 == ["J1", "J2", "J3"]
    assert s2[1][2] is None  # C still misses J3 until another exclusion is chosen
    _c3, j3, s3 = remove_missing(contestants, judges, scores, {1}, {2})
    assert j3 == ["J1", "J2"]
    assert all(v is not None for row in s3 for v in row)
