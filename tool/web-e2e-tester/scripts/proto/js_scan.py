# -*- coding: utf-8 -*-
"""七层快照提取 JS（SCAN_JS）——布局树/静态文本/表单/表格/分页器/浮层/图标形状 + 可交互登记 + token 频次"""

SCAN_JS = r"""
(options) => {
    options = options || {};
    var refIdentityVersion = Number(options.refIdentityVersion) === 2 ? 2 : 1;
    // ---------- 工具 ----------
    var WL = ['display','position','flex-direction','justify-content','align-items','flex-wrap','gap','row-gap','column-gap',
              'flex-basis','flex-grow','flex-shrink','align-content','grid-template-columns','order',
              'padding','margin','width','height','min-width','max-width','background-color','background-image',
              'color','font-size','font-weight','font-family','line-height','letter-spacing','text-align',
              'text-decoration','border','border-radius','box-shadow','overflow','white-space','vertical-align','z-index','opacity'];
    var out = { meta: {}, tokens: { colors: {}, fontSizes: {}, radii: {}, gaps: {} }, layout: null, texts: [], pseudos: [],
                forms: [], tables: [], paginations: [], overlays: [], icons: [], assets: [], nonDom: [],
                containers: [], stickies: [], frames: [], shadow_roots: [],
                interactive: [], breadcrumb: '', excluded: [] };

    function vis(e) {
        if (!e || e.nodeType !== 1) return false;
        try { if (e.offsetParent === null) { var s = getComputedStyle(e); if (s.position !== 'fixed' && s.position !== 'sticky') return false; if (s.display === 'none' || s.visibility === 'hidden') return false; } } catch (x) { return false; }
        try { var s2 = getComputedStyle(e); if (s2.display === 'none' || s2.visibility === 'hidden' || parseFloat(s2.opacity) === 0) return false; } catch (x) {}
        return true;
    }
    function cls(e) { return String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className || ''); }
    function txt(e) { return (e.innerText || '').trim(); }
    function implicitRole(el) {
        var tag=String(el.tagName||'').toLowerCase(),type=String(el.type||'').toLowerCase();
        if(tag==='button'||tag==='summary')return 'button';
        if(tag==='a'&&el.hasAttribute('href'))return 'link';
        if(tag==='textarea')return 'textbox';
        if(tag==='select')return el.multiple?'listbox':'combobox';
        if(tag==='option')return 'option';
        if(tag==='input'){
            if(type==='checkbox')return 'checkbox';if(type==='radio')return 'radio';
            if(type==='button'||type==='submit'||type==='reset')return 'button';if(type==='range')return 'slider';
            if(type==='search')return 'searchbox';if(type!=='hidden'&&type!=='image')return 'textbox';
        }
        return '';
    }
    function ariaSnapshot(el) {
        var names=['aria-label','aria-labelledby','aria-expanded','aria-selected','aria-checked','aria-disabled',
          'aria-haspopup','aria-controls','aria-current','aria-pressed','aria-live','aria-busy','aria-level',
          'aria-rowindex','aria-colindex','aria-posinset','aria-setsize'],out={};
        names.forEach(function(name){var value=el.getAttribute(name);if(value!==null)out[name]=value;});
        var ids=(el.getAttribute('aria-labelledby')||'').split(/\\s+/).filter(Boolean);
        var labelled=ids.map(function(id){var node=document.getElementById(id);return node?(node.innerText||node.textContent||''):'';}).join(' ');
        out.name=(el.getAttribute('aria-label')||labelled||el.getAttribute('title')||el.innerText||el.value||el.placeholder||'').replace(/\\s+/g,' ').trim().slice(0,160);
        return out;
    }
    function stylePick(e) {
        var s = getComputedStyle(e), o = {};
        for (var i = 0; i < WL.length; i++) { var p = WL[i]; var v = s.getPropertyValue(p); if (v) o[p] = v; }
        return o;
    }
    function tokCount(map, v) { if (!v) return; map[v] = (map[v] || 0) + 1; }
    function pathOf(el) { var p = [], c2 = el; while (c2 && p.length < 6 && c2 !== document.body) { p.unshift((c2.tagName || '').toLowerCase() + (cls(c2) ? '.' + cls(c2).split(' ')[0] : '')); c2 = c2.parentElement; } return p.join('>'); }
    // Stable identity remains route + structural address + pre-existing stable semantic attributes.
    // Dynamic ARIA state is observation data only and is deliberately excluded from the key.
    function stableProtoRef(el) {
        var parts=[],cur=el,depth=0;
        while(cur&&cur!==document.body&&depth<14){
            var tag=(cur.tagName||'').toLowerCase(),attrs=[];
            var stableAttrs=refIdentityVersion>=2?['name','type','data-testid','href','title','placeholder']:['name','type','role','aria-label','data-testid','href','title','placeholder'];
            stableAttrs.forEach(function(a){var v=cur.getAttribute&&cur.getAttribute(a);if(v)attrs.push(a+'='+String(v).slice(0,80));});
            var ordinal=1,prev=cur.previousElementSibling;while(prev){if(prev.tagName===cur.tagName)ordinal++;prev=prev.previousElementSibling;}
            parts.unshift(tag+'['+attrs.join(';')+']#'+ordinal);cur=cur.parentElement;depth++;
        }
        var route=(location.hash||location.pathname).split('?')[0],key=route+'|'+parts.join('/');
        var registry=window.__protoStableRefs||(window.__protoStableRefs={}),reverse=window.__protoRefKeys||(window.__protoRefKeys={});
        if(registry[key]){el.setAttribute('data-proto-id',registry[key]);return registry[key];}
        function hash(s){var h=5381;for(var i=0;i<s.length;i++)h=((h<<5)+h+s.charCodeAt(i))&0x7fffffff;return h||1;}
        var salt=0,id;do{id='p'+hash(salt?key+'#'+salt:key);salt++;}while(reverse[id]&&reverse[id]!==key);
        registry[key]=id;reverse[id]=key;el.setAttribute('data-proto-id',id);return id;
    }
    function safeHref(el){var h=el.getAttribute?el.getAttribute('href')||'':'';if(!h)return '';if(h.charAt(0)==='#'||h.charAt(0)==='/')return h.split('?')[0].slice(0,300);try{var u=new URL(h,location.href);return u.origin+u.pathname;}catch(x){return h.split('?')[0].slice(0,300);}}
    function pseudoContent(e, ps) {
        var c = '';
        try { c = getComputedStyle(e, ps).content || ''; } catch (x) { return ''; }
        if (!c || c === 'none' || c === 'normal' || c === '""' || c === "''") return '';
        return c.replace(/^['"]|["']$/g, '').trim();
    }

    // ---------- 排除规则 ----------
    var EX = window.__protoExcludes || [];
    function excluded(e) {
        for (var i = 0; i < EX.length; i++) {
            var r = EX[i];
            try {
                if (r.kind === 'css') { if (e.matches(r.rule) || (e.closest && e.closest(r.rule))) return r; }
                else if (r.kind === 'text') {
                    // 规范第六节：剪枝包含该文本的「最小元素」——若某个子元素的文本已包含该规则，
                    // 则当前元素不是最小命中，不下剪，让向下遍历时由子元素命中（防止祖先容器被整体误剪）。
                    if (txt(e).indexOf(r.rule) >= 0) {
                        var minimal = true, kids = e.children;
                        for (var k = 0; k < kids.length; k++) { if (txt(kids[k]).indexOf(r.rule) >= 0) { minimal = false; break; } }
                        if (minimal) return r;
                    }
                }
            } catch (x) {}
        }
        return null;
    }

    // ---------- 浮层根识别（teleport 容器/遮罩） ----------
    function isOverlayRoot(e) {
        var c = cls(e);
        if (/el-overlay|el-drawer__wrapper|el-message-box/.test(c)) return true;
        if (e.parentElement && /^el-popper-container/.test(e.parentElement.id || '')) return true;
        if (/el-dialog|el-drawer/.test(c) && e.parentElement && /el-overlay/.test(cls(e.parentElement))) return true;
        return false;
    }

    // ---------- 布局树（可见、剪枝、折叠单链；排除=整体摘除+自动补位） ----------
    var SKIP = { SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, LINK: 1, META: 1, BR: 1, TEMPLATE: 1 };
    var LAYOUT_TREE_NODE_BUDGET = 2600;
    var nodeBudget = LAYOUT_TREE_NODE_BUDGET;
    var LAYOUT_TREE_DEPTH_LIMIT = 30;
    var PRUNED = { pruned: true };   // 摘除信号：向上传播“级联剪枝”
    function isStructuralRoot(e) {
        if (e.id === 'app' || e.id === 'root') return true;
        return /app-container|app-main|main-container|el-container|layout-/.test(cls(e));
    }
    function buildTree(e, depth) {
        if (nodeBudget <= 0 || depth > LAYOUT_TREE_DEPTH_LIMIT) return null;
        nodeBudget--;
        var ex = excluded(e);
        if (ex) {
            var t = txt(e);
            out.excluded.push({ rule: ex.rule || ex.raw, text: t.slice(0, EXCLUDED_SUMMARY_CAP) });
            return PRUNED;   // 整体摘除：不渲染不占位，由下方元素自动补位
        }
        if (SKIP[e.tagName] || isOverlayRoot(e)) return null;
        var s = stylePick(e);
        tokCount(out.tokens.colors, s['color']);
        tokCount(out.tokens.colors, s['background-color']);
        tokCount(out.tokens.fontSizes, s['font-size']);
        tokCount(out.tokens.radii, s['border-radius']);
        if (s['gap'] && s['gap'] !== 'normal' && s['gap'] !== '0px') tokCount(out.tokens.gaps, s['gap']);
        var ownText = '';
        for (var i = 0; i < e.childNodes.length; i++) {
            var n = e.childNodes[i];
            if (n.nodeType === 3 && n.textContent.trim()) ownText += (ownText ? ' ' : '') + n.textContent.trim();
        }
        ownText = ownText.slice(0, TEXT_HEAD_CAP);
        var pb = pseudoContent(e, '::before'), pa = pseudoContent(e, '::after');
        if (pb || pa) out.pseudos.push({ path: pathOf(e), before: pb.slice(0, 80), after: pa.slice(0, 80) });
        var kids = [];
        var childPruned = false;
        for (var j = 0; j < e.children.length; j++) {
            var c = e.children[j];
            if (!vis(c)) continue;
            var sub = buildTree(c, depth + 1);
            if (sub === PRUNED) { childPruned = true; continue; }
            if (sub) kids.push(sub);
        }
        // 级联剪枝：子元素全部被排除且自身无直属文本 → 空壳不保留（不留占位条），
        // 继续向上传播摘除信号；结构性根容器（#app/app-container 等）与带 id 锚点不剪
        if (childPruned && kids.length === 0 && !ownText && !e.id && e.tagName !== 'BODY' && !isStructuralRoot(e)) {
            out.excluded.push({ rule: '[级联剪枝]', text: (e.tagName.toLowerCase() + (cls(e) ? '.' + cls(e).split(' ')[0] : '') + '（因子元素排除空壳，摘除后由下方元素补位）').slice(0, EXCLUDED_SUMMARY_CAP) });
            return PRUNED;
        }
        if (ownText) out.texts.push({ path: pathOf(e), text: ownText, style: { 'font-size': s['font-size'], 'font-weight': s['font-weight'], color: s['color'], 'background-color': s['background-color'] } });
        var node = { t: e.tagName.toLowerCase(), c: cls(e).split(' ').slice(0, 4).join(' '), s: s, x: ownText, ch: kids };
        if (pb || pa) { node.pb = pb; node.pa = pa; }
        // 折叠纯容器单链：无类名、无文本、单元素子节点
        while (node && !node.c && !node.x && node.ch && node.ch.length === 1 && node.ch[0] && !node.ch[0].x && node.ch[0].ch && node.ch[0].ch.length >= 1 && node.t === 'div') {
            node = node.ch[0];
        }
        return node;
    }

    // ---------- 跨框架表单/控件发现（HTML 语义、ARIA、label 关联优先） ----------
    function formLabel(e) {
        var aria=e.getAttribute('aria-label'); if(aria)return {text:aria,source:'aria-label'};
        var labelled=e.getAttribute('aria-labelledby');
        if(labelled){var t=labelled.split(/\\s+/).map(function(id){var n=document.getElementById(id);return n?(n.innerText||'').trim():'';}).filter(Boolean).join(' ');if(t)return {text:t,source:'aria-labelledby'};}
        if(e.labels&&e.labels.length){var lt=[].slice.call(e.labels).map(function(x){return (x.innerText||'').trim();}).filter(Boolean).join(' ');if(lt)return {text:lt,source:'html-label-for'};}
        var parent=e.closest('label');if(parent)return {text:(parent.innerText||'').trim(),source:'label-ancestor'};
        var p=e.parentElement;
        if(p){var lab=p.querySelector('label');if(lab)return {text:(lab.innerText||'').trim(),source:'nearby-label'};}
        var ph=e.getAttribute('placeholder')||'';return {text:ph,source:ph?'placeholder':'unknown'};
    }
    function sensitiveControl(e,label) {
        var hint=[e.type,e.name,e.id,e.placeholder,e.autocomplete,e.getAttribute('aria-label'),label].join(' ').toLowerCase();
        return e.type==='password'||/(pass(word|code)?|token|secret|authorization|验证码|短信|手机号|手机|mobile|phone|email|邮箱|身份证|证件号|cookie)/i.test(hint);
    }
    function optionList(e) {
        if(e.tagName==='SELECT')return [].slice.call(e.options).slice(0,500).map(function(o){return {text:(o.label||o.textContent||'').trim(),value:o.value,selected:!!o.selected,disabled:!!o.disabled};});
        var ids=(e.getAttribute('aria-controls')||'').split(/\\s+/).filter(Boolean), options=[];
        ids.forEach(function(id){var root=document.getElementById(id);if(root) [].slice.call(root.querySelectorAll('[role=option],[role=menuitem]')).slice(0,500).forEach(function(o){options.push({text:(o.innerText||'').trim(),value:o.getAttribute('data-value')||'',selected:o.getAttribute('aria-selected')==='true',disabled:o.getAttribute('aria-disabled')==='true'});});});
        return options;
    }
    function detectForm() {
        var seen=new Set();
        function addControl(e, wrapper) {
            if(!e||seen.has(e)||!vis(e)||excluded(e))return;
            seen.add(e);
            var label=formLabel(e), redacted=sensitiveControl(e,label.text), tag=e.tagName.toLowerCase(), role=e.getAttribute('role')||'';
            var type=tag==='select'?'select':(tag==='textarea'?'textarea':(e.isContentEditable?'contenteditable':(role==='combobox'?'combobox':(e.type||tag))));
            var value=redacted?'<redacted>':(e.value!==undefined?(e.value||''):(e.innerText||'').trim().slice(0,120));
            out.forms.push({label:label.text,label_evidence:label.source,type:type,role:role,
                value:value,redacted:redacted,placeholder:e.getAttribute('placeholder')||'',
                required:!!e.required||e.getAttribute('aria-required')==='true'||(wrapper?wrapper.getAttribute('aria-required')==='true':false),
                disabled:!!e.disabled||e.getAttribute('aria-disabled')==='true',readonly:!!e.readOnly,
                options:optionList(e),path:pathOf(e),_el:e});
        }
        // 先按通用 form/control 结构收集；form-item 仅用于补 label 关联，不作为控件存在的前提。
        var controls=[].slice.call(document.querySelectorAll('input,textarea,select,[role=combobox],[contenteditable]:not([contenteditable=false])'));
        controls.forEach(function(e){var wrapper=e.closest('.el-form-item,[role=group],fieldset')||null;addControl(e,wrapper);});
        // 原生 label 绑定但无 input/select 的复合控件（如自定义按钮组）记录为 group 摘要。
        [].slice.call(document.querySelectorAll('fieldset,[role=group]')).forEach(function(g){
            if(!vis(g)||excluded(g))return;
            var descendants=g.querySelectorAll('input,textarea,select,[role=radio],[role=checkbox],[role=option]');
            if(!descendants.length)return;
            var legend=g.querySelector('legend');
            var options=[].slice.call(descendants).slice(0,200).map(function(x){return {text:(x.innerText||x.getAttribute('aria-label')||x.value||'').trim(),role:x.getAttribute('role')||x.type||x.tagName.toLowerCase(),checked:!!x.checked||x.getAttribute('aria-checked')==='true',disabled:!!x.disabled||x.getAttribute('aria-disabled')==='true'};});
            out.forms.push({label:legend?(legend.innerText||'').trim():formLabel(g).text,label_evidence:legend?'fieldset-legend':'aria-or-nearby',type:'group',options:options,path:pathOf(g)});
        });
    }

    // ---------- 表格（vxe / el-table 双支持） ----------
    // 列形态聚合：从每列所有行的 cell 中提取 enumStyles / actions / cellType，
    // 不保存行值（行值是 mock，由接口提供，采集层不携带）。
    // “无 tag/link/checkbox”也是一种形态（plain），必须记录，否则“是否高频”这类列
    // 会丢失“——”（无装饰文本）这个变体，开发会误以为该列恒有 tag。
    // 探测循环 / 输出节流常量：避免热点页面造成的卡顿，但保留足以恢复主面表格 / 主要交互的能力。
    var TABLE_HORIZ_SCAN_BUDGET = 400;  // 单表横滚检测限定子节点数
    var ROW_CAPTURE_BUDGET = 200;    // 单表行采集上限
    var EXCLUDED_SUMMARY_CAP = 120;  // 排除摘要文本上限
    var TEXT_HEAD_CAP = 300;         // textHead 截取
    var SUMMARY_CAP = 2000;          // 浮层 text 截取
    var FROZEN_RUNTIME_GUARD = 14;   // 布局树深度上限
    var PAGINATION_TEXT_CAP = 200;    // 分页器 innerText 截取
    var PAGINATION_SUMMARY_CAP = 120;// 分页摘要截取
    var INTERACTIVE_TEXT_CAP = 40;   // 交互元素 text/value 截取

    function aggregateColumnShape(cells) {
        var tags = {}, links = {}, hasCheckbox = false, hasPlain = false, anyContent = false;
        for (var r = 0; r < cells.length; r++) {
            var c = cells[r][0];
            if (!c) continue;
            if (c.checkbox) hasCheckbox = true;
            if (c.tag) { tags[c.tag.text] = true; anyContent = true; }
            if (c.link) { links[c.link.text] = true; anyContent = true; }
        if (c.actions) { for (var ai = 0; ai < c.actions.length; ai++) { links[c.actions[ai]] = true; anyContent = true; } }
            if (!c.tag && !c.link && c.text) { anyContent = true; hasPlain = true; }
        }
        var enumStyles = [];
        for (var t in tags) enumStyles.push(t);
        if (hasPlain) enumStyles.push('(plain)');
        enumStyles.sort();
        var actions = [];
        for (var l in links) actions.push(l);
        actions.sort();
        var cellType;
        if (hasCheckbox) cellType = 'checkbox';
        else if (Object.keys(tags).length && actions.length) cellType = 'mixed';
        else if (Object.keys(tags).length) cellType = 'tag';
        else if (actions.length) cellType = 'link';
        else if (anyContent) cellType = 'text';
        else cellType = 'empty';
        var sh = { cellType: cellType };
        if (enumStyles.length) sh.enumStyles = enumStyles;
        if (actions.length) sh.actions = actions;
        return sh;
    }
    function rowDigestOf(cells) {
        // 仅取首行的 text 拼接哈希，用于 tap 前后 diff 判定“数据变没变”，
        // 不入结构册 / 不入 HTML 还原，仅走状态机。
        if (!cells || !cells.length) return '';
        var parts = [];
        for (var i = 0; i < cells[0].length; i++) parts.push(cells[0][i].text || '');
        // 轻量哈希（djb2），不引入 crypto；碰撞概率在状态机规模下可忽略
        var h = 5381, s = parts.join('||');
        for (var k = 0; k < s.length; k++) h = ((h << 5) + h + s.charCodeAt(k)) & 0x7fffffff;
        return 'djb2:' + h.toString(36) + ':' + cells[0].length;
    }
    function readCell(td) {
        var cell = { text: (td.innerText || '').trim().replace(/\n/g, '⏎') };
        var tag = td.querySelector('.el-tag');
        if (tag && vis(tag)) cell.tag = { text: tag.innerText.trim(), kind: (cls(tag).match(/el-tag--(success|warning|danger|info|primary)/) || [])[1] || 'default', color: getComputedStyle(tag).color, bg: getComputedStyle(tag).backgroundColor };
        var a = td.querySelector('a,button,.el-button.is-link');
        if (a && vis(a)) cell.link = { text: a.innerText.trim(), color: getComputedStyle(a).color };
        var acts = [].slice.call(td.querySelectorAll('a,button')).filter(function (x) { return vis(x) && (x.innerText || '').trim(); }).map(function (x) { return x.innerText.trim(); });
        if (acts.length) cell.actions = acts;
        if (td.querySelector('.vxe-cell--checkbox,.el-checkbox')) cell.checkbox = true;
        return cell;
    }
    function locatedRowOf(root) {
        var rows = [].slice.call(root.querySelectorAll('tr,[role=row]'));
        var active = document.activeElement;
        for (var i = 0; i < rows.length; i++) {
            var r = rows[i];
            var aria = r.getAttribute('aria-selected') === 'true' || r.getAttribute('aria-current') === 'true';
            var focused = !!(active && r.contains(active));
            if (aria || focused) {
                var cells = [].slice.call(r.querySelectorAll('td,[role=cell],[role=gridcell]')).map(function (c) { return (c.innerText || '').trim().slice(0, 20); });
                return { evidence: aria ? 'aria-selected-or-current' : 'contains-active-element', row_index: i, cell_previews: cells.slice(0, 4) };
            }
        }
        return null;
    }
    function readVxeTable(grid) {
        grid.setAttribute('data-proto-grid-region','true');
        var main = grid.querySelector('.vxe-table--main-wrapper') || grid;
        var fl = grid.querySelector('.vxe-table--fixed-left-wrapper');
        var fr = grid.querySelector('.vxe-table--fixed-right-wrapper');
        // 列定义 = 冻结左列 + 主体非空列 + 冻结右列（与行单元格拼接顺序一致）。
        // 主体 wrapper 的 th 中，冻结列位置是空占位（标题在各自 fixed wrapper 里），
        // 只取主体非空标题会丢掉冻结列，导致 columns 数 < rows[].cells 数而错位。
        function headOf(root, frozen) {
            if (!root) return [];
            return [].slice.call(root.querySelectorAll('.vxe-table--header th')).map(function (th) {
                var t = (th.innerText || '').trim().replace(/\s+/g, '');
                if (!t) return null;
                var c = { title: t, width: th.style.width || getComputedStyle(th).width };
                if (frozen) c.freeze_candidate = { side:frozen, evidence:'optional adapter fixed-fragment wrapper', verified:false };
                return c;
            }).filter(Boolean);
        }
        var leftCols = headOf(fl, 'left');
        var rightCols = headOf(fr, 'right');
        var midCols = headOf(main, null);
        var headCells = leftCols.concat(midCols).concat(rightCols);
        // 行采集仍走拼接逻辑（cells 对齐保证列形态聚合准），但不写入 rows。
        // 列形态聚合需要按列索引遍历，cells 拼接顺序必须与 columns 严格一致。
        var rawRows = [].slice.call(main.querySelectorAll('tbody tr')).map(function (tr, ix) {
            var tds = [].slice.call(tr.querySelectorAll('td'));
            var cells = tds.map(readCell);
            var left = [], right = [];
            if (fl) { var ltr = [].slice.call(fl.querySelectorAll('tbody tr'))[ix]; if (ltr) left = [].slice.call(ltr.querySelectorAll('td')).map(readCell); }
            if (fr) { var rtr = [].slice.call(fr.querySelectorAll('tbody tr'))[ix]; if (rtr) right = [].slice.call(rtr.querySelectorAll('td')).map(readCell); }
            var mid;
            if (cells.length >= left.length + right.length) {
                mid = cells.slice(left.length, right.length ? cells.length - right.length : cells.length);
            } else {
                mid = cells;
            }
            return left.concat(mid).concat(right);
        });
        // cells 与 columns 对齐：高频页 勾选列在主 wrapper 首列，导致 cells = columns + 1。
        // 偏移只跟“首列是否为勾选”有关，此处探测一次决定。
        var colOffset = (rawRows[0] && rawRows[0].length === headCells.length + 1 && rawRows[0][0] && rawRows[0][0].checkbox) ? 1 : 0;
        // 列形态聚合：只装 columnShape，columns 本体不再混入。
        for (var i = 0; i < headCells.length; i++) {
            // 构造「每行每列」单元格列表（行 × 列），用于聚合
            var colCells = [];
            for (var ri = 0; ri < rawRows.length; ri++) {
                colCells.push(rawRows[ri].slice(i + colOffset, i + colOffset + 1));
            }
            headCells[i].shape = aggregateColumnShape(colCells);
        }
        var hasCheck = !!grid.querySelector('.vxe-cell--checkbox');
        // 横向滚动状态（冻结列场景下主体 wrapper 可横滚）
        var scrollX = { enabled: false };
        [].slice.call(grid.querySelectorAll('*')).slice(0, TABLE_HORIZ_SCAN_BUDGET).some(function (c) {
            if (c.scrollWidth > c.clientWidth + 1 && c.clientWidth > 0) {
                scrollX = { enabled: true, scrollWidth: c.scrollWidth, clientWidth: c.clientWidth };
                return true;
            }
            return false;
        });
        var frozenRows=[];
        [].slice.call(grid.querySelectorAll('thead tr,[role=row]')).forEach(function(r){var f=genericFreeze(r,'y');if(f)frozenRows.push({kind:'header',...f});});
        return { kind: 'vxe', lib: 'vxe-table', columns: headCells, rowCount: rawRows.length, rowDigest: rowDigestOf(rawRows), checkboxColumn: hasCheck, scrollX: scrollX,
                 frozenRows:frozenRows, freeze_detection:'optional-vxe-adapter-unverified', freeze_evidence:headCells.filter(c=>c.freeze_candidate).map(c=>({title:c.title,...c.freeze_candidate})) };
    }
    function readElTable(t) {
        t.setAttribute('data-proto-grid-region','true');
        var rawRows = [].slice.call(t.querySelectorAll('tbody tr')).map(function (tr) { return [].slice.call(tr.querySelectorAll('td')).map(readCell); });
        var rowEls=[].slice.call(t.querySelectorAll('tbody tr'));
        var headEls=[].slice.call(t.querySelectorAll('thead th'));
        var headCells = headEls.map(function (th,i) {
            var title=(th.innerText||'').trim(); if(!title)return null;
            var cell=rowEls[0]&&rowEls[0].querySelectorAll('td')[i];
            var fr=genericFreezeSide(th,cell);
            var col={title:title.replace(/\\s+/g,''),width:getComputedStyle(th).width,freeze_candidate:fr||null};
            return col;
        }).filter(Boolean);
        var colOffset = (rawRows[0] && rawRows[0].length === headCells.length + 1 && rawRows[0][0] && rawRows[0][0].checkbox) ? 1 : 0;
        for (var i = 0; i < headCells.length; i++) {
            var colCells = [];
            for (var ri = 0; ri < rawRows.length; ri++) colCells.push(rawRows[ri].slice(i + colOffset, i + colOffset + 1));
            headCells[i].shape = aggregateColumnShape(colCells);
        }
        var frozenRows=[];
        [].slice.call(t.querySelectorAll('thead tr')).forEach(function(r){var f=genericFreeze(r,'y');if(f)frozenRows.push({kind:'header',...f});});
        rowEls.forEach(function(r,i){var f=genericFreeze(r,'y');if(f)frozenRows.push({kind:'row',index:i,...f});});
        return { kind: 'native-table-adapter', columns: headCells, rowCount: rawRows.length, rowDigest: rowDigestOf(rawRows), frozenRows:frozenRows,
                 freeze_evidence:headCells.filter(c=>c.freeze_candidate).map(c=>({title:c.title,...c.freeze_candidate})),
                 discovery_evidence:['native table structure','computed style','geometry'] };
    }
    function genericFreeze(el, axis) {
        if(!el)return null;
        var s=getComputedStyle(el), pos=s.position, side='', value='';
        if(pos==='sticky'||pos==='fixed'){
            if(axis==='x'){
                if(s.left!=='auto'){side='left';value=s.left;} else if(s.right!=='auto'){side='right';value=s.right;}
            } else {
                if(s.top!=='auto'){side='top';value=s.top;} else if(s.bottom!=='auto'){side='bottom';value=s.bottom;}
            }
        }
        if(!side)return null;
        return {side:side,position:pos,inset:value,evidence:'computed-style'};
    }
    function genericTableRoot(e) {
        return e.tagName==='TABLE'||e.getAttribute('role')==='table'||e.getAttribute('role')==='grid'||e.getAttribute('aria-rowcount')!==null;
    }
    function directGridRows(root) {
        return [].slice.call(root.querySelectorAll('tr,[role=row]')).filter(function(r){
            var p=r.parentElement; while(p&&p!==root){if(p.matches&&p.matches('table,[role=table],[role=grid]'))return false;p=p.parentElement;}
            var hasData=!!r.querySelector('td,[role=cell],[role=gridcell]');
            var hasHeader=!!r.querySelector('th,[role=columnheader]');
            return hasData||(!hasHeader&&r.getAttribute('role')==='row');
        });
    }
    function genericFreezeSide(header, cell) {
        // 样式仅能证明 sticky/fixed 声明，不能证明滚动时仍固定；输出候选供后续滚动差分验证。
        var a=genericFreeze(header,'x')||genericFreeze(cell,'x');
        if(a){a.verified=false;a.verification='requires before/after scroll geometry';return a;}
        return null;
    }
    function readGenericTable(root) {
        root.setAttribute('data-proto-grid-region','true');
        var rows=directGridRows(root), headers=[].slice.call(root.querySelectorAll('th,[role=columnheader]')).filter(function(h){
            var p=h.parentElement; while(p&&p!==root){if(p.matches&&p.matches('table,[role=table],[role=grid]'))return false;p=p.parentElement;} return true;
        });
        var firstRow=rows[0], cells=firstRow?Array.from(firstRow.querySelectorAll('td,[role=cell],[role=gridcell]')):[];
        if(!headers.length&&cells.length)headers=cells.map(function(c,i){return {text:'',index:i,synthetic:true};});
        var columns=headers.map(function(h,i){
            var headerEl=h.synthetic?(cells[i]||null):h;
            var title=(h.innerText||'').trim().replace(/\\s+/g,'')||('column_'+(i+1));
            var cell=cells[i]||null, fr=h.synthetic?null:genericFreezeSide(h,cell), col={title:title,width:headerEl?getComputedStyle(headerEl).width:'',freeze_candidate:fr||null};
            var perRow=rows.map(function(row){var cs=Array.from(row.querySelectorAll('td,[role=cell],[role=gridcell]'));return cs[i]?readCell(cs[i]):null;});
            col.shape=aggregateColumnShape(perRow.map(function(x){return x?[x]:[null]}));
            return col;
        });
        var rowData=rows.map(function(r){return Array.from(r.querySelectorAll('td,[role=cell],[role=gridcell]')).map(readCell);});
        var headerRows=[].slice.call(root.querySelectorAll('thead tr,[role=row]')).filter(function(r){return r.querySelector('th,[role=columnheader]');});
        var frozenRows=[];
        headerRows.forEach(function(r){var f=genericFreeze(r,'y');if(f)frozenRows.push({kind:'header',...f});});
        rows.forEach(function(r,i){var f=genericFreeze(r,'y');if(f)frozenRows.push({kind:'row',index:i,...f});});
        var scrollX={enabled:root.scrollWidth>root.clientWidth+4,scrollWidth:root.scrollWidth,clientWidth:root.clientWidth};
        return {kind:'generic',lib:'standard-dom',columns:columns,rowCount:rowData.length,rowDigest:rowDigestOf(rowData),
                freeze_evidence:columns.filter(c=>c.freeze_candidate).map(c=>({title:c.title,...c.freeze_candidate})),
                frozenRows:frozenRows,scrollX:scrollX,discovery_evidence:['table/ARIA roles','computed style','geometry']};
    }
    function detectTables() {
        // 框架适配器仅作增强；通用 table/ARIA grid 是跨框架的基础发现路径。
        var handled=new WeakSet();
        function markTables(root){[].slice.call(root.querySelectorAll('table')).forEach(function(t){handled.add(t);});}
        function readTableIn(root, owner) {
            if (!root || (root !== document && !vis(root)) || (root !== document && excluded(root))) return;
            // 可选的已知框架适配器：修复拆分表头/冻结分片；缺少这些 class 时仍由通用语义路径扫描。
            [].slice.call(root.querySelectorAll('.vxe-grid')).forEach(function (g) {
                if (vis(g) && !excluded(g)) { var t = readVxeTable(g); t.owner = owner; t.located_row = locatedRowOf(g); out.tables.push(t); markTables(g); }
            });
            if (!root.querySelector('.vxe-grid')) [].slice.call(root.querySelectorAll('.vxe-table')).forEach(function (g) {
                if (vis(g) && !excluded(g)) { var t = readVxeTable(g); t.owner = owner; t.located_row = locatedRowOf(g); out.tables.push(t); markTables(g); }
            });
            [].slice.call(root.querySelectorAll('.el-table')).forEach(function (el) {
                if (vis(el) && !excluded(el) && !el.closest('.vxe-grid')) { var t = readElTable(el); t.owner = owner; t.located_row = locatedRowOf(el); out.tables.push(t); markTables(el); }
            });
            // 通用路径：native table、ARIA table/grid、带 aria-rowcount 的自定义网格。
            [].slice.call(root.querySelectorAll('table,[role=table],[role=grid],[aria-rowcount]')).forEach(function (el) {
                if (!vis(el) || excluded(el) || handled.has(el)) return;
                if (el.closest('.vxe-grid,.vxe-table,.el-table')) return;
                var nested=el.parentElement, nestedRoot=false;
                while(nested && nested!==root){if(nested.matches&&nested.matches('table,[role=table],[role=grid]')){nestedRoot=true;break;}nested=nested.parentElement;}
                if(nestedRoot)return;
                var rows=directGridRows(el), headers=el.querySelectorAll('th,[role=columnheader]');
                if(!rows.length && !headers.length)return;
                var t=readGenericTable(el); t.owner=owner; t.located_row=locatedRowOf(el); out.tables.push(t); markTables(el);
            });
        }
        // 主文档
        readTableIn(document, 'main');
        // 浮层：el-overlay-dialog / el-drawer__wrapper / el-message-box
        // 只取可见的（vxe-table 等都是被排除规则命中或未触发时为空）
        [].slice.call(document.querySelectorAll('.el-overlay-dialog, .el-drawer__wrapper, .el-message-box, .el-popper, .vxe-table-popper')).forEach(function (ov) {
            if (!vis(ov) || excluded(ov)) return;
            // 识别优先级：is-message-box 标记（el-message-box）> el-drawer 子元素 > el-dialog/el-overlay-dialog > popover
            // is-message-box 需是首项判断，否则 .el-message-box 常不带 .el-dialog 子元素
            // （消息框本身就是 dialog 结构）会被错判为 popover
            var kind = 'popover';
            if (/is-message-box/.test(cls(ov)) || ov.classList.contains('el-message-box') || (ov.querySelector('.el-message-box') && !ov.querySelector('.el-drawer'))) kind = 'message-box';
            else if (ov.querySelector('.el-drawer') || ov.classList.contains('el-drawer__wrapper')) kind = 'drawer';
            else if (ov.querySelector('.el-dialog') || ov.classList.contains('el-overlay-dialog')) kind = 'dialog';
            readTableIn(ov, kind);
        });
    }

    // ---------- 未分类交互控件簇 ----------
    // 不依赖分页文案/语言/图标/框架类名。结构分簇只产生待验证假设；
    // 只有后续动作前后差分证明数据集或视图切片发生变化，才能认定分页/筛选等语义。
    function detectPaginations() {
        var controls=[].slice.call(document.querySelectorAll('button,a,input,select,[role=button],[role=link],[role=tab],[role=option],[tabindex]'))
            .filter(function(e){return vis(e)&&!excluded(e)&&e.getAttribute('tabindex')!=='-1';});
        var byParent=new Map();
        controls.forEach(function(e){
            var p=e.parentElement,depth=0;
            while(p&&p!==document.body&&depth<5){var a=byParent.get(p)||new Set();a.add(e);byParent.set(p,a);p=p.parentElement;depth++;}
        });
        var groups=[];
        byParent.forEach(function(itemSet,parent){
            var items=Array.from(itemSet);
            if(items.length<2)return;
            var rects=items.map(function(e){return e.getBoundingClientRect();});
            var sameRow=rects.every(function(r){return r.width>0&&r.height>0;})&&Math.max.apply(null,rects.map(function(r){return r.top+r.height/2;}))-Math.min.apply(null,rects.map(function(r){return r.top+r.height/2;}))<Math.max(8,Math.min.apply(null,rects.map(function(r){return r.height;}))*0.6);
            var sameColumn=rects.every(function(r){return r.width>0&&r.height>0;})&&Math.max.apply(null,rects.map(function(r){return r.left+r.width/2;}))-Math.min.apply(null,rects.map(function(r){return r.left+r.width/2;}))<Math.max(8,Math.min.apply(null,rects.map(function(r){return r.width;}))*0.6);
            if(!sameRow&&!sameColumn)return;
            var protoRefs=items.map(stableProtoRef);
            groups.push({kind:'unknown-control-group',classification:'unverified',axis:sameRow?'horizontal':'vertical',controlRefs:protoRefs,
                count:items.length,parentTag:parent.tagName.toLowerCase(),ancestorDepth:items.reduce(function(d,e){var n=e,k=0;while(n&&n!==parent){n=n.parentElement;k++;}return Math.max(d,k);},0),evidence:['shared ancestor within bounded depth','aligned geometry'],
                requiredVerification:'tap one enabled candidate; compare table/grid/item state before and after; otherwise retain unknown'});
        });
        // Parent/ancestor duplication is reduced to smallest groups; a group is not labeled pagination by shape alone.
        groups.sort(function(a,b){return a.count-b.count;});
        var seen=new Set(); groups.forEach(function(g){var key=g.controlRefs.slice().sort().join('|');if(seen.has(key))return;seen.add(key);out.paginations.push(g);});
    }

    // ---------- 浮层（当前可见的 dialog/drawer/message-box/popover） ----------
    function readOverlay(root, kind) {
        var o = { kind: kind, cls: cls(root).slice(0, 60) };
        var box = root.querySelector('.el-dialog,.el-drawer,.el-message-box') || root;
        o.ref = stableProtoRef(box);
        o.path = pathOf(box);
        var s = getComputedStyle(box);
        o.width = s.width; o.bg = s.backgroundColor; o.radius = s.borderRadius; o.shadow = s.boxShadow.slice(0, 80);
        var t = box.querySelector('[role=heading],h1,h2,h3,h4,h5,h6,.el-dialog__title,.el-drawer__title,.el-message-box__title');
        o.title = t ? t.innerText.trim() : (box.getAttribute('aria-label')||'');
        o.text = txt(box).slice(0, SUMMARY_CAP);
        var labels = [].slice.call(box.querySelectorAll('label,legend,[aria-label],.el-descriptions__label,.el-form-item__label')).map(function (l) { return (l.innerText||l.getAttribute('aria-label')||'').trim(); }).filter(Boolean);
        if (labels.length) o.fieldLabels = labels;
        o.buttons = [].slice.call(box.querySelectorAll('button,[role=button],a,[role=link]')).filter(function (b) { return vis(b); }).map(function (b) { return { text: (b.innerText||b.getAttribute('aria-label')||'').trim(), role:b.getAttribute('role')||'', primary: /el-button--primary/.test(cls(b)) }; });
        return o;
    }
    function detectOverlays() {
        var candidates=[].slice.call(document.querySelectorAll('dialog,[role=dialog],[role=alertdialog],[aria-modal=true],.el-overlay,.el-drawer__wrapper,.el-message-box'));
        var seen=new Set();
        function visibleBox(e){if(!vis(e))return false;var s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&parseFloat(s.opacity||'1')>0&&r.width>=40&&r.height>=24&&r.bottom>0&&r.right>0&&r.top<innerHeight&&r.left<innerWidth;}
        function meaningful(e){
            var text=(e.innerText||'').trim();
            var heading=e.querySelector('[role=heading],h1,h2,h3,h4,h5,h6,.el-dialog__title,.el-drawer__title,.el-message-box__title');
            var title=heading?(heading.innerText||'').trim():(e.getAttribute('aria-label')||'');
            var bodyText=title?text.replace(title,'').trim():text;
            var controls=[].slice.call(e.querySelectorAll('button,[role=button],input,textarea,select,[role=alert],[role=status]')).some(function(c){var s=getComputedStyle(c),r=c.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&parseFloat(s.opacity||'1')>0&&r.width>0&&r.height>0;});
            return !!(bodyText||controls);
        }
        candidates.forEach(function(ov){
            if(excluded(ov))return;
            var actual=ov;
            if(ov.matches('.el-overlay,.el-drawer__wrapper'))actual=ov.querySelector('.el-dialog,.el-drawer,.el-message-box,[role=dialog],[role=alertdialog]');
            if(!actual||seen.has(actual)||!visibleBox(actual)||!meaningful(actual))return;
            seen.add(actual);
            var role=actual.getAttribute('role')||'';
            var kind=actual.tagName==='DIALOG'?'dialog':(role==='alertdialog'?'alertdialog':(role==='dialog'||actual.getAttribute('aria-modal')==='true'||actual.matches('[role=dialog]')?'dialog':(/is-message-box/.test(cls(ov))||actual.matches('.el-message-box')?'message-box':(actual.matches('.el-drawer')?'drawer':'overlay'))));
            out.overlays.push(readOverlay(actual,kind));
        });
    }

    function linkOverlayInteractiveRefs() {
        out.overlays.forEach(function (overlay) {
            var root = document.querySelector('[data-proto-id="' + overlay.ref + '"]');
            if (!root) { overlay.interactive_refs = []; return; }
            overlay.interactive_refs = [].slice.call(root.querySelectorAll('[data-proto-id]'))
                .filter(function (e) { return vis(e) && !excluded(e); })
                .map(function (e) { return e.getAttribute('data-proto-id'); })
                .filter(Boolean);
        });
    }

    // ---------- 图标 / 资源 / 非DOM渲染 ----------
    function detectIconsAssets() {
        var seen = {};
        [].slice.call(document.querySelectorAll('[class*=el-icon],[class*=vxe-icon],[class*=iconfont],[class*=fa-],[class*=icon-]')).forEach(function (e) {
            if (!vis(e)) return;
            var c = cls(e); if (seen[c]) return; seen[c] = 1;
            if (c) out.icons.push(c.slice(0, 80));
        });
        [].slice.call(document.querySelectorAll('img[src]')).forEach(function (im) { if (vis(im)) out.assets.push({ kind: 'img', src: im.getAttribute('src'), w: Math.round(im.getBoundingClientRect().width), alt: im.alt || '' }); });
        [].slice.call(document.querySelectorAll('canvas,video,embed,object')).forEach(function (cv) { if (vis(cv)) { var r = cv.getBoundingClientRect(); out.nonDom.push({ kind: cv.tagName.toLowerCase(), w: Math.round(r.width), h: Math.round(r.height), top: Math.round(r.top), left: Math.round(r.left) }); } });
    }

    // ---------- 通用交互候选发现（语义优先，框架类名不作为入口） ----------
    var SEMANTIC_INTERACTIVE = 'button,a,input,select,textarea,summary,label,[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[role=switch],[role=checkbox],[role=radio],[role=treeitem],[role=gridcell],[contenteditable],[tabindex],[aria-haspopup],[aria-expanded],[aria-controls],[onclick],[onkeydown],[onkeyup]';
    function isNativeInteractive(e) {
        return /^(BUTTON|A|INPUT|SELECT|TEXTAREA|SUMMARY|LABEL)$/.test(e.tagName) || (e.isContentEditable && e.getAttribute('contenteditable') !== 'false') ||
               (e.hasAttribute('role') && /^(button|link|tab|menuitem|option|switch|checkbox|radio|treeitem|gridcell)$/.test(e.getAttribute('role')));
    }
    function directText(e) {
        var parts=[];
        for(var i=0;i<e.childNodes.length;i++){var n=e.childNodes[i];if(n.nodeType===3&&n.textContent.trim())parts.push(n.textContent.trim());}
        return parts.join(' ').replace(/\\s+/g,' ').trim();
    }
    function hasVisibleSemanticDescendant(e) {
        var nodes=e.querySelectorAll(SEMANTIC_INTERACTIVE);
        for(var i=0;i<nodes.length;i++)if(vis(nodes[i])&&!excluded(nodes[i]))return true;
        return false;
    }
    function pointerEvidence(e) {
        try { return getComputedStyle(e).cursor==='pointer'; } catch(x) { return false; }
    }
    function inlineHandlerEvidence(e) {
        return e.hasAttribute('onclick') || typeof e.onclick==='function' || e.hasAttribute('onkeydown') || e.hasAttribute('onkeyup');
    }
    function resolveActionTarget(e) {
        // 复合容器只有在无子控件时才作为 click 候选；有子控件时优先选可见的叶级交互节点。
        if(!hasVisibleSemanticDescendant(e))return {target:e,owner:e};
        var role=e.getAttribute('role')||'';
        var hasDisclosure=e.hasAttribute('aria-haspopup')||e.hasAttribute('aria-expanded')||e.hasAttribute('aria-controls');
        if(hasDisclosure)return {target:e,owner:e};
        if(!/^(button|a|input|select|textarea|summary|label)$/.test(e.tagName) && !e.hasAttribute('role') && !e.hasAttribute('tabindex') && !inlineHandlerEvidence(e))return null;
        var descendants=[].slice.call(e.querySelectorAll(SEMANTIC_INTERACTIVE)).filter(function(c){return vis(c)&&!excluded(c);});
        var leaf=descendants.filter(function(c){return !hasVisibleSemanticDescendant(c);});
        var pointerLeaf=leaf.filter(pointerEvidence);
        if(pointerLeaf.length){
            pointerLeaf.sort(function(a,b){var ar=a.getBoundingClientRect(),br=b.getBoundingClientRect();return (ar.width*ar.height)-(br.width*br.height);});
            return {target:pointerLeaf[0],owner:e};
        }
        // 无明确叶级目标时保留父语义节点，但标 composite，要求人工检查 tap 命中区域。
        return {target:e,owner:e,composite:true};
    }
    function detectInteractive() {
        var candidateMap=new Map();
        var nodes=[].slice.call(document.querySelectorAll(SEMANTIC_INTERACTIVE));
        var extraNodes=[].slice.call(document.querySelectorAll('body *'));
        extraNodes.forEach(function(e){
            if(e.namespaceURI&&String(e.namespaceURI).indexOf('svg')>=0)return;
            if(!(e.offsetWidth||e.offsetHeight))return;
            var tc=e.textContent||'';
            if(tc.length>120&&!e.getAttribute('aria-label')&&!e.title&&!inlineHandlerEvidence(e))return;
            if(pointerEvidence(e)||inlineHandlerEvidence(e))nodes.push(e);
        });
        nodes.forEach(function(e){
            if(!vis(e)||excluded(e))return;
            if(e.tabIndex<0 && e.hasAttribute('tabindex') && !isNativeInteractive(e) && !e.hasAttribute('aria-haspopup'))return;
            var resolved=resolveActionTarget(e); if(!resolved)return;
            var target=resolved.target;
            if(!target||!vis(target)||excluded(target))return;
            if(target.closest&&target.closest('iframe'))return; // frame 内容需独立白名单/扫描任务，不从父文档穿透
            var key=target;
            var old=candidateMap.get(key);
            var evidence=isNativeInteractive(e)?'html-semantic':(e.hasAttribute('role')?'aria-role':(e.hasAttribute('tabindex')?'tabindex':(e.hasAttribute('aria-haspopup')||e.hasAttribute('aria-expanded')||e.hasAttribute('aria-controls')?'aria-state':(inlineHandlerEvidence(e)?'inline-handler':(pointerEvidence(e)?'cursor-pointer':'unknown')))));
            if(!old || (old.target===old.owner && resolved.target!==resolved.owner))candidateMap.set(key,{target:target,owner:resolved.owner,evidence:evidence,composite:!!resolved.composite});
        });
        // 嵌套候选去重：祖先与后代同时入选时保留证据更强的一方。
        // 典型：<button>查询<span>查询</span></button>（语义 button 胜继承 pointer 的 span）；
        // <li>菜单项<a>链接</a></li>（语义 a 胜弱证据 li）。比较只在相邻候选对之间进行。
        var evidenceRank={'html-semantic':4,'aria-role':3,'tabindex':2,'aria-state':2,'inline-handler':1,'cursor-pointer':1,'unknown':0};
        var dedupDeleted=new Set();
        candidateMap.forEach(function(item,el){
            if(dedupDeleted.has(el))return;
            var p=el.parentElement,depth=0;
            while(p&&p!==document.body&&depth<12){
                if(candidateMap.has(p)&&!dedupDeleted.has(p)){
                    var mine=evidenceRank[item.evidence]||0,theirs=evidenceRank[candidateMap.get(p).evidence]||0;
                    if(mine>theirs)dedupDeleted.add(p);else dedupDeleted.add(el);
                    break;
                }
                p=p.parentElement;depth++;
            }
        });
        dedupDeleted.forEach(function(el){candidateMap.delete(el);});
        // 网格克隆去重：vxe/Element 等固定列 wrapper 会重渲染同一操作单元格。
        // 同一网格区域内 (tag+role+text) 相同且位于同一行（y±8px）的候选，只保留 DOM 序第一份（主表）。
        var gridScope=new Map();
        var rowSeen=new Set();
        var cloneDrops=new Set();
        candidateMap.forEach(function(item,el){
            var grid=el.closest?el.closest('[data-proto-grid-region]'):null;
            if(!grid)return;
            var scope=gridScope.get(grid);
            if(scope===undefined){scope=gridScope.size;gridScope.set(grid,scope);}
            var t=(el.innerText||el.value||el.getAttribute('aria-label')||el.title||el.placeholder||'').trim().replace(/\s+/g,' ').slice(0,INTERACTIVE_TEXT_CAP);
            var band=Math.round(el.getBoundingClientRect().top/8);
            var key=scope+'|'+el.tagName+'|'+(el.getAttribute('role')||'')+'|'+t+'|'+band;
            if(rowSeen.has(key))cloneDrops.add(el);else rowSeen.add(key);
        });
        cloneDrops.forEach(function(el){candidateMap.delete(el);});
        var candidates=Array.from(candidateMap.values());


        candidates.forEach(function(item){
            var e=item.target;
            stableProtoRef(e);
        });
        candidates.forEach(function(item){
            var e=item.target, owner=item.owner||e, ref=e.getAttribute('data-proto-id'), r=e.getBoundingClientRect(), es=getComputedStyle(e);
            var disabled=!!e.disabled||e.getAttribute('aria-disabled')==='true'||e.getAttribute('aria-hidden')==='true';
            var tagName=e.tagName.toLowerCase(), role=e.getAttribute('role')||'', href=safeHref(e), type=e.type||'';
            var dialog=e.closest('[role=alertdialog],.el-message-box,.ant-modal-confirm,[data-confirmation]');
            var actionText=(e.innerText||e.getAttribute('aria-label')||'').trim().toLowerCase();
            var cancelAction=/^(cancel|close|dismiss|no|取消|关闭|否|返回|×|✕)$/.test(actionText);
            var confirmationAction=!!dialog&&(tagName==='button'||role==='button')&&!cancelAction;
            var submitAction=(tagName==='button'&&String(e.type||'').toLowerCase()==='submit')||role==='submit';
            var actionPrimitive=disabled?'disabled_probe':(confirmationAction?'confirmation_candidate':(submitAction?'submit_candidate':((tagName==='a'&&href)?'navigation_candidate':(tagName==='input'&&/^(checkbox|radio)$/.test(type)?'selection_candidate':(/^(option|tab|radio|checkbox)$/.test(role)?'selection_candidate':(tagName==='input'||tagName==='textarea'||tagName==='select'||role==='combobox'?'reversible_candidate':(tagName==='button'||role==='button'?'unknown-effect':'unknown-effect')))))));
            out.interactive.push({
                ref:ref, tag:tagName, role:role||implicitRole(e), explicit_role:role, aria:ariaSnapshot(e), href:href, path:pathOf(e), action_class:actionPrimitive,
                semantic_owner:owner===e?'':(owner.tagName.toLowerCase()+(owner.getAttribute('role')?'[role='+owner.getAttribute('role')+']':'')),
                discovery_evidence:item.evidence, composite:!!item.composite,
                text:(function(){var t=(e.innerText||e.value||e.getAttribute('aria-label')||e.title||e.placeholder||'').trim();var hint=[e.type,e.name,e.id,e.placeholder,e.autocomplete,e.getAttribute('aria-label'),t].join(' ').toLowerCase();return (e.type==='password'||/(pass(word|code)?|token|secret|authorization|验证码|短信|手机号|手机|mobile|phone|email|邮箱|身份证|证件号|cookie)/i.test(hint))?'<redacted>':t;})().replace(/\\s+/g,' ').slice(0,INTERACTIVE_TEXT_CAP),
                type:e.type||'',placeholder:e.placeholder||'',value:(e.type==='password'||/(pass(word|code)?|token|secret|authorization|验证码|短信|手机号|手机|mobile|phone|email|邮箱|身份证|证件号|cookie)/i.test([e.name,e.id,e.placeholder,e.autocomplete,e.getAttribute('aria-label')].join(' ')))?'<redacted>':String(e.value||'').slice(0,INTERACTIVE_TEXT_CAP),
                disabled:disabled, cls:cls(e).split(' ').slice(0,3).join(' '),
                style:{color:es.color,'background-color':es.backgroundColor,'font-size':es.fontSize,'font-weight':es.fontWeight,border:es.border,'border-radius':es.borderRadius,cursor:es.cursor},
                rect:[Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)]
            });
        });
        out.meta.ref_identity_version=refIdentityVersion;
    out.meta.interactive_discovery={strategy:'HTML semantics + ARIA + tabindex + contenteditable + inline handler + cursor evidence',framework_classnames_used_as_gate:false,ref_identity:refIdentityVersion>=2?'route + structural address + non-ARIA stable attributes; no values, row text, or ARIA attributes':'route + structural address + legacy stable semantic attributes; dynamic ARIA state excluded',candidate_count:candidates.length,candidate_truncated:false,dom_scan_truncated:false,manual_event_listener_discovery:'addEventListener listeners are not introspectable through standard DOM; absence of a candidate is not proof of non-interactivity'};
    }

    // ---------- 样式表断点枚举（@media 条件去重，按 px 升序；跨域样式表计数不入清单） ----------
    function detectBreakpoints() {
        var conds = {}, inaccessible = 0;
        [].slice.call(document.styleSheets).forEach(function (sheet) {
            var rules = null;
            try { rules = sheet.cssRules; } catch (x) { inaccessible++; return; }
            if (!rules) return;
            [].slice.call(rules).forEach(function (ru) {
                try {
                    if (ru.type === 4 && ru.conditionText) {
                        var ct = ru.conditionText.trim();
                        if (ct) conds[ct] = (conds[ct] || 0) + 1;
                    }
                } catch (x) {}
            });
        });
        var list = Object.keys(conds);
        list.sort(function (a, b) {
            var pa = (a.match(/(\d+)px/) || [0, 0])[1], pb = (b.match(/(\d+)px/) || [0, 0])[1];
            return (+pa) - (+pb);
        });
        out.meta.breakpoints = list;
        if (inaccessible) out.meta.crossOriginSheets = inaccessible;
    }

    // ---------- 通用容器滚动/溢出形态（W3C 平台原语：scrollWidth/overflow，技术路径无关） ----------
    function detectContainerScroll() {
        var docScroll=document.scrollingElement||document.documentElement;
        var els = [docScroll].concat([].slice.call(document.querySelectorAll('body *')));
        var seen=new Set();
        els.forEach(function (e) {
            if(!e||seen.has(e))return;seen.add(e);
            if (e!==docScroll && e.offsetParent === null) return;
            var st; try { st = getComputedStyle(e); } catch (x) { return; }
            var ox=st.overflowX, oy=st.overflowY;
            var sx=e.scrollWidth>e.clientWidth+2, sy=e.scrollHeight>e.clientHeight+2;
            var canX=sx&&(ox==='auto'||ox==='scroll'||ox==='overlay'||e===docScroll);
            var canY=sy&&(oy==='auto'||oy==='scroll'||oy==='overlay'||e===docScroll);
            if(!canX&&!canY)return;
            stableProtoRef(e);
            out.containers.push({ref:e.getAttribute('data-proto-id'),path:pathOf(e),tag:e.tagName.toLowerCase()+(cls(e)?'.'+cls(e).split(' ')[0]:''),
                overflowX:ox,overflowY:oy,scrollableX:canX,scrollableY:canY,
                scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,scrollHeight:e.scrollHeight,clientHeight:e.clientHeight,
                rangeX:Math.max(0,e.scrollWidth-e.clientWidth),rangeY:Math.max(0,e.scrollHeight-e.clientHeight),
                evidence:'computed overflow plus nonzero scroll range',verified:false,
                pageLevel:e===docScroll||e===document.body||e===document.documentElement});
        });
    }
    // ---------- 冻结/吸附层（W3C 平台原语：position:sticky——冻结列/固定表头/吸顶栏/粘性侧栏通用） ----------
    function detectSticky() {
        [].slice.call(document.querySelectorAll('body *')).forEach(function (e) {
            var st; try { st=getComputedStyle(e); } catch(x) { return; }
            if(st.position!=='sticky'&&st.position!=='fixed')return;
            var r=e.getBoundingClientRect();if(r.width===0||r.height===0)return;
            var axes=[];if(st.left!=='auto'||st.right!=='auto')axes.push('x');if(st.top!=='auto'||st.bottom!=='auto')axes.push('y');
            if(!axes.length)return;
            stableProtoRef(e);
            out.stickies.push({ref:e.getAttribute('data-proto-id'),path:pathOf(e),tag:e.tagName.toLowerCase()+(cls(e)?'.'+cls(e).split(' ')[0]:''),
                position:st.position,top:st.top,left:st.left,right:st.right,bottom:st.bottom,zIndex:st.zIndex,
                rect:[Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)],axes:axes,
                status:'candidate-unverified',verification:'record geometry before and after scrolling the nearest actual scroll container'});
        });
    }

    // ---------- 发现嵌套扫描边界（不绕过白名单，仅记录待授权/待扫描对象） ----------
    try {
        [].slice.call(document.querySelectorAll('iframe,frame')).forEach(function (f) {
            var r = f.getBoundingClientRect();
            out.frames.push({src: f.getAttribute('src') || '', visible: vis(f),
                             same_origin_candidate: !!f.contentDocument,
                             rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]});
        });
        [].slice.call(document.querySelectorAll('*')).forEach(function (e) {
            if (!e.shadowRoot || !vis(e)) return;
            var r = e.getBoundingClientRect();
            out.shadow_roots.push({host: e.tagName.toLowerCase() + (cls(e) ? '.' + cls(e).split(' ')[0] : ''),
                                    child_count: e.shadowRoot.children.length,
                                    rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]});
        });
    } catch (e) {}

    // ---------- 组装 ----------
    try { var bc = document.querySelector('.el-breadcrumb'); if (bc && vis(bc)) out.breadcrumb = txt(bc).replace(/\s+/g, ' > '); } catch (e) {}
    out.meta = { url: location.href, title: document.title, h1: (document.querySelector('h1') || { innerText: '' }).innerText.trim(), ts: Date.now(), viewport: [window.innerWidth, window.innerHeight] };
    try { detectBreakpoints(); } catch (e) {}
    var bodyTree = buildTree(document.body, 0);
    out.layout = bodyTree;
    try { detectForm(); } catch (e) {}
    try { detectTables(); } catch (e) {}
    try { detectPaginations(); } catch (e) {}
    try { detectIconsAssets(); } catch (e) {}
    try { detectContainerScroll(); } catch (e) {}
    try { detectSticky(); } catch (e) {}
    try { detectInteractive(); } catch (e) {}
    try { detectOverlays(); } catch (e) {}
    try { linkOverlayInteractiveRefs(); } catch (e) {}
    // 回填表单控件 ref：使用实际 control 节点，不假设 .el-form-item 等框架容器。
    try {
        out.forms.forEach(function (f) {
            var el=f._el;
            if(el){var refEl=el.getAttribute('data-proto-id')?el:null;if(refEl)f.ref=refEl.getAttribute('data-proto-id');delete f._el;}
        });
    } catch (e) {}
    // 颜色名归一化：rgb→hex
    function rgb2hex(v) { var m = String(v).match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/); if (!m) return v; if (String(v).indexOf('rgba') === 0 && /,\s*0\s*\)$/.test(v)) return 'transparent'; var h = function (x) { return ('0' + (+x).toString(16)).slice(-2); }; return '#' + h(m[1]) + h(m[2]) + h(m[3]); }
    var nc = {}; Object.keys(out.tokens.colors).forEach(function (k) { var hx = rgb2hex(k); nc[hx] = (nc[hx] || 0) + out.tokens.colors[k]; });
    out.tokens.colors = nc;
    out.interactiveCount = out.interactive.length;
    return out;
}
"""
