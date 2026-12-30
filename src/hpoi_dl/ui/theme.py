"""Visual theme for the hpoi-dl desktop workbench."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QSizePolicy, QTabWidget

APP_STYLESHEET = """
QMainWindow, QWidget#root {
    background-color: #e8edf4;
    color: #1e293b;
}
QWidget#headerBar {
    background-color: #0f2744;
    border-radius: 12px;
}
QLabel#headerTitle {
    color: #f8fafc;
    font-size: 16px;
    font-weight: 700;
}
QLabel#headerSub {
    color: #cbd5e1;
    font-size: 12px;
}
QTabWidget::pane {
    border: none;
    background: transparent;
    top: 0px;
    padding-top: 8px;
}
QTabBar::tab {
    background-color: #dbe3ee;
    color: #475569;
    padding: 9px 14px;
    margin-right: 6px;
    border: 1px solid #d0d9e6;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 500;
    min-height: 18px;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #1d4ed8;
    font-weight: 700;
    border-color: #c7d4e5;
}
QTabBar::tab:hover:!selected {
    background-color: #edf2f8;
    color: #1e293b;
}
QFrame#card {
    background-color: #ffffff;
    border: 1px solid #d7e0ea;
    border-radius: 12px;
}
QLabel#cardTitle {
    font-size: 13px;
    font-weight: 700;
    color: #0f172a;
}
QLabel#fieldLabel {
    color: #475569;
    font-size: 12px;
    font-weight: 600;
}
QLabel#hint {
    color: #64748b;
    font-size: 12px;
}
QLabel#warnHint {
    color: #b45309;
    font-size: 12px;
}
QLineEdit, QPlainTextEdit, QListWidget, QTableWidget, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #ffffff;
    border: 1px solid #c5d0de;
    border-radius: 7px;
    padding: 5px 8px;
    min-height: 22px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 28px;
    padding-right: 8px;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #c5d0de;
    selection-background-color: #dbeafe;
    selection-color: #1e3a8a;
    outline: none;
}
QListWidget {
    padding: 4px;
    outline: none;
}
QListWidget::item {
    padding: 5px 6px;
    border-radius: 6px;
    margin: 1px 0;
}
QListWidget::item:selected {
    background-color: #dbeafe;
    color: #1e3a8a;
}
QListWidget::item:hover:!selected {
    background-color: #f1f5f9;
}
QListWidget::indicator, QTableWidget::indicator, QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #94a3b8;
    background-color: #ffffff;
}
QListWidget::indicator:checked, QTableWidget::indicator:checked, QCheckBox::indicator:checked {
    background-color: #2563eb;
    border-color: #1d4ed8;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #2563eb;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
}
QPlainTextEdit#logView {
    background-color: #f8fafc;
    border: 1px solid #d7e0ea;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
    color: #334155;
    padding: 8px;
}
QPushButton {
    background-color: #ffffff;
    border: 1px solid #c5d0de;
    border-radius: 7px;
    padding: 7px 14px;
    min-height: 18px;
    color: #1e293b;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #e2e8f0;
}
QPushButton:disabled {
    background-color: #f8fafc;
    color: #94a3b8;
    border-color: #e2e8f0;
}
QPushButton#primaryBtn {
    background-color: #2563eb;
    border-color: #2563eb;
    color: #ffffff;
    font-weight: 700;
    padding: 8px 16px;
}
QPushButton#primaryBtn:hover {
    background-color: #1d4ed8;
    border-color: #1d4ed8;
}
QPushButton#primaryBtn:pressed {
    background-color: #1e40af;
}
QPushButton#primaryBtn:disabled {
    background-color: #93c5fd;
    border-color: #93c5fd;
    color: #ffffff;
}
QPushButton#dangerBtn {
    background-color: #ffffff;
    border-color: #fca5a5;
    color: #dc2626;
}
QPushButton#dangerBtn:hover {
    background-color: #fef2f2;
    border-color: #ef4444;
}
QPushButton#dangerBtn:disabled {
    background-color: #f8fafc;
    border-color: #e2e8f0;
    color: #94a3b8;
}
QPushButton#linkBtn {
    border: none;
    background: transparent;
    color: #2563eb;
    padding: 4px 8px;
    font-weight: 600;
}
QPushButton#linkBtn:hover {
    background-color: #eff6ff;
    border-radius: 6px;
}
QCheckBox {
    spacing: 8px;
    color: #334155;
}
QProgressBar {
    border: 1px solid #d7e0ea;
    border-radius: 7px;
    background-color: #eef2f7;
    text-align: center;
    min-height: 20px;
    font-size: 11px;
    color: #0f172a;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 6px;
}
QSplitter::handle {
    background-color: #d7e0ea;
    width: 8px;
    margin: 4px 2px;
    border-radius: 3px;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #c5d0de;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #94a3b8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #c5d0de;
    border-radius: 4px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0;
}
QHeaderView::section {
    background-color: #f8fafc;
    color: #334155;
    padding: 7px 8px;
    border: none;
    border-bottom: 1px solid #d7e0ea;
    font-weight: 700;
}
QTableWidget {
    gridline-color: #e2e8f0;
    alternate-background-color: #f8fafc;
}
QTableWidget::item {
    padding: 4px;
}
QToolTip {
    background-color: #0f172a;
    color: #f8fafc;
    border: none;
    padding: 6px 8px;
}
"""


def ui_font(point_size: int = 10) -> QFont:
    families = set(QFontDatabase.families())
    for name in (
        "Microsoft YaHei UI",
        "Microsoft YaHei",
        "PingFang SC",
        "Noto Sans CJK SC",
        "WenQuanYi Micro Hei",
        "Source Han Sans SC",
    ):
        if name in families:
            font = QFont(name, point_size)
            font.setStyleHint(QFont.StyleHint.SansSerif)
            return font
    font = QFont()
    font.setPointSize(point_size)
    return font


def apply_app_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(ui_font(10))
    app.setStyleSheet(APP_STYLESHEET)


def field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("fieldLabel")
    label.setMinimumWidth(112)
    label.setWordWrap(False)
    return label


def wrapping_label(text: str, *, object_name: str = "hint") -> QLabel:
    label = QLabel(text)
    label.setObjectName(object_name)
    label.setWordWrap(True)
    return label


def fit_combo(combo: QComboBox, min_chars: int = 16) -> QComboBox:
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(min_chars)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return combo


def expand_checkbox(box: QCheckBox) -> QCheckBox:
    box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    box.setToolTip(box.text())
    return box


def enable_tab_scroll(tab_widget: QTabWidget) -> None:
    tab_bar = tab_widget.tabBar()
    tab_bar.setExpanding(False)
    tab_bar.setUsesScrollButtons(True)
    tab_bar.setElideMode(Qt.TextElideMode.ElideNone)
    tab_widget.setDocumentMode(False)
    tab_widget.setMovable(False)
