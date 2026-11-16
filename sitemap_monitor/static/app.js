const button = document.querySelector('#crawl-button');
const crawlAllButton = document.querySelector('#crawl-all-button');
const captureAllTrafficButton = document.querySelector('#capture-all-traffic-button');
const captureMissingTrafficButton = document.querySelector('#capture-missing-traffic-button');
const trafficJobStatus = document.querySelector('#traffic-job-status');
const siteForm = document.querySelector('#site-form');
const siteName = document.querySelector('#site-name');
const siteSitemapUrl = document.querySelector('#site-sitemap-url');
const siteSaveButton = document.querySelector('#site-save-button');
const siteCancelButton = document.querySelector('#site-cancel-button');
const siteCards = document.querySelector('#site-cards');
const siteSort = document.querySelector('#site-sort');
const notice = document.querySelector('#notice');
const historyList = document.querySelector('#history-list');
const rows = document.querySelector('#result-rows');
const exportLink = document.querySelector('#export-link');
const filters = document.querySelector('#filters');
const urlFilter = document.querySelector('#url-filter');
const groupFilter = document.querySelector('#group-filter');
const filterSummary = document.querySelector('#filter-summary');
let sites = [];
let siteHistories = new Map();
let selectedSiteId = null;
let selectedCrawlId = null;
let currentDetails = [];
let editingSiteId = null;
let crawlingSiteId = null;
let crawlingAll = false;
let draggingSiteId = null;
let reorderingSites = false;
let capturingTrafficId = null;
let capturingAllTraffic = false;
let trafficJobMode = null;
let trafficJobId = null;
let trafficJobSeen = 0;
let trafficPollTimer = null;
let trafficImageVersion = Date.now();
let detailRequestSequence = 0;
let historyRequestSequence = 0;
let discoveryScores = null;
const scoreRefresh = document.querySelector('#refresh-discovery-scores');
const scoreTime = document.querySelector('#discovery-score-time');
const scoreNumber = value => value == null ? '暂无评分' : Number(value).toFixed(2);
const scorePercent = value => value == null ? '暂无数据' : `${(value * 100).toFixed(1)}%`;

async function loadDiscoveryScores(method = 'GET', parameters = null) {
  discoveryScores = await requestJson('/api/discovery-scores', method === 'GET' ? undefined : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(parameters ? {parameters} : {})
  });
  scoreTime.textContent = discoveryScores ? `计算时间：${displayTime(discoveryScores.calculated_at)} · 最近 ${discoveryScores.parameters.window_days} 天` : '尚未计算';
  renderSiteCards(sites);
}

scoreRefresh.addEventListener('click', async () => {
  scoreRefresh.disabled = true;
  try { await loadDiscoveryScores('POST'); showNotice('发现能力分数已刷新。'); }
  catch (error) { showNotice(error.message, true); }
  finally { scoreRefresh.disabled = false; }
});

document.querySelector('#discovery-settings').addEventListener('click', async () => {
  const names = {window_days:'统计窗口（天）', valid_threshold:'有效相似度门槛', low_threshold:'低质量门槛', high:'最高积分', low:'最低积分', penalty:'低质量扣分', grace_hours:'并列时间（小时）', decay_days:'衰减周期（天）', prior_count:'参考关键词数量', prior_score:'参考分数'};
  const defaults = {window_days:30, valid_threshold:7, low_threshold:4, high:3, low:1, penalty:1, grace_hours:24, decay_days:6, prior_count:5, prior_score:6};
  const params = discoveryScores?.parameters || defaults;
  const dialog = document.createElement('dialog');
  dialog.innerHTML = `<form method="dialog"><h3>发现能力评分参数</h3>${Object.entries(names).map(([key,label]) => `<label>${label} <input name="${key}" type="number" step="any" value="${escapeHtml(params[key])}" required></label><br>`).join('')}<p><button value="cancel" formnovalidate>取消</button> <button value="save">保存并刷新</button></p></form>`;
  document.body.appendChild(dialog);
  dialog.addEventListener('close', async () => {
    if (dialog.returnValue === 'save') {
      const values = Object.fromEntries(Object.keys(names).map(key => [key, Number(dialog.querySelector(`[name="${key}"]`).value)]));
      try { await loadDiscoveryScores('POST', values); showNotice('评分参数已保存并重新计算。'); }
      catch (error) { showNotice(error.message, true); }
    }
    dialog.remove();
  });
  dialog.showModal();
});

const displayTime = value => value ? new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '尚未抓取';
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `请求失败（${response.status}）。`);
  return body;
}

function showNotice(message, error = false) {
  notice.textContent = message;
  notice.className = `notice ${error ? 'error' : ''}`;
}

function showTrafficNotice(message, error = false) {
  if (trafficJobStatus) {
    trafficJobStatus.textContent = message;
    trafficJobStatus.className = `traffic-job-status ${error ? 'error' : ''}`;
  }
  showNotice(message, error);
}

function resetSummary(message = '选择一条抓取记录查看详情。') {
  detailRequestSequence += 1;
  document.querySelector('#latest-time').textContent = '尚未抓取';
  document.querySelector('#latest-status').textContent = '首次抓取会建立该网站的基线。';
  document.querySelector('#total-urls').textContent = '—';
  document.querySelector('#new-urls').textContent = '—';
  document.querySelector('#status').textContent = '—';
  document.querySelector('#result-caption').textContent = message;
  selectedCrawlId = null;
  currentDetails = [];
  exportLink.classList.add('hidden');
  exportLink.removeAttribute('href');
  filters.classList.add('hidden');
  urlFilter.value = '';
  groupFilter.innerHTML = '<option value="">所有路径分组</option>';
  filterSummary.textContent = '';
  rows.innerHTML = '<tr><td colspan="6" class="empty">暂无可显示的新增 URL。</td></tr>';
}

function setSummary(crawl) {
  document.querySelector('#latest-time').textContent = displayTime(crawl.finished_at || crawl.started_at);
  document.querySelector('#total-urls').textContent = crawl.total_urls;
  document.querySelector('#new-urls').textContent = crawl.new_urls;
  document.querySelector('#status').textContent = crawl.status === 'success' ? (crawl.is_baseline ? '基线已建立' : '成功') : '失败';
  document.querySelector('#latest-status').textContent = crawl.status === 'failed' ? (crawl.error_message || '抓取失败。') : (crawl.is_baseline ? '首次抓取已作为基线保存。' : `本次发现 ${crawl.new_urls} 个新增路由。`);
}

function renderSiteCards(items) {
  if (!items.length) {
    siteCards.innerHTML = '<p class="muted">还没有配置网站，请先填写上方表单。</p>';
    return;
  }
  const manualOrder = siteSort.value === 'manual';
  siteCards.innerHTML = sortSiteCards(items, discoveryScores?.sites, siteSort.value).map(site => {
    const latest = (siteHistories.get(site.id) || [])[0];
    const status = !latest ? '尚未抓取' : latest.status === 'failed' ? '失败' : latest.is_baseline ? '基线已建立' : '成功';
    const counts = latest ? `URL ${latest.total_urls} · 新增 ${latest.new_urls}` : '暂无数据';
    const error = latest?.status === 'failed' ? `<p class="site-error">${escapeHtml(latest.error_message || '抓取失败。')}</p>` : '';
    const busy = crawlingAll || crawlingSiteId === site.id;
    const score = discoveryScores?.sites?.[site.id];
    const metrics = !site.enabled ? '' : !discoveryScores ? '<p class="muted">发现能力：尚未计算</p>' : !score ? '<p class="muted">发现能力：暂无评分记录</p>' : `<div class="discovery-score"><strong>发现能力积分：${score.classified ? scoreNumber(score.points) : '暂无评分'}</strong>${score.classified ? ` · ${score.rank_tied ? '分数相同' : `第 ${score.rank} 名`}` : ''}${score.pending_review || score.pending_score ? ' · 积分不完整' : ''}<br>有效加分 ${scoreNumber(score.bonus)} · 低质量扣分 ${scoreNumber(score.deduction)}<br>有效 ${score.valid} · 低质量 ${score.low} · 已分类 ${score.classified}/${score.candidates}<br>实际均分 ${scoreNumber(score.mean)} · 调整后 ${scoreNumber(score.adjusted_mean)}（${score.scored} 项实测）<br>有效比例 ${scorePercent(score.valid_ratio)} · 低质量比例 ${scorePercent(score.low_ratio)}<br>分类覆盖率 ${scorePercent(score.candidates ? score.classified / score.candidates : null)} · 监控 ${score.monitor_days == null ? '未知' : scoreNumber(score.monitor_days) + ' 天'}<br>待评分 ${score.pending_score} · 待核查 ${score.pending_review}<br><button type="button" class="secondary" data-action="discovery-details">查看评分明细</button></div>`;
    return `<article class="site-card ${site.id === selectedSiteId ? 'selected' : ''} ${site.enabled ? '' : 'disabled'}" data-site-id="${site.id}" draggable="${manualOrder && !busy && !reorderingSites}">
      <div class="site-card-top"><div class="site-title"><button type="button" class="drag-handle" data-drag-handle aria-label="拖动排序 ${escapeHtml(site.name)}" title="拖动排序" ${manualOrder ? '' : 'disabled'}>⠿</button><h3>${escapeHtml(site.name)}</h3></div><span class="site-status">${site.enabled ? status : '已停用'}</span></div>
      <div class="site-url-row"><p class="site-url" title="${escapeHtml(site.sitemap_url)}">${escapeHtml(site.sitemap_url)}</p><button type="button" class="copy-domain" data-action="copy-domain" aria-label="复制 ${escapeHtml(site.name)} 的域名" title="复制域名"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="8" width="11" height="12" rx="2"></rect><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h2"></path></svg></button></div>
      <p class="site-counts">${counts}</p>${error}${metrics}
      <div class="traffic-image-area">
        ${site.has_traffic_image ? `<button type="button" class="traffic-thumbnail" data-action="preview-traffic" aria-label="查看 ${escapeHtml(site.name)} 流量大图"><img src="/api/sites/${site.id}/traffic-image?v=${trafficImageVersion}" alt="${escapeHtml(site.name)} 流量趋势缩略图"></button>` : `<button type="button" class="traffic-placeholder" data-paste-traffic aria-label="${escapeHtml(site.name)} 暂无流量图，点击后按 Ctrl+V 粘贴图片">暂无流量图<br>点击后按 Ctrl+V 粘贴</button>`}
        <div class="traffic-image-actions"><button type="button" class="secondary" data-action="upload-traffic" ${capturingAllTraffic ? 'disabled' : ''}>上传图片</button><input type="file" accept="image/png,image/jpeg,image/webp,image/gif" data-upload-traffic hidden><button type="button" class="secondary" data-action="capture-traffic" ${capturingAllTraffic || capturingTrafficId !== null ? 'disabled' : ''}>${capturingTrafficId === site.id ? '获取中…' : '一键获取'}</button></div>
      </div>
      <div class="site-actions">
        <button type="button" class="secondary" data-action="select">查看</button>
        <button type="button" data-action="crawl" ${!site.enabled || busy ? 'disabled' : ''}>${busy ? '抓取中…' : '抓取'}</button>
        <button type="button" class="secondary" data-action="edit">编辑</button>
        <button type="button" class="secondary" data-action="toggle">${site.enabled ? '停用' : '启用'}</button>
        <button type="button" class="secondary card-move" data-action="move-up" ${!manualOrder || sites.indexOf(site) === 0 || busy ? 'disabled' : ''}>上移</button>
        <button type="button" class="secondary card-move" data-action="move-down" ${!manualOrder || sites.indexOf(site) === sites.length - 1 || busy ? 'disabled' : ''}>下移</button>
        <button type="button" class="danger-button" data-action="delete">删除</button>
      </div>
    </article>`;
  }).join('');
}

function updateCrawlButtons() {
  button.disabled = selectedSiteId === null || crawlingAll || crawlingSiteId !== null || !sites.find(site => site.id === selectedSiteId)?.enabled;
  button.textContent = crawlingSiteId === selectedSiteId ? '正在抓取…' : '抓取当前网站';
  crawlAllButton.disabled = crawlingAll || crawlingSiteId !== null || !sites.some(site => site.enabled);
  crawlAllButton.textContent = crawlingAll ? '正在抓取全部…' : '抓取全部启用网站';
  if (captureAllTrafficButton) {
    captureAllTrafficButton.disabled = capturingAllTraffic || capturingTrafficId !== null || !sites.length;
    captureAllTrafficButton.textContent = capturingAllTraffic && trafficJobMode !== 'missing' ? '正在获取截图…' : '获取全部流量截图';
  }
  if (captureMissingTrafficButton) {
    captureMissingTrafficButton.disabled = capturingAllTraffic || capturingTrafficId !== null || !sites.length;
    captureMissingTrafficButton.textContent = capturingAllTraffic && trafficJobMode === 'missing' ? '正在获取截图…' : '获取缺少的截图';
  }
  renderSiteCards(sites);
}

function updateTrafficJob(job) {
  if (!job || !job.status || !Array.isArray(job.results)) return;
  if (job.id !== trafficJobId) { trafficJobId = job.id; trafficJobSeen = 0; }
  const fresh = job.results.slice(trafficJobSeen);
  for (const item of fresh) {
    if (item.status === 'success' || item.status === 'skipped') {
      const site = sites.find(value => value.id === item.site_id);
      if (site) site.has_traffic_image = true;
    }
  }
  if (fresh.some(item => item.status === 'success' || item.status === 'skipped')) trafficImageVersion = Date.now();
  trafficJobSeen = job.results.length;
  capturingAllTraffic = job.status === 'running';
  trafficJobMode = job.mode || 'all';
  updateCrawlButtons();
  if (capturingAllTraffic) {
    showTrafficNotice(`正在获取流量截图：${job.results.length} / ${job.total}${job.current ? `，当前：${job.current}` : ''}`);
    if (!trafficPollTimer) trafficPollTimer = setTimeout(pollTrafficJob, 2000);
    return;
  }
  if (job.status === 'failed') {
    showTrafficNotice(`截图任务中断：${job.error || '未知错误'}（已处理 ${job.results.length} / ${job.total}）`, true);
    return;
  }
  if (job.mode === 'missing' && job.total === 0) {
    showTrafficNotice('没有缺少截图的站点。');
    return;
  }
  const failed = job.results.filter(item => item.status === 'failed');
  const succeeded = job.results.filter(item => item.status === 'success').length;
  const skipped = job.results.filter(item => item.status === 'skipped').length;
  showTrafficNotice(`流量截图获取完成：成功 ${succeeded} 个${skipped ? `，跳过 ${skipped} 个已有图片的站点` : ''}${failed.length ? `，失败 ${failed.length} 个：${failed.map(item => `${item.name}（${item.error || '获取失败'}）`).join('；')}` : '。'}`, !!failed.length);
}

async function pollTrafficJob() {
  trafficPollTimer = null;
  try {
    const job = await requestJson('/api/sites/traffic-images/capture-all');
    if (!job && capturingAllTraffic) {
      capturingAllTraffic = false;
      updateCrawlButtons();
      showTrafficNotice('服务已重启，截图任务已中断，请重新获取。', true);
      return;
    }
    updateTrafficJob(job);
  } catch (error) {
    showTrafficNotice(`无法获取截图进度：${error.message}。任务可能仍在运行，正在重试。`, true);
    if (capturingAllTraffic && !trafficPollTimer) trafficPollTimer = setTimeout(pollTrafficJob, 3000);
  }
}

async function startTrafficCapture(missingOnly) {
  if (capturingAllTraffic || capturingTrafficId !== null || !sites.length) return;
  capturingAllTraffic = true;
  trafficJobMode = missingOnly ? 'missing' : 'all';
  updateCrawlButtons();
  showTrafficNotice('正在启动流量截图任务…');
  try {
    const job = await requestJson(`/api/sites/traffic-images/capture-all${missingOnly ? '?missing=1' : ''}`, { method: 'POST' });
    updateTrafficJob(job);
  } catch (error) {
    capturingAllTraffic = false;
    updateCrawlButtons();
    showTrafficNotice(error.message, true);
  }
}
captureAllTrafficButton?.addEventListener('click', () => startTrafficCapture(false));
captureMissingTrafficButton?.addEventListener('click', () => startTrafficCapture(true));

async function loadSites(preferredSiteId = selectedSiteId) {
  sites = await requestJson('/api/sites');
  const histories = await Promise.all(sites.map(site => requestJson(`/api/sites/${site.id}/crawls`)));
  siteHistories = new Map(sites.map((site, index) => [site.id, histories[index]]));
  updateCrawlButtons();
  const target = sites.find(site => site.id === preferredSiteId) || sites[0];
  if (target) await selectSite(target.id);
  else {
    selectedSiteId = null;
    document.querySelector('#selected-site-name').textContent = '请选择网站';
    historyList.innerHTML = '<p class="muted">请选择网站。</p>';
    resetSummary();
    updateCrawlButtons();
  }
}

async function selectSite(siteId) {
  const site = sites.find(item => item.id === siteId);
  if (!site) return;
  const changed = selectedSiteId !== siteId;
  selectedSiteId = siteId;
  document.querySelector('#selected-site-name').textContent = site.name;
  if (changed) resetSummary();
  updateCrawlButtons();
  await loadHistory(siteId);
}

async function loadHistory(siteId = selectedSiteId) {
  if (siteId === null) return;
  const historySequence = ++historyRequestSequence;
  const selectionSequence = detailRequestSequence;
  const crawls = await requestJson(`/api/sites/${siteId}/crawls`);
  if (siteId !== selectedSiteId || historySequence !== historyRequestSequence) return;
  siteHistories.set(siteId, crawls);
  renderSiteCards(sites);
  if (!crawls.length) {
    historyList.innerHTML = '<p class="muted">这个网站还没有抓取记录。</p>';
    if (selectionSequence === detailRequestSequence) resetSummary('抓取这个网站后，这里会显示新增路由。');
    return;
  }
  historyList.innerHTML = crawls.map(crawl => `<button type="button" class="history-item ${crawl.id === selectedCrawlId ? 'active' : ''}" data-id="${crawl.id}"><strong>${displayTime(crawl.finished_at || crawl.started_at)}</strong><span>${crawl.status === 'success' ? (crawl.is_baseline ? '基线' : `新增 ${crawl.new_urls}`) : '失败'}</span></button>`).join('');
  if (selectionSequence === detailRequestSequence) await selectCrawl(crawls[0].id, siteId);
}

async function selectCrawl(crawlId, siteId = selectedSiteId) {
  if (siteId === null || siteId !== selectedSiteId) return;
  const requestSequence = ++detailRequestSequence;
  selectedCrawlId = crawlId;
  historyList.querySelectorAll('.history-item').forEach(item => item.classList.toggle('active', Number(item.dataset.id) === crawlId));
  try {
    const crawl = await requestJson(`/api/sites/${siteId}/crawls/${crawlId}`);
    if (requestSequence !== detailRequestSequence || siteId !== selectedSiteId || selectedCrawlId !== crawlId) return;
    setSummary(crawl);
    renderRows(crawl);
  } catch (error) {
    if (requestSequence === detailRequestSequence && siteId === selectedSiteId && selectedCrawlId === crawlId) showNotice(error.message, true);
  }
}

function renderRows(crawl) {
  currentDetails = crawl.new_url_details || [];
  const details = currentDetails;
  document.querySelector('#result-caption').textContent = crawl.status === 'failed' ? (crawl.error_message || '抓取失败。') : crawl.is_baseline ? `基线包含 ${details.length} 个 URL；首次抓取不将它们计为新增。` : `抓取于 ${displayTime(crawl.finished_at)}，发现 ${details.length} 个新增 URL。`;
  exportLink.classList.toggle('hidden', crawl.status !== 'success');
  exportLink.href = `/api/sites/${selectedSiteId}/crawls/${crawl.id}/export.csv`;
  filters.classList.toggle('hidden', !details.length);
  groupFilter.innerHTML = '<option value="">所有路径分组</option>' + [...new Set(details.map(item => item.path_group))].sort().map(group => `<option value="${escapeHtml(group)}">${escapeHtml(group)}</option>`).join('');
  urlFilter.value = '';
  groupFilter.value = '';
  applyFilters();
}

function applyFilters() {
  const keyword = urlFilter.value.trim().toLowerCase();
  const group = groupFilter.value;
  const visible = currentDetails.filter(item => item.url.toLowerCase().includes(keyword) && (!group || item.path_group === group));
  filterSummary.textContent = `显示 ${visible.length} / ${currentDetails.length} 条`;
  if (!currentDetails.length) { rows.innerHTML = '<tr><td colspan="6" class="empty">本次没有新增 URL。</td></tr>'; return; }
  if (!visible.length) { rows.innerHTML = '<tr><td colspan="6" class="empty">没有匹配的新增 URL。</td></tr>'; return; }
  rows.innerHTML = visible.map(item => {
    const safeUrl = /^https?:\/\//i.test(item.url) ? `<a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.url)}</a>` : escapeHtml(item.url);
    return `<tr><td><span class="badge">${escapeHtml(item.path_group)}</span></td><td>${safeUrl}</td><td>${escapeHtml(item.lastmod || '—')}</td><td>${escapeHtml(item.changefreq || '—')}</td><td>${escapeHtml(item.priority || '—')}</td><td><button type="button" class="copy" data-url="${escapeHtml(item.url)}">复制</button></td></tr>`;
  }).join('');
}

async function crawlSite(siteId) {
  if (crawlingSiteId !== null || crawlingAll) return;
  crawlingSiteId = siteId;
  updateCrawlButtons();
  showNotice('正在抓取站点地图，请稍候。');
  try {
    const crawl = await requestJson(`/api/sites/${siteId}/crawls`, { method: 'POST' });
    await loadSites(siteId);
    if (crawl.status === 'failed') showNotice(crawl.error_message || '抓取失败。', true);
    else showNotice(crawl.is_baseline ? '首次基线已建立。' : `抓取完成，发现 ${crawl.new_urls} 个新增 URL。`);
  } catch (error) {
    showNotice(error.message, true);
    await loadSites(siteId).catch(() => {});
  } finally {
    crawlingSiteId = null;
    updateCrawlButtons();
  }
}

async function crawlAll() {
  if (crawlingAll || crawlingSiteId !== null) return;
  crawlingAll = true;
  updateCrawlButtons();
  showNotice('正在依次抓取所有启用的网站，请稍候。');
  try {
    const results = await requestJson('/api/crawls/all', { method: 'POST' });
    await loadSites(results[0]?.site_id ?? selectedSiteId);
    const failed = results.filter(result => result.status === 'failed');
    const added = results.reduce((sum, result) => sum + result.new_urls, 0);
    showNotice(failed.length ? `已完成 ${results.length} 个网站，${failed.length} 个失败。请查看对应网站的错误详情。` : `已完成 ${results.length} 个网站，共发现 ${added} 个新增 URL。`, failed.length > 0);
  } catch (error) {
    showNotice(error.message, true);
    await loadSites().catch(() => {});
  } finally {
    crawlingAll = false;
    updateCrawlButtons();
  }
}

async function persistSiteOrder(siteIds) {
  if (reorderingSites || siteIds.length !== sites.length) return;
  const orderedSites = siteIds.map(siteId => sites.find(site => site.id === siteId));
  if (orderedSites.some(site => !site)) return;
  reorderingSites = true;
  sites = orderedSites;
  renderSiteCards(sites);
  try {
    sites = await requestJson('/api/sites/order', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ site_ids: siteIds }),
    });
    showNotice('网站排序已保存。');
  } catch (error) {
    showNotice(error.message, true);
    await loadSites(selectedSiteId).catch(() => {});
  } finally {
    reorderingSites = false;
    updateCrawlButtons();
  }
}

function moveSite(siteId, direction) {
  const index = sites.findIndex(site => site.id === siteId);
  const targetIndex = index + direction;
  if (index < 0 || targetIndex < 0 || targetIndex >= sites.length) return;
  const orderedIds = sites.map(site => site.id);
  [orderedIds[index], orderedIds[targetIndex]] = [orderedIds[targetIndex], orderedIds[index]];
  persistSiteOrder(orderedIds);
}

function stopEditing() {
  editingSiteId = null;
  siteForm.reset();
  siteSaveButton.textContent = '添加网站';
  siteCancelButton.classList.add('hidden');
}

siteForm.addEventListener('submit', async event => {
  event.preventDefault();
  siteSaveButton.disabled = true;
  const payload = { name: siteName.value.trim(), sitemap_url: siteSitemapUrl.value.trim() };
  try {
    const site = await requestJson(editingSiteId === null ? '/api/sites' : `/api/sites/${editingSiteId}`, {
      method: editingSiteId === null ? 'POST' : 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    stopEditing();
    await loadSites(site.id);
    showNotice('网站配置已保存。');
  } catch (error) { showNotice(error.message, true); }
  finally { siteSaveButton.disabled = false; }
});
siteCancelButton.addEventListener('click', stopEditing);
siteCards.addEventListener('click', async event => {
  const action = event.target.closest('[data-action]');
  const card = event.target.closest('[data-site-id]');
  if (!action || !card) return;
  const siteId = Number(card.dataset.siteId);
  const site = sites.find(item => item.id === siteId);
  if (!site) return;
  try {
    if (action.dataset.action === 'discovery-details') {
      const data = discoveryScores?.sites?.[siteId];
      if (!data) return;
      const dialog = document.createElement('dialog');
      dialog.innerHTML = `<h3>${escapeHtml(site.name)} · 评分明细</h3><p>统计窗口：${escapeHtml(discoveryScores.window_start)} 至 ${escapeHtml(discoveryScores.window_end)}</p><p>参数版本 ${discoveryScores.version} · 计算时间 ${escapeHtml(discoveryScores.calculated_at)}</p>${data.details.map(d => `<div class="discovery-detail"><strong>${escapeHtml(d.keyword)}</strong> · ${escapeHtml(d.status)}${d.in_popliqo ? ' · Popliqo 已有关键词（按有效发现计）' : ''} · 相似度 ${scoreNumber(d.score)} · 积分 ${d.points == null ? '待确认' : scoreNumber(d.points)}<br>本站首次 ${escapeHtml(d.first || '未知')} · 跨站最早 ${escapeHtml(d.earliest || '未知')} · 时间差 ${d.delay_hours == null ? '未知' : scoreNumber(d.delay_hours) + ' 小时'}<br>归并及身份：${d.verified ? '已核实' : '待核查'} · ${escapeHtml(d.reason || '')}<br>${d.urls.map(url => `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(url)}</a>`).join('<br>')}</div>`).join('')}<button type="button">关闭</button>`;
      document.body.appendChild(dialog); dialog.querySelector('button').addEventListener('click', () => dialog.close());
      dialog.addEventListener('close', () => dialog.remove()); dialog.showModal();
    }
    if (action.dataset.action === 'copy-domain') {
      if (!navigator.clipboard?.writeText) throw new Error('当前浏览器无法复制，请手动复制域名。');
      const domain = new URL(site.sitemap_url).hostname;
      await navigator.clipboard.writeText(domain);
      showNotice(`已复制域名：${domain}`);
    }
    if (action.dataset.action === 'upload-traffic') card.querySelector('[data-upload-traffic]').click();
    if (action.dataset.action === 'preview-traffic') {
      const dialog = document.createElement('dialog');
      dialog.className = 'traffic-dialog';
      dialog.innerHTML = `<div class="traffic-dialog-head"><strong>${escapeHtml(site.name)} · 流量趋势</strong><button type="button" aria-label="关闭">关闭</button></div><img src="/api/sites/${siteId}/traffic-image?v=${trafficImageVersion}" alt="${escapeHtml(site.name)} 流量趋势大图">`;
      document.body.appendChild(dialog);
      dialog.querySelector('button').addEventListener('click', () => dialog.close());
      dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
      dialog.addEventListener('close', () => dialog.remove());
      dialog.showModal();
    }
    if (action.dataset.action === 'capture-traffic') {
      if (capturingAllTraffic || capturingTrafficId !== null) return;
      capturingTrafficId = siteId;
      updateCrawlButtons();
      showNotice('正在打开 traffic.cv 查询并截取流量图，请稍候。');
      try {
        await requestJson(`/api/sites/${siteId}/traffic-image/capture`, { method: 'POST' });
        site.has_traffic_image = true;
        trafficImageVersion = Date.now();
        showNotice('流量图已获取。');
      } finally {
        capturingTrafficId = null;
        updateCrawlButtons();
      }
    }
    if (action.dataset.action === 'select') await selectSite(siteId);
    if (action.dataset.action === 'crawl') await crawlSite(siteId);
    if (action.dataset.action === 'edit') {
      editingSiteId = siteId;
      siteName.value = site.name;
      siteSitemapUrl.value = site.sitemap_url;
      siteSaveButton.textContent = '保存修改';
      siteCancelButton.classList.remove('hidden');
      siteName.focus();
    }
    if (action.dataset.action === 'toggle') {
      await requestJson(`/api/sites/${siteId}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: !site.enabled }) });
      await loadSites(siteId);
      await loadDiscoveryScores();
      showNotice(site.enabled ? '网站已停用。' : '网站已启用。');
    }
    if (action.dataset.action === 'move-up') moveSite(siteId, -1);
    if (action.dataset.action === 'move-down') moveSite(siteId, 1);
    if (action.dataset.action === 'delete') {
      if (!window.confirm(`确定删除“${site.name}”及其全部抓取历史吗？此操作无法撤销。`)) return;
      const response = await fetch(`/api/sites/${siteId}`, { method: 'DELETE' });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || `删除失败（${response.status}）。`);
      }
      if (editingSiteId === siteId) stopEditing();
      await loadSites(selectedSiteId === siteId ? null : selectedSiteId);
      showNotice('网站及其抓取历史已删除。');
    }
  } catch (error) { showNotice(error.message, true); }
});
async function uploadTrafficImage(siteId, file) {
  const data = new FormData();
  data.append('image', file);
  await requestJson(`/api/sites/${siteId}/traffic-image`, { method: 'POST', body: data });
  const site = sites.find(item => item.id === siteId);
  if (site) site.has_traffic_image = true;
  trafficImageVersion = Date.now();
  renderSiteCards(sites);
  showNotice('图片已上传。');
}
siteCards.addEventListener('change', async event => {
  const input = event.target.closest('[data-upload-traffic]');
  if (!input || !input.files.length) return;
  const siteId = Number(input.closest('[data-site-id]').dataset.siteId);
  try { await uploadTrafficImage(siteId, input.files[0]); }
  catch (error) { showNotice(error.message, true); input.value = ''; }
});
siteCards.addEventListener('paste', async event => {
  const box = event.target.closest('[data-paste-traffic]');
  if (!box) return;
  event.preventDefault();
  if (capturingAllTraffic || capturingTrafficId !== null) {
    showNotice('正在获取流量截图，请稍后再粘贴。', true);
    return;
  }
  const item = Array.from(event.clipboardData?.items || []).find(value => value.kind === 'file' && value.type.startsWith('image/'));
  const file = item?.getAsFile();
  if (!file) {
    showNotice('剪贴板中没有图片，请先复制图片。', true);
    return;
  }
  const siteId = Number(box.closest('[data-site-id]').dataset.siteId);
  try { await uploadTrafficImage(siteId, file); }
  catch (error) { showNotice(error.message, true); }
});
siteCards.addEventListener('dragstart', event => {
  const card = event.target.closest('[data-site-id]');
  const interactiveButton = event.target.closest('button');
  if (siteSort.value !== 'manual' || !card || reorderingSites || (interactiveButton && !interactiveButton.hasAttribute('data-drag-handle'))) {
    event.preventDefault();
    return;
  }
  draggingSiteId = Number(card.dataset.siteId);
  card.classList.add('dragging');
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', String(draggingSiteId));
});
siteSort.addEventListener('change', () => renderSiteCards(sites));
siteCards.addEventListener('dragover', event => {
  if (draggingSiteId !== null) event.preventDefault();
});
siteCards.addEventListener('drop', event => {
  event.preventDefault();
  const target = event.target.closest('[data-site-id]');
  const sourceId = draggingSiteId;
  draggingSiteId = null;
  siteCards.querySelectorAll('.dragging').forEach(card => card.classList.remove('dragging'));
  if (!target || sourceId === null) return;
  const targetId = Number(target.dataset.siteId);
  if (targetId === sourceId) return;
  const orderedIds = sites.map(site => site.id).filter(siteId => siteId !== sourceId);
  const targetIndex = orderedIds.indexOf(targetId);
  const afterTarget = event.clientX > target.getBoundingClientRect().left + target.getBoundingClientRect().width / 2;
  orderedIds.splice(targetIndex + (afterTarget ? 1 : 0), 0, sourceId);
  persistSiteOrder(orderedIds);
});
siteCards.addEventListener('dragend', () => {
  draggingSiteId = null;
  siteCards.querySelectorAll('.dragging').forEach(card => card.classList.remove('dragging'));
});
button.addEventListener('click', () => { if (selectedSiteId !== null) crawlSite(selectedSiteId); });
crawlAllButton.addEventListener('click', crawlAll);
historyList.addEventListener('click', event => { const item = event.target.closest('[data-id]'); if (item) selectCrawl(Number(item.dataset.id)).catch(error => showNotice(error.message, true)); });
rows.addEventListener('click', event => { if (event.target.matches('.copy')) navigator.clipboard.writeText(event.target.dataset.url).then(() => { event.target.textContent = '已复制'; setTimeout(() => event.target.textContent = '复制', 1200); }).catch(error => showNotice(error.message, true)); });
urlFilter.addEventListener('input', applyFilters);
groupFilter.addEventListener('change', applyFilters);
document.querySelector('#clear-filters').addEventListener('click', () => { urlFilter.value = ''; groupFilter.value = ''; applyFilters(); });
loadSites().then(() => Promise.all([pollTrafficJob(), loadDiscoveryScores()])).catch(error => showNotice(error.message, true));
