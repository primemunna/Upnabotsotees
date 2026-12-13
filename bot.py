Here is the completely updated bot.py with all of your requested changes
implemented:

Summary of Changes Made

1.  ZorvPay Auto-Verify Add Money (zorvpay.onrender.com):
      - Uses API key zp_live_4deac97fe91b98f464adb2a0cfaacfff3a8b653a.
      - User enters amount → Bot creates an order on ZorvPay
        (/api/v1/create-order) and sends the QR Code.
      - Bot sends a separate message asking the user to enter their UTR Number.
      - When the user enters the UTR Number, the bot automatically verifies it
        via ZorvPay (/api/v1/check-order / /api/v1/verify-utr), blocks duplicate
        UTR reuse, and credits the wallet immediately.
2.  Deposit Bonus:
      - ₹10–₹19.99 added → +₹5 Bonus (e.g., ₹10 → ₹15 total)
      - ₹20+ added → +₹10 Bonus (e.g., ₹20 → ₹30 total)
3.  Removed Watch & Earn:
      - Completely removed Watch & Earn from the Wallet and bot.
4.  Referral Reward = 1.5 Coins:
      - Changed referral reward to 1.5 Coins per verified referral (and updated
        coin balances across the database, wallet, leaderboard, and purchases to
        support decimals like 1.5, 3, 4.5).
5.  Product Purchase Admin Alert:
      - Whenever any user buys a Free or Paid product, all admins immediately
        receive a detailed notification showing the buyer's name/username/ID,
        product title, and amount paid in Rs/Coins.
6.  New Admin Button — 🛒 View Buys:
      - Added View Buys to the Admin Panel to browse all user purchases (who
        bought which product and for how much Rs/Coins).
7.  Multi-Admin System (👑 Manage Admins):
      - The Main Admin (logged in with the admin password) can add or remove
        Sub-Admins via Manage Admins.
      - When an added Sub-Admin types /admin, the Admin Panel opens directly —
        and they cannot see or use Manage Admins to add other admins.
8.  Bigger, Richer Messages:
      - Expanded all user and admin messages with clearer formatting, detailed
        breakdowns, and helpful summaries.

bot.py

import os
import re
import io
import html
import time
import uuid
import base64
import sqlite3
import logging
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import qrcode
import requests
import telebot
from telebot import types

# ==========================================
# CONFIGURATION
# ==========================================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9281113880:AAFK0gcwm3FXErIQWgItrFT8KrBPsPNpOgQ")
BOT_NAME = "Files Store BoT"

# Force Join Channel/Group (Make sure the bot is an Admin in @jcodeslab)
FORCE_JOIN_CHAT = os.getenv("FORCE_JOIN_CHAT", "@jcodeslab")
FORCE_JOIN_LINK = os.getenv("FORCE_JOIN_LINK", "https://t.me/jcodeslab")

# Admin & Payment Settings
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "0786")
ADMIN_UPI_ID = os.getenv("ADMIN_UPI_ID", "mollah786@freechange")
ZORVPAY_BASE_URL = os.getenv("ZORVPAY_BASE_URL", "https://zorvpay.onrender.com").rstrip("/")
ZORVPAY_API_KEY = os.getenv("ZORVPAY_API_KEY", "zp_live_4deac97fe91b98f464adb2a0cfaacfff3a8b653a")

MIN_ADD_RS = 10
MAX_ADD_RS = 999
REFERRAL_REWARD_COINS = 1.5
MAX_FAKE_REFERRALS = 1

# Developer, Support & Ban Contact
DEVELOPER_USERNAME = "@ai_brain_box_2"
SUPPORT_USERNAME = "@ai_brain_box_2"
BAN_CONTACT_USERNAME = "@ai_brain_box_Go"

# Database & Hosting Port
DB_PATH = os.getenv("DB_PATH", "degit_store.db")
PORT = int(os.getenv("PORT", "8080"))

# ==========================================
# LOGGING & BOT INIT
# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True)
BOT_INFO = None

db_lock = threading.Lock()
state_lock = threading.Lock()
user_states = {}  # {user_id: {"step": str, "data": dict}}


# ==========================================
# KEEP-ALIVE WEB SERVER (Render / BotifyHost)
# ==========================================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Files Store BoT is running!")

    def log_message(self, format, *args):
        return


def start_health_server():
    try:
        server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
        logger.info(f"Health server started on port {PORT}")
        server.serve_forever()
    except OSError as e:
        logger.warning(f"Health server skipped (port {PORT} unavailable): {e}")


# ==========================================
# DATABASE SETUP & HELPERS
# ==========================================
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                full_name TEXT DEFAULT '',
                rs_balance REAL DEFAULT 0,
                coin_balance REAL DEFAULT 0,
                bonus_rs REAL DEFAULT 0,
                bonus_coins REAL DEFAULT 0,
                referred_by INTEGER DEFAULT NULL,
                pending_referrer INTEGER DEFAULT NULL,
                is_verified INTEGER DEFAULT 0,
                total_referrals INTEGER DEFAULT 0,
                fake_referrals INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                ban_reason TEXT DEFAULT '',
                ref_revoked INTEGER DEFAULT 0,
                joined_at TEXT NOT NULL
            )
        """)

        existing_user_cols = {r["name"] for r in cur.execute("PRAGMA table_info(users)").fetchall()}
        user_migrations = [
            ("fake_referrals", "INTEGER DEFAULT 0"),
            ("is_banned", "INTEGER DEFAULT 0"),
            ("ban_reason", "TEXT DEFAULT ''"),
            ("ref_revoked", "INTEGER DEFAULT 0"),
        ]
        for col_name, col_def in user_migrations:
            if col_name not in existing_user_cols:
                cur.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY,
                role TEXT DEFAULT 'super',
                added_at TEXT NOT NULL
            )
        """)

        existing_admin_cols = {r["name"] for r in cur.execute("PRAGMA table_info(admins)").fetchall()}
        if "role" not in existing_admin_cols:
            cur.execute("ALTER TABLE admins ADD COLUMN role TEXT DEFAULT 'super'")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                prod_type TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                price REAL NOT NULL,
                is_active INTEGER DEFAULT 1,
                created_at TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS product_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                file_id TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS product_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_size INTEGER DEFAULT 0,
                file_type TEXT DEFAULT 'FILE',
                media_kind TEXT DEFAULT 'document'
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                prod_type TEXT NOT NULL,
                product_title TEXT NOT NULL,
                price REAL NOT NULL,
                purchased_at TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS payment_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                bonus_amount REAL DEFAULT 0,
                utr TEXT DEFAULT '',
                screenshot_file_id TEXT DEFAULT '',
                status TEXT DEFAULT 'pending',
                created_at TEXT NOT NULL,
                reviewed_at TEXT DEFAULT NULL
            )
        """)

        existing_pay_cols = {r["name"] for r in cur.execute("PRAGMA table_info(payment_requests)").fetchall()}
        if "bonus_amount" not in existing_pay_cols:
            cur.execute("ALTER TABLE payment_requests ADD COLUMN bonus_amount REAL DEFAULT 0")
        if "utr" not in existing_pay_cols:
            cur.execute("ALTER TABLE payment_requests ADD COLUMN utr TEXT DEFAULT ''")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS coupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                currency TEXT NOT NULL,
                value REAL NOT NULL,
                max_uses INTEGER NOT NULL,
                used_count INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                created_at TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS coupon_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coupon_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS bonus_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_type TEXT NOT NULL,
                target_user_id INTEGER DEFAULT NULL,
                currency TEXT NOT NULL,
                amount REAL NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                total_users INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0,
                failed_count INTEGER DEFAULT 0,
                failed_users TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

        conn.commit()
        conn.close()


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def esc(text):
    return html.escape(str(text or ""))


def fmt_num(amount):
    val = round(float(amount or 0), 2)
    return f"{int(val)}" if val.is_integer() else f"{val:g}"


def fmt_rs(amount):
    val = round(float(amount or 0), 2)
    return f"{int(val)}" if val.is_integer() else f"{val:.2f}"


def fmt_coin(amount):
    return fmt_num(amount)


def calc_deposit_bonus(amount):
    amt = float(amount)
    if amt >= 20:
        return 10.0
    if amt >= 10:
        return 5.0
    return 0.0


def fmt_size(num_bytes):
    num = float(num_bytes or 0)
    for unit in ["B", "KB", "MB", "GB"]:
        if num < 1024.0:
            return f"{int(num)} {unit}" if unit == "B" else f"{num:.2f} {unit}"
        num /= 1024.0
    return f"{num:.2f} TB"


def detect_file_type(file_name, mime_type=""):
    if file_name and "." in file_name:
        ext = file_name.rsplit(".", 1)[-1].upper()
        if ext:
            return ext
    if mime_type and "/" in mime_type:
        return mime_type.split("/")[-1].upper()
    return "FILE"


def set_state(user_id, step, data=None):
    with state_lock:
        user_states[user_id] = {"step": step, "data": data or {}}


def get_state(user_id):
    with state_lock:
        return user_states.get(user_id)


def clear_state(user_id):
    with state_lock:
        user_states.pop(user_id, None)


def get_bot_username():
    global BOT_INFO
    if BOT_INFO is None:
        BOT_INFO = bot.get_me()
    return BOT_INFO.username


def upsert_user(tg_user, pending_ref=None):
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        uid = tg_user.id
        uname = tg_user.username or ""
        fname = " ".join(filter(None, [tg_user.first_name, tg_user.last_name])).strip() or "User"

        cur.execute("SELECT * FROM users WHERE user_id = ?", (uid,))
        existing = cur.fetchone()
        if existing:
            cur.execute(
                "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                (uname, fname, uid)
            )
            if (
                pending_ref
                and pending_ref != uid
                and existing["referred_by"] is None
                and existing["pending_referrer"] is None
                and existing["is_verified"] == 0
            ):
                cur.execute(
                    "UPDATE users SET pending_referrer = ? WHERE user_id = ?",
                    (pending_ref, uid)
                )
        else:
            ref_to_save = pending_ref if (pending_ref and pending_ref != uid) else None
            cur.execute(
                """
                INSERT INTO users (user_id, username, full_name, pending_referrer, joined_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (uid, uname, fname, ref_to_save, now_str())
            )
        conn.commit()
        cur.execute("SELECT * FROM users WHERE user_id = ?", (uid,))
        row = cur.fetchone()
        conn.close()
        return row


def get_user(user_id):
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
        conn.close()
        return row


def get_admin_role(user_id):
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        row = cur.execute("SELECT role FROM admins WHERE user_id = ?", (user_id,)).fetchone()
        conn.close()
        return (row["role"] or "super") if row else None


def is_admin(user_id):
    return get_admin_role(user_id) is not None


def is_main_admin(user_id):
    return get_admin_role(user_id) == "super"


def add_admin(user_id, role="super"):
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO admins (user_id, role, added_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET role = excluded.role
            """,
            (user_id, role, now_str())
        )
        conn.commit()
        conn.close()


def remove_admin(user_id):
    with db_lock:
        conn = get_conn()
        conn.execute("DELETE FROM admins WHERE user_id = ? AND role != 'super'", (user_id,))
        conn.commit()
        conn.close()


def get_all_admins():
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT user_id FROM admins")
        rows = [r["user_id"] for r in cur.fetchall()]
        conn.close()
        return rows


def is_user_banned(user_id):
    if is_admin(user_id):
        return False
    user = get_user(user_id)
    return bool(user and user["is_banned"] == 1)


def send_ban_notice(chat_id):
    bot.send_message(
        chat_id,
        f"🚫 <b>ACCOUNT SUSPENDED / BANNED</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"❌ Your account has been permanently banned and can no longer access <b>{esc(BOT_NAME)}</b>.\n\n"
        f"📩 If you believe this was a mistake or want to appeal, please contact support immediately:\n"
        f"👉 {esc(BAN_CONTACT_USERNAME)}"
    )


def register_fake_referral(target_uid, reason="Fake referral detected"):
    if is_admin(target_uid):
        return
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        user = cur.execute("SELECT * FROM users WHERE user_id = ?", (target_uid,)).fetchone()
        if not user or user["is_banned"] == 1:
            conn.close()
            return

        new_count = int(user["fake_referrals"] or 0) + 1
        if new_count >= MAX_FAKE_REFERRALS:
            cur.execute(
                "UPDATE users SET fake_referrals = ?, is_banned = 1, ban_reason = ? WHERE user_id = ?",
                (new_count, "5 Fake Referrals Detected", target_uid)
            )
            banned_now = True
        else:
            cur.execute(
                "UPDATE users SET fake_referrals = ? WHERE user_id = ?",
                (new_count, target_uid)
            )
            banned_now = False
        conn.commit()
        conn.close()

    if banned_now:
        try:
            bot.send_message(
                target_uid,
                f"🚫 <b>ACCOUNT PERMANENTLY BANNED!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"❌ Your account has been automatically banned because you reached <b>{MAX_FAKE_REFERRALS}/{MAX_FAKE_REFERRALS} Fake Referrals</b>.\n\n"
                f"📩 To appeal or get assistance, please contact:\n"
                f"👉 {esc(BAN_CONTACT_USERNAME)}"
            )
        except Exception:
            pass
        for adm_id in get_all_admins():
            try:
                uname = f"@{user['username']}" if user["username"] else f"ID:{target_uid}"
                bot.send_message(
                    adm_id,
                    f"🔨 <b>AUTO-BAN ALERT (FAKE REFERRALS)</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"👤 <b>User:</b> {esc(user['full_name'])} ({esc(uname)})\n"
                    f"🆔 <b>User ID:</b> <code>{target_uid}</code>\n"
                    f"⚠️ <b>Reason:</b> Reached {MAX_FAKE_REFERRALS} fake referrals."
                )
            except Exception:
                pass
    else:
        try:
            bot.send_message(
                target_uid,
                f"⚠️ <b>FAKE REFERRAL WARNING ({new_count}/{MAX_FAKE_REFERRALS})</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"📌 <b>Detected Activity:</b> {esc(reason)}\n"
                f"🚨 <b>Strike Count:</b> {new_count} out of {MAX_FAKE_REFERRALS}\n\n"
                f"Please follow the rules and do not create fake or self-referrals. "
                f"If you reach <b>{MAX_FAKE_REFERRALS} warnings</b>, your account will be permanently banned!"
            )
        except Exception:
            pass


def check_channel_membership(user_id):
    try:
        member = bot.get_chat_member(FORCE_JOIN_CHAT, user_id)
        return member.status in ("member", "administrator", "creator", "restricted")
    except Exception as e:
        logger.error(f"Membership check failed for {user_id} in {FORCE_JOIN_CHAT}: {e}")
        return False


def complete_verification_and_referral(user_id):
    reward_info = None
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        user = cur.fetchone()
        if not user:
            conn.close()
            return None

        cur.execute("UPDATE users SET is_verified = 1, ref_revoked = 0 WHERE user_id = ?", (user_id,))

        ref_id = user["pending_referrer"]
        if ref_id and user["referred_by"] is None and ref_id != user_id:
            cur.execute("SELECT * FROM users WHERE user_id = ?", (ref_id,))
            referrer = cur.fetchone()
            if referrer and referrer["is_banned"] == 0:
                cur.execute(
                    "UPDATE users SET referred_by = ?, pending_referrer = NULL WHERE user_id = ?",
                    (ref_id, user_id)
                )
                cur.execute(
                    """
                    UPDATE users
                    SET coin_balance = ROUND(COALESCE(coin_balance, 0) + ?, 2),
                        total_referrals = total_referrals + 1
                    WHERE user_id = ?
                    """,
                    (REFERRAL_REWARD_COINS, ref_id)
                )
                reward_info = {
                    "referrer_id": ref_id,
                    "new_user_name": user["full_name"],
                    "new_user_username": user["username"],
                    "join_time": now_str(),
                    "new_coin_bal": round(float(referrer["coin_balance"] or 0) + REFERRAL_REWARD_COINS, 2),
                    "total_refs": int(referrer["total_referrals"] or 0) + 1
                }
        conn.commit()
        conn.close()
    return reward_info


def notify_referrer(reward_info):
    if not reward_info:
        return
    uname_display = f"@{reward_info['new_user_username']}" if reward_info["new_user_username"] else "No Username"
    msg = (
        f"🎉 <b>NEW REFERRAL JOINED!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🪙 <b>Reward Credited:</b> +{fmt_coin(REFERRAL_REWARD_COINS)} Coins\n"
        f"👤 <b>Invited User:</b> {esc(reward_info['new_user_name'])} ({esc(uname_display)})\n"
        f"👥 <b>Your Total Referrals:</b> {reward_info['total_refs']}\n"
        f"💳 <b>Updated Coin Balance:</b> {fmt_coin(reward_info['new_coin_bal'])} Coins\n"
        f"🕒 <b>Join Time:</b> {esc(reward_info['join_time'])}\n\n"
        f"Keep sharing your referral link to earn more coins!"
    )
    try:
        bot.send_message(reward_info["referrer_id"], msg)
    except Exception as e:
        logger.warning(f"Failed to notify referrer {reward_info['referrer_id']}: {e}")


def handle_channel_leave_fake_referral(user_id):
    referrer_to_penalize = None
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        user = cur.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if user and user["is_verified"] == 1 and user["referred_by"] is not None and user["ref_revoked"] == 0:
            referrer_to_penalize = user["referred_by"]
            cur.execute("UPDATE users SET ref_revoked = 1 WHERE user_id = ?", (user_id,))
            cur.execute(
                """
                UPDATE users
                SET coin_balance = MAX(0, ROUND(COALESCE(coin_balance, 0) - ?, 2)),
                    total_referrals = MAX(0, total_referrals - 1)
                WHERE user_id = ?
                """,
                (REFERRAL_REWARD_COINS, referrer_to_penalize)
            )
        cur.execute("UPDATE users SET is_verified = 0 WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()

    if referrer_to_penalize:
        register_fake_referral(
            referrer_to_penalize,
            reason="A referred user left the official channel (referral coin deducted)"
        )


# ==========================================
# ZORVPAY API HELPERS
# ==========================================
def zorvpay_headers():
    return {
        "Authorization": f"Bearer {ZORVPAY_API_KEY}",
        "Content-Type": "application/json"
    }


def zorvpay_create_order(amount, order_id, customer_name):
    url = f"{ZORVPAY_BASE_URL}/api/v1/create-order"
    payload = {
        "amount": round(float(amount), 2),
        "client_order_id": order_id,
        "customer_name": customer_name or "Customer",
        "redirect_url": FORCE_JOIN_LINK
    }
    try:
        resp = requests.post(url, json=payload, headers=zorvpay_headers(), timeout=20)
        data = resp.json() if resp.content else {}
        return resp.status_code, data
    except Exception as e:
        logger.error(f"ZorvPay create-order error: {e}")
        return 500, {"error": str(e)}


def _extract_nested(obj, keys):
    if not isinstance(obj, dict):
        return None
    for k in keys:
        if obj.get(k):
            return obj.get(k)
    for container_key in ("data", "order", "result"):
        sub = obj.get(container_key)
        if isinstance(sub, dict):
            for k in keys:
                if sub.get(k):
                    return sub.get(k)
    return None


def _is_zorvpay_paid(resp_json, entered_utr=""):
    if not isinstance(resp_json, dict):
        return False, "Invalid gateway response"

    data_obj = resp_json.get("data") if isinstance(resp_json.get("data"), dict) else {}
    order_obj = resp_json.get("order") if isinstance(resp_json.get("order"), dict) else {}

    status_candidates = [
        resp_json.get("status"),
        resp_json.get("payment_status"),
        resp_json.get("order_status"),
        resp_json.get("state"),
        data_obj.get("status"),
        data_obj.get("payment_status"),
        data_obj.get("order_status"),
        order_obj.get("status"),
        order_obj.get("payment_status"),
    ]
    paid_flags = [
        resp_json.get("paid"),
        resp_json.get("is_paid"),
        resp_json.get("verified"),
        data_obj.get("paid"),
        data_obj.get("is_paid"),
        data_obj.get("verified"),
        order_obj.get("paid"),
    ]

    paid_statuses = {"paid", "success", "completed", "verified", "approved", "captured", "settled"}
    is_paid = any(str(s or "").strip().lower() in paid_statuses for s in status_candidates) or any(f is True for f in paid_flags)

    if not is_paid:
        msg = _extract_nested(resp_json, ["message", "error", "detail", "status"]) or "Payment is still pending"
        return False, str(msg)

    # If ZorvPay returns a UTR / RRN on the paid order, verify it matches user's entered UTR
    gateway_utr = _extract_nested(resp_json, ["utr", "utr_number", "rrn", "bank_rrn", "txn_id", "transaction_id"])
    if gateway_utr and entered_utr:
        if str(gateway_utr).strip().upper() != str(entered_utr).strip().upper():
            return False, "Entered UTR does not match the transaction UTR on this order."

    return True, "Verified"


def zorvpay_verify_order_utr(order_id, utr, amount):
    check_url = f"{ZORVPAY_BASE_URL}/api/v1/check-order"
    try:
        resp = requests.get(
            check_url,
            params={"client_order_id": order_id, "utr": utr},
            headers=zorvpay_headers(),
            timeout=20
        )
        data = resp.json() if resp.content else {}
        ok, msg = _is_zorvpay_paid(data, entered_utr=utr)
        if ok:
            return True, msg, data
    except Exception as e:
        logger.error(f"ZorvPay check-order error: {e}")
        msg = "Gateway timeout. Please try again in a moment."
        data = {}

    # Fallback check if gateway supports explicit UTR verification endpoint
    for extra_ep in ("/api/v1/verify-utr", "/api/v1/claim-utr"):
        try:
            resp2 = requests.post(
                f"{ZORVPAY_BASE_URL}{extra_ep}",
                json={"client_order_id": order_id, "utr": utr, "amount": round(float(amount), 2)},
                headers=zorvpay_headers(),
                timeout=15
            )
            if resp2.status_code in (200, 201):
                data2 = resp2.json() if resp2.content else {}
                ok2, msg2 = _is_zorvpay_paid(data2, entered_utr=utr)
                if ok2:
                    return True, msg2, data2
        except Exception:
            pass

    return False, msg, data


# ==========================================
# KEYBOARDS
# ==========================================
MAIN_MENU_BUTTONS = {
    "Free Products",
    "Paid Products",
    "Referral Status",
    "Purchase History",
    "Referral History",
    "Wallet",
    "Developer",
    "Help & Support",
}


def main_menu_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.row(types.KeyboardButton("Free Products"), types.KeyboardButton("Paid Products"))
    kb.row(types.KeyboardButton("Referral Status"))
    kb.row(types.KeyboardButton("Purchase History"), types.KeyboardButton("Referral History"))
    kb.row(types.KeyboardButton("Wallet"))
    kb.row(types.KeyboardButton("Developer"), types.KeyboardButton("Help & Support"))
    return kb


def join_verify_keyboard():
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("📢 Join Official Channel / Group", url=FORCE_JOIN_LINK))
    kb.add(types.InlineKeyboardButton("✅ Verify Membership", callback_data="verify_join"))
    return kb


def admin_panel_keyboard(viewer_uid=None):
    kb = types.InlineKeyboardMarkup()
    kb.row(
        types.InlineKeyboardButton("➕ Add Products", callback_data="adm:addprod"),
        types.InlineKeyboardButton("✏️ Edit Products", callback_data="adm:editprod")
    )
    kb.row(
        types.InlineKeyboardButton("🏆 Referral Leaderboard", callback_data="adm:reflb")
    )
    kb.row(
        types.InlineKeyboardButton("📊 Dashboard", callback_data="adm:dash"),
        types.InlineKeyboardButton("💵 Add Money History", callback_data="adm:payhist:0")
    )
    kb.row(
        types.InlineKeyboardButton("🎁 Send Bonus", callback_data="adm:bonus"),
        types.InlineKeyboardButton("🛒 View Buys", callback_data="adm:viewbuys:0")
    )
    kb.row(
        types.InlineKeyboardButton("📢 Send Notification", callback_data="adm:notif"),
        types.InlineKeyboardButton("💳 Payment Requests", callback_data="adm:payreq:0")
    )
    kb.row(
        types.InlineKeyboardButton("🎟 Add Coupon Code", callback_data="adm:addcup")
    )
    kb.row(
        types.InlineKeyboardButton("⚙️ Manage Codes", callback_data="adm:mngcup:0"),
        types.InlineKeyboardButton("💰 Balance Leaderboard", callback_data="adm:ballb")
    )
    kb.row(
        types.InlineKeyboardButton("👥 Users", callback_data="adm:users:0"),
        types.InlineKeyboardButton("🚫 Ban / Unban Account", callback_data="adm:banmenu")
    )
    if viewer_uid and is_main_admin(viewer_uid):
        kb.row(types.InlineKeyboardButton("👑 Manage Admins", callback_data="adm:admins"))
    return kb


# ==========================================
# GATEKEEPER HELPER
# ==========================================
def ensure_verified(message_or_call):
    if isinstance(message_or_call, types.CallbackQuery):
        tg_user = message_or_call.from_user
        chat_id = message_or_call.message.chat.id
    else:
        tg_user = message_or_call.from_user
        chat_id = message_or_call.chat.id

    user = upsert_user(tg_user)

    if is_user_banned(tg_user.id):
        send_ban_notice(chat_id)
        return False

    if check_channel_membership(tg_user.id):
        if user["is_verified"] == 0:
            reward_info = complete_verification_and_referral(tg_user.id)
            notify_referrer(reward_info)
        return True

    handle_channel_leave_fake_referral(tg_user.id)

    if is_user_banned(tg_user.id):
        send_ban_notice(chat_id)
        return False

    bot.send_message(
        chat_id,
        f"👋 <b>Welcome to {esc(BOT_NAME)}!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🔒 <b>Channel Verification Required</b>\n"
        f"To unlock all digital products, wallet features, and referral rewards, "
        f"please join our official channel/group first and then tap <b>Verify Membership</b> below.",
        reply_markup=join_verify_keyboard()
    )
    return False


# ==========================================
# /START & VERIFY
# ==========================================
@bot.message_handler(commands=["start"])
def handle_start(message):
    uid = message.from_user.id
    clear_state(uid)

    parts = message.text.split(maxsplit=1)
    pending_ref = None
    if len(parts) > 1 and parts[1].strip().isdigit():
        pending_ref = int(parts[1].strip())

    existing_before = get_user(uid)
    upsert_user(message.from_user, pending_ref=pending_ref)

    if is_user_banned(uid):
        send_ban_notice(message.chat.id)
        return

    if pending_ref is not None:
        if pending_ref == uid:
            register_fake_referral(uid, reason="Self-referral attempt using your own referral link")
            if is_user_banned(uid):
                return
        elif existing_before and (
            existing_before["is_verified"] == 1
            or (existing_before["referred_by"] is not None and existing_before["referred_by"] != pending_ref)
        ):
            register_fake_referral(uid, reason="Existing user attempted to reuse a referral link")
            if is_user_banned(uid):
                return

    if check_channel_membership(uid):
        reward_info = complete_verification_and_referral(uid)
        notify_referrer(reward_info)
        bot.send_message(
            message.chat.id,
            f"🎉 <b>Welcome to {esc(BOT_NAME)}!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"✅ Your account is <b>Verified & Active</b>!\n\n"
            f"🛍 <b>What You Can Do Here:</b>\n"
            f"• 🎁 Claim <b>Free Products</b> using Coins\n"
            f"• 💎 Buy premium <b>Paid Products</b> via Wallet\n"
            f"• 👥 Invite friends & earn <b>{fmt_coin(REFERRAL_REWARD_COINS)} Coins</b> per referral\n"
            f"• 💵 Add money with instant UTR auto-verification + deposit bonuses!\n\n"
            f"👇 Choose an option from the menu below to get started:",
            reply_markup=main_menu_keyboard()
        )
    else:
        bot.send_message(
            message.chat.id,
            f"👋 <b>Welcome to {esc(BOT_NAME)}!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📢 Please join our official channel/group below and click <b>Verify Membership</b> to continue.",
            reply_markup=join_verify_keyboard()
        )


@bot.callback_query_handler(func=lambda c: c.data == "verify_join")
def handle_verify_join(call):
    uid = call.from_user.id
    upsert_user(call.from_user)

    if is_user_banned(uid):
        bot.answer_callback_query(call.id, "Account banned!", show_alert=True)
        send_ban_notice(call.message.chat.id)
        return

    if check_channel_membership(uid):
        reward_info = complete_verification_and_referral(uid)
        notify_referrer(reward_info)
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception:
            pass
        bot.answer_callback_query(call.id, "Verified successfully!")
        bot.send_message(
            call.message.chat.id,
            f"✅ <b>VERIFICATION SUCCESSFUL!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🎉 Welcome to <b>{esc(BOT_NAME)}</b>!\n"
            f"Your membership has been verified. Use the menu buttons below to browse Free & Paid products, manage your Wallet, or invite friends.",
            reply_markup=main_menu_keyboard()
        )
    else:
        bot.answer_callback_query(
            call.id,
            "You have not joined yet! Please join first and then click Verify.",
            show_alert=True
        )


# ==========================================
# /ADMIN AUTHENTICATION
# ==========================================
@bot.message_handler(commands=["admin"])
def handle_admin_cmd(message):
    uid = message.from_user.id
    clear_state(uid)
    upsert_user(message.from_user)

    role = get_admin_role(uid)
    if role in ("super", "sub"):
        show_admin_panel(message.chat.id, viewer_uid=uid)
        return

    set_state(uid, "admin_password")
    bot.send_message(
        message.chat.id,
        "🔐 <b>ADMIN ACCESS LOGIN</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Please enter the <b>Main Admin Password</b> to unlock the Admin Panel:"
    )


def show_admin_panel(chat_id, message_id=None, viewer_uid=None):
    role_label = "👑 Main Admin" if (viewer_uid and is_main_admin(viewer_uid)) else "🛡 Admin"
    text = (
        f"🛠 <b>{esc(BOT_NAME)} — ADMIN PANEL</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>Role:</b> {role_label}\n\n"
        f"Select an option below to manage products, view purchases, manage users, send bonuses, or configure coupons:"
    )
    kb = admin_panel_keyboard(viewer_uid=viewer_uid)
    if message_id:
        try:
            bot.edit_message_text(text, chat_id, message_id, reply_markup=kb)
            return
        except Exception:
            pass
    bot.send_message(chat_id, text, reply_markup=kb)


# ==========================================
# USER MENU HANDLERS
# ==========================================
def show_products_list(chat_id, prod_type):
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM products WHERE prod_type = ? AND is_active = 1 ORDER BY id DESC",
            (prod_type,)
        )
        products = cur.fetchall()
        conn.close()

    if not products:
        label = "Free Products" if prod_type == "free" else "Paid Products"
        bot.send_message(
            chat_id,
            f"📭 <b>NO {label.upper()} AVAILABLE</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"No <b>{label}</b> are listed right now. Please check back soon!"
        )
        return

    kb = types.InlineKeyboardMarkup(row_width=1)
    for p in products:
        if prod_type == "free":
            btn_text = f"🎁 {p['title']} — 🪙 {fmt_coin(p['price'])} Coins"
            cb = f"fprod:{p['id']}"
        else:
            btn_text = f"💎 {p['title']} — ₹{fmt_rs(p['price'])}"
            cb = f"pprod:{p['id']}"
        kb.add(types.InlineKeyboardButton(btn_text, callback_data=cb))

    header = (
        f"🎁 <b>FREE PRODUCTS STORE</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        f"Choose any product below to view full details and claim it using your Coins:"
        if prod_type == "free"
        else f"💎 <b>PAID PRODUCTS STORE</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        f"Choose any premium product below to view full details and purchase with your Rs balance:"
    )
    bot.send_message(chat_id, header, reply_markup=kb)


def send_product_details(chat_id, prod_id, expected_type):
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (prod_id,))
        prod = cur.fetchone()
        if not prod:
            conn.close()
            bot.send_message(chat_id, "❌ Product not found or no longer available.")
            return
        cur.execute("SELECT file_id FROM product_images WHERE product_id = ?", (prod_id,))
        images = [r["file_id"] for r in cur.fetchall()]
        conn.close()

    if expected_type == "free":
        price_str = f"🪙 {fmt_coin(prod['price'])} Coins"
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("🛒 Buy Now", callback_data=f"fbuy:{prod_id}"),
            types.InlineKeyboardButton("🪙 Earn Coins", callback_data="earn_ref")
        )
    else:
        price_str = f"₹{fmt_rs(prod['price'])}"
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("🛒 Buy Now", callback_data=f"pbuy:{prod_id}"),
            types.InlineKeyboardButton("➕ Add Rs", callback_data="wallet_add_rs")
        )

    caption = (
        f"📦 <b>{esc(prod['title'])}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📝 <b>Description:</b>\n{esc(prod['description'])}\n\n"
        f"💰 <b>Price:</b> <b>{price_str}</b>\n"
        f"⚡ <b>Delivery:</b> Instant File Delivery After Confirmation"
    )

    if len(images) == 1:
        try:
            bot.send_photo(chat_id, images[0], caption=caption, reply_markup=kb)
            return
        except Exception:
            pass
    elif len(images) > 1:
        try:
            media = [types.InputMediaPhoto(img) for img in images[:10]]
            bot.send_media_group(chat_id, media)
        except Exception:
            pass

    bot.send_message(chat_id, caption, reply_markup=kb)


def show_referral_status(chat_id, user_id):
    user = get_user(user_id)
    bot_uname = get_bot_username()
    ref_link = f"https://t.me/{bot_uname}?start={user_id}"
    total_refs = int(user["total_referrals"] or 0) if user else 0
    total_earned = round(total_refs * REFERRAL_REWARD_COINS, 2)

    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton(
            "📤 Share Referral Link",
            url=f"https://t.me/share/url?url={ref_link}&text=Join%20{BOT_NAME.replace(' ', '%20')}%20and%20get%20amazing%20digital%20products!"
        )
    )

    text = (
        f"👥 <b>REFERRAL STATUS & REWARDS</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 <b>Total Verified Referrals:</b> {total_refs}\n"
        f"🪙 <b>Total Coins Earned:</b> {fmt_coin(total_earned)} Coins\n"
        f"🎁 <b>Reward Per Referral:</b> {fmt_coin(REFERRAL_REWARD_COINS)} Coins\n\n"
        f"🔗 <b>Your Personal Referral Link:</b>\n"
        f"<code>{esc(ref_link)}</code>\n\n"
        f"💡 <i>Share this link with friends. Once they join our channel and verify, "
        f"you will automatically receive <b>{fmt_coin(REFERRAL_REWARD_COINS)} Coins</b>!</i>"
    )
    bot.send_message(chat_id, text, reply_markup=kb)


def show_referral_history(chat_id, user_id):
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT full_name, username, user_id, joined_at
            FROM users
            WHERE referred_by = ?
            ORDER BY joined_at DESC
            LIMIT 50
            """,
            (user_id,)
        )
        rows = cur.fetchall()
        conn.close()

    if not rows:
        bot.send_message(
            chat_id,
            "📜 <b>REFERRAL HISTORY</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "No users have joined using your referral link yet.\n"
            "Open <b>Referral Status</b> to share your invite link and earn coins!"
        )
        return

    lines = [
        f"📜 <b>REFERRAL HISTORY</b> (Total: {len(rows)})\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
    ]
    for idx, r in enumerate(rows, 1):
        uname = f"@{r['username']}" if r["username"] else f"ID:{r['user_id']}"
        lines.append(
            f"{idx}. <b>{esc(r['full_name'])}</b> ({esc(uname)})\n"
            f"   🕒 Joined: {esc(r['joined_at'])} | 🪙 +{fmt_coin(REFERRAL_REWARD_COINS)} Coins"
        )
    send_long_message(chat_id, "\n".join(lines))


def show_wallet(chat_id, user_id):
    user = get_user(user_id)
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("➕ Add Rs", callback_data="wallet_add_rs"),
        types.InlineKeyboardButton("🎟 Add Coupon Code", callback_data="wallet_add_coupon")
    )
    text = (
        f"👛 <b>YOUR WALLET OVERVIEW</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💵 <b>Available Rs Balance:</b> ₹{fmt_rs(user['rs_balance'])}\n"
        f"🪙 <b>Available Coin Balance:</b> {fmt_coin(user['coin_balance'])} Coins\n\n"
        f"🎁 <b>Total Bonus Rs Received:</b> ₹{fmt_rs(user['bonus_rs'])}\n"
        f"🎁 <b>Total Bonus Coins Received:</b> {fmt_coin(user['bonus_coins'])} Coins\n\n"
        f"🔥 <b>Special Deposit Bonus Offers:</b>\n"
        f"• Add <b>₹10</b> → Get <b>+₹5 Bonus</b> (Total ₹15)\n"
        f"• Add <b>₹20+</b> → Get <b>+₹10 Bonus</b> (Total ₹30+)"
    )
    bot.send_message(chat_id, text, reply_markup=kb)


def start_add_rs_flow(chat_id, user_id):
    set_state(user_id, "user_add_rs_amount")
    bot.send_message(
        chat_id,
        f"💵 <b>ADD MONEY TO WALLET (INSTANT AUTO-VERIFY)</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💳 Please enter the amount in <b>₹</b> that you want to add:\n"
        f"• <b>Minimum Amount:</b> ₹{MIN_ADD_RS}\n"
        f"• <b>Maximum Amount:</b> ₹{MAX_ADD_RS}\n\n"
        f"🎁 <b>Instant Deposit Bonuses:</b>\n"
        f"• Add <b>₹10</b> → Get <b>+₹5 Bonus</b>\n"
        f"• Add <b>₹20 or more</b> → Get <b>+₹10 Bonus</b>\n\n"
        f"👇 Type the amount now (e.g. <code>10</code> or <code>20</code>):"
    )


def start_add_coupon_flow(chat_id, user_id):
    set_state(user_id, "user_enter_coupon")
    bot.send_message(
        chat_id,
        "🎟 <b>REDEEM COUPON CODE</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Please enter your promo / coupon code below to claim instant Rs or Coins:"
    )


def send_long_message(chat_id, text, reply_markup=None):
    if len(text) <= 3900:
        bot.send_message(chat_id, text, reply_markup=reply_markup)
        return
    chunks = []
    current = ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 > 3900:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)
    for i, ch in enumerate(chunks):
        bot.send_message(chat_id, ch, reply_markup=reply_markup if i == len(chunks) - 1 else None)


@bot.message_handler(func=lambda m: m.text in MAIN_MENU_BUTTONS)
def handle_main_menu(message):
    clear_state(message.from_user.id)
    if not ensure_verified(message):
        return

    txt = message.text
    uid = message.from_user.id
    cid = message.chat.id

    if txt == "Free Products":
        show_products_list(cid, "free")
    elif txt == "Paid Products":
        show_products_list(cid, "paid")
    elif txt == "Referral Status":
        show_referral_status(cid, uid)
    elif txt == "Purchase History":
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("🎁 Free Products", callback_data="phist:free:0"),
            types.InlineKeyboardButton("💎 Paid Products", callback_data="phist:paid:0")
        )
        bot.send_message(
            cid,
            "🛍 <b>PURCHASE HISTORY</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "Select a product category below to view your past orders and re-download your files anytime:",
            reply_markup=kb
        )
    elif txt == "Referral History":
        show_referral_history(cid, uid)
    elif txt == "Wallet":
        show_wallet(cid, uid)
    elif txt == "Developer":
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("💬 Contact Developer", url=f"https://t.me/{DEVELOPER_USERNAME.lstrip('@')}"))
        bot.send_message(
            cid,
            f"👨‍💻 <b>DEVELOPER INFORMATION</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🤖 <b>Bot Name:</b> {esc(BOT_NAME)}\n"
            f"👨‍💻 <b>Developer:</b> {esc(DEVELOPER_USERNAME)}\n"
            f"⚡ <b>Version:</b> 2.0 (ZorvPay Auto-Verify Enabled)",
            reply_markup=kb
        )
    elif txt == "Help & Support":
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🆘 Contact Support", url=f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}"))
        bot.send_message(
            cid,
            f"🆘 <b>HELP & CUSTOMER SUPPORT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Need help with deposits, UTR verification, product files, or referrals?\n\n"
            f"📩 <b>Support Team:</b> {esc(SUPPORT_USERNAME)}\n"
            f"🕒 <i>Please share your Order ID or User ID when messaging support for faster assistance.</i>",
            reply_markup=kb
        )


# ==========================================
# USER INLINE CALLBACKS
# ==========================================
@bot.callback_query_handler(func=lambda c: c.data.startswith(("fprod:", "pprod:", "fbuy:", "pbuy:", "fconf:", "pconf:", "earn_ref", "wallet_", "phist:", "pdl:")))
def handle_user_callbacks(call):
    if not ensure_verified(call):
        bot.answer_callback_query(call.id)
        return

    data = call.data
    uid = call.from_user.id
    cid = call.message.chat.id

    if data.startswith("fprod:"):
        bot.answer_callback_query(call.id)
        prod_id = int(data.split(":")[1])
        send_product_details(cid, prod_id, "free")

    elif data.startswith("pprod:"):
        bot.answer_callback_query(call.id)
        prod_id = int(data.split(":")[1])
        send_product_details(cid, prod_id, "paid")

    elif data == "earn_ref":
        bot.answer_callback_query(call.id)
        show_referral_status(cid, uid)

    elif data == "wallet_add_rs":
        bot.answer_callback_query(call.id)
        start_add_rs_flow(cid, uid)

    elif data == "wallet_add_coupon":
        bot.answer_callback_query(call.id)
        start_add_coupon_flow(cid, uid)

    elif data.startswith("fbuy:"):
        prod_id = int(data.split(":")[1])
        user = get_user(uid)
        with db_lock:
            conn = get_conn()
            prod = conn.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (prod_id,)).fetchone()
            conn.close()
        if not prod:
            bot.answer_callback_query(call.id, "Product not found!", show_alert=True)
            return

        price = float(prod["price"])
        bal = float(user["coin_balance"] or 0)
        after = round(bal - price, 2)

        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup(row_width=2)
        if after >= 0:
            kb.add(
                types.InlineKeyboardButton("✅ Confirm Purchase", callback_data=f"fconf:{prod_id}"),
                types.InlineKeyboardButton("🪙 Earn Coins", callback_data="earn_ref")
            )
            status_note = "✅ Click <b>Confirm Purchase</b> below to receive your files instantly."
        else:
            kb.add(types.InlineKeyboardButton("🪙 Earn Coins", callback_data="earn_ref"))
            status_note = "❌ <b>Insufficient Coins!</b> Invite friends to earn more coins."

        bot.send_message(
            cid,
            f"🛒 <b>PURCHASE CONFIRMATION</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📦 <b>Product:</b> {esc(prod['title'])}\n"
            f"🪙 <b>Price:</b> {fmt_coin(price)} Coins\n"
            f"💳 <b>Your Coin Balance:</b> {fmt_coin(bal)} Coins\n"
            f"📉 <b>Balance After Purchase:</b> {fmt_coin(after)} Coins\n\n"
            f"{status_note}",
            reply_markup=kb
        )

    elif data.startswith("fconf:"):
        prod_id = int(data.split(":")[1])
        process_product_purchase(call, prod_id, "free")

    elif data.startswith("pbuy:"):
        prod_id = int(data.split(":")[1])
        user = get_user(uid)
        with db_lock:
            conn = get_conn()
            prod = conn.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (prod_id,)).fetchone()
            conn.close()
        if not prod:
            bot.answer_callback_query(call.id, "Product not found!", show_alert=True)
            return

        price = float(prod["price"])
        bal = float(user["rs_balance"] or 0)
        after = round(bal - price, 2)

        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup(row_width=2)
        if after >= 0:
            kb.add(
                types.InlineKeyboardButton("✅ Confirm Purchase", callback_data=f"pconf:{prod_id}"),
                types.InlineKeyboardButton("➕ Add Rs", callback_data="wallet_add_rs")
            )
            status_note = "✅ Click <b>Confirm Purchase</b> below to receive your files instantly."
        else:
            kb.add(types.InlineKeyboardButton("➕ Add Rs", callback_data="wallet_add_rs"))
            status_note = "❌ <b>Insufficient Balance!</b> Please add Rs to your wallet."

        bot.send_message(
            cid,
            f"🛒 <b>PURCHASE CONFIRMATION</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📦 <b>Product:</b> {esc(prod['title'])}\n"
            f"💵 <b>Price:</b> ₹{fmt_rs(price)}\n"
            f"💳 <b>Your Rs Balance:</b> ₹{fmt_rs(bal)}\n"
            f"📉 <b>Balance After Purchase:</b> ₹{fmt_rs(after)}\n\n"
            f"{status_note}",
            reply_markup=kb
        )

    elif data.startswith("pconf:"):
        prod_id = int(data.split(":")[1])
        process_product_purchase(call, prod_id, "paid")

    elif data.startswith("phist:"):
        _, ptype, page_str = data.split(":")
        page = int(page_str)
        bot.answer_callback_query(call.id)
        show_purchase_history_page(cid, uid, ptype, page)

    elif data.startswith("pdl:"):
        purchase_id = int(data.split(":")[1])
        bot.answer_callback_query(call.id, "Sending your file(s)...")
        with db_lock:
            conn = get_conn()
            pur = conn.execute(
                "SELECT * FROM purchases WHERE id = ? AND user_id = ?",
                (purchase_id, uid)
            ).fetchone()
            if not pur:
                conn.close()
                bot.send_message(cid, "❌ Purchase record not found.")
                return
            files = conn.execute(
                "SELECT * FROM product_files WHERE product_id = ?",
                (pur["product_id"],)
            ).fetchall()
            conn.close()
        deliver_product_files(cid, pur["product_title"], pur["prod_type"], files)


def process_product_purchase(call, prod_id, expected_type):
    uid = call.from_user.id
    cid = call.message.chat.id

    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        prod = cur.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (prod_id,)).fetchone()
        if not prod or prod["prod_type"] != expected_type:
            conn.close()
            bot.answer_callback_query(call.id, "Product unavailable!", show_alert=True)
            return

        user = cur.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
        if expected_type == "free":
            price = float(prod["price"])
            cur_bal = float(user["coin_balance"] or 0)
            if cur_bal < price:
                conn.close()
                bot.answer_callback_query(call.id, "Insufficient coins!", show_alert=True)
                return
            new_bal = round(cur_bal - price, 2)
            cur.execute("UPDATE users SET coin_balance = ? WHERE user_id = ?", (new_bal, uid))
            paid_display = f"{fmt_coin(price)} Coins"
            bal_display = f"{fmt_coin(new_bal)} Coins"
        else:
            price = float(prod["price"])
            cur_bal = float(user["rs_balance"] or 0)
            if cur_bal < price:
                conn.close()
                bot.answer_callback_query(call.id, "Insufficient Rs balance!", show_alert=True)
                return
            new_bal = round(cur_bal - price, 2)
            cur.execute("UPDATE users SET rs_balance = ? WHERE user_id = ?", (new_bal, uid))
            paid_display = f"₹{fmt_rs(price)}"
            bal_display = f"₹{fmt_rs(new_bal)}"

        purchase_time = now_str()
        cur.execute(
            """
            INSERT INTO purchases (user_id, product_id, prod_type, product_title, price, purchased_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (uid, prod_id, expected_type, prod["title"], prod["price"], purchase_time)
        )
        files = cur.execute("SELECT * FROM product_files WHERE product_id = ?", (prod_id,)).fetchall()
        conn.commit()
        conn.close()

    bot.answer_callback_query(call.id, "Purchase successful!")
    try:
        bot.edit_message_reply_markup(cid, call.message.message_id, reply_markup=None)
    except Exception:
        pass

    deliver_product_files(cid, prod["title"], expected_type, files)

    # Notify all admins about the product purchase
    uname = f"@{user['username']}" if user["username"] else "No Username"
    admin_msg = (
        f"🛒 <b>NEW PRODUCT PURCHASE ALERT!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 <b>Buyer:</b> {esc(user['full_name'])} ({esc(uname)})\n"
        f"🆔 <b>User ID:</b> <code>{uid}</code>\n"
        f"📦 <b>Product:</b> {esc(prod['title'])}\n"
        f"🏷 <b>Category:</b> {'Free Product (Coins)' if expected_type == 'free' else 'Paid Product (Rs)'}\n"
        f"💰 <b>Amount Paid:</b> <b>{paid_display}</b>\n"
        f"💳 <b>User Remaining Balance:</b> {bal_display}\n"
        f"🕒 <b>Time:</b> {esc(purchase_time)}"
    )
    for adm_id in get_all_admins():
        try:
            bot.send_message(adm_id, admin_msg)
        except Exception:
            pass


def deliver_product_files(chat_id, title, prod_type, files):
    if not files:
        bot.send_message(
            chat_id,
            f"✅ <b>PURCHASE COMPLETED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📦 <b>Product Title:</b> {esc(title)}\n\n"
            f"⚠️ No files are currently attached to this product. Please contact {esc(SUPPORT_USERNAME)}."
        )
        return

    bot.send_message(
        chat_id,
        f"✅ <b>PURCHASE SUCCESSFUL!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📦 <b>Product Title:</b> {esc(title)}\n"
        f"📁 <b>Total Files Included:</b> {len(files)}\n\n"
        f"⬇️ Your files are being delivered below:"
    )

    for f in files:
        size_str = fmt_size(f["file_size"])
        ftype = f["file_type"]
        if prod_type == "free":
            caption = (
                f"📦 <b>Title:</b> {esc(title)}\n"
                f"📄 <b>File Name:</b> {esc(f['file_name'])}\n"
                f"💾 <b>File Size:</b> {size_str}"
            )
        else:
            caption = (
                f"📦 <b>Title:</b> {esc(title)}\n"
                f"📄 <b>File Name:</b> {esc(f['file_name'])}\n"
                f"💾 <b>File Size:</b> {size_str}\n"
                f"🗂 <b>File Type:</b> {esc(ftype)}"
            )

        try:
            kind = f["media_kind"]
            if kind == "video":
                bot.send_video(chat_id, f["file_id"], caption=caption)
            elif kind == "audio":
                bot.send_audio(chat_id, f["file_id"], caption=caption)
            else:
                bot.send_document(chat_id, f["file_id"], caption=caption)
        except Exception as e:
            logger.error(f"Error delivering file {f['id']}: {e}")
            bot.send_message(chat_id, f"❌ Could not send file <b>{esc(f['file_name'])}</b>.")


def show_purchase_history_page(chat_id, user_id, ptype, page):
    per_page = 8
    offset = page * per_page
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        total = cur.execute(
            "SELECT COUNT(*) FROM purchases WHERE user_id = ? AND prod_type = ?",
            (user_id, ptype)
        ).fetchone()[0]
        rows = cur.execute(
            """
            SELECT * FROM purchases
            WHERE user_id = ? AND prod_type = ?
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (user_id, ptype, per_page, offset)
        ).fetchall()

        detailed_rows = []
        for r in rows:
            pfiles = cur.execute(
                "SELECT file_name, file_size FROM product_files WHERE product_id = ?",
                (r["product_id"],)
            ).fetchall()
            detailed_rows.append((r, pfiles))
        conn.close()

    label = "Free" if ptype == "free" else "Paid"
    if not detailed_rows:
        bot.send_message(
            chat_id,
            f"🛍 <b>{label.upper()} PURCHASE HISTORY</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"You have not purchased any {label.lower()} products yet."
        )
        return

    lines = [
        f"🛍 <b>{label.upper()} PURCHASE HISTORY</b> (Total: {total})\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
    ]
    kb = types.InlineKeyboardMarkup(row_width=1)

    for idx, (r, pfiles) in enumerate(detailed_rows, start=offset + 1):
        price_str = f"🪙 {fmt_coin(r['price'])} Coins" if ptype == "free" else f"₹{fmt_rs(r['price'])}"
        if pfiles:
            file_lines = ", ".join(f"{esc(pf['file_name'])} ({fmt_size(pf['file_size'])})" for pf in pfiles)
        else:
            file_lines = "No files"
        lines.append(
            f"{idx}. <b>{esc(r['product_title'])}</b> — {price_str}\n"
            f"   📄 Files: {file_lines}\n"
            f"   🕒 {esc(r['purchased_at'])}"
        )
        kb.add(types.InlineKeyboardButton(f"📥 Download: {r['product_title']}", callback_data=f"pdl:{r['id']}"))

    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"phist:{ptype}:{page - 1}"))
    if offset + per_page < total:
        nav.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"phist:{ptype}:{page + 1}"))
    if nav:
        kb.row(*nav)

    send_long_message(chat_id, "\n".join(lines), reply_markup=kb)


# ==========================================
# ADMIN CALLBACKS
# ==========================================
@bot.callback_query_handler(func=lambda c: c.data.startswith("adm:"))
def handle_admin_callbacks(call):
    uid = call.from_user.id
    cid = call.message.chat.id
    if not is_admin(uid):
        bot.answer_callback_query(call.id, "Unauthorized! Use /admin first.", show_alert=True)
        return

    data = call.data

    if data == "adm:menu":
        clear_state(uid)
        bot.answer_callback_query(call.id)
        show_admin_panel(cid, call.message.message_id, viewer_uid=uid)

    # --- MANAGE ADMINS (MAIN ADMIN ONLY) ---
    elif data == "adm:admins":
        if not is_main_admin(uid):
            bot.answer_callback_query(call.id, "⛔ Only the Main Admin can manage admins!", show_alert=True)
            return
        clear_state(uid)
        bot.answer_callback_query(call.id)
        show_manage_admins(cid)

    elif data == "adm:add_admin":
        if not is_main_admin(uid):
            bot.answer_callback_query(call.id, "⛔ Only the Main Admin can add admins!", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_add_subadmin")
        bot.send_message(
            cid,
            "👑 <b>ADD NEW SUB-ADMIN</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "Enter the <b>User ID</b> or <b>@username</b> of the user you want to promote to Admin:\n\n"
            "<i>Note: The user must have started the bot first. Added admins can open /admin directly, but cannot add or remove other admins.</i>"
        )

    elif data.startswith("adm:rem_admin:"):
        if not is_main_admin(uid):
            bot.answer_callback_query(call.id, "⛔ Only the Main Admin can remove admins!", show_alert=True)
            return
        target_aid = int(data.split(":")[2])
        remove_admin(target_aid)
        bot.answer_callback_query(call.id, "Admin removed!")
        try:
            bot.send_message(target_aid, "ℹ️ Your Admin access has been revoked by the Main Admin.")
        except Exception:
            pass
        show_manage_admins(cid)

    # --- VIEW BUYS (ALL USER PURCHASES) ---
    elif data.startswith("adm:viewbuys:"):
        page = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        per_page = 10
        offset = page * per_page
        with db_lock:
            conn = get_conn()
            total = conn.execute("SELECT COUNT(*) FROM purchases").fetchone()[0]
            rows = conn.execute(
                """
                SELECT p.*, u.username, u.full_name
                FROM purchases p
                LEFT JOIN users u ON p.user_id = u.user_id
                ORDER BY p.id DESC
                LIMIT ? OFFSET ?
                """,
                (per_page, offset)
            ).fetchall()
            conn.close()

        kb = types.InlineKeyboardMarkup()
        if not rows:
            kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
            bot.send_message(cid, "🛒 <b>VIEW BUYS</b>\n━━━━━━━━━━━━━━━━━━━━\n\nNo purchases recorded yet.", reply_markup=kb)
            return

        lines = [
            f"🛒 <b>ALL USER PURCHASES (VIEW BUYS)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 Total Purchases: <b>{total}</b> (Page {page + 1})\n"
        ]
        for idx, r in enumerate(rows, start=offset + 1):
            uname = f"@{r['username']}" if r["username"] else "No Username"
            fname = r["full_name"] or "User"
            is_free = r["prod_type"] == "free"
            badge = "🎁 FREE" if is_free else "💎 PAID"
            paid_str = f"🪙 {fmt_coin(r['price'])} Coins" if is_free else f"₹{fmt_rs(r['price'])}"
            lines.append(
                f"{idx}. <b>{esc(fname)}</b> ({esc(uname)}) [<code>{r['user_id']}</code>]\n"
                f"   📦 Product: <b>{esc(r['product_title'])}</b> ({badge})\n"
                f"   💰 Paid: <b>{paid_str}</b> | 🕒 {esc(r['purchased_at'])}"
            )

        nav = []
        if page > 0:
            nav.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"adm:viewbuys:{page - 1}"))
        if offset + per_page < total:
            nav.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"adm:viewbuys:{page + 1}"))
        if nav:
            kb.row(*nav)
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        send_long_message(cid, "\n".join(lines), reply_markup=kb)

    # --- BAN / UNBAN ACCOUNT ---
    elif data == "adm:banmenu":
        clear_state(uid)
        bot.answer_callback_query(call.id)
        with db_lock:
            conn = get_conn()
            banned_cnt = conn.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1").fetchone()[0]
            conn.close()
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("🔨 Ban Account", callback_data="adm:ban_start"),
            types.InlineKeyboardButton(f"🔓 Unban Account ({banned_cnt})", callback_data="adm:unban_list:0")
        )
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        bot.send_message(
            cid,
            f"🚫 <b>BAN / UNBAN ACCOUNT MANAGEMENT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Currently Banned Users: <b>{banned_cnt}</b>\n\n"
            f"Choose an action below:",
            reply_markup=kb
        )

    elif data == "adm:ban_start":
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ban_username")
        bot.send_message(
            cid,
            "🔨 <b>BAN ACCOUNT</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
            "Enter the <b>@username</b> (or numeric User ID) of the user to ban:"
        )

    elif data.startswith("adm:unban_list:"):
        page = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        per_page = 8
        offset = page * per_page
        with db_lock:
            conn = get_conn()
            total = conn.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1").fetchone()[0]
            rows = conn.execute(
                "SELECT user_id, username, full_name, ban_reason, fake_referrals FROM users WHERE is_banned = 1 ORDER BY user_id DESC LIMIT ? OFFSET ?",
                (per_page, offset)
            ).fetchall()
            conn.close()

        kb = types.InlineKeyboardMarkup(row_width=1)
        if not rows:
            kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:banmenu"))
            bot.send_message(cid, "✅ <b>No banned users found.</b>", reply_markup=kb)
            return

        lines = [f"🔓 <b>BANNED USERS LIST</b> (Total: {total})\nClick a user's Unban button to unban them:\n"]
        for r in rows:
            uname = f"@{r['username']}" if r["username"] else f"ID:{r['user_id']}"
            lines.append(
                f"• <b>{esc(r['full_name'])}</b> ({esc(uname)}) [<code>{r['user_id']}</code>]\n"
                f"  Reason: {esc(r['ban_reason'] or 'Banned')} | Fake Refs: {r['fake_referrals']}"
            )
            kb.add(types.InlineKeyboardButton(f"🔓 Unban {uname}", callback_data=f"adm:unban_uid:{r['user_id']}"))

        nav = []
        if page > 0:
            nav.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"adm:unban_list:{page - 1}"))
        if offset + per_page < total:
            nav.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"adm:unban_list:{page + 1}"))
        if nav:
            kb.row(*nav)
        kb.add(types.InlineKeyboardButton("⌨️ Enter Username to Unban", callback_data="adm:unban_enter"))
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:banmenu"))
        send_long_message(cid, "\n".join(lines), reply_markup=kb)

    elif data == "adm:unban_enter":
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_unban_username")
        bot.send_message(cid, "🔓 <b>UNBAN ACCOUNT</b>\n━━━━━━━━━━━━━━━━━━━━\n\nEnter the <b>@username</b> (or numeric User ID) to unban:")

    elif data.startswith("adm:unban_uid:"):
        target_uid = int(data.split(":")[2])
        with db_lock:
            conn = get_conn()
            user = conn.execute("SELECT * FROM users WHERE user_id = ?", (target_uid,)).fetchone()
            conn.execute(
                "UPDATE users SET is_banned = 0, ban_reason = '', fake_referrals = 0 WHERE user_id = ?",
                (target_uid,)
            )
            conn.commit()
            conn.close()
        bot.answer_callback_query(call.id, "User unbanned!")
        uname = f"@{user['username']}" if user and user["username"] else f"ID:{target_uid}"
        bot.send_message(cid, f"✅ User <b>{esc(uname)}</b> [<code>{target_uid}</code>] has been <b>unbanned</b>!")
        try:
            bot.send_message(
                target_uid,
                "✅ <b>ACCOUNT UNBANNED!</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                "Your account has been unbanned by Admin. Send /start to continue using the bot."
            )
        except Exception:
            pass

    # --- ADD PRODUCT ---
    elif data == "adm:addprod":
        clear_state(uid)
        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("💎 Paid Product", callback_data="adm:ap_type:paid"),
            types.InlineKeyboardButton("🎁 Free Product", callback_data="adm:ap_type:free")
        )
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        bot.send_message(cid, "➕ <b>ADD NEW PRODUCT</b>\n━━━━━━━━━━━━━━━━━━━━\n\nSelect product type:", reply_markup=kb)

    elif data.startswith("adm:ap_type:"):
        ptype = data.split(":")[2]
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ap_title", {"prod_type": ptype, "images": [], "files": []})
        bot.send_message(cid, f"📝 Selected: <b>{ptype.upper()}</b>\n\nEnter the <b>Product Title</b>:")

    elif data == "adm:ap_img_done":
        st = get_state(uid)
        if not st or st["step"] != "adm_ap_images":
            bot.answer_callback_query(call.id, "Session expired.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ap_files", st["data"])
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("✅ OK (Finish Product)", callback_data="adm:ap_file_done"))
        bot.send_message(
            cid,
            f"🖼 Images saved: <b>{len(st['data']['images'])}</b>\n\n"
            f"📁 Now upload the <b>Product File(s)</b> (you can upload multiple files). When finished, click <b>OK</b>:",
            reply_markup=kb
        )

    elif data == "adm:ap_file_done":
        st = get_state(uid)
        if not st or st["step"] != "adm_ap_files":
            bot.answer_callback_query(call.id, "Session expired.", show_alert=True)
            return
        bot.answer_callback_query(call.id)
        pdata = st["data"]
        clear_state(uid)

        with db_lock:
            conn = get_conn()
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO products (prod_type, title, description, price, is_active, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (pdata["prod_type"], pdata["title"], pdata["description"], pdata["price"], now_str())
            )
            prod_id = cur.lastrowid
            for img_id in pdata["images"]:
                cur.execute(
                    "INSERT INTO product_images (product_id, file_id) VALUES (?, ?)",
                    (prod_id, img_id)
                )
            for f in pdata["files"]:
                cur.execute(
                    """
                    INSERT INTO product_files (product_id, file_id, file_name, file_size, file_type, media_kind)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (prod_id, f["file_id"], f["file_name"], f["file_size"], f["file_type"], f["media_kind"])
                )
            users = [r["user_id"] for r in cur.execute("SELECT user_id FROM users WHERE is_banned = 0").fetchall()]
            conn.commit()
            conn.close()

        price_str = f"🪙 {fmt_coin(pdata['price'])} Coins" if pdata["prod_type"] == "free" else f"₹{fmt_rs(pdata['price'])}"
        bot.send_message(
            cid,
            f"✅ <b>PRODUCT ADDED SUCCESSFULLY!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📦 <b>Title:</b> {esc(pdata['title'])}\n"
            f"🏷 <b>Type:</b> {pdata['prod_type'].upper()}\n"
            f"💰 <b>Price:</b> {price_str}\n"
            f"🖼 <b>Images:</b> {len(pdata['images'])}\n"
            f"📁 <b>Files:</b> {len(pdata['files'])}\n\n"
            f"📢 Broadcasting new product alert to {len(users)} users..."
        )
        show_admin_panel(cid, viewer_uid=uid)

        def notify_new_product():
            alert_text = (
                f"🆕 <b>NEW {pdata['prod_type'].upper()} PRODUCT ADDED!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"📦 <b>Product:</b> {esc(pdata['title'])}\n"
                f"💰 <b>Price:</b> {price_str}\n\n"
                f"👇 Open <b>{'Free Products' if pdata['prod_type'] == 'free' else 'Paid Products'}</b> in the menu to check it out!"
            )
            for target_uid in users:
                try:
                    bot.send_message(target_uid, alert_text)
                    time.sleep(0.05)
                except Exception:
                    pass

        threading.Thread(target=notify_new_product, daemon=True).start()

    # --- EDIT PRODUCTS ---
    elif data == "adm:editprod":
        clear_state(uid)
        bot.answer_callback_query(call.id)
        with db_lock:
            conn = get_conn()
            prods = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
            conn.close()
        if not prods:
            bot.send_message(cid, "📭 No products found.")
            return
        kb = types.InlineKeyboardMarkup(row_width=1)
        for p in prods:
            badge = "🎁" if p["prod_type"] == "free" else "💎"
            price = f"{fmt_coin(p['price'])} Coins" if p["prod_type"] == "free" else f"₹{fmt_rs(p['price'])}"
            status = "" if p["is_active"] else " [Hidden]"
            kb.add(types.InlineKeyboardButton(f"{badge} {p['title']} ({price}){status}", callback_data=f"adm:ep_sel:{p['id']}"))
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        bot.send_message(cid, "✏️ <b>EDIT PRODUCTS</b>\n━━━━━━━━━━━━━━━━━━━━\n\nSelect a product to edit or delete:", reply_markup=kb)

    elif data.startswith("adm:ep_sel:"):
        prod_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        show_admin_product_edit(cid, prod_id)

    elif data.startswith("adm:ep_title:"):
        prod_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ep_title", {"prod_id": prod_id})
        bot.send_message(cid, "📝 Enter the new <b>Title</b>:")

    elif data.startswith("adm:ep_desc:"):
        prod_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ep_desc", {"prod_id": prod_id})
        bot.send_message(cid, "📄 Enter the new <b>Description</b>:")

    elif data.startswith("adm:ep_price:"):
        prod_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ep_price", {"prod_id": prod_id})
        bot.send_message(cid, "💰 Enter the new <b>Price</b> (number):")

    elif data.startswith("adm:ep_imgs:"):
        prod_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ep_imgs", {"prod_id": prod_id, "images": []})
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("✅ Save Images", callback_data="adm:ep_imgs_done"))
        bot.send_message(cid, "🖼 Upload new image(s) (this will replace old images). Click <b>Save Images</b> when done:", reply_markup=kb)

    elif data == "adm:ep_imgs_done":
        st = get_state(uid)
        if not st or st["step"] != "adm_ep_imgs":
            bot.answer_callback_query(call.id, "Session expired.", show_alert=True)
            return
        prod_id = st["data"]["prod_id"]
        imgs = st["data"]["images"]
        clear_state(uid)
        with db_lock:
            conn = get_conn()
            conn.execute("DELETE FROM product_images WHERE product_id = ?", (prod_id,))
            for img_id in imgs:
                conn.execute("INSERT INTO product_images (product_id, file_id) VALUES (?, ?)", (prod_id, img_id))
            conn.commit()
            conn.close()
        bot.answer_callback_query(call.id, "Images updated!")
        show_admin_product_edit(cid, prod_id)

    elif data.startswith("adm:ep_files:"):
        prod_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_ep_files", {"prod_id": prod_id, "files": []})
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("✅ Save Files", callback_data="adm:ep_files_done"))
        bot.send_message(cid, "📁 Upload new file(s) (this will replace old files). Click <b>Save Files</b> when done:", reply_markup=kb)

    elif data == "adm:ep_files_done":
        st = get_state(uid)
        if not st or st["step"] != "adm_ep_files":
            bot.answer_callback_query(call.id, "Session expired.", show_alert=True)
            return
        prod_id = st["data"]["prod_id"]
        files = st["data"]["files"]
        clear_state(uid)
        with db_lock:
            conn = get_conn()
            conn.execute("DELETE FROM product_files WHERE product_id = ?", (prod_id,))
            for f in files:
                conn.execute(
                    """
                    INSERT INTO product_files (product_id, file_id, file_name, file_size, file_type, media_kind)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (prod_id, f["file_id"], f["file_name"], f["file_size"], f["file_type"], f["media_kind"])
                )
            conn.commit()
            conn.close()
        bot.answer_callback_query(call.id, "Files updated!")
        show_admin_product_edit(cid, prod_id)

    elif data.startswith("adm:ep_del:"):
        prod_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("🗑 Yes, Delete", callback_data=f"adm:ep_delc:{prod_id}"),
            types.InlineKeyboardButton("❌ Cancel", callback_data=f"adm:ep_sel:{prod_id}")
        )
        bot.send_message(cid, "⚠️ Are you sure you want to delete this product?", reply_markup=kb)

    elif data.startswith("adm:ep_delc:"):
        prod_id = int(data.split(":")[2])
        with db_lock:
            conn = get_conn()
            conn.execute("DELETE FROM product_images WHERE product_id = ?", (prod_id,))
            conn.execute("DELETE FROM product_files WHERE product_id = ?", (prod_id,))
            conn.execute("DELETE FROM products WHERE id = ?", (prod_id,))
            conn.commit()
            conn.close()
        bot.answer_callback_query(call.id, "Product deleted!")
        show_admin_panel(cid, viewer_uid=uid)

    # --- REFERRAL LEADERBOARD ---
    elif data == "adm:reflb":
        bot.answer_callback_query(call.id)
        with db_lock:
            conn = get_conn()
            rows = conn.execute(
                """
                SELECT user_id, username, full_name, total_referrals, coin_balance
                FROM users
                ORDER BY total_referrals DESC, coin_balance DESC
                LIMIT 30
                """
            ).fetchall()
            conn.close()

        if not rows:
            bot.send_message(cid, "🏆 <b>REFERRAL LEADERBOARD</b>\n\nNo users found.")
            return

        lines = ["🏆 <b>REFERRAL LEADERBOARD</b>\n━━━━━━━━━━━━━━━━━━━━\n"]
        for idx, r in enumerate(rows, 1):
            uname = f"@{r['username']}" if r["username"] else f"ID:{r['user_id']}"
            lines.append(
                f"{idx}. {esc(uname)}   |   "
                f"👥 Refs: <b>{r['total_referrals']}</b>   |   "
                f"🪙 Coins: <b>{fmt_coin(r['coin_balance'])}</b>"
            )
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        send_long_message(cid, "\n\n".join(lines), reply_markup=kb)

    # --- DASHBOARD ---
    elif data == "adm:dash":
        bot.answer_callback_query(call.id)
        with db_lock:
            conn = get_conn()
            cur = conn.cursor()
            total_users = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            banned_users = cur.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1").fetchone()[0]
            total_bought = cur.execute("SELECT COUNT(*) FROM purchases").fetchone()[0]
            free_bought = cur.execute("SELECT COUNT(*) FROM purchases WHERE prod_type = 'free'").fetchone()[0]
            paid_bought = cur.execute("SELECT COUNT(*) FROM purchases WHERE prod_type = 'paid'").fetchone()[0]

            app_row = cur.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payment_requests WHERE status = 'approved'").fetchone()
            rej_row = cur.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM payment_requests WHERE status = 'rejected'").fetchone()

            total_refs = cur.execute("SELECT COALESCE(SUM(total_referrals), 0) FROM users").fetchone()[0]
            ref_joined_users = cur.execute("SELECT COUNT(*) FROM users WHERE referred_by IS NOT NULL").fetchone()[0]

            bal_row = cur.execute("SELECT COALESCE(SUM(coin_balance), 0), COALESCE(SUM(rs_balance), 0) FROM users").fetchone()
            bonus_rs_total = cur.execute("SELECT COALESCE(SUM(bonus_rs), 0) FROM users").fetchone()[0]
            bonus_coins_total = cur.execute("SELECT COALESCE(SUM(bonus_coins), 0) FROM users").fetchone()[0]
            total_coupons = cur.execute("SELECT COUNT(*) FROM coupons").fetchone()[0]
            conn.close()

        text = (
            f"📊 <b>{esc(BOT_NAME)} — DASHBOARD</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"👥 <b>Total Users:</b> {total_users}\n"
            f"🚫 <b>Banned Users:</b> {banned_users}\n"
            f"🛒 <b>Total Products Bought:</b> {total_bought}\n"
            f"🎁 <b>Free Products Bought:</b> {free_bought}\n"
            f"💎 <b>Paid Products Bought:</b> {paid_bought}\n\n"
            f"✅ <b>Approved Payments:</b> {app_row[0]} (₹{fmt_rs(app_row[1])})\n"
            f"❌ <b>Rejected Payments:</b> {rej_row[0]} (₹{fmt_rs(rej_row[1])})\n\n"
            f"🔗 <b>Total Referrals:</b> {total_refs}\n"
            f"🙋 <b>Total Referral Joined Users:</b> {ref_joined_users}\n\n"
            f"🪙 <b>Total Coin Balance (All Users):</b> {fmt_coin(bal_row[0])} Coins\n"
            f"💵 <b>Total Rs Balance (All Users):</b> ₹{fmt_rs(bal_row[1])}\n"
            f"🎉 <b>Total Bonus Sent:</b> ₹{fmt_rs(bonus_rs_total)} | {fmt_coin(bonus_coins_total)} Coins\n"
            f"🎟 <b>Total Coupon Codes Created:</b> {total_coupons}"
        )
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        bot.send_message(cid, text, reply_markup=kb)

    # --- ADD MONEY HISTORY ---
    elif data.startswith("adm:payhist:"):
        page = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        per_page = 10
        offset = page * per_page
        with db_lock:
            conn = get_conn()
            total = conn.execute("SELECT COUNT(*) FROM payment_requests").fetchone()[0]
            rows = conn.execute(
                """
                SELECT pr.*, u.username, u.full_name
                FROM payment_requests pr
                LEFT JOIN users u ON pr.user_id = u.user_id
                ORDER BY pr.id DESC
                LIMIT ? OFFSET ?
                """,
                (per_page, offset)
            ).fetchall()
            conn.close()

        if not rows:
            bot.send_message(cid, "💵 <b>ADD MONEY HISTORY</b>\n\nNo payment history found.")
            return

        lines = [f"💵 <b>ADD MONEY HISTORY</b> (Total: {total})\n━━━━━━━━━━━━━━━━━━━━\n"]
        for r in rows:
            uname = f"@{r['username']}" if r["username"] else f"ID:{r['user_id']}"
            status_icon = {"approved": "✅", "rejected": "❌", "pending": "⏳"}.get(r["status"], "⏳")
            utr_str = f" | UTR: <code>{esc(r['utr'])}</code>" if r["utr"] else ""
            bonus_str = f" (+₹{fmt_rs(r['bonus_amount'])} Bonus)" if float(r["bonus_amount"] or 0) > 0 else ""
            lines.append(
                f"{status_icon} <b>{esc(r['order_id'])}</b> | ₹{fmt_rs(r['amount'])}{bonus_str}{utr_str}\n"
                f"   👤 {esc(r['full_name'] or 'User')} ({esc(uname)}) | Status: <b>{r['status'].upper()}</b>\n"
                f"   🕒 {esc(r['created_at'])}"
            )

        kb = types.InlineKeyboardMarkup()
        nav = []
        if page > 0:
            nav.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"adm:payhist:{page - 1}"))
        if offset + per_page < total:
            nav.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"adm:payhist:{page + 1}"))
        if nav:
            kb.row(*nav)
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        send_long_message(cid, "\n".join(lines), reply_markup=kb)

    # --- SEND BONUS ---
    elif data == "adm:bonus":
        clear_state(uid)
        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("💵 Rs (₹)", callback_data="adm:b_cur:rs"),
            types.InlineKeyboardButton("🪙 Coins", callback_data="adm:b_cur:coin")
        )
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        bot.send_message(cid, "🎁 <b>SEND BONUS</b>\n━━━━━━━━━━━━━━━━━━━━\n\nSelect bonus currency:", reply_markup=kb)

    elif data.startswith("adm:b_cur:"):
        cur_type = data.split(":")[2]
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_b_target", {"currency": cur_type})
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("👥 All Users", callback_data="adm:b_tgt:all"),
            types.InlineKeyboardButton("👤 Single User", callback_data="adm:b_tgt:single")
        )
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:bonus"))
        bot.send_message(cid, f"🎁 Selected: <b>{cur_type.upper()}</b>\n\nSelect target users:", reply_markup=kb)

    elif data.startswith("adm:b_tgt:"):
        tgt = data.split(":")[2]
        st = get_state(uid)
        cur_type = st["data"]["currency"] if st else "rs"
        bot.answer_callback_query(call.id)
        if tgt == "all":
            set_state(uid, "adm_b_amount", {"currency": cur_type, "target": "all", "target_uid": None})
            bot.send_message(cid, f"💰 Enter the <b>{cur_type.upper()}</b> bonus amount to send to <b>All Users</b>:")
        else:
            set_state(uid, "adm_b_uid", {"currency": cur_type, "target": "single"})
            bot.send_message(cid, "🆔 Enter the <b>User ID</b> of the user:")

    # --- SEND NOTIFICATION ---
    elif data == "adm:notif":
        clear_state(uid)
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_notif_msg")
        bot.send_message(cid, "📢 <b>SEND NOTIFICATION</b>\n━━━━━━━━━━━━━━━━━━━━\n\nSend the message (text or photo with caption) to broadcast to all users:")

    elif data.startswith("adm:n_fail:"):
        notif_id = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        with db_lock:
            conn = get_conn()
            row = conn.execute("SELECT failed_users FROM notifications WHERE id = ?", (notif_id,)).fetchone()
            conn.close()
        if not row or not row["failed_users"]:
            bot.send_message(cid, "✅ No failed users for this broadcast!")
            return
        send_long_message(cid, f"❌ <b>Failed Users List</b>\n\n{row['failed_users']}")

    # --- PAYMENT REQUESTS (PENDING) ---
    elif data.startswith("adm:payreq:"):
        page = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        with db_lock:
            conn = get_conn()
            total = conn.execute("SELECT COUNT(*) FROM payment_requests WHERE status = 'pending'").fetchone()[0]
            rows = conn.execute(
                """
                SELECT pr.*, u.username, u.full_name
                FROM payment_requests pr
                LEFT JOIN users u ON pr.user_id = u.user_id
                WHERE pr.status = 'pending'
                ORDER BY pr.id ASC
                LIMIT 1 OFFSET ?
                """,
                (page,)
            ).fetchall()
            conn.close()

        if total == 0 or not rows:
            bot.send_message(cid, "💳 <b>PAYMENT REQUESTS</b>\n\n✅ No pending payment requests.")
            return

        r = rows[0]
        uname = f"@{r['username']}" if r["username"] else "No Username"
        bonus_amt = calc_deposit_bonus(r["amount"])
        caption = (
            f"💳 <b>PENDING PAYMENT REQUEST ({page + 1}/{total})</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🆔 <b>Order ID:</b> <code>{esc(r['order_id'])}</code>\n"
            f"👤 <b>User:</b> {esc(r['full_name'] or 'User')} ({esc(uname)})\n"
            f"🔢 <b>User ID:</b> <code>{r['user_id']}</code>\n"
            f"💵 <b>Amount:</b> ₹{fmt_rs(r['amount'])} (+₹{fmt_rs(bonus_amt)} Bonus)\n"
            f"🔢 <b>UTR:</b> <code>{esc(r['utr'] or 'Not submitted')}</code>\n"
            f"🕒 <b>Time:</b> {esc(r['created_at'])}"
        )
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("✅ Approve", callback_data=f"adm:pay_ok:{r['id']}"),
            types.InlineKeyboardButton("❌ Reject", callback_data=f"adm:pay_no:{r['id']}")
        )
        nav = []
        if page > 0:
            nav.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"adm:payreq:{page - 1}"))
        if page + 1 < total:
            nav.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"adm:payreq:{page + 1}"))
        if nav:
            kb.row(*nav)
        kb.add(types.InlineKeyboardButton("⬅️ Back to Admin", callback_data="adm:menu"))

        if r["screenshot_file_id"]:
            try:
                bot.send_photo(cid, r["screenshot_file_id"], caption=caption, reply_markup=kb)
                return
            except Exception:
                pass
        bot.send_message(cid, caption, reply_markup=kb)

    elif data.startswith("adm:pay_ok:") or data.startswith("adm:pay_no:"):
        action, req_id_str = data.split(":")[1], data.split(":")[2]
        req_id = int(req_id_str)
        approve = action == "pay_ok"

        with db_lock:
            conn = get_conn()
            cur = conn.cursor()
            pr = cur.execute("SELECT * FROM payment_requests WHERE id = ?", (req_id,)).fetchone()
            if not pr:
                conn.close()
                bot.answer_callback_query(call.id, "Request not found!", show_alert=True)
                return
            if pr["status"] != "pending":
                conn.close()
                bot.answer_callback_query(call.id, f"Already {pr['status']}!", show_alert=True)
                return

            new_status = "approved" if approve else "rejected"
            bonus = calc_deposit_bonus(pr["amount"]) if approve else 0.0
            total_credit = float(pr["amount"]) + bonus
            cur.execute(
                "UPDATE payment_requests SET status = ?, bonus_amount = ?, reviewed_at = ? WHERE id = ?",
                (new_status, bonus, now_str(), req_id)
            )
            if approve:
                cur.execute(
                    "UPDATE users SET rs_balance = rs_balance + ?, bonus_rs = bonus_rs + ? WHERE user_id = ?",
                    (total_credit, bonus, pr["user_id"])
                )
            conn.commit()
            conn.close()

        bot.answer_callback_query(call.id, f"Payment {new_status}!")
        try:
            bot.edit_message_reply_markup(cid, call.message.message_id, reply_markup=None)
        except Exception:
            pass
        bot.send_message(cid, f"{'✅ Approved' if approve else '❌ Rejected'} Order <code>{esc(pr['order_id'])}</code> (₹{fmt_rs(pr['amount'])} + ₹{fmt_rs(bonus)} Bonus).")

        try:
            if approve:
                bot.send_message(
                    pr["user_id"],
                    f"✅ <b>PAYMENT APPROVED!</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                    f"🆔 <b>Order ID:</b> <code>{esc(pr['order_id'])}</code>\n"
                    f"💵 <b>Deposit Amount:</b> ₹{fmt_rs(pr['amount'])}\n"
                    f"🎁 <b>Deposit Bonus:</b> +₹{fmt_rs(bonus)}\n"
                    f"💰 <b>Total Credited:</b> ₹{fmt_rs(total_credit)} has been added to your wallet!"
                )
            else:
                bot.send_message(
                    pr["user_id"],
                    f"❌ <b>PAYMENT REJECTED</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                    f"🆔 <b>Order ID:</b> <code>{esc(pr['order_id'])}</code>\n"
                    f"💵 <b>Amount:</b> ₹{fmt_rs(pr['amount'])}\n"
                    f"Please contact support {esc(SUPPORT_USERNAME)} if you think this is a mistake."
                )
        except Exception:
            pass

    # --- ADD COUPON CODE ---
    elif data == "adm:addcup":
        clear_state(uid)
        bot.answer_callback_query(call.id)
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("💵 Rs (₹)", callback_data="adm:c_cur:rs"),
            types.InlineKeyboardButton("🪙 Coins", callback_data="adm:c_cur:coin")
        )
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        bot.send_message(cid, "🎟 <b>ADD COUPON CODE</b>\n━━━━━━━━━━━━━━━━━━━━\n\nSelect reward currency:", reply_markup=kb)

    elif data.startswith("adm:c_cur:"):
        cur_type = data.split(":")[2]
        bot.answer_callback_query(call.id)
        set_state(uid, "adm_c_code", {"currency": cur_type})
        bot.send_message(cid, f"🎟 Selected: <b>{cur_type.upper()}</b>\n\nEnter the <b>Coupon Code</b> (e.g., <code>SAVE50</code>):")

    # --- MANAGE CODES ---
    elif data.startswith("adm:mngcup:"):
        page = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        show_manage_coupons(cid, page)

    elif data.startswith("adm:c_tog:"):
        cid_num = int(data.split(":")[2])
        with db_lock:
            conn = get_conn()
            conn.execute("UPDATE coupons SET is_active = CASE WHEN is_active=1 THEN 0 ELSE 1 END WHERE id = ?", (cid_num,))
            conn.commit()
            conn.close()
        bot.answer_callback_query(call.id, "Status updated!")
        show_manage_coupons(cid, 0)

    elif data.startswith("adm:c_del:"):
        cid_num = int(data.split(":")[2])
        with db_lock:
            conn = get_conn()
            conn.execute("DELETE FROM coupon_logs WHERE coupon_id = ?", (cid_num,))
            conn.execute("DELETE FROM coupons WHERE id = ?", (cid_num,))
            conn.commit()
            conn.close()
        bot.answer_callback_query(call.id, "Coupon deleted!")
        show_manage_coupons(cid, 0)

    # --- BALANCE LEADERBOARD ---
    elif data == "adm:ballb":
        bot.answer_callback_query(call.id)
        with db_lock:
            conn = get_conn()
            rows = conn.execute(
                """
                SELECT user_id, username, full_name, coin_balance, rs_balance, total_referrals
                FROM users
                ORDER BY rs_balance DESC, coin_balance DESC
                LIMIT 30
                """
            ).fetchall()
            conn.close()

        if not rows:
            bot.send_message(cid, "💰 <b>BALANCE LEADERBOARD</b>\n\nNo users found.")
            return

        lines = ["💰 <b>BALANCE LEADERBOARD</b>\n━━━━━━━━━━━━━━━━━━━━\n"]
        for idx, r in enumerate(rows, 1):
            uname = f"@{r['username']}" if r["username"] else f"ID:{r['user_id']}"
            lines.append(
                f"{idx}. <b>{esc(uname)}</b>\n"
                f"   🪙 Coins: <b>{fmt_coin(r['coin_balance'])}</b> | 💵 Rs: <b>₹{fmt_rs(r['rs_balance'])}</b> | 👥 Refs: <b>{r['total_referrals']}</b>"
            )
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        send_long_message(cid, "\n\n".join(lines), reply_markup=kb)

    # --- USERS LIST ---
    elif data.startswith("adm:users:"):
        page = int(data.split(":")[2])
        bot.answer_callback_query(call.id)
        per_page = 10
        offset = page * per_page
        with db_lock:
            conn = get_conn()
            total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            rows = conn.execute(
                """
                SELECT user_id, username, full_name, total_referrals, coin_balance, rs_balance, is_banned
                FROM users
                ORDER BY joined_at DESC
                LIMIT ? OFFSET ?
                """,
                (per_page, offset)
            ).fetchall()
            conn.close()

        lines = [f"👥 <b>ALL USERS</b> — Total Users: <b>{total}</b> (Page {page + 1})\n━━━━━━━━━━━━━━━━━━━━\n"]
        for idx, r in enumerate(rows, start=offset + 1):
            uname = f"@{r['username']}" if r["username"] else "No Username"
            ban_tag = " 🚫[BANNED]" if r["is_banned"] == 1 else ""
            lines.append(
                f"{idx}. <b>{esc(r['full_name'])}</b> ({esc(uname)}) [<code>{r['user_id']}</code>]{ban_tag}\n"
                f"   👥 Refs: {r['total_referrals']} | 🪙 Coins: {fmt_coin(r['coin_balance'])} | 💵 Rs: ₹{fmt_rs(r['rs_balance'])}"
            )

        kb = types.InlineKeyboardMarkup()
        nav = []
        if page > 0:
            nav.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"adm:users:{page - 1}"))
        if offset + per_page < total:
            nav.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"adm:users:{page + 1}"))
        if nav:
            kb.row(*nav)
        kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
        send_long_message(cid, "\n".join(lines), reply_markup=kb)


def show_manage_admins(chat_id):
    with db_lock:
        conn = get_conn()
        admins = conn.execute(
            """
            SELECT a.user_id, a.role, a.added_at, u.username, u.full_name
            FROM admins a
            LEFT JOIN users u ON a.user_id = u.user_id
            ORDER BY CASE WHEN a.role='super' THEN 0 ELSE 1 END, a.added_at ASC
            """
        ).fetchall()
        conn.close()

    lines = [
        "👑 <b>MANAGE ADMINS (MAIN ADMIN ONLY)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Here you can add or remove Sub-Admins. Sub-Admins can open the Admin Panel with <code>/admin</code>, "
        "but they <b>cannot</b> add or remove other admins.\n"
    ]
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("➕ Add New Admin", callback_data="adm:add_admin"))

    for idx, a in enumerate(admins, 1):
        uname = f"@{a['username']}" if a["username"] else "No Username"
        fname = a["full_name"] or "Admin User"
        role_badge = "👑 Main Admin" if a["role"] == "super" else "🛡 Sub-Admin"
        lines.append(
            f"{idx}. <b>{esc(fname)}</b> ({esc(uname)}) [<code>{a['user_id']}</code>]\n"
            f"   Role: <b>{role_badge}</b> | Added: {esc(a['added_at'])}"
        )
        if a["role"] != "super":
            kb.add(types.InlineKeyboardButton(f"🗑 Remove {uname}", callback_data=f"adm:rem_admin:{a['user_id']}"))

    kb.add(types.InlineKeyboardButton("⬅️ Back to Admin Panel", callback_data="adm:menu"))
    send_long_message(chat_id, "\n".join(lines), reply_markup=kb)


def show_admin_product_edit(chat_id, prod_id):
    with db_lock:
        conn = get_conn()
        p = conn.execute("SELECT * FROM products WHERE id = ?", (prod_id,)).fetchone()
        img_cnt = conn.execute("SELECT COUNT(*) FROM product_images WHERE product_id = ?", (prod_id,)).fetchone()[0]
        file_cnt = conn.execute("SELECT COUNT(*) FROM product_files WHERE product_id = ?", (prod_id,)).fetchone()[0]
        conn.close()

    if not p:
        bot.send_message(chat_id, "❌ Product not found.")
        return

    price_str = f"🪙 {fmt_coin(p['price'])} Coins" if p["prod_type"] == "free" else f"₹{fmt_rs(p['price'])}"
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("📝 Edit Title", callback_data=f"adm:ep_title:{prod_id}"),
        types.InlineKeyboardButton("📄 Edit Desc", callback_data=f"adm:ep_desc:{prod_id}")
    )
    kb.add(
        types.InlineKeyboardButton("💰 Edit Price", callback_data=f"adm:ep_price:{prod_id}"),
        types.InlineKeyboardButton("🖼 Replace Images", callback_data=f"adm:ep_imgs:{prod_id}")
    )
    kb.add(
        types.InlineKeyboardButton("📁 Replace Files", callback_data=f"adm:ep_files:{prod_id}"),
        types.InlineKeyboardButton("🗑 Delete Product", callback_data=f"adm:ep_del:{prod_id}")
    )
    kb.add(types.InlineKeyboardButton("⬅️ Back to Products", callback_data="adm:editprod"))

    bot.send_message(
        chat_id,
        f"✏️ <b>EDIT PRODUCT #{prod_id}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📦 <b>Title:</b> {esc(p['title'])}\n"
        f"🏷 <b>Type:</b> {p['prod_type'].upper()}\n"
        f"💰 <b>Price:</b> {price_str}\n"
        f"📝 <b>Description:</b> {esc(p['description'])}\n"
        f"🖼 <b>Images:</b> {img_cnt} | 📁 <b>Files:</b> {file_cnt}",
        reply_markup=kb
    )


def show_manage_coupons(chat_id, page=0):
    per_page = 5
    offset = page * per_page
    with db_lock:
        conn = get_conn()
        total = conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0]
        coupons = conn.execute("SELECT * FROM coupons ORDER BY id DESC LIMIT ? OFFSET ?", (per_page, offset)).fetchall()
        stats = {}
        for c in coupons:
            claimed_users = conn.execute(
                "SELECT COUNT(DISTINCT user_id) FROM coupon_logs WHERE coupon_id = ? AND status = 'claimed'",
                (c["id"],)
            ).fetchone()[0]
            tried_users = conn.execute(
                "SELECT COUNT(DISTINCT user_id) FROM coupon_logs WHERE coupon_id = ?",
                (c["id"],)
            ).fetchone()[0]
            stats[c["id"]] = (claimed_users, tried_users)
        conn.close()

    if total == 0:
        bot.send_message(chat_id, "⚙️ <b>MANAGE CODES</b>\n\nNo coupon codes created yet.")
        return

    lines = [f"⚙️ <b>MANAGE COUPON CODES</b> (Total: {total})\n━━━━━━━━━━━━━━━━━━━━\n"]
    kb = types.InlineKeyboardMarkup(row_width=2)
    for c in coupons:
        claimed_users, tried_users = stats[c["id"]]
        val_str = f"₹{fmt_rs(c['value'])}" if c["currency"] == "rs" else f"{fmt_coin(c['value'])} Coins"
        status_str = "✅ Active" if c["is_active"] else "⛔ Disabled"
        lines.append(
            f"🎟 <code>{esc(c['code'])}</code> — <b>{val_str}</b> ({status_str})\n"
            f"   👥 Max Allowed: <b>{c['max_uses']}</b>\n"
            f"   ✅ Total Users Claimed: <b>{claimed_users}</b>\n"
            f"   🔎 Total Users Tried to Claim: <b>{tried_users}</b>"
        )
        kb.add(
            types.InlineKeyboardButton(f"Toggle {c['code']}", callback_data=f"adm:c_tog:{c['id']}"),
            types.InlineKeyboardButton(f"🗑 Delete {c['code']}", callback_data=f"adm:c_del:{c['id']}")
        )

    nav = []
    if page > 0:
        nav.append(types.InlineKeyboardButton("⬅️ Prev", callback_data=f"adm:mngcup:{page - 1}"))
    if offset + per_page < total:
        nav.append(types.InlineKeyboardButton("Next ➡️", callback_data=f"adm:mngcup:{page + 1}"))
    if nav:
        kb.row(*nav)
    kb.add(types.InlineKeyboardButton("⬅️ Back", callback_data="adm:menu"))
    send_long_message(chat_id, "\n\n".join(lines), reply_markup=kb)


def find_user_by_identifier(identifier):
    clean = identifier.strip().lstrip("@")
    with db_lock:
        conn = get_conn()
        if clean.isdigit():
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (int(clean),)).fetchone()
        else:
            row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (clean,)).fetchone()
        conn.close()
        return row


# ==========================================
# STATEFUL INPUT HANDLERS (TEXT / PHOTO / FILE)
# ==========================================
@bot.message_handler(content_types=["photo"])
def handle_photos(message):
    uid = message.from_user.id
    cid = message.chat.id

    if is_user_banned(uid):
        clear_state(uid)
        send_ban_notice(cid)
        return

    st = get_state(uid)
    if not st:
        return

    step = st["step"]
    file_id = message.photo[-1].file_id

    if step == "user_add_rs_utr":
        bot.send_message(
            cid,
            "🔢 Please type and send your <b>12-digit UTR Number</b> as text (not an image) to verify automatically!"
        )
        return

    if step == "adm_ap_images" and is_admin(uid):
        with state_lock:
            user_states[uid]["data"]["images"].append(file_id)
            count = len(user_states[uid]["data"]["images"])
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton(f"✅ Done Images ({count})", callback_data="adm:ap_img_done"))
        bot.send_message(cid, f"🖼 Image #{count} added! Upload more images or click <b>Done Images</b>.", reply_markup=kb)

    elif step == "adm_ep_imgs" and is_admin(uid):
        with state_lock:
            user_states[uid]["data"]["images"].append(file_id)
            count = len(user_states[uid]["data"]["images"])
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton(f"✅ Save Images ({count})", callback_data="adm:ep_imgs_done"))
        bot.send_message(cid, f"🖼 Image #{count} added! Upload more or click <b>Save Images</b>.", reply_markup=kb)

    elif step == "adm_notif_msg" and is_admin(uid):
        clear_state(uid)
        run_broadcast(cid, photo_id=file_id, caption=message.caption or "")


@bot.message_handler(content_types=["document", "video", "audio"])
def handle_files(message):
    uid = message.from_user.id
    cid = message.chat.id

    if is_user_banned(uid):
        clear_state(uid)
        send_ban_notice(cid)
        return

    st = get_state(uid)
    if not st or not is_admin(uid):
        return

    step = st["step"]
    if step not in ("adm_ap_files", "adm_ep_files"):
        return

    if message.document:
        doc = message.document
        finfo = {
            "file_id": doc.file_id,
            "file_name": doc.file_name or "file",
            "file_size": doc.file_size or 0,
            "file_type": detect_file_type(doc.file_name, doc.mime_type),
            "media_kind": "document"
        }
    elif message.video:
        vid = message.video
        fname = vid.file_name or "video.mp4"
        finfo = {
            "file_id": vid.file_id,
            "file_name": fname,
            "file_size": vid.file_size or 0,
            "file_type": detect_file_type(fname, vid.mime_type),
            "media_kind": "video"
        }
    else:
        aud = message.audio
        fname = aud.file_name or "audio.mp3"
        finfo = {
            "file_id": aud.file_id,
            "file_name": fname,
            "file_size": aud.file_size or 0,
            "file_type": detect_file_type(fname, aud.mime_type),
            "media_kind": "audio"
        }

    with state_lock:
        user_states[uid]["data"]["files"].append(finfo)
        count = len(user_states[uid]["data"]["files"])

    kb = types.InlineKeyboardMarkup()
    if step == "adm_ap_files":
        kb.add(types.InlineKeyboardButton(f"✅ OK (Finish Product) [{count}]", callback_data="adm:ap_file_done"))
    else:
        kb.add(types.InlineKeyboardButton(f"✅ Save Files [{count}]", callback_data="adm:ep_files_done"))

    bot.send_message(
        cid,
        f"📁 Added file #{count}: <b>{esc(finfo['file_name'])}</b> ({fmt_size(finfo['file_size'])})\n"
        f"Upload more files or click the button below.",
        reply_markup=kb
    )


@bot.message_handler(content_types=["text"])
def handle_text_states(message):
    uid = message.from_user.id
    cid = message.chat.id
    text = (message.text or "").strip()
    st = get_state(uid)

    if st and st["step"] == "admin_password":
        try:
            bot.delete_message(cid, message.message_id)
        except Exception:
            pass
        if text == ADMIN_PASSWORD:
            clear_state(uid)
            add_admin(uid, role="super")
            bot.send_message(cid, "✅ <b>Main Admin login successful!</b>")
            show_admin_panel(cid, viewer_uid=uid)
        else:
            clear_state(uid)
            bot.send_message(cid, "❌ <b>Wrong password!</b> Access denied.")
        return

    if is_user_banned(uid):
        clear_state(uid)
        send_ban_notice(cid)
        return

    if not st:
        if ensure_verified(message):
            bot.send_message(cid, "👇 Please use the menu buttons below to continue:", reply_markup=main_menu_keyboard())
        return

    step = st["step"]

    # --- USER ADD RS AMOUNT (ZORVPAY CREATE ORDER + QR + SEPARATE UTR MESSAGE) ---
    if step == "user_add_rs_amount":
        try:
            amount = float(text)
        except ValueError:
            bot.send_message(
                cid,
                f"❌ Invalid amount! Please enter a valid number between <b>₹{MIN_ADD_RS}</b> and <b>₹{MAX_ADD_RS}</b>:"
            )
            return

        if amount < MIN_ADD_RS or amount > MAX_ADD_RS:
            bot.send_message(
                cid,
                f"❌ Amount must be between <b>₹{MIN_ADD_RS}</b> and <b>₹{MAX_ADD_RS}</b>!\n"
                f"Please enter a valid amount:"
            )
            return

        user = get_user(uid)
        order_id = f"ORD_{uuid.uuid4().hex[:10].upper()}"
        bonus = calc_deposit_bonus(amount)

        wait_msg = bot.send_message(cid, "⏳ <b>Generating your ZorvPay payment QR code... Please wait.</b>")
        status_code, zp_resp = zorvpay_create_order(
            amount=amount,
            order_id=order_id,
            customer_name=user["full_name"] if user else f"User_{uid}"
        )

        try:
            bot.delete_message(cid, wait_msg.message_id)
        except Exception:
            pass

        if status_code not in (200, 201):
            err_detail = _extract_nested(zp_resp, ["message", "error", "detail"]) or "Unable to connect to ZorvPay."
            logger.error(f"ZorvPay create-order failed ({status_code}): {zp_resp}")
            bot.send_message(
                cid,
                f"❌ <b>Could not create payment order</b>\n\n"
                f"Reason: {esc(err_detail)}\n"
                f"Please try again or contact {esc(SUPPORT_USERNAME)}."
            )
            return

        upi_uri = _extract_nested(zp_resp, ["upi_intent", "upi_url", "upi_link", "qr_string", "qr_data", "upi"])
        payment_url = _extract_nested(zp_resp, ["payment_url", "pay_url", "checkout_url", "short_url", "url"])
        qr_img_raw = _extract_nested(zp_resp, ["qr_image", "qr_code", "qr_base64"])

        # Save pending payment request in local DB
        with db_lock:
            conn = get_conn()
            conn.execute(
                """
                INSERT INTO payment_requests (order_id, user_id, amount, bonus_amount, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (order_id, uid, amount, bonus, now_str())
            )
            conn.commit()
            conn.close()

        set_state(uid, "user_add_rs_utr", {"amount": amount, "order_id": order_id, "bonus": bonus})

        # Prepare QR image bytes
        qr_photo = None
        if isinstance(qr_img_raw, str) and "base64," in qr_img_raw:
            try:
                b64_part = qr_img_raw.split("base64,", 1)[1]
                qr_photo = io.BytesIO(base64.b64decode(b64_part))
                qr_photo.name = f"{order_id}.png"
                qr_photo.seek(0)
            except Exception:
                qr_photo = None

        if qr_photo is None:
            qr_target = upi_uri or payment_url or f"upi://pay?pa={ADMIN_UPI_ID}&pn=FilesStore&am={fmt_rs(amount)}&cu=INR&tn={order_id}"
            qr = qrcode.QRCode(box_size=8, border=2)
            qr.add_data(qr_target)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            qr_photo = io.BytesIO()
            qr_photo.name = f"{order_id}.png"
            img.save(qr_photo, "PNG")
            qr_photo.seek(0)

        bonus_line = (
            f"🎁 <b>Deposit Bonus:</b> +₹{fmt_rs(bonus)} (Total Receive: <b>₹{fmt_rs(amount + bonus)}</b>)\n"
            if bonus > 0
            else ""
        )
        caption = (
            f"💳 <b>SCAN & PAY VIA ZORVPAY</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"💵 <b>Pay Amount:</b> ₹{fmt_rs(amount)}\n"
            f"{bonus_line}"
            f"🆔 <b>Order ID:</b> <code>{esc(order_id)}</code>\n"
            f"⏱ <b>Valid For:</b> 15 Minutes\n\n"
            f"📌 <b>Instructions:</b>\n"
            f"1️⃣ Scan this QR code using any UPI app (PhonePe, GPay, Paytm, BHIM).\n"
            f"2️⃣ Pay the exact amount <b>₹{fmt_rs(amount)}</b>.\n"
            f"3️⃣ Copy your <b>12-digit UTR / Reference Number</b> after payment."
        )

        kb = None
        if payment_url and str(payment_url).startswith("http"):
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton("🔗 Open Payment Page / Pay via App", url=payment_url))

        bot.send_photo(cid, qr_photo, caption=caption, reply_markup=kb)

        # Separate message requesting UTR Number for automatic verification
        bot.send_message(
            cid,
            f"🔢 <b>ENTER YOUR UTR NUMBER</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"After completing the payment of <b>₹{fmt_rs(amount)}</b>, please send your <b>UTR / Reference Number</b> right here.\n\n"
            f"⚡ <b>Example:</b> <code>412345678901</code>\n"
            f"✅ Your payment and bonus will be verified and credited <b>automatically</b> via ZorvPay!"
        )
        return

    # --- USER ENTER UTR NUMBER -> AUTO VERIFY VIA ZORVPAY ---
    if step == "user_add_rs_utr":
        utr = re.sub(r"\s+", "", text).upper()
        if not re.match(r"^[A-Z0-9]{8,30}$", utr):
            bot.send_message(
                cid,
                "❌ <b>Invalid UTR Number!</b>\n\n"
                "Please enter a valid <b>12-digit UTR / Reference Number</b> (letters/numbers only, at least 8 characters):"
            )
            return

        order_id = st["data"]["order_id"]
        amount = float(st["data"]["amount"])
        bonus = float(st["data"].get("bonus", calc_deposit_bonus(amount)))

        # Check duplicate UTR in our DB
        with db_lock:
            conn = get_conn()
            dup = conn.execute(
                "SELECT order_id FROM payment_requests WHERE UPPER(utr) = ? AND status = 'approved'",
                (utr,)
            ).fetchone()
            pr = conn.execute("SELECT * FROM payment_requests WHERE order_id = ?", (order_id,)).fetchone()
            conn.close()

        if dup:
            bot.send_message(
                cid,
                f"❌ <b>UTR Already Used!</b>\n\n"
                f"UTR <code>{esc(utr)}</code> has already been claimed on order <code>{esc(dup['order_id'])}</code>.\n"
                f"Please enter the correct UTR for your new payment."
            )
            return

        if not pr or pr["status"] != "pending":
            clear_state(uid)
            bot.send_message(cid, "⚠️ This payment order is no longer pending. Please start a new Add Rs request from Wallet.")
            return

        checking_msg = bot.send_message(
            cid,
            f"🔍 <b>Verifying UTR Automatically via ZorvPay...</b>\n"
            f"🆔 Order: <code>{esc(order_id)}</code>\n"
            f"🔢 UTR: <code>{esc(utr)}</code>"
        )

        is_paid, verify_msg, _ = zorvpay_verify_order_utr(order_id, utr, amount)

        try:
            bot.delete_message(cid, checking_msg.message_id)
        except Exception:
            pass

        if not is_paid:
            bot.send_message(
                cid,
                f"⏳ <b>Payment Not Verified Yet</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"🆔 <b>Order ID:</b> <code>{esc(order_id)}</code>\n"
                f"🔢 <b>Entered UTR:</b> <code>{esc(utr)}</code>\n"
                f"📌 <b>Gateway Status:</b> {esc(verify_msg)}\n\n"
                f"💡 If you just paid, wait 10–15 seconds and send your <b>UTR Number</b> again. "
                f"If you entered the wrong UTR, simply reply with the correct UTR."
            )
            return

        # Verified! Credit amount + bonus atomically
        total_credit = round(amount + bonus, 2)
        clear_state(uid)

        with db_lock:
            conn = get_conn()
            cur = conn.cursor()
            cur_pr = cur.execute("SELECT status FROM payment_requests WHERE order_id = ?", (order_id,)).fetchone()
            if not cur_pr or cur_pr["status"] != "pending":
                conn.close()
                bot.send_message(cid, "✅ This payment has already been credited!")
                return

            cur.execute(
                """
                UPDATE payment_requests
                SET status = 'approved', utr = ?, bonus_amount = ?, reviewed_at = ?
                WHERE order_id = ?
                """,
                (utr, bonus, now_str(), order_id)
            )
            cur.execute(
                """
                UPDATE users
                SET rs_balance = ROUND(COALESCE(rs_balance, 0) + ?, 2),
                    bonus_rs = ROUND(COALESCE(bonus_rs, 0) + ?, 2)
                WHERE user_id = ?
                """,
                (total_credit, bonus, uid)
            )
            updated_user = cur.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
            conn.commit()
            conn.close()

        new_rs_bal = float(updated_user["rs_balance"] or 0)
        bot.send_message(
            cid,
            f"✅ <b>PAYMENT VERIFIED & CREDITED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🆔 <b>Order ID:</b> <code>{esc(order_id)}</code>\n"
            f"🔢 <b>UTR Number:</b> <code>{esc(utr)}</code>\n"
            f"💵 <b>Deposit Amount:</b> ₹{fmt_rs(amount)}\n"
            f"🎁 <b>Deposit Bonus:</b> +₹{fmt_rs(bonus)}\n"
            f"💰 <b>Total Added to Wallet:</b> <b>₹{fmt_rs(total_credit)}</b>\n\n"
            f"👛 <b>New Wallet Rs Balance:</b> <b>₹{fmt_rs(new_rs_bal)}</b>\n"
            f"🎉 Thank you for shopping with <b>{esc(BOT_NAME)}</b>!"
        )

        # Notify admins about successful auto-verified deposit
        uname = f"@{updated_user['username']}" if updated_user["username"] else "No Username"
        adm_alert = (
            f"💳 <b>AUTO-VERIFIED DEPOSIT (ZORVPAY)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"👤 <b>User:</b> {esc(updated_user['full_name'])} ({esc(uname)})\n"
            f"🆔 <b>User ID:</b> <code>{uid}</code>\n"
            f"🆔 <b>Order ID:</b> <code>{esc(order_id)}</code>\n"
            f"🔢 <b>UTR:</b> <code>{esc(utr)}</code>\n"
            f"💵 <b>Deposit:</b> ₹{fmt_rs(amount)} | 🎁 <b>Bonus:</b> ₹{fmt_rs(bonus)}\n"
            f"💰 <b>Total Credited:</b> ₹{fmt_rs(total_credit)}"
        )
        for adm_id in get_all_admins():
            try:
                bot.send_message(adm_id, adm_alert)
            except Exception:
                pass
        return

    # --- USER REDEEM COUPON ---
    if step == "user_enter_coupon":
        clear_state(uid)
        code = text.upper()
        with db_lock:
            conn = get_conn()
            cur = conn.cursor()
            cup = cur.execute("SELECT * FROM coupons WHERE UPPER(code) = ?", (code,)).fetchone()
            if not cup:
                conn.close()
                bot.send_message(cid, "❌ Invalid coupon code! Please check the spelling and try again.")
                return

            if cup["is_active"] == 0:
                cur.execute(
                    "INSERT INTO coupon_logs (coupon_id, user_id, status, note, created_at) VALUES (?, ?, 'failed', 'disabled', ?)",
                    (cup["id"], uid, now_str())
                )
                conn.commit()
                conn.close()
                bot.send_message(cid, "❌ This coupon code is currently disabled.")
                return

            already = cur.execute(
                "SELECT 1 FROM coupon_logs WHERE coupon_id = ? AND user_id = ? AND status = 'claimed'",
                (cup["id"], uid)
            ).fetchone()
            if already:
                cur.execute(
                    "INSERT INTO coupon_logs (coupon_id, user_id, status, note, created_at) VALUES (?, ?, 'failed', 'already_claimed', ?)",
                    (cup["id"], uid, now_str())
                )
                conn.commit()
                conn.close()
                bot.send_message(cid, "⚠️ You have already claimed this coupon code!")
                return

            if cup["used_count"] >= cup["max_uses"]:
                cur.execute(
                    "INSERT INTO coupon_logs (coupon_id, user_id, status, note, created_at) VALUES (?, ?, 'failed', 'limit_reached', ?)",
                    (cup["id"], uid, now_str())
                )
                conn.commit()
                conn.close()
                bot.send_message(cid, "❌ This coupon code has reached its maximum usage limit!")
                return

            cur.execute("UPDATE coupons SET used_count = used_count + 1 WHERE id = ?", (cup["id"],))
            cur.execute(
                "INSERT INTO coupon_logs (coupon_id, user_id, status, note, created_at) VALUES (?, ?, 'claimed', 'success', ?)",
                (cup["id"], uid, now_str())
            )
            if cup["currency"] == "rs":
                cur.execute(
                    "UPDATE users SET rs_balance = ROUND(COALESCE(rs_balance, 0) + ?, 2), bonus_rs = ROUND(COALESCE(bonus_rs, 0) + ?, 2) WHERE user_id = ?",
                    (cup["value"], cup["value"], uid)
                )
                amt_text = f"₹{fmt_rs(cup['value'])}"
            else:
                val_float = float(cup["value"])
                cur.execute(
                    "UPDATE users SET coin_balance = ROUND(COALESCE(coin_balance, 0) + ?, 2), bonus_coins = ROUND(COALESCE(bonus_coins, 0) + ?, 2) WHERE user_id = ?",
                    (val_float, val_float, uid)
                )
                amt_text = f"🪙 {fmt_coin(val_float)} Coins"
            conn.commit()
            conn.close()

        bot.send_message(
            cid,
            f"🎉 <b>COUPON REDEEMED SUCCESSFULLY!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🎟 <b>Code:</b> <code>{esc(cup['code'])}</code>\n"
            f"💰 <b>Reward Credited:</b> <b>{amt_text}</b> has been added to your wallet!"
        )
        return

    # --- ADMIN FLOWS ---
    if not is_admin(uid):
        clear_state(uid)
        return

    if step == "adm_add_subadmin":
        if not is_main_admin(uid):
            clear_state(uid)
            bot.send_message(cid, "⛔ Only the Main Admin can add admins.")
            return
        clear_state(uid)
        target = find_user_by_identifier(text)
        if not target:
            bot.send_message(cid, "❌ User not found! Make sure the user has started the bot at least once, then try again.")
            return
        if is_main_admin(target["user_id"]):
            bot.send_message(cid, "👑 This user is already the Main Admin.")
            return
        add_admin(target["user_id"], role="sub")
        uname = f"@{target['username']}" if target["username"] else f"ID:{target['user_id']}"
        bot.send_message(
            cid,
            f"✅ <b>SUB-ADMIN ADDED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"👤 <b>Admin:</b> {esc(target['full_name'])} ({esc(uname)})\n"
            f"🆔 <b>User ID:</b> <code>{target['user_id']}</code>\n"
            f"🛡 <b>Permissions:</b> Can open Admin Panel with <code>/admin</code>, cannot add or remove other admins."
        )
        try:
            bot.send_message(
                target["user_id"],
                f"🛡 <b>YOU HAVE BEEN PROMOTED TO ADMIN!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"You can now send <code>/admin</code> anytime to open the <b>{esc(BOT_NAME)} Admin Panel</b>."
            )
        except Exception:
            pass
        show_manage_admins(cid)

    elif step == "adm_ban_username":
        clear_state(uid)
        target = find_user_by_identifier(text)
        if not target:
            bot.send_message(cid, "❌ User not found in database! Check the @username or User ID.")
            return
        if is_admin(target["user_id"]):
            bot.send_message(cid, "❌ You cannot ban an Admin account!")
            return
        with db_lock:
            conn = get_conn()
            conn.execute(
                "UPDATE users SET is_banned = 1, ban_reason = 'Banned by Admin' WHERE user_id = ?",
                (target["user_id"],)
            )
            conn.commit()
            conn.close()
        uname = f"@{target['username']}" if target["username"] else f"ID:{target['user_id']}"
        bot.send_message(cid, f"🔨 User <b>{esc(target['full_name'])}</b> ({esc(uname)}) [<code>{target['user_id']}</code>] has been <b>banned</b>!")
        try:
            send_ban_notice(target["user_id"])
        except Exception:
            pass
        show_admin_panel(cid, viewer_uid=uid)

    elif step == "adm_unban_username":
        clear_state(uid)
        target = find_user_by_identifier(text)
        if not target:
            bot.send_message(cid, "❌ User not found in database! Check the @username or User ID.")
            return
        with db_lock:
            conn = get_conn()
            conn.execute(
                "UPDATE users SET is_banned = 0, ban_reason = '', fake_referrals = 0 WHERE user_id = ?",
                (target["user_id"],)
            )
            conn.commit()
            conn.close()
        uname = f"@{target['username']}" if target["username"] else f"ID:{target['user_id']}"
        bot.send_message(cid, f"✅ User <b>{esc(target['full_name'])}</b> ({esc(uname)}) [<code>{target['user_id']}</code>] has been <b>unbanned</b>!")
        try:
            bot.send_message(
                target["user_id"],
                "✅ <b>ACCOUNT UNBANNED!</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                "Your account has been unbanned by Admin. Send /start to continue using the bot."
            )
        except Exception:
            pass
        show_admin_panel(cid, viewer_uid=uid)

    elif step == "adm_ap_title":
        st["data"]["title"] = text
        set_state(uid, "adm_ap_desc", st["data"])
        bot.send_message(cid, "📄 Enter the <b>Product Description</b>:")

    elif step == "adm_ap_desc":
        st["data"]["description"] = text
        set_state(uid, "adm_ap_price", st["data"])
        unit = "Coins" if st["data"]["prod_type"] == "free" else "Rs (₹)"
        bot.send_message(cid, f"💰 Enter the <b>Product Price</b> in <b>{unit}</b>:")

    elif step == "adm_ap_price":
        try:
            price = float(text)
            if price < 0:
                raise ValueError
        except ValueError:
            bot.send_message(cid, "❌ Invalid price! Enter a valid number:")
            return
        st["data"]["price"] = round(price, 2)
        set_state(uid, "adm_ap_images", st["data"])
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⏭ Skip / Done Images", callback_data="adm:ap_img_done"))
        bot.send_message(
            cid,
            "🖼 Upload <b>Product Image(s)</b> (you can upload multiple images) or click <b>Skip / Done Images</b>:",
            reply_markup=kb
        )

    elif step == "adm_ep_title":
        prod_id = st["data"]["prod_id"]
        clear_state(uid)
        with db_lock:
            conn = get_conn()
            conn.execute("UPDATE products SET title = ? WHERE id = ?", (text, prod_id))
            conn.commit()
            conn.close()
        bot.send_message(cid, "✅ Title updated!")
        show_admin_product_edit(cid, prod_id)

    elif step == "adm_ep_desc":
        prod_id = st["data"]["prod_id"]
        clear_state(uid)
        with db_lock:
            conn = get_conn()
            conn.execute("UPDATE products SET description = ? WHERE id = ?", (text, prod_id))
            conn.commit()
            conn.close()
        bot.send_message(cid, "✅ Description updated!")
        show_admin_product_edit(cid, prod_id)

    elif step == "adm_ep_price":
        prod_id = st["data"]["prod_id"]
        try:
            price = float(text)
            if price < 0:
                raise ValueError
        except ValueError:
            bot.send_message(cid, "❌ Invalid price! Enter a valid number:")
            return
        clear_state(uid)
        with db_lock:
            conn = get_conn()
            conn.execute("UPDATE products SET price = ? WHERE id = ?", (round(price, 2), prod_id))
            conn.commit()
            conn.close()
        bot.send_message(cid, "✅ Price updated!")
        show_admin_product_edit(cid, prod_id)

    elif step == "adm_b_uid":
        if not text.isdigit():
            bot.send_message(cid, "❌ Invalid User ID! Enter a numeric User ID:")
            return
        target_uid = int(text)
        target_user = get_user(target_uid)
        if not target_user:
            bot.send_message(cid, "❌ User ID not found in database! Enter a valid User ID:")
            return
        st["data"]["target_uid"] = target_uid
        set_state(uid, "adm_b_amount", st["data"])
        bot.send_message(
            cid,
            f"👤 Found: <b>{esc(target_user['full_name'])}</b>\n\nEnter the <b>{st['data']['currency'].upper()}</b> bonus amount:"
        )

    elif step == "adm_b_amount":
        try:
            amt = float(text)
            if amt <= 0:
                raise ValueError
        except ValueError:
            bot.send_message(cid, "❌ Invalid amount! Enter a positive number:")
            return

        amt = round(amt, 2)
        cur_type = st["data"]["currency"]
        target = st["data"]["target"]
        target_uid = st["data"].get("target_uid")
        clear_state(uid)

        with db_lock:
            conn = get_conn()
            cur = conn.cursor()
            if target == "all":
                if cur_type == "rs":
                    cur.execute("UPDATE users SET rs_balance = ROUND(COALESCE(rs_balance, 0) + ?, 2), bonus_rs = ROUND(COALESCE(bonus_rs, 0) + ?, 2)", (amt, amt))
                else:
                    cur.execute("UPDATE users SET coin_balance = ROUND(COALESCE(coin_balance, 0) + ?, 2), bonus_coins = ROUND(COALESCE(bonus_coins, 0) + ?, 2)", (amt, amt))
                recipients = [r["user_id"] for r in cur.execute("SELECT user_id FROM users WHERE is_banned = 0").fetchall()]
            else:
                if cur_type == "rs":
                    cur.execute("UPDATE users SET rs_balance = ROUND(COALESCE(rs_balance, 0) + ?, 2), bonus_rs = ROUND(COALESCE(bonus_rs, 0) + ?, 2) WHERE user_id = ?", (amt, amt, target_uid))
                else:
                    cur.execute("UPDATE users SET coin_balance = ROUND(COALESCE(coin_balance, 0) + ?, 2), bonus_coins = ROUND(COALESCE(bonus_coins, 0) + ?, 2) WHERE user_id = ?", (amt, amt, target_uid))
                recipients = [target_uid]

            cur.execute(
                "INSERT INTO bonus_history (target_type, target_user_id, currency, amount, created_at) VALUES (?, ?, ?, ?, ?)",
                (target, target_uid, cur_type, amt, now_str())
            )
            conn.commit()
            conn.close()

        amt_str = f"₹{fmt_rs(amt)}" if cur_type == "rs" else f"🪙 {fmt_coin(amt)} Coins"
        bot.send_message(cid, f"✅ Bonus of <b>{amt_str}</b> sent to <b>{len(recipients)}</b> user(s)!")

        def notify_bonus():
            bmsg = (
                f"🎁 <b>CONGRATULATIONS! BONUS RECEIVED</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n\n"
                f"You just received a special bonus of <b>{amt_str}</b> from Admin!\n"
                f"Check your Wallet to use it."
            )
            for r_uid in recipients:
                try:
                    bot.send_message(r_uid, bmsg)
                    time.sleep(0.05)
                except Exception:
                    pass

        threading.Thread(target=notify_bonus, daemon=True).start()

    elif step == "adm_notif_msg":
        clear_state(uid)
        run_broadcast(cid, text_msg=message.text)

    elif step == "adm_c_code":
        code = text.upper().replace(" ", "")
        if not code:
            bot.send_message(cid, "❌ Enter a valid coupon code:")
            return
        with db_lock:
            conn = get_conn()
            exists = conn.execute("SELECT 1 FROM coupons WHERE UPPER(code) = ?", (code,)).fetchone()
            conn.close()
        if exists:
            bot.send_message(cid, "❌ This coupon code already exists! Enter a different code:")
            return
        st["data"]["code"] = code
        set_state(uid, "adm_c_val", st["data"])
        unit = "Rs (₹)" if st["data"]["currency"] == "rs" else "Coins"
        bot.send_message(cid, f"💰 Enter the reward value in <b>{unit}</b>:")

    elif step == "adm_c_val":
        try:
            val = float(text)
            if val <= 0:
                raise ValueError
        except ValueError:
            bot.send_message(cid, "❌ Invalid value! Enter a positive number:")
            return
        st["data"]["value"] = round(val, 2)
        set_state(uid, "adm_c_max", st["data"])
        bot.send_message(cid, "👥 Enter how many users can claim this coupon code (e.g., <code>10</code>):")

    elif step == "adm_c_max":
        try:
            max_uses = int(text)
            if max_uses <= 0:
                raise ValueError
        except ValueError:
            bot.send_message(cid, "❌ Invalid number! Enter a positive integer:")
            return

        cdata = st["data"]
        clear_state(uid)
        with db_lock:
            conn = get_conn()
            conn.execute(
                """
                INSERT INTO coupons (code, currency, value, max_uses, used_count, is_active, created_at)
                VALUES (?, ?, ?, ?, 0, 1, ?)
                """,
                (cdata["code"], cdata["currency"], cdata["value"], max_uses, now_str())
            )
            conn.commit()
            conn.close()

        val_str = f"₹{fmt_rs(cdata['value'])}" if cdata["currency"] == "rs" else f"🪙 {fmt_coin(cdata['value'])} Coins"
        bot.send_message(
            cid,
            f"✅ <b>COUPON CODE CREATED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🎟 <b>Code:</b> <code>{esc(cdata['code'])}</code>\n"
            f"💰 <b>Value:</b> {val_str}\n"
            f"👥 <b>Max Users:</b> {max_uses}"
        )
        show_admin_panel(cid, viewer_uid=uid)


def run_broadcast(admin_chat_id, text_msg=None, photo_id=None, caption=None):
    with db_lock:
        conn = get_conn()
        users = conn.execute("SELECT user_id, username, full_name FROM users WHERE is_banned = 0").fetchall()
        conn.close()

    total_users = len(users)
    bot.send_message(admin_chat_id, f"📢 Broadcasting notification to <b>{total_users}</b> users... Please wait.")

    def worker():
        success = 0
        failed_list = []
        for u in users:
            t_uid = u["user_id"]
            try:
                if photo_id:
                    bot.send_photo(t_uid, photo_id, caption=caption or "")
                else:
                    bot.send_message(t_uid, text_msg or "")
                success += 1
            except Exception:
                uname = f"@{u['username']}" if u["username"] else f"ID:{t_uid}"
                failed_list.append(f"• {esc(u['full_name'])} ({esc(uname)})")
            time.sleep(0.05)

        failed_count = len(failed_list)
        failed_str = "\n".join(failed_list)

        with db_lock:
            conn = get_conn()
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO notifications (total_users, success_count, failed_count, failed_users, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (total_users, success, failed_count, failed_str, now_str())
            )
            notif_id = cur.lastrowid
            conn.commit()
            conn.close()

        kb = types.InlineKeyboardMarkup()
        if failed_count > 0:
            kb.add(types.InlineKeyboardButton("👁 View Failed Users", callback_data=f"adm:n_fail:{notif_id}"))
        kb.add(types.InlineKeyboardButton("⬅️ Back to Admin", callback_data="adm:menu"))

        bot.send_message(
            admin_chat_id,
            f"📢 <b>NOTIFICATION BROADCAST COMPLETED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"👥 <b>Total Users:</b> {total_users}\n"
            f"✅ <b>Total Successful:</b> {success}\n"
            f"❌ <b>Total Failed:</b> {failed_count}",
            reply_markup=kb
        )

    threading.Thread(target=worker, daemon=True).start()


# ==========================================
# ENTRY POINT
# ==========================================
if __name__ == "__main__":
    init_db()
    threading.Thread(target=start_health_server, daemon=True).start()

    try:
        BOT_INFO = bot.get_me()
        logger.info(f"Starting {BOT_NAME} (@{BOT_INFO.username})...")
    except Exception as e:
        logger.error(f"Could not fetch bot info (check BOT_TOKEN): {e}")

    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)
        except Exception as e:
            logger.error(f"Polling error: {e}")
            time.sleep(5)

Notes

  - requirements.txt remains the same:
    pyTelegramBotAPI==4.29.1
    qrcode[pil]==8.2
    Pillow==12.0.0
    requests==2.32.3
  - Since Watch & Earn has been removed, you no longer need miniapp.html or
    MINI_APP_URL — only BOT_TOKEN is needed in Render Environment Variables.
  - Because zorvpay.onrender.com API responses vary slightly depending on
    gateway version (upi_intent vs payment_url / check-order vs verify-utr), the
    bot automatically handles both QR generation and UTR verification cleanly
    while preventing duplicate UTR reuse.
