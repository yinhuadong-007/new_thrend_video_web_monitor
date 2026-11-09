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

def save(db, site_id, data):
    normalized = normalize_image(data)
    with sqlite3.connect(db) as conn:
        if conn.execute('SELECT 1 FROM sites WHERE id=?', (site_id,)).fetchone() is None:
            raise ValueError('站点不存在。')
        conn.execute('INSERT INTO site_traffic_images(site_id,image,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) ON CONFLICT(site_id) DO UPDATE SET image=excluded.image, updated_at=excluded.updated_at', (site_id, normalized))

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
        js = "(()=>{const h=[...document.querySelectorAll('h2')].find(e=>e.textContent.trim().toLowerCase()==='visits over time');const s=h&&h.closest('section');if(!s||!s.querySelector('svg.recharts-surface'))return null;s.scrollIntoView({block:'center'});const r=s.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,viewportWidth:innerWidth,viewportHeight:innerHeight,domain:document.querySelector('main h1')?.textContent?.trim()};})()"
        rect = None
        for _ in range(15):
            rect = self.run('eval', js)
            if isinstance(rect, str):
                try: rect = json.loads(rect)
                except ValueError: rect = None
            if isinstance(rect, dict) and rect.get('domain', '').lower() == domain.lower():
                break
            time.sleep(2)
        else:
            raise ValueError('未找到该域名的流量趋势图，可能暂无数据。')
        time.sleep(1)
        self.run('eval', "(()=>{document.querySelectorAll('.recharts-tooltip-wrapper').forEach(e=>e.style.visibility='hidden');return true})()")
        rect = self.run('eval', js)
        if isinstance(rect, str): rect = json.loads(rect)
        if not rect or rect['x'] < 0 or rect['y'] < 0 or rect['x'] + rect['width'] > rect['viewportWidth'] or rect['y'] + rect['height'] > rect['viewportHeight']:
            raise ValueError('流量图未完整显示，无法截图。')
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / 'viewport.png')
            self.run('screenshot', path)
            with Image.open(path) as image:
                sx, sy = image.width / rect['viewportWidth'], image.height / rect['viewportHeight']
                box = (round(rect['x']*sx), round(rect['y']*sy), round((rect['x']+rect['width'])*sx), round((rect['y']+rect['height'])*sy))
                out = io.BytesIO()
                image.crop(box).save(out, format='PNG')
                return out.getvalue()


def capture_chart(domain: str) -> bytes:
    with TrafficSession() as session:
        return session.capture(domain)
