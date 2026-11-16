const metricSelect = document.querySelector('#comparison-metric');
const comparisonRows = document.querySelector('#comparison-rows');
const comparisonStatus = document.querySelector('#comparison-status');
const comparisonTime = document.querySelector('#comparison-time');
const percentMetrics = new Set(['valid_ratio', 'low_ratio', 'coverage']);
let comparisonSites = [];
let comparisonSnapshot = null;
const escapeText = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c]);

function metricValue(score, key) {
  if (!score) return null;
  if (key === 'coverage') return score.candidates ? score.classified / score.candidates : null;
  if (['points', 'bonus', 'deduction'].includes(key) && !score.classified) return null;
  const value = score[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function renderComparison() {
  const key = metricSelect.value;
  const data = comparisonSites.filter(site => site.enabled).map(site => ({site, score: comparisonSnapshot?.sites?.[site.id], value: metricValue(comparisonSnapshot?.sites?.[site.id], key)}));
  data.sort((a, b) => a.value === null ? (b.value === null ? 0 : 1) : b.value === null ? -1 : b.value - a.value);
  const values = data.map(row => row.value).filter(value => value !== null);
  const maximum = Math.max(0, ...values), minimum = Math.min(0, ...values);
  const range = maximum - minimum;
  const zero = range ? -minimum / range * 100 : 0;
  comparisonRows.innerHTML = data.map(({site, score, value}) => {
    const position = range && value !== null ? value / range * 100 : 0;
    const left = Math.min(zero, zero + position), width = Math.abs(position);
    const text = value === null ? '暂无数据' : percentMetrics.has(key) ? `${(value * 100).toFixed(1)}%` : value.toFixed(2);
    const caution = score && (score.pending_review || score.pending_score) ? ' · 数据不完整' : '';
    return `<tr><th scope="row">${escapeText(site.name)}${site.enabled ? '' : '（已停用）'}${caution}</th><td><div class="comparison-track" aria-hidden="true"><span class="comparison-zero" style="left:${zero}%"></span><span class="comparison-bar ${value < 0 ? 'negative' : ''}" style="left:${left}%;width:${width}%"></span></div></td><td>${escapeText(text)}</td></tr>`;
  }).join('');
  comparisonStatus.textContent = !comparisonSnapshot ? '尚未计算评分，请回到站点监控点击“手动刷新发现能力分数”。' : !data.length ? '暂无启用的监控网站。' : !values.length ? '该指标暂无数据。' : `${metricSelect.selectedOptions[0].textContent} · ${values.length} 个网站有数据`;
}

async function initializeComparison() {
  try {
    const responses = await Promise.all([fetch('/api/sites'), fetch('/api/discovery-scores')]);
    if (responses.some(response => !response.ok)) throw new Error('无法加载网站数据');
    [comparisonSites, comparisonSnapshot] = await Promise.all(responses.map(response => response.json()));
    comparisonTime.textContent = comparisonSnapshot ? `计算时间：${new Date(comparisonSnapshot.calculated_at).toLocaleString('zh-CN')} · 最近 ${comparisonSnapshot.parameters.window_days} 天` : '尚未刷新评分';
    renderComparison();
  } catch (error) {
    comparisonTime.textContent = '加载失败';
    comparisonStatus.textContent = error.message || '无法加载网站数据，请刷新页面重试。';
  }
}
metricSelect.addEventListener('change', renderComparison);
initializeComparison();
