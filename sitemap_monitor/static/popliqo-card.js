(() => {
  const card = document.querySelector('#popliqo-card');
  if (!card) return;
  let info = null, busy = false, message = '', messageIsError = false, imageVersion = Date.now();
  const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const time = value => value ? new Intl.DateTimeFormat('zh-CN', {dateStyle:'medium', timeStyle:'short'}).format(new Date(value)) : '尚未抓取';
  async function request(url, options) {
    const response = await fetch(url, options);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || body.error_message || `请求失败（${response.status}）`);
    return body;
  }
  function render() {
    if (!info) { card.innerHTML = `<p class="popliqo-message error">${escapeHtml(message || '正在加载 Popliqo…')}</p>`; return; }
    const status = info.status === 'success' ? '成功' : info.status === 'failed' ? '失败' : '尚未抓取';
    const disabled = busy ? 'disabled' : '';
    card.innerHTML = `<div class="site-card-top"><h2>Popliqo</h2><span class="site-status">${status}</span></div>
      <div class="site-url-row"><a class="site-url" href="https://popliqo.com/" target="_blank" rel="noopener noreferrer">popliqo.com</a><button type="button" class="copy-domain" data-action="copy" aria-label="复制 Popliqo 域名" title="复制域名"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="8" y="8" width="11" height="12" rx="2"></rect><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h2"></path></svg></button></div>
      <p class="site-counts">模板 ${info.total_links ?? '—'} · 新增 ${info.new_links ?? '—'}</p><p class="popliqo-time">最近抓取：${escapeHtml(time(info.finished_at))}</p>
      <div class="traffic-image-area">${info.has_traffic_image ? `<button type="button" class="traffic-thumbnail" data-action="preview" aria-label="查看 Popliqo 流量大图"><img src="/api/popliqo-card/traffic-image?v=${imageVersion}" alt="Popliqo 流量趋势缩略图"></button>` : '<button type="button" class="traffic-placeholder" data-paste aria-label="Popliqo 暂无流量图，点击后按 Ctrl+V 粘贴图片">暂无流量图<br>点击后按 Ctrl+V 粘贴</button>'}
      <div class="traffic-image-actions"><button type="button" class="secondary" data-action="upload" ${disabled}>上传图片</button><input type="file" accept="image/png,image/jpeg,image/webp,image/gif" data-upload hidden><button type="button" class="secondary" data-action="capture" ${disabled}>${busy ? '处理中…' : '一键获取'}</button></div></div>
      <div class="popliqo-actions"><button type="button" class="popliqo-refresh" data-action="refresh" ${disabled}>抓取模板</button><button type="button" class="secondary popliqo-refresh" data-action="view-templates" ${disabled}>查看模板</button></div>${message ? `<p class="popliqo-message ${messageIsError ? 'error' : ''}" role="status">${escapeHtml(message)}</p>` : ''}`;
  }
  async function load() { info = await request('/api/popliqo-card'); render(); }
  async function upload(file) {
    const form = new FormData(); form.append('image', file);
    await request('/api/popliqo-card/traffic-image', {method:'POST', body:form});
    info.has_traffic_image = true; imageVersion = Date.now(); message = '图片已上传。';
  }
  async function viewTemplates() {
    const dialog = document.createElement('dialog');
    dialog.className = 'popliqo-template-dialog';
    dialog.innerHTML = `<div class="traffic-dialog-head"><strong>Popliqo 抓取内容</strong><button type="button" data-close>关闭</button></div><p class="muted" data-template-summary>正在加载…</p><label class="popliqo-search">搜索模板或链接<input type="search" data-template-search placeholder="输入名称或链接"></label><div class="popliqo-template-list" data-template-list></div>`;
    document.body.appendChild(dialog);
    dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => dialog.remove());
    dialog.showModal();
    const summary = dialog.querySelector('[data-template-summary]');
    const list = dialog.querySelector('[data-template-list]');
    const search = dialog.querySelector('[data-template-search]');
    try {
      const result = await request('/api/popliqo-card/templates');
      const items = result.items || [];
      function update() {
        const query = search.value.trim().toLowerCase();
        const visible = items.filter(item => [item.keyword_name, item.slug, item.url].some(value => String(value || '').toLowerCase().includes(query)));
        summary.textContent = result.crawl_id ? `最近一次成功抓取：${time(result.finished_at)} · 显示 ${visible.length} / ${items.length} 条路由` : '尚未成功抓取，请先点击“抓取模板”。';
        list.innerHTML = visible.length ? visible.map(item => {
          const name = item.keyword_name || String(item.slug || '').replace(/[-_]+/g, ' ');
          const label = item.status === 'pending' ? '待分析' : ({template:'模板',generic_tool:'非模板',ignored:'已忽略'}[item.label] || '已分析');
          let link = '';
          try { const url = new URL(item.url); if (url.protocol === 'https:' && ['popliqo.com', 'www.popliqo.com'].includes(url.hostname)) link = url.href; } catch (_) {}
          return `<article class="popliqo-template-item"><div class="popliqo-template-row"><strong>${escapeHtml(name)}</strong><span class="badge">${escapeHtml(label)}</span></div>${link ? `<a href="${escapeHtml(link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(link)}</a>` : `<span>${escapeHtml(item.url || '')}</span>`}<div class="popliqo-template-meta">首次发现：${escapeHtml(time(item.discovered_at))} · Sitemap 更新：${escapeHtml(item.sitemap_lastmod || '未知')}</div>${item.analysis_note ? `<p>${escapeHtml(item.analysis_note)}</p>` : ''}</article>`;
        }).join('') : '<p class="muted">没有可显示的抓取内容。</p>';
      }
      search.addEventListener('input', update);
      update();
    } catch (error) { summary.textContent = `无法读取抓取内容：${error.message}`; }
  }
  card.addEventListener('click', async event => {
    const action = event.target.closest('[data-action]');
    if (!action || !info || busy) return;
    if (action.dataset.action === 'upload') { card.querySelector('[data-upload]').click(); return; }
    if (action.dataset.action === 'view-templates') { await viewTemplates(); return; }
    if (action.dataset.action === 'preview') {
      const dialog = document.createElement('dialog'); dialog.className = 'traffic-dialog';
      dialog.innerHTML = `<div class="traffic-dialog-head"><strong>Popliqo · 流量趋势</strong><button type="button" aria-label="关闭">关闭</button></div><img src="/api/popliqo-card/traffic-image?v=${imageVersion}" alt="Popliqo 流量大图">`;
      document.body.appendChild(dialog); dialog.querySelector('button').addEventListener('click', () => dialog.close());
      dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
      dialog.addEventListener('close', () => dialog.remove()); dialog.showModal(); return;
    }
    busy = true; message = ''; messageIsError = false; render();
    try {
      if (action.dataset.action === 'copy') { await navigator.clipboard.writeText('popliqo.com'); message = '域名已复制。'; }
      if (action.dataset.action === 'refresh') { await request('/api/popliqo-card/refresh', {method:'POST'}); await load(); message = '模板抓取完成。'; }
      if (action.dataset.action === 'capture') { await request('/api/popliqo-card/traffic-image/capture', {method:'POST'}); info.has_traffic_image = true; imageVersion = Date.now(); message = '流量图已获取。'; }
    } catch (error) { message = error.message; messageIsError = true; }
    finally { busy = false; render(); }
  });
  card.addEventListener('change', async event => {
    const input = event.target.closest('[data-upload]');
    if (!input || !input.files.length || busy) return;
    busy = true; messageIsError = false;
    try { await upload(input.files[0]); } catch (error) { message = error.message; messageIsError = true; }
    finally { busy = false; render(); }
  });
  card.addEventListener('paste', async event => {
    if (!event.target.closest('[data-paste]')) return;
    event.preventDefault();
    if (busy) return;
    const file = Array.from(event.clipboardData?.items || []).find(item => item.kind === 'file' && item.type.startsWith('image/'))?.getAsFile();
    if (!file) { message = '剪贴板中没有图片，请先复制图片。'; messageIsError = true; render(); return; }
    busy = true; messageIsError = false;
    try { await upload(file); } catch (error) { message = error.message; messageIsError = true; }
    finally { busy = false; render(); }
  });
  load().catch(error => { message = error.message; messageIsError = true; render(); });
})();
