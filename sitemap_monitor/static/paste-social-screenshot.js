function addSocialPasteButtons() {
  for (const row of rows.querySelectorAll('tr')) {
    const view = row.querySelector('button[data-view-id]');
    const shots = row.querySelector('.social-shots');
    if (!view || !shots) continue;
    for (const [index, platform] of ['tiktok', 'instagram'].entries()) {
      const slot = shots.children[index];
      if (!slot || slot.querySelector('[data-paste-social-id]')) continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'social-paste-button';
      button.dataset.pasteSocialId = view.dataset.viewId;
      button.dataset.pasteSocialPlatform = platform;
      button.textContent = '粘贴截图';
      button.setAttribute('aria-label', `粘贴${platform === 'tiktok' ? 'TikTok' : 'Instagram'}截图`);
      slot.appendChild(button);
    }
  }
}

rows.addEventListener('click', event => {
  const target = event.target.closest('[data-paste-social-id]');
  if (target) status.textContent = '请按 Ctrl+V 粘贴图片到所选平台。';
});
rows.addEventListener('paste', async event => {
  const target = event.target.closest('[data-paste-social-id]');
  if (!target) return;
  const image = [...(event.clipboardData?.items || [])].find(item => item.kind === 'file' && item.type.startsWith('image/'))?.getAsFile();
  if (!image) { status.textContent = '剪贴板中没有可粘贴的图片。'; return; }
  event.preventDefault();
  const item = data.find(value => String(value.id) === target.dataset.pasteSocialId);
  const platform = target.dataset.pasteSocialPlatform;
  if (!item) return;
  if (item.social?.platforms?.[platform]?.score != null && !confirm('替换截图会清除该平台当前分数，需要重新评分。确定继续吗？')) return;
  target.disabled = true;
  status.textContent = '正在保存截图…';
  try {
    const body = new FormData();
    body.append('image', image, 'screenshot.png');
    const response = await fetch(`/api/keyword-research/${item.id}/social/${platform}/screenshot`, {method:'POST', body});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '保存截图失败');
    item.social = result;
    render();
    status.textContent += ' · 截图已保存，该平台待评分。';
  } catch (error) { status.textContent = error.message; target.disabled = false; }
});
new MutationObserver(addSocialPasteButtons).observe(rows, {childList:true, subtree:true});
addSocialPasteButtons();
