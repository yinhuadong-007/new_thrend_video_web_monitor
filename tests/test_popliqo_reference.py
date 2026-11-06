from datetime import datetime, timezone

import pytest

from sitemap_monitor.service import SitemapMonitor


POPLIQO_SITEMAP_URL = "https://popliqo.com/sitemap.xml"


def sitemap(*urls):
    entries = "".join(f"<url><loc>{url}</loc><lastmod>2026-11-03</lastmod></url>" for url in urls)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'


def test_popliqo_refresh_records_incremental_templates_and_deduplicates_locales(tmp_path):
    pages = [
        sitemap("https://popliqo.com/template/end-of-watch-ai",
                "https://popliqo.com/es/template/end-of-watch-ai",
                "https://popliqo.com/templates/dance"),
        sitemap("https://popliqo.com/template/end-of-watch-ai",
                "https://popliqo.com/template/tiny-desk-ai",
                "https://popliqo.com/templates/dance"),
    ]
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda url: pages.pop(0) if url == POPLIQO_SITEMAP_URL else sitemap())

    first = monitor.refresh_popliqo_reference()
    assert first["status"] == "success"
    assert first["new_links"] == 2
    pending = monitor.get_pending_popliqo_analyses()
    assert {(row["kind"], row["slug"]) for row in pending} == {
        ("template", "end-of-watch-ai"), ("templates", "dance")}
    assert all(row["discovered_at"] and row["sitemap_lastmod"] for row in pending)

    saved = monitor.save_popliqo_analyses([
        {"kind": "template", "slug": "end-of-watch-ai", "label": "template",
         "keyword_name": "End of Watch", "analysis_note": "Direct template page"},
        {"kind": "templates", "slug": "dance", "label": "generic_tool",
         "analysis_note": "Template category page"},
    ])
    assert all(row["status"] == "analyzed" and row["analyzed_at"] for row in saved)
    assert monitor.get_pending_popliqo_analyses() == []

    second = monitor.refresh_popliqo_reference()
    assert second["new_links"] == 1
    assert [(row["kind"], row["slug"]) for row in monitor.get_pending_popliqo_analyses()] == [
        ("template", "tiny-desk-ai")]


def test_inventory_excludes_confirmed_popliqo_keywords_by_default_but_can_include_them(tmp_path):
    popliqo = sitemap("https://popliqo.com/template/end-of-watch-ai")
    target = sitemap("https://target.test/template/end-of-watch")
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda url: popliqo if url == POPLIQO_SITEMAP_URL else target)
    crawl = monitor.crawl()
    monitor.import_template_inventory([{
        "site_id": crawl["site_id"], "kind": "template", "slug": "end-of-watch",
        "keyword_name": "End of Watch", "confidence": "direct",
        "urls": ["https://target.test/template/end-of-watch"],
    }])
    monitor.refresh_popliqo_reference()
    monitor.save_popliqo_analyses([{
        "kind": "template", "slug": "end-of-watch-ai", "label": "template",
        "keyword_name": "End of Watch", "analysis_note": "Same named scene",
    }])
    end = datetime(2026, 11, 4, tzinfo=timezone.utc)

    hidden = monitor.get_template_inventory(end=end)
    assert hidden["groups"] == []
    assert hidden["template_count"] == hidden["link_count"] == 0
    assert hidden["excluded_group_count"] == 1
    shown = monitor.get_template_inventory(end=end, include_popliqo=True)
    assert [group["keyword_name"] for group in shown["groups"]] == ["End of Watch"]
    assert shown["excluded_group_count"] == 0


def test_missing_internal_preposition_is_excluded_by_popliqo_reference(tmp_path):
    popliqo = sitemap("https://popliqo.com/template/end-of-watch-ai")
    target = sitemap("https://target.test/template/end-of-watch")
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda url: popliqo if url == POPLIQO_SITEMAP_URL else target)
    crawl = monitor.crawl()
    monitor.import_template_inventory([{
        "site_id": crawl["site_id"], "kind": "template", "slug": "end-of-watch",
        "keyword_name": "End Watch", "confidence": "direct",
        "urls": ["https://target.test/template/end-of-watch"],
    }])
    monitor.refresh_popliqo_reference()
    monitor.save_popliqo_analyses([{
        "kind": "template", "slug": "end-of-watch-ai", "label": "template",
        "keyword_name": "End of Watch", "analysis_note": "Same locker-room scene",
    }])
    end = datetime(2026, 11, 4, tzinfo=timezone.utc)
    hidden = monitor.get_template_inventory(end=end)
    assert hidden["groups"] == []
    assert hidden["excluded_group_count"] == 1
    shown = monitor.get_template_inventory(end=end, include_popliqo=True)
    assert [g["keyword_name"] for g in shown["groups"]] == ["End of Watch"]


def test_popliqo_analysis_batch_rejects_invalid_result_without_partial_writes(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: sitemap(
        "https://popliqo.com/template/one", "https://popliqo.com/template/two"))
    monitor.refresh_popliqo_reference()
    with pytest.raises(ValueError):
        monitor.save_popliqo_analyses([
            {"kind": "template", "slug": "one", "label": "template", "keyword_name": "One", "analysis_note": "One"},
            {"kind": "template", "slug": "missing", "label": "template", "keyword_name": "Missing", "analysis_note": "Missing"},
        ])
    assert len(monitor.get_pending_popliqo_analyses()) == 2
