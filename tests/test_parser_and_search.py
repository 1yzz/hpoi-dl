"""Tests for Hpoi parser, attribute extraction, search parsing, and candidate ranking."""

from __future__ import annotations

import pytest

from hpoi_dl.download import make_client, search_hpoi_multi
from hpoi_dl.parser import (
    SearchCandidate,
    is_hpoi_hobby_url,
    parse_hobby_ids,
    parse_hpoi_hobby_id,
    parse_page,
    parse_search_results,
    rank_candidates,
)

SAMPLE_SEARCH_HTML = """
<div id="result-content">
  <ul class="media-list">
    <li class="media ibox-content">
      <a class="thumbnail list-item-img-box pull-left" href="/hobby/10093" target="_blank">
        <img class="list-item-img" src="https://rfx.hpoi.net/gk/cover/s/mg30.jpg"/>
      </a>
      <div class="media-body">
        <h4 class="media-heading">
          <a href="/hobby/10093" target="_blank">MG RX-78-2 高达 3.0版本</a>
        </h4>
        <div>
          <span class="label label-tag">动漫模型</span>
          <span class="label label-tag">BANDAI SPIRITS</span>
        </div>
        <p class="list-item-detail">经典1/100拼装</p>
      </div>
    </li>
    <li class="media ibox-content">
      <a class="thumbnail list-item-img-box pull-left" href="/hobby/95931" target="_blank">
        <img class="list-item-img" src="https://rfx.hpoi.net/gk/cover/s/rg20.jpg"/>
      </a>
      <div class="media-body">
        <h4 class="media-heading">
          <a href="/hobby/95931" target="_blank">RG RX-78-2 高达 Ver.2.0</a>
        </h4>
        <div>
          <span class="label label-tag">动漫模型</span>
          <span class="label label-tag">万代模型</span>
        </div>
        <p class="list-item-detail"></p>
      </div>
    </li>
  </ul>
</div>
"""

SAMPLE_DETAIL_HTML = """
<html>
<head><title>RG RX-78-2 高达 Ver.2.0 | Hpoi手办维基</title></head>
<body>
  <div id="intelligenceModal">
    <a href="https://rfx.hpoi.net/gk/pic/s/2024/01/img1.jpg?x=1"></a>
    <a href="https://rfx.hpoi.net/gk/pic/raw/2024/01/img2.png"></a>
  </div>
  <div class="hpoi-infoList-item"><span>制作</span><p>BANDAI SPIRITS</p></div>
  <div class="hpoi-infoList-item"><span>比例</span><p>1/144</p></div>
  <div class="hpoi-infoList-item"><span>系列</span><p>RG</p></div>
  <div class="hpoi-infoList-item"><span>材质</span><p>PS</p></div>
  <div class="hpoi-infoList-item"><span>官网链接1</span><p>点击进入</p></div>
  <script>fn.init(fn, 12345, 95931);</script>
</body>
</html>
"""


def test_parse_hobby_ids_preserves_order_and_flags_invalid():
    ids, invalid = parse_hobby_ids("https://www.hpoi.net/hobby/95931, 85047, bad_token, 95931")
    assert ids == [95931, 85047]
    assert invalid == ["bad_token"]


def test_parse_hpoi_hobby_id_accepts_net_and_com_entry_pages():
    assert parse_hpoi_hobby_id("https://www.hpoi.net/hobby/116627") == 116627
    assert parse_hpoi_hobby_id("https://www.hpoi.com/hobby/116627?from=share") == 116627
    assert parse_hpoi_hobby_id("hpoi.com/hobby/116625") == 116625
    assert parse_hpoi_hobby_id("https://www.hpoi.net.cn/hobby/95931") == 95931
    assert is_hpoi_hobby_url("https://www.joytoy.com/products/example") is False
    assert parse_hpoi_hobby_id("极限战士 MK III") is None
    ids, invalid = parse_hobby_ids("https://www.hpoi.com/hobby/116627")
    assert ids == [116627]
    assert invalid == []


@pytest.mark.asyncio
async def test_hpoi_com_link_loads_official_gallery_in_workbench(tmp_path, monkeypatch):
    monkeypatch.setenv("HPOI_DL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    import time

    from PySide6.QtWidgets import QApplication

    from hpoi_dl.gui import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    tab = win._publish_tab
    try:
        tab._joytoy_url_edit.setText("https://www.hpoi.com/hobby/116627")
        tab._on_parse_link()
        deadline = time.time() + 20
        while time.time() < deadline:
            app.processEvents()
            page = tab._current_page
            if page is not None and page.hobby_id == 116627 and tab._gallery_list.count() == 11:
                item = tab._gallery_list.item(0)
                if item is not None and not item.icon().isNull() and "极限战士" in tab._cn_name_edit.text():
                    break
            time.sleep(0.05)
        assert tab._current_page is not None
        assert tab._current_page.hobby_id == 116627
        assert tab._gallery_list.count() == 11
        assert "极限战士" in tab._cn_name_edit.text()
        assert tab._gallery_hint.text().startswith("#116627")
        assert tab._candidate_list.count() == 1
        assert "116627" in tab._candidate_list.item(0).text() or "极限战士" in tab._candidate_list.item(0).text()
    finally:
        win.close()
        app.processEvents()


def test_parse_page_extracts_images_and_structured_attributes():
    page = parse_page(SAMPLE_DETAIL_HTML, 95931)
    assert page.hobby_id == 95931
    assert page.node_id == 12345
    assert page.title == "RG RX-78-2 高达 Ver.2.0"
    assert page.images == (
        "https://rfx.hpoi.net/gk/pic/n/2024/01/img1.jpg",
        "https://rfx.hpoi.net/gk/pic/n/2024/01/img2.png",
    )
    assert page.attributes["制作"] == "BANDAI SPIRITS"
    assert page.attributes["比例"] == "1/144"
    assert page.attributes["系列"] == "RG"
    assert "官网链接1" not in page.attributes


def test_parse_search_results_and_rank_candidates():
    candidates = parse_search_results(SAMPLE_SEARCH_HTML)
    assert len(candidates) == 2
    assert candidates[0].hobby_id == 10093
    assert candidates[1].hobby_id == 95931

    ranked = rank_candidates(
        candidates,
        brand="万代",
        grade_or_scale="RG 1/144",
        model_code="RX-78-2",
        query_text="RG RX-78-2 Ver.2.0",
    )
    assert ranked[0].hobby_id == 95931
    assert ranked[0].score > ranked[1].score


def test_rank_candidates_prefers_joytoy_brand_and_query():
    items = [
        SearchCandidate(hobby_id=1, title="其他品牌 战锤模型", cover_url="", tags=("模型",)),
        SearchCandidate(hobby_id=2, title="战锤40000 极限战士 基因原体罗保特·基里曼", cover_url="", tags=("手办", "JOYTOY暗源")),
    ]
    ranked = rank_candidates(items, brand="暗源", grade_or_scale="1/18", query_text="战锤 极限战士 基里曼")
    assert ranked[0].hobby_id == 2


@pytest.mark.asyncio
async def test_live_hpoi_search_bandai_and_joytoy():
    async with make_client(4) as client:
        bandai_hits = await search_hpoi_multi(
            client,
            ["RG RX-78-2 Ver.2.0"],
            brand="万代",
            grade_or_scale="RG 1/144",
            model_code="RX-78-2",
            limit=5,
        )
        assert len(bandai_hits) > 0
        assert any(hit.hobby_id == 95931 for hit in bandai_hits)

        joytoy_hits = await search_hpoi_multi(
            client,
            ["暗源 战锤 基里曼"],
            brand="暗源",
            grade_or_scale="1/18",
            limit=5,
        )
        assert len(joytoy_hits) > 0
        assert any("基里曼" in hit.title or "战锤" in hit.title for hit in joytoy_hits)
