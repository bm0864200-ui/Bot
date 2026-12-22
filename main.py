from telethon import TelegramClient, events, Button
import requests
import time
import json
import os
import re
import sys
import subprocess
import threading
import asyncio
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import autolike

# ========== Credit system REMOVED — stubs to keep old code from crashing ==========
PLANS = {}
def load_credits(): pass
def get_credits(user_id): return 0
def add_credits(user_id, amount): pass
def use_credit(user_id): return True
def create_payment(*a, **k): return False, "Credit system disabled"
def verify_payment(*a, **k): return False, {}

MANUAL_LIKE_API = os.environ.get('MANUAL_LIKE_API', 'http://127.0.0.1:5000/like?uid={uid}&server_name={region}')     
VISIT_API = os.environ.get('VISIT_API', 'http://127.0.0.1:5000/{region}/{uid}')
SPAM_API = os.environ.get('SPAM_API', 'https://nhd-friend-api-v1.vercel.app/send_requests?uid={uid}&region={region}')

AUTOLIKE_CHANNEL_ID = None  # Admin chat ID (set after bot starts)
AUTOLIKE_GROUP_FILE = 'autolike_group_id.txt'  # File to store group ID

API_ID = int(os.environ.get("API_ID", "0"))
API_HASH = os.environ.get("API_HASH", "")

# ========== 5 SEPARATE VIDEOS (files must be next to main.py) ==========
# 1) /start বা গ্রুপে বট আস্লে স্বাগতম  → VIDEO_FILE
# 2) /like   সাকসেস                      → VIDEO_LIKE
# 3) /spam   (Friend Request) সাকসেস     → VIDEO_SPAM
# 4) /visit  সাকসেস                      → VIDEO_VISIT
# 5) API Error                            → VIDEO_API_ERROR
VIDEO_FILE      = os.environ.get('VIDEO_FILE', 'YASH.mp4')            # /start + welcome
VIDEO_LIKE      = os.environ.get('VIDEO_LIKE', 'HRIDOY.mp4')          # /like success
VIDEO_SPAM      = os.environ.get('VIDEO_SPAM', 'BW_HRIDOY.mp4')       # /spam success (স্পেস দিও না)
VIDEO_VISIT     = os.environ.get('VIDEO_VISIT', 'Visit.mp4')            # /visit success
VIDEO_API_ERROR = os.environ.get('VIDEO_API_ERROR', 'API_ERROR_500.mp4')   # API fail হলে এই ভিডিও
API_ERROR_HTML  = VIDEO_API_ERROR


def load_bot_tokens():
    tokens = []
    if os.environ.get("RZKZ_SINGLE_BOT", "0") == "1":
        token = os.environ.get("BOT_TOKEN", "").strip()
        return [token] if token and ":" in token else []
    env_token = os.environ.get('BOT_TOKEN', '').strip()
    if env_token and ':' in env_token:
        tokens.append(env_token)
    if os.path.exists('bots.txt'):
        with open('bots.txt', 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and ':' in line:
                    if line not in tokens:
                        tokens.append(line)
    return tokens

_tokens = load_bot_tokens()
if API_ID <= 0 or not API_HASH:
    raise SystemExit("Set API_ID and API_HASH environment variables in Railway.")
if not _tokens:
    print("=" * 50)
    print("ERROR: No bot token found!")
    print("Add tokens to bots.txt (one per line) or set BOT_TOKEN env.")
    print("Example bots.txt line:")
    print("123456:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")
    print("=" * 50)
    raise SystemExit(1)

# Primary client (handlers + shared services). Extra bots started later.
_primary_token = _tokens[0]
_session_name = f"bot_session_{_primary_token.split(':')[0]}"
client = TelegramClient(_session_name, API_ID, API_HASH)
client.start(bot_token=_primary_token)
print(f"[bot] Primary bot started (...{_primary_token[-8:]})")
if len(_tokens) > 1:
    print(f"[bot] {len(_tokens)-1} extra bot(s) will start with same features...")


# ---------- AutoLike Group Load/Save Functions ----------
def load_autolike_group():
    global AUTOLIKE_CHANNEL_ID
    try:
        if os.path.exists(AUTOLIKE_GROUP_FILE):
            with open(AUTOLIKE_GROUP_FILE, 'r') as f:
                AUTOLIKE_CHANNEL_ID = int(f.read().strip())
                print(f"[autolike] Loaded group ID: {AUTOLIKE_CHANNEL_ID}")
                return True
        else:
            print("[autolike] No group ID file found")
            return False
    except Exception as e:
        print(f"[autolike] Error loading group ID: {e}")
        AUTOLIKE_CHANNEL_ID = None
        return False

def save_autolike_group(group_id):
    global AUTOLIKE_CHANNEL_ID
    try:
        with open(AUTOLIKE_GROUP_FILE, 'w') as f:
            f.write(str(group_id))
        AUTOLIKE_CHANNEL_ID = group_id
        print(f"[autolike] Saved group ID: {group_id}")
        return True
    except Exception as e:
        print(f"[autolike] Error saving group ID: {e}")
        return False

# ---------- DeshiPay Webhook (auto credit) ----------
WEBHOOK_PORT = 8080
processed_trxs = set()
TRXS_FILE = 'processed_trxs.txt'

def load_processed_trxs():
    global processed_trxs
    try:
        if os.path.exists(TRXS_FILE):
            with open(TRXS_FILE, 'r', encoding='utf-8') as f:
                processed_trxs = {line.strip() for line in f if line.strip()}
    except Exception:
        processed_trxs = set()

def save_processed_trxs():
    try:
        with open(TRXS_FILE, 'w', encoding='utf-8') as f:
            f.write('\n'.join(sorted(processed_trxs)))
    except Exception:
        pass

TUNNEL_URL = ''
AMOUNT_TO_CREDITS = {int(price): int(cred) for cred, price in PLANS.items()}
pending_orders = {}
pay_msg_ids = {}

PAGE_SUCCESS = """<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>পেমেন্ট সফল</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Hind+Siliguri:wght@400;600;700&display=swap" rel="stylesheet">
<style>
  * { margin:0; padding:0; box-sizing:border-box; }
  body { font-family:'Hind Siliguri','Noto Sans Bengali',system-ui,sans-serif;
         min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:#020617; overflow:hidden; position:relative; }
  .aurora { position:fixed; inset:0; z-index:0; filter:blur(90px); opacity:.55;
            animation:auroraMove 14s ease-in-out infinite alternate; }
  .aurora span { position:absolute; border-radius:50%; }
  .aurora .a1 { width:420px; height:420px; background:#10b981; top:-80px; left:-100px; }
  .aurora .a2 { width:360px; height:360px; background:#3b82f6; bottom:-100px; right:-80px;
                animation:auroraMove2 12s ease-in-out infinite alternate; }
  .aurora .a3 { width:280px; height:280px; background:#8b5cf6; top:40%; left:60%;
                animation:auroraMove3 16s ease-in-out infinite alternate; }
  @keyframes auroraMove { 0%{transform:translate(0,0) scale(1);} 100%{transform:translate(60px,40px) scale(1.15);} }
  @keyframes auroraMove2 { 0%{transform:translate(0,0) scale(1);} 100%{transform:translate(-70px,-50px) scale(1.2);} }
  @keyframes auroraMove3 { 0%{transform:translate(0,0) scale(1);} 100%{transform:translate(50px,-60px) scale(.9);} }
  .card { position:relative; z-index:1; background:rgba(15,23,42,0.72);
          backdrop-filter:blur(22px); border:1px solid rgba(148,163,184,0.18);
          border-radius:28px; padding:52px 46px 42px; max-width:430px; width:92%;
          text-align:center; animation:cardIn .7s cubic-bezier(.2,.9,.3,1.2) both;
          box-shadow:0 0 0 1px rgba(255,255,255,.04) inset,
                     0 30px 80px rgba(0,0,0,.6), 0 0 90px rgba(16,185,129,.14); }
  @keyframes cardIn { 0%{opacity:0;transform:translateY(34px) scale(.94);} 100%{opacity:1;transform:translateY(0) scale(1);} }
  .badge { display:inline-flex; align-items:center; gap:8px; background:rgba(16,185,129,.14);
           color:#34d399; border:1px solid rgba(52,211,153,.35); padding:7px 18px;
           border-radius:999px; font-size:13px; font-weight:700; letter-spacing:.6px;
           animation:badgeIn .6s .25s both; }
  @keyframes badgeIn { 0%{opacity:0;transform:translateY(-12px);} 100%{opacity:1;transform:translateY(0);} }
  .ring { position:relative; width:112px; height:112px; margin:30px auto 22px;
          border-radius:50%; background:conic-gradient(from 0deg,#10b981,#34d399,#a7f3d0,#10b981);
          padding:3px; animation:spin 6s linear infinite; box-shadow:0 0 40px rgba(16,185,129,.35); }
  @keyframes spin { to { transform:rotate(360deg); } }
  .ring .core { width:100%; height:100%; border-radius:50%; background:#0b1220;
                display:flex; align-items:center; justify-content:center; position:relative; }
  .ring svg { width:54px; height:54px; }
  .ring .tick { stroke-dasharray:48; stroke-dashoffset:48; animation:tickDraw .7s .35s ease forwards;
                stroke-linecap:round; }
  @keyframes tickDraw { to { stroke-dashoffset:0; } }
  .burst { position:absolute; inset:-18px; pointer-events:none; }
  .burst i { position:absolute; top:50%; left:50%; width:6px; height:6px; border-radius:50%;
             background:#34d399; opacity:0; animation:burstGo .9s ease-out forwards; }
  .burst i:nth-child(1){ transform:rotate(0deg) translateX(56px); animation-delay:.45s; }
  .burst i:nth-child(2){ transform:rotate(45deg) translateX(60px); animation-delay:.5s; }
  .burst i:nth-child(3){ transform:rotate(90deg) translateX(56px); animation-delay:.55s; }
  .burst i:nth-child(4){ transform:rotate(135deg) translateX(60px); animation-delay:.6s; }
  .burst i:nth-child(5){ transform:rotate(180deg) translateX(56px); animation-delay:.65s; }
  .burst i:nth-child(6){ transform:rotate(225deg) translateX(60px); animation-delay:.7s; }
  .burst i:nth-child(7){ transform:rotate(270deg) translateX(56px); animation-delay:.75s; }
  .burst i:nth-child(8){ transform:rotate(315deg) translateX(60px); animation-delay:.8s; }
  @keyframes burstGo { 0%{opacity:.9;transform:scale(1);} 100%{opacity:0;transform:scale(.4);} }
  h1 { color:#f8fafc; font-size:27px; font-weight:700; margin-bottom:10px;
       text-shadow:0 2px 20px rgba(16,185,129,.25); animation:txtIn .6s .5s both; }
  @keyframes txtIn { 0%{opacity:0;transform:translateY(14px);} 100%{opacity:1;transform:translateY(0);} }
  .msg { color:#94a3b8; font-size:15px; line-height:1.8; margin-bottom:24px; animation:txtIn .6s .62s both; }
  .msg strong { color:#e2e8f0; }
  .box { display:flex; flex-direction:column; gap:12px; background:rgba(148,163,184,.07);
         border:1px solid rgba(148,163,184,.16); border-radius:16px; padding:18px 20px;
         margin-bottom:26px; animation:txtIn .6s .74s both; }
  .row { display:flex; align-items:center; justify-content:space-between; font-size:14px; }
  .row .k { color:#64748b; }
  .row .v { color:#e2e8f0; font-weight:700; }
  .status { display:inline-flex; align-items:center; gap:10px; color:#34d399;
            font-size:14px; font-weight:600; animation:txtIn .6s .86s both; }
  .dot { width:9px; height:9px; border-radius:50%; background:#34d399;
         box-shadow:0 0 12px #34d399; animation:pulse 1.3s infinite; }
  @keyframes pulse { 0%,100%{opacity:1;transform:scale(1);} 50%{opacity:.35;transform:scale(.65);} }
  .btn { display:flex; align-items:center; justify-content:center; gap:8px; margin-top:28px;
         padding:14px; border-radius:14px; text-decoration:none; font-size:14.5px; font-weight:700;
         color:#0b1220; background:linear-gradient(135deg,#34d399,#10b981);
         box-shadow:0 10px 28px rgba(16,185,129,.35); transition:transform .18s,box-shadow .18s;
         animation:txtIn .6s .98s both; }
  .btn:hover { transform:translateY(-2px); box-shadow:0 14px 34px rgba(16,185,129,.5); }
  .btn:active { transform:translateY(0); }
  .confetti { position:fixed; top:-12px; z-index:0; width:9px; height:15px; border-radius:2px;
              opacity:.85; animation:fall linear infinite; }
  @keyframes fall { 0%{transform:translateY(0) rotate(0deg);} 100%{transform:translateY(105vh) rotate(720deg);} }
</style>
</head>
<body>
  <div class="aurora"><span class="a1"></span><span class="a2"></span><span class="a3"></span></div>
  <script>
    (function(){
      var c=['#34d399','#fbbf24','#60a5fa','#f472b6','#a78bfa','#f87171'];
      var html='';
      for(var i=0;i<26;i++){
        var l=Math.random()*100, d=(Math.random()*3.5+2.5).toFixed(1), s=(Math.random()*9+5).toFixed(1);
        html+='<i class="confetti" style="left:'+l+'%;animation-duration:'+d+'s;animation-delay:'+s+'s;background:'+c[i%6]+';transform:rotate('+Math.floor(Math.random()*360)+'deg)"></i>';
      }
      document.body.insertAdjacentHTML('afterbegin',html);
    })();
  </script>
  <div class="card">
    <span class="badge">✓ পেমেন্ট সফল</span>
    <div class="ring"><div class="core">
      <span class="burst"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></span>
      <svg viewBox="0 0 52 52"><path class="tick" d="M14 27 L23 35 L39 17" fill="none" stroke="#34d399" stroke-width="6"/></svg>
    </div></div>
    <h1>পেমেন্ট সফল হয়েছে!</h1>
    <div class="msg">আপনার <strong>ক্রেডিট যোগ হচ্ছে</strong> — শীঘ্রই<br>বটে কনফার্মেশন মেসেজ পাবেন।</div>
    <div class="box">
      <div class="row"><span class="k">প্যাকেজ</span><span class="v">ক্রেডিট</span></div>
      <div class="row"><span class="k">পরিমাণ</span><span class="v">Tk</span></div>
      <div class="row"><span class="k">গেটওয়ে</span><span class="v">DeshiPay</span></div>
      <div class="row"><span class="k">সময়</span><span class="v" id="tm"></span></div>
    </div>
    <div class="status"><span class="dot"></span> প্রসেস হচ্ছে, অনুগ্রহ করে অপেক্ষা করুন...</div>
    <a class="btn" href="https://t.me/MustakinXBot">Telegram বটে ফিরে যান</a>
  </div>
  <script>
    (function(){
      var n=new Date();
      document.getElementById('tm').textContent = n.toLocaleDateString('bn-BD',{day:'numeric',month:'long',year:'numeric'})+' • '+n.toLocaleTimeString('bn-BD',{hour:'2-digit',minute:'2-digit'});
    })();
  </script>
</body>
</html>"""

PAGE_NEUTRAL = """<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>দেশি পে</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Hind+Siliguri:wght@400;600;700&display=swap" rel="stylesheet">
<style>
  * { margin:0; padding:0; box-sizing:border-box; }
  body { font-family:'Hind Siliguri','Noto Sans Bengali',system-ui,sans-serif;
         min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:#020617; overflow:hidden; position:relative; }
  .aurora { position:fixed; inset:0; z-index:0; filter:blur(90px); opacity:.5; }
  .aurora span { position:absolute; border-radius:50%; }
  .aurora .a1 { width:380px; height:380px; background:#3b82f6; top:-90px; left:-110px;
                animation:m1 14s ease-in-out infinite alternate; }
  .aurora .a2 { width:340px; height:340px; background:#8b5cf6; bottom:-100px; right:-90px;
                animation:m2 12s ease-in-out infinite alternate; }
  @keyframes m1 { to { transform:translate(60px,40px) scale(1.15); } }
  @keyframes m2 { to { transform:translate(-60px,-50px) scale(1.2); } }
  .card { position:relative; z-index:1; background:rgba(15,23,42,.72); backdrop-filter:blur(22px);
          border:1px solid rgba(148,163,184,.18); border-radius:28px; padding:52px 46px 42px;
          max-width:430px; width:92%; text-align:center;
          box-shadow:0 0 0 1px rgba(255,255,255,.04) inset, 0 30px 80px rgba(0,0,0,.6),
                     0 0 90px rgba(59,130,246,.12); animation:in .7s cubic-bezier(.2,.9,.3,1.2) both; }
  @keyframes in { 0%{opacity:0;transform:translateY(34px) scale(.94);} 100%{opacity:1;transform:translateY(0) scale(1);} }
  .icon { width:100px; height:100px; margin:0 auto 24px; border-radius:50%; padding:3px;
          background:conic-gradient(from 0deg,#60a5fa,#a78bfa,#fbbf24,#60a5fa);
          animation:iconSpin 7s linear infinite; box-shadow:0 0 40px rgba(96,165,250,.3); }
  @keyframes iconSpin { to { transform:rotate(360deg); } }
  .icon .core { width:100%; height:100%; border-radius:50%; background:#0b1220;
                display:flex; align-items:center; justify-content:center; font-size:44px; }
  h1 { color:#f8fafc; font-size:25px; font-weight:700; margin-bottom:12px;
       text-shadow:0 2px 20px rgba(96,165,250,.25); }
  .msg { color:#94a3b8; font-size:15px; line-height:1.8; }
  .footer { margin-top:28px; color:#64748b; font-size:12.5px; border-top:1px solid rgba(148,163,184,.14);
            padding-top:18px; display:flex; align-items:center; justify-content:center; gap:8px; }
  .shield { display:inline-flex; gap:6px; color:#34d399; font-weight:600; font-size:12px; }
</style>
</head>
<body>
  <div class="aurora"><span class="a1"></span><span class="a2"></span></div>
  <div class="card">
    <div class="icon"><div class="core">Tk</div></div>
    <h1>দেশি পে</h1>
    <div class="msg">পেমেন্ট গেটওয়ে অনলাইন আছে<br>বট ব্যবহার করে কেনাকাটা চালিয়ে যান।</div>
    <div class="footer">
      <span class="shield">DeshiPay Secure Payment Gateway</span>
    </div>
  </div>
</body>
</html>"""


def webhook_log(msg):
    try:
        with open('webhook_log.txt', 'a', encoding='utf-8') as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def set_tunnel_url(url):
    global TUNNEL_URL
    TUNNEL_URL = url
    try:
        with open('webhook_url.txt', 'w', encoding='utf-8') as f:
            f.write(url)
        webhook_log(f"[tunnel] URL = {url}")
        print(f"[tunnel] URL = {url}")
    except Exception as e:
        print(f"[tunnel] write failed: {e}")


def start_tunnel():
    def worker():
        while True:
            try:
                if TUNNEL_URL:
                    time.sleep(10)
                    continue
                proc = subprocess.Popen(
                    [os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cloudflared.exe'),
                     'tunnel', '--url', f'http://localhost:{WEBHOOK_PORT}', '--no-autoupdate'],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                for line in proc.stdout:
                    line = line.strip()
                    if line:
                        webhook_log(f"[cloudflared] {line}")
                    m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', line)
                    if m:
                        set_tunnel_url(m.group(0))
                    if TUNNEL_URL:
                        break
            except FileNotFoundError:
                webhook_log("[cloudflared] NOT FOUND - download cloudflared.exe next to bot.py")
                time.sleep(60)
            except Exception as e:
                webhook_log(f"[cloudflared] error: {e}")
                time.sleep(10)
    threading.Thread(target=worker, daemon=True).start()


async def delete_pay_msg(user_id):
    mid = pay_msg_ids.pop(user_id, None)
    if mid is None:
        return
    try:
        await client.delete_messages(user_id, mid)
        webhook_log(f"[pay] payment msg {mid} deleted for user {user_id}")
    except Exception:
        webhook_log(f"[pay] delete failed (msg {mid} user {user_id})")


async def credit_user_from_trx(user_id, trx, amount_hint=None):
    if trx in processed_trxs:
        webhook_log(f"[credit] {trx} already processed, skip")
        return False
    ok, info = verify_payment(trx)
    if not ok:
        webhook_log(f"[verify] FAILED for {trx}: {json.dumps(info, ensure_ascii=False)}")
        return False
    amount = 0
    try:
        amount = float(info.get('amount') or amount_hint or 0)
    except Exception:
        amount = float(amount_hint or 0)
    credits = None
    meta = info.get('metadata') or info.get('meta_data')
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except Exception:
            meta = {}
    if isinstance(meta, dict):
        try:
            credits = meta.get('credits')
            if user_id is None:
                user_id = meta.get('telegram_id')
        except Exception:
            credits = None
    if credits is None:
        credits = AMOUNT_TO_CREDITS.get(round(amount))
    if user_id is None:
        match = None
        best_ts = None
        for uid, ord_info in pending_orders.items():
            if abs(float(ord_info.get('amount', 0)) - amount) < 0.5:
                if best_ts is None or ord_info.get('ts', 0) < best_ts:
                    best_ts = ord_info.get('ts', 0)
                    match = uid
        if match:
            user_id = int(match)
        else:
            webhook_log(f"[credit] no user match for {trx} amount={amount} (pending={list(pending_orders.items())})")
    if credits is None or user_id is None:
        webhook_log(f"[credit] can't determine user/credits for {trx} amount={amount}: {json.dumps(info, ensure_ascii=False)}")
        await notify_admin(f"⚠️ *অটো-ক্রেডিট ব্যর্থ — ম্যানুয়ালি করুন*\n\n🧾 TrxID: `{trx}`\n💰 Amount: ৳{amount}")
        return False
    credits = int(credits)
    user_id = int(user_id)
    pending_orders.pop(str(user_id), None)
    add_credits(user_id, credits)
    processed_trxs.add(trx)
    save_processed_trxs()
    await delete_pay_msg(user_id)
    webhook_log(f"[credit] +{credits} for user {user_id} (trx {trx})")
    buttons = [
        [Button.inline("🎯 Menu", data="back_main"), Button.inline("👍 Like", data="cmd_like")],
    ]
    try:
        await client.send_message(
            int(user_id),
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "   ✅ *পেমেন্ট ভেরিফাইড!* ✅\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "\n"
            f"🧾 *TrxID:* `{trx}`\n"
            f"💰 *অর্থ:* ৳{amount}\n"
            f"📦 *ক্রেডিট:* +{credits}\n"
            "\n"
            f"🎯 *মোট ক্রেডিট:* {get_credits(int(user_id))}\n"
            "\n"
            f"✅ আপনার {credits} ক্রেডিট সফলভাবে যোগ হয়েছে!",
            parse_mode='md', buttons=buttons)
    except Exception as e:
        webhook_log(f"[telegram] send message failed: {e}")
    return True


def handle_deshipay_webhook(data):
    trx = data.get('transactionId') or data.get('transaction_id') or ''
    status = str(data.get('status', '')).lower()
    webhook_log(f"[webhook] received: {json.dumps(data, ensure_ascii=False)}")
    if not trx or trx in processed_trxs or status not in ('completed', 'success'):
        if not trx:
            webhook_log("[webhook] no transactionId in payload")
        elif trx in processed_trxs:
            webhook_log(f"[webhook] {trx} already processed")
        else:
            webhook_log(f"[webhook] status={status!r} ignoring (expect completed/success)")
        return
    user_id = None
    amount_hint = None
    try:
        amount_hint = float(data.get('paymentAmount') or 0)
    except Exception:
        pass
    loop = client.loop
    asyncio.ensure_future(credit_user_from_trx(user_id, trx, amount_hint), loop=loop)


class WebhookHandler(BaseHTTPRequestHandler):
    def _respond(self, code, body, content_type='text/html; charset=utf-8'):
        try:
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body.encode('utf-8'))))
            self.end_headers()
            self.wfile.write(body.encode('utf-8'))
        except Exception:
            pass

    def do_GET(self):
        try:
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            path = parsed.path.rstrip('/')
            log_msg = f"[http] GET {self.path}"
            trx = (query.get('transactionId') or query.get('transaction_id') or [''])[0]
            status = str((query.get('status') or [''])[0]).lower()
            webhook_log(f"{log_msg} trx={trx} status={status}")
            if path.startswith('/s/') and trx:
                try:
                    user_id = int(path.split('/')[-1])
                except Exception:
                    user_id = None
                amount_hint = None
                try:
                    amount_hint = float((query.get('paymentAmount') or ['0'])[0])
                except Exception:
                    pass
                if user_id is not None and status in ('completed', 'success'):
                    loop = client.loop
                    asyncio.run_coroutine_threadsafe(
                        credit_user_from_trx(user_id, trx, amount_hint), loop)
                    self._respond(200, PAGE_SUCCESS)
                else:
                    webhook_log(f"[http] GET /s/ bad params (user_id={user_id}, status={status})")
                    self._respond(200, PAGE_NEUTRAL)
            else:
                self._respond(200, PAGE_NEUTRAL)
        except Exception as e:
            webhook_log(f"[http] GET error: {e}")
            self._respond(500, PAGE_NEUTRAL)

    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(length).decode('utf-8', errors='ignore')
            webhook_log(f"[http] POST {self.path} body={body}")
            try:
                data = json.loads(body)
            except Exception:
                data = {}
                for pair in body.split('&'):
                    if '=' in pair:
                        k, v = pair.split('=', 1)
                        data[k] = v
            webhook_log(f"[http] parsed: {json.dumps(data, ensure_ascii=False)}")
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"received":true}')
            loop = client.loop
            asyncio.run_coroutine_threadsafe(
                handle_deshipay_webhook_async(data), loop)
        except Exception as e:
            webhook_log(f"[http] error: {e}")
            try:
                self.send_response(500)
                self.end_headers()
            except Exception:
                pass

    def log_message(self, *args):
        pass


async def handle_deshipay_webhook_async(data):
    handle_deshipay_webhook(data)


def start_webhook_server():
    try:
        server = HTTPServer(('0.0.0.0', WEBHOOK_PORT), WebhookHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"[webhook] listening on port {WEBHOOK_PORT}")
    except Exception as e:
        print(f"[webhook] failed to start: {e}")


CHANNEL_USERNAME = os.environ.get('CHANNEL_USERNAME', '@ffgamingghor') ## legacy

# ========== ADMIN = only by User ID ==========
# এখানে অ্যাডমিনের টেলিগ্রাম ইউজার আইডি দিন (একাধিক হতে পারে)
ADMIN_IDS = [int(x.strip()) for x in os.environ.get('BOT_ADMIN_IDS', '').split(',') if x.strip().isdigit()]

VERIFIED_FILE = 'verified_users.json'
verified_users = set()

MISSIONS_FILE = 'missions.json'
missions_list = []  # list of {"id": "...", "username": "@channel", "title": "Channel Name"}

def load_verified():
    global verified_users
    if os.path.exists(VERIFIED_FILE):
        try:
            with open(VERIFIED_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                verified_users = set(data)
        except Exception:
            verified_users = set()
    else:
        verified_users = set()

def save_verified():
    try:
        with open(VERIFIED_FILE, 'w', encoding='utf-8') as f:
            json.dump(list(verified_users), f)
    except Exception:
        pass

def load_missions():
    global missions_list
    if os.path.exists(MISSIONS_FILE):
        try:
            with open(MISSIONS_FILE, 'r', encoding='utf-8') as f:
                missions_list = json.load(f)
        except Exception:
            missions_list = []
    else:
        missions_list = []

def save_missions():
    try:
        with open(MISSIONS_FILE, 'w', encoding='utf-8') as f:
            json.dump(missions_list, f, indent=2, ensure_ascii=False)
    except Exception:
        pass

def add_mission(channel_username):
    channel_username = channel_username.strip().lstrip('@')
    for m in missions_list:
        if m.get('username', '').lower() == channel_username.lower():
            return False
    missions_list.append({
        "username": channel_username,
        "title": channel_username
    })
    save_missions()
    return True

def remove_mission(channel_username):
    channel_username = channel_username.strip().lstrip('@').lower()
    global missions_list
    new_list = [m for m in missions_list if m.get('username', '').lower() != channel_username]
    if len(new_list) == len(missions_list):
        return False
    missions_list = new_list
    save_missions()
    return True

async def check_user_joined(user_id, channel_username):
    """Check if user joined a channel/group. Returns True if joined or check fails (to avoid blocking)."""
    try:
        entity = await client.get_entity(channel_username)
        # For channels/groups
        perms = await client.get_permissions(entity, user_id)
        return perms is not None and not getattr(perms, 'has_left', False)
    except Exception as e:
        # If bot is not admin in that channel, we cannot check properly.
        # Fallback: assume not joined so user must press the button.
        print(f"[mission] check failed for {channel_username}: {e}")
        return False

async def get_incomplete_missions(user_id):
    """Return list of missions the user has not completed yet."""
    incomplete = []
    for m in missions_list:
        uname = m.get('username', '')
        if not uname:
            continue
        joined = await check_user_joined(user_id, uname)
        if not joined:
            incomplete.append(m)
    return incomplete

async def is_user_unlocked(user_id, sender=None):
    """True if admin, or already verified, or no missions exist."""
    if sender and is_admin(sender):
        return True
    if user_id in verified_users:
        return True
    if is_authorized(user_id):
        return True
    # If no missions set → everyone is unlocked
    if not missions_list:
        return True
    return False

USERS_FILE = 'users.json'
user_db = {}

def load_users():
    global user_db
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, 'r', encoding='utf-8') as f:
                user_db = json.load(f)
        except Exception:
            user_db = {}
    else:
        user_db = {}

def save_users():
    try:
        with open(USERS_FILE, 'w', encoding='utf-8') as f:
            json.dump(user_db, f, indent=2)
    except Exception:
        pass

# ---------- Authorized Users (admin set kore) ----------
AUTHORIZED_FILE = 'authorized_users.json'
authorized_users = {}  # username -> user_id (None if not yet resolved)

def load_authorized():
    global authorized_users
    if os.path.exists(AUTHORIZED_FILE):
        try:
            with open(AUTHORIZED_FILE, 'r', encoding='utf-8') as f:
                authorized_users = json.load(f)
        except Exception:
            authorized_users = {}
    else:
        authorized_users = {}

def save_authorized():
    try:
        with open(AUTHORIZED_FILE, 'w', encoding='utf-8') as f:
            json.dump(authorized_users, f, indent=2)
    except Exception:
        pass

def is_authorized(user_id):
    uid = str(user_id)
    for info in authorized_users.values():
        if str(info.get('user_id')) == uid and info.get('activated', False):
            return True
    return False

def is_full_access(user_id):
    uid = str(user_id)
    for info in authorized_users.values():
        if str(info.get('user_id')) == uid and info.get('activated', False) and info.get('type') == 'full':
            return True
    return False

def add_authorized(username, user_id=None, activated=False, auth_type='moderator'):
    key = username.lower().lstrip('@')
    authorized_users[key] = {'username': key, 'user_id': user_id, 'activated': activated, 'type': auth_type}
    save_authorized()

def remove_authorized(username):
    key = username.lower().lstrip('@')
    if key in authorized_users:
        del authorized_users[key]
        save_authorized()
        return True
    return False

def register_user(user):
    if not user or not user.id:
        return
    uid = str(user.id)
    if uid not in user_db or user_db[uid].get('username') != (user.username or ''):
        user_db[uid] = {'username': user.username or '', 'name': user.first_name or ''}
        save_users()
    # Auto-activate if user is in authorized_users (from /madd or /set)
    if user.username:
        uname = user.username.lower()
        if uname in authorized_users:
            entry = authorized_users[uname]
            if not entry.get('activated', False):
                entry['user_id'] = user.id
                entry['activated'] = True
                save_authorized()
                return 'activated'
    return None

def find_user_id(target):
    t = str(target).strip().lstrip('@').lower()
    if t.isdigit():
        return int(t), f"@{t}"
    for uid, info in user_db.items():
        if info.get('username', '').lower() == t:
            return int(uid), f"@{t}"
    return None, f"@{t}"

def is_admin(user):
    """Admin check by User ID only."""
    if not user:
        return False
    return getattr(user, 'id', None) in ADMIN_IDS

def is_admin_or_authorized(user):
    if not user:
        return False
    if is_admin(user):
        return True
    if user.id and is_authorized(user.id):
        return True
    return False

async def get_sender(event):
    try:
        return await event.get_sender()
    except Exception:
        return None

async def is_channel_member(user_id):
    try:
        member = await client.get_entity(CHANNEL_USERNAME)
        return True
    except Exception:
        return False

async def verify_user(event):
    sender = await get_sender(event)
    return await is_user_unlocked(event.sender_id, sender)

async def require_channel(chat_id, user):
    """Gate commands behind missions. Returns True if allowed to proceed."""
    if not user:
        return False
    if await is_user_unlocked(user.id, user):
        return True
    # User not unlocked → show missions (only if primary bot)
    return False

async def send_mission_message(event):
    """Send the mission / force-join message with buttons."""
    incomplete = await get_incomplete_missions(event.sender_id)
    if not incomplete and missions_list:
        # All joined → unlock
        verified_users.add(event.sender_id)
        save_verified()
        await event.reply(
            "✅ *সব মিশন কমপ্লিট!* 🎉\n\n"
            "এখন আপনি বট ব্যবহার করতে পারবেন।\n"
            "মেনু থেকে অপশন বেছে নিন 👇",
            parse_mode='md',
            buttons=get_main_menu_buttons()
        )
        return True

    if not missions_list:
        return False

    text = (
        "╔══════════════════════════════╗\n"
        "     🎯 *মিশন কমপ্লিট করুন* 🎯\n"
        "╚══════════════════════════════╝\n\n"
        "বট ব্যবহার করতে নিচের চ্যানেল/গ্রুপে জয়েন হতে হবে:\n\n"
    )
    buttons = []
    for i, m in enumerate(incomplete, 1):
        uname = m.get('username', '')
        title = m.get('title', uname)
        text += f"{i}. @{uname}\n"
        buttons.append([Button.url(f"📢 {i}. @{uname} জয়েন করুন", f"https://t.me/{uname}")])

    text += (
        "\n━━━━━━━━━━━━━━━━━━━━━━━\n"
        "সবগুলোতে জয়েন হওয়ার পর নিচের বাটনে চাপুন 👇"
    )
    buttons.append([Button.inline("✅ আমি জয়েন করেছি", data="check_missions")])
    await event.reply(text, parse_mode='md', buttons=buttons)
    return True


def can_use_command(user_id):
    """No credit system — always allow."""
    return True

async def rate_limit_reply(message):
    # Credit system removed — this should never be called
    await message.reply("⚠️ অস্থায়ী সীমা। একটু পর আবার চেষ্টা করুন।", parse_mode='md')

async def processing_reply(message):
    return await message.reply("⏳ *আপনার অনুরোধ প্রসেস করা হচ্ছে...*", parse_mode='md')

async def send_video_reply(event_or_msg, caption, reply_to=None, video_path=None):
    """Send YASH.mp4 video with caption as the bot reply."""
    try:
        chat_id = event_or_msg.chat_id if hasattr(event_or_msg, 'chat_id') else event_or_msg
        cl = event_or_msg.client if hasattr(event_or_msg, 'client') else client
        selected_video = video_path or VIDEO_FILE
        if os.path.exists(selected_video):
            await cl.send_file(
                chat_id,
                selected_video,
                caption=caption,
                parse_mode='md',
                reply_to=reply_to,
                force_document=False,
            )
            return True
        else:
            # Fallback to text if video missing
            await cl.send_message(chat_id, caption, parse_mode='md', reply_to=reply_to)
            return False
    except Exception as e:
        print(f"[video] send failed: {e}")
        try:
            await client.send_message(chat_id, caption, parse_mode='md', reply_to=reply_to)
        except Exception:
            pass
        return False

def usage_error_text(command, example):
    return f"❌ **ব্যবহার:** `/{command} {{region}} {{uid}}`\nউদাহরণ: `{example}`"



def back_button():
    return [Button.inline("⬅️ মেনুতে ফিরে যান", data="back_main")]


def get_main_menu_buttons():
    return [
        [Button.inline("❤️ Profile Like", data="cmd_like"),
         Button.inline("🌟 Profile Visit", data="cmd_visit")],
        [Button.inline("🔥 Friend Request", data="cmd_spam"),
         Button.inline("📖 Help Guide", data="cmd_help")],
    ]


async def send_main_menu(chat_id):
    text = (
        "╔══════════════════════════════╗\n"
        "     🛠️ *মেইন মেনু* 🛠️\n"
        "╚══════════════════════════════╝\n"
        "\n"
        "*নিচের অপশন থেকে বেছে নিন:* 👇\n"
        "\n"
        "❤️ *Like* → প্রোফাইলে লাইক দেবে\n"
        "🌟 *Visit* → প্রোফাইল ভিজিট করবে\n"
        "🔥 *Spam* → ফ্রেন্ড রিকোয়েস্ট পাঠাবে\n"
        "📖 *Help* → সব কমান্ডের গাইড\n"
        "🔗 *Refer Link* → আপনার রেফার লিংক"
    )
    await client.send_message(chat_id, text, parse_mode='md', buttons=get_main_menu_buttons())


# ========== EVENT HANDLERS ==========

@client.on(events.NewMessage(pattern=r'/start'))
async def handle_start(event):
    sender = await get_sender(event)
    register_user(sender)

    # Only primary bot shows missions / start message (prevent multi-bot spam)
    is_primary = os.environ.get('BOT_IS_PRIMARY', '1') == '1'

    # If missions exist and user not unlocked → show missions (only primary)
    if missions_list and not await is_user_unlocked(event.sender_id, sender):
        if is_primary:
            await send_mission_message(event)
        return

    # Unlocked or no missions → send video + menu (only primary to avoid spam)
    if is_primary or await is_user_unlocked(event.sender_id, sender):
        welcome = (
            "╔══════════════════════════════╗\n"
            "     👋 *স্বাগতম!* 👋\n"
            "╚══════════════════════════════╝\n\n"
            "প্রমোশন বটে আপনাকে স্বাগতম!\n"
            "নিচের মেনু থেকে অপশন বেছে নিন 👇"
        )
        if is_primary and os.path.exists(VIDEO_FILE):
            try:
                await event.client.send_file(
                    event.chat_id,
                    VIDEO_FILE,
                    caption=welcome,
                    parse_mode='md',
                    buttons=get_main_menu_buttons()
                )
            except Exception:
                await send_main_menu(event.chat_id)
        else:
            await send_main_menu(event.chat_id)

@client.on(events.NewMessage(pattern=r'/help'))
async def handle_help(event):
    help_text = (
        "╔══════════════════════════════╗\n"
        "     📖 *কমান্ড গাইড* 📖\n"
        "╚══════════════════════════════╝\n"
        "\n"
        "1️⃣ *লাইক*\n"
        "   ➤ প্রোফাইলে লাইক দেবে\n"
        "   ┌──────────────────────┐\n"
        "   │ /like bd 2559906787 │\n"
        "   └──────────────────────┘\n"
        "\n"
        "2️⃣ *ভিজিট*\n"
        "   ➤ প্রোফাইল ভিজিট করবে\n"
        "   ┌──────────────────────┐\n"
        "   │ /visit bd 2559906787 │\n"
        "   └──────────────────────┘\n"
        "\n"
        "3️⃣ *স্প্যাম*\n"
        "   ➤ ফ্রেন্ড রিকোয়েস্ট পাঠাবে\n"
        "   ┌──────────────────────┐\n"
        "   │ /spam bd 2559906787  │\n"
        "   └──────────────────────┘\n"
        "\n"
        "   🤖 *AutoLike* (অ্যাডমিন + অনুমোদিত)\n"
        "   ➤ অটোলাইক যোগ করবে\n"
        "   ┌──────────────────────┐\n"
        "   │ /autolikeadd BD 123 30│\n"
        "   └──────────────────────┘\n"
        "\n"
        "╔══════════════════════════════╗\n"
        "  ফরম্যাট: /command region uid\n"
        "╚══════════════════════════════╝"
    )
    await event.reply(help_text, parse_mode='md')

@client.on(events.NewMessage(pattern=r'/like'))
async def handle_like(event):
    sender = await get_sender(event)
    if not await require_channel(event.chat_id, sender):
        if os.environ.get('BOT_IS_PRIMARY', '1') == '1':
            await send_mission_message(event)
        return
    if not is_admin(sender) and not can_use_command(event.sender_id):
        await rate_limit_reply(event)
        return
    args = event.text.split()
    if len(args) < 3:
        await event.reply(usage_error_text('like', '/like bd 2559906787'), parse_mode='md')
        return
    region = args[1]
    uid = args[2]
    sent_msg = await processing_reply(event)
    api_url = MANUAL_LIKE_API.format(uid=uid, region=region)
    try:
        response = requests.get(api_url)
        data = response.json()
        name = data.get('PlayerNickname', 'N/A')
        likes_before = data.get('LikesbeforeCommand', '0')
        likes_given = data.get('LikesGivenByAPI', '0')
        likes_after = data.get('LikesafterCommand', '0')
        status = data.get('status', 0)
        template = (
            "╔════════◇◆◇════════╗\n"
            "🎉LIKE SUCCESSFULLY👍 \n"
            "╚════════◇◆◇════════╝\n"
            f"👑 Name: {name}\n"
            f"🕹️ UID: {uid}\n"
            f"🌐 Region: {region.upper()}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"❤️ Likes Before: {likes_before}\n"
            f"🩵 Likes Given: {likes_given}\n"
            f"💚 Likes after: {likes_after}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 Status: {'✅ Success' if str(status) == '1' else '❌ Failed'}"
        )
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, template, reply_to=event.id, video_path=VIDEO_LIKE)
    except Exception as e:
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, f"❌ **API সংযোগ ব্যর্থ!**\n`{str(e)}`", reply_to=event.id, video_path=VIDEO_API_ERROR)

AUTOLIKE_API = "https://xxxxx.vercel.app/like?uid={uid}&server_name={region}"


@client.on(events.NewMessage(pattern=r'/xyz'))
async def handle_xyz(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    args = event.text.split()
    if len(args) < 3:
        await event.reply("❌ *ব্যবহার:* `/xyz {region} {uid}`\n*উদাহরণ:* `/xyz bd 2559906787`", parse_mode='md')
        return
    region = args[1]
    uid = args[2]
    sent_msg = await processing_reply(event)
    api_url = AUTOLIKE_API.format(uid=uid, region=region)
    try:
        response = requests.get(api_url)
        data = response.json()
        name = data.get('PlayerNickname', 'N/A')
        likes_before = data.get('LikesbeforeCommand', '0')
        likes_given = data.get('LikesGivenByAPI', '0')
        likes_after = data.get('LikesafterCommand', '0')
        status = data.get('status', 0)
        template = (
            "╔════════◇◆◇════════╗\n"
            "🎉LIKE SUCCESSFULLY👍 \n"
            "╚════════◇◆◇════════╝\n"
            f"👑 Name: {name}\n"
            f"🕹️ UID: {uid}\n"
            f"🌐 Region: {region.upper()}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"❤️ Likes Before: {likes_before}\n"
            f"🩵 Likes Given: {likes_given}\n"
            f"💚 Likes after: {likes_after}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 Status: {'✅ Success' if str(status) == '1' else '❌ Failed'}"
        )
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, template, reply_to=event.id, video_path=VIDEO_LIKE)
    except Exception as e:
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, f"❌ **API সংযোগ ব্যর্থ!**\n`{str(e)}`", reply_to=event.id, video_path=VIDEO_API_ERROR)

@client.on(events.NewMessage(pattern=r'/visit'))
async def handle_visit(event):
    sender = await get_sender(event)
    if not await require_channel(event.chat_id, sender):
        if os.environ.get('BOT_IS_PRIMARY', '1') == '1':
            await send_mission_message(event)
        return

    if not is_admin(sender) and not can_use_command(event.sender_id):
        await rate_limit_reply(event)
        return
    args = event.text.split()
    if len(args) < 3:
        await event.reply(usage_error_text('visit', '/visit bd 9228089790'), parse_mode='md')
        return
    region = args[1].lower()
    uid = args[2]
    sent_msg = await processing_reply(event)
    api_url = VISIT_API.format(region=region, uid=uid)
    try:
        response = requests.get(api_url)
        data = response.json()
        name = data.get('nickname', 'N/A')
        u_id = data.get('uid', uid)
        region_resp = data.get('region', region.upper())
        likes = data.get('likes', '0')
        level = data.get('level', 'N/A')
        success = data.get('success', 'N/A')
        fail = data.get('fail', 0)
        template = (
            "╔════════◇◆◇════════╗\n"
            "🌟VISIT SUCCESSFULLY👍 \n"
            "╚════════◇◆◇════════╝\n"
            f"👑 Name: {name}\n"
            f"🕹️ UID: {u_id}\n"
            f"🌐 Region: {region_resp}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"❤️ Likes: {likes}\n"
            f"🌟 Level: {level}\n"
            f"✅ Success: {success}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 Status: {'✅ Success' if str(fail) == '0' else '❌ Failed'}"
        )
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, template, reply_to=event.id, video_path=VIDEO_VISIT)
    except Exception as e:
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, f"❌ **API সংযোগ ব্যর্থ!**\n`{str(e)}`", reply_to=event.id, video_path=VIDEO_API_ERROR)

@client.on(events.NewMessage(pattern=r'/spam'))
async def handle_spam(event):
    sender = await get_sender(event)
    if not await require_channel(event.chat_id, sender):
        if os.environ.get('BOT_IS_PRIMARY', '1') == '1':
            await send_mission_message(event)
        return
    if not is_admin(sender) and not can_use_command(event.sender_id):
        await rate_limit_reply(event)
        return
    args = event.text.split()
    if len(args) < 3:
        await event.reply(usage_error_text('spam', '/spam bd 7054518044'), parse_mode='md')
        return
    region = args[1].lower()

    uid = args[2]
    sent_msg = await processing_reply(event)
    api_url = SPAM_API.format(uid=uid, region=region)
    try:
        response = requests.get(api_url)
        data = response.json()
        name = data.get('player_name', 'N/A')
        u_id = data.get('uid', uid)
        region_resp = data.get('region', region)
        success = data.get('success', '0')
        failed = data.get('failed', '0')
        status = data.get('status', 0)
        template = (
            "╔════════◇◆◇════════╗\n"
            "🔥 REQUESTS SENT👍 \n"
            "╚════════◇◆◇════════╝\n"
            f"👑 Name: {name}\n"
            f"🕹️ UID: {u_id}\n"
            f"🌐 Region: {region_resp.upper()}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ Success: {success}\n"
            f"❌ Failed: {failed}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 Status: {'✅ Success' if str(status) == '1' else '⚠️ Partial / Check API'}"
        )
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, template, reply_to=event.id, video_path=VIDEO_SPAM)
    except Exception as e:
        try:
            await sent_msg.delete()
        except Exception:
            pass
        await send_video_reply(event, f"❌ **API সংযোগ ব্যর্থ!**\n`{str(e)}`", reply_to=event.id, video_path=VIDEO_API_ERROR)

@client.on(events.NewMessage(pattern=r'/myref'))
async def handle_myref(event):
    try:
        me = await client.get_me()
        username = me.username
    except Exception:
        return
    user_id = event.sender_id
    ref_link = f"https://t.me/{username}?start={user_id}"
    text = (
        "╔══════════════════════════════╗\n"
        "   🔗 *আপনার রেফার লিংক* 🔗\n"
        "╚══════════════════════════════╝\n"
        "\n"
        "ফ্রেন্ডদের invite করুন 👇\n"

        f"`{ref_link}`\n"
        "\n"
        "লিংকটি শেয়ার করলে বন্ধু গুলোও বট ব্যবহার করতে পারবে ✅"
    )
    buttons = [[Button.url("📤 রেফার লিংক শেয়ার করুন", f"https://t.me/share/url?url={ref_link}&text={username} বট ব্যবহার করুন!")]]
    await event.reply(text, parse_mode='md', buttons=buttons)


pending_trx = {}
pending_approvals = {}
approval_counter = 1
admin_chat_id = None


@client.on(events.CallbackQuery)
async def handle_callback(event):
    data = event.data.decode('utf-8')
    chat_id = event.chat_id
    sender = await get_sender(event)

    if data == "check_missions":
        await event.answer("চেক করা হচ্ছে...")
        incomplete = await get_incomplete_missions(event.sender_id)
        if not incomplete:
            verified_users.add(event.sender_id)
            save_verified()
            try:
                await event.delete()
            except Exception:
                pass
            await client.send_message(
                chat_id,
                "✅ *সব মিশন কমপ্লিট!* 🎉\n\n"
                "এখন আপনি বট ব্যবহার করতে পারবেন।\n"
                "মেনু থেকে অপশন বেছে নিন 👇",
                parse_mode='md',
                buttons=get_main_menu_buttons()
            )
        else:
            names = ", ".join([f"@{m['username']}" for m in incomplete])
            await event.answer(f"এখনো জয়েন করেননি: {names}", alert=True)
        return

    if data == "verify_channel":
        verified_users.add(event.sender_id)
        save_verified()
        await event.answer("✅ ভেরিফাইড!")
        try:
            await event.delete()
        except Exception:
            pass
        await client.send_message(chat_id, "*✅ ভেরিফাইড!* এখন মেনু থেকে অপশন বেছে নিন 👇", parse_mode='md')
        await send_main_menu(chat_id)
        return

    if data == "cmd_like":
        text = (
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "   ❤️ *লাইক কমান্ড* ❤️\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "\n"
            "প্রোফাইলে লাইক দেবে ✅\n"
            "\n"
            "📝 *ব্যবহার:*\n"
            "`/like {region} {uid}`\n"
            "\n"
            "*উদাহরণ:*\n"
            "`/like bd 2559906787`\n"
            "\n"
            "➡️ কমান্ডটি সরাসরি টাইপ করে পাঠান"
        )
        await event.edit(text, parse_mode='md', buttons=back_button())

    elif data == "cmd_visit":
        text = (
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "   🌟 *ভিজিট কমান্ড* 🌟\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "\n"
            "প্রোফাইল ভিজিট করবে ✅\n"
            "\n"
            "📝 *ব্যবহার:*\n"
            "`/visit {region} {uid}`\n"
            "\n"
            "*উদাহরণ:*\n"
            "`/visit bd 9228089790`\n"
            "\n"
            "➡️ কমান্ডটি সরাসরি টাইপ করে পাঠান"
        )
        await event.edit(text, parse_mode='md', buttons=back_button())

    elif data == "cmd_spam":
        text = (
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "   🔥 *স্প্যাম কমান্ড* 🔥\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "\n"
            "ফ্রেন্ড রিকোয়েস্ট পাঠাবে ✅\n"
            "\n"
            "📝 *ব্যবহার:*\n"
            "`/spam {region} {uid}`\n"
            "\n"
            "*উদাহরণ:*\n"
            "`/spam bd 7054518044`\n"
            "\n"
            "➡️ কমান্ডটি সরাসরি টাইপ করে পাঠান"
        )
        await event.edit(text, parse_mode='md', buttons=back_button())

    elif data == "cmd_help":
        text = (
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "   📖 *কমান্ড তালিকা* 📖\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "\n"
            "1️⃣ ❤️ *লাইক* — প্রোফাইলে লাইক\n"
            "2️⃣ 🌟 *ভিজিট* — প্রোফাইল ভিজিট\n"
            "3️⃣ 🔥 *স্প্যাম* — ফ্রেন্ড রিকোয়েস্ট\n"
            "\n"
            "✍️ *ফরম্যাট:*\n"
            "`/command region uid`\n"
            "\n"
            "*উদাহরণ:*\n"
            "`/like bd 2559906787`"
        )
        await event.edit(text, parse_mode='md', buttons=back_button())

    elif data == "cmd_buy":
        text = (
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "   💳 *ক্রেডিট কিনুন* 💳\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "\n"
            "প্যাকেজ বেছে নিন 👇\n"
            "\n"
            "⓵ ১ ক্রেডিট → ৳১২\n"
            "⓶ ২ ক্রেডিট → ৳২০\n"
            "⓷ ৫ ক্রেডিট → ৳৫০\n"
            "⓸ ১০ ক্রেডিট → ৳৯৫\n"
            "⓹ ২০ ক্রেডিট → ৳১৮০\n"
            "⓺ ৩০ ক্রেডিট → ৳৩৪০\n"
            "\n"
            "💳 পেমেন্ট: বিকাশ/নগদ (সরাসরি নম্বরে)"
        )
        buttons = []
        for credits, price in PLANS.items():
            buttons.append([Button.inline(f"🔹 {credits} ক্রেডিট - ৳{price}", data=f"buy_{credits}")])
        buttons.append([Button.inline("⬅️ মেনুতে ফিরে যান", data="back_main")])
        await event.edit(text, parse_mode='md', buttons=buttons)

    elif data.startswith("buy_"):
        credits = int(data.split("_")[1])
        price = PLANS[credits]
        await event.answer(f"💰 ৳{price} পেমেন্ট লিংক তৈরি হচ্ছে...")
        try:
            await event.edit("*⏳ পেমেন্ট লিংক তৈরি হচ্ছে...*", parse_mode='md')
        except Exception:
            pass
        ok, result = await asyncio.to_thread(create_payment, event.sender_id, credits, price)
        if ok:
            pay_url = result
            pending_trx[chat_id] = credits
            pending_orders[str(event.sender_id)] = {'amount': float(price), 'ts': time.time()}
            text = (
                "━━━━━━━━━━━━━━━━━━━━━━━\n"
                "   💳 *পেমেন্ট করুন* 💳\n"
                "━━━━━━━━━━━━━━━━━━━━━━━\n"
                "\n"
                f"📦 *প্যাকেজ:* {credits} ক্রেডিট\n"
                f"💰 *দাম:* ৳{price}\n"
                "\n"
                "💡 *DeshiPay পেমেন্ট পেজে* বিকাশ/নগদ দিয়ে পেমেন্ট করুন 👇\n"
                "\n"
                f"[🟢 পেমেন্ট পেজ খুলুন]({pay_url})\n"
                "\n"
                "✅ পেমেন্ট সফল হলেই *ক্রেডিট অটো যোগ* হয়ে যাবে —\n"
                "✋ কোনো TrxID দেওয়ার দরকার নেই, বটে ফিরেও আসতে হবে না!"
            )
            buttons = [
                [Button.url("💳 পেমেন্ট লিংক", pay_url)],
                [Button.inline("⬅️ মেনুতে ফিরে যান", data="back_main")],
            ]
            await event.edit(text, parse_mode='md', buttons=buttons)
            pay_msg_ids[event.sender_id] = event.message_id
            webhook_log(f"[pay] payment msg {event.message_id} tracked for user {event.sender_id}")
        else:
            await event.edit(f"⚠️ *পেমেন্ট লিংক তৈরি ব্যর্থ*\n`{result}`", parse_mode='md')

    elif data == "cmd_check":
        used = user_usage.get(event.sender_id, [])
        now = time.time()
        active = [t for t in used if now - t < LIMIT_WINDOW]
        purchased = get_credits(event.sender_id)
        if is_admin(sender):
            credit_text = f"♾️ *আনলিমিটেড* (অ্যাডমিন)\n💳 *লাইভ ব্যালেন্স:* {purchased} টি"
        else:
            free_remaining = MAX_COMMANDS - len(active)
            if free_remaining > 0:
                credit_text = f"✅ *ফ্রি:* {free_remaining} টি (আজকের)\n💳 *প্যাকেজ:* {purchased} টি"
            else:
                credit_text = f"❌ *ফ্রি:* ব্যবহার হয়ে গেছে\n💳 *প্যাকেজ:* {purchased} টি\n\n💡 প্যাকেজ কেনা থাকলে ওটা ব্যবহার হবে, শেষ হলে 💳 Buy Credit এ যান"
        text = (
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "   📊 *ক্রেডিট চেক* 📊\n"
            "━━━━━━━━━━━━━━━━━━━━━━━\n"
            "\n"
            f"🎯 *আপনার ক্রেডিট:*\n{credit_text}"
        )
        await event.edit(text, parse_mode='md', buttons=back_button())

    elif data == "cmd_start":
        await send_main_menu(chat_id)

    elif data == "cmd_myref":
        try:
            await event.delete()
        except Exception:
            pass
        try:
            me = await client.get_me()
            username = me.username
        except Exception:
            return
        user_id = event.sender_id
        ref_link = f"https://t.me/{username}?start={user_id}"
        text = (
            "╔══════════════════════════════╗\n"
            "   🔗 *আপনার রেফার লিংক* 🔗\n"
            "╚══════════════════════════════╝\n"
            "\n"
            "ফ্রেন্ডদের invite করুন 👇\n"
            f"`{ref_link}`\n"
            "\n"
            "লিংকটি শেয়ার করলে বন্ধু গুলোও বট ব্যবহার করতে পারবে ✅"
        )
        buttons = [[Button.url("📤 রেফার লিংক শেয়ার করুন", f"https://t.me/share/url?url={ref_link}&text={username} বট ব্যবহার করুন!")]]
        await client.send_message(chat_id, text, parse_mode='md', buttons=buttons)

    elif data == "back_main":
        text = (
            "╔══════════════════════════════╗\n"
            "     🛠️ *মেইন মেনু* 🛠️\n"
            "╚══════════════════════════════╝\n"
            "\n"
            "*নিচের অপশন থেকে বেছে নিন:* 👇\n"
            "\n"
            "❤️ *Like* → প্রোফাইলে লাইক দেবে\n"
            "🌟 *Visit* → প্রোফাইল ভিজিট করবে\n"
            "🔥 *Spam* → ফ্রেন্ড রিকোয়েস্ট পাঠাবে\n"
            "📖 *Help* → সব কমান্ডের গাইড\n"
            "🔗 *Refer Link* → আপনার রেফার লিংক"
        )
        await event.edit(text, parse_mode='md', buttons=get_main_menu_buttons())

    elif data.startswith(('aprv_', 'rjct_')):
        await handle_approval(event, data)


async def notify_admin(text, buttons=None):
    if admin_chat_id:
        try:
            await client.send_message(admin_chat_id, text, parse_mode='md', buttons=buttons)
            return True
        except Exception:
            pass
    return False


@client.on(events.NewMessage(func=lambda m: not m.text.startswith('/') and m.is_private))
async def handle_trx(event):
    global approval_counter
    chat_id = event.chat_id
    trx = event.text.strip()
    sender = await get_sender(event)
    credits = pending_trx.pop(chat_id, None)
    if credits is None:
        return
    sent = await event.reply("⏳ *পেমেন্ট যাচাই হচ্ছে...*\n\nDeshiPay-তে TrxID চেক করা হচ্ছে...", parse_mode='md')
    ok, data = await asyncio.to_thread(verify_payment, trx)
    if ok:
        add_credits(event.sender_id, credits)
        await delete_pay_msg(event.sender_id)
        buttons = [
            [Button.inline("🎯 Menu", data="back_main"),
             Button.inline("👍 Like", data="cmd_like")],
            [Button.inline("💳 Buy Credit", data="cmd_buy"),
             Button.inline("📊 Check Credit", data="cmd_check")],
        ]
        await sent.edit(
            f"━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"   ✅ *পেমেন্ট ভেরিফাইড!* ✅\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"\n"
            f"🧾 *TrxID:* `{trx}`\n"
            f"💰 *অর্থ:* ৳{data.get('amount', 'N/A')}\n"
            f"📦 *ক্রেডিট:* +{credits}\n"
            f"\n"
            f"🎯 *মোট ক্রেডিট:* {get_credits(event.sender_id)}\n"
            f"\n"
            f"✅ আপনার {credits} ক্রেডিট সফলভাবে যোগ হয়েছে!",
            parse_mode='md', buttons=buttons)
        webhook_log(f"[trx] auto-verified via DeshiPay: {trx} +{credits} user {event.sender_id}")
        return
    await sent.edit(
        "*⏳ DeshiPay-তে TrxID পাওয়া যায়নি।*\n\n"
        "অ্যাডমিন ভেরিফিকেশনে পাঠানো হচ্ছে...",
        parse_mode='md')
    approval_id = approval_counter
    approval_counter += 1
    pending_approvals[approval_id] = {
        'user_id': event.sender_id,
        'chat_id': chat_id,
        'credits': credits,
        'trx': trx,
        'msg_id': sent.id,
        'user_name': getattr(sender, 'first_name', None) or 'ইউজার',
    }
    buttons = [
        [Button.inline("✅ Approve", data=f"aprv_{approval_id}"),
         Button.inline("❌ Reject", data=f"rjct_{approval_id}")],
    ]
    admin_text = (
        "🔔 *নতুন পেমেন্ট রিকোয়েস্ট!*\n"
        "━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"\n"
        f"👤 *User:* {getattr(sender, 'first_name', None) or 'ইউজার'} (@{getattr(sender, 'username', None) or '-'})\n"
        f"🆔 *User ID:* `{event.sender_id}`\n"
        f"📦 *ক্রেডিট:* +{credits}\n"
        f"📝 *TrxID:* `{trx}`\n"
        f"⚠️ *DeshiPay-তে পাওয়া যায়নি*\n"
        f"\n"
        f"টাকা পেয়েছেন কিনা দেখে Approve/Reject করুন 👇"
    )
    if not await notify_admin(admin_text, buttons):
        webhook_log(f"[approval] {approval_id} created but admin not notified (no admin_chat_id)")


async def handle_approval(event, data):
    global admin_chat_id
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.answer("❌ শুধু অ্যাডমিন!")
        return
    admin_chat_id = event.chat_id
    action, aid_str = data.split('_', 1)
    approval_id = int(aid_str)
    info = pending_approvals.pop(approval_id, None)
    if info is None:
        await event.answer("⚠️ রিকোয়েস্ট আগেই প্রসেস করা হয়েছে")
        try:
            await event.edit("⚠️ রিকোয়েস্ট আগেই প্রসেস করা হয়েছে")
        except Exception:
            pass
        return
    if action == 'aprv':
        add_credits(info['user_id'], info['credits'])
        await delete_pay_msg(info['user_id'])
        await event.answer("✅ আপপ্রুভড! ক্রেডিট যোগ হয়েছে")
        try:
            await event.edit(
                f"✅ *আপপ্রুভড!*\n"
                f"👤 User: @{getattr(sender, 'username', None) or '-'}\n"
                f"🧾 TrxID: `{info['trx']}`\n"
                f"📦 ক্রেডিট: +{info['credits']}\n"
                f"\n"
                f"✔️ {info['credits']} ক্রেডিট যোগ হয়ে গেছে।",
                parse_mode='md')
        except Exception:
            pass
        buttons = [
            [Button.inline("🎯 Menu", data="back_main"),
             Button.inline("👍 Like", data="cmd_like")],
            [Button.inline("💳 Buy Credit", data="cmd_buy"),
             Button.inline("📊 Check Credit", data="cmd_check")],
        ]
        try:
            await client.send_message(
                info['chat_id'],
                f"━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"   ✅ *পেমেন্ট ভেরিফাইড!* ✅\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"\n"
                f"🧾 *TrxID:* `{info['trx']}`\n"
                f"📦 *ক্রেডিট:* +{info['credits']}\n"
                f"\n"
                f"🎯 *মোট ক্রেডিট:* {get_credits(info['user_id'])}\n"
                f"\n"
                f"✅ আপনার {info['credits']} ক্রেডিট সফলভাবে যোগ হয়েছে!",
                parse_mode='md', buttons=buttons)
        except Exception as e:
            webhook_log(f"[approval] user notify failed: {e}")
    else:
        await event.answer("❌ রিজেক্ট করা হয়েছে")
        try:
            await event.edit(
                f"❌ *রিজেক্ট করা হয়েছে*\n"
                f"👤 User: @{getattr(sender, 'username', None) or '-'}\n"
                f"🧾 TrxID: `{info['trx']}`",
                parse_mode='md')
        except Exception:
            pass
        buttons = [
            [Button.inline("🔄 আবার TrxID পাঠান", data="cmd_buy")],
            [Button.inline("⬅️ মেনুতে ফিরে যান", data="back_main")],
        ]
        try:
            await client.send_message(
                info['chat_id'],
                f"❌ *পেমেন্ট রিজেক্ট করা হয়েছে*\n"
                f"\n"
                f"🧾 *TrxID:* `{info['trx']}`\n"
                f"\n"
                f"TrxID টা সঠিক কিনা দেখে আবার পাঠান, অথবা অ্যাডমিনের সাথে যোগাযোগ করুন।",
                parse_mode='md', buttons=buttons)
        except Exception as e:
            webhook_log(f"[approval] user reject notify failed: {e}")


@client.on(events.NewMessage(pattern=r'/admin'))
async def handle_admin_help(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        return
    text = (
        "┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓\n"
        "┃        🛡️ *অ্যাডমিন প্যানেল*  🛡️       ┃\n"
        "┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛\n"
        "\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "       📋 *সকল কমান্ড তালিকা*\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "\n"
        "*— 🚀 বেসিক কমান্ড (সবাই ব্যবহার করতে পারবে) —*\n"
        "```\n"
        "/start          → বট শুরু\n"
        "/help           → কমান্ড গাইড\n"
        "/like bd 123    → লাইক দেবে\n"
        "/visit bd 123   → ভিজিট করবে\n"
        "/spam bd 123    → স্প্যাম পাঠাবে\n"
        "/myref          → রেফারেল কোড\n"
        "```\n"
        "\n"
        "*— 🔐 অনুমোদন (অ্যাডমিন) —*\n"
        "```\n"
        "/set @user      → অনুমতি দিন\n"
        "/unset @user    → অনুমতি বাতিল\n"
        "/setlist        → তালিকা দেখুন\n"
        "```\n"
        "\n"
        "*— 🎯 মিশন / Force Join (অ্যাডমিন) —*\n"
        "```\n"
        "/addmission @ch → মিশন যোগ\n"
        "/removemission @ch → মিশন মুছুন\n"
        "/listmission    → মিশন লিস্ট\n"
        "```\n"
        "মিশন থাকলে ইউজার জয়েন করে আনলক করবে।\n"
        "মিশন না থাকলে সবাই ফ্রি ব্যবহার করতে পারবে।\n"
        "\n"
        "*— 👥 মডারেটর (শুধু অ্যাডমিন) —*\n"
        "```\n"
        "/madd @user     → মডারেটর যোগ\n"
        "/mremove @user  → মডারেটর বাতিল\n"
        "/mlist          → মডারেটর তালিকা\n"
        "```\n"
        "\n"
        "*— 💰 ক্রেডিট ব্যবস্থাপনা (শুধু অ্যাডমিন + Full Access) —*\n"
        "```\n"
        "/check @user    → ক্রেডিট দেখুন\n"
        "/give @user 5   → ক্রেডিট দিন\n"
        "/take @user 2   → ক্রেডিট কমান\n"
        "```\n"
        "\n"
        "*— 🤖 AutoLike (অ্যাডমিন + মডারেটর) —*\n"
        "```\n"
        "/autolikeadd BD 123 30\n"
        "              → অটোলাইক যোগ (30 দিন)\n"
        "              → ১ ক্রেডিট = ১ দিন\n"
        "/autolikeremove BD 123\n"
        "              → অটোলাইক মুছুন\n"
        "/alist  → তালিকা দেখুন\n"
        "```\n"
        "\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "⚙️ *নোট:*\n"
        "• `/set` দিলে সব অনুমতি পাবে (Full Access)\n"
        "• `/madd` দিলে শুধু autolike কমান্ড পাবে\n"
        "• `/madd` দিলে permanent autolike পাবে না\n"
        "• AutoLike এ credit অটো কাটবে"
    )
    await event.reply(text, parse_mode='md')


# ========== MISSION (Force Join) Admin Commands ==========
@client.on(events.NewMessage(pattern=r'/addmission'))
async def handle_addmission(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    args = event.text.split(maxsplit=1)
    if len(args) < 2:
        await event.reply("⚠️ ব্যবহার: `/addmission @channelusername`\nউদাহরণ: `/addmission @mychannel`", parse_mode='md')
        return
    ch = args[1].strip()
    if add_mission(ch):
        await event.reply(f"✅ মিশন যোগ হয়েছে: `@{ch.lstrip('@')}`\n\nএখন ইউজারদের এই চ্যানেলে জয়েন হতে হবে।", parse_mode='md')
    else:
        await event.reply(f"⚠️ `@{ch.lstrip('@')}` আগে থেকেই মিশনে আছে।", parse_mode='md')

@client.on(events.NewMessage(pattern=r'/removemission'))
async def handle_removemission(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    args = event.text.split(maxsplit=1)
    if len(args) < 2:
        await event.reply("⚠️ ব্যবহার: `/removemission @channelusername`", parse_mode='md')
        return
    ch = args[1].strip()
    if remove_mission(ch):
        await event.reply(f"✅ মিশন মুছে ফেলা হয়েছে: `@{ch.lstrip('@')}`", parse_mode='md')
    else:
        await event.reply(f"❌ `@{ch.lstrip('@')}` মিশন লিস্টে নেই।", parse_mode='md')

@client.on(events.NewMessage(pattern=r'/listmission'))
async def handle_listmission(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    if not missions_list:
        await event.reply("📋 *মিশন লিস্ট খালি!*\n\nমিশন না থাকলে সবাই বট ব্যবহার করতে পারবে।", parse_mode='md')
        return
    text = "📋 *বর্তমান মিশন লিস্ট:*\n\n"
    for i, m in enumerate(missions_list, 1):
        text += f"{i}. @{m.get('username')}\n"
    text += "\nমিশন মুছতে: `/removemission @username`"
    await event.reply(text, parse_mode='md')


@client.on(events.NewMessage(pattern=r'/setautogroup'))
async def set_autogroup(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    
    global AUTOLIKE_CHANNEL_ID
    group_id = event.chat_id
    
    if save_autolike_group(group_id):
        await event.reply(
            f"✅ *AutoLike গ্রুপ সেট করা হয়েছে!*\n\n"
            f"🆔 *Group ID:* `{group_id}`\n"
            f"📌 *এখন থেকে সব AutoLike নোটিফিকেশন এই গ্রুপে যাবে*",
            parse_mode='md'
        )
    else:
        await event.reply("❌ *গ্রুপ সেট করতে ব্যর্থ!*", parse_mode='md')


@client.on(events.NewMessage(pattern=r'/set'))
async def handle_set(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        return
    parts = event.text.split()
    if len(parts) < 2:
        await event.reply("⚠️ ব্যবহার: `/set @username`\nযেমন: `/set @friend123`")
        return
    username = parts[1].lstrip('@')
    if not username:
        await event.reply("⚠️ সঠিক username দিন।")
        return
    uid, _ = find_user_id(username)
    add_authorized(username, uid, activated=True, auth_type='full')
    if uid:
        await event.reply(
            f"✅ *অনুমোদিত!*\n\n"
            f"👤 *ব্যবহারকারী:* @{username}\n"
            f"🆔 *ID:* `{uid}`\n\n"
            f"এখন এই ইউজার বটের সব কমান্ড ব্যবহার করতে পারবে।\n"
            f"📌 *অনুমতি:* সব কমান্ড + Credit Give/Take",
            parse_mode='md')
    else:
        await event.reply(
            f"✅ *অনুমোদিত!*\n\n"
            f"👤 *ব্যবহারকারী:* @{username}\n\n"
            f"ইউজার যখন প্রথমবার /start দিবে, তখন ID সেভ হয়ে যাবে।",
            parse_mode='md')


@client.on(events.NewMessage(pattern=r'/unset'))
async def handle_unset(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        return
    parts = event.text.split()
    if len(parts) < 2:
        await event.reply("⚠️ ব্যবহার: `/unset @username`\nযেমন: `/unset @friend123`")
        return
    username = parts[1].lstrip('@')
    if remove_authorized(username):
        await event.reply(
            f"✅ *বাতিল করা হয়েছে!*\n\n"
            f"👤 *ব্যবহারকারী:* @{username}\n\n"
            f"এখন এই ইউজার বট ব্যবহার করতে পারবে না।",
            parse_mode='md')
    else:
        await event.reply(f"❌ @{username} অনুমোদিত তালিকায় নেই।")


@client.on(events.NewMessage(pattern=r'/setlist'))
async def handle_setlist(event):
    sender = await get_sender(event)
    if not is_admin_or_authorized(sender):
        return
    if not authorized_users:
        await event.reply("📋 *অনুমোদিত তালিকা খালি!*", parse_mode='md')
        return
    text = (
        "╔══════════════════════════════╗\n"
        "   📋 *অনুমোদিত ব্যবহারকারী* 📋\n"
        "╚══════════════════════════════╝\n\n"
    )
    for i, (uname, info) in enumerate(authorized_users.items(), 1):
        uid = info.get('user_id', 'N/A')
        text += f"{i}. @{uname} (ID: `{uid}`)\n"
    text += (
        f"\nমোট: *{len(authorized_users)}* জন\n"
        "\n"
        "➕ Add: `/set @username`\n"
        "➖ Remove: `/unset @username`"
    )
    await event.reply(text, parse_mode='md')

# ========== MODERATOR COMMANDS (/madd, /mremove, /mlist) ==========

@client.on(events.NewMessage(pattern=r'/madd'))
async def handle_madd(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    parts = event.text.split()
    if len(parts) < 2:
        await event.reply("⚠️ ব্যবহার: `/madd @username`\nযেমন: `/madd @friend123`")
        return
    username = parts[1].lstrip('@')
    if not username:
        await event.reply("⚠️ সঠিক username দিন।")
        return
    uid, _ = find_user_id(username)
    add_authorized(username, uid, activated=False, auth_type='moderator')
    if uid:
        await event.reply(
            f"✅ *মডারেটর যোগ হয়েছে!*\n\n"
            f"👤 *ব্যবহারকারী:* @{username}\n"
            f"🆔 *ID:* `{uid}`\n\n"
            f"⚠️ ইউজার যখন /start দিবে, তখন অ্যাক্টিভ হবে।\n"
            f"📌 *অনুমতি:* শুধু Autolike Commands\n"
            f"❌ *নেই:* Credit Give/Take",
            parse_mode='md')
    else:
        await event.reply(
            f"✅ *মডারেটর যোগ হয়েছে!*\n\n"
            f"👤 *ব্যবহারকারী:* @{username}\n\n"
            f"⚠️ ইউজার যখন /start দিবে, তখন অ্যাক্টিভ হবে।\n"
            f"📌 *অনুমতি:* শুধু Autolike Commands\n"
            f"❌ *নেই:* Credit Give/Take",
            parse_mode='md')


@client.on(events.NewMessage(pattern=r'/mremove'))
async def handle_mremove(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    parts = event.text.split()
    if len(parts) < 2:
        await event.reply("⚠️ ব্যবহার: `/mremove @username`\nযেমন: `/mremove @friend123`")
        return
    username = parts[1].lstrip('@')
    if remove_authorized(username):
        await event.reply(
            f"✅ *মডারেটর বাতিল করা হয়েছে!*\n\n"
            f"👤 *ব্যবহারকারী:* @{username}\n\n"
            f"এখন এই ইউজার autolike কমান্ড ব্যবহার করতে পারবে না।",
            parse_mode='md')
    else:
        await event.reply(f"❌ @{username} মডারেটর তালিকায় নেই।")


@client.on(events.NewMessage(pattern=r'/mlist'))
async def handle_mlist(event):
    sender = await get_sender(event)
    if not is_admin(sender):
        await event.reply("❌ *শুধু অ্যাডমিন!*", parse_mode='md')
        return
    moderators = {k: v for k, v in authorized_users.items() if v.get('type') == 'moderator'}
    if not moderators:
        await event.reply("📋 *মডারেটর তালিকা খালি!*", parse_mode='md')
        return
    text = (
        "╔══════════════════════════════╗\n"
        "   📋 *মডারেটর তালিকা* 📋\n"
        "╚══════════════════════════════╝\n\n"
    )
    for i, (uname, info) in enumerate(moderators.items(), 1):
        uid = info.get('user_id', 'N/A')
        status = "✅" if info.get('activated') else "⏳"
        text += f"{i}. @{uname} (ID: `{uid}`) {status}\n"
    text += (
        f"\nমোট: *{len(moderators)}* জন\n"
        "\n"
        "➕ Add: `/madd @username`\n"
        "➖ Remove: `/mremove @username`"
    )
    await event.reply(text, parse_mode='md')


@client.on(events.NewMessage(pattern=r'/check'))
async def handle_check(event):
    sender = await get_sender(event)
    if not is_admin_or_authorized(sender):
        return
    parts = event.text.split()
    if len(parts) < 2:
        await event.reply("⚠️ ব্যবহার: `/check @username`")
        return
    uid, name = find_user_id(parts[1])
    if uid is None:
        await event.reply(f"❌ `{name}` পাওয়া যায়নি — user আগে বট start করে নিন")
        return
    info = user_db.get(str(uid), {})
    display = f"@{info.get('username') or name.lstrip('@')}"
    credits = get_credits(uid)
    text = (
        "╔══════════════════════════╗\n"
        "   👤 *ক্রেডিট চেক* 👤\n"
        "╚══════════════════════════╝\n"
        "\n"
        f"🧑‍💻 *User:* {display}\n"
        f"🆔 *ID:* `{uid}`\n"
        f"💰 *ক্রেডিট:* `{credits}`\n"
        "\n"
        "➖ ➕ দেওয়ার জন্য: `/give @user 5` বা `/take @user 2`"
    )
    await event.reply(text, parse_mode='md')


@client.on(events.NewMessage(pattern=r'/(give|take)'))
async def handle_give_take(event):
    sender = await get_sender(event)
    if not is_admin(sender) and not (sender and is_full_access(sender.id)):
        await event.reply("❌ *শুধু অ্যাডমিন বা Full Access ব্যবহারকারী credit দিতে/নিতে পারবে!*", parse_mode='md')
        return
    parts = event.text.split()
    if len(parts) < 3 or not parts[2].isdigit():
        cmd = parts[0].lstrip('/')
        await event.reply(f"⚠️ ব্যবহার: `/{cmd} @username পরিমাণ`\nযেমন: `/{cmd} @user 5`")
        return
    uid, name = find_user_id(parts[1])
    if uid is None:
        await event.reply(f"❌ `{name}` পাওয়া যায়নি — user আগে বট start করে নিন")
        return
    amount = int(parts[2])
    if amount <= 0:
        await event.reply("⚠️ পরিমাণ ০-এর বেশি হতে হবে")
        return
    info = user_db.get(str(uid), {})
    display = f"@{info.get('username') or name.lstrip('@')}"
    cmd = parts[0].lstrip('/')
    if cmd == 'give':
        add_credits(uid, amount)
        sign = '+'
        verb = "যোগ করা হয়েছে"
    else:
        cur = get_credits(uid)
        add_credits(uid, -min(amount, cur))
        sign = '-'
        verb = "কমানো হয়েছে"
    new_balance = get_credits(uid)
    text = (
        "╔══════════════════════════╗\n"
        f"   💰 *ক্রেডিট {sign} {amount}* 💰\n"
        "╚══════════════════════════╝\n"
        "\n"
        f"🧑‍💻 *User:* {display}\n"
        f"🆔 *ID:* `{uid}`\n"
        f"📦 *কমাণ্ড:* `{cmd}`\n"
        f"✅ {amount} ক্রেডিট {verb}\n"
        "\n"
        f"💰 *নতুন ব্যালেন্স:* `{new_balance}`"
    )
    await event.reply(text, parse_mode='md')


# ========== AUTOLIKE COMMANDS ==========

@client.on(events.NewMessage(pattern=r'/autolikeadd'))
async def handle_autolike_add(event):
    sender = await get_sender(event)
    if not is_admin(sender) and not (sender and is_authorized(sender.id)):
        await event.reply("❌ *শুধু অ্যাডমিন বা মডারেটর autolike যোগ করতে পারবে!*", parse_mode='md')
        return
    
    # Note: AUTOLIKE_CHANNEL_ID is now managed globally via /setautogroup command
    # No need to set it here anymore
    
    args = event.text.split()
    if len(args) < 3:
        await event.reply(
            "❌ *ব্যবহার:* `/autolikeadd {region} {uid} {days}`\n"
            "*উদাহরণ:* `/autolikeadd BD 123456789 30`\n\n"
            "*দাম:* ১ ক্রেডিট = ১ দিন\n"
            "*days ছাড়লে:* ♾️ Permanent (ফ্রি)",
            parse_mode='md'
        )
        return
    region = args[1].upper()
    uid = args[2]
    days = int(args[3]) if len(args) > 3 and args[3].isdigit() else None
    if days and days <= 0:
        await event.reply("❌ *Days ০-এর বেশি হতে হবে!*", parse_mode='md')
        return
    if not days and not is_admin(sender):
        await event.reply(
            "❌ *শুধু অ্যাডমিন permanent autolike যোগ করতে পারবে!*\n\n"
            "💡 আপনি দিন নির্ধারণ করে autolike যোগ করতে পারবে:\n"
            "`/autolikeadd BD 123 30` (30 দিন)",
            parse_mode='md'
        )
        return

    user_id = event.sender_id
    username = getattr(sender, 'username', None) or ''
    display_name = getattr(sender, 'first_name', None) or 'ইউজার'

    # Credit deduction for paid autolike
    if days:
        cost = days * autolike.AUTOLIKE_COST_PER_DAY
        current_credits = get_credits(user_id)
        if current_credits < cost:
            can_get = current_credits  # how many days user can afford
            await event.reply(
                f"❌ *ক্রেডিট অপর্যাপ্ত!*\n\n"
                f"আপনি *{days} দিনের* অটোলাইক যোগ করতে চাইছেন,\n"
                f"কিন্তু আপনার অ্যাকাউন্টে মাত্র *{current_credits} ক্রেডিট* আছে।\n\n"
                f"📦 *প্রয়োজন:* {cost} ক্রেডিট ({days} দিন)\n"
                f"💰 *আপনার ব্যালেন্স:* {current_credits} ক্রেডিট\n\n"
                f"💡 অ্যাডমিনের সাথে যোগাযোগ করুন।",
                parse_mode='md'
            )
            return
        # Deduct credits
        add_credits(user_id, -cost)

    result = autolike.add_scheduled_like(uid, region, user_id, days)

    # Build username display
    user_display = f"@{username}" if username else f"`{user_id}`"

    if result == "added":
        if days:
            exp_date = (datetime.now() + timedelta(days=days)).strftime('%Y-%m-%d')
            msg = (
                f"✅ *UID `{uid}` auto-like তে যোগ হয়েছে!*\n\n"
                f"🌐 Region: `{region}`\n"
                f"⏳ Expires: `{exp_date}` ({days} দিন)\n"
                f"👤 Requested by: {user_display}\n"
            )
            # Show credit deduction message
            remaining = get_credits(user_id)
            msg += (
                f"\n"
                f"╔══════════════════════════╗\n"
                f"   💰 *ক্রেডিট - {cost}* 💰\n"
                f"╚══════════════════════════╝\n"
                f"🧑‍💻 *User:* {user_display}\n"
                f"🆔 *ID:* `{user_id}`\n"
                f"✅ {cost} ক্রেডিট কাটা হয়েছে\n"
                f"💰 *নতুন ব্যালেন্স:* {remaining}"
            )
        else:
            msg = (
                f"✅ *UID `{uid}` auto-like তে যোগ হয়েছে!*\n\n"
                f"🌐 Region: `{region}`\n"
                f"♾️ Expires: Permanent\n"
                f"👤 Requested by: {user_display}"
            )
        await event.reply(msg, parse_mode='md')
    elif result == "extended":
        data = autolike.load_autolike_data()
        entry = next((e for e in data if e["uid"] == uid and e["region"] == region), None)
        exp = entry.get("expires_at") if entry else None
        exp_display = exp.split("T")[0] if exp and "T" in exp else exp
        msg = (
            f"✅ *UID `{uid}` আগেই আছে — expiry extend হয়েছে!*\n\n"
            f"⏳ New expiry: `{exp_display}`\n"
            f"➕ Added: `{days}` days\n"
            f"👤 Requested by: {user_display}"
        )
        if days:
            remaining = get_credits(user_id)
            msg += (
                f"\n"
                f"╔══════════════════════════╗\n"
                f"   💰 *ক্রেডিট - {cost}* 💰\n"
                f"╚══════════════════════════╝\n"
                f"🧑‍💻 *User:* {user_display}\n"
                f"🆔 *ID:* `{user_id}`\n"
                f"✅ {cost} ক্রেডিট কাটা হয়েছে\n"
                f"💰 *নতুন ব্যালেন্স:* {remaining}"
            )
        await event.reply(msg, parse_mode='md')
    else:
        await event.reply(
            f"ℹ️ *UID `{uid}` আগেই scheduled আছে (region: `{region}`)*\n"
            f"Extend করতে `/autolikeadd {region} {uid} {{days}}` ব্যবহার করুন।",
            parse_mode='md'
        )


@client.on(events.NewMessage(pattern=r'/autolikeremove'))
async def handle_autolike_remove(event):
    sender = await get_sender(event)
    if not is_admin(sender) and not (sender and is_authorized(sender.id)):
        await event.reply("❌ *শুধু অ্যাডমিন বা মডারেটর autolike মুছতে পারবে!*", parse_mode='md')
        return
    args = event.text.split()
    if len(args) < 3:
        await event.reply(
            "❌ *ব্যবহার:* `/autolikeremove {region} {uid}`\n"
            "*উদাহরণ:* `/autolikeremove BD 123456789`",
            parse_mode='md'
        )
        return
    region = args[1].upper()
    uid = args[2]
    success = autolike.remove_scheduled_like(uid, region)
    if success:
        await event.reply(
            f"✅ *UID `{uid}` auto-like তালিকা থেকে মুছে ফেলা হয়েছে!*\n🌐 Region: `{region}`",
            parse_mode='md'
        )
    else:
        await event.reply(
            f"⚠️ *UID `{uid}` (region: `{region}`) তালিকায় নেই।*",
            parse_mode='md'
        )


@client.on(events.NewMessage(pattern=r'/alist'))
async def handle_autolike_list(event):
    sender = await get_sender(event)
    if not is_admin(sender) and not (sender and is_authorized(sender.id)):
        await event.reply("❌ *শুধু অ্যাডমিন বা মডারেটর autolike list দেখতে পারবে!*", parse_mode='md')
        return
    data = autolike.load_autolike_data()
    text = autolike.format_autolike_list(data, user_lookup=lambda uid: user_db.get(str(uid), {}).get('username', ''))
    await event.reply(text, parse_mode='md')


# ========== AUTOLIKE SCHEDULER ==========

async def autolike_scheduler():
    print("[autolike] Scheduler started — checking every 30s, runs at 04:01 BD time")
    while True:
        try:
            now = datetime.utcnow() + timedelta(hours=6)  # BD time
            if now.hour == 4 and now.minute == 1:
                await process_autolikes()
                await asyncio.sleep(60)
            else:
                await asyncio.sleep(30)
        except Exception as e:
            print(f"[autolike] Scheduler error: {e}")
            await asyncio.sleep(30)


async def process_autolikes():
    global AUTOLIKE_CHANNEL_ID
    
    # Check if group is set
    if AUTOLIKE_CHANNEL_ID is None:
        print("[autolike] No group ID set. Use /setautogroup to set one.")
        return
    
    data = autolike.load_autolike_data()
    if not data:
        return

    to_remove = []

    for entry in data:
        uid = entry["uid"]
        region = entry["region"]
        user_id = entry.get("user_id")
        expires_at = entry.get("expires_at")

        # Resolve username from user_id
        user_display = ""
        if user_id:
            info = user_db.get(str(user_id), {})
            username = info.get('username', '')
            if username:
                user_display = f"👤 Requested by: @{username}\n"
            else:
                user_display = f"👤 Requested by: `{user_id}`\n"

        # Check expiry
        if expires_at and not entry.get("notified"):
            if autolike.check_expired(entry):
                started_at = entry.get("started_at")
                try:
                    exp_dt = datetime.fromisoformat(expires_at)
                except ValueError:
                    exp_dt = datetime.strptime(expires_at, "%Y-%m-%d")
                try:
                    start_dt = datetime.fromisoformat(started_at) if started_at else exp_dt - timedelta(days=30)
                except ValueError:
                    start_dt = exp_dt - timedelta(days=30)
                duration_days = (exp_dt - start_dt).days
                text = (
                    "━━━━━━━━━━━━━━━━━━━━━━━\n"
                    "⏰ *Auto-Like Expired!*\n"
                    "━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                    f"🆔 UID: `{uid}`\n"
                    f"🌐 Region: `{region}`\n"
                    f"📅 Duration: `{duration_days} days`\n"
                    f"▶️ Started: `{start_dt.strftime('%Y-%m-%d')}`\n"
                    f"⏹️ Expired: `{exp_dt.strftime('%Y-%m-%d')}`\n\n"
                    f"{user_display}"
                )
                try:
                    await client.send_message(AUTOLIKE_CHANNEL_ID, text, parse_mode='md')
                except Exception as e:
                    print(f"[autolike] Failed to send expiry message: {e}")
                entry["notified"] = True
                to_remove.append(entry)
                continue

        # Call like API
        response = autolike.call_api(region, uid)
        if response == "API_ERROR" or not isinstance(response, dict):
            print(f"[autolike] Failed for UID {uid} region {region}")
            continue

        player_name = response.get('PlayerNickname', 'Unknown Player')
        likes_before = response.get('LikesbeforeCommand', '0')
        likes_after = response.get('LikesafterCommand', '0')
        likes_given = int(response.get('LikesGivenByAPI', 0))
        uid_response = response.get('UID', uid)

        exp_display = expires_at.split("T")[0] if expires_at and "T" in (expires_at or "") else expires_at
        expiry_text = f"⏳ Expires: `{exp_display}`" if expires_at else "♾️ Permanent"

        if response.get("status") == 1 and likes_given > 0:
            text = (
                "━━━━━━━━━━━━━━━━━━━━━━━\n"
                "✅ *Auto-Like Sent!*\n"
                "━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"👤 Name: `{player_name}`\n"
                f"🆔 UID: `{uid_response}`\n"
                f"🌐 Region: `{region}`\n\n"
                f"❤️ Before: `{likes_before}`\n"
                f"🩵 Given: `{likes_given}`\n"
                f"💚 After: `{likes_after}`\n\n"
                f"{expiry_text}\n"
                f"{user_display}"
                f"━━━━━━━━━━━━━━━━━━━━━━━"
            )
        else:
            text = (
                "━━━━━━━━━━━━━━━━━━━━━━━\n"
                "⚠️ *Auto-Like Failed!*\n"
                "━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"👤 Name: `{player_name}`\n"
                f"🆔 UID: `{uid_response}`\n"
                f"🌐 Region: `{region}`\n\n"
                f"📌 Reason: Max Likes Reached / Error\n"
                f"{expiry_text}\n"
                f"{user_display}"
                "━━━━━━━━━━━━━━━━━━━━━━━"
            )

        try:
            await client.send_message(AUTOLIKE_CHANNEL_ID, text, parse_mode='md')
        except Exception as e:
            print(f"[autolike] Failed to send message: {e}")

    # Remove expired entries
    for entry in to_remove:
        data.remove(entry)
    if to_remove:
        autolike.save_autolike_data(data)


@client.on(events.ChatAction)
async def handle_new_member(event):
    if event.user_joined or event.user_added:
        user = await event.get_user()
        if user and user.id == (await client.get_me()).id:
            return
        name = user.first_name if user else "ইউজার"
        text = (
            "╔══════════════════════════════╗\n"
            f"     👋 *স্বাগতম, {name}!*\n"
            "╚══════════════════════════════╝\n"
            "\n"
            "🤖 HRIDOY বটে আপনাকে স্বাগতম!*\n"
            "FREE FIRE 👇"
        )
        if os.path.isfile(VIDEO_FILE):
            try:
                await event.client.send_file(event.chat_id, VIDEO_FILE, caption=text,
                    parse_mode='md', buttons=get_main_menu_buttons())
            except Exception as exc:
                print(f"[welcome] video send failed: {exc}")
                await client.send_message(event.chat_id, text, parse_mode='md', buttons=get_main_menu_buttons())
        else:
            await client.send_message(event.chat_id, text, parse_mode='md', buttons=get_main_menu_buttons())


if __name__ == "__main__":
    load_credits()
    load_users()
    load_processed_trxs()
    load_authorized()
    load_verified()
    load_missions()
    load_autolike_group()  # Load the saved group ID
    print("Bot is now online...")
    print(f"[mission] Loaded {len(missions_list)} mission(s)")
    print(f"[autolike] Current group ID: {AUTOLIKE_CHANNEL_ID}")

    # Only primary process runs tunnel + webhook (shared)
    is_primary = os.environ.get('BOT_IS_PRIMARY', '1') == '1'
    if is_primary:
        start_tunnel()
        start_webhook_server()
        # Launch extra bots as separate processes (supports 30+ easily)
        extra_tokens = _tokens[1:]
        for idx, tok in enumerate(extra_tokens, start=1):
            env = os.environ.copy()
            env['BOT_TOKEN'] = tok
            env['BOT_IS_PRIMARY'] = '0'  # skip tunnel/webhook
            try:
                # Windows: use CREATE_NEW_CONSOLE if available, else just spawn
                kwargs = {}
                if os.name == 'nt':
                    kwargs['creationflags'] = subprocess.CREATE_NEW_CONSOLE
                subprocess.Popen(
                    [sys.executable, os.path.abspath(__file__)],
                    env=env,
                    cwd=os.path.dirname(os.path.abspath(__file__)) or '.',
                    **kwargs
                )
                print(f"[bot] Launched extra bot #{idx} (...{tok[-8:]})")
            except Exception as e:
                print(f"[bot] Failed to launch extra bot #{idx}: {e}")
        if extra_tokens:
            print(f"[bot] Total bots running: {len(_tokens)} (primary + {len(extra_tokens)} extras)")

    client.loop.create_task(autolike_scheduler())
    client.run_until_disconnected()
