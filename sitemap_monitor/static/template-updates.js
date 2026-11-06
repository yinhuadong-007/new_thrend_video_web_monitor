const inventoryStart = document.querySelector('#inventory-start');
const inventoryEnd = document.querySelector('#inventory-end');
const inventoryTimeBasis = document.querySelector('#inventory-time-basis');
const inventorySort = document.querySelector('#inventory-sort');
const inventoryIncludePopliqo = document.querySelector('#inventory-include-popliqo');
const inventoryRows = document.querySelector('#inventory-rows');
const inventoryCaption = document.querySelector('#inventory-caption');
const inventoryPriorityStatus = document.querySelector('#inventory-priority-status');
const inventoryLinkDialog = document.querySelector('#inventory-link-dialog');
const inventoryLinkTitle = document.querySelector('#inventory-link-title');
const inventoryLinkList = document.querySelector('#inventory-link-list');
const keywordMergePanel = document.querySelector('#keyword-merge-panel');
const keywordMergeForm = document.querySelector('#keyword-merge-form');
const keywordMergeTarget = document.querySelector('#keyword-merge-target');
const keywordMergeSources = document.querySelector('#keyword-merge-sources');
const keywordMergeStatus = document.querySelector('#keyword-merge-status');
const keywordMergeList = document.querySelector('#keyword-merge-list');
const keywordNameOptions = document.querySelector('#keyword-name-options');
let currentInventoryGroups = [];
let inventoryRequest = 0;

const displayTime = value => value ? new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '尚未抓取';
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `请求失败（${response.status}）。`);
  return body;
}

function templateReportUrl(url) {
  const text = escapeHtml(url);
  return /^https?:\/\//i.test(url) ? `<a href="${text}" target="_blank" rel="noopener noreferrer">${text}</a>` : text;
}

function prioritySelect(group, index) {
  const value = group.user_priority == null ? '' : String(group.user_priority);
  const options = [''].concat(Array.from({ length: 9 }, (_, number) => String(number + 1)));
  return `<select class="inventory-priority-select" data-priority-index="${index}" aria-label="${escapeHtml(group.keyword_name)} 的优先级">${options.map(option =>
    `<option value="${option}"${option === value ? ' selected' : ''}>${option || '-'}</option>`).join('')}</select>`;
}

function localDateTimeValue(date) {
  const pad = value => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function resetInventoryTimes() {
  const end = new Date();
  inventoryEnd.value = localDateTimeValue(end);
  inventoryStart.value = localDateTimeValue(new Date(end.getTime() - 72 * 60 * 60 * 1000));
}

async function loadRecentInventory() {
  const requestId = ++inventoryRequest;
  const start = new Date(inventoryStart.value);
  const end = new Date(inventoryEnd.value);
  if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || start > end) {
    inventoryCaption.textContent = '请选择有效的开始和结束时间。';
    return;
  }
  inventoryCaption.textContent = '正在按时间读取已入库结果…';
  inventoryRows.innerHTML = '<tr><td colspan="7" class="empty">正在加载…</td></tr>';
  currentInventoryGroups = [];
  if (inventoryLinkDialog.open) inventoryLinkDialog.close();
  try {
    const query = new URLSearchParams({ start: start.toISOString(), end: end.toISOString(), time_basis: inventoryTimeBasis.value, include_popliqo: inventoryIncludePopliqo.checked ? '1' : '0' });
    const result = await requestJson(`/api/template-inventory?${query}`);
    if (requestId !== inventoryRequest) return;
    currentInventoryGroups = [...result.groups];
    if (inventorySort.value === 'priority') {
      currentInventoryGroups.sort((left, right) => (left.user_priority ?? 10) - (right.user_priority ?? 10));
    }
    const missing = result.missing_time_link_count ? ` · ${result.missing_time_link_count} 条缺少更新时间，未参与筛选（${result.missing_time_sites.join('、')}）` : '';
    const excluded = !inventoryIncludePopliqo.checked && result.excluded_group_count ? ` · 已排除 Popliqo 已有模板 ${result.excluded_group_count} 组` : '';
    const basisLabel = result.time_basis === 'latest' ? '最近更新时间' : '最早出现时间';
    inventoryCaption.textContent = `${displayTime(result.window_start)} 至 ${displayTime(result.window_end)} · 按${basisLabel}筛选 · ${result.groups.length} 组关键词 · ${result.template_count} 个站内去重入口 · ${result.link_count} 条组内链接${excluded}${missing}`;
    if (!result.groups.length) {
      inventoryRows.innerHTML = '<tr><td colspan="7" class="empty">该时间段没有符合所选时间依据的模板组。</td></tr>';
      return;
    }
    inventoryRows.innerHTML = currentInventoryGroups.map((group, index) => `<tr>
      <td><strong>${escapeHtml(group.keyword_name)}</strong></td>
      <td>${prioritySelect(group, index)}</td>
      <td>${group.template_count}</td><td>${group.site_count}</td>
      <td>${escapeHtml(group.earliest_lastmod)}</td><td>${escapeHtml(group.latest_lastmod)}</td>
      <td><button type="button" class="inventory-link-button" data-group-index="${index}">查看 ${group.links.length} 条链接</button> <button type="button" class="inventory-link-button" data-merge-index="${index}">加入合并列表</button></td>
    </tr>`).join('');
  } catch (error) {
    if (requestId !== inventoryRequest) return;
    inventoryCaption.textContent = `结果加载失败：${error.message}`;
    inventoryRows.innerHTML = '<tr><td colspan="7" class="empty">请调整时间后重试。</td></tr>';
  }
}

inventoryRows.addEventListener('change', async event => {
  const select = event.target.closest('[data-priority-index]');
  if (!select) return;
  const group = currentInventoryGroups[Number(select.dataset.priorityIndex)];
  if (!group) return;
  const previous = group.user_priority == null ? '' : String(group.user_priority);
  const priority = select.value === '' ? null : Number(select.value);
  select.disabled = true;
  inventoryPriorityStatus.textContent = `正在保存 ${group.keyword_name} 的优先级…`;
  try {
    const saved = await requestJson('/api/template-priorities', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ keyword_name: group.keyword_name, priority }),
    });
    group.user_priority = saved.user_priority;
    inventoryPriorityStatus.textContent = `${group.keyword_name} 的优先级已保存为 ${saved.user_priority ?? '-'}。`;
    if (inventorySort.value === 'priority') await loadRecentInventory();
  } catch (error) {
    select.value = previous;
    inventoryPriorityStatus.textContent = `优先级保存失败：${error.message}`;
  } finally {
    select.disabled = false;
  }
});

inventoryRows.addEventListener('click', event => {
  const add = event.target.closest('[data-merge-index]');
  if (add) {
    const group = currentInventoryGroups[Number(add.dataset.mergeIndex)];
    if (!group) return;
    const names = keywordMergeSources.value.split(/\r?\n/).map(name => name.trim()).filter(Boolean);
    if (!names.some(name => name.toLocaleLowerCase() === group.keyword_name.toLocaleLowerCase())) names.push(group.keyword_name);
    keywordMergeSources.value = names.join('\n');
    keywordMergePanel.open = true;
    keywordMergeSources.focus();
    return;
  }
  const button = event.target.closest('[data-group-index]');
  if (!button) return;
  const group = currentInventoryGroups[Number(button.dataset.groupIndex)];
  if (!group) return;
  inventoryLinkTitle.textContent = `${group.keyword_name} · ${group.links.length} 条链接`;
  inventoryLinkList.innerHTML = group.links.map(link => `<li>
    <strong>${escapeHtml(link.site_name)}</strong> <span class="badge">${link.confidence === 'review' ? '待核验' : '明确入口'}</span>
    ${link.source_keyword_name && link.source_keyword_name !== group.keyword_name ? `<div class="muted">原关键词：${escapeHtml(link.source_keyword_name)}</div>` : ''}
    <div>${templateReportUrl(link.url)}</div>
    <div class="muted">${link.time_is_inventory_fallback ? "入库时间（替代日期）" : "最早出现"}：${escapeHtml(link.earliest_lastmod)} · ${link.time_is_inventory_fallback ? "替代日期" : "最近更新"}：${escapeHtml(link.lastmod)}</div>
  </li>`).join('');
  inventoryLinkDialog.showModal();
});
document.querySelector('#inventory-link-close').addEventListener('click', () => inventoryLinkDialog.close());

function saveInventoryFilters() { return templateFilters.serverSave({start: inventoryStart.value, end: inventoryEnd.value, time_basis: inventoryTimeBasis.value, include_popliqo: inventoryIncludePopliqo.checked}); }
function applySharedFilters(value) { inventoryStart.value = value.start; inventoryEnd.value = value.end; inventoryTimeBasis.value = value.time_basis; inventoryIncludePopliqo.checked = value.include_popliqo; }
async function saveAndLoadInventory() { const start = new Date(inventoryStart.value), end = new Date(inventoryEnd.value); if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || start > end) { inventoryCaption.textContent = '请选择有效的开始和结束时间'; return; } try { await saveInventoryFilters(); await loadRecentInventory(); } catch(e) { inventoryCaption.textContent = e.message; } }
document.querySelector('#inventory-apply').addEventListener('click', saveAndLoadInventory);
inventoryIncludePopliqo.addEventListener('change', saveAndLoadInventory);
inventoryTimeBasis.addEventListener('change', saveAndLoadInventory);
inventorySort.addEventListener('change', loadRecentInventory);
document.querySelector('#inventory-reset').addEventListener('click', () => { applySharedFilters(templateFilters.recent()); saveAndLoadInventory(); });

async function loadKeywordMergeData() {
  const [names, merges] = await Promise.all([
    requestJson('/api/keyword-names'), requestJson('/api/keyword-merges'),
  ]);
  keywordNameOptions.innerHTML = names.map(name => `<option value="${escapeHtml(name)}"></option>`).join('');
  keywordMergeList.innerHTML = merges.length ? merges.map(merge => `<div class="keyword-merge-item">
    <span>${escapeHtml(merge.source_name)} → <strong>${escapeHtml(merge.target_name)}</strong></span>
    <button type="button" class="secondary" data-unmerge-name="${escapeHtml(merge.source_name)}">撤销</button>
  </div>`).join('') : '<p class="muted">尚无手动合并记录。</p>';
}

keywordMergeForm.addEventListener('submit', async event => {
  event.preventDefault();
  const target_name = keywordMergeTarget.value.trim();
  const source_names = keywordMergeSources.value.split(/\r?\n/).map(name => name.trim()).filter(Boolean);
  if (!target_name || !source_names.length) {
    keywordMergeStatus.textContent = '请选择统一名称并填写至少一个原名称。';
    return;
  }
  keywordMergeStatus.textContent = '正在保存合并…';
  try {
    await requestJson('/api/keyword-merges', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ target_name, source_names }) });
    keywordMergeSources.value = '';
    keywordMergeStatus.textContent = `已保存 ${source_names.length} 个名称的合并。`;
    await Promise.all([loadKeywordMergeData(), loadRecentInventory()]);
  } catch (error) {
    keywordMergeStatus.textContent = `保存失败：${error.message}`;
  }
});

keywordMergeList.addEventListener('click', async event => {
  const button = event.target.closest('[data-unmerge-name]');
  if (!button) return;
  button.disabled = true;
  try {
    await requestJson('/api/keyword-merges', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ source_name: button.dataset.unmergeName }) });
    keywordMergeStatus.textContent = `已撤销 ${button.dataset.unmergeName} 的合并。`;
    await Promise.all([loadKeywordMergeData(), loadRecentInventory()]);
  } catch (error) {
    keywordMergeStatus.textContent = `撤销失败：${error.message}`;
    button.disabled = false;
  }
});

templateFilters.initialize().then(({value}) => { applySharedFilters(value); return loadRecentInventory(); }).catch(e => { inventoryCaption.textContent = e.message; });
window.addEventListener('storage', event => { if (event.key === templateFilters.key) { applySharedFilters(templateFilters.read()); loadRecentInventory(); } });
loadKeywordMergeData().catch(error => { keywordMergeStatus.textContent = `合并列表加载失败：${error.message}`; });
