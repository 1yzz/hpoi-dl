"""Network access: entry pages, search queries, gallery batches and image bytes."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import replace

import httpx

from hpoi_dl.parser import (
    BASE_URL,
    HobbyPage,
    SearchCandidate,
    gallery_url,
    parse_gallery_fragment,
    parse_page,
    parse_search_results,
    rank_candidates,
    search_url,
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": f"{BASE_URL}/",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
RETRIES = 3
_RETRY_STATUS = {429, 500, 502, 503, 504}
_MAX_GALLERY_BATCHES = 500


class FetchError(Exception):
    pass


def make_client(concurrency: int) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers=HEADERS,
        timeout=httpx.Timeout(30.0, connect=15.0),
        limits=httpx.Limits(max_connections=concurrency + 4, max_keepalive_connections=concurrency + 4),
        follow_redirects=True,
    )


async def get(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    """GET with retries on connection problems and temporary server errors."""
    reason = ""
    for attempt in range(RETRIES):
        if attempt:
            await asyncio.sleep(0.6 * 2**attempt)
        try:
            response = await client.get(url, **kwargs)
        except httpx.TransportError as exc:
            reason = f"网络错误（{type(exc).__name__}）"
            continue
        if response.status_code in _RETRY_STATUS:
            reason = f"服务器返回 {response.status_code}"
            continue
        if response.status_code >= 400:
            raise FetchError(f"服务器返回 {response.status_code}")
        return response
    raise FetchError(f"{reason}，已重试 {RETRIES} 次")


async def search_hpoi(
    client: httpx.AsyncClient,
    keyword: str,
    *,
    category: int | None = None,
    limit: int = 15,
) -> list[SearchCandidate]:
    """Search Hpoi by keyword and return parsed candidate entries."""
    cleaned = keyword.strip()
    if not cleaned:
        return []
    response = await get(client, search_url(cleaned, category=category))
    return parse_search_results(response.text, limit=limit)


async def search_hpoi_multi(
    client: httpx.AsyncClient,
    keywords: Sequence[str],
    *,
    brand: str = "",
    grade_or_scale: str = "",
    model_code: str = "",
    limit: int = 15,
) -> list[SearchCandidate]:
    """Run one or more Hpoi searches, deduplicate results, and rank by relevance."""
    cleaned_queries: list[str] = []
    for kw in keywords:
        text = kw.strip()
        if text and text not in cleaned_queries:
            cleaned_queries.append(text)
    if not cleaned_queries:
        return []

    merged: list[SearchCandidate] = []
    seen_ids: set[int] = set()
    for query in cleaned_queries[:4]:
        batch = await search_hpoi(client, query, limit=limit)
        for item in batch:
            if item.hobby_id not in seen_ids:
                seen_ids.add(item.hobby_id)
                merged.append(item)
        # If the first most-specific query already yielded plenty of high-signal matches, stop early.
        if len(merged) >= limit:
            break

    ranked = rank_candidates(
        merged,
        brand=brand,
        grade_or_scale=grade_or_scale,
        model_code=model_code,
        query_text=" ".join(cleaned_queries[:2]),
    )
    return ranked[:limit]


async def fetch_hobby(client: httpx.AsyncClient, hobby_id: int) -> HobbyPage:
    """Load an entry page and every further batch of its official gallery."""
    response = await get(client, f"{BASE_URL}/hobby/{hobby_id}")
    page = parse_page(response.text, hobby_id)
    if page.node_id is None:
        return page

    images = list(page.images)
    seen = set(images)
    offset = len(images)
    for _ in range(_MAX_GALLERY_BATCHES):
        response = await get(
            client,
            gallery_url(page.node_id, hobby_id, offset),
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        batch = parse_gallery_fragment(response.text)
        fresh = [url for url in batch if url not in seen]
        if not fresh:
            break
        images.extend(fresh)
        seen.update(fresh)
        offset += len(batch)
    return replace(page, images=tuple(images))


async def fetch_image(client: httpx.AsyncClient, url: str) -> bytes:
    response = await get(client, url)
    if not response.content:
        raise FetchError("图片内容为空")
    return response.content
