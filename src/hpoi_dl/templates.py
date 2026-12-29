"""Reusable Pinduoduo product publish templates, local JSON persistence, and draft rendering."""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from hpoi_dl.parser import HobbyPage
from hpoi_dl.secrets import app_data_dir
from hpoi_dl.vision import RecognitionResult

PDD_TITLE_MAX_LEN = 60

AVAILABLE_PLACEHOLDERS: list[tuple[str, str]] = [
    ("{brand}", "品牌（如 万代 / 暗源）"),
    ("{product_type}", "品类（如 拼装模型 / 可动手办）"),
    ("{cn_name}", "商品中文名"),
    ("{en_name}", "原名 / 英文日文名"),
    ("{series}", "作品 / 系列（如 机动战士高达 / 战锤40000）"),
    ("{grade_or_scale}", "等级 / 比例（如 RG 1/144 / 1/18）"),
    ("{model_code}", "机体编号 / 厂商货号（如 RX-78-2）"),
    ("{scale}", "比例（如 1/144 / 1/18）"),
    ("{size}", "尺寸（如 H=180mm）"),
    ("{material}", "材质（如 PS / ABS / PVC）"),
    ("{manufacturer}", "制作厂商（如 BANDAI SPIRITS / JOYTOY暗源）"),
    ("{release_date}", "发售/出货日期"),
    ("{ref_price}", "官方参考定价"),
    ("{highlights}", "实拍特征 / 卖点"),
]

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


@dataclass
class PublishTemplate:
    id: str
    name: str
    brand_match: str = ""
    category_path: list[str] = field(default_factory=lambda: ["玩具乐器", "模型", "高达模型"])
    title_template: str = "正版{brand} {grade_or_scale} {cn_name} {model_code} {product_type}"
    description_template: str = (
        "品牌：{brand}（{manufacturer}）\n"
        "名称：{cn_name}\n"
        "系列：{series}\n"
        "等级/比例：{grade_or_scale}\n"
        "型号：{model_code}\n"
        "材质：{material}\n"
        "说明：正版全新，发货前仔细加固包装。"
    )
    group_price: str = "199.00"
    single_price: str = "219.00"
    market_price: str = "299.00"
    stock: int = 10
    sku_spec_name: str = "款式"
    sku_spec_value_template: str = "{cn_name}【正版现货】"
    shipping_template: str = "全国包邮"
    ship_within_hours: int = 48
    goods_type: str = "普通商品"
    second_hand: bool = False
    seven_day_return: bool = True
    fake_one_pay_ten: bool = True
    detail_image_count: int = 4
    use_real_photo_as_cover: bool = False
    attributes: dict[str, str] = field(default_factory=dict)
    extra_notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PublishTemplate:
        raw_cat = data.get("category_path")
        if isinstance(raw_cat, str):
            cat_list = [seg.strip() for seg in re.split(r"[>/＞,，]+", raw_cat) if seg.strip()]
        elif isinstance(raw_cat, list):
            cat_list = [str(seg).strip() for seg in raw_cat if str(seg).strip()]
        else:
            cat_list = ["玩具乐器", "模型", "高达模型"]

        raw_attrs = data.get("attributes")
        attrs = (
            {str(k).strip(): str(v).strip() for k, v in raw_attrs.items() if str(k).strip()}
            if isinstance(raw_attrs, dict)
            else {}
        )

        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:10]),
            name=str(data.get("name") or "未命名模板").strip(),
            brand_match=str(data.get("brand_match") or "").strip(),
            category_path=cat_list,
            title_template=str(data.get("title_template") or "{brand} {cn_name}"),
            description_template=str(data.get("description_template") or ""),
            group_price=str(data.get("group_price") or "199.00").strip(),
            single_price=str(data.get("single_price") or "219.00").strip(),
            market_price=str(data.get("market_price") or "").strip(),
            stock=max(0, int(data.get("stock", 10))),
            sku_spec_name=str(data.get("sku_spec_name") or "款式").strip(),
            sku_spec_value_template=str(data.get("sku_spec_value_template") or "{cn_name}").strip(),
            shipping_template=str(data.get("shipping_template") or "全国包邮").strip(),
            ship_within_hours=int(data.get("ship_within_hours", 48)),
            goods_type=str(data.get("goods_type") or "普通商品").strip(),
            second_hand=bool(data.get("second_hand", False)),
            seven_day_return=bool(data.get("seven_day_return", True)),
            fake_one_pay_ten=bool(data.get("fake_one_pay_ten", True)),
            detail_image_count=max(1, min(20, int(data.get("detail_image_count", 4)))),
            use_real_photo_as_cover=bool(data.get("use_real_photo_as_cover", False)),
            attributes=attrs,
            extra_notes=str(data.get("extra_notes") or ""),
        )


@dataclass
class PublishDraft:
    template_id: str
    template_name: str
    title: str
    category_path: list[str]
    group_price: str
    single_price: str
    market_price: str
    stock: int
    sku_spec_name: str
    sku_spec_value: str
    shipping_template: str
    ship_within_hours: int
    goods_type: str
    second_hand: bool
    seven_day_return: bool
    fake_one_pay_ten: bool
    attributes: dict[str, str]
    description: str
    main_images: list[str]
    detail_images: list[str]
    title_truncated: bool = False


def default_templates() -> list[PublishTemplate]:
    """Built-in starter templates for Bandai model kits and JOYTOY action figures."""
    return [
        PublishTemplate(
            id="preset-bandai-gunpla",
            name="万代拼装模型标准模板",
            brand_match="万代",
            category_path=["玩具乐器", "模型", "高达模型"],
            title_template="正版万代 {grade_or_scale} {cn_name} {model_code} 拼装模型现货",
            description_template=(
                "【商品信息】\n"
                "品牌：万代（{manufacturer}）\n"
                "名称：{cn_name}\n"
                "等级/比例：{grade_or_scale}\n"
                "型号：{model_code}\n"
                "作品系列：{series}\n"
                "材质：{material}\n"
                "官方发售：{release_date}\n\n"
                "【发货说明】\n"
                "正版全新未拆，防震加厚纸箱打包发货。拼装类模型拆封板件袋后不支持无理由退换，收货请先核对板件数量。"
            ),
            group_price="188.00",
            single_price="208.00",
            market_price="268.00",
            stock=10,
            sku_spec_name="款式",
            sku_spec_value_template="{grade_or_scale} {cn_name}【正版盒装】",
            shipping_template="全国包邮",
            ship_within_hours=48,
            goods_type="普通商品",
            second_hand=False,
            seven_day_return=True,
            fake_one_pay_ten=True,
            detail_image_count=4,
            use_real_photo_as_cover=False,
            attributes={
                "品牌": "BANDAI/万代",
                "型号": "{model_code}",
                "比例": "{scale}",
                "材质": "{material}",
                "适用年龄段": "14岁以上",
                "作品地区": "日本",
                "是否需拼装": "拼装",
            },
            extra_notes="适用于万代 HG / RG / MG / PG / EG / 30MM 等拼装模型",
        ),
        PublishTemplate(
            id="preset-joytoy-figure",
            name="暗源 JOYTOY 可动手办标准模板",
            brand_match="暗源",
            category_path=["玩具乐器", "手办/景品/扭蛋", "可动人偶"],
            title_template="正版暗源JOYTOY {series} {grade_or_scale} {cn_name} 可动手办",
            description_template=(
                "【商品信息】\n"
                "品牌：暗源 JOYTOY（{manufacturer}）\n"
                "名称：{cn_name}\n"
                "作品系列：{series}\n"
                "比例/尺寸：{grade_or_scale} {size}\n"
                "货号：{model_code}\n"
                "官方发售：{release_date}\n\n"
                "【发货说明】\n"
                "正版授权可动兵人手办，精密涂装与多关节可动设计，气泡膜+硬纸箱加固发出。"
            ),
            group_price="239.00",
            single_price="259.00",
            market_price="329.00",
            stock=8,
            sku_spec_name="款式",
            sku_spec_value_template="{cn_name}【正版全新】",
            shipping_template="全国包邮",
            ship_within_hours=48,
            goods_type="普通商品",
            second_hand=False,
            seven_day_return=True,
            fake_one_pay_ten=True,
            detail_image_count=4,
            use_real_photo_as_cover=False,
            attributes={
                "品牌": "JOYTOY/暗源",
                "型号": "{model_code}",
                "比例": "{scale}",
                "尺寸": "{size}",
                "材质": "ABS/PVC",
                "适用年龄段": "14岁以上",
                "产地": "中国大陆",
                "款式": "关节可动",
            },
            extra_notes="适用于暗源战锤40K / 荷鲁斯叛乱 / 战星辰等 1/18、1/25 可动手办",
        ),
    ]


class TemplateStore:
    """Manages persistent JSON storage for reusable publish templates."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (app_data_dir() / "templates.json")

    @property
    def path(self) -> Path:
        return self._path

    def load_all(self) -> list[PublishTemplate]:
        if not self._path.is_file():
            presets = default_templates()
            self.save_all(presets)
            return presets
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            presets = default_templates()
            self.save_all(presets)
            return presets
        items = raw.get("templates", []) if isinstance(raw, dict) else raw
        if not isinstance(items, list) or not items:
            presets = default_templates()
            self.save_all(presets)
            return presets
        return [PublishTemplate.from_dict(item) for item in items if isinstance(item, dict)]

    def save_all(self, templates: list[PublishTemplate]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "templates": [tpl.to_dict() for tpl in templates]}
        tmp = self._path.with_suffix(".json.part")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def upsert(self, template: PublishTemplate) -> list[PublishTemplate]:
        templates = self.load_all()
        for idx, existing in enumerate(templates):
            if existing.id == template.id:
                templates[idx] = template
                self.save_all(templates)
                return templates
        templates.append(template)
        self.save_all(templates)
        return templates

    def delete(self, template_id: str) -> list[PublishTemplate]:
        templates = [tpl for tpl in self.load_all() if tpl.id != template_id]
        if not templates:
            templates = default_templates()
        self.save_all(templates)
        return templates

    def export_to_file(self, dest: str | Path, templates: list[PublishTemplate] | None = None) -> None:
        items = templates if templates is not None else self.load_all()
        payload = {"version": 1, "templates": [tpl.to_dict() for tpl in items]}
        Path(dest).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def import_from_file(self, src: str | Path) -> list[PublishTemplate]:
        raw = json.loads(Path(src).read_text(encoding="utf-8"))
        items = raw.get("templates", []) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            raise ValueError("模板文件格式不正确，应包含 templates 列表。")
        incoming = [PublishTemplate.from_dict(item) for item in items if isinstance(item, dict)]
        if not incoming:
            raise ValueError("模板文件中未找到有效模板。")
        current = self.load_all()
        by_id = {tpl.id: idx for idx, tpl in enumerate(current)}
        for tpl in incoming:
            if tpl.id in by_id:
                current[by_id[tpl.id]] = tpl
            else:
                by_id[tpl.id] = len(current)
                current.append(tpl)
        self.save_all(current)
        return current

    def pick_best_for_brand(self, brand: str, templates: list[PublishTemplate] | None = None) -> PublishTemplate | None:
        items = templates if templates is not None else self.load_all()
        if not items:
            return None
        b = brand.strip().lower()
        if b:
            for tpl in items:
                if tpl.brand_match and tpl.brand_match.strip().lower() in b or b in tpl.brand_match.strip().lower():
                    if tpl.brand_match.strip():
                        return tpl
        return items[0]


def build_product_context(
    recognition: RecognitionResult | None = None,
    page: HobbyPage | None = None,
    overrides: dict[str, str] | None = None,
) -> dict[str, str]:
    """Merge recognized photo fields and Hpoi entry metadata into template placeholder values."""
    attrs = page.attributes if page is not None else {}

    def _attr(*keys: str) -> str:
        for k in keys:
            val = attrs.get(k, "").strip()
            if val:
                return val
        return ""

    brand = recognition.brand if recognition else ""
    manufacturer = _attr("制作", "厂商", "发行")
    if not brand and manufacturer:
        low = manufacturer.lower()
        if "bandai" in low or "万代" in low:
            brand = "万代"
        elif "joytoy" in low or "暗源" in low:
            brand = "暗源"
        else:
            brand = manufacturer

    scale = _attr("比例")
    grade_or_scale = (recognition.grade_or_scale if recognition else "").strip()
    if not grade_or_scale:
        series_short = _attr("系列")
        grade_or_scale = f"{series_short} {scale}".strip() if series_short or scale else ""
    if not scale and grade_or_scale:
        m = re.search(r"1/\d+|1:\d+", grade_or_scale)
        if m:
            scale = m.group(0).replace(":", "/")

    cn_name = (recognition.cn_name if recognition else "").strip() or (page.title if page else "").strip()
    en_name = (recognition.en_or_jp_name if recognition else "").strip() or _attr("名称", "原名")
    series = (recognition.series if recognition else "").strip() or _attr("作品", "系列")
    model_code = (recognition.model_code if recognition else "").strip()
    if not model_code:
        m = re.search(r"\b(?:[A-Z]{2,5}-?[A-Z0-9]{1,5}(?:-[A-Z0-9]{1,4})?)\b", f"{cn_name} {en_name}")
        if m:
            model_code = m.group(0)

    product_type = (recognition.product_type if recognition else "").strip()
    if not product_type:
        prop = _attr("属性")
        if "拼装" in prop or brand == "万代":
            product_type = "拼装模型"
        elif "可动" in prop or brand == "暗源":
            product_type = "可动手办"
        else:
            product_type = "模型手办"

    context = {
        "brand": brand,
        "product_type": product_type,
        "cn_name": cn_name,
        "en_name": en_name,
        "series": series,
        "grade_or_scale": grade_or_scale,
        "model_code": model_code,
        "scale": scale,
        "size": _attr("尺寸"),
        "material": _attr("材质") or ("PS/ABS" if brand == "万代" else "ABS/PVC" if brand == "暗源" else ""),
        "manufacturer": manufacturer or ("BANDAI SPIRITS" if brand == "万代" else "JOYTOY暗源" if brand == "暗源" else brand),
        "release_date": _attr("出货", "发售日", "发售"),
        "ref_price": _attr("定价", "价格"),
        "highlights": " ".join(recognition.highlights) if recognition else "",
    }
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                context[k] = str(v).strip()
    return context


def render_pattern(pattern: str, context: dict[str, str], *, collapse_spaces: bool = False) -> str:
    """Substitute `{key}` placeholders safely without failing on unknown keys."""

    def _replace(match: re.Match[str]) -> str:
        return context.get(match.group(1), "")

    rendered = _PLACEHOLDER_RE.sub(_replace, pattern)
    if collapse_spaces:
        rendered = _MULTI_SPACE_RE.sub(" ", rendered).strip()
    else:
        lines = [_MULTI_SPACE_RE.sub(" ", line).rstrip() for line in rendered.splitlines()]
        rendered = "\n".join(lines).strip()
    return rendered


def pdd_title_length(title: str) -> int:
    """Compute Pinduoduo title character count (Chinese/full-width counts as 2, ASCII as 1)."""
    total = 0
    for ch in title:
        total += 2 if ord(ch) > 127 else 1
    return total


def clamp_pdd_title(title: str, max_len: int = PDD_TITLE_MAX_LEN) -> tuple[str, bool]:
    """Clamp title to PDD's 60-char (30 CJK) rule cleanly."""
    if pdd_title_length(title) <= max_len:
        return title, False
    out: list[str] = []
    used = 0
    for ch in title:
        weight = 2 if ord(ch) > 127 else 1
        if used + weight > max_len:
            break
        out.append(ch)
        used += weight
    return "".join(out).rstrip(" -_·/"), True


def render_draft(
    template: PublishTemplate,
    context: dict[str, str],
    *,
    main_images: list[str],
    detail_images: list[str] | None = None,
) -> PublishDraft:
    """Build a concrete PublishDraft by filling a reusable template with product context."""
    raw_title = render_pattern(template.title_template, context, collapse_spaces=True)
    title, truncated = clamp_pdd_title(raw_title)
    desc = render_pattern(template.description_template, context, collapse_spaces=False)
    sku_val = render_pattern(template.sku_spec_value_template, context, collapse_spaces=True) or context.get("cn_name", "标准款")

    rendered_attrs: dict[str, str] = {}
    for k, v in template.attributes.items():
        val = render_pattern(v, context, collapse_spaces=True)
        if val:
            rendered_attrs[k] = val

    mains = list(main_images)
    details = list(detail_images) if detail_images is not None else list(main_images)

    return PublishDraft(
        template_id=template.id,
        template_name=template.name,
        title=title,
        category_path=list(template.category_path),
        group_price=template.group_price,
        single_price=template.single_price,
        market_price=template.market_price,
        stock=template.stock,
        sku_spec_name=template.sku_spec_name,
        sku_spec_value=sku_val,
        shipping_template=template.shipping_template,
        ship_within_hours=template.ship_within_hours,
        goods_type=template.goods_type,
        second_hand=template.second_hand,
        seven_day_return=template.seven_day_return,
        fake_one_pay_ten=template.fake_one_pay_ten,
        attributes=rendered_attrs,
        description=desc,
        main_images=mains,
        detail_images=details,
        title_truncated=truncated,
    )
