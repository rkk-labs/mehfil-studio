"""Local web UI for Pipeline A (LTX-2.5 video + audio). Type a prompt, optionally add a start image, get a clip.
Run: python studio_ui.py  ->  http://127.0.0.1:8189   (ComfyUI must be running on port 8188)
"""
import base64, json, os, struct, sys, types, urllib.error, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import ltx_run

COMFY = Path(os.environ.get("COMFYUI_DIR", r"C:\ComfyUI"))  # set COMFYUI_DIR if ComfyUI lives elsewhere
INPUT, LORAS = COMFY / "input", COMFY / "models" / "loras"
MODELS = {"ltx": ltx_run.build}  # LTX-2.5: picture and sound from one prompt
BASE = {}
FAMILY = {1536: "wan21", 3072: "wan22", 5120: "14b"}  # Wan hidden size -> which model a LoRA fits


def lora_family(path):
    """Read only the safetensors header and tell which Wan model the LoRA was trained for."""
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        h = json.loads(f.read(n)); h.pop("__metadata__", None)
    dims = {x for v in h.values() for x in v["shape"]}
    return next((fam for dim, fam in FAMILY.items() if dim in dims), "unknown")


def loras():
    return {p.name: lora_family(p) for p in sorted(LORAS.glob("*.safetensors"))}
PORT = 8189
EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}


def make_args(d):
    """Validate the form (trust boundary) and turn it into ltx_run's args."""
    prompt = str(d.get("prompt", "")).strip()
    w, h, sec, seed = int(d.get("width", 544)), int(d.get("height", 960)), float(d.get("seconds", 5)), int(d.get("seed", 42))
    strength = float(d.get("lora_strength", 1.0))
    if not prompt: raise ValueError("Prompt is empty.")
    if not 0 <= seed < 2**64: raise ValueError("Seed must be 0 or more.")
    if not 0 <= strength <= 2: raise ValueError("LoRA strength must be 0-2.")
    if w % 32 or h % 32 or not (256 <= w <= 1280 and 256 <= h <= 1280): raise ValueError("Width/height must be 256-1280 and multiples of 32.")
    if not 0 <= sec <= 10: raise ValueError("Seconds must be 0-10.")
    model = d.get("model", "ltx")
    if model not in MODELS: raise ValueError("Unknown model.")
    base = BASE.get(model, model)
    lora = d.get("lora") or None
    if lora:
        fam = loras().get(lora)
        if fam is None: raise ValueError("LoRA not found in ComfyUI\\models\\loras.")
        if fam != base: raise ValueError(f"This LoRA is built for {fam}, not {base}; it would not load.")
    image = None
    if d.get("image"):
        head, _, b64 = d["image"].partition(",")
        mime = head.removeprefix("data:").split(";")[0]
        if mime not in EXT: raise ValueError("Image must be PNG, JPG or WEBP.")
        image = f"ui_{uuid.uuid4().hex[:8]}{EXT[mime]}"  # our own name, never the uploaded one
        (INPUT / image).write_bytes(base64.b64decode(b64))
    steps = {"wan21": 30, "wan22": 20}.get(base, 8)
    a = types.SimpleNamespace(prompt=prompt, image=image, seconds=sec, width=w, height=h, seed=seed, prefix=f"ui_{model}",
                              steps=steps, lora=lora, lora_strength=strength)
    g = MODELS[model](a)
    if sec == 0:  # still image: save the single frame as a PNG, not a one-frame video
        for k in ("video", "adec"): g.pop(k, None)
        g["save"] = {"class_type": "SaveImage", "inputs": {"images": ["dec", 0], "filename_prefix": a.prefix}}
    return g


OLLAMA = "http://127.0.0.1:11434/api/generate"
ENHANCE_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3")  # any Ollama chat model; the page lists every installed one
ENHANCE_SYSTEM = ("You write prompts for AI video models. Rewrite the user's idea as ONE paragraph of 80-120 words: "
                  "subjects and their look, setting, the action as a continuous sequence of beats, camera movement, lighting, style. "
                  "{sound}Keep everyone an adult. Keep hands out of close-ups. Output only the prompt.")


def writers():
    """Every model installed in Ollama, so the page can offer them all for Enhance."""
    return sorted(m["name"] for m in json.load(urllib.request.urlopen(OLLAMA.replace("generate", "tags"), timeout=10))["models"])


def enhance(idea, model, writer=ENHANCE_MODEL):
    sound = 'End with a line starting "Sound:" describing ambience, voices and music. ' if model == "ltx" else "No sound description. "
    body = {"model": writer, "think": False, "stream": False, "options": {"temperature": 0.7}, "keep_alive": 0,  # unload at once: a chat model left on the 8 GB GPU crashes the next render
           
            "system": ENHANCE_SYSTEM.format(sound=sound), "prompt": idea}
    req = urllib.request.Request(OLLAMA, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=300))["response"].strip()


def free_memory():
    """Unload models before every job: switching models, and back-to-back LTX jobs, both ran out of GPU memory (8 GB GPUs)."""
    req = urllib.request.Request(ltx_run.API + "/free", json.dumps({"unload_models": True, "free_memory": True}).encode(), {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10)


def comfy(path):
    return json.load(urllib.request.urlopen(ltx_run.API + path, timeout=10))


def failure(messages):
    kind, info = (messages or [["", {}]])[-1]
    return "The job was stopped." if kind == "execution_interrupted" else info.get("exception_message") or "ComfyUI reported an error; see its window."


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows reuse lets a second copy share the port and answer with old code


class H(BaseHTTPRequestHandler):
    def form(self):
        """The posted JSON object, or ValueError (trust boundary)."""
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if not isinstance(d, dict): raise ValueError("Request must be a JSON object.")
        return d

    def reply(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            return self.reply(200, PAGE.encode(), "text/html; charset=utf-8")
        if self.path == "/queue":  # everything in ComfyUI's queue, from any source
            try:
                q = comfy("/queue")
            except OSError as e:
                return self.reply(502, {"error": f"ComfyUI not reachable: {e}"})
            def row(item, state):
                g = item[2]
                text = g.get("pos", {}).get("inputs", {}).get("text", "")
                text = text if isinstance(text, str) else ""  # a linked input is a list, not text
                return {"state": state, "name": g.get("save", {}).get("inputs", {}).get("filename_prefix", "?"),
                        "lora": g.get("lora", {}).get("inputs", {}).get("lora_name"), "prompt": text[:120]}
            return self.reply(200, [row(i, "running") for i in q["queue_running"]] + [row(i, "waiting") for i in q["queue_pending"]])
        if self.path == "/loras":
            return self.reply(200, loras())
        if self.path == "/recent":  # newest Studio clips on disk, so the gallery survives a new browser or a cleared cache
            out = INPUT.parent / "output"
            files = sorted((p for p in out.glob("ui_ltx_*") if p.suffix in (".mp4", ".png")), key=lambda p: p.stat().st_mtime, reverse=True)[:12]
            return self.reply(200, [{"filename": p.name, "subfolder": ""} for p in files])
        if self.path == "/writers":
            try:
                return self.reply(200, {"default": ENHANCE_MODEL, "models": writers()})
            except OSError as e:
                return self.reply(502, {"error": f"Ollama not reachable: {e}"})
        if self.path.startswith("/status/"):
            pid = self.path[8:]
            try:
                h = comfy(f"/history/{pid}").get(pid)
                if not h:
                    q = comfy("/queue")
                    if any(pid in item for item in q["queue_running"]): return self.reply(200, {"state": "rendering"})
                    if any(pid in item for item in q["queue_pending"]): return self.reply(200, {"state": f"waiting ({len(q['queue_pending'])} in queue)"})
                    h = comfy(f"/history/{pid}").get(pid)  # it may have finished between the two checks
                    if not h: return self.reply(200, {"state": "failed", "error": "ComfyUI no longer has this job (removed, or ComfyUI was restarted). Generate it again."})
                st = h["status"]
                if st.get("status_str") != "success":
                    return self.reply(200, {"state": "failed", "error": failure(st.get("messages"))})
                files = [f for o in h["outputs"].values() for f in o.get("images", []) + o.get("videos", [])]
                return self.reply(200, {"state": "done", "files": files})
            except OSError as e:
                return self.reply(502, {"state": "ComfyUI not answering, retrying…", "error": str(e)})
        self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/enhance":
            try:
                d = self.form()
                idea = str(d.get("prompt", "")).strip()
                if not idea: return self.reply(400, {"error": "Type a short idea first."})
                writer = d.get("writer") or ENHANCE_MODEL
                if writer not in writers(): return self.reply(400, {"error": "That prompt writer is not installed in Ollama."})
                try:
                    q = comfy("/queue")
                    if q["queue_running"] or q["queue_pending"]:  # a chat model beside a render crashes it on 8 GB (8 GB GPUs)
                        return self.reply(409, {"error": "A render is running or queued. Enhance would crash it; wait until the queue is idle."})
                    free_memory()
                except urllib.error.URLError as e:
                    if not isinstance(e.reason, ConnectionRefusedError): raise  # refused = ComfyUI is not running, nothing to protect
                return self.reply(200, {"prompt": enhance(idea, d.get("model", "ltx"), writer)})
            except (ValueError, TypeError) as e:
                return self.reply(400, {"error": str(e)})
            except OSError as e:
                return self.reply(502, {"error": f"Ollama or ComfyUI not reachable: {e}"})
        if self.path != "/generate": return self.reply(404, {"error": "not found"})
        try:
            try:
                graph = make_args(self.form())
            except (ValueError, TypeError, AttributeError, OverflowError) as e:
                return self.reply(400, {"error": str(e)})
            free_memory()
            pid = ltx_run.post("/prompt", {"prompt": graph, "client_id": str(uuid.uuid4())})["prompt_id"]
            self.reply(200, {"prompt_id": pid})
        except SystemExit as e:  # ltx_run.post reports ComfyUI rejections this way
            self.reply(400, {"error": str(e)})
        except OSError as e:
            self.reply(502, {"error": f"ComfyUI not reachable: {e}"})

    def log_message(self, *a): pass


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mehfil Studio</title><style>
:root{--bg:#0f0b10;--bg2:#17111a;--card:rgba(32,24,36,.78);--line:rgba(255,214,170,.12);--line2:rgba(255,214,170,.22);
--text:#f6eee6;--mute:#b6a8a0;--dim:#7d7069;--gold:#f4b860;--rose:#e2557a;--ok:#7ed6a5;--warn:#f4b860;--bad:#ff8a8a;--r:16px}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--text)}
body{font:15px/1.55 "Segoe UI",system-ui,-apple-system,sans-serif;min-height:100vh;
background:radial-gradient(1200px 600px at 85% -10%,rgba(226,85,122,.18),transparent 60%),radial-gradient(900px 500px at -10% 10%,rgba(244,184,96,.12),transparent 60%),var(--bg)}
.wrap{max-width:1180px;margin:0 auto;padding:28px 20px 60px}
header{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:26px}
.brand{display:flex;align-items:center;gap:14px}.logo{width:46px;height:46px;border-radius:14px;display:grid;place-items:center;font-size:22px;
background:linear-gradient(135deg,var(--gold),var(--rose));box-shadow:0 8px 30px rgba(226,85,122,.35)}
h1{font:600 26px/1.1 Georgia,"Times New Roman",serif;margin:0;letter-spacing:.3px}.tag{color:var(--mute);font-size:13.5px;margin-top:3px}
.pill{display:inline-flex;align-items:center;gap:8px;padding:8px 14px;border:1px solid var(--line2);border-radius:999px;background:rgba(0,0,0,.25);font-size:13px;color:var(--mute)}
.dot{width:9px;height:9px;border-radius:50%;background:var(--dim)}.dot.ok{background:var(--ok);box-shadow:0 0 10px var(--ok)}.dot.busy{background:var(--warn);box-shadow:0 0 10px var(--warn);animation:pulse 1.4s infinite}.dot.bad{background:var(--bad)}
@keyframes pulse{50%{opacity:.35}}
.grid{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:22px;align-items:start}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:20px;backdrop-filter:blur(10px);box-shadow:0 10px 40px rgba(0,0,0,.35)}
.card h2{font:600 15px/1 "Segoe UI",system-ui,sans-serif;margin:0 0 14px;color:var(--gold);letter-spacing:.6px;text-transform:uppercase}
label{display:block;color:var(--mute);font-size:12.5px;margin:14px 0 6px;letter-spacing:.2px}
textarea,input,select{width:100%;background:rgba(0,0,0,.35);color:var(--text);border:1px solid var(--line2);border-radius:12px;padding:12px 14px;font:inherit;outline:none;transition:border-color .15s,box-shadow .15s}
textarea:focus,input:focus,select:focus{border-color:var(--gold);box-shadow:0 0 0 3px rgba(244,184,96,.15)}
textarea{min-height:150px;resize:vertical;font-size:15.5px;line-height:1.6}
select{appearance:none;background-image:linear-gradient(45deg,transparent 50%,var(--mute) 50%),linear-gradient(135deg,var(--mute) 50%,transparent 50%);background-position:calc(100% - 18px) 52%,calc(100% - 13px) 52%;background-size:5px 5px;background-repeat:no-repeat;padding-right:34px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.chip{border:1px solid var(--line2);background:rgba(244,184,96,.07);color:var(--text);border-radius:999px;padding:6px 12px;font-size:13px;cursor:pointer;transition:.15s}
.chip:hover{border-color:var(--gold);background:rgba(244,184,96,.16)}
.row{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}@media(max-width:560px){.row{grid-template-columns:1fr}}
.btn{border:0;border-radius:12px;padding:12px 18px;font:600 15px "Segoe UI",system-ui,sans-serif;cursor:pointer;transition:transform .08s,filter .15s,opacity .15s}
.btn:active{transform:translateY(1px)}.btn:disabled{opacity:.55;cursor:wait}
.primary{width:100%;margin-top:18px;padding:15px;font-size:16.5px;color:#1c1015;background:linear-gradient(135deg,var(--gold),var(--rose));box-shadow:0 10px 30px rgba(226,85,122,.35)}
.primary:hover{filter:brightness(1.07)}.ghost{background:rgba(255,255,255,.06);color:var(--text);border:1px solid var(--line2)}.ghost:hover{border-color:var(--gold)}
.enh{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:12px}.enh select{width:auto;min-width:190px;padding:10px 34px 10px 12px;font-size:13px}
.hint{color:var(--mute);font-size:13px}.err{color:var(--bad);white-space:pre-wrap;font-size:14px}
details{margin-top:14px;border-top:1px solid var(--line);padding-top:10px}summary{cursor:pointer;color:var(--mute);font-size:13px;list-style:none}summary::before{content:"▸ ";color:var(--gold)}details[open] summary::before{content:"▾ "}
.drop{display:flex;align-items:center;gap:12px;border:1px dashed var(--line2);border-radius:12px;padding:12px;cursor:pointer}.drop input{display:none}
#thumbs{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.th{position:relative}.th img{height:72px;width:72px;object-fit:cover;border-radius:10px;border:1px solid var(--line2);display:block}.th button{position:absolute;top:-7px;right:-7px;width:22px;height:22px;border-radius:50%;border:0;background:var(--rose);color:#fff;font-size:13px;line-height:22px;cursor:pointer;padding:0}
.q{display:flex;flex-direction:column;gap:8px}.qi{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border-radius:12px;background:rgba(0,0,0,.25);border:1px solid var(--line)}
.qi b{font-weight:600;font-size:13px}.qi .p{color:var(--mute);font-size:12.5px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.side{display:flex;flex-direction:column;gap:22px}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:18px;margin-top:26px}
.job{display:flex;flex-direction:column;gap:10px;padding:12px}.job video,.job img{width:100%;aspect-ratio:9/16;object-fit:cover;border-radius:12px;background:#000;display:block}
.job .meta{display:flex;flex-direction:column;gap:6px;font-size:13.5px}.job .tagline{color:var(--dim);font-size:12px}
.job .ph{aspect-ratio:9/16;border-radius:12px;display:grid;place-items:center;background:linear-gradient(135deg,rgba(244,184,96,.12),rgba(226,85,122,.12));border:1px solid var(--line);color:var(--mute);font-size:13px;text-align:center;padding:10px}
.job:has(video) .ph,.job:has(img) .ph{display:none}
.spin{width:28px;height:28px;border-radius:50%;border:3px solid rgba(255,255,255,.15);border-top-color:var(--gold);animation:sp 1s linear infinite;margin:0 auto 8px}@keyframes sp{to{transform:rotate(360deg)}}
.empty{text-align:center;color:var(--dim);padding:30px 10px;font-size:14px}
h3.sec{font:600 20px Georgia,serif;margin:34px 0 0}
footer{color:var(--dim);font-size:12px;text-align:center;margin-top:40px}
</style></head><body><div class="wrap">
<header><div class="brand"><div class="logo">🎬</div><div><h1>Mehfil Studio</h1><div class="tag">Cinematic AI video with sound, made on this PC. Free and private.</div></div></div>
<div class="pill"><span id="sdot" class="dot"></span><span id="stext">connecting…</span></div></header>
<div class="grid"><section class="card">
<h2>Your scene</h2>
<textarea id="prompt" placeholder="Describe the shot: camera, people, action, light. End with Sound: …&#10;&#10;Example: Slow push-in. A woman in a red silk saree stands on a rainy veranda at night, lamp light on her face, she smiles softly. Sound: rain on a tin roof, distant thunder."></textarea>
<div class="chips" id="chips"></div>
<div class="enh"><button id="enhbtn" type="button" class="btn ghost">✨ Enhance my idea</button><select id="writer" hidden></select><span id="enhst" class="hint"></span></div>
<div class="row">
<div><label for="size">Format</label><select id="size">
<option value="704x1248" selected>Reel 9:16 HD</option><option value="544x960">Reel 9:16 faster</option><option value="960x544">Landscape 16:9</option></select></div>
<div><label for="sec">Length (seconds)</label><input id="sec" type="number" min="0" max="10" step="0.5" value="5.5"></div>
<div><label for="seed" title="Same number + same text = same video. Change it for a new version.">Variation #</label><input id="seed" type="number" value="42" title="Same number + same text = same video. Change it for a new version."></div></div>
<label>Start image (optional)</label>
<label class="drop" for="img"><input id="img" type="file" multiple accept="image/png,image/jpeg,image/webp"><span class="hint" id="imghint">📷 Click to choose one or more pictures. Each picture becomes its own video.</span></label><div id="thumbs"></div>
<input type="hidden" id="model" value="ltx"><input type="hidden" id="lora" value=""><input type="hidden" id="ls" value="1">
<button id="go" class="btn primary">Generate video</button>
<p class="hint" style="text-align:center;margin:10px 0 0">A 5-second clip takes about 15–20 minutes. You can queue more while it renders.</p>
</section>
<aside class="side"><section class="card"><h2>Queue</h2><div id="queue" class="q"><div class="empty">loading…</div></div></section>
<section class="card"><h2>Tips</h2><div class="hint">• Say the camera first: <i>close-up, slow push-in, handheld</i>.<br>• Name the light: <i>lamp light, rain, golden morning</i>.<br>• Keep hands out of frame: <i>framed from the chest up</i>.<br>• Put spoken lines in quotes, and end with <i>Sound:</i>.</div></section></aside></div>
<h3 class="sec">Your videos</h3><div id="jobs" class="gallery"></div><div id="nojobs" class="empty">Nothing yet. Your clips will appear here.</div>
<footer>Runs locally with ComfyUI + LTX-2.5. Nothing is uploaded.</footer>
</div><script>
const $=id=>document.getElementById(id); let imgs=[], allLoras={};  // start images as data URLs; one video per image
const IDEAS={"🌧 Rainy reunion":"Slow push-in, rainy night on the veranda of an old Indian house. A woman in a wine-red silk saree looks out at the dark lane, framed from the chest up, lamp light on her face, rain falling in front of the camera. She blinks slowly and a faint smile appears. Sound: heavy rain on a tin roof, distant thunder, no music.",
"🛕 Temple sunrise":"Wide shot, early morning at an old river temple, soft light from behind the camera, mist on the water, marigolds floating, temple bells ringing, birds lifting off. Sound: temple bells, river water, birds, no music.",
"☕ Chai stall":"Medium close-up, a rainy grey morning at a tiny roadside chai stall with a blue tarpaulin roof, a bearded man in a white kurta behind the counter, steam rising from a kettle, he looks down the road hopefully. Sound: rain on tarpaulin, kettle hissing.",
"🚉 Night train":"Close-up inside a moving Indian train at night, warm compartment light, lights streaking past the window, a woman in a saree looks out and slowly turns, eyes wet. Sound: train wheels on rails, a distant horn."};
Object.entries(IDEAS).forEach(([k,v])=>{const b=document.createElement('button');b.type='button';b.className='chip';b.textContent=k;b.onclick=()=>{$('prompt').value=v;$('prompt').focus()};$('chips').append(b)});
fetch('/writers').then(r=>r.json()).then(w=>{if(!w.models||!w.models.length){$('enhbtn').hidden=true;return}
  const short=n=>{let t=n.split('/').pop().split(':')[0].replace(/-GGUF$/i,''); return 'Writer: '+(t.length>26?t.slice(0,24)+'…':t)};
  w.models.forEach(n=>$('writer').add(new Option(short(n),n)));
  let s=w.default; try{const k=localStorage.getItem('writer'); if(k&&w.models.includes(k))s=k}catch(e){} $('writer').value=s}).catch(()=>{$('enhbtn').hidden=true});
$('writer').onchange=()=>{try{localStorage.setItem('writer',$('writer').value)}catch(e){}};
$('enhbtn').onclick=async()=>{const b=$('enhbtn'); b.disabled=true; $('enhst').textContent='Writing… (first use takes ~45 s)';
  try{const r=await fetch('/enhance',{method:'POST',body:JSON.stringify({prompt:$('prompt').value,model:$('model').value,writer:$('writer').value})}); const j=await r.json();
    if(r.ok){$('prompt').value=j.prompt; $('enhst').textContent='Done. Review it, then Generate.'} else $('enhst').textContent=j.error;
  }catch{$('enhst').textContent='Studio server not reachable'} b.disabled=false};
function setStatus(cls,txt){$('sdot').className='dot '+cls; $('stext').textContent=txt}
async function pollQueue(){try{const q=await (await fetch('/queue')).json();
  if(!Array.isArray(q)){$('queue').innerHTML=`<div class="empty">${esc(q.error)}</div>`; setStatus('bad','Engine offline')}
  else if(!q.length){$('queue').innerHTML='<div class="empty">Idle. Ready for your next scene.</div>'; setStatus('ok','Ready')}
  else{$('queue').innerHTML=q.map(j=>`<div class="qi"><span class="dot ${j.state==='running'?'busy':''}" style="margin-top:6px"></span><div><b>${j.state==='running'?'Rendering':'Waiting'}</b><div class="p">${esc(j.prompt)}</div></div></div>`).join('');
    setStatus('busy',`Rendering · ${q.length} in queue`)}
  }catch{$('queue').innerHTML='<div class="empty">Studio server not reachable</div>'; setStatus('bad','Offline')} setTimeout(pollQueue,5000)}
pollQueue();
const MAXIMG=10;
function drawThumbs(){$('thumbs').innerHTML=''; imgs.forEach((u,i)=>{const d=document.createElement('div');d.className='th';d.innerHTML=`<img src="${u}" alt="start image ${i+1}"><button type="button" title="Remove" aria-label="Remove picture ${i+1}">×</button>`;
  d.querySelector('button').onclick=()=>{imgs.splice(i,1);drawThumbs()}; $('thumbs').append(d)});
  $('go').textContent=imgs.length>1?`Generate ${imgs.length} videos`:'Generate video';
  $('imghint').textContent=imgs.length?`📷 ${imgs.length} picture${imgs.length>1?'s':''} chosen (max ${MAXIMG}). Click to add more.`:'📷 Click to choose one or more pictures. Each picture becomes its own video.'}
$('img').onchange=async e=>{const fs=[...e.target.files].slice(0,MAXIMG-imgs.length); e.target.value='';
  for(const f of fs) imgs.push(await new Promise(ok=>{const r=new FileReader(); r.onload=()=>ok(r.result); r.readAsDataURL(f)}));
  drawThumbs()};
$('go').onclick=async()=>{
  const [w,h]=$('size').value.split('x').map(Number); const label=$('go').textContent;
  $('go').disabled=true; $('go').textContent='Sending…';
  for(const img of (imgs.length?imgs:[null])){
  const body={prompt:$('prompt').value,width:w,height:h,seconds:+$('sec').value,seed:+$('seed').value,image:img,
    model:$('model').value,lora:$('lora').value,lora_strength:+$('ls').value};
  try{const r=await fetch('/generate',{method:'POST',body:JSON.stringify(body)}); const j=await r.json();
    if(!r.ok){addJob(body).querySelector('.st').outerHTML=`<div class="err">${esc(j.error)}</div>`; continue}
    const {image,...b}=body; saveJobs([...savedJobs(),{id:j.prompt_id,b:{...b,image:!!image}}].slice(-12)); track(j.prompt_id, addJob(body));
  }catch(e){addJob(body).querySelector('.st').outerHTML=`<div class="err">Not sent: Studio server not reachable. Refresh with Ctrl+F5 and try again.</div>`}
  }
  $('go').disabled=false; $('go').textContent=label};
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function savedJobs(){try{return JSON.parse(localStorage.getItem('jobs'))||[]}catch{return []}}
function saveJobs(l){try{localStorage.setItem('jobs',JSON.stringify(l))}catch{}}
function addJob(b,old){$('nojobs').style.display='none'; const d=document.createElement('div'); d.className='card job';
  d.innerHTML=`<div class="ph"><div><div class="spin"></div>Rendering your scene…</div></div><div class="meta"><div>${esc(b.prompt).slice(0,160)}</div><div class="tagline">${b.seconds}s · variation ${b.seed}${b.image?' · from image':''}</div><div class="st hint">submitting…</div></div>`;
  old?$('jobs').append(d):$('jobs').prepend(d); if(old)d.querySelector('.tagline').remove(); return d}
function show(d,f,old){shown.add(f.filename); const st=d.querySelector('.st'); const url=`http://${location.hostname}:8188/view?filename=${encodeURIComponent(f.filename)}&subfolder=${encodeURIComponent(f.subfolder||'')}&type=output`;
  const v=document.createElement(f.filename.endsWith('.mp4')?'video':'img'); v.src=url; if(v.tagName==='VIDEO'){v.controls=true;v.loop=true;v.playsInline=true;v.preload='metadata'}
  d.prepend(v); if(old)st.textContent=''; st.insertAdjacentHTML('afterend',`<div class="tagline">Saved: ComfyUI\\output\\${esc(f.filename)}</div>`)}
const shown=new Set();
savedJobs().forEach(s=>track(s.id,addJob(s.b),true));
fetch('/recent').then(r=>r.json()).then(l=>{for(const f of l){if(shown.has(f.filename))continue; const d=addJob({prompt:f.prompt||'Earlier clip',seconds:'',seed:''},true); show(d,f,true)}}).catch(()=>{});
async function track(id,d,restored){const t0=Date.now(); const st=d.querySelector('.st');
  for(let wait=500;;wait=5000){await new Promise(r=>setTimeout(r,wait));
    let j; try{j=await (await fetch('/status/'+id)).json()}catch{st.textContent='Studio server not reachable, retrying…';continue}
    const secs=Math.round((Date.now()-t0)/1000), m=Math.floor(secs/60), s=secs%60;
    if(j.state==='done'){st.textContent=restored?'Done':`Done in ${m}m ${s}s`;
      for(const f of j.files)show(d,f);
      return}
    if(j.state==='failed'){saveJobs(savedJobs().filter(x=>x.id!==id)); d.querySelector('.ph').innerHTML='⚠️'; st.outerHTML=`<div class="err">Failed: ${esc(j.error)}</div>`;return}
    st.textContent=`${j.state} · ${m}m ${s}s`}}
</script></body></html>"""

if __name__ == "__main__":
    if "--check" in sys.argv:  # self-test of input validation, no ComfyUI needed
        assert make_args({"prompt": "x", "width": 544, "height": 960, "seconds": 5})["vlat"]["inputs"]["length"] == 121
        for bad in ({"prompt": ""}, {"prompt": "x", "width": 500}, {"prompt": "x", "seconds": 30}, {"prompt": "x", "image": "data:text/html;base64,AA=="},
                    {"prompt": "x", "model": "nope"}, {"prompt": "x", "lora": "evil.safetensors"}):
            try: make_args(bad); raise AssertionError(bad)
            except ValueError: pass
        print("check ok"); sys.exit()
    print(f"Mehfil Studio on http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    Server(("127.0.0.1", PORT), H).serve_forever()

