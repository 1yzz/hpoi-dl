"""End-to-end workbench tab: real photo recognition -> Hpoi official 1:1 JPG selection -> template fill -> PDD publish."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QIcon, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from hpoi_dl.download import fetch_hobby, fetch_image, make_client, search_hpoi_multi
from hpoi_dl.joytoy import JoyToyError, JoyToyProduct, fetch_joytoy_product, is_joytoy_url, recognize_joytoy_product
from hpoi_dl.parser import HobbyPage, SearchCandidate, is_hpoi_hobby_url, parse_hpoi_hobby_id, safe_dirname
from hpoi_dl.pdd_browser import PddBrowserError, PddEvent, publish_goods
from hpoi_dl.pipeline import PipelineEvent, export_selected_images
from hpoi_dl.process import ExportOptions, ExportResult, make_thumbnail_bytes
from hpoi_dl.templates import (
    PDD_TITLE_MAX_LEN,
    PublishDraft,
    PublishTemplate,
    TemplateStore,
    build_product_context,
    pdd_title_length,
    render_draft,
)
from hpoi_dl.ui import expand_checkbox, field_label, fit_combo, format_bytes, make_card, wrapping_label
from hpoi_dl.ui.pdd_tab import PddSessionTab
from hpoi_dl.ui.settings_tab import SettingsTab
from hpoi_dl.vision import RecognitionResult, VisionConfig, VisionError, recognize_product_images

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


class _PhotoDropList(QListWidget):
    """Horizontal thumbnail strip accepting drag-and-drop real product photos."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(False)
        self.setIconSize(QSize(78, 78))
        self.setGridSize(QSize(94, 102))
        self.setFixedHeight(114)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths: list[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local and Path(local).suffix.lower() in _IMAGE_EXTS and Path(local).is_file():
                paths.append(local)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()


class _RecognizeWorker(QThread):
    finished_result = Signal(object)
    failed = Signal(str)

    def __init__(self, image_paths: list[str], config: VisionConfig, extra_hint: str) -> None:
        super().__init__()
        self._paths = image_paths
        self._config = config
        self._extra_hint = extra_hint

    def run(self) -> None:
        try:
            res = asyncio.run(recognize_product_images(self._paths, self._config, extra_hint=self._extra_hint))
        except VisionError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"识别失败（{type(exc).__name__}: {exc}）")
        else:
            self.finished_result.emit(res)


class _HpoiSearchWorker(QThread):
    candidates_ready = Signal(list)
    failed = Signal(str)

    def __init__(
        self,
        keywords: list[str],
        brand: str,
        grade_or_scale: str,
        model_code: str,
    ) -> None:
        super().__init__()
        self._keywords = keywords
        self._brand = brand
        self._grade = grade_or_scale
        self._code = model_code

    def run(self) -> None:
        async def _task():
            async with make_client(4) as client:
                return await search_hpoi_multi(
                    client,
                    self._keywords,
                    brand=self._brand,
                    grade_or_scale=self._grade,
                    model_code=self._code,
                    limit=15,
                )

        try:
            items = asyncio.run(_task())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"Hpoi 检索失败（{type(exc).__name__}: {exc}）")
        else:
            self.candidates_ready.emit(items)


class _JoyToyWorker(QThread):
    """Resolve a joytoy.com product URL into official images plus a Chinese recognition result."""

    finished_ok = Signal(object, object)
    failed = Signal(str)

    def __init__(self, url: str, config: VisionConfig) -> None:
        super().__init__()
        self._url = url
        self._config = config

    def run(self) -> None:
        async def _task() -> tuple[JoyToyProduct, RecognitionResult]:
            async with make_client(4) as client:
                product = await fetch_joytoy_product(client, self._url)
            result = await recognize_joytoy_product(product, self._config)
            return product, result

        try:
            product, result = asyncio.run(_task())
        except (JoyToyError, VisionError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"解析暗源官网链接失败（{type(exc).__name__}: {exc}）")
        else:
            self.finished_ok.emit(product, result)


class _ThumbWorker(QThread):
    """Download thumbnails for an already-known image list (JOYTOY CDN or cached Hpoi URLs)."""

    thumb_ready = Signal(int, int, str, bytes)

    def __init__(self, req_id: int, pairs: list[tuple[int, str]]) -> None:
        super().__init__()
        self._req_id = req_id
        self._pairs = pairs
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        async def _task() -> None:
            async with make_client(6) as client:
                sem = asyncio.Semaphore(6)

                async def _one(idx: int, url: str) -> None:
                    if self._cancel.is_set():
                        return
                    async with sem:
                        if self._cancel.is_set():
                            return
                        try:
                            raw = await fetch_image(client, url)
                            if self._cancel.is_set():
                                return
                            thumb = make_thumbnail_bytes(raw, max_side=200)
                        except Exception:  # noqa: BLE001
                            return
                        if not self._cancel.is_set():
                            self.thumb_ready.emit(self._req_id, idx, url, thumb)

                await asyncio.gather(
                    *(asyncio.create_task(_one(idx, url)) for idx, url in self._pairs),
                    return_exceptions=True,
                )

        try:
            asyncio.run(_task())
        except Exception:  # noqa: BLE001
            return


class _GalleryFetchWorker(QThread):
    page_ready = Signal(int, object)
    thumb_ready = Signal(int, int, str, bytes)
    failed = Signal(int, str)

    def __init__(self, req_id: int, hobby_id: int, max_thumbs: int = 16) -> None:
        super().__init__()
        self._req_id = req_id
        self._hobby_id = hobby_id
        self._max_thumbs = max_thumbs
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        async def _task():
            async with make_client(6) as client:
                if self._cancel.is_set():
                    return
                page = await fetch_hobby(client, self._hobby_id)
                if self._cancel.is_set():
                    return
                self.page_ready.emit(self._req_id, page)
                sem = asyncio.Semaphore(6)

                async def _load_one(idx: int, url: str) -> None:
                    if self._cancel.is_set():
                        return
                    async with sem:
                        if self._cancel.is_set():
                            return
                        try:
                            raw = await fetch_image(client, url)
                            if self._cancel.is_set():
                                return
                            thumb = make_thumbnail_bytes(raw, max_side=200)
                        except Exception:  # noqa: BLE001
                            return
                        if not self._cancel.is_set():
                            self.thumb_ready.emit(self._req_id, idx, url, thumb)

                tasks = [
                    asyncio.create_task(_load_one(i, u))
                    for i, u in enumerate(page.images[: self._max_thumbs])
                ]
                await asyncio.gather(*tasks, return_exceptions=True)

        try:
            asyncio.run(_task())
        except Exception as exc:  # noqa: BLE001
            if not self._cancel.is_set():
                self.failed.emit(self._req_id, f"加载词条官图失败（{type(exc).__name__}: {exc}）")


class _SelectedExportWorker(QThread):
    event_emitted = Signal(object)
    done_results = Signal(list, str)
    failed = Signal(str)

    def __init__(self, sources: list[str], out_dir: str, options: ExportOptions) -> None:
        super().__init__()
        self._sources = sources
        self._out_dir = out_dir
        self._options = options
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            results = asyncio.run(
                export_selected_images(
                    self._sources,
                    self._out_dir,
                    self._options,
                    concurrency=6,
                    cancel_event=self._cancel,
                    on_event=self.event_emitted.emit,
                )
            )
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"导出 1:1 JPG 失败（{type(exc).__name__}: {exc}）")
        else:
            self.done_results.emit(results, self._out_dir)


class _PddPublishWorker(QThread):
    event_emitted = Signal(object)

    def __init__(
        self,
        profile_id: str,
        channel: str,
        draft: PublishDraft,
        auto_submit: bool,
    ) -> None:
        super().__init__()
        self._profile_id = profile_id
        self._channel = channel
        self._draft = draft
        self._auto_submit = auto_submit
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            asyncio.run(
                publish_goods(
                    self._profile_id,
                    self._draft,
                    preferred_channel=self._channel,
                    auto_submit=self._auto_submit,
                    keep_browser_open_for_confirm=not self._auto_submit,
                    cancel_event=self._cancel,
                    on_event=self.event_emitted.emit,
                )
            )
        except PddBrowserError as exc:
            self.event_emitted.emit(PddEvent(kind="error", message=str(exc)))
        except Exception as exc:  # noqa: BLE001
            self.event_emitted.emit(PddEvent(kind="error", message=f"发布异常（{type(exc).__name__}: {exc}）"))


class PublishWorkbenchTab(QWidget):
    """Flagship tab uniting real-photo recognition, 4x 1:1 JPG download, template filling, and PDD publishing."""

    def __init__(
        self,
        store: TemplateStore,
        settings_tab: SettingsTab,
        pdd_tab: PddSessionTab,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._settings_tab = settings_tab
        self._pdd_tab = pdd_tab

        self._real_photos: list[str] = []
        self._recognition: RecognitionResult | None = None
        self._candidates: list[SearchCandidate] = []
        self._current_page: HobbyPage | None = None
        self._exported_images: list[str] = []
        self._last_export_dir: str = ""
        self._templates: list[PublishTemplate] = []
        self._rendered_attrs: dict[str, str] = {}

        self._workers: list[QThread] = []
        self._gallery_worker: QThread | None = None
        self._gallery_req_id: int = 0
        self._page_cache: dict[int, HobbyPage] = {}
        self._thumb_cache: dict[str, bytes] = {}
        self._auto_filled_cn_name: str = ""
        self._joytoy_candidate: SearchCandidate | None = None
        self._attach_official_candidate = False
        self._hpoi_auto_select = True
        self._hpoi_link_fill = False
        self._search_gen = 0
        self._active_cancelable: QThread | None = None

        self._build_ui()
        self.reload_templates()
        self.refresh_shop_badge()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(4, 8, 4, 4)
        root_layout.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        root_layout.addWidget(splitter, stretch=1)

        # ================= LEFT COLUMN: Step 1 + Step 2 =================
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(12)

        # Step 1: Real photo recognition or product URL
        s1_card, s1_outer, s1_header = make_card("步骤 1 · 实拍图识别 / 粘贴商品链接")
        add_photo_btn = QPushButton("选择实拍图")
        add_photo_btn.setObjectName("linkBtn")
        add_photo_btn.clicked.connect(self._on_add_real_photos)
        s1_header.addWidget(add_photo_btn)

        clear_photo_btn = QPushButton("清空")
        clear_photo_btn.setObjectName("linkBtn")
        clear_photo_btn.clicked.connect(self._on_clear_real_photos)
        s1_header.addWidget(clear_photo_btn)

        self._photo_list = _PhotoDropList()
        self._photo_list.files_dropped.connect(self._add_photo_paths)
        s1_outer.addWidget(self._photo_list)

        hint_row = QHBoxLayout()
        self._extra_hint_edit = QLineEdit()
        self._extra_hint_edit.setPlaceholderText("可选补充线索（如：MG / 1/18 极限战士 / 全新未拆），支持直接拖入实拍图")
        hint_row.addWidget(self._extra_hint_edit, stretch=1)

        self._recognize_btn = QPushButton("AI 识别并检索官图")
        self._recognize_btn.setObjectName("primaryBtn")
        self._recognize_btn.clicked.connect(self._on_recognize)
        hint_row.addWidget(self._recognize_btn)
        s1_outer.addLayout(hint_row)

        self._joytoy_url_edit = QLineEdit()
        self._joytoy_url_edit.setPlaceholderText(
            "粘贴 joytoy.com 商品链接，或 Hpoi 词条页（hpoi.net / hpoi.com/hobby/编号）"
        )
        self._joytoy_url_edit.returnPressed.connect(self._on_parse_link)
        s1_outer.addWidget(self._joytoy_url_edit)

        url_row = QHBoxLayout()
        url_row.setContentsMargins(0, 0, 0, 0)
        url_row.setSpacing(8)
        url_row.addStretch()
        paste_url_btn = QPushButton("粘贴")
        paste_url_btn.clicked.connect(self._on_paste_joytoy_url)
        url_row.addWidget(paste_url_btn)
        self._joytoy_btn = QPushButton("解析链接")
        self._joytoy_btn.setObjectName("primaryBtn")
        self._joytoy_btn.clicked.connect(self._on_parse_link)
        url_row.addWidget(self._joytoy_btn)
        s1_outer.addLayout(url_row)

        # Editable recognized fields
        rgrid = QGridLayout()
        rgrid.setHorizontalSpacing(8)
        rgrid.setVerticalSpacing(6)
        rgrid.setColumnStretch(1, 1)
        rgrid.setColumnStretch(3, 1)

        rgrid.addWidget(field_label("品牌"), 0, 0)
        self._brand_combo = QComboBox()
        self._brand_combo.setEditable(True)
        self._brand_combo.addItems(["万代", "暗源", "其他"])
        fit_combo(self._brand_combo, 8)
        rgrid.addWidget(self._brand_combo, 0, 1)

        rgrid.addWidget(field_label("等级/比例"), 0, 2)
        self._grade_edit = QLineEdit()
        self._grade_edit.setPlaceholderText("如 RG 1/144 / 1/18")
        rgrid.addWidget(self._grade_edit, 0, 3)

        rgrid.addWidget(field_label("型号/货号"), 1, 0)
        self._code_edit = QLineEdit()
        self._code_edit.setPlaceholderText("如 RX-78-2 / JT00547")
        rgrid.addWidget(self._code_edit, 1, 1)

        rgrid.addWidget(field_label("系列"), 1, 2)
        self._series_edit = QLineEdit()
        self._series_edit.setPlaceholderText("如 机动战士高达 / 战锤40000")
        rgrid.addWidget(self._series_edit, 1, 3)

        rgrid.addWidget(field_label("商品中文名"), 2, 0)
        self._cn_name_edit = QLineEdit()
        self._cn_name_edit.setPlaceholderText("识别后自动填充，也可手动输入后直接搜 Hpoi")
        rgrid.addWidget(self._cn_name_edit, 2, 1, 1, 3)

        rgrid.addWidget(field_label("Hpoi 搜索词"), 3, 0)
        self._search_kw_edit = QLineEdit()
        self._search_kw_edit.setPlaceholderText(
            "Hpoi 关键词，或粘贴 joytoy.com / hpoi.net / hpoi.com 商品链接"
        )
        rgrid.addWidget(self._search_kw_edit, 3, 1, 1, 3)

        search_btn_row = QHBoxLayout()
        search_btn_row.setContentsMargins(0, 0, 0, 0)
        search_btn_row.addStretch()
        self._search_btn = QPushButton("检索官图")
        self._search_btn.clicked.connect(self._on_manual_search)
        search_btn_row.addWidget(self._search_btn)
        rgrid.addLayout(search_btn_row, 4, 1, 1, 3)

        s1_outer.addLayout(rgrid)
        left_layout.addWidget(s1_card)

        # Step 2: Hpoi candidate & 4x 1:1 JPG selector
        s2_card, s2_outer, s2_header = make_card("步骤 2 · 官图词条匹配与 1:1 JPG 详情图挑选")
        self._gallery_hint = wrapping_label("默认自动勾选前 4 张官图")
        s2_header.addWidget(self._gallery_hint)

        self._candidate_list = QListWidget()
        self._candidate_list.setMaximumHeight(120)
        self._candidate_list.currentRowChanged.connect(self._on_candidate_selected)
        self._candidate_list.itemClicked.connect(self._on_candidate_clicked)
        s2_outer.addWidget(self._candidate_list)

        self._gallery_list = QListWidget()
        self._gallery_list.setViewMode(QListWidget.ViewMode.IconMode)
        self._gallery_list.setIconSize(QSize(96, 96))
        self._gallery_list.setGridSize(QSize(118, 130))
        self._gallery_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._gallery_list.setMovement(QListWidget.Movement.Static)
        self._gallery_list.setMinimumHeight(210)
        self._gallery_list.itemChanged.connect(self._on_gallery_item_changed)
        s2_outer.addWidget(self._gallery_list, stretch=1)

        g_ctrl = QHBoxLayout()
        g_ctrl.setSpacing(8)
        g_ctrl.addWidget(field_label("勾选前"))
        self._pick_n_spin = QSpinBox()
        self._pick_n_spin.setRange(1, 20)
        self._pick_n_spin.setValue(self._settings_tab.default_detail_count())
        self._pick_n_spin.setSuffix(" 张")
        g_ctrl.addWidget(self._pick_n_spin)

        pick_btn = QPushButton("应用勾选")
        pick_btn.clicked.connect(self._on_pick_first_n)
        g_ctrl.addWidget(pick_btn)

        uncheck_btn = QPushButton("取消全选")
        uncheck_btn.clicked.connect(self._on_uncheck_all)
        g_ctrl.addWidget(uncheck_btn)
        g_ctrl.addStretch()
        s2_outer.addLayout(g_ctrl)

        self._export_selected_btn = QPushButton("下载并导出所选 1:1 JPG")
        self._export_selected_btn.setObjectName("primaryBtn")
        self._export_selected_btn.clicked.connect(self._on_export_selected)
        s2_outer.addWidget(self._export_selected_btn)

        left_layout.addWidget(s2_card, stretch=1)
        left_scroll.setWidget(left_container)
        splitter.addWidget(left_scroll)

        # ================= RIGHT COLUMN: Step 3 + Step 4 =================
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.setSpacing(12)

        # Step 3: Template fill & draft preview
        s3_card, s3_outer, s3_header = make_card("步骤 3 · 套用发布模板与商品字段预览")
        self._apply_tpl_btn = QPushButton("按模板重新填充")
        self._apply_tpl_btn.setObjectName("linkBtn")
        self._apply_tpl_btn.clicked.connect(self._apply_current_template)
        s3_header.addWidget(self._apply_tpl_btn)

        tgrid = QGridLayout()
        tgrid.setHorizontalSpacing(8)
        tgrid.setVerticalSpacing(7)
        tgrid.setColumnStretch(1, 1)
        tgrid.setColumnStretch(3, 1)

        tgrid.addWidget(field_label("选择发布模板"), 0, 0)
        self._tpl_combo = QComboBox()
        fit_combo(self._tpl_combo, 18)
        self._tpl_combo.currentIndexChanged.connect(self._apply_current_template)
        tgrid.addWidget(self._tpl_combo, 0, 1, 1, 3)

        tgrid.addWidget(field_label("商品标题"), 1, 0)
        title_wrap = QHBoxLayout()
        title_wrap.setContentsMargins(0, 0, 0, 0)
        title_wrap.setSpacing(6)
        self._draft_title_edit = QLineEdit()
        self._draft_title_edit.textChanged.connect(self._update_title_counter)
        title_wrap.addWidget(self._draft_title_edit, stretch=1)
        self._title_len_label = QLabel(f"0/{PDD_TITLE_MAX_LEN}")
        self._title_len_label.setObjectName("hint")
        title_wrap.addWidget(self._title_len_label)
        tgrid.addLayout(title_wrap, 1, 1, 1, 3)

        tgrid.addWidget(field_label("商品类目"), 2, 0)
        self._draft_cat_edit = QLineEdit()
        tgrid.addWidget(self._draft_cat_edit, 2, 1, 1, 3)

        tgrid.addWidget(field_label("拼单价 (元)"), 3, 0)
        self._draft_group_price = QLineEdit()
        tgrid.addWidget(self._draft_group_price, 3, 1)

        tgrid.addWidget(field_label("单买价 (元)"), 3, 2)
        self._draft_single_price = QLineEdit()
        tgrid.addWidget(self._draft_single_price, 3, 3)

        tgrid.addWidget(field_label("市场价 (元)"), 4, 0)
        self._draft_market_price = QLineEdit()
        tgrid.addWidget(self._draft_market_price, 4, 1)

        tgrid.addWidget(field_label("库存"), 4, 2)
        self._draft_stock_spin = QSpinBox()
        self._draft_stock_spin.setRange(0, 999999)
        self._draft_stock_spin.setValue(10)
        tgrid.addWidget(self._draft_stock_spin, 4, 3)

        tgrid.addWidget(field_label("SKU 规格名"), 5, 0)
        self._draft_sku_name = QLineEdit()
        tgrid.addWidget(self._draft_sku_name, 5, 1)

        tgrid.addWidget(field_label("SKU 规格值"), 5, 2)
        self._draft_sku_val = QLineEdit()
        tgrid.addWidget(self._draft_sku_val, 5, 3)

        tgrid.addWidget(field_label("待上传 1:1 图片"), 6, 0)
        img_row = QHBoxLayout()
        img_row.setContentsMargins(0, 0, 0, 0)
        img_row.setSpacing(6)
        self._ready_imgs_label = wrapping_label("尚未导出（可在左侧勾选 4 张官图后点击导出）")
        img_row.addWidget(self._ready_imgs_label, stretch=1)

        add_local_img_btn = QPushButton("补充本地图")
        add_local_img_btn.clicked.connect(self._on_add_local_export_images)
        img_row.addWidget(add_local_img_btn)

        open_export_btn = QPushButton("打开目录")
        open_export_btn.clicked.connect(self._on_open_export_dir)
        img_row.addWidget(open_export_btn)
        tgrid.addLayout(img_row, 6, 1, 1, 3)

        s3_outer.addLayout(tgrid)

        attr_lbl = wrapping_label("自动填充的属性字段（每行「属性名: 值」，发布时按字段匹配）")
        s3_outer.addWidget(attr_lbl)
        self._draft_attrs_edit = QPlainTextEdit()
        self._draft_attrs_edit.setMinimumHeight(78)
        self._draft_attrs_edit.setMaximumHeight(120)
        s3_outer.addWidget(self._draft_attrs_edit)

        desc_lbl = wrapping_label("商品详情描述")
        s3_outer.addWidget(desc_lbl)
        self._draft_desc_edit = QPlainTextEdit()
        self._draft_desc_edit.setFixedHeight(105)
        s3_outer.addWidget(self._draft_desc_edit)

        right_layout.addWidget(s3_card)

        # Step 4: Publish to PDD MMS
        s4_card, s4_outer, s4_header = make_card("步骤 4 · 发布到拼多多商家平台（mms.pinduoduo.com）")
        self._shop_badge = wrapping_label("")
        s4_header.addWidget(self._shop_badge)

        self._auto_submit_check = expand_checkbox(
            QCheckBox("全自动直接提交上架（默认不勾选：自动填表存草稿并保持浏览器打开供您核对）")
        )
        s4_outer.addWidget(self._auto_submit_check)

        pub_row = QHBoxLayout()
        pub_row.setSpacing(10)
        self._publish_btn = QPushButton("发布新商品到拼多多")
        self._publish_btn.setObjectName("primaryBtn")
        self._publish_btn.clicked.connect(self._on_publish_to_pdd)
        pub_row.addWidget(self._publish_btn)

        self._stop_btn = QPushButton("停止当前任务")
        self._stop_btn.setObjectName("dangerBtn")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._on_stop_active)
        pub_row.addWidget(self._stop_btn)
        pub_row.addStretch()
        s4_outer.addLayout(pub_row)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("就绪")
        s4_outer.addWidget(self._progress_bar)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("logView")
        self._log_view.setReadOnly(True)
        self._log_view.setMinimumHeight(130)
        s4_outer.addWidget(self._log_view, stretch=1)

        right_layout.addWidget(s4_card, stretch=1)
        right_scroll.setWidget(right_container)
        splitter.addWidget(right_scroll)
        left_scroll.setMinimumWidth(420)
        right_scroll.setMinimumWidth(420)
        splitter.setSizes([620, 620])

    # ---------- Helpers ----------
    def _log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self._log_view.appendPlainText(f"[{stamp}] {msg}")
        cursor = self._log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self._log_view.setTextCursor(cursor)

    def refresh_shop_badge(self) -> None:
        self._shop_badge.setText(f"当前店铺：{self._pdd_tab.active_profile_summary()}")

    def reload_templates(self) -> None:
        current_id = self._tpl_combo.currentData()
        self._templates = self._store.load_all()
        self._tpl_combo.blockSignals(True)
        self._tpl_combo.clear()
        for tpl in self._templates:
            tag = f"[{tpl.brand_match}] " if tpl.brand_match else ""
            self._tpl_combo.addItem(f"{tag}{tpl.name}", tpl.id)
        if current_id:
            for idx in range(self._tpl_combo.count()):
                if self._tpl_combo.itemData(idx) == current_id:
                    self._tpl_combo.setCurrentIndex(idx)
                    break
        self._tpl_combo.blockSignals(False)
        self._apply_current_template()

    def _current_template(self) -> PublishTemplate | None:
        tid = self._tpl_combo.currentData()
        for tpl in self._templates:
            if tpl.id == tid:
                return tpl
        return self._templates[0] if self._templates else None

    def _update_title_counter(self) -> None:
        length = pdd_title_length(self._draft_title_edit.text())
        self._title_len_label.setText(f"{length}/{PDD_TITLE_MAX_LEN}")
        if length > PDD_TITLE_MAX_LEN:
            self._title_len_label.setStyleSheet("color: #dc2626; font-weight: 600;")
        else:
            self._title_len_label.setStyleSheet("color: #64748b;")

    def _track_worker(self, worker: QThread, *, cancelable: bool = False) -> None:
        self._workers.append(worker)
        if cancelable:
            self._active_cancelable = worker
            self._stop_btn.setEnabled(True)

        def _cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)
            if self._active_cancelable is worker:
                self._active_cancelable = None
                self._stop_btn.setEnabled(False)
            if self._gallery_worker is worker:
                self._gallery_worker = None
            worker.deleteLater()

        worker.finished.connect(_cleanup)

    # ---------- Step 1: Real photos & Recognition ----------
    def _on_add_real_photos(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择商品实拍图片（最多 4 张）",
            "",
            "图片文件 (*.jpg *.jpeg *.png *.webp *.bmp)",
        )
        if files:
            self._add_photo_paths(files)

    def _add_photo_paths(self, paths: list[str]) -> None:
        added = 0
        for p in paths:
            if p not in self._real_photos and len(self._real_photos) < 4:
                self._real_photos.append(p)
                item = QListWidgetItem(Path(p).name[:12])
                pix = QPixmap(p)
                if not pix.isNull():
                    item.setIcon(QIcon(pix.scaled(78, 78, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
                item.setToolTip(p)
                self._photo_list.addItem(item)
                added += 1
        if added:
            self._log(f"已添加 {added} 张商品实拍图（当前共 {len(self._real_photos)} 张）。")

    def _on_clear_real_photos(self) -> None:
        self._real_photos.clear()
        self._photo_list.clear()

    def _on_paste_joytoy_url(self) -> None:
        text = QApplication.clipboard().text().strip()
        if text:
            self._joytoy_url_edit.setText(text)
            if is_joytoy_url(text) or is_hpoi_hobby_url(text):
                self._on_parse_link()

    def _on_parse_link(self) -> None:
        raw = self._joytoy_url_edit.text().strip() or self._search_kw_edit.text().strip()
        hobby_id = parse_hpoi_hobby_id(raw)
        if hobby_id is not None:
            self._joytoy_url_edit.setText(raw)
            self._on_parse_hpoi_link(hobby_id, raw)
            return
        self._on_parse_joytoy()

    def _on_parse_hpoi_link(self, hobby_id: int, raw: str) -> None:
        self._attach_official_candidate = False
        self._joytoy_candidate = None
        self._hpoi_link_fill = True
        self._search_kw_edit.setText(raw)
        candidate = SearchCandidate(
            hobby_id=hobby_id,
            title=f"Hpoi #{hobby_id}",
            cover_url=f"https://www.hpoi.net/hobby/{hobby_id}",
            tags=("Hpoi词条",),
            detail=raw,
            score=100.0,
        )
        self._candidates = [candidate]
        self._rebuild_candidate_list(select_row=0)
        self._log(f"已识别 Hpoi 词条链接，正在读取 #{hobby_id} 的官图与属性...")
        self._on_candidate_selected(0)

    def _on_parse_joytoy(self) -> None:
        raw = self._joytoy_url_edit.text().strip() or self._search_kw_edit.text().strip()
        if not is_joytoy_url(raw):
            QMessageBox.information(
                self,
                "请粘贴商品链接",
                "请粘贴 joytoy.com 商品页，或 Hpoi 词条页，例如：\n"
                "https://www.joytoy.com/products/商品英文名\n"
                "https://www.hpoi.net/hobby/116627\n"
                "https://www.hpoi.com/hobby/116627",
            )
            return
        self._joytoy_url_edit.setText(raw)
        self._joytoy_btn.setEnabled(False)
        self._recognize_btn.setEnabled(False)
        self._attach_official_candidate = False
        self._hpoi_link_fill = False
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setFormat("正在解析暗源官网商品链接...")
        self._log(f"正在读取暗源官网商品：{raw}")

        worker = _JoyToyWorker(raw, self._settings_tab.vision_config())
        worker.finished_ok.connect(self._on_joytoy_done)
        worker.failed.connect(self._on_joytoy_failed)
        worker.finished.connect(self._on_joytoy_worker_finished)
        self._track_worker(worker)
        worker.start()

    def _on_joytoy_worker_finished(self) -> None:
        self._joytoy_btn.setEnabled(True)
        self._recognize_btn.setEnabled(True)

    def _on_joytoy_failed(self, msg: str) -> None:
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("官网解析失败")
        self._log(f"暗源官网解析失败：{msg}")
        QMessageBox.warning(self, "暗源官网解析失败", msg)

    def _on_joytoy_done(self, product: JoyToyProduct, result: RecognitionResult) -> None:
        page = product.to_hobby_page(result.cn_name)
        self._page_cache[page.hobby_id] = page
        self._joytoy_candidate = SearchCandidate(
            hobby_id=page.hobby_id,
            title=f"暗源官网 · {result.cn_name}",
            cover_url=page.images[0] if page.images else "",
            tags=("JOYTOY官网", product.series, product.scale),
            detail=product.url,
            score=100.0,
        )
        self._attach_official_candidate = True
        self._fill_from_recognition(result, search=False)
        self._candidates = [self._joytoy_candidate]
        self._rebuild_candidate_list(select_row=0)
        self._on_candidate_selected(0)
        self._log(
            f"已从暗源官网载入「{product.name}」：货号 {product.sku or '无'}，"
            f"官方图片 {len(page.images)} 张。下方列表第一条为官网原图，其后为 Hpoi 近似词条。"
        )
        keywords = result.effective_keywords()
        if keywords:
            self._start_hpoi_search(keywords, auto_select=False)

    def _fill_from_recognition(self, result: RecognitionResult, *, search: bool) -> None:
        self._recognition = result
        self._brand_combo.setCurrentText(result.brand)
        self._grade_edit.setText(result.grade_or_scale)
        self._code_edit.setText(result.model_code)
        self._series_edit.setText(result.series)
        self._cn_name_edit.setText(result.cn_name)
        self._auto_filled_cn_name = result.cn_name
        keywords = result.effective_keywords()
        self._search_kw_edit.setText(", ".join(keywords[:3]))

        conf_pct = int(round(result.confidence * 100))
        if result.ocr_text:
            preview = " | ".join(line.strip() for line in result.ocr_text.splitlines() if line.strip())[:160]
            self._log(f"本地 OCR 提取文字：{preview}")
        self._log(
            f"识别完成（置信度 {conf_pct}%）：{result.brand} · {result.grade_or_scale} · {result.cn_name}"
            + (f"（{result.notes}）" if result.notes else "")
        )

        best_tpl = self._store.pick_best_for_brand(result.brand, self._templates)
        if best_tpl is not None:
            for idx in range(self._tpl_combo.count()):
                if self._tpl_combo.itemData(idx) == best_tpl.id:
                    self._tpl_combo.setCurrentIndex(idx)
                    break
            self._pick_n_spin.setValue(best_tpl.detail_image_count)

        self._apply_current_template()
        if search:
            self._attach_official_candidate = False
            self._start_hpoi_search(keywords, auto_select=True)

    def _on_recognize(self) -> None:
        if not self._real_photos:
            QMessageBox.information(self, "请先选择实拍图", "请先选择或拖入至少 1 张商品实拍图片。")
            return
        self._attach_official_candidate = False
        self._hpoi_link_fill = False
        self._recognize_btn.setEnabled(False)
        cfg = self._settings_tab.vision_config()
        mode_desc = "本地离线 OCR + DeepSeek 推理" if cfg.mode == "ocr_llm" else "云端多模态视觉识别"
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setFormat(f"正在执行{mode_desc}...")
        self._log(f"开始识别 {len(self._real_photos)} 张实拍图片（模式：{mode_desc}）...")

        worker = _RecognizeWorker(
            list(self._real_photos),
            cfg,
            self._extra_hint_edit.text().strip(),
        )
        worker.finished_result.connect(self._on_recognition_done)
        worker.failed.connect(self._on_recognition_failed)
        worker.finished.connect(lambda: self._recognize_btn.setEnabled(True))
        self._track_worker(worker)
        worker.start()

    def _on_recognition_done(self, result: RecognitionResult) -> None:
        self._fill_from_recognition(result, search=True)

    def _on_recognition_failed(self, msg: str) -> None:
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("识别失败")
        self._log(f"商品识别失败：{msg}")
        QMessageBox.warning(self, "实拍图识别失败", msg)

    # ---------- Step 2: Hpoi Search & Gallery Selection ----------
    def _on_manual_search(self) -> None:
        raw = self._search_kw_edit.text().strip() or self._joytoy_url_edit.text().strip() or self._cn_name_edit.text().strip()
        if is_joytoy_url(raw) or is_hpoi_hobby_url(raw):
            self._joytoy_url_edit.setText(raw)
            self._on_parse_link()
            return
        if not raw:
            QMessageBox.information(self, "请输入搜索词", "请先输入商品关键词、商品链接，或先执行 AI 实拍图识别。")
            return
        self._attach_official_candidate = False
        keywords = [seg.strip() for seg in raw.replace("，", ",").split(",") if seg.strip()]
        self._start_hpoi_search(keywords, auto_select=True)

    def _start_hpoi_search(self, keywords: list[str], *, auto_select: bool = True) -> None:
        self._hpoi_auto_select = auto_select
        self._search_gen += 1
        search_gen = self._search_gen
        self._search_btn.setEnabled(False)
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setFormat("正在 Hpoi 检索对应商品官图词条...")
        self._log(f"正在检索 Hpoi 官图词条：{', '.join(keywords[:3])}")

        worker = _HpoiSearchWorker(
            keywords=keywords,
            brand=self._brand_combo.currentText().strip(),
            grade_or_scale=self._grade_edit.text().strip(),
            model_code=self._code_edit.text().strip(),
        )
        worker.candidates_ready.connect(lambda items, gen=search_gen: self._on_candidates_ready_gen(gen, items))
        worker.failed.connect(lambda msg, gen=search_gen: self._on_search_failed_gen(gen, msg))
        worker.finished.connect(lambda: self._search_btn.setEnabled(True))
        self._track_worker(worker)
        worker.start()

    def _on_candidates_ready_gen(self, gen: int, items: list[SearchCandidate]) -> None:
        if gen != self._search_gen:
            return
        self._on_candidates_ready(items)

    def _on_search_failed_gen(self, gen: int, msg: str) -> None:
        if gen != self._search_gen:
            return
        self._on_search_failed(msg)

    def _candidate_label(self, item: SearchCandidate) -> str:
        if item.hobby_id < 0:
            return item.title
        tags_str = " / ".join(item.tags[:3])
        text = f"#{item.hobby_id}  {item.title}"
        return f"{text}  [{tags_str}]" if tags_str else text

    def _rebuild_candidate_list(self, select_row: int | None) -> None:
        self._candidate_list.blockSignals(True)
        self._candidate_list.clear()
        for item in self._candidates:
            lw_item = QListWidgetItem(self._candidate_label(item))
            lw_item.setToolTip(item.detail or item.url)
            self._candidate_list.addItem(lw_item)
        if select_row is not None and 0 <= select_row < self._candidate_list.count():
            self._candidate_list.setCurrentRow(select_row)
        self._candidate_list.blockSignals(False)

    def _on_candidates_ready(self, items: list[SearchCandidate]) -> None:
        official = self._joytoy_candidate if self._attach_official_candidate else None
        if official is not None:
            items = [official] + [item for item in items if item.hobby_id != official.hobby_id]
        self._candidates = items
        self._rebuild_candidate_list(select_row=0 if items else None)

        hpoi_count = sum(1 for item in items if item.hobby_id > 0)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(100 if items else 0)
        if official is not None:
            self._progress_bar.setFormat(f"暗源官网原图 + {hpoi_count} 个 Hpoi 近似词条")
            self._log(f"Hpoi 近似词条 {hpoi_count} 个已列出。当前仍使用暗源官网原图，可点列表切换。")
        else:
            self._progress_bar.setFormat(f"匹配到 {hpoi_count} 个 Hpoi 词条")
            self._log(f"Hpoi 检索完成：匹配到 {hpoi_count} 个候选词条。")

        if items and self._hpoi_auto_select:
            self._on_candidate_selected(0)

    def _on_search_failed(self, msg: str) -> None:
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("检索失败")
        self._log(msg)

    def _on_candidate_clicked(self, item: QListWidgetItem) -> None:
        row = self._candidate_list.row(item)
        if 0 <= row < len(self._candidates):
            cand = self._candidates[row]
            if self._current_page is None or self._current_page.hobby_id != cand.hobby_id:
                self._on_candidate_selected(row)

    def _on_candidate_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._candidates):
            return
        cand = self._candidates[row]
        self._gallery_req_id += 1
        req_id = self._gallery_req_id

        self._cancel_gallery_worker()

        self._gallery_list.blockSignals(True)
        self._gallery_list.clear()
        self._gallery_list.blockSignals(False)

        cached_page = self._page_cache.get(cand.hobby_id)
        if cached_page is not None:
            self._render_gallery_page(cached_page, from_cache=True)
            self._start_missing_thumbs(cached_page, req_id)
            return

        self._gallery_hint.setText(f"正在加载 #{cand.hobby_id}「{cand.title[:18]}」的官图列表...")
        self._log(f"加载词条「{cand.title}」(#{cand.hobby_id}) 官图与属性...")

        worker = _GalleryFetchWorker(req_id, cand.hobby_id, max_thumbs=16)
        worker.page_ready.connect(self._on_gallery_page_ready)
        worker.thumb_ready.connect(self._on_gallery_thumb_ready)
        worker.failed.connect(self._on_gallery_failed)
        self._gallery_worker = worker
        self._track_worker(worker)
        worker.start()

    def _cancel_gallery_worker(self) -> None:
        worker = self._gallery_worker
        if worker is None:
            return
        try:
            running = worker.isRunning()
        except RuntimeError:
            # finished 之后 deleteLater 会销毁 C++ 对象，Python 包装还留在这里。
            self._gallery_worker = None
            return
        if running and hasattr(worker, "request_cancel"):
            worker.request_cancel()

    def _start_missing_thumbs(self, page: HobbyPage, req_id: int) -> None:
        missing = [(idx, url) for idx, url in enumerate(page.images[:16]) if url not in self._thumb_cache]
        if not missing:
            return
        worker = _ThumbWorker(req_id, missing)
        worker.thumb_ready.connect(self._on_gallery_thumb_ready)
        self._gallery_worker = worker
        self._track_worker(worker)
        worker.start()

    def _on_gallery_failed(self, req_id: int, msg: str) -> None:
        if req_id != self._gallery_req_id:
            return
        self._gallery_hint.setText("加载词条官图失败")
        self._log(msg)

    def _style_gallery_item(self, item: QListWidgetItem, idx: int) -> None:
        checked = item.checkState() == Qt.CheckState.Checked
        item.setText(f"✓ 官图 {idx + 1:02d}" if checked else f"官图 {idx + 1:02d}")
        item.setBackground(QBrush(QColor("#dbeafe")) if checked else QBrush(Qt.BrushStyle.NoBrush))

    def _update_gallery_hint(self) -> None:
        if self._current_page is None:
            return
        checked_cnt = len(self._selected_gallery_urls())
        shown = self._gallery_list.count()
        total = len(self._current_page.images)
        source = "暗源官网" if self._current_page.hobby_id < 0 else f"#{self._current_page.hobby_id}"
        self._gallery_hint.setText(f"{source} · 共 {total} 张官图（展示前 {shown} 张，已选 {checked_cnt} 张）")

    def _on_gallery_item_changed(self, item: QListWidgetItem) -> None:
        idx = self._gallery_list.row(item)
        if idx < 0:
            return
        self._gallery_list.blockSignals(True)
        self._style_gallery_item(item, idx)
        self._gallery_list.blockSignals(False)
        self._update_gallery_hint()

    def _render_gallery_page(self, page: HobbyPage, *, from_cache: bool = False) -> None:
        self._current_page = page
        self._gallery_list.blockSignals(True)
        self._gallery_list.clear()
        pick_n = self._pick_n_spin.value()
        display_urls = page.images[:16]
        for idx, url in enumerate(display_urls):
            item = QListWidgetItem()
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if idx < pick_n else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, url)
            item.setToolTip(url)
            self._style_gallery_item(item, idx)
            cached_thumb = self._thumb_cache.get(url)
            if cached_thumb:
                pix = QPixmap()
                if pix.loadFromData(cached_thumb):
                    item.setIcon(
                        QIcon(
                            pix.scaled(
                                96,
                                96,
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation,
                            )
                        )
                    )
            self._gallery_list.addItem(item)
        self._gallery_list.blockSignals(False)

        self._update_gallery_hint()
        cur_cn = self._cn_name_edit.text().strip()
        if not cur_cn or cur_cn == self._auto_filled_cn_name:
            self._cn_name_edit.setText(page.title)
            self._auto_filled_cn_name = page.title
        if not from_cache:
            self._log(f"已加载「{page.title}」(#{page.hobby_id}) 共 {len(page.images)} 张官图，并提取到 {len(page.attributes)} 项 Hpoi 属性。")
        if page.hobby_id > 0:
            self._refresh_candidate_title(page)
            if self._hpoi_link_fill:
                self._apply_hpoi_page_fields(page)
        self._apply_current_template()

    def _refresh_candidate_title(self, page: HobbyPage) -> None:
        for idx, cand in enumerate(self._candidates):
            if cand.hobby_id != page.hobby_id or cand.title == page.title:
                continue
            self._candidates[idx] = SearchCandidate(
                hobby_id=cand.hobby_id,
                title=page.title,
                cover_url=cand.cover_url,
                tags=cand.tags,
                detail=cand.detail,
                score=cand.score,
            )
            item = self._candidate_list.item(idx)
            if item is not None:
                item.setText(self._candidate_label(self._candidates[idx]))

    def _apply_hpoi_page_fields(self, page: HobbyPage) -> None:
        attrs = page.attributes
        maker = attrs.get("制作") or attrs.get("厂商") or attrs.get("生产厂商") or ""
        maker_l = maker.lower()
        if "万代" in maker or "bandai" in maker_l:
            self._brand_combo.setCurrentText("万代")
        elif "暗源" in maker or "joytoy" in maker_l:
            self._brand_combo.setCurrentText("暗源")
        elif maker:
            self._brand_combo.setCurrentText(maker)
        scale = attrs.get("比例") or attrs.get("规格") or ""
        series_grade = attrs.get("系列") or ""
        if scale:
            self._grade_edit.setText(scale if not series_grade or series_grade in scale else f"{series_grade} {scale}")
        elif series_grade:
            self._grade_edit.setText(series_grade)
        work = attrs.get("作品") or attrs.get("原作") or ""
        if work:
            self._series_edit.setText(work)
        code = attrs.get("货号") or attrs.get("编号") or ""
        if code:
            self._code_edit.setText(code)

    def _on_gallery_page_ready(self, req_id: int, page: HobbyPage) -> None:
        self._page_cache[page.hobby_id] = page
        if req_id != self._gallery_req_id:
            return
        self._render_gallery_page(page, from_cache=False)

    def _on_gallery_thumb_ready(self, req_id: int, idx: int, url: str, thumb_bytes: bytes) -> None:
        self._thumb_cache[url] = thumb_bytes
        if req_id != self._gallery_req_id:
            return
        if 0 <= idx < self._gallery_list.count():
            item = self._gallery_list.item(idx)
            if item.data(Qt.ItemDataRole.UserRole) != url:
                return
            pix = QPixmap()
            if pix.loadFromData(thumb_bytes):
                self._gallery_list.blockSignals(True)
                item.setIcon(
                    QIcon(pix.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                )
                self._gallery_list.blockSignals(False)

    def _on_pick_first_n(self) -> None:
        n = self._pick_n_spin.value()
        self._gallery_list.blockSignals(True)
        for idx in range(self._gallery_list.count()):
            item = self._gallery_list.item(idx)
            item.setCheckState(Qt.CheckState.Checked if idx < n else Qt.CheckState.Unchecked)
            self._style_gallery_item(item, idx)
        self._gallery_list.blockSignals(False)
        self._update_gallery_hint()

    def _on_uncheck_all(self) -> None:
        self._gallery_list.blockSignals(True)
        for idx in range(self._gallery_list.count()):
            item = self._gallery_list.item(idx)
            item.setCheckState(Qt.CheckState.Unchecked)
            self._style_gallery_item(item, idx)
        self._gallery_list.blockSignals(False)
        self._update_gallery_hint()

    def _selected_gallery_urls(self) -> list[str]:
        urls: list[str] = []
        for idx in range(self._gallery_list.count()):
            item = self._gallery_list.item(idx)
            if item.checkState() == Qt.CheckState.Checked:
                url = str(item.data(Qt.ItemDataRole.UserRole) or "")
                if url:
                    urls.append(url)
        return urls

    def _on_export_selected(self) -> None:
        selected_urls = self._selected_gallery_urls()
        tpl = self._current_template()
        sources: list[str] = []
        if tpl and tpl.use_real_photo_as_cover and self._real_photos:
            sources.append(self._real_photos[0])
        sources.extend(selected_urls)

        if not sources:
            QMessageBox.information(self, "未勾选官图", "请先在官图网格中勾选至少 1 张详情图。")
            return

        title_part = self._cn_name_edit.text().strip() or (self._current_page.title if self._current_page else "product")
        hid = self._current_page.hobby_id if self._current_page else 0
        folder_name = safe_dirname(title_part, abs(hid)) if hid else f"{safe_dirname(title_part, 0)}_1x1"
        out_dir = str(Path(self._settings_tab.workbench_out_dir()) / folder_name)
        options = self._settings_tab.workbench_export_options()

        self._export_selected_btn.setEnabled(False)
        self._progress_bar.setRange(0, len(sources))
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat(f"正在导出 0/{len(sources)} 张 1:1 JPG...")
        self._log(f"开始导出 {len(sources)} 张 1:1 JPG 详情图至：{out_dir}")

        worker = _SelectedExportWorker(sources, out_dir, options)
        worker.event_emitted.connect(self._on_export_event)
        worker.done_results.connect(self._on_export_done)
        worker.failed.connect(self._on_export_failed)
        worker.finished.connect(lambda: self._export_selected_btn.setEnabled(True))
        self._track_worker(worker, cancelable=True)
        worker.start()

    def _on_export_event(self, event: PipelineEvent) -> None:
        if event.kind in {"image_done", "image_error"} and event.total_count > 0:
            self._progress_bar.setRange(0, event.total_count)
            self._progress_bar.setValue(event.done_count)
            self._progress_bar.setFormat(f"导出 1:1 JPG：{event.done_count}/{event.total_count}")
            if event.kind == "image_error":
                self._log(f"  图片导出失败：{event.message}")

    def _on_export_done(self, results: list[ExportResult], out_dir: str) -> None:
        self._exported_images = [r.path for r in results]
        self._last_export_dir = out_dir
        total_bytes = sum(r.size for r in results)
        self._ready_imgs_label.setText(f"已就绪 {len(results)} 张 1:1 JPG（共 {format_bytes(total_bytes)}）")
        self._progress_bar.setFormat(f"已导出 {len(results)} 张 1:1 JPG")
        self._log(f"1:1 JPG 详情图导出完成：共 {len(results)} 张（{format_bytes(total_bytes)}）-> {out_dir}")

    def _on_export_failed(self, msg: str) -> None:
        self._progress_bar.setFormat("导出失败")
        self._log(msg)
        QMessageBox.warning(self, "导出失败", msg)

    def _on_add_local_export_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "补充本地 JPG/PNG 图片作为发布用图",
            "",
            "图片文件 (*.jpg *.jpeg *.png *.webp)",
        )
        if not files:
            return
        for f in files:
            if f not in self._exported_images:
                self._exported_images.append(f)
        self._ready_imgs_label.setText(f"已就绪 {len(self._exported_images)} 张本地图片")
        self._log(f"已手动补充 {len(files)} 张本地图片，当前共 {len(self._exported_images)} 张待上传。")

    def _on_open_export_dir(self) -> None:
        target = Path(self._last_export_dir or self._settings_tab.workbench_out_dir())
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ---------- Step 3: Template Fill ----------
    def _apply_current_template(self) -> None:
        tpl = self._current_template()
        if tpl is None:
            return
        overrides = {
            "brand": self._brand_combo.currentText().strip(),
            "grade_or_scale": self._grade_edit.text().strip(),
            "model_code": self._code_edit.text().strip(),
            "series": self._series_edit.text().strip(),
            "cn_name": self._cn_name_edit.text().strip(),
        }
        # Only pass non-empty overrides so Hpoi attributes still fill missing fields.
        clean_overrides = {k: v for k, v in overrides.items() if v}
        ctx = build_product_context(self._recognition, self._current_page, overrides=clean_overrides)
        draft = render_draft(tpl, ctx, main_images=self._exported_images, detail_images=self._exported_images)

        self._draft_title_edit.setText(draft.title)
        self._draft_cat_edit.setText(" > ".join(draft.category_path))
        self._draft_group_price.setText(draft.group_price)
        self._draft_single_price.setText(draft.single_price)
        self._draft_market_price.setText(draft.market_price)
        self._draft_stock_spin.setValue(draft.stock)
        self._draft_sku_name.setText(draft.sku_spec_name)
        self._draft_sku_val.setText(draft.sku_spec_value)
        self._rendered_attrs = dict(draft.attributes)
        self._draft_attrs_edit.setPlainText("\n".join(f"{k}: {v}" for k, v in draft.attributes.items()))
        self._draft_desc_edit.setPlainText(draft.description)
        self._update_title_counter()

    def _build_live_draft(self) -> PublishDraft:
        tpl = self._current_template() or PublishTemplate(id="ad-hoc", name="临时模板")
        cat_path = [seg.strip() for seg in self._draft_cat_edit.text().replace("＞", ">").split(">") if seg.strip()]
        attrs: dict[str, str] = {}
        for line in self._draft_attrs_edit.toPlainText().splitlines():
            line = line.strip()
            if not line:
                continue
            if ":" in line:
                k, v = line.split(":", 1)
            elif "：" in line:
                k, v = line.split("：", 1)
            else:
                continue
            if k.strip() and v.strip():
                attrs[k.strip()] = v.strip()

        return PublishDraft(
            template_id=tpl.id,
            template_name=tpl.name,
            title=self._draft_title_edit.text().strip(),
            category_path=cat_path or tpl.category_path,
            group_price=self._draft_group_price.text().strip() or tpl.group_price,
            single_price=self._draft_single_price.text().strip() or tpl.single_price,
            market_price=self._draft_market_price.text().strip(),
            stock=self._draft_stock_spin.value(),
            sku_spec_name=self._draft_sku_name.text().strip() or tpl.sku_spec_name,
            sku_spec_value=self._draft_sku_val.text().strip() or self._draft_title_edit.text().strip(),
            shipping_template=tpl.shipping_template,
            ship_within_hours=tpl.ship_within_hours,
            goods_type=tpl.goods_type,
            second_hand=tpl.second_hand,
            seven_day_return=tpl.seven_day_return,
            fake_one_pay_ten=tpl.fake_one_pay_ten,
            attributes=attrs,
            description=self._draft_desc_edit.toPlainText().strip(),
            main_images=list(self._exported_images),
            detail_images=list(self._exported_images),
        )

    # ---------- Step 4: Publish to PDD ----------
    def _on_publish_to_pdd(self) -> None:
        draft = self._build_live_draft()
        if not draft.title:
            QMessageBox.information(self, "请先填写商品标题", "商品标题不能为空，请先识别商品或按模板填充。")
            return
        if not draft.main_images:
            ans = QMessageBox.question(
                self,
                "尚未导出 1:1 详情图",
                "当前待上传的 1:1 JPG 图片为空。是否继续打开拼多多发品页仅填充文字字段？",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        self._publish_btn.setEnabled(False)
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setFormat("正在执行拼多多商家后台自动发品...")
        self._log(
            f"开始发布商品「{draft.title}」（主图/详情图 {len(draft.main_images)} 张，模板：{draft.template_name}）"
        )

        worker = _PddPublishWorker(
            profile_id=self._pdd_tab.active_profile_id(),
            channel=self._pdd_tab.preferred_channel(),
            draft=draft,
            auto_submit=self._auto_submit_check.isChecked(),
        )
        worker.event_emitted.connect(self._on_pdd_event)
        worker.finished.connect(self._on_publish_finished)
        self._track_worker(worker, cancelable=True)
        worker.start()

    def _on_pdd_event(self, event: PddEvent) -> None:
        if event.message:
            self._log(event.message)
        if event.kind == "done" and event.report is not None:
            rep = event.report
            if rep.filled_fields:
                self._log(f"  已自动填充：{'、'.join(rep.filled_fields)}")
            if rep.skipped_fields:
                self._log(f"  需在浏览器核对/补全：{'；'.join(rep.skipped_fields)}")
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(100)
            self._progress_bar.setFormat("发品表单填充完成")
        elif event.kind == "error":
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(0)
            self._progress_bar.setFormat("发布中止")

    def _on_publish_finished(self) -> None:
        self._publish_btn.setEnabled(True)
        self.refresh_shop_badge()

    def _on_stop_active(self) -> None:
        if self._active_cancelable is not None and hasattr(self._active_cancelable, "request_cancel"):
            self._active_cancelable.request_cancel()
            self._stop_btn.setEnabled(False)
            self._log("已请求停止当前后台任务...")

    def shutdown(self) -> None:
        for worker in list(self._workers):
            if hasattr(worker, "request_cancel"):
                worker.request_cancel()
            if worker.isRunning():
                worker.wait(4000)
