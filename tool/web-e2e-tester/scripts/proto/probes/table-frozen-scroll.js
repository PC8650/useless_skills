() => {
    // 表格冻结列 + 横向滚动通用探针（技术路径无关：几何区域 + sticky 语义 + 平台滚动信号）
    var parts = [].slice.call(document.querySelectorAll('table')).filter(function (t) {
        return t.querySelector('th') && t.getBoundingClientRect().width > 0;
    });
    var result = { tables: [], stickyCells: [] };
    [].slice.call(document.querySelectorAll('th,td')).forEach(function (c) {
        var st = getComputedStyle(c);
        if (st.position === 'sticky') {
            result.stickyCells.push({ path: c.tagName.toLowerCase() + (c.className ? '.' + String(c.className).split(' ')[0] : ''),
                                      left: st.left, right: st.right, top: st.top,
                                      text: (c.innerText || '').trim().slice(0, 20) });
        }
    });
    parts.forEach(function (t) {
        var root = t.parentElement, up = t;
        while (up && up !== document.body) {
            var cnt = parts.filter(function (p) { return up.contains(p); }).length;
            if (cnt >= 2) { root = up; }
            up = up.parentElement;
        }
        var regions = [];
        [].slice.call(root.querySelectorAll('table')).forEach(function (p) {
            var r = p.getBoundingClientRect();
            if (r.width === 0) return;
            var rg = null;
            for (var i = 0; i < regions.length; i++) { if (Math.abs(regions[i].left - r.left) < 8) { rg = regions[i]; break; } }
            if (!rg) { rg = { left: r.left, tables: [] }; regions.push(rg); }
            rg.tables.push(p);
        });
        regions.sort(function (a, b) { return a.left - b.left; });
        var cols = [], frozenMap = {};
        regions.forEach(function (rg, ix) {
            var fz = null;
            if (regions.length > 1) {
                if (ix === 0 && regions[1] && rg.tables[0].getBoundingClientRect().right <= regions[1].tables[0].getBoundingClientRect().left + 8) fz = 'left';
                if (ix === regions.length - 1 && regions[ix - 1] && rg.tables[0].getBoundingClientRect().left >= regions[ix - 1].tables[0].getBoundingClientRect().right - 8) fz = 'right';
            }
            rg.tables.forEach(function (p) {
                [].slice.call(p.querySelectorAll('th')).forEach(function (th) {
                    var title = (th.innerText || '').trim().replace(/\s+/g, '');
                    if (!title) return;
                    var st = getComputedStyle(th);
                    var fz2 = fz;
                    if (!fz2 && st.position === 'sticky') { fz2 = (st.left && st.left !== 'auto') ? 'left' : ((st.right && st.right !== 'auto') ? 'right' : null); }
                    if (fz2) frozenMap[title] = fz2;
                    cols.push({ title: title, width: th.style.width || getComputedStyle(th).width, frozen: fz2 || null });
                });
            });
        });
        var scrollX = { enabled: false };
        [].slice.call(root.querySelectorAll('*')).slice(0, 400).some(function (c) {
            if (c.scrollWidth > c.clientWidth + 1 && c.clientWidth > 0) {
                scrollX = { enabled: true, scrollWidth: c.scrollWidth, clientWidth: c.clientWidth };
                return true;
            }
            return false;
        });
        if (cols.length) result.tables.push({ root: root.tagName.toLowerCase() + (root.className ? '.' + String(root.className).split(' ')[0] : ''),
                                              columns: cols, frozenColumns: frozenMap, scrollX: scrollX,
                                              regionCount: regions.length });
    });
    return result;
}