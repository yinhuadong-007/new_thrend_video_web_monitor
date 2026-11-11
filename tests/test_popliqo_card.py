import io
import shutil
import subprocess
from pathlib import Path
import pytest
from PIL import Image
from sitemap_monitor.web import create_app


def test_popliqo_template_list_uses_latest_successful_snapshot(tmp_path):
    app = create_app(tmp_path / 'monitor.db')
    monitor = app.config['MONITOR']
    sitemap = lambda urls: '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(f'<url><loc>{url}</loc><lastmod>2026-11-10</lastmod></url>' for url in urls) + '</urlset>'
    monitor.fetch = lambda _: sitemap(['https://popliqo.com/template/old', 'https://popliqo.com/template/new'])
    assert monitor.refresh_popliqo_reference()['status'] == 'success'
    monitor.save_popliqo_analyses([{'kind':'template', 'slug':'new', 'label':'template', 'keyword_name':'New', 'analysis_note':'verified'}])
    monitor.fetch = lambda _: sitemap(['https://popliqo.com/template/new', 'https://popliqo.com/templates/category'])
    latest = monitor.refresh_popliqo_reference()
    def fail(_): raise ValueError('offline')
    monitor.fetch = fail
    assert monitor.refresh_popliqo_reference()['status'] == 'failed'
    client = app.test_client()
    result = client.get('/api/popliqo-card/templates').get_json()
    assert result['crawl_id'] == latest['crawl_id']
    assert {item['slug'] for item in result['items']} == {'new', 'category'}
    named = next(item for item in result['items'] if item['slug'] == 'new')
    assert named['keyword_name'] == 'New' and named['label'] == 'template'
    assert named['analysis_note'] == 'verified' and named['url'] == 'https://popliqo.com/template/new'
    pending = next(item for item in result['items'] if item['slug'] == 'category')
    assert pending['status'] == 'pending'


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


def test_popliqo_view_button_opens_saved_template_list():
    if not shutil.which('node'):
        pytest.skip('Node.js is unavailable')
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const card={innerHTML:'',handlers:{},addEventListener(n,f){this.handlers[n]=f}};
const controls={}; let dialog;
function element(){return {innerHTML:'',textContent:'',value:'',handlers:{},addEventListener(n,f){this.handlers[n]=f},focus(){}}}
const document={querySelector:s=>s==='#popliqo-card'?card:null,body:{appendChild(d){dialog=d}},createElement(){return {
 innerHTML:'',addEventListener(){},showModal(){},remove(){},close(){},querySelector(s){return controls[s]??=element()}}}};
const payload={crawl_id:1,finished_at:'2026-11-10T00:00:00Z',items:[{slug:'example-effect',keyword_name:'Example Effect',url:'https://popliqo.com/template/example-effect',status:'analyzed',label:'template',discovered_at:'2026-11-10T00:00:00Z'}]};
const ctx=vm.createContext({document,window:{},navigator:{},URL,Date,Intl,FormData:class {},console,
 fetch:async url=>({ok:true,json:async()=>url.endsWith('/templates')?payload:{status:'success',total_links:1,new_links:0,finished_at:'2026-11-10T00:00:00Z'}})});
vm.runInContext(fs.readFileSync('sitemap_monitor/static/popliqo-card.js','utf8'),ctx);
(async()=>{await new Promise(r=>setTimeout(r,0));assert.match(card.innerHTML,/data-action="view-templates"/);
 await card.handlers.click({target:{closest:()=>({dataset:{action:'view-templates'}})}});
 assert(dialog);assert.match(controls['[data-template-list]'].innerHTML,/Example Effect/);
 assert.match(controls['[data-template-list]'].innerHTML,/https:\/\/popliqo.com\/template\/example-effect/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
