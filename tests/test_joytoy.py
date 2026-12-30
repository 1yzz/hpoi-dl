"""Tests for joytoy.com official product URL parsing."""

from __future__ import annotations

import httpx
import pytest

from hpoi_dl.download import fetch_image, make_client
from hpoi_dl.joytoy import (
    fetch_joytoy_product,
    heuristic_recognize_joytoy,
    is_joytoy_url,
    parse_joytoy_detail_payload,
    parse_joytoy_page_url,
)
from hpoi_dl.process import make_thumbnail_bytes

_SAMPLE_SLUG = (
    "imperial-fists-legion-praetor-in-saturnine-terminator-armour-"
    "with-saturnine-war-axe-plasma-blaster-and-saturnine-disruptor-fist"
)

_SAMPLE_PAYLOAD = {
    "code": 0,
    "data": {
        "result": {
            "basic": {
                "id": 1150,
                "name": "Imperial Fists Legion Praetor in Saturnine Terminator Armour",
                "page_url": _SAMPLE_SLUG,
                "detail_description": (
                    '<p><img src="https://imgcn.joytoy.com/u_file/detail/one.webp">'
                    '<img src="https://imgcn.joytoy.com/u_file/detail/two.webp"></p>'
                ),
            },
            "sku_list": [{"sku": "6927054406128", "price": "65.99", "is_default": 1}],
            "attributes": [
                {"type": 1, "path": "/u_file/gallery/a.webp"},
                {"type": 1, "path": "/u_file/gallery/b.webp"},
                {"type": 1, "path": "/u_file/gallery/c.webp"},
                {"type": 1, "path": "/u_file/gallery/d.webp"},
            ],
            "symbol": "$",
        }
    },
}


def test_parse_joytoy_page_url_accepts_product_links():
    url = f"https://www.joytoy.com/products/{_SAMPLE_SLUG}?utm=shop"
    assert parse_joytoy_page_url(url) == _SAMPLE_SLUG
    assert parse_joytoy_page_url(f"joytoy.com/fixed-price-products/{_SAMPLE_SLUG}") == _SAMPLE_SLUG
    assert parse_joytoy_page_url(f"https://www.joytoy.com/search?page_url={_SAMPLE_SLUG}") == _SAMPLE_SLUG
    assert is_joytoy_url(url) is True
    assert parse_joytoy_page_url("https://www.hpoi.net/hobby/95931") is None
    assert is_joytoy_url("暗源 极限战士") is False


def test_parse_joytoy_detail_payload_builds_official_images_and_chinese_fallback():
    product = parse_joytoy_detail_payload(_SAMPLE_PAYLOAD, fallback_slug=_SAMPLE_SLUG)
    assert product.product_id == 1150
    assert product.sku == "6927054406128"
    assert product.scale == "1/18"
    assert product.series == "战锤:荷鲁斯之乱"
    assert product.gallery_images[0] == "https://imgcn.joytoy.com/u_file/gallery/a.webp"
    assert "https://imgcn.joytoy.com/u_file/detail/one.webp" in product.detail_images
    assert len(product.all_images) == 6

    page = product.to_hobby_page("帝国之拳萨图宁终结者")
    assert page.hobby_id == -1150
    assert page.title == "帝国之拳萨图宁终结者"
    assert page.images[0].endswith("/a.webp")
    assert page.attributes["制作"] == "JOYTOY暗源"
    assert page.attributes["货号"] == "6927054406128"

    recognized = heuristic_recognize_joytoy(product)
    assert recognized.brand == "暗源"
    assert "帝国之拳" in recognized.cn_name
    assert recognized.search_keywords


@pytest.mark.asyncio
async def test_live_joytoy_official_product_and_webp_thumbnail():
    url = f"https://www.joytoy.com/products/{_SAMPLE_SLUG}"
    async with make_client(4) as client:
        product = await fetch_joytoy_product(client, url)
        assert "Imperial Fists" in product.name
        assert len(product.all_images) >= 4
        raw = await fetch_image(client, product.all_images[0])
    thumb = make_thumbnail_bytes(raw, max_side=160)
    assert thumb[:2] == b"\xff\xd8"
    assert httpx.URL(product.url).host == "www.joytoy.com"
