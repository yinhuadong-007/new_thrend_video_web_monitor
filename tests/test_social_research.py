from sitemap_monitor import social_research


def test_paste_screenshot_replaces_only_selected_platform(tmp_path):
    import io
    from PIL import Image
    from sitemap_monitor.web import create_app
    from sitemap_monitor.keyword_research import create_social_pending
    db = tmp_path / 'paste.db'
    app = create_app(db)
    item = create_social_pending(db, 'Cat')
    social_research.save_manual_scores(db, item, {'tiktok': 70, 'instagram': 80})
    picture = io.BytesIO()
    Image.new('RGB', (2, 2), 'red').save(picture, format='PNG')
    client = app.test_client()
    url = f'/api/keyword-research/{item}/social/tiktok/screenshot'
    response = client.post(url, data={'image': (io.BytesIO(picture.getvalue()), 'paste.png')})
    assert response.status_code == 200
    platform = response.json['platforms']['tiktok']
    assert platform['status'] == 'captured' and platform['score'] is None
    assert response.json['platforms']['instagram']['score'] == 80
    assert client.get('/social-screenshots/' + platform['screenshot']).status_code == 200
    assert client.post(url, data={'image': (io.BytesIO(b'not an image'), 'bad.png')}).status_code == 400
    assert social_research.get_results(db, item)['platforms']['tiktok']['screenshot'] == platform['screenshot']
    assert client.post('/api/keyword-research/99999/social/instagram/screenshot', data={'image': (io.BytesIO(picture.getvalue()), 'paste.png')}).status_code == 404


def test_save_both_manual_scores_is_atomic_and_supports_single_platform(tmp_path):
    from sitemap_monitor.web import create_app
    from sitemap_monitor.keyword_research import create_social_pending
    db = tmp_path / 'both.db'
    app = create_app(db)
    item = create_social_pending(db, 'Cat')
    client = app.test_client()
    endpoint = f'/api/keyword-research/{item}/social/scores'
    result = client.put(endpoint, json={'scores': {'tiktok': 70, 'instagram': 90}})
    assert result.status_code == 200 and result.json['total'] == 160
    assert client.put(endpoint, json={'scores': {'tiktok': 30, 'instagram': 101}}).status_code == 400
    assert social_research.get_results(db, item)['total'] == 160
    result = client.put(endpoint, json={'scores': {'instagram': 0}})
    assert result.json['total'] == 70
    assert client.put(endpoint, json={'scores': {}}).status_code == 400


def test_manual_platform_scores_are_independent_and_validated(tmp_path):
    from sitemap_monitor.web import create_app
    from sitemap_monitor.keyword_research import create_social_pending
    db = tmp_path / 'manual.db'
    app = create_app(db)
    item = create_social_pending(db, 'Red Cat')
    client = app.test_client()
    result = client.put(f'/api/keyword-research/{item}/social/tiktok/score', json={'score': 73})
    assert result.status_code == 200
    assert result.json['platforms']['tiktok']['score'] == 73
    assert result.json['total'] is None
    result = client.put(f'/api/keyword-research/{item}/social/instagram/score', json={'score': 80})
    assert result.json['total'] == 153
    assert result.json['platforms']['instagram']['status'] == 'manual'
    for invalid in (-1, 101, 1.5, True, '50', None):
        assert client.put(f'/api/keyword-research/{item}/social/tiktok/score', json={'score': invalid}).status_code == 400
    assert client.put('/api/keyword-research/99999/social/tiktok/score', json={'score': 50}).status_code == 404
    assert social_research.get_results(db, item)['total'] == 153


def test_manual_override_preserves_screenshot_without_fake_counts(tmp_path):
    from sitemap_monitor.web import create_app
    from sitemap_monitor.keyword_research import create_social_pending
    db = tmp_path / 'manual.db'
    app = create_app(db)
    item = create_social_pending(db, 'Cat')
    social_research.record_capture(db, item, 'tiktok', 'Cat', 'a.png', 'captured')
    social_research.save_platform_score(db, item, 'tiktok', {'sample_count':10, 'matching_count':5, 'note':'seen'})
    response = app.test_client().put(f'/api/keyword-research/{item}/social/tiktok/score', json={'score': 65})
    platform = response.json['platforms']['tiktok']
    assert platform['screenshot'] == 'a.png'
    assert platform['score'] == 65
    assert platform['sample_count'] is None and platform['matching_count'] is None


def test_scores_require_both_screenshots_and_derive_total(tmp_path):
    db = tmp_path / 'test.db'
    social_research.initialize(db)
    social_research.record_capture(db, 7, 'tiktok', 'cats', 'a.png', 'ok')
    social_research.record_capture(db, 7, 'instagram', '#cats', 'b.png', 'ok')
    result = social_research.save_scores(db, 7, {'tiktok': {'sample_count': 10, 'matching_count': 7, 'note': 'scene'}, 'instagram': {'sample_count': 10, 'matching_count': 4, 'note': 'scene'}})
    assert result['total'] == 110 and result['verdict'] == '能做'
    assert result['platforms']['tiktok']['score'] == 70


def test_score_boundaries_and_insufficient_sample():
    assert social_research.verdict(70) == '未及格'
    assert social_research.verdict(71) == '及格'
    assert social_research.verdict(100) == '及格'
    assert social_research.verdict(101) == '能做'
    import pytest
    with pytest.raises(ValueError):
        social_research.platform_score(-1, 0)
    with pytest.raises(ValueError):
        social_research.platform_score(11, 10)
    assert social_research.platform_score(10, 7) == 70
    assert social_research.platform_score(7, 5) == 50
    assert social_research.platform_score(0, 0) == 0
    with pytest.raises(ValueError):
        social_research.platform_score(7, 8)



def test_one_platform_missing_never_produces_a_total(tmp_path):
    import pytest
    db = tmp_path / 'test.db'
    social_research.record_capture(db, 9, 'tiktok', 'cats', 'a.png', 'captured')
    data = {'tiktok': {'sample_count': 10, 'matching_count': 5, 'note': 'scene'}, 'instagram': {'sample_count': 10, 'matching_count': 5, 'note': 'scene'}}
    with pytest.raises(ValueError):
        social_research.save_scores(db, 9, data)
    assert social_research.get_results(db, 9)['total'] is None


def test_pending_keyword_can_be_created_without_fake_old_score(tmp_path):
    from sitemap_monitor.keyword_research import create_social_pending, list_results
    db = tmp_path / 'test.db'
    item_id = create_social_pending(db, 'Flamingo Float')
    record = list_results(db)[0]
    assert record['id'] == item_id and record['active']
    assert record['analysis'] == '新版社交平台截图评分待验证'
    assert record['sources'] == []


def test_failure_does_not_destroy_existing_capture(tmp_path):
    db=tmp_path/'test.db'
    social_research.record_capture(db,3,'tiktok','k','prior.png','captured')
    social_research.record_capture(db,3,'tiktok','k',None,'failed','timeout')
    p=social_research.get_results(db,3)['platforms']['tiktok']
    assert p['screenshot']=='prior.png' and p['status']=='captured'


def test_capture_does_not_lock_queue_database(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace
    db=tmp_path/'test.db'
    social_research.initialize(db)
    entered=threading.Event(); proceed=threading.Event()
    def fake_sleep(seconds):
        if seconds == 6 and not entered.is_set():
            entered.set(); assert proceed.wait(5)
    def fake_run(args,**kwargs):
        if 'screenshot' in args:
            from pathlib import Path
            Path(args[args.index('screenshot')+1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0,stdout='{}',stderr='')
    monkeypatch.setattr(social_research.time,'sleep',fake_sleep)
    monkeypatch.setattr(social_research.subprocess,'run',fake_run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research, 'tiktok_search_matches', lambda *_: True)
    thread=threading.Thread(target=social_research.capture,args=(db,1,'word','tiktok'))
    thread.start(); assert entered.wait(5)
    try:
        import sqlite3
        with sqlite3.connect(db,timeout=0.2) as connection:
            connection.execute('CREATE TABLE unrelated_progress (id INTEGER)')
    finally:
        proceed.set(); thread.join(5)
    assert not thread.is_alive()


def test_platform_scores_persist_independently(tmp_path):
    db=tmp_path/'test.db'
    social_research.record_capture(db,5,'tiktok','word','t.png','captured')
    one=social_research.save_platform_score(db,5,'tiktok',{'sample_count':10,'matching_count':8,'note':'consistent'})
    assert one['total'] is None and one['platforms']['tiktok']['score']==80
    social_research.record_capture(db,5,'instagram','#word','i.png','captured')
    both=social_research.save_platform_score(db,5,'instagram',{'sample_count':10,'matching_count':5,'note':'consistent'})
    assert both['total']==130


def test_batch_captures_instagram_then_tiktok_with_reused_sessions(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(social_research, 'capture', lambda db, rid, keyword, platform, **kw: calls.append((platform, rid, kw['session'], kw['close_session'])) or {'status': 'captured'})
    monkeypatch.setattr(social_research, 'close_session', lambda session: calls.append(('close', session)))
    social_research.capture_batch(tmp_path / 'a.db', [(1, 'one'), (2, 'two')])
    assert [(x[0], x[1]) for x in calls if x[0] != 'close'] == [('instagram', 1), ('instagram', 2), ('tiktok', 1), ('tiktok', 2)]
    captures = [x for x in calls if x[0] != 'close']
    assert captures[0][2] == captures[1][2] and captures[2][2] == captures[3][2]
    assert captures[0][2] != captures[2][2]


def test_search_uses_input_not_query_url(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        if 'screenshot' in args: Path(args[args.index('screenshot') + 1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0, stdout='{}', stderr='')
    monkeypatch.setattr(social_research.subprocess, 'run', run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research, 'tiktok_search_matches', lambda *_: True)
    monkeypatch.setattr(social_research.time, 'sleep', lambda _: None)
    social_research.capture(tmp_path / 'a.db', 1, 'red cat', 'tiktok')
    assert any('fill' in cmd and 'red cat' in cmd for cmd in calls)
    assert any('click' in cmd and 'button[data-e2e="search-box-button"]' in cmd for cmd in calls)
    assert not any('/search?q=' in arg for cmd in calls for arg in cmd)


def test_capture_job_runs_in_platform_order_and_preserves_saved_captures(tmp_path, monkeypatch):
    from sitemap_monitor import capture_jobs, keyword_research
    db = tmp_path / 'test.db'
    a = keyword_research.create_social_pending(db, 'First')
    b = keyword_research.create_social_pending(db, 'Second')
    social_research.record_capture(db, a, 'instagram', 'First', 'old.png', 'captured')
    seen = []
    def capture(db, rid, keyword, platform, **kwargs):
        seen.append((platform, rid))
        social_research.record_capture(db, rid, platform, keyword, 'new.png', 'captured')
        return {'attempt_status': 'captured'}
    monkeypatch.setattr(social_research, 'capture', capture)
    monkeypatch.setattr(social_research, 'close_session', lambda _: None)
    job = capture_jobs.create(db, [a, b])
    capture_jobs.run(db, job['id'])
    assert [x for x in seen if x[0]=='instagram'] == [('instagram', b)]
    assert [x for x in seen if x[0]=='tiktok'] == [('tiktok', a), ('tiktok', b)]
    assert capture_jobs.get(db, job['id'])['status'] == 'complete'
    assert social_research.get_results(db, a)['platforms']['instagram']['screenshot'] == 'old.png'


def test_capture_job_rejects_concurrent_batches(tmp_path):
    import pytest
    from sitemap_monitor import capture_jobs, keyword_research
    db = tmp_path / 'test.db'
    a = keyword_research.create_social_pending(db, 'First')
    capture_jobs.create(db, [a])
    with pytest.raises(ValueError): capture_jobs.create(db, [a])


def test_web_capture_job_starts_with_selected_ids(tmp_path, monkeypatch):
    from sitemap_monitor import capture_jobs, keyword_research
    from sitemap_monitor.web import create_app
    db = tmp_path / 'test.db'
    item = keyword_research.create_social_pending(db, 'First')
    launched = []
    monkeypatch.setattr(capture_jobs, 'launch', lambda path, job: launched.append(job))
    client = create_app(db).test_client()
    response = client.post('/api/capture-jobs', json={'ids': [item]})
    assert response.status_code == 202
    assert launched == [response.json['id']]
    assert client.post('/api/capture-jobs', json={'ids': [item]}).status_code == 409


def test_instagram_search_types_hashtag_without_spaces(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        if 'screenshot' in args: Path(args[args.index('screenshot') + 1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0, stdout='{}', stderr='')
    monkeypatch.setattr(social_research.subprocess, 'run', run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research, 'tiktok_search_matches', lambda *_: True)
    monkeypatch.setattr(social_research.time, 'sleep', lambda _: None)
    result = social_research.capture(tmp_path / 'a.db', 1, 'AA BB CC', 'instagram')
    assert result['query'] == '#AABBCC'
    assert any('https://www.instagram.com/explore/tags/AABBCC/' in cmd for cmd in calls)
    assert not any('type' in cmd for cmd in calls)


def test_stop_capture_job_blocks_new_job_until_worker_exits(tmp_path, monkeypatch):
    import pytest
    from sitemap_monitor import capture_jobs, keyword_research
    db = tmp_path / 'test.db'
    item = keyword_research.create_social_pending(db, 'First')
    job = capture_jobs.create(db, [item])
    capture_jobs.update(db, job['id'], status='running', pid=12345)
    observed = []
    def terminate(pid, job_id):
        observed.append((pid, job_id, capture_jobs.get(db, job_id)['status']))
    monkeypatch.setattr(capture_jobs, 'terminate_worker', terminate)
    result = capture_jobs.stop(db, job['id'])
    assert observed == [(12345, job['id'], 'stopping')]
    assert result['status'] == 'interrupted'
    assert capture_jobs.create(db, [item])['id'] != job['id']


def test_stop_finished_capture_does_not_terminate_process(tmp_path, monkeypatch):
    import pytest
    from sitemap_monitor import capture_jobs, keyword_research
    db = tmp_path / 'test.db'
    item = keyword_research.create_social_pending(db, 'First')
    job = capture_jobs.create(db, [item])
    capture_jobs.update(db, job['id'], status='complete', pid=12345)
    monkeypatch.setattr(capture_jobs, 'terminate_worker', lambda *_: pytest.fail('must not terminate'))
    with pytest.raises(ValueError): capture_jobs.stop(db, job['id'])


def test_capture_fixed_waits_fit_thirty_second_budget(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path
    waits=[]
    def fake_run(args, **kwargs):
        if 'screenshot' in args: Path(args[args.index('screenshot') + 1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0, stdout='{}', stderr='')
    monkeypatch.setattr(social_research.subprocess, 'run', fake_run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research, 'tiktok_search_matches', lambda *_: True)
    monkeypatch.setattr(social_research.time, 'sleep', lambda seconds: waits.append(seconds))
    for platform in ('instagram','tiktok'):
        waits.clear()
        social_research.capture(tmp_path / (platform + '.db'), 1, 'word', platform)
        assert sum(waits) == 30


def test_tiktok_restriction_retry_waits_five_minutes_and_stops_after_five(tmp_path, monkeypatch):
    from sitemap_monitor import capture_jobs, keyword_research
    db = tmp_path / 'test.db'
    first = keyword_research.create_social_pending(db, 'First')
    second = keyword_research.create_social_pending(db, 'Second')
    job = capture_jobs.create(db, [first, second])
    calls=[]; waits=[]
    def capture(path, rid, keyword, platform, **kwargs):
        calls.append((platform, rid))
        return {'attempt_status': 'restricted' if platform == 'tiktok' else 'captured'}
    monkeypatch.setattr(social_research, 'capture', capture)
    monkeypatch.setattr(social_research, 'close_session', lambda _: None)
    monkeypatch.setattr(capture_jobs.time, 'sleep', lambda n: waits.append(n))
    capture_jobs.run(db, job['id'])
    assert [x for x in calls if x[0] == 'tiktok'] == [('tiktok', first)] * 5
    assert waits == [300] * 4
    assert capture_jobs.get(db, job['id'])['status'] == 'failed'
    assert '5' in capture_jobs.get(db, job['id'])['detail']


def test_tiktok_restriction_detection():
    assert social_research.tiktok_restricted('Too many requests. Please try again later.')
    assert social_research.tiktok_restricted('Verify to continue')
    assert not social_research.tiktok_restricted('Search results for too many requests')


def test_delete_screenshot_clears_only_its_score_and_file(tmp_path):
    from sitemap_monitor.web import create_app
    db = tmp_path / 'test.db'
    folder = tmp_path / 'social-screenshots'; folder.mkdir()
    (folder / 'a.png').write_bytes(b'a'); (folder / 'b.png').write_bytes(b'b')
    social_research.record_capture(db, 8, 'instagram', '#cat', 'a.png', 'captured')
    social_research.record_capture(db, 8, 'tiktok', 'cat', 'b.png', 'captured')
    for p in ('instagram', 'tiktok'):
        social_research.save_platform_score(db, 8, p, {'sample_count':10,'matching_count':5,'note':'seen'})
    client = create_app(db).test_client()
    response = client.delete('/api/keyword-research/8/social/instagram', json={'screenshot':'a.png'})
    assert response.status_code == 200
    results = social_research.get_results(db, 8)
    assert results['total'] is None
    assert not results['platforms'].get('instagram', {}).get('screenshot')
    assert results['platforms']['tiktok']['score'] == 50
    assert not (folder / 'a.png').exists() and (folder / 'b.png').exists()


def test_delete_screenshot_rejects_stale_image(tmp_path):
    from sitemap_monitor.web import create_app
    db = tmp_path / 'test.db'
    social_research.record_capture(db, 8, 'instagram', '#cat', 'new.png', 'captured')
    client = create_app(db).test_client()
    assert client.delete('/api/keyword-research/8/social/instagram', json={'screenshot':'old.png'}).status_code == 409
    assert social_research.get_results(db, 8)['platforms']['instagram']['screenshot'] == 'new.png'


def test_capture_screenshots_visible_page_without_scrolling(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path
    calls = []
    def fake_run(args, **kwargs):
        calls.append(args)
        if 'screenshot' in args: Path(args[args.index('screenshot') + 1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0, stdout='{}', stderr='')
    monkeypatch.setattr(social_research.subprocess, 'run', fake_run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research, 'tiktok_search_matches', lambda *_: True)
    monkeypatch.setattr(social_research.time, 'sleep', lambda _: None)
    for platform in ('instagram', 'tiktok'):
        calls.clear()
        social_research.capture(tmp_path / (platform + '.db'), 1, 'word', platform)
        assert not any('scroll' in ' '.join(cmd).lower() for cmd in calls)
        assert all('--full-page' not in cmd for cmd in calls)


def test_opencli_commands_do_not_create_windows(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path
    options = []
    def fake_run(args, **kwargs):
        options.append(kwargs)
        if 'screenshot' in args: Path(args[args.index('screenshot') + 1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0, stdout='{}', stderr='')
    monkeypatch.setattr(social_research.subprocess, 'run', fake_run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research, 'tiktok_search_matches', lambda *_: True)
    monkeypatch.setattr(social_research.time, 'sleep', lambda _: None)
    monkeypatch.setattr(social_research.subprocess, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    social_research.capture(tmp_path / 'test.db', 1, 'word', 'tiktok')
    social_research.close_session('test-session')
    assert options and all(option.get('creationflags') == 0x08000000 for option in options)


def test_platform_workers_run_concurrently_and_report_progress(tmp_path, monkeypatch):
    import threading
    from sitemap_monitor import capture_jobs, keyword_research
    db=tmp_path/'test.db'
    item=keyword_research.create_social_pending(db,'First')
    job=capture_jobs.create(db,[item])
    barrier=threading.Barrier(2, timeout=4)
    calls=[]
    def capture(path, rid, keyword, platform, **kwargs):
        calls.append(platform)
        barrier.wait()
        social_research.record_capture(path, rid, platform, keyword, platform+'.png', 'captured')
        return {'attempt_status':'captured'}
    monkeypatch.setattr(social_research,'capture',capture)
    monkeypatch.setattr(social_research,'close_session',lambda _: None)
    capture_jobs.run(db,job['id'])
    result=capture_jobs.get(db,job['id'])
    assert set(calls)=={'instagram','tiktok'}
    assert result['status']=='complete' and result['done']==2
    assert result['platforms']['instagram']['done']==1 and result['platforms']['tiktok']['done']==1


def test_instagram_and_tiktok_capture_locks_do_not_block_each_other(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace
    from pathlib import Path
    db=tmp_path/'test.db'
    barrier=threading.Barrier(2, timeout=4)
    results=[]
    def fake_run(args,**kwargs):
        if 'open' in args: barrier.wait()
        if 'screenshot' in args: Path(args[args.index('screenshot') + 1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0,stdout='{}',stderr='')
    monkeypatch.setattr(social_research.subprocess,'run',fake_run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research, 'tiktok_search_matches', lambda *_: True)
    monkeypatch.setattr(social_research.time,'sleep',lambda _: None)
    threads=[threading.Thread(target=lambda p=p: results.append(social_research.capture(db,1,'word',p))) for p in ('instagram','tiktok')]
    for thread in threads: thread.start()
    for thread in threads: thread.join(8)
    assert len(results)==2 and all(item['attempt_status']=='captured' for item in results)


def test_tiktok_homepage_is_not_saved_as_search_result(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    commands=[]
    def run(args, **kwargs):
        commands.append(args)
        if 'get' in args and 'url' in args: return SimpleNamespace(returncode=0,stdout='https://www.tiktok.com/',stderr='')
        if 'screenshot' in args: Path(args[args.index('screenshot')+1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0,stdout='{}',stderr='')
    monkeypatch.setattr(social_research.subprocess,'run',run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research.time,'sleep',lambda _:None)
    result=social_research.capture(tmp_path/'test.db',1,'Cupid','tiktok')
    assert result['attempt_status']=='failed'
    assert not any('screenshot' in cmd for cmd in commands)


def test_tiktok_search_url_must_match_keyword():
    assert social_research.tiktok_search_matches('https://www.tiktok.com/search?q=red+cat', 'red cat')
    assert not social_research.tiktok_search_matches('https://www.tiktok.com/', 'red cat')
    assert not social_research.tiktok_search_matches('https://www.tiktok.com/search?q=dog', 'red cat')


def test_tiktok_submits_search_button_when_enter_does_not_navigate(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    commands=[]; submitted=False
    def run(args, **kwargs):
        nonlocal submitted
        commands.append(args)
        if 'click' in args and 'button[data-e2e="search-box-button"]' in args: submitted=True
        if 'get' in args and 'url' in args:
            return SimpleNamespace(returncode=0, stdout='https://www.tiktok.com/search?q=Cupid' if submitted else 'https://www.tiktok.com/', stderr='')
        if 'screenshot' in args: Path(args[args.index('screenshot')+1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0,stdout='{}',stderr='')
    monkeypatch.setattr(social_research.subprocess,'run',run)
    monkeypatch.setattr(social_research, 'search_input_verified', lambda *_: True)
    monkeypatch.setattr(social_research.time,'sleep',lambda _: None)
    result=social_research.capture(tmp_path/'test.db',1,'Cupid','tiktok')
    assert submitted and result['attempt_status']=='captured'


def test_tiktok_search_url_accepts_opencli_response_envelope():
    import json
    result=json.dumps({'ok':True,'data':'https://www.tiktok.com/search?q=red+cat'})
    assert social_research.tiktok_search_matches(result, 'red cat')


def test_search_input_verification_rejects_empty_or_wrong_value():
    import json
    assert social_research.search_input_verified(json.dumps({'ok':True,'data':{'verified':True,'actual':'dance'}}),'dance')
    assert not social_research.search_input_verified(json.dumps({'ok':True,'data':{'verified':True,'actual':''}}),'dance')
