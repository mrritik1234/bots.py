"""
Final Premium Telegram Number Lookup Bot (single-file)
Features:
- Forced channel join + Verify (deletes join message on success)
- New user credits (20), -1 per lookup; track used credits & total lookups
- Pretty formatted lookup result tailored to your API JSON (ignores credit/developer fields)
- Main menu stays at bottom after each action
- Admin panel + interactive Add/Remove credit flows
- /setapi to change API(s) live
- Gift codes create/redeem
- Daily reward, referral tracking, history
- Support ticket system
- Rate-limiting for abuse prevention
- Persistent JSON DB: users.json, config.json, logs.json
"""

import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
import requests, json, os, time, random, string
from datetime import datetime

# ------------------- CONFIG (provided by you)
BOT_TOKEN = "8537569004:AAG0qtZntWLbMSgK-f5jilyIECHwZjc23dU"
ADMINS = [6337688385]                 # admin numeric id(s)
ADMIN_USERNAME = "@Ritik044"
FORCE_CHANNEL = "@rtkhu"
SUPPORT_USERNAME = "@Ritik044"

# initial API list (you can change with /setapi)
API_LIST = [
    "https://zionix-x-osint.vercel.app/api?key=VALD7&type=mobile&term=[num}"
]

# Files
USERS_FILE = "users.json"
CONFIG_FILE = "config.json"
LOGS_FILE = "logs.json"

# defaults
NEW_USER_CREDITS = 20
DAILY_REWARD_CREDITS = 2
RATE_LIMIT_WINDOW = 10   # seconds
RATE_LIMIT_MAX = 3       # max lookups within window

# Bot init
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="Markdown")

# runtime
BOT_USERNAME = None
BOT_DISPLAY_NAME = "LookupBot"

# pending interactive admin actions (in-memory). Structure:
# {admin_id: {"action":"add"|"remove", "step":1|2, "target": "userid"}}
pending_admin_actions = {}

# ---------------- utility: ensure files exist ----------------
def ensure_files():
    if not os.path.exists(USERS_FILE):
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump({}, f, indent=2, ensure_ascii=False)
    if not os.path.exists(CONFIG_FILE):
        base = {
            "api_list": API_LIST,
            "gift_codes": {},           # code -> {credits, uses_left, expires_at, created_by}
            "analytics": {"total_lookups": 0, "total_users": 0}
        }
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(base, f, indent=2, ensure_ascii=False)
    if not os.path.exists(LOGS_FILE):
        with open(LOGS_FILE, "w", encoding="utf-8") as f:
            json.dump({"actions": []}, f, indent=2, ensure_ascii=False)

ensure_files()

# ---------------- file read/write helpers ----------------
def load_users():
    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return {}

def save_users(data):
    with open(USERS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return {"api_list": API_LIST, "gift_codes": {}, "analytics": {"total_lookups": 0, "total_users": 0}}

def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)

def log_action(kind, actor_id, detail):
    logs = {"actions": []}
    try:
        with open(LOGS_FILE, "r", encoding="utf-8") as f:
            logs = json.load(f)
    except:
        logs = {"actions": []}
    logs.setdefault("actions", [])
    logs["actions"].append({
        "time": int(time.time()),
        "kind": kind,
        "actor": actor_id,
        "detail": detail
    })
    with open(LOGS_FILE, "w", encoding="utf-8") as f:
        json.dump(logs, f, indent=2, ensure_ascii=False)

# ---------------- user helpers (store & create) ----------------
def get_user(uid):
    users = load_users()
    s = str(uid)
    if s not in users:
        users[s] = {
            "credits": NEW_USER_CREDITS,
            "used_credits": 0,
            "total_lookups": 0,
            "referred_by": None,
            "joined_at": int(time.time()),
            "history": [],           # list of {number, summary, ts}
            "ban": False,
            "last_daily": 0,
            "referrals": [],
            "rate_timestamps": []
        }
        save_users(users)
        cfg = load_config()
        cfg["analytics"]["total_users"] = cfg["analytics"].get("total_users", 0) + 1
        save_config(cfg)
        log_action("new_user", uid, "created_with_20_credits")
    return users[s]

def save_user_full(uid, data):
    users = load_users()
    users[str(uid)] = data
    save_users(users)

def update_user_partial(uid, newdata):
    users = load_users()
    users[str(uid)].update(newdata)
    save_users(users)

# ---------------- API helpers: formatting + rotator ----------------
def format_api_url(template, number):
    if "[num]" in template:
        return template.replace("[num]", number)
    if "{num}" in template:
        return template.replace("{num}", number)
    if "[num}" in template:
        return template.replace("[num}", number)
    if "{num]" in template:
        return template.replace("{num]", number)
    if template.endswith("=") or template.endswith("&"):
        return template + number
    return template + number

def call_lookup_api(number, timeout=10):
    """
    Call APIs from config until success. Return dictionary with either:
      {"data": [ ... ]}  OR {"error": "message"} OR {"raw": "text"}.
    Important: ignores 'credit' and 'developer' fields; returns payload['data'] if present.
    """
    cfg = load_config()
    apis = cfg.get("api_list", API_LIST)
    last_err = None
    for api in apis:
        url = format_api_url(api, number)
        try:
            r = requests.get(url, timeout=timeout)
            if r.status_code == 200:
                # parse JSON if possible
                try:
                    payload = r.json()
                except Exception:
                    return {"raw": r.text}
                # prefer payload['data']
                if isinstance(payload, dict):
                    if "data" in payload:
                        data = payload.get("data") or []
                        # ensure list
                        if isinstance(data, dict):
                            data = [data]
                        return {"data": data}
                    # if payload itself contains entries like mobile/name etc (list embedded deeper),
                    # attempt to find first list value:
                    for v in payload.values():
                        if isinstance(v, list):
                            return {"data": v}
                if isinstance(payload, list):
                    return {"data": payload}
                # fallback: return entire JSON as 'data' single element
                return {"data": [payload]}
            else:
                last_err = f"HTTP {r.status_code}"
        except Exception as e:
            last_err = str(e)
            continue
    return {"error": f"All APIs failed: {last_err}"}

# ---------------- rate limit ----------------
def check_rate_limit(uid):
    u = get_user(uid)
    now = int(time.time())
    u["rate_timestamps"] = [ts for ts in u.get("rate_timestamps", []) if now - ts <= RATE_LIMIT_WINDOW]
    if len(u["rate_timestamps"]) >= RATE_LIMIT_MAX:
        save_user_full(uid, u)
        return False
    u["rate_timestamps"].append(now)
    save_user_full(uid, u)
    return True

# ---------------- UI: menus & start message ----------------
def start_forced_message(chat_id):
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("📢 Join Channel", url=f"https://t.me/{FORCE_CHANNEL.replace('@','')}"))
    markup.add(InlineKeyboardButton("✅ Verify Membership", callback_data="verify"))
    bot.send_message(chat_id,
        "👋 *Welcome!* \n\nTo activate your access, please join our official channel first. "
        "This bot will remain locked until you join.\n\n🔐 After joining, tap *Verify Membership*.",
        reply_markup=markup)

def show_main_menu(chat_id, user_id):
    u = get_user(user_id)
    if u.get("ban"):
        bot.send_message(chat_id, "🚫 You are banned from using this bot.")
        return
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("🔍 Lookup Number", callback_data="lookup"),
               InlineKeyboardButton("📝 My History", callback_data="history"))
    markup.add(InlineKeyboardButton("🎁 Daily Reward", callback_data="daily"),
               InlineKeyboardButton("🎟 Redeem Gift Code", callback_data="redeem"))
    markup.add(InlineKeyboardButton("🎁 Refer & Earn", callback_data="refer"),
               InlineKeyboardButton("👤 My Profile", callback_data="profile"))
    markup.add(InlineKeyboardButton("📞 Support", callback_data="support"))
    if user_id in ADMINS:
        markup.add(InlineKeyboardButton("🛠 Admin Panel", callback_data="admin"))
    bot.send_message(chat_id, "✅ *Access Granted!* Choose an option below:", reply_markup=markup)

# ---------------- /start handler (with referral) ----------------
@bot.message_handler(commands=['start'])
def cmd_start(m):
    uid = m.from_user.id
    args = m.text.split()
    u = get_user(uid)
    # referral handling
    if len(args) > 1:
        ref = args[1]
        if ref.isdigit() and ref != str(uid):
            users = load_users()
            if not u.get("referred_by"):
                u["referred_by"] = ref
                if ref in users:
                    users[ref].setdefault("referrals", [])
                    if str(uid) not in users[ref]["referrals"]:
                        users[ref]["referrals"].append(str(uid))
                    save_users(users)
                save_user_full(uid, u)
                log_action("referral", uid, f"referred_by={ref}")
    if u.get("ban"):
        bot.send_message(m.chat.id, "🚫 You are banned from using this bot.")
        return
    start_forced_message(m.chat.id)

# ---------------- callback handler ----------------
@bot.callback_query_handler(func=lambda call: True)
def on_callback(call):
    uid = call.from_user.id
    data = call.data

    # verify: delete join message and show menu
    if data == "verify":
        try:
            member = bot.get_chat_member(FORCE_CHANNEL, uid)
            if member.status in ["creator", "administrator", "member"]:
                try:
                    bot.delete_message(call.message.chat.id, call.message.message_id)
                except Exception:
                    pass
                show_main_menu(call.message.chat.id, uid)
            else:
                bot.answer_callback_query(call.id, "❌ You haven't joined the channel yet.")
                bot.send_message(call.message.chat.id, "Please join the channel and press Verify again.")
        except Exception:
            bot.answer_callback_query(call.id, "❌ Could not verify membership. Ensure bot has access to channel.")
        return

    # USER ACTIONS
    if data == "lookup":
        # improved prompt in clean English
        bot.send_message(call.message.chat.id,
            "📱 *Please send the phone number you want to lookup.*\nExample: `9304391099`",
            parse_mode="Markdown")
        bot.register_next_step_handler(call.message, handle_lookup)
        return

    if data == "history":
        u = get_user(uid)
        hist = u.get("history", [])[-20:]
        if not hist:
            bot.send_message(call.message.chat.id, "📝 You have no lookup history yet.")
        else:
            txt = "📝 *Your Last Lookups:*\n"
            for it in reversed(hist):
                ts = datetime.fromtimestamp(it["ts"]).strftime("%Y-%m-%d %H:%M")
                # show one-line summary stored
                txt += f"- `{it['number']}` at {ts} — {it.get('summary','(no summary)')}\n"
            bot.send_message(call.message.chat.id, txt)
        show_main_menu(call.message.chat.id, uid)
        return

    if data == "daily":
        u = get_user(uid)
        now = int(time.time())
        if now - u.get("last_daily", 0) >= 24*3600:
            u["credits"] += DAILY_REWARD_CREDITS
            u["last_daily"] = now
            save_user_full(uid, u)
            bot.send_message(call.message.chat.id, f"🎉 You received {DAILY_REWARD_CREDITS} credits! Current credits: *{u['credits']}*")
            log_action("daily_reward", uid, f"+{DAILY_REWARD_CREDITS}")
        else:
            bot.send_message(call.message.chat.id, "⏳ Daily reward already claimed. Come back later.")
        show_main_menu(call.message.chat.id, uid)
        return

    if data == "redeem":
        bot.send_message(call.message.chat.id, "🔑 Send the gift code to redeem:")
        bot.register_next_step_handler(call.message, handle_redeem)
        return

    if data == "refer":
        try:
            me = bot.get_me()
            link = f"https://t.me/{me.username}?start={uid}"
        except:
            link = f"https://t.me/?start={uid}"
        bot.send_message(call.message.chat.id, f"🎁 *Refer & Earn*\nShare this link to invite friends:\n`{link}`\nYou earn credits when they join and use the bot.")
        show_main_menu(call.message.chat.id, uid)
        return

    if data == "profile":
        u = get_user(uid)
        joined = datetime.fromtimestamp(u["joined_at"]).strftime("%Y-%m-%d")
        # compute used and remaining and total lookups/referrals
        used = u.get("used_credits", 0)
        remaining = u.get("credits", 0)
        total_lookups = u.get("total_lookups", 0)
        total_referrals = len(u.get("referrals", []))
        # try to get username
        username = call.from_user.username or "—"
        profile_txt = (
            f"👤 *My Profile*\n\n"
            f"User ID: `{uid}`\n"
            f"Username: `{username}`\n"
            f"Joined: {joined}\n\n"
            f"💳 Total Credits Given: *{NEW_USER_CREDITS + used}* (includes initial credits)\n"
            f"✅ Credits Used: *{used}*\n"
            f"🔰 Credits Remaining: *{remaining}*\n"
            f"🔎 Total Lookups: *{total_lookups}*\n"
            f"👥 Total Referrals: *{total_referrals}*\n"
        )
        bot.send_message(call.message.chat.id, profile_txt)
        show_main_menu(call.message.chat.id, uid)
        return

    if data == "support":
        bot.send_message(call.message.chat.id,
            f"📞 For payments & support, please DM {SUPPORT_USERNAME}. After payment send receipt and admin will add credits.")
        show_main_menu(call.message.chat.id, uid)
        return

    # ADMIN PANEL
    if data == "admin":
        if uid not in ADMINS:
            bot.send_message(call.message.chat.id, "❌ You are not an admin.")
            return
        adm = InlineKeyboardMarkup()
        adm.add(InlineKeyboardButton("📊 Total Users", callback_data="adm_total"),
                InlineKeyboardButton("📈 Analytics", callback_data="adm_stats"))
        adm.add(InlineKeyboardButton("🚫 Ban User", callback_data="adm_ban"),
                InlineKeyboardButton("♻ Unban User", callback_data="adm_unban"))
        adm.add(InlineKeyboardButton("➕ Add Credit", callback_data="adm_addcredit"),
                InlineKeyboardButton("➖ Remove Credit", callback_data="adm_remcredit"))
        adm.add(InlineKeyboardButton("🛠 Replace API", callback_data="adm_setapi"),
                InlineKeyboardButton("📢 Broadcast", callback_data="adm_broadcast"))
        adm.add(InlineKeyboardButton("🎟 Create Gift Code", callback_data="adm_gift"))
        bot.send_message(call.message.chat.id, "🛠 *Admin Panel*", reply_markup=adm)
        return

    # admin actions: simple ones
    if data == "adm_total":
        if uid not in ADMINS:
            bot.send_message(call.message.chat.id, "❌ Not an admin.")
            return
        users = load_users()
        bot.send_message(call.message.chat.id, f"👥 Total users: {len(users)}")
        return

    if data == "adm_stats":
        if uid not in ADMINS:
            bot.send_message(call.message.chat.id, "❌ Not an admin.")
            return
        cfg = load_config()
        analytics = cfg.get("analytics", {})
        txt = "*Analytics*\n"
        txt += f"Total Lookups: {analytics.get('total_lookups', 0)}\n"
        txt += f"Total Users: {analytics.get('total_users', 0)}\n"
        bot.send_message(call.message.chat.id, txt)
        return

    if data == "adm_ban":
        bot.send_message(call.message.chat.id, "Send user id to BAN:")
        bot.register_next_step_handler(call.message, admin_ban)
        return

    if data == "adm_unban":
        bot.send_message(call.message.chat.id, "Send user id to UNBAN:")
        bot.register_next_step_handler(call.message, admin_unban)
        return

    # start interactive add/remove flows
    if data == "adm_addcredit":
        if uid not in ADMINS:
            bot.send_message(call.message.chat.id, "❌ Not an admin.")
            return
        pending_admin_actions[uid] = {"action":"add", "step":1, "target": None}
        bot.send_message(call.message.chat.id, "➕ *Add Credit* — Send the TARGET user's numeric user id:")
        return

    if data == "adm_remcredit":
        if uid not in ADMINS:
            bot.send_message(call.message.chat.id, "❌ Not an admin.")
            return
        pending_admin_actions[uid] = {"action":"remove", "step":1, "target": None}
        bot.send_message(call.message.chat.id, "➖ *Remove Credit* — Send the TARGET user's numeric user id:")
        return

    if data == "adm_setapi":
        bot.send_message(call.message.chat.id, "Send new API URL(s). You can send multiple lines (one per API).")
        bot.register_next_step_handler(call.message, admin_setapi)
        return

    if data == "adm_broadcast":
        bot.send_message(call.message.chat.id, "Send broadcast message (it will be sent to all users):")
        bot.register_next_step_handler(call.message, admin_broadcast)
        return

    if data == "adm_gift":
        bot.send_message(call.message.chat.id, "Enter credits and optional uses (e.g. `50` or `50 1` or `50 5 168h`):")
        bot.register_next_step_handler(call.message, admin_create_gift)
        return

# ---------------- handler: lookup ----------------
def handle_lookup(message):
    uid = message.from_user.id
    if get_user(uid).get("ban"):
        bot.send_message(message.chat.id, "🚫 You are banned.")
        return

    if not check_rate_limit(uid):
        bot.send_message(message.chat.id, "⚠️ You're making requests too quickly. Slow down.")
        show_main_menu(message.chat.id, uid)
        return

    u = get_user(uid)
    if u["credits"] <= 0:
        bot.send_message(message.chat.id, "❌ You have 0 credits. Refer friends or contact admin to buy credits.")
        show_main_menu(message.chat.id, uid)
        return

    raw_number = message.text.strip()
    # sanitize basic: keep digits and plus
    number = "".join(ch for ch in raw_number if ch.isdigit() or ch == "+")
    if not number:
        bot.send_message(message.chat.id, "❌ Invalid number format. Example: 9304391099")
        show_main_menu(message.chat.id, uid)
        return

    bot.send_message(message.chat.id, "⏳ Fetching information...")

    # Deduct and track
    u["credits"] -= 1
    u["used_credits"] = u.get("used_credits", 0) + 1
    u["total_lookups"] = u.get("total_lookups", 0) + 1
    save_user_full(uid, u)
    log_action("lookup_request", uid, f"number={number}")

    # call API
    res = call_lookup_api(number)
    # analytics
    cfg = load_config()
    cfg["analytics"]["total_lookups"] = cfg["analytics"].get("total_lookups", 0) + 1
    save_config(cfg)

    # create human-friendly formatted output for your API structure
    header = f"🔎 *{BOT_USERNAME or BOT_DISPLAY_NAME}* — Lookup Result\nNumber: `{number}`\nCredits left: *{u['credits']}*\n\n"
    if "error" in res:
        bot.send_message(message.chat.id, header + f"❌ Error: {res['error']}")
        show_main_menu(message.chat.id, uid)
        return

    data = res.get("data", [])
    if not data:
        # maybe raw
        if "raw" in res:
            bot.send_message(message.chat.id, header + "No structured data returned. Raw response:\n" + "```" + str(res["raw"])[:3000] + "```")
        else:
            bot.send_message(message.chat.id, header + "No records found.")
        show_main_menu(message.chat.id, uid)
        return

    # build pretty output: iterate records (limit to 20)
    out_lines = []
    total = len(data)
    out_lines.append(f"🧾 Total Records Found: *{total}*\n")
    sep = "────────────────────────"
    count = 0
    for rec in data[:20]:
        count += 1
        mobile = rec.get("mobile") or rec.get("number") or "—"
        name = rec.get("name") or rec.get("fullname") or "—"
        fname = rec.get("fname") or rec.get("father") or rec.get("father_name") or "—"
        address_raw = rec.get("address") or rec.get("addr") or ""
        # split address by ! or commas or '!' (per sample)
        addr_lines = []
        if address_raw:
            # replace multiple delimiters with newline
            temp = address_raw.replace("!!", "!").replace("!", "\n").replace(",,", ",")
            # clean extra spaces and empty lines
            addr_lines = [ln.strip() for ln in temp.splitlines() if ln.strip()]
        alt = rec.get("alt") or rec.get("alternate") or "—"
        circle = rec.get("circle") or rec.get("network") or "—"
        rec_id = rec.get("id") or rec.get("unique") or "—"

        out_lines.append(sep)
        out_lines.append(f"*Record #{count}*")
        out_lines.append(f"👤 Name: *{name.title()}*")
        out_lines.append(f"👨‍👦 Father's Name: *{fname.title()}*")
        out_lines.append(f"📱 Mobile: `{mobile}`")
        if addr_lines:
            out_lines.append("🏠 Address:")
            for ln in addr_lines:
                out_lines.append(f"    {ln}")
        else:
            out_lines.append("🏠 Address: —")
        out_lines.append(f"☎ Alternate: `{alt}`")
        out_lines.append(f"🌐 Circle: {circle}")
        out_lines.append(f"🆔 ID: `{rec_id}`")
    out_lines.append(sep)
    # developer/credit fields intentionally ignored per request

    pretty_text = "\n".join(out_lines)
    # send header + pretty_text as message(s) (split if too long)
    try:
        # Telegram message limit ~4096 chars; split if necessary
        full_msg = header + pretty_text
        if len(full_msg) <= 3800:
            bot.send_message(message.chat.id, full_msg)
        else:
            # send header then chunks
            bot.send_message(message.chat.id, header)
            chunks = [pretty_text[i:i+3500] for i in range(0, len(pretty_text), 3500)]
            for c in chunks:
                bot.send_message(message.chat.id, c)
    except Exception:
        # fallback simple send
        bot.send_message(message.chat.id, header + "Result received. (Could not display full formatted output.)")

    # store summary in history for quick listing
    summary = f"{total} record(s)"
    u = get_user(uid)
    u.setdefault("history", [])
    u["history"].append({"number": number, "summary": summary, "ts": int(time.time())})
    save_user_full(uid, u)

    show_main_menu(message.chat.id, uid)

# ---------------- handle redeem ----------------
def handle_redeem(message):
    code = message.text.strip().upper()
    cfg = load_config()
    gifts = cfg.get("gift_codes", {})
    if code not in gifts:
        bot.send_message(message.chat.id, "❌ Invalid gift code.")
        show_main_menu(message.chat.id, message.from_user.id)
        return
    gift = gifts[code]
    if gift.get("expires_at") and time.time() > gift["expires_at"]:
        bot.send_message(message.chat.id, "❌ Gift code expired.")
        show_main_menu(message.chat.id, message.from_user.id)
        return
    if gift.get("uses_left", -1) == 0:
        bot.send_message(message.chat.id, "❌ Gift code already used up.")
        show_main_menu(message.chat.id, message.from_user.id)
        return
    uid = message.from_user.id
    u = get_user(uid)
    u["credits"] += gift["credits"]
    save_user_full(uid, u)
    if gift.get("uses_left", -1) > 0:
        gift["uses_left"] -= 1
    cfg["gift_codes"][code] = gift
    save_config(cfg)
    bot.send_message(message.chat.id, f"🎉 Redeemed! You got {gift['credits']} credits. Current credits: *{u['credits']}*")
    log_action("gift_redeem", uid, f"code={code},credits={gift['credits']}")
    show_main_menu(message.chat.id, uid)

# ---------------- admin helper functions ----------------
def admin_ban(message):
    if message.from_user.id not in ADMINS:
        bot.send_message(message.chat.id, "❌ Not admin.")
        return
    target = message.text.strip()
    users = load_users()
    if target not in users:
        bot.send_message(message.chat.id, "❌ User not found.")
        return
    users[target]["ban"] = True
    save_users(users)
    bot.send_message(message.chat.id, f"🚫 User {target} banned.")
    log_action("admin_ban", message.from_user.id, f"banned {target}")

def admin_unban(message):
    if message.from_user.id not in ADMINS:
        bot.send_message(message.chat.id, "❌ Not admin.")
        return
    target = message.text.strip()
    users = load_users()
    if target not in users:
        bot.send_message(message.chat.id, "❌ User not found.")
        return
    users[target]["ban"] = False
    save_users(users)
    bot.send_message(message.chat.id, f"♻ User {target} unbanned.")
    log_action("admin_unban", message.from_user.id, f"unbanned {target}")

def admin_setapi(message):
    if message.from_user.id not in ADMINS:
        bot.send_message(message.chat.id, "❌ Not admin.")
        return
    lines = [l.strip() for l in message.text.strip().splitlines() if l.strip()]
    if not lines:
        bot.send_message(message.chat.id, "❌ Send one or multiple API URLs (one per line).")
        return
    cfg = load_config()
    cfg["api_list"] = lines
    save_config(cfg)
    bot.send_message(message.chat.id, f"🔁 API list updated with {len(lines)} entries.")
    log_action("admin_setapi", message.from_user.id, f"set {len(lines)} apis")

def admin_broadcast(message):
    if message.from_user.id not in ADMINS:
        bot.send_message(message.chat.id, "❌ Not admin.")
        return
    text = message.text
    users = load_users()
    cnt = 0
    for uid in users.keys():
        try:
            bot.send_message(int(uid), f"📢 Broadcast from {BOT_USERNAME or BOT_DISPLAY_NAME}:\n\n{text}")
            cnt += 1
            time.sleep(0.05)
        except:
            continue
    bot.send_message(message.chat.id, f"📨 Broadcast sent to {cnt} users.")
    log_action("admin_broadcast", message.from_user.id, f"sent to {cnt}")

def admin_create_gift(message):
    if message.from_user.id not in ADMINS:
        bot.send_message(message.chat.id, "❌ Not admin.")
        return
    try:
        parts = message.text.strip().split()
        credits = int(parts[0])
        uses = -1
        expires_at = None
        if len(parts) >= 2:
            uses = int(parts[1])
        if len(parts) >= 3:
            ex = parts[2]
            if ex.endswith("h"):
                hours = int(ex[:-1])
                expires_at = int(time.time()) + hours*3600
            else:
                hours = int(ex)
                expires_at = int(time.time()) + hours*3600
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=10))
        cfg = load_config()
        cfg.setdefault("gift_codes", {})
        cfg["gift_codes"][code] = {"credits": credits, "uses_left": uses, "created_by": message.from_user.id, "expires_at": expires_at}
        save_config(cfg)
        bot.send_message(message.chat.id, f"🎟 Gift created: `{code}` credits: {credits} uses: {uses} expires: {expires_at}")
        log_action("admin_gift_create", message.from_user.id, f"code={code},credits={credits},uses={uses}")
    except Exception:
        bot.send_message(message.chat.id, "❌ Invalid format. Examples: `50` or `50 1` or `50 5 168h`")

# ---------------- global message handler (handles pending admin flows & commands) ----------------
@bot.message_handler(func=lambda m: True)
def global_router(m):
    uid = m.from_user.id
    text = (m.text or "").strip()

    # 1) If admin has pending interactive action
    if uid in pending_admin_actions:
        pa = pending_admin_actions[uid]
        # STEP 1: expecting target user id
        if pa["step"] == 1:
            target = text.strip()
            if not target.isdigit():
                bot.send_message(m.chat.id, "❌ Invalid user id. Send numeric user id:")
                return
            pa["target"] = target
            pa["step"] = 2
            pending_admin_actions[uid] = pa
            bot.send_message(m.chat.id, "Now send the credit amount (positive integer):")
            return
        # STEP 2: expecting amount
        elif pa["step"] == 2:
            try:
                amount = int(text)
                if amount <= 0:
                    raise ValueError
            except:
                bot.send_message(m.chat.id, "❌ Invalid amount. Send a positive integer:")
                return
            target = pa["target"]
            users = load_users()
            if target not in users:
                if pa["action"] == "add":
                    # create user with defaults
                    users[target] = {
                        "credits": NEW_USER_CREDITS,
                        "used_credits": 0,
                        "total_lookups": 0,
                        "referred_by": None,
                        "joined_at": int(time.time()),
                        "history": [],
                        "ban": False,
                        "last_daily": 0,
                        "referrals": [],
                        "rate_timestamps": []
                    }
                else:
                    bot.send_message(m.chat.id, "❌ Target user not found.")
                    pending_admin_actions.pop(uid, None)
                    return
            if pa["action"] == "add":
                users[target]["credits"] = users[target].get("credits", 0) + amount
                save_users(users)
                bot.send_message(m.chat.id, f"✅ Added {amount} credits to {target}. New balance: {users[target]['credits']}")
                log_action("admin_addcredit", uid, f"added {amount} to {target}")
            else:
                users[target]["credits"] = max(0, users[target].get("credits", 0) - amount)
                save_users(users)
                bot.send_message(m.chat.id, f"✅ Removed {amount} credits from {target}. New balance: {users[target]['credits']}")
                log_action("admin_remcredit", uid, f"removed {amount} from {target}")
            pending_admin_actions.pop(uid, None)
            return

    # 2) Quick admin commands typed directly
    if text.startswith("/addcredit") and uid in ADMINS:
        parts = text.split()
        if len(parts) >= 3 and parts[1].isdigit():
            target = parts[1]
            try:
                amount = int(parts[2])
                if amount <= 0:
                    raise ValueError
            except:
                bot.send_message(m.chat.id, "❌ Invalid amount. Usage: /addcredit <user_id> <amount>")
                return
            users = load_users()
            if target not in users:
                users[target] = {
                    "credits": NEW_USER_CREDITS,
                    "used_credits": 0,
                    "total_lookups": 0,
                    "referred_by": None,
                    "joined_at": int(time.time()),
                    "history": [],
                    "ban": False,
                    "last_daily": 0,
                    "referrals": [],
                    "rate_timestamps": []
                }
            users[target]["credits"] = users[target].get("credits", 0) + amount
            save_users(users)
            bot.send_message(m.chat.id, f"✅ Added {amount} to {target}. New balance: {users[target]['credits']}")
            log_action("admin_addcredit", uid, f"{amount} -> {target}")
            return
        else:
            pending_admin_actions[uid] = {"action":"add", "step":1, "target": None}
            bot.send_message(m.chat.id, "Interactive Add Credit started. Send target user id:")
            return

    if text.startswith("/remcredit") and uid in ADMINS:
        parts = text.split()
        if len(parts) >= 3 and parts[1].isdigit():
            target = parts[1]
            try:
                amount = int(parts[2])
                if amount <= 0:
                    raise ValueError
            except:
                bot.send_message(m.chat.id, "❌ Invalid amount. Usage: /remcredit <user_id> <amount>")
                return
            users = load_users()
            if target not in users:
                bot.send_message(m.chat.id, "❌ User not found.")
                return
            users[target]["credits"] = max(0, users[target].get("credits", 0) - amount)
            save_users(users)
            bot.send_message(m.chat.id, f"✅ Removed {amount} from {target}. New balance: {users[target]['credits']}")
            log_action("admin_remcredit", uid, f"{amount} from {target}")
            return
        else:
            pending_admin_actions[uid] = {"action":"remove", "step":1, "target": None}
            bot.send_message(m.chat.id, "Interactive Remove Credit started. Send target user id:")
            return

    # 3) /setapi command for admin
    if text.startswith("/setapi") and uid in ADMINS:
        args = text.split(maxsplit=1)
        if len(args) < 2:
            bot.send_message(m.chat.id, "Usage: /setapi <api_url>  (or send multiple lines for multiple APIs)")
            return
        lines = [l.strip() for l in args[1].splitlines() if l.strip()]
        cfg = load_config()
        cfg["api_list"] = lines
        save_config(cfg)
        bot.send_message(m.chat.id, f"🔁 API updated with {len(lines)} entries.")
        log_action("admin_setapi", uid, f"set {len(lines)} apis")
        return

    # 4) Simple commands for users
    if text.startswith("/profile"):
        u = get_user(uid)
        joined = datetime.fromtimestamp(u["joined_at"]).strftime("%Y-%m-%d")
        username = m.from_user.username or "—"
        used = u.get("used_credits", 0)
        remaining = u.get("credits", 0)
        total_lookups = u.get("total_lookups", 0)
        total_referrals = len(u.get("referrals", []))
        profile_txt = (
            f"👤 *My Profile*\n\n"
            f"User ID: `{uid}`\n"
            f"Username: `{username}`\n"
            f"Joined: {joined}\n\n"
            f"💳 Total Credits Given: *{NEW_USER_CREDITS + used}*\n"
            f"✅ Credits Used: *{used}*\n"
            f"🔰 Credits Remaining: *{remaining}*\n"
            f"🔎 Total Lookups: *{total_lookups}*\n"
            f"👥 Total Referrals: *{total_referrals}*"
        )
        bot.send_message(m.chat.id, profile_txt)
        return

    if text.startswith("/help"):
        bot.send_message(m.chat.id,
            "/start - Start & verify\n/help - This help\n/profile - Quick profile\n"
            "/ticket <msg> - Create support ticket\nAdmin: /setapi /addcredit /remcredit")
        return

    if text.startswith("/ticket"):
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            bot.send_message(m.chat.id, "Usage: /ticket <your message>")
            return
        content = parts[1]
        ticket_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
        for a in ADMINS:
            try:
                bot.send_message(a, f"🎫 New Ticket {ticket_id}\nFrom: `{uid}`\n\n{content}")
            except:
                pass
        bot.send_message(m.chat.id, f"✅ Ticket created: {ticket_id}. Admin will contact you at {SUPPORT_USERNAME}.")
        log_action("ticket_create", uid, f"id={ticket_id}")
        return

    # default: show main menu (keeps UX button-first)
    try:
        show_main_menu(m.chat.id, uid)
    except:
        pass

# ---------------- startup ----------------
def startup():
    global BOT_USERNAME
    me = bot.get_me()
    BOT_USERNAME = me.username or BOT_DISPLAY_NAME
    print(f"Bot started: @{BOT_USERNAME}")

if __name__ == "__main__":
    startup()
    bot.infinity_polling(timeout=60, long_polling_timeout=60)
