import os
import json
import re
import subprocess
import psutil
import socket
import sys
import hashlib
import secrets
import time
import zipfile
import shutil
import threading
import requests
from datetime import datetime, timedelta, timezone
from flask import Flask, send_from_directory, request, jsonify, session, redirect, url_for, make_response, send_file
from huggingface_hub import HfApi, hf_hub_download

# ==================== imports from app.py ====================
import jwt
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
import binascii
import urllib3
import warnings
import RemoveFriend_Req_pb2
from byte import Encrypt_ID, encrypt_api
import data_pb2
import uid_generator_pb2
import my_pb2
import output_pb2

# -----------------------------
# Security Warnings Disable
# -----------------------------
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore", category=UserWarning, message="Unverified HTTPS request")

# ==================== End imports from app.py ====================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_DIR = os.path.join(BASE_DIR, "USERS")
BOT_TEMPLATE_DIR = os.path.join(os.path.dirname(BASE_DIR), "bot_template")
os.makedirs(USERS_DIR, exist_ok=True)

BOT_TEMPLATE_REVISION = "2026-12-30-folder-runtime-r7"
BOT_TEMPLATE_RUNTIME_FILES = ['main.py', 'core.py', 'codec.py', 'packets.py', 'auth.py', 'api.py', 'commands.py', 'connections.py', 'music_player.py', 'requirements.txt', 'Dockerfile']
BOT_TEMPLATE_LEGACY_HASHES = {'main.py': 'ee767af5ca406f29cdf7626c5330f9bb93943f5a89acde3ff272d2b40b9eea5b', 'core.py': '294ef7d9926c28c59949f61ab5f0607bab82e8d6645ede0c69308a7ee3959cac', 'codec.py': '310e0f1119514b329559ef4328b672ae008bdd35f14cd56fce31e4dcf789aa47', 'packets.py': '7275eb89a322b1d722f30e8f88e8356e798370b5d5a9457410f5b2f848783671', 'auth.py': '0fc33d52019fd23fc0c41e459d296989bfe4f085bfabb3cd46926e65c371fa6d', 'api.py': '4d3d81a9a9c06677f47c9a22324a97f05c21ce64ae06440c7924e22fe7de85d6', 'commands.py': '21c024044739b7393e817b3e183766d5b9af68f1229271dd4389365df16e1bc4', 'connections.py': '1006b74deee0ded0dba46ff86ee58626a7297c013fec9d314eca30714021b83e', 'music_player.py': 'a933c2245d27f93296abccc17d0186c0028a9712b6cdd8a3ef42edef4b9b3250', 'requirements.txt': '92eb3257a38c13bbce0de02cf5e00aebfae5d331a0b738ac613fde0b839d0526', 'Dockerfile': '65604b5ffcb34febdc878351e98e5e22c17e34d2a9a364bfa769d4c1bda1cdb0', 'Pb2/DEcwHisPErMsG_pb2.py': '01ae3a3d4728e075aeb54cd342facda0868b9b52572561dc5956186cabb5ecc8', 'Pb2/MajoRLoGinrEq_pb2.py': '38c5d427dab1d5b9af0b098b8f4e70a0ef557e2b49cd66d92c2278a2432c938a', 'Pb2/MajoRLoGinrEs_pb2.py': '79997eb637a9270b3c0f20d431e0c055d9505cc50fcab1465532fdd11dcb0640', 'Pb2/PorTs_pb2.py': '462a21afb20d554fa0d5da73ff118f2e849c8427443f21e37e907b85ed8abd6f', 'Pb2/RemoveFriend_Req_pb2.py': 'b6cf15588f1634c24e5c642263a6af8e0045f17ae0aa67d5a63201d043139b37', 'Pb2/Team_msg_pb2.py': 'cec44e0443cfad28fabb71b6a951f0748266bf4909847d8eaf979265e8baa322', 'Pb2/__init__.py': 'd2c8105be28864c52ef77253032fd890f63bf58aa84030073512eb6e7dd8c130', 'Pb2/auth.zip': '4d677ae9eb3209755ffb2cae3607a2c546728bdf5108ef4574d567e92b35c426', 'Pb2/sQ_pb2.py': '605abac4782db70d1092373d75e806d4f50d5308e7f9907abf2667d478acd823'}
BOT_STARTING = set()
BOT_STARTING_LOCK = threading.Lock()


def _read_template_revision_marker(marker_path):
    try:
        with open(marker_path, "r", encoding="utf-8") as marker_file:
            return marker_file.read().strip()
    except FileNotFoundError:
        return ""


def sync_managed_bot_template(bot_path, log_file=None):
    """Update only a bot proven byte-identical to the uploaded legacy template."""
    marker = os.path.join(bot_path, ".sk7_template_revision")
    marker_value = _read_template_revision_marker(marker)
    if marker_value == BOT_TEMPLATE_REVISION:
        return "current"

    if not os.path.isdir(BOT_TEMPLATE_DIR):
        raise FileNotFoundError(f"Canonical bot_template folder missing: {BOT_TEMPLATE_DIR}")

    # These markers were written only by the managed SK7 updater. Accept r4/r5/r6
    # once so existing managed bots migrate to r7; keep unknown markers protected.
    if marker_value in {"2026-12-30-folder-runtime-r4", "2026-12-30-folder-runtime-r5", "2026-12-30-folder-runtime-r6"}:
        required_files = ("main.py", "commands.py", "connections.py", "packets.py", "core.py", "music_player.py")
        if not all(os.path.isfile(os.path.join(bot_path, name)) for name in required_files):
            return "custom-or-unrecognized"
    elif marker_value:
        return "custom-or-unrecognized"
    else:
        # No marker: update only a bot that exactly matches the original
        # uploaded template. Modified/custom bots remain untouched.
        for relative_name, expected_hash in BOT_TEMPLATE_LEGACY_HASHES.items():
            target = os.path.join(bot_path, *relative_name.split("/"))
            if not os.path.isfile(target):
                return "custom-or-unrecognized"
            digest = hashlib.sha256()
            with open(target, "rb") as source_file:
                for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected_hash:
                return "custom-or-unrecognized"

    # Atomic replace avoids half-copied Python files if the process is interrupted.
    for filename in BOT_TEMPLATE_RUNTIME_FILES:
        source = os.path.join(BOT_TEMPLATE_DIR, filename)
        target = os.path.join(bot_path, filename)
        temporary = target + ".sk7-update-tmp"
        shutil.copy2(source, temporary)
        os.replace(temporary, target)

    source_pb2 = os.path.join(BOT_TEMPLATE_DIR, "Pb2")
    target_pb2 = os.path.join(bot_path, "Pb2")
    os.makedirs(target_pb2, exist_ok=True)
    for filename in os.listdir(source_pb2):
        source = os.path.join(source_pb2, filename)
        if not os.path.isfile(source):
            continue
        target = os.path.join(target_pb2, filename)
        temporary = target + ".sk7-update-tmp"
        shutil.copy2(source, temporary)
        os.replace(temporary, target)

    # Delete only compiled caches for source modules that were just replaced.
    for cache_path in (os.path.join(bot_path, "__pycache__"),
                       os.path.join(target_pb2, "__pycache__")):
        if os.path.isdir(cache_path):
            shutil.rmtree(cache_path, ignore_errors=True)
    for filename in os.listdir(target_pb2):
        if filename.endswith((".pyc", ".pyo")):
            try:
                os.remove(os.path.join(target_pb2, filename))
            except OSError:
                pass

    temp_marker = marker + ".tmp"
    with open(temp_marker, "w", encoding="utf-8") as marker_file:
        marker_file.write(BOT_TEMPLATE_REVISION + "\n")
    os.replace(temp_marker, marker)
    return "updated"


def stop_managed_bot_processes(bot_path):
    matched = []
    for process in psutil.process_iter(["pid", "name", "cwd"]):
        try:
            if process.info.get("pid") == os.getpid():
                continue
            name = (process.info.get("name") or "").lower()
            if process.info.get("cwd") == bot_path and "python" in name:
                process.terminate()
                matched.append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    if matched:
        _gone, alive = psutil.wait_procs(matched, timeout=4)
        for process in alive:
            try:
                process.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if alive:
            psutil.wait_procs(alive, timeout=2)


def sync_bot_account_txt(bot_path, config=None):
    """Keep SK7 account.txt aligned with manager config.json (UID:password)."""
    try:
        if config is None:
            config_path = os.path.join(bot_path, "config.json")
            if not os.path.exists(config_path):
                return
            with open(config_path, "r", encoding="utf-8") as fh:
                config = json.load(fh)
        uid = str(config.get("account_uid") or config.get("uid") or "").strip()
        password = str(config.get("account_password") or config.get("pwd") or "").strip()
        account_path = os.path.join(bot_path, "account.txt")
        if uid and password and uid != "UID" and password != "password":
            with open(account_path, "w", encoding="utf-8") as fh:
                fh.write(f"{uid}:{password}\n")
        elif not os.path.exists(account_path):
            with open(account_path, "w", encoding="utf-8") as fh:
                fh.write("UID:password\n")
    except Exception as exc:
        print(f"[SYNC] account.txt sync failed for {bot_path}: {exc}")

# ==================== حماية مخصصة لـ /login ====================

# --- ملفات الحماية ---
LOGIN_ATTEMPTS_FILE = os.path.join(BASE_DIR, "login_attempts.json")
LOGIN_BLACKLIST_FILE = os.path.join(BASE_DIR, "login_blacklist.json")

def init_login_security():
    for file_path in [LOGIN_ATTEMPTS_FILE, LOGIN_BLACKLIST_FILE]:
        if not os.path.exists(file_path):
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump({}, f)

init_login_security()

def get_client_ip():
    """الحصول على IP العميل"""
    if request.headers.get('X-Forwarded-For'):
        ip = request.headers.get('X-Forwarded-For').split(',')[0].strip()
    elif request.headers.get('X-Real-IP'):
        ip = request.headers.get('X-Real-IP')
    else:
        ip = request.remote_addr
    return ip

def is_login_blocked(ip):
    """التحقق مما إذا كان الـ IP محظوراً من تسجيل الدخول"""
    with open(LOGIN_BLACKLIST_FILE, "r") as f:
        blacklist = json.load(f)
    
    if ip in blacklist:
        block_data = blacklist[ip]
        if time.time() < block_data["expires"]:
            return True, block_data["expires"] - time.time()
        else:
            del blacklist[ip]
            with open(LOGIN_BLACKLIST_FILE, "w") as f:
                json.dump(blacklist, f, indent=2)
            return False, 0
    return False, 0

def block_login_ip(ip, duration_minutes=15):
    """حظر IP من تسجيل الدخول لمدة محددة"""
    with open(LOGIN_BLACKLIST_FILE, "r") as f:
        blacklist = json.load(f)
    
    blacklist[ip] = {
        "expires": time.time() + (duration_minutes * 60),
        "reason": "Too many failed login attempts"
    }
    
    with open(LOGIN_BLACKLIST_FILE, "w") as f:
        json.dump(blacklist, f, indent=2)

def log_login_attempt(ip, success=False):
    """تسجيل محاولة تسجيل دخول"""
    with open(LOGIN_ATTEMPTS_FILE, "r") as f:
        attempts = json.load(f)
    
    now = time.time()
    
    if ip not in attempts:
        attempts[ip] = []
    
    attempts[ip] = [t for t in attempts[ip] if now - t < 900]
    
    attempts[ip].append(now)
    
    if not success and len(attempts[ip]) >= 5:
        block_login_ip(ip, 15)
    
    with open(LOGIN_ATTEMPTS_FILE, "w") as f:
        json.dump(attempts, f, indent=2)

def get_remaining_attempts(ip):
    """الحصول على عدد المحاولات المتبقية"""
    with open(LOGIN_ATTEMPTS_FILE, "r") as f:
        attempts = json.load(f)
    
    now = time.time()
    
    if ip not in attempts:
        return 5
    
    attempts[ip] = [t for t in attempts[ip] if now - t < 900]
    
    remaining = 5 - len(attempts[ip])
    return max(0, remaining)

# ==================== نهاية حماية /login ====================

# --- API Configuration ---
API_CONFIG_FILE = os.path.join(BASE_DIR, "api_config.json")
DEFAULT_APIS = {
    "list_friends": "https://jagwar-frnd-list-1bmkb.vercel.app/friend_list?uid={uid}&password={pwd}",
    "add_clan": "https://req-clan-s8jv.vercel.app/ReqCLan/{uid}/{pwd}/{id_clan}",
    "request_clan": "https://req-clan-s8jv.vercel.app/ReqCLan/{uid}/{pwd}/{clan_id}"
}

def get_api_config(username=None):
    if username:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            users = json.load(f)
        user_apis = users.get(username, {}).get("custom_apis")
        if user_apis:
            full_config = DEFAULT_APIS.copy()
            full_config.update(user_apis)
            return full_config

    if not os.path.exists(API_CONFIG_FILE):
        with open(API_CONFIG_FILE, "w") as f: json.dump(DEFAULT_APIS, f, indent=2)
        return DEFAULT_APIS
    with open(API_CONFIG_FILE, "r") as f: 
        config = json.load(f)
        full_config = DEFAULT_APIS.copy()
        full_config.update(config)
        return full_config

def save_api_config(config):
    with open(API_CONFIG_FILE, "w") as f: json.dump(config, f, indent=2)

# --- Maintenance Mode ---
MAINTENANCE_FILE = os.path.join(BASE_DIR, "maintenance.json")
def is_maintenance_mode():
    if not os.path.exists(MAINTENANCE_FILE): return False
    try:
        with open(MAINTENANCE_FILE, "r") as f:
            data = json.load(f)
            if not data.get("enabled"): return False
            end_time_str = data.get("end_time")
            if end_time_str:
                from datetime import datetime
                end_time = datetime.fromisoformat(end_time_str)
                if datetime.now() >= end_time:
                    set_maintenance_mode(False, 0)
                    return False
            return True
    except: return False

def set_maintenance_mode(enabled, duration_hours=0):
    from datetime import datetime, timedelta
    data = {"enabled": enabled}
    if enabled and duration_hours > 0:
        end_time = datetime.now() + timedelta(hours=duration_hours)
        data["end_time"] = end_time.isoformat()
    
    with open(MAINTENANCE_FILE, "w") as f: json.dump(data, f)
    
    if enabled:
        for proc_key in list(running_procs.keys()):
            stop_bot_by_key(proc_key)

def get_maintenance_info():
    if not os.path.exists(MAINTENANCE_FILE): 
        return {"enabled": False, "end_time": None, "remaining_seconds": 0}
    try:
        with open(MAINTENANCE_FILE, "r") as f:
            data = json.load(f)
            if not data.get("enabled"):
                return {"enabled": False, "end_time": None, "remaining_seconds": 0}
            
            from datetime import datetime
            end_time_str = data.get("end_time")
            if end_time_str:
                end_time = datetime.fromisoformat(end_time_str)
                remaining = (end_time - datetime.now()).total_seconds()
                if remaining <= 0:
                    set_maintenance_mode(False, 0)
                    return {"enabled": False, "end_time": None, "remaining_seconds": 0}
                return {"enabled": True, "end_time": end_time_str, "remaining_seconds": int(remaining)}
            return {"enabled": True, "end_time": None, "remaining_seconds": 0}
    except: 
        return {"enabled": False, "end_time": None, "remaining_seconds": 0}

# --- Backup Configuration ---
HF_TOKEN = os.environ.get("HF_TOKEN").strip() if os.environ.get("HF_TOKEN") else None
BACKUP_REPO = "ASTRA3/ASTRA-Bot-Manager-Data"
BACKUP_FILENAME = "astra_backup.zip"
hf_api = HfApi(token=HF_TOKEN) if HF_TOKEN else None

def perform_backup():
    if not hf_api: return
    try:
        backup_path = os.path.join(os.path.dirname(BASE_DIR), BACKUP_FILENAME)
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            if os.path.exists(USERS_DIR):
                for root, dirs, files in os.walk(USERS_DIR):
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, BASE_DIR)
                        zipf.write(file_path, arcname)
            for json_file in ["users.json", "ports.json", "remember_tokens.json", "database.json"]:
                file_path = os.path.join(BASE_DIR, json_file)
                if os.path.exists(file_path):
                    zipf.write(file_path, json_file)
        hf_api.upload_file(path_or_fileobj=backup_path, path_in_repo=BACKUP_FILENAME, repo_id=BACKUP_REPO, repo_type="dataset")
    except: pass

def restore_backup():
    if not HF_TOKEN: return
    try:
        backup_path = hf_hub_download(repo_id=BACKUP_REPO, filename=BACKUP_FILENAME, repo_type="dataset", token=HF_TOKEN, force_download=True)
        temp_restore = os.path.join(os.path.dirname(BASE_DIR), "temp_restore")
        if os.path.exists(temp_restore): shutil.rmtree(temp_restore)
        os.makedirs(temp_restore, exist_ok=True)
        
        with zipfile.ZipFile(backup_path, 'r') as zipf:
            zipf.extractall(temp_restore)
            
        for json_file in ["users.json", "ports.json", "remember_tokens.json", "database.json"]:
            src = os.path.join(temp_restore, json_file)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(BASE_DIR, json_file))
                
        src_users = os.path.join(temp_restore, "USERS")
        if os.path.exists(src_users):
            if os.path.exists(USERS_DIR): shutil.rmtree(USERS_DIR)
            shutil.copytree(src_users, USERS_DIR)
            
        shutil.rmtree(temp_restore)
    except: pass

def trigger_backup():
    threading.Thread(target=perform_backup).start()

restore_backup()

app = Flask(__name__, static_folder=BASE_DIR)
app.secret_key = secrets.token_hex(32)
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)

running_procs = {}
USERS_FILE = os.path.join(BASE_DIR, "users.json")
REMEMBER_TOKENS_FILE = os.path.join(BASE_DIR, "remember_tokens.json")
PORTS_FILE = os.path.join(BASE_DIR, "ports.json")

ADMIN_USERNAME = "trkmanestore"
ADMIN_PASSWORD = "Maherstore"

def init_users_db():
    if not os.path.exists(USERS_FILE):
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            admin_data = {
                ADMIN_USERNAME: {
                    "password": hash_password(ADMIN_PASSWORD),
                    "created_at": datetime.now().isoformat(),
                    "last_login": None,
                    "theme": "premium",
                    "is_admin": True,
                    "can_create_users": True,
                    "max_bots": 999,
                    "expires_at": None,
                    "custom_apis": None
                }
            }
            json.dump(admin_data, f, indent=2)

def init_tokens_db():
    if not os.path.exists(REMEMBER_TOKENS_FILE):
        with open(REMEMBER_TOKENS_FILE, "w", encoding="utf-8") as f: json.dump({}, f)

def init_ports_db():
    if not os.path.exists(PORTS_FILE):
        with open(PORTS_FILE, "w", encoding="utf-8") as f: json.dump({"last_port": 1999, "assignments": {}}, f)

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

init_users_db()

def create_remember_token(username):
    init_tokens_db()
    with open(REMEMBER_TOKENS_FILE, "r", encoding="utf-8") as f: tokens = json.load(f)
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    tokens[token] = {"username": username, "created_at": datetime.now(timezone.utc).isoformat(), "expires_at": expires, "last_used": datetime.now(timezone.utc).isoformat()}
    with open(REMEMBER_TOKENS_FILE, "w", encoding="utf-8") as f: json.dump(tokens, f, indent=2)
    return token

def validate_remember_token(token):
    if not os.path.exists(REMEMBER_TOKENS_FILE): return None
    with open(REMEMBER_TOKENS_FILE, "r", encoding="utf-8") as f: tokens = json.load(f)
    if token not in tokens: return None
    token_data = tokens[token]
    expires_at = datetime.fromisoformat(token_data["expires_at"])
    if expires_at.tzinfo is None: expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        del tokens[token]
        with open(REMEMBER_TOKENS_FILE, "w", encoding="utf-8") as f: json.dump(tokens, f, indent=2)
        return None
    token_data["last_used"] = datetime.now(timezone.utc).isoformat()
    with open(REMEMBER_TOKENS_FILE, "w", encoding="utf-8") as f: json.dump(tokens, f, indent=2)
    return token_data["username"]

def register_user(username, password, max_bots=1, days=30, created_by_admin=False):
    init_users_db()
    with open(USERS_FILE, "r", encoding="utf-8") as f: users = json.load(f)
    if username in users: return False, "المستخدم موجود بالفعل"
    expires_at = (datetime.now(timezone.utc) + timedelta(days=int(days))).isoformat()
    users[username] = {
        "password": hash_password(password),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "last_login": None,
        "is_admin": username == ADMIN_USERNAME,
        "created_by_admin": created_by_admin,
        "created_by": session.get('username') if 'username' in session else None,
        "max_bots": int(max_bots),
        "expires_at": expires_at,
        "clan_feature_enabled": False,
        "custom_apis": None
    }
    with open(USERS_FILE, "w", encoding="utf-8") as f: json.dump(users, f, indent=2)
    os.makedirs(os.path.join(USERS_DIR, username), exist_ok=True)
    trigger_backup()
    return True, "تم إنشاء الحساب بنجاح"

def authenticate_user(username, password):
    init_users_db()
    with open(USERS_FILE, "r", encoding="utf-8") as f: users = json.load(f)
    if username not in users: return False, "المستخدم غير موجود"
    user_data = users[username]
    if user_data["password"] != hash_password(password): 
        return False, "كلمة المرور غير صحيحة"
    if not user_data.get("is_admin", False) and user_data.get("expires_at"):
        expires_at = datetime.fromisoformat(user_data["expires_at"])
        if expires_at.tzinfo is None: expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires_at: return False, "انتهت صلاحية هذا الحساب"
    users[username]["last_login"] = datetime.now(timezone.utc).isoformat()
    with open(USERS_FILE, "w", encoding="utf-8") as f: json.dump(users, f, indent=2)
    return True, "تم تسجيل الدخول بنجاح"

def is_admin(username):
    init_users_db()
    with open(USERS_FILE, "r", encoding="utf-8") as f: users = json.load(f)
    return users.get(username, {}).get("is_admin", False)

def get_user_bots_dir(username):
    return os.path.join(USERS_DIR, username, "BOTS")

def ensure_user_bots_dir():
    if 'username' not in session: return None
    user_dir = get_user_bots_dir(session['username'])
    os.makedirs(user_dir, exist_ok=True)
    return user_dir

def sanitize_folder_name(name):
    if not name: return ""
    name = name.strip()
    name = re.sub(r"\s+", "-", name)
    name = re.sub(r"[^A-Za-z0-9\-\_\.]", "", name)
    return name[:200]

def ensure_bot_meta(folder):
    user_bots_dir = ensure_user_bots_dir()
    if not user_bots_dir: return None
    meta_path = os.path.join(user_bots_dir, folder, "meta.json")
    if not os.path.exists(meta_path):
        with open(meta_path, "w", encoding="utf-8") as f: json.dump({"display_name": folder, "startup_file": "main.py"}, f)
    return meta_path

def stop_bot_by_key(proc_key):
    if proc_key in running_procs:
        proc = running_procs[proc_key]
        try:
            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True): child.kill()
            parent.kill()
        except: pass
        del running_procs[proc_key]

def cleanup_expired_bots():
    while True:
        try:
            if not os.path.exists(USERS_FILE):
                time.sleep(60)
                continue
            with open(USERS_FILE, "r", encoding="utf-8") as f: users = json.load(f)
            now_utc = datetime.now(timezone.utc)
            users_changed = False
            for username in list(users.keys()):
                user_data = users[username]
                if user_data.get("is_admin"): continue
                expires_at_str = user_data.get("expires_at")
                if not expires_at_str: continue
                expires_at = datetime.fromisoformat(expires_at_str)
                if expires_at.tzinfo is None: expires_at = expires_at.replace(tzinfo=timezone.utc)
                if now_utc > expires_at:
                    user_bots_dir = get_user_bots_dir(username)
                    if os.path.exists(user_bots_dir):
                        for folder in os.listdir(user_bots_dir):
                            stop_bot_by_key(f"{username}_{folder}")
                            bot_path = os.path.join(user_bots_dir, folder)
                            if os.path.exists(bot_path): shutil.rmtree(bot_path)
                    shutil.rmtree(os.path.join(USERS_DIR, username), ignore_errors=True)
                    del users[username]
                    users_changed = True
            
            if users_changed:
                with open(USERS_FILE, "w", encoding="utf-8") as f: json.dump(users, f, indent=2)
                trigger_backup()

            for p in psutil.process_iter(['pid', 'name', 'cwd']):
                try:
                    if p.info['name'] == 'python3' and 'USERS' in (p.info['cwd'] or ''):
                        if not os.path.exists(p.info['cwd']): p.kill()
                except: pass
        except: pass
        time.sleep(60)

threading.Thread(target=cleanup_expired_bots, daemon=True).start()


# --- No-Cache Headers ---
@app.after_request
def set_no_cache_headers(response):
    if request.path in ['/', '/index.html', '/admin_panel.html', '/maintenance.html']:
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
    return response

@app.before_request
def check_maintenance_and_token():
    if is_maintenance_mode():
        is_admin_user = 'username' in session and is_admin(session['username'])
        excluded_paths = [
            '/login', '/api/login', '/api/check-maintenance', 
            '/maintenance.html', '/api/admin/maintenance/status',
            '/api/maintenance/info'
        ]
        is_excluded = any(request.path == p or request.path.startswith(p) for p in excluded_paths)
        
        if not is_admin_user and not is_excluded:
            if request.path.startswith('/api/'):
                return jsonify({"maintenance": True, "message": "الموقع في وضع الصيانة حالياً"}), 503
            return redirect('/maintenance.html')
    if 'username' in session:
        username = session['username']
        with open(USERS_FILE, "r", encoding="utf-8") as f: users = json.load(f)
        if username not in users:
            session.clear()
            return redirect(url_for('login_page'))
        
        user_data = users[username]
        if not user_data.get("is_admin", False) and user_data.get("expires_at"):
            expires_at = datetime.fromisoformat(user_data["expires_at"])
            if expires_at.tzinfo is None: expires_at = expires_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) > expires_at:
                session.clear()
                return redirect(url_for('login_page'))
        return

    remember_token = request.cookies.get('remember_token')
    if remember_token:
        username = validate_remember_token(remember_token)
        if username:
            with open(USERS_FILE, "r", encoding="utf-8") as f: users = json.load(f)
            if username in users:
                user_data = users[username]
                if user_data.get("is_admin", False) or not user_data.get("expires_at"):
                    session['username'] = username
                    session.permanent = True
                else:
                    expires_at = datetime.fromisoformat(user_data["expires_at"])
                    if expires_at.tzinfo is None: expires_at = expires_at.replace(tzinfo=timezone.utc)
                    if datetime.now(timezone.utc) <= expires_at:
                        session['username'] = username
                        session.permanent = True

@app.route("/")
def home():
    if 'username' not in session: return redirect(url_for('login_page'))
    if is_admin(session['username']): return send_from_directory(BASE_DIR, "admin_panel.html")
    return send_from_directory(BASE_DIR, "index.html")

@app.route("/login")
def login_page():
    if 'username' in session: return redirect(url_for('home'))
    return send_from_directory(BASE_DIR, "login.html")

@app.route("/maintenance.html")
def maintenance_page():
    return send_from_directory(BASE_DIR, "maintenance.html")

# ==================== مسار /api/login مع الحماية ====================

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json()
    username, password = data.get("username", "").strip(), data.get("password", "").strip()
    remember = data.get("remember", False)
    ip = get_client_ip()
    
    is_blocked, remaining_time = is_login_blocked(ip)
    if is_blocked:
        minutes = int(remaining_time / 60) + 1
        return jsonify({
            "success": False,
            "message": f"تم حظر IP الخاص بك لمدة {minutes} دقيقة بسبب كثرة المحاولات الفاشلة"
        }), 429
    
    if not username or not password:
        return jsonify({"success": False, "message": "يرجى إدخال اسم المستخدم وكلمة المرور"}), 400
    
    success, message = authenticate_user(username, password)
    
    if success:
        log_login_attempt(ip, success=True)
        
        session['username'] = username
        session.permanent = True
        resp = make_response(jsonify({
            "success": True,
            "message": message,
            "is_admin": is_admin(username)
        }))
        if remember:
            token = create_remember_token(username)
            resp.set_cookie('remember_token', token, max_age=30*24*60*60, httponly=True, secure=True, samesite='Strict')
        return resp
    
    else:
        log_login_attempt(ip, success=False)
        remaining = get_remaining_attempts(ip)
        
        return jsonify({
            "success": False,
            "message": "بيانات الدخول غير صحيحة",
            "remaining_attempts": remaining
        }), 401

# ==================== نهاية مسار /api/login ====================

@app.route("/api/logout")
def api_logout():
    token = request.cookies.get('remember_token')
    if token:
        if os.path.exists(REMEMBER_TOKENS_FILE):
            with open(REMEMBER_TOKENS_FILE, "r") as f: tokens = json.load(f)
            if token in tokens:
                del tokens[token]
                with open(REMEMBER_TOKENS_FILE, "w") as f: json.dump(tokens, f, indent=2)
    session.clear()
    resp = make_response(redirect(url_for('login_page')))
    resp.delete_cookie('remember_token')
    return resp

@app.route("/api/user/info")
def api_user_info():
    if 'username' not in session: return jsonify({}), 401
    with open(USERS_FILE, "r") as f: users = json.load(f)
    user_data = users.get(session['username'], {})
    return jsonify({"username": session['username'], "is_admin": user_data.get("is_admin", False), "max_bots": user_data.get("max_bots", 1), "expires_at": user_data.get("expires_at")})

@app.route("/api/bots/list")
def api_bots_list():
    if 'username' not in session: return jsonify([]), 401
    user_bots_dir = ensure_user_bots_dir()
    if not user_bots_dir: return jsonify([])
    bots = []
    for folder in os.listdir(user_bots_dir):
        bot_path = os.path.join(user_bots_dir, folder)
        if os.path.isdir(bot_path):
            meta_path = os.path.join(bot_path, "meta.json")
            meta = {}
            if os.path.exists(meta_path):
                with open(meta_path, "r") as f: meta = json.load(f)
            proc_key = f"{session['username']}_{folder}"
            is_running = False
            if proc_key in running_procs:
                proc = running_procs[proc_key]
                try:
                    if hasattr(proc, 'is_running'):
                        if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE: is_running = True
                        else: del running_procs[proc_key]
                    elif hasattr(proc, 'poll'):
                        if proc.poll() is None: is_running = True
                        else: del running_procs[proc_key]
                except:
                    if proc_key in running_procs: del running_procs[proc_key]
            if not is_running:
                for p in psutil.process_iter(['pid', 'name', 'cwd']):
                    try:
                        if p.info['cwd'] == bot_path and ('python' in p.info['name'].lower()):
                            is_running = True
                            running_procs[proc_key] = p
                            break
                    except: continue
            bots.append({"folder": folder, "title": meta.get("display_name", folder), "status": "running" if is_running else "stopped"})
    return jsonify(bots)

@app.route("/api/bots/create", methods=["POST"])
def api_bots_create():
    if 'username' not in session: return jsonify({"success": False}), 401
    with open(USERS_FILE, "r") as f: users = json.load(f)
    user_data = users.get(session['username'], {})
    max_bots = user_data.get("max_bots", 1)
    user_bots_dir = ensure_user_bots_dir()
    current_bots = [f for f in os.listdir(user_bots_dir) if os.path.isdir(os.path.join(user_bots_dir, f))]
    if len(current_bots) >= max_bots: return jsonify({"success": False, "message": f"لقد وصلت للحد الأقصى من البوتات المسموح بها ({max_bots})"})
    data = request.get_json()
    name = sanitize_folder_name(data.get("name"))
    if not name: return jsonify({"success": False, "message": "اسم غير صالح"})
    path = os.path.join(user_bots_dir, name)
    if os.path.exists(path): return jsonify({"success": False, "message": "البوت موجود بالفعل"})
    shutil.copytree(BOT_TEMPLATE_DIR, path)
    config_template = os.path.join(BOT_TEMPLATE_DIR, "config_template.json")
    with open(config_template, "r") as f: config = json.load(f)
    with open(os.path.join(path, "config.json"), "w") as f: json.dump(config, f, indent=2)
    sync_bot_account_txt(path, config)
    ensure_bot_meta(name)
    trigger_backup()
    return jsonify({"success": True})

@app.route("/api/bots/start", methods=["POST"])
def api_bots_start():
    if 'username' not in session:
        return jsonify({"success": False}), 401
    data = request.get_json(silent=True) or {}
    folder = sanitize_folder_name(data.get("folder"))
    if not folder or folder != str(data.get("folder") or ""):
        return jsonify({"success": False, "message": "اسم مجلد البوت غير صالح"}), 400

    user_bots_dir = os.path.abspath(ensure_user_bots_dir())
    bot_path = os.path.abspath(os.path.join(user_bots_dir, folder))
    if os.path.commonpath([user_bots_dir, bot_path]) != user_bots_dir:
        return jsonify({"success": False, "message": "مسار البوت غير صالح"}), 400
    if not os.path.isdir(bot_path):
        return jsonify({"success": False, "message": "مجلد البوت غير موجود"}), 404

    proc_key = f"{session['username']}_{folder}"
    with BOT_STARTING_LOCK:
        if proc_key in BOT_STARTING:
            return jsonify({"success": True, "message": "البوت قيد بدء التشغيل بالفعل"})
        BOT_STARTING.add(proc_key)

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    log_path = os.path.join(bot_path, "bot_output.log")

    def run_bot_task():
        try:
            with open(log_path, "a", encoding="utf-8") as log_file:
                log_file.write(f"\n--- Bot Start Sequence at {datetime.now().isoformat()} ---\n")
                log_file.flush()

                stop_managed_bot_processes(bot_path)
                try:
                    sync_status = sync_managed_bot_template(bot_path)
                    log_file.write(f"[TEMPLATE] {sync_status}\n")
                except Exception as exc:
                    log_file.write(f"[TEMPLATE] Sync failed: {type(exc).__name__}: {exc}\n")
                    log_file.flush()
                    return
                log_file.flush()

                requirements_path = os.path.join(bot_path, "requirements.txt")
                if os.path.isfile(requirements_path):
                    try:
                        install = subprocess.run(
                            [sys.executable, "-m", "pip", "install", "--user", "-r", "requirements.txt"],
                            cwd=bot_path,
                            stdout=log_file,
                            stderr=subprocess.STDOUT,
                            check=False,
                            timeout=300,
                        )
                        if install.returncode != 0:
                            log_file.write(f"[PIP] Installation failed with exit code {install.returncode}; bot not started.\n")
                            log_file.flush()
                            return
                    except Exception as exc:
                        log_file.write(f"[PIP] Installation failed: {type(exc).__name__}: {exc}\n")
                        log_file.flush()
                        return

                sync_bot_account_txt(bot_path)
                process = subprocess.Popen(
                    [sys.executable, "-u", "main.py"],
                    cwd=bot_path,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    env=env,
                    start_new_session=True,
                )
                running_procs[proc_key] = process
                log_file.write(f"[BOT] Started pid={process.pid} from canonical bot folder.\n")
                log_file.flush()
        except Exception as exc:
            try:
                with open(log_path, "a", encoding="utf-8") as log_file:
                    log_file.write(f"[BOT] Start failed: {type(exc).__name__}: {exc}\n")
            except Exception:
                pass
        finally:
            with BOT_STARTING_LOCK:
                BOT_STARTING.discard(proc_key)

    threading.Thread(
        target=run_bot_task,
        name=f"start-{proc_key}",
        daemon=True,
    ).start()
    return jsonify({"success": True, "message": "تم إرسال طلب تشغيل البوت"})

@app.route("/api/bots/stop", methods=["POST"])
def api_bots_stop():
    if 'username' not in session: return jsonify({"success": False}), 401
    data = request.get_json()
    folder = data.get("folder")
    user_bots_dir = ensure_user_bots_dir()
    bot_path = os.path.join(user_bots_dir, folder)
    stop_bot_by_key(f"{session['username']}_{folder}")
    for p in psutil.process_iter(['pid', 'name', 'cwd']):
        try:
            if p.info['cwd'] == bot_path and ('python' in p.info['name'].lower()): p.kill()
        except: pass
    return jsonify({"success": True})

@app.route("/api/bots/delete", methods=["POST"])
def api_bots_delete():
    if 'username' not in session: return jsonify({"success": False}), 401
    data = request.get_json()
    folder = data.get("folder")
    stop_bot_by_key(f"{session['username']}_{folder}")
    user_bots_dir = ensure_user_bots_dir()
    path = os.path.join(user_bots_dir, folder)
    if os.path.exists(path):
        shutil.rmtree(path)
        if hf_api and BACKUP_REPO:
            try:
                perform_backup() 
            except: pass
        return jsonify({"success": True, "message": "تم الحذف النهائي من التخزين الدائم"})
    return jsonify({"success": False, "message": "المجلد غير موجود"})

@app.route("/api/bots/config/get/<folder>")
def api_bots_config_get(folder):
    if 'username' not in session: return jsonify({}), 401
    user_bots_dir = ensure_user_bots_dir()
    config_path = os.path.join(user_bots_dir, folder, "config.json")
    if os.path.exists(config_path):
        with open(config_path, "r") as f: return jsonify(json.load(f))
    return jsonify({})

@app.route("/api/bots/config/save/<folder>", methods=["POST"])
def api_bots_config_save(folder):
    if 'username' not in session: return jsonify({"success": False}), 401
    data = request.get_json()
    user_bots_dir = ensure_user_bots_dir()
    bot_path = os.path.join(user_bots_dir, folder)
    config_path = os.path.join(bot_path, "config.json")
    with open(config_path, "w") as f: json.dump(data, f, indent=2)
    sync_bot_account_txt(bot_path, data)
    trigger_backup()
    return jsonify({"success": True})

@app.route("/api/bots/logs/<folder>")
def api_bots_logs(folder):
    if 'username' not in session: return jsonify({"logs": ""}), 401
    user_bots_dir = ensure_user_bots_dir()
    log_path = os.path.join(user_bots_dir, folder, "bot_output.log")
    if os.path.exists(log_path):
        with open(log_path, "r", encoding="utf-8", errors="ignore") as f: return jsonify({"logs": f.read()[-5000:]})
    return jsonify({"logs": "لا يوجد سجلات حالياً"})

@app.route("/api/bots/status/<folder>")
def api_bots_status(folder):
    if 'username' not in session: return jsonify({"status": "stopped"}), 401
    user_bots_dir = ensure_user_bots_dir()
    bot_path = os.path.join(user_bots_dir, folder)
    proc_key = f"{session['username']}_{folder}"
    is_running = False
    if proc_key in running_procs:
        proc = running_procs[proc_key]
        try:
            if hasattr(proc, 'is_running'):
                if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE: is_running = True
            elif hasattr(proc, 'poll'):
                if proc.poll() is None: is_running = True
        except: pass
    if not is_running:
        for p in psutil.process_iter(['pid', 'name', 'cwd']):
            try:
                if p.info['cwd'] == bot_path and ('python' in p.info['name'].lower()):
                    is_running = True
                    running_procs[proc_key] = p
                    break
            except: continue
    return jsonify({"status": "running" if is_running else "stopped"})

@app.route("/api/admin/users")
def api_admin_users():
    if 'username' not in session or not is_admin(session['username']): return jsonify([]), 403
    with open(USERS_FILE, "r") as f: users = json.load(f)
    return jsonify([{"username": u, "created_at": d["created_at"], "last_login": d["last_login"], "max_bots": d.get("max_bots", 1), "expires_at": d.get("expires_at"), "custom_apis": d.get("custom_apis")} for u, d in users.items() if u != ADMIN_USERNAME])

@app.route("/api/admin/users/create", methods=["POST"])
def api_admin_users_create():
    is_admin_req = 'username' in session and is_admin(session['username'])
    bot_secret = request.headers.get('x-bot-secret') or request.get_json().get('bot_secret')
    INTERNAL_BOT_SECRET = "astra_bot_api_secret_2026"
    
    if not is_admin_req and bot_secret != INTERNAL_BOT_SECRET:
        return jsonify({"success": False, "error": "غير مصرح لك"}), 403
        
    data = request.get_json()
    username = data.get("username")
    password = data.get("password")
    max_bots = data.get("max_bots") or data.get("max_servers") or 1
    days = data.get("days", 30)
    
    success, msg = register_user(username, password, max_bots, days, True)
    return jsonify({"success": success, "message": msg, "username": username, "password": password})

@app.route("/api/admin/users/delete", methods=["POST"])
def api_admin_users_delete():
    is_admin_req = 'username' in session and is_admin(session['username'])
    bot_secret = request.headers.get('x-bot-secret') or request.get_json().get('bot_secret')
    if not is_admin_req and bot_secret != "astra_bot_api_secret_2026":
        return jsonify({"success": False, "message": "غير مصرح لك"}), 403
    username = request.get_json().get("username")
    if username == ADMIN_USERNAME: return jsonify({"success": False, "message": "لا يمكن حذف حساب المسؤول الرئيسي"})
    user_bots_dir = get_user_bots_dir(username)
    if os.path.exists(user_bots_dir):
        for folder in os.listdir(user_bots_dir): stop_bot_by_key(f"{username}_{folder}")
    with open(USERS_FILE, "r") as f: users = json.load(f)
    if username in users:
        del users[username]
        with open(USERS_FILE, "w") as f: json.dump(users, f, indent=2)
        shutil.rmtree(os.path.join(USERS_DIR, username), ignore_errors=True)
        trigger_backup()
        return jsonify({"success": True, "message": "تم حذف المستخدم وجميع ملفاته بنجاح"})
    return jsonify({"success": False, "message": "المستخدم غير موجود"})

@app.route("/api/admin/maintenance/status")
def api_maintenance_status(): 
    return jsonify({"enabled": is_maintenance_mode()})

@app.route("/api/admin/maintenance/toggle", methods=["POST"])
def api_maintenance_toggle():
    if 'username' not in session or not is_admin(session['username']): return jsonify({"success": False}), 403
    enabled = request.get_json().get("enabled", False)
    set_maintenance_mode(enabled)
    return jsonify({"success": True, "enabled": enabled})

@app.route("/api/admin/users/update", methods=["POST"])
def api_admin_users_update():
    is_admin_req = 'username' in session and is_admin(session['username'])
    bot_secret = request.headers.get('x-bot-secret') or request.get_json().get('bot_secret')
    if not is_admin_req and bot_secret != "astra_bot_api_secret_2026":
        return jsonify({"success": False}), 403
    data = request.get_json()
    target_user = data.get("username")
    if not target_user or target_user == ADMIN_USERNAME: return jsonify({"success": False})
    with open(USERS_FILE, "r") as f: users = json.load(f)
    if target_user not in users: return jsonify({"success": False})
    if "add_days" in data and int(data["add_days"]) != 0:
        current_expiry = datetime.fromisoformat(users[target_user]["expires_at"])
        if current_expiry.tzinfo is None: current_expiry = current_expiry.replace(tzinfo=timezone.utc)
        users[target_user]["expires_at"] = (current_expiry + timedelta(days=int(data["add_days"]))).isoformat()
    if "add_bots" in data and int(data["add_bots"]) != 0:
        users[target_user]["max_bots"] = users[target_user].get("max_bots", 1) + int(data["add_bots"])
    if "custom_apis" in data:
        users[target_user]["custom_apis"] = data["custom_apis"]
    with open(USERS_FILE, "w") as f: json.dump(users, f, indent=2)
    trigger_backup()
    return jsonify({"success": True})

@app.route("/api/admin/api_config", methods=["GET", "POST"])
def api_admin_config():
    if 'username' not in session or not is_admin(session['username']): return jsonify({}), 403
    if request.method == "POST":
        save_api_config(request.get_json())
        return jsonify({"success": True})
    return jsonify(get_api_config())

@app.route("/api/proxy/bot/profile")
def proxy_bot_profile():
    if 'username' not in session: return jsonify({}), 401
    folder, uid, pwd = request.args.get("folder"), request.args.get("uid"), request.args.get("pwd")
    if folder:
        config_path = os.path.join(ensure_user_bots_dir(), folder, "config.json")
        if os.path.exists(config_path):
            with open(config_path, "r") as f:
                bot_cfg = json.load(f)
                uid = bot_cfg.get("account_uid") or bot_cfg.get("uid") or uid
                pwd = bot_cfg.get("account_password") or bot_cfg.get("pwd") or pwd
    if not uid or not pwd: return jsonify({"status": "error"})
    apis = get_api_config(session['username'])
    try:
        r = requests.get(apis["list_friends"].format(uid=uid, pwd=pwd), timeout=10)
        data = r.json()
        if data.get("status") == "success":
            acc = data.get("account_info", {})
            return jsonify({"status": "success", "nickname": acc.get("nickname"), "account_id": acc.get("account_id"), "server": acc.get("server")})
    except: pass
    return jsonify({"status": "error"})

# ==================== جلب معلومات اللاعب من API ====================

def get_player_info_from_api(uid, region="sg"):
    """جلب معلومات اللاعب من API خارجي"""
    try:
        url = f"https://accinfo.vercel.app/player-info?region={region}&uid={uid}"
        response = requests.get(url, timeout=15)
        
        if response.status_code == 200:
            data = response.json()
            basic_info = data.get("basicInfo", {})
            return {
                "success": True,
                "nickname": basic_info.get("nickname", "غير معروف"),
                "uid": basic_info.get("accountId", uid),
                "region": basic_info.get("region", "غير معروف"),
                "raw_data": data
            }
        else:
            return {"success": False, "error": f"HTTP {response.status_code}"}
    except Exception as e:
        return {"success": False, "error": str(e)}

@app.route("/api/proxy/bot/friends")
def proxy_bot_friends():
    if 'username' not in session: 
        return jsonify({"status": "error", "message": "غير مصرح"}), 401
    
    folder = request.args.get("folder")
    uid = request.args.get("uid")
    pwd = request.args.get("pwd")
    
    if folder:
        config_path = os.path.join(ensure_user_bots_dir(), folder, "config.json")
        if os.path.exists(config_path):
            with open(config_path, "r") as f:
                bot_cfg = json.load(f)
                uid = bot_cfg.get("account_uid") or bot_cfg.get("uid") or uid
                pwd = bot_cfg.get("account_password") or bot_cfg.get("pwd") or pwd
    
    if not uid:
        return jsonify({
            "status": "error", 
            "message": "UID غير موجود",
            "my_info": {"name": "غير معروف", "uid": "غير معروف", "region": "غير معروف"},
            "friends_list": [],
            "friends_count": 0
        })
    
    try:
        # 1. جلب UID من التوكن
        token = None
        token_uid = uid
        token_region = "غير معروف"
        
        if pwd:
            token, error = get_token_from_uid_password(uid, pwd)
            if token:
                try:
                    decoded = jwt.decode(token, options={"verify_signature": False})
                    token_uid = decoded.get("account_id") or decoded.get("sub") or uid
                    token_region = decoded.get("lock_region") or decoded.get("region") or "غير معروف"
                except:
                    pass
        
        # 2. جلب اسم اللاعب من API باستخدام UID
        api_result = get_player_info_from_api(token_uid, "sg")
        
        if api_result.get("success"):
            player_name = api_result.get("nickname", "غير معروف")
            player_region = api_result.get("region", token_region)
            api_source = "accinfo.vercel.app"
        else:
            player_name = f"Player_{token_uid}"
            player_region = token_region
            api_source = "token"
        
        my_info = {
            "name": player_name,
            "uid": token_uid,
            "region": player_region
        }
        
        # محاولة جلب قائمة الأصدقاء
        apis = get_api_config(session['username'])
        friends_list = []
        
        if pwd:
            try:
                r = requests.get(apis["list_friends"].format(uid=uid, pwd=pwd), timeout=15)
                if r.status_code == 200:
                    data = r.json()
                    if data.get("status") == "success":
                        friends_list = data.get("friends", [])
            except Exception as e:
                print(f"Error fetching friends: {e}")
        
        return jsonify({
            "status": "success",
            "account_info": {
                "region": my_info.get("region", "غير معروف")
            },
            "my_info": my_info,
            "friends_list": friends_list,
            "friends_count": len(friends_list),
            "api_source": api_source
        })
    except Exception as e:
        print(f"Error in proxy_bot_friends: {e}")
        return jsonify({
            "status": "error",
            "message": str(e),
            "my_info": {"name": f"Player_{uid}", "uid": uid, "region": "غير معروف"},
            "friends_list": [],
            "friends_count": 0
        })

@app.route("/api/bots/clan/request/<folder>", methods=["POST"])
def api_bots_clan_request(folder):
    if 'username' not in session: return jsonify({"success": False}), 401
    data = request.get_json()
    clan_id = data.get("clan_id")
    user_bots_dir = ensure_user_bots_dir()
    config_path = os.path.join(user_bots_dir, folder, "config.json")
    if os.path.exists(config_path):
        with open(config_path, "r") as f:
            bot_cfg = json.load(f)
            uid = bot_cfg.get("account_uid") or bot_cfg.get("uid")
            pwd = bot_cfg.get("account_password") or bot_cfg.get("pwd")
        if uid and pwd and clan_id:
            apis = get_api_config(session['username'])
            try:
                r = requests.get(apis["request_clan"].format(uid=uid, pwd=pwd, clan_id=clan_id), timeout=10)
                return jsonify({"success": True, "data": r.json()})
            except: pass
            return jsonify({"success": True, "message": "تم إرسال الطلب بنجاح"})
    return jsonify({"success": False, "message": "فشل إرسال الطلب"})

@app.route("/api/admin/stats")
def api_admin_stats():
    if 'username' not in session or not is_admin(session['username']): return jsonify({}), 403
    with open(USERS_FILE, "r") as f: users = json.load(f)
    total_size = sum(os.path.getsize(os.path.join(r, f)) for r, d, fs in os.walk(USERS_DIR) for f in fs)
    return jsonify({"total_users": len(users) - 1, "running_servers": len([p for p in running_procs.values() if p.poll() is None]), "storage_mb": round(total_size / (1024 * 1024), 2), "cpu_usage": psutil.cpu_percent(), "ram_usage": psutil.virtual_memory().percent})

@app.route("/api/maintenance/info")
def api_maintenance_info():
    return jsonify(get_maintenance_info())

@app.route("/api/maintenance/set", methods=["POST"])
def api_maintenance_set():
    if 'username' not in session or not is_admin(session['username']):
        return jsonify({"success": False, "error": "Unauthorized"}), 403
    data = request.get_json()
    enabled = data.get("enabled", False)
    duration_hours = data.get("duration_hours", 0)
    set_maintenance_mode(enabled, duration_hours)
    return jsonify({"success": True, "maintenance": get_maintenance_info()})

@app.route("/api/check-maintenance")
def api_check_maintenance():
    info = get_maintenance_info()
    if info["enabled"]:
        return jsonify({"maintenance": True, "remaining_seconds": info["remaining_seconds"]})
    return jsonify({"maintenance": False})

@app.route("/api/trigger_backup", methods=["POST"])
def api_trigger_backup_route():
    if 'username' not in session: return jsonify({"success": False}), 401
    trigger_backup()
    return jsonify({"success": True})

@app.errorhandler(Exception)
def handle_exception(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    print(f"Unhandled Exception: {e}")
    if request.path.startswith('/api/'):
        return jsonify({"success": False, "error": "حدث خطأ داخلي، يرجى المحاولة لاحقاً"}), 500
    return redirect(url_for('home'))

# ================================================================================
#                          NEW API ROUTES FROM app.py
# ================================================================================

# -----------------------------
# AES Configuration
# -----------------------------
AES_KEY = bytes([89, 103, 38, 116, 99, 37, 68, 69, 117, 104, 54, 37, 90, 99, 94, 56])
AES_IV = bytes([54, 111, 121, 90, 68, 114, 50, 50, 69, 51, 121, 99, 104, 106, 77, 37])

def encrypt_message(data_bytes):
    cipher = AES.new(AES_KEY, AES.MODE_CBC, AES_IV)
    return cipher.encrypt(pad(data_bytes, AES.block_size))

def encrypt_message_hex(data_bytes):
    cipher = AES.new(AES_KEY, AES.MODE_CBC, AES_IV)
    encrypted = cipher.encrypt(pad(data_bytes, AES.block_size))
    return binascii.hexlify(encrypted).decode('utf-8')

def get_base_url(server_name):
    server_name = server_name.upper()
    if server_name == "IND":
        return "https://client.ind.freefiremobile.com/"
    elif server_name in {"BR", "US", "SAC", "NA"}:
        return "https://client.us.freefiremobile.com/"
    else:
        return "https://clientbp.ggpolarbear.com/"

def get_server_from_token(token):
    try:
        decoded = jwt.decode(token, options={"verify_signature": False})
        lock_region = decoded.get("lock_region", "IND")
        return lock_region.upper()
    except:
        return "IND"

def retry_operation(max_retries=3, delay=2):
    def decorator(func):
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries):
                try:
                    result = func(*args, **kwargs)
                    if result and result.get('status') in ['success', 'failed']:
                        return result
                    print(f"Attempt {attempt + 1}/{max_retries} failed, retrying...")
                    if attempt < max_retries - 1:
                        time.sleep(delay)
                except Exception as e:
                    last_exception = e
                    print(f"Attempt {attempt + 1}/{max_retries} failed with error: {str(e)}")
                    if attempt < max_retries - 1:
                        time.sleep(delay)
            if last_exception:
                return {"status": "error", "message": f"All {max_retries} attempts failed", "error": str(last_exception)}
            return {"status": "error", "message": f"All {max_retries} attempts failed"}
        return wrapper
    return decorator

def build_major_login_payload(open_id, access_token, platform_id=2):
    major_login = my_pb2.GameData()
    major_login.timestamp = str(datetime.now())[:-7]
    major_login.game_name = "free fire"
    major_login.game_version = 1
    major_login.version_code = "1.126.1"
    major_login.os_info = "Android OS 9 / API-28 (PI/rel.cjw.20220518.114133)"
    major_login.device_type = "Handheld"
    major_login.network_provider = "Verizon Wireless"
    major_login.connection_type = "WIFI"
    major_login.screen_width = 1280
    major_login.screen_height = 960
    major_login.dpi = "240"
    major_login.cpu_info = "ARMv7 VFPv3 NEON VMH | 2400 | 4"
    major_login.total_ram = 5951
    major_login.gpu_name = "Adreno (TM) 640"
    major_login.gpu_version = "OpenGL ES 3.0"
    major_login.user_id = "Google|74b585a9-0268-4ad3-8f36-ef41d2e53610"
    major_login.ip_address = "172.190.111.97"
    major_login.language = "en"
    major_login.open_id = open_id
    major_login.access_token = access_token
    major_login.platform_type = platform_id
    major_login.field_99 = str(platform_id)
    major_login.field_100 = str(platform_id)
    protobuf_raw = major_login.SerializeToString()
    cipher = AES.new(AES_KEY, AES.MODE_CBC, AES_IV)
    padded = pad(protobuf_raw, AES.block_size)
    encrypted = cipher.encrypt(padded)
    return encrypted, protobuf_raw.hex()

def get_token_from_uid_password(uid, password):
    try:
        oauth_url = "https://100067.connect.garena.com/oauth/guest/token/grant"
        payload = {
            'uid': uid, 'password': password, 'response_type': "token",
            'client_type': "2", 'client_secret': "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3",
            'client_id': "100067"
        }
        headers = {'User-Agent': "GarenaMSDK/4.0.19P9(SM-M526B ;Android 13;pt;BR;)",
                   'Connection': "Keep-Alive", 'Accept-Encoding': "gzip"}
        oauth_response = requests.post(oauth_url, data=payload, headers=headers, timeout=10, verify=False)
        oauth_response.raise_for_status()
        oauth_data = oauth_response.json()
        if 'access_token' not in oauth_data:
            return None, "OAuth response missing access_token"
        access_token = oauth_data['access_token']
        open_id = oauth_data.get('open_id', '')
        platforms = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
        for platform_type in platforms:
            result = try_platform_login(open_id, access_token, platform_type)
            if result and 'token' in result:
                return result['token'], None
        return None, "Login successful but JWT generation failed on all platforms"
    except requests.RequestException as e:
        return None, f"OAuth request failed: {str(e)}"
    except ValueError:
        return None, "Invalid JSON response from OAuth service"
    except Exception as e:
        return None, f"Unexpected error: {str(e)}"

def try_platform_login(open_id, access_token, platform_type):
    try:
        encrypted_payload, protobuf_raw = build_major_login_payload(open_id, access_token, platform_type)
        url = "https://loginbp.ggpolarbear.com/MajorLogin"
        headers = {
            "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
            "Connection": "Keep-Alive", "Accept-Encoding": "gzip",
            "Content-Type": "application/octet-stream", "Expect": "100-continue",
            "X-Unity-Version": "2018.4.11f1", "X-GA": "v1 1", "ReleaseVersion": "OB54"
        }
        response = requests.post(url, data=encrypted_payload, headers=headers, timeout=10, verify=False)
        response.raise_for_status()
        if response.status_code == 200:
            data_dict = None
            try:
                example_msg = output_pb2.Garena_420()
                example_msg.ParseFromString(response.content)
                data_dict = {field.name: getattr(example_msg, field.name)
                             for field in example_msg.DESCRIPTOR.fields
                             if field.name not in ["binary", "binary_data", "Garena420"]}
            except Exception as e:
                try:
                    data_dict = response.json()
                except ValueError:
                    return None
            if data_dict and "token" in data_dict:
                token_value = data_dict["token"]
                try:
                    decoded_token = jwt.decode(token_value, options={"verify_signature": False})
                except Exception:
                    decoded_token = {}
                return {
                    "account_id": decoded_token.get("account_id"),
                    "account_name": decoded_token.get("nickname"),
                    "open_id": open_id, "access_token": access_token,
                    "platform": decoded_token.get("external_type"),
                    "region": decoded_token.get("lock_region"),
                    "status": "success", "token": token_value
                }
        return None
    except Exception:
        return None

def create_info_protobuf(uid):
    message = uid_generator_pb2.uid_generator()
    message.saturn_ = int(uid)
    message.garena = 1
    return message.SerializeToString()

def get_player_info(target_uid, token, server_name=None):
    try:
        if not server_name: server_name = get_server_from_token(token)
        protobuf_data = create_info_protobuf(target_uid)
        encrypted_data = encrypt_message_hex(protobuf_data)
        endpoint = get_base_url(server_name) + "GetPlayerPersonalShow"
        headers = {
            'User-Agent': "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
            'Connection': "Keep-Alive", 'Accept-Encoding': "gzip",
            'Authorization': f"Bearer {token}", 'Content-Type': "application/x-www-form-urlencoded",
            'Expect': "100-continue", 'X-Unity-Version': "2018.4.11f1",
            'X-GA': "v1 1", 'ReleaseVersion': "OB54"
        }
        response = requests.post(endpoint, data=bytes.fromhex(encrypted_data), headers=headers, verify=False)
        if response.status_code != 200: return None
        hex_response = response.content.hex()
        binary = bytes.fromhex(hex_response)
        info = data_pb2.AccountPersonalShowInfo()
        info.ParseFromString(binary)
        return info
    except Exception as e:
        print(f"Error getting player info: {e}")
        return None

def extract_player_info(info_data):
    if not info_data: return None
    basic_info = info_data.basic_info
    return {
        'uid': basic_info.account_id, 
        'nickname': basic_info.nickname,
        'level': basic_info.level, 
        'region': basic_info.region,
        'likes': basic_info.liked, 
        'release_version': basic_info.release_version
    }

def decode_author_uid(token):
    try:
        decoded = jwt.decode(token, options={"verify_signature": False})
        return decoded.get("account_id") or decoded.get("sub")
    except:
        return None

@retry_operation(max_retries=3, delay=2)
def send_friend_request_with_retry(author_uid, target_uid, token, server_name=None):
    try:
        if not server_name: 
            server_name = get_server_from_token(token)
        
        player_info = get_player_info(target_uid, token, server_name)
        
        encrypted_id = Encrypt_ID(target_uid)
        payload = f"08a7c4839f1e10{encrypted_id}1801"
        encrypted_payload = encrypt_api(payload)
        
        url = get_base_url(server_name) + "RequestAddingFriend"
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Unity-Version": "2018.4.11f1", 
            "X-GA": "v1 1", 
            "ReleaseVersion": "OB54",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Dalvik/2.1.0 (Linux; Android 9)",
            "Connection": "Keep-Alive",
            "Accept-Encoding": "gzip"
        }
        
        data_bytes = bytes.fromhex(encrypted_payload)
        r = requests.post(url, headers=headers, data=data_bytes, verify=False, timeout=15)
        
        player_data = None
        if player_info:
            player_data = extract_player_info(player_info)
        
        if r.status_code == 200:
            status = "success"
        else:
            if r.status_code == 400:
                status = "success"
                print(f"Add friend returned 400 but might be success: {r.text}")
            else:
                status = "failed"
                raise Exception(f"HTTP {r.status_code}: {r.text}")
        
        return {
            "success": status == "success",
            "status": status,
            "author_uid": author_uid,
            "nickname": player_data.get('nickname') if player_data else "Unknown",
            "uid": target_uid,
            "level": player_data.get('level') if player_data else 0,
            "likes": player_data.get('likes') if player_data else 0,
            "region": player_data.get('region') if player_data else "Unknown",
            "release_version": player_data.get('release_version') if player_data else "Unknown",
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "message": "تم إرسال طلب الصداقة بنجاح" if status == "success" else f"فشل إرسال الطلب: {r.status_code}"
        }
    except Exception as e:
        print(f"Add friend error: {e}")
        return {
            "success": False,
            "status": "error",
            "message": str(e)
        }

@retry_operation(max_retries=3, delay=2)
def remove_friend_with_retry(author_uid, target_uid, token, server_name=None):
    try:
        if not server_name: server_name = get_server_from_token(token)
        player_info = get_player_info(target_uid, token, server_name)
        msg = RemoveFriend_Req_pb2.RemoveFriend()
        msg.AuthorUid = int(author_uid)
        msg.TargetUid = int(target_uid)
        encrypted_bytes = encrypt_message(msg.SerializeToString())
        url = get_base_url(server_name) + "RemoveFriend"
        headers = {
            'Authorization': f"Bearer {token}",
            'User-Agent': "Dalvik/2.1.0 (Linux; Android 9)",
            'Content-Type': "application/x-www-form-urlencoded",
            'X-Unity-Version': "2018.4.11f1", 'X-GA': "v1 1", 'ReleaseVersion': "OB54"
        }
        res = requests.post(url, data=encrypted_bytes, headers=headers, verify=False)
        player_data = None
        if player_info: player_data = extract_player_info(player_info)
        if res.status_code == 200: 
            status = "success"
        else:
            status = "failed"
            if res.status_code == 400:
                status = "success"
        return {
            "author_uid": author_uid, 
            "nickname": player_data.get('nickname') if player_data else "Unknown",
            "uid": target_uid, 
            "level": player_data.get('level') if player_data else 0,
            "likes": player_data.get('likes') if player_data else 0,
            "region": player_data.get('region') if player_data else "Unknown",
            "release_version": player_data.get('release_version') if player_data else "Unknown",
            "status": status, 
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
    except Exception as e:
        print(f"Remove friend error: {e}")
        return {
            "status": "error",
            "message": str(e)
        }

@app.route('/remove_friend', methods=['GET'])
def remove_friend_api():
    token = request.args.get('token')
    player_id = request.args.get('player_id')
    uid = request.args.get('uid')
    password = request.args.get('password')
    server_name = request.args.get('server_name')
    if not player_id: return jsonify({"status": "failed", "message": "Missing 'player_id'"}), 400
    if token:
        author_uid = decode_author_uid(token)
        if not author_uid: return jsonify({"status": "failed", "message": "Invalid token"}), 400
    elif uid and password:
        token, error = get_token_from_uid_password(uid, password)
        if error: return jsonify({"status": "failed", "message": error}), 400
        author_uid = decode_author_uid(token)
        if not author_uid: return jsonify({"status": "failed", "message": "Generated token is invalid"}), 400
    else:
        return jsonify({"status": "failed", "message": "Either 'token' or 'uid' and 'password' must be provided"}), 400
    result = remove_friend_with_retry(author_uid, player_id, token, server_name)
    return jsonify(result)

# ================================================================================
#                      مسارات جديدة
# ================================================================================

@app.route("/api/bots/change_bio/<folder>", methods=["POST"])
def api_bots_change_bio(folder):
    if 'username' not in session:
        return jsonify({"success": False, "message": "غير مصرح لك"}), 401

    data = request.get_json()
    bio = data.get("bio")

    if not bio:
        return jsonify({"success": False, "message": "البايو مطلوب"})

    if len(bio) > 100:
        return jsonify({"success": False, "message": "البايو طويل جداً"})

    user_bots_dir = ensure_user_bots_dir()
    config_path = os.path.join(user_bots_dir, folder, "config.json")

    if not os.path.exists(config_path):
        return jsonify({"success": False, "message": "البوت غير موجود"})

    with open(config_path, "r") as f:
        config = json.load(f)

    uid = config.get("account_uid")
    password = config.get("account_password")

    if not uid or not password:
        return jsonify({"success": False, "message": "UID أو كلمة المرور غير موجودة"})

    try:
        result = change_bio_direct(uid, password, bio)
        return jsonify(result)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

def change_bio_direct(uid, password, bio):
    try:
        import requests
        url = f"https://ff-bio-changer.vercel.app/bio?uid={uid}&password={password}&bio={bio}"
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            if data.get("success"):
                return {"success": True, "message": "تم تغيير البايو بنجاح"}
        return {"success": False, "message": "فشل تغيير البايو"}
    except Exception as e:
        return {"success": False, "message": str(e)}

@app.route("/api/bots/add_friend_direct/<folder>", methods=["POST"])
def api_bots_add_friend_direct(folder):
    if 'username' not in session:
        return jsonify({"success": False, "message": "غير مصرح لك"}), 401

    data = request.get_json()
    friend_id = data.get("friend_id")

    if not friend_id:
        return jsonify({"success": False, "message": "معرف الصديق مطلوب"})

    friend_id = friend_id.strip()
    if not friend_id.isdigit() or len(friend_id) < 5:
        return jsonify({"success": False, "message": "معرف غير صالح (يجب أن يكون أرقام فقط)"})

    user_bots_dir = ensure_user_bots_dir()
    config_path = os.path.join(user_bots_dir, folder, "config.json")

    if not os.path.exists(config_path):
        return jsonify({"success": False, "message": "البوت غير موجود"})

    with open(config_path, "r") as f:
        config = json.load(f)

    uid = config.get("account_uid")
    password = config.get("account_password")

    if not uid or not password:
        return jsonify({"success": False, "message": "UID أو كلمة المرور غير موجودة، يرجى حفظ الإعدادات أولاً"})

    try:
        token, error = get_token_from_uid_password(uid, password)
        if error:
            return jsonify({"success": False, "message": f"فشل الحصول على التوكن: {error}"})

        author_uid = decode_author_uid(token)
        if not author_uid:
            return jsonify({"success": False, "message": "فشل في الحصول على معرف المستخدم"})

        result = send_friend_request_with_retry(author_uid, friend_id, token)
        
        if result.get("success"):
            return jsonify({
                "success": True,
                "status": "success",
                "message": result.get("message", "تم إرسال طلب الصداقة بنجاح"),
                "data": result
            })
        else:
            return jsonify({
                "success": False,
                "status": "failed",
                "message": result.get("message", "فشل إرسال طلب الصداقة"),
                "data": result
            })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route("/api/proxy/bot/remove_friend", methods=["POST"])
def proxy_bot_remove_friend():
    if 'username' not in session:
        return jsonify({"success": False, "message": "غير مصرح لك"}), 401
    
    data = request.get_json()
    folder = data.get("folder")
    friend_id = data.get("friend_id")
    
    if not folder or not friend_id:
        return jsonify({"success": False, "message": "بيانات ناقصة"})
    
    config_path = os.path.join(ensure_user_bots_dir(), folder, "config.json")
    if not os.path.exists(config_path):
        return jsonify({"success": False, "message": "البوت غير موجود"})
    
    with open(config_path, "r") as f:
        config = json.load(f)
    
    uid = config.get("account_uid")
    password = config.get("account_password")
    
    if not uid or not password:
        return jsonify({"success": False, "message": "UID أو كلمة المرور غير موجودة"})
    
    try:
        token, error = get_token_from_uid_password(uid, password)
        if error:
            return jsonify({"success": False, "message": error})
        
        author_uid = decode_author_uid(token)
        if not author_uid:
            return jsonify({"success": False, "message": "فشل في الحصول على معرف المستخدم"})
        
        result = remove_friend_with_retry(author_uid, friend_id, token)
        
        if result.get("status") == "success":
            return jsonify({"status": "success", "message": "تم حذف الصديق بنجاح"})
        else:
            return jsonify({"status": "failed", "message": result.get("message", "فشل حذف الصديق")})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route('/get_player_info', methods=['GET'])
def get_player_info_api():
    token = request.args.get('token')
    player_id = request.args.get('player_id')
    uid = request.args.get('uid')
    password = request.args.get('password')
    server_name = request.args.get('server_name')
    if not player_id: return jsonify({"status": "failed", "message": "Missing 'player_id'"}), 400
    if not token and uid and password:
        token, error = get_token_from_uid_password(uid, password)
        if error: return jsonify({"status": "failed", "message": error}), 400
    if not token: return jsonify({"status": "failed", "message": "Token required"}), 400
    player_info = get_player_info(player_id, token, server_name)
    if not player_info: return jsonify({"status": "failed", "message": "Failed to get player info"}), 400
    player_data = extract_player_info(player_info)
    if not player_data: return jsonify({"status": "failed", "message": "Failed to extract player info"}), 400
    player_data.update({"status": "success", "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    return jsonify(player_data)

@app.route('/token', methods=['GET'])
def oauth_guest():
    uid = request.args.get('uid')
    password = request.args.get('password')
    if not uid or not password: return jsonify({"message": "Missing uid or password"}), 400
    token, error = get_token_from_uid_password(uid, password)
    if error: return jsonify({"message": error}), 400
    author_uid = decode_author_uid(token)
    if not author_uid: return jsonify({"message": "Generated token is invalid"}), 400
    return jsonify({"status": "success", "token": token, "uid": uid, "author_uid": author_uid})

@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({"status": "healthy", "service": "FreeFire-API"}), 200

# ================================================================================

if __name__ == "__main__":
    init_users_db()
    app.run(host="0.0.0.0", port=int(os.environ.get("SERVER_PORT", 25770)), debug=False)

@app.route("/api/admin/users/update-key", methods=["POST"])
def api_admin_users_update_key():
    is_admin_req = 'username' in session and is_admin(session['username'])
    bot_secret = request.headers.get('x-bot-secret') or request.get_json().get('bot_secret')
    INTERNAL_BOT_SECRET = "astra_bot_api_secret_2026"
    if not is_admin_req and bot_secret != INTERNAL_BOT_SECRET:
        return jsonify({"success": False, "error": "غير مصرح لك"}), 403
    data = request.get_json()
    target_user = data.get("username")
    new_key = data.get("key")
    if not target_user or not new_key: return jsonify({"success": False, "error": "بيانات ناقصة"})
    if target_user == ADMIN_USERNAME: return jsonify({"success": False, "error": "لا يمكن تعديل مفتاح المسؤول الرئيسي"})
    with open(USERS_FILE, "r") as f: users = json.load(f)
    if target_user not in users: return jsonify({"success": False, "error": "المستخدم غير موجود"})
    users[target_user]["subscription_key"] = new_key
    with open(USERS_FILE, "w") as f: json.dump(users, f, indent=2)
    trigger_backup()
    return jsonify({"success": True, "message": "تم تحديث المفتاح بنجاح"})

@app.route("/api/admin/users/delete-account", methods=["POST"])
def api_admin_users_delete_account():
    is_admin_req = 'username' in session and is_admin(session['username'])
    bot_secret = request.headers.get('x-bot-secret') or request.get_json().get('bot_secret')
    INTERNAL_BOT_SECRET = "astra_bot_api_secret_2026"
    if not is_admin_req and bot_secret != INTERNAL_BOT_SECRET:
        return jsonify({"success": False, "error": "غير مصرح لك"}), 403
    data = request.get_json()
    target_user = data.get("username")
    if not target_user: return jsonify({"success": False, "error": "اسم المستخدم مطلوب"})
    if target_user == ADMIN_USERNAME: return jsonify({"success": False, "error": "لا يمكن حذف حساب المسؤول الرئيسي"})
    user_bots_dir = get_user_bots_dir(target_user)
    if os.path.exists(user_bots_dir):
        for folder in os.listdir(user_bots_dir): stop_bot_by_key(f"{target_user}_{folder}")
    with open(USERS_FILE, "r") as f: users = json.load(f)
    if target_user in users:
        del users[target_user]
        with open(USERS_FILE, "w") as f: json.dump(users, f, indent=2)
    shutil.rmtree(os.path.join(USERS_DIR, target_user), ignore_errors=True)
    trigger_backup()
    return jsonify({"success": True, "message": "تم حذف الحساب وجميع البيانات بنجاح"})
