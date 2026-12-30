import sys


def focus(page):
    page.bring_to_front()
    if sys.platform != "darwin":
        return
    # Foreground only the headed Chrome launched by this assistant.
    import subprocess

    from playwright.sync_api import Error

    try:
        session = page.context.browser.new_browser_cdp_session()
        try:
            processes = session.send("SystemInfo.getProcessInfo")["processInfo"]
            pid = next(
                int(item["id"]) for item in processes if item["type"] == "browser"
            )
        finally:
            session.detach()
        script = f"ObjC.import('AppKit');$.NSRunningApplication.runningApplicationWithProcessIdentifier({pid}).activateWithOptions(3)"
        subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (Error, StopIteration, OSError, subprocess.TimeoutExpired):
        return


def panel(ui, title, note, accept, fields=(), initial=None, remember=False):
    # Isolated offline context, no remote scripts or interpolation of user values.
    ui.set_content("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <title>AI 活动雷达 · 单场报名</title>
    <style>body{max-width:32rem;margin:0 auto;padding:1rem;font:16px/1.65 system-ui;color:#202038}
    p{white-space:pre-wrap;overflow-wrap:anywhere}label{display:block;margin:.25rem 0}
    input:not([type=checkbox]){display:block;width:95%;padding:.3rem;font:inherit}
    button{font:inherit;padding:.5rem 1rem;margin:.5rem .6rem 0 0;cursor:pointer}
    #ok{background:#613acc;color:white;border:0;border-radius:.4rem}</style>
    <h2></h2><p></p><main></main><button id="ok"></button><button id="cancel">取消</button></html>""")
    ui.evaluate(
        """({title,note,accept,fields,initial,remember})=>{
      window.choice=null;
      document.querySelector('h2').textContent=title;
      document.querySelector('p').textContent=note;
      const main=document.querySelector('main');
      for(const name of fields){
        const label=document.createElement('label'), input=document.createElement('input');
        label.textContent=name;input.name=name;input.autocomplete='off';input.value=initial[name]||'';
        label.append(input); main.append(label);
      }
      if(remember){
        const label=document.createElement('label'), c=document.createElement('input');
        c.type='checkbox';label.append(c,' 保存常用资料到系统钥匙串（跨境业务仅用于同类活动，活动问答不保存）');main.append(label);
      }
      const ok=document.querySelector('#ok');ok.textContent=accept;
      ok.onclick=()=>{ok.disabled=true;window.choice=true};
      document.querySelector('#cancel').onclick=()=>window.choice=false;
    }""",
        {
            "title": title,
            "note": note,
            "accept": accept,
            "fields": list(fields),
            "initial": initial or {},
            "remember": remember,
        },
    )
    print("本机窗口 ·", accept, flush=True)
    focus(ui)
    try:
        ui.wait_for_function("typeof window.choice==='boolean'", timeout=1200000)
    except Exception:  # noqa: BLE001 - closing a panel is cancellation, never confirmation
        return None
    if not ui.evaluate("window.choice"):
        return None
    return ui.evaluate(
        """()=>[Object.fromEntries([...document.querySelectorAll('input[name]')].map(e=>[e.name,e.value.trim()])),!!document.querySelector('input:checked')]"""
    )
