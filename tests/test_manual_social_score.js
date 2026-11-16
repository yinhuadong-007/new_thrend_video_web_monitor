const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('edits one platform and updates displayed result', async () => {
  const make = () => ({value:'', textContent:'', disabled:false, handlers:{}, addEventListener(k,f){this.handlers[k]=f;}, close(){this.open=false;}, showModal(){this.open=true;}});
  const elements = Object.fromEntries(['#manual-social-dialog','#manual-social-form','#manual-social-platform','#manual-social-score','#manual-social-status','#manual-social-keyword','#manual-social-cancel'].map(key => [key, make()]));
  const submit = make();
  elements['#manual-social-form'].reportValidity = () => true;
  elements['#manual-social-form'].querySelector = () => submit;
  const rows = make(), status = make();
  const data = [{id: 7, keyword_name:'Cat', social:{platforms:{tiktok:{score:20}}}}];
  let request;
  const context = vm.createContext({document:{querySelector:key => elements[key]}, rows, data, status, render(){}, fetch:async (url, options) => { request = {url, options}; return {ok:true,json:async()=>({platforms:{tiktok:{score:65}}})}; }});
  vm.runInContext(fs.readFileSync('sitemap_monitor/static/manual-social-score.js','utf8'), context);
  rows.handlers.click({target:{closest:() => ({dataset:{editSocialId:'7'}})}});
  assert.equal(elements['#manual-social-score'].value, 20);
  elements['#manual-social-score'].value = '65';
  await elements['#manual-social-form'].handlers.submit({preventDefault(){}});
  assert.equal(request.url, '/api/keyword-research/7/social/tiktok/score');
  assert.equal(JSON.parse(request.options.body).score, 65);
  assert.equal(data[0].social.platforms.tiktok.score, 65);
  assert.equal(elements['#manual-social-dialog'].open, false);
});
