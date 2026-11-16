function sortSiteCards(sites, scores, mode) {
  const result = sites.slice();
  if (mode === 'manual') return result;
  function value(site) {
    if (!site.enabled) return null;
    const score = scores?.[site.id];
    if (!score || (mode === 'points' && !score.classified)) return null;
    const number = score[mode];
    return typeof number === 'number' && Number.isFinite(number) ? number : null;
  }
  return result.sort((a, b) => {
    const left = value(a), right = value(b);
    return left === null ? (right === null ? 0 : 1) : right === null ? -1 : right - left;
  });
}
if (typeof module !== 'undefined') module.exports = sortSiteCards;
