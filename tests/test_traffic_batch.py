import io
import json
import shutil
import subprocess
from pathlib import Path
from PIL import Image
from sitemap_monitor.web import create_app


def test_batch_uses_one_session_and_continues_after_failure(tmp_path, monkeypatch):
    from sitemap_monitor import traffic_image
    db = tmp_path / 'monitor.db'
    app = create_app(db)
    monitor = app.config['MONITOR']
    second = monitor.create_site('Second', 'https://second.test/sitemap.xml')
    monitor.update_site(second['id'], 'Second', 'https://second.test/sitemap.xml', False)
    third = monitor.create_site('Third', 'https://third.test/sitemap.xml')
    original = io.BytesIO()
    Image.new('RGB', (5, 5), 'red').save(original, 'PNG')
    traffic_image.save(db, second['id'], original.getvalue())
    calls = []
    class FakeSession:
        def __enter__(self):
            calls.append('open')
            return self
        def __exit__(self, *args): calls.append('close')
        def capture(self, domain):
            calls.append(domain)
            if domain == 'second.test': raise ValueError('no data')
            result = io.BytesIO()
            Image.new('RGB', (5, 5), 'blue').save(result, 'PNG')
            return result.getvalue()
    monkeypatch.setattr(traffic_image, 'TrafficSession', FakeSession)
    response = app.test_client().post('/api/sites/traffic-images/capture-all')
    events = [json.loads(line) for line in response.get_data(as_text=True).splitlines()]
    assert calls == ['open', 'genematic.ai', 'second.test', 'third.test', 'close']
    assert [event['status'] for event in events] == ['success', 'failed', 'success']
    assert traffic_image.get(db, second['id']) == original.getvalue()
    assert traffic_image.get(db, third['id']) is not None


def test_batch_button_reports_progress_and_failures():
    if not shutil.which('node'):
        return
    script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const elements=new Map();
function el(){return {textContent:'',innerHTML:'',value:'',handlers:{},classList:{add(){},remove(){},toggle(){}},
 addEventListener(name,fn){this.handlers[name]=fn},removeAttribute(){},querySelectorAll(){return []}}}
const document={querySelector(s){if(!elements.has(s)) elements.set(s,el()); return elements.get(s)}};
const sites=[{id:1,name:'First',sitemap_url:'https://a.test/sitemap.xml',enabled:true,has_traffic_image:true},
 {id:2,name:'Second',sitemap_url:'https://b.test/sitemap.xml',enabled:false,has_traffic_image:false}];
const lines=[JSON.stringify({site_id:1,name:'First',status:'success'}),JSON.stringify({site_id:2,name:'Second',status:'failed',error:'no data'})].join('\n')+'\n';
let requested=false;
const ctx=vm.createContext({document,URL,TextDecoder,window:{},navigator:{},setTimeout,Intl,Date,console,
 fetch:async url=>{if(url==='/api/sites/traffic-images/capture-all'){requested=true;let sent=false;return {ok:true,body:{getReader(){return {async read(){if(sent)return {done:true};sent=true;return {done:false,value:new TextEncoder().encode(lines)}}}}}}}
 return {ok:true,json:async()=>url==='/api/sites'?sites:[]}}});
vm.runInContext(fs.readFileSync('sitemap_monitor/static/app.js','utf8'),ctx);
(async()=>{await new Promise(r=>setTimeout(r,0));await elements.get('#capture-all-traffic-button').handlers.click();
 assert(requested);assert.match(elements.get('#notice').textContent,/Second/);assert.equal(vm.runInContext('sites[0].has_traffic_image',ctx),true);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
