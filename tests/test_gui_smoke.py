from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path

import pytest
from openpyxl import Workbook

from scorecal import gui
from scorecal.gui import MissingDialog, RoleEditorDialog, ScoreBalancerApp


@pytest.fixture(autouse=True)
def stable_language(monkeypatch):
    monkeypatch.setattr(gui, "load_ui_language", lambda: "zh")
    monkeypatch.setattr(gui, "save_ui_language", lambda language: None)


def _write(path: Path, rows: list[list]) -> None:
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    wb.save(path)
    wb.close()


def _clean_rows() -> list[list]:
    return [
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["李四", 92, 94, 90],
        ["王五", 78, 82, 75],
    ]


def _make_app(path: Path) -> ScoreBalancerApp:
    app: ScoreBalancerApp | None = None
    last_error: tk.TclError | None = None
    for attempt in range(3):
        try:
            app = ScoreBalancerApp(str(path))
            break
        except tk.TclError as exc:  # Tk resource loading can be briefly unavailable
            last_error = exc
            if attempt < 2:
                time.sleep(0.2)
    if app is None:
        pytest.skip(f"Tk is unavailable: {last_error}")
    app._start_new(str(path))
    app.root.update_idletasks()
    return app


def _close(app: ScoreBalancerApp) -> None:
    try:
        app.root.destroy()
    except Exception:
        pass


def test_clean_file_always_opens_preview_then_processes_on_start(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "clean.xlsx"
    _write(path, _clean_rows())
    opened: list[Path] = []
    monkeypatch.setattr(gui, "_open_path", opened.append)
    app = _make_app(path)
    try:
        # Even a high-confidence table must enter the preview/settings window.
        assert app._preview_visible
        assert app.candidates
        assert not opened
        assert app._min_var.get() == "0"
        assert app._max_var.get() == "100"
        assert "需确认" not in app._candidate_var.get()
        assert "可自动判断" not in app._candidate_var.get()

        app._start_balance()
        app.root.update_idletasks()
        assert opened and opened[0].exists()
        assert opened[0].name == "clean_均衡结果.xlsx"
    finally:
        _close(app)


def test_preview_flow_roles_and_refresh(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "ambiguous.xlsx"
    _write(path, [
        ["姓名", "评委1", "评委2", "评委3", "业务量"],
        ["张三", 88, 90, 85, 12],
        ["李四", 92, 94, 90, 8],
        ["王五", 78, 82, 75, 15],
    ])
    errors: list[str] = []
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *a, **k: errors.append(str(a)))
    monkeypatch.setattr(gui, "_open_path", lambda path: None)

    app = _make_app(path)
    try:
        assert errors == []
        assert app._preview_visible
        assert app._tree is not None
        assert len(app._tree.get_children()) == 3
        assert app.candidates[0].wide is not None
        assert app._role_button is not None
        assert str(app._role_button["state"]) == "normal"
        assert "业务量" in app._summary_var.get()

        selected: list = []
        dialog = RoleEditorDialog(
            app.root,
            app.analysis.sheets,  # type: ignore[union-attr]
            app.candidates[0],
            on_save=selected.append,
            language=app.ui_language,
        )
        app.root.update_idletasks()
        wanted = ["评委1", "评委2", "评委3"]
        for col in app.candidates[0].wide.columns:
            dialog._judge_vars[col.index].set(col.header in wanted)
        dialog._apply()
        app.root.update_idletasks()
        assert errors == []
        assert selected
        app._on_roles_edited(selected[0])
        assert app.candidates[0].judges == wanted
        assert app.candidates[0].missing_cells() == []
        assert app.candidates[0].wide is not None
        assert app.candidates[0].wide.columns[-1].suggested_role == "ignore"
        assert "没有发现空评分" in app._summary_var.get()
    finally:
        _close(app)


def test_missing_dialog_returns_whole_exclusions(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "missing.xlsx"
    _write(path, [
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["李四", 92, "缺席", 90],
        ["王五", 78, 82, 75],
    ])
    errors: list[str] = []
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *a, **k: errors.append(str(a)))
    monkeypatch.setattr(gui, "_open_path", lambda path: None)
    app = _make_app(path)
    try:
        assert errors == []
        assert app._preview_visible
        c = app.candidates[0]
        assert c.missing_cells()
        results: list[tuple[set[int], set[int]]] = []
        dialog = MissingDialog(
            app.root,
            c,
            on_confirm=lambda a, b: results.append((a, b)),
            language=app.ui_language,
        )
        app.root.update_idletasks()
        # Defaults select the affected contestant, resolving the one missing cell.
        assert dialog._c_vars[1].get() is True
        dialog._confirm()
        app.root.update_idletasks()
        assert results == [({1}, set())]
    finally:
        _close(app)


def test_missing_dialog_only_judge_selection_also_resolves(tmp_path: Path) -> None:
    path = tmp_path / "missing2.xlsx"
    _write(path, [
        ["姓名", "评委1", "评委2", "评委3"],
        ["张三", 88, 90, 85],
        ["李四", 92, "缺席", 90],
        ["王五", 78, 82, 75],
    ])
    app = _make_app(path)
    try:
        c = app.candidates[0]
        results: list[tuple[set[int], set[int]]] = []
        dialog = MissingDialog(
            app.root,
            c,
            on_confirm=lambda a, b: results.append((a, b)),
            language=app.ui_language,
        )
        app.root.update_idletasks()
        dialog._c_vars[1].set(False)
        dialog._j_vars[1].set(True)
        dialog._confirm()
        app.root.update_idletasks()
        assert results == [(set(), {1})]
    finally:
        _close(app)


def test_ui_language_switch_updates_window_and_syncs_output(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "clean.xlsx"
    _write(path, _clean_rows())
    saved: list[str] = []
    monkeypatch.setattr(gui, "save_ui_language", saved.append)
    monkeypatch.setattr(gui, "_open_path", lambda path: None)
    app = _make_app(path)
    try:
        assert app.ui_language == "zh"
        assert app.output_language == "zh"
        app._ui_lang_combo.current(1)
        app._on_ui_language_selected()
        app.root.update_idletasks()
        assert app.ui_language == "en"
        assert saved == ["en"]
        assert "Confirm Score Sheet" in app.root.title()
        assert app._candidate_var.get().startswith("Option 1:")
        assert app._start_button is not None
        assert app._start_button["text"] == "Balance Scores"
        assert app._min_var.get() == "0" and app._max_var.get() == "100"
        # No manual output override was made, so output language follows the UI.
        assert app.output_language == "en"
        assert app._output_lang_combo is not None
        assert app._output_lang_combo.current() == 1
    finally:
        _close(app)


def test_manual_output_language_survives_ui_language_switch(tmp_path: Path) -> None:
    path = tmp_path / "clean.xlsx"
    _write(path, _clean_rows())
    app = _make_app(path)
    try:
        assert app.ui_language == "zh"
        # Explicitly pick Chinese output (same value, but now a manual choice).
        assert app._output_lang_combo is not None
        app._output_lang_combo.current(0)
        app._on_output_language_selected()
        assert app._output_language_manual is True
        app._ui_lang_combo.current(1)
        app._on_ui_language_selected()
        app.root.update_idletasks()
        assert app.ui_language == "en"
        assert app.output_language == "zh"
        assert app._output_lang_combo is not None
        assert app._output_lang_combo.current() == 0
        # One startup defaults output language to the UI language.
        state = app._output_language_manual
        assert state is True
    finally:
        _close(app)


def test_invalid_bound_is_blocked_inline_then_can_be_fixed(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "clean.xlsx"
    _write(path, _clean_rows())
    opened: list[Path] = []
    monkeypatch.setattr(gui, "_open_path", opened.append)
    app = _make_app(path)
    try:
        # The lowest participating raw score is 75.
        app._min_var.set("90")
        app._start_balance()
        app.root.update_idletasks()
        assert not opened
        assert "75" in app._error_var.get()
        assert "最低分" in app._error_var.get()
        assert app._preview_visible

        app._min_var.set("0")
        app._max_var.set("100")
        app._start_balance()
        app.root.update_idletasks()
        assert opened and opened[0].exists()
    finally:
        _close(app)


def test_non_numeric_and_reversed_bounds_are_blocked(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "clean.xlsx"
    _write(path, _clean_rows())
    opened: list[Path] = []
    monkeypatch.setattr(gui, "_open_path", opened.append)
    app = _make_app(path)
    try:
        app._max_var.set("abc")
        app._start_balance()
        assert "满分" in app._error_var.get()
        assert not opened

        app._min_var.set("100")
        app._max_var.set("90")
        app._start_balance()
        assert app._error_message is not None
        assert app._error_message.key == "error.bounds_order"
        assert not opened
    finally:
        _close(app)
