(() => {
  // Passive evidence only: hints guide LLM probe selection; never classify page behavior.
  const cleanUrl = v => String(v || '').split('#')[0].split('?')[0].slice(0, 240);
  const attrCounts = {};
  const classTokens = {};
  const customElements = {};
  const markerAttrs = ['data-v-', 'data-reactroot', 'ng-', 'x-data', 'x-component', 'wire:', 'svelte-'];
  Array.from(document.querySelectorAll('*')).slice(0, 8000).forEach(el => {
    Array.from(el.attributes || []).forEach(a => {
      const n = a.name;
      markerAttrs.forEach(marker => { if (n === marker || n.indexOf(marker) === 0) attrCounts[n] = (attrCounts[n] || 0) + 1; });
    });
    const tag = el.tagName.toLowerCase();
    if (tag.indexOf('-') > 0) customElements[tag] = (customElements[tag] || 0) + 1;
    String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className || '')
      .split(/\s+/).filter(Boolean).slice(0, 12).forEach(token => { classTokens[token] = (classTokens[token] || 0) + 1; });
  });
  const resources = Array.from(document.querySelectorAll('script[src],link[href]')).slice(0, 300)
    .map(e => cleanUrl(e.getAttribute('src') || e.getAttribute('href'))).filter(Boolean);
  const globals = ['Vue','React','ReactDOM','angular','Svelte','__NEXT_DATA__','__NUXT__','webpackJsonp','__webpack_require__']
    .filter(k => { try { return typeof window[k] !== 'undefined'; } catch (_) { return false; } });
  const top = obj => Object.keys(obj).sort((a,b) => obj[b] - obj[a]).slice(0, 40)
    .map(k => ({token:k, count:obj[k]}));
  return {
    schema: 'framework-hints/1', authoritative: false,
    globals, resources, marker_attributes: top(attrCounts), custom_elements: top(customElements),
    class_tokens: top(classTokens),
    note: 'Evidence for LLM probe selection only; do not use as a framework gate, semantic classifier, or completeness proof.'
  };
})()
