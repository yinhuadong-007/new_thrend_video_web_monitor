const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('chart sorts signed values, shows missing values, and changes metric', () => {
  const elements = {
    '#comparison-metric': {value: 'points', selectedOptions: [{textContent:'积分'}], addEventListener() {}},
    '#comparison-rows': {innerHTML:''}, '#comparison-status': {textContent:''}, '#comparison-time': {textContent:''}
  };
  const context = vm.createContext({document: {querySelector: key => elements[key]}, console});
  const source = fs.readFileSync('sitemap_monitor/static/site-score-comparison.js', 'utf8').replace('initializeComparison();', '');
  vm.runInContext(source, context);
  vm.runInContext("comparisonSites = [{id:1,name:'A',enabled:true},{id:2,name:'B',enabled:true},{id:3,name:'C',enabled:true},{id:4,name:'Disabled Site',enabled:false}]; comparisonSnapshot = {sites:{1:{points:-2,classified:1,valid:1},2:{points:3,classified:1,valid:4},4:{points:99,classified:1}}}; renderComparison();", context);
  let html = elements['#comparison-rows'].innerHTML;
  assert.ok(html.indexOf('>B') < html.indexOf('>A'));
  assert.match(html, /comparison-bar negative/);
  assert.match(html, /暂无数据/);
  assert.doesNotMatch(html, /Disabled Site/);
  elements['#comparison-metric'].value = 'valid';
  vm.runInContext('renderComparison()', context);
  html = elements['#comparison-rows'].innerHTML;
  assert.match(html, /4\.00/);
  assert.doesNotMatch(html, /comparison-bar negative/);
});
