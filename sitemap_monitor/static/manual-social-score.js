const manualDialog = document.querySelector('#manual-social-dialog');
const manualForm = document.querySelector('#manual-social-form');
const manualPlatform = document.querySelector('#manual-social-platform');
const manualScore = document.querySelector('#manual-social-score');
const manualStatus = document.querySelector('#manual-social-status');
let manualItem = null;

function showManualPlatformScore() {
  manualScore.value = manualItem?.social?.platforms?.[manualPlatform.value]?.score ?? '';
}

rows.addEventListener('click', event => {
  const button = event.target.closest('button[data-edit-social-id]');
  if (!button) return;
  manualItem = data.find(item => String(item.id) === button.dataset.editSocialId);
  if (!manualItem) return;
  document.querySelector('#manual-social-keyword').textContent = manualItem.keyword_name;
  manualPlatform.value = 'tiktok';
  manualStatus.textContent = '';
  showManualPlatformScore();
  manualDialog.showModal();
});
manualPlatform.addEventListener('change', showManualPlatformScore);
document.querySelector('#manual-social-cancel').addEventListener('click', () => manualDialog.close());
manualForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (!manualItem || !manualForm.reportValidity()) return;
  const button = manualForm.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const response = await fetch(`/api/keyword-research/${manualItem.id}/social/${manualPlatform.value}/score`, {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({score: Number(manualScore.value)})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '保存失败');
    manualItem.social = result;
    render();
    manualDialog.close();
    status.textContent += ' · 平台分数已保存；网站发现能力积分需手动刷新。';
  } catch (error) { manualStatus.textContent = error.message; }
  finally { button.disabled = false; }
});
