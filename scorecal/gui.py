from __future__ import annotations

import logging
import os
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Callable

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .balancer import CalibrationError
from .detect import rebuild_wide_candidate
from .i18n import (
    Message,
    format_message,
    load_ui_language,
    msg,
    save_ui_language,
    tr,
)
from .models import SheetData, TableCandidate, WideContext
from .readers import WorkbookReadError
from .service import Analysis, analyze_file, finalize
from .util import col_letter, to_number


LOGGER = logging.getLogger("scorecal")
_FONT_UI = "Microsoft YaHei UI"
_LANGUAGE_LABELS = ["中文", "English"]
_LANGUAGE_CODES = ["zh", "en"]
_ROLE_NOTE_KEYS = {
    "已作为姓名列": "role.note.name",
    "已作为评委列": "role.note.judge",
    "被识别为汇总、编号或元数据": "role.note.summary",
    "可能是干扰列": "role.note.distractor",
    "未参与本次计算": "role.note.not_used",
}


def _ensure_logging() -> Path:
    if LOGGER.handlers:
        return LOGGER.handlers[0].baseFilename  # type: ignore[return-value]
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    log_dir = Path(base) / "ScoreBalancer"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        log_dir = Path(tempfile.gettempdir())
    log_path = log_dir / "scorecal.log"
    try:
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
        LOGGER.addHandler(handler)
        LOGGER.setLevel(logging.INFO)
    except OSError:
        LOGGER.addHandler(logging.NullHandler())
    return log_path


def _open_path(path: Path) -> None:
    """Open a generated workbook with the user's default application."""
    # Internal automation switch; normal users always get the automatic open.
    if os.environ.get("SCORECAL_NO_OPEN") == "1":
        return
    if hasattr(os, "startfile"):
        os.startfile(str(path))  # type: ignore[attr-defined]
        return
    import webbrowser

    webbrowser.open(path.as_uri())


def _raw_value(value: float | None) -> str:
    if value is None:
        return "—"
    if float(value).is_integer():
        return str(int(value))
    return format(value, ".6g")


def _number_text(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6g}"


def _candidate_label(index: int, candidate: TableCandidate, language: str) -> str:
    layout = tr(f"layout.{candidate.layout}", language)
    return tr(
        "candidate.option",
        language,
        number=index + 1,
        sheet=candidate.sheet,
        layout=layout,
    )


def _missing_text(candidate: TableCandidate, language: str, limit: int = 8) -> str:
    cells = candidate.missing_cells()
    sep = tr("summary.cell_sep", language)
    parts = [
        f"{candidate.contestants[i]} × {candidate.judges[j]}"
        for i, j in cells[:limit]
    ]
    text = sep.join(parts)
    if len(cells) > limit:
        text += tr("summary.missing_more", language, count=len(cells))
    return text


def _role_note_text(note: str, language: str) -> str:
    key = _ROLE_NOTE_KEYS.get(note)
    return tr(key, language) if key else note


class ScrollableFrame(ttk.Frame):
    """A compact vertical-scrolling container for checkbox lists."""

    def __init__(self, parent, *, height: int = 200):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, height=height, highlightthickness=0, borderwidth=0)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<MouseWheel>", self._on_wheel, add="+")
        self.inner.bind("<MouseWheel>", self._on_wheel, add="+")

    def bind_child(self, widget: tk.Misc) -> None:
        """Bind wheel events on descendants without a global bind_all hook."""
        widget.bind("<MouseWheel>", self._on_wheel, add="+")

    def _on_inner(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_wheel(self, event) -> str:
        self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"


class RoleEditorDialog(tk.Toplevel):
    """Let the user choose the name column and judge columns for a wide table."""

    def __init__(
        self,
        parent: tk.Misc,
        sheets: list[SheetData],
        candidate: TableCandidate,
        on_save: Callable[[TableCandidate], None],
        language: str,
    ):
        super().__init__(parent)
        self.parent = parent
        self.sheets = sheets
        self.candidate = candidate
        self.language = language
        self.context: WideContext = candidate.wide  # type: ignore[assignment]
        self.on_save = on_save
        self.title(tr("role.title", language))
        self.resizable(True, True)
        self.minsize(620, 520)
        self.transient(parent)
        self.grab_set()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        ttk.Label(
            self,
            text=tr("role.heading", language),
            style="Section.TLabel",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 8))

        top = ttk.Frame(self)
        top.grid(row=1, column=0, sticky="ew", padx=18)
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text=tr("role.name_column", language)).grid(row=0, column=0, sticky="w")
        self._columns = list(self.context.columns)
        self._label_to_col = {
            f"{col_letter(c.index)}  ·  {c.header}": c.index for c in self._columns
        }
        self._col_to_label = {v: k for k, v in self._label_to_col.items()}
        self.name_var = tk.StringVar()
        self.name_combo = ttk.Combobox(
            top,
            state="readonly",
            textvariable=self.name_var,
            values=list(self._label_to_col),
            width=58,
        )
        self.name_combo.grid(row=0, column=1, sticky="ew")
        self.name_combo.set(self._col_to_label[self.context.name_col])
        self.name_combo.bind("<<ComboboxSelected>>", self._on_name_changed)

        list_wrap = ttk.LabelFrame(
            self,
            text=tr("role.judges_frame", language),
            padding=(10, 8),
        )
        list_wrap.grid(row=2, column=0, sticky="nsew", padx=18, pady=12)
        list_wrap.columnconfigure(0, weight=1)
        list_wrap.rowconfigure(0, weight=1)
        self.scroll = ScrollableFrame(list_wrap, height=320)
        self.scroll.grid(row=0, column=0, sticky="nsew")
        self._judge_vars: dict[int, tk.BooleanVar] = {}
        self._checkbuttons: dict[int, ttk.Checkbutton] = {}
        for i, col in enumerate(self._columns):
            var = tk.BooleanVar(value=col.index in self.context.judge_cols)
            text = f"{col_letter(col.index)}  ·  {col.header}"
            note = _role_note_text(col.note, language)
            if note:
                text += f"    ({note})"
            cb = ttk.Checkbutton(self.scroll.inner, text=text, variable=var)
            cb.grid(row=i, column=0, sticky="w", padx=4, pady=3)
            self.scroll.bind_child(cb)
            self._judge_vars[col.index] = var
            self._checkbuttons[col.index] = cb
            if col.index == self.context.name_col:
                cb.state(["disabled"])
                var.set(False)

        ttk.Label(
            self,
            text=tr("role.note", language),
            style="Hint.TLabel",
        ).grid(row=3, column=0, sticky="w", padx=18)

        buttons = ttk.Frame(self)
        buttons.grid(row=4, column=0, sticky="ew", padx=18, pady=(8, 16))
        buttons.columnconfigure(0, weight=1)
        ttk.Button(buttons, text=tr("action.cancel", language), command=self.destroy).grid(
            row=0, column=1, padx=(0, 8)
        )
        ttk.Button(
            buttons,
            text=tr("action.use_columns", language),
            style="Accent.TButton",
            command=self._apply,
        ).grid(row=0, column=2)
        self.bind("<Escape>", lambda _e: self.destroy())

    def _on_name_changed(self, _event=None) -> None:
        new_col = self._label_to_col.get(self.name_var.get())
        if new_col is None:
            return
        for col in self._columns:
            cb = self._checkbuttons[col.index]
            if col.index == new_col:
                cb.state(["disabled"])
                self._judge_vars[col.index].set(False)
            else:
                cb.state(["!disabled"])
        self.update_idletasks()

    def _apply(self) -> None:
        name_col = self._label_to_col.get(self.name_var.get())
        if name_col is None:
            messagebox.showerror(
                tr("role.invalid_title", self.language),
                tr("role.name_required", self.language),
                parent=self,
            )
            return
        judge_cols = [
            col.index
            for col in self._columns
            if self._judge_vars[col.index].get() and col.index != name_col
        ]
        if len(judge_cols) < 2:
            messagebox.showerror(
                tr("role.not_enough_judges_title", self.language),
                tr("role.not_enough_judges", self.language),
                parent=self,
            )
            return
        try:
            new_candidate = rebuild_wide_candidate(
                self.sheets, self.context, name_col, judge_cols, title=self.candidate.title
            )
        except ValueError as exc:
            messagebox.showerror(
                tr("role.invalid_title", self.language),
                str(exc),
                parent=self,
            )
            return
        self.on_save(new_candidate)
        self.destroy()


class MissingDialog(tk.Toplevel):
    """Show missing cells and let the user choose whole contestants/judges."""

    def __init__(
        self,
        parent: tk.Misc,
        candidate: TableCandidate,
        on_confirm: Callable[[set[int], set[int]], None],
        language: str,
    ):
        super().__init__(parent)
        self.parent = parent
        self.candidate = candidate
        self.on_confirm = on_confirm
        self.language = language
        self.title(tr("missing.title", language))
        self.minsize(760, 620)
        self.transient(parent)
        self.grab_set()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        missing = candidate.missing_cells()
        affected_c = sorted({i for i, _ in missing})
        affected_j = sorted({j for _, j in missing})

        ttk.Label(
            self,
            text=tr("missing.heading", language, count=len(missing)),
            style="Section.TLabel",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 4))
        ttk.Label(
            self,
            text=tr("missing.desc", language),
            style="Hint.TLabel",
        ).grid(row=1, column=0, sticky="w", padx=18, pady=(0, 8))

        body = ttk.Frame(self)
        body.grid(row=2, column=0, sticky="nsew", padx=18)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(
            body, text=tr("missing.group_contestants", language), padding=8
        )
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        self.scroll_c = ScrollableFrame(left, height=250)
        self.scroll_c.grid(row=0, column=0, sticky="nsew")
        self._c_vars: dict[int, tk.BooleanVar] = {}
        for row, i in enumerate(affected_c):
            var = tk.BooleanVar(value=True)
            cb = ttk.Checkbutton(
                self.scroll_c.inner,
                text=candidate.contestants[i],
                variable=var,
            )
            cb.grid(row=row, column=0, sticky="w", padx=4, pady=3)
            self.scroll_c.bind_child(cb)
            self._c_vars[i] = var

        right = ttk.LabelFrame(
            body, text=tr("missing.group_judges", language), padding=8
        )
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        self.scroll_j = ScrollableFrame(right, height=250)
        self.scroll_j.grid(row=0, column=0, sticky="nsew")
        self._j_vars: dict[int, tk.BooleanVar] = {}
        for row, j in enumerate(affected_j):
            var = tk.BooleanVar(value=False)
            cb = ttk.Checkbutton(
                self.scroll_j.inner,
                text=candidate.judges[j],
                variable=var,
            )
            cb.grid(row=row, column=0, sticky="w", padx=4, pady=3)
            self.scroll_j.bind_child(cb)
            self._j_vars[j] = var

        pair_wrap = ttk.LabelFrame(self, text=tr("missing.positions", language), padding=8)
        pair_wrap.grid(row=3, column=0, sticky="ew", padx=18, pady=(12, 4))
        pair_wrap.columnconfigure(0, weight=1)
        self._pairs = ttk.Treeview(
            pair_wrap,
            columns=("contestant", "judge"),
            show="headings",
            height=min(6, max(2, len(missing))),
        )
        self._pairs.heading("contestant", text=tr("missing.contestant", language))
        self._pairs.heading("judge", text=tr("missing.judge", language))
        self._pairs.column("contestant", width=240, anchor="w")
        self._pairs.column("judge", width=260, anchor="w")
        self._pairs.grid(row=0, column=0, sticky="ew")
        sy = ttk.Scrollbar(pair_wrap, orient="vertical", command=self._pairs.yview)
        sy.grid(row=0, column=1, sticky="ns")
        self._pairs.configure(yscrollcommand=sy.set)
        for i, j in missing:
            self._pairs.insert("", "end", values=(candidate.contestants[i], candidate.judges[j]))

        ttk.Label(
            self,
            text=tr("missing.default_note", language),
            style="Hint.TLabel",
            wraplength=710,
        ).grid(row=4, column=0, sticky="w", padx=18)

        buttons = ttk.Frame(self)
        buttons.grid(row=5, column=0, sticky="ew", padx=18, pady=(12, 16))
        buttons.columnconfigure(0, weight=1)
        ttk.Button(buttons, text=tr("action.back", language), command=self.destroy).grid(
            row=0, column=1, padx=(0, 8)
        )
        ttk.Button(
            buttons,
            text=tr("action.confirm_balance", language),
            style="Accent.TButton",
            command=self._confirm,
        ).grid(row=0, column=2)
        self.bind("<Escape>", lambda _e: self.destroy())

    def _confirm(self) -> None:
        ex_c = {i for i, var in self._c_vars.items() if var.get()}
        ex_j = {j for j, var in self._j_vars.items() if var.get()}
        candidate = self.candidate
        remaining = [
            (i, j)
            for i, row in enumerate(candidate.scores)
            if i not in ex_c
            for j, value in enumerate(row)
            if j not in ex_j and value is None
        ]
        if remaining:
            messagebox.showwarning(
                tr("missing.remaining_title", self.language),
                tr("missing.remaining_body", self.language, count=len(remaining)),
                parent=self,
            )
            return
        kept_c = len(candidate.contestants) - len(ex_c)
        kept_j = len(candidate.judges) - len(ex_j)
        if kept_c < 2:
            messagebox.showwarning(
                tr("missing.contestants_title", self.language),
                tr("missing.contestants_body", self.language),
                parent=self,
            )
            return
        if kept_j < 2:
            messagebox.showwarning(
                tr("missing.judges_title", self.language),
                tr("missing.judges_body", self.language),
                parent=self,
            )
            return
        self.destroy()
        self.on_confirm(ex_c, ex_j)


class ScoreBalancerApp:
    """One-window controller: preview, settings, calibration, and output."""

    def __init__(self, startup_path: str | None = None):
        self.startup_path = startup_path
        self.root = tk.Tk()
        self.root.withdraw()
        self.log_path = _ensure_logging()
        self.ui_language = load_ui_language()
        self.output_language = self.ui_language
        self._output_language_manual = False
        self._configure_style()
        self._set_icon()
        self.root.report_callback_exception = self._tk_callback_error

        self._preview_ui_built = False
        self._preview_visible = False
        self._autostart_scheduled = False
        self.analysis: Analysis | None = None
        self.candidates: list[TableCandidate] = []
        self.current_index = 0
        self._error_message: Message | None = None

        self._candidate_var = tk.StringVar()
        self._summary_var = tk.StringVar()
        self._error_var = tk.StringVar()
        self._min_var = tk.StringVar(value="0")
        self._max_var = tk.StringVar(value="100")

        self._main_frame: ttk.Frame | None = None
        self._candidate_combo: ttk.Combobox | None = None
        self._ui_lang_combo: ttk.Combobox | None = None
        self._output_lang_combo: ttk.Combobox | None = None
        self._min_entry: ttk.Entry | None = None
        self._max_entry: ttk.Entry | None = None
        self._tree: ttk.Treeview | None = None
        self._role_button: ttk.Button | None = None
        self._start_button: ttk.Button | None = None
        self._summary_label: ttk.Label | None = None
        self._error_label: ttk.Label | None = None

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        LOGGER.info("Starting score balancer %s (ui_language=%s)", __version__, self.ui_language)

    def _tr(self, key: str, **params) -> str:
        return tr(key, self.ui_language, **params)

    def _configure_style(self) -> None:
        self.root.configure(background="#F7F9FB")
        try:
            self.root.option_add("*Font", (_FONT_UI, 10))
            self.root.option_add("*TCombobox*Listbox.font", (_FONT_UI, 10))
        except tk.TclError:
            pass
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:
            try:
                style.theme_use("clam")
            except tk.TclError:
                pass
        style.configure("Title.TLabel", font=(_FONT_UI, 17, "bold"), foreground="#1F4E79")
        style.configure("Section.TLabel", font=(_FONT_UI, 10, "bold"), foreground="#1F4E79")
        style.configure("Hint.TLabel", foreground="#5B6770")
        style.configure("Warning.TLabel", foreground="#9C6500")
        style.configure("Good.TLabel", foreground="#2D6A4F")
        style.configure("Accent.TButton", font=(_FONT_UI, 10, "bold"))
        try:
            self.root.tk.call(
                "ttk::style", "configure", "Accent.TButton", "-padding", "{14 7}"
            )
        except tk.TclError:
            pass

    def _set_icon(self) -> None:
        icon = _resource_path("assets", "app.ico")
        if icon and icon.exists():
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

    def _tk_callback_error(self, exc, value, tb) -> None:
        LOGGER.error(
            "Unhandled Tk callback error:\n%s",
            "".join(traceback.format_exception(exc, value, tb)),
        )
        try:
            messagebox.showerror(
                self._tr("error.unexpected_title"),
                self._tr(
                    "error.unexpected_body",
                    error=value,
                    log_path=self.log_path,
                ),
                parent=self.root,
            )
        except tk.TclError:
            pass

    def run(self) -> None:
        self.root.after(0, self._boot)
        self.root.mainloop()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _boot(self) -> None:
        path = self.startup_path
        if not path:
            path = self._ask_file()
        if not path:
            self.root.quit()
            return
        if not self._start_new(path):
            self.root.quit()

    def _ask_file(self) -> str:
        return filedialog.askopenfilename(
            parent=self.root,
            title=self._tr("dialog.open_title"),
            filetypes=[
                (self._tr("dialog.type_all"), "*.xlsx *.xlsm *.xls *.csv"),
                (self._tr("dialog.type_excel"), "*.xlsx *.xlsm *.xls"),
                (self._tr("dialog.type_csv"), "*.csv"),
                (self._tr("dialog.type_any"), "*.*"),
            ],
        )

    def _on_close(self) -> None:
        self.root.quit()

    def _start_new(self, path: str) -> bool:
        try:
            analysis = analyze_file(path)
        except WorkbookReadError as exc:
            messagebox.showerror(
                self._tr("error.read_title"),
                exc.localized(self.ui_language),
                parent=self.root,
            )
            return False
        except Exception as exc:
            LOGGER.error("Unexpected read error for %s\n%s", path, traceback.format_exc())
            messagebox.showerror(
                self._tr("error.read_unexpected_title"),
                self._tr(
                    "error.unexpected_body",
                    error=exc,
                    log_path=self.log_path,
                ),
                parent=self.root,
            )
            return False

        detection = analysis.detection
        if not detection.candidates:
            messagebox.showwarning(
                self._tr("error.no_table_title"),
                self._tr("error.no_table_body"),
                parent=self.root,
            )
            return False

        self.analysis = analysis
        self.candidates = list(detection.candidates)
        self.current_index = 0
        self._min_var.set("0")
        self._max_var.set("100")
        self._error_message = None
        self._error_var.set("")
        if not self._preview_ui_built:
            self._build_preview_ui()
        self._set_candidate_list()
        self._refresh_preview()
        self._show_preview_window()
        return True

    def _show_preview_window(self) -> None:
        self._preview_visible = True
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass
        # Headless QA hook for the packaged executable; has no effect in normal use.
        if os.environ.get("SCORECAL_AUTOSTART") == "1" and not self._autostart_scheduled:
            self._autostart_scheduled = True
            self.root.after(250, self._start_balance)

    def _build_preview_ui(self) -> None:
        self._preview_ui_built = True
        self.root.title(self._tr("app.title", version=__version__))
        if not self._preview_visible:
            width, height = 1180, 790
            try:
                sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
                width = min(width, max(920, sw - 80))
                height = min(height, max(620, sh - 110))
                self.root.geometry(
                    f"{width}x{height}+{max(0, (sw - width) // 2)}+{max(0, (sh - height) // 2)}"
                )
                self.root.minsize(900, 620)
            except tk.TclError:
                pass

        main = ttk.Frame(self.root, padding=(18, 14, 18, 12))
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(4, weight=1)
        self._main_frame = main

        ttk.Label(main, text=self._tr("app.heading"), style="Title.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        self._candidate_combo = ttk.Combobox(
            main,
            state="readonly",
            textvariable=self._candidate_var,
            width=100,
        )
        self._candidate_combo.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self._candidate_combo.bind("<<ComboboxSelected>>", self._on_candidate_selected)

        settings = ttk.Frame(main)
        settings.grid(row=2, column=0, sticky="w", pady=(0, 4))
        column = 0
        ttk.Label(settings, text=self._tr("label.min")).grid(
            row=0, column=column, sticky="w", padx=(0, 5)
        )
        column += 1
        self._min_entry = ttk.Entry(settings, textvariable=self._min_var, width=9)
        self._min_entry.grid(row=0, column=column, sticky="w")
        self._min_entry.bind("<KeyRelease>", self._on_bounds_edited)
        column += 1
        ttk.Label(settings, text=self._tr("label.max")).grid(
            row=0, column=column, sticky="w", padx=(18, 5)
        )
        column += 1
        self._max_entry = ttk.Entry(settings, textvariable=self._max_var, width=9)
        self._max_entry.grid(row=0, column=column, sticky="w")
        self._max_entry.bind("<KeyRelease>", self._on_bounds_edited)
        column += 1
        ttk.Label(settings, text=self._tr("label.ui_language")).grid(
            row=0, column=column, sticky="w", padx=(24, 5)
        )
        column += 1
        self._ui_lang_combo = ttk.Combobox(
            settings,
            state="readonly",
            values=_LANGUAGE_LABELS,
            width=9,
        )
        self._ui_lang_combo.current(_LANGUAGE_CODES.index(self.ui_language))
        self._ui_lang_combo.grid(row=0, column=column, sticky="w")
        self._ui_lang_combo.bind("<<ComboboxSelected>>", self._on_ui_language_selected)
        column += 1
        ttk.Label(settings, text=self._tr("label.output_language")).grid(
            row=0, column=column, sticky="w", padx=(18, 5)
        )
        column += 1
        self._output_lang_combo = ttk.Combobox(
            settings,
            state="readonly",
            values=_LANGUAGE_LABELS,
            width=9,
        )
        self._output_lang_combo.current(_LANGUAGE_CODES.index(self.output_language))
        self._output_lang_combo.grid(row=0, column=column, sticky="w")
        self._output_lang_combo.bind("<<ComboboxSelected>>", self._on_output_language_selected)

        self._error_label = ttk.Label(
            main,
            textvariable=self._error_var,
            style="Warning.TLabel",
            wraplength=980,
            justify="left",
        )
        self._error_label.grid(row=3, column=0, sticky="w", pady=(2, 4))

        table_wrap = ttk.Frame(main)
        table_wrap.grid(row=4, column=0, sticky="nsew")
        table_wrap.columnconfigure(0, weight=1)
        table_wrap.rowconfigure(0, weight=1)
        self._tree = ttk.Treeview(
            table_wrap,
            columns=(),
            show="headings",
            selectmode="browse",
            height=12,
        )
        self._tree.grid(row=0, column=0, sticky="nsew")
        sy = ttk.Scrollbar(table_wrap, orient="vertical", command=self._tree.yview)
        sy.grid(row=0, column=1, sticky="ns")
        sx = ttk.Scrollbar(table_wrap, orient="horizontal", command=self._tree.xview)
        sx.grid(row=1, column=0, sticky="ew")
        self._tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self._tree.tag_configure("missing", background="#FFF4CE")
        self._tree.tag_configure("even", background="#F7FBFE")

        info = ttk.Frame(main)
        info.grid(row=5, column=0, sticky="ew", pady=(8, 8))
        info.columnconfigure(0, weight=1)
        self._summary_label = ttk.Label(
            info,
            textvariable=self._summary_var,
            style="Hint.TLabel",
            justify="left",
            wraplength=900,
        )
        self._summary_label.grid(row=0, column=0, sticky="w")
        self._role_button = ttk.Button(
            info, text=self._tr("action.adjust_columns"), command=self._open_role_editor
        )
        self._role_button.grid(row=0, column=1, sticky="e", padx=(10, 0))

        footer = ttk.Frame(main)
        footer.grid(row=6, column=0, sticky="ew", pady=(4, 0))
        footer.columnconfigure(0, weight=1)
        ttk.Button(
            footer, text=self._tr("action.choose_another"), command=self._choose_another
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(
            footer, text=self._tr("action.cancel"), command=self._on_close
        ).grid(row=0, column=1, padx=(0, 8))
        self._start_button = ttk.Button(
            footer,
            text=self._tr("action.start"),
            style="Accent.TButton",
            command=self._start_balance,
        )
        self._start_button.grid(row=0, column=2)
        self.root.bind("<Configure>", self._on_resize)
        self.root.bind("<Escape>", lambda _e: self._on_close())

    def _destroy_preview_ui(self) -> None:
        if self._main_frame is not None:
            self._main_frame.destroy()
        self._main_frame = None
        self._candidate_combo = None
        self._ui_lang_combo = None
        self._output_lang_combo = None
        self._min_entry = None
        self._max_entry = None
        self._tree = None
        self._role_button = None
        self._start_button = None
        self._summary_label = None
        self._error_label = None
        self._preview_ui_built = False

    def _on_resize(self, event) -> None:
        if event.widget is self.root:
            try:
                wrap = max(500, event.width - 70)
                if self._summary_label is not None:
                    self._summary_label.configure(wraplength=wrap)
                if self._error_label is not None:
                    self._error_label.configure(wraplength=wrap)
            except tk.TclError:
                pass

    def _set_candidate_list(self) -> None:
        if self._candidate_combo is None:
            return
        labels = [
            _candidate_label(i, c, self.ui_language)
            for i, c in enumerate(self.candidates)
        ]
        self._candidate_combo.configure(values=labels)
        if labels:
            self._candidate_combo.current(self.current_index)
            self._candidate_var.set(labels[self.current_index])

    def _on_candidate_selected(self, _event=None) -> None:
        if self._candidate_combo is None:
            return
        idx = self._candidate_combo.current()
        if idx < 0 or idx >= len(self.candidates):
            return
        self.current_index = idx
        self._clear_error()
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        if self._tree is None or not self.candidates or self.analysis is None:
            return
        c = self.candidates[self.current_index]
        cols = ["__contestant"] + [f"j{i}" for i in range(len(c.judges))]
        self._tree.configure(columns=cols)
        self._tree.heading("__contestant", text=self._tr("table.contestant"))
        self._tree.column("__contestant", width=220, minwidth=120, anchor="w", stretch=False)
        for i, judge in enumerate(c.judges):
            cid = f"j{i}"
            self._tree.heading(cid, text=judge)
            self._tree.column(
                cid,
                width=max(86, min(170, 14 * len(judge) + 26)),
                minwidth=66,
                anchor="center",
                stretch=False,
            )
        for iid in self._tree.get_children():
            self._tree.delete(iid)
        for i, (name, row) in enumerate(zip(c.contestants, c.scores)):
            values = [name] + [_raw_value(v) for v in row]
            tags: list[str] = []
            if any(v is None for v in row):
                tags.append("missing")
            elif i % 2 == 1:
                tags.append("even")
            self._tree.insert("", "end", values=values, tags=tuple(tags))

        missing = c.missing_cells()
        parts = [
            self._tr(
                "summary.counts",
                contestants=len(c.contestants),
                judges=len(c.judges),
            )
        ]
        if missing:
            parts.append(
                self._tr(
                    "summary.missing_cells",
                    count=len(missing),
                    cells=_missing_text(c, self.ui_language),
                )
            )
        else:
            parts.append(self._tr("summary.no_missing"))
        # Missing-score warnings are represented once, in the summary above.
        others = [
            w
            for w in c.warnings
            if w.key not in ("warn.missing_scores", "warn.missing_records")
        ]
        parts.extend(format_message(w, self.ui_language) for w in others)
        self._summary_var.set(" ".join(parts))
        style = "Warning.TLabel" if missing or others else "Good.TLabel"
        if self._summary_label is not None:
            self._summary_label.configure(style=style)
        if self._role_button is not None:
            self._role_button.configure(state=("normal" if c.wide is not None else "disabled"))

    def _open_role_editor(self) -> None:
        c = self.candidates[self.current_index]
        if c.wide is None or self.analysis is None:
            return
        RoleEditorDialog(
            self.root,
            self.analysis.sheets,
            c,
            on_save=self._on_roles_edited,
            language=self.ui_language,
        )

    def _on_roles_edited(self, new_candidate: TableCandidate) -> None:
        if not self.candidates:
            return
        self.candidates[self.current_index] = new_candidate
        self._set_candidate_list()
        self._refresh_preview()

    def _on_bounds_edited(self, _event=None) -> None:
        self._clear_error()

    def _set_error(self, message: Message) -> None:
        self._error_message = message
        self._error_var.set(format_message(message, self.ui_language))

    def _clear_error(self) -> None:
        self._error_message = None
        self._error_var.set("")

    def _parse_bounds(self) -> tuple[float, float] | None:
        lower = to_number(self._min_var.get())
        if lower is None:
            self._set_error(
                msg(
                    "error.bounds_not_number",
                    field=self._tr("label.min"),
                )
            )
            return None
        upper = to_number(self._max_var.get())
        if upper is None:
            self._set_error(
                msg(
                    "error.bounds_not_number",
                    field=self._tr("label.max"),
                )
            )
            return None
        if lower >= upper:
            self._set_error(msg("error.bounds_order"))
            return None
        return float(lower), float(upper)

    def _start_balance(self) -> None:
        if not self.candidates:
            return
        self._clear_error()
        if self._parse_bounds() is None:
            return
        c = self.candidates[self.current_index]
        if c.missing_cells():
            MissingDialog(
                self.root,
                c,
                on_confirm=self._compute_with,
                language=self.ui_language,
            )
        else:
            self._compute_with(set(), set())

    def _compute_with(self, ex_c: set[int], ex_j: set[int]) -> None:
        if self.analysis is None:
            return
        bounds = self._parse_bounds()
        if bounds is None:
            return
        lower, upper = bounds
        c = self.candidates[self.current_index]
        self.root.configure(cursor="watch")
        self.root.update_idletasks()
        try:
            final = finalize(
                self.analysis,
                c,
                ex_c,
                ex_j,
                score_min=lower,
                score_max=upper,
                output_language=self.output_language,
            )
        except CalibrationError as exc:
            self._set_error(exc.message)
            return
        except Exception as exc:
            LOGGER.error("Unexpected finalize error\n%s", traceback.format_exc())
            messagebox.showerror(
                self._tr("error.compute_title"),
                self._tr(
                    "error.unexpected_body",
                    error=exc,
                    log_path=self.log_path,
                ),
                parent=self.root,
            )
            return
        finally:
            try:
                self.root.configure(cursor="")
            except tk.TclError:
                pass
        LOGGER.info("Processed %s -> %s", self.analysis.source_path, final.output_path)
        self._open_and_quit(final.output_path)

    def _open_and_quit(self, output: Path) -> None:
        opened = True
        try:
            _open_path(output)
        except Exception:
            opened = False
            LOGGER.warning("Could not open result automatically: %s", traceback.format_exc())
        if not opened:
            messagebox.showinfo(
                self._tr("error.open_failed_title"),
                self._tr("error.open_failed_body", path=output),
                parent=self.root,
            )
        self.root.quit()

    def _choose_another(self) -> None:
        path = self._ask_file()
        if not path:
            return
        self._start_new(path)

    def _on_ui_language_selected(self, _event=None) -> None:
        if self._ui_lang_combo is None:
            return
        index = self._ui_lang_combo.current()
        if index < 0:
            return
        new_language = _LANGUAGE_CODES[index]
        if new_language == self.ui_language:
            return
        self.ui_language = new_language
        save_ui_language(new_language)
        if not self._output_language_manual:
            self.output_language = new_language
        self._destroy_preview_ui()
        self._build_preview_ui()
        if self._error_message is not None:
            self._error_var.set(format_message(self._error_message, self.ui_language))
        self._set_candidate_list()
        self._refresh_preview()

    def _on_output_language_selected(self, _event=None) -> None:
        if self._output_lang_combo is None:
            return
        index = self._output_lang_combo.current()
        if index < 0:
            return
        self.output_language = _LANGUAGE_CODES[index]
        self._output_language_manual = True


def _resource_path(*parts: str) -> Path | None:
    """Locate a bundled resource both in source runs and in PyInstaller onefile."""
    roots: list[Path] = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        roots.append(Path(bundle))
    roots.append(Path(__file__).resolve().parent.parent)
    for root in roots:
        candidate = root.joinpath(*parts)
        if candidate.exists():
            return candidate
    return None


def launch(startup_path: str | None = None) -> None:
    language = load_ui_language()
    try:
        app = ScoreBalancerApp(startup_path=startup_path)
        app.run()
    except Exception as exc:  # last-resort dialog for a windowed executable
        log_path = _ensure_logging()
        LOGGER.error("Fatal startup error\n%s", traceback.format_exc())
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                tr("error.fatal_title", language),
                tr("error.fatal_body", language, error=exc, log_path=log_path),
                parent=root,
            )
            root.destroy()
        except Exception:
            pass
