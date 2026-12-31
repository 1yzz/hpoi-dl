"""Pinduoduo Merchant Workbench session management tab with embedded QR code login."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime

from PySide6.QtCore import QSettings, Qt, QThread, Signal
from PySide6.QtGui import QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hpoi_dl.pdd_browser import (
    PddBrowserError,
    PddEvent,
    ShopProfileMeta,
    check_session_status,
    list_profiles,
    load_profile_meta,
    open_workbench_browser,
    profile_dir,
    reset_profile_session,
    sanitize_profile_id,
    save_profile_meta,
    start_qr_login,
)
from hpoi_dl.ui import expand_checkbox, field_label, fit_combo, make_card, select_combo_data, wrapping_label

_CHANNEL_ITEMS: list[tuple[str, str]] = [
    ("自动优先本机 Edge / Chrome（推荐）", "auto"),
    ("Microsoft Edge (系统内置)", "msedge"),
    ("Google Chrome", "chrome"),
    ("Playwright Chromium", "chromium"),
]


class _PddSessionWorker(QThread):
    event_emitted = Signal(object)

    def __init__(
        self,
        action: str,
        profile_id: str,
        preferred_channel: str,
        show_browser: bool = False,
    ) -> None:
        super().__init__()
        self._action = action
        self._profile_id = profile_id
        self._channel = preferred_channel
        self._show_browser = show_browser
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            if self._action == "qr_login":
                asyncio.run(
                    start_qr_login(
                        self._profile_id,
                        preferred_channel=self._channel,
                        show_browser=self._show_browser,
                        cancel_event=self._cancel_event,
                        on_event=self.event_emitted.emit,
                    )
                )
            elif self._action == "check":
                asyncio.run(
                    check_session_status(
                        self._profile_id,
                        preferred_channel=self._channel,
                        on_event=self.event_emitted.emit,
                    )
                )
            elif self._action == "open_browser":
                asyncio.run(
                    open_workbench_browser(
                        self._profile_id,
                        preferred_channel=self._channel,
                        cancel_event=self._cancel_event,
                        on_event=self.event_emitted.emit,
                    )
                )
        except PddBrowserError as exc:
            self.event_emitted.emit(PddEvent(kind="error", message=str(exc)))
        except Exception as exc:  # noqa: BLE001
            self.event_emitted.emit(PddEvent(kind="error", message=f"浏览器操作异常（{type(exc).__name__}: {exc}）"))


class PddSessionTab(QWidget):
    """Manages persistent browser profiles and embedded QR code login for mms.pinduoduo.com."""

    active_session_changed = Signal(str, str)

    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._worker: _PddSessionWorker | None = None

        self._build_ui()
        self._refresh_profiles()
        saved_profile = str(self._settings.value("pdd/profile_id", "default"))
        select_combo_data(self._profile_combo, saved_profile)
        saved_channel = str(self._settings.value("pdd/channel", "auto"))
        select_combo_data(self._channel_combo, saved_channel)
        self._sync_profile_info()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(12)

        # Card 1: Profile & Engine
        pcard, pouter, _ = make_card("拼多多商家平台持久化会话（mms.pinduoduo.com）")
        desc = wrapping_label(
            "每个店铺使用独立的本机浏览器持久化 Profile 目录（保留完整 Cookie、LocalStorage、IndexedDB 与设备指纹），"
            "扫码登录一次后重启客户端即可自动复用，比单独导出 Cookie 文件更稳定。"
        )
        pouter.addWidget(desc)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)

        grid.addWidget(field_label("当前店铺 Profile"), 0, 0)
        prof_row = QHBoxLayout()
        prof_row.setContentsMargins(0, 0, 0, 0)
        prof_row.setSpacing(8)
        self._profile_combo = QComboBox()
        fit_combo(self._profile_combo, 18)
        self._profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        prof_row.addWidget(self._profile_combo, stretch=1)

        self._new_profile_btn = QPushButton("新建店铺")
        self._new_profile_btn.clicked.connect(self._on_new_profile)
        prof_row.addWidget(self._new_profile_btn)

        self._reset_btn = QPushButton("重置会话")
        self._reset_btn.setObjectName("dangerBtn")
        self._reset_btn.clicked.connect(self._on_reset_profile)
        prof_row.addWidget(self._reset_btn)
        grid.addLayout(prof_row, 0, 1)

        grid.addWidget(field_label("浏览器引擎"), 1, 0)
        eng_col = QVBoxLayout()
        eng_col.setContentsMargins(0, 0, 0, 0)
        eng_col.setSpacing(8)
        self._channel_combo = QComboBox()
        for label, val in _CHANNEL_ITEMS:
            self._channel_combo.addItem(label, val)
        fit_combo(self._channel_combo, 22)
        self._channel_combo.currentIndexChanged.connect(self._on_channel_changed)
        eng_col.addWidget(self._channel_combo)

        self._show_browser_check = expand_checkbox(
            QCheckBox("扫码时显示浏览器窗口（遇滑块/短信验证时勾选）")
        )
        eng_col.addWidget(self._show_browser_check)
        grid.addLayout(eng_col, 1, 1)

        grid.addWidget(field_label("会话状态"), 2, 0)
        self._status_badge = wrapping_label("未检测")
        grid.addWidget(self._status_badge, 2, 1)

        grid.addWidget(field_label("本地存储目录"), 3, 0)
        self._dir_label = wrapping_label("")
        self._dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(self._dir_label, 3, 1)

        pouter.addLayout(grid)

        action_row = QHBoxLayout()
        action_row.setSpacing(10)
        self._qr_btn = QPushButton("获取扫码登录二维码")
        self._qr_btn.setObjectName("primaryBtn")
        self._qr_btn.clicked.connect(self._on_start_qr_login)
        action_row.addWidget(self._qr_btn)

        self._check_btn = QPushButton("检测登录状态")
        self._check_btn.clicked.connect(self._on_check_status)
        action_row.addWidget(self._check_btn)
        action_row.addStretch()
        pouter.addLayout(action_row)

        action_row2 = QHBoxLayout()
        action_row2.setSpacing(10)
        self._open_mms_btn = QPushButton("打开商家后台（复用会话）")
        self._open_mms_btn.clicked.connect(self._on_open_workbench)
        action_row2.addWidget(self._open_mms_btn)

        self._stop_btn = QPushButton("停止")
        self._stop_btn.setObjectName("dangerBtn")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._on_stop)
        action_row2.addWidget(self._stop_btn)
        action_row2.addStretch()
        pouter.addLayout(action_row2)

        layout.addWidget(pcard)

        # Card 2: Embedded QR display + session log side by side
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)

        qcard, qouter, _ = make_card("扫码登录二维码")
        self._qr_label = QLabel("点击「获取扫码登录二维码」\n后将在此处实时显示拼多多登录码")
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setMinimumSize(220, 220)
        self._qr_label.setMaximumSize(280, 280)
        self._qr_label.setWordWrap(True)
        self._qr_label.setStyleSheet(
            "background-color: #f8fafc; border: 1px dashed #94a3b8; border-radius: 10px; color: #64748b; padding: 12px;"
        )
        qouter.addWidget(self._qr_label, alignment=Qt.AlignmentFlag.AlignCenter)
        self._qr_hint = wrapping_label("支持拼多多商家版 App / 微信扫码")
        self._qr_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qouter.addWidget(self._qr_hint)
        bottom_row.addWidget(qcard)

        lcard, louter, lheader = make_card("会话与登录日志")
        clear_btn = QPushButton("清空日志")
        clear_btn.setObjectName("linkBtn")
        clear_btn.clicked.connect(lambda: self._log_view.clear())
        lheader.addWidget(clear_btn)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("logView")
        self._log_view.setReadOnly(True)
        louter.addWidget(self._log_view, stretch=1)
        bottom_row.addWidget(lcard, stretch=1)

        layout.addLayout(bottom_row, stretch=1)

    def _refresh_profiles(self) -> None:
        current = self._profile_combo.currentData()
        self._profile_combo.blockSignals(True)
        self._profile_combo.clear()
        for meta in list_profiles():
            tag = "已登录" if meta.logged_in else "未登录"
            title = f"{meta.display_name}（{meta.shop_name or meta.profile_id} · {tag}）"
            self._profile_combo.addItem(title, meta.profile_id)
        if current:
            select_combo_data(self._profile_combo, current)
        self._profile_combo.blockSignals(False)

    def active_profile_id(self) -> str:
        val = self._profile_combo.currentData()
        return str(val) if val else "default"

    def preferred_channel(self) -> str:
        val = self._channel_combo.currentData()
        return str(val) if val else "auto"

    def active_profile_summary(self) -> str:
        meta = load_profile_meta(self.active_profile_id())
        state = "已登录" if meta.logged_in else "未登录"
        name = meta.shop_name or meta.display_name
        return f"{name}（{state}）"

    def _sync_profile_info(self) -> None:
        pid = self.active_profile_id()
        meta = load_profile_meta(pid)
        self._dir_label.setText(str(profile_dir(pid)))
        if meta.logged_in:
            shop_text = meta.shop_name or meta.display_name
            self._status_badge.setText(f"已登录 · {shop_text}（上次校验：{meta.last_verified_utc[:19].replace('T', ' ')} UTC）")
            self._status_badge.setStyleSheet("color: #15803d; font-weight: 600;")
        else:
            self._status_badge.setText("未登录或待校验 · 点击「获取扫码登录二维码」登录")
            self._status_badge.setStyleSheet("color: #b45309; font-weight: 500;")
        self._settings.setValue("pdd/profile_id", pid)
        self._settings.setValue("pdd/channel", self.preferred_channel())
        self.active_session_changed.emit(pid, self.preferred_channel())

    def _on_profile_changed(self) -> None:
        self._sync_profile_info()

    def _on_channel_changed(self) -> None:
        self._settings.setValue("pdd/channel", self.preferred_channel())
        self.active_session_changed.emit(self.active_profile_id(), self.preferred_channel())

    def _append_log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self._log_view.appendPlainText(f"[{stamp}] {text}")
        cursor = self._log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self._log_view.setTextCursor(cursor)

    def _set_busy(self, busy: bool) -> None:
        for w in (
            self._profile_combo,
            self._new_profile_btn,
            self._reset_btn,
            self._channel_combo,
            self._show_browser_check,
            self._qr_btn,
            self._check_btn,
            self._open_mms_btn,
        ):
            w.setEnabled(not busy)
        self._stop_btn.setEnabled(busy)

    def _launch_worker(self, action: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        worker = _PddSessionWorker(
            action=action,
            profile_id=self.active_profile_id(),
            preferred_channel=self.preferred_channel(),
            show_browser=self._show_browser_check.isChecked(),
        )
        worker.event_emitted.connect(self._on_pdd_event)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self._set_busy(True)
        worker.start()

    def _on_start_qr_login(self) -> None:
        self._qr_label.setPixmap(QPixmap())
        self._qr_label.setText("正在加载登录二维码...")
        self._append_log("开始扫码登录流程...")
        self._launch_worker("qr_login")

    def _on_check_status(self) -> None:
        self._append_log("开始检测本地持久化会话状态...")
        self._launch_worker("check")

    def _on_open_workbench(self) -> None:
        self._append_log("正在打开拼多多商家后台浏览器窗口...")
        self._launch_worker("open_browser")

    def _on_stop(self) -> None:
        if self._worker is not None:
            self._stop_btn.setEnabled(False)
            self._append_log("正在停止浏览器任务...")
            self._worker.request_cancel()

    def _on_new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "新建拼多多店铺 Profile", "请输入店铺备注名（如：万代专营店）：")
        if not ok or not name.strip():
            return
        pid = sanitize_profile_id(name.strip())
        meta = ShopProfileMeta(profile_id=pid, display_name=name.strip())
        save_profile_meta(meta)
        self._refresh_profiles()
        select_combo_data(self._profile_combo, pid)
        self._sync_profile_info()
        self._append_log(f"已创建新店铺会话目录：{name.strip()} ({pid})")

    def _on_reset_profile(self) -> None:
        pid = self.active_profile_id()
        ans = QMessageBox.question(
            self,
            "确认重置会话",
            f"确定清空店铺 Profile「{pid}」的本地浏览器缓存与登录态吗？\n清空后需重新扫码登录。",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        reset_profile_session(pid)
        self._qr_label.setPixmap(QPixmap())
        self._qr_label.setText("会话已清空，请重新扫码登录")
        self._refresh_profiles()
        self._sync_profile_info()
        self._append_log(f"已清空店铺「{pid}」的本地浏览器会话。")

    def _on_pdd_event(self, event: PddEvent) -> None:
        if event.message:
            self._append_log(event.message)
        if event.kind == "qr_image" and event.qr_png:
            pix = QPixmap()
            if pix.loadFromData(event.qr_png):
                scaled = pix.scaled(
                    244,
                    244,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._qr_label.setText("")
                self._qr_label.setPixmap(scaled)
                self._qr_hint.setText("二维码已就绪，请使用手机扫码确认登录")
        elif event.kind == "logged_in":
            self._qr_label.setPixmap(QPixmap())
            self._qr_label.setText("已登录\n会话已持久化保存")
            self._qr_hint.setText(f"当前店铺：{event.shop_name or self.active_profile_id()}")
            self._refresh_profiles()
            self._sync_profile_info()
        elif event.kind == "error":
            self._qr_hint.setText("操作失败，请查看右侧日志")

    def _on_worker_finished(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self._set_busy(False)
        self._refresh_profiles()
        self._sync_profile_info()

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(5000)
