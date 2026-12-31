"""Pinduoduo Merchant Workbench (mms.pinduoduo.com) persistent browser session, QR login, and publisher.

Architecture note:
Instead of exporting/importing fragile cookies.json files, each shop uses an isolated Chromium/Edge
persistent user_data_dir profile. This retains full browser fingerprint, IndexedDB, LocalStorage,
and device tokens across restarts, significantly reducing re-login prompts and anti-bot friction.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hpoi_dl.secrets import app_data_dir
from hpoi_dl.templates import PublishDraft

PDD_MMS_HOME_URL = "https://mms.pinduoduo.com/home/"
PDD_MMS_LOGIN_URL = "https://mms.pinduoduo.com/login/"
PDD_MMS_GOODS_ADD_URL = "https://mms.pinduoduo.com/goods/goods_add"

_SAFE_PROFILE_RE = re.compile(r"[^a-zA-Z0-9_\-\u4e00-\u9fff]+")

DEFAULT_SELECTORS: dict[str, list[str]] = {
    "qr_tab_switch": [
        "text=扫码登录",
        "text=二维码登录",
        "[class*='qr-tab']",
        "[class*='qrcode-tab']",
        "[class*='login-type'] [class*='qr']",
        "[data-testid*='qr']",
    ],
    "qr_image": [
        "[class*='qrcode'] img",
        "[class*='qr-code'] img",
        "[class*='qrcode'] canvas",
        "[class*='qr-code'] canvas",
        "img[src*='qr']",
        "img[src^='data:image']",
        "canvas",
    ],
    "qr_refresh": [
        "text=刷新二维码",
        "text=点击刷新",
        "text=重新获取",
        "[class*='refresh']",
    ],
    "shop_name": [
        "[class*='mall-name']",
        "[class*='shop-name']",
        "[class*='merchant-name']",
        "[class*='header'] [class*='name']",
    ],
    "category_search_input": [
        "input[placeholder*='类目']",
        "input[placeholder*='搜索商品分类']",
        "input[placeholder*='请输入商品名称']",
    ],
    "category_next_btn": [
        "button:has-text('确认发布该类商品')",
        "button:has-text('下一步')",
        "button:has-text('确认选择')",
    ],
    "title_input": [
        "input[placeholder*='商品标题']",
        "input[placeholder*='请输入标题']",
        "textarea[placeholder*='商品标题']",
        "input[name*='goodsName']",
    ],
    "main_image_file_input": [
        "[class*='carousel'] input[type='file']",
        "[class*='main-img'] input[type='file']",
        "[class*='goods-img'] input[type='file']",
    ],
    "detail_image_file_input": [
        "[class*='detail'] input[type='file']",
        "[class*='desc'] input[type='file']",
    ],
    "sku_spec_name_input": [
        "input[placeholder*='规格名']",
        "input[placeholder*='规格名称']",
        "input[name*='specName']",
    ],
    "sku_spec_value_input": [
        "input[placeholder*='规格值']",
        "input[placeholder*='请输入规格']",
        "input[name*='specValue']",
    ],
    "shipping_template_select": [
        "[class*='freight'] [class*='select']",
        "[class*='shipping'] [class*='select']",
        "input[placeholder*='运费模板']",
    ],
    "group_price_input": [
        "input[placeholder*='拼单价']",
        "input[placeholder*='团购价']",
        "input[name*='groupPrice']",
    ],
    "single_price_input": [
        "input[placeholder*='单买价']",
        "input[placeholder*='单独购买']",
        "input[name*='normalPrice']",
    ],
    "market_price_input": [
        "input[placeholder*='市场价']",
        "input[placeholder*='参考价']",
        "input[name*='marketPrice']",
    ],
    "stock_input": [
        "input[placeholder*='库存']",
        "input[name*='quantity']",
        "input[name*='stock']",
    ],
    "description_input": [
        "textarea[placeholder*='商品描述']",
        "textarea[placeholder*='详情']",
        "[class*='desc'] textarea",
    ],
    "save_draft_btn": [
        "button:has-text('保存草稿')",
        "button:has-text('存草稿')",
    ],
    "submit_publish_btn": [
        "button:has-text('提交并上架')",
        "button:has-text('立即发布')",
        "button:has-text('提交审核')",
    ],
}


class PddBrowserError(Exception):
    pass


@dataclass
class ShopProfileMeta:
    profile_id: str
    display_name: str = "默认拼多多店铺"
    shop_name: str = ""
    browser_channel: str = "auto"
    logged_in: bool = False
    last_verified_utc: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], fallback_id: str) -> ShopProfileMeta:
        return cls(
            profile_id=str(data.get("profile_id") or fallback_id),
            display_name=str(data.get("display_name") or fallback_id),
            shop_name=str(data.get("shop_name") or ""),
            browser_channel=str(data.get("browser_channel") or "auto"),
            logged_in=bool(data.get("logged_in", False)),
            last_verified_utc=str(data.get("last_verified_utc") or ""),
        )


@dataclass(frozen=True)
class PddEvent:
    kind: str  # "status" | "qr_image" | "logged_in" | "step" | "warning" | "done" | "error"
    message: str = ""
    qr_png: bytes | None = None
    shop_name: str = ""
    logged_in: bool = False
    report: PublishReport | None = None


@dataclass
class PublishReport:
    status: str  # "draft_ready" | "submitted" | "needs_login" | "failed"
    message: str
    filled_fields: list[str] = field(default_factory=list)
    skipped_fields: list[str] = field(default_factory=list)
    uploaded_main_count: int = 0
    uploaded_detail_count: int = 0
    page_url: str = ""


PddEventCallback = Callable[[PddEvent], None]


def _emit(cb: PddEventCallback | None, event: PddEvent) -> None:
    if cb is not None:
        cb(event)


def sanitize_profile_id(name: str) -> str:
    cleaned = _SAFE_PROFILE_RE.sub("_", name.strip()).strip("_")
    return cleaned[:40] or "default"


def profiles_root_dir() -> Path:
    root = app_data_dir() / "pdd_profiles"
    root.mkdir(parents=True, exist_ok=True)
    return root


def profile_dir(profile_id: str) -> Path:
    safe_id = sanitize_profile_id(profile_id)
    path = profiles_root_dir() / safe_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def browser_user_data_dir(profile_id: str) -> Path:
    path = profile_dir(profile_id) / "chromium_profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_profile_meta(profile_id: str) -> ShopProfileMeta:
    safe_id = sanitize_profile_id(profile_id)
    meta_path = profile_dir(safe_id) / "profile_meta.json"
    if not meta_path.is_file():
        meta = ShopProfileMeta(
            profile_id=safe_id,
            display_name="默认拼多多店铺" if safe_id == "default" else safe_id,
        )
        save_profile_meta(meta)
        return meta
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return ShopProfileMeta.from_dict(raw, safe_id)
    except (OSError, json.JSONDecodeError):
        pass
    return ShopProfileMeta(profile_id=safe_id, display_name=safe_id)


def save_profile_meta(meta: ShopProfileMeta) -> None:
    meta_path = profile_dir(meta.profile_id) / "profile_meta.json"
    tmp = meta_path.with_suffix(".json.part")
    tmp.write_text(json.dumps(meta.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, meta_path)


def list_profiles() -> list[ShopProfileMeta]:
    root = profiles_root_dir()
    found: list[ShopProfileMeta] = []
    for child in sorted(root.iterdir()):
        if child.is_dir():
            found.append(load_profile_meta(child.name))
    if not found:
        found.append(load_profile_meta("default"))
    return found


def reset_profile_session(profile_id: str) -> ShopProfileMeta:
    """Clear the persistent browser directory for a shop to force fresh QR login."""
    safe_id = sanitize_profile_id(profile_id)
    user_dir = profile_dir(safe_id) / "chromium_profile"
    if user_dir.exists():
        shutil.rmtree(user_dir, ignore_errors=True)
    user_dir.mkdir(parents=True, exist_ok=True)
    meta = load_profile_meta(safe_id)
    meta.logged_in = False
    meta.shop_name = ""
    meta.last_verified_utc = ""
    save_profile_meta(meta)
    return meta


def load_selectors() -> dict[str, list[str]]:
    """Load merged selectors, allowing hot-reload overrides via `pdd_selectors.json`."""
    merged = {k: list(v) for k, v in DEFAULT_SELECTORS.items()}
    override_path = app_data_dir() / "pdd_selectors.json"
    if override_path.is_file():
        try:
            custom = json.loads(override_path.read_text(encoding="utf-8"))
            if isinstance(custom, dict):
                for key, val in custom.items():
                    if isinstance(val, list):
                        merged[str(key)] = [str(item) for item in val if str(item).strip()]
        except (OSError, json.JSONDecodeError):
            pass
    return merged


def _resolve_browser_channels(preferred: str) -> list[str | None]:
    """Return ordered Playwright channel candidates for Windows / Linux / macOS."""
    pref = preferred.strip().lower()
    if pref in {"msedge", "chrome"}:
        return [pref, None]
    if pref == "chromium":
        return [None]
    # Auto: prefer system Edge (built into Windows 10/11), then Chrome, then Playwright Chromium.
    return ["msedge", "chrome", None]


async def _launch_persistent_context(
    playwright,
    profile_id: str,
    *,
    headless: bool,
    preferred_channel: str = "auto",
):
    user_data = str(browser_user_data_dir(profile_id))
    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    last_exc: Exception | None = None
    for channel in _resolve_browser_channels(preferred_channel):
        kwargs: dict[str, Any] = {
            "user_data_dir": user_data,
            "headless": headless,
            "viewport": {"width": 1440, "height": 900},
            "locale": "zh-CN",
            "timezone_id": "Asia/Shanghai",
            "args": launch_args,
        }
        if channel is not None:
            kwargs["channel"] = channel
        try:
            context = await playwright.chromium.launch_persistent_context(**kwargs)
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            return context, (channel or "chromium")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise PddBrowserError(
        "无法启动浏览器。请确认本机已安装 Microsoft Edge 或 Google Chrome，"
        f"或执行 `playwright install chromium`。底层错误：{last_exc}"
    )


def _import_playwright():
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise PddBrowserError(
            "未安装 Playwright 依赖。请运行 `pip install playwright`（Windows 推荐直接复用系统 Edge，无需额外下载浏览器）。"
        ) from exc
    return async_playwright


async def _is_logged_in(page) -> bool:
    url = (page.url or "").lower()
    if "mms.pinduoduo.com" not in url:
        return False
    if "/login" in url or "login.html" in url:
        return False
    try:
        cookies = await page.context.cookies("https://mms.pinduoduo.com")
        cookie_names = {c.get("name", "") for c in cookies}
        if "PASS_ID" in cookie_names or "_nano_fp" in cookie_names:
            return True
    except Exception:  # noqa: BLE001
        pass
    return "/home" in url or "/goods" in url


async def _extract_shop_name(page, selectors: dict[str, list[str]]) -> str:
    for sel in selectors.get("shop_name", []):
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=800):
                text = (await loc.inner_text()).strip()
                if text and len(text) <= 40:
                    return text
        except Exception:  # noqa: BLE001
            continue
    return ""


async def _click_first_visible(page, selector_list: list[str], *, timeout_ms: int = 1200) -> bool:
    for sel in selector_list:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=timeout_ms):
                await loc.click(timeout=timeout_ms)
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


async def _capture_qr_png(page, selectors: dict[str, list[str]]) -> bytes | None:
    """Locate the QR code element on PDD login page and screenshot it as PNG bytes."""
    for sel in selectors.get("qr_image", []):
        try:
            count = await page.locator(sel).count()
            for i in range(min(count, 6)):
                loc = page.locator(sel).nth(i)
                if not await loc.is_visible(timeout=400):
                    continue
                box = await loc.bounding_box()
                if not box:
                    continue
                w, h = box["width"], box["height"]
                # QR codes are nearly square and at least 110x110 px.
                if 110 <= w <= 420 and 110 <= h <= 420 and 0.75 <= (w / max(h, 1)) <= 1.35:
                    return await loc.screenshot(type="png")
        except Exception:  # noqa: BLE001
            continue

    # Fallback: clip around the right/center login card so the user still gets a scannable image.
    try:
        return await page.screenshot(type="png", full_page=False)
    except Exception:  # noqa: BLE001
        return None


async def check_session_status(
    profile_id: str,
    *,
    preferred_channel: str = "auto",
    on_event: PddEventCallback | None = None,
) -> ShopProfileMeta:
    """Verify whether the persistent browser profile currently holds an active PDD MMS session."""
    async_playwright = _import_playwright()
    selectors = load_selectors()
    meta = load_profile_meta(profile_id)
    _emit(on_event, PddEvent(kind="status", message=f"正在检测店铺「{meta.display_name}」的本地浏览器会话..."))

    async with async_playwright() as p:
        context, used_channel = await _launch_persistent_context(
            p,
            profile_id,
            headless=True,
            preferred_channel=preferred_channel,
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(PDD_MMS_HOME_URL, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)
            logged_in = await _is_logged_in(page)
            shop_name = await _extract_shop_name(page, selectors) if logged_in else ""
            meta.logged_in = logged_in
            meta.browser_channel = used_channel
            if shop_name:
                meta.shop_name = shop_name
            meta.last_verified_utc = datetime.now(timezone.utc).isoformat()
            save_profile_meta(meta)
            msg = (
                f"会话有效，已登录拼多多商家后台（{meta.shop_name or meta.display_name}，引擎：{used_channel}）"
                if logged_in
                else "当前未登录或会话已过期，请点击「扫码登录」获取二维码。"
            )
            _emit(
                on_event,
                PddEvent(
                    kind="logged_in" if logged_in else "status",
                    message=msg,
                    shop_name=meta.shop_name,
                    logged_in=logged_in,
                ),
            )
            return meta
        finally:
            await context.close()


async def start_qr_login(
    profile_id: str,
    *,
    preferred_channel: str = "auto",
    show_browser: bool = False,
    timeout_sec: int = 180,
    cancel_event: threading.Event | None = None,
    on_event: PddEventCallback | None = None,
) -> ShopProfileMeta:
    """Open PDD MMS login page in persistent profile, stream QR PNG to GUI, and wait for scan."""
    async_playwright = _import_playwright()
    selectors = load_selectors()
    meta = load_profile_meta(profile_id)
    _emit(on_event, PddEvent(kind="status", message="正在启动本地持久化浏览器并加载拼多多登录二维码..."))

    async with async_playwright() as p:
        context, used_channel = await _launch_persistent_context(
            p,
            profile_id,
            headless=not show_browser,
            preferred_channel=preferred_channel,
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(PDD_MMS_LOGIN_URL, wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(1800)

            if await _is_logged_in(page):
                shop_name = await _extract_shop_name(page, selectors)
                meta.logged_in = True
                meta.browser_channel = used_channel
                if shop_name:
                    meta.shop_name = shop_name
                meta.last_verified_utc = datetime.now(timezone.utc).isoformat()
                save_profile_meta(meta)
                _emit(
                    on_event,
                    PddEvent(
                        kind="logged_in",
                        message=f"本地持久化会话仍然有效，无需重复扫码！（{meta.shop_name or meta.display_name}）",
                        shop_name=meta.shop_name,
                        logged_in=True,
                    ),
                )
                return meta

            # Switch to QR code login tab if needed.
            await _click_first_visible(page, selectors["qr_tab_switch"], timeout_ms=2500)
            await page.wait_for_timeout(1200)

            last_qr_bytes: bytes | None = None
            deadline = time.monotonic() + timeout_sec

            while time.monotonic() < deadline:
                if cancel_event and cancel_event.is_set():
                    _emit(on_event, PddEvent(kind="status", message="已取消扫码登录。"))
                    return meta

                if await _is_logged_in(page):
                    await page.wait_for_timeout(1500)
                    shop_name = await _extract_shop_name(page, selectors)
                    meta.logged_in = True
                    meta.browser_channel = used_channel
                    if shop_name:
                        meta.shop_name = shop_name
                    meta.last_verified_utc = datetime.now(timezone.utc).isoformat()
                    save_profile_meta(meta)
                    _emit(
                        on_event,
                        PddEvent(
                            kind="logged_in",
                            message=f"扫码登录成功！会话已保存到本地 Profile（{meta.shop_name or meta.display_name}）。",
                            shop_name=meta.shop_name,
                            logged_in=True,
                        ),
                    )
                    return meta

                # Refresh expired QR automatically if prompt appears.
                await _click_first_visible(page, selectors["qr_refresh"], timeout_ms=300)

                qr_png = await _capture_qr_png(page, selectors)
                if qr_png and qr_png != last_qr_bytes:
                    last_qr_bytes = qr_png
                    _emit(
                        on_event,
                        PddEvent(
                            kind="qr_image",
                            message="请使用拼多多商家版 App 或微信扫描二维码登录（如遇验证可勾选「显示浏览器窗口」手动处理）",
                            qr_png=qr_png,
                        ),
                    )

                await page.wait_for_timeout(1200)

            _emit(on_event, PddEvent(kind="error", message="等待扫码超时，请重新点击「获取登录二维码」。"))
            return meta
        finally:
            await context.close()


async def open_workbench_browser(
    profile_id: str,
    *,
    preferred_channel: str = "auto",
    target_url: str = PDD_MMS_HOME_URL,
    cancel_event: threading.Event | None = None,
    on_event: PddEventCallback | None = None,
) -> None:
    """Launch a visible persistent browser directly into PDD MMS reusing the saved session."""
    async_playwright = _import_playwright()
    _emit(on_event, PddEvent(kind="status", message="正在打开拼多多商家后台浏览器窗口..."))
    async with async_playwright() as p:
        context, _ = await _launch_persistent_context(
            p,
            profile_id,
            headless=False,
            preferred_channel=preferred_channel,
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(target_url, wait_until="domcontentloaded", timeout=35000)
            _emit(on_event, PddEvent(kind="status", message="已打开商家后台窗口；关闭浏览器后会话自动保存。"))
            while context.pages:
                if cancel_event and cancel_event.is_set():
                    break
                await asyncio.sleep(0.5)
        finally:
            await context.close()


async def _fill_first(page, selector_list: list[str], value: str, *, timeout_ms: int = 1200) -> bool:
    if not value:
        return False
    for sel in selector_list:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=timeout_ms):
                await loc.click(timeout=timeout_ms)
                await loc.fill(value, timeout=timeout_ms)
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


async def _fill_by_label_proximity(page, label_text: str, value: str) -> bool:
    """Fallback field matcher: find an input/textarea inside the same form-item as `label_text`."""
    if not label_text or not value:
        return False
    try:
        # Match common AntDesign / BeastUI / PDD MMS form-item layouts
        xpath = (
            f"//*[contains(normalize-space(text()), {json.dumps(label_text)})]"
            "/ancestor::*[self::div or self::tr or self::li][.//input or .//textarea][1]"
            "//*[self::input[not(@type='hidden') and not(@type='file') and not(@type='checkbox') and not(@type='radio')] or self::textarea][1]"
        )
        loc = page.locator(f"xpath={xpath}").first
        if await loc.is_visible(timeout=700):
            await loc.click(timeout=700)
            await loc.fill(value, timeout=700)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


async def _select_dropdown_by_label(page, label_text: str, value: str) -> bool:
    """Fallback matcher for dropdown/combobox form items next to `label_text`."""
    if not label_text or not value:
        return False
    try:
        container_xpath = (
            f"//*[contains(normalize-space(text()), {json.dumps(label_text)})]"
            "/ancestor::*[self::div or self::tr or self::li]"
            "[.//select or .//*[@role='combobox'] or .//*[contains(@class,'select')]][1]"
        )
        # 1. Native <select>
        native = page.locator(f"xpath={container_xpath}//select[1]").first
        if await native.count() > 0 and await native.is_visible(timeout=500):
            try:
                await native.select_option(label=value, timeout=800)
                return True
            except Exception:  # noqa: BLE001
                pass

        # 2. Custom dropdown / combobox (AntD / BeastUI style)
        trigger = page.locator(
            f"xpath={container_xpath}//*[(@role='combobox') or contains(@class,'select-selector') or contains(@class,'select-selection') or contains(@class,'select')][1]"
        ).first
        if await trigger.count() > 0 and await trigger.is_visible(timeout=600):
            await trigger.click(timeout=700)
            await page.wait_for_timeout(300)
            option = page.locator(
                "[role='option'], [class*='select-item'], [class*='dropdown-item'], [class*='menu-item'], li"
            ).filter(has_text=value).first
            if await option.count() > 0 and await option.is_visible(timeout=700):
                await option.click(timeout=700)
                return True
            # Dismiss open dropdown cleanly if no matching option was found.
            await page.keyboard.press("Escape")
    except Exception:  # noqa: BLE001
        pass
    return False


async def _set_choice_by_text(page, label_text: str, desired: bool) -> bool:
    """Toggle a checkbox/switch/radio label if visible on the page."""
    try:
        xpath = (
            f"//*[contains(normalize-space(text()), {json.dumps(label_text)})]"
            "/ancestor-or-self::*[self::label or self::div or self::span][.//input[@type='checkbox' or @type='radio']][1]"
            "//input[@type='checkbox' or @type='radio'][1]"
        )
        inp = page.locator(f"xpath={xpath}").first
        if await inp.count() > 0:
            is_checked = await inp.is_checked()
            if is_checked != desired:
                await inp.click(force=True, timeout=700)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


async def _upload_images_to_selectors(
    page,
    selector_list: list[str],
    image_paths: list[str],
    *,
    fallback_selector: str = "input[type='file'][accept*='image']",
    fallback_index: int = 0,
) -> int:
    valid = [str(Path(p).resolve()) for p in image_paths if p and Path(p).is_file()]
    if not valid:
        return 0
    for sel in selector_list:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0:
                await loc.set_input_files(valid)
                await page.wait_for_timeout(1200)
                return len(valid)
        except Exception:  # noqa: BLE001
            continue
    if fallback_selector:
        try:
            all_inputs = page.locator(fallback_selector)
            if await all_inputs.count() > fallback_index:
                await all_inputs.nth(fallback_index).set_input_files(valid)
                await page.wait_for_timeout(1200)
                return len(valid)
        except Exception:  # noqa: BLE001
            pass
    return 0


async def _select_category_path(
    page,
    category_path: list[str],
    selectors: dict[str, list[str]],
    on_event: PddEventCallback | None,
) -> bool:
    if not category_path:
        return False
    # Try clicking each category level in order.
    matched_any = False
    for level in category_path:
        try:
            item = page.get_by_text(level, exact=False).first
            if await item.is_visible(timeout=1800):
                await item.click(timeout=1800)
                await page.wait_for_timeout(500)
                matched_any = True
        except Exception:  # noqa: BLE001
            continue

    if not matched_any:
        leaf = category_path[-1]
        if await _fill_first(page, selectors["category_search_input"], leaf, timeout_ms=1500):
            await page.wait_for_timeout(1200)
            try:
                first_hit = page.get_by_text(leaf, exact=False).first
                if await first_hit.is_visible(timeout=1500):
                    await first_hit.click(timeout=1500)
                    matched_any = True
            except Exception:  # noqa: BLE001
                pass

    if matched_any:
        _emit(on_event, PddEvent(kind="step", message=f"已选择类目路径：{' > '.join(category_path)}"))
        await _click_first_visible(page, selectors["category_next_btn"], timeout_ms=2000)
        await page.wait_for_timeout(1500)
    return matched_any


async def publish_goods(
    profile_id: str,
    draft: PublishDraft,
    *,
    preferred_channel: str = "auto",
    auto_submit: bool = False,
    keep_browser_open_for_confirm: bool = True,
    cancel_event: threading.Event | None = None,
    on_event: PddEventCallback | None = None,
) -> PublishReport:
    """Publish a rendered PublishDraft to mms.pinduoduo.com using the persistent profile."""
    async_playwright = _import_playwright()
    selectors = load_selectors()
    meta = load_profile_meta(profile_id)
    report = PublishReport(status="failed", message="")

    _emit(
        on_event,
        PddEvent(
            kind="step",
            message=f"正在启动拼多多店铺「{meta.display_name}」持久化浏览器会话...",
        ),
    )

    async with async_playwright() as p:
        context, used_channel = await _launch_persistent_context(
            p,
            profile_id,
            headless=False,
            preferred_channel=preferred_channel,
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(PDD_MMS_GOODS_ADD_URL, wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(2000)

            if not await _is_logged_in(page):
                meta.logged_in = False
                save_profile_meta(meta)
                report.status = "needs_login"
                report.message = "当前店铺未登录或会话已过期，请先到「拼多多会话」标签页扫码登录。"
                report.page_url = page.url
                _emit(on_event, PddEvent(kind="error", message=report.message, report=report))
                return report

            meta.logged_in = True
            meta.browser_channel = used_channel
            meta.last_verified_utc = datetime.now(timezone.utc).isoformat()
            save_profile_meta(meta)

            # 1. Category selection
            if await _select_category_path(page, draft.category_path, selectors, on_event):
                report.filled_fields.append("商品类目")
            else:
                report.skipped_fields.append(f"商品类目（请在浏览器中手动确认：{' > '.join(draft.category_path)}）")

            # 2. Title
            if await _fill_first(page, selectors["title_input"], draft.title) or await _fill_by_label_proximity(
                page, "商品标题", draft.title
            ):
                report.filled_fields.append("商品标题")
                _emit(on_event, PddEvent(kind="step", message=f"已填充商品标题：{draft.title}"))
            else:
                report.skipped_fields.append("商品标题")

            # 3. Main / carousel images (1:1 JPG)
            uploaded_main = await _upload_images_to_selectors(
                page,
                selectors["main_image_file_input"],
                draft.main_images,
                fallback_index=0,
            )
            report.uploaded_main_count = uploaded_main
            if uploaded_main > 0:
                report.filled_fields.append(f"商品主图({uploaded_main}张)")
                _emit(on_event, PddEvent(kind="step", message=f"已上传 {uploaded_main} 张 1:1 JPG 主图"))
            else:
                report.skipped_fields.append(f"商品主图（共 {len(draft.main_images)} 张本地图片待上传）")

            # 4. Product attributes from template (text input + dropdown fallback)
            attr_filled = 0
            for attr_key, attr_val in draft.attributes.items():
                if await _fill_by_label_proximity(page, attr_key, attr_val) or await _select_dropdown_by_label(
                    page, attr_key, attr_val
                ):
                    attr_filled += 1
            if attr_filled:
                report.filled_fields.append(f"商品属性({attr_filled}/{len(draft.attributes)}项)")
                _emit(on_event, PddEvent(kind="step", message=f"已自动填充 {attr_filled} 项商品属性"))
            elif draft.attributes:
                report.skipped_fields.append("商品属性（下拉/自定义属性请核对）")

            # 5. SKU spec, pricing & stock
            if draft.sku_spec_name:
                if await _fill_first(page, selectors["sku_spec_name_input"], draft.sku_spec_name) or await _fill_by_label_proximity(
                    page, "规格名", draft.sku_spec_name
                ):
                    report.filled_fields.append("SKU规格名")
            if draft.sku_spec_value:
                if await _fill_first(page, selectors["sku_spec_value_input"], draft.sku_spec_value) or await _fill_by_label_proximity(
                    page, "规格值", draft.sku_spec_value
                ):
                    report.filled_fields.append("SKU规格值")

            if await _fill_first(page, selectors["group_price_input"], draft.group_price) or await _fill_by_label_proximity(
                page, "拼单价", draft.group_price
            ):
                report.filled_fields.append("拼单价")
            else:
                report.skipped_fields.append(f"拼单价（{draft.group_price}）")

            if await _fill_first(page, selectors["single_price_input"], draft.single_price) or await _fill_by_label_proximity(
                page, "单买价", draft.single_price
            ):
                report.filled_fields.append("单买价")
            else:
                report.skipped_fields.append(f"单买价（{draft.single_price}）")

            if draft.market_price:
                if await _fill_first(page, selectors["market_price_input"], draft.market_price) or await _fill_by_label_proximity(
                    page, "市场价", draft.market_price
                ):
                    report.filled_fields.append("市场价")

            if await _fill_first(page, selectors["stock_input"], str(draft.stock)) or await _fill_by_label_proximity(
                page, "库存", str(draft.stock)
            ):
                report.filled_fields.append("库存")
            else:
                report.skipped_fields.append(f"库存（{draft.stock}）")

            # 6. Shipping, goods type & service promises
            if draft.shipping_template:
                if await _select_dropdown_by_label(page, "运费模板", draft.shipping_template) or await _fill_first(
                    page, selectors["shipping_template_select"], draft.shipping_template
                ):
                    report.filled_fields.append("运费模板")
                else:
                    report.skipped_fields.append(f"运费模板（{draft.shipping_template}）")

            if draft.ship_within_hours:
                hours_label = f"{draft.ship_within_hours}小时"
                if await _select_dropdown_by_label(page, "承诺发货时间", hours_label) or await _set_choice_by_text(
                    page, hours_label, True
                ):
                    report.filled_fields.append(f"发货时效({hours_label})")

            if draft.goods_type:
                if await _set_choice_by_text(page, draft.goods_type, True):
                    report.filled_fields.append(f"商品类型({draft.goods_type})")

            service_hits = 0
            if await _set_choice_by_text(page, "7天无理由", draft.seven_day_return):
                service_hits += 1
            if await _set_choice_by_text(page, "假一赔十", draft.fake_one_pay_ten):
                service_hits += 1
            if await _set_choice_by_text(page, "二手", draft.second_hand):
                service_hits += 1
            if service_hits:
                report.filled_fields.append(f"服务承诺({service_hits}项)")

            # 7. Detail images & description (use distinct fallback index so main images are never overwritten)
            uploaded_detail = await _upload_images_to_selectors(
                page,
                selectors["detail_image_file_input"],
                draft.detail_images,
                fallback_index=1,
            )
            report.uploaded_detail_count = uploaded_detail
            if uploaded_detail > 0:
                report.filled_fields.append(f"商品详情图({uploaded_detail}张)")
                _emit(on_event, PddEvent(kind="step", message=f"已上传 {uploaded_detail} 张 1:1 JPG 详情图"))
            else:
                report.skipped_fields.append(f"商品详情图（共 {len(draft.detail_images)} 张）")

            if draft.description:
                if await _fill_first(page, selectors["description_input"], draft.description) or await _fill_by_label_proximity(
                    page, "商品描述", draft.description
                ):
                    report.filled_fields.append("商品描述")
                else:
                    report.skipped_fields.append("商品描述")

            # 7. Save draft or auto-submit
            if auto_submit:
                if await _click_first_visible(page, selectors["submit_publish_btn"], timeout_ms=2500):
                    await page.wait_for_timeout(2000)
                    report.status = "submitted"
                    report.message = f"已执行一键提交发布！自动填充 {len(report.filled_fields)} 项。"
                else:
                    report.status = "draft_ready"
                    report.message = "未匹配到提交按钮，已在浏览器中保留填好的表单供手动点击发布。"
            else:
                saved = await _click_first_visible(page, selectors["save_draft_btn"], timeout_ms=2000)
                report.status = "draft_ready"
                if saved:
                    report.message = (
                        f"已自动填充 {len(report.filled_fields)} 项并尝试保存草稿；"
                        "请在浏览器中核对价格/类目后点击「提交并上架」。"
                    )
                else:
                    report.message = (
                        f"已自动填充 {len(report.filled_fields)} 项；"
                        "浏览器已保持打开，请核对未自动匹配的项后点击发布。"
                    )

            report.page_url = page.url
            _emit(on_event, PddEvent(kind="done", message=report.message, report=report))

            if keep_browser_open_for_confirm and not auto_submit:
                _emit(
                    on_event,
                    PddEvent(
                        kind="status",
                        message="浏览器窗口保持打开供您核对确认（关闭浏览器或点击「停止」即可结束本次任务）。",
                    ),
                )
                while context.pages:
                    if cancel_event and cancel_event.is_set():
                        break
                    await asyncio.sleep(0.5)

            return report
        finally:
            await context.close()
