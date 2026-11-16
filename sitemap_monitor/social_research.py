import json
import math
import sqlite3
import subprocess
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit, parse_qs
from .traffic_image import normalize_image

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


def save_pasted_screenshot(path, research_id, platform, content):
    if platform not in PLATFORMS:
        raise ValueError('不支持的平台')
    image = normalize_image(content)
    initialize(path)
    directory = Path(path).resolve().parent / 'social-screenshots'
    directory.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex + '.png'
    target = directory / name
    try:
        with closing(sqlite3.connect(path, timeout=120)) as db, db:
            item = db.execute('SELECT keyword_name FROM keyword_research WHERE id=?', (research_id,)).fetchone()
            if item is None:
                raise LookupError('关键词不存在')
            keyword = item[0]
            query = keyword if platform == 'tiktok' else '#' + ''.join(keyword.split()).lstrip('#')
            target.write_bytes(image)
            db.execute('''INSERT INTO social_research(research_id,platform,query,screenshot,captured_at,status,detail)
                VALUES (?,?,?,?,?,'captured','手动粘贴截图') ON CONFLICT(research_id,platform) DO UPDATE SET
                query=excluded.query,screenshot=excluded.screenshot,captured_at=excluded.captured_at,
                status=excluded.status,detail=excluded.detail,sample_count=NULL,matching_count=NULL,score=NULL,note=NULL''',
                (research_id, platform, query, name, datetime.now(timezone.utc).isoformat()))
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return get_results(path, research_id)


def delete_screenshot(path, research_id, platform, screenshot):
    if platform not in PLATFORMS or not isinstance(screenshot, str) or not screenshot or Path(screenshot).name != screenshot:
        raise ValueError('Invalid screenshot')
    initialize(path)
    with closing(sqlite3.connect(path, timeout=120, isolation_level=None)) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT screenshot FROM social_research WHERE research_id=? AND platform=?', (research_id, platform)).fetchone()
        if not row or row[0] != screenshot:
            raise FileExistsError('截图已更改，请刷新后重试')
        db.execute('DELETE FROM social_research WHERE research_id=? AND platform=?', (research_id, platform))
        shared = db.execute('SELECT 1 FROM social_research WHERE screenshot=? LIMIT 1', (screenshot,)).fetchone()
        if not shared:
            (Path(path).resolve().parent / 'social-screenshots' / screenshot).unlink(missing_ok=True)
        db.execute('COMMIT')
    return get_results(path, research_id)


def get_results(path, research_id):
    initialize(path)
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT * FROM social_research WHERE research_id=?', (research_id,)).fetchall()
    platforms = {r['platform']: dict(r) for r in rows}
    scores = [platforms.get(p, {}).get('score') for p in PLATFORMS]
    total = sum(scores) if all(x is not None for x in scores) else None
    return {'platforms': platforms, 'total': total, 'verdict': verdict(total) if total is not None else '待验证'}


def save_manual_score(path, research_id, platform, score):
    return save_manual_scores(path, research_id, {platform: score})


def save_manual_scores(path, research_id, scores):
    if (not isinstance(scores, dict) or not scores or set(scores) - set(PLATFORMS)
            or any(type(score) is not int or not 0 <= score <= 100 for score in scores.values())):
        raise ValueError('平台分数必须是 0 到 100 的整数')
    initialize(path)
    with closing(sqlite3.connect(path, timeout=120)) as db, db:
        item = db.execute('SELECT keyword_name FROM keyword_research WHERE id=?', (research_id,)).fetchone()
        if item is None:
            raise LookupError('关键词不存在')
        name = item[0]
        for platform, score in scores.items():
            query = name if platform == 'tiktok' else '#' + ''.join(name.split()).lstrip('#')
            db.execute('''INSERT INTO social_research(research_id,platform,query,status,score,note)
                VALUES (?,?,?,'manual',?,'手动修改') ON CONFLICT(research_id,platform) DO UPDATE SET
                status='manual',score=excluded.score,note='手动修改',sample_count=NULL,matching_count=NULL''',
                (research_id, platform, query, score))
    return get_results(path, research_id)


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


class TikTokRestricted(Exception):
    pass


def tiktok_restricted(text):
    text = text.casefold()
    if 'search results for too many requests' in text:
        return False
    return any(phrase in text for phrase in ('too many requests', 'too many attempts', 'access denied', 'verify to continue', 'verify you are human', 'try again later', '操作过于频繁', '请求过于频繁', '访问受限', '请完成验证', '验证你是真人'))


def search_input_verified(raw, query):
    try:
        result = json.loads(raw)
        data = result.get('data', {})
        return result.get('ok') is True and isinstance(data, dict) and data.get('verified') is True and data.get('actual') == query
    except (ValueError, TypeError, AttributeError):
        return False


def tiktok_search_matches(raw_url, query):
    try:
        value = json.loads(raw_url)
        if isinstance(value, dict) and 'data' in value: value = value['data']
        if isinstance(value, dict): value = value.get('url') or value.get('value') or ''
        if not isinstance(value, str): return False
    except (ValueError, TypeError):
        value = raw_url.strip()
    try:
        url = urlsplit(value.strip())
        return url.hostname in ('www.tiktok.com', 'tiktok.com') and url.path.rstrip('/') == '/search' and parse_qs(url.query).get('q', [''])[0].strip().casefold() == query.strip().casefold()
    except ValueError:
        return False


def capture(path, research_id, keyword, platform, *, session=None, close_session=True):
    if platform not in PLATFORMS or not isinstance(keyword, str) or not keyword.strip():
        raise ValueError('Valid platform and keyword required')
    query = keyword.strip() if platform == 'tiktok' else '#' + ''.join(keyword.split()).lstrip('#')
    url = 'https://www.tiktok.com/' if platform == 'tiktok' else 'https://www.instagram.com/explore/tags/' + quote(query[1:], safe='') + '/'
    initialize(path)
    directory = Path(path).resolve().parent / 'social-screenshots'
    directory.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex + '.png'
    session = session or 'social-' + uuid.uuid4().hex[:12]
    def command(*args):
        result = subprocess.run(['opencli.cmd', 'browser', *args, '--session', session], capture_output=True, text=True, timeout=90, encoding='utf-8', errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout)[-1500:])
        return result.stdout
    def check_restriction():
        if platform == 'tiktok':
            state = command('state', '--diagnostics')
            if tiktok_restricted(state):
                raise TikTokRestricted(state[-10000:])
    status, detail = 'failed', ''
    # Keep the cross-process search throttle separate from the application DB:
    # screenshots take minutes, and must not block queue and progress writes.
    lock_path = str(Path(path).resolve()) + f'.social-search-{platform}-lock.sqlite3'
    db = sqlite3.connect(lock_path, timeout=180, isolation_level=None)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS social_search_lock (id INTEGER PRIMARY KEY CHECK(id=1), finished REAL NOT NULL)')
        db.execute('INSERT OR IGNORE INTO social_search_lock VALUES (1, 0)')
        db.execute('BEGIN IMMEDIATE')
        last = db.execute('SELECT finished FROM social_search_lock WHERE id=1').fetchone()[0]
        time.sleep(max(0, 6 - (time.time() - last)))
        try:
            command('open', url)
            time.sleep(18 if platform == 'instagram' else 12)
            check_restriction()
            if platform == 'tiktok':
                selector = 'input[data-e2e="search-user-input"]'
                filled = command('fill', selector, query)
                if not search_input_verified(filled, query):
                    raise RuntimeError('TikTok 搜索框未成功输入关键词')
                command('click', 'button[data-e2e="search-box-button"]')
                time.sleep(6)
                check_restriction()
            time.sleep(12)
            if platform == 'tiktok' and not tiktok_search_matches(command('get', 'url'), query):
                raise RuntimeError('TikTok 未进入对应关键词的搜索结果页')
            state = command('state', '--diagnostics')
            if platform == 'tiktok' and tiktok_restricted(state): raise TikTokRestricted(state[-10000:])
            command('screenshot', str(directory / name))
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
        if isinstance(exc, TikTokRestricted): status = 'restricted'
        elif platform == 'tiktok':
            try:
                current_state = command('state', '--diagnostics')
                if tiktok_restricted(current_state): status, detail = 'restricted', current_state[-10000:]
            except Exception:
                pass
        name = None
    finally:
        db.close()
        if close_session:
            try:
                command('close')
            except Exception:
                pass
    record_capture(path, research_id, platform, query, name, status, detail)
    result = get_results(path, research_id)['platforms'][platform]
    result['attempt_status'] = status
    if status in ('failed', 'restricted'): result['attempt_error'] = detail
    return result


def close_session(session):
    subprocess.run(['opencli.cmd', 'browser', 'close', '--session', session], capture_output=True, text=True, timeout=90, encoding='utf-8', errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def capture_batch(path, items):
    """Capture missing evidence platform-by-platform in a shared browser session."""
    results = []
    for platform in ('instagram', 'tiktok'):
        session = 'social-' + uuid.uuid4().hex[:12]
        try:
            for research_id, keyword in items:
                previous = get_results(path, research_id)['platforms'].get(platform, {})
                if previous.get('screenshot') and previous.get('status') in ('captured', 'ok', 'scored'):
                    results.append({'research_id': research_id, 'platform': platform, 'reused': True, **previous})
                    continue
                result = capture(path, research_id, keyword, platform, session=session, close_session=False)
                results.append({'research_id': research_id, 'platform': platform, **result})
        finally:
            try:
                close_session(session)
            except Exception:
                pass
    return results
