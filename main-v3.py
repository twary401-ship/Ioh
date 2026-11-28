import os, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

# ===== 1. خادم الويب + نظام التنبيه الذاتي كل 5 دقائق لإبقاء البوت مستيقظاً 24/7 =====
RENDER_URL = os.environ.get("RENDER_EXTERNAL_URL") or "https://s-emad-bot.onrender.com"

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Bot is alive and running 24/7!")
    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()
    def log_message(self, *a):
        pass

def _web():
    port = int(os.environ.get('PORT', 10000))
    HTTPServer(('0.0.0.0', port), H).serve_forever()

def _keep_alive_pinger():
    # ينتظر تشغيل السيرفر ثم يرسل طلب تنشيط (Ping) للرابط كل 5 دقائق (300 ثانية)
    time.sleep(15)
    while True:
        try:
            req = urllib.request.Request(RENDER_URL, headers={'User-Agent': 'KeepAlive-Bot/1.0'})
            with urllib.request.urlopen(req, timeout=15) as resp:
                _ = resp.read()
        except Exception:
            pass
        time.sleep(300)

threading.Thread(target=_web, daemon=True).start()
threading.Thread(target=_keep_alive_pinger, daemon=True).start()

import re, sqlite3, random, string, html, asyncio
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.error import BadRequest

# التوكن والايدي الأساسي للمطور
DEFAULT_TOKEN = "9184984989:AAGenxPMeZx-PHBEvUwpn97kVMV6fDdMRqw"
TOKEN = os.environ.get("BOT_TOKEN") or os.environ.get("TOKEN") or DEFAULT_TOKEN
ADMIN_ID = 8504747111
CHANNEL_ID = None

db = sqlite3.connect("bot.db", check_same_thread=False)
cur = db.cursor()

# جدول المستخدمين مع كافة إعدادات الوسائط والصراحة واليوزر
cur.execute("""CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY,
    code TEXT UNIQUE,
    bio TEXT DEFAULT 'صارحني انا مستعد لمواجهة الصراحة .',
    lang TEXT DEFAULT 'ar',
    stopped INTEGER DEFAULT 0,
    show_code INTEGER DEFAULT 1,
    auto_publish INTEGER DEFAULT 0,
    count INTEGER DEFAULT 0,
    visits INTEGER DEFAULT 0,
    blocked TEXT DEFAULT '',
    channel TEXT DEFAULT '',
    allow_photo INTEGER DEFAULT 1,
    allow_video INTEGER DEFAULT 1,
    allow_sticker INTEGER DEFAULT 1,
    allow_document INTEGER DEFAULT 1,
    allow_voice INTEGER DEFAULT 1,
    allow_audio INTEGER DEFAULT 1,
    allow_animation INTEGER DEFAULT 1,
    allow_video_note INTEGER DEFAULT 1,
    temp_code TEXT DEFAULT '',
    temp_exp INTEGER DEFAULT 0,
    username TEXT DEFAULT '',
    full_name TEXT DEFAULT ''
)""")
db.commit()

# ترقية الجداول القديمة تلقائياً بدون فقدان البيانات
new_cols = [
    ("channel", "TEXT DEFAULT ''"),
    ("allow_photo", "INTEGER DEFAULT 1"),
    ("allow_video", "INTEGER DEFAULT 1"),
    ("allow_sticker", "INTEGER DEFAULT 1"),
    ("allow_document", "INTEGER DEFAULT 1"),
    ("allow_voice", "INTEGER DEFAULT 1"),
    ("allow_audio", "INTEGER DEFAULT 1"),
    ("allow_animation", "INTEGER DEFAULT 1"),
    ("allow_video_note", "INTEGER DEFAULT 1"),
    ("temp_code", "TEXT DEFAULT ''"),
    ("temp_exp", "INTEGER DEFAULT 0"),
    ("username", "TEXT DEFAULT ''"),
    ("full_name", "TEXT DEFAULT ''")
]
for col_name, col_def in new_cols:
    try:
        cur.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")
        db.commit()
    except:
        pass

cur.execute("""CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT, from_code TEXT, to_id INTEGER, text TEXT)""")
cur.execute("""CREATE TABLE IF NOT EXISTS banned(user_id INTEGER PRIMARY KEY)""")
cur.execute("""CREATE TABLE IF NOT EXISTS msg_map(msg_id INTEGER PRIMARY KEY, sender_id INTEGER, sender_code TEXT, receiver_id INTEGER, content TEXT)""")
cur.execute("""CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY)""")
cur.execute("""CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT)""")
cur.execute("""CREATE TABLE IF NOT EXISTS favorites(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, sender_code TEXT, text TEXT, date_str TEXT)""")
cur.execute("""CREATE TABLE IF NOT EXISTS temp_mutes(receiver_id INTEGER, sender_id INTEGER, until_ts INTEGER, PRIMARY KEY(receiver_id, sender_id))""")
cur.execute("""CREATE TABLE IF NOT EXISTS channel_del_state(chat_id INTEGER PRIMARY KEY, start_msg_id INTEGER, cmd_msg_id INTEGER)""")
db.commit()

try:
    cur.execute("ALTER TABLE msg_map ADD COLUMN receiver_id INTEGER DEFAULT 0")
    cur.execute("ALTER TABLE msg_map ADD COLUMN content TEXT DEFAULT ''")
    db.commit()
except:
    pass

# دوال إعدادات البوت العامة
def get_config(key, default=""):
    cur.execute("SELECT value FROM config WHERE key=?", (key,))
    row = cur.fetchone()
    return row[0] if row else default

def set_config(key, value):
    cur.execute("INSERT OR REPLACE INTO config (key, value) VALUES (?,?)", (key, value))
    db.commit()

def is_admin(uid):
    if uid == ADMIN_ID:
        return True
    cur.execute("SELECT 1 FROM admins WHERE user_id=?", (uid,))
    return cur.fetchone() is not None

def get_all_admins():
    cur.execute("SELECT user_id FROM admins")
    extra = [r[0] for r in cur.fetchall()]
    return list(set([ADMIN_ID] + extra))

def save_msg_map(msg_id, sender_id, sender_code, receiver_id=0, content=""):
    cur.execute("INSERT OR REPLACE INTO msg_map (msg_id, sender_id, sender_code, receiver_id, content) VALUES (?,?,?,?,?)",
                (msg_id, sender_id, sender_code, receiver_id, content))
    db.commit()

def get_msg_map(msg_id):
    cur.execute("SELECT sender_id, sender_code, receiver_id, content FROM msg_map WHERE msg_id=?", (msg_id,))
    row = cur.fetchone()
    return row if row else (None, None, None, None)

def is_banned(uid):
    cur.execute("SELECT 1 FROM banned WHERE user_id=?", (uid,))
    return cur.fetchone() is not None

def is_temp_muted(receiver_id, sender_id):
    now = int(time.time())
    cur.execute("SELECT until_ts FROM temp_mutes WHERE receiver_id=? AND sender_id=?", (receiver_id, sender_id))
    row = cur.fetchone()
    if row and row[0] > now:
        return True, row[0]
    return False, 0

def set_temp_mute(receiver_id, sender_id, hours=12):
    until_ts = int(time.time() + hours * 3600)
    cur.execute("INSERT OR REPLACE INTO temp_mutes (receiver_id, sender_id, until_ts) VALUES (?,?,?)", (receiver_id, sender_id, until_ts))
    db.commit()

def gen_code(length=6):
    while True:
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=length))
        cur.execute("SELECT code FROM users WHERE code=? OR temp_code=?", (code, code))
        if not cur.fetchone():
            return code

def _row_to_user(row):
    if not row:
        return None
    cur.execute("PRAGMA table_info(users)")
    cols = [c[1] for c in cur.fetchall()]
    d = dict(zip(cols, row))
    return {
        "user_id": d["user_id"],
        "code": d["code"],
        "bio": d.get("bio") or "صارحني انا مستعد لمواجهة الصراحة .",
        "lang": d.get("lang") or "ar",
        "stopped": bool(d.get("stopped", 0)),
        "show_code": bool(d.get("show_code", 1)),
        "auto_publish": bool(d.get("auto_publish", 0)),
        "count": d.get("count", 0),
        "visits": d.get("visits", 0),
        "blocked": [x for x in (d.get("blocked") or "").split(",") if x],
        "channel": d.get("channel") or "",
        "allow_photo": bool(d.get("allow_photo", 1)),
        "allow_video": bool(d.get("allow_video", 1)),
        "allow_sticker": bool(d.get("allow_sticker", 1)),
        "allow_document": bool(d.get("allow_document", 1)),
        "allow_voice": bool(d.get("allow_voice", 1)),
        "allow_audio": bool(d.get("allow_audio", 1)),
        "allow_animation": bool(d.get("allow_animation", 1)),
        "allow_video_note": bool(d.get("allow_video_note", 1)),
        "temp_code": d.get("temp_code") or "",
        "temp_exp": d.get("temp_exp") or 0,
        "username": d.get("username") or "",
        "full_name": d.get("full_name") or ""
    }

def get_user(uid, tg_user=None):
    cur.execute("SELECT * FROM users WHERE user_id=?", (uid,))
    row = cur.fetchone()
    if not row:
        code = gen_code()
        uname = (tg_user.username or "") if tg_user else ""
        fname = ((tg_user.first_name or "") + (" " + tg_user.last_name if tg_user and tg_user.last_name else "")).strip() if tg_user else ""
        cur.execute("INSERT INTO users (user_id, code, username, full_name) VALUES (?,?,?,?)", (uid, code, uname, fname))
        db.commit()
        cur.execute("SELECT * FROM users WHERE user_id=?", (uid,))
        row = cur.fetchone()
    elif tg_user:
        uname = tg_user.username or ""
        fname = ((tg_user.first_name or "") + (" " + tg_user.last_name if tg_user.last_name else "")).strip()
        cur.execute("UPDATE users SET username=?, full_name=? WHERE user_id=?", (uname, fname, uid))
        db.commit()
        cur.execute("SELECT * FROM users WHERE user_id=?", (uid,))
        row = cur.fetchone()
    return _row_to_user(row)

def update_user(uid, **kwargs):
    for k, v in kwargs.items():
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, list):
            v = ",".join(map(str, v))
        cur.execute(f"UPDATE users SET {k}=? WHERE user_id=?", (v, uid))
    db.commit()

def get_by_code(code):
    if not code:
        return None
    code = code.upper().strip()
    cur.execute("SELECT * FROM users WHERE code=?", (code,))
    row = cur.fetchone()
    if row:
        return _row_to_user(row)
    cur.execute("SELECT * FROM users WHERE temp_code=?", (code,))
    row = cur.fetchone()
    if row:
        u = _row_to_user(row)
        if u["temp_exp"] > int(time.time()):
            return u
    return None

def parse_channel(text):
    text = text.strip()
    if "t.me/" in text:
        part = text.split("t.me/")[-1].strip().replace("/", "").split("?")[0].split()[0]
        if part.startswith("+"):
            return part
        return "@" + part
    if not text.startswith("@") and not text.startswith("-100"):
        return "@" + text
    return text

# دالة جلب معلومات صاحب الكود مع اليوزر والاسم
async def format_code_owner_info(target, bot):
    uid = target["user_id"]
    uname = target.get("username") or ""
    fname = target.get("full_name") or ""
    try:
        chat = await bot.get_chat(uid)
        if chat.username:
            uname = chat.username
        live_name = ((chat.first_name or "") + (" " + chat.last_name if chat.last_name else "")).strip()
        if live_name:
            fname = live_name
        update_user(uid, username=uname, full_name=fname)
    except:
        pass
    user_display = f"@{uname}" if uname else "لا يوجد يوزر"
    name_display = fname if fname else "غير معروف"
    return (
        f"🕵️ معلومات صاحب الكود ({target['code']}):\n\n"
        f"👤 الاسم: {name_display}\n"
        f"🔗 اليوزر: {user_display}\n"
        f"🆔 الايدي: {uid}\n"
        f"📝 النبذة: {target['bio']}\n"
        f"💌 المصارحات المستلمة: {target['count']}\n"
        f"👀 الزيارات: {target['visits']}"
    )

# فحص الاشتراك الإجباري
async def check_forced_sub(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user:
        return True
    uid = update.effective_user.id
    if is_admin(uid):
        return True
    force_ch = get_config("force_sub_channel", "").strip()
    if not force_ch:
        return True
    try:
        member = await context.bot.get_chat_member(chat_id=force_ch, user_id=uid)
        if member.status in ["left", "kicked"]:
            return False
        return True
    except Exception:
        return True

async def send_forced_sub_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    force_ch = get_config("force_sub_channel", "").strip()
    ch_title = get_config("force_sub_title", "") or force_ch.replace("@", "") or "قناة البوت"
    ch_url = f"https://t.me/{force_ch.replace('@', '')}"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{ch_title} 🤍", url=ch_url)]
    ])
    txt = (
        "↤ معليش ياحلو لازم تشترك بقناة البوت\n"
        "↤ للاشتراك إضغط الزر بالاسفل\n"
        "🤍"
    )
    if update.callback_query:
        await update.callback_query.message.reply_text(txt, reply_markup=kb)
    elif update.effective_message:
        await update.effective_message.reply_text(txt, reply_markup=kb)

spam = {}
def is_spam(uid):
    now = time.time()
    spam.setdefault(uid, [])
    spam[uid] = [t for t in spam[uid] if now - t < 60]
    if len(spam[uid]) >= 15:
        return True
    spam[uid].append(now)
    return False

WELCOME_TEXT = (
    "▪ بوت صارحني\n\n"
    "◽ احصل على نقد بناء بسرية تامة من زملائك في العمل وأصدقائك.\n\n"
    "🌐 احصل على الرابط الخاص بك .\n"
    "💌 إقرأ ما كتبه الناس عنك .\n"
    "لمعرفة الاوامر الاخرى ارسل\n"
    "/help"
)

ABOUT_TEXT = """💡 عن بوت صارحني ✨

◽ يتيح لك البوت استقبال الرسائل والآراء والمصارحات من أصدقائك ومتابعيك بسرية تامة.

📩 أنواع الرسائل المدعومة:
- نص، صور، فيديو، رسائل صوتية، ملفات، ملصقات، صور متحركة (GIF)، ورسائل فيديو.

⚙️ تحكم كامل:
- يمكنك فتح أو قفل أي نوع من أنواع الوسائط من قائمة (أوامر البوت ⚙️).
- إمكانية إظهار كود المرسل أو إخفائه.
- إمكانية تفعيل النشر التلقائي لمصارحاتك في قناتك الخاصة.
- إمكانية التفاعل مع الرسائل، حفظها بالمفضلة، أو إيقاف المرسل 12 ساعة أو حظره.

🗑 ميزة الحذف السريع في القنوات (متاحة لجميع المستخدمين):
- ارفع البوت مشرفاً (Admin) في قناتك مع صلاحية حذف الرسائل.
- رد على أول رسالة تريد حذفها في القناة بأمر: /بدايه
- رد على آخر رسالة تريد حذفها في القناة بأمر: /نهايه
- سيقوم البوت تلقائياً بحذف جميع الرسائل التي بينهما فوراً!"""

HELP_TEXT = """⚙️ قائمة أوامر البوت السريعة:

/start - القائمة الرئيسية للبوت
/mylink - عرض رابط صراحتك الخاص
/mycode - عرض كودك الخاص
/settings - فتح إعدادات الوسائط والصراحة
/stats - عرض إحصائياتك
/bio - تغيير نبذة الصراحة الخاصة بك
/cancel - إلغاء العملية الحالية

🗑 أوامر حذف الرسائل في قناتك:
- رد على أول رسالة في القناة بـ: /بدايه
- رد على آخر رسالة في القناة بـ: /نهايه
(سيتم حذف جميع الرسائل بينهما تلقائياً)"""

def main_kb(uid=None):
    rows = [
        [InlineKeyboardButton("عن بوت صارحني 💡", callback_data="about_bot"), InlineKeyboardButton("اوامر البوت ⚙️", callback_data="settings")],
        [InlineKeyboardButton("انشاء رابط خاص بك 🎟", callback_data="create_link")],
        [InlineKeyboardButton("إحصائياتي ✨", callback_data="my_stats"), InlineKeyboardButton("رابط مؤقت 🔗", callback_data="temp_link")],
        [InlineKeyboardButton("مفضلتي 💛", callback_data="my_favorites")]
    ]
    if uid and is_admin(uid):
        rows.append([InlineKeyboardButton("👑 لوحة تحكم المطور", callback_data="admin_panel")])
    return InlineKeyboardMarkup(rows)

def settings_kb(u):
    def st(val):
        return "مفتوح ✅" if val else "مغلق ❌"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("الصراحة", callback_data="tog_stopped"), InlineKeyboardButton(st(not u["stopped"]), callback_data="tog_stopped")],
        [InlineKeyboardButton("الصور", callback_data="tog_photo"), InlineKeyboardButton(st(u["allow_photo"]), callback_data="tog_photo")],
        [InlineKeyboardButton("الفيديوهات", callback_data="tog_video"), InlineKeyboardButton(st(u["allow_video"]), callback_data="tog_video")],
        [InlineKeyboardButton("الملصقات", callback_data="tog_sticker"), InlineKeyboardButton(st(u["allow_sticker"]), callback_data="tog_sticker")],
        [InlineKeyboardButton("الملفات", callback_data="tog_document"), InlineKeyboardButton(st(u["allow_document"]), callback_data="tog_document")],
        [InlineKeyboardButton("الرسائل الصوتية", callback_data="tog_voice"), InlineKeyboardButton(st(u["allow_voice"]), callback_data="tog_voice")],
        [InlineKeyboardButton("الصوتيات", callback_data="tog_audio"), InlineKeyboardButton(st(u["allow_audio"]), callback_data="tog_audio")],
        [InlineKeyboardButton("الصور المتحركة", callback_data="tog_animation"), InlineKeyboardButton(st(u["allow_animation"]), callback_data="tog_animation")],
        [InlineKeyboardButton("رسائل الفيديو", callback_data="tog_video_note"), InlineKeyboardButton(st(u["allow_video_note"]), callback_data="tog_video_note")],
        [InlineKeyboardButton("إظهار كود المرسل 🆔", callback_data="tog_code"), InlineKeyboardButton(st(u["show_code"]), callback_data="tog_code")],
        [InlineKeyboardButton("النشر التلقائي للقناة 📢", callback_data="tog_auto"), InlineKeyboardButton(st(u["auto_publish"]), callback_data="tog_auto")],
        [InlineKeyboardButton("📝 تعديل رسالة الترحيب (البايو)", callback_data="edit_bio")],
        [InlineKeyboardButton("اعادة تعيين كل المعلومات ⛔", callback_data="reset_all")],
        [InlineKeyboardButton("رجوع", callback_data="back")]
    ])

def msg_action_kb(sender_code, selected_emoji=None):
    emojis = ["🤍", "😂", "👍", "👎"]
    react_row = []
    for em in emojis:
        label = f"{em} ✓" if selected_emoji == em else em
        react_row.append(InlineKeyboardButton(label, callback_data=f"react_{em}_{sender_code}"))
    return InlineKeyboardMarkup([
        react_row,
        [InlineKeyboardButton("حظر المرسل ⛔", callback_data=f"block_{sender_code}")],
        [InlineKeyboardButton("وقف رسائله 12 ساعة 🔐", callback_data=f"mute12_{sender_code}")],
        [InlineKeyboardButton("حفظ بالمفضلة 💛", callback_data=f"fav_{sender_code}")],
        [InlineKeyboardButton("بلاغ ⛔", callback_data=f"report_{sender_code}")]
    ])

async def safe_edit(q, text, reply_markup=None, parse_mode=None):
    try:
        await q.edit_message_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except BadRequest as e:
        if "not modified" in str(e).lower():
            return
        try:
            await q.edit_message_text(text, reply_markup=reply_markup)
        except:
            pass
    except:
        try:
            await q.edit_message_text(text, reply_markup=reply_markup)
        except:
            pass

async def get_bot_username(context: ContextTypes.DEFAULT_TYPE):
    if context.bot.username:
        return context.bot.username
    me = await context.bot.get_me()
    return me.username

# معالجة أوامر الحذف (/بدايه و /نهايه) في القنوات والمجموعات
async def handle_channel_deletion(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    chat = update.effective_chat
    if not msg or not chat:
        return False
    raw_txt = (msg.text or msg.caption or "").strip()
    if not raw_txt:
        return False

    first_word = raw_txt.split()[0].split("@")[0].strip()
    start_triggers = ["/بدايه", "/بداية", "بدايه", "بداية", "/start_del"]
    end_triggers = ["/نهايه", "/نهاية", "نهايه", "نهاية", "/end_del"]

    if first_word not in start_triggers and first_word not in end_triggers:
        return False

    if chat.type == "private":
        await msg.reply_text(
            "🗑 ميزة حذف الرسائل بين نقطتين تعمل داخل قناتك:\n\n"
            "1️⃣ ارفع البوت مشرفاً (Admin) في قناتك مع صلاحية حذف الرسائل.\n"
            "2️⃣ داخل القناة، اعمل رد (Reply) على أول رسالة تريد حذفها واكتب: `/بدايه`\n"
            "3️⃣ اعمل رد (Reply) على آخر رسالة تريد حذفها واكتب: `/نهايه`\n"
            "✨ سيقوم البوت فوراً بحذف جميع الرسائل بينهما تلقائياً!",
            parse_mode="Markdown"
        )
        return True

    if first_word in start_triggers:
        start_id = msg.reply_to_message.message_id if msg.reply_to_message else msg.message_id
        cur.execute("INSERT OR REPLACE INTO channel_del_state (chat_id, start_msg_id, cmd_msg_id) VALUES (?,?,?)",
                    (chat.id, start_id, msg.message_id))
        db.commit()
        try:
            await context.bot.delete_message(chat_id=chat.id, message_id=msg.message_id)
        except:
            pass
        return True

    if first_word in end_triggers:
        end_id = msg.reply_to_message.message_id if msg.reply_to_message else msg.message_id
        cur.execute("SELECT start_msg_id, cmd_msg_id FROM channel_del_state WHERE chat_id=?", (chat.id,))
        row = cur.fetchone()
        try:
            await context.bot.delete_message(chat_id=chat.id, message_id=msg.message_id)
        except:
            pass
        if not row:
            return True
        start_id, cmd_msg_id = row
        cur.execute("DELETE FROM channel_del_state WHERE chat_id=?", (chat.id,))
        db.commit()

        low = min(start_id, end_id)
        high = max(start_id, end_id)
        if high - low > 500:
            low = high - 500

        ids_to_delete = list(range(low, high + 1))
        if cmd_msg_id and cmd_msg_id not in ids_to_delete:
            ids_to_delete.append(cmd_msg_id)

        for i in range(0, len(ids_to_delete), 100):
            chunk = ids_to_delete[i:i + 100]
            deleted_batch = False
            if hasattr(context.bot, "delete_messages"):
                try:
                    await context.bot.delete_messages(chat_id=chat.id, message_ids=chunk)
                    deleted_batch = True
                except:
                    deleted_batch = False
            if not deleted_batch:
                tasks = [context.bot.delete_message(chat_id=chat.id, message_id=m_id) for m_id in chunk]
                await asyncio.gather(*tasks, return_exceptions=True)
        return True

    return False

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    if update.effective_chat and update.effective_chat.type != "private":
        return
    uid = update.effective_user.id
    u = get_user(uid, update.effective_user)
    if is_banned(uid):
        await update.effective_message.reply_text("⛔ أنت محظور من استخدام البوت.")
        return

    if context.args:
        context.user_data["pending_start_code"] = context.args[0].upper()

    if not await check_forced_sub(update, context):
        await send_forced_sub_msg(update, context)
        return

    context.user_data.pop("target_code", None)
    context.user_data.pop("wait_bio", None)
    context.user_data.pop("wait_channel", None)
    context.user_data.pop("wait_force_sub", None)
    context.user_data.pop("wait_broadcast", None)
    context.user_data.pop("wait_who_code", None)

    code = context.args[0].upper() if context.args else context.user_data.pop("pending_start_code", None)
    if code:
        target = get_by_code(code)
        if not target:
            await update.effective_message.reply_text("❌ هذا الرابط غير صحيح أو انتهت صلاحيته.")
            return
        if target["user_id"] == uid:
            await update.effective_message.reply_text("😉 هذا رابطك الخاص! شاركه مع أصدقائك ليصارحوك.")
            return
        if target["stopped"]:
            await update.effective_message.reply_text("⏸️ هذا المستخدم قام بإيقاف استقبال المصارحات حالياً.")
            return
        if str(uid) in target["blocked"]:
            await update.effective_message.reply_text("⛔ لا يمكنك إرسال رسائل لهذا المستخدم.")
            return
        muted, _ = is_temp_muted(target["user_id"], uid)
        if muted:
            await update.effective_message.reply_text("🔐 تم إيقاف استقبال رسائلك لدى هذا المستخدم لمدة 12 ساعة.")
            return

        context.user_data["target_code"] = code
        update_user(target["user_id"], visits=target["visits"] + 1)
        try:
            chat = await context.bot.get_chat(target["user_id"])
            name = chat.first_name or "مستخدم"
            if chat.last_name:
                name += f" {chat.last_name}"
        except:
            name = target.get("full_name") or "مستخدم"

        bio_txt = target["bio"] if target["bio"] and target["bio"] != "لا يوجد بايو" else "صارحني انا مستعد لمواجهة الصراحة ."
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🚫 الغاء إرسال الرسائل", callback_data="cancel")]
        ])
        text = (
            f"▪ اهلاً بك ..\n"
            f"◽ سوف يتم إرسال الرسالة الى ( {name} ) بسرية تامة .\n"
            f"◽ {bio_txt}\n"
            f"◽ اكتب ماتريد او ارسل ماتريد صوره صوت فيديو في هذه المحادثة وسوف يتم إرسالها إلى ( {name} )\n\n"
            f"💡 عند الانتهاء قم بالضغط على زر ( 🚫 الغاء إرسال الرسائل)"
        )
        await update.effective_message.reply_text(text, reply_markup=kb)
        return

    await update.effective_message.reply_text(WELCOME_TEXT, reply_markup=main_kb(uid))

async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    uid = update.effective_user.id
    context.user_data.pop("target_code", None)
    context.user_data.pop("wait_bio", None)
    context.user_data.pop("wait_channel", None)
    context.user_data.pop("wait_force_sub", None)
    context.user_data.pop("wait_broadcast", None)
    context.user_data.pop("wait_who_code", None)
    await update.effective_message.reply_text("تم إلغاء العملية بنجاح ✅", reply_markup=main_kb(uid))

async def mylink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    u = get_user(update.effective_user.id, update.effective_user)
    bot_user = await get_bot_username(context)
    link = f"https://t.me/{bot_user}?start={u['code']}"
    await update.effective_message.reply_text(f"🎟 رابط الصراحة الخاص بك:\n{link}")

async def mycode(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    u = get_user(update.effective_user.id, update.effective_user)
    await update.effective_message.reply_text(f"🆔 كودك الخاص هو:\n\n`{u['code']}`", parse_mode="Markdown")

async def bio_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    context.user_data['wait_bio'] = True
    await update.effective_message.reply_text("✍️ أرسل رسالة الترحيب (البايو) الجديدة الآن:")

async def settings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    u = get_user(update.effective_user.id, update.effective_user)
    await update.effective_message.reply_text("⚙️ إعدادات وأوامر التحكم بالرسائل والوسائط:", reply_markup=settings_kb(u))

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    await update.effective_message.reply_text(HELP_TEXT, reply_markup=main_kb(update.effective_user.id))

async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.effective_message:
        return
    u = get_user(update.effective_user.id, update.effective_user)
    cur.execute("SELECT COUNT(*) FROM favorites WHERE user_id=?", (u["user_id"],))
    fav_c = cur.fetchone()[0]
    await update.effective_message.reply_text(
        f"✨ إحصائياتك في البوت:\n\n"
        f"🆔 كودك: `{u['code']}`\n"
        f"💌 المصارحات المستلمة: {u['count']}\n"
        f"👀 زيارات الرابط: {u['visits']}\n"
        f"💛 الرسائل بالمفضلة: {fav_c}\n"
        f"⛔ المحظورين لديك: {len(u['blocked'])}",
        parse_mode="Markdown"
    )

def admin_panel_kb(uid):
    force_ch = get_config("force_sub_channel", "")
    sub_label = f"📢 قناة الاشتراك: {force_ch}" if force_ch else "📢 إضافة قناة اشتراك إجباري"
    rows = [
        [InlineKeyboardButton("🔍 البحث عن صاحب الكود", callback_data="adm_search_code")],
        [InlineKeyboardButton(sub_label, callback_data="adm_set_sub")],
    ]
    if force_ch:
        rows.append([InlineKeyboardButton("🗑 حذف قناة الاشتراك الإجباري ⛔", callback_data="adm_del_sub")])
    rows.append([InlineKeyboardButton("📨 إذاعة رسالة للكل", callback_data="adm_broadcast")])
    rows.append([InlineKeyboardButton("🔙 رجوع للقائمة الرئيسية", callback_data="back")])
    return InlineKeyboardMarkup(rows)

async def get_admin_text(uid):
    cur.execute("SELECT COUNT(*), SUM(count), SUM(visits) FROM users")
    total, conf, visits = cur.fetchone()
    cur.execute("SELECT COUNT(*) FROM reports")
    rep = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM banned")
    ban_count = cur.fetchone()[0]
    force_ch = get_config("force_sub_channel", "") or "غير مفعلة"
    extra_cmds = "\n/addadmin الايدي او الكود\n/deladmin الايدي او الكود\n/admins" if uid == ADMIN_ID else "\n/admins"
    return (
        f"👑 لوحة تحكم المطور\n\n"
        f"👥 عدد المستخدمين: {total}\n"
        f"💌 عدد المصارحات: {conf or 0}\n"
        f"👀 مجموع الزيارات: {visits or 0}\n"
        f"🚨 التبليغات: {rep}\n"
        f"⛔ المحظورين عالمياً: {ban_count}\n"
        f"📢 قناة الاشتراك الإجباري: {force_ch}\n\n"
        f"🛠️ أوامر الإدارة:\n"
        f"/who الكود - البحث عن صاحب الكود وإظهار يوزره\n"
        f"/setsub @channel - تعيين قناة اشتراك إجباري\n"
        f"/delsub - إلغاء الاشتراك الإجباري\n"
        f"/broadcast رسالتك - إذاعة للكل\n"
        f"/ban الكود - حظر مستخدم\n"
        f"/unban الكود - فك حظر{extra_cmds}"
    )

async def callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    if is_banned(uid):
        await q.answer()
        return

    data = q.data

    # زر البلاغ الصامت: يرسل البلاغ للمطور فوراً بدون أي كلام أو إشعار عند المستخدم
    if data.startswith("report_"):
        await q.answer()
        code = data.replace("report_", "").upper()
        target = get_by_code(code)
        msg_content = q.message.text or q.message.caption or "رسالة وسائط"
        cur.execute("INSERT INTO reports (from_code, to_id, text) VALUES (?,?,?)", (code, uid, msg_content))
        db.commit()

        reporter_u = get_user(uid, q.from_user)
        rep_uname = f"@{reporter_u['username']}" if reporter_u.get("username") else "لا يوجد يوزر"

        if target:
            sender_info = await format_code_owner_info(target, context.bot)
        else:
            sender_info = f"كود المرسل: {code}"

        report_alert = (
            f"🚨 بلاغ جديد من مستخدم!\n"
            f"──────────────\n"
            f"👮 المبلِّغ: {reporter_u.get('full_name') or uid} ({rep_uname}) | `{uid}`\n"
            f"──────────────\n"
            f"{sender_info}\n"
            f"──────────────\n"
            f"📩 محتوى الرسالة المبلغ عنها:\n{msg_content}"
        )
        for adm_id in get_all_admins():
            try:
                await context.bot.send_message(chat_id=adm_id, text=report_alert)
            except:
                pass
        return

    await q.answer()

    if not await check_forced_sub(update, context):
        await send_forced_sub_msg(update, context)
        return

    u = get_user(uid, q.from_user)

    if data == "cancel":
        context.user_data.pop("target_code", None)
        context.user_data.pop("wait_bio", None)
        context.user_data.pop("wait_channel", None)
        context.user_data.pop("wait_force_sub", None)
        context.user_data.pop("wait_broadcast", None)
        context.user_data.pop("wait_who_code", None)
        await safe_edit(q, "تم إلغاء إرسال الرسائل بنجاح ✅", main_kb(uid))
        return

    if data == "back":
        context.user_data.pop("wait_bio", None)
        context.user_data.pop("wait_channel", None)
        context.user_data.pop("wait_force_sub", None)
        context.user_data.pop("wait_broadcast", None)
        context.user_data.pop("wait_who_code", None)
        await safe_edit(q, WELCOME_TEXT, main_kb(uid))
        return

    if data == "about_bot":
        await safe_edit(q, ABOUT_TEXT, InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back")]]))
        return

    if data == "create_link":
        bot_user = await get_bot_username(context)
        link = f"https://t.me/{bot_user}?start={u['code']}"
        txt = (
            f"🎟 رابط الصراحة الخاص بك جاهز:\n\n"
            f"{link}\n\n"
            f"🆔 كودك الخاص: `{u['code']}`\n"
            f"انشر رابطك مع أصدقائك واستقبل مصارحاتهم بسرية تامة 🤍"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("💌 أرسل لي هنا", url=link)],
            [InlineKeyboardButton("رجوع", callback_data="back")]
        ])
        await safe_edit(q, txt, kb, parse_mode="Markdown")
        return

    if data == "temp_link":
        bot_user = await get_bot_username(context)
        now = int(time.time())
        if not u["temp_code"] or u["temp_exp"] <= now:
            t_code = gen_code(7)
            exp = now + 24 * 3600
            update_user(uid, temp_code=t_code, temp_exp=exp)
            u = get_user(uid)
        rem_hours = max(1, int((u["temp_exp"] - now) / 3600))
        t_link = f"https://t.me/{bot_user}?start={u['temp_code']}"
        txt = (
            f"🔗 رابطك المؤقت (صالح لمدة {rem_hours} ساعة):\n\n"
            f"{t_link}\n\n"
            f"💡 يتوقف هذا الرابط تلقائياً بعد انتهاء مدته أو يمكنك تغييره في أي وقت."
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 توليد رابط مؤقت جديد", callback_data="new_temp_link")],
            [InlineKeyboardButton("رجوع", callback_data="back")]
        ])
        await safe_edit(q, txt, kb)
        return

    if data == "new_temp_link":
        bot_user = await get_bot_username(context)
        t_code = gen_code(7)
        exp = int(time.time()) + 24 * 3600
        update_user(uid, temp_code=t_code, temp_exp=exp)
        t_link = f"https://t.me/{bot_user}?start={t_code}"
        txt = f"✅ تم إنشاء رابط مؤقت جديد (صالح لمدة 24 ساعة):\n\n{t_link}"
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 توليد رابط مؤقت جديد", callback_data="new_temp_link")],
            [InlineKeyboardButton("رجوع", callback_data="back")]
        ])
        await safe_edit(q, txt, kb)
        return

    if data == "my_stats":
        cur.execute("SELECT COUNT(*) FROM favorites WHERE user_id=?", (uid,))
        fav_c = cur.fetchone()[0]
        show_st = "مفتوح ✅" if u["show_code"] else "مغلق ❌"
        pub_st = f"مفعل ({u['channel']})" if u["auto_publish"] and u["channel"] else "مغلق ❌"
        txt = (
            f"✨ إحصائياتي ومعلومات الحساب:\n\n"
            f"🆔 كودك الخاص: `{u['code']}`\n"
            f"📝 البايو: {u['bio']}\n"
            f"💌 المصارحات المستلمة: {u['count']}\n"
            f"👀 عدد زيارات رابطك: {u['visits']}\n"
            f"💛 المحفوظات بالمفضلة: {fav_c}\n"
            f"🆔 إظهار كود المرسل: {show_st}\n"
            f"📢 النشر التلقائي للقناة: {pub_st}"
        )
        await safe_edit(q, txt, InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back")]]), parse_mode="Markdown")
        return

    if data == "my_favorites":
        cur.execute("SELECT id, sender_code, text, date_str FROM favorites WHERE user_id=? ORDER BY id DESC LIMIT 15", (uid,))
        rows = cur.fetchall()
        if not rows:
            txt = "💛 قائمة مفضلتك فارغة حالياً.\n\nيمكنك الضغط على زر (حفظ بالمفضلة 💛) أسفل أي رسالة صراحة تصل إليك لحفظها هنا."
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back")]])
        else:
            lines = ["💛 رسائل المفضلة المحفوظة:\n"]
            for idx, r in enumerate(rows, 1):
                code_part = f" ({r[1]})" if u["show_code"] else ""
                lines.append(f"{idx}. 📅 {r[3]}{code_part}:\n💬 {r[2]}\n───────")
            txt = "\n".join(lines)
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("🗑 مسح المفضلة بالكامل ⛔", callback_data="clear_favorites")],
                [InlineKeyboardButton("رجوع", callback_data="back")]
            ])
        await safe_edit(q, txt, kb)
        return

    if data == "clear_favorites":
        cur.execute("DELETE FROM favorites WHERE user_id=?", (uid,))
        db.commit()
        await safe_edit(q, "✅ تم مسح جميع الرسائل من المفضلة.", InlineKeyboardMarkup([[InlineKeyboardButton("رجوع", callback_data="back")]]))
        return

    if data == "settings":
        await safe_edit(q, "⚙️ إعدادات استقبال الصراحة والوسائط:\nاضغط على أي خيار لتفعيله (مفتوح ✅) أو تعطيله (مغلق ❌):", settings_kb(u))
        return

    toggle_map = {
        "tog_stopped": ("stopped", not u["stopped"]),
        "tog_photo": ("allow_photo", not u["allow_photo"]),
        "tog_video": ("allow_video", not u["allow_video"]),
        "tog_sticker": ("allow_sticker", not u["allow_sticker"]),
        "tog_document": ("allow_document", not u["allow_document"]),
        "tog_voice": ("allow_voice", not u["allow_voice"]),
        "tog_audio": ("allow_audio", not u["allow_audio"]),
        "tog_animation": ("allow_animation", not u["allow_animation"]),
        "tog_video_note": ("allow_video_note", not u["allow_video_note"]),
        "tog_code": ("show_code", not u["show_code"]),
    }
    if data in toggle_map:
        col, new_val = toggle_map[data]
        update_user(uid, **{col: new_val})
        u = get_user(uid)
        await safe_edit(q, "⚙️ إعدادات استقبال الصراحة والوسائط:\nاضغط على أي خيار لتفعيله (مفتوح ✅) أو تعطيله (مغلق ❌):", settings_kb(u))
        return

    if data == "tog_auto":
        if u["auto_publish"]:
            update_user(uid, auto_publish=False)
            u = get_user(uid)
            await safe_edit(q, "⚙️ إعدادات استقبال الصراحة والوسائط:", settings_kb(u))
        else:
            context.user_data["wait_channel"] = True
            await safe_edit(
                q,
                "📢 أرسل معرف أو رابط قناتك الآن لتفعيل النشر التلقائي:\n\n"
                "مثال: @YourChannel أو https://t.me/YourChannel\n\n"
                "⚠️ تأكد من رفع البوت مشرفاً (Admin) في قناتك.",
                InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data="settings")]])
            )
        return

    if data == "edit_bio":
        context.user_data["wait_bio"] = True
        await safe_edit(q, "✍️ أرسل نص الترحيب (البايو) الجديد الذي يظهر لمن يفتح رابطك:", InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data="settings")]]))
        return

    if data == "reset_all":
        new_c = gen_code()
        update_user(
            uid,
            code=new_c,
            bio="صارحني انا مستعد لمواجهة الصراحة .",
            stopped=False,
            show_code=True,
            auto_publish=False,
            count=0,
            visits=0,
            blocked=[],
            channel="",
            allow_photo=True,
            allow_video=True,
            allow_sticker=True,
            allow_document=True,
            allow_voice=True,
            allow_audio=True,
            allow_animation=True,
            allow_video_note=True,
            temp_code="",
            temp_exp=0
        )
        cur.execute("DELETE FROM favorites WHERE user_id=?", (uid,))
        cur.execute("DELETE FROM temp_mutes WHERE receiver_id=?", (uid,))
        db.commit()
        u = get_user(uid)
        await safe_edit(q, "✅ تم إعادة تعيين كل معلوماتك وإعداداتك وتوليد رابط جديد بنجاح!", settings_kb(u))
        return

    if data == "admin_panel":
        if not is_admin(uid):
            return
        context.user_data.pop("wait_who_code", None)
        context.user_data.pop("wait_force_sub", None)
        context.user_data.pop("wait_broadcast", None)
        txt = await get_admin_text(uid)
        await safe_edit(q, txt, admin_panel_kb(uid))
        return

    if data == "adm_search_code":
        if not is_admin(uid):
            return
        context.user_data["wait_who_code"] = True
        await safe_edit(
            q,
            "🔍 البحث عن صاحب الكود:\n\n"
            "أرسل الآن الكود المكون من 6 أحرف/أرقام ليتم كشف حسابه ويوزره ومعلوماته بالكامل:",
            InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع للوحة المطور", callback_data="admin_panel")]])
        )
        return

    if data == "adm_set_sub":
        if not is_admin(uid):
            return
        context.user_data["wait_force_sub"] = True
        await safe_edit(
            q,
            "📢 إضافة قناة الاشتراك الإجباري (للمطور):\n\n"
            "أرسل الآن معرف القناة (مثال: @MyChannel) أو رابطها (https://t.me/MyChannel).\n"
            "⚠️ ملاحظة: يجب أن يكون البوت مشرفاً (Admin) داخل القناة ليتمكن من التحقق من اشتراك الأعضاء.",
            InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع للوحة المطور", callback_data="admin_panel")]])
        )
        return

    if data == "adm_del_sub":
        if not is_admin(uid):
            return
        set_config("force_sub_channel", "")
        set_config("force_sub_title", "")
        txt = await get_admin_text(uid)
        await safe_edit(q, "✅ تم حذف قناة الاشتراك الإجباري بنجاح.\n\n" + txt, admin_panel_kb(uid))
        return

    if data == "adm_broadcast":
        if not is_admin(uid):
            return
        context.user_data["wait_broadcast"] = True
        await safe_edit(
            q,
            "📨 أرسل الآن الرسالة التي تريد إذاعتها لجميع مستخدمي البوت:",
            InlineKeyboardMarkup([[InlineKeyboardButton("🔙 إلغاء", callback_data="admin_panel")]])
        )
        return

    if data.startswith("react_"):
        parts = data.split("_", 2)
        if len(parts) == 3:
            emoji, s_code = parts[1], parts[2]
            target = get_by_code(s_code)
            try:
                await q.edit_message_reply_markup(reply_markup=msg_action_kb(s_code, selected_emoji=emoji))
            except:
                pass
            if target:
                try:
                    await context.bot.send_message(chat_id=target["user_id"], text=f"✨ تفاعل صاحب الرابط مع رسالتك بـ : {emoji}")
                except:
                    pass
        return

    if data.startswith("block_"):
        code = data.replace("block_", "").upper()
        target = get_by_code(code)
        if target:
            blocked = u["blocked"]
            if str(target["user_id"]) not in blocked:
                blocked.append(str(target["user_id"]))
                update_user(uid, blocked=blocked)
            await q.message.reply_text("⛔ تم حظر صاحب هذه الرسالة بنجاح.")
        return

    if data.startswith("mute12_"):
        code = data.replace("mute12_", "").upper()
        target = get_by_code(code)
        if target:
            set_temp_mute(uid, target["user_id"], hours=12)
            await q.message.reply_text("🔐 تم إيقاف رسائل هذا المرسل لمدة 12 ساعة.")
        return

    if data.startswith("fav_"):
        code = data.replace("fav_", "").upper()
        msg_txt = q.message.text or q.message.caption or "رسالة وسائط"
        clean_body = msg_txt
        lines = msg_txt.splitlines()
        if len(lines) >= 4:
            clean_body = "\n".join(lines[3:]).split("----")[0].strip() or msg_txt
        now_str = datetime.now().strftime("%Y/%m/%d - %H:%M")
        cur.execute("INSERT INTO favorites (user_id, sender_code, text, date_str) VALUES (?,?,?,?)", (uid, code, clean_body[:500], now_str))
        db.commit()
        await q.message.reply_text("💛 تم حفظ الرسالة في قائمة (مفضلتي) بنجاح!")
        return

async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await handle_channel_deletion(update, context):
        return

    if not update.effective_chat or update.effective_chat.type != "private":
        return

    msg = update.effective_message
    if not msg or not update.effective_user:
        return
    uid = update.effective_user.id
    u = get_user(uid, update.effective_user)
    if is_banned(uid):
        await msg.reply_text("⛔ أنت محظور من البوت.")
        return

    if not await check_forced_sub(update, context):
        await send_forced_sub_msg(update, context)
        return

    if context.user_data.get("wait_who_code") and is_admin(uid):
        if msg.text:
            code_query = msg.text.strip().upper()
            context.user_data.pop("wait_who_code", None)
            target = get_by_code(code_query)
            if not target:
                await msg.reply_text("❌ هذا الكود غير موجود في قاعدة البيانات.", reply_markup=admin_panel_kb(uid))
                return
            info_txt = await format_code_owner_info(target, context.bot)
            await msg.reply_text(info_txt, reply_markup=admin_panel_kb(uid))
            return

    if context.user_data.get("wait_force_sub") and is_admin(uid):
        if msg.text:
            ch = parse_channel(msg.text)
            title = ch.replace("@", "")
            try:
                chat_obj = await context.bot.get_chat(ch)
                if chat_obj.title:
                    title = chat_obj.title
            except:
                pass
            set_config("force_sub_channel", ch)
            set_config("force_sub_title", title)
            context.user_data.pop("wait_force_sub", None)
            await msg.reply_text(
                f"✅ تم تعيين قناة الاشتراك الإجباري بنجاح!\n"
                f"📢 القناة: {title} ({ch})\n\n"
                f"تأكد أن البوت مشرف (Admin) في القناة ليعمل التحقق تلقائياً.",
                reply_markup=admin_panel_kb(uid)
            )
            return

    if context.user_data.get("wait_broadcast") and is_admin(uid):
        if msg.text:
            context.user_data.pop("wait_broadcast", None)
            cur.execute("SELECT user_id FROM users")
            sent = 0
            for (target_uid,) in cur.fetchall():
                try:
                    await context.bot.send_message(chat_id=target_uid, text=f"📢 إشعار من إدارة البوت:\n\n{msg.text}")
                    sent += 1
                    await asyncio.sleep(0.04)
                except:
                    pass
            await msg.reply_text(f"✅ تم إرسال الإذاعة إلى {sent} مستخدم.", reply_markup=admin_panel_kb(uid))
            return

    if context.user_data.get("wait_channel"):
        if msg.text and (msg.text.strip().startswith("@") or "t.me/" in msg.text or msg.text.strip().startswith("https://")):
            ch = parse_channel(msg.text)
            update_user(uid, channel=ch, auto_publish=True)
            context.user_data.pop("wait_channel", None)
            u = get_user(uid)
            await msg.reply_text(
                f"✅ تم تفعيل النشر التلقائي بنجاح!\n"
                f"📢 قناتك: {ch}\n\n"
                f"أي مصارحة تصلك سيتم نشرها تلقائياً في قناتك.",
                reply_markup=settings_kb(u)
            )
            return
        else:
            await msg.reply_text("❌ يرجى إرسال معرف أو رابط قناة صحيح (مثال: @YourChannel)")
            return

    if context.user_data.get("wait_bio"):
        if msg.text:
            update_user(uid, bio=msg.text[:200])
        context.user_data.pop("wait_bio", None)
        u = get_user(uid)
        await msg.reply_text("✅ تم حفظ رسالة الترحيب (البايو) الجديدة بنجاح!", reply_markup=settings_kb(u))
        return

    if msg.reply_to_message:
        target_id = None
        target_code = None
        saved_id, saved_code, _, _ = get_msg_map(msg.reply_to_message.message_id)
        if saved_id:
            target_id = saved_id
            target_code = saved_code
        else:
            orig = msg.reply_to_message.text or msg.reply_to_message.caption or ""
            m = re.search(r"([A-Z0-9]{6})", orig)
            if m:
                tc = get_by_code(m.group(1).upper())
                if tc:
                    target_id = tc["user_id"]
                    target_code = tc["code"]
        if target_id:
            target = get_user(target_id) if isinstance(target_id, int) else get_by_code(target_code)
            if target and str(uid) in target["blocked"]:
                await msg.reply_text("⛔ تم حظرك من قبل هذا المستخدم.")
                return
            try:
                sent = None
                if msg.text:
                    sent = await context.bot.send_message(chat_id=target_id, text=f"💬 رد عليك صاحب المصارحة:\n\n{html.escape(msg.text)}\n----\n💡 يمكنك الرد بعمل رد على هذه الرسالة .")
                elif msg.photo:
                    sent = await context.bot.send_photo(chat_id=target_id, photo=msg.photo[-1].file_id, caption=f"💬 رد عليك صاحب المصارحة:\n{html.escape(msg.caption or '')}")
                elif msg.voice:
                    sent = await context.bot.send_voice(chat_id=target_id, voice=msg.voice.file_id, caption="💬 رد عليك صاحب المصارحة 🎤")
                elif msg.video:
                    sent = await context.bot.send_video(chat_id=target_id, video=msg.video.file_id, caption=f"💬 رد عليك صاحب المصارحة:\n{html.escape(msg.caption or '')}")
                elif msg.video_note:
                    sent = await context.bot.send_video_note(chat_id=target_id, video_note=msg.video_note.file_id)
                elif msg.sticker:
                    sent = await context.bot.send_sticker(chat_id=target_id, sticker=msg.sticker.file_id)
                elif msg.audio:
                    sent = await context.bot.send_audio(chat_id=target_id, audio=msg.audio.file_id, caption=f"💬 رد عليك صاحب المصارحة:\n{html.escape(msg.caption or '')}")
                elif msg.document:
                    sent = await context.bot.send_document(chat_id=target_id, document=msg.document.file_id, caption=f"💬 رد عليك صاحب المصارحة:\n{html.escape(msg.caption or '')}")
                elif msg.animation:
                    sent = await context.bot.send_animation(chat_id=target_id, animation=msg.animation.file_id, caption=f"💬 رد عليك صاحب المصارحة:\n{html.escape(msg.caption or '')}")
                if sent:
                    save_msg_map(sent.message_id, uid, u["code"], target_id, msg.text or "")
                await msg.reply_text("✅ تم إرسال ردك بنجاح!")
            except:
                await msg.reply_text("❌ تعذر إيصال الرد للمستخدم.")
            return

    if "target_code" in context.user_data:
        target_code = context.user_data["target_code"]
        target = get_by_code(target_code)
        if not target:
            await msg.reply_text("❌ الرابط غير صالح.")
            return
        target_id = target["user_id"]
        if target["stopped"]:
            await msg.reply_text("⏸️ هذا المستخدم أوقف استقبال الصراحة.")
            return
        if str(uid) in target["blocked"]:
            await msg.reply_text("⛔ تم حظرك من مراسلة هذا المستخدم.")
            return
        muted, _ = is_temp_muted(target_id, uid)
        if muted:
            await msg.reply_text("🔐 تم إيقاف رسائلك مؤقتاً لدى هذا المستخدم لمدة 12 ساعة.")
            return
        if is_spam(uid):
            await msg.reply_text("⏳ تمهل قليلاً! أرسلت رسائل كثيرة متتالية، انتظر لحظات.")
            return

        if msg.photo and not target["allow_photo"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال الصور.")
            return
        if msg.video and not target["allow_video"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال الفيديوهات.")
            return
        if msg.sticker and not target["allow_sticker"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال الملصقات.")
            return
        if msg.document and not target["allow_document"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال الملفات.")
            return
        if msg.voice and not target["allow_voice"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال الرسائل الصوتية.")
            return
        if msg.audio and not target["allow_audio"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال الصوتيات.")
            return
        if msg.animation and not target["allow_animation"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال الصور المتحركة.")
            return
        if msg.video_note and not target["allow_video_note"]:
            await msg.reply_text("❌ هذا المستخدم قام بقفل استقبال رسائل الفيديو.")
            return

        now_str = datetime.now().strftime("%Y/%m/%d - %H:%M:%S")
        code_str = f" : {u['code']}" if target["show_code"] else ""
        header = (
            f"💌 وصلت لك رسالة جديدة{code_str}\n"
            f"⏱ وقت الرسالة: {now_str}\n\n"
        )
        footer = "\n----\n💡 يمكنك الرد بعمل رد على هذه الرسالة ."
        kb = msg_action_kb(u["code"])
        pub_channel = target.get("channel") or CHANNEL_ID

        try:
            sent = None
            content_log = msg.text or msg.caption or "وسائط"
            if msg.text:
                safe = html.escape(msg.text)
                sent = await context.bot.send_message(chat_id=target_id, text=header + safe + footer, reply_markup=kb)
            elif msg.photo:
                cap = html.escape(msg.caption or "")
                sent = await context.bot.send_photo(chat_id=target_id, photo=msg.photo[-1].file_id, caption=header + cap + footer, reply_markup=kb)
            elif msg.voice:
                sent = await context.bot.send_voice(chat_id=target_id, voice=msg.voice.file_id, caption=header + "🎤 رسالة صوتية" + footer, reply_markup=kb)
            elif msg.video:
                cap = html.escape(msg.caption or "")
                sent = await context.bot.send_video(chat_id=target_id, video=msg.video.file_id, caption=header + cap + footer, reply_markup=kb)
            elif msg.sticker:
                await context.bot.send_sticker(chat_id=target_id, sticker=msg.sticker.file_id)
                sent = await context.bot.send_message(chat_id=target_id, text=header + "🎭 ملصق" + footer, reply_markup=kb)
            elif msg.video_note:
                await context.bot.send_video_note(chat_id=target_id, video_note=msg.video_note.file_id)
                sent = await context.bot.send_message(chat_id=target_id, text=header + "🎥 رسالة فيديو" + footer, reply_markup=kb)
            elif msg.audio:
                cap = html.escape(msg.caption or "")
                sent = await context.bot.send_audio(chat_id=target_id, audio=msg.audio.file_id, caption=header + cap + footer, reply_markup=kb)
            elif msg.document:
                cap = html.escape(msg.caption or "")
                sent = await context.bot.send_document(chat_id=target_id, document=msg.document.file_id, caption=header + cap + footer, reply_markup=kb)
            elif msg.animation:
                cap = html.escape(msg.caption or "")
                sent = await context.bot.send_animation(chat_id=target_id, animation=msg.animation.file_id, caption=header + cap + footer, reply_markup=kb)
            else:
                await msg.reply_text("❌ هذا النوع من الرسائل غير مدعوم.")
                return

            if sent:
                save_msg_map(sent.message_id, uid, u["code"], target_id, content_log)
                if target["auto_publish"] and pub_channel:
                    try:
                        await context.bot.forward_message(chat_id=pub_channel, from_chat_id=target_id, message_id=sent.message_id)
                    except:
                        pass

            update_user(target_id, count=target["count"] + 1)
            cancel_kb = InlineKeyboardMarkup([[InlineKeyboardButton("🚫 الغاء إرسال الرسائل", callback_data="cancel")]])
            await msg.reply_text(
                "✅ تم إرسال رسالتك بسرية تامة!\n\n"
                "◽ يمكنك إرسال رسالة أخرى لنفس الشخص الآن، أو الضغط على الزر بالأسفل للإنهاء:",
                reply_markup=cancel_kb
            )
        except Exception as e:
            await msg.reply_text(f"❌ حدث خطأ أثناء الإرسال: {e}")
        return

    await msg.reply_text(WELCOME_TEXT, reply_markup=main_kb(uid))

async def setsub_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.effective_message.reply_text("📢 لتعيين قناة اشتراك إجباري اكتب:\n`/setsub @ChannelUsername`", parse_mode="Markdown")
        return
    ch = parse_channel(context.args[0])
    title = ch.replace("@", "")
    try:
        chat_obj = await context.bot.get_chat(ch)
        if chat_obj.title:
            title = chat_obj.title
    except:
        pass
    set_config("force_sub_channel", ch)
    set_config("force_sub_title", title)
    await update.effective_message.reply_text(f"✅ تم تعيين قناة الاشتراك الإجباري: {title} ({ch})")

async def delsub_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    set_config("force_sub_channel", "")
    set_config("force_sub_title", "")
    await update.effective_message.reply_text("✅ تم إلغاء قناة الاشتراك الإجباري.")

async def addadmin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or update.effective_user.id != ADMIN_ID:
        return
    if not context.args:
        await update.effective_message.reply_text("اكتب: /addadmin الايدي او الكود\nمثال: /addadmin 123456789")
        return
    arg = context.args[0].strip()
    target_uid = int(arg) if arg.isdigit() else (get_by_code(arg)["user_id"] if get_by_code(arg) else None)
    if not target_uid:
        await update.effective_message.reply_text("❌ المستخدم أو الكود غير موجود.")
        return
    cur.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (target_uid,))
    db.commit()
    await update.effective_message.reply_text(f"✅ تم إضافة المطور الثاني بنجاح!\n🆔 الايدي: {target_uid}")

async def deladmin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or update.effective_user.id != ADMIN_ID:
        return
    if not context.args:
        await update.effective_message.reply_text("اكتب: /deladmin الايدي او الكود")
        return
    arg = context.args[0].strip()
    target_uid = int(arg) if arg.isdigit() else (get_by_code(arg)["user_id"] if get_by_code(arg) else None)
    if not target_uid:
        await update.effective_message.reply_text("❌ المستخدم أو الكود غير موجود.")
        return
    cur.execute("DELETE FROM admins WHERE user_id=?", (target_uid,))
    db.commit()
    await update.effective_message.reply_text(f"✅ تم حذف المطور ({target_uid}) بنجاح.")

async def admins_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    cur.execute("SELECT user_id FROM admins")
    extra = [str(r[0]) for r in cur.fetchall()]
    txt = f"👑 المطور الأساسي: `{ADMIN_ID}`\n\n🛠️ المطورون الإضافيون:\n"
    txt += "\n".join([f"- `{x}`" for x in extra]) if extra else "لا يوجد مطورون إضافيون حالياً."
    await update.effective_message.reply_text(txt, parse_mode="Markdown")

async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user:
        return
    uid = update.effective_user.id
    if not is_admin(uid):
        return
    txt = await get_admin_text(uid)
    await update.effective_message.reply_text(txt, reply_markup=admin_panel_kb(uid))

async def adminstats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    txt = await get_admin_text(update.effective_user.id)
    await update.effective_message.reply_text(txt)

async def who_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    if not context.args:
        context.user_data["wait_who_code"] = True
        await update.effective_message.reply_text("🔍 أرسل الكود الآن للبحث عن صاحبه وإظهار يوزره:")
        return
    target = get_by_code(context.args[0])
    if not target:
        await update.effective_message.reply_text("❌ هذا الكود غير موجود.")
        return
    info_txt = await format_code_owner_info(target, context.bot)
    await update.effective_message.reply_text(info_txt)

async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.effective_message.reply_text("اكتب: /ban الكود")
        return
    target = get_by_code(context.args[0])
    if target:
        cur.execute("INSERT OR IGNORE INTO banned (user_id) VALUES (?)", (target["user_id"],))
        db.commit()
        await update.effective_message.reply_text(f"⛔ تم حظر {target['code']} ({target['user_id']}) من البوت.")
    else:
        await update.effective_message.reply_text("❌ الكود غير موجود.")

async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.effective_message.reply_text("اكتب: /unban الكود")
        return
    target = get_by_code(context.args[0])
    if target:
        cur.execute("DELETE FROM banned WHERE user_id=?", (target["user_id"],))
        db.commit()
        await update.effective_message.reply_text(f"✅ تم فك الحظر عن {target['code']}.")
    else:
        await update.effective_message.reply_text("❌ الكود غير موجود.")

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    text = " ".join(context.args)
    if not text:
        await update.effective_message.reply_text("اكتب: /broadcast رسالتك")
        return
    cur.execute("SELECT user_id FROM users")
    sent = 0
    for (uid,) in cur.fetchall():
        try:
            await context.bot.send_message(chat_id=uid, text=f"📢 إشعار من إدارة البوت:\n\n{text}")
            sent += 1
            await asyncio.sleep(0.04)
        except:
            pass
    await update.effective_message.reply_text(f"✅ تم إرسال الرسالة إلى {sent} مستخدم.")

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(MessageHandler(filters.ChatType.CHANNEL | filters.ChatType.GROUPS, handle_channel_deletion), group=0)

    app.add_handler(CommandHandler("start", start), group=1)
    app.add_handler(CommandHandler("cancel", cancel_cmd), group=1)
    app.add_handler(CommandHandler("mylink", mylink), group=1)
    app.add_handler(CommandHandler("mycode", mycode), group=1)
    app.add_handler(CommandHandler("bio", bio_cmd), group=1)
    app.add_handler(CommandHandler("settings", settings_cmd), group=1)
    app.add_handler(CommandHandler("help", help_cmd), group=1)
    app.add_handler(CommandHandler("stats", stats_cmd), group=1)
    app.add_handler(CommandHandler("admin", admin_cmd), group=1)
    app.add_handler(CommandHandler("adminstats", adminstats_cmd), group=1)
    app.add_handler(CommandHandler("who", who_cmd), group=1)
    app.add_handler(CommandHandler("search", who_cmd), group=1)
    app.add_handler(CommandHandler("ban", ban_cmd), group=1)
    app.add_handler(CommandHandler("unban", unban_cmd), group=1)
    app.add_handler(CommandHandler("broadcast", broadcast), group=1)
    app.add_handler(CommandHandler("addadmin", addadmin_cmd), group=1)
    app.add_handler(CommandHandler("deladmin", deladmin_cmd), group=1)
    app.add_handler(CommandHandler("admins", admins_cmd), group=1)
    app.add_handler(CommandHandler("setsub", setsub_cmd), group=1)
    app.add_handler(CommandHandler("delsub", delsub_cmd), group=1)
    app.add_handler(CallbackQueryHandler(callbacks), group=1)
    app.add_handler(MessageHandler(filters.ALL, handle), group=1)
    app.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
