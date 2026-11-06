import json
import sqlite3
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlsplit

LIMITS = {'demand': 30, 'appeal': 20, 'feasibility': 20, 'competition': 15, 'timing': 15}

def key_for(name):
    return ' '.join(unicodedata.normalize('NFKC', name).casefold().split())

def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('''CREATE TABLE IF NOT EXISTS keyword_research (
        id INTEGER PRIMARY KEY, keyword_key TEXT NOT NULL, keyword_name TEXT NOT NULL,
        score INTEGER NOT NULL, scores TEXT NOT NULL, analysis TEXT NOT NULL, sources TEXT NOT NULL,
        created_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, archived_at TEXT)''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS keyword_research_active_key ON keyword_research(keyword_key) WHERE active = 1')
    db.commit()
    return db

def list_results(path, *, recent_days=None):
    with connect(path) as db:
        if recent_days is None:
            rows = db.execute('SELECT * FROM keyword_research ORDER BY active DESC, score DESC, created_at DESC, id DESC').fetchall()
        else:
            rows = db.execute("SELECT * FROM keyword_research WHERE julianday(created_at) > julianday('now', ?) AND julianday(created_at) <= julianday('now') ORDER BY active DESC, score DESC, created_at DESC, id DESC", (f'-{recent_days} days',)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item['active'] = bool(item['active'])
        item['scores'] = json.loads(item['scores'])
        item['sources'] = json.loads(item['sources'])
        result.append(item)
    return result

def save_result(path, data):
    if not isinstance(data, dict): raise ValueError('A JSON object is required.')
    name, score, scores = data.get('keyword_name'), data.get('score'), data.get('scores')
    if not isinstance(name, str) or not name.strip(): raise ValueError('Keyword name is required.')
    if type(score) is not int or not 0 <= score <= 100: raise ValueError('Score must be an integer between 0 and 100.')
    if not isinstance(scores, dict) or set(scores) != set(LIMITS) or any(type(scores[k]) is not int or not 0 <= scores[k] <= v for k,v in LIMITS.items()) or sum(scores.values()) != score:
        raise ValueError('Five valid component scores must add up to the total.')
    analysis, sources = data.get('analysis'), data.get('sources')
    if not isinstance(analysis, str) or not analysis.strip(): raise ValueError('Analysis is required.')
    if not isinstance(sources, list) or not sources or any(not isinstance(x, str) or urlsplit(x).scheme not in ('http','https') or not urlsplit(x).netloc for x in sources): raise ValueError('At least one valid source URL is required.')
    now = datetime.now(timezone.utc).isoformat()
    with connect(path) as db:
        try:
            cursor = db.execute('INSERT INTO keyword_research(keyword_key,keyword_name,score,scores,analysis,sources,created_at) VALUES (?,?,?,?,?,?,?)', (key_for(name), name.strip(), score, json.dumps(scores), analysis.strip(), json.dumps(sources), now))
        except sqlite3.IntegrityError as exc:
            raise FileExistsError('This keyword is already archived.') from exc
        return cursor.lastrowid

def create_social_pending(path, name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Keyword name is required.')
    with connect(path) as db:
        try:
            cursor = db.execute('INSERT INTO keyword_research(keyword_key,keyword_name,score,scores,analysis,sources,created_at) VALUES (?,?,?,?,?,?,?)',
                (key_for(name), name.strip(), 0, json.dumps({key: 0 for key in LIMITS}), '新版社交平台截图评分待验证', '[]', datetime.now(timezone.utc).isoformat()))
        except sqlite3.IntegrityError as exc:
            raise FileExistsError('This keyword is already archived.') from exc
        return cursor.lastrowid

def unarchive(path, item_id):
    with connect(path) as db:
        cursor = db.execute('UPDATE keyword_research SET active=0, archived_at=? WHERE id=? AND active=1', (datetime.now(timezone.utc).isoformat(), item_id))
        return bool(cursor.rowcount)
