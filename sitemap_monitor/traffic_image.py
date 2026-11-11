"""Persist and capture per-site traffic chart images."""
from __future__ import annotations
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from PIL import Image, UnidentifiedImageError

MAX_BYTES = 8 * 1024 * 1024

def normalize_image(data: bytes) -> bytes:
    if not data or len(data) > MAX_BYTES:
        raise ValueError('图片为空或超过 8 MB。')
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in {'PNG', 'JPEG', 'WEBP', 'GIF'}:
                raise ValueError('请上传 PNG、JPEG、WebP 或 GIF 图片。')
            if image.width * image.height > 25_000_000:
                raise ValueError('图片尺寸过大。')
            image.load()
            result = io.BytesIO()
            image.convert('RGB').save(result, format='PNG')
            return result.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError('图片无效或无法读取。') from exc

def initialize(db):
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS site_traffic_images (site_id INTEGER PRIMARY KEY, image BLOB NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
        conn.execute('CREATE TABLE IF NOT EXISTS reference_traffic_images (name TEXT PRIMARY KEY, image BLOB NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')


def get_reference(db, name):
    with sqlite3.connect(db) as conn:
        row = conn.execute('SELECT image FROM reference_traffic_images WHERE name=?', (name,)).fetchone()
        return row[0] if row else None


def save_reference(db, name, data):
    normalized = normalize_image(data)
    with sqlite3.connect(db) as conn:
        conn.execute('INSERT INTO reference_traffic_images(name,image,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) ON CONFLICT(name) DO UPDATE SET image=excluded.image,updated_at=excluded.updated_at', (name, normalized))

def save(db, site_id, data):
    normalized = normalize_image(data)
    with sqlite3.connect(db) as conn:
        if conn.execute('SELECT 1 FROM sites WHERE id=?', (site_id,)).fetchone() is None:
            raise ValueError('站点不存在。')
        conn.execute('INSERT INTO site_traffic_images(site_id,image,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) ON CONFLICT(site_id) DO UPDATE SET image=excluded.image, updated_at=excluded.updated_at', (site_id, normalized))


def save_if_missing(db, site_id, data):
    normalized = normalize_image(data)
    with sqlite3.connect(db) as conn:
        cursor = conn.execute('INSERT INTO site_traffic_images(site_id,image,updated_at) SELECT ?,?,CURRENT_TIMESTAMP WHERE EXISTS (SELECT 1 FROM sites WHERE id=?) ON CONFLICT(site_id) DO NOTHING', (site_id, normalized, site_id))
        return cursor.rowcount == 1

def get(db, site_id):
    with sqlite3.connect(db) as conn:
        row = conn.execute('SELECT i.image FROM site_traffic_images i JOIN sites s ON s.id=i.site_id WHERE i.site_id=?', (site_id,)).fetchone()
        return row[0] if row else None

def delete(db, site_id):
    with sqlite3.connect(db) as conn:
        conn.execute('DELETE FROM site_traffic_images WHERE site_id=?', (site_id,))

class TrafficSession:
    def __init__(self):
        executable = shutil.which('opencli.cmd' if os.name == 'nt' else 'opencli')
        if not executable:
            raise ValueError('未找到 OpenCLI，请先安装并连接浏览器。')
        self.command = [executable]
        if os.name == 'nt':
            node = shutil.which('node.exe')
            entry = Path(executable).parent / 'node_modules' / '@jackwener' / 'opencli' / 'dist' / 'src' / 'main.js'
            if not node or not entry.is_file():
                raise ValueError('OpenCLI 安装不完整，请重新安装。')
            self.command = [node, str(entry)]
        self.session = 'traffic-' + uuid.uuid4().hex[:12]

    def run(self, *args):
        try:
            result = subprocess.run([*self.command, 'browser', '--session', self.session, *args], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=45)
            payload = json.loads(result.stdout.strip())
            if result.returncode or not payload.get('ok'):
                raise ValueError(payload.get('error', {}).get('message', '浏览器操作失败'))
            return payload.get('data')
        except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
            raise ValueError('OpenCLI 连接或操作失败，请检查浏览器连接。') from exc

    def __enter__(self):
        try:
            self.run('open', 'https://traffic.cv/')
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *args):
        try: self.run('close')
        except ValueError: pass

    def capture(self, domain: str) -> bytes:
        try:
            domain = domain.encode('idna').decode('ascii').lower()
        except (AttributeError, UnicodeError) as exc:
            raise ValueError('站点域名无效。') from exc
        if len(domain) > 253 or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', domain) or '..' in domain:
            raise ValueError('站点域名无效。')
        search = self.run('eval', "document.querySelector('input[aria-label^=\"Enter a domain\"]') ? 'report' : 'home'")
        if search == 'report':
            self.run('fill', 'input[aria-label^="Enter a domain"]', domain)
            self.run('click', 'main form button[type=submit]')
        else:
            self.run('fill', 'input[aria-label="Domain to analyze"]', domain, '--nth', '0')
            self.run('click', 'main form button[type=submit]', '--nth', '0')
        js = """(()=>{
          const h1=document.querySelector('main h1');
          const headings=[...document.querySelectorAll('main h2')];
          const section=name=>headings.find(h=>h.textContent.trim().toLowerCase()===name)?.closest('section');
          const visits=section('visits over time'), regions=section('top regions'), keywords=section('top keywords');
          const sources=[...document.querySelectorAll('main section')].find(s=>
            [...s.querySelectorAll('h2')].some(h=>h.textContent.trim().toLowerCase()==='traffic sources') && s.getBoundingClientRect().width>0);
          if(!h1||!visits?.querySelector('svg.recharts-surface')||!sources)return null;
          const title=h1.parentElement.getBoundingClientRect();
          const header=h1.closest('.container')?.getBoundingClientRect();
          const cards=[visits,sources,regions,keywords].filter(Boolean).map(e=>e.getBoundingClientRect());
          if(!header||cards.some(r=>r.width<=0||r.height<=0))return null;
          const left=Math.min(...cards.map(r=>r.left)), right=Math.max(...cards.map(r=>r.right));
          const top=Math.min(title.top, h1.closest('.container').querySelector('aside')?.getBoundingClientRect().top ?? title.top);
          const bottom=Math.max(...cards.map(r=>r.bottom));
          return {x:left+scrollX,y:top+scrollY,width:right-left,height:bottom-top,
            viewportWidth:innerWidth,viewportHeight:innerHeight,domain:h1.textContent.trim()};
        })()"""
        rect = None
        for _ in range(15):
            rect = self.run('eval', js)
            if isinstance(rect, str):
                try: rect = json.loads(rect)
                except ValueError: rect = None
            if isinstance(rect, dict) and rect.get('domain', '').lower().removeprefix('www.') == domain.removeprefix('www.'):
                break
            time.sleep(2)
        else:
            raise ValueError('未找到完整流量报告，可能暂无数据。')
        time.sleep(1)
        self.run('eval', "(()=>{const style=document.createElement('style');style.textContent='.recharts-tooltip-wrapper{visibility:hidden!important}';document.head.appendChild(style);return true})()")
        rect = self.run('eval', js)
        if isinstance(rect, str): rect = json.loads(rect)
        if not rect or rect['domain'].lower().removeprefix('www.') != domain.removeprefix('www.') or rect['x'] < 0 or rect['y'] < 0 or rect['width'] <= 0 or rect['height'] <= 0:
            raise ValueError('流量报告未完整加载，无法截图。')
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / 'report-viewport.png')
            current = rect['y']
            end = rect['y'] + rect['height']
            result = None
            while current < end - 0.5:
                scroll_target = max(0, int(current - 80))
                position = self.run('eval', f'(()=>{{window.scrollTo(0,{scroll_target});return {{x:scrollX,y:scrollY}}}})()')
                if isinstance(position, str): position = json.loads(position)
                visible_y = current - position['y']
                if visible_y < 0 or visible_y >= rect['viewportHeight']:
                    raise ValueError('无法完整显示流量报告。')
                self.run('screenshot', path)
                with Image.open(path) as image:
                    sx, sy = image.width / rect['viewportWidth'], image.height / rect['viewportHeight']
                    if result is None:
                        result = Image.new('RGB', (round(rect['width']*sx), round(rect['height']*sy)))
                    next_y = min(end, position['y'] + rect['viewportHeight'])
                    if next_y <= current:
                        raise ValueError('无法完整截取流量报告。')
                    left = round((rect['x'] - position['x']) * sx)
                    top = round(visible_y * sy)
                    bottom = round((next_y - position['y']) * sy)
                    if left < 0 or left + result.width > image.width or bottom > image.height:
                        raise ValueError('流量报告超出截图范围。')
                    segment = image.crop((left, top, left + result.width, bottom))
                    result.paste(segment, (0, round((current - rect['y']) * sy)))
                    current = next_y
            out = io.BytesIO()
            result.save(out, format='PNG')
            return out.getvalue()


def capture_chart(domain: str) -> bytes:
    with TrafficSession() as session:
        return session.capture(domain)
