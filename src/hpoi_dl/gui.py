"""PySide6 desktop main window uniting real-photo recognition, Hpoi 1:1 JPG export, templates, and PDD MMS publishing."""

from __future__ import annotations

import sys

from PySide6.QtCore import QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMainWindow, QTabWidget, QVBoxLayout, QWidget

from hpoi_dl import __version__
from hpoi_dl.templates import TemplateStore
from hpoi_dl.ui.batch_tab import BatchExportTab
from hpoi_dl.ui.pdd_tab import PddSessionTab
from hpoi_dl.ui.publish_tab import PublishWorkbenchTab
from hpoi_dl.ui.settings_tab import SettingsTab
from hpoi_dl.ui.template_tab import TemplateTab

_STYLESHEET = """
QMainWindow, QWidget#root {
    background-color: #f5f7fb;
    color: #1e293b;
}
QTabWidget::pane {
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    background-color: #f5f7fb;
    top: -1px;
}
QTabBar::tab {
    background-color: #e2e8f0;
    color: #475569;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    font-weight: 500;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #1d4ed8;
    font-weight: 600;
    border: 1px solid #e2e8f0;
    border-bottom-color: #ffffff;
}
QTabBar::tab:hover:!selected {
    background-color: #edf2f7;
}
QFrame#card {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
}
QLabel#cardTitle {
    font-size: 13px;
    font-weight: 600;
    color: #0f172a;
}
QLabel#hint {
    color: #64748b;
    font-size: 12px;
}
QLabel#warnHint {
    color: #b45309;
    font-size: 12px;
}
QLineEdit, QPlainTextEdit, QListWidget, QTableWidget {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px 7px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}
QListWidget::indicator {
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid #94a3b8;
    background-color: #ffffff;
}
QListWidget::indicator:checked {
    background-color: #2563eb;
    border-color: #1d4ed8;
}
QLineEdit:focus, QPlainTextEdit:focus {
    border-color: #2563eb;
}
QLineEdit:disabled, QPlainTextEdit:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 26px;
}
QPlainTextEdit#logView {
    background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px;
    color: #334155;
}
QPushButton {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 14px;
    color: #1e293b;
    font-weight: 500;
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
    font-weight: 600;
    padding: 7px 18px;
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
    padding: 2px 6px;
}
QPushButton#linkBtn:hover {
    background-color: #eff6ff;
    border-radius: 4px;
}
QProgressBar {
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    background-color: #f1f5f9;
    text-align: center;
    height: 18px;
    font-size: 11px;
    color: #0f172a;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 5px;
}
"""


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"Hpoi 模玩识图与拼多多发品工作台 v{__version__}")
        self.setMinimumSize(960, 680)
        self.resize(1180, 820)

        self._settings = QSettings("hpoi-dl", "hpoi-dl")
        self._template_store = TemplateStore()

        root = QWidget(self)
        root.setObjectName("root")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self._tabs = QTabWidget()
        layout.addWidget(self._tabs, stretch=1)

        self._settings_tab = SettingsTab(self._settings)
        self._pdd_tab = PddSessionTab(self._settings)
        self._template_tab = TemplateTab(self._template_store)
        self._publish_tab = PublishWorkbenchTab(
            self._template_store,
            self._settings_tab,
            self._pdd_tab,
        )
        self._batch_tab = BatchExportTab(self._settings)

        self._template_tab.templates_changed.connect(self._publish_tab.reload_templates)
        self._pdd_tab.active_session_changed.connect(lambda _pid, _ch: self._publish_tab.refresh_shop_badge())
        self._settings_tab.settings_changed.connect(self._publish_tab.sync_from_settings)

        self._tabs.addTab(self._publish_tab, "识图发品工作台")
        self._tabs.addTab(self._template_tab, "发布模板管理")
        self._tabs.addTab(self._pdd_tab, "拼多多店铺会话")
        self._tabs.addTab(self._batch_tab, "Hpoi 批量官图导出")
        self._tabs.addTab(self._settings_tab, "AI 识别与导出设置")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._publish_tab.shutdown()
        self._pdd_tab.shutdown()
        self._batch_tab.shutdown()
        self._settings_tab.shutdown()
        super().closeEvent(event)


def run() -> int:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Hpoi 模玩识图与拼多多发品工作台")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(_STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()
