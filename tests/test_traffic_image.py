import io
import re
import json
import shutil
import subprocess
import pytest
from PIL import Image
from sitemap_monitor.web import create_app

def test_site_image_upload_roundtrip_and_validation(tmp_path):
    app = create_app(tmp_path / 'monitor.db')
    client = app.test_client()
    image = io.BytesIO()
    Image.new('RGB', (20, 10), 'red').save(image, 'PNG')
    image.seek(0)
    response = client.post('/api/sites/1/traffic-image', data={'image': (image, 'chart.png')})
    assert response.status_code == 200
    assert client.get('/api/sites/1/traffic-image').mimetype == 'image/png'
    assert client.post('/api/sites/1/traffic-image', data={'image': (io.BytesIO(b'invalid'), 'bad.png')}).status_code == 400
    assert client.get('/api/sites/1/traffic-image').status_code == 200
    assert client.get('/api/sites/999999/traffic-image').status_code == 404

def test_capture_uses_only_domain_and_keeps_old_image_on_failure(tmp_path, monkeypatch):
    from sitemap_monitor import traffic_image
    app = create_app(tmp_path / 'monitor.db')
    client = app.test_client()
    seen = []
    def capture(domain):
        seen.append(domain)
        out = io.BytesIO()
        Image.new('RGB', (20, 10), 'blue').save(out, 'PNG')
        return out.getvalue()
    monkeypatch.setattr(traffic_image, 'capture_chart', capture)
    assert client.post('/api/sites/1/traffic-image/capture').status_code == 200
    assert seen == ['genematic.ai']
    original = client.get('/api/sites/1/traffic-image').data
    def fail(domain):
        raise ValueError('没有流量图')
    monkeypatch.setattr(traffic_image, 'capture_chart', fail)
    assert client.post('/api/sites/1/traffic-image/capture').status_code == 502
    assert client.get('/api/sites/1/traffic-image').data == original


def test_capture_stitches_complete_report_beyond_viewport(monkeypatch):
    from sitemap_monitor import traffic_image
    session = traffic_image.TrafficSession.__new__(traffic_image.TrafficSession)
    calls = []
    report = {'x': 20, 'y': 100, 'width': 200, 'height': 400,
              'viewportWidth': 300, 'viewportHeight': 300, 'domain': 'example.com'}
    def run(*args):
        calls.append(args)
        if args[0] == 'eval':
            if 'Enter a domain' in args[1]: return 'home'
            if 'tooltip-wrapper' in args[1]: return True
            if 'window.scrollTo(0,' in args[1]:
                return {'x': 0, 'y': int(re.search(r'scrollTo\(0,(\d+)\)', args[1]).group(1))}
            return report
        if args[0] == 'screenshot':
            Image.new('RGB', (600, 600), 'white').save(args[1], 'PNG')
    session.run = run
    monkeypatch.setattr(traffic_image.time, 'sleep', lambda _: None)
    result = Image.open(io.BytesIO(session.capture('example.com')))
    assert result.size == (400, 800)
    assert sum(call[0] == 'screenshot' for call in calls) >= 2


def test_capture_accepts_report_when_www_is_canonicalized(monkeypatch):
    from sitemap_monitor import traffic_image
    session = traffic_image.TrafficSession.__new__(traffic_image.TrafficSession)
    report = {'x': 0, 'y': 100, 'width': 200, 'height': 100,
              'viewportWidth': 300, 'viewportHeight': 300, 'domain': 'example.com'}
    def run(*args):
        if args[0] == 'eval':
            if 'Enter a domain' in args[1]: return 'home'
            if 'tooltip-wrapper' in args[1]: return True
            if 'window.scrollTo(0,' in args[1]: return {'x': 0, 'y': 20}
            return report
        if args[0] == 'screenshot': Image.new('RGB', (300, 300), 'white').save(args[1], 'PNG')
    session.run = run
    monkeypatch.setattr(traffic_image.time, 'sleep', lambda _: None)
    assert Image.open(io.BytesIO(session.capture('www.example.com'))).size == (200, 100)


def test_zero_traffic_report_without_regions_is_captured(monkeypatch):
    from sitemap_monitor import traffic_image
    if not shutil.which('node'):
        pytest.skip('Node.js is unavailable')
    session = traffic_image.TrafficSession.__new__(traffic_image.TrafficSession)
    dom = r"""
const rect=(x,y,w,h)=>({left:x,top:y,right:x+w,bottom:y+h,width:w,height:h});
function make(name,r,chart=false){
 const heading={textContent:name,closest:()=>section};
 const section={getBoundingClientRect:()=>r,querySelector:()=>chart?{}:null,querySelectorAll:()=>[heading]};
 return {heading,section};
}
const a=make('Visits Over Time',rect(10,150,100,80),true);
const b=make('Traffic Sources',rect(110,150,100,80));
const c=make('Top Keywords',rect(110,250,100,70));
const container={getBoundingClientRect:()=>rect(10,20,200,100),querySelector:()=>null};
const title={textContent:'aiphotoanimator.ai',parentElement:{getBoundingClientRect:()=>rect(10,20,100,30)},closest:()=>container};
const document={querySelector:()=>title,querySelectorAll:s=>s==='main h2'?[a.heading,b.heading,c.heading]:[a.section,b.section,c.section]};
const scrollX=0,scrollY=0,innerWidth=300,innerHeight=500;
"""
    def run(*args):
        if args[0] == 'eval':
            if 'Enter a domain' in args[1]: return 'home'
            if 'tooltip-wrapper' in args[1]: return True
            if 'window.scrollTo(0,' in args[1]: return {'x': 0, 'y': 0}
            result = subprocess.run(['node', '-e', dom + '\nconsole.log(JSON.stringify(' + args[1] + '));'],
                                    capture_output=True, text=True, encoding='utf-8', check=True)
            return json.loads(result.stdout)
        if args[0] == 'screenshot': Image.new('RGB', (300, 500), 'white').save(args[1], 'PNG')
    session.run = run
    monkeypatch.setattr(traffic_image.time, 'sleep', lambda _: None)
    assert Image.open(io.BytesIO(session.capture('aiphotoanimator.ai'))).size == (200, 300)
