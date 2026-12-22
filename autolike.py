import json
import os
import requests
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AUTOLIKE_FILE = os.path.join(BASE_DIR, "autolike.json")

LIKE_API = "https://xx-xxx.app/like?uid={uid}&server_name={region}"
AUTOLIKE_COST_PER_DAY = 1  # 1 credit = 1 day

def load_autolike_data():
    try:
        with open(AUTOLIKE_FILE, "r") as f:
            content = f.read().strip()
            if not content:
                 return []
            return json.loads(content)
    except (FileNotFoundError, json.JSONDecodeError):
        return []

def save_autolike_data(data):
    with open(AUTOLIKE_FILE, "w") as f:
        json.dump(data, f, indent=4)

def add_scheduled_like(uid, region, user_id=None, days=None):
    data = load_autolike_data()
    for entry in data:
        if entry["uid"] == uid and entry["region"] == region:
            if days:
                entry["user_id"] = user_id
                if entry.get("expires_at"):
                    try:
                        exp_dt = datetime.fromisoformat(entry["expires_at"])
                    except ValueError:
                        exp_dt = datetime.strptime(entry["expires_at"], "%Y-%m-%d")
                    entry["expires_at"] = (exp_dt + timedelta(days=days)).isoformat()
                else:
                    entry["expires_at"] = (datetime.now() + timedelta(days=days)).isoformat()
                save_autolike_data(data)
                return "extended"
            return "exists"
    entry = {"uid": uid, "region": region, "user_id": user_id, "started_at": datetime.now().isoformat()}
    if days:
        entry["expires_at"] = (datetime.now() + timedelta(days=days)).isoformat()
    data.append(entry)
    save_autolike_data(data)
    return "added"

def remove_scheduled_like(uid, region):
    data = load_autolike_data()
    new_data = [entry for entry in data if not (entry["uid"] == uid and entry["region"] == region)]
    if len(new_data) == len(data):
        return False
    save_autolike_data(new_data)
    return True

def call_api(region, uid):
    url = LIKE_API.format(uid=uid, region=region)
    try:
        response = requests.get(url, timeout=15)
        if response.status_code != 200:
            return "API_ERROR"
        return response.json()
    except Exception:
        return "API_ERROR"

def get_region_from_api(uid):
    try:
        url = f"https://info-psi-sepia.vercel.app/player-info?uid={uid}"
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            region = data.get("basicInfo", {}).get("region", "")
            if region:
                return region.upper()
    except Exception:
        pass
    return "BD"

def check_expired(entry):
    expires_at = entry.get("expires_at")
    if not expires_at:
        return False
    try:
        exp_dt = datetime.fromisoformat(expires_at)
    except ValueError:
        try:
            exp_dt = datetime.strptime(expires_at, "%Y-%m-%d")
        except ValueError:
            return False
    return exp_dt < datetime.now()

def format_autolike_list(data, user_lookup=None):
    if not data:
        return "📋 *AutoLike List Empty*\n\nকোনো UID scheduled নেই।"
    text = "━━━━━━━━━━━━━━━━━━━━━━━\n"
    text += "   📋 *AutoLike List*\n"
    text += "━━━━━━━━━━━━━━━━━━━━━━━\n\n"
    for i, entry in enumerate(data, 1):
        uid = entry.get("uid", "N/A")
        region = entry.get("region", "N/A")
        user_id = entry.get("user_id", "N/A")
        expires_at = entry.get("expires_at")
        if expires_at:
            exp_display = expires_at.split("T")[0] if "T" in expires_at else expires_at
            expiry_text = f"⏳ {exp_display}"
        else:
            expiry_text = "♾️ Permanent"
        user_display = f"`{user_id}`"
        if user_lookup and user_id:
            username = user_lookup(user_id)
            if username:
                user_display = f"@{username}"
        text += f"{i}. 🆔 `{uid}` | 🌐 `{region}`\n"
        text += f"   👤 User: {user_display}\n"
        text += f"   📅 {expiry_text}\n\n"
    text += f"━━━━━━━━━━━━━━━━━━━━━━━\n"
    text += f"মোট: *{len(data)}* টি UID"
    return text
