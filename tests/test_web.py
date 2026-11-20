from sitemap_monitor.web import create_app
import pytest
import shutil
import subprocess
from pathlib import Path
from datetime import datetime, timedelta, timezone
from sitemap_monitor import keyword_research


SITEMAP = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://genematic.ai/</loc><lastmod>2026-09-17</lastmod><changefreq>daily</changefreq><priority>1.0</priority></url>
</urlset>"""


def test_keyword_research_matches_selected_template_inventory(tmp_path):
    sitemap = '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/template/recent</loc><lastmod>2026-11-02T12:00:00Z</lastmod></url>
      <url><loc>https://example.com/template/old</loc><lastmod>2026-10-20T12:00:00Z</lastmod></url>
    </urlset>'''
    db = tmp_path / 'monitor.db'
    app = create_app(db, fetch=lambda _: sitemap)
    monitor = app.config['MONITOR']
    crawl = monitor.crawl()
    for slug, name in [('recent', 'Recent'), ('old', 'Old')]:
        monitor.import_template_inventory([dict(site_id=crawl['site_id'], kind='template', slug=slug,
            keyword_name=name, confidence='direct', urls=[f'https://example.com/template/{slug}'])])
        keyword_research.create_social_pending(db, name)
    keyword_research.create_social_pending(db, 'Unrelated')
    client = app.test_client()
    query = '?start=2026-11-01T00:00:00Z&end=2026-11-03T00:00:00Z&time_basis=earliest&include_popliqo=0'
    assert [x['keyword_name'] for x in client.get('/api/keyword-research' + query).json] == ['Recent']
    assert client.get('/api/keyword-research?start=bad&end=bad').status_code == 400
    assert [x['keyword_name'] for x in client.get('/api/keyword-research?start=2026-10-19T00:00:00Z&end=2026-10-21T00:00:00Z&time_basis=earliest&include_popliqo=0').json] == ['Old']


def test_template_report_api_lists_newest_summaries_and_nested_ranked_sources(tmp_path):
    sitemap = SITEMAP.replace("https://genematic.ai/", "https://example.com/templates/shared").replace(
        "2026-09-17", "2026-11-02T12:00:00Z")
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: sitemap)
    monitor = app.config["MONITOR"]
    monitor.crawl()
    other = monitor.create_site("Other", "https://other.test/sitemap.xml")
    monitor.crawl_site(other["id"])
    now = datetime(2026, 11, 3, tzinfo=timezone.utc)
    batch = monitor.get_recent_template_candidates(now=now)
    url = "https://example.com/templates/shared"
    sources = [{key: row[key] for key in ("site_id", "normalized_url", "crawl_id", "url", "lastmod")}
               for row in batch["candidates"]]
    item = {"position": 1, "normalized_url": url, "display_url": url,
            "duplicate_site_count": 2, "latest_lastmod": "2026-11-02T12:00:00Z", "sources": sources}
    refresh = [{"site_id": 1, "status": "skipped"}, {"site_id": other["id"], "status": "refreshed"}]
    first = monitor.save_template_report(batch["candidate_batch_id"], "First", refresh,
        [{"normalized_url": url, "label": "template"}], [item], now=now)
    latest = monitor.save_template_report(batch["candidate_batch_id"], "Latest", refresh, [], [item],
                                          now=now + timedelta(minutes=1))
    client = app.test_client()

    listing = client.get("/api/template-reports")
    assert listing.status_code == 200
    assert [report["id"] for report in listing.json] == [latest["id"], first["id"]]
    assert listing.json[0]["summary"] == "Latest"
    assert listing.json[0]["item_count"] == 1
    assert listing.json[0]["refresh_summary"] == refresh
    assert listing.json[0]["window_start"] == "2026-10-31T00:00:00+00:00"
    assert "items" not in listing.json[0]
    detail = client.get(f"/api/template-reports/{latest['id']}")
    assert detail.status_code == 200
    assert detail.json["items"][0]["position"] == 1
    assert detail.json["items"][0]["duplicate_site_count"] == 2
    assert detail.json["items"][0]["display_url"] == url
    assert [source["site_name"] for source in detail.json["items"][0]["sources"]] == ["Genematic", "Other"]
    assert all(source["captured_at"] for source in detail.json["items"][0]["sources"])


def test_template_report_api_empty_missing_and_read_only(tmp_path):
    requested = []
    app = create_app(tmp_path / "monitor.db", fetch=lambda url: requested.append(url))
    client = app.test_client()
    assert client.get("/api/template-reports").json == []
    missing = client.get("/api/template-reports/999999")
    assert missing.status_code == 404
    assert isinstance(missing.json["error"], str)
    for method in (client.post, client.patch, client.delete):
        assert method("/api/template-reports", json={}).status_code == 405
        assert method("/api/template-reports/1", json={}).status_code == 405
    assert client.post("/api/template-reports/refresh").status_code == 404
    assert client.post("/api/template-reports/analyze").status_code == 404
    assert requested == []
    assert app.config["MONITOR"].list_crawls() == []


def test_template_inventory_api_filters_custom_time_range(tmp_path):
    sitemap = '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/template/recent</loc><lastmod>2026-11-02T12:00:00Z</lastmod></url>
      <url><loc>https://example.com/template/old</loc><lastmod>2026-10-20T12:00:00Z</lastmod></url>
    </urlset>'''
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: sitemap)
    monitor = app.config["MONITOR"]
    crawl = monitor.crawl()
    monitor.import_template_inventory([
        dict(site_id=crawl["site_id"], kind="template", slug="recent",
             keyword_name="Recent", confidence="direct",
             urls=["https://example.com/template/recent"]),
        dict(site_id=crawl["site_id"], kind="template", slug="old",
             keyword_name="Old", confidence="review",
             urls=["https://example.com/template/old"]),
    ])
    client = app.test_client()
    response = client.get("/api/template-inventory?start=2026-11-01T00:00:00Z&end=2026-11-03T00:00:00Z")
    assert response.status_code == 200
    assert [g["keyword_name"] for g in response.json["groups"]] == ["Recent"]
    assert response.json["link_count"] == 1
    old = client.get("/api/template-inventory?start=2026-10-19T00:00:00Z&end=2026-10-21T00:00:00Z")
    assert [g["keyword_name"] for g in old.json["groups"]] == ["Old"]
    assert client.get("/api/template-inventory?start=bad&end=2026-11-03T00:00:00Z").status_code == 400
    assert client.get("/api/template-inventory?start=2026-11-01T00:00:00Z").status_code == 400
    assert client.get("/api/template-inventory?time_basis=invalid").status_code == 400
    assert 'id="inventory-time-basis"' in client.get("/template-updates").text


def test_template_priority_is_manual_persistent_and_can_be_cleared(tmp_path):
    sitemap = '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/template/scene</loc><lastmod>2026-11-02</lastmod><priority>0.9</priority></url>
    </urlset>'''
    database = tmp_path / "monitor.db"
    app = create_app(database, fetch=lambda _: sitemap)
    monitor = app.config["MONITOR"]
    crawl = monitor.crawl()
    monitor.import_template_inventory([dict(site_id=crawl["site_id"], kind="template",
        slug="scene", keyword_name="Scene", confidence="direct",
        urls=["https://example.com/template/scene"])])
    client = app.test_client()
    query = "/api/template-inventory?start=2026-11-01T00:00:00Z&end=2026-11-04T00:00:00Z"
    assert client.get(query).json["groups"][0]["user_priority"] is None

    saved = client.put("/api/template-priorities", json={"keyword_name": "Scene", "priority": 4})
    assert saved.status_code == 200
    assert saved.json == {"keyword_name": "Scene", "user_priority": 4}
    assert create_app(database).test_client().get(query).json["groups"][0]["user_priority"] == 4
    for value in (0, 10, True, "4", 3.5):
        assert client.put("/api/template-priorities", json={"keyword_name": "Scene", "priority": value}).status_code == 400
    assert client.put("/api/template-priorities", json={"keyword_name": "Unknown", "priority": 2}).status_code == 400
    assert client.get(query).json["groups"][0]["user_priority"] == 4

    cleared = client.put("/api/template-priorities", json={"keyword_name": "Scene", "priority": None})
    assert cleared.status_code == 200
    assert cleared.json == {"keyword_name": "Scene", "user_priority": None}
    assert create_app(database).test_client().get(query).json["groups"][0]["user_priority"] is None


def test_template_inventory_api_excludes_popliqo_by_default_and_supports_show_all(tmp_path):
    target = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://target.test/template/end-of-watch</loc><lastmod>2026-11-03</lastmod></url></urlset>'
    reference = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://popliqo.com/template/end-of-watch-ai</loc></url></urlset>'
    app = create_app(tmp_path / "monitor.db", fetch=lambda url: reference if "popliqo.com" in url else target)
    monitor = app.config["MONITOR"]
    crawl = monitor.crawl()
    monitor.import_template_inventory([dict(site_id=crawl["site_id"], kind="template", slug="end-of-watch",
        keyword_name="End of Watch", confidence="direct", urls=["https://target.test/template/end-of-watch"])])
    monitor.refresh_popliqo_reference()
    keyword_research.create_social_pending(tmp_path / 'monitor.db', 'End of Watch')
    client = app.test_client()

    hidden = client.get("/api/template-inventory?start=2026-11-02T00:00:00Z&end=2026-11-04T00:00:00Z")
    assert hidden.status_code == 200
    assert hidden.json["groups"] == []
    assert hidden.json["excluded_group_count"] == 1
    shown = client.get("/api/template-inventory?start=2026-11-02T00:00:00Z&end=2026-11-04T00:00:00Z&include_popliqo=1")
    assert [group["keyword_name"] for group in shown.json["groups"]] == ["End of Watch"]
    query = '?start=2026-11-02T00:00:00Z&end=2026-11-04T00:00:00Z&time_basis=earliest&include_popliqo='
    assert client.get('/api/keyword-research' + query + '0').json == []
    assert [row['keyword_name'] for row in client.get('/api/keyword-research' + query + '1').json] == ['End of Watch']
    assert client.get("/api/template-inventory?include_popliqo=maybe").status_code == 400
    assert 'id="inventory-include-popliqo"' in client.get("/template-updates").text


def test_web_keyword_merge_can_be_saved_listed_and_undone(tmp_path):
    sitemap = '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/template/alpha</loc><lastmod>2026-11-02</lastmod></url>
      <url><loc>https://example.com/template/beta</loc><lastmod>2026-11-02</lastmod></url>
    </urlset>'''
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: sitemap)
    monitor = app.config["MONITOR"]
    crawl = monitor.crawl()
    monitor.import_template_inventory([dict(site_id=crawl["site_id"], kind="template",
        slug=name.lower(), keyword_name=name, confidence="direct",
        urls=[f"https://example.com/template/{name.lower()}"]) for name in ("Alpha", "Beta")])
    client = app.test_client()
    assert {"Alpha", "Beta"} <= set(client.get("/api/keyword-names").json)
    assert 'id="keyword-merge-form"' in client.get("/template-updates").text
    saved = client.post("/api/keyword-merges", json={"target_name": "Alpha", "source_names": ["Beta"]})
    assert saved.status_code == 201
    keyword_research.create_social_pending(tmp_path / 'monitor.db', 'Beta')
    rows = client.get('/api/keyword-research?start=2026-11-01T00:00:00Z&end=2026-11-03T00:00:00Z&time_basis=earliest&include_popliqo=1').json
    assert [row['keyword_name'] for row in rows] == ['Alpha']
    assert saved.json[0]["target_name"] == "Alpha"
    assert len(client.get("/api/keyword-merges").json) == 1
    assert client.post("/api/keyword-merges", json={"target_name": "Alpha", "source_names": ["Unknown"]}).status_code == 400
    assert client.delete("/api/keyword-merges", json={"source_name": "Beta"}).status_code == 200
    assert client.get("/api/keyword-merges").json == []


def test_web_merge_accepts_display_name_restored_from_url_preposition(tmp_path):
    sitemap = '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/template/end-of-watch</loc><lastmod>2026-11-02</lastmod></url>
      <url><loc>https://example.com/template/end-of-watch-locker-scene-ai</loc><lastmod>2026-11-02</lastmod></url>
    </urlset>'''
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: sitemap)
    monitor = app.config["MONITOR"]
    crawl = monitor.crawl()
    monitor.import_template_inventory([
        dict(site_id=crawl["site_id"], kind="template", slug="end-of-watch",
             keyword_name="End of Watch", confidence="direct",
             urls=["https://example.com/template/end-of-watch"]),
        dict(site_id=crawl["site_id"], kind="template", slug="end-of-watch-locker-scene-ai",
             keyword_name="End Watch Locker Scene", confidence="direct",
             urls=["https://example.com/template/end-of-watch-locker-scene-ai"]),
    ])
    client = app.test_client()
    assert "End of Watch Locker Scene" in client.get("/api/keyword-names").json
    response = client.post("/api/keyword-merges", json={
        "target_name": "End of Watch", "source_names": ["End of Watch Locker Scene"]})
    assert response.status_code == 201
    groups = client.get("/api/template-inventory?start=2026-11-01T00:00:00Z&end=2026-11-04T00:00:00Z").json["groups"]
    assert [(group["keyword_name"], group["template_count"]) for group in groups] == [("End of Watch", 2)]


def test_template_result_pages_have_separate_routes_and_navigation(tmp_path):
    client = create_app(tmp_path / "monitor.db").test_client()
    home = client.get("/")
    updates = client.get("/template-updates")
    reports = client.get("/template-reports")

    assert home.status_code == updates.status_code == reports.status_code == 200
    assert 'href="/template-updates"' in home.text
    assert 'href="/template-reports"' in home.text
    assert 'id="inventory-rows"' not in home.text
    assert 'id="template-report-list"' not in home.text
    assert 'id="inventory-rows"' in updates.text
    assert 'id="template-report-list"' not in updates.text
    assert 'template-updates.js' in updates.text
    assert 'id="template-report-list"' in reports.text
    assert 'id="inventory-rows"' not in reports.text
    assert 'template-reports.js' in reports.text
    assert 'href="/"' in updates.text and 'href="/"' in reports.text


def test_template_update_link_button_opens_and_closes_a_dialog(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable for the browser interaction test")
    page = create_app(tmp_path / "monitor.db").test_client().get("/template-updates").text
    assert 'id="inventory-link-dialog"' in page
    script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const elements = new Map();
function element() {
  return { textContent: '', innerHTML: '', value: '', open: false, listeners: {},
    addEventListener(name, fn) { this.listeners[name] = fn; },
    showModal() { this.open = true; }, close() { this.open = false; } };
}
const document = { querySelector(selector) {
  if (!elements.has(selector)) elements.set(selector, element());
  return elements.get(selector);
} };
const result = { window_start: '2026-11-01T00:00:00Z', window_end: '2026-11-03T00:00:00Z',
  template_count: 1, link_count: 2, missing_time_link_count: 0, groups: [{
    keyword_name: '<Test Trend>', template_count: 1, site_count: 1,
    latest_lastmod: '2026-11-02T00:00:00Z', links: [
      { site_name: 'Site A', url: 'https://site.test/template/a', lastmod: '2026-11-02T00:00:00Z', confidence: 'direct' },
      { site_name: 'Site A', url: 'https://site.test/template/b', lastmod: '2026-11-02T01:00:00Z', confidence: 'review' }
    ] }] };
const context = vm.createContext({ document, Date, Intl, URLSearchParams, console, window: {addEventListener() {}},
  fetch: async () => ({ ok: true, json: async () => result }) });
vm.runInContext(fs.readFileSync('sitemap_monitor/static/shared-filters.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('sitemap_monitor/static/template-updates.js', 'utf8'), context);
(async () => {
  await new Promise(resolve => setTimeout(resolve, 0));
  assert(elements.get('#inventory-rows').innerHTML.includes('查看 2 条链接'));
  const target = { closest: selector => selector === '[data-group-index]' ? { dataset: { groupIndex: '0' } } : null };
  elements.get('#inventory-rows').listeners.click({ target });
  const dialog = elements.get('#inventory-link-dialog');
  assert(dialog.open);
  assert.equal(elements.get('#inventory-link-title').textContent, '<Test Trend> · 2 条链接');
  const html = elements.get('#inventory-link-list').innerHTML;
  assert(html.includes('Site A') && html.includes('https://site.test/template/a'));
  assert(html.includes('2026-11-02T01:00:00Z') && html.includes('待核验'));
  assert(!html.includes('<Test Trend>'));
  elements.get('#inventory-link-close').listeners.click();
  assert(!dialog.open);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    project = Path(__file__).resolve().parents[1]
    result = subprocess.run(["node", "-e", script], cwd=project, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_template_priority_ui_saves_value_and_sorts_only_when_selected(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable for the browser interaction test")
    page = create_app(tmp_path / "monitor.db").test_client().get("/template-updates").text
    assert 'id="inventory-sort"' in page
    assert 'id="inventory-priority-status"' in page
    script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const elements = new Map();
function element() {
  return { textContent: '', innerHTML: '', value: '', checked: false, open: false, listeners: {},
    addEventListener(name, fn) { this.listeners[name] = fn; }, close() {} };
}
const document = { querySelector(selector) {
  if (!elements.has(selector)) elements.set(selector, element());
  return elements.get(selector);
} };
const groups = [
  { keyword_name: 'Many', site_count: 2, template_count: 2, earliest_lastmod: '2026-11-02', latest_lastmod: '2026-11-02', user_priority: null, links: [] },
  { keyword_name: 'Top', site_count: 1, template_count: 1, earliest_lastmod: '2026-11-02', latest_lastmod: '2026-11-02', user_priority: null, links: [] },
];
const writes = [];
const fetch = async (url, options) => {
  if (url.startsWith('/api/template-inventory')) return { ok: true, json: async () => ({
    window_start: '2026-11-01T00:00:00Z', window_end: '2026-11-04T00:00:00Z',
    time_basis: 'earliest', template_count: 3, link_count: 0, missing_time_link_count: 0,
    groups: groups.map(group => ({ ...group })) }) };
  if (url === '/api/template-priorities') {
    const body = JSON.parse(options.body);
    writes.push(body);
    groups.find(group => group.keyword_name === body.keyword_name).user_priority = body.priority;
    return { ok: true, json: async () => ({ keyword_name: body.keyword_name, user_priority: body.priority }) };
  }
  return { ok: true, json: async () => [] };
};
const context = vm.createContext({ document, Date, Intl, URLSearchParams, console, fetch, window: {addEventListener() {}} });
vm.runInContext(fs.readFileSync('sitemap_monitor/static/shared-filters.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('sitemap_monitor/static/template-updates.js', 'utf8'), context);
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
(async () => {
  await tick();
  const rows = elements.get('#inventory-rows');
  assert(rows.innerHTML.indexOf('Many') < rows.innerHTML.indexOf('Top'));
  assert(rows.innerHTML.includes('data-priority-index="1"'));
  const select = { value: '1', disabled: false, dataset: { priorityIndex: '1' },
    closest(selector) { return selector === '[data-priority-index]' ? this : null; } };
  await rows.listeners.change({ target: select });
  assert.deepEqual(writes, [{ keyword_name: 'Top', priority: 1 }]);
  assert(rows.innerHTML.indexOf('Many') < rows.innerHTML.indexOf('Top'));
  elements.get('#inventory-sort').value = 'priority';
  await elements.get('#inventory-sort').listeners.change();
  assert(rows.innerHTML.indexOf('Top') < rows.innerHTML.indexOf('Many'));
  assert(elements.get('#inventory-priority-status').textContent.includes('Top'));
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    project = Path(__file__).resolve().parents[1]
    result = subprocess.run(["node", "-e", script], cwd=project, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_template_report_browser_loads_newest_and_latest_selection_wins_independently():
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable for the browser-script race test")
    script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const elements = new Map();
function element() {
  return { textContent: '', innerHTML: '', value: '', href: '', disabled: false,
    listeners: {}, classList: { add() {}, remove() {}, toggle() {} },
    addEventListener(name, fn) { this.listeners[name] = fn; },
    removeAttribute() {}, querySelectorAll() { return []; } };
}
const document = { querySelector(selector) {
  if (!elements.has(selector)) elements.set(selector, element());
  return elements.get(selector);
} };
const pending = new Map();
const requests = [];
const summary = id => ({ id, created_at: '2026-11-03T00:00:00Z',
  window_start: '2026-10-31T00:00:00Z', window_end: '2026-11-03T00:00:00Z',
  summary: `Report ${id}`, item_count: 1, refresh_summary: [{ site_id: 1, status: 'skipped' }] });
const report = id => ({ ...summary(id), keyword_groups: [{ keyword_name: 'End of Watch',
  template_count: 1, site_count: 1, latest_lastmod: '2026-11-02T12:00:00Z', positions: [1] }],
  items: [{ position: 1, keyword_name: 'End of Watch', display_url: `https://site.test/template/${id}`,
  normalized_url: `https://site.test/template/${id}`, duplicate_site_count: 2,
  latest_lastmod: '2026-11-02T12:00:00Z', label_reused: true, analysis_note: '<script>unsafe</script>',
  sources: [{ site_id: 1, site_name: '<Site>', url: 'javascript:alert(1)',
    lastmod: '2026-11-02T12:00:00Z', captured_at: '2026-11-03T00:00:00Z', crawl_id: 8 }] }] });
const context = vm.createContext({ document, window: { confirm: () => true },
  navigator: { clipboard: { writeText: async () => {} } }, setTimeout, Intl, Date, console,
  fetch(url, options) {
    requests.push([url, options?.method || 'GET']);
    if (url === '/api/sites') return Promise.resolve({ ok: true, json: async () => [] });
    if (url === '/api/template-reports') return Promise.resolve({ ok: true, json: async () => [summary(3), summary(2), summary(1)] });
    return new Promise(resolve => pending.set(url, (payload, ok = true) => resolve({ ok, status: 500, json: async () => payload })));
  }
});
vm.runInContext(fs.readFileSync('sitemap_monitor/static/template-reports.js', 'utf8'), context);
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const select = id => elements.get('#template-report-list').listeners.click({
  target: { closest: () => ({ dataset: { reportId: String(id) } }) }
});
(async () => {
  await tick();
  assert(pending.has('/api/template-reports/3'), 'Initial load must select the newest report');
  pending.get('/api/template-reports/3')(report(3));
  await tick();
  assert(elements.get('#template-report-rows').innerHTML.includes('https://site.test/template/3'));
  assert(elements.get('#template-report-list').innerHTML.includes('已跳过'));
  assert(elements.get('#template-report-list').innerHTML.includes('1 个模板'));
  select(1);
  select(2);
  pending.get('/api/template-reports/2')(report(2));
  await tick();
  pending.get('/api/template-reports/1')(report(1));
  await tick();
  const html = elements.get('#template-report-rows').innerHTML;
  assert(html.includes('End of Watch') && html.includes('1 个站点'));
  assert(html.includes('https://site.test/template/2'));
  assert(!html.includes('https://site.test/template/1'));
  assert(html.includes('<details>') && html.includes('2026-11-02T12:00:00Z'));
  assert(html.includes('&lt;Site&gt;') && html.includes('&lt;script&gt;'));
  assert(!html.includes('href="javascript:'));
  assert(html.includes('2') && html.includes('已复用'));
  select(1);
  select(2);
  pending.get('/api/template-reports/2')(report(2));
  await tick();
  pending.get('/api/template-reports/1')({ error: 'STALE ERROR' }, false);
  await tick();
  assert(!elements.get('#template-report-caption').textContent.includes('STALE ERROR'));
  select(3);
  pending.get('/api/template-reports/3')({ error: 'REPORT ERROR' }, false);
  await tick();
  assert(elements.get('#template-report-caption').textContent.includes('REPORT ERROR'));
  assert(!elements.get('#template-report-rows').innerHTML.includes('https://site.test/template/2'));
  assert(requests.every(([, method]) => method === 'GET'), 'Report browsing must never write or refresh');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    project = Path(__file__).resolve().parents[1]
    result = subprocess.run(["node", "-e", script], cwd=project, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_crawl_api_returns_baseline_summary_and_history(tmp_path):
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    client = app.test_client()

    response = client.post("/api/crawls")
    history = client.get("/api/crawls")

    assert response.status_code == 201
    assert response.json["is_baseline"] is True
    assert response.json["new_urls"] == 0
    assert history.status_code == 200
    assert history.json[0]["status"] == "success"


def test_baseline_detail_and_csv_expose_seen_urls_without_counting_new_urls(tmp_path):
    client = create_app(tmp_path / "monitor.db", fetch=lambda _: SITEMAP).test_client()

    baseline = client.post("/api/crawls").json
    detail = client.get(f"/api/crawls/{baseline['id']}")
    export = client.get(f"/api/crawls/{baseline['id']}/export.csv")

    assert baseline["is_baseline"] is True
    assert baseline["new_urls"] == 0
    assert [item["url"] for item in detail.json["new_url_details"]] == ["https://genematic.ai/"]
    assert "https://genematic.ai/" in export.text


def test_index_includes_new_url_search_and_group_filter_controls(tmp_path):
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)

    response = app.test_client().get("/")

    page = response.get_data(as_text=True)
    assert 'id="url-filter"' in page
    assert 'id="group-filter"' in page
    assert 'id="filter-summary"' in page


def test_baseline_url_inventory_has_its_own_result_caption_in_the_browser_script():
    script = (Path(__file__).resolve().parents[1] / "sitemap_monitor" / "static" / "app.js").read_text(encoding="utf-8")

    assert "基线包含" in script


def test_index_includes_site_management_and_crawl_all_controls(tmp_path):
    page = create_app(tmp_path / "monitor.db").test_client().get("/").get_data(as_text=True)
    assert 'id="site-form"' in page
    assert 'id="site-name"' in page
    assert 'id="site-sitemap-url"' in page
    assert 'id="crawl-all-button"' in page
    assert 'id="site-cards"' in page


def test_site_card_drag_starts_from_the_handle_without_cancelling_the_card_event():
    script = (Path(__file__).resolve().parents[1] / "sitemap_monitor" / "static" / "app.js").read_text(encoding="utf-8")

    assert "persistSiteOrder" in script
    assert "dragstart" in script
    assert "event.target.closest('[data-drag-handle]')" not in script


def test_latest_history_selection_wins_when_detail_responses_arrive_out_of_order():
    if shutil.which("node") is None:
        pytest.skip("Node.js is unavailable for the browser-script race test")
    script = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const elements = new Map();
function element() {
  return {
    textContent: '', innerHTML: '', value: '', href: '', disabled: false,
    classList: { add() {}, remove() {}, toggle() {} },
    addEventListener() {}, removeAttribute() {}, querySelectorAll() { return []; }
  };
}
const document = { querySelector(selector) {
  if (!elements.has(selector)) elements.set(selector, element());
  return elements.get(selector);
} };
const pending = new Map();
const context = vm.createContext({ document, window: { confirm: () => true },
  navigator: { clipboard: { writeText: async () => {} } },
  setTimeout, Intl, Date, console,
  fetch(url) {
    if (url === '/api/sites') return Promise.resolve({ ok: true, json: async () => [{ id: 1, name: 'Site', sitemap_url: 'https://site.test/sitemap.xml', enabled: true }] });
    if (url === '/api/sites/1/crawls') return Promise.resolve({ ok: true, json: async () => [] });
    const id = Number(url.split('/').at(-1));
    return new Promise(resolve => pending.set(id, payload => resolve({ ok: true, json: async () => payload })));
  }
});
vm.runInContext(fs.readFileSync('sitemap_monitor/static/app.js', 'utf8'), context);
const selectCrawl = vm.runInContext('selectCrawl', context);
const details = (id, url) => ({ id, site_id: 1, status: 'success', total_urls: 2, new_urls: 1,
  finished_at: '2026-09-23T09:00:00', new_url_details: [{ url, path_group: 'news', lastmod: '', changefreq: '', priority: '' }] });
(async () => {
  await new Promise(resolve => setTimeout(resolve, 0));
  const older = selectCrawl(1, 1);
  const newer = selectCrawl(2, 1);
  pending.get(2)(details(2, 'https://site.test/newer'));
  await newer;
  pending.get(1)(details(1, 'https://site.test/older'));
  await older;
  assert.equal(vm.runInContext('selectedCrawlId', context), 2);
  assert.equal(vm.runInContext('currentDetails[0].url', context), 'https://site.test/newer');
  assert.equal(elements.get('#export-link').href, '/api/sites/1/crawls/2/export.csv');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    project = Path(__file__).resolve().parents[1]
    result = subprocess.run(["node", "-e", script], cwd=project, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_crawl_detail_and_csv_export_include_new_url_fields(tmp_path):
    payloads = iter(
        [
            SITEMAP,
            SITEMAP.replace(
                "</urlset>",
                "<url><loc>https://genematic.ai/feed/fresh</loc><lastmod>2026-09-18</lastmod><changefreq>daily</changefreq><priority>0.5</priority></url></urlset>",
            ),
        ]
    )
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: next(payloads))
    client = app.test_client()
    client.post("/api/crawls")
    crawl = client.post("/api/crawls").json

    detail = client.get(f"/api/crawls/{crawl['id']}")
    export = client.get(f"/api/crawls/{crawl['id']}/export.csv")

    assert detail.status_code == 200
    assert detail.json["new_urls"] == 1
    assert detail.json["new_url_details"][0]["path_group"] == "feed"
    assert export.status_code == 200
    assert "URL,Path group,Last modified,Change frequency,Priority" in export.text
    assert "https://genematic.ai/feed/fresh" in export.text


def test_site_crud_and_partial_update(tmp_path):
    client = create_app(tmp_path / "monitor.db", fetch=lambda _: SITEMAP).test_client()

    created = client.post("/api/sites", json={"name": "Example", "sitemap_url": "https://example.com/sitemap.xml"})
    assert created.status_code == 201
    site = created.json
    assert site["name"] == "Example"
    assert site["enabled"] is True
    assert any(item["id"] == site["id"] for item in client.get("/api/sites").json)

    updated = client.patch(f"/api/sites/{site['id']}", json={"enabled": False, "name": "Example 2"})
    assert updated.status_code == 200
    assert updated.json["name"] == "Example 2"
    assert updated.json["sitemap_url"] == "https://example.com/sitemap.xml"
    assert updated.json["enabled"] is False

    assert client.delete(f"/api/sites/{site['id']}").status_code == 204
    assert all(item["id"] != site["id"] for item in client.get("/api/sites").json)
    assert client.patch(f"/api/sites/{site['id']}", json={"name": "Gone"}).status_code == 404
    assert client.delete(f"/api/sites/{site['id']}").status_code == 404


def test_site_order_api_persists_an_exact_manual_card_order(tmp_path):
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    client = app.test_client()
    alpha = client.post("/api/sites", json={"name": "Alpha", "sitemap_url": "https://alpha.example/sitemap.xml"}).json
    beta = client.post("/api/sites", json={"name": "Beta", "sitemap_url": "https://beta.example/sitemap.xml"}).json
    current_ids = [site["id"] for site in client.get("/api/sites").json]
    requested_order = [beta["id"], current_ids[0], alpha["id"]]

    response = client.patch("/api/sites/order", json={"site_ids": requested_order})

    assert response.status_code == 200
    assert [site["id"] for site in response.json] == requested_order
    assert [site["id"] for site in client.get("/api/sites").json] == requested_order


@pytest.mark.parametrize("payload", [
    {"name": "", "sitemap_url": "https://example.com/sitemap.xml"},
    {"name": "   ", "sitemap_url": "https://example.com/sitemap.xml"},
    {"name": "Example", "sitemap_url": "relative.xml"},
    {"name": "Example", "sitemap_url": "ftp://example.com/sitemap.xml"},
    {"name": "Example", "sitemap_url": "https:///sitemap.xml"},
    {"name": "Example", "sitemap_url": "https://example.com:bad/sitemap.xml"},
    {"name": "Example", "sitemap_url": "https://example.com:70000/sitemap.xml"},
])
def test_site_creation_rejects_invalid_name_or_sitemap_url(tmp_path, payload):
    client = create_app(tmp_path / "monitor.db").test_client()
    response = client.post("/api/sites", json=payload)
    assert response.status_code == 400
    assert isinstance(response.json["error"], str)


def test_site_update_rejects_invalid_fields_and_non_json(tmp_path):
    client = create_app(tmp_path / "monitor.db").test_client()
    site = client.post("/api/sites", json={"name": "Example", "sitemap_url": "https://example.com/sitemap.xml"}).json
    site_url = f"/api/sites/{site['id']}"

    for payload in ({"name": " "}, {"sitemap_url": "/sitemap.xml"}, {"enabled": "false"}):
        response = client.patch(site_url, json=payload)
        assert response.status_code == 400
        assert isinstance(response.json["error"], str)
    assert client.post("/api/sites", data="broken", content_type="application/json").status_code == 400
    assert client.patch(site_url, data="broken", content_type="application/json").status_code == 400


@pytest.mark.parametrize("url", [
    "https://example.com:bad/sitemap.xml",
    "https://example.com:70000/sitemap.xml",
])
def test_site_update_rejects_invalid_url_port(tmp_path, url):
    client = create_app(tmp_path / "monitor.db").test_client()
    site = client.post("/api/sites", json={"name": "Example", "sitemap_url": "https://example.com/sitemap.xml"}).json

    response = client.patch(f"/api/sites/{site['id']}", json={"sitemap_url": url})

    assert response.status_code == 400
    assert isinstance(response.json["error"], str)
    assert next(item for item in client.get("/api/sites").json if item["id"] == site["id"])["sitemap_url"] == "https://example.com/sitemap.xml"


def test_legacy_aliases_follow_seeded_site_after_rename_and_restart(tmp_path):
    database = tmp_path / "monitor.db"
    requested = []
    def fetch(url):
        requested.append(url)
        return SITEMAP
    client = create_app(database, fetch=fetch).test_client()
    original = next(site for site in client.get("/api/sites").json if site["name"] == "Genematic")
    another = client.post("/api/sites", json={"name": "Another", "sitemap_url": "https://another.example/sitemap.xml"}).json
    first = client.post("/api/crawls").json

    renamed = client.patch(f"/api/sites/{original['id']}", json={"name": "Renamed"})
    assert renamed.status_code == 200
    assert [crawl["id"] for crawl in client.get("/api/crawls").json] == [first["id"]]
    assert client.get(f"/api/crawls/{first['id']}").status_code == 200
    assert client.get(f"/api/crawls/{first['id']}/export.csv").status_code == 200

    restarted = create_app(database, fetch=fetch).test_client()
    sites = restarted.get("/api/sites")
    assert sites.status_code == 200
    assert {site["id"] for site in sites.json} == {original["id"], another["id"]}
    assert {site["name"] for site in sites.json} == {"Renamed", "Another"}
    all_crawls = restarted.post("/api/crawls/all")
    assert all_crawls.status_code == 201
    assert {crawl["site_id"] for crawl in all_crawls.json} == {original["id"], another["id"]}
    assert requested.count("https://genematic.ai/sitemap.xml") == 2
    assert requested.count("https://another.example/sitemap.xml") == 1
    second = restarted.post("/api/crawls")

    assert second.status_code == 201
    assert second.json["site_id"] == original["id"]
    assert [crawl["id"] for crawl in restarted.get("/api/crawls").json] == [second.json["id"], all_crawls.json[0]["id"], first["id"]]
    assert restarted.get(f"/api/crawls/{first['id']}").status_code == 200
    assert restarted.get(f"/api/crawls/{first['id']}/export.csv").status_code == 200


def test_crawl_all_skips_disabled_sites(tmp_path):
    requested = []
    def fetch(url):
        requested.append(url)
        return SITEMAP
    client = create_app(tmp_path / "monitor.db", fetch=fetch).test_client()
    enabled = client.post("/api/sites", json={"name": "Enabled", "sitemap_url": "https://enabled.example/sitemap.xml"}).json
    disabled = client.post("/api/sites", json={"name": "Disabled", "sitemap_url": "https://disabled.example/sitemap.xml"}).json
    client.patch(f"/api/sites/{disabled['id']}", json={"enabled": False})

    response = client.post("/api/crawls/all")

    assert response.status_code == 201
    assert {crawl["site_id"] for crawl in response.json} == {1, enabled["id"]}
    assert "https://disabled.example/sitemap.xml" not in requested


def test_site_crawl_history_detail_and_export_are_isolated(tmp_path):
    def fetch(url):
        if url == "https://example.com/sitemap.xml":
            return SITEMAP.replace("https://genematic.ai/", "https://example.com/")
        return SITEMAP
    client = create_app(tmp_path / "monitor.db", fetch=fetch).test_client()
    other = client.post("/api/sites", json={"name": "Example", "sitemap_url": "https://example.com/sitemap.xml"}).json
    genematic_id = next(site["id"] for site in client.get("/api/sites").json if site["name"] == "Genematic")
    first = client.post(f"/api/sites/{other['id']}/crawls")
    assert first.status_code == 201
    assert first.json["site_id"] == other["id"]
    legacy = client.post("/api/crawls")
    assert legacy.status_code == 201
    assert legacy.json["site_id"] == genematic_id

    history = client.get(f"/api/sites/{other['id']}/crawls")
    assert history.status_code == 200
    assert [crawl["id"] for crawl in history.json] == [first.json["id"]]
    assert client.get(f"/api/sites/{other['id']}/crawls/{first.json['id']}").json["site_id"] == other["id"]
    assert client.get(f"/api/sites/{other['id']}/crawls/{legacy.json['id']}").status_code == 404
    assert client.get(f"/api/sites/{other['id']}/crawls/{legacy.json['id']}/export.csv").status_code == 404
    assert client.get(f"/api/sites/{other['id']}/crawls/{first.json['id']}/export.csv").status_code == 200
    assert client.get(f"/api/sites/{other['id']}/crawls/999999").status_code == 404
    assert client.post("/api/sites/999999/crawls").status_code == 404
    assert client.get("/api/sites/999999/crawls").status_code == 404

    assert [crawl["id"] for crawl in client.get("/api/crawls").json] == [legacy.json["id"]]
    assert client.get(f"/api/crawls/{first.json['id']}").status_code == 404
    assert client.get(f"/api/crawls/{first.json['id']}/export.csv").status_code == 404
    assert client.get(f"/api/crawls/{legacy.json['id']}").status_code == 200
    assert client.get(f"/api/crawls/{legacy.json['id']}/export.csv").status_code == 200


def test_two_sites_expose_separate_histories_and_new_url_details(tmp_path):
    alpha_url = "https://alpha.test/sitemap.xml"
    beta_url = "https://beta.test/sitemap.xml"
    payloads = {
        alpha_url: SITEMAP,
        beta_url: SITEMAP,
    }
    client = create_app(tmp_path / "monitor.db", fetch=payloads.__getitem__).test_client()
    alpha = client.post("/api/sites", json={"name": "Alpha", "sitemap_url": alpha_url}).json
    beta = client.post("/api/sites", json={"name": "Beta", "sitemap_url": beta_url}).json

    alpha_baseline = client.post(f"/api/sites/{alpha['id']}/crawls").json
    beta_baseline = client.post(f"/api/sites/{beta['id']}/crawls").json
    assert alpha_baseline["is_baseline"] is True
    assert beta_baseline["is_baseline"] is True
    assert alpha_baseline["new_urls"] == beta_baseline["new_urls"] == 0

    payloads[alpha_url] = SITEMAP.replace(
        "</urlset>", "<url><loc>https://alpha.test/news/first</loc></url></urlset>"
    )
    payloads[beta_url] = SITEMAP.replace(
        "</urlset>", "<url><loc>https://beta.test/blog/first</loc></url></urlset>"
    )
    alpha_second = client.post(f"/api/sites/{alpha['id']}/crawls").json
    beta_second = client.post(f"/api/sites/{beta['id']}/crawls").json

    alpha_history = client.get(f"/api/sites/{alpha['id']}/crawls").json
    beta_history = client.get(f"/api/sites/{beta['id']}/crawls").json
    assert [item["id"] for item in alpha_history] == [alpha_second["id"], alpha_baseline["id"]]
    assert [item["id"] for item in beta_history] == [beta_second["id"], beta_baseline["id"]]
    assert alpha_second["new_urls"] == beta_second["new_urls"] == 1

    alpha_detail = client.get(f"/api/sites/{alpha['id']}/crawls/{alpha_second['id']}").json
    beta_detail = client.get(f"/api/sites/{beta['id']}/crawls/{beta_second['id']}").json
    assert [item["url"] for item in alpha_detail["new_url_details"]] == ["https://alpha.test/news/first"]
    assert [item["url"] for item in beta_detail["new_url_details"]] == ["https://beta.test/blog/first"]
    assert client.get(f"/api/sites/{alpha['id']}/crawls/{beta_second['id']}").status_code == 404
    assert client.get(f"/api/sites/{beta['id']}/crawls/{alpha_second['id']}").status_code == 404


def test_empty_site_configuration_survives_app_restart_and_legacy_crawl_can_restore_site(tmp_path):
    database = tmp_path / "monitor.db"
    first = create_app(database, fetch=lambda _: SITEMAP).test_client()
    for site in first.get("/api/sites").json:
        assert first.delete(f"/api/sites/{site['id']}").status_code == 204

    restarted = create_app(database, fetch=lambda _: SITEMAP).test_client()

    assert restarted.get("/api/sites").json == []
    assert restarted.post("/api/crawls/all").json == []
    assert restarted.get("/api/crawls").json == []
    legacy = restarted.post("/api/crawls")
    assert legacy.status_code == 201
    assert legacy.json["status"] == "success"
    assert legacy.json["site_id"] == restarted.get("/api/sites").json[0]["id"]


def test_app_can_start_with_empty_sites_and_no_saved_legacy_identity(tmp_path):
    from sitemap_monitor.service import SitemapMonitor

    database = tmp_path / "monitor.db"
    monitor = SitemapMonitor(database, fetch=lambda _: SITEMAP)
    for site in monitor.list_sites():
        monitor.delete_site(site["id"])

    client = create_app(database, fetch=lambda _: SITEMAP).test_client()

    assert client.get("/api/sites").json == []
    assert client.post("/api/crawls").status_code == 201


def test_inventory_page_uses_import_date_when_lastmod_and_first_seen_are_missing(tmp_path):
    import sqlite3
    url = "https://example.com/template/fallback"
    xml = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{url}</loc></url></urlset>'
    app = create_app(tmp_path / "monitor.db", fetch=lambda _: xml)
    monitor = app.config["MONITOR"]
    crawl = monitor.crawl()
    monitor.import_template_inventory([dict(site_id=crawl["site_id"], kind="template", slug="fallback", keyword_name="Fallback", confidence="direct", urls=[url])])
    with sqlite3.connect(monitor.database_path) as db:
        db.execute("UPDATE seen_urls SET first_appeared_at = NULL WHERE url = ?", (url,))
        db.execute("UPDATE template_inventory_links SET imported_at = ? WHERE url = ?", ("2026-11-03T10:00:00+00:00", url))
    result = app.test_client().get("/api/template-inventory?start=2026-11-03T00:00:00Z&end=2026-11-04T00:00:00Z&include_popliqo=1").json
    link = result["groups"][0]["links"][0]
    assert link["earliest_lastmod"] == "2026-11-03T10:00:00+00:00"
    assert link["time_is_inventory_fallback"] is True
    research = monitor.get_template_inventory(start=datetime(2026,11,3,tzinfo=timezone.utc), end=datetime(2026,11,4,tzinfo=timezone.utc), include_popliqo=True)
    assert research["groups"] == []
    assert "Fallback" in research["unknown_first_time_keywords"]

def test_page_history_groups_snapshots_by_site_and_page(tmp_path):
    current = [SITEMAP]
    app = create_app(tmp_path / 'monitor.db', fetch=lambda _: current[0])
    monitor = app.config['MONITOR']
    first = monitor.crawl()
    current[0] = SITEMAP.replace('2026-09-17', '2026-10-01')
    monitor.crawl()
    other = monitor.create_site('Other', 'https://other.test/sitemap.xml')
    client = app.test_client()
    response = client.get(f'/page-history?site_id={first["site_id"]}')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'https://genematic.ai/' in html
    assert '2026-09-17' in html and '2026-10-01' in html
    assert '抓取时间' in html and 'lastmod' in html
    assert '暂无网页记录' in client.get(f'/page-history?site_id={other["id"]}').get_data(as_text=True)
    assert client.get('/page-history?site_id=999999').status_code == 404
