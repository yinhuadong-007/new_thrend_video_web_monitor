const rows = document.querySelector('#research-rows');
const status = document.querySelector('#research-status');
const filter = document.querySelector('#research-filter');
const includePopliqo = document.querySelector('#research-include-popliqo');
const startInput = document.querySelector('#research-start');
const endInput = document.querySelector('#research-end');
const timeBasis = document.querySelector('#research-time-basis');
const dialog = document.querySelector('#research-dialog');
const dialogTitle = document.querySelector('#research-dialog-title');
const dialogScore = document.querySelector('#research-dialog-score');
const dialogBody = document.querySelector('#research-dialog-body');
let data = [];
let researchRequest = 0;
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const socialImage = (item, platform, label) => { const p = item.social?.platforms?.[platform]; return p?.screenshot ? `<span class="social-shot-wrap"><a class="social-shot" href="/social-screenshots/${encodeURIComponent(p.screenshot)}" target="_blank" rel="noopener noreferrer"><img src="/social-screenshots/${encodeURIComponent(p.screenshot)}" alt="${label}搜索截图" loading="lazy"><span>${label} ${p.score == null ? '待验证' : `${p.score} / 100`}</span></a><button type="button" class="social-shot-delete" data-shot-id="${item.id}" data-shot-platform="${platform}" data-shot-name="${esc(p.screenshot)}" aria-label="删除${label}截图">×</button></span>` : `<span class="social-shot-placeholder">${label}<br>${p?.score == null ? "暂无截图" : `${p.score} / 100（手动）`}</span>`; };
const socialDetails = item => ['tiktok', 'instagram'].map(key => { const p = item.social?.platforms?.[key]; const label = key === 'tiktok' ? 'TikTok' : 'Instagram'; if (!p) return `<p>${label}：待采集</p>`; if (p.score == null) return `<p>${label}：${p.status === 'failed' ? '采集失败' : '待核验或样本不足'}（${esc(p.query)}）</p>`; if (p.status === 'manual') return `<p>${label}：${esc(p.score)} / 100（手动修改）</p>`; return `<p>${label}：${esc(p.score)} / 100，匹配 ${esc(p.matching_count)} / ${esc(p.sample_count)} 个封面。${esc(p.note)}</p>`; }).join('');
const labels = {demand:'需求与趋势', appeal:'吸引力与传播', feasibility:'实现与扩展', competition:'竞争与差异化', timing:'时机与持续性'};
function render() {
 const matching = data.filter(x => filter.value === 'all' || x.active === (filter.value === 'active'));
 const visible = matching.sort((a, b) => (b.social?.total ?? -1) - (a.social?.total ?? -1));
 status.textContent = `显示 ${visible.length} 条记录`;
 rows.innerHTML = visible.map(x => `<tr><td><strong>${esc(x.keyword_name)}</strong><div class="social-shots">${socialImage(x, 'tiktok', 'TikTok')}${socialImage(x, 'instagram', 'Instagram')}</div></td><td>${x.social?.total == null ? '待验证' : `${esc(x.social.total)} / 200<br>${esc(x.social.verdict)}`}</td><td>${x.active ? '已入库' : '已取消入库'}</td><td>${esc(new Date(x.created_at).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai'}))}</td><td><button type="button" class="inventory-link-button" data-view-id="${x.id}" aria-haspopup="dialog">查看分析</button> <button type="button" data-edit-social-id="${x.id}">修改平台分数</button></td><td>${x.active ? `<button type="button" data-id="${x.id}">取消入库</button>` : '—'}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">当前筛选条件下暂无记录。</td></tr>';
}
function applySharedFilters(value) { startInput.value = value.start; endInput.value = value.end; timeBasis.value = value.time_basis; includePopliqo.checked = value.include_popliqo; }
async function load() { const requestId = ++researchRequest; try { const start = new Date(startInput.value), end = new Date(endInput.value); if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || start > end) throw new Error('请选择有效的开始和结束时间'); const params = new URLSearchParams({start: start.toISOString(), end: end.toISOString(), time_basis: timeBasis.value, include_popliqo: includePopliqo.checked ? '1' : '0'}); const r = await fetch(`/api/keyword-research?${params}`); if (!r.ok) throw new Error('请求失败'); const result = await r.json(); if (requestId !== researchRequest) return; data = result; render(); } catch(e) { if (requestId !== researchRequest) return; data = []; rows.innerHTML = '<tr><td colspan="6" class="empty">无法显示结果。</td></tr>'; status.textContent = `加载失败：${e.message}`; } }
async function saveAndLoad() { const start = new Date(startInput.value), end = new Date(endInput.value); if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || start > end) { status.textContent = '请选择有效的开始和结束时间'; return; } try { await templateFilters.serverSave({start:startInput.value,end:endInput.value,time_basis:timeBasis.value,include_popliqo:includePopliqo.checked}, filter.value); await load(); } catch(e) { status.textContent = e.message; } }
filter.addEventListener('change', saveAndLoad);
includePopliqo.addEventListener('change', saveAndLoad);
timeBasis.addEventListener('change', saveAndLoad);
document.querySelector('#research-apply').addEventListener('click', saveAndLoad);
document.querySelector('#research-reset').addEventListener('click', () => { applySharedFilters(templateFilters.recent()); saveAndLoad(); });
window.addEventListener('storage', event => { if (event.key === templateFilters.key) { applySharedFilters(templateFilters.read()); load(); } });
document.querySelector('#research-dialog-close').addEventListener('click', () => dialog.close());
rows.addEventListener('click', e => {
 const button = e.target.closest('button[data-view-id]');
 if (!button) return;
 const item = data.find(x => String(x.id) === button.dataset.viewId);
 if (!item) return;
 dialogTitle.textContent = item.keyword_name;
 dialogScore.textContent = item.social?.total == null ? '新评分：待验证' : `相似度总分：${item.social.total} / 200 · ${item.social.verdict}`;
 dialogBody.innerHTML = `<div class="social-shots">${socialImage(item, 'tiktok', 'TikTok')}${socialImage(item, 'instagram', 'Instagram')}</div>${socialDetails(item)}<p class="muted">机会分析：${item.opportunity_status === 'pending' ? '待分析' : item.opportunity_status === 'partial' ? '部分待核实' : `${esc(item.score)} / 100`}</p><div class="research-score-list">${Object.entries(labels).map(([k,v]) => `<span>${esc(v)}：${item.opportunity_status === 'pending' ? '待分析' : item.scores[k] == null ? '待核实' : esc(item.scores[k])}</span>`).join('')}</div><h3>分析详情</h3><p class="research-analysis">${item.opportunity_status === 'pending' ? '待分析' : esc(item.analysis)}</p><h3>来源</h3>${item.sources.length ? `<ul class="research-sources">${item.sources.map(url => `<li><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(url)}</a></li>`).join('')}</ul>` : '<p class="muted">待补充</p>'}`;
 dialog.showModal();
});
rows.addEventListener('click', async e => { const button = e.target.closest('button[data-id]'); if (!button || !confirm('取消入库后，这个关键词可在后续任务中重新分析。确定继续吗？')) return; button.disabled = true; try { const r = await fetch(`/api/keyword-research/${button.dataset.id}`, {method:'DELETE'}); if (!r.ok) throw new Error('操作失败'); await load(); } catch(e) { status.textContent = e.message; button.disabled = false; } });
templateFilters.initialize().then(({value, status: savedStatus}) => { applySharedFilters(value); filter.value = savedStatus; return load(); }).catch(e => { status.textContent = e.message; });

async function loadSocialJob() {
 try {
  const response = await fetch('/api/social-jobs');
  if (!response.ok) return;
  const jobs = await response.json();
  const job = jobs[0];
  const target = document.querySelector('#social-job-status');
  if (!target || !job) return;
  const c = job.counts;
  target.textContent = `截图评分任务：共 ${job.total} 条 · 已完成 ${c.complete} · 排队 ${c.pending} · 处理中 ${c.running} · 待核验 ${c.needs_review} · 失败 ${c.failed}${job.finished_at ? ' · 本轮已结束' : ''}`;
 } catch (_) { /* Keep the rest of the page usable when job status is unavailable. */ }
}
loadSocialJob();
setInterval(loadSocialJob, 15000);


const captureButton = document.querySelector('#capture-start');
const captureStatus = document.querySelector('#capture-status');
const captureStop = document.querySelector('#capture-stop');
let currentCaptureJob = null;
captureStop.addEventListener('click', async () => {
 if (!currentCaptureJob) return;
 captureStop.disabled = true;
 captureStatus.textContent = '正在停止采集…';
 try {
  const response = await fetch(`/api/capture-jobs/${encodeURIComponent(currentCaptureJob)}/stop`, {method:'POST'});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '停止失败');
  await pollCapture();
 } catch (e) { captureStatus.textContent = e.message; await pollCapture(); }
});
let captureBusy = false;
let captureProgress = null;
captureButton.addEventListener('click', async () => {

 captureButton.disabled = true;
 try {
  const response = await fetch('/api/capture-jobs', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({use_saved_filters:true})});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '启动失败');
  await pollCapture();
 } catch (e) { captureStatus.textContent = e.message; captureButton.disabled = false; }
});
async function pollCapture() {
 try {
  const response = await fetch('/api/capture-jobs/latest');
  if (!response.ok) return;
  const job = await response.json();
  if (!job) return;
  currentCaptureJob = job.id;
  const busy = ['starting','running','stopping'].includes(job.status);
  captureStop.disabled = job.status !== 'running';
  captureButton.disabled = busy;
  const names = {starting:'正在启动', running:'采集中', stopping:'正在停止', complete:'采集完成', failed:'采集结束，存在失败', interrupted:'任务中断，可重新点击继续'};
  const platformProgress = ['instagram','tiktok'].map(key => {
   const p = job.platforms?.[key];
   if (!p) return '';
   const name = key === 'instagram' ? 'Instagram' : 'TikTok';
   return `${name} ${p.done}/${p.total}${p.keyword ? `（${p.keyword}）` : ''}${p.detail ? `：${p.detail}` : ''}`;
  }).filter(Boolean).join(' · ');
  captureStatus.textContent = `${names[job.status] || job.status}：${job.done}/${job.total} · 失败 ${job.failures}${platformProgress ? ` · ${platformProgress}` : ''}${job.detail ? ` · ${job.detail}` : ''}`;
  const progress = `${job.id}:${job.done}`;
  const updated = captureProgress !== null && captureProgress !== progress;
  captureProgress = progress;
  if (updated || (captureBusy && !busy)) await load();
  captureBusy = busy;
 } catch (_) { captureStatus.textContent = '暂时无法获取采集进度。'; }
}
pollCapture();
setInterval(pollCapture, 10000);

document.addEventListener('click', async event => {
 const button = event.target.closest('button[data-shot-id]');
 if (!button) return;
 if (!confirm('确定删除这张截图及其对应平台的评分吗？')) return;
 button.disabled = true;
 try {
  const response = await fetch(`/api/keyword-research/${encodeURIComponent(button.dataset.shotId)}/social/${encodeURIComponent(button.dataset.shotPlatform)}`, {method:'DELETE', headers:{'Content-Type':'application/json'}, body:JSON.stringify({screenshot:button.dataset.shotName})});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '删除失败');
  if (dialog.open) dialog.close();
  await load();
 } catch (error) { alert(error.message); button.disabled = false; }
});
