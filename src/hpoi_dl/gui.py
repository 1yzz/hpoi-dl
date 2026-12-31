"""PySide6 desktop main window uniting real-photo recognition, Hpoi 1:1 JPG export, templates, and PDD MMS publishing."""

from __future__ import annotations

import sys

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from hpoi_dl import __version__
from hpoi_dl.templates import TemplateStore
from hpoi_dl.ui.batch_tab import BatchExportTab
from hpoi_dl.ui.pdd_tab import PddSessionTab
from hpoi_dl.ui.publish_tab import PublishWorkbenchTab
from hpoi_dl.ui.settings_tab import SettingsTab
from hpoi_dl.ui.template_tab import TemplateTab
from hpoi_dl.ui.theme import apply_app_theme, enable_tab_scroll


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"Hpoi 模玩识图与拼多多发品工作台 v{__version__}")
        self.setMinimumSize(1024, 700)
        self.resize(1280, 820)

        self._settings = QSettings("hpoi-dl", "hpoi-dl")
        self._template_store = TemplateStore()

        root = QWidget(self)
        root.setObjectName("root")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        header = QFrame()
        header.setObjectName("headerBar")
        header.setFrameShape(QFrame.Shape.NoFrame)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(18, 12, 18, 12)
        header_layout.setSpacing(12)
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title = QLabel("Hpoi 模玩识图与拼多多发品工作台")
        title.setObjectName("headerTitle")
        subtitle = QLabel("实拍识图、官图导出、发布模板与拼多多商家发品")
        subtitle.setObjectName("headerSub")
        subtitle.setWordWrap(True)
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header_layout.addLayout(title_col, stretch=1)
        version = QLabel(f"v{__version__}")
        version.setObjectName("headerSub")
        version.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header_layout.addWidget(version)
        layout.addWidget(header)

        self._tabs = QTabWidget()
        enable_tab_scroll(self._tabs)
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
    app.setApplicationName("Hpoi 模玩识图与拼多多发品工作台")
    apply_app_theme(app)

    window = MainWindow()
    window.show()
    return app.exec()
