const manualDialog = document.querySelector('#manual-social-dialog');
const manualForm = document.querySelector('#manual-social-form');
const manualInputs = {tiktok: document.querySelector('#manual-social-tiktok'), instagram: document.querySelector('#manual-social-instagram')};
const manualStatus = document.querySelector('#manual-social-status');
let manualItem = null;

rows.addEventListener('click', event => {
  const button = event.target.closest('button[data-edit-social-id]');
  if (!button) return;
  manualItem = data.find(item => String(item.id) === button.dataset.editSocialId);
  if (!manualItem) return;
  document.querySelector('#manual-social-keyword').textContent = manualItem.keyword_name;
  manualStatus.textContent = '';
  for (const [platform, input] of Object.entries(manualInputs)) input.value = manualItem.social?.platforms?.[platform]?.score ?? '';
  manualDialog.showModal();
});
document.querySelector('#manual-social-cancel').addEventListener('click', () => manualDialog.close());
manualForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (!manualItem || !manualForm.reportValidity()) return;
  const scores = {};
  for (const [platform, input] of Object.entries(manualInputs)) {
    if (input.value === '') continue;
    const score = Number(input.value);
    if (score !== manualItem.social?.platforms?.[platform]?.score) scores[platform] = score;
  }
  if (!Object.keys(scores).length) { manualStatus.textContent = '请修改至少一个平台的分数。'; return; }
  const button = manualForm.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const response = await fetch(`/api/keyword-research/${manualItem.id}/social/scores`, {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({scores})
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
