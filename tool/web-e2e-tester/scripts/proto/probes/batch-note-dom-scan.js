(() => {
  const out = { batch: [], noteBtn: [], annMarkers: 0, annSample: [] };
  document.querySelectorAll('body *').forEach(el => {
    if (el.children.length) return;
    const t = (el.textContent || '').trim();
    if (/^(第一批|第二批|第三批|第四批)$/.test(t)) {
      const p = el.parentElement;
      out.batch.push({ tag: el.tagName, cls: String(el.className), pcls: p ? String(p.className) : '', txt: t });
    }
    if (t === '页面批注') {
      const p = el.parentElement, pp = p ? p.parentElement : null;
      out.noteBtn.push({ tag: el.tagName, cls: String(el.className), pcls: p ? String(p.className) : '', ppcls: pp ? String(pp.className) : '', id: el.id });
    }
  });
  const anns = document.querySelectorAll('[class*="annotation"], [class*="annote"], [id*="annotation"], [class*="ann-mark"], [class*="note-mark"]');
  out.annMarkers = anns.length;
  anns.length && Array.prototype.slice.call(anns, 0, 5).forEach(a => out.annSample.push({ tag: a.tagName, cls: String(a.className).slice(0, 80), txt: (a.textContent || '').trim().slice(0, 40) }));
  return JSON.stringify(out);
})()