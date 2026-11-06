"""Shared, persistent capture filters and keyword selection."""
import json
import sqlite3
from datetime import datetime

from . import keyword_research


def read(path):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS shared_filters (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)")
        row = db.execute("SELECT value FROM shared_filters WHERE id=1").fetchone()
    return json.loads(row[0]) if row else None


def save(path, value):
    if not isinstance(value, dict) or set(value) != {'start', 'end', 'time_basis', 'include_popliqo', 'status'}:
        raise ValueError('Invalid filters')
    if value['time_basis'] not in ('earliest', 'latest') or type(value['include_popliqo']) is not bool or value['status'] not in ('active', 'all', 'inactive'):
        raise ValueError('Invalid filters')
    try:
        start = datetime.fromisoformat(value['start'].replace('Z', '+00:00'))
        end = datetime.fromisoformat(value['end'].replace('Z', '+00:00'))
        if start.tzinfo is None or end.tzinfo is None or start > end:
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Invalid filter dates')
    read(path)
    with sqlite3.connect(path) as db:
        db.execute('INSERT OR REPLACE INTO shared_filters(id,value) VALUES(1,?)', (json.dumps(value),))
    return value


def selected_ids(monitor, value):
    start = datetime.fromisoformat(value['start'].replace('Z', '+00:00'))
    end = datetime.fromisoformat(value['end'].replace('Z', '+00:00'))
    inventory = monitor.get_template_inventory(start=start, end=end, time_basis=value['time_basis'],
        include_popliqo=value['include_popliqo'], inventory_date_fallback=True)
    with monitor._connection() as connection:
        names = monitor._known_keyword_names(connection)
        merges = monitor._keyword_merge_map(connection)
    allowed = {monitor._keyword_match_key(g['keyword_name']) for g in inventory['groups']}
    if value['status'] == 'inactive':
        return []
    return [row['id'] for row in keyword_research.list_results(monitor.database_path) if row['active']
        and monitor._keyword_match_key(monitor._resolve_keyword_name(row['keyword_name'], names, merges)) in allowed]
