"""Image work done in worker processes: decode, fit to the canvas, encode, write."""

from __future__ import annotations

import base64
import math
import os
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

EXTENSIONS = {"jpg": ".jpg", "png": ".png", "webp": ".webp"}
DEFAULT_QUALITY = 90
MIN_QUALITY = 20
_MAX_SIDE = {"jpg": 65500, "png": 65500, "webp": 16383}
_MIN_SHRINK_SIDE = 64
_BLUR_WORK_SIDE = 256


@dataclass(frozen=True)
class ExportOptions:
    fmt: str = "jpg"
    ratio: tuple[int, int] | None = (1, 1)
    """Width:height of the output canvas. None keeps the source ratio."""
    fill: str = "white"
    """How to fill the canvas around the picture: "white" or "blur"."""
    short_side: int | None = 1080
    """Length of the shorter canvas side in pixels. None keeps the source pixels."""
    max_kb: int = 3072
    """Upper bound for the file size in KB. 0 means no bound."""
    auto_trim: bool = False
    """Trim uniform white/black margins before fitting into a fixed canvas."""


@dataclass(frozen=True)
class ExportResult:
    path: str
    width: int
    height: int
    size: int
    quality: int | None
    within_limit: bool
    shrunk: bool


def init_worker() -> None:
    # One OpenCV thread per worker process; the pool already uses every core.
    cv2.setNumThreads(1)


def canvas_size(width: int, height: int, ratio: tuple[int, int] | None, short_side: int | None) -> tuple[int, int]:
    """Output canvas for a source of the given size."""
    if ratio is None:
        if short_side is None:
            return width, height
        scale = short_side / min(width, height)
        return max(1, round(width * scale)), max(1, round(height * scale))
    ratio_w, ratio_h = ratio
    if short_side is not None:
        if ratio_w >= ratio_h:
            return round(short_side * ratio_w / ratio_h), short_side
        return short_side, round(short_side * ratio_h / ratio_w)
    # Keep the source pixels: the smallest canvas of this ratio that holds the picture.
    if width * ratio_h >= height * ratio_w:
        return width, math.ceil(width * ratio_h / ratio_w)
    return math.ceil(height * ratio_w / ratio_h), height


def decode(data: bytes) -> np.ndarray:
    """Decode to 8-bit BGR. Transparent areas become white."""
    buffer = np.frombuffer(data, np.uint8)
    # JPEG has no alpha, and this flag set applies the EXIF rotation.
    flags = cv2.IMREAD_COLOR if data[:3] == b"\xff\xd8\xff" else cv2.IMREAD_UNCHANGED
    image = cv2.imdecode(buffer, flags)
    if image is None:
        raise ValueError("无法解码图片")
    if image.dtype == np.uint16:
        image = (image >> 8).astype(np.uint8)
    elif image.dtype != np.uint8:
        image = np.clip(image * 255.0, 0, 255).astype(np.uint8)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    channels = image.shape[2]
    if channels == 3:
        return image
    if channels == 1:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    alpha = image[..., -1]
    color = image[..., :3] if channels == 4 else cv2.cvtColor(image[..., 0], cv2.COLOR_GRAY2BGR)
    if int(alpha.min()) == 255:
        return np.ascontiguousarray(color)
    weight = alpha.astype(np.float32)[..., None] / 255.0
    flat = color.astype(np.float32) * weight + 255.0 * (1.0 - weight)
    return np.clip(flat + 0.5, 0, 255).astype(np.uint8)


def _resize(image: np.ndarray, width: int, height: int) -> np.ndarray:
    source_h, source_w = image.shape[:2]
    if (source_w, source_h) == (width, height):
        return image
    shrinking = width <= source_w and height <= source_h
    return cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_CUBIC)


def _blurred_background(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Source scaled to cover the canvas and blurred. Blurring happens on a small copy to stay fast."""
    factor = min(1.0, _BLUR_WORK_SIDE / max(width, height))
    small_w = max(2, round(width * factor))
    small_h = max(2, round(height * factor))
    source_h, source_w = image.shape[:2]
    scale = max(small_w / source_w, small_h / source_h)
    cover_w = max(small_w, math.ceil(source_w * scale))
    cover_h = max(small_h, math.ceil(source_h * scale))
    cover = _resize(image, cover_w, cover_h)
    left = (cover_w - small_w) // 2
    top = (cover_h - small_h) // 2
    small = cover[top : top + small_h, left : left + small_w]
    small = cv2.GaussianBlur(small, (0, 0), sigmaX=0.04 * max(small_w, small_h))
    return cv2.resize(small, (width, height), interpolation=cv2.INTER_CUBIC)


def _trim_uniform_borders(image: np.ndarray, *, pad_ratio: float = 0.04) -> np.ndarray:
    """Trim solid near-white or near-black outer margins while keeping a clean breathing pad."""
    h, w = image.shape[:2]
    if h < 40 or w < 40:
        return image

    corners = np.array([image[0, 0], image[0, w - 1], image[h - 1, 0], image[h - 1, w - 1]], dtype=np.int16)
    is_white_bg = bool(np.all(corners >= 242))
    is_black_bg = bool(np.all(corners <= 14))
    if not (is_white_bg or is_black_bg):
        return image

    if is_white_bg:
        fg_mask = np.any(image < 242, axis=2)
    else:
        fg_mask = np.any(image > 14, axis=2)

    ys = np.where(fg_mask.any(axis=1))[0]
    xs = np.where(fg_mask.any(axis=0))[0]
    if ys.size == 0 or xs.size == 0:
        return image

    top, bottom = int(ys[0]), int(ys[-1]) + 1
    left, right = int(xs[0]), int(xs[-1]) + 1
    crop_h, crop_w = bottom - top, right - left
    # Avoid over-cropping tiny artifacts or images that already fill the frame.
    if crop_h < h * 0.15 or crop_w < w * 0.15:
        return image
    if crop_h >= h * 0.96 and crop_w >= w * 0.96:
        return image

    pad_y = round(crop_h * pad_ratio)
    pad_x = round(crop_w * pad_ratio)
    y0 = max(0, top - pad_y)
    y1 = min(h, bottom + pad_y)
    x0 = max(0, left - pad_x)
    x1 = min(w, right + pad_x)
    return np.ascontiguousarray(image[y0:y1, x0:x1])


def render(image: np.ndarray, options: ExportOptions) -> np.ndarray:
    """Scale the picture into the output canvas and fill what is left."""
    if options.auto_trim and options.ratio is not None:
        image = _trim_uniform_borders(image)
    source_h, source_w = image.shape[:2]
    canvas_w, canvas_h = canvas_size(source_w, source_h, options.ratio, options.short_side)
    limit = _MAX_SIDE[options.fmt]
    if max(canvas_w, canvas_h) > limit:
        factor = limit / max(canvas_w, canvas_h)
        canvas_w = max(1, int(canvas_w * factor))
        canvas_h = max(1, int(canvas_h * factor))

    scale = min(canvas_w / source_w, canvas_h / source_h)
    fit_w = min(canvas_w, max(1, round(source_w * scale)))
    fit_h = min(canvas_h, max(1, round(source_h * scale)))
    # A gap of a pixel or two is a rounding leftover: stretch over it.
    if canvas_w - fit_w <= 2 and canvas_h - fit_h <= 2:
        return _resize(image, canvas_w, canvas_h)

    picture = _resize(image, fit_w, fit_h)
    if options.fill == "blur":
        canvas = _blurred_background(image, canvas_w, canvas_h)
    else:
        canvas = np.full((canvas_h, canvas_w, 3), 255, np.uint8)
    left = (canvas_w - fit_w) // 2
    top = (canvas_h - fit_h) // 2
    canvas[top : top + fit_h, left : left + fit_w] = picture
    return canvas


def _encode(image: np.ndarray, fmt: str, quality: int) -> bytes:
    if fmt == "jpg":
        params = [cv2.IMWRITE_JPEG_QUALITY, quality, cv2.IMWRITE_JPEG_OPTIMIZE, 1]
    elif fmt == "webp":
        params = [cv2.IMWRITE_WEBP_QUALITY, quality]
    else:
        params = [cv2.IMWRITE_PNG_COMPRESSION, 6]
    ok, encoded = cv2.imencode(EXTENSIONS[fmt], image, params)
    if not ok:
        raise ValueError("图片编码失败")
    return encoded.tobytes()


def encode(image: np.ndarray, options: ExportOptions) -> tuple[bytes, np.ndarray, int | None, bool]:
    """Encode within the size bound. Returns the bytes, the image that was encoded, the quality, and whether the bound was met."""
    limit = options.max_kb * 1024
    if options.fmt == "png":
        payload = _encode(image, "png", 0)
        return payload, image, None, limit <= 0 or len(payload) <= limit

    payload = _encode(image, options.fmt, DEFAULT_QUALITY)
    if limit <= 0 or len(payload) <= limit:
        return payload, image, DEFAULT_QUALITY, True

    while True:
        lowest = _encode(image, options.fmt, MIN_QUALITY)
        if len(lowest) <= limit:
            # Highest quality that still fits.
            best, best_quality = lowest, MIN_QUALITY
            low, high = MIN_QUALITY + 1, DEFAULT_QUALITY - 1
            while low <= high:
                middle = (low + high) // 2
                candidate = _encode(image, options.fmt, middle)
                if len(candidate) <= limit:
                    best, best_quality = candidate, middle
                    low = middle + 1
                else:
                    high = middle - 1
            return best, image, best_quality, True

        height, width = image.shape[:2]
        if min(width, height) <= _MIN_SHRINK_SIDE:
            return lowest, image, MIN_QUALITY, False
        # Too large even at the lowest quality: reduce the pixel count and try again.
        factor = min(0.9, max(0.5, math.sqrt(limit / len(lowest)) * 0.95))
        image = _resize(image, max(1, round(width * factor)), max(1, round(height * factor)))


def export_image(data: bytes, out_path: str, options: ExportOptions) -> ExportResult:
    """Convert one downloaded image and write it to `out_path`."""
    rendered = render(decode(data), options)
    payload, final, quality, within_limit = encode(rendered, options)
    temporary = out_path + ".part"
    with open(temporary, "wb") as handle:
        handle.write(payload)
    os.replace(temporary, out_path)
    height, width = final.shape[:2]
    return ExportResult(
        path=out_path,
        width=width,
        height=height,
        size=len(payload),
        quality=quality,
        within_limit=within_limit,
        shrunk=final.shape != rendered.shape,
    )


def export_local_image(src_path: str | Path, out_path: str, options: ExportOptions) -> ExportResult:
    """Convert a local image file (e.g. real product photo) with the same 1:1 JPG pipeline."""
    raw = Path(src_path).read_bytes()
    return export_image(raw, out_path, options)


def make_thumbnail_bytes(data: bytes, max_side: int = 240) -> bytes:
    """Generate a compact JPEG thumbnail for responsive GUI preview grids."""
    image = decode(data)
    h, w = image.shape[:2]
    scale = min(1.0, max_side / max(w, h))
    if scale < 1.0:
        image = _resize(image, max(1, round(w * scale)), max(1, round(h * scale)))
    return _encode(image, "jpg", 82)


def prepare_vision_image_data_url(
    image_path: str | Path,
    *,
    max_side: int = 1280,
    quality: int = 85,
) -> str:
    """Read, EXIF-orient, resize, and encode a local photo as a JPEG data URL for Vision APIs."""
    raw = Path(image_path).read_bytes()
    image = decode(raw)
    h, w = image.shape[:2]
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        image = _resize(image, max(1, round(w * scale)), max(1, round(h * scale)))
    encoded = _encode(image, "jpg", quality)
    b64 = base64.b64encode(encoded).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"
