"""Persistent, lease-based queue for agent-reviewed social research batches."""
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone

from . import social_research


def initialize(path):
    social_research.initialize(path)
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS social_jobs (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, finished_at TEXT,
            include_popliqo INTEGER NOT NULL DEFAULT 0)''')
        db.execute('''CREATE TABLE IF NOT EXISTS social_job_items (
            job_id TEXT NOT NULL REFERENCES social_jobs(id), research_id INTEGER NOT NULL,
            position INTEGER NOT NULL, keyword_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
            lease_token TEXT, lease_until REAL, detail TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(job_id,research_id))''')
        db.execute('CREATE INDEX IF NOT EXISTS social_job_pending ON social_job_items(job_id,status,position)')


def create_job(path, research_ids, *, include_popliqo=False):
    if not isinstance(research_ids, list) or not research_ids or any(type(i) is not int or i <= 0 for i in research_ids):
        raise ValueError('Provide at least one valid research ID')
    if len(set(research_ids)) != len(research_ids):
        raise ValueError('Duplicate keyword IDs are not allowed')
    initialize(path)
    db=sqlite3.connect(path, timeout=120, isolation_level=None)
    try:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM social_job_items WHERE status IN ('pending','running') LIMIT 1").fetchone():
            raise ValueError('An unfinished social job already exists')
        items=[]
        for item_id in research_ids:
            row=db.execute('SELECT keyword_name,active FROM keyword_research WHERE id=?',(item_id,)).fetchone()
            if not row or not row[1]:
                raise ValueError('Every keyword must exist and be active')
            items.append((item_id,row[0]))
        job_id=uuid.uuid4().hex
        db.execute('INSERT INTO social_jobs(id,created_at,include_popliqo) VALUES (?,?,?)',
                   (job_id,datetime.now(timezone.utc).isoformat(),int(include_popliqo)))
        db.executemany('INSERT INTO social_job_items(job_id,research_id,position,keyword_name) VALUES (?,?,?,?)',
                       [(job_id,item_id,pos,name) for pos,(item_id,name) in enumerate(items)])
        db.execute('COMMIT')
        return job_id
    except Exception:
        if db.in_transaction: db.execute('ROLLBACK')
        raise
    finally:
        db.close()


def get_job(path, job_id):
    initialize(path)
    with closing(sqlite3.connect(path,timeout=120)) as db, db:
        db.row_factory=sqlite3.Row
        job=db.execute('SELECT * FROM social_jobs WHERE id=?',(job_id,)).fetchone()
        if not job: raise ValueError('Job not found')
        rows=db.execute('SELECT research_id,keyword_name,position,status,attempts,lease_until,detail FROM social_job_items WHERE job_id=? ORDER BY position',(job_id,)).fetchall()
    counts={name:0 for name in ('pending','running','complete','needs_review','failed')}
    for row in rows: counts[row['status']]+=1
    return {**dict(job),'total':len(rows),'counts':counts,'items':[dict(row) for row in rows]}


def list_jobs(path):
    initialize(path)
    with closing(sqlite3.connect(path,timeout=120)) as db, db:
        rows=db.execute('SELECT id FROM social_jobs ORDER BY created_at DESC LIMIT 50').fetchall()
    return [get_job(path,row[0]) for row in rows]


def claim_next(path,job_id,lease_seconds=1800):
    if type(lease_seconds) is not int or lease_seconds < 0: raise ValueError('Invalid lease')
    initialize(path)
    db=sqlite3.connect(path,timeout=120,isolation_level=None)
    try:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM social_jobs WHERE id=?',(job_id,)).fetchone(): raise ValueError('Job not found')
        now=time.time()
        db.execute("UPDATE social_job_items SET status='pending',lease_token=NULL,lease_until=NULL,detail='Expired claim recovered' WHERE job_id=? AND status='running' AND lease_until<=?",(job_id,now))
        row=db.execute("SELECT research_id,keyword_name FROM social_job_items WHERE job_id=? AND status='pending' ORDER BY position LIMIT 1",(job_id,)).fetchone()
        if not row:
            db.execute('COMMIT')
            return None
        token=uuid.uuid4().hex
        db.execute("UPDATE social_job_items SET status='running',attempts=attempts+1,lease_token=?,lease_until=?,detail='' WHERE job_id=? AND research_id=?",(token,now+lease_seconds,job_id,row[0]))
        db.execute('COMMIT')
        return {'research_id':row[0],'keyword_name':row[1],'token':token,'lease_until':now+lease_seconds,'social':social_research.get_results(path,row[0])}
    except Exception:
        if db.in_transaction: db.execute('ROLLBACK')
        raise
    finally: db.close()


def finish_item(path,job_id,research_id,token,status,detail):
    if status not in ('complete','needs_review','failed'): raise ValueError('Invalid terminal status')
    if not isinstance(detail,str): raise ValueError('Detail must be text')
    if status != 'complete' and not detail.strip(): raise ValueError('Reason required')
    if status == 'complete' and social_research.get_results(path,research_id)['total'] is None:
        raise ValueError('Both valid scores are required')
    initialize(path)
    with closing(sqlite3.connect(path,timeout=120)) as db, db:
        result=db.execute("UPDATE social_job_items SET status=?,detail=?,lease_token=NULL,lease_until=NULL WHERE job_id=? AND research_id=? AND status='running' AND lease_token=? AND lease_until>?",(status,detail[:4000],job_id,research_id,token,time.time()))
        if result.rowcount!=1: raise ValueError('Claim expired or no longer belongs to this worker')
        if not db.execute("SELECT 1 FROM social_job_items WHERE job_id=? AND status IN ('pending','running')",(job_id,)).fetchone():
            db.execute('UPDATE social_jobs SET finished_at=? WHERE id=?',(datetime.now(timezone.utc).isoformat(),job_id))
    return get_job(path,job_id)


def renew_item(path,job_id,research_id,token,lease_seconds=1800):
    if type(lease_seconds) is not int or lease_seconds < 1: raise ValueError('Invalid lease')
    initialize(path)
    with closing(sqlite3.connect(path,timeout=120)) as db, db:
        until=time.time()+lease_seconds
        result=db.execute("UPDATE social_job_items SET lease_until=? WHERE job_id=? AND research_id=? AND status='running' AND lease_token=? AND lease_until>?",(until,job_id,research_id,token,time.time()))
        if result.rowcount!=1: raise ValueError('Claim expired or no longer belongs to this worker')
    return until


def save_claimed_platform_score(path,job_id,research_id,token,platform,value):
    if platform not in social_research.PLATFORMS or not isinstance(value,dict): raise ValueError('Invalid platform score')
    count,matches,note=value.get('sample_count'),value.get('matching_count'),value.get('note')
    if not isinstance(note,str) or not note.strip(): raise ValueError('Score evidence is required')
    score=social_research.platform_score(count,matches)
    initialize(path)
    with closing(sqlite3.connect(path,timeout=120)) as db, db:
        result=db.execute("""UPDATE social_research SET sample_count=?,matching_count=?,score=?,note=?,status='scored'
            WHERE research_id=? AND platform=? AND screenshot IS NOT NULL AND status IN ('captured','ok','scored')
            AND EXISTS (SELECT 1 FROM social_job_items WHERE job_id=? AND research_id=?
                        AND status='running' AND lease_token=? AND lease_until>?)""",
            (count,matches,score,note.strip(),research_id,platform,job_id,research_id,token,time.time()))
        if result.rowcount != 1: raise ValueError('Valid claim and verified screenshot are required')
    return social_research.get_results(path,research_id)


def retry_items(path,job_id,max_attempts=3):
    initialize(path)
    db=sqlite3.connect(path,timeout=120,isolation_level=None)
    try:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM social_jobs WHERE id=?',(job_id,)).fetchone(): raise ValueError('Job not found')
        if db.execute("SELECT 1 FROM social_job_items WHERE job_id<>? AND status IN ('pending','running') LIMIT 1",(job_id,)).fetchone():
            raise ValueError('Another social job is unfinished')
        n=db.execute("UPDATE social_job_items SET status='pending',detail='' WHERE job_id=? AND status='failed' AND attempts<?",(job_id,max_attempts)).rowcount
        if n: db.execute('UPDATE social_jobs SET finished_at=NULL WHERE id=?',(job_id,))
        db.execute('COMMIT')
        return n
    except Exception:
        if db.in_transaction: db.execute('ROLLBACK')
        raise
    finally: db.close()


def requeue_review_items(path, job_id, research_ids):
    """Explicitly revisit selected review items after a scoring rule change."""
    if not isinstance(research_ids, list) or not research_ids or any(type(i) is not int or i <= 0 for i in research_ids) or len(set(research_ids)) != len(research_ids):
        raise ValueError('Provide unique research IDs')
    initialize(path)
    db = sqlite3.connect(path, timeout=120, isolation_level=None)
    try:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM social_jobs WHERE id=?', (job_id,)).fetchone():
            raise ValueError('Job not found')
        for research_id in research_ids:
            changed = db.execute("""UPDATE social_job_items SET status='pending', detail='Requeued after scoring rule change'
                WHERE job_id=? AND research_id=? AND status='needs_review'""", (job_id, research_id)).rowcount
            if changed != 1:
                raise ValueError('Every selected item must be in needs_review')
        db.execute('UPDATE social_jobs SET finished_at=NULL WHERE id=?', (job_id,))
        db.execute('COMMIT')
        return len(research_ids)
    except Exception:
        if db.in_transaction: db.execute('ROLLBACK')
        raise
    finally: db.close()
