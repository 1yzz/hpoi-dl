"""Tests for reusable PDD publish templates, JSON persistence, and draft rendering."""

from __future__ import annotations

from pathlib import Path

from hpoi_dl.parser import HobbyPage
from hpoi_dl.templates import (
    PDD_TITLE_MAX_LEN,
    PublishTemplate,
    TemplateStore,
    build_product_context,
    clamp_pdd_title,
    pdd_title_length,
    render_draft,
)
from hpoi_dl.vision import RecognitionResult


def test_template_store_seeds_bandai_and_joytoy_presets(tmp_path: Path):
    store = TemplateStore(tmp_path / "templates.json")
    templates = store.load_all()
    assert len(templates) == 2
    assert (tmp_path / "templates.json").is_file()

    bandai_tpl = store.pick_best_for_brand("万代", templates)
    joytoy_tpl = store.pick_best_for_brand("暗源", templates)
    assert bandai_tpl is not None and bandai_tpl.brand_match == "万代"
    assert joytoy_tpl is not None and joytoy_tpl.brand_match == "暗源"


def test_template_store_crud_and_import_export(tmp_path: Path):
    store = TemplateStore(tmp_path / "templates.json")
    store.load_all()

    custom = PublishTemplate(
        id="custom-mg",
        name="万代 MG 专用模板",
        brand_match="万代",
        group_price="299.00",
        single_price="319.00",
        detail_image_count=4,
    )
    all_after = store.upsert(custom)
    assert any(t.id == "custom-mg" for t in all_after)

    export_file = tmp_path / "exported.json"
    store.export_to_file(export_file)

    store2 = TemplateStore(tmp_path / "templates2.json")
    imported = store2.import_from_file(export_file)
    assert any(t.id == "custom-mg" and t.group_price == "299.00" for t in imported)

    remaining = store.delete("custom-mg")
    assert all(t.id != "custom-mg" for t in remaining)


def test_build_context_and_render_draft_merges_recognition_and_hpoi(tmp_path: Path):
    store = TemplateStore(tmp_path / "templates.json")
    bandai_tpl = store.pick_best_for_brand("万代")
    assert bandai_tpl is not None

    rec = RecognitionResult(
        brand="万代",
        product_type="拼装模型",
        series="机动战士高达",
        grade_or_scale="RG 1/144",
        model_code="RX-78-2",
        cn_name="RX-78-2 高达 Ver.2.0",
        en_or_jp_name="RG RX-78-2 Gundam Ver.2.0",
        search_keywords=("RG RX-78-2 Ver.2.0",),
        confidence=0.95,
    )
    page = HobbyPage(
        hobby_id=95931,
        node_id=10,
        title="RG RX-78-2 高达 Ver.2.0",
        images=(),
        attributes={"制作": "BANDAI SPIRITS", "比例": "1/144", "材质": "PS", "出货": "2024年8月10日"},
    )
    ctx = build_product_context(rec, page)
    draft = render_draft(bandai_tpl, ctx, main_images=["001.jpg", "002.jpg", "003.jpg", "004.jpg"])

    assert pdd_title_length(draft.title) <= PDD_TITLE_MAX_LEN
    assert "RX-78-2" in draft.title
    assert draft.attributes["比例"] == "1/144"
    assert draft.attributes["材质"] == "PS"
    assert "BANDAI SPIRITS" in draft.description
    assert len(draft.main_images) == 4
    assert len(draft.detail_images) == 4


def test_clamp_pdd_title_respects_60_char_rule():
    long_title = "正版暗源JOYTOY 战锤40000 极限战士基因原体罗保特基里曼超长超长测试标题一二三四五"
    clamped, truncated = clamp_pdd_title(long_title)
    assert truncated is True
    assert pdd_title_length(clamped) <= PDD_TITLE_MAX_LEN
