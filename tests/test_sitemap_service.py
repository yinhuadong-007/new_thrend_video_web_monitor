from pathlib import Path
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

import pytest

from sitemap_monitor.service import SitemapMonitor


SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://genematic.ai/</loc>
    <lastmod>2026-09-17T10:00:00Z</lastmod>
    <changefreq>daily</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>https://genematic.ai/scenarios/example</loc>
    <lastmod>2026-09-17T11:00:00Z</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.6</priority>
  </url>
</urlset>"""


TWO_URL_SITEMAP = SITEMAP.replace("scenarios/example", "templates/one")


REPORT_NOW = datetime(2026, 11, 3, tzinfo=timezone.utc)


def test_baseline_urls_remain_excluded_after_later_crawls(tmp_path):
    payload = candidate_sitemap(
        ("https://example.com/templates/recent", "2026-11-02T12:00:00Z"),
        ("https://example.com/templates/missing", ""),
        ("https://example.com/templates/invalid", "invalid"),
        ("https://example.com/templates/old", "2026-10-01"),
    )
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    baseline = monitor.crawl()
    assert baseline["is_baseline"]
    with monitor._connection() as connection:
        connection.execute("UPDATE seen_urls SET first_appeared_at = ?", ("2026-11-02T12:00:00Z",))
        connection.execute("UPDATE crawl_url_snapshots SET effective_lastmod = ? WHERE lastmod IN (?, ?)", ("2026-11-02T12:00:00Z", "", "invalid"))
    first = monitor.get_recent_template_candidates(now=REPORT_NOW)
    assert first["candidates"] == []
    second_crawl = monitor.crawl()
    assert not second_crawl["is_baseline"]
    second = monitor.get_recent_template_candidates(now=REPORT_NOW)
    assert second["candidates"] == []
    monitor.fetch = lambda _: payload.replace("</urlset>", '<url><loc>https://example.com/templates/new</loc><lastmod>2020-01-01</lastmod></url></urlset>')
    increment = monitor.crawl()
    with monitor._connection() as connection:
        connection.execute("UPDATE crawls SET finished_at = ? WHERE id = ?", ("2026-11-02T12:00:00Z", increment["id"]))
    third = monitor.get_recent_template_candidates(now=REPORT_NOW)
    assert [row["url"].rsplit("/", 1)[-1] for row in third["candidates"]] == ["new"]


@pytest.mark.parametrize("first_lastmod, second_lastmod, expected_lastmod, expected_suffix", [
    ("2026-10-01", "2026-11-02", "2026-11-02", "item"),
    ("", "2026-11-02", "2026-11-02", "item"),
    ("invalid", "2026-11-02", "2026-11-02", "item"),
    ("2026-11-02", "2026-10-01", "2026-11-02", "item/"),
    ("2026-11-02T01:00:00+08:00", "2026-11-01T20:00:00Z",
     "2026-11-01T20:00:00Z", "item"),
    ("2026-11-02", "", "2026-11-02", "item/"),
])
def test_snapshot_normalized_duplicates_preserve_recent_candidate_metadata(
    tmp_path, first_lastmod, second_lastmod, expected_lastmod, expected_suffix,
):
    payload = f'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>https://example.com/templates/item/</loc>
            <lastmod>{first_lastmod}</lastmod><changefreq>weekly</changefreq><priority>0.4</priority></url>
        <url><loc>https://example.com/templates/item</loc>
            <lastmod>{second_lastmod}</lastmod><changefreq>daily</changefreq><priority>0.8</priority></url>
    </urlset>'''
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    crawl = monitor.crawl()
    rows = monitor.get_snapshot_urls(crawl["id"])
    assert len(rows) == 1
    assert rows[0]["lastmod"] == expected_lastmod
    assert rows[0]["url"] == "https://example.com/templates/" + expected_suffix
    assert rows[0]["changefreq"] == ("weekly" if expected_suffix.endswith("/") else "daily")
    assert rows[0]["priority"] == ("0.4" if expected_suffix.endswith("/") else "0.8")
    assert rows[0]["captured_at"] == crawl["finished_at"]
    candidates = monitor.get_recent_template_candidates(now=REPORT_NOW)["candidates"]
    assert len(candidates) == 1
    assert candidates[0]["lastmod"] == expected_lastmod
    assert candidates[0]["url"] == rows[0]["url"]
    assert crawl["total_urls"] == 2


def template_report_fixture(tmp_path, *, second_site=False):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap(
        ("https://EXAMPLE.com/templates/shared/?utm_source=mail#top", "2026-11-02T12:00:00Z"),
        ("https://example.com/templates/shared", "2026-11-02T12:00:00Z"),
        ("https://example.com/templates/newer", "2026-11-02T13:00:00Z"),
        ("https://example.com/templates/older", "2026-11-01"),
        ("https://example.com/templates/tool", "2026-11-02"),
        ("https://example.com/templates/ignore", "2026-11-02"),
    ))
    monitor.crawl()
    if second_site:
        other = monitor.create_site("Other", "https://other.example/sitemap.xml")
        monitor.fetch = lambda _: candidate_sitemap(
            ("https://example.com/templates/shared", "2026-11-02T14:00:00Z"),
        )
        monitor.crawl_site(other["id"])
    return monitor, monitor.get_recent_template_candidates(now=REPORT_NOW)


def template_report_item(batch, suffix="shared", *, position=1):
    normalized_url = "https://example.com/templates/" + suffix
    sources = [{key: row[key] for key in (
        "site_id", "normalized_url", "crawl_id", "url", "lastmod",
    )} for row in batch["candidates"] if row["normalized_url"] == normalized_url]
    latest = {
        "shared": "2026-11-02T14:00:00Z" if len(sources) == 2 else "2026-11-02T12:00:00Z",
        "newer": "2026-11-02T13:00:00Z", "older": "2026-11-01",
        "tool": "2026-11-02", "ignore": "2026-11-02",
    }[suffix]
    return {
        "position": position, "normalized_url": normalized_url,
        "display_url": normalized_url, "duplicate_site_count": len(sources),
        "latest_lastmod": latest, "analysis_note": "Agent selected this template.",
        "sources": sources,
    }


def template_report_label(suffix="shared", label="template"):
    return {"normalized_url": "https://example.com/templates/" + suffix,
            "label": label, "analysis_note": "Agent analysis."}


def assert_no_template_report_writes(monitor):
    assert monitor.list_template_reports() == []
    with sqlite3.connect(monitor.database_path) as connection:
        for table in ("url_analysis_tags", "template_reports", "template_report_items", "template_report_sources"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_template_report_persists_cross_site_counts_order_and_audit_sources(tmp_path):
    monitor, batch = template_report_fixture(tmp_path, second_site=True)
    items = [template_report_item(batch), template_report_item(batch, "newer", position=2),
             template_report_item(batch, "older", position=3)]
    refresh = [{"site_id": batch["candidates"][0]["site_id"], "status": "skipped"}]

    report = monitor.save_template_report(batch["candidate_batch_id"], "Three templates", refresh,
        [template_report_label(name) for name in ("shared", "newer", "older")], items, now=REPORT_NOW)

    assert report["summary"] == "Three templates"
    assert report["refresh_summary"] == refresh
    assert report["window_start"] == "2026-10-31T00:00:00+00:00"
    assert report["window_end"] == "2026-11-03T00:00:00+00:00"
    assert report["created_at"] == "2026-11-03T00:00:00+00:00"
    assert report["rules_version"]
    assert report["item_count"] == 3
    assert [item["duplicate_site_count"] for item in report["items"]] == [2, 1, 1]
    assert [item["position"] for item in report["items"]] == [1, 2, 3]
    assert report["items"][0]["label_reused"] is False
    assert report["items"][0]["analysis_note"] == "Agent selected this template."
    sources = report["items"][0]["sources"]
    assert [source["site_name"] for source in sources] == ["Genematic", "Other"]
    assert sources[0]["url"] == "https://EXAMPLE.com/templates/shared/?utm_source=mail#top"
    assert [source["lastmod"] for source in sources] == ["2026-11-02T12:00:00Z", "2026-11-02T14:00:00Z"]
    assert [source["crawl_id"] for source in sources] == [1, 2]
    assert all(source["captured_at"] for source in sources)
    reopened = SitemapMonitor(monitor.database_path)
    assert reopened.get_template_report(report["id"]) == report
    assert reopened.list_template_reports() == [{key: value for key, value in report.items() if key not in ("items", "keyword_groups")}]
    assert reopened.get_template_report(999999) is None


def test_analysis_tag_reuse_returns_all_labels_and_preserves_first_analysis_timestamp(tmp_path):
    monitor, batch = template_report_fixture(tmp_path)
    monitor.save_template_report(batch["candidate_batch_id"], "", [],
        [template_report_label(), template_report_label("tool", "generic_tool"),
         template_report_label("ignore", "ignored")], [template_report_item(batch)], now=REPORT_NOW)
    later = REPORT_NOW + timedelta(minutes=1)
    next_batch = monitor.get_recent_template_candidates(now=later)
    assert {row["normalized_url"].rsplit("/", 1)[-1]: row["label"] for row in next_batch["candidates"]} == {
        "shared": "template", "tool": "generic_tool", "ignore": "ignored", "newer": None, "older": None,
    }
    report = monitor.save_template_report(next_batch["candidate_batch_id"], "Reused", [], [],
                                         [template_report_item(next_batch)], now=later)
    assert report["items"][0]["label_reused"] is True
    assert [item["normalized_url"] for item in report["items"]] == ["https://example.com/templates/shared"]
    monitor.save_template_report(next_batch["candidate_batch_id"], "Updated note", [],
        [{**template_report_label(), "analysis_note": "Confirmed again"}],
        [template_report_item(next_batch)], now=later)
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute("SELECT label, first_analyzed_at, last_analyzed_at, source, analysis_note "
            "FROM url_analysis_tags WHERE normalized_url = 'https://example.com/templates/shared'").fetchone() == (
            "template", REPORT_NOW.isoformat(), later.isoformat(), "agent", "Confirmed again")
    assert [row["summary"] for row in monitor.list_template_reports()] == ["Updated note", "Reused", ""]


@pytest.mark.parametrize("label", ["generic_tool", "ignored"])
def test_template_report_rejects_excluded_labels_atomically(tmp_path, label):
    monitor, batch = template_report_fixture(tmp_path)
    with pytest.raises(ValueError, match="template"):
        monitor.save_template_report(batch["candidate_batch_id"], "", [],
            [template_report_label(label=label)], [template_report_item(batch)], now=REPORT_NOW)
    assert_no_template_report_writes(monitor)


@pytest.mark.parametrize("case", ["unknown", "expired", "foreign", "raw_url", "lastmod", "crawl_id", "normalized_url"])
def test_template_report_rejects_expired_or_foreign_candidate_sources_without_writes(tmp_path, case):
    monitor, batch = template_report_fixture(tmp_path)
    batch_id = batch["candidate_batch_id"]
    item = template_report_item(batch)
    now = REPORT_NOW
    if case == "unknown":
        batch_id = "not-a-candidate-batch"
    elif case == "expired":
        now += timedelta(minutes=15)
    else:
        key, value = {
            "foreign": ("site_id", 999), "raw_url": ("url", "https://example.com/templates/forged"),
            "lastmod": ("lastmod", "2026-11-03"), "crawl_id": ("crawl_id", 999),
            "normalized_url": ("normalized_url", "https://example.com/templates/newer"),
        }[case]
        item["sources"][0][key] = value
    with pytest.raises(ValueError, match="candidate batch"):
        monitor.save_template_report(batch_id, "", [], [template_report_label()], [item], now=now)
    assert_no_template_report_writes(monitor)


@pytest.mark.parametrize("case", ["same_site", "count", "latest_lastmod", "time_order", "count_order", "position", "duplicate_url", "missing_site"])
def test_template_report_ranking_validation_rolls_back_labels_and_reports(tmp_path, case):
    monitor, batch = template_report_fixture(tmp_path, second_site=True)
    shared = template_report_item(batch)
    items = [shared]
    labels = [template_report_label()]
    if case == "same_site":
        shared["sources"].append(dict(shared["sources"][0]))
        shared["duplicate_site_count"] = 3
    elif case == "count":
        shared["duplicate_site_count"] = 1
    elif case == "latest_lastmod":
        shared["latest_lastmod"] = "2026-11-03T00:00:00Z"
    elif case == "missing_site":
        shared["sources"].pop()
        shared["duplicate_site_count"] = 1
        shared["latest_lastmod"] = "2026-11-02T12:00:00Z"
    elif case == "time_order":
        items = [template_report_item(batch, "older"), template_report_item(batch, "newer", position=2)]
        labels = [template_report_label("older"), template_report_label("newer")]
    elif case == "count_order":
        items = [template_report_item(batch, "newer"), {**shared, "position": 2}]
        labels.append(template_report_label("newer"))
    elif case == "position":
        items.append(template_report_item(batch, "newer"))
        labels.append(template_report_label("newer"))
    elif case == "duplicate_url":
        items.append({**shared, "position": 2})
    with pytest.raises(ValueError):
        monitor.save_template_report(batch["candidate_batch_id"], "", [], labels, items, now=REPORT_NOW)
    assert_no_template_report_writes(monitor)


@pytest.mark.parametrize("case", ["invalid_label", "foreign_label", "duplicate_label", "unnormalized_label", "missing_label"])
def test_analysis_tag_validation_rejects_invalid_submissions(tmp_path, case):
    monitor, batch = template_report_fixture(tmp_path)
    labels = [template_report_label()]
    if case == "invalid_label":
        labels[0]["label"] = "tool"
    elif case == "foreign_label":
        labels[0]["normalized_url"] = "https://foreign.example/templates/item"
    elif case == "duplicate_label":
        labels.append(dict(labels[0]))
    elif case == "unnormalized_label":
        labels[0]["normalized_url"] += "/?utm_source=mail"
    elif case == "missing_label":
        labels = []
    with pytest.raises(ValueError):
        monitor.save_template_report(batch["candidate_batch_id"], "", [], labels,
                                     [template_report_item(batch)], now=REPORT_NOW)
    assert_no_template_report_writes(monitor)


def test_template_report_insert_failure_rolls_back_existing_label_update(tmp_path):
    monitor, batch = template_report_fixture(tmp_path)
    first = monitor.save_template_report(batch["candidate_batch_id"], "First", [],
        [template_report_label()], [template_report_item(batch)], now=REPORT_NOW)
    with sqlite3.connect(monitor.database_path) as connection:
        connection.execute("CREATE TRIGGER reject_report_sources BEFORE INSERT ON template_report_sources "
                           "BEGIN SELECT RAISE(ABORT, 'injected source failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match="injected source failure"):
        monitor.save_template_report(batch["candidate_batch_id"], "Second", [],
            [{**template_report_label(), "analysis_note": "Must roll back"}, template_report_label("newer")],
            [template_report_item(batch)], now=REPORT_NOW + timedelta(minutes=1))
    assert monitor.get_template_report(first["id"]) == first
    assert len(monitor.list_template_reports()) == 1
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute("SELECT analysis_note FROM url_analysis_tags").fetchall() == [("Agent analysis.",)]
        assert connection.execute("SELECT COUNT(*) FROM template_report_items").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM template_report_sources").fetchone()[0] == 1


def test_template_report_site_deletion_cleans_sources_and_preserves_other_reports(tmp_path):
    monitor, batch = template_report_fixture(tmp_path, second_site=True)
    shared = monitor.save_template_report(batch["candidate_batch_id"], "Shared", [],
        [template_report_label()], [template_report_item(batch)], now=REPORT_NOW)
    other = monitor.save_template_report(batch["candidate_batch_id"], "Other template", [],
        [template_report_label("newer")], [template_report_item(batch, "newer")], now=REPORT_NOW)
    other_site_id = next(row["site_id"] for row in batch["candidates"] if row["site_name"] == "Other")
    assert monitor.delete_site(other_site_id)
    detail = monitor.get_template_report(shared["id"])
    assert [row["site_name"] for row in detail["items"][0]["sources"]] == ["Genematic"]
    assert detail["items"][0]["duplicate_site_count"] == 2  # Historical ranking stays immutable.
    assert monitor.get_template_report(other["id"]) == other
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM template_report_sources WHERE site_id = ?", (other_site_id,)).fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_template_report_rejects_deleted_batch_source_and_allows_empty_reports(tmp_path):
    monitor, batch = template_report_fixture(tmp_path)
    monitor.delete_site(batch["candidates"][0]["site_id"])
    with pytest.raises(ValueError, match="candidate batch"):
        monitor.save_template_report(batch["candidate_batch_id"], "", [], [template_report_label()],
                                     [template_report_item(batch)], now=REPORT_NOW)
    assert_no_template_report_writes(monitor)
    empty = monitor.get_recent_template_candidates(now=REPORT_NOW)
    report = monitor.save_template_report(empty["candidate_batch_id"], "No candidates", [], [], [], now=REPORT_NOW)
    assert report["items"] == []
    assert report["item_count"] == 0


def test_refresh_sites_skips_today_success_and_refreshes_stale_sites_in_card_order(tmp_path, monkeypatch):
    requested = []
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda url: requested.append(url) or SITEMAP)
    current = monitor.list_sites()[0]
    stale = monitor.create_site("Stale", "https://stale.example/sitemap.xml")
    new = monitor.create_site("New", "https://new.example/sitemap.xml")
    monkeypatch.setattr(monitor, "_now", lambda: "2026-11-03T01:00:00+00:00")
    monitor.crawl_site(current["id"])
    previous = monitor.crawl_site(stale["id"])
    with sqlite3.connect(monitor.database_path) as connection:
        connection.execute("UPDATE crawls SET finished_at = ? WHERE id = ?",
                           ("2026-11-02T15:59:59+00:00", previous["id"]))
    monitor.reorder_sites([new["id"], current["id"], stale["id"]])
    requested.clear()

    results = monitor.refresh_sites_if_needed(now=datetime(2026, 11, 3, 1, tzinfo=timezone.utc))

    assert [(item["site_id"], item["status"]) for item in results] == [
        (new["id"], "refreshed"), (current["id"], "skipped"), (stale["id"], "refreshed"),
    ]
    assert results[1] == {"site_id": current["id"], "status": "skipped"}
    for item in (results[0], results[2]):
        assert isinstance(item["crawl_id"], int)
        assert item["crawl_status"] == "success"
        assert monitor.get_crawl(item["crawl_id"])["site_id"] == item["site_id"]
    assert requested == [new["sitemap_url"], stale["sitemap_url"]]
    assert len(monitor.list_crawls()) == 4


def test_refresh_sites_retries_failed_today_and_continues_to_other_sites(tmp_path, monkeypatch):
    requested = []

    def fetch(url):
        requested.append(url)
        if "genematic" in url:
            raise OSError("site unavailable")
        return SITEMAP

    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=fetch)
    failed = monitor.list_sites()[0]
    other = monitor.create_site("Other", "https://other.example/sitemap.xml")
    monkeypatch.setattr(monitor, "_now", lambda: "2026-11-03T01:00:00+00:00")
    assert monitor.crawl_site(failed["id"])["status"] == "failed"
    requested.clear()
    now = datetime(2026, 11, 3, 1, tzinfo=timezone.utc)

    results = monitor.refresh_sites_if_needed(now=now)

    assert results[0]["site_id"] == failed["id"]
    assert results[0]["status"] == "failed"
    assert results[0]["error_message"] == "site unavailable"
    assert monitor.get_crawl(results[0]["crawl_id"])["status"] == "failed"
    assert results[1]["status"] == "refreshed"
    assert requested == [failed["sitemap_url"], other["sitemap_url"]]
    requested.clear()
    retried = monitor.refresh_sites_if_needed(now=now)
    assert retried[0]["status"] == "failed"
    assert retried[0]["crawl_id"] != results[0]["crawl_id"]
    assert retried[1] == {"site_id": other["id"], "status": "skipped"}
    assert requested == [failed["sitemap_url"]]


@pytest.mark.parametrize("finished_at, expected_status", [
    ("2026-11-02T15:59:59+00:00", "refreshed"),
    ("2026-11-02T16:00:00+00:00", "skipped"),
    ("2026-11-03T15:59:59+00:00", "skipped"),
    ("2026-11-03T16:00:00+00:00", "refreshed"),
    ("2026-11-03T00:00:00+08:00", "skipped"),
    (None, "refreshed"),
])
def test_refresh_sites_uses_finished_at_with_shanghai_midnight_boundaries(
    tmp_path, finished_at, expected_status
):
    requested = []
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda url: requested.append(url) or SITEMAP)
    crawl = monitor.crawl()
    with sqlite3.connect(monitor.database_path) as connection:
        connection.execute("UPDATE crawls SET started_at = ?, finished_at = ? WHERE id = ?",
                           ("2026-11-02T12:00:00+00:00", finished_at, crawl["id"]))
    requested.clear()

    results = monitor.refresh_sites_if_needed(now=datetime(2026, 11, 3, 1, tzinfo=timezone.utc))

    assert results[0]["status"] == expected_status
    assert len(requested) == (1 if expected_status == "refreshed" else 0)


def test_refresh_sites_omits_disabled_sites_without_fetching(tmp_path):
    requested = []
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda url: requested.append(url) or SITEMAP)
    site = monitor.list_sites()[0]
    monitor.update_site(site["id"], site["name"], site["sitemap_url"], False)

    assert monitor.refresh_sites_if_needed() == []
    assert requested == []
    assert monitor.list_crawls() == []


def candidate_sitemap(*entries):
    return '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
        f"<url><loc>{escape(url)}</loc><lastmod>{escape(lastmod)}</lastmod></url>"
        for url, lastmod in entries
    ) + "</urlset>"


def test_recent_candidates_use_latest_successful_snapshot_per_enabled_site(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db")
    first = monitor.list_sites()[0]
    second = monitor.create_site("Other", "https://other.example/sitemap.xml")
    disabled = monitor.create_site("Disabled", "https://disabled.example/sitemap.xml")
    monitor.fetch = lambda _: candidate_sitemap(("https://example.com/templates/old", "2026-11-02"))
    old = monitor.crawl_site(first["id"])
    monitor.fetch = lambda _: candidate_sitemap(("https://example.com/templates/current", "2026-11-02"))
    latest = monitor.crawl_site(first["id"])
    other = monitor.crawl_site(second["id"])
    monitor.crawl_site(disabled["id"])
    monitor.update_site(disabled["id"], disabled["name"], disabled["sitemap_url"], False)
    monitor.fetch = lambda _: "not xml"
    assert monitor.crawl_site(first["id"])["status"] == "failed"
    # A newer migrated success without a complete snapshot must not hide one.
    with sqlite3.connect(monitor.database_path) as connection:
        connection.execute(
            "INSERT INTO crawls (site_id, started_at, status) VALUES (?, ?, 'success')",
            (first["id"], "2026-11-03T00:00:00+00:00"),
        )

    result = monitor.get_recent_template_candidates(now=datetime(2026, 11, 3, tzinfo=timezone.utc))

    assert {(item["site_id"], item["crawl_id"], item["url"]) for item in result["candidates"]} == {
        (first["id"], latest["id"], "https://example.com/templates/current"),
        (second["id"], other["id"], "https://example.com/templates/current"),
    }
    assert old["id"] != latest["id"]


def test_lastmod_date_only_uses_shanghai_midnight_at_inclusive_72_hour_boundary(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap(
        ("https://example.com/templates/boundary", "2026-10-31"),
        ("https://example.com/templates/too-old", "2026-10-30"),
        ("https://example.com/templates/at-end", "2026-11-03T00:00:00+08:00"),
        ("https://example.com/templates/future", "2026-11-03T00:00:01+08:00"),
        ("https://example.com/templates/before-start", "2026-10-30T15:59:59Z"),
    ))
    monitor.crawl()

    result = monitor.get_recent_template_candidates(now=datetime(2026, 11, 2, 16, tzinfo=timezone.utc))

    assert {item["url"] for item in result["candidates"]} == {
        "https://example.com/templates/boundary", "https://example.com/templates/at-end",
    }
    assert datetime.fromisoformat(result["window_start"]) == datetime(2026, 10, 30, 16, tzinfo=timezone.utc)
    assert datetime.fromisoformat(result["window_end"]) == datetime(2026, 11, 2, 16, tzinfo=timezone.utc)


def test_recent_candidates_match_only_keyword_substrings_and_valid_lastmod(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap(
        *((f"https://example.com/{path}", "2026-11-02T10:00:00Z") for path in (
            "a-TeMpLaTe", "TEMPLATES/new", "SCENARIO/new", "GALLERY/new", "EXAMPLES/new", "TrEnD/new", "TrEnDs/new",
        )),
        ("https://example.com/blog/new", "2026-11-02T10:00:00Z"),
        ("https://example.com/templates/missing", ""),
        ("https://example.com/templates/invalid", "not-a-date"),
        ("https://example.com/templates/impossible", "2026-02-30"),
        ("https://example.com/templates/ancient", "0001-01-01T00:00:00+08:00"),
        ("https://example.com/templates/distant-future", "9999-12-31T23:59:59-08:00"),
    ))
    monitor.crawl()

    result = monitor.get_recent_template_candidates(now=datetime(2026, 11, 3, tzinfo=timezone.utc))

    assert {item["url"].removeprefix("https://example.com/") for item in result["candidates"]} == {
        "a-TeMpLaTe", "TEMPLATES/new", "SCENARIO/new", "GALLERY/new", "EXAMPLES/new", "TrEnD/new", "TrEnDs/new",
    }


def test_recent_candidates_preserve_raw_records_and_deduplicate_within_each_site(tmp_path):
    raw_url = "https://EXAMPLE.com/templates/item/?utm_source=email#top"
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap(
        (raw_url, "2026-11-02"),
        ("https://example.com/templates/item", "2026-11-02"),
    ))
    first = monitor.crawl()
    second_site = monitor.create_site("Other", "https://other.example/sitemap.xml")
    second = monitor.crawl_site(second_site["id"])

    result = monitor.get_recent_template_candidates(now=datetime(2026, 11, 3, tzinfo=timezone.utc))

    assert isinstance(result["candidates"], list)
    assert sorted(result) == ["candidate_batch_id", "candidates", "window_end", "window_start"]
    assert sorted(result["candidates"], key=lambda item: item["site_id"]) == [
        {"site_id": crawl["site_id"], "site_name": name, "crawl_id": crawl["id"],
         "url": raw_url, "normalized_url": "https://example.com/templates/item",
             "lastmod": "2026-11-02", "first_appeared_at": "2026-11-02", "path_group": "templates", "label": None,
             "keyword_name": None, "inventory_confidence": None}
        for crawl, name in ((first, "Genematic"), (second, "Other"))
    ]


def test_recent_candidates_persist_exact_batch_with_15_minute_expiry(tmp_path):
    database = tmp_path / "monitor.db"
    monitor = SitemapMonitor(database, fetch=lambda _: candidate_sitemap(
        ("https://example.com/templates/keep", "2026-11-02"),
        ("https://example.com/blog/skip", "2026-11-02"),
    ))
    monitor.crawl()
    now = datetime(2026, 11, 3, tzinfo=timezone.utc)
    first = monitor.get_recent_template_candidates(now=now)
    second = monitor.get_recent_template_candidates(now=now)
    assert first["candidate_batch_id"] != second["candidate_batch_id"]
    assert isinstance(first["candidate_batch_id"], str)
    assert len(first["candidate_batch_id"]) >= 24
    SitemapMonitor(database)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        batch = dict(connection.execute(
            "SELECT * FROM mcp_candidate_batches WHERE id = ?", (first["candidate_batch_id"],),
        ).fetchone())
        items = [dict(row) for row in connection.execute(
            "SELECT * FROM mcp_candidate_batch_items WHERE batch_id = ?", (first["candidate_batch_id"],),
        )]
    assert datetime.fromisoformat(batch["created_at"]) == now
    assert datetime.fromisoformat(batch["expires_at"]) == now + timedelta(minutes=15)
    assert batch["window_start"] == first["window_start"]
    assert batch["window_end"] == first["window_end"]
    assert items == [{"batch_id": first["candidate_batch_id"], **{
        key: first["candidates"][0][key] for key in ("site_id", "normalized_url", "crawl_id", "url", "lastmod")
    }}]


@pytest.mark.parametrize("days", [0, -1, 31, 1.5, "3", True])
def test_recent_candidates_reject_invalid_days(tmp_path, days):
    monitor = SitemapMonitor(tmp_path / "monitor.db")
    with pytest.raises(ValueError):
        monitor.get_recent_template_candidates(days=days)


@pytest.mark.parametrize("days, expected_count", [(1, 0), (2, 1), (30, 1)])
def test_recent_candidates_use_requested_number_of_24_hour_periods(tmp_path, days, expected_count):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap(
        ("https://example.com/templates/item", "2026-11-01T00:00:00Z"),
    ))
    monitor.crawl()
    result = monitor.get_recent_template_candidates(days=days, now=datetime(2026, 11, 3, tzinfo=timezone.utc))
    assert len(result["candidates"]) == expected_count
    assert datetime.fromisoformat(result["window_end"]) - datetime.fromisoformat(result["window_start"]) == timedelta(hours=days * 24)


def test_successful_baseline_persists_every_sitemap_url_in_its_snapshot(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: TWO_URL_SITEMAP)
    crawl = monitor.crawl()
    rows = monitor.get_snapshot_urls(crawl["id"])
    assert [row["url"] for row in rows] == [
        "https://genematic.ai/", "https://genematic.ai/templates/one"
    ]
    assert rows[1] == {
        "crawl_id": crawl["id"], "site_id": crawl["site_id"],
        "normalized_url": "https://genematic.ai/templates/one",
        "url": "https://genematic.ai/templates/one", "path_group": "templates",
        "lastmod": "2026-09-17T11:00:00Z", "changefreq": "weekly", "priority": "0.6",
        "captured_at": crawl["finished_at"],
    }


def test_failed_crawl_writes_no_snapshot_rows(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: "not xml")
    assert monitor.crawl()["status"] == "failed"
    assert monitor.get_snapshot_urls(1) == []


def test_snapshot_rows_roll_back_if_crawl_success_cannot_be_saved(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: TWO_URL_SITEMAP)
    with sqlite3.connect(monitor.database_path) as connection:
        connection.execute("""CREATE TRIGGER reject_success BEFORE UPDATE ON crawls
            WHEN NEW.status = 'success'
            BEGIN SELECT RAISE(ABORT, 'success update rejected'); END""")
    crawl = monitor.crawl()
    assert crawl["status"] == "failed"
    assert monitor.get_snapshot_urls(crawl["id"]) == []
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM seen_urls").fetchone()[0] == 0


@pytest.mark.parametrize("url, expected", [
    ("https://EXAMPLE.com#top", "https://example.com/"),
    ("https://EXAMPLE.com/templates/one///?utm_source=email&fbclid=abc&gclid=x&item=1#top",
     "https://example.com/templates/one?item=1"),
    ("https://example.com/?UTM_CAMPAIGN=launch&msclkid=x&mc_cid=y&mc_eid=z&ref=keep&blank=",
     "https://example.com/?ref=keep&blank="),
    ("https://User:Pass@EXAMPLE.com:8443/Case/?tag=a&tag=b",
     "https://User:Pass@example.com:8443/Case?tag=a&tag=b"),
    ("https://[ABCD::1]:8443/", "https://[abcd::1]:8443/"),
])
def test_snapshot_url_normalization(url, expected):
    assert SitemapMonitor.normalize_url(url) == expected


def test_later_snapshot_contains_existing_urls_and_deduplicates_normalized_urls(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: TWO_URL_SITEMAP)
    baseline = monitor.crawl()
    monitor.fetch = lambda _: TWO_URL_SITEMAP.replace("</urlset>", """
        <url><loc>https://GENEMATIC.ai/templates/one/?utm_source=test#top</loc></url>
        <url><loc>https://genematic.ai/templates/two</loc></url>
    </urlset>""")
    crawl = monitor.crawl()
    rows = monitor.get_snapshot_urls(crawl["id"])
    assert [row["normalized_url"] for row in rows] == [
        "https://genematic.ai/", "https://genematic.ai/templates/one",
        "https://genematic.ai/templates/two",
    ]
    assert rows[1]["url"] == "https://genematic.ai/templates/one"
    assert len(monitor.get_snapshot_urls(baseline["id"])) == 2
    # Existing raw-URL discovery behavior remains independent of snapshot identity.
    assert crawl["total_urls"] == 4
    assert crawl["new_urls"] == 2


def test_snapshot_migration_and_reopen_preserve_existing_history(tmp_path):
    database = tmp_path / "monitor.db"
    monitor = SitemapMonitor(database, fetch=lambda _: TWO_URL_SITEMAP)
    historical = monitor.crawl()
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE IF EXISTS crawl_url_snapshots")
    migrated = SitemapMonitor(database, fetch=lambda _: TWO_URL_SITEMAP)
    assert migrated.get_crawl(historical["id"])["total_urls"] == 2
    assert migrated.get_snapshot_urls(historical["id"]) == []
    crawl = migrated.crawl()
    assert crawl["is_baseline"] is False
    assert crawl["new_urls"] == 0
    reopened = SitemapMonitor(database)
    assert reopened.get_snapshot_urls(crawl["id"]) == migrated.get_snapshot_urls(crawl["id"])
    assert len(reopened.get_snapshot_urls(crawl["id"])) == 2


def test_deleting_site_deletes_its_snapshots_only(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: TWO_URL_SITEMAP)
    first = monitor.crawl()
    site = monitor.create_site("Other", "https://example.com/sitemap.xml")
    second = monitor.crawl_site(site["id"])
    assert monitor.delete_site(first["site_id"])
    assert monitor.get_snapshot_urls(first["id"]) == []
    assert len(monitor.get_snapshot_urls(second["id"])) == 2


def test_first_successful_crawl_creates_a_baseline_without_new_urls(tmp_path: Path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)

    result = monitor.crawl()

    assert result["status"] == "success"
    assert result["is_baseline"] is True
    assert result["total_urls"] == 2
    assert result["new_urls"] == 0


def test_baseline_crawl_details_expose_its_seen_url_inventory(tmp_path: Path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)

    baseline = monitor.crawl()
    details = monitor.get_crawl(baseline["id"])

    assert baseline["is_baseline"] is True
    assert baseline["new_urls"] == 0
    assert [item["url"] for item in details["new_url_details"]] == [
        "https://genematic.ai/",
        "https://genematic.ai/scenarios/example",
    ]
    assert details["new_url_details"][0]["lastmod"] == ""


def test_monitor_creates_parent_directory_for_its_database(tmp_path: Path):
    monitor = SitemapMonitor(tmp_path / "nested" / "monitor.db", fetch=lambda _: SITEMAP)

    result = monitor.crawl()

    assert result["status"] == "success"


def test_later_crawl_persists_only_previously_unseen_urls(tmp_path: Path):
    responses = iter(
        [
            SITEMAP,
            SITEMAP.replace(
                "</urlset>",
                """  <url>
    <loc>https://genematic.ai/feed/new-post</loc>
    <lastmod>2026-09-18T09:00:00Z</lastmod>
    <changefreq>daily</changefreq>
    <priority>0.5</priority>
  </url>
</urlset>""",
            ),
        ]
    )
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    monitor.crawl()

    result = monitor.crawl()
    details = monitor.get_crawl(result["id"])

    assert result["is_baseline"] is False
    assert result["new_urls"] == 1
    assert details["new_urls"] == 1
    assert details["new_url_details"] == [
        {
            "url": "https://genematic.ai/feed/new-post",
            "path_group": "feed",
            "lastmod": "2026-09-18T09:00:00Z",
            "changefreq": "daily",
            "priority": "0.5",
        }
    ]


def test_new_links_enter_durable_analysis_queue_with_all_times(tmp_path: Path):
    responses = iter([SITEMAP, SITEMAP.replace(
        "</urlset>",
        '<url><loc>https://genematic.ai/scenarios/fresh</loc>'
        '<lastmod>2026-09-18T09:00:00Z</lastmod></url></urlset>',
    )])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    monitor.crawl()
    crawl = monitor.crawl()
    pending = monitor.get_pending_new_url_analyses()
    assert len(pending) == 1
    assert pending[0]["url"] == "https://genematic.ai/scenarios/fresh"
    assert pending[0]["crawl_id"] == crawl["id"]
    assert pending[0]["sitemap_lastmod"] == "2026-09-18T09:00:00Z"
    assert pending[0]["discovered_at"] == crawl["finished_at"]
    assert pending[0]["status"] == "pending"
    assert pending[0]["analyzed_at"] is None


def test_new_link_analysis_result_is_persisted_and_retry_is_idempotent(tmp_path: Path):
    responses = iter([SITEMAP, SITEMAP.replace(
        "</urlset>",
        '<url><loc>https://genematic.ai/scenarios/fresh</loc>'
        '<lastmod>2026-09-18T09:00:00Z</lastmod></url></urlset>',
    )])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    monitor.crawl()
    crawl = monitor.crawl()
    result = dict(site_id=crawl["site_id"], crawl_id=crawl["id"],
                  url="https://genematic.ai/scenarios/fresh", label="template",
                  keyword_name="Fresh", analysis_note="Named scenario page")
    saved = monitor.save_new_url_analyses([result])
    assert saved[0]["status"] == "analyzed"
    assert saved[0]["analyzed_at"]
    assert saved[0]["discovered_at"] == crawl["finished_at"]
    assert saved[0]["sitemap_lastmod"] == "2026-09-18T09:00:00Z"
    assert monitor.get_pending_new_url_analyses() == []
    assert monitor.save_new_url_analyses([result])[0]["analyzed_at"] == saved[0]["analyzed_at"]
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute("SELECT label, keyword_name FROM url_analysis_tags WHERE normalized_url = ?",
                                  (result["url"],)).fetchone() == ("template", "Fresh")


def test_invalid_new_link_analysis_batch_rolls_back(tmp_path: Path):
    responses = iter([SITEMAP, SITEMAP.replace(
        "</urlset>",
        '<url><loc>https://genematic.ai/scenarios/fresh</loc></url>'
        '<url><loc>https://genematic.ai/feed/news</loc></url></urlset>',
    )])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    monitor.crawl()
    crawl = monitor.crawl()
    first = dict(site_id=crawl["site_id"], crawl_id=crawl["id"],
                 url="https://genematic.ai/scenarios/fresh", label="template",
                 keyword_name="Fresh", analysis_note="Scenario")
    bad = dict(site_id=crawl["site_id"], crawl_id=999999,
               url="https://genematic.ai/feed/news", label="ignored",
               analysis_note="Editorial")
    with pytest.raises(ValueError):
        monitor.save_new_url_analyses([first, bad])
    assert len(monitor.get_pending_new_url_analyses()) == 2


def test_existing_new_links_are_backfilled_into_analysis_queue(tmp_path: Path):
    responses = iter([SITEMAP, SITEMAP.replace(
        "</urlset>",
        '<url><loc>https://genematic.ai/feed/news</loc>'
        '<lastmod>2026-09-18</lastmod></url></urlset>',
    )])
    database = tmp_path / "monitor.db"
    monitor = SitemapMonitor(database, fetch=lambda _: next(responses))
    monitor.crawl()
    crawl = monitor.crawl()
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER sync_new_url_analyses_tag_insert")
        connection.execute("DROP TRIGGER sync_new_url_analyses_tag_update")
        connection.execute("DROP TABLE new_url_analyses")
    reopened = SitemapMonitor(database)
    pending = reopened.get_pending_new_url_analyses()
    assert len(pending) == 1
    assert pending[0]["discovered_at"] == crawl["finished_at"]
    assert pending[0]["sitemap_lastmod"] == "2026-09-18"
    assert pending[0]["normalized_url"] == "https://genematic.ai/feed/news"


def test_non_template_new_link_analysis_is_saved_without_keyword(tmp_path: Path):
    responses = iter([SITEMAP, SITEMAP.replace(
        "</urlset>", '<url><loc>https://genematic.ai/feed/news</loc></url></urlset>',
    )])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    monitor.crawl()
    crawl = monitor.crawl()
    saved = monitor.save_new_url_analyses([dict(
        site_id=crawl["site_id"], crawl_id=crawl["id"],
        url="https://genematic.ai/feed/news", label="ignored",
        analysis_note="News article",
    )])
    assert saved[0]["label"] == "ignored"
    assert saved[0]["keyword_name"] == ""
    assert saved[0]["analyzed_at"]


def test_existing_inventory_is_saved_and_time_filtered_per_group(tmp_path: Path):
    payload = candidate_sitemap(
        ("https://example.com/template/recent", "2026-11-02T10:00:00Z"),
        ("https://example.com/fr/template/recent", "2026-10-20T10:00:00Z"),
        ("https://example.com/template/old", "2026-10-20T10:00:00Z"),
    )
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    crawl = monitor.crawl()
    site_id = crawl["site_id"]
    items = [
        dict(site_id=site_id, kind="template", slug="recent", keyword_name="Recent",
             confidence="direct", urls=["https://example.com/template/recent",
                                         "https://example.com/fr/template/recent"]),
        dict(site_id=site_id, kind="template", slug="old", keyword_name="Old",
             confidence="review", urls=["https://example.com/template/old"]),
    ]
    assert monitor.import_template_inventory(items)["links"] == 3
    assert monitor.import_template_inventory(items)["links"] == 3
    recent = monitor.get_template_inventory(
        start=datetime(2026, 11, 1, tzinfo=timezone.utc),
        end=REPORT_NOW,
    )
    assert recent["template_count"] == 0
    recent = monitor.get_template_inventory(
        start=datetime(2026, 11, 1, tzinfo=timezone.utc),
        end=REPORT_NOW, time_basis="latest",
    )
    assert recent["template_count"] == 1
    assert recent["groups"][0]["keyword_name"] == "Recent"
    assert {x["url"] for x in recent["groups"][0]["links"]} == {
        "https://example.com/template/recent", "https://example.com/fr/template/recent"}
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM template_inventory_links").fetchone()[0] == 3
    older = monitor.get_template_inventory(
        start=datetime(2026, 10, 19, tzinfo=timezone.utc),
        end=datetime(2026, 10, 21, tzinfo=timezone.utc),
    )
    assert {g["keyword_name"] for g in older["groups"]} == {"Recent", "Old"}
    monitor.update_site(site_id, "Genematic", "https://genematic.ai/sitemap.xml", False)
    assert monitor.get_template_inventory(start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=REPORT_NOW)["template_count"] == 0


def test_inventory_lastmod_follows_later_crawls(tmp_path: Path):
    responses = iter([
        candidate_sitemap(("https://example.com/template/scene", "2026-10-20T10:00:00Z")),
        candidate_sitemap(("https://example.com/template/scene", "2026-11-02T10:00:00Z")),
    ])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    first = monitor.crawl()
    monitor.import_template_inventory([dict(
        site_id=first["site_id"], kind="template", slug="scene",
        keyword_name="Scene", confidence="direct",
        urls=["https://example.com/template/scene"],
    )])
    monitor.crawl()
    recent = monitor.get_template_inventory(start=datetime(2026, 11, 1, tzinfo=timezone.utc),
                                            end=REPORT_NOW, time_basis="latest")
    assert recent["template_count"] == 1
    assert recent["groups"][0]["links"][0]["lastmod"] == "2026-11-02T10:00:00Z"


def test_inventory_group_time_basis_uses_full_crawl_history(tmp_path: Path):
    responses = iter([
        candidate_sitemap(("https://example.com/template/scene", "2026-10-20T10:00:00Z")),
        candidate_sitemap(("https://example.com/template/scene", "2026-11-02T10:00:00Z")),
    ])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    first = monitor.crawl()
    monitor.import_template_inventory([dict(
        site_id=first["site_id"], kind="template", slug="scene",
        keyword_name="Scene", confidence="direct",
        urls=["https://example.com/template/scene"],
    )])
    monitor.crawl()
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    assert monitor.get_template_inventory(start=start, end=REPORT_NOW)["groups"] == []
    latest = monitor.get_template_inventory(start=start, end=REPORT_NOW, time_basis="latest")
    assert latest["groups"][0]["earliest_lastmod"] == "2026-10-20T10:00:00Z"
    assert latest["groups"][0]["latest_lastmod"] == "2026-11-02T10:00:00Z"
    assert latest["time_basis"] == "latest"
    older = monitor.get_template_inventory(start=datetime(2026, 10, 19, tzinfo=timezone.utc),
                                           end=datetime(2026, 10, 21, tzinfo=timezone.utc))
    assert [group["keyword_name"] for group in older["groups"]] == ["Scene"]


def test_inventory_groups_safe_long_tail_aliases_without_losing_source_names(tmp_path: Path):
    urls = [
        "https://example.com/template/58th-floor",
        "https://example.com/template/58th-floor-ai-video",
        "https://example.com/template/58th-floor-extended-ai-video",
        "https://example.com/template/hotel-lobby-extended-colors-show",
    ]
    payload = candidate_sitemap(*[(url, "2026-11-02T10:00:00Z") for url in urls])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    crawl = monitor.crawl()
    names = ["58Th Floor", "58Th Floor Ai Video", "58Th Floor Extended Ai Video",
             "Hotel Lobby Extended Colors Show"]
    monitor.import_template_inventory([dict(
        site_id=crawl["site_id"], kind="template", slug=url.rsplit("/", 1)[-1],
        keyword_name=name, confidence="direct", urls=[url],
    ) for url, name in zip(urls, names)])
    groups = monitor.get_template_inventory(
        start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=REPORT_NOW)["groups"]
    assert {group["keyword_name"] for group in groups} == {
        "58Th Floor", "Hotel Lobby Extended Colors Show"}
    floor = next(group for group in groups if group["keyword_name"] == "58Th Floor")
    assert floor["template_count"] == 3
    assert {link["source_keyword_name"] for link in floor["links"]} == set(names[:3])


def test_keyword_canonicalization_preserves_function_and_model_names():
    known = {name.casefold(): name for name in (
        "AI Face Swap", "Pixar", "Sketch To Video", "GTA 6", "Gemini 3 Pro",
        "Hotel Lobby Extended Colors Show")}
    canonical = SitemapMonitor._canonical_keyword_name
    assert canonical("AI Face Swap Video Generator", known) == "AI Face Swap Video Generator"
    assert canonical("Sketch To Video Ai", known) == "Sketch To Video"
    assert canonical("Gemini 3 Pro", known) == "Gemini 3 Pro"
    assert canonical("Hotel Lobby Extended Colors Show", known) == "Hotel Lobby Extended Colors Show"


def test_internal_prepositions_are_restored_only_when_other_words_match():
    restore = SitemapMonitor._restore_internal_prepositions
    assert restore("End Watch", "end-of-watch") == "End of Watch"
    assert restore("Day Night Transition", "day-to-night-transition") == "Day to Night Transition"
    assert restore("End Watch", "end-of-watch-ai-video") == "End of Watch"
    assert restore("Hotel Lobby", "hotel-lobby-most-popular-ai-video") == "Hotel Lobby"
    assert restore("Watch", "end-of-watch") == "Watch"


def test_manual_keyword_merge_persists_and_can_be_removed(tmp_path: Path):
    urls = ["https://example.com/template/alpha", "https://example.com/template/beta"]
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap(
        *[(url, "2026-11-02T10:00:00Z") for url in urls]))
    crawl = monitor.crawl()
    monitor.import_template_inventory([
        dict(site_id=crawl["site_id"], kind="template", slug=name.lower(),
             keyword_name=name, confidence="direct", urls=[url])
        for name, url in zip(["Alpha", "Beta"], urls)
    ])
    window = dict(start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=REPORT_NOW)
    assert {g["keyword_name"] for g in monitor.get_template_inventory(**window)["groups"]} == {"Alpha", "Beta"}
    saved = monitor.merge_keyword_names("Alpha", ["Beta"])
    assert saved[0]["source_name"] == "Beta"
    reopened = SitemapMonitor(monitor.database_path)
    groups = reopened.get_template_inventory(**window)["groups"]
    assert len(groups) == 1 and groups[0]["keyword_name"] == "Alpha"
    assert groups[0]["template_count"] == 2
    candidates = reopened.get_recent_template_candidates(now=REPORT_NOW)["candidates"]
    assert {candidate["keyword_name"] for candidate in candidates} == {"Alpha"}
    assert reopened.delete_keyword_merge("Beta") is True
    assert {g["keyword_name"] for g in reopened.get_template_inventory(**window)["groups"]} == {"Alpha", "Beta"}


def test_manual_keyword_merge_rejects_unknown_names_without_partial_writes(tmp_path: Path):
    monitor = SitemapMonitor(tmp_path / "monitor.db")
    with pytest.raises(ValueError):
        monitor.merge_keyword_names("Known", ["Unknown"])
    assert monitor.list_keyword_merges() == []


def test_manual_keyword_merge_rejects_cycles(tmp_path: Path):
    urls = [f"https://example.com/template/{name.lower()}" for name in ("Alpha", "Beta", "Gamma")]
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap(
        *[(url, "2026-11-02T10:00:00Z") for url in urls]))
    crawl = monitor.crawl()
    monitor.import_template_inventory([dict(site_id=crawl["site_id"], kind="template",
        slug=name.lower(), keyword_name=name, confidence="direct", urls=[url])
        for name, url in zip(("Alpha", "Beta", "Gamma"), urls)])
    monitor.merge_keyword_names("Beta", ["Alpha"])
    monitor.merge_keyword_names("Gamma", ["Beta"])
    with pytest.raises(ValueError):
        monitor.merge_keyword_names("Alpha", ["Gamma"])
    assert len(monitor.list_keyword_merges()) == 2


def test_completed_new_template_analysis_enters_inventory(tmp_path: Path):
    responses = iter([
        candidate_sitemap(("https://example.com/", "2026-10-20T10:00:00Z")),
        candidate_sitemap(("https://example.com/", "2026-10-20T10:00:00Z"),
                          ("https://example.com/template/new", "2026-11-02T10:00:00Z")),
    ])
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: next(responses))
    monitor.crawl()
    crawl = monitor.crawl()
    monitor.save_new_url_analyses([dict(site_id=crawl["site_id"], crawl_id=crawl["id"],
        url="https://example.com/template/new", label="template",
        keyword_name="New", analysis_note="Checked template page")])
    recent = monitor.get_template_inventory(start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=REPORT_NOW)
    assert recent["template_count"] == 1
    assert recent["groups"][0]["keyword_name"] == "New"
    assert recent["groups"][0]["links"][0]["url"] == "https://example.com/template/new"


def test_inventory_review_confirms_template_and_removes_directory(tmp_path: Path):
    payload = candidate_sitemap(
        ("https://example.com/template/scene", "2026-11-02T10:00:00Z"),
        ("https://example.com/template-index", "2026-11-02T10:00:00Z"),
    )
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    crawl = monitor.crawl()
    site_id = crawl["site_id"]
    monitor.import_template_inventory([
        dict(site_id=site_id, kind="template", slug="scene", keyword_name="Scene",
             confidence="review", urls=["https://example.com/template/scene"]),
        dict(site_id=site_id, kind="root", slug="template-index", keyword_name="Index",
             confidence="review", urls=["https://example.com/template-index"]),
    ])
    monitor.review_template_inventory([
        dict(site_id=site_id, url="https://example.com/template/scene",
             label="template", keyword_name="Scene", analysis_note="Checked page"),
        dict(site_id=site_id, url="https://example.com/template-index",
             label="ignored", analysis_note="Directory"),
    ])
    recent = monitor.get_template_inventory(start=datetime(2026, 11, 1, tzinfo=timezone.utc), end=REPORT_NOW)
    assert recent["template_count"] == 1
    assert recent["groups"][0]["links"][0]["confidence"] == "direct"
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute("SELECT label FROM url_analysis_tags WHERE normalized_url = ?",
                                  ("https://example.com/template-index",)).fetchone()[0] == "ignored"


def test_second_analysis_reuses_inventory_name_without_trusting_provisional_label(tmp_path: Path):
    payload = candidate_sitemap(
        ("https://example.com/template/scene", "2026-11-02T10:00:00Z"),
    )
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    crawl = monitor.crawl()
    site_id = crawl["site_id"]
    monitor.import_template_inventory([dict(
        site_id=site_id, kind="template", slug="scene",
        keyword_name="Custom Scene Name", confidence="review",
        urls=["https://example.com/template/scene"],
    )])
    candidate = monitor.get_recent_template_candidates(now=REPORT_NOW)["candidates"][0]
    assert candidate["keyword_name"] == "Custom Scene Name"
    assert candidate["inventory_confidence"] == "review"
    assert candidate["label"] is None
    monitor.review_template_inventory([dict(
        site_id=site_id, url="https://example.com/template/scene",
        label="template", keyword_name="Custom Scene Name", analysis_note="Checked page",
    )])
    reused = monitor.get_recent_template_candidates(now=REPORT_NOW)["candidates"][0]
    assert reused["label"] == "template"
    assert reused["keyword_name"] == "Custom Scene Name"
    assert reused["inventory_confidence"] == "direct"


def test_second_report_uses_saved_inventory_keyword_by_default(tmp_path: Path):
    payload = candidate_sitemap(("https://example.com/template/scene", "2026-11-02T10:00:00Z"))
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    crawl = monitor.crawl()
    monitor.import_template_inventory([dict(
        site_id=crawl["site_id"], kind="template", slug="scene",
        keyword_name="Saved Scene", confidence="review",
        urls=["https://example.com/template/scene"],
    )])
    batch = monitor.get_recent_template_candidates(now=REPORT_NOW)
    candidate = batch["candidates"][0]
    source = {key: candidate[key] for key in
              ("site_id", "normalized_url", "crawl_id", "url", "lastmod")}
    item = dict(position=1, normalized_url=candidate["normalized_url"],
                duplicate_site_count=1, latest_lastmod=candidate["lastmod"],
                sources=[source])
    report = monitor.save_template_report(batch["candidate_batch_id"], "Second analysis", [],
        [dict(normalized_url=candidate["normalized_url"], label="template")],
        [item], now=REPORT_NOW)
    assert report["items"][0]["keyword_name"] == "Saved Scene"


def test_reviewed_template_label_is_reused_across_site_language_links(tmp_path: Path):
    payload = candidate_sitemap(
        ("https://example.com/template/scene", "2026-11-02T10:00:00Z"),
        ("https://example.com/fr/template/scene", "2026-11-02T10:00:00Z"),
    )
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: payload)
    crawl = monitor.crawl()
    site_id = crawl["site_id"]
    monitor.import_template_inventory([dict(
        site_id=site_id, kind="template", slug="scene", keyword_name="Scene",
        confidence="review", urls=["https://example.com/template/scene",
                                   "https://example.com/fr/template/scene"],
    )])
    monitor.review_template_inventory([dict(
        site_id=site_id, url="https://example.com/template/scene",
        label="template", keyword_name="Scene", analysis_note="Checked shared template",
    )])
    candidates = monitor.get_recent_template_candidates(now=REPORT_NOW)["candidates"]
    assert len(candidates) == 2
    assert {x["label"] for x in candidates} == {"template"}
    assert {x["keyword_name"] for x in candidates} == {"Scene"}
    assert {x["inventory_confidence"] for x in candidates} == {"direct"}


@pytest.mark.parametrize("payload", ["not xml", "<urlset></urlset>"])
def test_invalid_or_empty_sitemap_records_failure_without_changing_baseline(
    tmp_path: Path, payload: str
):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    monitor.crawl()
    monitor.fetch = lambda _: payload

    result = monitor.crawl()

    assert result["status"] == "failed"
    assert result["new_urls"] == 0
    assert monitor.list_crawls()[0]["status"] == "failed"
    assert monitor.get_snapshot_urls(result["id"]) == []


def test_legacy_database_migration_preserves_crawl_ids_and_details(tmp_path: Path):
    database = tmp_path / "legacy.db"
    with sqlite3.connect(database) as connection:
        connection.executescript("""
            CREATE TABLE crawls (
                id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
                finished_at TEXT, status TEXT NOT NULL, error_message TEXT,
                total_urls INTEGER NOT NULL DEFAULT 0, new_urls INTEGER NOT NULL DEFAULT 0,
                is_baseline INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE seen_urls (url TEXT PRIMARY KEY, first_seen_crawl_id INTEGER NOT NULL);
            CREATE TABLE new_url_details (
                crawl_id INTEGER NOT NULL, url TEXT NOT NULL, path_group TEXT NOT NULL,
                lastmod TEXT, changefreq TEXT, priority TEXT, PRIMARY KEY (crawl_id, url)
            );
            INSERT INTO crawls (id, started_at, finished_at, status, total_urls, new_urls)
            VALUES (17, '2026-09-17', '2026-09-17', 'success', 1, 1);
            INSERT INTO seen_urls (url, first_seen_crawl_id)
            VALUES ('https://genematic.ai/feed/old', 17);
            INSERT INTO new_url_details (crawl_id, url, path_group, lastmod, changefreq, priority)
            VALUES (17, 'https://genematic.ai/feed/old', 'feed', '2026-09-17', 'daily', '0.5');
        """)

    monitor = SitemapMonitor(database, fetch=lambda _: SITEMAP)
    genematic = next(site for site in monitor.list_sites() if site["name"] == "Genematic")
    migrated = monitor.get_crawl(17)

    assert genematic["sitemap_url"] == "https://genematic.ai/sitemap.xml"
    assert set(genematic) == {"id", "name", "sitemap_url", "enabled", "created_at", "updated_at"}
    assert migrated["site_id"] == genematic["id"]
    assert migrated["new_url_details"] == [{
        "url": "https://genematic.ai/feed/old", "path_group": "feed",
        "lastmod": "2026-09-17", "changefreq": "daily", "priority": "0.5",
    }]
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT site_id, first_seen_crawl_id FROM seen_urls WHERE url = ?",
            ("https://genematic.ai/feed/old",),
        ).fetchone() == (genematic["id"], 17)
        assert connection.execute(
            "SELECT site_id FROM new_url_details WHERE crawl_id = 17"
        ).fetchone() == (genematic["id"],)


def test_sites_track_same_url_independently_and_crawl_all_only_enabled_sites(tmp_path: Path):
    shared = "https://example.com/shared"
    payloads = {
        "https://one.example/sitemap.xml": [shared, shared + "/new"],
        "https://two.example/sitemap.xml": [shared, shared + "/new"],
    }
    calls = []

    def fetch(url):
        calls.append(url)
        urls = payloads[url]
        return '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
            f"<url><loc>{item}</loc></url>" for item in urls
        ) + "</urlset>"

    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=fetch)
    one = monitor.create_site("One", "https://one.example/sitemap.xml")
    two = monitor.create_site("Two", "https://two.example/sitemap.xml")
    genematic = next(site for site in monitor.list_sites() if site["name"] == "Genematic")
    monitor.update_site(genematic["id"], genematic["name"], genematic["sitemap_url"], False)

    first = monitor.crawl_all()
    assert {result["site_id"] for result in first} == {one["id"], two["id"]}
    assert all(result["is_baseline"] and result["new_urls"] == 0 for result in first)
    assert calls == [one["sitemap_url"], two["sitemap_url"]]

    payloads["https://one.example/sitemap.xml"] = [shared, shared + "/new", shared + "/third"]
    second_one = monitor.crawl_site(one["id"])
    second_two = monitor.crawl_site(two["id"])
    assert second_one["new_urls"] == 1
    assert second_two["new_urls"] == 0
    assert monitor.get_crawl(second_one["id"])["site_id"] == one["id"]
    assert all("site_id" in crawl for crawl in monitor.list_crawls())
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM seen_urls WHERE url = ?", (shared,)
        ).fetchone()[0] == 2


def test_site_update_and_delete_change_stored_site_list(tmp_path: Path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    created = monitor.create_site("Example", "https://example.com/sitemap.xml")

    updated = monitor.update_site(created["id"], "Renamed", "https://example.com/new.xml", False)
    assert updated["id"] == created["id"]
    assert updated["name"] == "Renamed"
    assert updated["sitemap_url"] == "https://example.com/new.xml"
    assert updated["enabled"] is False

    monitor.delete_site(created["id"])
    assert created["id"] not in {site["id"] for site in monitor.list_sites()}


def test_reorder_sites_persists_the_user_selected_card_order(tmp_path: Path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    alpha = monitor.create_site("Alpha", "https://alpha.example/sitemap.xml")
    beta = monitor.create_site("Beta", "https://beta.example/sitemap.xml")
    original_ids = [site["id"] for site in monitor.list_sites()]
    requested_order = [beta["id"], original_ids[0], alpha["id"]]

    monitor.reorder_sites(requested_order)

    assert [site["id"] for site in monitor.list_sites()] == requested_order
    restarted = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    assert [site["id"] for site in restarted.list_sites()] == requested_order


def test_compatibility_crawl_restores_genematic_after_default_site_is_deleted(tmp_path: Path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    original = next(site for site in monitor.list_sites() if site["name"] == "Genematic")
    monitor.delete_site(original["id"])

    result = monitor.crawl()

    replacement = next(site for site in monitor.list_sites() if site["name"] == "Genematic")
    assert result["status"] == "success"
    assert result["site_id"] == replacement["id"]


def test_deleting_site_during_fetch_cancels_crawl_without_orphan_rows(tmp_path: Path):
    entered = Event()
    release = Event()
    payload = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/page</loc></url></urlset>'

    def fetch(_url):
        entered.set()
        assert release.wait(5), "fetch was not released"
        return payload

    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=fetch)
    site = monitor.create_site("Example", "https://example.com/sitemap.xml")
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(monitor.crawl_site, site["id"])
        try:
            assert entered.wait(5), "crawl did not enter fetch"
            assert monitor.delete_site(site["id"]) is True
        finally:
            release.set()
        result = future.result(timeout=5)

    assert result["site_id"] == site["id"]
    assert result["status"] == "failed"
    assert "deleted" in result["error_message"].lower()
    with sqlite3.connect(monitor.database_path) as connection:
        for table in ("sites", "crawls", "seen_urls", "new_url_details", "crawl_url_snapshots"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table} WHERE site_id = ?" if table != "sites" else "SELECT COUNT(*) FROM sites WHERE id = ?", (site["id"],)).fetchone()[0] == 0


def test_deleting_all_sites_stays_empty_after_monitor_restart(tmp_path: Path):
    database = tmp_path / "monitor.db"
    monitor = SitemapMonitor(database, fetch=lambda _: SITEMAP)
    for site in monitor.list_sites():
        assert monitor.delete_site(site["id"]) is True

    restarted = SitemapMonitor(database, fetch=lambda _: SITEMAP)

    assert restarted.list_sites() == []
    assert restarted.crawl_all() == []


def test_sitemap_index_merges_all_child_urlsets(tmp_path: Path):
    index_url = "https://example.com/index.xml"
    first_url = "https://example.com/first.xml"
    second_url = "https://example.com/second.xml"
    responses = {
        index_url: f'''<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <sitemap><loc>{first_url}</loc></sitemap>
            <sitemap><loc>{second_url}</loc></sitemap>
        </sitemapindex>''',
        first_url: '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>https://example.com/a</loc></url>
        </urlset>''',
        second_url: '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>https://example.com/b</loc></url>
        </urlset>''',
    }
    requested = []

    def fetch(url):
        requested.append(url)
        return responses[url]

    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=fetch)
    site = monitor.create_site("Example", index_url)

    result = monitor.crawl_site(site["id"])

    assert result["status"] == "success"
    assert result["total_urls"] == 2
    assert requested == [index_url, first_url, second_url]
    with sqlite3.connect(monitor.database_path) as connection:
        assert {row[0] for row in connection.execute(
            "SELECT url FROM seen_urls WHERE site_id = ?", (site["id"],)
        )} == {"https://example.com/a", "https://example.com/b"}


@pytest.mark.parametrize("child_payload", [
    None,
    "<bad/>",
    '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>',
    pytest.param(
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>',
        id="empty-urlset",
    ),
    pytest.param(
        '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><lastmod>2026-09-23</lastmod></url>
            <url><loc>  </loc></url>
        </urlset>''',
        id="urlset-without-usable-locs",
    ),
])
def test_invalid_or_unavailable_index_child_preserves_site_baseline(tmp_path: Path, child_payload: str | None):
    index_url = "https://example.com/index.xml"
    valid_child_url = "https://example.com/valid.xml"
    child_url = "https://example.com/child.xml"
    baseline_url = "https://example.com/baseline"
    index = f'''<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <sitemap><loc>{valid_child_url}</loc></sitemap>
        <sitemap><loc>{child_url}</loc></sitemap>
    </sitemapindex>'''
    responses = {
        index_url: f'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>{baseline_url}</loc></url>
        </urlset>''',
        valid_child_url: '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>https://example.com/new</loc></url>
        </urlset>''',
    }

    def fetch(url):
        if url == child_url and child_payload is None:
            raise OSError("child unavailable")
        return responses[url]

    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=fetch)
    site = monitor.create_site("Example", index_url)
    assert monitor.crawl_site(site["id"])["status"] == "success"
    responses[index_url] = index
    responses[child_url] = child_payload

    result = monitor.crawl_site(site["id"])

    assert result["status"] == "failed"
    assert result["total_urls"] == 0
    assert monitor.get_snapshot_urls(result["id"]) == []
    with sqlite3.connect(monitor.database_path) as connection:
        assert connection.execute(
            "SELECT url FROM seen_urls WHERE site_id = ?", (site["id"],)
        ).fetchall() == [(baseline_url,)]


def test_crawl_all_skips_disabled_sites_and_continues_after_failed_site(tmp_path: Path):
    urls = {
        "https://good.example/sitemap.xml": '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>https://good.example/page</loc></url>
        </urlset>''',
    }
    requested = []

    def fetch(url):
        requested.append(url)
        if url == "https://bad.example/sitemap.xml":
            raise OSError("site unavailable")
        return urls[url]

    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=fetch)
    default = next(site for site in monitor.list_sites() if site["name"] == "Genematic")
    monitor.update_site(default["id"], default["name"], default["sitemap_url"], False)
    bad = monitor.create_site("Bad", "https://bad.example/sitemap.xml")
    good = monitor.create_site("Good", "https://good.example/sitemap.xml")

    results = monitor.crawl_all()

    assert [(result["site_id"], result["status"]) for result in results] == [
        (bad["id"], "failed"), (good["id"], "success")
    ]
    assert requested == [bad["sitemap_url"], good["sitemap_url"]]


@pytest.mark.parametrize("use_index", [False, True])
def test_duplicate_urls_are_persisted_once_per_crawl(tmp_path: Path, use_index: bool):
    index_url = "https://example.com/index.xml"
    child_url = "https://example.com/child.xml"
    repeated_url = "https://example.com/repeated"
    unique_url = "https://example.com/unique"
    responses = {
        index_url: f'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>{repeated_url}</loc></url>
        </urlset>''',
        child_url: f'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <url><loc>{repeated_url}</loc></url>
            <url><loc>{repeated_url}</loc></url>
            <url><loc>{unique_url}</loc></url>
        </urlset>''',
    }
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda url: responses[url])
    site = monitor.create_site("Example", index_url)
    assert monitor.crawl_site(site["id"])["status"] == "success"
    if use_index:
        responses[index_url] = f'''<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <sitemap><loc>{child_url}</loc></sitemap>
            <sitemap><loc>{child_url}</loc></sitemap>
        </sitemapindex>'''
    else:
        responses[index_url] = responses[child_url]

    result = monitor.crawl_site(site["id"])

    assert result["status"] == "success"
    assert result["total_urls"] == 2
    assert result["new_urls"] == 1
    assert [detail["url"] for detail in result["new_url_details"]] == [unique_url]

def test_keyword_group_uses_distinct_sites_and_persists_names(tmp_path):
    monitor, batch = template_report_fixture(tmp_path, second_site=True)
    items = [
        {**template_report_item(batch), "keyword_name": "End of Watch"},
        {**template_report_item(batch, "newer", position=2), "keyword_name": "End of Watch"},
    ]
    report = monitor.save_template_report(batch["candidate_batch_id"], "", [],
        [template_report_label("shared"), template_report_label("newer")], items, now=REPORT_NOW)
    assert [item["keyword_name"] for item in report["items"]] == ["End of Watch", "End of Watch"]
    assert report["keyword_groups"] == [{
        "keyword_name": "End of Watch", "template_count": 2, "site_count": 2,
        "latest_lastmod": "2026-11-02T14:00:00Z", "positions": [1, 2],
    }]
    assert SitemapMonitor(monitor.database_path).get_template_report(report["id"])["keyword_groups"] == report["keyword_groups"]


def test_keyword_names_can_be_applied_to_existing_report_and_reused(tmp_path):
    monitor, batch = template_report_fixture(tmp_path)
    report = monitor.save_template_report(batch["candidate_batch_id"], "", [],
        [template_report_label()], [template_report_item(batch)], now=REPORT_NOW)
    updated = monitor.set_report_keyword_names(report["id"], [{
        "normalized_url": "https://example.com/templates/shared", "keyword_name": "End of Watch",
    }])
    assert updated["items"][0]["keyword_name"] == "End of Watch"
    assert updated["keyword_groups"][0]["keyword_name"] == "End of Watch"
    next_batch = monitor.get_recent_template_candidates(now=REPORT_NOW + timedelta(minutes=1))
    reused = monitor.save_template_report(next_batch["candidate_batch_id"], "", [], [],
        [template_report_item(next_batch)], now=REPORT_NOW + timedelta(minutes=1))
    assert reused["items"][0]["keyword_name"] == "End of Watch"


def test_invalid_keyword_name_rolls_back_report(tmp_path):
    monitor, batch = template_report_fixture(tmp_path)
    with pytest.raises(ValueError, match="keyword"):
        monitor.save_template_report(batch["candidate_batch_id"], "", [],
            [template_report_label()], [{**template_report_item(batch), "keyword_name": "  "}], now=REPORT_NOW)
    assert_no_template_report_writes(monitor)


def test_missing_lastmod_uses_ingestion_time_and_report_saves(tmp_path):
    url = "https://example.com/template/missing"
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: candidate_sitemap((url, "")))
    crawl = monitor.crawl()
    monitor.crawl()
    now = datetime.now(timezone.utc)
    batch = monitor.get_recent_template_candidates(now=now)
    candidate = batch["candidates"][0]
    assert candidate["lastmod"] == crawl["finished_at"]
    source = {k: candidate[k] for k in ("site_id", "normalized_url", "crawl_id", "url", "lastmod")}
    item = dict(position=1, normalized_url=url, duplicate_site_count=1, latest_lastmod=crawl["finished_at"], sources=[source], keyword_name="Missing")
    result = monitor.save_template_report(batch["candidate_batch_id"], "", [], [dict(normalized_url=url, label="template")], [item], now=now)
    assert result["items"][0]["latest_lastmod"] == crawl["finished_at"]
