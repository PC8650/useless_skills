# -*- coding: utf-8 -*-
"""Shared read-only DOM/ARIA/geometry observations for test and proto adapters."""

OBSERVE_ELEMENT_JS = r"""
(selector, sampleLimit) => {
  const target = typeof selector === 'string' ? document.querySelector(selector) : null;
  if (!target || target.nodeType !== 1) return {found: false};
  const short = (value, limit=160) => { let text=String(value || '').replace(/\s+/g, ' ').trim(); text=text.replace(/(?:token|authorization|cookie|secret|password|passwd)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+/gi,'<redacted>'); text=text.replace(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi,'<redacted>'); text=text.replace(/\b1[3-9]\d{9}\b/g,'<redacted>').replace(/\b\d{17}[\dXx]\b/g,'<redacted>'); return text.slice(0, limit); };
  const attr = name => target.getAttribute(name);
  const rect = target.getBoundingClientRect();
  let style = null;
  try { style = getComputedStyle(target); } catch (_) {}
  let hiddenAncestor = false;
  for (let node=target; node && node.nodeType===1; node=node.parentElement) {
    let s=null;
    try { s=getComputedStyle(node); } catch (_) {}
    if (node.hidden || node.getAttribute('aria-hidden') === 'true' ||
        (s && (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0))) {
      hiddenAncestor=true; break;
    }
  }
  const viewport = {width: window.innerWidth || document.documentElement.clientWidth || 0,
                    height: window.innerHeight || document.documentElement.clientHeight || 0};
  const inViewport = rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.bottom > 0 &&
                     rect.left < viewport.width && rect.top < viewport.height;
  const implicitRole = (() => {
    const tag=target.localName, type=String(target.type || '').toLowerCase();
    if (tag === 'button') return 'button';
    if (tag === 'a' && target.hasAttribute('href')) return 'link';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'select') return target.multiple ? 'listbox' : 'combobox';
    if (tag === 'option') return 'option';
    if (tag === 'summary') return 'button';
    if (tag === 'input') {
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'button' || type === 'submit' || type === 'reset') return 'button';
      if (type === 'range') return 'slider';
      if (type === 'search') return 'searchbox';
      if (type !== 'hidden' && type !== 'image') return 'textbox';
    }
    if (/^(table|thead|tbody|tfoot|tr|th|td)$/.test(tag))
      return ({table:'table',thead:'rowgroup',tbody:'rowgroup',tfoot:'rowgroup',tr:'row',th:'columnheader',td:'cell'})[tag];
    return '';
  })();
  const labelledby = short((attr('aria-labelledby') || '').split(/\s+/).map(id => {
    const node=document.getElementById(id); return node ? (node.innerText || node.textContent || '') : '';
  }).join(' '));
  const accessibleName = short(attr('aria-label') || labelledby || target.getAttribute('title') ||
    target.innerText || target.textContent || target.getAttribute('placeholder') || '');
  const states = {};
  ['aria-expanded','aria-selected','aria-checked','aria-disabled','aria-haspopup','aria-controls',
   'aria-current','aria-pressed','aria-live','aria-busy','aria-multiselectable','aria-level',
   'aria-rowindex','aria-colindex','aria-posinset','aria-setsize'].forEach(name => {
     const value=attr(name); if (value !== null) states[name]=value;
   });
  const overlay=target.closest('[role="dialog"], [role="alertdialog"], [aria-modal="true"]');
  const points=[];
  if (inViewport && !hiddenAncestor) {
    const insetX=Math.min(3, rect.width/4), insetY=Math.min(3, rect.height/4);
    const candidates=[[rect.left+rect.width/2,rect.top+rect.height/2],
      [rect.left+insetX,rect.top+insetY],[rect.right-insetX,rect.top+insetY],
      [rect.left+insetX,rect.bottom-insetY],[rect.right-insetX,rect.bottom-insetY]];
    const max=Math.max(1, Math.min(5, Number(sampleLimit) || 5));
    candidates.slice(0,max).forEach(([x,y]) => {
      let top=null;
      try { top=document.elementFromPoint(x,y); } catch (_) {}
      const hit=!!top && (top===target || target.contains(top));
      const chain=[]; let node=top;
      while (node && node.nodeType===1 && chain.length<4) {
        chain.push({tag:String(node.localName || '').toLowerCase(), role:node.getAttribute('role') || '',
                    name:short(node.getAttribute('aria-label') || node.innerText || node.textContent || '',80),
                    classHint:short(typeof node.className==='string'?node.className:'',100)});
        if (node===target) break;
        node=node.parentElement;
      }
      points.push({x:Math.round(x),y:Math.round(y),hitTarget:hit,chain});
    });
  }
  const tested=points.length, hits=points.filter(p=>p.hitTarget).length;
  return {found:true, tag:String(target.localName || '').toLowerCase(),
    role:attr('role') || implicitRole, name:accessibleName, states,
    visible:!hiddenAncestor && !!style && style.display!=='none' && style.visibility!=='hidden' && Number(style.opacity)!==0 && rect.width>0 && rect.height>0,
    inViewport, rect:{x:Math.round(rect.x),y:Math.round(rect.y),width:Math.round(rect.width),height:Math.round(rect.height)},
    overlay:overlay ? {role:overlay.getAttribute('role') || '', name:short(overlay.getAttribute('aria-label') || overlay.innerText || '',120)} : null,
    occlusion:{sampled:tested,hits,occluded:tested>0 && hits<tested,uncertain:tested===0,points}};
}
"""

OBSERVE_ELEMENTS_JS = r"""
(maxItems, sampleLimit) => {
  const compact = (v, n=120) => { let text=String(v || '').replace(/\s+/g, ' ').trim(); text=text.replace(/(?:token|authorization|cookie|secret|password|passwd)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+/gi,'<redacted>'); text=text.replace(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi,'<redacted>'); text=text.replace(/\b1[3-9]\d{9}\b/g,'<redacted>').replace(/\b\d{17}[\dXx]\b/g,'<redacted>'); return text.slice(0,n); };
  const nodes = Array.from(document.querySelectorAll('[data-agent-id]')).slice(0, Math.max(1, Math.min(200, Number(maxItems)||80)));
  return nodes.map(target => {
    const r=target.getBoundingClientRect(), s=getComputedStyle(target), states={};
    ['aria-expanded','aria-selected','aria-checked','aria-disabled','aria-haspopup','aria-controls','aria-current','aria-pressed','aria-live'].forEach(k=>{
      const v=target.getAttribute(k); if(v!==null) states[k]=v;
    });
    const labelledby=(target.getAttribute('aria-labelledby')||'').split(/\s+/).map(id=>document.getElementById(id)).filter(Boolean).map(e=>e.innerText||e.textContent||'').join(' ');
    const name=compact(target.getAttribute('aria-label')||labelledby||target.getAttribute('title')||target.innerText||target.getAttribute('placeholder')||'');
    const vw=window.innerWidth||document.documentElement.clientWidth||0, vh=window.innerHeight||document.documentElement.clientHeight||0;
    let hidden=false; for(let n=target;n&&n.nodeType===1;n=n.parentElement){const cs=getComputedStyle(n);if(n.hidden||n.getAttribute('aria-hidden')==='true'||cs.display==='none'||cs.visibility==='hidden'||Number(cs.opacity)===0){hidden=true;break;}}
    const inViewport=r.width>0&&r.height>0&&r.right>0&&r.bottom>0&&r.left<vw&&r.top<vh;
    const overlay=target.closest('[role="dialog"],[role="alertdialog"],[aria-modal="true"]');
    const points=[];
    if(!hidden&&inViewport){const x=r.left+r.width/2,y=r.top+r.height/2;let top=null;try{top=document.elementFromPoint(x,y);}catch(_){}
      const chain=[];for(let n=top;n&&n.nodeType===1&&chain.length<4;n=n.parentElement){chain.push({tag:n.localName,role:n.getAttribute('role')||'',name:compact(n.getAttribute('aria-label')||n.innerText||n.textContent||'',80),classHint:compact(typeof n.className==='string'?n.className:'',80)});if(n===target)break;}
      points.push({x:Math.round(x),y:Math.round(y),hitTarget:!!top&&(top===target||target.contains(top)),chain});}
    return {id:target.getAttribute('data-agent-id'),tag:target.localName,role:target.getAttribute('role')||'',name,states,
      visible:!hidden&&s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity)!==0&&r.width>0&&r.height>0,inViewport,
      rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)},
      overlay:overlay?{role:overlay.getAttribute('role')||'',name:compact(overlay.getAttribute('aria-label')||overlay.innerText||'',100)}:null,
      occlusion:{sampled:points.length,hits:points.filter(p=>p.hitTarget).length,occluded:points.length>0&&!points[0].hitTarget,uncertain:points.length===0,points}};
  });
}
"""


def observe_elements(page, max_items=80, sample_limit=1):
    """Observe existing dump markers in one bounded, read-only browser evaluation."""
    return page.evaluate(OBSERVE_ELEMENTS_JS, max_items, sample_limit)


def occlusion_diagnostic(observation):
    """Normalize a geometry observation into a non-blocking diagnostic hint."""
    if not isinstance(observation, dict) or not observation.get("found"):
        return {"status": "unknown", "hint": "Target geometry was unavailable; action may still proceed."}
    occlusion = observation.get("occlusion") or {}
    if occlusion.get("uncertain") or not occlusion.get("sampled"):
        return {"status": "unknown", "hint": "Occlusion could not be determined; action may still proceed."}
    if occlusion.get("occluded"):
        top = next((p.get("chain", [{}])[0] for p in occlusion.get("points", []) if not p.get("hitTarget")), {})
        descriptor = ", ".join(str(top.get(k) or "") for k in ("tag", "role", "name") if top.get(k))
        return {"status": "occluded", "hint": "Target may be covered; action will proceed without automatic correction. Inspect the overlay before retrying.",
                "occluder": descriptor[:160]}
    return {"status": "clear", "hint": "Sampled target points are not occluded."}


def _safe_observation_text(value, limit=100):
    import re
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"(?i)(token|authorization|cookie|secret|password|passwd)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+", r"\1=<redacted>", text)
    text = re.sub(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", "<redacted>", text, flags=re.I)
    text = re.sub(r"\b1[3-9]\d{9}\b|\b\d{17}[\dXx]\b", "<redacted>", text)
    return text[:limit]


def geometry_evidence_summary(observation):
    """Keep proto geometry evidence compact and exclude page text from the ledger."""
    diagnostic = occlusion_diagnostic(observation)
    raw = observation if isinstance(observation, dict) else {}
    occlusion = raw.get("occlusion") or {}
    points = occlusion.get("points") or []
    blockers = []
    for point in points:
        if point.get("hitTarget"):
            continue
        top = (point.get("chain") or [{}])[0]
        blockers.append({key: _safe_observation_text(top.get(key)) for key in ("tag", "role", "classHint") if top.get(key)})
    overlay = raw.get("overlay") or None
    return {"status": diagnostic["status"], "visible": bool(raw.get("visible")),
            "in_viewport": bool(raw.get("inViewport")), "sampled": int(occlusion.get("sampled", 0) or 0),
            "hits": int(occlusion.get("hits", 0) or 0), "blockers": blockers[:5],
            "overlay": ({"role": _safe_observation_text(overlay.get("role", ""))} if isinstance(overlay, dict) else None)}


SHARED_TOAST_OBSERVER_JS = r"""
(channel) => {
  const mode=channel==='test'?'test':'proto';
  const key=mode==='test'?'__e2eToastLog':'__protoToastLog';
  const observerKey=mode==='test'?'__e2eToastObserver':'__protoToastObserver';
  const versionKey=mode==='test'?'__e2eToastObserverV':'__protoHookV';
  if(window[versionKey]===2&&Array.isArray(window[key]))return 'already';
  if(window[observerKey]){try{window[observerKey].disconnect();}catch(_){}}
  window[key]=Array.isArray(window[key])?window[key]:[];
  const compact=(v)=>{let text=String(v||'').replace(/\s+/g,' ').trim();text=text.replace(/(?:token|authorization|cookie|secret|password|passwd)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+/gi,'<redacted>');text=text.replace(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi,'<redacted>');text=text.replace(/\b1[3-9]\d{9}\b/g,'<redacted>').replace(/\b\d{17}[\dXx]\b/g,'<redacted>');return text.slice(0,200);};
  const visible=(el)=>{try{const s=getComputedStyle(el),r=el.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&Number(s.opacity)!==0&&r.width>0&&r.height>0;}catch(_){return false;}};
  const record=(el,source)=>{
    if(!el||el.nodeType!==1||!visible(el))return;
    const role=el.getAttribute('role')||'';
    const live=el.getAttribute('aria-live')||'';
    const semantic=/^(alert|status)$/.test(role)||!!live;
    const fixed=(()=>{try{return getComputedStyle(el).position==='fixed';}catch(_){return false;}})();
    if(!semantic&&!fixed)return;
    const text=compact(el.innerText||el.textContent||'');
    if(!text)return;
    const item={text,role,live:live||null,source};
    const value=mode==='proto'?text:item;
    if(!window[key].some(x=>(typeof x==='string'?x:x.text)===text&&(typeof x==='string'||x.role===role)))window[key].push(value);
    if(window[key].length>30)window[key].splice(0,window[key].length-30);
  };
  const scan=(root)=>{
    if(!root||root.nodeType!==1)return;
    if(root.matches('[role=alert],[role=status],[aria-live]'))record(root,'aria-live');
    try{root.querySelectorAll('[role=alert],[role=status],[aria-live]').forEach(el=>record(el,'aria-live'));}catch(_){}
    // Geometry-only fallback is deliberately weak: only newly inserted short-lived fixed candidates.
    record(root,'fixed-geometry');
  };
  const observer=new MutationObserver(records=>records.forEach(m=>{
    if(m.type==='attributes'){scan(m.target);return;}
    m.addedNodes.forEach(scan);
  }));
  const root=document.body||document.documentElement;
  if(root)observer.observe(root,{childList:true,subtree:true,attributes:true,attributeFilter:['role','aria-live','aria-label']});
  window[observerKey]=observer;window[versionKey]=2;
  scan(root);
  return 'installed';
}
"""


def install_shared_toast_observer(page, channel="proto"):
    return page.evaluate(SHARED_TOAST_OBSERVER_JS, channel)


def drain_shared_toasts(page, channel="proto"):
    key = "__e2eToastLog" if channel == "test" else "__protoToastLog"
    return page.evaluate("key => { const out=(window[key]||[]).slice(0,30); window[key]=[]; return out; }", key) or []


def observe_element(page, selector, sample_limit=5):
    """Return a bounded, read-only semantic/geometry observation for one selector."""
    return page.evaluate(OBSERVE_ELEMENT_JS, selector, sample_limit)
