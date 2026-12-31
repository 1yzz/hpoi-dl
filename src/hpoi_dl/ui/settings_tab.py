"""Settings tab: DeepSeek + Local OCR / Multimodal Vision API config (DPAPI encrypted) and export defaults."""

from __future__ import annotations

import asyncio

from PySide6.QtCore import QSettings, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from hpoi_dl.process import ExportOptions
from hpoi_dl.secrets import protect_secret, unprotect_secret
from hpoi_dl.ui import default_output_dir, field_label, fit_combo, make_card, select_combo_data, wrapping_label
from hpoi_dl.vision import VISION_PROVIDER_PRESETS, VisionConfig, VisionError, test_vision_connection

_MODE_ITEMS: list[tuple[str, str]] = [
    ("本地离线 OCR + 文本大模型（仅需 DeepSeek 等纯文本 Key，极速轻量）", "ocr_llm"),
    ("多模态视觉接口直连（支持直接看无盒裸手办图片）", "vision"),
]


class _VisionTestWorker(QThread):
    result_ready = Signal(bool, str)

    def __init__(self, config: VisionConfig) -> None:
        super().__init__()
        self._config = config

    def run(self) -> None:
        try:
            msg = asyncio.run(test_vision_connection(self._config))
        except VisionError as exc:
            self.result_ready.emit(False, str(exc))
        except Exception as exc:  # noqa: BLE001
            self.result_ready.emit(False, f"{type(exc).__name__}: {exc}")
        else:
            self.result_ready.emit(True, msg)


class SettingsTab(QWidget):
    """Configures real-photo recognition engine (DeepSeek+OCR or Vision API) and default 1:1 JPG parameters."""

    settings_changed = Signal()

    def __init__(self, settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._test_worker: _VisionTestWorker | None = None
        self._loading = False

        self._build_ui()
        self.load_settings()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 8, 4, 4)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)
        scroll.setWidget(container)
        outer.addWidget(scroll)

        # Card 1: Recognition API configuration
        vcard, vouter, _ = make_card("实拍商品图识别设置（支持 DeepSeek + 本地离线 OCR 或云端视觉 API）")
        hint = wrapping_label(
            "只有 DeepSeek API Key 时，直接选默认预设「DeepSeek + 本地离线 OCR」即可：客户端先在本地纯 CPU 秒级提取包装盒文字，"
            "再由 DeepSeek 精准推理万代/暗源型号与 Hpoi 搜索词。如需直接看无盒裸手办，也可切换「智谱 GLM-4V-Flash（免费）」等云端视觉预设。"
            "API Key 在 Windows 上通过系统 DPAPI 加密存储在本地。"
        )
        vouter.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)

        grid.addWidget(field_label("服务预设"), 0, 0)
        self._provider_combo = QComboBox()
        for key, meta in VISION_PROVIDER_PRESETS.items():
            self._provider_combo.addItem(meta["label"], key)
        fit_combo(self._provider_combo, 24)
        self._provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        grid.addWidget(self._provider_combo, 0, 1)

        grid.addWidget(field_label("识别模式"), 1, 0)
        self._mode_combo = QComboBox()
        for label, val in _MODE_ITEMS:
            self._mode_combo.addItem(label, val)
        fit_combo(self._mode_combo, 24)
        grid.addWidget(self._mode_combo, 1, 1)

        grid.addWidget(field_label("Base URL"), 2, 0)
        self._base_url_edit = QLineEdit()
        self._base_url_edit.setPlaceholderText("例如：https://api.deepseek.com/v1")
        grid.addWidget(self._base_url_edit, 2, 1)

        grid.addWidget(field_label("模型名称"), 3, 0)
        self._model_edit = QLineEdit()
        self._model_edit.setPlaceholderText("例如：deepseek-chat / glm-4v-flash / qwen-vl-max-latest")
        grid.addWidget(self._model_edit, 3, 1)

        grid.addWidget(field_label("API Key"), 4, 0)
        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(8)
        self._api_key_edit = QLineEdit()
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_edit.setPlaceholderText("粘贴你的 DeepSeek API Key 或其他服务商 Key")
        key_row.addWidget(self._api_key_edit, stretch=1)

        self._show_key_check = QCheckBox("显示")
        self._show_key_check.toggled.connect(self._on_toggle_key_visibility)
        key_row.addWidget(self._show_key_check)
        grid.addLayout(key_row, 4, 1)

        vouter.addLayout(grid)

        btn_row = QHBoxLayout()
        self._save_btn = QPushButton("保存设置")
        self._save_btn.setObjectName("primaryBtn")
        self._save_btn.clicked.connect(self._on_save_clicked)
        btn_row.addWidget(self._save_btn)

        self._test_btn = QPushButton("测试接口连通性")
        self._test_btn.clicked.connect(self._on_test_clicked)
        btn_row.addWidget(self._test_btn)

        self._test_status = wrapping_label("")
        btn_row.addWidget(self._test_status, stretch=1)
        vouter.addLayout(btn_row)

        layout.addWidget(vcard)

        # Card 2: Workbench image export defaults
        ecard, eouter, _ = make_card("发品工作台默认详情图导出参数（1:1 JPG）")
        egrid = QGridLayout()
        egrid.setHorizontalSpacing(12)
        egrid.setVerticalSpacing(10)
        egrid.setColumnStretch(1, 1)
        egrid.setColumnStretch(3, 1)

        egrid.addWidget(field_label("默认详情图张数"), 0, 0)
        self._count_spin = QSpinBox()
        self._count_spin.setRange(1, 20)
        self._count_spin.setValue(4)
        self._count_spin.setSuffix(" 张")
        egrid.addWidget(self._count_spin, 0, 1)

        egrid.addWidget(field_label("输出短边像素"), 0, 2)
        self._side_spin = QSpinBox()
        self._side_spin.setRange(480, 4096)
        self._side_spin.setSingleStep(100)
        self._side_spin.setValue(1080)
        self._side_spin.setSuffix(" px")
        egrid.addWidget(self._side_spin, 0, 3)

        egrid.addWidget(field_label("1:1 留白填充"), 1, 0)
        self._fill_combo = QComboBox()
        self._fill_combo.addItem("纯白背景（推荐电商）", "white")
        self._fill_combo.addItem("模糊背景", "blur")
        fit_combo(self._fill_combo, 12)
        egrid.addWidget(self._fill_combo, 1, 1)

        egrid.addWidget(field_label("单图体积上限"), 1, 2)
        self._max_mb_spin = QDoubleSpinBox()
        self._max_mb_spin.setRange(0.5, 20.0)
        self._max_mb_spin.setDecimals(1)
        self._max_mb_spin.setSingleStep(0.5)
        self._max_mb_spin.setValue(2.5)
        self._max_mb_spin.setSuffix(" MB")
        egrid.addWidget(self._max_mb_spin, 1, 3)

        egrid.addWidget(field_label("默认保存目录"), 2, 0)
        dir_row = QHBoxLayout()
        dir_row.setContentsMargins(0, 0, 0, 0)
        dir_row.setSpacing(8)
        self._out_dir_edit = QLineEdit()
        dir_row.addWidget(self._out_dir_edit, stretch=1)
        browse_btn = QPushButton("浏览...")
        browse_btn.clicked.connect(self._on_browse_dir)
        dir_row.addWidget(browse_btn)
        egrid.addLayout(dir_row, 2, 1, 1, 3)

        self._auto_trim_check = QCheckBox("自动裁去纯白/纯黑多余留白，使商品主体在 1:1 主图中更饱满（推荐）")
        self._auto_trim_check.setChecked(True)
        egrid.addWidget(self._auto_trim_check, 3, 0, 1, 4)

        eouter.addLayout(egrid)
        layout.addWidget(ecard)
        layout.addStretch()

    def _on_provider_changed(self) -> None:
        if self._loading:
            return
        key = str(self._provider_combo.currentData())
        preset = VISION_PROVIDER_PRESETS.get(key)
        if not preset or key == "custom":
            return
        if preset["base_url"]:
            self._base_url_edit.setText(preset["base_url"])
        if preset["model"]:
            self._model_edit.setText(preset["model"])
        select_combo_data(self._mode_combo, preset.get("mode", "vision"))

    def _on_toggle_key_visibility(self, checked: bool) -> None:
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)

    def _on_browse_dir(self) -> None:
        current = self._out_dir_edit.text().strip() or default_output_dir()
        selected = QFileDialog.getExistingDirectory(self, "选择发品详情图默认保存目录", current)
        if selected:
            self._out_dir_edit.setText(selected)

    def load_settings(self) -> None:
        self._loading = True
        try:
            stored_key = str(self._settings.value("vision/api_key_enc", ""))
            decoded_key = unprotect_secret(stored_key)
            saved_provider = str(self._settings.value("vision/provider", ""))

            # If user hasn't configured any API key yet, default smoothly to DeepSeek + Offline OCR.
            if not saved_provider or (saved_provider == "qwen" and not decoded_key):
                provider = "deepseek_ocr"
            else:
                provider = saved_provider

            default_preset = VISION_PROVIDER_PRESETS.get(provider, VISION_PROVIDER_PRESETS["deepseek_ocr"])
            select_combo_data(self._provider_combo, provider)

            if provider == "deepseek_ocr" and not decoded_key:
                self._base_url_edit.setText(default_preset["base_url"])
                self._model_edit.setText(default_preset["model"])
                select_combo_data(self._mode_combo, default_preset["mode"])
            else:
                self._base_url_edit.setText(str(self._settings.value("vision/base_url", default_preset["base_url"])))
                self._model_edit.setText(str(self._settings.value("vision/model", default_preset["model"])))
                mode = str(self._settings.value("vision/mode", default_preset.get("mode", "vision")))
                select_combo_data(self._mode_combo, mode)

            self._api_key_edit.setText(decoded_key)

            self._count_spin.setValue(int(self._settings.value("workbench/detail_count", 4)))
            self._side_spin.setValue(int(self._settings.value("workbench/short_side", 1080)))
            select_combo_data(self._fill_combo, str(self._settings.value("workbench/fill", "white")))
            self._max_mb_spin.setValue(float(self._settings.value("workbench/max_mb", 2.5)))
            self._out_dir_edit.setText(str(self._settings.value("workbench/out_dir", default_output_dir())))
            trim_val = self._settings.value("workbench/auto_trim", True)
            self._auto_trim_check.setChecked(str(trim_val).lower() not in {"false", "0"})
        finally:
            self._loading = False

    def save_settings(self) -> None:
        self._settings.setValue("vision/provider", str(self._provider_combo.currentData()))
        self._settings.setValue("vision/mode", str(self._mode_combo.currentData()))
        self._settings.setValue("vision/base_url", self._base_url_edit.text().strip())
        self._settings.setValue("vision/model", self._model_edit.text().strip())
        self._settings.setValue("vision/api_key_enc", protect_secret(self._api_key_edit.text().strip()))

        self._settings.setValue("workbench/detail_count", self._count_spin.value())
        self._settings.setValue("workbench/short_side", self._side_spin.value())
        self._settings.setValue("workbench/fill", str(self._fill_combo.currentData()))
        self._settings.setValue("workbench/max_mb", self._max_mb_spin.value())
        self._settings.setValue("workbench/out_dir", self._out_dir_edit.text().strip() or default_output_dir())
        self._settings.setValue("workbench/auto_trim", self._auto_trim_check.isChecked())
        self.settings_changed.emit()

    def _on_save_clicked(self) -> None:
        self.save_settings()
        self._test_status.setText("设置已保存。")

    def _on_test_clicked(self) -> None:
        if self._test_worker is not None and self._test_worker.isRunning():
            return
        self.save_settings()
        self._test_btn.setEnabled(False)
        self._test_status.setText("正在测试接口连接...")
        worker = _VisionTestWorker(self.vision_config())
        worker.result_ready.connect(self._on_test_finished)
        worker.finished.connect(self._cleanup_worker)
        self._test_worker = worker
        worker.start()

    def _on_test_finished(self, ok: bool, message: str) -> None:
        self._test_status.setText(message)
        if not ok:
            QMessageBox.warning(self, "接口测试失败", message)

    def _cleanup_worker(self) -> None:
        self._test_btn.setEnabled(True)
        if self._test_worker is not None:
            self._test_worker.deleteLater()
            self._test_worker = None

    def vision_config(self) -> VisionConfig:
        return VisionConfig(
            provider=str(self._provider_combo.currentData()),
            base_url=self._base_url_edit.text().strip(),
            api_key=self._api_key_edit.text().strip(),
            model=self._model_edit.text().strip(),
            mode=str(self._mode_combo.currentData() or "ocr_llm"),
        )

    def workbench_export_options(self) -> ExportOptions:
        return ExportOptions(
            fmt="jpg",
            ratio=(1, 1),
            fill=str(self._fill_combo.currentData()),
            short_side=self._side_spin.value(),
            max_kb=round(self._max_mb_spin.value() * 1024),
            auto_trim=self._auto_trim_check.isChecked(),
        )

    def default_detail_count(self) -> int:
        return self._count_spin.value()

    def workbench_out_dir(self) -> str:
        return self._out_dir_edit.text().strip() or default_output_dir()

    def shutdown(self) -> None:
        self.save_settings()
        if self._test_worker is not None and self._test_worker.isRunning():
            self._test_worker.wait(3000)
