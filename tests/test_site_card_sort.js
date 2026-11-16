const test = require('node:test');
const assert = require('node:assert/strict');
const sortSites = require('../sitemap_monitor/static/site-card-sort.js');

test('sorts metrics descending without changing saved manual order', () => {
  const sites = [{id:1,enabled:true},{id:2,enabled:true},{id:3,enabled:false},{id:4,enabled:true},{id:5,enabled:true}];
  const scores = {1:{classified:1,points:-2,valid_ratio:0},2:{classified:1,points:3,valid_ratio:0.4},3:{classified:1,points:99,valid_ratio:1},4:{classified:1,points:3,valid_ratio:0.8},5:{classified:0,points:0,valid_ratio:null}};
  const ids = mode => sortSites(sites, scores, mode).map(site => site.id);
  assert.deepEqual(ids('manual'), [1,2,3,4,5]);
  assert.deepEqual(ids('points'), [2,4,1,3,5]);
  assert.deepEqual(ids('valid_ratio'), [4,2,1,3,5]);
  assert.deepEqual(sites.map(site => site.id), [1,2,3,4,5]);
});
