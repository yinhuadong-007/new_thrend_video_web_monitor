const templateReportList = document.querySelector('#template-report-list');
const templateReportRows = document.querySelector('#template-report-rows');
const templateReportCaption = document.querySelector('#template-report-caption');
let templateReports = [];
let selectedTemplateReportId = null;
let templateReportRequestSequence = 0;

const displayTime = value => value ? new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '尚未抓取';
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `请求失败（${response.status}）。`);
  return body;
}

function templateRefreshSummary(report) {
  const refresh = report.refresh_summary || [];
  if (!refresh.length) return '未提供刷新记录';
  const count = status => refresh.filter(site => site.status === status).length;
  return `已刷新 ${count('refreshed')} · 已跳过 ${count('skipped')} · 失败 ${count('failed')}`;
}

function renderTemplateReportList() {
  templateReportList.innerHTML = templateReports.map(report => `<button type="button" class="template-report-item ${report.id === selectedTemplateReportId ? 'active' : ''}" data-report-id="${report.id}" aria-pressed="${report.id === selectedTemplateReportId}">
    <strong>生成于 ${escapeHtml(displayTime(report.created_at))}</strong>
    <span>窗口：${escapeHtml(displayTime(report.window_start))} — ${escapeHtml(displayTime(report.window_end))}</span>
    <span>${escapeHtml(templateRefreshSummary(report))}</span>
    <span>${escapeHtml(report.item_count)} 个模板</span>
  </button>`).join('');
}

async function loadTemplateReports() {
  try {
    templateReports = await requestJson('/api/template-reports');
    if (!templateReports.length) {
      templateReportList.innerHTML = '<p class="muted">暂无报告。请在 ChatGPT/Codex 中运行模板分析。</p>';
      templateReportCaption.textContent = '分析完成后，重新打开或刷新本页面查看报告。';
      return;
    }
    renderTemplateReportList();
    await selectTemplateReport(templateReports[0].id);
  } catch (error) {
    templateReportList.textContent = `报告列表加载失败：${error.message}`;
    templateReportCaption.textContent = '请刷新页面重试。';
  }
}

function templateReportUrl(url) {
  const text = escapeHtml(url);
  return /^https?:\/\//i.test(url) ? `<a href="${text}" target="_blank" rel="noopener noreferrer">${text}</a>` : text;
}

function renderTemplateReport(report) {
  const groups = report.keyword_groups || [];
  templateReportCaption.textContent = `生成于 ${displayTime(report.created_at)} · 窗口：${displayTime(report.window_start)} — ${displayTime(report.window_end)} · ${groups.length} 组关键词 · ${report.item_count} 个模板 · ${templateRefreshSummary(report)}${report.summary ? `。${report.summary}` : ''}`;
  if (!report.items.length) {
    templateReportRows.innerHTML = '<tr><td colspan="5" class="empty">这份报告没有符合条件的模板。</td></tr>';
    return;
  }
  const itemsByPosition = new Map(report.items.map(item => [item.position, item]));
  templateReportRows.innerHTML = groups.map((group, index) => `<tr>
    <td>${index + 1}</td>
    <td><strong>${escapeHtml(group.keyword_name)}</strong><p class="muted template-label">${escapeHtml(group.template_count)} 个模板</p></td>
    <td>${escapeHtml(group.site_count)} 个站点</td>
    <td>${escapeHtml(group.latest_lastmod)}</td>
    <td><details><summary>查看 ${escapeHtml(group.template_count)} 个模板</summary><ul class="template-sources">${group.positions.map(position => itemsByPosition.get(position)).filter(Boolean).map(item => `<li>
      <div>${templateReportUrl(item.display_url)}</div>
      <div class="muted">${item.label_reused ? '模板标签已复用' : '模板标签为本次分析'} · lastmod：${escapeHtml(item.latest_lastmod)}</div>
      ${item.analysis_note ? `<p class="muted template-note">${escapeHtml(item.analysis_note)}</p>` : ''}
      <details><summary>查看 ${item.sources.length} 个来源网站</summary><ul class="template-sources">${item.sources.map(source => `<li>
        <strong>${escapeHtml(source.site_name)}</strong><div>${templateReportUrl(source.url)}</div>
        <div class="muted">lastmod：${escapeHtml(source.lastmod)}</div>
        <div class="muted">快照抓取于 ${escapeHtml(displayTime(source.captured_at))} · 抓取记录 #${escapeHtml(source.crawl_id)}</div>
      </li>`).join('')}</ul></details>
    </li>`).join('')}</ul></details></td>
  </tr>`).join('');
}

async function selectTemplateReport(reportId) {
  const sequence = ++templateReportRequestSequence;
  selectedTemplateReportId = reportId;
  renderTemplateReportList();
  templateReportCaption.textContent = '正在加载模板报告…';
  templateReportRows.innerHTML = '<tr><td colspan="5" class="empty">正在加载…</td></tr>';
  try {
    const report = await requestJson(`/api/template-reports/${reportId}`);
    if (sequence !== templateReportRequestSequence || reportId !== selectedTemplateReportId) return;
    renderTemplateReport(report);
  } catch (error) {
    if (sequence !== templateReportRequestSequence || reportId !== selectedTemplateReportId) return;
    templateReportCaption.textContent = `报告加载失败：${error.message}`;
    templateReportRows.innerHTML = '<tr><td colspan="5" class="empty">请重新选择报告重试。</td></tr>';
  }
}

templateReportList.addEventListener('click', event => {
  const item = event.target.closest('[data-report-id]');
  if (item) selectTemplateReport(Number(item.dataset.reportId));
});
loadTemplateReports();
