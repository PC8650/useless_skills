(() => {
  const drawer = document.querySelector('.page-annotation');
  if (!drawer) return JSON.stringify({found: false});
  const blocks = [];
  drawer.querySelectorAll('*').forEach(el => {
    if (el.children.length) return;
    const t = (el.textContent || '').trim();
    if (t && t.length > 1 && !/^(关闭此对话框|页面批注|×)$/.test(t)) blocks.push(t);
  });
  return JSON.stringify({found: true, count: blocks.length, blocks: blocks.slice(0, 40)});
})()