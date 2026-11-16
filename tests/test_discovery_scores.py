from sitemap_monitor.discovery_scores import calculate, validate_parameters


def test_scoring_and_unknown_history():
    rows = [
        dict(site_id=1, keyword='A', first='2026-01-01T00:00:00+00:00', score=8, verified=True),
        dict(site_id=2, keyword='A', first='2026-01-03T00:00:00+00:00', score=8, verified=True),
        dict(site_id=1, keyword='B', first='2026-01-02T00:00:00+00:00', score=3, verified=True),
        dict(site_id=1, keyword='C', first='2026-01-02T00:00:00+00:00', score=None, verified=True),
        dict(site_id=2, keyword='D', first=None, score=9, verified=False),
    ]
    result = calculate(rows, '2025-12-30T00:00:00+00:00', '2026-01-10T00:00:00+00:00', validate_parameters({}))
    assert result[1]['points'] == 2
    assert abs(result[2]['points'] - (3 - 2 / 6)) < 1e-10
    assert result[1]['pending_score'] == 1
    assert result[2]['pending_review'] == 1


def test_parameters_reject_invalid_thresholds():
    import pytest
    with pytest.raises(ValueError):
        validate_parameters({'low_threshold': 8, 'valid_threshold': 7})


def test_refresh_endpoint_persists_parameters_and_empty_result(tmp_path):
    from sitemap_monitor.web import create_app
    app = create_app(tmp_path / 'scores.db')
    client = app.test_client()
    assert client.get('/api/discovery-scores').json is None
    result = client.post('/api/discovery-scores', json={'parameters': {'window_days': 15}})
    assert result.status_code == 200
    assert result.json['parameters']['window_days'] == 15
    assert client.get('/api/discovery-scores').json == result.json
    assert client.post('/api/discovery-scores', json={'parameters': {'decay_days': 0}}).status_code == 400


def test_comparison_has_own_route_and_metric_selector(tmp_path):
    from sitemap_monitor.web import create_app
    client = create_app(tmp_path / 'chart.db').test_client()
    response = client.get('/site-score-comparison')
    assert response.status_code == 200
    assert 'comparison-metric' in response.text
    assert 'site-score-comparison.js' in response.text
    assert '/site-score-comparison' in client.get('/').text


def test_snapshot_ranking_tracks_enabled_status_without_refresh(tmp_path):
    import json
    from sitemap_monitor.web import create_app
    app = create_app(tmp_path / 'ranking.db')
    monitor = app.config['MONITOR']
    first = monitor.list_sites()[0]['id']
    second = monitor.create_site('Other', 'https://other.test/sitemap.xml')['id']
    client = app.test_client()
    client.get('/api/discovery-scores')
    data = {'sites': {str(first): {'points': 2, 'classified': 1}, str(second): {'points': 4, 'classified': 1}}}
    with monitor._connection() as db:
        db.execute('INSERT INTO discovery_score_snapshot VALUES (1, ?)', (json.dumps(data),))
    assert client.get('/api/discovery-scores').json['sites'][str(first)]['rank'] == 2
    client.patch(f'/api/sites/{second}', json={'enabled': False})
    scores = client.get('/api/discovery-scores').json['sites']
    assert str(second) not in scores
    assert scores[str(first)]['rank'] == 1
    client.patch(f'/api/sites/{second}', json={'enabled': True})
    assert client.get('/api/discovery-scores').json['sites'][str(first)]['rank'] == 2


def test_earlier_unknown_history_blocks_time_reward_and_negative_scores():
    rows = [
        dict(site_id=1, keyword='A', first='2026-01-02T00:00:00+00:00', score=7, verified=True),
        dict(site_id=2, keyword='A', first=None, score=7, verified=False),
        dict(site_id=1, keyword='B', first='2026-01-02T00:00:00+00:00', score=3.9, verified=True),
        dict(site_id=1, keyword='C', first='2026-01-02T00:00:00+00:00', score=4, verified=True),
    ]
    result = calculate(rows, '2026-01-01T00:00:00+00:00', '2026-01-10T00:00:00+00:00', validate_parameters({}))
    assert result[1]['points'] == -1
    assert result[1]['valid'] == 1
    assert result[1]['pending_review'] == 1
    assert result[1]['scored'] == 3
    assert result[1]['details'][0]['points'] is None


def test_popliqo_overlap_is_valid_without_inventing_similarity():
    rows = [dict(site_id=1, keyword='A', first='2026-01-02T00:00:00+00:00', score=None, verified=True, in_popliqo=True),
            dict(site_id=1, keyword='B', first='2026-01-02T00:00:00+00:00', score=2, verified=True, in_popliqo=True)]
    result = calculate(rows, '2026-01-01T00:00:00+00:00', '2026-01-10T00:00:00+00:00', validate_parameters({}))[1]
    assert result['points'] == 6
    assert result['valid'] == 2 and result['low'] == 0
    assert result['classified'] == 2 and result['valid_ratio'] == 1
    assert result['pending_score'] == 0
    assert result['mean'] == 2
    assert result['details'][0]['score'] is None


def test_popliqo_keyword_still_requires_reliable_history():
    rows = [dict(site_id=1, keyword='A', first=None, score=None, verified=False, in_popliqo=True)]
    result = calculate(rows, '2026-01-01T00:00:00+00:00', '2026-01-10T00:00:00+00:00', validate_parameters({}))[1]
    assert result['points'] == 0
    assert result['pending_review'] == 1
    assert result['details'][0]['points'] is None


def test_refresh_matches_confirmed_popliqo_reference(tmp_path):
    from datetime import datetime, timezone
    from sitemap_monitor.web import create_app
    app = create_app(tmp_path / 'data.db')
    monitor = app.config['MONITOR']
    site = monitor.list_sites()[0]['id']
    now = datetime.now(timezone.utc).isoformat()
    url = 'https://example.com/template/alpha'
    with monitor._connection() as db:
        crawl = db.execute("INSERT INTO crawls(site_id,started_at,finished_at,status,is_baseline) VALUES(?,?,?,'success',0)", (site, now, now)).lastrowid
        db.execute('INSERT INTO seen_urls(site_id,url,first_seen_crawl_id) VALUES(?,?,?)', (site, url, crawl))
        db.execute("INSERT INTO template_inventory_links(site_id,template_key,kind,slug,keyword_name,confidence,url,normalized_url,crawl_id,imported_at) VALUES(?,?,?,?,?,'direct',?,?,?,?)", (site,'template:alpha','template','alpha','Alpha',url,url,crawl,now))
        db.execute("INSERT INTO url_analysis_tags(normalized_url,label,first_analyzed_at,last_analyzed_at,keyword_name) VALUES(?,'template',?,?,?)", (url,now,now,'Alpha'))
        ref = db.execute("INSERT INTO popliqo_reference_crawls(started_at,finished_at,status) VALUES(?,?,'success')", (now,now)).lastrowid
        db.execute("INSERT INTO popliqo_reference_templates(kind,slug,url,first_seen_crawl_id,discovered_at,last_seen_crawl_id,status,label,keyword_name) VALUES('template','alpha','https://popliqo.com/template/alpha',?,?,?,'analyzed','template','Alpha')", (ref,now,ref))
    result = app.test_client().post('/api/discovery-scores', json={}).json['sites'][str(site)]
    assert result['points'] == 3
    assert result['details'][0]['in_popliqo'] is True
    assert result['details'][0]['score'] is None
