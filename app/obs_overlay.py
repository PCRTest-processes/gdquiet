from __future__ import annotations

import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any, Callable
from urllib.parse import unquote, urlparse


OVERLAY_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GD Quiet OBS Overlay</title>
<style>
/* A stream HUD, not an app window: the level, a big outlined %, a chunky bar with the
   mute zone on it, and a plain tag for the state. Readable with no backing at all. */
:root{
  color-scheme:dark;
  --ink:#ffffff;
  --muted:#c9ced8;
  --faint:#9aa1ae;
  --red:#ff5c57;
  --amber:#ffb340;
  --font:"Segoe UI Variable Display","Segoe UI",system-ui,sans-serif;
  --heavy:"Segoe UI Black","Segoe UI Variable Display","Arial Black",sans-serif;
  --outline:0 0 1px #000,0 0 2px #000,0 2px 0 rgba(0,0,0,.85),0 3px 6px rgba(0,0,0,.45);
  font-family:var(--font);
}
*{box-sizing:border-box}
body{margin:0;padding:12px;background:transparent;color:var(--ink)}
.panel{position:relative;max-width:536px;padding:12px 16px 14px;border-radius:6px;
  --acc:#82d1e0;--bga:1;background:rgba(12,13,16,calc(.82 * var(--bga)))}
.level{display:flex;align-items:baseline;gap:10px;min-width:0;text-shadow:var(--outline)}
.level-name{font-size:17px;font-weight:700;letter-spacing:.01em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.level-meta{flex:none;font-size:12.5px;font-weight:600;color:var(--muted);white-space:nowrap}
.reading{display:flex;align-items:flex-end;justify-content:space-between;gap:12px;margin:2px 0 8px}
.percent{font-family:var(--heavy);font-size:54px;font-weight:900;line-height:.95;letter-spacing:-.01em;font-variant-numeric:tabular-nums;
  color:var(--ink);text-shadow:0 0 2px #000,0 0 3px #000,0 3px 0 rgba(0,0,0,.9),0 5px 10px rgba(0,0,0,.5)}
.side{display:flex;align-items:center;gap:10px;padding-bottom:6px}
.state{font-size:12px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;padding:4px 9px 3px;border-radius:4px;
  background:rgba(255,255,255,.14);color:var(--ink);box-shadow:inset 0 -2px 0 rgba(0,0,0,.25)}
.state.clear{background:var(--acc);color:#0b0c0e}
.state.muted{background:var(--red);color:#fff}
.state.paused{background:var(--amber);color:#1a1205}
.meter{position:relative;height:16px;border-radius:8px;background:rgba(0,0,0,.55);border:2px solid rgba(255,255,255,.9);
  box-shadow:0 2px 0 rgba(0,0,0,.6);overflow:hidden}
.zone{position:absolute;top:0;bottom:0;left:50%;right:0;
  background:repeating-linear-gradient(-45deg,rgba(255,92,87,.28) 0 6px,rgba(255,92,87,.12) 6px 12px)}
.fill{position:absolute;left:0;top:0;bottom:0;width:0;background:var(--acc);border-radius:6px 0 0 6px;transition:width .16s linear}
.panel.is-muted .fill{background:var(--red)}
.thresh-tick{position:absolute;top:0;bottom:0;left:50%;width:3px;margin-left:-1px;background:#fff;box-shadow:0 0 0 1px rgba(0,0,0,.5)}
.details{display:flex;justify-content:space-between;gap:10px;margin-top:7px;font-size:12.5px;font-weight:600;color:var(--muted);
  text-shadow:var(--outline);font-variant-numeric:tabular-nums}
.details strong{color:var(--ink)}
.bpm{white-space:nowrap;font-size:15px;font-weight:800;text-shadow:var(--outline)}
.bpm-heart{color:var(--red);display:inline-block;margin-right:4px;animation:beat var(--beat,1s) ease-in-out infinite}
@keyframes beat{0%,100%{transform:scale(1)}12%{transform:scale(1.25)}24%{transform:scale(1)}}
@media (prefers-reduced-motion:reduce){.bpm-heart{animation:none}}
.controls{display:flex;align-items:center;gap:10px;margin-top:10px;padding-top:9px;border-top:1px solid rgba(255,255,255,.12)}
button{border:0;border-radius:4px;height:26px;padding:0 11px;background:rgba(255,255,255,.14);color:var(--ink);
  font:inherit;font-size:12px;font-weight:700;cursor:pointer;white-space:nowrap}
button:hover{background:rgba(255,255,255,.22)}
.threshold-label{white-space:nowrap;font-size:12px;font-weight:600;color:var(--muted);font-variant-numeric:tabular-nums}
.threshold-label strong{color:var(--ink)}
.threshold{-webkit-appearance:none;appearance:none;flex:1;min-width:90px;height:16px;background:transparent;cursor:pointer}
.threshold::-webkit-slider-runnable-track{height:4px;border-radius:2px;background:rgba(255,255,255,.3)}
.threshold::-webkit-slider-thumb{-webkit-appearance:none;width:12px;height:12px;border-radius:50%;background:#fff;margin-top:-4px}
.toast{position:absolute;left:50%;top:-4px;transform:translate(-50%,-6px);opacity:0;transition:opacity .2s ease,transform .2s ease;
  background:var(--acc);color:#0b0c0e;font-size:13px;font-weight:800;padding:6px 14px;border-radius:4px;white-space:nowrap;pointer-events:none}
.toast.show{opacity:1;transform:translate(-50%,0)}
.error{display:none;margin-top:8px;font-size:11.5px;font-weight:600;color:#ffb0ad;text-shadow:var(--outline)}
/* Look chosen on GD Quiet's OBS tab */
.panel.compact{max-width:336px;padding:8px 11px 10px}
.panel.compact .level-name{font-size:13.5px}
.panel.compact .level-meta{font-size:11px}
.panel.compact .percent{font-size:34px}
.panel.compact .meter{height:12px;border-width:2px}
.panel.compact .state{font-size:10.5px;padding:3px 7px 2px}
.panel.compact .details{font-size:11px;margin-top:5px}
.panel.compact .bpm{font-size:12.5px}
.hide-percent #percent,.hide-bar .meter,.hide-level #level-label,.hide-state #state,
.hide-threshold .thresh-tick,.hide-threshold .zone,.hide-threshold .details,.hide-controls .controls{display:none}
.hide-percent.hide-state .reading{display:none}
</style>
</head>
<body>
<main id="panel" class="panel">
  <div id="level-label" class="level"><span id="level-name" class="level-name">Geometry Dash</span><span id="level-meta" class="level-meta"></span></div>
  <div class="reading">
    <div id="percent" class="percent">--%</div>
    <div class="side">
      <span id="bpm" class="bpm" hidden><span class="bpm-heart">&#9829;</span><strong id="bpm-text">--</strong></span>
      <div id="state" class="state"><span id="state-text">Connecting</span></div>
    </div>
  </div>
  <div class="meter"><div id="zone" class="zone"></div><div id="fill" class="fill"></div><div id="thresh-tick" class="thresh-tick"></div></div>
  <div class="details">
    <span>Mutes at <strong id="threshold-text">--%</strong></span>
    <span id="watch-text">Connecting...</span>
  </div>
  <div class="controls">
    <button id="watch-button" type="button">Pause watching</button>
    <span class="threshold-label">Mute at <strong id="slider-value">--%</strong></span>
    <input id="threshold" class="threshold" type="range" min="0" max="100" step="1" value="50" aria-label="Mute threshold">
  </div>
  <div id="error" class="error"></div>
  <div id="toast" class="toast" role="status"></div>
</main>
<script>
const byId=id=>document.getElementById(id);
let watching=true;
let threshold=50;
let requestPending=false;
let lastAlert=null;
let toastTimer=null;
let styleKey='';
// ?preview=1 (GD Quiet's OBS tab): show sample numbers when nothing is being played.
const preview=new URLSearchParams(location.search).has('preview');
function applyStyle(st){
  if(!st||typeof st!=='object')return;
  const key=JSON.stringify(st);
  if(key===styleKey)return;
  styleKey=key;
  const panel=byId('panel');
  if(/^#[0-9a-f]{6}$/i.test(String(st.accent||'')))panel.style.setProperty('--acc',st.accent);
  const bg=Number(st.background);
  panel.style.setProperty('--bga',Number.isFinite(bg)?String(Math.max(0,Math.min(100,bg))/100):'1');
  panel.classList.toggle('compact',st.size==='compact');
  for(const part of ['percent','bar','level','state','threshold','controls']){
    panel.classList.toggle('hide-'+part,st['show_'+part]===false);
  }
  panel.dataset.best=st.show_best===false?'0':'1';
  panel.dataset.attempts=st.show_attempts===false?'0':'1';
  panel.dataset.difficulty=st.show_difficulty===false?'0':'1';
}
function showToast(text){
  const t=byId('toast');
  t.textContent=text;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>t.classList.remove('show'),4000);
}
async function refresh(){
  try{
    const response=await fetch('/api/status',{cache:'no-store'});
    if(!response.ok)throw new Error('Status unavailable');
    const data=await response.json();
    applyStyle(data.style);
    if(preview&&!Number.isFinite(data.percent)){
      Object.assign(data,{percent:63.42,level:data.level||'Bloodbath',best:data.best||87,attempts:data.attempts||1204,
        difficulty:data.difficulty||'Extreme Demon'});
    }
    watching=Boolean(data.watching);
    threshold=Number(data.threshold)||0;
    const pct=Number.isFinite(data.percent)?Math.max(0,Math.min(100,data.percent)):null;
    byId('panel').classList.toggle('is-muted',Boolean(data.muted));
    byId('percent').textContent=pct===null?'--%':`${(Math.floor(pct*10+1e-6)/10).toFixed(1)}%`;  /* rounded down: 99.96 is not 100.0 */
    byId('fill').style.width=pct===null?'0%':`${pct}%`;
    const level=typeof data.level==='string'?data.level.trim():'';
    const best=Number.isFinite(data.best)&&data.best>0?data.best:null;
    const bits=[];
    const ds=byId('panel').dataset;
    if(ds.difficulty!=='0'&&typeof data.difficulty==='string'&&data.difficulty)bits.push(data.difficulty);
    if(ds.best!=='0'&&best!==null){const b=Math.floor(best*100+1e-6)/100;bits.push(`best ${Number.isInteger(b)?b:b.toFixed(2)}%`);}  /* rounded down: 99.99 is not 100 */
    if(ds.attempts!=='0'&&Number.isFinite(data.attempts)&&data.attempts>0)bits.push(`${data.attempts} att`);
    byId('level-name').textContent=level||'Geometry Dash';
    byId('level-meta').textContent=level?bits.join(' · '):'';
    const alert=data.alert&&typeof data.alert==='object'?data.alert:null;
    if(alert&&Number.isFinite(alert.id)){
      if(lastAlert!==null&&alert.id!==lastAlert&&alert.text)showToast(String(alert.text));
      lastAlert=alert.id;
    }
    // Heart rate (Heart rate tab, beta): only when it's on and a reading is fresh.
    const bpm=Number.isFinite(data.bpm)&&data.bpm>0?Math.round(data.bpm):null;
    byId('bpm').hidden=bpm===null;
    if(bpm!==null){byId('bpm-text').textContent=String(bpm);byId('bpm').style.setProperty('--beat',`${(60/Math.max(30,bpm)).toFixed(2)}s`);}
    byId('thresh-tick').style.left=`${Math.max(0,Math.min(100,threshold))}%`;
    byId('zone').style.left=`${Math.max(0,Math.min(100,threshold))}%`;
    byId('threshold-text').textContent=`${threshold.toFixed(0)}%`;
    if(document.activeElement!==byId('threshold')){
      byId('threshold').value=String(threshold);
      byId('slider-value').textContent=`${threshold.toFixed(0)}%`;
    }
    byId('watch-button').textContent=watching?'Pause watching':'Resume watching';
    byId('watch-text').textContent=data.testing?'Screen test running':(watching?'Watching %':'Watching paused');
    const state=byId('state');
    state.className='state'+(data.muted?' muted':(!watching?' paused':' clear'));
    byId('state-text').textContent=data.muted?(typeof data.state_word==='string'&&data.state_word?data.state_word:'Muted'):(!watching?'Paused':'Clear');
    byId('error').style.display='none';
  }catch(error){
    byId('bpm').hidden=true;   // no frozen heart rate on stream while GD Quiet is gone
    byId('error').textContent='GD Quiet is not responding. Check that the OBS overlay is enabled in the app.';
    byId('error').style.display='block';
    byId('state').className='state paused';
    byId('state-text').textContent='Offline';
  }
}
async function control(payload){
  if(requestPending)return;
  requestPending=true;
  try{
    const response=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    if(!response.ok)throw new Error('Could not update GD Quiet');
    await refresh();
  }catch(error){
    byId('error').textContent='Control failed. Make sure GD Quiet is running.';
    byId('error').style.display='block';
  }finally{requestPending=false;}
}
byId('watch-button').addEventListener('click',()=>control({action:'watch',enabled:!watching}));
byId('threshold').addEventListener('input',event=>byId('slider-value').textContent=`${event.target.value}%`);
byId('threshold').addEventListener('change',event=>control({action:'threshold',value:Number(event.target.value)}));
refresh();
setInterval(refresh,500);
</script>
</body>
</html>
"""


# What a Stream Deck link returns: (HTTP status, body, content type).
DeckAnswer = tuple[int, bytes, str]


class OverlayServer:
    """Local-only HTTP server for the OBS browser-source status overlay, and the
    Stream Deck / chat-bot links (/deck/<key>/...) when those are turned on.

    `serve_overlay()` says whether the overlay page and its API are on (the server
    can run for the links alone). `on_deck(key, parts)` answers a link: the key in
    it and the rest of its path, split at "/"."""

    def __init__(
        self,
        get_status: Callable[[], dict[str, Any]],
        on_control: Callable[[dict[str, Any]], bool],
        host: str = "127.0.0.1",
        port: int = 8765,
        serve_overlay: Callable[[], bool] | None = None,
        on_deck: Callable[[str, list[str]], DeckAnswer] | None = None,
    ) -> None:
        if host not in {"127.0.0.1", "localhost"}:
            raise ValueError("The OBS overlay server must bind to loopback.")
        self.host = host
        self.port = int(port)
        self._get_status = get_status
        self._on_control = on_control
        self._serve_overlay = serve_overlay or (lambda: True)
        self._on_deck = on_deck
        self._server: ThreadingHTTPServer | None = None
        self._thread: Thread | None = None

    @property
    def running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    @property
    def url(self) -> str:
        if self._server is None:
            return f"http://{self.host}:{self.port}/"
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/"

    def start(self) -> str:
        if self.running:
            return self.url
        owner = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "GDQuietOverlay"

            def log_message(self, format: str, *args: Any) -> None:   # quiet: no request logging
                return

            def _send(self, status: int, body: bytes, content_type: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'",
                )
                self.end_headers()
                self.wfile.write(body)

            def _send_json(self, status: int, data: dict[str, Any]) -> None:
                self._send(status, json.dumps(data, allow_nan=False).encode("utf-8"), "application/json; charset=utf-8")

            def _is_local_host(self) -> bool:
                hostname = urlparse("//" + self.headers.get("Host", "")).hostname
                return hostname in {"127.0.0.1", "localhost"}

            def _foreign_origin(self) -> bool:
                """A web page on another site asking (a browser sends its Origin): refused."""
                origin = self.headers.get("Origin")
                if not origin:
                    return False
                parsed = urlparse(origin)
                return (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
                        or parsed.netloc.lower() != self.headers.get("Host", "").lower())

            def _deck(self) -> bool:
                """A Stream Deck or chat-bot link: True if this request was one (and is answered)."""
                path = urlparse(self.path).path
                if not path.startswith("/deck/"):
                    return False
                if owner._on_deck is None or self._foreign_origin():
                    self._send_json(403, {"ok": False, "message": "Not allowed"})
                    return True
                parts = [unquote(p) for p in path[len("/deck/"):].split("/")]
                key, rest = parts[0], [p for p in parts[1:] if p]
                try:
                    status, body, content_type = owner._on_deck(key, rest)
                except Exception:
                    self._send_json(500, {"ok": False, "message": "GD Quiet couldn't do that"})
                    return True
                self._send(status, body, content_type)
                return True

            def do_GET(self) -> None:
                if not self._is_local_host():
                    self._send_json(403, {"error": "Local requests only"})
                    return
                if self._deck():
                    return
                path = urlparse(self.path).path   # "/?preview=1" is the page too
                if not owner._serve_overlay():
                    self._send_json(404, {"error": "The OBS overlay is off"})
                    return
                if path == "/":
                    self._send(200, OVERLAY_HTML.encode("utf-8"), "text/html; charset=utf-8")
                    return
                if path == "/api/status":
                    try:
                        self._send_json(200, owner._get_status())
                    except (TypeError, ValueError):
                        self._send_json(500, {"error": "Status unavailable"})
                    return
                self._send_json(404, {"error": "Not found"})

            def _read_body(self) -> bytes | None:
                """The request's body, read before any answer: answering with it unread made
                Windows reset the connection, so the other side got "connection aborted"
                instead of the answer. None if it's too big for a control request."""
                try:
                    length = int(self.headers.get("Content-Length", "0") or 0)
                except ValueError:
                    return None
                if length <= 0:
                    return b""
                data = self.rfile.read(min(length, 65536))
                return data if length <= 2048 else None

            def do_POST(self) -> None:
                body = self._read_body()
                if not self._is_local_host():
                    self._send_json(403, {"error": "Local control endpoint only"})
                    return
                if self._deck():
                    return
                if self.path != "/api/control" or not owner._serve_overlay():
                    self._send_json(403, {"error": "Local control endpoint only"})
                    return
                origin = self.headers.get("Origin")
                if origin:
                    parsed_origin = urlparse(origin)
                    if (
                        parsed_origin.scheme != "http"
                        or parsed_origin.hostname not in {"127.0.0.1", "localhost"}
                        or parsed_origin.netloc.lower() != self.headers.get("Host", "").lower()
                    ):
                        self._send_json(403, {"error": "Cross-origin controls are not allowed"})
                        return
                try:
                    if not body:
                        raise ValueError("Invalid request size")
                    payload = json.loads(body)
                    if not isinstance(payload, dict) or not owner._valid_control(payload):
                        raise ValueError("Invalid control request")
                except (ValueError, json.JSONDecodeError):
                    self._send_json(400, {"error": "Invalid control request"})
                    return
                try:
                    accepted = owner._on_control(payload)
                except Exception:
                    self._send_json(500, {"error": "Could not apply control"})
                    return
                if not accepted:
                    self._send_json(503, {"error": "GD Quiet is closing"})
                    return
                self._send_json(202, {"accepted": True})

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._server.daemon_threads = True
        self._thread = Thread(target=self._server.serve_forever, name="GDQuiet-OBS-Overlay", daemon=True)
        self._thread.start()
        return self.url

    @staticmethod
    def _valid_control(payload: dict[str, Any]) -> bool:
        if payload.get("action") == "watch":
            return set(payload) == {"action", "enabled"} and isinstance(payload.get("enabled"), bool)
        if payload.get("action") == "threshold":
            value = payload.get("value")
            if (
                set(payload) != {"action", "value"}
                or not isinstance(value, (int, float))
                or isinstance(value, bool)
            ):
                return False
            try:
                return math.isfinite(float(value)) and 0 <= value <= 100
            except (OverflowError, TypeError, ValueError):
                return False
        return False

    def stop(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
