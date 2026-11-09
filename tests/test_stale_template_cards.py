import shutil
import subprocess
from pathlib import Path
import pytest


def test_site_cards_render_when_running_server_has_old_template():
    if not shutil.which('node'):
        pytest.skip('Node.js is unavailable')
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const elements=new Map();
function el(){return {textContent:'',innerHTML:'',value:'',disabled:false,href:'',
 classList:{add(){},remove(){},toggle(){}},addEventListener(){},removeAttribute(){},querySelectorAll(){return []}}}
const document={querySelector(sel){if(sel==='#capture-all-traffic-button')return null;
 if(!elements.has(sel))elements.set(sel,el());return elements.get(sel)}};
const site={id:1,name:'Existing Site',sitemap_url:'https://example.com/sitemap.xml',enabled:true};
const ctx=vm.createContext({document,URL,window:{},navigator:{},setTimeout,Intl,Date,console,
 fetch:async url=>({ok:true,json:async()=>url==='/api/sites'?[site]:[]})});
vm.runInContext(fs.readFileSync('sitemap_monitor/static/app.js','utf8'),ctx);
setTimeout(()=>{assert.match(elements.get('#site-cards').innerHTML,/Existing Site/)},0);
"""
    result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
