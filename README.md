# Score Balancer

**English | [简体中文](README.zh-CN.md)**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Score Balancer is a small Windows desktop tool for comparing contestants fairly when several judges score them. It corrects each judge's leniency and scoring spread, copes with common spreadsheet clutter, and writes **one clean balanced-score table**.

<sub>Windows 10/11 x64 · single-file executable · offline · no console window · Chinese / English</sub>

| 中文界面 | English interface |
| --- | --- |
| ![Chinese confirmation window](docs/preview.png) | ![English confirmation window](docs/preview_en.png) |

## Highlights

- **Corrects both kinds of judge effect** — a judge who is generally generous or strict, and a judge whose scores are tightly or widely spread.
- **Robust by design** — per-judge median / MAD standardization, equal weight for every judge, and no clipping or dropping of individual scores.
- **Bounded scores** — you enter the minimum score and full score before calculation. Invalid ranges are blocked; out-of-range results are compressed without clipping or creating new ties.
- **One simple output table** — five columns on one plain worksheet. No colors, borders, filters, frozen panes, comments, or extra sheets.
- **Bilingual** — switch the interface between 中文 and English; choose a separate output language for headers, sheet name, and filename.
- **Handles real spreadsheets** — wide and transposed matrices, long-form score lists, titles, merged headers, notes, totals, rankings, IDs, and other distractors.
- **Portable and private** — a single `.exe`, no Python installation required, no Excel installation required for calculation, and no network access.

## Download and run

The ready-to-use executable is in the project root:

**[ScoreBalancer.exe](ScoreBalancer.exe)** — Windows 10/11 x64

1. Drag a `.xlsx`, `.xlsm`, `.xls`, or `.csv` score sheet onto `ScoreBalancer.exe`. You can also double-click the program and choose a file.
2. A **Confirm Score Sheet** window always opens first. Check the recognized scheme, the score bounds, and the language settings.
   - **Minimum score** defaults to `0`; **Full score** defaults to `100`. Both reset for every new file and can be edited.
   - **Interface language** switches between 中文 and English immediately.
   - **Output language** defaults to the interface language and can be changed for the current run.
3. If needed, use **Adjust Columns…** to choose the contestant column, judge columns, and ignored columns. Use the scheme dropdown to pick another sheet or orientation.
4. Click **Balance Scores**. If any scores are missing, choose which whole contestants and/or judges to exclude. The program validates the range, calculates the result, writes a new workbook beside the original, and opens it.

> **Windows SmartScreen:** the executable is not code-signed. Windows may show a "Windows protected your PC" prompt the first time. Only continue if you trust where the file came from. The first scan of a new executable may also delay startup by a few seconds.

## Examples

The [samples](samples) folder contains three synthetic workbooks. All names and scores are fictitious.

| File | What it demonstrates |
| --- | --- |
| [sample1_standard.xlsx](samples/sample1_standard.xlsx) | Standard contestant-rows × judge-columns layout, with title and distractor columns |
| [sample2_missing.xlsx](samples/sample2_missing.xlsx) | Blank/absent scores that you resolve by excluding whole contestants or judges |
| [sample3_transposed.xlsx](samples/sample3_transposed.xlsx) | Judges in rows, contestants in columns |

Drag any file onto `ScoreBalancer.exe`, check the preview, and click **Balance Scores**.

## Supported input layouts

The program scans every worksheet. No fixed sheet name is required.

1. **Contestants in rows, judges in columns.** For example: `Name | Judge A | Judge B | Judge C`.
2. **Judges in rows, contestants in columns.** A leading judge column plus contestant-name column headers.
3. **Long format.** Each row is one `judge–contestant–score` record.

It recognizes common title rows, blank rows, merged headers, footers, and columns such as ID, class, group, age, total, average, rank, notes, and other non-score fields. A preview always opens, so you can confirm or adjust the interpretation.

## Output

The original file is never modified or overwritten. A new workbook is written beside it. If a file with that name already exists, a suffix `(2)`, `(3)`, … is added.

| Output language | Filename suffix | Worksheet | Columns |
| --- | --- | --- | --- |
| 中文 | `_均衡结果.xlsx` | `均衡结果` | `排名` `选手` `均衡分` `原始平均分` `评委人数` |
| English | `_balanced_results.xlsx` | `Balanced Results` | `Rank` `Contestant` `Balanced Score` `Original Average` `Judges` |

The workbook contains exactly one plain worksheet. Only font size and row/column spacing are set; there are no fills, borders, bold text, filters, frozen panes, merged cells, or notes. Scores display two decimal places. Ranking uses the unrounded values; ties are ranked `1, 2, 2, 4` and are never broken by name or raw average.

## How scoring works

For judge *j* and contestant *i*, let the raw score be *xᵢⱼ*.

1. Estimate the judge's own centre *cⱼ* (median) and robust spread *sⱼ* (1.4826 × MAD, with documented fallbacks).
2. Convert each score to *zᵢⱼ = (xᵢⱼ − cⱼ) / sⱼ*. This removes the judge's overall generosity/strictness and their scoring spread.
3. Average *zᵢⱼ* across judges with equal weight: *bᵢ*.
4. Map back to a readable original-like scale: *Yᵢ = M + S × (bᵢ − mean(b)) / popSD(b)*, where *M* is the raw grand mean and *S* is the average positive robust judge spread.
5. If a balanced score exceeds `[minimum, full score]`, apply the order-preserving compression described below. Otherwise leave it unchanged.

**Range guarantee.** Before calculation every participating raw score must lie inside the entered range; otherwise the program blocks and explains the conflict. The raw grand mean *M* is therefore always inside the range. If any *Yᵢ* is outside, compress all scores around *M* by the largest factor *k ≤ 1* that brings both tails inside:

```text
Yᵢ' = M + k × (Yᵢ − M)
```

This preserves rank, keeps the mean at *M*, never clips an individual score, and creates no new ties. The cost is a proportionally smaller spread when compression is needed. A user-entered full score lower than an existing raw score is rejected, not silently changed.

See **[docs/ALGORITHM.md](docs/ALGORITHM.md)** for the full formulas, fallback rules, worked example, and limitations. A Chinese version is available at **[docs/ALGORITHM.zh-CN.md](docs/ALGORITHM.zh-CN.md)**.

## Languages and settings

- **Interface language:** 中文 / English. On first launch it follows the Windows display language (Chinese Windows → 中文, otherwise English). After that, the last interface language is remembered.
- **Output language:** defaults to the interface language. If you have not changed it manually, it follows interface-language changes during the session. Once you choose it explicitly, it stays for the rest of that session. It resets to the interface language on the next launch.
- **Bounds:** minimum and full score reset to `0` and `100` for every new file. They are never persisted.
- **Data:** contestant names, judge names, sheet names inside the input workbook, and scores are never translated.

## Build from source

Requirements: Python 3.11+ (tested with Python 3.13.5) and Windows for building the executable.

```powershell
python -m pip install -r requirements-dev.txt

# Run from source
python -m scorecal

# Run the test suite
python -m pytest

# Rebuild the single-file executable in the project root
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

`build.ps1` runs PyInstaller in windowed, one-file mode, embeds the icon and version resource, writes `ScoreBalancer.exe` to the project root, and removes intermediate build files. It must keep its UTF-8 BOM because Windows PowerShell 5.1 reads it as a localized script.

The application uses openpyxl for `.xlsx` output and xlrd for legacy `.xls` input. It does not depend on pandas or numpy. See **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)** for architecture, localization, testing, and release details.

## Project layout

```text
ScoreBalancer.exe       Ready-to-run Windows executable
scorecal/               Application source
  balancer.py           Robust standardization, bounds compression, ranking
  detect.py             Workbook/table detection and score-matrix extraction
  gui.py                Tkinter confirmation window and dialogs
  i18n.py               Chinese/English UI messages and language settings
  readers.py            .xlsx / .xlsm / .xls / .csv loading
  report.py             Plain single-sheet Excel output
  service.py            End-to-end analyze → validate → calibrate → save flow
tests/                  Automated tests
samples/                Synthetic example workbooks
docs/                   Screenshots and technical documentation
tools/                  Scripts to generate the icon and sample files
assets/                 Application icon
packaging/              Windows version resource
build.ps1               One-command build script
```

## Testing

The suite covers robust calibration and fallbacks, equal weights, ties, zero-variance judges, minimum sample sizes, bounds validation and compression, wide/transposed/long table detection, distractors, missing-value handling, English output names, language switching, and the end-to-end Excel report.

```powershell
python -m pytest
```

GUI tests create Tk widgets and are skipped automatically if Tk cannot start in a headless session.

## Limitations

- Designed for a **fully crossed** design in which every participating judge scores every participating contestant. Partially crossed panels are not treated as equated.
- It corrects scoring location and scale only. It cannot detect or fix a judge who deliberately favours someone, applies the wrong criteria, or makes data-entry mistakes.
- Results are relative to the judges and contestant group in that run; they are not absolute ability scores and should not be compared across competitions without care.
- Missing scores are never filled with zeros. You explicitly exclude entire contestants or judges, and at least two of each must remain.
- Small samples (fewer than three judges or contestants) are flagged in the preview; interpret them cautiously.
- One workbook is processed at a time. Multi-round totals and multi-criterion scores should be combined in the source sheet first.
- The executable is unsigned. Check the source and hash if you need stronger provenance guarantees.

## Documentation

- [Algorithm reference (English)](docs/ALGORITHM.md)
- [算法说明（中文）](docs/ALGORITHM.zh-CN.md)
- [Development and release guide](docs/DEVELOPMENT.md)

## Contributing

Issues and pull requests are welcome. For substantial changes, please open an issue first so the approach can be discussed. Please keep the core behavior—equal judge weight, robust standardization, range safety, and simple one-sheet output—intact unless the change is explicitly about that behavior.

## License

This project is licensed under the **MIT License**. See [LICENSE](LICENSE) for the full text.
