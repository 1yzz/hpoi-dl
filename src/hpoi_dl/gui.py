"""PySide6 desktop interface for Hpoi 官图·情报图片导出器."""

from __future__ import annotations

import asyncio
import sys
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from hpoi_dl import __version__
from hpoi_dl.parser import parse_hobby_ids
from hpoi_dl.pipeline import JobConfig, PipelineEvent, preview_hobbies, run_job
from hpoi_dl.process import ExportOptions

_FORMAT_ITEMS: list[tuple[str, str]] = [
    ("JPG (.jpg)", "jpg"),
    ("PNG (.png)", "png"),
    ("WebP (.webp)", "webp"),
]

_RATIO_ITEMS: list[tuple[str, tuple[int, int] | None]] = [
    ("原图比例", None),
    ("1:1（正方形）", (1, 1)),
    ("3:4（竖图）", (3, 4)),
    ("4:3（横图）", (4, 3)),
    ("4:5（竖图）", (4, 5)),
    ("9:16（竖屏）", (9, 16)),
    ("16:9（宽屏）", (16, 9)),
]

_FILL_ITEMS: list[tuple[str, str]] = [
    ("纯白背景", "white"),
    ("模糊背景", "blur"),
]

_SHORT_SIDE_ITEMS: list[tuple[str, int | str | None]] = [
    ("保持原图", None),
    ("720 px", 720),
    ("1080 px", 1080),
    ("1440 px", 1440),
    ("2160 px", 2160),
    ("自定义", "custom"),
]

_STYLESHEET = """
QMainWindow, QWidget#root {
    background-color: #f5f7fb;
    color: #1e293b;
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
QLineEdit, QPlainTextEdit {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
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
    padding: 7px 20px;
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


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def _default_output_dir() -> str:
    downloads = Path.home() / "Downloads"
    base = downloads if downloads.is_dir() else Path.home()
    return str(base / "Hpoi")


class ExportWorker(QThread):
    """Runs the async export pipeline in a background thread."""

    event_emitted = Signal(object)

    def __init__(self, config: JobConfig) -> None:
        super().__init__()
        self._config = config
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            asyncio.run(
                run_job(
                    self._config,
                    cancel_event=self._cancel_event,
                    on_event=self.event_emitted.emit,
                )
            )
        except Exception as exc:  # noqa: BLE001
            self.event_emitted.emit(
                PipelineEvent(
                    kind="fatal",
                    message=f"导出任务异常中止（{type(exc).__name__}: {exc}）",
                )
            )


class PreviewWorker(QThread):
    """Fetches entry titles and official image counts without downloading."""

    event_emitted = Signal(object)
    done_preview = Signal(int, int)

    def __init__(self, hobby_ids: tuple[int, ...], concurrency: int) -> None:
        super().__init__()
        self._hobby_ids = hobby_ids
        self._concurrency = concurrency
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            results = asyncio.run(
                preview_hobbies(
                    self._hobby_ids,
                    concurrency=self._concurrency,
                    cancel_event=self._cancel_event,
                    on_event=self.event_emitted.emit,
                )
            )
        except Exception as exc:  # noqa: BLE001
            self.event_emitted.emit(
                PipelineEvent(
                    kind="fatal",
                    message=f"解析异常（{type(exc).__name__}: {exc}）",
                )
            )
            self.done_preview.emit(0, 0)
            return

        ok_entries = sum(1 for _, page, _ in results if page is not None)
        total_images = sum(len(page.images) for _, page, _ in results if page is not None)
        self.done_preview.emit(ok_entries, total_images)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"Hpoi 官图·情报图片导出器 v{__version__}")
        self.setMinimumSize(700, 600)
        self.resize(820, 720)

        self._settings = QSettings("hpoi-dl", "hpoi-dl")
        self._worker: ExportWorker | PreviewWorker | None = None
        self._last_entry_dir: str | None = None

        self._build_ui()
        self._load_settings()
        self._sync_option_states()
        self._update_input_hint()

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("root")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(self._build_input_card())
        layout.addWidget(self._build_settings_card())
        layout.addLayout(self._build_action_row())
        layout.addWidget(self._build_progress_card(), stretch=1)

    def _make_card(self, title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        label = QLabel(title)
        label.setObjectName("cardTitle")
        header.addWidget(label)
        header.addStretch()
        outer.addLayout(header)
        return card, outer, header

    def _build_input_card(self) -> QFrame:
        card, outer, header = self._make_card("词条链接或编号")

        self._input_hint = QLabel("")
        self._input_hint.setObjectName("hint")
        header.addWidget(self._input_hint)

        self._paste_btn = QPushButton("粘贴")
        self._paste_btn.setObjectName("linkBtn")
        self._paste_btn.clicked.connect(self._on_paste)
        header.addWidget(self._paste_btn)

        self._clear_input_btn = QPushButton("清空")
        self._clear_input_btn.setObjectName("linkBtn")
        self._clear_input_btn.clicked.connect(self._on_clear_input)
        header.addWidget(self._clear_input_btn)

        self._url_input = QPlainTextEdit()
        self._url_input.setPlaceholderText(
            "粘贴 Hpoi 词条链接或编号（支持多个，换行 / 空格 / 逗号分隔）\n"
            "例如：https://www.hpoi.net/hobby/95931"
        )
        self._url_input.setFixedHeight(88)
        self._url_input.textChanged.connect(self._update_input_hint)
        outer.addWidget(self._url_input)
        return card

    def _build_settings_card(self) -> QFrame:
        card, outer, _ = self._make_card("导出设置")

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        # Row 0: format + ratio
        grid.addWidget(QLabel("导出格式"), 0, 0)
        self._fmt_combo = QComboBox()
        for label, value in _FORMAT_ITEMS:
            self._fmt_combo.addItem(label, value)
        self._fmt_combo.currentIndexChanged.connect(self._sync_option_states)
        grid.addWidget(self._fmt_combo, 0, 1)

        grid.addWidget(QLabel("画布比例"), 0, 2)
        self._ratio_combo = QComboBox()
        for label, value in _RATIO_ITEMS:
            self._ratio_combo.addItem(label, value)
        self._ratio_combo.currentIndexChanged.connect(self._sync_option_states)
        grid.addWidget(self._ratio_combo, 0, 3)

        # Row 1: fill + short side
        grid.addWidget(QLabel("留白填充"), 1, 0)
        self._fill_combo = QComboBox()
        for label, value in _FILL_ITEMS:
            self._fill_combo.addItem(label, value)
        grid.addWidget(self._fill_combo, 1, 1)

        grid.addWidget(QLabel("短边像素"), 1, 2)
        side_row = QHBoxLayout()
        side_row.setContentsMargins(0, 0, 0, 0)
        side_row.setSpacing(6)
        self._short_side_combo = QComboBox()
        for label, value in _SHORT_SIDE_ITEMS:
            self._short_side_combo.addItem(label, value)
        self._short_side_combo.currentIndexChanged.connect(self._sync_option_states)
        side_row.addWidget(self._short_side_combo, stretch=1)

        self._custom_side_spin = QSpinBox()
        self._custom_side_spin.setRange(64, 8192)
        self._custom_side_spin.setSingleStep(100)
        self._custom_side_spin.setValue(1080)
        self._custom_side_spin.setSuffix(" px")
        self._custom_side_spin.setVisible(False)
        side_row.addWidget(self._custom_side_spin)
        grid.addLayout(side_row, 1, 3)

        # Row 2: max_mb + concurrency / skip_existing
        grid.addWidget(QLabel("体积上限"), 2, 0)
        self._max_mb_spin = QDoubleSpinBox()
        self._max_mb_spin.setRange(0.0, 50.0)
        self._max_mb_spin.setDecimals(1)
        self._max_mb_spin.setSingleStep(0.5)
        self._max_mb_spin.setSpecialValueText("不限制")
        self._max_mb_spin.setSuffix(" MB")
        self._max_mb_spin.setValue(3.0)
        grid.addWidget(self._max_mb_spin, 2, 1)

        grid.addWidget(QLabel("并发下载"), 2, 2)
        conc_row = QHBoxLayout()
        conc_row.setContentsMargins(0, 0, 0, 0)
        conc_row.setSpacing(12)
        self._concurrency_spin = QSpinBox()
        self._concurrency_spin.setRange(1, 16)
        self._concurrency_spin.setValue(6)
        self._concurrency_spin.setFixedWidth(84)
        conc_row.addWidget(self._concurrency_spin)

        self._skip_existing_check = QCheckBox("跳过已存在文件")
        conc_row.addWidget(self._skip_existing_check)
        conc_row.addStretch()
        grid.addLayout(conc_row, 2, 3)

        # Row 3: output directory
        grid.addWidget(QLabel("保存目录"), 3, 0)
        dir_row = QHBoxLayout()
        dir_row.setContentsMargins(0, 0, 0, 0)
        dir_row.setSpacing(8)
        self._out_dir_edit = QLineEdit()
        self._out_dir_edit.setPlaceholderText("选择图片导出目录")
        dir_row.addWidget(self._out_dir_edit, stretch=1)

        self._browse_btn = QPushButton("浏览...")
        self._browse_btn.clicked.connect(self._on_browse_dir)
        dir_row.addWidget(self._browse_btn)

        self._open_dir_btn = QPushButton("打开目录")
        self._open_dir_btn.clicked.connect(self._on_open_dir)
        dir_row.addWidget(self._open_dir_btn)

        grid.addLayout(dir_row, 3, 1, 1, 3)

        outer.addLayout(grid)
        return card

    def _build_action_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)

        self._start_btn = QPushButton("开始导出")
        self._start_btn.setObjectName("primaryBtn")
        self._start_btn.clicked.connect(self._on_start_export)
        row.addWidget(self._start_btn)

        self._preview_btn = QPushButton("解析预览")
        self._preview_btn.clicked.connect(self._on_preview)
        row.addWidget(self._preview_btn)

        self._stop_btn = QPushButton("停止")
        self._stop_btn.setObjectName("dangerBtn")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._on_stop)
        row.addWidget(self._stop_btn)

        row.addStretch()

        self._status_label = QLabel("就绪")
        self._status_label.setObjectName("hint")
        row.addWidget(self._status_label)
        return row

    def _build_progress_card(self) -> QFrame:
        card, outer, header = self._make_card("导出进度与日志")

        self._clear_log_btn = QPushButton("清空日志")
        self._clear_log_btn.setObjectName("linkBtn")
        self._clear_log_btn.clicked.connect(self._on_clear_log)
        header.addWidget(self._clear_log_btn)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("等待开始")
        outer.addWidget(self._progress_bar)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("logView")
        self._log_view.setReadOnly(True)
        outer.addWidget(self._log_view, stretch=1)
        return card

    def _load_settings(self) -> None:
        self._out_dir_edit.setText(str(self._settings.value("out_dir", _default_output_dir())))

        fmt = str(self._settings.value("fmt", "jpg"))
        self._select_combo_data(self._fmt_combo, fmt)

        ratio_str = str(self._settings.value("ratio", "1:1"))
        if ratio_str == "none":
            self._select_combo_data(self._ratio_combo, None)
        else:
            parts = ratio_str.split(":")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                self._select_combo_data(self._ratio_combo, (int(parts[0]), int(parts[1])))

        fill = str(self._settings.value("fill", "white"))
        self._select_combo_data(self._fill_combo, fill)

        side_val = str(self._settings.value("short_side", "1080"))
        if side_val == "none":
            self._select_combo_data(self._short_side_combo, None)
        elif side_val.isdigit():
            pixel = int(side_val)
            if not self._select_combo_data(self._short_side_combo, pixel):
                self._select_combo_data(self._short_side_combo, "custom")
                self._custom_side_spin.setValue(max(64, min(8192, pixel)))

        max_kb = int(self._settings.value("max_kb", 3072))
        self._max_mb_spin.setValue(round(max_kb / 1024.0, 1))
        self._concurrency_spin.setValue(int(self._settings.value("concurrency", 6)))
        skip_val = self._settings.value("skip_existing", False)
        self._skip_existing_check.setChecked(str(skip_val).lower() in {"true", "1"})

    def _save_settings(self) -> None:
        options = self._collect_options()
        self._settings.setValue("out_dir", self._out_dir_edit.text().strip())
        self._settings.setValue("fmt", options.fmt)
        self._settings.setValue(
            "ratio",
            "none" if options.ratio is None else f"{options.ratio[0]}:{options.ratio[1]}",
        )
        self._settings.setValue("fill", options.fill)
        self._settings.setValue("short_side", "none" if options.short_side is None else str(options.short_side))
        self._settings.setValue("max_kb", options.max_kb)
        self._settings.setValue("concurrency", self._concurrency_spin.value())
        self._settings.setValue("skip_existing", self._skip_existing_check.isChecked())

    @staticmethod
    def _select_combo_data(combo: QComboBox, target) -> bool:
        for idx in range(combo.count()):
            if combo.itemData(idx) == target:
                combo.setCurrentIndex(idx)
                return True
        return False

    def _sync_option_states(self) -> None:
        has_ratio = self._ratio_combo.currentData() is not None
        self._fill_combo.setEnabled(has_ratio and self._worker is None)
        self._fill_combo.setToolTip("" if has_ratio else "仅在指定画布比例时生效")

        is_custom_side = self._short_side_combo.currentData() == "custom"
        self._custom_side_spin.setVisible(is_custom_side)

        is_png = self._fmt_combo.currentData() == "png"
        self._max_mb_spin.setEnabled((not is_png) and self._worker is None)
        self._max_mb_spin.setToolTip("PNG 为无损格式，不支持按体积自动压缩" if is_png else "")

    def _set_running(self, running: bool) -> None:
        for widget in (
            self._url_input,
            self._paste_btn,
            self._clear_input_btn,
            self._fmt_combo,
            self._ratio_combo,
            self._fill_combo,
            self._short_side_combo,
            self._custom_side_spin,
            self._max_mb_spin,
            self._concurrency_spin,
            self._skip_existing_check,
            self._out_dir_edit,
            self._browse_btn,
            self._start_btn,
            self._preview_btn,
        ):
            widget.setEnabled(not running)
        self._stop_btn.setEnabled(running)
        if not running:
            self._sync_option_states()

    def _collect_options(self) -> ExportOptions:
        fmt = str(self._fmt_combo.currentData())
        ratio = self._ratio_combo.currentData()
        fill = str(self._fill_combo.currentData())
        side_data = self._short_side_combo.currentData()
        short_side = self._custom_side_spin.value() if side_data == "custom" else side_data
        max_kb = 0 if fmt == "png" else round(self._max_mb_spin.value() * 1024)
        return ExportOptions(
            fmt=fmt,
            ratio=ratio,
            fill=fill,
            short_side=short_side,
            max_kb=max_kb,
        )

    def _parse_input_ids(self) -> tuple[list[int], list[str]]:
        return parse_hobby_ids(self._url_input.toPlainText())

    def _update_input_hint(self) -> None:
        ids, invalid = self._parse_input_ids()
        if not ids and not invalid:
            self._input_hint.setObjectName("hint")
            self._input_hint.setText("支持 https://www.hpoi.net/hobby/编号 或纯数字")
        elif invalid:
            self._input_hint.setObjectName("warnHint")
            self._input_hint.setText(f"已识别 {len(ids)} 个词条，忽略 {len(invalid)} 项无效输入")
        else:
            self._input_hint.setObjectName("hint")
            self._input_hint.setText(f"已识别 {len(ids)} 个词条")
        self._input_hint.style().unpolish(self._input_hint)
        self._input_hint.style().polish(self._input_hint)

    def _append_log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self._log_view.appendPlainText(f"[{stamp}] {text}")
        cursor = self._log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self._log_view.setTextCursor(cursor)

    def _on_paste(self) -> None:
        text = QApplication.clipboard().text().strip()
        if not text:
            return
        existing = self._url_input.toPlainText().strip()
        self._url_input.setPlainText(f"{existing}\n{text}" if existing else text)

    def _on_clear_input(self) -> None:
        self._url_input.clear()

    def _on_clear_log(self) -> None:
        self._log_view.clear()

    def _on_browse_dir(self) -> None:
        current = self._out_dir_edit.text().strip() or _default_output_dir()
        selected = QFileDialog.getExistingDirectory(self, "选择导出保存目录", current)
        if selected:
            self._out_dir_edit.setText(selected)

    def _on_open_dir(self) -> None:
        candidates = [self._last_entry_dir, self._out_dir_edit.text().strip()]
        target: Path | None = None
        for item in candidates:
            if not item:
                continue
            path = Path(item)
            if path.is_dir():
                target = path
                break
        if target is None:
            raw = self._out_dir_edit.text().strip()
            if not raw:
                return
            target = Path(raw)
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                QMessageBox.warning(self, "无法打开目录", f"创建目录失败：{exc}")
                return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _validate_ids(self) -> tuple[int, ...] | None:
        ids, invalid = self._parse_input_ids()
        if invalid:
            self._append_log(f"提示：已忽略无法识别的输入：{', '.join(invalid[:5])}")
        if not ids:
            QMessageBox.information(
                self,
                "请输入词条链接",
                "请先输入至少一个 Hpoi 词条链接（如 https://www.hpoi.net/hobby/95931）或词条编号。",
            )
            return None
        return tuple(ids)

    def _on_preview(self) -> None:
        if self._worker is not None:
            return
        ids = self._validate_ids()
        if not ids:
            return

        self._append_log(f"开始解析预览 {len(ids)} 个词条...")
        self._status_label.setText("正在解析...")
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setFormat("正在获取官图与情报列表...")

        worker = PreviewWorker(ids, self._concurrency_spin.value())
        worker.event_emitted.connect(self._on_pipeline_event)
        worker.done_preview.connect(self._on_preview_done)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self._set_running(True)
        worker.start()

    def _on_start_export(self) -> None:
        if self._worker is not None:
            return
        ids = self._validate_ids()
        if not ids:
            return

        out_dir = self._out_dir_edit.text().strip()
        if not out_dir:
            QMessageBox.information(self, "请选择保存目录", "请先指定导出图片的保存目录。")
            return

        self._save_settings()
        options = self._collect_options()
        config = JobConfig(
            hobby_ids=ids,
            out_dir=out_dir,
            options=options,
            concurrency=self._concurrency_spin.value(),
            skip_existing=self._skip_existing_check.isChecked(),
        )

        self._last_entry_dir = None
        ratio_desc = "原图比例" if options.ratio is None else f"{options.ratio[0]}:{options.ratio[1]}"
        side_desc = "原图尺寸" if options.short_side is None else f"短边 {options.short_side}px"
        if options.max_kb <= 0:
            limit_desc = "不限体积"
        elif options.max_kb >= 1024:
            limit_desc = f"≤{options.max_kb / 1024:.1f}MB"
        else:
            limit_desc = f"≤{options.max_kb}KB"
        self._append_log(
            f"开始导出 {len(ids)} 个词条 | 格式：{options.fmt.upper()} | {ratio_desc} | {side_desc} | {limit_desc}"
        )

        self._status_label.setText("正在解析词条...")
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setFormat("正在解析官图与情报图片列表...")

        worker = ExportWorker(config)
        worker.event_emitted.connect(self._on_pipeline_event)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self._set_running(True)
        worker.start()

    def _on_stop(self) -> None:
        if self._worker is None:
            return
        self._stop_btn.setEnabled(False)
        self._status_label.setText("正在停止...")
        self._append_log("正在取消当前任务，请稍候...")
        self._worker.request_cancel()

    def _on_preview_done(self, ok_entries: int, total_images: int) -> None:
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(100 if ok_entries else 0)
        self._progress_bar.setFormat(f"预览完成：共 {total_images} 张情报图片")
        self._status_label.setText(f"解析完成：{ok_entries} 个词条，共 {total_images} 张图片")
        self._append_log(f"解析预览完成：{ok_entries} 个词条成功，共计 {total_images} 张官图/情报图片。")

    def _on_pipeline_event(self, event: PipelineEvent) -> None:
        kind = event.kind
        if kind == "parsing":
            self._status_label.setText(f"正在解析词条 {event.hobby_id}...")
            self._append_log(f"正在解析词条 #{event.hobby_id}...")
        elif kind == "parsed":
            self._append_log(f"已解析「{event.title}」(#{event.hobby_id})：共 {event.entry_total} 张官图/情报图片")
        elif kind == "parse_error":
            self._append_log(f"词条 #{event.hobby_id} 解析失败：{event.message}")
        elif kind == "image_done":
            self._update_progress(event.done_count, event.total_count)
            res = event.result
            notes: list[str] = []
            if res is not None:
                if res.shrunk:
                    notes.append(f"为满足体积上限已缩放至 {res.width}x{res.height}")
                if not res.within_limit:
                    notes.append(f"未能压缩到目标体积（{_format_bytes(res.size)}）")
                if notes:
                    self._append_log(
                        f"  [{event.index}/{event.entry_total}] {Path(res.path).name}：{'；'.join(notes)}"
                    )
        elif kind == "image_skipped":
            self._update_progress(event.done_count, event.total_count)
        elif kind == "image_error":
            self._update_progress(event.done_count, event.total_count)
            self._append_log(
                f"  [{event.index}/{event.entry_total}] 下载/导出失败：{event.message}（{event.url}）"
            )
        elif kind == "entry_done" and event.entry is not None:
            entry = event.entry
            if entry.out_dir and Path(entry.out_dir).is_dir():
                self._last_entry_dir = entry.out_dir
            if entry.error:
                self._append_log(f"词条「{entry.title}」(#{entry.hobby_id})：{entry.error}")
            else:
                parts = [f"成功 {entry.succeeded}"]
                if entry.skipped:
                    parts.append(f"跳过 {entry.skipped}")
                if entry.failed:
                    parts.append(f"失败 {entry.failed}")
                self._append_log(
                    f"完成「{entry.title}」：{'，'.join(parts)} / 共 {entry.total} 张"
                    f"（{_format_bytes(entry.total_bytes)}）-> {entry.out_dir}"
                )
        elif kind == "cancelled":
            self._append_log("任务已取消。")
        elif kind == "finished" and event.summary is not None:
            summary = event.summary
            self._progress_bar.setRange(0, max(1, summary.total_images))
            done = summary.succeeded + summary.skipped + summary.failed
            self._progress_bar.setValue(done)
            if summary.cancelled:
                self._progress_bar.setFormat(f"已取消（{done}/{summary.total_images}）")
                self._status_label.setText(f"已取消 · 成功 {summary.succeeded} 张")
            elif summary.total_images == 0:
                self._progress_bar.setRange(0, 100)
                self._progress_bar.setValue(0)
                self._progress_bar.setFormat("没有可导出的图片")
                self._status_label.setText("未找到可导出的图片")
            else:
                self._progress_bar.setFormat(f"已完成 {done}/{summary.total_images}")
                status = (
                    f"完成：成功 {summary.succeeded}"
                    + (f" · 跳过 {summary.skipped}" if summary.skipped else "")
                    + (f" · 失败 {summary.failed}" if summary.failed else "")
                    + f" · {_format_bytes(summary.total_bytes)} · {summary.elapsed_sec:.1f}s"
                )
                self._status_label.setText(status)
            self._append_log(
                f"任务结束：成功 {summary.succeeded}，跳过 {summary.skipped}，失败 {summary.failed}，"
                f"总大小 {_format_bytes(summary.total_bytes)}，耗时 {summary.elapsed_sec:.1f} 秒。"
            )
        elif kind == "fatal":
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(0)
            self._progress_bar.setFormat("发生异常")
            self._status_label.setText("发生异常")
            self._append_log(event.message)

    def _update_progress(self, done: int, total: int) -> None:
        if total <= 0:
            return
        if self._progress_bar.maximum() != total:
            self._progress_bar.setRange(0, total)
        self._progress_bar.setValue(done)
        self._progress_bar.setFormat(f"{done} / {total}（{done * 100 // total}%）")
        self._status_label.setText(f"正在导出 {done}/{total}...")

    def _on_worker_finished(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self._set_running(False)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._save_settings()
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_cancel()
            self._worker.wait(5000)
        super().closeEvent(event)


def run() -> int:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Hpoi 官图·情报图片导出器")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setStyleSheet(_STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()
