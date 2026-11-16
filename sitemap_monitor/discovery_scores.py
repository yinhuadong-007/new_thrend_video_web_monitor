"""Explainable site discovery scoring, using crawl times rather than sitemap dates."""
import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from . import keyword_research, social_research

DEFAULTS = dict(window_days=30, valid_threshold=7, low_threshold=4, high=3, low=1,
                penalty=1, grace_hours=24, decay_days=6, prior_count=5, prior_score=6)


def validate_parameters(values):
    if not isinstance(values, dict) or set(values) - set(DEFAULTS):
        raise ValueError('评分参数无效')
    p = {**DEFAULTS, **values}
    for key, value in p.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError('评分参数必须为有效数字')
    if not (0 <= p['low_threshold'] <= p['valid_threshold'] <= 10 and
            0 <= p['low'] <= p['high'] and p['penalty'] >= 0 and
            p['grace_hours'] >= 0 and p['decay_days'] > 0 and
            p['window_days'] > 0 and 0 <= p['prior_score'] <= 10 and
            p['prior_count'] >= 0 and int(p['prior_count']) == p['prior_count']):
        raise ValueError('评分参数超出允许范围')
    return p


def parse(value):
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (AttributeError, ValueError, TypeError):
        return None


def calculate(rows, start, end, p):
    start, end = parse(start), parse(end)
    groups = {}
    for row in rows:
        groups.setdefault(row['keyword'].casefold(), []).append(row)
    result = {}
    for group in groups.values():
        reliable = [parse(r['first']) for r in group if r['verified'] and parse(r['first'])]
        earliest = min(reliable) if reliable else None
        uncertain = any(not r['verified'] or not parse(r['first']) for r in group)
        for row in group:
            first = parse(row['first'])
            # Unknown dates must remain visible, but cannot be assigned to a window.
            if first and not start <= first <= end:
                continue
            site = result.setdefault(row['site_id'], dict(points=0, bonus=0, deduction=0, valid=0, low=0,
                scored=0, classified=0, candidates=0, pending_score=0, pending_review=0, score_sum=0, details=[]))
            site['candidates'] += 1
            score = row['score']
            in_popliqo = row.get('in_popliqo', False)
            reason = row.get('reason', '')
            points = None
            if not row['verified'] or first is None:
                status = '待核查'
                reason = reason or '首次抓取时间或关键词身份不可靠'
            elif score is None and not in_popliqo:
                status = '待评分'
            elif in_popliqo or score >= p['valid_threshold']:
                status = '有效发现'
                if uncertain or earliest is None:
                    status, reason = '待核查', '存在可能更早的未知历史或未确认归并'
                else:
                    elapsed = (first - earliest).total_seconds() / 3600
                    points = p['low'] + (p['high'] - p['low']) * max(0, 1 - max(elapsed - p['grace_hours'], 0) / (p['decay_days'] * 24))
                    site['bonus'] += points
                    site['valid'] += 1
            elif score < p['low_threshold']:
                status, points = '低质量', -p['penalty']
                site['low'] += 1
                site['deduction'] += p['penalty']
            else:
                status, points = '中间状态', 0
            if status == '待核查': site['pending_review'] += 1
            if status == '待评分': site['pending_score'] += 1
            if (score is not None or in_popliqo) and row['verified']:
                site['classified'] += 1
                if status == '待核查' and (in_popliqo or score >= p['valid_threshold']):
                    site['valid'] += 1
            if score is not None and row['verified']:
                site['scored'] += 1
                site['score_sum'] += score
            site['details'].append({**row, 'status': status, 'reason': reason, 'points': points,
                                    'earliest': earliest.isoformat() if earliest else None,
                                    'delay_hours': (first - earliest).total_seconds()/3600 if first and earliest else None})
    for site in result.values():
        site['points'] = site['bonus'] - site['deduction']
        n = site['scored']
        site['mean'] = site['score_sum'] / n if n else None
        site['adjusted_mean'] = ((site['score_sum'] + p['prior_count'] * p['prior_score']) / (n + p['prior_count'])) if n else None
        classified = site['classified']
        site['valid_ratio'] = site['valid'] / classified if classified else None
        site['low_ratio'] = site['low'] / classified if classified else None
    return result


def refresh(monitor, values=None):
    p = validate_parameters(values or {})
    keyword_research.connect(monitor.database_path).close()
    social_research.initialize(monitor.database_path)
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=p['window_days'])
    with closing(monitor._connection()) as db, db:
        merges = monitor._keyword_merge_map(db)
        known = monitor._known_keyword_names(db)
        reference_keys = {monitor._keyword_match_key(monitor._resolve_keyword_name(
            row['keyword_name'] or row['slug'], known, merges, slug=row['slug']))
            for row in db.execute("SELECT keyword_name, slug FROM popliqo_reference_templates WHERE label='template' OR (status='pending' AND kind='template')")}
        def confirmed_name(name):
            name = ' '.join(name.split())
            visited = set()
            while name.casefold() in merges:
                key = name.casefold()
                if key in visited:
                    raise ValueError('关键词合并关系存在循环')
                visited.add(key)
                name = merges[key]
            return name
        records = db.execute('''SELECT i.*, c.finished_at, c.is_baseline, t.label AS reviewed
          FROM template_inventory_links i LEFT JOIN seen_urls s ON s.site_id=i.site_id AND s.url=i.url
          LEFT JOIN crawls c ON c.id=s.first_seen_crawl_id AND c.site_id=i.site_id AND c.status='success'
          LEFT JOIN url_analysis_tags t ON t.normalized_url=i.normalized_url''').fetchall()
        research = db.execute('''SELECT k.keyword_name, k.id, s.platform, s.score FROM keyword_research k
          LEFT JOIN social_research s ON s.research_id=k.id WHERE k.active=1''').fetchall()
        scores = {}
        for r in research:
            name = confirmed_name(r['keyword_name']).casefold()
            scores.setdefault(name, {}).setdefault(r['id'], {})[r['platform']] = r['score']
        groups = {}
        for r in records:
            name = confirmed_name(r['keyword_name'])
            key = (r['site_id'], name.casefold())
            item = groups.setdefault(key, dict(site_id=r['site_id'], keyword=name, first=None, verified=True, urls=[], reason=''))
            item['urls'].append(r['url'])
            instant = parse(r['finished_at'])
            if not instant or r['is_baseline'] or r['reviewed'] != 'template':
                item['verified'] = False
                item['reason'] = '基线页面、首次抓取缺失或模板身份未核实'
            if instant and (not item['first'] or instant < parse(item['first'])):
                item['first'] = instant.isoformat()
        rows = []
        for item in groups.values():
            match_name = monitor._resolve_keyword_name(item['keyword'], known, merges)
            match_key = monitor._keyword_match_key(match_name)
            item['in_popliqo'] = bool(match_key) and match_key in reference_keys
            variants = scores.get(item['keyword'].casefold(), {})
            complete = [s for s in variants.values() if s.get('tiktok') is not None and s.get('instagram') is not None]
            item['score'] = (sum(complete[0][x] for x in social_research.PLATFORMS) / 20) if len(complete) == 1 else None
            rows.append(item)
        site_scores = calculate(rows, start.isoformat(), now.isoformat(), p)
        for site in db.execute('SELECT id, created_at FROM sites'):
            if site['id'] in site_scores:
                created = parse(site['created_at'])
                site_scores[site['id']]['monitor_days'] = max(0, (now - created).total_seconds() / 86400) if created else None
        result = dict(calculated_at=now.isoformat(), window_start=start.isoformat(), window_end=now.isoformat(),
                      parameters=p, version=1, sites=site_scores)
        db.execute('CREATE TABLE IF NOT EXISTS discovery_score_snapshot (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO discovery_score_snapshot VALUES (1, ?)', (json.dumps(result, ensure_ascii=False),))
    return visible_snapshot(monitor, result)


def visible_snapshot(monitor, result):
    if result is None:
        return None
    enabled = {str(site['id']) for site in monitor.list_sites() if site['enabled']}
    sites = {str(site_id): dict(value) for site_id, value in result['sites'].items() if str(site_id) in enabled}
    scored_sites = [value for value in sites.values() if value['classified']]
    for item in scored_sites:
        item['rank'] = 1 + sum(other['points'] > item['points'] for other in scored_sites)
        item['rank_tied'] = sum(other['points'] == item['points'] for other in scored_sites) > 1
    return {**result, 'sites': sites}


def snapshot(monitor):
    with closing(monitor._connection()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS discovery_score_snapshot (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
        row = db.execute('SELECT data FROM discovery_score_snapshot WHERE id=1').fetchone()
        result = json.loads(row[0]) if row else None
    return visible_snapshot(monitor, result)
