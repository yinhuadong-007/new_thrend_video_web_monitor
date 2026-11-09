import shutil
import subprocess
from pathlib import Path
import pytest


def test_paste_uploads_image_only_to_focused_empty_card():
    if not shutil.which('node'):
        pytest.skip('Node.js is unavailable')
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const elements=new Map(), uploads=[];
function el(){return {textContent:'',innerHTML:'',value:'',handlers:{},classList:{add(){},remove(){},toggle(){}},
 addEventListener(name,fn){this.handlers[name]=fn},removeAttribute(){},querySelectorAll(){return []}}}
const document={querySelector(s){if(!elements.has(s))elements.set(s,el());return elements.get(s)}};
class FormData {constructor(){this.items=[]} append(...args){this.items.push(args)}}
const sites=[{id:1,name:'A',sitemap_url:'https://a.test/sitemap.xml',enabled:true},
 {id:2,name:'B',sitemap_url:'https://b.test/sitemap.xml',enabled:true}];
const ctx=vm.createContext({document,URL,FormData,window:{},navigator:{},setTimeout,Intl,Date,console,
 fetch:async (url,opts)=>{if(opts?.method==='POST') uploads.push({url,body:opts.body});return {ok:true,json:async()=>url==='/api/sites'?sites:[]}}});
vm.runInContext(fs.readFileSync('sitemap_monitor/static/app.js','utf8'),ctx);
(async()=>{
 await new Promise(r=>setTimeout(r,0));
 const cards=elements.get('#site-cards');
 assert.match(cards.innerHTML,/data-paste-traffic/);
 const card={dataset:{siteId:'2'}};
 const box={closest:sel=>sel==='[data-paste-traffic]'?box:sel==='[data-site-id]'?card:null};
 let prevented=false;
 const file={type:'image/png',name:'pasted.png'};
 await cards.handlers.paste({target:box,clipboardData:{items:[{kind:'file',type:'image/png',getAsFile:()=>file}]},preventDefault(){prevented=true}});
 assert(prevented);assert.equal(uploads.length,1);assert.equal(uploads[0].url,'/api/sites/2/traffic-image');
 assert.equal(uploads[0].body.items[0][1],file);
 assert.equal(vm.runInContext('sites[1].has_traffic_image',ctx),true);
 await cards.handlers.paste({target:box,clipboardData:{items:[{kind:'string',type:'text/plain'}]},preventDefault(){}});
 assert.equal(uploads.length,1);
 assert.match(elements.get('#notice').textContent,/\u526a\u8d34\u677f/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
