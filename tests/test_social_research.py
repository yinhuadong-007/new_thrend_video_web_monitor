from sitemap_monitor import social_research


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
        if seconds == 24 and not entered.is_set():
            entered.set(); assert proceed.wait(5)
    def fake_run(args,**kwargs):
        if 'screenshot' in args:
            from pathlib import Path
            Path(args[args.index('screenshot')+1]).write_bytes(b'png')
        return SimpleNamespace(returncode=0,stdout='{}',stderr='')
    monkeypatch.setattr(social_research.time,'sleep',fake_sleep)
    monkeypatch.setattr(social_research.subprocess,'run',fake_run)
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
