# -*- coding: utf-8 -*-
"""显式分支收尾：只关闭当前可见面板/浮层，不执行业务确认。"""
import json
from .state import load_pstate, save_pstate, connect, disconnect
from .scope import find_page_for_url, page_scope_status
from .js_tap import PANEL_JS, PANEL_PRE_JS

CLOSE_OVERLAY_JS = r"""
() => {
  const d=[...document.querySelectorAll('[role=dialog],[aria-modal=true],dialog,.el-dialog,.el-drawer')]
    .find(x=>x.getBoundingClientRect().width>100 && (x.innerText||'').trim());
  if(!d) return 'none';
  const b=[...d.querySelectorAll('button')].filter(x=>x.getBoundingClientRect().width>0)
    .find(x=>['取消','关闭','关 闭','Cancel','Close'].includes((x.innerText||'').trim()));
  if(b){b.click();return 'cancelled';}
  const x=[...d.querySelectorAll('button')].find(x=>!(x.innerText||'').trim() && x.getBoundingClientRect().width<=48);
  if(x){x.click();return 'x-closed';}
  return 'no-close-btn';
}
"""


def cmd_close_branch(args):
    st=load_pstate(args.session)
    p,browser,page,_,_,cdp_stop=connect(args.session,args.tab)
    try:
        pg=find_page_for_url(st.get('pages',[]),page.url,exact=True)
        if pg and page_scope_status(pg) not in ('included','jump_target'):
            print(f"ERROR: Page [{pg.get('name')}] is not included or a jump_target. Close action blocked.")
            return
        result={'page':pg.get('name') if pg else '', 'panel':None, 'overlay':None}
        if args.ref is not None:
            try:
                page.evaluate("r=>{const e=document.querySelector('[data-proto-id=p'+r+']');if(e)e.click();}",str(args.ref))
                page.wait_for_timeout(250)
            except Exception as exc:
                result['panel']=f'click-error:{exc}'
        if page.evaluate(PANEL_JS):
            page.keyboard.press('Escape')
            page.wait_for_timeout(200)
            result['panel']='escaped' if not page.evaluate(PANEL_JS) else 'close-failed'
        elif result['panel'] is None and args.ref is not None:
            result['panel']='toggled-closed'
        result['overlay']=page.evaluate(CLOSE_OVERLAY_JS)
        page.evaluate(PANEL_PRE_JS)
        if pg:
            last=next((e for e in reversed(st.get('events',[])) if e.get('page')==pg.get('name')),None)
            if last:
                last.setdefault('branch_cleanup',{})['manual_close']=result
                last['branch_cleanup']['scan_state_id']=last.get('state_id')
                last['branch_cleanup']['scan_success']=bool((st.get('states', {}).get(last.get('state_id')) or {}).get('status') == 'scanned')
            save_pstate(args.session,st)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:
        disconnect(p,browser,cdp_stop)
