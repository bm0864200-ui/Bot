import os, json, hmac, hashlib, base64, time, subprocess, sys, shutil, secrets, threading
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, Request, HTTPException, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or str(ROOT / "data")).resolve()
RUNTIME = DATA / "runtime"
BOTS_FILE = DATA / "bots.json"
SETTINGS_FILE = DATA / "settings.json"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
SESSION_SECRET = os.environ.get("SESSION_SECRET", "")
PYTHON = sys.executable
LOCK = threading.RLock()
PROCS = {}
LOG_HANDLES = {}

DEFAULT_SETTINGS = {
    "channel_username": "@ffgamingghor",
    "bot_admin_ids": "",
    "video_file": "YASH.mp4",
    "video_like": "HRIDOY.mp4",
    "video_spam": "BW_HRIDOY.mp4",
    "video_visit": "Visit.mp4",
    "video_api_error": "API_ERROR_500.mp4",
    "manual_like_api": "http://127.0.0.1:5000/like?uid={uid}&server_name={region}",
    "visit_api": "http://127.0.0.1:5000/{region}/{uid}",
    "spam_api": "https://nhd-friend-api-v1.vercel.app/send_requests?uid={uid}&region={region}"
}
DATA.mkdir(parents=True, exist_ok=True)
RUNTIME.mkdir(parents=True, exist_ok=True)

def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default

def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

def bots():
    return read_json(BOTS_FILE, [])

def settings():
    x = read_json(SETTINGS_FILE, {})
    return {**DEFAULT_SETTINGS, **x}

def save_bots(items):
    write_json(BOTS_FILE, items)

def cookie_value():
    payload = str(int(time.time()) + 86400).encode()
    sig = hmac.new(SESSION_SECRET.encode(), payload, hashlib.sha256).hexdigest().encode()
    return base64.urlsafe_b64encode(payload + b"." + sig).decode().rstrip("=")

def valid_cookie(value):
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        payload, sig = raw.rsplit(b".", 1)
        expected = hmac.new(SESSION_SECRET.encode(), payload, hashlib.sha256).hexdigest().encode()
        return int(payload) >= int(time.time()) and hmac.compare_digest(sig, expected)
    except Exception:
        return False

def require_auth(request):
    if not valid_cookie(request.cookies.get("rz_session", "")):
        raise HTTPException(401, "লগইন প্রয়োজন")

def bot_env(bot):
    st = settings()
    env = os.environ.copy()
    env.update({
        "BOT_TOKEN": bot["token"],
        "BOT_IS_PRIMARY": "1",
        "RZKZ_SINGLE_BOT": "1",
        "API_ID": os.environ.get("API_ID", ""),
        "API_HASH": os.environ.get("API_HASH", ""),
        "CHANNEL_USERNAME": st["channel_username"],
        "BOT_ADMIN_IDS": st["bot_admin_ids"],
        "VIDEO_FILE": str((DATA / st["video_file"]).resolve()) if not Path(st["video_file"]).is_absolute() else st["video_file"],
        "VIDEO_LIKE": str((DATA / st["video_like"]).resolve()) if not Path(st["video_like"]).is_absolute() else st["video_like"],
        "VIDEO_SPAM": str((DATA / st["video_spam"]).resolve()) if not Path(st["video_spam"]).is_absolute() else st["video_spam"],
        "VIDEO_VISIT": str((DATA / st["video_visit"]).resolve()) if not Path(st["video_visit"]).is_absolute() else st["video_visit"],
        "VIDEO_API_ERROR": str((DATA / st["video_api_error"]).resolve()) if not Path(st["video_api_error"]).is_absolute() else st["video_api_error"],
        "MANUAL_LIKE_API": st["manual_like_api"],
        "VISIT_API": st["visit_api"], "SPAM_API": st["spam_api"]
    })
    return env

def runtime_dir(bot_id):
    return RUNTIME / bot_id

def ensure_runtime(bot_id):
    target = runtime_dir(bot_id)
    target.mkdir(parents=True, exist_ok=True)
    for name in ("main.py", "autolike.py"):
        src = ROOT / "app" / name
        dst = target / name
        if not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime:
            shutil.copy2(src, dst)
    for name, default in (("users.json","[]"),("missions.json","[]"),("authorized_users.json","[]"),("autolike.json","[]"),("credits.json","{}")):
        p = target / name
        if not p.exists(): p.write_text(default, encoding="utf-8")
    return target

def status_for(b):
    p = PROCS.get(b["id"])
    if p and p.poll() is None: return "running"
    return "stopped"

def start_bot(bot_id):
    with LOCK:
        item = next((x for x in bots() if x["id"] == bot_id), None)
        if not item: raise HTTPException(404, "বট পাওয়া যায়নি")
        p = PROCS.get(bot_id)
        if p and p.poll() is None: return
        if not os.environ.get("API_ID") or not os.environ.get("API_HASH"):
            raise HTTPException(500, "Railway Variables-এ API_ID এবং API_HASH সেট করুন")
        folder = ensure_runtime(bot_id)
        log = open(DATA / f"{bot_id}.log", "a", encoding="utf-8", buffering=1)
        proc = subprocess.Popen([PYTHON, "-u", "main.py"], cwd=str(folder),
            env=bot_env(item), stdout=log, stderr=subprocess.STDOUT,
            start_new_session=(os.name != "nt"))
        PROCS[bot_id] = proc
        LOG_HANDLES[bot_id] = log

def stop_bot(bot_id):
    with LOCK:
        p = PROCS.get(bot_id)
        if p and p.poll() is None:
            p.terminate()
            try: p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()
        PROCS.pop(bot_id, None)
        h = LOG_HANDLES.pop(bot_id, None)
        if h:
            try: h.close()
            except Exception: pass

app = FastAPI(title="RZKX Control Center", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=[], allow_credentials=True, allow_methods=["GET","POST","PUT","DELETE"], allow_headers=["Content-Type"])

@app.on_event("startup")
def startup():
    if not ADMIN_PASSWORD or len(SESSION_SECRET) < 32:
        print("WARNING: Set ADMIN_PASSWORD and SESSION_SECRET (32+ chars) in Railway.")
    # Restore enabled bots after a Railway restart
    for b in bots():
        if b.get("enabled"):
            try: start_bot(b["id"])
            except Exception as e: print("Auto-start failed:", b.get("name"), str(e))

@app.on_event("shutdown")
def shutdown():
    for bid in list(PROCS): stop_bot(bid)

@app.get("/", response_class=HTMLResponse)
def home():
    return HTML

@app.post("/api/login")
async def login(request: Request):
    body = await request.json()
    if not ADMIN_PASSWORD or not hmac.compare_digest(str(body.get("password","")), ADMIN_PASSWORD):
        raise HTTPException(401, "পাসওয়ার্ড সঠিক নয়")
    res = JSONResponse({"ok": True})
    res.set_cookie("rz_session", cookie_value(), httponly=True, secure=(os.environ.get("COOKIE_SECURE", "1") == "1"), samesite="strict", max_age=86400)
    return res

@app.post("/api/logout")
def logout():
    res = JSONResponse({"ok": True}); res.delete_cookie("rz_session"); return res

@app.get("/api/overview")
def overview(request: Request):
    require_auth(request)
    items = []
    for b in bots():
        items.append({"id":b["id"],"name":b["name"],"username":b.get("username",""),"enabled":b.get("enabled",False),"status":status_for(b),"token_hint":"••••"+b["token"][-5:]})
    return {"bots":items,"settings":settings(),"api_ready":bool(os.environ.get("API_ID") and os.environ.get("API_HASH"))}

@app.post("/api/bots")
async def add_bot(request: Request):
    require_auth(request)
    body = await request.json()
    name = str(body.get("name","")).strip()
    token = str(body.get("token","")).strip()
    if not name or ":" not in token or len(token) < 30: raise HTTPException(400,"নাম ও বৈধ Bot Token দিন")
    items = bots()
    if any(x["token"] == token for x in items): raise HTTPException(409,"এই Token আগে যোগ করা হয়েছে")
    bid = secrets.token_hex(5)
    items.append({"id":bid,"name":name[:60],"token":token,"username":str(body.get("username","")).strip().lstrip("@")[:64],"enabled":False,"created_at":int(time.time())})
    save_bots(items)
    return {"ok":True,"id":bid}

@app.put("/api/bots/{bot_id}")
async def edit_bot(bot_id: str, request: Request):
    require_auth(request); body = await request.json(); items = bots()
    b = next((x for x in items if x["id"] == bot_id),None)
    if not b: raise HTTPException(404,"বট পাওয়া যায়নি")
    if "name" in body: b["name"] = str(body["name"]).strip()[:60] or b["name"]
    if "username" in body: b["username"] = str(body["username"]).strip().lstrip("@")[:64]
    restart_after = bool(body.get("token")) and status_for(b) == "running"
    if body.get("token"):
        if ":" not in body["token"]: raise HTTPException(400,"Token ফরম্যাট ভুল")
        stop_bot(bot_id); b["token"] = str(body["token"]).strip()
    save_bots(items)
    if restart_after: start_bot(bot_id)
    return {"ok":True}

@app.post("/api/bots/{bot_id}/{action}")
def bot_action(bot_id: str, action: str, request: Request):
    require_auth(request)
    items = bots(); b = next((x for x in items if x["id"] == bot_id),None)
    if not b: raise HTTPException(404,"বট পাওয়া যায়নি")
    if action == "start":
        start_bot(bot_id); b["enabled"] = True
    elif action == "stop":
        stop_bot(bot_id); b["enabled"] = False
    elif action == "restart":
        stop_bot(bot_id); start_bot(bot_id); b["enabled"] = True
    else: raise HTTPException(400,"অজানা Action")
    save_bots(items)
    return {"ok":True,"status":status_for(b)}

@app.delete("/api/bots/{bot_id}")
def delete_bot(bot_id: str, request: Request):
    require_auth(request); items = bots()
    b = next((x for x in items if x["id"] == bot_id),None)
    if not b: raise HTTPException(404,"বট পাওয়া যায়নি")
    stop_bot(bot_id); save_bots([x for x in items if x["id"] != bot_id])
    shutil.rmtree(runtime_dir(bot_id), ignore_errors=True)
    try: (DATA/f"{bot_id}.log").unlink(missing_ok=True)
    except Exception: pass
    return {"ok":True}

@app.put("/api/settings")
async def update_settings(request: Request):
    require_auth(request); body = await request.json()
    allowed = set(DEFAULT_SETTINGS)
    current = settings()
    for k,v in body.items():
        if k in allowed: current[k] = str(v)[:1000]
    write_json(SETTINGS_FILE,current)
    return {"ok":True,"message":"সেভ হয়েছে। পরিবর্তন কার্যকর করতে বটগুলো Restart করুন।"}

@app.post("/api/videos/{kind}")
async def upload_video(kind: str, request: Request, video: UploadFile = File(...)):
    require_auth(request)
    mapping = {"welcome":"video_file", "like":"video_like", "visit":"video_visit", "spam":"video_spam", "api_error":"video_api_error"}
    if kind not in mapping:
        raise HTTPException(400, "ভিডিওর ধরন সঠিক নয়")
    suffix = Path(video.filename or "").suffix.lower()
    if suffix not in (".mp4", ".mov", ".webm"):
        raise HTTPException(400, "MP4, MOV বা WEBM ভিডিও দিন")
    content = await video.read()
    if not content or len(content) > 100 * 1024 * 1024:
        raise HTTPException(413, "ভিডিও খালি অথবা 100MB-এর বেশি")
    folder = DATA / "media"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{kind}{suffix}"
    target.write_bytes(content)
    st = settings(); st[mapping[kind]] = f"media/{target.name}"; write_json(SETTINGS_FILE, st)
    return {"ok": True, "message": f"{kind} ভিডিও আপলোড হয়েছে। বট Restart করুন।"}

@app.get("/api/logs/{bot_id}")
def logs(bot_id: str, request: Request):
    require_auth(request)
    if not any(x["id"] == bot_id for x in bots()): raise HTTPException(404,"বট পাওয়া যায়নি")
    p = DATA/f"{bot_id}.log"
    if not p.exists(): return {"log":"এখনো কোনো লগ নেই।"}
    with p.open("r",encoding="utf-8",errors="replace") as f:
        f.seek(0,2); size=f.tell(); f.seek(max(0,size-18000)); data=f.read()
    return {"log":data}

@app.get("/api/missions/{bot_id}")
def get_missions(bot_id: str, request: Request):
    require_auth(request)
    if not any(x["id"] == bot_id for x in bots()): raise HTTPException(404,"বট পাওয়া যায়নি")
    p=runtime_dir(bot_id)/"missions.json"
    return {"missions":read_json(p,[])}

@app.put("/api/missions/{bot_id}")
async def set_missions(bot_id: str, request: Request):
    require_auth(request)
    if not any(x["id"] == bot_id for x in bots()): raise HTTPException(404,"বট পাওয়া যায়নি")
    body=await request.json(); ms=body.get("missions")
    if not isinstance(ms,list) or len(ms)>100: raise HTTPException(400,"সর্বোচ্চ ১০০টি Mission দিন")
    write_json(runtime_dir(bot_id)/"missions.json",ms)
    return {"ok":True,"message":"Mission সেভ হয়েছে।"}

HTML = r"""<!doctype html><html lang="bn"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RZKX Control Center</title><link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Hind+Siliguri:wght@400;500;600;700&family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"><style>
:root{--bg:#080b14;--panel:rgba(18,24,40,.78);--line:rgba(148,163,184,.16);--muted:#8994aa;--txt:#edf4ff;--cyan:#38d9ff;--violet:#9b7bff;--green:#36e6a2;--red:#ff6386}*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 12% 0%,#14264a 0,transparent 40%),radial-gradient(ellipse at 100% 80%,#28164c 0,transparent 38%),var(--bg);color:var(--txt);font-family:Inter,'Hind Siliguri',sans-serif;min-height:100vh}button,input,textarea{font:inherit}.shell{max-width:1220px;margin:auto;padding:28px 22px 60px}.top{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:28px}.brand{display:flex;align-items:center;gap:13px}.logo{width:48px;height:48px;border-radius:16px;background:linear-gradient(135deg,#27d9ff,#8060ff);display:grid;place-items:center;color:#07111e;font-weight:900;font-size:19px;box-shadow:0 0 35px #2bcfff38}.brand h1{font-size:20px;margin:0}.brand p{margin:3px 0 0;color:var(--muted);font-size:12px}.pill{border:1px solid var(--line);border-radius:999px;padding:9px 13px;color:#b8c6da;font-size:12px;background:#10182a}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:20px}.stat,.panel,.bot{background:var(--panel);border:1px solid var(--line);border-radius:20px;backdrop-filter:blur(18px);box-shadow:0 14px 44px #0002}.stat{padding:18px}.stat small{color:var(--muted)}.stat strong{display:block;font-size:27px;margin-top:9px}.layout{display:grid;grid-template-columns:1.45fr .85fr;gap:18px}.panel{padding:20px;margin-bottom:18px}.panelhead{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:16px}.panel h2{font-size:16px;margin:0}.muted{color:var(--muted);font-size:12px}.bots{display:grid;gap:12px}.bot{padding:16px;display:flex;align-items:center;justify-content:space-between;gap:14px}.botname{font-weight:700}.botmeta{color:var(--muted);font-size:12px;margin-top:5px}.state{font-size:11px;border-radius:999px;padding:5px 9px;display:inline-block;margin-top:8px;background:#ffffff0b}.state.running{color:var(--green);border:1px solid #36e6a255}.state.stopped{color:#aab4c5;border:1px solid var(--line)}.actions{display:flex;gap:7px;flex-wrap:wrap;justify-content:flex-end}.btn{border:1px solid var(--line);background:#182238;color:var(--txt);padding:9px 12px;border-radius:11px;cursor:pointer;font-size:12px;transition:.18s}.btn:hover{transform:translateY(-1px);border-color:#38d9ff88}.primary{background:linear-gradient(135deg,#2bd7f4,#8b75ff);border:0;color:#07111e;font-weight:800}.danger{color:#ff829b}.field{display:grid;gap:6px;margin:12px 0}.field label{font-size:12px;color:#aebbd0}.field input,.field textarea{width:100%;border:1px solid var(--line);border-radius:11px;padding:11px 12px;color:var(--txt);background:#0a1120;outline:none}.field input:focus,.field textarea:focus{border-color:var(--cyan)}.field textarea{min-height:65px;resize:vertical}.formgrid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.hidden{display:none!important}.login{max-width:390px;margin:12vh auto;padding:26px}.login h2{margin:0 0 7px}.login p{color:var(--muted);font-size:13px}.notice{padding:12px 14px;border:1px solid #38d9ff33;background:#38d9ff0b;border-radius:12px;color:#a8dff0;font-size:12px;margin-bottom:14px}.modal{position:fixed;inset:0;background:#02040bd9;display:grid;place-items:center;padding:16px;z-index:5}.modalbox{width:min(600px,100%);max-height:90vh;overflow:auto;background:#111a2d;border:1px solid var(--line);border-radius:20px;padding:20px}.modalhead{display:flex;justify-content:space-between;align-items:center}.modalhead h2{font-size:17px}.toast{position:fixed;right:20px;bottom:20px;padding:12px 16px;border-radius:12px;background:#1c2940;border:1px solid var(--line);z-index:9;font-size:13px}.empty{text-align:center;padding:30px;color:var(--muted)}pre{white-space:pre-wrap;word-break:break-word;background:#070d19;padding:14px;border-radius:12px;color:#b8c9df;font-size:11px;max-height:55vh;overflow:auto}.footer{color:#69758b;text-align:center;font-size:11px;margin-top:25px}@media(max-width:850px){.layout{grid-template-columns:1fr}.grid{grid-template-columns:repeat(2,1fr)}}@media(max-width:520px){.shell{padding:18px 12px}.top{align-items:flex-start}.bot{align-items:flex-start;flex-direction:column}.actions{justify-content:flex-start}.formgrid{grid-template-columns:1fr}.stat{padding:14px}.stat strong{font-size:22px}}
</style></head><body><section id="login" class="panel login"><div class="brand"><div class="logo">RX</div><div><h1>RZKX CONTROL</h1><p>Secure bot command center</p></div></div><h2 style="margin-top:26px">Admin Login</h2><p>ড্যাশবোর্ডে প্রবেশ করতে Admin Password দিন।</p><div class="field"><label>ADMIN PASSWORD</label><input id="password" type="password" placeholder="আপনার পাসওয়ার্ড"></div><button class="btn primary" style="width:100%" onclick="login()">নিরাপদে প্রবেশ করুন →</button><div id="loginerr" class="muted" style="margin-top:12px"></div></section>
<main id="app" class="shell hidden"><header class="top"><div class="brand"><div class="logo">RX</div><div><h1>RZKX CONTROL CENTER</h1><p>Telegram Bot Fleet • Railway Edition</p></div></div><div style="display:flex;gap:8px;align-items:center"><span class="pill">● PRIVATE ADMIN</span><button class="btn" onclick="logout()">Logout</button></div></header>
<div class="grid"><div class="stat"><small>Total Bots</small><strong id="total">0</strong></div><div class="stat"><small>Running</small><strong id="running" style="color:var(--green)">0</strong></div><div class="stat"><small>Stopped</small><strong id="stopped">0</strong></div><div class="stat"><small>Runtime</small><strong style="font-size:18px">RAILWAY</strong></div></div>
<div class="layout"><div><section class="panel"><div class="panelhead"><div><h2>🤖 Bot Fleet</h2><div class="muted">এক জায়গা থেকে সব বট পরিচালনা করুন</div></div><button class="btn primary" onclick="openAdd()">＋ Add Bot</button></div><div id="bots" class="bots"><div class="empty">Loading…</div></div></section><section class="panel"><div class="panelhead"><div><h2>📜 Live Logs</h2><div class="muted">সর্বশেষ runtime output</div></div><button class="btn" onclick="refreshLogs()">↻ Refresh</button></div><select id="logbot" class="btn" onchange="refreshLogs()"><option value="">Bot নির্বাচন</option></select><pre id="logs">বট নির্বাচন করুন…</pre></section></div>
<div><section class="panel"><div class="panelhead"><h2>⚙️ Global Configuration</h2><button class="btn primary" onclick="saveSettings()">Save</button></div><div class="notice">এখানে পরিবর্তন করলে সংশ্লিষ্ট বট Restart করার পর কার্যকর হবে।</div><div id="settingsform"></div></section><section class="panel"><div class="panelhead"><h2>🧩 Mission Manager</h2><button class="btn primary" onclick="saveMissions()">Save</button></div><div class="field"><label>Bot নির্বাচন</label><select id="missionbot" class="btn" style="width:100%" onchange="loadMissions()"></select></div><div class="field"><label>Mission JSON (একটি channel প্রতি লাইনে নয়; JSON array)</label><textarea id="missionjson" style="min-height:140px;font-family:monospace">[]</textarea></div><div class="muted">Format: [{"id":"1","username":"@channel","title":"Channel"}]</div></section><section class="panel"><div class="panelhead"><h2>🎬 Welcome & Result Videos</h2></div><div class="notice">গ্রুপে নতুন সদস্য join/add হলে Welcome ভিডিও যাবে। Like, Visit, Spam ও API Error-এর জন্য আলাদা ভিডিও দিন।</div><div class="field"><label>Welcome Video</label><input type="file" id="v_welcome" accept="video/*"><button class="btn" onclick="uploadVideo('welcome')">Upload Welcome</button></div><div class="field"><label>Like Result Video</label><input type="file" id="v_like" accept="video/*"><button class="btn" onclick="uploadVideo('like')">Upload Like</button></div><div class="field"><label>Visit Result Video</label><input type="file" id="v_visit" accept="video/*"><button class="btn" onclick="uploadVideo('visit')">Upload Visit</button></div><div class="field"><label>Spam Result Video</label><input type="file" id="v_spam" accept="video/*"><button class="btn" onclick="uploadVideo('spam')">Upload Spam</button></div><div class="field"><label>API Error Video</label><input type="file" id="v_api_error" accept="video/*"><button class="btn" onclick="uploadVideo('api_error')">Upload API Error</button></div></section><section class="panel"><h2>🔐 Railway Setup</h2><p class="muted">Variables: ADMIN_PASSWORD, SESSION_SECRET (32+ chars), API_ID, API_HASH. Persistent Volume mount: /data. Start command: uvicorn dashboard:app --host 0.0.0.0 --port $PORT</p></section></div></div><div class="footer">RZKX CONTROL CENTER • Private administration interface</div></main>
<div id="modal" class="modal hidden"><div class="modalbox"><div class="modalhead"><h2 id="modaltitle">Add Telegram Bot</h2><button class="btn" onclick="closeModal()">✕</button></div><div class="field"><label>Bot Display Name</label><input id="botname" placeholder="My Telegram Bot"></div><div class="field"><label>Bot Username (optional)</label><input id="botuser" placeholder="my_bot"></div><div class="field"><label>Bot Token</label><input id="bottoken" type="password" placeholder="123456:AA..."></div><button class="btn primary" onclick="addBot()">Add Bot</button></div></div><div id="toast" class="toast hidden"></div>
<script>
let state={bots:[],settings:{}};const fields=[['channel_username','Force Join Channel'],['bot_admin_ids','Bot Admin Telegram IDs (comma separated)'],['video_file','Start Video File'],['video_like','Like Success Video'],['video_spam','Spam Success Video'],['video_visit','Visit Success Video'],['video_api_error','API Error Video'],['manual_like_api','Like API URL'],['visit_api','Visit API URL'],['spam_api','Spam API URL']];
async function api(url,opts={}){let r=await fetch(url,{...opts,headers:{'Content-Type':'application/json',...(opts.headers||{})}});let d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||'Request failed');return d}
function toast(t){let x=document.getElementById('toast');x.textContent=t;x.classList.remove('hidden');setTimeout(()=>x.classList.add('hidden'),2800)}
async function login(){try{await api('/api/login',{method:'POST',body:JSON.stringify({password:document.getElementById('password').value})});document.getElementById('login').classList.add('hidden');document.getElementById('app').classList.remove('hidden');await refresh()}catch(e){document.getElementById('loginerr').textContent=e.message}}
async function logout(){await api('/api/logout',{method:'POST'});location.reload()}
async function refresh(){try{state=await api('/api/overview');document.getElementById('login').classList.add('hidden');document.getElementById('app').classList.remove('hidden');render()}catch(e){document.getElementById('login').classList.remove('hidden');document.getElementById('app').classList.add('hidden')}}
function render(){let bs=state.bots;document.getElementById('total').textContent=bs.length;document.getElementById('running').textContent=bs.filter(b=>b.status==='running').length;document.getElementById('stopped').textContent=bs.filter(b=>b.status!=='running').length;document.getElementById('bots').innerHTML=bs.length?bs.map(b=>`<div class="bot"><div><div class="botname">${esc(b.name)}</div><div class="botmeta">@${esc(b.username||'username-not-set')} • ${b.token_hint}</div><span class="state ${b.status}">● ${b.status==='running'?'RUNNING':'STOPPED'}</span></div><div class="actions">${b.status==='running'?`<button class="btn" onclick="act('${b.id}','stop')">■ Stop</button>`:`<button class="btn primary" onclick="act('${b.id}','start')">▶ Start</button>`}<button class="btn" onclick="act('${b.id}','restart')">↻ Restart</button><button class="btn" onclick="editBot('${b.id}')">Edit</button><button class="btn danger" onclick="delBot('${b.id}')">Delete</button></div></div>`).join(''):'<div class="empty">এখনো কোনো Bot যোগ করা হয়নি। Add Bot চাপুন।</div>';let opts=bs.map(b=>`<option value="${b.id}">${esc(b.name)}</option>`).join('');document.getElementById('logbot').innerHTML='<option value="">Bot নির্বাচন</option>'+opts;document.getElementById('missionbot').innerHTML=opts;document.getElementById('settingsform').innerHTML=fields.map(([k,l])=>`<div class="field"><label>${l}</label><input data-setting="${k}" value="${esc(state.settings[k]||'')}"></div>`).join('')}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function openAdd(){document.getElementById('botname').value='';document.getElementById('botuser').value='';document.getElementById('bottoken').value='';document.getElementById('modal').classList.remove('hidden')}
function closeModal(){document.getElementById('modal').classList.add('hidden')}
async function addBot(){try{await api('/api/bots',{method:'POST',body:JSON.stringify({name:botname.value,username:botuser.value,token:bottoken.value})});closeModal();toast('Bot যোগ হয়েছে');await refresh()}catch(e){toast(e.message)}}
async function act(id,a){try{await api(`/api/bots/${id}/${a}`,{method:'POST'});toast('Action complete');await refresh()}catch(e){toast(e.message)}}
async function delBot(id){if(!confirm('এই Bot এবং তার runtime data/logs Delete করবেন?'))return;try{await api('/api/bots/'+id,{method:'DELETE'});toast('Bot deleted');await refresh()}catch(e){toast(e.message)}}
async function editBot(id){let b=state.bots.find(x=>x.id===id);let n=prompt('Bot name',b.name);if(n===null)return;let u=prompt('Bot username',b.username);if(u===null)return;let t=prompt('নতুন Token (ফাঁকা রাখলে অপরিবর্তিত থাকবে)');try{await api('/api/bots/'+id,{method:'PUT',body:JSON.stringify({name:n,username:u,token:t||''})});toast('Bot updated');await refresh()}catch(e){toast(e.message)}}
async function saveSettings(){let v={};document.querySelectorAll('[data-setting]').forEach(x=>v[x.dataset.setting]=x.value);try{let r=await api('/api/settings',{method:'PUT',body:JSON.stringify(v)});toast(r.message)}catch(e){toast(e.message)}}
async function refreshLogs(){let id=logbot.value;if(!id)return;try{let d=await api('/api/logs/'+id);logs.textContent=d.log;logs.scrollTop=logs.scrollHeight}catch(e){toast(e.message)}}
async function loadMissions(){if(!missionbot.value)return;try{let d=await api('/api/missions/'+missionbot.value);missionjson.value=JSON.stringify(d.missions,null,2)}catch(e){toast(e.message)}}
async function uploadVideo(kind){let el=document.getElementById('v_'+kind);if(!el.files.length)return toast('আগে ভিডিও নির্বাচন করুন');let fd=new FormData();fd.append('video',el.files[0]);try{let r=await fetch('/api/videos/'+kind,{method:'POST',body:fd});let x=await r.json();if(!r.ok)throw Error(x.detail||'Upload failed');toast(x.message)}catch(e){toast(e.message)}}
async function saveMissions(){if(!missionbot.value)return toast('Bot নির্বাচন করুন');try{let ms=JSON.parse(missionjson.value);let r=await api('/api/missions/'+missionbot.value,{method:'PUT',body:JSON.stringify({missions:ms})});toast(r.message)}catch(e){toast('JSON ভুল অথবা '+e.message)}}
refresh();
</script></body></html>"""
