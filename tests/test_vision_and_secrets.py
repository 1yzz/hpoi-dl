"""Tests for local secret protection and multimodal real-photo product recognition."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest

from hpoi_dl.process import prepare_vision_image_data_url
from hpoi_dl.secrets import protect_secret, unprotect_secret
from hpoi_dl.vision import (
    VisionConfig,
    VisionError,
    parse_recognition_payload,
    recognize_product_images,
)


def _make_sample_jpg(path: Path, width: int = 1600, height: int = 1200) -> Path:
    img = np.full((height, width, 3), (40, 120, 220), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    path.write_bytes(buf.tobytes())
    return path


def test_secret_roundtrip():
    secret = "sk-test-1234567890-abcdef"
    protected = protect_secret(secret)
    assert protected != secret
    assert unprotect_secret(protected) == secret
    assert protect_secret("") == ""
    assert unprotect_secret("") == ""


def test_prepare_vision_image_data_url_resizes_large_photo(tmp_path: Path):
    src = _make_sample_jpg(tmp_path / "box.jpg", 2400, 1800)
    data_url = prepare_vision_image_data_url(src, max_side=800)
    assert data_url.startswith("data:image/jpeg;base64,")
    assert len(data_url) > 100


def test_parse_recognition_payload_bandai_with_code_fence():
    raw = """```json
    {
      "brand": "BANDAI SPIRITS",
      "product_type": "拼装模型",
      "series": "机动战士高达",
      "grade_or_scale": "RG 1/144",
      "model_code": "RX-78-2",
      "cn_name": "RG RX-78-2 高达 Ver.2.0",
      "en_or_jp_name": "RG 1/144 RX-78-2 GUNDAM Ver.2.0",
      "search_keywords": ["RG RX-78-2 Ver.2.0", "RX-78-2 高达"],
      "highlights": ["蓝标万代", "全新未拆"],
      "confidence": 0.96,
      "notes": "盒面清晰印有 RG 与 RX-78-2 Ver.2.0"
    }
    ```"""
    res = parse_recognition_payload(raw)
    assert res.brand == "万代"
    assert res.product_type == "拼装模型"
    assert res.model_code == "RX-78-2"
    assert res.confidence == pytest.approx(0.96)
    assert res.effective_keywords()[0] == "RG RX-78-2 Ver.2.0"


def test_parse_recognition_payload_joytoy_normalizes_brand():
    raw = json.dumps(
        {
            "brand": "JOYTOY",
            "series": "战锤40000",
            "grade_or_scale": "1/18",
            "model_code": "JT6036",
            "cn_name": "极限战士 基因原体罗保特·基里曼",
            "search_keywords": ["暗源 基因原体 基里曼"],
            "confidence": 0.91,
        }
    )
    res = parse_recognition_payload(raw)
    assert res.brand == "暗源"
    assert res.product_type == "可动手办"
    assert "暗源 基因原体 基里曼" in res.effective_keywords()


@pytest.mark.asyncio
async def test_recognize_product_images_calls_openai_compatible_endpoint(tmp_path: Path, monkeypatch):
    photo = _make_sample_jpg(tmp_path / "real_photo.jpg", 640, 480)
    captured: dict = {}

    async def fake_post(self, url, *, headers=None, json=None):  # noqa: A002
        captured["url"] = url
        captured["headers"] = headers
        captured["body"] = json
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"brand":"万代","product_type":"拼装模型","series":"机动战士高达","grade_or_scale":"RG 1/144","model_code":"RX-78-2","cn_name":"RG RX-78-2 高达 Ver.2.0","en_or_jp_name":"","search_keywords":["RG RX-78-2 Ver.2.0"],"confidence":0.95}'
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    cfg = VisionConfig(
        provider="qwen",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key="test-key",
        model="qwen-vl-max-latest",
    )
    res = await recognize_product_images([photo], cfg, extra_hint="蓝标全新")
    assert captured["url"] == "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert res.brand == "万代"
    assert res.model_code == "RX-78-2"


@pytest.mark.asyncio
async def test_recognize_product_images_validates_missing_key(tmp_path: Path):
    photo = _make_sample_jpg(tmp_path / "real_photo.jpg", 320, 240)
    cfg = VisionConfig(provider="qwen", base_url="https://example.com/v1", api_key="", model="qwen-vl")
    with pytest.raises(VisionError, match="API Key"):
        await recognize_product_images([photo], cfg)
