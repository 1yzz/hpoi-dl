"""Turn hpoi entry and search pages into structured metadata and full-size official image URLs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlencode

from bs4 import BeautifulSoup, Tag

BASE_URL = "https://www.hpoi.net"

_HOBBY_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?hpoi\.(?:com|net(?:\.cn)?)/hobby/(\d+)",
    re.IGNORECASE,
)
_HOBBY_HREF_RE = re.compile(r"/hobby/(\d+)")
_INIT_RE = re.compile(r"fn\.init\(\s*fn\s*,\s*(\d+)\s*,\s*(\d+)\s*\)")
_PIC_RE = re.compile(r"^(?P<root>https?://[^/]+/gk/pic/)(?:s|n|raw)/(?P<path>[^?#]+)")
_GALLERY_MARKER = "{av-masonry-loaded}"
_UNSAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_TOKEN_SPLIT_RE = re.compile(r"[\s/\-_:：,，()（）【】\[\]·]+")

_BRAND_SYNONYMS: dict[str, tuple[str, ...]] = {
    "万代": ("万代", "bandai", "bandai spirits", "万代模型", "万代南梦宫"),
    "暗源": ("暗源", "joytoy", "joy toy", "joytoy暗源"),
}


@dataclass(frozen=True)
class HobbyPage:
    hobby_id: int
    node_id: int | None
    title: str
    images: tuple[str, ...]
    attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchCandidate:
    hobby_id: int
    title: str
    cover_url: str
    tags: tuple[str, ...] = ()
    detail: str = ""
    score: float = 0.0

    @property
    def url(self) -> str:
        return f"{BASE_URL}/hobby/{self.hobby_id}"


def parse_hpoi_hobby_id(text: str) -> int | None:
    """Return the hobby id from an Hpoi entry URL, including hpoi.com / hpoi.net / hpoi.net.cn."""
    match = _HOBBY_URL_RE.search((text or "").strip())
    if not match:
        return None
    return int(match.group(1))


def is_hpoi_hobby_url(text: str) -> bool:
    return parse_hpoi_hobby_id(text) is not None


def parse_hobby_ids(text: str) -> tuple[list[int], list[str]]:
    """Read entry ids from free text. Returns the ids in order and the tokens that were not understood."""
    ids: list[int] = []
    invalid: list[str] = []
    for token in re.split(r"[\s,;，；]+", text):
        if not token:
            continue
        match = _HOBBY_URL_RE.search(token)
        if match:
            hobby_id = int(match.group(1))
        elif token.isdigit():
            hobby_id = int(token)
        else:
            invalid.append(token)
            continue
        if hobby_id not in ids:
            ids.append(hobby_id)
    return ids, invalid


def normalize_image_url(url: str) -> str | None:
    """Map a thumbnail or full-size picture URL to its full-size address, without the query string."""
    match = _PIC_RE.match(url.strip())
    if not match:
        return None
    return f"{match['root']}n/{match['path']}"


def _collect(urls) -> list[str]:
    found: list[str] = []
    for url in urls:
        image = normalize_image_url(url or "")
        if image and image not in found:
            found.append(image)
    return found


def _title(soup: BeautifulSoup, hobby_id: int) -> str:
    name = soup.find("p", string=re.compile(r"^\s*中文名称"))
    if isinstance(name, Tag):
        text = name.get("title") or name.get_text().split("：", 1)[-1]
        if text.strip():
            return text.strip()
    meta = soup.find("meta", property="og:title")
    if isinstance(meta, Tag) and meta.get("content"):
        return str(meta["content"]).split("|")[0].strip()
    if soup.title and soup.title.string:
        return soup.title.string.split("|")[0].strip()
    return f"hobby_{hobby_id}"


def _extract_attributes(soup: BeautifulSoup) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for item in soup.select(".hpoi-infoList-item"):
        key_el = item.select_one("span")
        val_el = item.select_one("p")
        if not key_el or not val_el:
            continue
        key = key_el.get_text(" ", strip=True).rstrip("：:").strip()
        val = re.sub(r"\s+", " ", val_el.get_text(" ", strip=True)).strip()
        if not key or not val or val == "点击进入":
            continue
        if key not in attrs:
            attrs[key] = val
    return attrs


def parse_page(html: str, hobby_id: int) -> HobbyPage:
    """Parse an entry page. `images` holds only the first batch that the page embeds."""
    soup = BeautifulSoup(html, "lxml")
    modal = soup.select_one("#intelligenceModal")
    images = _collect(a.get("href") for a in modal.select("a[href]")) if modal else []
    if not images:
        images = _collect(img.get("src") for img in soup.select(".swiper-gallery img[src]"))
    init = _INIT_RE.search(html)
    return HobbyPage(
        hobby_id=hobby_id,
        node_id=int(init.group(1)) if init else None,
        title=_title(soup, hobby_id),
        images=tuple(images),
        attributes=_extract_attributes(soup),
    )


def parse_gallery_fragment(text: str) -> list[str]:
    """Parse one batch returned by the "load more" gallery endpoint."""
    fragment = text.split(_GALLERY_MARKER)[-1]
    if not fragment.strip():
        return []
    soup = BeautifulSoup(fragment, "lxml")
    return _collect(a.get("href") for a in soup.select("a[href]"))


def gallery_url(node_id: int, hobby_id: int, offset: int) -> str:
    return (
        f"{BASE_URL}/hobby/gallery/{node_id}"
        f"?ndoeId={node_id}&itemId={hobby_id}&items=12&action=official&offset={offset}"
    )


def search_url(keyword: str, category: int | None = None) -> str:
    params: dict[str, str | int] = {"keyword": keyword.strip()}
    if category is not None:
        params["category"] = category
    return f"{BASE_URL}/search?{urlencode(params)}"


def parse_search_results(html: str, limit: int = 20) -> list[SearchCandidate]:
    """Parse Hpoi /search result list items into SearchCandidate objects."""
    soup = BeautifulSoup(html, "lxml")
    candidates: list[SearchCandidate] = []
    seen: set[int] = set()

    for li in soup.select("#result-content li.media, ul.media-list li.media"):
        heading = li.select_one("h4.media-heading a[href]") or li.select_one("a[href*='/hobby/']")
        if not heading:
            continue
        href = str(heading.get("href") or "")
        match = _HOBBY_HREF_RE.search(href)
        if not match:
            continue
        hobby_id = int(match.group(1))
        if hobby_id in seen:
            continue
        seen.add(hobby_id)

        title = re.sub(r"\s+", " ", heading.get_text(" ", strip=True)).strip()
        if not title:
            img_for_alt = li.select_one("img[alt]")
            title = str(img_for_alt.get("alt") or f"hobby_{hobby_id}").strip() if img_for_alt else f"hobby_{hobby_id}"

        img = li.select_one("img.list-item-img[src], img[src]")
        cover_url = str(img.get("src") or "").strip() if img else ""
        if cover_url.startswith("//"):
            cover_url = "https:" + cover_url
        elif cover_url.startswith("/"):
            cover_url = BASE_URL + cover_url

        tags: list[str] = []
        for tag_el in li.select("span.label-tag"):
            tag_text = tag_el.get_text(" ", strip=True)
            if tag_text and tag_text not in tags:
                tags.append(tag_text)

        detail_el = li.select_one("p.list-item-detail")
        detail = re.sub(r"\s+", " ", detail_el.get_text(" ", strip=True)).strip() if detail_el else ""

        candidates.append(
            SearchCandidate(
                hobby_id=hobby_id,
                title=title,
                cover_url=cover_url,
                tags=tuple(tags),
                detail=detail,
            )
        )
        if len(candidates) >= limit:
            break

    return candidates


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_SPLIT_RE.split(text.strip()) if len(tok) >= 2]


def rank_candidates(
    candidates: list[SearchCandidate],
    *,
    brand: str = "",
    grade_or_scale: str = "",
    model_code: str = "",
    query_text: str = "",
) -> list[SearchCandidate]:
    """Score and sort Hpoi candidates against recognized model attributes."""
    brand_key = brand.strip()
    brand_aliases = _BRAND_SYNONYMS.get(brand_key, (brand_key.lower(),)) if brand_key else ()
    grade_tokens = _tokenize(grade_or_scale)
    code_norm = re.sub(r"[\s\-_]+", "", model_code).lower()
    query_tokens = _tokenize(query_text)

    scored: list[tuple[float, int, SearchCandidate]] = []
    for idx, item in enumerate(candidates):
        haystack = f"{item.title} {' '.join(item.tags)} {item.detail}".lower()
        haystack_compact = re.sub(r"[\s\-_]+", "", haystack)
        score = max(0.0, 10.0 - idx * 0.25)

        if brand_aliases and any(alias in haystack for alias in brand_aliases if alias):
            score += 25.0

        if code_norm and len(code_norm) >= 3 and code_norm in haystack_compact:
            score += 35.0

        for gtok in grade_tokens:
            if gtok in haystack:
                score += 12.0

        if query_tokens:
            matched = sum(1 for tok in query_tokens if tok in haystack)
            score += (matched / len(query_tokens)) * 30.0

        scored.append(
            (
                score,
                -idx,
                SearchCandidate(
                    hobby_id=item.hobby_id,
                    title=item.title,
                    cover_url=item.cover_url,
                    tags=item.tags,
                    detail=item.detail,
                    score=round(score, 1),
                ),
            )
        )

    scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return [entry[2] for entry in scored]


def safe_dirname(title: str, hobby_id: int) -> str:
    """Folder name for one entry. The id keeps entries with the same name apart."""
    name = _UNSAFE_NAME_RE.sub("_", title).strip(" ._")[:80].rstrip(" ._")
    return f"{name}_{hobby_id}" if name else str(hobby_id)
