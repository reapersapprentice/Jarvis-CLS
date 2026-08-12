"""Live control dashboard served by the bridge.

A professional, multi-panel web console for the running assistant:
- Overview: live system + assistant status.
- Console: everything said to Jarvis and everything he does (conversation feed +
  event activity log), plus a command box to drive him.
- Skills: the full catalog of every skill with detailed descriptions, parameters,
  examples, and a run form.
- Options: interactive settings (permission toggles, voice, retrieval, model tiers).
- Captures / Views: on-the-go captures and on-demand screen capture.
- Telemetry: LLM call metrics.

`GET /dashboard` (page) and `GET /dashboard/data` (operational JSON) are open on
the loopback bridge and expose no secrets. All control + content endpoints are
loopback-gated: when the bridge is bound to 127.0.0.1 (default) every client is
local by construction; when bound to 0.0.0.0 they require a loopback client, so a
phone on the LAN must use the token-gated /v1/* API instead.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(tags=["dashboard"])

_STARTED = time.time()

# --- live activity recorder (subscribes to the real event bus) ---
_ACTIVITY: deque[dict[str, Any]] = deque(maxlen=600)
_ACT_LOCK = threading.Lock()
_installed = False

_EVENTS = [
    "transcript", "tool_call", "ambient_trigger", "health_alert", "state_change",
    "scheduler", "task_progress", "task_complete", "barge_in", "wake_word",
    "device_event", "protocol_step",
]


def _short(v: Any, n: int = 240) -> str:
    s = v if isinstance(v, str) else repr(v)
    return s if len(s) <= n else s[:n] + "…"


def _summarize(event: str, data: Any) -> tuple[str, str]:
    d = data if isinstance(data, dict) else {}
    if event == "tool_call":
        return (f"tool · {d.get('tool', '?')} ({round(d.get('duration_ms') or 0)}ms)",
                _short({"args": d.get("args"), "result": d.get("result")}))
    if event == "transcript":
        return (f"heard · {_short(d.get('final') or d.get('partial') or '', 120)}",
                f"confidence {d.get('confidence')}")
    if event == "ambient_trigger":
        return (f"ambient · {d.get('trigger_type', '?')}", _short(d.get("message")))
    if event == "health_alert":
        return (f"health · {d.get('subsystem', '?')} {d.get('transition', '')}",
                f"{d.get('severity', '')}: {_short(d.get('message'))}")
    if event == "state_change":
        return (f"state · {_short(data, 80)}", "")
    return (f"{event}", _short(data))


def _record(event: str, data: Any) -> None:
    try:
        label, detail = _summarize(event, data)
        with _ACT_LOCK:
            _ACTIVITY.append({"ts": time.time(), "event": event, "label": label, "detail": detail})
    except Exception:
        pass


def install_activity_recorder() -> None:
    """Idempotently subscribe the recorder to the event bus (call once at boot)."""
    global _installed
    if _installed:
        return
    try:
        from app import event_bus as eb
        for ev in _EVENTS:
            eb.subscribe(ev, _record)
        _installed = True
    except Exception:
        pass


# --- loopback gate ---
_LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}


def require_localhost(request: Request) -> None:
    """Gate control/content endpoints to local callers only.

    Two checks:
    1. Origin allowlist — reject any request carrying a non-loopback `Origin`
       header. This blocks cross-origin drive-by control from a web page or a
       browser extension (whose fetches send their own Origin) independent of the
       CORS response headers, which are advisory to the browser, not a server
       authorization gate. Same-origin dashboard fetches send Origin
       http://127.0.0.1:8765 (allowed); curl/tests send none (allowed).
    2. Loopback client — when bound to 0.0.0.0, require a loopback client so LAN
       callers can't drive the console (no-op on the default 127.0.0.1 bind,
       where the socket already guarantees loopback)."""
    origin = request.headers.get("origin")
    if origin:
        from urllib.parse import urlparse
        if (urlparse(origin).hostname or "") not in ("127.0.0.1", "localhost", "::1"):
            raise HTTPException(status_code=403, detail="forbidden_origin")
    try:
        from app.config import Config
        if Config.bridge_host() in ("127.0.0.1", "localhost", "::1"):
            return
    except Exception:
        pass
    host = request.client.host if request.client else ""
    if host not in _LOCAL:
        raise HTTPException(status_code=403, detail="localhost_only")


_TOGGLE_HELP = {
    "network_tools": "Allow skills that reach the network: web fetch, weather, news, wireless discovery.",
    "system_tools": "Allow skills that control the machine: app/process control, volume.",
    "file_write_tools": "Allow skills that write files: notes, exports, research workspace, calendar files.",
    "push_to_talk": "Require the hotkey to speak instead of always-on listening.",
    "communications_enabled": "Allow drafting and sending email / comms.",
}


# --- operational snapshot (open) ---
def _collect() -> dict[str, Any]:
    data: dict[str, Any] = {"uptime_s": int(time.time() - _STARTED)}
    try:
        from app.bridge.api import BridgeState
        data["bridge_running"] = bool(getattr(BridgeState, "running", False))
    except Exception:
        data["bridge_running"] = None
    try:
        from app.skills.registry import _skills
        data["skills"] = len(_skills)
    except Exception:
        data["skills"] = None
    try:
        from app.world_state import world_state_snapshot
        data["world_state"] = world_state_snapshot()
    except Exception:
        data["world_state"] = {}
    try:
        from app.audio.voices.registry import active_profile
        p = active_profile()
        data["active_voice"] = getattr(p, "name", None) if p else None
    except Exception:
        data["active_voice"] = None
    try:
        from app.llm import telemetry
        data["llm"] = telemetry.summary()
    except Exception:
        data["llm"] = {}
    try:
        from app.memory.sqlite_store import _get_conn
        data["captures"] = _get_conn().execute("SELECT COUNT(*) FROM captures").fetchone()[0]
    except Exception:
        data["captures"] = None
    try:
        import os
        data["backends"] = {
            "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")),
            "openai_compat": bool(os.environ.get("OPENAI_COMPAT_BASE_URL")),
            "ollama": os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
            "llama_cpp": bool(os.environ.get("LLAMA_CPP_MODEL_PATH")),
        }
    except Exception:
        data["backends"] = {}
    return data


@router.get("/dashboard/data")
def dashboard_data() -> dict[str, Any]:
    return _collect()


# --- control + content (loopback-gated) ---
@router.get("/dashboard/conversation")
def dashboard_conversation(limit: int = 40, _l: None = Depends(require_localhost)) -> dict[str, Any]:
    try:
        from app.memory.sqlite_store import get_recent_utterances
        rows = get_recent_utterances(min(200, max(1, limit)))
    except Exception:
        rows = []
    return {"messages": rows}


@router.get("/dashboard/activity")
def dashboard_activity(limit: int = 100, _l: None = Depends(require_localhost)) -> dict[str, Any]:
    with _ACT_LOCK:
        items = list(_ACTIVITY)[-min(400, max(1, limit)):]
    return {"events": list(reversed(items))}


@router.get("/dashboard/skills")
def dashboard_skills(_l: None = Depends(require_localhost)) -> dict[str, Any]:
    try:
        from app.skills import get_tool_specs
        return {"skills": get_tool_specs()}
    except Exception:
        return {"skills": []}


class AskReq(BaseModel):
    text: str = Field(max_length=8000)


@router.post("/dashboard/ask")
def dashboard_ask(body: AskReq, _l: None = Depends(require_localhost)) -> dict[str, Any]:
    from app.pipeline import respond_sync
    try:
        return {"reply": respond_sync(body.text)}
    except Exception as e:  # never 500 the console on a brain/adapter error
        return {"reply": f"[error: {str(e)[:200]}]"}


class InvokeReq(BaseModel):
    name: str = Field(max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)
    confirm: bool = False


@router.post("/dashboard/invoke")
def dashboard_invoke(body: InvokeReq, _l: None = Depends(require_localhost)) -> dict[str, Any]:
    from app.skills import dispatch
    try:
        return {"ok": True, "result": dispatch(body.name, body.args, approved_by_user=body.confirm)}
    except Exception as e:
        return {"ok": False, "error": str(e)[:400]}


@router.get("/dashboard/options")
def dashboard_options(_l: None = Depends(require_localhost)) -> dict[str, Any]:
    import app.settings_service as s
    try:
        raw = list(s.list_voice_profiles())
    except Exception:
        raw = []
    profiles = [p.get("name") if isinstance(p, dict) else getattr(p, "name", str(p)) for p in raw]
    return {"snapshot": s.snapshot(), "voice_profiles": profiles, "toggle_help": _TOGGLE_HELP}


class OptReq(BaseModel):
    toggle: str | None = Field(default=None, max_length=64)
    value: bool | None = None
    active_voice: str | None = Field(default=None, max_length=64)
    owner_phone: str | None = Field(default=None, max_length=32)


@router.post("/dashboard/options")
def dashboard_options_set(body: OptReq, _l: None = Depends(require_localhost)) -> dict[str, Any]:
    import app.settings_service as s
    try:
        if body.toggle is not None and body.value is not None:
            s.set_toggle(body.toggle, body.value)
        if body.active_voice:  # non-empty selects a profile; "" is a no-op (default)
            s.set_active_voice(body.active_voice)
        if body.owner_phone is not None:
            s.set_owner_phone(body.owner_phone)
        return {"ok": True, "snapshot": s.snapshot()}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300], "snapshot": s.snapshot()}


@router.get("/dashboard/captures")
def dashboard_captures(limit: int = 30, _l: None = Depends(require_localhost)) -> dict[str, Any]:
    try:
        from app.bridge.ingest import store
        rows = store.list_captures(None, None, min(100, max(1, limit)))
    except Exception:
        rows = []
    out = [{
        "id": r["id"], "type": r["type"], "ts": r["ts"], "status": r["status"],
        "mime": r.get("mime"), "text": r.get("text"), "transcript": r.get("transcript"),
        "has_blob": bool(r.get("blob_path")), "geo_lat": r.get("geo_lat"), "geo_lon": r.get("geo_lon"),
    } for r in rows]
    return {"captures": out}


@router.get("/dashboard/capture/{capture_id}/blob")
def dashboard_capture_blob(capture_id: str, _l: None = Depends(require_localhost)) -> FileResponse:
    from app.bridge.ingest import store
    row = store.get_capture(capture_id)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    p = store.resolve_blob_path(capture_id)
    if p is None:
        raise HTTPException(status_code=404, detail="no_blob")
    return FileResponse(str(p), media_type=row.get("mime") or "application/octet-stream")


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_page() -> HTMLResponse:
    # no-store so a browser never serves a stale console after an update
    return HTMLResponse(_PAGE, headers={"Cache-Control": "no-store"})


_PAGE = r"""<!doctype html>
<html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JARVIS CLS · Console</title>
<style>
  :root[data-theme="light"]{--bg:#f4f6fb;--panel:#ffffff;--panel2:#f7f9fc;--edge:#e2e8f2;
    --txt:#1a2233;--dim:#64748b;--accent:#2563eb;--accent-strong:#1d4ed8;--accent2:#0ea5e9;--ok:#16a34a;--warn:#d97706;--bad:#dc2626;
    --shadow:0 1px 3px rgba(20,30,60,.07),0 8px 24px rgba(20,30,60,.05);--chip:#eef2fb}
  :root[data-theme="dark"]{--bg:#0a0e14;--panel:#111823;--panel2:#0e141d;--edge:#1e2a3a;
    --txt:#dce6f2;--dim:#8298b3;--accent:#38bdf8;--accent-strong:#1d4ed8;--accent2:#22d3ee;--ok:#34d399;--warn:#fbbf24;--bad:#f87171;
    --shadow:0 1px 2px rgba(0,0,0,.4);--chip:#16202e}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--txt);
    font:14px/1.55 -apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
  a{color:var(--accent);text-decoration:none}
  .app{display:grid;grid-template-columns:236px 1fr;min-height:100vh}
  /* sidebar */
  aside{background:var(--panel);border-right:1px solid var(--edge);padding:18px 14px;position:sticky;top:0;height:100vh;overflow:auto}
  .brand{display:flex;align-items:center;gap:10px;font-weight:800;font-size:17px;padding:6px 8px 16px;letter-spacing:.3px}
  .brand b{color:var(--accent)} .brand .dot{width:9px;height:9px;border-radius:50%;background:var(--ok);box-shadow:0 0 10px var(--ok)}
  nav button{display:flex;flex-direction:column;gap:2px;width:100%;text-align:left;background:transparent;border:0;
    color:var(--txt);padding:10px 12px;border-radius:10px;cursor:pointer;margin-bottom:4px;font:inherit}
  nav button .t{font-weight:600} nav button .d{font-size:11px;color:var(--dim)}
  nav button:hover{background:var(--panel2)} nav button.active{background:var(--chip);box-shadow:inset 0 0 0 1px var(--edge)}
  nav button.active .t{color:var(--accent)}
  /* main */
  main{padding:0 0 40px}
  .top{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:14px;padding:14px 26px;
    background:color-mix(in srgb,var(--bg) 82%,transparent);backdrop-filter:blur(8px);border-bottom:1px solid var(--edge)}
  .top h1{font-size:16px;margin:0;font-weight:700} .top .sub{color:var(--dim);font-size:12px}
  .spacer{margin-left:auto}
  .btn{background:var(--accent-strong);color:#fff;border:0;border-radius:9px;padding:8px 14px;font:inherit;font-weight:600;cursor:pointer}
  .btn:disabled{opacity:.55;cursor:default}
  .btn:hover{filter:brightness(1.06)} .btn.ghost{background:var(--panel);color:var(--txt);border:1px solid var(--edge)}
  .btn.sm{padding:5px 10px;font-size:12px;border-radius:8px}
  .wrap{padding:22px 26px;max-width:1220px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}
  .card{background:var(--panel);border:1px solid var(--edge);border-radius:14px;padding:18px 20px;box-shadow:var(--shadow)}
  .card h2{margin:0 0 12px;font-size:11px;text-transform:uppercase;letter-spacing:1.4px;color:var(--dim)}
  .row{display:flex;justify-content:space-between;gap:10px;padding:7px 0;border-bottom:1px dashed var(--edge)}
  .row:last-child{border-bottom:0} .row .k{color:var(--dim)} .row .v{font-weight:600;text-align:right}
  .metrics{display:flex;gap:20px;flex-wrap:wrap}.metric{flex:1;min-width:84px}.metric .l{color:var(--dim);font-size:11px;text-transform:uppercase;letter-spacing:1px}.metric .big{font-size:28px;font-weight:800}
  .pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700}
  .pill.on{background:color-mix(in srgb,var(--ok) 18%,transparent);color:var(--ok)}
  .pill.off{background:color-mix(in srgb,var(--dim) 18%,transparent);color:var(--dim)}
  .tier{font-size:10px;font-weight:700;padding:2px 8px;border-radius:6px;text-transform:uppercase;letter-spacing:.6px}
  .tier.read_only{background:color-mix(in srgb,var(--ok) 16%,transparent);color:var(--ok)}
  .tier.network,.tier.writes_files,.tier.file_write{background:color-mix(in srgb,var(--warn) 18%,transparent);color:var(--warn)}
  .tier.system_control,.tier.communications,.tier.system{background:color-mix(in srgb,var(--bad) 16%,transparent);color:var(--bad)}
  .hidden{display:none}
  input,select,textarea{background:var(--panel2);border:1px solid var(--edge);border-radius:8px;color:var(--txt);padding:8px 10px;font:inherit;width:100%}
  label{font-size:12px;color:var(--dim);display:block;margin:8px 0 3px}
  /* console */
  .console{display:grid;grid-template-columns:1fr 1fr;gap:16px}
  @media(max-width:900px){.console{grid-template-columns:1fr}.app{grid-template-columns:1fr}aside{position:static;height:auto}}
  .feed{height:52vh;overflow:auto;display:flex;flex-direction:column;gap:8px;padding-right:6px}
  .msg{padding:9px 12px;border-radius:12px;max-width:92%}
  .msg.user{align-self:flex-end;background:var(--accent-strong);color:#fff;border-bottom-right-radius:3px}
  .msg.assistant{align-self:flex-start;background:var(--panel2);border:1px solid var(--edge);border-bottom-left-radius:3px}
  .msg .who{font-size:10px;opacity:.7;text-transform:uppercase;letter-spacing:.6px;margin-bottom:2px}
  .ev{padding:7px 10px;border-left:3px solid var(--accent2);background:var(--panel2);border-radius:0 8px 8px 0}
  .ev .lab{font-weight:600;font-size:13px} .ev .det{color:var(--dim);font-size:12px;word-break:break-word}
  .ev .tm{color:var(--dim);font-size:10px;float:right}
  .composer{display:flex;gap:8px;margin-top:12px}
  .skill{background:var(--panel);border:1px solid var(--edge);border-radius:12px;padding:14px 16px;box-shadow:var(--shadow)}
  .skill .h{display:flex;align-items:center;gap:8px;justify-content:space-between}
  .skill .nm{font-weight:700} .skill .desc{color:var(--dim);font-size:13px;margin:6px 0}
  .skill .ex{font-size:12px;color:var(--dim);font-style:italic}
  .kv{font-size:12px;color:var(--dim);margin-top:6px}
  .muted{color:var(--dim)} .mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;white-space:pre-wrap;word-break:break-word}
  .toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
  .switch{position:relative;display:inline-block;width:42px;height:24px}
  .switch input{opacity:0;width:0;height:0}
  .slider{position:absolute;inset:0;background:var(--edge);border-radius:999px;transition:.2s;cursor:pointer}
  .slider:before{content:"";position:absolute;height:18px;width:18px;left:3px;top:3px;background:#fff;border-radius:50%;transition:.2s}
  .switch input:checked+.slider{background:var(--accent)} .switch input:checked+.slider:before{transform:translateX(18px)}
  .capgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:14px}
  .cap{background:var(--panel);border:1px solid var(--edge);border-radius:12px;overflow:hidden;box-shadow:var(--shadow)}
  .cap img{width:100%;height:130px;object-fit:cover;display:block;background:var(--panel2)}
  .cap .b{padding:10px 12px} .cap .ty{font-size:10px;text-transform:uppercase;letter-spacing:.6px;color:var(--accent)}
  .result{margin-top:10px;background:var(--panel2);border:1px solid var(--edge);border-radius:8px;padding:10px}
  .hint{font-size:11px;color:var(--dim);margin-top:3px}
</style></head>
<body>
<div class="app">
  <aside>
    <div class="brand"><span class="dot"></span>JARVIS <b>CLS</b></div>
    <nav id="nav"></nav>
  </aside>
  <main>
    <div class="top">
      <div><h1 id="ptitle">Overview</h1><div class="sub" id="psub"></div></div>
      <div class="spacer"></div>
      <span class="sub" id="clock"></span>
      <button class="btn ghost sm" id="theme" title="Switch between the light and dark visual theme. Your choice is remembered.">Theme</button>
    </div>
    <div class="wrap" id="view"></div>
  </main>
</div>
<script>
const $=s=>document.querySelector(s);
const api=async(p,o)=>{const r=await fetch(p,Object.assign({cache:'no-store'},o||{}));return r.json();};
const esc=s=>(s==null?'':String(s)).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtT=ts=>{try{return new Date(ts*1000).toLocaleTimeString();}catch(e){return '';}};
const pill=(on,l)=>`<span class="pill ${on?'on':'off'}">${l}</span>`;

const NAV=[
 {id:'overview',t:'Overview',d:'Live system + assistant status'},
 {id:'console',t:'Console',d:'Everything said & done; send commands'},
 {id:'skills',t:'Skills',d:'All 43 skills — details & run'},
 {id:'options',t:'Options',d:'Permissions, voice, retrieval'},
 {id:'captures',t:'Captures',d:'On-the-go notes/photos/audio'},
 {id:'views',t:'Views',d:'Capture & read the screen'},
 {id:'telemetry',t:'Telemetry',d:'LLM call metrics'},
];
let cur='overview', poll=null, gen=0;

function buildNav(){
 $('#nav').innerHTML=NAV.map(n=>`<button data-id="${n.id}" title="${esc(n.d)}">
   <span class="t">${n.t}</span><span class="d">${esc(n.d)}</span></button>`).join('');
 $('#nav').querySelectorAll('button').forEach(b=>b.onclick=()=>{location.hash=b.dataset.id;});
}
function go(id){
 if(!NAV.find(x=>x.id===id))id='overview';
 cur=id; gen++;  // invalidate any in-flight async render / poller from the prior panel
 $('#nav').querySelectorAll('button').forEach(b=>b.classList.toggle('active',b.dataset.id===id));
 const n=NAV.find(x=>x.id===id); $('#ptitle').textContent=n.t; $('#psub').textContent=n.d;
 if(poll){clearInterval(poll);poll=null;}
 $('#view').innerHTML='<div class="muted" style="padding:24px">Loading…</div>';
 ({overview:renderOverview,console:renderConsole,skills:renderSkills,options:renderOptions,
   captures:renderCaptures,views:renderViews,telemetry:renderTelemetry}[id]||renderOverview)();
}

// ---------- Overview ----------
async function renderOverview(){
 const g=gen;
 const d=await api('/dashboard/data'); if(g!==gen)return; const w=d.world_state||{};
 $('#view').innerHTML=`<div class="grid">
  <div class="card"><h2>System</h2><div class="metrics">
    ${['cpu','ram','disk','battery'].map(k=>`<div class="metric"><div class="l">${k}</div><div class="big">${esc(w[k]??'–')}</div></div>`).join('')}
  </div></div>
  <div class="card"><h2>Assistant</h2>
    <div class="row"><span class="k">Bridge</span><span class="v">${pill(d.bridge_running,d.bridge_running?'running':'down')}</span></div>
    <div class="row"><span class="k">Skills registered</span><span class="v">${esc(d.skills)}</span></div>
    <div class="row"><span class="k">Active voice</span><span class="v">${esc(d.active_voice||'default')}</span></div>
    <div class="row"><span class="k">State</span><span class="v">${esc(w.app_state||'–')}</span></div>
    <div class="row"><span class="k">Focus mode</span><span class="v">${pill(w.focus_mode,w.focus_mode?'on':'off')}</span></div>
    <div class="row"><span class="k">Uptime</span><span class="v">${Math.floor((d.uptime_s||0)/60)}m ${(d.uptime_s||0)%60}s</span></div>
  </div>
  <div class="card"><h2>Activity</h2>
    <div class="row"><span class="k">Pending reminders</span><span class="v">${esc(w.pending_reminders??'–')}</span></div>
    <div class="row"><span class="k">Background tasks</span><span class="v">${esc(w.background_tasks??'–')}</span></div>
    <div class="row"><span class="k">Connected devices</span><span class="v">${esc(w.connected_devices??'–')}</span></div>
    <div class="row"><span class="k">Captures stored</span><span class="v">${esc(d.captures??'–')}</span></div>
  </div>
  <div class="card"><h2>Model backends</h2>
    <div class="row"><span class="k">Anthropic</span><span class="v">${pill(d.backends?.anthropic,d.backends?.anthropic?'configured':'off')}</span></div>
    <div class="row"><span class="k">OpenAI-compatible</span><span class="v">${pill(d.backends?.openai_compat,d.backends?.openai_compat?'configured':'off')}</span></div>
    <div class="row"><span class="k">Ollama</span><span class="v muted">${esc(d.backends?.ollama||'')}</span></div>
    <div class="row"><span class="k">llama.cpp</span><span class="v">${pill(d.backends?.llama_cpp,d.backends?.llama_cpp?'configured':'off')}</span></div>
  </div></div>`;
 if(!poll)poll=setInterval(renderOverview,3000);  // arm once; do not multiply on each tick
}

// ---------- Console ----------
async function renderConsole(){
 $('#view').innerHTML=`
  <div class="console">
   <div class="card"><h2>Conversation — what is said to Jarvis & his replies</h2><div class="feed" id="conv"></div></div>
   <div class="card"><h2>Activity — what he is doing & what is being done</h2><div class="feed" id="acts"></div></div>
  </div>
  <div class="composer">
   <input id="cmd" placeholder="Type a command or question and press Enter — runs the full brain (planner, tools, memory)…" title="Sends your text to the running assistant via POST /dashboard/ask. It executes exactly like a spoken command: tools run, memory updates, and the reply appears here.">
   <button class="btn" id="send" title="Send the command to Jarvis and show the reply in the conversation feed.">Send</button>
  </div>
  <div class="hint">Commands run locally through the same planner/router/tools pipeline as speech. Every action lands on this machine.</div>`;
 const send=async()=>{const t=$('#cmd').value.trim(); if(!t)return; $('#cmd').value='';
   const conv=$('#conv'); if(conv){conv.insertAdjacentHTML('beforeend',
     `<div class="msg user"><div class="who">you · now</div>${esc(t)}</div>`+
     `<div class="msg assistant" id="pending"><div class="who">jarvis</div><span class="muted">thinking…</span></div>`);
     conv.scrollTop=conv.scrollHeight;}
   $('#cmd').disabled=true; $('#send').disabled=true;
   try{await api('/dashboard/ask',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({text:t})});}
   catch(e){const p=$('#pending'); if(p)p.innerHTML='<div class="who">jarvis</div><span style="color:var(--bad)">request failed</span>';}
   $('#cmd').disabled=false; $('#send').disabled=false; $('#cmd').focus(); refreshConsole();};
 $('#send').onclick=send; $('#cmd').addEventListener('keydown',e=>{if(e.key==='Enter')send();});
 refreshConsole(); if(!poll)poll=setInterval(refreshConsole,2500);
}
async function refreshConsole(){
 try{
  const c=await api('/dashboard/conversation?limit=40'); const conv=$('#conv'); if(conv){
   conv.innerHTML=(c.messages||[]).map(m=>`<div class="msg ${m.role==='user'?'user':'assistant'}">
     <div class="who">${esc(m.role)} · ${fmtT(m.ts)}</div>${esc(m.text)}</div>`).join('')
     ||'<div class="muted">No conversation yet. Send a command below.</div>';
   conv.scrollTop=conv.scrollHeight;}
  const a=await api('/dashboard/activity?limit=100'); const acts=$('#acts'); if(acts){
   acts.innerHTML=(a.events||[]).map(e=>`<div class="ev"><span class="tm">${fmtT(e.ts)}</span>
     <div class="lab">${esc(e.label)}</div>${e.detail?`<div class="det">${esc(e.detail)}</div>`:''}</div>`).join('')
     ||'<div class="muted">No activity recorded yet.</div>';}
 }catch(e){}
}

// ---------- Skills ----------
let SK=[];
async function renderSkills(){
 const g=gen;
 const d=await api('/dashboard/skills'); if(g!==gen)return; SK=d.skills||[];
 const cats=[...new Set(SK.map(s=>s.category||'other'))].sort();
 $('#view').innerHTML=`<div class="toolbar">
   <input id="sksearch" placeholder="Search ${SK.length} skills by name or description…" style="max-width:340px" title="Filter the skill catalog.">
   <select id="skcat" style="max-width:200px" title="Filter by capability category."><option value="">All categories</option>${cats.map(c=>`<option>${esc(c)}</option>`).join('')}</select>
   <span class="muted" id="skcount"></span></div>
   <div class="grid" id="sklist"></div>`;
 $('#sksearch').oninput=drawSkills; $('#skcat').onchange=drawSkills; drawSkills();
}
function drawSkills(){
 const q=($('#sksearch').value||'').toLowerCase(), cat=$('#skcat').value;
 const items=SK.filter(s=>(!cat||s.category===cat)&&(!q||(s.name+ ' '+s.description).toLowerCase().includes(q)));
 $('#skcount').textContent=`${items.length} shown`;
 $('#sklist').innerHTML=items.map(s=>{
  const tier=(s.risk_tier||'read_only').replace(/[^a-z_]/g,'');
  const args=s.args_schema||{}; const keys=Object.keys(args);
  return `<div class="skill">
   <div class="h"><span class="nm">${esc(s.name)}</span><span class="tier ${tier}">${esc(tier.replace('_',' '))}</span></div>
   <div class="desc">${esc(s.description||'')}</div>
   ${(s.examples||[]).length?`<div class="ex">e.g. ${esc((s.examples||[]).slice(0,3).join('  ·  '))}</div>`:''}
   ${keys.length?`<div class="kv"><b>Parameters:</b> ${keys.map(k=>`<code>${esc(k)}</code> — ${esc(args[k])}`).join('; ')}</div>`:'<div class="kv muted">No parameters.</div>'}
   <div style="margin-top:10px"><button class="btn ghost sm" data-run="${esc(s.name)}" title="Open a form to run ${esc(s.name)} directly. Elevated skills require the confirm checkbox.">Run…</button></div>
   <div class="runbox hidden" data-box="${esc(s.name)}"></div>
  </div>`;}).join('')||'<div class="muted">No skills match.</div>';
 $('#sklist').querySelectorAll('[data-run]').forEach(b=>b.onclick=()=>toggleRun(b.dataset.run));
}
function toggleRun(name){
 const s=SK.find(x=>x.name===name); const box=document.querySelector(`[data-box="${CSS.escape(name)}"]`);
 if(!box.classList.contains('hidden')){box.classList.add('hidden');return;}
 const args=s.args_schema||{}; const keys=Object.keys(args);
 box.innerHTML=`${keys.map(k=>`<label>${esc(k)} <span class="muted">— ${esc(args[k])}</span></label><input data-a="${esc(k)}">`).join('')}
   <label style="display:flex;align-items:center;gap:8px;margin-top:8px"><input type="checkbox" data-confirm style="width:auto" title="Required for elevated skills (network/system/file/communications). Confirms you authorize this action.">I authorize this action (needed for elevated skills)</label>
   <div style="margin-top:8px"><button class="btn sm" data-exec title="Execute the skill with the parameters above via POST /dashboard/invoke.">Execute</button></div>
   <div class="result hidden" data-res></div>`;
 box.classList.remove('hidden');
 box.querySelector('[data-exec]').onclick=async()=>{
  const a={}; box.querySelectorAll('[data-a]').forEach(i=>{if(i.value!=='')a[i.dataset.a]=i.value;});
  const confirm=box.querySelector('[data-confirm]').checked;
  const res=box.querySelector('[data-res]'); res.classList.remove('hidden'); res.textContent='Running…';
  const r=await api('/dashboard/invoke',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({name,args:a,confirm})}).catch(e=>({ok:false,error:String(e)}));
  res.innerHTML=`<div class="mono">${esc(JSON.stringify(r.ok?r.result:{error:r.error},null,2))}</div>`;};
}

// ---------- Options ----------
async function renderOptions(){
 const g=gen;
 const o=await api('/dashboard/options'); if(g!==gen)return; const s=o.snapshot||{}; const tg=s.toggles||{}; const help=o.toggle_help||{};
 $('#view').innerHTML=`
  <div class="grid">
   <div class="card"><h2>Permission toggles</h2>
     ${Object.keys(tg).map(k=>`<div class="row"><span class="k"><b>${esc(k)}</b><div class="hint">${esc(help[k]||'')}</div></span>
       <span class="v"><label class="switch"><input type="checkbox" data-tg="${esc(k)}" ${tg[k]?'checked':''}><span class="slider"></span></label></span></div>`).join('')}
   </div>
   <div class="card"><h2>Voice</h2>
     <label>Active voice profile <span class="muted">— the voice Jarvis speaks with; switch any time.</span></label>
     <select id="voice">${['(default)'].concat(o.voice_profiles||[]).map(v=>`<option ${((s.active_voice||'(default)')===v)?'selected':''}>${esc(v)}</option>`).join('')}</select>
     <button class="btn sm" id="setvoice" style="margin-top:10px" title="Apply the selected voice profile via POST /dashboard/options.">Set voice</button>
     <div class="hint">Cloning a real person's voice is refused unless consent is recorded.</div>
   </div>
   <div class="card"><h2>Owner profile</h2>
     <div class="row"><span class="k">Phone number</span><span class="v">${esc(s.owner_phone_display||'not set')}</span></div>
     <label>Update phone <span class="muted">— stored locally as your contact identity.</span></label>
     <input id="ownerphone" value="${esc(s.owner_phone||'')}" placeholder="e.g. 848-283-9245">
     <button class="btn sm" id="setphone" style="margin-top:10px" title="Save your phone number to ~/.jarvis/config.json via POST /dashboard/options.">Save phone</button>
     <div class="hint">Identity/contact field only. The program stores and shows your number; it does not send texts or place calls (no telephony backend).</div>
   </div>
   <div class="card"><h2>Model tiers</h2>
     <div class="row"><span class="k">Strong</span><span class="v">${esc(s.model_tiers?.strong||'–')}</span></div>
     <div class="row"><span class="k">Fast</span><span class="v">${esc(s.model_tiers?.fast||'–')}</span></div>
     <div class="hint">Set via ANTHROPIC_MODEL_STRONG / _FAST in your environment.</div>
   </div>
   <div class="card"><h2>Retrieval</h2>
     <div class="row"><span class="k">Hybrid (BM25 + vector)</span><span class="v">${pill(s.retrieval?.hybrid_retrieval,s.retrieval?.hybrid_retrieval?'on':'off')}</span></div>
     <div class="row"><span class="k">Cross-encoder rerank</span><span class="v">${pill(s.retrieval?.rerank,s.retrieval?.rerank?'on':'off')}</span></div>
     <div class="row"><span class="k">Embeddings</span><span class="v muted">${esc(s.retrieval?.embeddings_model||'')}</span></div>
     <div class="hint">Toggle via JARVIS_HYBRID_RETRIEVAL / JARVIS_RERANK in your environment.</div>
   </div>
  </div>`;
 $('#view').querySelectorAll('[data-tg]').forEach(cb=>cb.onchange=async()=>{
   cb.disabled=true;
   const r=await api('/dashboard/options',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({toggle:cb.dataset.tg,value:cb.checked})}).catch(()=>null);
   const tg=r&&r.snapshot&&r.snapshot.toggles; if(tg&&(cb.dataset.tg in tg))cb.checked=!!tg[cb.dataset.tg];  // reconcile to server truth
   cb.disabled=false;});
 $('#setvoice').onclick=async()=>{let v=$('#voice').value; if(v==='(default)')v='';
   await api('/dashboard/options',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({active_voice:v})}).catch(()=>{}); renderOptions();};
 $('#setphone').onclick=async()=>{
   await api('/dashboard/options',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({owner_phone:$('#ownerphone').value})}).catch(()=>{}); renderOptions();};
}

// ---------- Captures ----------
async function renderCaptures(){
 const g=gen;
 const d=await api('/dashboard/captures?limit=40'); if(g!==gen)return; const caps=d.captures||[];
 $('#view').innerHTML=`<div class="toolbar"><span class="muted">${caps.length} captures · photos, notes, audio, and locations sent from your devices.</span></div>
   <div class="capgrid">${caps.map(c=>`<div class="cap">
     ${c.type==='photo'&&c.has_blob?`<img src="/dashboard/capture/${esc(c.id)}/blob" alt="capture">`:''}
     <div class="b"><div class="ty">${esc(c.type)} · ${esc(c.status)}</div>
       <div class="muted" style="font-size:11px">${fmtT(c.ts)}</div>
       ${c.text?`<div style="margin-top:6px">${esc(c.text)}</div>`:''}
       ${c.transcript?`<div style="margin-top:6px" class="muted">“${esc(c.transcript)}”</div>`:''}
       ${(c.geo_lat!=null)?`<div class="hint">📍 ${esc(c.geo_lat)}, ${esc(c.geo_lon)}</div>`:''}
       ${c.has_blob?`<div style="margin-top:6px"><a href="/dashboard/capture/${esc(c.id)}/blob" target="_blank">open blob</a></div>`:''}
     </div></div>`).join('')||'<div class="muted">No captures yet. Send one from a device to POST /v1/capture/*.</div>'}</div>`;
}

// ---------- Views (screen) ----------
async function renderViews(){
 $('#view').innerHTML=`<div class="card"><h2>Screen — capture & read what's on the display</h2>
   <div class="toolbar">
     <button class="btn sm" data-act="describe" title="Capture the screen and have the vision model describe it.">Describe screen</button>
     <button class="btn ghost sm" data-act="ocr" title="Capture the screen and extract the text on it (OCR).">Read text (OCR)</button>
     <button class="btn ghost sm" data-act="capture" title="Capture the screen (stored as an image).">Capture</button>
   </div>
   <div class="hint">Requires opt-in vision (JARVIS_VISION_ENABLED). Runs the screen_capture skill via /dashboard/invoke.</div>
   <div class="result hidden" data-res></div></div>`;
 $('#view').querySelectorAll('[data-act]').forEach(b=>b.onclick=async()=>{
   const res=$('[data-res]'); res.classList.remove('hidden'); res.textContent='Working…';
   const r=await api('/dashboard/invoke',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({name:'screen_capture',args:{action:b.dataset.act},confirm:true})}).catch(e=>({ok:false,error:String(e)}));
   res.innerHTML=`<div class="mono">${esc(JSON.stringify(r.ok?r.result:{error:r.error},null,2))}</div>`;});
}

// ---------- Telemetry ----------
async function renderTelemetry(){
 const g=gen;
 const d=await api('/dashboard/data'); if(g!==gen)return; const llm=d.llm||{}; const keys=Object.keys(llm);
 $('#view').innerHTML=`<div class="card" style="max-width:640px"><h2>LLM telemetry</h2>
   ${keys.length?keys.map(k=>`<div class="row"><span class="k">${esc(k)}</span><span class="v">${esc(JSON.stringify(llm[k]))}</span></div>`).join(''):'<div class="muted">No LLM calls recorded yet.</div>'}
   <div class="hint" style="margin-top:10px">Per-call latency/token detail is written to ~/.jarvis/logs/llm_telemetry.jsonl</div></div>`;
 if(!poll)poll=setInterval(renderTelemetry,4000);
}

// ---------- theme + boot ----------
function applyTheme(t){document.documentElement.setAttribute('data-theme',t);localStorage.setItem('jarvis-theme',t);}
$('#theme').onclick=()=>applyTheme(document.documentElement.getAttribute('data-theme')==='light'?'dark':'light');
applyTheme(localStorage.getItem('jarvis-theme')||'light');
setInterval(()=>{$('#clock').textContent=new Date().toLocaleTimeString();},1000);
window.addEventListener('hashchange',()=>go((location.hash||'#overview').slice(1)));
buildNav(); go((location.hash||'#overview').slice(1));
</script>
</body></html>"""
