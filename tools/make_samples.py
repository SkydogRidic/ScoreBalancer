from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
SAMPLES.mkdir(exist_ok=True)


def _style_wide_sheet(ws, header_row: int, last_row: int, last_col: int) -> None:
    for row in ws.iter_rows(min_row=header_row, max_row=header_row, max_col=last_col):
        for cell in row:
            cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E79")
            cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in ws.iter_rows(min_row=header_row + 1, max_row=last_row, max_col=last_col):
        for cell in row:
            cell.font = Font(name="Microsoft YaHei", size=10)
            cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = ws.cell(header_row + 1, 1).coordinate
    ws.sheet_view.showGridLines = False


def make_standard() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "评分表"
    ws["A1"] = "2026 春季校园歌手大赛 · 评委评分汇总"
    ws.merge_cells("A1:I1")
    ws["A1"].font = Font(name="Microsoft YaHei", size=15, bold=True, color="1F4E79")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    headers = ["序号", "姓名", "评委A", "评委B", "评委C", "评委D", "评委E", "总分", "排名"]
    ws.append(headers)
    rows = [
        ["林晓桐", 92, 95, 89, 93, 94],
        ["周予安", 88, 90, 85, 87, 86],
        ["陈思远", 90, 88, 91, 89, 92],
        ["许知夏", 85, 87, 84, 88, 86],
        ["顾明哲", 80, 82, 78, 81, 83],
        ["宋婉清", 94, 92, 95, 96, 93],
        ["韩一鸣", 76, 79, 74, 77, 75],
        ["沈星禾", 84, 86, 82, 85, 84],
    ]
    totals = [sum(r[1:]) for r in rows]
    sorted_totals = sorted(totals, reverse=True)
    ranks = [sorted_totals.index(t) + 1 for t in totals]
    for i, (row, total, rank) in enumerate(zip(rows, totals, ranks), start=2):
        ws.append([i - 1, row[0], *row[1:], total, rank])
    _style_wide_sheet(ws, 2, 9, 9)
    widths = [7, 13, 10, 10, 10, 10, 10, 10, 8]
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = width
    ws["A12"] = "说明：本表为演示用虚构数据；“总分”“排名”是干扰列，程序会自动忽略。"
    ws.merge_cells("A12:I12")
    ws["A12"].font = Font(name="Microsoft YaHei", size=9, color="666666")
    wb.save(SAMPLES / "sample1_standard.xlsx")
    wb.close()


def make_missing() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "评分表"
    ws.append(["姓名", "评委1", "评委2", "评委3", "评委4"])
    rows = [
        ["程嘉宁", 85, 88, 83, 86],
        ["陆景川", 90, "缺席", 88, 91],
        ["苏念", 78, 80, 79, 77],
        ["唐可欣", 92, 94, "弃权", 93],
        ["叶知秋", 88, 86, 89, 87],
        ["方书瑶", 81, 83, 82, 84],
    ]
    for row in rows:
        ws.append(row)
    _style_wide_sheet(ws, 1, 7, 5)
    for col, width in zip("ABCDE", [14, 10, 10, 10, 10]):
        ws.column_dimensions[col].width = width
    ws["A9"] = "说明：本表含两处空缺。程序会先打开预览，由你选择剔除涉及的选手或评委。"
    ws.merge_cells("A9:E9")
    ws["A9"].font = Font(name="Microsoft YaHei", size=9, color="666666")
    wb.save(SAMPLES / "sample2_missing.xlsx")
    wb.close()


def make_transposed() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "转置评分表"
    ws.append(["评委", "程嘉宁", "陆景川", "苏念", "唐可欣", "叶知秋", "方书瑶"])
    rows = [
        ["评委1", 85, 90, 78, 92, 88, 81],
        ["评委2", 88, 91, 80, 94, 86, 83],
        ["评委3", 83, 88, 79, 93, 89, 82],
        ["评委4", 86, 90, 77, 92, 87, 84],
    ]
    for row in rows:
        ws.append(row)
    _style_wide_sheet(ws, 1, 5, 7)
    for col, width in zip("ABCDEFG", [11, 11, 11, 11, 11, 11, 11]):
        ws.column_dimensions[col].width = width
    ws["A7"] = "说明：行是评委、列是选手，程序会自动转成统一方向后计算。"
    ws.merge_cells("A7:G7")
    ws["A7"].font = Font(name="Microsoft YaHei", size=9, color="666666")
    wb.save(SAMPLES / "sample3_transposed.xlsx")
    wb.close()


def main() -> None:
    make_standard()
    make_missing()
    make_transposed()
    print(f"Wrote sample workbooks to {SAMPLES}")


if __name__ == "__main__":
    main()
