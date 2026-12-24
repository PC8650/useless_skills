# -*- coding: utf-8 -*-
"""注入/观察 JS 常量（Toast 观察者 / 排除规则注入 / 浮层抓取 / 区域签名 / 元素查找）"""

from dcore.observe import SHARED_TOAST_OBSERVER_JS

# Shared ARIA/live-region observer with a bounded fixed-position fallback. The
# proto adapter preserves __protoToastLog as a list of display strings.
TOAST_OBSERVER_JS = r"""
() => {
    const result = (SHARED)("proto");
    if (!window.__protoToastAdapterV) {
        window.__protoToastAdapterV = 2;
        const original = window.__protoToastLog || [];
        window.__protoToastLog = original.map(x => typeof x === 'string' ? x : (x && x.text) || '');
    }
    return result;
}
""".replace("SHARED", "(" + SHARED_TOAST_OBSERVER_JS + ")")

# 排除规则注入 JS（scan 前）
EXCLUDE_INJECT_JS = r"""
(rules) => {
    window.__protoExcludes = rules.map(function (r) {
        var kind = r.kind, rule = r.rule;
        if (kind === 'auto' && /^css:/.test(rule)) { kind = 'css'; rule = rule.slice(4); }
        else if (kind === 'auto') { kind = 'text'; }
        return { kind: kind, rule: rule, raw: r.rule, source: r.source || '' };
    });
    return window.__protoExcludes.length;
}
"""

# 浮层结构抓取（tap 用）
OVERLAY_JS = r"""
() => {
    // TAB 行矩阵（innerText 的 tab 分隔为浏览器对栅格的标准序列化，平台原语）
    var rowsOf = function (box) {
        var rows = [];
        var lines = (box.innerText || '').split('\n');
        for (var i = 0; i < lines.length && rows.length < 40; i++) {
            var segs = lines[i].split('\t');
            var clean = [];
            for (var j = 0; j < segs.length; j++) { var s2 = segs[j].trim(); if (s2) clean.push(s2.slice(0, 40)); }
            if (clean.length) rows.push(clean);
        }
        return rows;
    };
    function visibleBox(e){if(!e)return false;var s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&parseFloat(s.opacity||'1')>0.05&&r.width>=40&&r.height>=24&&r.bottom>0&&r.right>0&&r.top<innerHeight&&r.left<innerWidth;}
    function meaningful(e){
        var text=(e.innerText||'').trim(),h=e.querySelector('[role=heading],h1,h2,h3,h4,h5,h6,.el-dialog__title,.el-drawer__title,.el-message-box__title');
        var title=h?(h.innerText||'').trim():(e.getAttribute('aria-label')||''),bodyText=title?text.replace(title,'').trim():text;
        var controls=[].slice.call(e.querySelectorAll('button,[role=button],input,textarea,select,[role=alert],[role=status]')).some(function(c){var s=getComputedStyle(c),r=c.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&parseFloat(s.opacity||'1')>0.05&&r.width>0&&r.height>0;});
        return !!(bodyText||controls);
    }
    var candidates=[],seen=new Set();
    function addCandidate(e,kind,evidence){if(!e||seen.has(e)||!visibleBox(e)||!meaningful(e))return;seen.add(e);candidates.push({el:e,kind:kind,evidence:evidence||'semantic-dom'});}
    // 标准 dialog/ARIA 优先。aria-modal 作为语义证据，但仍要求有效可见区域与非空内容。
    [].slice.call(document.querySelectorAll('dialog,[role=dialog],[role=alertdialog],[aria-modal=true],[role=alert],[role=status],[data-confirmation]')).forEach(function(e){
        var role=e.getAttribute('role')||'';var kind=e.hasAttribute('data-confirmation')?'confirmation':(e.tagName==='DIALOG'?'dialog':(role==='alertdialog'?'alertdialog':(role==='alert'||role==='status'?'notification':'dialog')));
        addCandidate(e,kind,'html-dialog-or-aria');
    });
    // 已知组件容器是可选适配器：只取其内部实际可见、有内容的面板，不把常驻空 .el-overlay 当浮层。
    [].slice.call(document.querySelectorAll('.el-overlay,.el-drawer__wrapper,.el-message-box')).forEach(function(root){
        var box=root.matches('.el-message-box')?root:root.querySelector('.el-dialog,.el-drawer,.el-message-box');
        if(!box) return;
        var kind=root.classList.contains('is-message-box')||box.classList.contains('el-message-box')?'message-box':(box.classList.contains('el-drawer')||root.querySelector('.el-drawer')?'drawer':'dialog');
        addCandidate(box,kind,'optional-library-adapter');
    });
    if(!candidates.length)return null;
    // 优先最内层的实际 dialog/panel，避免返回遮罩根或空壳 wrapper。
    candidates.sort(function(a,b){var ad=a.el.querySelectorAll('*').length,bd=b.el.querySelectorAll('*').length;return ad-bd;});
    var item=candidates[0],box=item.el,kind=item.kind,bs=getComputedStyle(box);
    var t=box.querySelector('[role=heading],h1,h2,h3,h4,h5,h6,.el-dialog__title,.el-drawer__title,.el-message-box__title');
    var btns=[].slice.call(box.querySelectorAll('button,[role=button]')).filter(visibleBox).map(function(b){return {text:(b.innerText||b.getAttribute('aria-label')||'').trim(),primary:/el-button--primary/.test(String(b.className)),el:(b.outerHTML||'').slice(0,200)};});
    var labels=[].slice.call(box.querySelectorAll('label,legend,[aria-label],.el-descriptions__label,.el-form-item__label')).map(function(l){return (l.innerText||l.getAttribute('aria-label')||'').trim();}).filter(Boolean);
    return {kind:kind,title:t?(t.innerText||'').trim():(box.getAttribute('aria-label')||''),width:bs.width,bg:bs.backgroundColor,radius:bs.borderRadius,
            evidence:item.evidence,text:(box.innerText||'').trim().slice(0,2500),rows:rowsOf(box),html:(box.outerHTML||'').slice(0,8192),buttons:btns,fieldLabels:labels};
}
"""

CONFIRM_DIALOG_JS = r"""
() => {
    const visible=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;};
    const root=[...document.querySelectorAll('[role=alertdialog],.el-message-box,.ant-modal-confirm,[data-confirmation]')].find(visible);
    if(!root)return {clicked:false,reason:'confirmation dialog not found'};
    const buttons=[...root.querySelectorAll('button,[role=button]')].filter(visible);
    const cancel=/^(cancel|close|dismiss|no|取消|关闭|否|返回|×|✕)$/i;
    const positive=buttons.filter(b=>!cancel.test((b.innerText||b.getAttribute('aria-label')||'').trim()));
    const primary=positive.find(b=>b.getAttribute('type')==='submit'||/primary|confirm|ok/i.test(String(b.className)));
    const target=primary||positive[positive.length-1];
    if(!target)return {clicked:false,reason:'no positive confirmation button'};
    const result={clicked:true,text:(target.innerText||target.getAttribute('aria-label')||'').trim(),tag:target.tagName};
    target.click();return result;
}
"""

# 区域签名（tap 前后对比：文本/分页/表格首行/表单值/统计区）
ZONE_SIG_JS = r"""
() => {
    var q = function (s) { return document.querySelector(s); };
    var sig = { url: location.href };
    function digest(v){var s=String(v||'').replace(/\s+/g,' ').trim(),h=5381;for(var i=0;i<s.length;i++)h=((h<<5)+h+s.charCodeAt(i))&0x7fffffff;return 'djb2:'+h.toString(36)+':'+s.length;}
    var body = document.body.innerText || '';
    sig.textLen = body.length; sig.textHead = digest(body.slice(0, 1200)); sig.bodyDigest = digest(body);
    var tb = q('table tbody,[role=table] [role=rowgroup],[role=grid] [role=rowgroup]');
    // 行值不采集后，原 tableFirstRow 文本指执不可靠（行本身仍为“值”），且值会进入状态机
    //  zones_changed、充重新混入 mock 隐患。改为首行文本哈希 + 行数，仅作“数据变没变”的 diff 信号。
    if (tb) {
        var firstRow = tb.querySelector('tr');
        if (firstRow) {
            var cells = [].slice.call(firstRow.querySelectorAll('td')).map(function (td) { return (td.innerText || '').trim(); });
            var parts = cells.join('||');
            var h = 5381;
            for (var k = 0; k < parts.length; k++) h = ((h << 5) + h + parts.charCodeAt(k)) & 0x7fffffff;
            sig.tableFirstRowDigest = 'djb2:' + h.toString(36) + ':' + cells.length + ':' + (tb.querySelectorAll('tr').length || 0);
        } else {
            sig.tableFirstRowDigest = 'djb2:0:0:0';
        }
    } else {
        sig.tableFirstRowDigest = '';
    }
    function visible(e){if(!e)return false;var s=getComputedStyle(e);return s.display!=='none'&&s.visibility!=='hidden'&&(e.offsetWidth||e.offsetHeight||s.position==='fixed'||s.position==='sticky');}
    function sensitive(e){var h=[e.type,e.name,e.id,e.placeholder,e.autocomplete,e.getAttribute('aria-label')].join(' ');return e.type==='password'||/(pass(word|code)?|token|secret|authorization|验证码|短信|手机号|手机|mobile|phone|email|邮箱|身份证|证件号|cookie)/i.test(h);}
    var inputs = [].slice.call(document.querySelectorAll('input,textarea,select,[contenteditable]:not([contenteditable=false])')).filter(visible).slice(0,500);
    sig.formValues = inputs.map(function (i) { return [i.tagName.toLowerCase(),i.type||'',digest(sensitive(i)?'<redacted>':(i.value||i.innerText||'')),i.checked?'1':'0',i.disabled?'1':'0'].join(':'); }).join('|').slice(0, 2000);
    var controlSelector='button,a,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[role=switch],[role=checkbox],[role=radio],[role=treeitem],[role=gridcell],[contenteditable]:not([contenteditable=false]),[tabindex],[aria-haspopup],[aria-expanded],[aria-controls],[onclick],[onkeydown],[onkeyup]';
    var controlNodes=[].slice.call(document.querySelectorAll(controlSelector)).filter(visible);
    sig.controls = controlNodes.slice(0,1000).map(function(e){return [e.tagName.toLowerCase(),e.getAttribute('role')||'',digest(e.innerText||e.value||e.getAttribute('aria-label')||''),e.disabled?'d':'',e.getAttribute('aria-expanded')||'',e.getAttribute('aria-selected')||'',e.getAttribute('aria-checked')||'',sensitive(e)?'<redacted>':digest(e.value||'')].join('~');});
    sig.controlCount = controlNodes.length;
    sig.controlsTruncated = sig.controlCount > 1000;
    sig.tables = [].slice.call(document.querySelectorAll('table,[role=table],[role=grid],[aria-rowcount]')).filter(visible).slice(0,200).map(function(t){return [t.tagName.toLowerCase(),t.getAttribute('role')||'',t.getAttribute('aria-rowcount')||'',t.querySelectorAll('tr,[role=row]').length,t.querySelectorAll('th,[role=columnheader]').length,t.querySelectorAll('td,[role=cell],[role=gridcell]').length,digest(t.innerText||'')].join(':');});
    sig.tableCount=document.querySelectorAll('table,[role=table],[role=grid],[aria-rowcount]').length;sig.tablesTruncated=sig.tableCount>200;
    var visibleNodes=[].slice.call(document.querySelectorAll('body *')).filter(visible);
    sig.visibleNodeCount=visibleNodes.length;sig.visibleShape=digest(visibleNodes.slice(0,5000).map(function(e){return e.tagName+':'+(e.getAttribute('role')||'')+':'+(e.getAttribute('aria-expanded')||'')+':'+(e.getAttribute('aria-selected')||'');}).join('|'));
    sig.overlays = [].slice.call(document.querySelectorAll('[role=dialog],[aria-modal=true],dialog,[role=menu],[role=listbox],[role=tree]')).filter(visible).slice(0,100).map(function(e){return [e.tagName.toLowerCase(),e.getAttribute('role')||'',e.getAttribute('aria-label')||'',digest(e.innerText||'')].join(':');});
    sig.stickies=[].slice.call(document.querySelectorAll('body *')).filter(function(e){if(!visible(e))return false;var s=getComputedStyle(e);return s.position==='sticky'||s.position==='fixed';}).slice(0,300).map(function(e){var r=e.getBoundingClientRect(),s=getComputedStyle(e);return [e.tagName.toLowerCase(),s.position,Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height),s.top,s.left,s.right,s.bottom].join(':');});
    var scrollEls=[document.scrollingElement].concat([].slice.call(document.querySelectorAll('body *'))).filter(Boolean);
    sig.scroll = scrollEls.filter(function(e){if(!visible(e))return false;var s=getComputedStyle(e),ox=s.overflowX,oy=s.overflowY;return ((ox==='auto'||ox==='scroll'||ox==='overlay')&&e.scrollWidth>e.clientWidth+4)||((oy==='auto'||oy==='scroll'||oy==='overlay')&&e.scrollHeight>e.clientHeight+4)||e===document.scrollingElement;}).slice(0,300).map(function(e){var r=e.getBoundingClientRect();return [e.tagName.toLowerCase(),Math.round(r.width),Math.round(r.height),e.scrollTop,e.scrollLeft,e.scrollHeight,e.scrollWidth].join(':');});
    var locatedRows=[].slice.call(document.querySelectorAll('tr,[role=row]')).filter(function(r){return r.getAttribute('aria-selected')==='true'||r.getAttribute('aria-current')==='true'||(document.activeElement&&r.contains(document.activeElement));}).slice(0,20).map(function(r){return digest((r.innerText||'').trim().slice(0,200));});
    sig.locatedRows=locatedRows.join('|');
    var sum = q('[class*=summary]'); sig.summary = sum ? digest(sum.innerText || '') : '';
    return sig;
}
"""

# tap 前后状态快照：用于可逆恢复，避免分支之间互相污染。
STATE_SNAPSHOT_JS = r"""
() => {
    const visible = e => { if (!e) return false; const s=getComputedStyle(e); return s.display!=="none" && s.visibility!=="hidden" && (e.offsetWidth||e.offsetHeight||s.position==='fixed'); };
    const forms = Array.from(document.querySelectorAll('input,textarea,select,[contenteditable]:not([contenteditable=false])')).filter(visible).map((e,i)=>{
        const hint=[e.type,e.name,e.id,e.placeholder,e.autocomplete,e.getAttribute('aria-label')].join(' ').toLowerCase();
        const redacted=e.type==='password'||/(pass(word|code)?|token|secret|authorization|验证码|短信|手机号|手机|mobile|phone|email|邮箱|身份证|证件号|cookie)/i.test(hint);
        return {protoId:e.getAttribute('data-proto-id')||'', tag:e.tagName.toLowerCase(), type:e.type||'',
                value:redacted?'<redacted>':(e.value!==undefined?(e.value||''):(e.innerText||'')), redacted:redacted,
                editable:!!e.isContentEditable, checked:!!e.checked, selectedIndex:e.selectedIndex};
    });
    const scrolls = [document.scrollingElement,...Array.from(document.querySelectorAll('body *'))].filter((e,i,a)=>e&&a.indexOf(e)===i&&visible(e)&&((e.scrollHeight>e.clientHeight+2)||(e.scrollWidth>e.clientWidth+2))).slice(0,300).map(e=>({
        protoId:e.getAttribute('data-proto-id')||'', tag:e.tagName.toLowerCase(), top:e.scrollTop, left:e.scrollLeft,
        scrollHeight:e.scrollHeight,clientHeight:e.clientHeight,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth
    }));
    const tabs = Array.from(document.querySelectorAll('[role=tab]')).filter(visible).map((e,index)=>({
        index, protoId:e.getAttribute('data-proto-id')||'', text:(e.innerText||'').trim().slice(0,80),
        active:e.getAttribute('aria-selected')==='true'||e.getAttribute('aria-current')==='page'
    }));
    return {forms,scrolls,tabs,url:location.href};
}
"""

STATE_RESTORE_JS = r"""
async (snapshot) => {
    const all = s => Array.from(document.querySelectorAll(s));
    const visible = e => { if(!e)return false; const s=getComputedStyle(e); return s.display!=="none" && s.visibility!=="hidden" && (e.offsetWidth||e.offsetHeight||s.position==='fixed'); };
    const find = x => x.protoId ? document.querySelector('[data-proto-id="'+CSS.escape(x.protoId)+'"]') : null;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')?.set;
    const textSetter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value')?.set;
    let restored=0, skipped=0;
    (snapshot?.forms||[]).forEach(x=>{
        if(x.redacted || x.value==='<redacted>') { skipped++; return; }
        const e=find(x); if(!e){skipped++;return;}
        try {
            if(e.type==='checkbox'||e.type==='radio') { if(!!e.checked!==!!x.checked) e.click(); }
            else if(e.tagName==='SELECT') { e.selectedIndex=x.selectedIndex; e.dispatchEvent(new Event('change',{bubbles:true})); }
            else if(e.isContentEditable){e.textContent=x.value;e.dispatchEvent(new Event('input',{bubbles:true}));}
            else if(e.tagName==='TEXTAREA'&&textSetter){textSetter.call(e,x.value);e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));}
            else if(setter){setter.call(e,x.value);e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));}
            restored++;
        } catch(err){skipped++;}
    });
    await new Promise(r=>setTimeout(r,80));
    (snapshot?.tabs||[]).forEach(x=>{
        const e=find(x);
        if(!e){skipped++;return;}
        const active=e.getAttribute('aria-selected')==='true'||e.getAttribute('aria-current')==='page';
        if(x.active!==active){try{e.click();restored++;}catch(err){skipped++;}}
    });
    await new Promise(r=>setTimeout(r,80));
    (snapshot?.scrolls||[]).forEach(x=>{const e=find(x);if(e){try{e.scrollTop=x.top;e.scrollLeft=x.left;restored++;}catch(err){skipped++;}}});
    return {restored,skipped};
}
"""

# 元素查找（tap：按 data-proto-id 解析目标）
FIND_REF_JS = r"""
(sel) => {
    var e = document.querySelector(sel);
    if (!e) return null;
    var r = e.getBoundingClientRect();
    var isInput = e.tagName.toLowerCase() === 'input';
    // 只读/组合框类输入（el-select / el-cascader / el-date-editor 的展示输入框）不可 fill，
    // 应走 click 展开面板；否则 Playwright fill 会因 element is not editable 超时。
    var readonly = isInput && (e.readOnly || e.getAttribute('role') === 'combobox' ||
                   /el-select__input|el-cascader|el-date-editor|is-readonly/.test(String(e.className)));
    var dialog=e.closest('[role=alertdialog],.el-message-box,.ant-modal-confirm,[data-confirmation]');
    var actionText=(e.innerText||e.getAttribute('aria-label')||'').trim().toLowerCase();
    var cancelAction=/^(cancel|close|dismiss|no|取消|关闭|否|返回)$/.test(actionText);
    var confirmationCandidate=!!dialog&&(e.tagName.toLowerCase()==='button'||e.getAttribute('role')==='button')&&!cancelAction;
    return { tag: e.tagName.toLowerCase(), role: e.getAttribute('role') || '', href: e.getAttribute('href') || '',
             confirmation_candidate:confirmationCandidate, aria_label: e.getAttribute('aria-label') || '', title: e.getAttribute('title') || '',
             text: (e.innerText || e.value || e.placeholder || '').trim().replace(/\s+/g, ' ').slice(0, 50),
             disabled: e.disabled || /(?:^|[\s-])(?:is-?--?)?disabled(?:[\s-]|$)/i.test(String(e.className)) || (e.getAttribute && e.getAttribute('aria-disabled') === 'true'), kind: (isInput && !readonly) ? (e.type || 'text') : 'click' };
}
"""

# 面板前置指纹（tap 动作前调用）：记录当前已可见的定位容器签名，供动作后 diff 出“新增可见面板”
# 签名仅用 tag+几何矩形（不用 class）：class 会因状态切换（如 scrolling--middle）变化，
# 用 class 做签名会把“旧容器改类名”误判为“新增面板”。
# 网格区域标记（tap 前运行）：为未经 scan 的页面补打 grid 标记，供 PANEL diff 排除表格固定列。
# 已知组件根仅作可选适配器提示；通用 div 网格要求「非交互表头行 + ≥2 结构一致数据行」才标记，
# 避免把打开的下拉/菜单选项列表误标成网格。
GRID_MARK_JS = r"""
() => {
    var marked = 0;
    function mark(el){ if(el && !el.getAttribute('data-proto-grid-region')){ el.setAttribute('data-proto-grid-region','true'); marked++; } }
    [].slice.call(document.querySelectorAll('table,[role=grid],[role=table]')).forEach(mark);
    [].slice.call(document.querySelectorAll('.vxe-grid,.vxe-table,.el-table')).forEach(mark);
    [].slice.call(document.querySelectorAll('body *')).forEach(function(c){
        if(c.getAttribute('data-proto-grid-region')) return;
        var kids = [].slice.call(c.children);
        if(kids.length < 3) return;
        var byTag = {};
        kids.forEach(function(k){ (byTag[k.tagName] = byTag[k.tagName] || []).push(k); });
        Object.keys(byTag).forEach(function(tag){
            var rows = byTag[tag];
            if(rows.length < 3) return;
            var counts = rows.map(function(r){ return r.children.length; });
            var k = counts[0];
            if(k < 1 || k > 30 || !counts.every(function(x){ return x === k; })) return;
            var interactive = function(el){ return !!el.querySelector('button,a,input,select,[role=button],[role=option],[role=menuitem],[tabindex]:not([tabindex="-1"])'); };
            var headerNoInteractive = rows.slice(0,2).some(function(r){ return !interactive(r); });
            var dataRows = rows.slice(1).filter(function(r){ return (r.innerText||'').trim().length > 0; }).length;
            if(headerNoInteractive && dataRows >= 2){
                mark(c);
                rows.forEach(function(r){ mark(r); });
            }
        });
    });
    return marked;
}
"""

PANEL_PRE_JS = r"""
() => {
    var sigs = [];
    function visibleBox(e){var s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&parseFloat(s.opacity||'1')>0.05&&r.width>=40&&r.height>=24&&r.bottom>0&&r.right>0&&r.top<innerHeight&&r.left<innerWidth;}
    function gridLike(e){
        if(e.closest&&e.closest('[data-proto-grid-region]'))return true;
        if(e.matches&&e.matches('table,[role=grid],[role=table],[role=row],[role=gridcell],[role=cell]'))return true;
        if(e.closest&&e.closest('table,[role=grid],[role=table]'))return true;
        var rows=e.querySelectorAll?e.querySelectorAll('tr,[role=row]'):[];
        var cells=e.querySelectorAll?e.querySelectorAll('td,[role=cell],[role=gridcell]'):[];
        return rows.length>=2&&cells.length>=2;
    }
    [].slice.call(document.querySelectorAll('body *')).forEach(function (e) {
        if (!visibleBox(e)) return;
        var st = getComputedStyle(e);
        if (st.position !== 'fixed' && st.position !== 'absolute') return;
        if(gridLike(e))return;
        var r = e.getBoundingClientRect();
        var sem=e.matches('dialog,[role=dialog],[role=alertdialog],[role=listbox],[role=menu],[role=tree],[role=tooltip],[aria-modal=true]')||e.hasAttribute('aria-controls')||e.hasAttribute('aria-owns');
        var kids=e.querySelectorAll('button,a,[role=button],[role=option],[role=menuitem],input,select,[tabindex]:not([tabindex="-1"])');
        if(!sem&&kids.length<2)return;
        sigs.push(e.tagName+'|'+Math.round(r.left)+','+Math.round(r.top)+','+Math.round(r.width)+','+Math.round(r.height)+'|'+(e.getAttribute('role')||'')+'|'+kids.length);
    });
    window.__protoPrePanels = sigs;
    return sigs.length;
}
"""

# 面板要素提取 v2（技术路径无关）：动作后新增可见的定位容器即为候选面板，
# 结构/形态全部由 DOM 通用信号推断（重复子项/复选单选/列数/分组/搜索/滚动/空态），
# 已知组件库类名仅作提示层（lib/kind 精确命名），不作为判定依赖；选项样本仅为原型预设，非业务枚举
PANEL_JS = r"""
() => {
    var pre = window.__protoPrePanels || [];
    var preSet = {}; pre.forEach(function (s) { preSet[s] = 1; });
    function visibleBox(e){var s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&parseFloat(s.opacity||'1')>0.05&&r.width>=40&&r.height>=24&&r.bottom>0&&r.right>0&&r.top<innerHeight&&r.left<innerWidth;}
    function gridLike(e){
        if(e.closest&&e.closest('[data-proto-grid-region]'))return true;
        if(e.matches&&e.matches('table,[role=grid],[role=table],[role=row],[role=cell],[role=gridcell]'))return true;
        if(e.closest&&e.closest('table,[role=grid],[role=table]'))return true;
        var rows=e.querySelectorAll?e.querySelectorAll('tr,[role=row]'):[];
        var cells=e.querySelectorAll?e.querySelectorAll('td,[role=cell],[role=gridcell]'):[];
        return rows.length>=2&&cells.length>=2;
    }
    function panelEvidence(e){
        if(e.matches('dialog,[role=dialog],[role=alertdialog],[role=listbox],[role=menu],[role=tree],[role=tooltip],[aria-modal=true]')||e.hasAttribute('aria-haspopup'))return true;
        if(e.hasAttribute('aria-controls')||e.hasAttribute('aria-owns'))return true;
        var items=[].slice.call(e.querySelectorAll('button,a,[role=button],[role=option],[role=menuitem],input,select,[tabindex]:not([tabindex="-1"])'));
        if(items.length>=2)return true;
        var texts=[].slice.call(e.querySelectorAll('li,option,[role=option],[role=menuitem]')).filter(function(x){return (x.innerText||'').trim().length>0;});
        return texts.length>=2;
    }
    // 面板候选必须同时满足：动作后新增、真实可见、非表格/网格区域、存在交互/ARIA证据。
    var cands = [];
    [].slice.call(document.querySelectorAll('body *')).forEach(function (e) {
        if (!visibleBox(e)) return;
        var st = getComputedStyle(e);
        if (st.position !== 'fixed' && st.position !== 'absolute') return;
        if(gridLike(e)||!panelEvidence(e))return;
        var r = e.getBoundingClientRect();
        var kids=e.querySelectorAll('button,a,[role=button],[role=option],[role=menuitem],input,select,[tabindex]:not([tabindex="-1"])');
        var sig=e.tagName+'|'+Math.round(r.left)+','+Math.round(r.top)+','+Math.round(r.width)+','+Math.round(r.height)+'|'+(e.getAttribute('role')||'')+'|'+kids.length;
        if (preSet[sig]) return;
        if (/el-message|el-notification|ant-message|ant-notification/.test(String(e.className))) return;
        var depth = 0, up = e;
        while (up && up !== document.body) { depth++; up = up.parentElement; }
        cands.push({ el: e, area: r.width * r.height, depth: depth, signature:sig, evidence:true });
    });
    if (!cands.length) return null;
    // 优先 teleport 浮层（深度小），同深度取面积小者（浮层通常小于整块内容区）
    cands.sort(function (a, b) { return (a.depth - b.depth) || (a.area - b.area); });

    // ---------- 通用重复组推断（最大“同父且同 tag+首类名”兄弟组） ----------
    function itemFlags(x) {
        var cn = String(x.className || '');
        var inp = x.querySelector ? x.querySelector('input') : null;
        var cb = !!x.querySelector('input[type=checkbox]') || x.getAttribute('role') === 'checkbox' || /checkbox/i.test(cn);
        var rb = !!x.querySelector('input[type=radio]') || x.getAttribute('role') === 'radio' || /radio/i.test(cn);
        var dis = x.hasAttribute('disabled') || x.getAttribute('aria-disabled') === 'true' || /disabled/i.test(cn);
        var sel = x.getAttribute('aria-selected') === 'true' || /selected|active/i.test(cn) || !!(inp && /checked/i.test(inp.className));
        return { el: x, text: (x.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 40), disabled: !!dis, checked: !!sel, cb: cb, rb: rb };
    }
    var best = { sig: '', items: [] };
    var all = [].slice.call(cands[0].el.querySelectorAll('*')).slice(0, 900);
    all.forEach(function (el) {
        var par = el.parentElement;
        if (!par) return;
        var sig = el.tagName.toLowerCase() + '|' + String(el.className).split(' ')[0];
        var key = sig + '@' + (par === cands[0].el ? 'root' : (String(par.className).split(' ')[0] || par.tagName.toLowerCase()));
        (all.groups = all.groups || {});
        var g = all.groups[key] = all.groups[key] || [];
        g.push(el);
    });
    var gkeys = Object.keys(all.groups || {});
    gkeys.forEach(function (k) {
        var arr = all.groups[k];
        if (arr.length > best.items.length) { best.sig = k; best.items = arr; }
    });
    var panelEl = cands[0].el;
    // 若最大候选无重复组而其他候选有，换有重复组的候选（优先选项类面板）
    if (best.items.length < 2) {
        for (var ci = 1; ci < cands.length; ci++) {
            var altAll = [].slice.call(cands[ci].el.querySelectorAll('*')).slice(0, 900);
            var altG = {};
            altAll.forEach(function (el) {
                var par = el.parentElement; if (!par) return;
                var key = el.tagName.toLowerCase() + '|' + String(el.className).split(' ')[0] + '@' + (par === cands[ci].el ? 'root' : (String(par.className).split(' ')[0] || par.tagName.toLowerCase()));
                (altG[key] = altG[key] || []).push(el);
            });
            var altBest = [];
            Object.keys(altG).forEach(function (k) { if (altG[k].length > altBest.length) altBest = altG[k]; });
            if (altBest.length >= 2) { panelEl = cands[ci].el; best.items = altBest; break; }
        }
    }

    var pc = String(panelEl.className || '');
    var flags = [].slice.call(best.items).map(itemFlags);
    var checkedN = flags.filter(function (f) { return f.checked; }).length;
    var anyCb = flags.some(function (f) { return f.cb; });
    var anyRb = flags.some(function (f) { return f.rb; });

    // 列数（通用级联）：面板直属子容器中各自含选项的个数
    var colCount = 0;
    [].slice.call(panelEl.children).forEach(function (c) { if (c.querySelector && c.querySelector('*')) colCount += (c.innerText || '').trim() ? 1 : 0; });

    // 库提示层（仅命名，不参与判定）
    var lib = 'unknown', hintKind = null;
    if (/el-select-dropdown/.test(pc)) { lib = 'element-plus'; hintKind = 'select'; }
    else if (/el-cascader-panel/.test(pc)) { lib = 'element-plus'; hintKind = 'cascader'; }
    else if (/el-dropdown-menu/.test(pc)) { lib = 'element-plus'; hintKind = 'menu'; }
    else if (/el-picker-panel|el-date-picker/.test(pc)) { lib = 'element-plus'; hintKind = 'date'; }
    else if (/el-popover/.test(pc)) { lib = 'element-plus'; hintKind = 'popover'; }
    else if (/ant-/.test(pc)) { lib = 'ant-design'; }
    else if (/(^|\s)n-(select|cascader|dropdown)/.test(pc)) { lib = 'naive-ui'; }
    else if (/arco/.test(pc)) { lib = 'arco'; }

    // 通用 kind
    var kind = hintKind;
    if (!kind) {
        if (best.items.length >= 2 && anyCb) kind = 'option-list(multi)';
        else if (best.items.length >= 2 && anyRb) kind = 'option-list(radio)';
        else if (best.items.length >= 2) kind = 'option-list';
        else kind = 'panel';
    }

    var ps = getComputedStyle(panelEl);
    var out = { kind: kind, lib: lib, libHintOnly: true,
                note: '原型预设面板，仅供样式判断；选项数据以开发阶段接口为准' };
    out.empty = best.items.length === 0;
    out.emptyText = out.empty ? (panelEl.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 60) : '';
    out.optionCount = best.items.length;
    out.options = flags.slice(0, 10).map(function (f) { return { text: f.text, disabled: f.disabled, checked: f.checked }; });
    out.multi = anyCb || checkedN > 1;
    out.singleSelected = !out.multi && checkedN === 1;
    out.cascaderMenus = colCount > 1 ? colCount : 0;
    out.grouped = colCount > 1;
    out.searchable = !!panelEl.querySelector('input:not([type=hidden]),[role=searchbox]');
    out.scrollable = false;
    [].slice.call(panelEl.querySelectorAll('*')).slice(0, 200).some(function (c) {
        if (c.scrollHeight > c.clientHeight + 2) { out.scrollable = true; return true; }
        return false;
    });
    out.hasPagination = !!panelEl.querySelector('[class*=pag],[class*=pager]') || /加载更多|加载中/.test(panelEl.innerText || '');
    out.width = ps.width; out.bg = ps.backgroundColor; out.radius = ps.borderRadius; out.shadow = ps.boxShadow.slice(0, 80);
    if (best.items.length) {
        var ir = best.items[0].getBoundingClientRect();
        out.itemHeight = Math.round(ir.height) + 'px';
        var selF = flags.find ? flags.find(function (f) { return f.checked; }) : null;
        if (selF) { var ss2 = getComputedStyle(selF.el); out.selectedStyle = { color: ss2.color, bg: ss2.backgroundColor }; }
    }
    return out;
}
"""
