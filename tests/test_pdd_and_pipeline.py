"""Tests for PDD persistent browser profile management, 4x 1:1 JPG export pipeline, and headless GUI smoke test."""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from hpoi_dl.pdd_browser import (
    DEFAULT_SELECTORS,
    _resolve_browser_channels,
    browser_user_data_dir,
    list_profiles,
    load_profile_meta,
    load_selectors,
    reset_profile_session,
    save_profile_meta,
)
from hpoi_dl.pipeline import export_selected_images
from hpoi_dl.process import ExportOptions, export_image


def _write_rect_image(path: Path, width: int, height: int, color: tuple[int, int, int]) -> str:
    img = np.full((height, width, 3), color, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    path.write_bytes(buf.tobytes())
    return str(path)


def test_pdd_profile_persistence_and_reset(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HPOI_DL_DATA_DIR", str(tmp_path))

    profiles = list_profiles()
    assert len(profiles) == 1
    assert profiles[0].profile_id == "default"

    meta = load_profile_meta("shop_bandai")
    meta.display_name = "万代专营店"
    meta.shop_name = "模玩旗舰店"
    meta.logged_in = True
    save_profile_meta(meta)

    reloaded = load_profile_meta("shop_bandai")
    assert reloaded.logged_in is True
    assert reloaded.shop_name == "模玩旗舰店"

    marker = browser_user_data_dir("shop_bandai") / "Local State"
    marker.write_text("{}", encoding="utf-8")
    assert marker.is_file()

    cleared = reset_profile_session("shop_bandai")
    assert cleared.logged_in is False
    assert cleared.shop_name == ""
    assert not marker.exists()


def test_pdd_selectors_hot_reload_override(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HPOI_DL_DATA_DIR", str(tmp_path))
    override = tmp_path / "pdd_selectors.json"
    override.write_text(json.dumps({"title_input": ["input#custom-pdd-title"]}), encoding="utf-8")

    selectors = load_selectors()
    assert selectors["title_input"] == ["input#custom-pdd-title"]
    assert "qr_image" in selectors


def test_browser_channel_priority():
    assert _resolve_browser_channels("auto") == ["msedge", "chrome", None]
    assert _resolve_browser_channels("msedge") == ["msedge", None]
    assert _resolve_browser_channels("chromium") == [None]


def test_pdd_main_and_detail_upload_selectors_do_not_collide():
    assert set(DEFAULT_SELECTORS["main_image_file_input"]).isdisjoint(
        set(DEFAULT_SELECTORS["detail_image_file_input"])
    )


def test_auto_trim_makes_subject_larger_on_1x1_canvas(tmp_path: Path):
    # 1000x1000 white canvas with a 300x300 red subject centered inside
    canvas = np.full((1000, 1000, 3), 255, dtype=np.uint8)
    canvas[350:650, 350:650] = (0, 0, 220)
    ok, raw = cv2.imencode(".png", canvas)
    assert ok

    out_no_trim = tmp_path / "no_trim.jpg"
    out_trim = tmp_path / "trimmed.jpg"
    export_image(raw.tobytes(), str(out_no_trim), ExportOptions(fmt="jpg", ratio=(1, 1), short_side=500, auto_trim=False))
    export_image(raw.tobytes(), str(out_trim), ExportOptions(fmt="jpg", ratio=(1, 1), short_side=500, auto_trim=True))

    img_no_trim = cv2.imread(str(out_no_trim))
    img_trim = cv2.imread(str(out_trim))
    non_white_no_trim = int(np.any(img_no_trim < 200, axis=2).sum())
    non_white_trim = int(np.any(img_trim < 200, axis=2).sum())
    assert non_white_trim > non_white_no_trim * 4


@pytest.mark.asyncio
async def test_export_selected_4_images_to_1x1_jpg(tmp_path: Path):
    sources = [
        _write_rect_image(tmp_path / f"src_{i}.png", 1200, 800 if i % 2 == 0 else 1600, (50 * i, 100, 200))
        for i in range(4)
    ]
    out_dir = tmp_path / "out_1x1"
    options = ExportOptions(fmt="jpg", ratio=(1, 1), fill="white", short_side=1080, max_kb=2560)
    results = await export_selected_images(sources, str(out_dir), options, concurrency=4)

    assert len(results) == 4
    for idx, res in enumerate(results, start=1):
        out_file = Path(res.path)
        assert out_file.name == f"{idx:03d}.jpg"
        assert out_file.is_file()
        assert res.width == 1080
        assert res.height == 1080
        assert res.within_limit is True


def test_gui_main_window_instantiates_all_five_tabs_offscreen(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HPOI_DL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication

    from hpoi_dl.gui import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        assert win._tabs.count() == 5
        titles = [win._tabs.tabText(i) for i in range(win._tabs.count())]
        assert titles == [
            "识图发品工作台",
            "发布模板管理",
            "拼多多店铺会话",
            "Hpoi 批量官图导出",
            "AI 识别与导出设置",
        ]
        # Verify templates auto-populated in both TemplateTab and PublishWorkbenchTab
        assert win._publish_tab._tpl_combo.count() >= 2
        assert win._template_tab._list_widget.count() >= 2
        # Verify switching template renders draft title cleanly
        win._publish_tab._cn_name_edit.setText("RX-78-2 高达 Ver.2.0")
        win._publish_tab._grade_edit.setText("RG 1/144")
        win._publish_tab._apply_current_template()
        assert "RX-78-2" in win._publish_tab._draft_title_edit.text()

        # Regression test: stale gallery response from an older candidate must not overwrite the active one
        from hpoi_dl.parser import HobbyPage

        page_old = HobbyPage(
            hobby_id=116625,
            node_id=1,
            title="战锤:荷鲁斯之乱 帝国之拳 MK III型战术军团士兵",
            images=tuple(f"https://rfx.hpoi.net/gk/pic/n/old_{i}.jpg" for i in range(10)),
        )
        page_new = HobbyPage(
            hobby_id=116627,
            node_id=2,
            title="战锤:荷鲁斯之乱 极限战士 MK III型战术军团士兵",
            images=tuple(f"https://rfx.hpoi.net/gk/pic/n/new_{i}.jpg" for i in range(11)),
        )
        win._publish_tab._gallery_req_id = 2
        win._publish_tab._on_gallery_page_ready(2, page_new)
        # Simulate late-arriving response from older req_id=1
        win._publish_tab._on_gallery_page_ready(1, page_old)
        assert win._publish_tab._current_page is not None
        assert win._publish_tab._current_page.hobby_id == 116627
        assert win._publish_tab._gallery_list.count() == 11
        assert len(win._publish_tab._selected_gallery_urls()) == 4
        assert win._publish_tab._gallery_list.item(0).text().startswith("✓")

        # 上一轮缩略图线程结束后对象已销毁。切换词条时必须仍能刷新图库，不能停在旧图。
        import shiboken6
        from PySide6.QtCore import QThread, Qt

        from hpoi_dl.parser import SearchCandidate

        tab = win._publish_tab
        tab._start_missing_thumbs = lambda *args, **kwargs: None
        tab._candidates = [
            SearchCandidate(116627, page_new.title, "", (), "", 1.0),
            SearchCandidate(116625, page_old.title, "", (), "", 1.0),
        ]
        tab._page_cache[116627] = page_new
        tab._page_cache[116625] = page_old
        tab._rebuild_candidate_list(select_row=0)
        tab._on_candidate_selected(0)
        assert tab._gallery_list.count() == 11
        assert tab._gallery_list.item(0).data(Qt.ItemDataRole.UserRole) == page_new.images[0]

        stale = QThread()
        shiboken6.delete(stale)
        tab._gallery_worker = stale
        tab._candidate_list.setCurrentRow(1)
        app.processEvents()
        assert tab._current_page is not None
        assert tab._current_page.hobby_id == 116625
        assert tab._gallery_list.count() == 10
        assert tab._gallery_list.item(0).data(Qt.ItemDataRole.UserRole) == page_old.images[0]
        assert tab._gallery_hint.text().startswith("#116625")

        # Unified smart input box dynamically adapts action button label across link / keyword / photo modes
        tab._smart_input_edit.clear()
        tab._on_clear_real_photos()
        assert tab._smart_action_btn.text() == "识别 / 解析"

        tab._smart_input_edit.setText("https://www.hpoi.com/hobby/116627")
        assert tab._smart_action_btn.text() == "解析链接"

        tab._smart_input_edit.setText("https://www.joytoy.com/products/example-item")
        assert tab._smart_action_btn.text() == "解析链接"

        tab._smart_input_edit.setText("RG RX-78-2")
        assert tab._smart_action_btn.text() == "检索官图"

        sample_photo = _write_rect_image(tmp_path / "photo_box.png", 120, 120, (10, 20, 30))
        tab._add_photo_paths([sample_photo])
        assert tab._smart_action_btn.text() == "AI 识别并检索"
        tab._smart_input_edit.setText("https://www.hpoi.net/hobby/95931")
        assert tab._smart_action_btn.text() == "解析链接"
        tab._on_clear_real_photos()
        tab._smart_input_edit.clear()
        assert tab._smart_action_btn.text() == "识别 / 解析"

        # Single real-photo removal
        sample_photo2 = _write_rect_image(tmp_path / "photo_box2.png", 120, 120, (40, 50, 60))
        tab._add_photo_paths([sample_photo, sample_photo2])
        assert len(tab._real_photos) == 2
        tab._remove_real_photo_at(0)
        assert len(tab._real_photos) == 1
        assert tab._real_photos[0] == sample_photo2
        tab._on_clear_real_photos()

        # Gallery > 16 images: expand all + move-to-first cover reorder
        page_big = HobbyPage(
            hobby_id=200001,
            node_id=3,
            title="超多官图测试词条",
            images=tuple(f"https://rfx.hpoi.net/gk/pic/n/big_{i}.jpg" for i in range(22)),
        )
        tab._render_gallery_page(page_big, from_cache=True)
        assert tab._gallery_list.count() == 16
        assert tab._show_all_btn.isHidden() is False
        tab._on_show_all_gallery()
        assert tab._gallery_list.count() == 22
        assert tab._show_all_btn.isHidden() is True

        tab._move_gallery_item_to_first(5)
        assert tab._selected_gallery_urls()[0] == page_big.images[5]
        assert tab._gallery_list.item(0).text().startswith("✓ 官图 01")

        # SettingsTab -> PublishWorkbenchTab live sync
        win._settings_tab._count_spin.setValue(6)
        win._settings_tab.save_settings()
        assert tab._pick_n_spin.value() == 6
    finally:
        win.close()
        app.processEvents()
