# Development and release guide

This guide covers the internal structure of Score Balancer, how to run and test the source, and how the Windows executable is built.

## Requirements

- Python 3.11+ (tested with Python 3.13.5)
- Windows 10/11 x64 for building/running the packaged executable
- Tk (normally shipped with the python.org Windows installer) for the GUI

Runtime dependencies are listed in [`requirements.txt`](../requirements.txt). Developer and build dependencies are in [`requirements-dev.txt`](../requirements-dev.txt).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

## Run and test from source

```powershell
# Open the file chooser
python -m scorecal

# Open a workbook directly
python -m scorecal .\samples\sample1_standard.xlsx

# Run all tests
python -m pytest
```

`run_scorecal.py` is the entry point used by PyInstaller. The `scorecal` package can also be run directly with `python -m scorecal`.

GUI tests create Tk widgets. If Tk cannot load (for example in a truly headless session), those tests are reported as skipped. The other tests cover the full core pipeline without a GUI.

## High-level flow

```text
file path
   │
   ▼
read_workbook()                readers.py
   │  sheets: list[SheetData]
   ▼
detect_tables()                detect.py
   │  candidates + warnings (Message)
   ▼
confirmation window             gui.py (always shown)
   │  selected candidate, bounds, languages, exclusions
   ▼
finalize()                     service.py
   ├─ remove_missing()
   ├─ validate_score_bounds()  balancer.py
   ├─ calibrate()              balancer.py
   ├─ apply_score_bounds()     balancer.py
   └─ write_report()           report.py
   ▼
new .xlsx beside the source → opened with the default application
```

### Modules

| Module | Responsibility |
| --- | --- |
| `scorecal/readers.py` | Loads `.xlsx` / `.xlsm` with openpyxl, `.xls` with xlrd, and `.csv` with encoding/delimiter detection. Fills merged cells for analysis and normalizes cell values. |
| `scorecal/detect.py` | Finds possible score tables in all row blocks and sheets: wide matrices, transposed matrices, and long-form lists. Excludes common metadata/derived columns, scores candidate interpretations, and retains `Message` warnings for review. Also rebuilds a wide candidate after the user edits column roles. |
| `scorecal/balancer.py` | Robust median/MAD calibration, fallbacks, equal-weight composite, original-scale mapping, bounds validation, and order-preserving compression. |
| `scorecal/report.py` | Writes exactly one plain worksheet, with localized headers/sheet name and collision-safe filenames. |
| `scorecal/service.py` | Orchestrates the core pipeline and logging; no Tk dependencies. |
| `scorecal/gui.py` | Tkinter confirmation window, scheme dropdown, bounds/language settings, role editor, missing-value dialog, and opening the result. |
| `scorecal/i18n.py` | Translation table, `Message` objects, OS language detection, and persisted UI language. |
| `scorecal/models.py` | Dataclasses used across modules. |
| `scorecal/util.py` | Cell normalization, number parsing, rounding, labels, unique display names. |
| `tools/make_icon.py` | Generates `assets/app.ico` for Tk and PyInstaller. |
| `tools/make_samples.py` | Generates the three synthetic workbooks in `samples/`. |

## Detection model

Each contiguous non-empty row block is scanned for candidate header rows. A candidate is constructed in three forms:

- **wide** — contestant rows × judge columns;
- **transposed** — judge rows × contestant columns;
- **long** — pivot judge/contestant/score columns.

The detector ignores known summary, ID, metadata, and derived columns, checks numeric density, and can reject unlabelled totals that equal row sums/averages. It produces scored, deduplicated candidates. The top scoring candidate is the initial selection in the preview, but the current UI always opens the confirmation window; automatic candidate scoring never writes output on its own.

The preview list preserves every contestant/column involved in a candidate. If duplicate names are present, a row/column locator is appended so neither is lost. Missing or non-numeric scores are represented as `None` and are never filled with zeros.

## Scoring and range invariants

The core algorithm and a worked example are in [`ALGORITHM.md`](ALGORITHM.md) and [`ALGORITHM.zh-CN.md`](ALGORITHM.zh-CN.md). Invariants that tests protect:

1. Every participating judge has equal weight after per-judge standardization.
2. No per-score clipping or deletion occurs; missing rows/columns are removed only when the user confirms it.
3. For a valid range, `M` (raw grand mean) lies inside it and `validate_score_bounds()` rejects the calculation otherwise.
4. When compression is triggered, the resulting balanced scores stay within the range, retain their ranks/ties, keep mean `M`, and never introduce new ties.
5. Ranking uses unrounded values; displayed totals are rounded half-up to 2 decimals.

## Localization

All user-facing text lives in `scorecal/i18n.py` as `(Chinese, English)` pairs addressed by string keys. UI code calls:

```python
tr("action.start", self.ui_language)
```

Backend warnings and errors that can reach the UI use `Message(key, params)` / `msg(key, **params)` rather than pre-localized strings. A parameter that is a list is joined with `、` in Chinese and `, ` in English. This lets detection run before the final display language is known and lets the preview switch language without re-analyzing the file.

### Language settings

- The interface language is read from `%LOCALAPPDATA%\ScoreBalancer\settings.json`; if absent, it is selected from the Windows display language (Chinese locale → `zh`, otherwise `en`).
- Changing the interface language writes the setting immediately.
- Output language, score bounds, and the manual-output-override flag are in-memory session state only. Output language defaults to the interface language at each launch and resets to it on the next launch.
- Bounds reset to 0 / 100 for every new file.

Tests can override the settings path with `SCORECAL_SETTINGS_PATH`.

### QA / automation switches

These environment variables exist for tests and packaged smoke tests; they are not exposed in the UI.

| Variable | Effect |
| --- | --- |
| `SCORECAL_NO_OPEN=1` | Save output but do not open it with the OS association |
| `SCORECAL_AUTOSTART=1` | Schedule the normal **Balance Scores** action once the preview is shown (useful with a clean sample file) |
| `SCORECAL_SETTINGS_PATH=<path>` | Use a different `settings.json` for the language preference |

## Testing overview

The tests are divided into:

- `tests/test_balancer.py` — robust scale fallbacks, equal-weight calibration, invariants, ties, zero-variance/all-equal cases, bounds validation/compression.
- `tests/test_detection.py` — layout detection, distractors, missing markers, duplicate names, role rebuilding.
- `tests/test_service_report.py` — workbook I/O, end-to-end report, single plain sheet, localized output, collision names, bound validation/compression through `finalize`.
- `tests/test_gui_smoke.py` — always-confirm flow, role editor, missing dialog, language switching/sync, inline bounds errors.
- `tests/test_i18n.py` — translation rendering, key presence, settings round-trip, system language fallback.

## Build the executable

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

The script:

1. runs `tools/make_icon.py` to refresh `assets/app.ico`;
2. invokes PyInstaller in one-file, windowed mode;
3. embeds `assets/app.ico` and `packaging/version_info.txt`;
4. writes `ScoreBalancer.exe` directly to the repository root;
5. removes the temporary `build/` directory.

`build.ps1` contains Chinese messages and must retain its UTF-8 BOM for Windows PowerShell 5.1. PyInstaller also pulls Tk, openpyxl, xlrd, and their runtime resources into the bundle.

Version numbers currently live in:

- `scorecal/__init__.py` (`__version__`)
- `packaging/version_info.txt`

Update both when releasing a new version.

### Release checklist

- [ ] Run `python -m pytest` and confirm all non-skipped tests pass.
- [ ] Build with `build.ps1`; confirm the root `ScoreBalancer.exe` timestamp changed.
- [ ] Smoke-test a clean sample (should show the confirmation window, then produce output after clicking **Balance Scores**), a missing-value sample, and an invalid-bounds case.
- [ ] Check both interface languages and both output languages.
- [ ] Confirm an out-of-range result is compressed inside the bounds and that the rank order is unchanged.
- [ ] Check that `samples/` contains only the three synthetic files and that no output workbook was left behind.
- [ ] Confirm that `LICENSE` and the license sections in both README files are present and current.

## Known limitations / future work

- No batch processing.
- No release history, auto-update, or installer.
- The confirmation window is built with Tk; native screen-reader semantics are limited to what Tk exposes on Windows.
- Changing the duplicate-name locator text is not localized (the locator is appended to the contestant name itself).
- A future version could add GitHub Actions for tests and prebuilt releases.
