from sitemap_monitor.web import create_app


def test_complete_opportunity_analysis_preserves_social_scores_and_rejects_overwrite(tmp_path):
    import pytest
    from sitemap_monitor import keyword_research, social_research
    db = tmp_path / 'monitor.db'
    item_id = keyword_research.create_social_pending(db, 'Fish Cutting Meme')
    social_research.record_capture(db, item_id, 'tiktok', 'fish', 'a.png', 'captured')
    social_research.save_platform_score(db, item_id, 'tiktok', {'sample_count': 10, 'matching_count': 5, 'note': 'same scene'})
    scores = {'demand': 20, 'appeal': 15, 'feasibility': None, 'competition': 8, 'timing': 10}
    keyword_research.complete_opportunity_analysis(db, item_id, scores, '依据及待核实内容', ['https://example.com/'])
    item = keyword_research.list_results(db)[0]
    assert item['scores'] == scores and item['opportunity_status'] == 'partial'
    assert social_research.get_results(db, item_id)['platforms']['tiktok']['score'] == 50
    with pytest.raises(ValueError):
        keyword_research.complete_opportunity_analysis(db, item_id, scores, 'overwrite', ['https://example.com/'])
    scores['feasibility'] = 12
    keyword_research.complete_opportunity_analysis(db, item_id, scores, '更新依据', ['https://example.com/'])
    assert keyword_research.list_results(db)[0]['opportunity_status'] == 'complete'


def test_research_marks_popliqo_matches_without_removing_records(tmp_path):
    sitemap = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://popliqo.com/template/flamingo-float-ai-video</loc></url></urlset>'
    app = create_app(tmp_path / 'monitor.db', fetch=lambda _: sitemap)
    client = app.test_client()
    monitor = app.config['MONITOR']
    monitor.refresh_popliqo_reference()
    for name in ('Flamingo Float', 'Another Trend'):
        client.post('/api/keyword-research', json={'keyword_name': name, 'score': 78, 'scores': {'demand': 23, 'appeal': 16, 'feasibility': 16, 'competition': 11, 'timing': 12}, 'analysis': 'evidence', 'sources': ['https://example.com/']})
    records = {item['keyword_name']: item for item in client.get('/api/keyword-research').json}
    assert records['Flamingo Float']['in_popliqo'] is True
    assert records['Another Trend']['in_popliqo'] is False
    monitor.save_popliqo_analyses([{'kind': 'template', 'slug': 'flamingo-float-ai-video', 'label': 'template', 'keyword_name': 'Flamingo Float', 'analysis_note': 'Matching template'}])
    assert next(item for item in client.get('/api/keyword-research').json if item['keyword_name'] == 'Flamingo Float')['in_popliqo'] is True


def test_scored_keyword_archive_round_trip(tmp_path):
    app = create_app(tmp_path / 'monitor.db')
    client = app.test_client()
    payload = {'keyword_name': 'Moon Dance', 'score': 78, 'scores': {'demand': 23, 'appeal': 16, 'feasibility': 16, 'competition': 11, 'timing': 12}, 'analysis': '测试分析', 'sources': ['https://example.com/']}
    assert client.get('/keyword-research').status_code == 200
    assert client.post('/api/keyword-research', json=payload).status_code == 201
    item = client.get('/api/keyword-research').json[0]
    assert item['score'] == 78 and item['active'] is True
    assert client.post('/api/keyword-research', json=payload).status_code == 409
    assert client.delete('/api/keyword-research/' + str(item['id'])).status_code == 200
    assert client.get('/api/keyword-research').json[0]['active'] is False
    assert client.post('/api/keyword-research', json=payload).status_code == 201
    assert len(client.get('/api/keyword-research').json) == 2


def test_scored_keyword_validation(tmp_path):
    client = create_app(tmp_path / 'monitor.db').test_client()
    assert client.post('/api/keyword-research', json={'keyword_name':'a','score':101}).status_code == 400

def test_opportunity_endpoint_updates_existing_pending_item(tmp_path):
    from sitemap_monitor.keyword_research import create_social_pending
    db = tmp_path / 'monitor.db'
    item_id = create_social_pending(db, 'Example')
    client = create_app(db).test_client()
    payload = {'scores': {'demand': 20, 'appeal': None, 'feasibility': None, 'competition': None, 'timing': None}, 'analysis': 'Evidence', 'sources': ['https://example.com/']}
    assert client.put(f'/api/keyword-research/{item_id}/opportunity', json=payload).status_code == 200
    assert client.get('/api/keyword-research').json[0]['opportunity_status'] == 'partial'


def test_recent_display_uses_archive_time_and_preserves_dedup(tmp_path):
    import sqlite3
    from datetime import datetime, timedelta, timezone
    app = create_app(tmp_path / 'monitor.db')
    client = app.test_client()
    def payload(name):
        return {'keyword_name': name, 'score': 78, 'scores': {'demand': 23, 'appeal': 16, 'feasibility': 16, 'competition': 11, 'timing': 12}, 'analysis': 'evidence', 'sources': ['https://example.com/']}
    old_id = client.post('/api/keyword-research', json=payload('Old')).json['id']
    client.post('/api/keyword-research', json=payload('Recent'))
    with sqlite3.connect(tmp_path / 'monitor.db') as db:
        db.execute('UPDATE keyword_research SET created_at = ? WHERE id = ?', ((datetime.now(timezone.utc) - timedelta(hours=73)).isoformat(), old_id))
    assert [x['keyword_name'] for x in client.get('/api/keyword-research?recent_days=3').json] == ['Recent']
    assert {x['keyword_name'] for x in client.get('/api/keyword-research').json} == {'Old', 'Recent'}
    assert client.post('/api/keyword-research', json=payload('Old')).status_code == 409
