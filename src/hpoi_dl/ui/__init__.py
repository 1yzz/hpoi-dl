"""Shared PySide6 UI helpers and constants for hpoi-dl desktop workbench."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QVBoxLayout

from hpoi_dl.ui.theme import expand_checkbox, field_label, fit_combo, wrapping_label

FORMAT_ITEMS: list[tuple[str, str]] = [
    ("JPG (.jpg)", "jpg"),
    ("PNG (.png)", "png"),
    ("WebP (.webp)", "webp"),
]

RATIO_ITEMS: list[tuple[str, tuple[int, int] | None]] = [
    ("原图比例", None),
    ("1:1（正方形）", (1, 1)),
    ("3:4（竖图）", (3, 4)),
    ("4:3（横图）", (4, 3)),
    ("4:5（竖图）", (4, 5)),
    ("9:16（竖屏）", (9, 16)),
    ("16:9（宽屏）", (16, 9)),
]

FILL_ITEMS: list[tuple[str, str]] = [
    ("纯白背景", "white"),
    ("模糊背景", "blur"),
]

SHORT_SIDE_ITEMS: list[tuple[str, int | str | None]] = [
    ("保持原图", None),
    ("720 px", 720),
    ("1080 px", 1080),
    ("1440 px", 1440),
    ("2160 px", 2160),
    ("自定义", "custom"),
]


def format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def default_output_dir() -> str:
    downloads = Path.home() / "Downloads"
    base = downloads if downloads.is_dir() else Path.home()
    return str(base / "Hpoi")


def select_combo_data(combo: QComboBox, target) -> bool:
    for idx in range(combo.count()):
        if combo.itemData(idx) == target:
            combo.setCurrentIndex(idx)
            return True
    return False


def make_card(title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    outer = QVBoxLayout(card)
    outer.setContentsMargins(16, 14, 16, 14)
    outer.setSpacing(12)

    header = QHBoxLayout()
    header.setContentsMargins(0, 0, 0, 0)
    header.setSpacing(8)
    label = QLabel(title)
    label.setObjectName("cardTitle")
    label.setWordWrap(True)
    header.addWidget(label, stretch=1)
    outer.addLayout(header)
    return card, outer, header


__all__ = [
    "FILL_ITEMS",
    "FORMAT_ITEMS",
    "RATIO_ITEMS",
    "SHORT_SIDE_ITEMS",
    "default_output_dir",
    "expand_checkbox",
    "field_label",
    "fit_combo",
    "format_bytes",
    "make_card",
    "select_combo_data",
    "wrapping_label",
]
