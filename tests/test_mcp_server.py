import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from sitemap_monitor.service import SitemapMonitor


def test_readme_documents_local_mcp_and_secure_tunnel():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert "sitemap_monitor.mcp_server" in readme
    assert "Secure MCP Tunnel" in readme


def test_server_registers_keyword_label_tool(tmp_path):
    from sitemap_monitor.mcp_server import create_mcp_server

    server = create_mcp_server(tmp_path / "monitor.db")
    tools = asyncio.run(server.list_tools())

    assert server.name == "sitemap-template-monitor"
    assert {tool.name for tool in tools} == {
        "refresh_sites_if_needed", "get_recent_template_candidates",
        "save_template_report", "list_template_reports", "get_template_report",
        "set_report_keyword_names", "get_pending_new_url_analyses",
        "save_new_url_analyses", "review_template_inventory",
        "get_pending_popliqo_analyses", "save_popliqo_analyses",
        "list_scored_keyword_research", "save_scored_keyword_research", "get_keyword_first_appearance_groups",
        "create_keyword_social_research", "complete_keyword_opportunity_analysis", "save_keyword_social_scores", "save_keyword_social_platform_score",
        "start_social_research_job", "list_social_research_jobs", "claim_social_research_item", "start_capture_job", "get_capture_batch_for_analysis", "get_capture_batch_image", "requeue_social_review_items",
        "renew_social_research_item", "finish_social_research_item", "retry_social_research_items", "save_claimed_social_platform_score", "delete_unloaded_social_screenshot",
    }
    assert len(tools) == 30
    schemas = {tool.name: tool.inputSchema for tool in tools}
    assert schemas["refresh_sites_if_needed"]["properties"] == {}
    assert schemas["list_template_reports"]["properties"] == {}
    assert set(schemas["get_recent_template_candidates"]["properties"]) == {"days"}
    assert schemas["get_recent_template_candidates"]["properties"]["days"]["default"] == 3
    assert set(schemas["save_template_report"]["properties"]) == {
        "candidate_batch_id", "summary", "refresh_summary", "labels", "items",
    }
    assert set(schemas["get_template_report"]["properties"]) == {"report_id"}
    assert set(schemas["set_report_keyword_names"]["properties"]) == {"report_id", "labels"}
    assert set(schemas["get_pending_new_url_analyses"]["properties"]) == {"limit"}
    assert set(schemas["save_new_url_analyses"]["properties"]) == {"results"}
    assert set(schemas["review_template_inventory"]["properties"]) == {"results"}
    assert set(schemas["get_pending_popliqo_analyses"]["properties"]) == {"limit"}
    assert set(schemas["save_popliqo_analyses"]["properties"]) == {"results"}
    json.dumps([tool.model_dump(mode="json") for tool in tools], allow_nan=False)


def test_new_link_analysis_tools_persist_results_and_times(tmp_path):
    from sitemap_monitor.mcp_server import create_mcp_server

    base = '''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>https://example.com/</loc></url></urlset>'''
    changed = base.replace('</urlset>',
        '<url><loc>https://example.com/template/new</loc>'
        '<lastmod>2026-11-03</lastmod></url></urlset>')
    responses = iter([base, changed])
    database = tmp_path / "monitor.db"
    monitor = SitemapMonitor(database, fetch=lambda _: next(responses))
    monitor.crawl()
    crawl = monitor.crawl()

    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(database)) as client:
            pending = await call_json(client, "get_pending_new_url_analyses")
            assert len(pending) == 1
            assert pending[0]["discovered_at"] == crawl["finished_at"]
            result = dict(site_id=crawl["site_id"], crawl_id=crawl["id"],
                          url="https://example.com/template/new", label="template",
                          keyword_name="New", analysis_note="Named template")
            saved = await call_json(client, "save_new_url_analyses", {"results": [result]})
            assert saved[0]["analyzed_at"]
            assert saved[0]["sitemap_lastmod"] == "2026-11-03"
            assert await call_json(client, "get_pending_new_url_analyses") == []

    asyncio.run(scenario())


def test_candidate_runs_incrementally_queue_popliqo_and_require_agent_analysis(tmp_path, monkeypatch):
    from sitemap_monitor.mcp_server import create_mcp_server

    versions = [
        ['https://popliqo.com/template/first'],
        ['https://popliqo.com/template/first', 'https://popliqo.com/template/second'],
    ]
    def fetch(_monitor, url):
        links = versions.pop(0) if url == 'https://popliqo.com/sitemap.xml' else []
        return '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(
            f'<url><loc>{link}</loc><lastmod>2026-11-03</lastmod></url>' for link in links
        ) + '</urlset>'
    monkeypatch.setattr(SitemapMonitor, '_fetch_sitemap', fetch)
    database = tmp_path / 'monitor.db'

    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(database)) as client:
            first = await call_json(client, 'get_recent_template_candidates')
            assert first['popliqo_refresh']['new_links'] == 1
            assert first['pending_popliqo_count'] == 1
            pending = await call_json(client, 'get_pending_popliqo_analyses')
            assert [row['slug'] for row in pending] == ['first']
            saved = await call_json(client, 'save_popliqo_analyses', {'results': [{
                'kind': 'template', 'slug': 'first', 'label': 'template',
                'keyword_name': 'First', 'analysis_note': 'Reviewed direct template page',
            }]})
            assert saved[0]['analyzed_at']
            second = await call_json(client, 'get_recent_template_candidates')
            assert second['popliqo_refresh']['new_links'] == 1
            assert [row['slug'] for row in await call_json(client, 'get_pending_popliqo_analyses')] == ['second']
            blocked = await client.call_tool('save_template_report', {
                'candidate_batch_id': second['candidate_batch_id'], 'summary': '',
                'refresh_summary': [], 'labels': [], 'items': [],
            })
            assert blocked.isError is True
            assert 'pending Popliqo links' in blocked.content[0].text

    asyncio.run(scenario())


@pytest.fixture
def configured_monitor(tmp_path, monkeypatch):
    lastmod = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    payload = f'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>https://example.com/templates/shared</loc><lastmod>{lastmod}</lastmod></url>
    </urlset>'''

    def fetch(_monitor, url):
        if url == "https://bad.example/sitemap.xml":
            raise OSError("fixture sitemap unavailable")
        return payload

    # Replace only external fetching; all crawling, storage and validation stay real.
    monkeypatch.setattr(SitemapMonitor, "_fetch_sitemap", fetch)
    database = tmp_path / "monitor.db"
    monitor = SitemapMonitor(database)
    return database, monitor, lastmod


async def call_json(client, name, arguments=None):
    result = await client.call_tool(name, arguments or {})
    assert result.isError is False, result.content
    json.dumps(result.model_dump(mode="json"), allow_nan=False)
    structured = result.structuredContent
    # SDK 1.x sends plain dict returns as JSON text; lists/optional dicts have
    # a structured {"result": ...} envelope. Accept both SDK representations.
    if structured is None:
        assert len(result.content) == 1
        return json.loads(result.content[0].text)
    return structured["result"] if set(structured) == {"result"} else structured


def test_refresh_tool_returns_refreshed_skipped_and_failed_sites(configured_monitor):
    from sitemap_monitor.mcp_server import create_mcp_server

    database, monitor, _ = configured_monitor
    good = monitor.list_sites()[0]
    bad = monitor.create_site("Bad", "https://bad.example/sitemap.xml")
    disabled = monitor.create_site("Disabled", "https://disabled.example/sitemap.xml")
    monitor.update_site(disabled["id"], disabled["name"], disabled["sitemap_url"], False)

    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(database)) as client:
            first = await call_json(client, "refresh_sites_if_needed")
            second = await call_json(client, "refresh_sites_if_needed")
        assert [(row["site_id"], row["status"]) for row in first] == [
            (good["id"], "refreshed"), (bad["id"], "failed"),
        ]
        assert first[0]["crawl_status"] == "success"
        assert first[1]["error_message"] == "fixture sitemap unavailable"
        assert second[0] == {"site_id": good["id"], "status": "skipped"}
        assert second[1]["status"] == "failed"
        assert len(monitor.list_crawls()) == 3

    asyncio.run(scenario())


def test_candidate_tool_returns_distinct_persisted_batch_ids(configured_monitor):
    from sitemap_monitor.mcp_server import create_mcp_server

    database, monitor, lastmod = configured_monitor

    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(str(database))) as client:
            await call_json(client, "refresh_sites_if_needed")
            first = await call_json(client, "get_recent_template_candidates")
            second = await call_json(client, "get_recent_template_candidates", {"days": 1})
        assert isinstance(first["candidate_batch_id"], str)
        assert len(first["candidate_batch_id"]) >= 24
        assert first["candidate_batch_id"] != second["candidate_batch_id"]
        assert first["candidates"] == [{
            "site_id": monitor.list_sites()[0]["id"], "site_name": "Genematic",
            "crawl_id": monitor.list_crawls()[0]["id"],
            "url": "https://example.com/templates/shared",
            "normalized_url": "https://example.com/templates/shared",
            "lastmod": lastmod, "first_appeared_at": lastmod, "path_group": "templates", "label": None,
            "keyword_name": None, "inventory_confidence": None,
        }]
        assert datetime.fromisoformat(first["window_end"]) - datetime.fromisoformat(first["window_start"]) == timedelta(days=3)
        assert datetime.fromisoformat(second["window_end"]) - datetime.fromisoformat(second["window_start"]) == timedelta(days=1)
        with sqlite3.connect(database) as connection:
            assert {row[0] for row in connection.execute("SELECT id FROM mcp_candidate_batches")} == {
                first["candidate_batch_id"], second["candidate_batch_id"],
            }

    asyncio.run(scenario())


@pytest.mark.parametrize("days", [0, 31, True])
def test_candidate_tool_rejects_invalid_days_as_mcp_error(tmp_path, days):
    from sitemap_monitor.mcp_server import create_mcp_server

    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(tmp_path / "monitor.db")) as client:
            result = await client.call_tool("get_recent_template_candidates", {"days": days})
        assert result.isError is True
        assert "days" in result.content[0].text

    asyncio.run(scenario())


def report_arguments(batch):
    candidate = batch["candidates"][0]
    return {
        "candidate_batch_id": batch["candidate_batch_id"], "summary": "Agent selected one template.",
        "refresh_summary": [{"site_id": candidate["site_id"], "status": "refreshed"}],
        "labels": [{"normalized_url": candidate["normalized_url"], "label": "template"}],
        "items": [{
            "position": 1, "normalized_url": candidate["normalized_url"],
            "duplicate_site_count": 1, "latest_lastmod": candidate["lastmod"],
            "analysis_note": "Selected by the Agent.",
            "sources": [{key: candidate[key] for key in
                         ("site_id", "normalized_url", "crawl_id", "url", "lastmod")}],
        }],
    }


@pytest.mark.parametrize("invalid", ["unknown_batch", "wrong_count"])
def test_save_tool_returns_clear_service_error_without_writes(configured_monitor, invalid):
    from sitemap_monitor.mcp_server import create_mcp_server

    database, monitor, _ = configured_monitor

    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(database)) as client:
            await call_json(client, "refresh_sites_if_needed")
            batch = await call_json(client, "get_recent_template_candidates")
            arguments = report_arguments(batch)
            if invalid == "unknown_batch":
                arguments["candidate_batch_id"] = "unknown-batch"
                expected = "Unknown candidate batch."
            else:
                arguments["items"][0]["duplicate_site_count"] = 2
                expected = "duplicate_site_count must equal the number of unique source sites."
            result = await client.call_tool("save_template_report", arguments)
            assert result.isError is True
            assert expected in result.content[0].text
            assert await call_json(client, "list_template_reports") == []
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT COUNT(*) FROM url_analysis_tags").fetchone()[0] == 0
        assert monitor.list_template_reports() == []

    asyncio.run(scenario())


def test_report_tools_round_trip_persisted_detail_and_missing_report(configured_monitor):
    from sitemap_monitor.mcp_server import create_mcp_server

    database, monitor, lastmod = configured_monitor

    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(database)) as client:
            assert await call_json(client, "list_template_reports") == []
            await call_json(client, "refresh_sites_if_needed")
            batch = await call_json(client, "get_recent_template_candidates")
            saved = await call_json(client, "save_template_report", report_arguments(batch))
        async with create_connected_server_and_client_session(create_mcp_server(database)) as client:
            detail = await call_json(client, "get_template_report", {"report_id": saved["id"]})
            listing = await call_json(client, "list_template_reports")
            missing = await call_json(client, "get_template_report", {"report_id": 999999})
        assert detail == saved
        assert missing is None
        assert listing == [{key: value for key, value in saved.items() if key not in ("items", "keyword_groups")}]
        assert saved["candidate_batch_id"] == batch["candidate_batch_id"]
        assert saved["summary"] == "Agent selected one template."
        assert saved["item_count"] == 1
        item = saved["items"][0]
        assert item["position"] == 1
        assert item["normalized_url"] == "https://example.com/templates/shared"
        assert item["duplicate_site_count"] == 1
        assert item["latest_lastmod"] == lastmod
        assert item["analysis_note"] == "Selected by the Agent."
        assert item["label_reused"] is False
        assert item["sources"][0]["site_name"] == "Genematic"
        assert item["sources"][0]["lastmod"] == lastmod
        assert monitor.get_template_report(saved["id"]) == saved

    asyncio.run(scenario())


@pytest.mark.parametrize("database_option", [None, "custom/monitor.db"])
def test_main_selects_database_and_starts_only_stdio(tmp_path, monkeypatch, database_option):
    from mcp.server.fastmcp import FastMCP
    from sitemap_monitor.mcp_server import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["sitemap-monitor"] + (
        ["--database", database_option] if database_option is not None else []
    ))
    transports = []
    monkeypatch.setattr(FastMCP, "run", lambda self, **kwargs: transports.append(kwargs))

    main()

    assert transports == [{"transport": "stdio"}]
    assert (tmp_path / (database_option or "data/monitor.db")).is_file()


def test_social_job_freezes_scope_and_excludes_popliqo_by_default(tmp_path):
    from sitemap_monitor.keyword_research import create_social_pending
    from sitemap_monitor.mcp_server import create_mcp_server
    from sitemap_monitor.service import SitemapMonitor
    database=tmp_path/'monitor.db'
    sitemap='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://popliqo.com/template/flamingo-float-ai-video</loc></url></urlset>'
    monitor=SitemapMonitor(database,fetch=lambda _:sitemap)
    monitor.refresh_popliqo_reference()
    create_social_pending(database,'Flamingo Float')
    create_social_pending(database,'New Scene')
    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(database)) as client:
            job=await call_json(client,'start_social_research_job')
            assert job['total']==1 and job['items'][0]['keyword_name']=='New Scene'
            item=await call_json(client,'claim_social_research_item',{'job_id':job['id']})
            assert item['keyword_name']=='New Scene'
            done=await call_json(client,'finish_social_research_item',{'job_id':job['id'],'research_id':item['research_id'],'token':item['token'],'status':'needs_review','detail':'insufficient covers'})
            assert done['counts']['needs_review']==1
    asyncio.run(scenario())


def test_capture_batch_mcp_returns_only_selected_keywords_and_image(tmp_path):
    import json
    from sitemap_monitor import capture_jobs, keyword_research, social_research
    from sitemap_monitor.mcp_server import create_mcp_server
    from mcp.shared.memory import create_connected_server_and_client_session
    db = tmp_path / 'test.db'
    first = keyword_research.create_social_pending(db, 'Selected')
    other = keyword_research.create_social_pending(db, 'Excluded')
    job = capture_jobs.create(db, [first])
    folder = tmp_path / 'social-screenshots'; folder.mkdir()
    (folder / 'test.png').write_bytes(b'fake image')
    social_research.record_capture(db, first, 'instagram', 'Selected', 'test.png', 'captured')
    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(db)) as client:
            result = await client.call_tool('get_capture_batch_for_analysis', {})
            payload = result.structuredContent or json.loads(result.content[0].text)
            assert [item['research_id'] for item in payload['items']] == [first]
            image = await client.call_tool('get_capture_batch_image', {'job_id':job['id'], 'research_id':first, 'platform':'instagram'})
            assert image.content[0].type == 'image'
            invalid = await client.call_tool('get_capture_batch_image', {'job_id':job['id'], 'research_id':other, 'platform':'instagram'})
            assert invalid.isError
    asyncio.run(scenario())


def test_agent_deletes_only_over_90_percent_unloaded_screenshot(tmp_path):
    from sitemap_monitor import keyword_research, social_research
    from sitemap_monitor.mcp_server import create_mcp_server
    from mcp.shared.memory import create_connected_server_and_client_session
    db = tmp_path / 'test.db'
    rid = keyword_research.create_social_pending(db, 'Example')
    folder = tmp_path / 'social-screenshots'; folder.mkdir()
    shot = folder / 'test.png'; shot.write_bytes(b'fake image')
    social_research.record_capture(db, rid, 'instagram', 'Example', shot.name, 'captured')
    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(db)) as client:
            args = {'research_id': rid, 'platform': 'instagram', 'screenshot': shot.name, 'total_cards': 10, 'unloaded_cards': 9}
            assert (await client.call_tool('delete_unloaded_social_screenshot', args)).isError
            assert shot.exists()
            args.update(total_cards=0, unloaded_cards=0)
            assert (await client.call_tool('delete_unloaded_social_screenshot', args)).isError
            assert shot.exists()
            args.update(total_cards=12, unloaded_cards=11)
            assert not (await client.call_tool('delete_unloaded_social_screenshot', args)).isError
            assert not shot.exists()
    asyncio.run(scenario())


def test_start_capture_job_uses_selected_ids_and_blocks_duplicates(tmp_path, monkeypatch):
    from sitemap_monitor import capture_jobs, keyword_research
    from sitemap_monitor.mcp_server import create_mcp_server
    db = tmp_path / 'test.db'
    selected = keyword_research.create_social_pending(db, 'Selected')
    keyword_research.create_social_pending(db, 'Excluded')
    launched = []
    monkeypatch.setattr(capture_jobs, 'launch', lambda path, job: launched.append(job))
    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(db)) as client:
            job = await call_json(client, 'start_capture_job', {'ids': [selected]})
            assert json.loads(job['items']) == [[selected, 'Selected']]
            assert launched == [job['id']]
            duplicate = await client.call_tool('start_capture_job', {'ids': [selected]})
            assert duplicate.isError
            assert len(launched) == 1
    asyncio.run(scenario())


def test_capture_uses_server_saved_filters(tmp_path, monkeypatch):
    from sitemap_monitor import capture_jobs, keyword_research
    from sitemap_monitor.mcp_server import create_mcp_server
    from sitemap_monitor.web import create_app
    db = tmp_path / 'test.db'
    app = create_app(db)
    selected = keyword_research.create_social_pending(db, 'Selected')
    keyword_research.create_social_pending(db, 'Excluded')
    monitor = app.config['MONITOR']
    monkeypatch.setattr(SitemapMonitor, 'get_template_inventory', lambda self, **kwargs: {'groups': [{'keyword_name': 'Selected'}]})
    launched = []
    monkeypatch.setattr(capture_jobs, 'launch', lambda path, job: launched.append(job))
    filters = {'start': '2026-11-01T00:00:00Z', 'end': '2026-11-03T00:00:00Z', 'time_basis': 'earliest', 'include_popliqo': False, 'status': 'active'}
    assert app.test_client().put('/api/shared-filters', json=filters).status_code == 200
    async def scenario():
        async with create_connected_server_and_client_session(create_mcp_server(db)) as client:
            job = await call_json(client, 'start_capture_job')
            assert json.loads(job['items']) == [[selected, 'Selected']]
            assert launched == [job['id']]
    asyncio.run(scenario())


def test_saved_filter_capture_matches_web_and_inactive_does_not_start(tmp_path, monkeypatch):
    from sitemap_monitor import capture_jobs, keyword_research
    from sitemap_monitor.web import create_app
    db = tmp_path / 'test.db'
    app = create_app(db)
    selected = keyword_research.create_social_pending(db, 'Selected')
    keyword_research.create_social_pending(db, 'Excluded')
    monkeypatch.setattr(SitemapMonitor, 'get_template_inventory', lambda self, **kwargs: {'groups': [{'keyword_name': 'Selected'}]})
    launched = []
    monkeypatch.setattr(capture_jobs, 'launch', lambda path, job: launched.append(job))
    client = app.test_client()
    filters = {'start':'2026-11-01T00:00:00Z', 'end':'2026-11-03T00:00:00Z', 'time_basis':'earliest', 'include_popliqo':False, 'status':'inactive'}
    assert client.put('/api/shared-filters', json=filters).status_code == 200
    assert client.post('/api/capture-jobs', json={'use_saved_filters':True}).status_code == 409
    assert launched == []
    filters['status'] = 'active'
    assert client.put('/api/shared-filters', json=filters).status_code == 200
    response = client.post('/api/capture-jobs', json={'use_saved_filters':True})
    assert response.status_code == 202
    assert json.loads(response.json['items']) == [[selected, 'Selected']]
    assert launched == [response.json['id']]
    invalid = dict(filters, start='bad')
    assert client.put('/api/shared-filters', json=invalid).status_code == 400
    assert client.get('/api/shared-filters').json == filters
