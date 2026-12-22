# RZKX Control Center — Railway Edition

বাংলা UI-সহ Private Web Admin Dashboard; মূল RZKZ Telegram bot code-এর ওপর control layer যোগ করা হয়েছে।

## Included
- Admin password login (signed, HttpOnly session cookie)
- Multi-bot add/edit/delete, start/stop/restart
- Process status, per-bot log viewer
- Global bot configuration editor (video names, API endpoints, Force Join channel, Telegram admin IDs)
- Per-bot Mission JSON editor
- Persistent data/runtime directory support
- Railway start configuration

## Railway deployment

1. এই ZIP-টি GitHub repository-তে upload করুন অথবা Railway-তে project source হিসেবে deploy করুন।
2. Railway service-এর **Variables**-এ নিচের মানগুলো যোগ করুন:
   - `ADMIN_PASSWORD` — শক্তিশালী dashboard password
   - `SESSION_SECRET` — কমপক্ষে 32 অক্ষরের random secret
   - `API_ID` — নিজের Telegram API ID
   - `API_HASH` — নিজের Telegram API Hash
3. Railway service-এ একটি **Volume** attach করুন এবং mount path দিন: `/data`
4. Start command:
   `uvicorn dashboard:app --host 0.0.0.0 --port $PORT`
5. Deploy হলে Railway domain খুলে Admin Password দিয়ে login করুন।
6. Add Bot থেকে নতুন bot token দিন। Token শুধু dashboard server-এ সংরক্ষিত থাকবে; UI-তে পুরো token ফেরত দেখানো হয় না।
7. বট চালু করতে Start চাপুন।

## Important behaviour / limits

- প্রতিটি bot আলাদা child process এবং আলাদা `/data/runtime/<bot-id>/` folder-এ চলে। এক bot-এর user/mission/autolike JSON অন্য bot-এর সঙ্গে share হয় না।
- Dashboard process restart হলে enabled bot-গুলো আবার চালু করার চেষ্টা করে।
- Configuration পরিবর্তনের পর bot Restart করুন।
- Mission editor JSON array লেখে। উদাহরণ:
  `[{"id":"1","username":"@yourchannel","title":"Your Channel"}]`
- Dashboard-এর Welcome & Result Videos অংশ থেকে পাঁচটি আলাদা ভিডিও আপলোড করুন: Welcome, Like, Visit, Spam, API Error। নতুন গ্রুপ সদস্য join/add করলে Welcome ভিডিও যাবে; command result-এ Like/Visit/Spam-এর আলাদা ভিডিও ব্যবহার হবে এবং API exception হলে API Error ভিডিও যাবে। আপলোডের পর bot Restart করুন।
- `API_ID` এবং `API_HASH` Telegram developer credentials; নিজের credentials ব্যবহার করুন।
- Railway-তে bot process child process হিসেবে চালানো হচ্ছে। একাধিক bot অনেক বেশি resource ব্যবহার করলে আলাদা Railway service-এ ভাগ করুন।
- Health check: `/` (dashboard HTML)।

## Security — অবশ্যই পড়ুন

আপনার দেওয়া ZIP-এ bot tokens, Telethon `.session` files, payment API key এবং বড় webhook log ছিল। এগুলো **এই নিরাপদ ZIP-এ রাখা হয়নি**। কিন্তু যেহেতু এগুলো upload হয়ে গেছে, ধরে নিন এগুলো exposed:
1. প্রতিটি BotFather bot token revoke/regenerate করুন এবং নতুন token-গুলোই Dashboard-এ দিন।
2. Telegram account-এর Active Sessions পরীক্ষা করে অচেনা session terminate করুন।
3. DeshiPay API key rotate করুন; এই build-এ payment module/key অন্তর্ভুক্ত নেই।
4. Telegram API ID/Hash নতুন/নিরাপদ credentials হিসেবে সেট করুন।
5. `ADMIN_PASSWORD` বা `SESSION_SECRET` কখনো source code-এ লিখবেন না।
6. Railway Volume-এ `/data` mount না করলে redeploy-এ bot registry, settings, logs ও runtime data হারাতে পারেন।

## Local test

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export ADMIN_PASSWORD='change-this-password'
export SESSION_SECRET='replace-with-32-plus-random-characters'
export API_ID='your-api-id'
export API_HASH='your-api-hash'
uvicorn dashboard:app --host 0.0.0.0 --port 8000
```

Windows PowerShell-এ `export`-এর বদলে `$env:NAME="value"` ব্যবহার করুন।


### Credential rotation
আপলোড করা মূল archive-এ live bot tokens, Telethon session files ও payment API key ছিল। নিরাপদ build-এ এগুলো বাদ। পুরোনো token/API key revoke বা rotate করে নতুন token Dashboard-এ দিন। Telegram API_ID/API_HASH Railway Variables-এ রাখুন।


### Termux local dashboard
```bash
pkg update -y && pkg install python -y
cd /storage/emulated/0/Download/RZKZ_Railway_Admin_Dashboard
pip install -r requirements.txt
export ADMIN_PASSWORD='your-strong-password'
export SESSION_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export API_ID='your-api-id'
export API_HASH='your-api-hash'
export DATA_DIR="$PWD/data"
export COOKIE_SECURE=0
uvicorn dashboard:app --host 0.0.0.0 --port 8000
```
Termux-এ একই ফোন থেকে `http://127.0.0.1:8000` খুলুন। Railway-তে `COOKIE_SECURE` সেট করবেন না; HTTPS secure cookie ডিফল্টে চালু থাকবে।
