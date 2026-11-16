const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('pastes to the selected platform and retains the other platform', async () => {
  const handlers = {};
  const rows = {querySelectorAll: () => [], addEventListener: (name, fn) => { handlers[name] = fn; }};
  const data = [{id:7, social:{platforms:{tiktok:{score:40},instagram:{score:80}}}}];
  const target = {dataset:{pasteSocialId:'7', pasteSocialPlatform:'tiktok'}, disabled:false};
  let request;
  const context = vm.createContext({rows, data, status:{textContent:''}, render(){}, confirm:()=>true,
    document:{}, MutationObserver:class {observe(){}}, FormData:class {append(...args){this.value=args;}},
    fetch:async (url, options) => {request={url, options};return {ok:true,json:async()=>({platforms:{tiktok:{score:null},instagram:{score:80}}})};}});
  vm.runInContext(fs.readFileSync('sitemap_monitor/static/paste-social-screenshot.js','utf8'), context);
  let prevented = false;
  const file = {type:'image/png'};
  await handlers.paste({target:{closest:()=>target},clipboardData:{items:[{kind:'file',type:'image/png',getAsFile:()=>file}]},preventDefault(){prevented=true;}});
  assert.ok(prevented);
  assert.equal(request.url, '/api/keyword-research/7/social/tiktok/screenshot');
  assert.equal(request.options.body.value[1], file);
  assert.equal(data[0].social.platforms.instagram.score, 80);
  assert.equal(data[0].social.platforms.tiktok.score, null);
});
