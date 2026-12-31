"""JOYTOY (暗源) official website (joytoy.com) product URL parser and API client."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

from hpoi_dl.download import RETRIES, _RETRY_STATUS, FetchError
from hpoi_dl.parser import HobbyPage
from hpoi_dl.vision import RecognitionResult, VisionConfig, _post_chat_completion, parse_recognition_payload

JOYTOY_API_BASE = "https://api.joytoy.com"
JOYTOY_IMG_BASE = "https://imgcn.joytoy.com"
JOYTOY_WEB_BASE = "https://www.joytoy.com"

JOYTOY_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Origin": JOYTOY_WEB_BASE,
    "Referer": f"{JOYTOY_WEB_BASE}/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

_SCALE_RE = re.compile(r"\b1\s*[:/]\s*(12|18|25|10|6|35)\b")
_JT_CODE_RE = re.compile(r"\bJT[A-Z0-9\-]{3,12}\b", re.I)

_FACTION_TRANSLATIONS: list[tuple[str, str]] = [
    ("Ultramarines", "极限战士"),
    ("Imperial Fists", "帝国之拳"),
    ("Dark Angels", "黑暗天使"),
    ("Space Wolves", "太空野狼"),
    ("Blood Angels", "圣血天使"),
    ("Grey Knights", "灰骑士"),
    ("Black Templars", "黑色圣堂"),
    ("White Scars", "白色疤痕"),
    ("Salamanders", "火蜥蜴"),
    ("Raven Guard", "暗鸦守卫"),
    ("Iron Hands", "钢铁之手"),
    ("Iron Warriors", "钢铁勇士"),
    ("Sons of Horus", "荷鲁斯之子"),
    ("World Eaters", "吞世者"),
    ("Death Guard", "死亡守卫"),
    ("Alpha Legion", "阿尔法军团"),
    ("Night Lords", "午夜领主"),
    ("Thousand Sons", "千子"),
    ("Black Legion", "黑色军团"),
    ("Word Bearers", "怀言者"),
    ("Adepta Sororitas", "修女会"),
    ("Sisters of Battle", "战斗修女"),
    ("Adeptus Custodes", "禁军"),
    ("Astra Militarum", "星界军"),
    ("Adeptus Mechanicus", "机械修会"),
    ("Imperial Knight", "帝国骑士"),
    ("Chaos Space Marines", "混沌星际战士"),
    ("Tyranids", "泰伦虫族"),
    ("Orks", "欧克兽人"),
    ("Necrons", "太空死灵"),
    ("Tau Empire", "钛帝国"),
    ("StarCraft", "星际争霸"),
    ("Battle for the Stars", "战星辰"),
]

_TERM_TRANSLATIONS: list[tuple[str, str]] = [
    ("Saturnine Terminator", "萨图宁终结者"),
    ("Cataphractii Terminator", "冥府终结者"),
    ("Tartaros Terminator", "塔尔塔罗斯终结者"),
    ("Terminator", "终结者"),
    ("Legion Praetor", "军团执政官"),
    ("Praetor", "执政官"),
    ("Primarch", "基因原体"),
    ("Dreadnought", "无畏机甲"),
    ("Tactical Squad", "战术小队"),
    ("Tactical", "战术"),
    ("Intercessor", "原铸星际战士"),
    ("Captain", "连长"),
    ("Lieutenant", "副官"),
    ("Chaplain", "牧师"),
    ("Librarian", "智库"),
    ("Apothecary", "药剂师"),
    ("MKIII", "MK III型"),
    ("MK III", "MK III型"),
    ("MKVI", "MK VI型"),
    ("MK VI", "MK VI型"),
    ("MKIV", "MK IV型"),
    ("MK IV", "MK IV型"),
]

_JOYTOY_TRANSLATE_PROMPT = """你是一位精通暗源（JOYTOY）可动手办与战锤40000/荷鲁斯之乱/星际争霸/战星辰系列的中文商品专家。
我将给你一条来自暗源官网（joytoy.com）的官方商品结构化信息（通常是英文名称、SKU、售价等）。
请将其精准翻译整理为适合中国拼多多电商上架与 Hpoi 手办维基（hpoi.net）检索的规范中文商品信息。

请严格只输出一个 JSON 对象，不要附加任何解释：
{
  "brand": "暗源",
  "product_type": "可动手办",
  "series": "规范中文作品系列，如 战锤:荷鲁斯之乱 / 战锤40000 / 星际争霸 / 战星辰",
  "grade_or_scale": "比例，如 1/18 或 1/25",
  "model_code": "货号或条码（如原文 SKU/货号）",
  "cn_name": "准确流畅的中文商品全称（包含战团/阵营与兵种/角色名）",
  "en_or_jp_name": "官网原始英文名",
  "search_keywords": ["最精准的Hpoi中文搜索词1", "较简短的Hpoi搜索词2", "战团+核心兵种搜索词3"],
  "highlights": ["从官方名提取的装备/版本卖点，2-4个短语"],
  "confidence": 0.99,
  "notes": "来自暗源官网 joytoy.com 商品链接直接解析"
}"""


class JoyToyError(Exception):
    pass


@dataclass(frozen=True)
class JoyToyProduct:
    product_id: int
    page_url: str
    name: str
    sku: str
    price: str
    scale: str
    series: str
    presale_time: str
    gallery_images: tuple[str, ...]
    detail_images: tuple[str, ...]
    attributes: dict[str, str] = field(default_factory=dict)

    @property
    def url(self) -> str:
        return f"{JOYTOY_WEB_BASE}/products/{self.page_url}"

    @property
    def all_images(self) -> tuple[str, ...]:
        merged: list[str] = []
        for u in (*self.gallery_images, *self.detail_images):
            if u and u not in merged:
                merged.append(u)
        return tuple(merged)

    def to_hobby_page(self, cn_title: str = "") -> HobbyPage:
        """Adapt a JOYTOY official product to HobbyPage for the unified 1:1 JPG & template pipeline."""
        # Use negative ID namespace to avoid any collision with Hpoi hobby_id in caches.
        synthetic_id = -abs(self.product_id) if self.product_id else -1
        return HobbyPage(
            hobby_id=synthetic_id,
            node_id=None,
            title=cn_title.strip() or self.name,
            images=self.all_images,
            attributes=dict(self.attributes),
        )


def is_joytoy_url(text: str) -> bool:
    return parse_joytoy_page_url(text) is not None


def parse_joytoy_page_url(text: str) -> str | None:
    """Extract the `page_url` slug from a joytoy.com product hyperlink."""
    raw = text.strip()
    if not raw:
        return None
    if not raw.startswith(("http://", "https://")):
        if "joytoy.com/" in raw.lower():
            raw = "https://" + raw.lstrip("/")
        else:
            return None

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host != "joytoy.com" and not host.endswith(".joytoy.com"):
        return None

    qs = parse_qs(parsed.query)
    if "page_url" in qs and qs["page_url"]:
        slug = qs["page_url"][0].strip().strip("/")
        if slug:
            return slug

    segments = [seg for seg in parsed.path.split("/") if seg]
    if len(segments) >= 2 and segments[0] in {"products", "fixed-price-products"}:
        slug = segments[1].strip()
        if slug and slug.lower() != "products":
            return slug
    return None


def _normalize_joytoy_img(path_or_url: str) -> str:
    raw = (path_or_url or "").strip()
    if not raw:
        return ""
    if raw.startswith(("http://", "https://")):
        return raw
    if raw.startswith("//"):
        return "https:" + raw
    if not raw.startswith("/"):
        raw = "/" + raw
    return JOYTOY_IMG_BASE + raw


def _infer_series(name: str, extra_text: str = "") -> str:
    combined = f"{name} {extra_text}".lower()
    if "horus heresy" in combined or any(
        tok in combined for tok in ("saturnine", "mkiii", "mk iii", "mkvi", "mk vi", "praetor", "sons of horus", "legion")
    ):
        return "战锤:荷鲁斯之乱"
    if "starcraft" in combined:
        return "星际争霸"
    if "battle for the stars" in combined:
        return "战星辰"
    if any(
        tok in combined
        for tok in (
            "warhammer",
            "40k",
            "40,000",
            "ultramarines",
            "imperial fists",
            "dark angels",
            "space wolves",
            "blood angels",
            "grey knights",
            "black templars",
            "sororitas",
            "custodes",
            "terminator",
            "dreadnought",
        )
    ):
        return "战锤40000"
    return "暗源"


def _infer_scale(name: str, extra_text: str = "") -> str:
    m = _SCALE_RE.search(f"{name} {extra_text}")
    if m:
        return f"1/{m.group(1)}"
    return "1/18"


def _extract_detail_images(html: str) -> list[str]:
    if not html:
        return []
    soup = BeautifulSoup(html, "lxml")
    found: list[str] = []
    for img in soup.select("img[src]"):
        url = _normalize_joytoy_img(str(img.get("src") or ""))
        if url and url not in found:
            found.append(url)
    return found


def parse_joytoy_detail_payload(payload: dict, fallback_slug: str = "") -> JoyToyProduct:
    """Parse JSON returned by `https://api.joytoy.com/product/product_detail`."""
    if not isinstance(payload, dict) or payload.get("code") != 0:
        msg = payload.get("msg") or payload.get("message") if isinstance(payload, dict) else "响应无效"
        raise JoyToyError(f"暗源官网接口未找到该商品（{msg}）")

    result = (payload.get("data") or {}).get("result")
    if not isinstance(result, dict):
        raise JoyToyError("暗源官网接口返回的数据中缺少商品详情。")

    basic = result.get("basic") or {}
    sku_list = result.get("sku_list") or []
    attrs_raw = result.get("attributes") or []
    symbol = str(result.get("symbol") or "$")

    name = str(basic.get("name") or "").strip()
    if not name:
        raise JoyToyError("未能从暗源官网响应中提取到商品名称。")

    product_id = int(basic.get("id") or 0)
    page_url = str(basic.get("page_url") or fallback_slug).strip()
    about = str(basic.get("about") or "")
    info = str(basic.get("information") or "")
    presale_time = str(basic.get("presale_time") or "").strip()

    default_sku = {}
    if isinstance(sku_list, list) and sku_list:
        default_sku = next((s for s in sku_list if isinstance(s, dict) and s.get("is_default") == 1), sku_list[0])
    sku = str(default_sku.get("sku") or "").strip()
    if not sku:
        code_match = _JT_CODE_RE.search(f"{name} {about} {info}")
        if code_match:
            sku = code_match.group(0).upper()

    price_val = str(default_sku.get("price") or "").strip()
    price = f"{symbol}{price_val}" if price_val else ""

    scale = _infer_scale(name, f"{about} {info}")
    series = _infer_series(name, f"{about} {info}")

    gallery_images: list[str] = []
    if isinstance(attrs_raw, list):
        for entry in attrs_raw:
            if not isinstance(entry, dict):
                continue
            if entry.get("type") in (1, "1", None) and entry.get("path"):
                u = _normalize_joytoy_img(str(entry["path"]))
                if u and u not in gallery_images:
                    gallery_images.append(u)

    detail_images = _extract_detail_images(str(basic.get("detail_description") or ""))

    attributes: dict[str, str] = {
        "名称": name,
        "制作": "JOYTOY暗源",
        "系列": series,
        "作品": series,
        "比例": scale,
        "材质": "ABS/PVC",
    }
    if sku:
        attributes["货号"] = sku
    if price:
        attributes["定价"] = price
    if presale_time:
        attributes["出货"] = presale_time

    return JoyToyProduct(
        product_id=product_id,
        page_url=page_url,
        name=name,
        sku=sku,
        price=price,
        scale=scale,
        series=series,
        presale_time=presale_time,
        gallery_images=tuple(gallery_images),
        detail_images=tuple(detail_images),
        attributes=attributes,
    )


async def fetch_joytoy_product(client: httpx.AsyncClient, url_or_slug: str) -> JoyToyProduct:
    """Fetch official product details and image URLs directly from `api.joytoy.com`."""
    slug = parse_joytoy_page_url(url_or_slug)
    if slug is None:
        raw = url_or_slug.strip().strip("/")
        if raw and "/" not in raw and " " not in raw:
            slug = raw
        else:
            raise JoyToyError("无法识别该链接，请粘贴暗源官网商品页链接（如 https://www.joytoy.com/products/...）。")

    api_url = f"{JOYTOY_API_BASE}/product/product_detail"
    reason = ""
    for attempt in range(RETRIES):
        if attempt:
            await asyncio.sleep(0.6 * 2**attempt)
        try:
            response = await client.get(api_url, params={"page_url": slug}, headers=JOYTOY_HEADERS)
        except httpx.TransportError as exc:
            reason = f"网络错误（{type(exc).__name__}）"
            continue
        if response.status_code in _RETRY_STATUS:
            reason = f"服务器返回 {response.status_code}"
            continue
        if response.status_code >= 400:
            raise JoyToyError(f"暗源官网接口返回 HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise JoyToyError(f"暗源官网接口返回的不是有效 JSON：{exc}") from exc
        return parse_joytoy_detail_payload(payload, fallback_slug=slug)

    raise FetchError(f"请求暗源官网失败：{reason}")


def heuristic_recognize_joytoy(product: JoyToyProduct) -> RecognitionResult:
    """Offline dictionary-based Chinese normalization when no LLM API key is configured."""
    lower = product.name.lower()
    faction_cn = ""
    for en, cn in _FACTION_TRANSLATIONS:
        if en.lower() in lower:
            faction_cn = cn
            break

    matched_terms: list[str] = []
    for en, cn in _TERM_TRANSLATIONS:
        if en.lower() in lower and cn not in matched_terms:
            matched_terms.append(cn)

    parts = [p for p in (product.series, faction_cn, " ".join(matched_terms[:3])) if p]
    cn_name = " ".join(parts).strip()
    if not cn_name or cn_name == product.series:
        cn_name = f"{product.series} {product.name}".strip()

    keywords: list[str] = []
    if faction_cn and matched_terms:
        keywords.append(f"暗源 {faction_cn} {matched_terms[0]}")
        keywords.append(f"{faction_cn} {' '.join(matched_terms[:2])}")
    if faction_cn:
        keywords.append(f"暗源 {faction_cn}")
    keywords.append(product.name[:40])

    return RecognitionResult(
        brand="暗源",
        product_type="可动手办",
        series=product.series,
        grade_or_scale=product.scale,
        model_code=product.sku,
        cn_name=cn_name,
        en_or_jp_name=product.name,
        search_keywords=tuple(dict.fromkeys(k.strip() for k in keywords if k.strip())),
        highlights=tuple(matched_terms[:3]),
        confidence=0.95,
        notes="来自暗源官网 joytoy.com 商品链接直接解析",
    )


async def recognize_joytoy_product(
    product: JoyToyProduct,
    config: VisionConfig | None = None,
) -> RecognitionResult:
    """Convert a JOYTOY official product into a Chinese RecognitionResult (uses DeepSeek/LLM if configured)."""
    fallback = heuristic_recognize_joytoy(product)
    if config is None:
        return fallback

    endpoint_ok = bool(config.base_url.strip() and config.model.strip())
    is_local = "127.0.0.1" in config.base_url or "localhost" in config.base_url
    if not endpoint_ok or (not config.api_key.strip() and not is_local):
        return fallback

    user_text = (
        f"商品英文全称：{product.name}\n"
        f"官网链接：{product.url}\n"
        f"SKU/货号：{product.sku or '无'}\n"
        f"比例：{product.scale}\n"
        f"售价：{product.price or '无'}\n"
        f"预售/发售时间：{product.presale_time or '无'}\n"
        "请准确翻译为中文商品信息并生成 Hpoi 搜索词 JSON。"
    )
    try:
        raw = await _post_chat_completion(
            config,
            [
                {"role": "system", "content": _JOYTOY_TRANSLATE_PROMPT},
                {"role": "user", "content": user_text},
            ],
        )
        parsed = parse_recognition_payload(raw)
        return RecognitionResult(
            brand="暗源",
            product_type=parsed.product_type or "可动手办",
            series=parsed.series or product.series,
            grade_or_scale=parsed.grade_or_scale or product.scale,
            model_code=parsed.model_code or product.sku,
            cn_name=parsed.cn_name or fallback.cn_name,
            en_or_jp_name=product.name,
            search_keywords=parsed.search_keywords or fallback.search_keywords,
            highlights=parsed.highlights or fallback.highlights,
            confidence=max(parsed.confidence, 0.98),
            notes=parsed.notes or "来自暗源官网 joytoy.com 直接解析 + AI 中文规范化",
        )
    except Exception:  # noqa: BLE001
        return fallback
