() => {
    // 通用下拉/菜单面板选项枚举（技术路径无关：可见定位容器中的最大重复兄弟组）
    var best = { items: [], sig: '' };
    [].slice.call(document.querySelectorAll('body *')).forEach(function (el) {
        if (el.offsetParent === null) return;
        var st = getComputedStyle(el);
        if (st.position !== 'fixed' && st.position !== 'absolute') return;
        var kids = el.children;
        for (var d = 0; d < kids.length; d++) {
            var grp = {};
            [].slice.call(kids[d].children).forEach(function (c) {
                var sig = c.tagName.toLowerCase() + '|' + String(c.className).split(' ')[0];
                (grp[sig] = grp[sig] || []).push(c);
            });
            Object.keys(grp).forEach(function (k) {
                if (grp[k].length > best.items.length) { best.items = grp[k]; best.sig = k; }
            });
        }
    });
    if (!best.items.length) return { empty: true, note: '未发现展开中的选项面板' };
    return {
        sig: best.sig, optionCount: best.items.length,
        options: best.items.slice(0, 15).map(function (x) {
            var inp = x.querySelector('input');
            return { text: (x.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 40),
                     disabled: x.hasAttribute('disabled') || x.getAttribute('aria-disabled') === 'true' || /disabled/i.test(String(x.className)),
                     checked: x.getAttribute('aria-selected') === 'true' || /selected|checked|active/i.test(String(x.className)) || !!(inp && inp.checked) };
        }),
        note: '选项为原型预设样本，仅供样式判断，开发以接口数据为准'
    };
}