import asyncio
import logging
import sqlite3
import re
from datetime import datetime, timedelta
from typing import Dict, Set, Optional
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import (
    Application, 
    CommandHandler, 
    MessageHandler, 
    CallbackQueryHandler,
    ContextTypes, 
    filters
)

# ========== CONFIGURATION ==========
BOT_TOKEN = "8903418128:AAH5liofD-c0qoGwhsvMQGWzwILcx16u4xc"  # CHANGE THIS!
ADMIN_IDS = [8089143014, 6988392496]

# ========== LOGGING ==========
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ========== DATABASE SETUP ==========
def init_database():
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        first_name TEXT,
        last_name TEXT,
        registered_date TEXT,
        last_active TEXT,
        message_count INTEGER DEFAULT 0,
        is_banned INTEGER DEFAULT 0,
        is_blocked INTEGER DEFAULT 0,
        block_count INTEGER DEFAULT 0,
        last_block_date TEXT,
        language TEXT DEFAULT 'si'
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS tickets (
        ticket_id TEXT PRIMARY KEY,
        user_id INTEGER,
        username TEXT,
        status TEXT,
        created_date TEXT,
        closed_date TEXT,
        messages INTEGER DEFAULT 0
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        rating INTEGER,
        comment TEXT,
        date TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS block_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        username TEXT,
        block_date TEXT,
        unblock_date TEXT,
        duration_seconds INTEGER
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS pending_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        message_text TEXT,
        created_date TEXT,
        is_sent INTEGER DEFAULT 0
    )''')
    
    conn.commit()
    conn.close()

# ========== DATABASE FUNCTIONS ==========
def register_user(user_id: int, username: str, first_name: str, last_name: str = ""):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('''INSERT OR REPLACE INTO users 
                 (user_id, username, first_name, last_name, registered_date, last_active)
                 VALUES (?, ?, ?, ?, ?, ?)''',
              (user_id, username or "N/A", first_name or "Unknown", 
               last_name or "", datetime.now().isoformat(), datetime.now().isoformat()))
    conn.commit()
    conn.close()

def update_user_active(user_id: int):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("UPDATE users SET last_active = ?, message_count = message_count + 1 WHERE user_id = ?",
              (datetime.now().isoformat(), user_id))
    conn.commit()
    conn.close()

def log_block(user_id: int, username: str):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("UPDATE users SET is_blocked = 1, block_count = block_count + 1, last_block_date = ? WHERE user_id = ?",
              (datetime.now().isoformat(), user_id))
    c.execute('''INSERT INTO block_history (user_id, username, block_date)
                 VALUES (?, ?, ?)''',
              (user_id, username or "N/A", datetime.now().isoformat()))
    conn.commit()
    conn.close()

def log_unblock(user_id: int):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("UPDATE users SET is_blocked = 0 WHERE user_id = ?", (user_id,))
    c.execute('''UPDATE block_history 
                 SET unblock_date = ?, duration_seconds = 
                 (SELECT strftime('%s', 'now') - strftime('%s', block_date) 
                  FROM block_history WHERE user_id = ? AND unblock_date IS NULL ORDER BY id DESC LIMIT 1)
                 WHERE user_id = ? AND unblock_date IS NULL''',
              (datetime.now().isoformat(), user_id, user_id))
    conn.commit()
    conn.close()

def get_block_stats():
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users WHERE is_blocked = 1")
    currently_blocked = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM block_history")
    total_blocks = c.fetchone()[0]
    c.execute("SELECT username, block_count FROM users ORDER BY block_count DESC LIMIT 5")
    top_blockers = c.fetchall()
    conn.close()
    return currently_blocked, total_blocks, top_blockers

def save_pending_message(user_id: int, message_text: str):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute('''INSERT INTO pending_messages (user_id, message_text, created_date)
                 VALUES (?, ?, ?)''',
              (user_id, message_text, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_pending_messages(user_id: int):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT id, message_text, created_date FROM pending_messages WHERE user_id = ? AND is_sent = 0 ORDER BY created_date ASC", (user_id,))
    messages = c.fetchall()
    conn.close()
    return messages

def mark_message_sent(message_id: int):
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("UPDATE pending_messages SET is_sent = 1 WHERE id = ?", (message_id,))
    conn.commit()
    conn.close()

# ========== BLACKLIST ==========
BLACKLIST_WORDS = ['spam', 'scam', 'porn', 'drugs', 'hack', 'crack', 'kill', 'suicide']
BANNED_USERS: Set[int] = set()

# ========== FAQ SYSTEM ==========
FAQ = {
    "help": "🆘 *How to get help*\nSend your query and our team will assist you.",
    "timing": "⏰ *Working Hours*\nMonday - Friday: 9:00 AM - 6:00 PM",
    "payment": "💳 *Payment Methods*\nBank transfers & mobile payments.",
    "contact": "📞 *Contact Us*\nEmail: support@example.com",
}

# ========== TICKETS ==========
tickets: Dict[str, dict] = {}

# ========== SCHEDULER ==========
scheduler = AsyncIOScheduler()

# ========== WELCOME MESSAGE ==========
WELCOME_TEXT = """
🌟 *සාදරයෙන් පිළිගනිමු!* 🌟

මම *Super Support Bot* එකයි. ඔබට ඇති ඕනෑම ගැටළුවක් පහතින් ටයිප් කර යවන්න.

📌 *අපගේ කණ්ඩායම* ඔබට ඉක්මනින් පිළිතුරු ලබා දෙනු ඇත.
"""

# ========== ADMIN MENU ==========
ADMIN_MENU_TEXT = """
👑 *Admin Control Panel*

📊 *Statistics & Management*
━━━━━━━━━━━━━━━━━
👥 Total Users: {}
🟢 Active Today: {}
🚫 Currently Blocked: {}
📝 Total Blocks: {}
━━━━━━━━━━━━━━━━━

🔧 *Quick Actions:*
• Reply to user messages
• Send broadcasts
• Manage bans
• View statistics
• Export user data

💡 *Tip:* Use the buttons below for quick actions!
"""

# ========== COMMAND HANDLERS ==========

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    user_id = user.id
    
    if user_id in ADMIN_IDS:
        await admin_panel(update, context)
        return
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT is_blocked, block_count, last_block_date FROM users WHERE user_id = ?", (user_id,))
    result = c.fetchone()
    conn.close()
    
    was_blocked = False
    block_count = 0
    last_block = None
    
    if result:
        was_blocked = result[0] == 1
        block_count = result[1] or 0
        last_block = result[2]
    
    register_user(user_id, user.username, user.first_name, user.last_name)
    
    pending_msgs = []
    
    if was_blocked:
        log_unblock(user_id)
        
        block_duration = "Unknown"
        if last_block:
            try:
                block_time = datetime.fromisoformat(last_block)
                duration = datetime.now() - block_time
                hours = duration.total_seconds() / 3600
                block_duration = f"{hours:.1f} hours" if hours < 24 else f"{hours/24:.1f} days"
            except:
                pass
        
        admin_notification = (
            f"🔄 *USER UNBLOCKED BOT* 🔄\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"👤 *User:* {user.mention_html()}\n"
            f"🆔 *ID:* `{user_id}`\n"
            f"📛 *Username:* @{user.username if user.username else 'N/A'}\n"
            f"🔢 *Block Count:* #{block_count + 1}\n"
            f"⏱️ *Block Duration:* {block_duration}\n"
            f"📅 *Unblocked At:* {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"⚠️ _This user has blocked the bot {block_count + 1} times._"
        )
        
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=admin_notification,
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.error(f"Could not notify admin {admin_id}: {e}")
        
        pending_msgs = get_pending_messages(user_id)
        if pending_msgs:
            for msg_id, msg_text, created_date in pending_msgs:
                try:
                    await context.bot.send_message(
                        chat_id=user_id,
                        text=f"📨 *Pending Message from Admin*\n━━━━━━━━━━━━━━━━━\n{msg_text}\n━━━━━━━━━━━━━━━━━\n📅 {created_date}",
                        parse_mode="Markdown"
                    )
                    mark_message_sent(msg_id)
                except:
                    pass
    
    welcome_msg = f"👋 හලෝ {user.mention_html()},\n\n{WELCOME_TEXT}"
    
    keyboard = [
        [InlineKeyboardButton("❓ FAQ", callback_data="faq")],
        [InlineKeyboardButton("📊 Feedback", callback_data="feedback")],
        [InlineKeyboardButton("📞 Contact Support", callback_data="contact")],
        [InlineKeyboardButton("ℹ️ About", callback_data="about")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_html(welcome_msg, reply_markup=reply_markup)
    
    if was_blocked and pending_msgs:
        await update.message.reply_text(
            f"📨 _ඔබ සඳහා {len(pending_msgs)} pending messages ඇත._",
            parse_mode="Markdown"
        )

# ========== ADMIN PANEL ==========
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show admin panel with all options"""
    user = update.effective_user
    query = update.callback_query
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users")
    total_users = c.fetchone()[0]
    today = datetime.now().strftime('%Y-%m-%d')
    c.execute("SELECT COUNT(*) FROM users WHERE last_active LIKE ?", (f'{today}%',))
    active_today = c.fetchone()[0]
    conn.close()
    
    currently_blocked, total_blocks, _ = get_block_stats()
    
    text = ADMIN_MENU_TEXT.format(total_users, active_today, currently_blocked, total_blocks)
    
    keyboard = [
        [
            InlineKeyboardButton("📊 Stats", callback_data="admin_stats"),
            InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast")
        ],
        [
            InlineKeyboardButton("🚫 Ban User", callback_data="admin_ban"),
            InlineKeyboardButton("✅ Unban User", callback_data="admin_unban")
        ],
        [
            InlineKeyboardButton("📤 Export Users", callback_data="admin_export"),
            InlineKeyboardButton("📨 Pending Messages", callback_data="admin_pending")
        ],
        [
            InlineKeyboardButton("🔍 User Search", callback_data="admin_search"),
            InlineKeyboardButton("📋 Block History", callback_data="admin_block_history")
        ],
        [
            InlineKeyboardButton("🔄 Refresh", callback_data="admin_refresh"),
            InlineKeyboardButton("❌ Close", callback_data="admin_close")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    if query:
        await query.edit_message_text(text, parse_mode="Markdown", reply_markup=reply_markup)
    else:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=reply_markup)

# ========== ADMIN CALLBACK HANDLERS ==========
async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle admin panel button clicks"""
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    if user.id not in ADMIN_IDS:
        await query.edit_message_text("⛔ ඔබට අවසර නැත.")
        return
    
    data = query.data
    
    if data == "admin_stats":
        await admin_stats(update, context)
    
    elif data == "admin_broadcast":
        await query.edit_message_text(
            "📢 *Broadcast Message*\n\n"
            "Send a broadcast message to all users.\n\n"
            "Usage: `/broadcast Your message here`\n\n"
            "Example: `/broadcast Hello everyone!`",
            parse_mode="Markdown"
        )
    
    elif data == "admin_ban":
        await query.edit_message_text(
            "🚫 *Ban User*\n\n"
            "Ban a user from using the bot.\n\n"
            "Usage: `/ban user_id`\n\n"
            "Example: `/ban 123456789`\n\n"
            "💡 *Tip:* Get user ID from their messages.",
            parse_mode="Markdown"
        )
    
    elif data == "admin_unban":
        await query.edit_message_text(
            "✅ *Unban User*\n\n"
            "Unban a previously banned user.\n\n"
            "Usage: `/unban user_id`\n\n"
            "Example: `/unban 123456789`",
            parse_mode="Markdown"
        )
    
    elif data == "admin_export":
        await export_users(update, context)
    
    elif data == "admin_pending":
        await view_pending_messages(update, context)
    
    elif data == "admin_search":
        await query.edit_message_text(
            "🔍 *Search User*\n\n"
            "Search for a user by ID or username.\n\n"
            "Usage: `/search user_id_or_username`\n\n"
            "Example: `/search 123456789`\n"
            "Or: `/search @username`",
            parse_mode="Markdown"
        )
    
    elif data == "admin_block_history":
        await block_history(update, context)
    
    elif data == "admin_refresh":
        await admin_panel(update, context)
    
    elif data == "admin_close":
        await query.edit_message_text("✅ Admin panel closed.")

# ========== ADMIN FUNCTIONS ==========
async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show detailed statistics"""
    query = update.callback_query
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    
    c.execute("SELECT COUNT(*) FROM users")
    total = c.fetchone()[0]
    
    today = datetime.now().strftime('%Y-%m-%d')
    c.execute("SELECT COUNT(*) FROM users WHERE last_active LIKE ?", (f'{today}%',))
    active = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1")
    banned = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM users WHERE is_blocked = 1")
    blocked = c.fetchone()[0]
    
    c.execute("SELECT SUM(message_count) FROM users")
    total_messages = c.fetchone()[0] or 0
    
    c.execute("SELECT COUNT(*) FROM feedback")
    feedback_count = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM tickets WHERE status = 'open'")
    open_tickets = c.fetchone()[0]
    
    conn.close()
    
    stats_text = (
        f"📊 *Detailed Statistics*\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"👥 Total Users: {total}\n"
        f"🟢 Active Today: {active}\n"
        f"🚫 Banned Users: {banned}\n"
        f"🔒 Blocked Users: {blocked}\n"
        f"💬 Total Messages: {total_messages}\n"
        f"📊 Feedback Count: {feedback_count}\n"
        f"🎫 Open Tickets: {open_tickets}\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"📅 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="admin_refresh")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(stats_text, parse_mode="Markdown", reply_markup=reply_markup)

# ========== STATS COMMAND ==========
async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show statistics - Command for admins"""
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ ඔබට අවසර නැත.")
        return
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    
    c.execute("SELECT COUNT(*) FROM users")
    total = c.fetchone()[0]
    
    today = datetime.now().strftime('%Y-%m-%d')
    c.execute("SELECT COUNT(*) FROM users WHERE last_active LIKE ?", (f'{today}%',))
    active = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1")
    banned = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM users WHERE is_blocked = 1")
    blocked = c.fetchone()[0]
    
    c.execute("SELECT SUM(message_count) FROM users")
    total_messages = c.fetchone()[0] or 0
    
    conn.close()
    
    stats_text = (
        f"📊 *Bot Statistics*\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"👥 Total Users: {total}\n"
        f"🟢 Active Today: {active}\n"
        f"🚫 Banned Users: {banned}\n"
        f"🔒 Blocked Users: {blocked}\n"
        f"💬 Total Messages: {total_messages}\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"📅 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )
    
    await update.message.reply_text(stats_text, parse_mode="Markdown")

async def export_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Export all users data"""
    query = update.callback_query
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT user_id, username, first_name, last_name, registered_date, message_count, is_banned FROM users")
    users = c.fetchall()
    conn.close()
    
    if not users:
        await query.edit_message_text("📭 No users found.")
        return
    
    csv_content = "User ID,Username,First Name,Last Name,Registered Date,Message Count,Is Banned\n"
    for user in users:
        csv_content += f"{user[0]},{user[1]},{user[2]},{user[3]},{user[4]},{user[5]},{user[6]}\n"
    
    filename = f"users_export_{datetime.now().strftime('%Y%m%d')}.csv"
    with open(filename, 'w') as f:
        f.write(csv_content)
    
    await context.bot.send_document(
        chat_id=update.effective_user.id,
        document=open(filename, 'rb'),
        filename=filename,
        caption=f"📊 User Data Export\n📅 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )
    
    await query.edit_message_text("✅ User data exported successfully!")

async def view_pending_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View pending messages for blocked users"""
    query = update.callback_query
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM pending_messages WHERE is_sent = 0")
    count = c.fetchone()[0]
    conn.close()
    
    if count == 0:
        await query.edit_message_text("📭 No pending messages.")
        return
    
    await query.edit_message_text(
        f"📨 *Pending Messages*\n\n"
        f"There are {count} pending messages for users who blocked the bot.\n\n"
        f"These will be sent when users unblock the bot.",
        parse_mode="Markdown"
    )

async def block_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """View block history"""
    query = update.callback_query
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT username, block_date, unblock_date, duration_seconds FROM block_history ORDER BY id DESC LIMIT 10")
    history = c.fetchall()
    conn.close()
    
    if not history:
        await query.edit_message_text("📭 No block history found.")
        return
    
    text = "📋 *Recent Block History*\n━━━━━━━━━━━━━━━━━\n"
    for username, block_date, unblock_date, duration in history:
        status = "🔴 Blocked" if not unblock_date else "🟢 Unblocked"
        duration_str = f"{duration//3600}h {(duration%3600)//60}m" if duration else "N/A"
        text += f"• @{username}: {status}\n  ⏱️ {duration_str}\n  📅 {block_date[:10]}\n\n"
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="admin_refresh")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=reply_markup)

# ========== USER MESSAGE HANDLER ==========
async def handle_user_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.message
    
    if user.id in ADMIN_IDS:
        return
    
    if user.id in BANNED_USERS:
        await message.reply_text("⛔ ඔබව මෙම බෝට් එකෙන් තහනම් කර ඇත.")
        return
    
    update_user_active(user.id)
    
    if message.text:
        message_text = message.text.lower()
        for word in BLACKLIST_WORDS:
            if word in message_text:
                await message.delete()
                await message.reply_text(f"⛔ Your message contains inappropriate content: *{word}*")
                for admin_id in ADMIN_IDS:
                    try:
                        await context.bot.send_message(
                            chat_id=admin_id,
                            text=f"⚠️ *Violation Alert*\nUser: {user.mention_html()}\nWord: `{word}`"
                        )
                    except:
                        pass
                return
    
    if message.text:
        for keyword, reply in FAQ.items():
            if keyword in message.text.lower():
                await message.reply_text(reply, parse_mode="Markdown")
                return
    
    username = f"@{user.username}" if user.username else "No username"
    user_mention = user.mention_html()
    user_id = user.id
    
    admin_msg = (
        f"📩 *New Message*\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"👤 *User:* {user_mention}\n"
        f"🆔 *ID:* `{user_id}`\n"
        f"📛 *Username:* {username}\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"💬 {message.text or 'Media message'}\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"_Reply to respond_"
    )
    
    for admin_id in ADMIN_IDS:
        try:
            sent_msg = await context.bot.send_message(
                chat_id=admin_id,
                text=admin_msg,
                parse_mode="Markdown"
            )
            context.user_data[f"reply_map_{sent_msg.message_id}"] = user_id
            
            if message.photo:
                await context.bot.send_photo(
                    chat_id=admin_id,
                    photo=message.photo[-1].file_id,
                    caption=f"📎 Photo from {user_mention}"
                )
            elif message.document:
                await context.bot.send_document(
                    chat_id=admin_id,
                    document=message.document.file_id,
                    caption=f"📎 Document from {user_mention}"
                )
            elif message.voice:
                await context.bot.send_voice(
                    chat_id=admin_id,
                    voice=message.voice.file_id,
                    caption=f"🎤 Voice from {user_mention}"
                )
            elif message.video:
                await context.bot.send_video(
                    chat_id=admin_id,
                    video=message.video.file_id,
                    caption=f"🎬 Video from {user_mention}"
                )
                
        except Exception as e:
            logger.error(f"Could not send to admin {admin_id}: {e}")
    
    await update.message.reply_text(
        "✅ ඔබගේ පණිවිඩය අපගේ කණ්ඩායම වෙත යවන ලදී.\n"
        "අපි ඉක්මනින් පිළිතුරු ලබා දෙන්නෙමු! 🙏"
    )

# ========== ADMIN REPLY HANDLER ==========
async def handle_admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.message
    
    if user.id not in ADMIN_IDS:
        return
    
    if not message.reply_to_message:
        await message.reply_text("⚠️ User message එකට *Reply* කරන්න.", parse_mode="Markdown")
        return
    
    replied_msg = message.reply_to_message
    user_id = None
    
    reply_map_key = f"reply_map_{replied_msg.message_id}"
    user_id = context.user_data.get(reply_map_key)
    
    if not user_id:
        patterns = [
            r"🆔 \*ID:\* `(\d+)`",
            r"🆔 \*ID:\* (\d+)",
            r"ID: `(\d+)`",
            r"ID: (\d+)",
            r"User ID: (\d+)",
        ]
        
        for pattern in patterns:
            match = re.search(pattern, replied_msg.text or "")
            if match:
                user_id = int(match.group(1))
                break
    
    if not user_id and replied_msg.forward_from:
        user_id = replied_msg.forward_from.id
    
    if not user_id and replied_msg.reply_to_message:
        original = replied_msg.reply_to_message
        if original.from_user and original.from_user.id not in ADMIN_IDS:
            user_id = original.from_user.id
    
    if not user_id:
        user_id_match = re.search(r"(\d{8,15})", replied_msg.text or "")
        if user_id_match:
            user_id = int(user_id_match.group(1))
    
    if not user_id:
        await message.reply_text(
            "⚠️ *Error:* User ID එක හොයාගන්න බැරි වුණා.\n\n"
            "💡 *Try:* Use `/reply user_id message`",
            parse_mode="Markdown"
        )
        return
    
    try:
        reply_text = (
            f"📢 *Reply from Admin*\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"{message.text or 'Media reply'}\n"
            f"━━━━━━━━━━━━━━━━━\n"
            f"👤 _Admin: {user.mention_html()}_"
        )
        
        try:
            await context.bot.send_message(
                chat_id=user_id,
                text=reply_text,
                parse_mode="HTML"
            )
            await message.reply_text(f"✅ Reply sent to user `{user_id}`")
        except Exception as e:
            if "bot was blocked" in str(e):
                save_pending_message(user_id, message.text or "Media message")
                await message.reply_text(
                    f"📨 *Message Saved*\n"
                    f"User `{user_id}` has blocked the bot.\n"
                    f"Message will be sent when user unblocks.",
                    parse_mode="Markdown"
                )
            else:
                raise
        
        context.user_data.pop(reply_map_key, None)
        
    except Exception as e:
        await message.reply_text(f"❌ Error: {str(e)}")
        logger.error(f"Error sending reply to {user_id}: {e}")

# ========== HANDLE ADMIN MEDIA ==========
async def handle_admin_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.message
    
    if user.id not in ADMIN_IDS:
        return
    
    if not message.reply_to_message:
        await message.reply_text("⚠️ User message එකට *Reply* කරන්න.")
        return
    
    match = re.search(r"🆔 \*ID:\* `(\d+)`", message.reply_to_message.text or "")
    if not match:
        await message.reply_text("⚠️ මෙය user message එකක් නොවේ.")
        return
    
    user_id = int(match.group(1))
    
    try:
        caption = f"📢 *Reply from Admin*\n{message.caption or ''}"
        
        if message.photo:
            await context.bot.send_photo(
                chat_id=user_id,
                photo=message.photo[-1].file_id,
                caption=caption,
                parse_mode="Markdown"
            )
        elif message.document:
            await context.bot.send_document(
                chat_id=user_id,
                document=message.document.file_id,
                caption=caption,
                parse_mode="Markdown"
            )
        elif message.voice:
            await context.bot.send_voice(
                chat_id=user_id,
                voice=message.voice.file_id,
                caption=caption,
                parse_mode="Markdown"
            )
        elif message.video:
            await context.bot.send_video(
                chat_id=user_id,
                video=message.video.file_id,
                caption=caption,
                parse_mode="Markdown"
            )
        else:
            await message.reply_text("⚠️ Unsupported media")
            return
        
        await message.reply_text(f"✅ Media reply sent to user `{user_id}`")
        
    except Exception as e:
        await message.reply_text(f"❌ Error: {str(e)}")

# ========== MANUAL REPLY COMMAND ==========
async def reply_to_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ ඔබට අවසර නැත.")
        return
    
    if not context.args or len(context.args) < 2:
        await update.message.reply_text(
            "📝 *Manual Reply*\n\n"
            "Usage: `/reply user_id message`\n\n"
            "Example: `/reply 123456789 Hello!`",
            parse_mode="Markdown"
        )
        return
    
    try:
        user_id = int(context.args[0])
        reply_text = ' '.join(context.args[1:])
        
        try:
            await context.bot.send_message(
                chat_id=user_id,
                text=f"📢 *Reply from Admin*\n━━━━━━━━━━━━━━━━━\n{reply_text}\n━━━━━━━━━━━━━━━━━\n👤 _Admin: {user.mention_html()}_",
                parse_mode="HTML"
            )
            await update.message.reply_text(f"✅ Reply sent to user `{user_id}`")
        except Exception as e:
            if "bot was blocked" in str(e):
                save_pending_message(user_id, reply_text)
                await update.message.reply_text(
                    f"📨 *Message Saved*\n"
                    f"User `{user_id}` blocked the bot.\n"
                    f"Message will be sent when user unblocks.",
                    parse_mode="Markdown"
                )
            else:
                raise
        
    except ValueError:
        await update.message.reply_text("❌ Invalid user ID.")
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {str(e)}")

# ========== BAN/UNBAN COMMANDS ==========
async def ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        return
    
    try:
        target_id = int(context.args[0])
        BANNED_USERS.add(target_id)
        
        conn = sqlite3.connect('bot_data.db')
        c = conn.cursor()
        c.execute("UPDATE users SET is_banned = 1 WHERE user_id = ?", (target_id,))
        conn.commit()
        conn.close()
        
        await update.message.reply_text(f"✅ User `{target_id}` banned!")
        
        try:
            await context.bot.send_message(
                chat_id=target_id,
                text="⛔ ඔබව මෙම බෝට් එකෙන් තහනම් කර ඇත."
            )
        except:
            pass
        
    except:
        await update.message.reply_text("Usage: `/ban user_id`", parse_mode="Markdown")

async def unban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        return
    
    try:
        target_id = int(context.args[0])
        BANNED_USERS.discard(target_id)
        
        conn = sqlite3.connect('bot_data.db')
        c = conn.cursor()
        c.execute("UPDATE users SET is_banned = 0 WHERE user_id = ?", (target_id,))
        conn.commit()
        conn.close()
        
        await update.message.reply_text(f"✅ User `{target_id}` unbanned!")
        
    except:
        await update.message.reply_text("Usage: `/unban user_id`", parse_mode="Markdown")

# ========== BROADCAST COMMAND ==========
async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ ඔබට අවසර නැත.")
        return
    
    text = update.message.text.replace('/broadcast', '').strip()
    
    if not text:
        await update.message.reply_text("Usage: `/broadcast Your message`", parse_mode="Markdown")
        return
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    c.execute("SELECT user_id FROM users WHERE is_banned = 0 AND is_blocked = 0")
    users = c.fetchall()
    conn.close()
    
    success = 0
    fail = 0
    
    progress_msg = await update.message.reply_text("📤 Sending broadcast...")
    
    for user_id in users:
        try:
            await context.bot.send_message(
                chat_id=user_id[0],
                text=f"📢 *Announcement*\n\n{text}",
                parse_mode="Markdown"
            )
            success += 1
            await asyncio.sleep(0.05)
        except:
            fail += 1
    
    await progress_msg.edit_text(f"✅ Sent: {success}\n❌ Failed: {fail}\n📅 {datetime.now().strftime('%Y-%m-%d %H:%M')}")

# ========== SEARCH USER COMMAND ==========
async def search_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        return
    
    if not context.args:
        await update.message.reply_text("Usage: `/search user_id_or_username`", parse_mode="Markdown")
        return
    
    search_term = context.args[0]
    
    conn = sqlite3.connect('bot_data.db')
    c = conn.cursor()
    
    if search_term.startswith('@'):
        username = search_term[1:]
        c.execute("SELECT user_id, username, first_name, last_name, registered_date, is_banned FROM users WHERE username LIKE ?", (f'%{username}%',))
    else:
        try:
            user_id = int(search_term)
            c.execute("SELECT user_id, username, first_name, last_name, registered_date, is_banned FROM users WHERE user_id = ?", (user_id,))
        except:
            await update.message.reply_text("❌ Invalid search term.")
            conn.close()
            return
    
    results = c.fetchall()
    conn.close()
    
    if not results:
        await update.message.reply_text("❌ No users found.")
        return
    
    text = f"🔍 *Search Results*\n━━━━━━━━━━━━━━━━━\n"
    for result in results[:10]:
        text += f"🆔 `{result[0]}` - @{result[1]} ({result[2]})\n"
    
    await update.message.reply_text(text, parse_mode="Markdown")

# ========== ERROR HANDLER ==========
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Error: {context.error}")
    
    if "Forbidden: bot was blocked" in str(context.error):
        if update and update.effective_user:
            user = update.effective_user
            log_block(user.id, user.username)
            
            for admin_id in ADMIN_IDS:
                try:
                    await context.bot.send_message(
                        chat_id=admin_id,
                        text=f"🚫 *USER BLOCKED BOT*\n"
                             f"👤 {user.mention_html()}\n"
                             f"🆔 `{user.id}`\n"
                             f"📅 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                        parse_mode="HTML"
                    )
                except:
                    pass

# ========== CALLBACK HANDLERS ==========
async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    data = query.data
    user = query.from_user
    
    if data.startswith("admin_"):
        await admin_callback(update, context)
        return
    
    if data == "faq":
        faq_text = "❓ *FAQ*\n\n"
        for q, a in FAQ.items():
            faq_text += f"• *{q.upper()}*: {a}\n\n"
        await query.edit_message_text(faq_text, parse_mode="Markdown")
    
    elif data == "feedback":
        keyboard = [
            [InlineKeyboardButton("⭐ 1", callback_data="fb_1")],
            [InlineKeyboardButton("⭐⭐ 2", callback_data="fb_2")],
            [InlineKeyboardButton("⭐⭐⭐ 3", callback_data="fb_3")],
            [InlineKeyboardButton("⭐⭐⭐⭐ 4", callback_data="fb_4")],
            [InlineKeyboardButton("⭐⭐⭐⭐⭐ 5", callback_data="fb_5")],
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text(
            "📊 *Rate Our Service*\n\nHow was your experience?",
            parse_mode="Markdown",
            reply_markup=reply_markup
        )
    
    elif data.startswith("fb_"):
        rating = int(data.split('_')[1])
        stars = '⭐' * rating
        
        conn = sqlite3.connect('bot_data.db')
        c = conn.cursor()
        c.execute("INSERT INTO feedback (user_id, rating, date) VALUES (?, ?, ?)",
                  (user.id, rating, datetime.now().isoformat()))
        conn.commit()
        conn.close()
        
        await query.edit_message_text(
            f"✅ *Thank You!*\n\nYou rated us: {stars}\nWe appreciate your feedback! 🙏",
            parse_mode="Markdown"
        )
    
    elif data == "contact":
        await query.edit_message_text(
            "📞 *Contact Support*\n\n"
            "To contact our support team:\n"
            "• Send a message to this bot\n"
            "• Our team will respond within 24 hours\n\n"
            "📧 Email: support@example.com\n"
            "📱 Phone: +94 70 000 0000",
            parse_mode="Markdown"
        )
    
    elif data == "about":
        await query.edit_message_text(
            "🤖 *Super Support Bot v3.0*\n"
            "━━━━━━━━━━━━━━━━━\n"
            "✨ Features:\n"
            "• 24/7 Support\n"
            "• Ticket System\n"
            "• FAQ Auto-reply\n"
            "• Block Detection\n"
            "• Analytics\n"
            "• Pending Messages\n"
            "• Admin Panel\n"
            "━━━━━━━━━━━━━━━━━\n"
            "📅 2024",
            parse_mode="Markdown"
        )

# ========== SET BOT COMMANDS ==========
async def set_bot_commands(application: Application):
    commands = [
        BotCommand("start", "Start the bot"),
        BotCommand("faq", "View FAQ"),
        BotCommand("feedback", "Give feedback"),
        BotCommand("help", "Get help"),
    ]
    await application.bot.set_my_commands(commands)

# ========== MAIN ==========
def main():
    init_database()
    
    global application
    
    # ✅ FIXED: Add timeout and connection settings
    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(60.0)     # 60 seconds connection timeout
        .read_timeout(60.0)        # 60 seconds read timeout
        .write_timeout(60.0)       # 60 seconds write timeout
        .pool_timeout(60.0)        # 60 seconds pool timeout
        .build()
    )
    
    application.post_init = set_bot_commands
    
    # Commands
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("stats", stats))
    application.add_handler(CommandHandler("broadcast", broadcast))
    application.add_handler(CommandHandler("ban", ban_user))
    application.add_handler(CommandHandler("unban", unban_user))
    application.add_handler(CommandHandler("reply", reply_to_user))
    application.add_handler(CommandHandler("search", search_user))
    
    # Message handlers
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & ~filters.User(ADMIN_IDS),
            handle_user_message
        )
    )
    
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.User(ADMIN_IDS),
            handle_admin_reply
        )
    )
    
    application.add_handler(
        MessageHandler(
            filters.ATTACHMENT & filters.User(ADMIN_IDS),
            handle_admin_media
        )
    )
    
    application.add_handler(CallbackQueryHandler(button_callback))
    application.add_error_handler(error_handler)
    
    print("🤖 Super Support Bot v3.0 is running!")
    print(f"👥 Admins: {ADMIN_IDS}")
    print("📊 All features loaded successfully!")
    print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    print("✨ Features:")
    print("• Admin Panel")
    print("• Pending Messages")
    print("• User Search")
    print("• Export Users")
    print("• Block History")
    print("• Stats Command")
    print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    
    # ✅ FIXED: Add retry logic with error handling
    retry_count = 0
    max_retries = 3
    
    while retry_count < max_retries:
        try:
            print(f"🔄 Attempt {retry_count + 1}/{max_retries}...")
            application.run_polling(
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=True,
                timeout=60.0
            )
            break
        except Exception as e:
            retry_count += 1
            print(f"❌ Error: {e}")
            if retry_count < max_retries:
                print(f"⏳ Retrying in 5 seconds... (Attempt {retry_count + 1}/{max_retries})")
                import time
                time.sleep(5)
            else:
                print("❌ Max retries reached. Please check:")
                print("1. Internet connection")
                print("2. VPN/Proxy settings")
                print("3. Telegram API status")
                print("4. Bot token validity")

if __name__ == "__main__":
    main()
