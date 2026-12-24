() => {
    // 全页可滚动容器清单（W3C 平台原语：scrollWidth/clientWidth/overflow）
    var res = [];
    [].slice.call(document.querySelectorAll('body *')).slice(0, 3000).forEach(function (e) {
        if (e.offsetParent === null) return;
        var st = getComputedStyle(e);
        var sx = e.scrollWidth > e.clientWidth + 1, sy = e.scrollHeight > e.clientHeight + 1;
        var rolling = st.overflowX === 'auto' || st.overflowX === 'scroll' || st.overflowY === 'auto' || st.overflowY === 'scroll';
        if (!sx && !sy && !rolling) return;
        res.push({ tag: e.tagName.toLowerCase() + (e.className ? '.' + String(e.className).split(' ')[0] : ''),
                   overflowX: st.overflowX, overflowY: st.overflowY,
                   scrollableX: sx, scrollableY: sy,
                   scrollWidth: e.scrollWidth, clientWidth: e.clientWidth,
                   scrollHeight: e.scrollHeight, clientHeight: e.clientHeight,
                   pageLevel: e === document.body || e === document.documentElement });
    });
    return { count: res.length, containers: res };
}