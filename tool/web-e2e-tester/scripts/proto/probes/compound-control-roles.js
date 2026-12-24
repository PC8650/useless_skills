() => {
    // 复合控件角色清单（技术路径无关）
    // 通用原理：任意“有多个可交互子角色且行为联动”的容器（分页器/Tab/步骤条/筛选组/树/穿梭框等）
    //   → 找到容器（含 ≥3 个可交互子元素的紧凑块）
    //   → 逐个子角色抽 {present, disabled, text/value, active/checked, aria-*} 
    // 不假设组件库；角色语义由 LLM 按上下文判断（不在此处硬编码）
    var DIS = /(?:^|[\s-])(?:is-?--?)?disabled(?:[\s-]|$)/i;
    function isVis(el) { if (!el) return false; try { var s = getComputedStyle(el); return s.display !== 'none' && s.visibility !== 'hidden'; } catch(x) { return false; } }
    function isDisabled(el) { return el.disabled || DIS.test(String(el.className)) || el.getAttribute('aria-disabled') === 'true'; }
    function isActive(el) { return /active|selected|checked|current/i.test(String(el.className)) || el.getAttribute('aria-selected') === 'true' || el.getAttribute('aria-current') != null; }
    function brief(el) { return (el.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 40); }

    // 候选容器：含 >=3 个可交互子元素（button/a/input/select/[role]）且总文本 < 200 字
    var INTERACTIVE = 'button, a, input, select, textarea, [role=button], [role=tab], [role=option]';
    var containers = [];
    [].slice.call(document.querySelectorAll('body *')).slice(0, 3000).forEach(function (el) {
        if (!isVis(el)) return;
        var kids = el.querySelectorAll(INTERACTIVE);
        if (kids.length < 3 || kids.length > 30) return;
        // 排除嵌套容器（只取最内层）
        var parent = el.parentElement;
        while (parent && parent !== document.body) {
            if (parent.querySelectorAll(INTERACTIVE).length === kids.length) return;
            parent = parent.parentElement;
        }
        var txt = (el.innerText || '').trim();
        if (!txt || txt.length > 200) return;
        var r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return;
        containers.push(el);
    });

    // 对每个容器抽角色清单
    var result = [];
    containers.slice(0, 20).forEach(function (c) {
        var roles = [];
        [].slice.call(c.querySelectorAll('button, a, input, select, textarea, [role=button], [role=tab], [role=option]')).forEach(function (el) {
            if (!isVis(el)) return;
            var tag = el.tagName.toLowerCase();
            var role = { tag: tag,
                         text: brief(el),
                         disabled: isDisabled(el),
                         active: isActive(el) };
            if (tag === 'input' || tag === 'textarea' || tag === 'select') {
                role.value = String(el.value || '').slice(0, 40);
                if (el.placeholder) role.placeholder = el.placeholder;
            }
            if (el.getAttribute('aria-label')) role.ariaLabel = el.getAttribute('aria-label');
            if (el.getAttribute('title')) role.title = el.getAttribute('title');
            roles.push(role);
        });
        if (roles.length < 3) return;
        result.push({
            containerCls: String(c.className).split(' ').slice(0, 3).join(' '),
            containerTag: c.tagName.toLowerCase(),
            childCount: roles.length,
            roles: roles.slice(0, 30)
        });
    });
    return { count: result.length, containers: result,
             note: '角色语义由 LLM 按上下文判断；禁用/激活态由类名与 aria 属性通用信号推断' };
}