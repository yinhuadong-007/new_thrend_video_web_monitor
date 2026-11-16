import shutil
import subprocess
from pathlib import Path
import pytest


def test_site_copy_button_copies_domain_and_shows_feedback():
    if not shutil.which('node'):
        pytest.skip('Node.js is unavailable')
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const elements = new Map(); let copied = null;
function element() { return { textContent:'', innerHTML:'', value:'', href:'', disabled:false, handlers:{},
  classList:{ add(){}, remove(){}, toggle(){} }, addEventListener(name, fn){ this.handlers[name] = fn; },
  removeAttribute(){}, querySelectorAll(){return [];} }; }
const document = { querySelector(sel) { if (!elements.has(sel)) elements.set(sel, element()); return elements.get(sel); } };
const site = {id:1,name:'Example',sitemap_url:'https://sub.example.com:8443/sitemap.xml?x=1',enabled:true};
const context = vm.createContext({document, URL, window:{confirm:()=>true}, setTimeout, Intl, Date, console,
 navigator:{clipboard:{writeText:async text=>{copied=text;}}},
 fetch:async url=>({ok:true,json:async()=>url === '/api/sites' ? [site] : []})});
document.querySelector('#site-sort').value = 'manual';
vm.runInContext(fs.readFileSync('sitemap_monitor/static/site-card-sort.js','utf8'), context);
vm.runInContext(fs.readFileSync('sitemap_monitor/static/app.js','utf8'), context);
(async()=>{
 await new Promise(resolve=>setTimeout(resolve,0));
 const cards=elements.get('#site-cards');
 assert.match(cards.innerHTML, /data-action="copy-domain"/);
 assert.match(cards.innerHTML, /<svg/);
 const action={dataset:{action:'copy-domain'}};
 const card={dataset:{siteId:'1'}};
 await cards.handlers.click({target:{closest:sel=>sel==='[data-action]'?action:card}});
 assert.equal(copied,'sub.example.com');
 assert.match(elements.get('#notice').textContent,/\u5df2\u590d\u5236/);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding='utf-8')
    assert result.returncode == 0, result.stderr
