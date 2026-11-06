from sitemap_monitor import social_queue, keyword_research, social_research


def test_snapshot_claim_completion_and_resume(tmp_path):
    db=tmp_path/'test.db'
    a=keyword_research.create_social_pending(db,'First')
    b=keyword_research.create_social_pending(db,'Second')
    job=social_queue.create_job(db,[a,b])
    keyword_research.create_social_pending(db,'Later')
    assert social_queue.get_job(db,job)['counts']['pending']==2
    claim=social_queue.claim_next(db,job,lease_seconds=60)
    assert claim['research_id']==a
    assert social_queue.claim_next(db,job,lease_seconds=60)['research_id']==b
    assert social_queue.claim_next(db,job,lease_seconds=60) is None
    social_queue.finish_item(db,job,claim['research_id'],claim['token'],'needs_review','not enough covers')
    result=social_queue.get_job(db,job)
    assert result['counts']['needs_review']==1 and result['total']==2


def test_expired_lease_recovers_and_rejects_stale_worker(tmp_path):
    import pytest
    db=tmp_path/'test.db'
    item=keyword_research.create_social_pending(db,'First')
    job=social_queue.create_job(db,[item])
    first=social_queue.claim_next(db,job,lease_seconds=0)
    second=social_queue.claim_next(db,job,lease_seconds=60)
    assert first['token']!=second['token']
    with pytest.raises(ValueError):
        social_queue.finish_item(db,job,item,first['token'],'needs_review','old')
    social_queue.finish_item(db,job,item,second['token'],'needs_review','needs review')


def test_completed_requires_real_scores_and_retry_keeps_evidence(tmp_path):
    import pytest
    db=tmp_path/'test.db'
    item=keyword_research.create_social_pending(db,'First')
    job=social_queue.create_job(db,[item])
    claim=social_queue.claim_next(db,job)
    with pytest.raises(ValueError):
        social_queue.finish_item(db,job,item,claim['token'],'complete','')
    social_research.record_capture(db,item,'tiktok','First','saved.png','captured')
    social_queue.finish_item(db,job,item,claim['token'],'failed','temporary')
    assert social_queue.retry_items(db,job)==1
    assert social_research.get_results(db,item)['platforms']['tiktok']['screenshot']=='saved.png'
    assert social_queue.claim_next(db,job)['research_id']==item


def test_expired_claim_cannot_overwrite_platform_score(tmp_path):
    import pytest
    db=tmp_path/'test.db'
    item=keyword_research.create_social_pending(db,'First')
    job=social_queue.create_job(db,[item])
    social_research.record_capture(db,item,'tiktok','First','saved.png','captured')
    first=social_queue.claim_next(db,job,lease_seconds=0)
    second=social_queue.claim_next(db,job,lease_seconds=60)
    value={'sample_count':10,'matching_count':8,'note':'observed'}
    with pytest.raises(ValueError):
        social_queue.save_claimed_platform_score(db,job,item,first['token'],'tiktok',value)
    saved=social_queue.save_claimed_platform_score(db,job,item,second['token'],'tiktok',value)
    assert saved['platforms']['tiktok']['score']==80


def test_requeue_selected_review_items_preserves_evidence(tmp_path):
    import pytest
    db=tmp_path/'test.db'
    item=keyword_research.create_social_pending(db,'First')
    job=social_queue.create_job(db,[item])
    social_research.record_capture(db,item,'tiktok','First','saved.png','captured')
    claim=social_queue.claim_next(db,job)
    social_queue.finish_item(db,job,item,claim['token'],'needs_review','old threshold')
    with pytest.raises(ValueError):
        social_queue.requeue_review_items(db,job,[item,999])
    assert social_queue.get_job(db,job)['counts']['needs_review']==1
    assert social_queue.requeue_review_items(db,job,[item])==1
    assert social_queue.claim_next(db,job)['social']['platforms']['tiktok']['screenshot']=='saved.png'
