import io
import shutil
import subprocess
from pathlib import Path
import pytest
from PIL import Image
from sitemap_monitor.web import create_app


def test_popliqo_card_uses_reference_crawls_and_own_image(tmp_path, monkeypatch):
    from sitemap_monitor import traffic_image
    app = create_app(tmp_path / 'monitor.db')
    monitor = app.config['MONITOR']
    with monitor._connection() as db:
        db.execute("INSERT INTO popliqo_reference_crawls(started_at,finished_at,status,total_links,new_links) VALUES ('2026-11-10T00:00:00+00:00','2026-11-10T00:01:00+00:00','success',71,3)")
    client = app.test_client()
    info = client.get('/api/popliqo-card').get_json()
    assert info['total_links'] == 71 and info['new_links'] == 3
    assert info['has_traffic_image'] is False
    data = io.BytesIO()
    Image.new('RGB', (4, 4), 'red').save(data, 'PNG')
    data.seek(0)
    assert client.post('/api/popliqo-card/traffic-image', data={'image': (data, 'test.png')}).status_code == 200
    original = client.get('/api/popliqo-card/traffic-image').data
    assert original and client.get('/api/popliqo-card').json['has_traffic_image'] is True
    def fail(domain):
        assert domain == 'popliqo.com'
        raise ValueError('capture failed')
    monkeypatch.setattr(traffic_image, 'capture_chart', fail)
    assert client.post('/api/popliqo-card/traffic-image/capture').status_code == 502
    assert client.get('/api/popliqo-card/traffic-image').data == original
    def capture(domain):
        assert domain == 'popliqo.com'
        out = io.BytesIO()
        Image.new('RGB', (4, 4), 'blue').save(out, 'PNG')
        return out.getvalue()
    monkeypatch.setattr(traffic_image, 'capture_chart', capture)
    assert client.post('/api/popliqo-card/traffic-image/capture').status_code == 200
    assert client.get('/api/popliqo-card/traffic-image').data != original
    monkeypatch.setattr(monitor, 'refresh_popliqo_reference', lambda: {'status': 'success', 'total_links': 72, 'new_links': 1})
    assert client.post('/api/popliqo-card/refresh').json['total_links'] == 72


def test_popliqo_card_renders_reference_info_and_refreshes(tmp_path):
    if not shutil.which('node'):
        pytest.skip('Node.js is unavailable')
    page = create_app(tmp_path / 'monitor.db').test_client().get('/').get_data(as_text=True)
    assert 'id="popliqo-card"' in page and 'popliqo-card.js' in page
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const card={innerHTML:'',handlers:{},addEventListener(name,fn){this.handlers[name]=fn},querySelector(){return {click(){}}}};
const document={querySelector:s=>s==='#popliqo-card'?card:null};
let refreshed=0;
const ctx=vm.createContext({document,window:{},navigator:{},Date,Intl,FormData:class {},console,
 fetch:async (url,options)=>({ok:true,json:async()=>{if(options?.method==='POST'){refreshed++;return {status:'success'}}
 return {status:'success',total_links:71,new_links:3,finished_at:'2026-11-10T00:01:00Z',has_traffic_image:false}}})});
vm.runInContext(fs.readFileSync('sitemap_monitor/static/popliqo-card.js','utf8'),ctx);
(async()=>{await new Promise(r=>setTimeout(r,0));assert.match(card.innerHTML,/Popliqo/);assert.match(card.innerHTML,/71/);
 const action={dataset:{action:'refresh'}};
 await card.handlers.click({target:{closest:()=>action}});assert.equal(refreshed,1);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
