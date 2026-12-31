"""Reusable Pinduoduo product publish template management tab."""

from __future__ import annotations

import uuid

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from hpoi_dl.templates import AVAILABLE_PLACEHOLDERS, PublishTemplate, TemplateStore
from hpoi_dl.ui import field_label, fit_combo, make_card, wrapping_label


class TemplateTab(QWidget):
    """Create, edit, duplicate, delete, import, and export reusable publish templates."""

    templates_changed = Signal()

    def __init__(self, store: TemplateStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._templates: list[PublishTemplate] = []
        self._current_id: str | None = None

        self._build_ui()
        self.reload_templates()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        layout.addWidget(splitter, stretch=1)

        # Left card: Template list
        lcard, louter, _ = make_card("已保存模板（一次配置，长期复用）")
        self._list_widget = QListWidget()
        self._list_widget.currentRowChanged.connect(self._on_row_selected)
        louter.addWidget(self._list_widget, stretch=1)

        lbtns1 = QHBoxLayout()
        new_btn = QPushButton("新建")
        new_btn.clicked.connect(self._on_new)
        dup_btn = QPushButton("复制")
        dup_btn.clicked.connect(self._on_duplicate)
        del_btn = QPushButton("删除")
        del_btn.setObjectName("dangerBtn")
        del_btn.clicked.connect(self._on_delete)
        lbtns1.addWidget(new_btn)
        lbtns1.addWidget(dup_btn)
        lbtns1.addWidget(del_btn)
        louter.addLayout(lbtns1)

        lbtns2 = QHBoxLayout()
        imp_btn = QPushButton("导入 JSON")
        imp_btn.clicked.connect(self._on_import)
        exp_btn = QPushButton("导出 JSON")
        exp_btn.clicked.connect(self._on_export)
        lbtns2.addWidget(imp_btn)
        lbtns2.addWidget(exp_btn)
        louter.addLayout(lbtns2)

        splitter.addWidget(lcard)

        # Right card: Scrollable editor
        rcard, router, rheader = make_card("模板字段编辑")
        self._save_btn = QPushButton("保存当前模板")
        self._save_btn.setObjectName("primaryBtn")
        self._save_btn.clicked.connect(self._on_save)
        rheader.addWidget(self._save_btn)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        editor = QWidget()
        elayout = QVBoxLayout(editor)
        elayout.setContentsMargins(2, 2, 8, 2)
        elayout.setSpacing(10)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        grid.addWidget(field_label("模板名称"), 0, 0)
        self._name_edit = QLineEdit()
        grid.addWidget(self._name_edit, 0, 1)

        grid.addWidget(field_label("适用品牌"), 0, 2)
        self._brand_combo = QComboBox()
        self._brand_combo.setEditable(True)
        self._brand_combo.addItems(["", "万代", "暗源"])
        fit_combo(self._brand_combo, 8)
        grid.addWidget(self._brand_combo, 0, 3)

        grid.addWidget(field_label("拼多多类目路径"), 1, 0)
        self._category_edit = QLineEdit()
        self._category_edit.setPlaceholderText("用 > 分隔，如：玩具乐器 > 模型 > 高达模型")
        grid.addWidget(self._category_edit, 1, 1, 1, 3)

        grid.addWidget(field_label("商品标题模板"), 2, 0)
        self._title_edit = QLineEdit()
        self._title_edit.setPlaceholderText("支持占位符，如：正版{brand} {grade_or_scale} {cn_name} {model_code}")
        grid.addWidget(self._title_edit, 2, 1, 1, 3)

        # Placeholder quick-insert bar
        grid.addWidget(field_label("快捷占位符"), 3, 0)
        ph_wrap = QVBoxLayout()
        ph_wrap.setContentsMargins(0, 0, 0, 0)
        ph_wrap.setSpacing(4)
        ph_row1 = QHBoxLayout()
        ph_row1.setContentsMargins(0, 0, 0, 0)
        ph_row1.setSpacing(4)
        ph_row2 = QHBoxLayout()
        ph_row2.setContentsMargins(0, 0, 0, 0)
        ph_row2.setSpacing(4)
        for idx, (token, tip) in enumerate(AVAILABLE_PLACEHOLDERS[:7]):
            btn = QPushButton(token)
            btn.setObjectName("linkBtn")
            btn.setToolTip(f"点击插入到标题模板：{tip}")
            btn.clicked.connect(lambda _=False, t=token: self._title_edit.insert(t))
            (ph_row1 if idx < 4 else ph_row2).addWidget(btn)
        ph_row1.addStretch()
        ph_row2.addStretch()
        ph_wrap.addLayout(ph_row1)
        ph_wrap.addLayout(ph_row2)
        grid.addLayout(ph_wrap, 3, 1, 1, 3)

        grid.addWidget(field_label("拼单价 (元)"), 4, 0)
        self._group_price_edit = QLineEdit()
        grid.addWidget(self._group_price_edit, 4, 1)

        grid.addWidget(field_label("单买价 (元)"), 4, 2)
        self._single_price_edit = QLineEdit()
        grid.addWidget(self._single_price_edit, 4, 3)

        grid.addWidget(field_label("市场参考价"), 5, 0)
        self._market_price_edit = QLineEdit()
        grid.addWidget(self._market_price_edit, 5, 1)

        grid.addWidget(field_label("默认库存"), 5, 2)
        self._stock_spin = QSpinBox()
        self._stock_spin.setRange(0, 999999)
        self._stock_spin.setValue(10)
        grid.addWidget(self._stock_spin, 5, 3)

        grid.addWidget(field_label("SKU 规格名"), 6, 0)
        self._sku_name_edit = QLineEdit()
        grid.addWidget(self._sku_name_edit, 6, 1)

        grid.addWidget(field_label("SKU 规格值模板"), 6, 2)
        self._sku_val_edit = QLineEdit()
        grid.addWidget(self._sku_val_edit, 6, 3)

        grid.addWidget(field_label("运费模板名称"), 7, 0)
        self._shipping_edit = QLineEdit()
        grid.addWidget(self._shipping_edit, 7, 1)

        grid.addWidget(field_label("承诺发货时效"), 7, 2)
        self._ship_hours_spin = QSpinBox()
        self._ship_hours_spin.setRange(12, 720)
        self._ship_hours_spin.setSingleStep(12)
        self._ship_hours_spin.setValue(48)
        self._ship_hours_spin.setSuffix(" 小时")
        grid.addWidget(self._ship_hours_spin, 7, 3)

        grid.addWidget(field_label("默认详情图张数"), 8, 0)
        self._detail_count_spin = QSpinBox()
        self._detail_count_spin.setRange(1, 20)
        self._detail_count_spin.setValue(4)
        self._detail_count_spin.setSuffix(" 张")
        grid.addWidget(self._detail_count_spin, 8, 1)

        grid.addWidget(field_label("商品类型"), 8, 2)
        self._goods_type_combo = QComboBox()
        self._goods_type_combo.addItems(["普通商品", "预售商品"])
        fit_combo(self._goods_type_combo, 8)
        grid.addWidget(self._goods_type_combo, 8, 3)

        elayout.addLayout(grid)

        flags_row = QHBoxLayout()
        flags_row.setSpacing(16)
        self._seven_day_check = QCheckBox("支持 7 天无理由退换")
        self._fake_ten_check = QCheckBox("支持假一赔十")
        flags_row.addWidget(self._seven_day_check)
        flags_row.addWidget(self._fake_ten_check)
        flags_row.addStretch()
        elayout.addLayout(flags_row)

        flags_row2 = QHBoxLayout()
        flags_row2.setSpacing(16)
        self._second_hand_check = QCheckBox("二手商品")
        self._real_cover_check = QCheckBox("将实拍图作为首张主图")
        flags_row2.addWidget(self._second_hand_check)
        flags_row2.addWidget(self._real_cover_check)
        flags_row2.addStretch()
        elayout.addLayout(flags_row2)

        # Attributes table
        attr_header = QHBoxLayout()
        attr_title = wrapping_label("拼多多商品属性键值对（值支持 {brand} / {model_code} / {scale} / {material} 等占位符）")
        attr_header.addWidget(attr_title, stretch=1)
        attr_header.addStretch()
        add_attr_btn = QPushButton("添加属性")
        add_attr_btn.setObjectName("linkBtn")
        add_attr_btn.clicked.connect(self._on_add_attr_row)
        del_attr_btn = QPushButton("删除选中")
        del_attr_btn.setObjectName("linkBtn")
        del_attr_btn.clicked.connect(self._on_del_attr_row)
        attr_header.addWidget(add_attr_btn)
        attr_header.addWidget(del_attr_btn)
        elayout.addLayout(attr_header)

        self._attr_table = QTableWidget(0, 2)
        self._attr_table.setHorizontalHeaderLabels(["属性名（如：品牌 / 型号 / 比例）", "属性值模板"])
        self._attr_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._attr_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._attr_table.setMinimumHeight(140)
        elayout.addWidget(self._attr_table)

        desc_label = wrapping_label("商品详情描述模板（所有占位符均可用）")
        elayout.addWidget(desc_label)

        self._desc_edit = QPlainTextEdit()
        self._desc_edit.setMinimumHeight(110)
        elayout.addWidget(self._desc_edit)

        notes_label = wrapping_label("模板备注")
        elayout.addWidget(notes_label)
        self._notes_edit = QLineEdit()
        elayout.addWidget(self._notes_edit)

        scroll.setWidget(editor)
        router.addWidget(scroll, stretch=1)
        splitter.addWidget(rcard)
        lcard.setMinimumWidth(220)
        rcard.setMinimumWidth(420)
        splitter.setSizes([280, 760])

    def reload_templates(self, select_id: str | None = None) -> None:
        self._templates = self._store.load_all()
        self._list_widget.blockSignals(True)
        self._list_widget.clear()
        target_row = 0
        for idx, tpl in enumerate(self._templates):
            brand_tag = f"[{tpl.brand_match}] " if tpl.brand_match else ""
            item = QListWidgetItem(f"{brand_tag}{tpl.name}")
            item.setData(Qt.ItemDataRole.UserRole, tpl.id)
            self._list_widget.addItem(item)
            if select_id and tpl.id == select_id:
                target_row = idx
        self._list_widget.blockSignals(False)
        if self._templates:
            self._list_widget.setCurrentRow(target_row)
            self._load_into_form(self._templates[target_row])

    def _on_row_selected(self, row: int) -> None:
        if 0 <= row < len(self._templates):
            self._load_into_form(self._templates[row])

    def _load_into_form(self, tpl: PublishTemplate) -> None:
        self._current_id = tpl.id
        self._name_edit.setText(tpl.name)
        self._brand_combo.setCurrentText(tpl.brand_match)
        self._category_edit.setText(" > ".join(tpl.category_path))
        self._title_edit.setText(tpl.title_template)
        self._group_price_edit.setText(tpl.group_price)
        self._single_price_edit.setText(tpl.single_price)
        self._market_price_edit.setText(tpl.market_price)
        self._stock_spin.setValue(tpl.stock)
        self._sku_name_edit.setText(tpl.sku_spec_name)
        self._sku_val_edit.setText(tpl.sku_spec_value_template)
        self._shipping_edit.setText(tpl.shipping_template)
        self._ship_hours_spin.setValue(tpl.ship_within_hours)
        self._detail_count_spin.setValue(tpl.detail_image_count)
        self._goods_type_combo.setCurrentText(tpl.goods_type)
        self._seven_day_check.setChecked(tpl.seven_day_return)
        self._fake_ten_check.setChecked(tpl.fake_one_pay_ten)
        self._second_hand_check.setChecked(tpl.second_hand)
        self._real_cover_check.setChecked(tpl.use_real_photo_as_cover)
        self._desc_edit.setPlainText(tpl.description_template)
        self._notes_edit.setText(tpl.extra_notes)

        self._attr_table.setRowCount(0)
        for k, v in tpl.attributes.items():
            row = self._attr_table.rowCount()
            self._attr_table.insertRow(row)
            self._attr_table.setItem(row, 0, QTableWidgetItem(k))
            self._attr_table.setItem(row, 1, QTableWidgetItem(v))

    def _collect_form(self) -> PublishTemplate:
        attrs: dict[str, str] = {}
        for row in range(self._attr_table.rowCount()):
            k_item = self._attr_table.item(row, 0)
            v_item = self._attr_table.item(row, 1)
            k = k_item.text().strip() if k_item else ""
            v = v_item.text().strip() if v_item else ""
            if k:
                attrs[k] = v

        cat_raw = self._category_edit.text().strip()
        cat_path = [seg.strip() for seg in cat_raw.replace("＞", ">").split(">") if seg.strip()]

        return PublishTemplate(
            id=self._current_id or f"tpl-{uuid.uuid4().hex[:8]}",
            name=self._name_edit.text().strip() or "未命名模板",
            brand_match=self._brand_combo.currentText().strip(),
            category_path=cat_path or ["玩具乐器", "模型", "高达模型"],
            title_template=self._title_edit.text().strip() or "{brand} {cn_name}",
            description_template=self._desc_edit.toPlainText().strip(),
            group_price=self._group_price_edit.text().strip() or "199.00",
            single_price=self._single_price_edit.text().strip() or "219.00",
            market_price=self._market_price_edit.text().strip(),
            stock=self._stock_spin.value(),
            sku_spec_name=self._sku_name_edit.text().strip() or "款式",
            sku_spec_value_template=self._sku_val_edit.text().strip() or "{cn_name}",
            shipping_template=self._shipping_edit.text().strip() or "全国包邮",
            ship_within_hours=self._ship_hours_spin.value(),
            goods_type=self._goods_type_combo.currentText().strip() or "普通商品",
            second_hand=self._second_hand_check.isChecked(),
            seven_day_return=self._seven_day_check.isChecked(),
            fake_one_pay_ten=self._fake_ten_check.isChecked(),
            detail_image_count=self._detail_count_spin.value(),
            use_real_photo_as_cover=self._real_cover_check.isChecked(),
            attributes=attrs,
            extra_notes=self._notes_edit.text().strip(),
        )

    def _on_add_attr_row(self) -> None:
        row = self._attr_table.rowCount()
        self._attr_table.insertRow(row)
        self._attr_table.setItem(row, 0, QTableWidgetItem(""))
        self._attr_table.setItem(row, 1, QTableWidgetItem(""))
        self._attr_table.setCurrentCell(row, 0)

    def _on_del_attr_row(self) -> None:
        row = self._attr_table.currentRow()
        if row >= 0:
            self._attr_table.removeRow(row)

    def _on_save(self) -> None:
        tpl = self._collect_form()
        self._store.upsert(tpl)
        self.reload_templates(select_id=tpl.id)
        self.templates_changed.emit()
        QMessageBox.information(self, "保存成功", f"模板「{tpl.name}」已保存，后续发品可直接套用。")

    def _on_new(self) -> None:
        new_tpl = PublishTemplate(id=f"tpl-{uuid.uuid4().hex[:8]}", name="新建商品发布模板")
        self._store.upsert(new_tpl)
        self.reload_templates(select_id=new_tpl.id)
        self.templates_changed.emit()

    def _on_duplicate(self) -> None:
        src = self._collect_form()
        dup = PublishTemplate.from_dict(src.to_dict())
        dup.id = f"tpl-{uuid.uuid4().hex[:8]}"
        dup.name = f"{src.name} - 副本"
        self._store.upsert(dup)
        self.reload_templates(select_id=dup.id)
        self.templates_changed.emit()

    def _on_delete(self) -> None:
        if not self._current_id:
            return
        ans = QMessageBox.question(self, "确认删除模板", f"确定删除模板「{self._name_edit.text().strip()}」吗？")
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._store.delete(self._current_id)
        self.reload_templates()
        self.templates_changed.emit()

    def _on_import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入发布模板 JSON", "", "JSON 文件 (*.json)")
        if not path:
            return
        try:
            self._store.import_from_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导入失败", f"无法导入模板：{exc}")
            return
        self.reload_templates()
        self.templates_changed.emit()
        QMessageBox.information(self, "导入成功", "已合并导入发布模板。")

    def _on_export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出发布模板 JSON", "pdd_templates.json", "JSON 文件 (*.json)")
        if not path:
            return
        try:
            self._store.export_to_file(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "导出失败", f"无法导出模板：{exc}")
            return
        QMessageBox.information(self, "导出成功", f"模板已导出至：{path}")
