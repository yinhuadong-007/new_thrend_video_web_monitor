"""Persistent screenshot jobs, executed by a separate local worker."""
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from . import social_research


def initialize(path):
    with sqlite3.connect(path, timeout=120) as db:
        db.execute('CREATE TABLE IF NOT EXISTS capture_jobs (id TEXT PRIMARY KEY, items TEXT NOT NULL, status TEXT NOT NULL, platform TEXT, keyword TEXT, done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL, failures INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT "", pid INTEGER, updated REAL NOT NULL)')
        db.execute("CREATE TABLE IF NOT EXISTS capture_platforms (job_id TEXT NOT NULL, platform TEXT NOT NULL, status TEXT NOT NULL, keyword TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL, failures INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '', PRIMARY KEY(job_id,platform))")


def get(path, job_id=None):
    initialize(path)
    with sqlite3.connect(path, timeout=120) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM capture_jobs ' + ('WHERE id=?' if job_id else 'ORDER BY updated DESC LIMIT 1'), (job_id,) if job_id else ()).fetchone()
        if not row: return None
        job = dict(row)
        job['platforms'] = {r['platform']: dict(r) for r in db.execute('SELECT platform,status,keyword,done,total,failures,detail FROM capture_platforms WHERE job_id=?', (job['id'],))}
        return job


def reconcile(path):
    job = get(path)
    if not job or job['status'] not in ('starting', 'running', 'stopping'): return job
    if job['pid'] is None and time.time() - job['updated'] < 30: return job
    alive = False
    if job['pid']:
        if os.name == 'nt':
            import ctypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x1000, False, job['pid'])
            if handle:
                code = ctypes.c_ulong()
                alive = bool(kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))) and code.value == 259
                kernel.CloseHandle(ctypes.c_void_p(handle))
        else:
            try:
                os.kill(job['pid'], 0)
                alive = True
            except OSError:
                pass
    if not alive:
        update(path, job['id'], status='interrupted', detail='后台任务已中断，请重新点击按钮继续采集')
        return get(path, job['id'])
    return job


def create(path, ids):
    if not isinstance(ids, list) or not ids or any(type(i) is not int or i <= 0 for i in ids) or len(ids) != len(set(ids)):
        raise ValueError('请选择有效的关键词')
    initialize(path)
    reconcile(path)
    with sqlite3.connect(path, timeout=120, isolation_level=None) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM capture_jobs WHERE status IN ('starting','running','stopping')").fetchone():
            raise ValueError('已有截图任务正在运行')
        items = []
        for i in ids:
            row = db.execute('SELECT keyword_name, active FROM keyword_research WHERE id=?', (i,)).fetchone()
            if not row or not row[1]: raise ValueError('关键词不存在或已取消入库')
            items.append([i, row[0]])
        job_id = uuid.uuid4().hex
        db.execute('INSERT INTO capture_jobs(id,items,status,total,updated) VALUES (?,?,?,?,?)', (job_id,json.dumps(items,ensure_ascii=False),'starting',len(items)*2,time.time()))
        db.executemany("INSERT INTO capture_platforms(job_id,platform,status,total) VALUES (?,?,?,?)", [(job_id, p, 'pending', len(items)) for p in ('instagram','tiktok')])
        db.execute('COMMIT')
    return get(path, job_id)


def update(path, job_id, **fields):
    fields['updated'] = time.time()
    with sqlite3.connect(path, timeout=120) as db:
        db.execute('UPDATE capture_jobs SET ' + ','.join(k+'=?' for k in fields) + ' WHERE id=?', (*fields.values(),job_id))


def terminate_worker(pid, job_id):
    if os.name == 'nt':
        if type(pid) is not int or pid <= 0 or len(job_id) != 32 or any(c not in '0123456789abcdef' for c in job_id):
            raise ValueError('Invalid capture process identity')
        script = (f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}'; "
                  f"if (-not $p -or $p.CommandLine -notmatch 'sitemap_monitor\\.capture_jobs' -or "
                  f"$p.CommandLine -notlike '*{job_id}*') {{ exit 3 }}; "
                  f"& taskkill.exe /PID {pid} /T /F; exit $LASTEXITCODE")
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise RuntimeError('无法确认或停止后台进程，请刷新页面检查状态')
    else:
        import signal
        os.killpg(pid, signal.SIGKILL)


def stop(path, job_id):
    initialize(path)
    with sqlite3.connect(path, timeout=120, isolation_level=None) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT status,pid FROM capture_jobs WHERE id=?', (job_id,)).fetchone()
        if not row or row[0] != 'running' or not row[1]:
            raise ValueError('当前任务不可停止，请刷新状态后重试')
        db.execute("UPDATE capture_jobs SET status='stopping',updated=? WHERE id=?", (time.time(), job_id))
        db.execute('COMMIT')
    try:
        terminate_worker(row[1], job_id)
    except Exception:
        update(path, job_id, status='running', detail='停止失败，请重试')
        raise
    with sqlite3.connect(path, timeout=120) as db:
        db.execute("UPDATE capture_platforms SET status='interrupted', keyword='' WHERE job_id=? AND status IN ('running','pending')", (job_id,))
        db.execute("UPDATE capture_jobs SET status='interrupted', detail='用户停止采集', keyword='', updated=? WHERE id=?", (time.time(), job_id))
    return get(path, job_id)


def launch(path, job_id):
    try:
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'DETACHED_PROCESS', 0)
        p = subprocess.Popen([sys.executable, '-m', 'sitemap_monitor.capture_jobs', str(Path(path).resolve()), job_id], cwd=str(Path(__file__).resolve().parent.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, start_new_session=(os.name != 'nt'))
        update(path, job_id, pid=p.pid)
    except Exception as exc:
        update(path, job_id, status='failed', detail=str(exc))
        raise


def update_platform(path, job_id, platform, **fields):
    with sqlite3.connect(path, timeout=120, isolation_level=None) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('UPDATE capture_platforms SET ' + ','.join(k+'=?' for k in fields) + ' WHERE job_id=? AND platform=?', (*fields.values(), job_id, platform))
        db.execute("""UPDATE capture_jobs SET done=(SELECT COALESCE(SUM(done),0) FROM capture_platforms WHERE job_id=?),
            failures=(SELECT COALESCE(SUM(failures),0) FROM capture_platforms WHERE job_id=?), updated=? WHERE id=?""", (job_id, job_id, time.time(), job_id))
        db.execute('COMMIT')


def run(path, job_id):
    job = get(path, job_id)
    items = json.loads(job['items'])
    update(path, job_id, status='running', pid=os.getpid())

    def worker(platform):
        session = 'social-' + uuid.uuid4().hex[:12]
        done = failures = 0
        try:
            update_platform(path, job_id, platform, status='running')
            for research_id, keyword in items:
                update_platform(path, job_id, platform, keyword=keyword)
                previous = social_research.get_results(path, research_id)['platforms'].get(platform, {})
                homepage_capture = platform == 'tiktok' and ('main-content-homepage' in previous.get('detail', '') or social_research.tiktok_restricted(previous.get('detail', '')))
                if not (previous.get('screenshot') and previous.get('status') in ('captured', 'ok', 'scored') and not homepage_capture):
                    for attempt in range(1, 6):
                        result = social_research.capture(path, research_id, keyword, platform, session=session, close_session=False)
                        if platform != 'tiktok' or result.get('attempt_status') != 'restricted': break
                        if attempt == 5:
                            update_platform(path, job_id, platform, status='failed', failures=failures + 1, detail='TikTok 访问受限，已尝试 5 次')
                            return
                        update_platform(path, job_id, platform, detail=f'TikTok 访问受限（第 {attempt}/5 次），等待 5 分钟后重试')
                        time.sleep(300)
                        update_platform(path, job_id, platform, detail='')
                    if result.get('attempt_status') != 'captured': failures += 1
                done += 1
                update_platform(path, job_id, platform, done=done, failures=failures)
            update_platform(path, job_id, platform, status='failed' if failures else 'complete', keyword='')
        except Exception as exc:
            update_platform(path, job_id, platform, status='failed', detail=str(exc), failures=failures + 1)
        finally:
            try: social_research.close_session(session)
            except Exception: pass

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(worker, ('instagram', 'tiktok')))
        job = get(path, job_id)
        problems = [p['detail'] for p in job['platforms'].values() if p['status'] == 'failed' and p['detail']]
        update(path, job_id, status='failed' if job['failures'] else 'complete', keyword='', detail='；'.join(problems))
    except Exception as exc:
        update(path, job_id, status='failed', detail=str(exc))


if __name__ == '__main__':
    run(sys.argv[1], sys.argv[2])
