from __future__ import annotations

from pathlib import Path

from scorecal import i18n
from scorecal.i18n import format_message, msg, save_ui_language, load_ui_language, tr


def test_bilingual_messages_and_list_formatting() -> None:
    message = msg("warn.unassigned_numeric", names=["业务量", "年龄"])
    assert format_message(message, "zh") == "发现未作为评委评分的数值列：业务量、年龄。请确认是否纳入。"
    assert format_message(message, "en") == "Numeric columns not used as judge scores: 业务量, 年龄. Check whether they should be included."
    assert "最低分" in tr("error.bounds_order", "zh")
    assert "Minimum" in tr("error.bounds_order", "en")
    assert tr("layout.wide", "zh") != tr("layout.wide", "en")


def test_all_used_translation_keys_exist() -> None:
    # A cheap smoke check for accidental missing keys when UI code is edited.
    for key in (
        "app.title",
        "app.heading",
        "action.start",
        "label.min",
        "label.max",
        "label.ui_language",
        "label.output_language",
        "role.title",
        "missing.title",
    ):
        assert i18n._T[key][0] and i18n._T[key][1]
    assert tr("app.title", "en", version="1.0").startswith("Score Balancer")


def test_ui_language_setting_roundtrip(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "settings.json"
    monkeypatch.setattr(i18n, "settings_path", lambda: path)
    save_ui_language("en")
    assert load_ui_language() == "en"
    save_ui_language("zh")
    assert load_ui_language() == "zh"
    path.write_text("{not json", encoding="utf-8")
    assert load_ui_language() in ("zh", "en")


def test_system_language_default_is_supported() -> None:
    assert i18n.detect_system_language() in ("zh", "en")
