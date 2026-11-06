from datetime import datetime, timezone
from sitemap_monitor.service import SitemapMonitor
import sqlite3


def test_first_seen_lastmod_is_immutable_and_fallback_is_recorded(tmp_path):
    state = {'xml': '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.test/a</loc><lastmod>2026-10-01</lastmod></url><url><loc>https://example.test/b</loc></url></urlset>'}
    m = SitemapMonitor(tmp_path / 'db.sqlite', fetch=lambda _: state['xml'])
    site = m.create_site('test', 'https://example.test/sitemap.xml')
    m.crawl_site(site['id'])
    state['xml'] = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.test/a</loc><lastmod>2026-11-03</lastmod></url><url><loc>https://example.test/b</loc><lastmod>2026-11-03</lastmod></url></urlset>'
    m.crawl_site(site['id'])
    with sqlite3.connect(m.database_path) as db:
        rows = dict(db.execute('SELECT url, first_appeared_at FROM seen_urls WHERE site_id = ?', (site['id'],)))
    assert rows['https://example.test/a'] == '2026-10-01'
    assert datetime.fromisoformat(rows['https://example.test/b']).tzinfo is not None
    assert rows['https://example.test/b'] != '2026-11-03'


def test_group_with_unknown_first_time_is_not_mistaken_for_recent(tmp_path):
    urls = ['https://example.test/template/scene', 'https://example.test/template/scene-alt']
    xml = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(f'<url><loc>{u}</loc><lastmod>2026-11-02</lastmod></url>' for u in urls) + '</urlset>'
    m = SitemapMonitor(tmp_path / 'db.sqlite', fetch=lambda _: xml)
    crawl = m.crawl()
    m.import_template_inventory([{'site_id':crawl['site_id'], 'kind':'template', 'slug':str(i), 'keyword_name':'Scene', 'confidence':'direct', 'urls':[u]} for i,u in enumerate(urls)])
    with sqlite3.connect(m.database_path) as db:
        db.execute('UPDATE seen_urls SET first_appeared_at = NULL WHERE url = ?', (urls[1],))
    result = m.get_template_inventory(start=datetime(2026,11,1,tzinfo=timezone.utc), end=datetime(2026,11,4,tzinfo=timezone.utc), include_popliqo=True)
    assert result['groups'] == []
    assert 'Scene' in result['unknown_first_time_keywords']


def test_missing_lastmod_is_stored_at_ingestion_and_stable_across_crawls(tmp_path):
    url = "https://example.test/templates/missing"
    xml = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{url}</loc></url></urlset>'
    m = SitemapMonitor(tmp_path / 'db.sqlite', fetch=lambda _: xml)
    site = m.create_site('test', 'https://example.test/sitemap.xml')
    first = m.crawl_site(site['id'])
    second = m.crawl_site(site['id'])
    with sqlite3.connect(m.database_path) as db:
        rows = db.execute('SELECT lastmod, effective_lastmod, lastmod_source FROM crawl_url_snapshots WHERE site_id=? ORDER BY crawl_id', (site['id'],)).fetchall()
    assert len(rows) == 2
    assert rows[0][0] == rows[1][0] == ''
    assert rows[0][1] == rows[1][1] == first['finished_at']
    assert rows[0][2] == rows[1][2] == 'first_seen'
