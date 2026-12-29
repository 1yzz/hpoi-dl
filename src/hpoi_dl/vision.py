"""Real-photo product recognition for Bandai model kits & JOYTOY action figures.

Supports two recognition engines:
1. `ocr_llm` (Recommended when using text-only APIs like DeepSeek):
   Runs fast local offline RapidOCR on 1-4 box/label photos, then asks DeepSeek (or any
   OpenAI-compatible text LLM) to infer the exact model name, code, and Hpoi keywords.
2. `vision`:
   Directly sends resized JPEG data URLs to an OpenAI-compatible multimodal Vision LLM
   (e.g. Zhipu GLM-4V-Flash free tier, Qwen-VL, Doubao, SiliconFlow, OpenAI, local Ollama).
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import httpx

from hpoi_dl.process import decode, prepare_vision_image_data_url

VISION_PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "deepseek_ocr": {
        "label": "DeepSeek + 本地离线 OCR（仅需 DeepSeek Key，推荐）",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "mode": "ocr_llm",
    },
    "zhipu_free": {
        "label": "智谱清言 · GLM-4V-Flash（官方免费视觉 API）",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4v-flash",
        "mode": "vision",
    },
    "siliconflow": {
        "label": "硅基流动 · Qwen2.5-VL（国内直连）",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-VL-72B-Instruct",
        "mode": "vision",
    },
    "qwen": {
        "label": "阿里百炼 · 通义千问 Qwen-VL",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-vl-max-latest",
        "mode": "vision",
    },
    "doubao": {
        "label": "火山引擎 · 豆包视觉模型",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-1-5-vision-pro-32k-250115",
        "mode": "vision",
    },
    "zhipu": {
        "label": "智谱清言 · GLM-4V-Plus",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4v-plus-0111",
        "mode": "vision",
    },
    "openai": {
        "label": "OpenAI · GPT-4o",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
        "mode": "vision",
    },
    "openrouter": {
        "label": "OpenRouter（多模型聚合）",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "google/gemini-2.5-pro-preview",
        "mode": "vision",
    },
    "ollama": {
        "label": "本地离线 · Ollama (Qwen2.5-VL，完全免费)",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5vl:7b",
        "mode": "vision",
    },
    "custom": {
        "label": "自定义 OpenAI 兼容接口",
        "base_url": "",
        "model": "",
        "mode": "vision",
    },
}

_SCHEMA_INSTRUCTIONS = """请严格只输出一个 JSON 对象，不要包含任何多余解释文字，字段定义如下：
{
  "brand": "规范中文品牌名，如 万代 / 暗源 / 其他品牌",
  "product_type": "商品品类，如 拼装模型 / 可动手办 / 成品模型",
  "series": "作品或系列名，如 机动战士高达 / 战锤40000 / 30MM",
  "grade_or_scale": "等级与比例，如 RG 1/144 / MG 1/100 / HG 1/144 / 1/18",
  "model_code": "机体型号或厂商货号，如 RX-78-2 / ZGMF-X20A / JT00547，无则留空字符串",
  "cn_name": "准确中文商品全称（适合直接用于电商标题与 Hpoi 搜索）",
  "en_or_jp_name": "包装或官方英文/日文原名，无则留空",
  "search_keywords": ["最精准的Hpoi搜索词1", "次精准搜索词2", "较宽泛兜底搜索词3"],
  "highlights": ["商品卖点/版本特征，例如 全新未拆 / 蓝标万代 / 含地台特效件"],
  "confidence": 0.92,
  "notes": "识别依据（读取到的盒面关键文字或推理依据，简短一句）"
}"""

_DOMAIN_EXPERTISE = """你是一位精通模玩与潮玩商品鉴定的资深专家，尤其擅长精准识别以下两大核心品牌商品：
1. 万代（BANDAI / BANDAI SPIRITS）拼装模型：
   - 高达系列：EG / HG / HGUC / HGCE / HGIBO / RG / MG / MGEX / MGSD / PG / PGU / FM / RE/100 / SD / BB战士
   - 其他万代拼装：30MM / 30MS / 30MF / Figure-rise Standard (FRS) / 宝可梦拼装 / 数码宝贝拼装 / 龙珠拼装 / 假面骑士拼装 / EVA拼装
   - 注意区分版本差异（Ver.2.0、Ver.Ka、PB魂限、高达基地限定、彩透、电镀、钛合金涂装等）与准确机体编号（如 RX-78-2、ZGMF-X20A、MSN-04、ASW-G-08 等）。
2. 暗源（JOYTOY）可动手办：
   - 战锤40000（Warhammer 40K）/ 荷鲁斯叛乱（Horus Heresy）：极限战士、黑暗天使、太空野狼、圣血天使、帝国之拳、灰骑士、黑色圣堂、修女会、星界军、基因原体、终结者、无畏机甲、骑士泰坦等
   - 暗源原创/联名：战星辰、铁魁、酸雨战争、忍龟、街头霸王、暗源1/18军武等
   - 注意识别比例（常见 1/18、1/25、1/12）、阵营/战团、具体角色名及货号（如 JT00xxx / JTxxxx）。

若商品属于其他模玩品牌（如寿屋、良笑社、布鲁可、摩动核、藏道等），也请如实识别。"""

_SYSTEM_PROMPT = f"{_DOMAIN_EXPERTISE}\n\n{_SCHEMA_INSTRUCTIONS}"

_OCR_SYSTEM_PROMPT = (
    f"{_DOMAIN_EXPERTISE}\n\n"
    "现在你将收到由本地离线 OCR 从 1–4 张商品实拍照片（包装盒正面/侧面/条码/铭牌）中提取的原始文字。\n"
    "注意：盒面反光或倾斜可能导致 OCR 缺少空格（如 BANDAIRG1/144RX-78-2）、个别字母误认（0/O、1/I）或中英日文混排。\n"
    "标记 `[大字]` 的行通常是盒面最醒目的主标题/等级标志；13 位数字如 `4573102...` 为万代 JAN 条码，`697...` 常为国产/暗源条码。\n"
    "请结合你对万代高达拼装和暗源战锤手办的知识库，纠正 OCR 噪声并精准推理出商品完整信息与能在 Hpoi（hpoi.net）命中的中文 search_keywords。\n\n"
    f"{_SCHEMA_INSTRUCTIONS}"
)

_USER_PROMPT = (
    "请仔细识别这组商品实拍图片中的模型/手办，重点读取包装盒文字、LOGO、等级标志、机体型号或战团角色名。"
    "如果是万代拼装模型或暗源可动手办，请给出能在 Hpoi 手办维基（hpoi.net）精准命中的中文 search_keywords。"
    "请严格按要求的 JSON 格式返回。"
)

_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S | re.I)
_BARCODE_RE = re.compile(r"\b(?:45\d{11}|49\d{11}|69\d{11})\b")

_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()


class VisionError(Exception):
    pass


@dataclass(frozen=True)
class VisionConfig:
    provider: str = "deepseek_ocr"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    mode: str = "ocr_llm"  # "ocr_llm" | "vision"
    timeout_sec: float = 60.0

    def endpoint_url(self) -> str:
        base = self.base_url.strip().rstrip("/")
        if not base:
            raise VisionError("请先在「AI 识别与导出设置」中配置接口地址（Base URL）。")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"


@dataclass(frozen=True)
class RecognitionResult:
    brand: str
    product_type: str
    series: str
    grade_or_scale: str
    model_code: str
    cn_name: str
    en_or_jp_name: str
    search_keywords: tuple[str, ...]
    highlights: tuple[str, ...] = ()
    confidence: float = 0.0
    notes: str = ""
    ocr_text: str = ""

    def effective_keywords(self) -> list[str]:
        """Return ordered non-empty search queries for Hpoi lookup."""
        queries: list[str] = []
        for kw in self.search_keywords:
            cleaned = kw.strip()
            if cleaned and cleaned not in queries:
                queries.append(cleaned)
        fallbacks = [
            f"{self.grade_or_scale} {self.cn_name}".strip(),
            f"{self.brand} {self.cn_name}".strip(),
            f"{self.model_code} {self.grade_or_scale}".strip(),
            self.cn_name.strip(),
            self.model_code.strip(),
        ]
        for fb in fallbacks:
            cleaned = re.sub(r"\s+", " ", fb).strip()
            if cleaned and cleaned not in queries:
                queries.append(cleaned)
        return queries


def _get_ocr_engine():
    global _OCR_ENGINE  # noqa: PLW0603
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    with _OCR_LOCK:
        if _OCR_ENGINE is not None:
            return _OCR_ENGINE
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise VisionError(
                "未安装本地离线 OCR 依赖 `rapidocr-onnxruntime`。请运行 `pip install rapidocr-onnxruntime`。"
            ) from exc
        _OCR_ENGINE = RapidOCR()
        return _OCR_ENGINE


def extract_ocr_text(image_paths: Sequence[str | Path], *, max_side: int = 1800) -> str:
    """Run local offline RapidOCR on 1-4 photos and format extracted text for LLM reasoning."""
    engine = _get_ocr_engine()
    sections: list[str] = []
    barcodes: list[str] = []

    for img_idx, raw_path in enumerate(list(image_paths)[:4], start=1):
        path = Path(raw_path)
        image = decode(path.read_bytes())
        h, w = image.shape[:2]
        if max(w, h) > max_side:
            scale = max_side / max(w, h)
            image = cv2.resize(
                image,
                (max(1, round(w * scale)), max(1, round(h * scale))),
                interpolation=cv2.INTER_AREA,
            )

        result, _ = engine(image)
        if not result:
            continue

        parsed_boxes: list[tuple[float, float, float, str]] = []
        for entry in result:
            if not entry or len(entry) < 3:
                continue
            box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
            if not text or score < 0.45:
                continue
            ys = [pt[1] for pt in box]
            xs = [pt[0] for pt in box]
            top_y = min(ys)
            left_x = min(xs)
            box_h = max(ys) - top_y
            parsed_boxes.append((top_y, left_x, box_h, text))

            compact_digits = re.sub(r"\s+", "", text)
            for code in _BARCODE_RE.findall(compact_digits):
                if code not in barcodes:
                    barcodes.append(code)

        if not parsed_boxes:
            continue

        parsed_boxes.sort(key=lambda item: (round(item[0] / 25.0), item[1]))
        max_h = max(item[2] for item in parsed_boxes) or 1.0
        lines: list[str] = []
        for _, _, box_h, text in parsed_boxes:
            prefix = "[大字] " if box_h >= max_h * 0.55 else ""
            lines.append(f"{prefix}{text}")
        sections.append(f"【实拍图 {img_idx} ({path.name})】\n" + "\n".join(lines))

    if barcodes:
        sections.append("【疑似条码/JAN码】\n" + ", ".join(barcodes))

    return "\n\n".join(sections).strip()


def _normalize_brand(raw: str) -> str:
    lower = raw.strip().lower()
    if any(tok in lower for tok in ("万代", "bandai", "gunpla")):
        return "万代"
    if any(tok in lower for tok in ("暗源", "joytoy", "joy toy")):
        return "暗源"
    return raw.strip() or "未知品牌"


def _extract_json_object(content: str) -> dict:
    text = content.strip()
    match = _FENCE_RE.search(text)
    if match:
        text = match.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise VisionError(f"模型返回的识别结果不是有效 JSON：{exc}") from exc
    if not isinstance(parsed, dict):
        raise VisionError("模型返回的识别结果结构不正确（非 JSON 对象）。")
    return parsed


def parse_recognition_payload(content: str, *, ocr_text: str = "") -> RecognitionResult:
    """Parse raw LLM text response into a normalized RecognitionResult."""
    data = _extract_json_object(content)

    def _str(key: str) -> str:
        val = data.get(key, "")
        return str(val).strip() if val is not None else ""

    def _str_tuple(key: str) -> tuple[str, ...]:
        raw = data.get(key)
        if isinstance(raw, str):
            return (raw.strip(),) if raw.strip() else ()
        if isinstance(raw, list):
            items: list[str] = []
            for el in raw:
                s = str(el).strip()
                if s and s not in items:
                    items.append(s)
            return tuple(items)
        return ()

    try:
        confidence = float(data.get("confidence", 0.0) or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    brand = _normalize_brand(_str("brand"))
    product_type = _str("product_type")
    if not product_type:
        if brand == "万代":
            product_type = "拼装模型"
        elif brand == "暗源":
            product_type = "可动手办"

    return RecognitionResult(
        brand=brand,
        product_type=product_type,
        series=_str("series"),
        grade_or_scale=_str("grade_or_scale"),
        model_code=_str("model_code"),
        cn_name=_str("cn_name"),
        en_or_jp_name=_str("en_or_jp_name"),
        search_keywords=_str_tuple("search_keywords"),
        highlights=_str_tuple("highlights"),
        confidence=confidence,
        notes=_str("notes"),
        ocr_text=ocr_text,
    )


async def _post_chat_completion(config: VisionConfig, messages: list[dict]) -> str:
    endpoint = config.endpoint_url()
    if not config.model.strip():
        raise VisionError("请先在「AI 识别与导出设置」中填写模型名称（Model）。")

    is_local = "127.0.0.1" in endpoint or "localhost" in endpoint
    if not config.api_key.strip() and not is_local:
        raise VisionError("请先在「AI 识别与导出设置」中填写 API Key（本地 Ollama 可留空）。")

    payload = {
        "model": config.model.strip(),
        "temperature": 0.1,
        "messages": messages,
    }
    headers = {"Content-Type": "application/json"}
    if config.api_key.strip():
        headers["Authorization"] = f"Bearer {config.api_key.strip()}"

    async with httpx.AsyncClient(timeout=httpx.Timeout(config.timeout_sec, connect=15.0)) as client:
        try:
            response = await client.post(endpoint, headers=headers, json=payload)
        except httpx.TransportError as exc:
            raise VisionError(f"无法连接到识别接口（{type(exc).__name__}: {exc}）") from exc

    if response.status_code >= 400:
        detail = response.text[:300].strip()
        raise VisionError(f"识别接口返回错误 HTTP {response.status_code}：{detail}")

    try:
        body = response.json()
        content = body["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    except Exception as exc:  # noqa: BLE001
        raise VisionError(f"识别接口响应格式异常：{exc}") from exc
    return str(content)


async def recognize_product_images(
    image_paths: Sequence[str | Path],
    config: VisionConfig,
    *,
    extra_hint: str = "",
) -> RecognitionResult:
    """Recognize 1–4 real product photos via either Local OCR + Text LLM (DeepSeek) or Vision API."""
    valid_paths = [Path(p) for p in image_paths if str(p).strip()]
    if not valid_paths:
        raise VisionError("请先添加至少一张商品实拍图片。")
    for path in valid_paths:
        if not path.is_file():
            raise VisionError(f"图片文件不存在：{path}")

    mode = (config.mode or "vision").strip().lower()
    if mode == "ocr_llm":
        ocr_text = await asyncio.to_thread(extract_ocr_text, valid_paths)
        hint_clean = extra_hint.strip()
        if not ocr_text and not hint_clean:
            raise VisionError(
                "本地 OCR 未在实拍图中检测到文字（可能为无包装盒的裸体手办或照片模糊）。\n"
                "请在「补充线索」栏输入 1–2 个关键词（如「RG 元祖」或「暗源 极限战士」）再点击识别，"
                "或在设置页切换到免费视觉 API（如智谱 GLM-4V-Flash / 本地 Ollama）。"
            )
        user_text = "以下是从商品实拍照片中提取的本地 OCR 文字：\n\n" + (ocr_text or "（照片未检测到明显盒面文字）")
        if hint_clean:
            user_text += f"\n\n【用户补充线索】\n{hint_clean}"
        user_text += "\n\n请根据以上信息推理出准确的商品信息与 Hpoi 搜索词，严格返回 JSON。"
        content = await _post_chat_completion(
            config,
            [
                {"role": "system", "content": _OCR_SYSTEM_PROMPT},
                {"role": "user", "content": user_text},
            ],
        )
        return parse_recognition_payload(content, ocr_text=ocr_text)

    # Multimodal Vision API mode
    user_content: list[dict] = [
        {
            "type": "text",
            "text": f"{_USER_PROMPT}\n补充线索：{extra_hint.strip()}" if extra_hint.strip() else _USER_PROMPT,
        }
    ]
    for path in valid_paths[:4]:
        data_url = prepare_vision_image_data_url(path)
        user_content.append({"type": "image_url", "image_url": {"url": data_url}})

    content = await _post_chat_completion(
        config,
        [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    )
    return parse_recognition_payload(content)


async def test_vision_connection(config: VisionConfig) -> str:
    """Quick connectivity check against the configured OpenAI-compatible endpoint."""
    endpoint = config.endpoint_url()
    if not config.model.strip():
        raise VisionError("请填写模型名称。")
    headers = {"Content-Type": "application/json"}
    if config.api_key.strip():
        headers["Authorization"] = f"Bearer {config.api_key.strip()}"
    payload = {
        "model": config.model.strip(),
        "max_tokens": 16,
        "messages": [{"role": "user", "content": "回复 OK"}],
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
        try:
            resp = await client.post(endpoint, headers=headers, json=payload)
        except httpx.TransportError as exc:
            raise VisionError(f"连接失败：{type(exc).__name__}: {exc}") from exc
    if resp.status_code >= 400:
        raise VisionError(f"接口返回 HTTP {resp.status_code}：{resp.text[:200]}")
    mode_label = "本地离线 OCR + 文本大模型" if config.mode == "ocr_llm" else "多模态视觉直连"
    return f"连接成功（HTTP {resp.status_code} · 模式：{mode_label} · 模型：{config.model.strip()}）"
