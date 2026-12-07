"""Turn hpoi entry pages into a title and a list of full-size official image URLs."""

from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

BASE_URL = "https://www.hpoi.net"

_HOBBY_URL_RE = re.compile(r"hpoi\.net(?:\.cn)?/hobby/(\d+)", re.IGNORECASE)
_INIT_RE = re.compile(r"fn\.init\(\s*fn\s*,\s*(\d+)\s*,\s*(\d+)\s*\)")
_PIC_RE = re.compile(r"^(?P<root>https?://[^/]+/gk/pic/)(?:s|n|raw)/(?P<path>[^?#]+)")
_GALLERY_MARKER = "{av-masonry-loaded}"
_UNSAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


@dataclass(frozen=True)
class HobbyPage:
    hobby_id: int
    node_id: int | None
    title: str
    images: tuple[str, ...]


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


def safe_dirname(title: str, hobby_id: int) -> str:
    """Folder name for one entry. The id keeps entries with the same name apart."""
    name = _UNSAFE_NAME_RE.sub("_", title).strip(" ._")[:80].rstrip(" ._")
    return f"{name}_{hobby_id}" if name else str(hobby_id)
