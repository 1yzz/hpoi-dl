"""Multimodal real-photo product recognition specialized for Bandai model kits and JOYTOY action figures."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx

from hpoi_dl.process import prepare_vision_image_data_url

VISION_PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "qwen": {
        "label": "阿里百炼 · 通义千问 Qwen-VL",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-vl-max-latest",
    },
    "doubao": {
        "label": "火山引擎 · 豆包视觉模型",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-1-5-vision-pro-32k-250115",
    },
    "zhipu": {
        "label": "智谱清言 · GLM-4V",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4v-plus-0111",
    },
    "openai": {
        "label": "OpenAI · GPT-4o",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
    },
    "openrouter": {
        "label": "OpenRouter（多模型聚合）",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "google/gemini-2.5-pro-preview",
    },
    "ollama": {
        "label": "本地离线 · Ollama (Qwen2.5-VL)",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5vl:7b",
    },
    "custom": {
        "label": "自定义 OpenAI 兼容接口",
        "base_url": "",
        "model": "",
    },
}

_SYSTEM_PROMPT = """你是一位精通模玩与潮玩商品鉴定的资深专家，尤其擅长从实拍照片（含包装盒正面/侧面/条码/封绘，或已拆盒/已拼装实物）中精准识别以下两大核心品牌商品：
1. 万代（BANDAI / BANDAI SPIRITS）拼装模型：
   - 高达系列：EG / HG / HGUC / HGCE / HGIBO / RG / MG / MGEX / MGSD / PG / PGU / FM / RE/100 / SD / BB战士
   - 其他万代拼装：30MM / 30MS / 30MF / Figure-rise Standard (FRS) / 宝可梦拼装 / 数码宝贝拼装 / 龙珠拼装 / 假面骑士拼装 / EVA拼装
   - 注意区分版本差异（如 Ver.2.0、Ver.Ka、PB魂限、高达基地限定、彩透、电镀、钛合金涂装等）与准确机体编号（如 RX-78-2、ZGMF-X20A、MSN-04、ASW-G-08 等）。
2. 暗源（JOYTOY）可动手办：
   - 战锤40000（Warhammer 40K）/ 荷鲁斯叛乱（Horus Heresy）：极限战士、黑暗天使、太空野狼、圣血天使、帝国之拳、灰骑士、黑色圣堂、修女会、星界军、基因原体、终结者、无畏机甲、骑士泰坦等
   - 暗源原创/联名：战星辰、铁魁、酸雨战争、忍龟、街头霸王、暗源1/18军武等
   - 注意识别比例（常见 1/18、1/25、1/12）、阵营/战团、具体角色名及货号（如 JT00xxx / JTxxxx）。

若实拍图属于其他模玩品牌（如寿屋、良笑社、布鲁可、摩动核、藏道等），也请如实识别。

请严格只输出一个 JSON 对象，不要包含任何多余解释文字，字段定义如下：
{
  "brand": "规范中文品牌名，如 万代 / 暗源 / 其他品牌",
  "product_type": "商品品类，如 拼装模型 / 可动手办 / 成品模型",
  "series": "作品或系列名，如 机动战士高达 / 战锤40000 / 30MM",
  "grade_or_scale": "等级与比例，如 RG 1/144 / MG 1/100 / HG 1/144 / 1/18",
  "model_code": "机体型号或厂商货号，如 RX-78-2 / ZGMF-X20A / JT00547，无则留空字符串",
  "cn_name": "准确中文商品全称（适合直接用于电商标题与 Hpoi 搜索）",
  "en_or_jp_name": "包装或官方英文/日文原名，无则留空",
  "search_keywords": ["最精准的Hpoi搜索词1", "次精准搜索词2", "较宽泛兜底搜索词3"],
  "highlights": ["从实拍中看到的卖点/版本特征，例如 全新未拆 / 蓝标万代 / 含地台特效件"],
  "confidence": 0.92,
  "notes": "识别依据（读取到的盒面关键文字或外形特征，简短一句）"
}
"""

_USER_PROMPT = (
    "请仔细识别这组商品实拍图片中的模型/手办，重点读取包装盒文字、LOGO、等级标志、机体型号或战团角色名。"
    "如果是万代拼装模型或暗源可动手办，请给出能在 Hpoi 手办维基（hpoi.net）精准命中的中文 search_keywords。"
    "请严格按要求的 JSON 格式返回。"
)

_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S | re.I)


class VisionError(Exception):
    pass


@dataclass(frozen=True)
class VisionConfig:
    provider: str = "qwen"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: str = ""
    model: str = "qwen-vl-max-latest"
    timeout_sec: float = 60.0

    def endpoint_url(self) -> str:
        base = self.base_url.strip().rstrip("/")
        if not base:
            raise VisionError("请先在「设置」中配置多模态识别接口地址（Base URL）。")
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


def parse_recognition_payload(content: str) -> RecognitionResult:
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
    )


async def recognize_product_images(
    image_paths: Sequence[str | Path],
    config: VisionConfig,
    *,
    extra_hint: str = "",
) -> RecognitionResult:
    """Send 1–4 real product photos to an OpenAI-compatible Vision LLM and parse the model info."""
    valid_paths = [Path(p) for p in image_paths if str(p).strip()]
    if not valid_paths:
        raise VisionError("请先添加至少一张商品实拍图片。")
    for path in valid_paths:
        if not path.is_file():
            raise VisionError(f"图片文件不存在：{path}")

    if not config.model.strip():
        raise VisionError("请先在「设置」中填写多模态模型名称（Model）。")

    endpoint = config.endpoint_url()
    is_local = "127.0.0.1" in endpoint or "localhost" in endpoint
    if not config.api_key.strip() and not is_local:
        raise VisionError("请先在「设置」中填写多模态 API Key（本地 Ollama 可留空）。")

    user_content: list[dict] = [
        {
            "type": "text",
            "text": f"{_USER_PROMPT}\n补充线索：{extra_hint.strip()}" if extra_hint.strip() else _USER_PROMPT,
        }
    ]
    for path in valid_paths[:4]:
        data_url = prepare_vision_image_data_url(path)
        user_content.append({"type": "image_url", "image_url": {"url": data_url}})

    payload = {
        "model": config.model.strip(),
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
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
        choices = body["choices"]
        message = choices[0]["message"]
        content = message["content"]
        if isinstance(content, list):
            content = "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    except Exception as exc:  # noqa: BLE001
        raise VisionError(f"识别接口响应格式异常：{exc}") from exc

    return parse_recognition_payload(str(content))


async def test_vision_connection(config: VisionConfig) -> str:
    """Quick connectivity check against the configured OpenAI-compatible Vision endpoint."""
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
    return f"连接成功（HTTP {resp.status_code}，模型 {config.model.strip()} 可用）"
