import json
import math
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, quote_plus

PLATFORMS = ('tiktok', 'instagram')
SAMPLE_SIZE = 10


def initialize(path):
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS social_search_lock (id INTEGER PRIMARY KEY CHECK(id=1), finished REAL NOT NULL)')
        db.execute('INSERT OR IGNORE INTO social_search_lock VALUES (1, 0)')
        db.execute('''CREATE TABLE IF NOT EXISTS social_research (
            research_id INTEGER NOT NULL, platform TEXT NOT NULL, query TEXT NOT NULL,
            screenshot TEXT, captured_at TEXT, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
            sample_count INTEGER, matching_count INTEGER, score INTEGER, note TEXT,
            PRIMARY KEY(research_id, platform))''')


def platform_score(sample_count, matching_count):
    if type(sample_count) is not int or type(matching_count) is not int or not 0 <= sample_count <= SAMPLE_SIZE or not 0 <= matching_count <= sample_count:
        raise ValueError('Provide 0 to 10 identifiable covers and a valid matching count.')
    return math.floor(100 * matching_count / SAMPLE_SIZE + 0.5)


def verdict(total):
    return '能做' if total > 100 else '及格' if total > 70 else '未及格'


def record_capture(path, research_id, platform, query, screenshot, status, detail=''):
    if platform not in PLATFORMS:
        raise ValueError('Unsupported platform')
    initialize(path)
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        db.execute('''INSERT INTO social_research(research_id,platform,query,screenshot,captured_at,status,detail)
            VALUES (?,?,?,?,?,?,?) ON CONFLICT(research_id,platform) DO UPDATE SET
            query=excluded.query,screenshot=excluded.screenshot,captured_at=excluded.captured_at,
            status=excluded.status,detail=excluded.detail,sample_count=NULL,matching_count=NULL,score=NULL,note=NULL
            WHERE excluded.status != 'failed' OR social_research.screenshot IS NULL''',
            (research_id, platform, query, screenshot, datetime.now(timezone.utc).isoformat(), status, detail))


def get_results(path, research_id):
    initialize(path)
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT * FROM social_research WHERE research_id=?', (research_id,)).fetchall()
    platforms = {r['platform']: dict(r) for r in rows}
    scores = [platforms.get(p, {}).get('score') for p in PLATFORMS]
    total = sum(scores) if all(x is not None for x in scores) else None
    return {'platforms': platforms, 'total': total, 'verdict': verdict(total) if total is not None else '待验证'}


def save_platform_score(path, research_id, platform, value):
    if platform not in PLATFORMS or not isinstance(value, dict):
        raise ValueError('Invalid platform score')
    count, matches, note = value.get('sample_count'), value.get('matching_count'), value.get('note')
    if not isinstance(note, str) or not note.strip(): raise ValueError('Score evidence is required')
    score = platform_score(count, matches)
    initialize(path)
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        changed = db.execute("""UPDATE social_research SET sample_count=?,matching_count=?,score=?,note=?,status='scored'
            WHERE research_id=? AND platform=? AND screenshot IS NOT NULL AND status IN ('captured','ok','scored')""",
            (count, matches, score, note.strip(), research_id, platform)).rowcount
        if changed != 1: raise ValueError('A verified screenshot is required')
    return get_results(path, research_id)


def save_scores(path, research_id, scores):
    if set(scores) != set(PLATFORMS):
        raise ValueError('Both platform scores are required')
    updates = []
    for platform, value in scores.items():
        count, matches, note = value.get('sample_count'), value.get('matching_count'), value.get('note')
        if not isinstance(note, str) or not note.strip():
            raise ValueError('Score evidence is required')
        updates.append((count, matches, platform_score(count, matches), note.strip(), research_id, platform))
    initialize(path)
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        for update in updates:
            row = db.execute('SELECT screenshot,status FROM social_research WHERE research_id=? AND platform=?', update[-2:]).fetchone()
            if not row or not row[0] or row[1] not in ('captured', 'ok', 'scored'):
                raise ValueError('Both verified screenshots are required')
        db.executemany("UPDATE social_research SET sample_count=?,matching_count=?,score=?,note=?,status='scored' WHERE research_id=? AND platform=?", updates)
    return get_results(path, research_id)


def capture(path, research_id, keyword, platform):
    if platform not in PLATFORMS or not isinstance(keyword, str) or not keyword.strip():
        raise ValueError('Valid platform and keyword required')
    query = keyword.strip() if platform == 'tiktok' else '#' + ''.join(keyword.split())
    url = ('https://www.tiktok.com/search?q=' + quote_plus(query) if platform == 'tiktok'
           else 'https://www.instagram.com/explore/tags/' + quote(query[1:], safe='') + '/')
    initialize(path)
    directory = Path(path).resolve().parent / 'social-screenshots'
    directory.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex + '.png'
    session = 'social-' + uuid.uuid4().hex[:12]
    def command(*args):
        result = subprocess.run(['opencli.cmd', 'browser', *args, '--session', session], capture_output=True, text=True, timeout=90, encoding='utf-8', errors='replace')
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout)[-1500:])
        return result.stdout
    status, detail = 'failed', ''
    # Keep the cross-process search throttle separate from the application DB:
    # screenshots take minutes, and must not block queue and progress writes.
    lock_path = str(Path(path).resolve()) + '.social-search-lock.sqlite3'
    db = sqlite3.connect(lock_path, timeout=180, isolation_level=None)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS social_search_lock (id INTEGER PRIMARY KEY CHECK(id=1), finished REAL NOT NULL)')
        db.execute('INSERT OR IGNORE INTO social_search_lock VALUES (1, 0)')
        db.execute('BEGIN IMMEDIATE')
        last = db.execute('SELECT finished FROM social_search_lock WHERE id=1').fetchone()[0]
        time.sleep(max(0, 6 - (time.time() - last)))
        try:
            command('open', url)
            time.sleep(24)
            if platform == 'tiktok':
                # TikTok scrolls inside its own main element, not the page.
                command('eval', "(()=>{const e=document.querySelector('#grid-main');if(e)e.scrollTop=e.scrollHeight})()")
                time.sleep(24)
                command('eval', "(()=>{const e=document.querySelector('#grid-main');if(e){e.style.height='auto';e.style.maxHeight='none';e.style.overflow='visible'}document.documentElement.style.overflow='auto';document.body.style.overflow='auto'})()")
                # Expanded result cards need extra time to paint their lazy images.
                time.sleep(40)
            else:
                # Instagram lazily loads reels as they enter the viewport.
                for offset in (800, 1600, 2400, 3200):
                    command('eval', f'window.scrollTo(0,{offset})')
                    time.sleep(12)
                time.sleep(20)
            state = command('state', '--diagnostics')
            command('screenshot', str(directory / name), '--full-page')
            if not (directory / name).is_file():
                raise RuntimeError('OpenCLI did not save a screenshot')
            status, detail = 'captured', state[-10000:]
        finally:
            db.execute('UPDATE social_search_lock SET finished=? WHERE id=1', (time.time(),))
            db.execute('COMMIT')
    except Exception as exc:
        if db.in_transaction:
            db.execute('ROLLBACK')
        detail = str(exc)
        name = None
    finally:
        db.close()
        try:
            command('close')
        except Exception:
            pass
    record_capture(path, research_id, platform, query, name, status, detail)
    result = get_results(path, research_id)['platforms'][platform]
    result['attempt_status'] = status
    if status == 'failed': result['attempt_error'] = detail
    return result
