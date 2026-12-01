import os
import html
import asyncio
import logging
import sqlite3
from datetime import datetime
from typing import Dict, Set, Optional
from fastapi import FastAPI, Request, Response
import uvicorn
import httpx

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ========== CONFIGURATION ==========
MASTER_BOT_TOKEN = os.getenv("BOT_TOKEN") # මේක ඔයාගේ ප්‍රධාන Bot එකේ Token එක
MASTER_ADMIN_ID = int(os.getenv("MASTER_ADMIN_ID", "8089143014")) # ඔයාගේ Telegram ID එක
RAILWAY_STATIC_URL = os.getenv("RAILWAY_STATIC_URL", "https://your-app.up.railway.app") # Railway URL එක

if not MASTER_BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is not set!")

# ========== DATABASE ==========
DB_PATH = "/data/bot_data.db" if os.path.isdir("/data") else "bot_data.db"

def get_db():
    return sqlite3.connect(DB_PATH)

def init_database():
    conn = get_db()
    c = conn.cursor()
    # Master Bot Database (ඔයාගේ bots track කරන්න)
    c.execute('''CREATE TABLE IF NOT EXISTS master_bots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER,
        bot_token TEXT UNIQUE,
        bot_username TEXT,
        created_date TEXT,
        is_active INTEGER DEFAULT 1
    )''')
    
    # අලුත් Clone Bots වල Database (එකින් එකට වෙන වෙනම)
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER, bot_owner_id INTEGER, username TEXT, first_name TEXT, 
        registered_date TEXT, last_active TEXT, message_count INTEGER DEFAULT 0,
        PRIMARY KEY (user_id, bot_owner_id)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS pending_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, bot_owner_id INTEGER, 
        message_text TEXT, created_date TEXT, is_sent INTEGER DEFAULT 0
    )''')
    
    conn.commit()
    conn.close()

# ========== GLOBAL BOT INSTANCES ==========
# හැම clone bot එකක්ම මේකේ තියෙනවා. Key = Token, Value = Application Instance
BOT_INSTANCES: Dict[str, Application] = {}

# ========== FASTAPI SETUP ==========
app = FastAPI()

@app.post("/webhook/{bot_token}")
async def receive_webhook(request: Request, bot_token: str):
    if bot_token not in BOT_INSTANCES:
        return Response(status_code=404)
    
    application = BOT_INSTANCES[bot_token]
    update_data = await request.json()
    update = Update.de_json(update_data, application.bot)
    
    await application.update_queue.put(update)
    return Response(status_code=200)

@app.get("/")
async def root():
    return {"status": "ok", "message": "Master Bot is running!"}

# ========== CLONE BOT LOGIC ==========
async def handle_new_bot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Master Bot එකට එන Token එක Validate කරලා Clone Bot එක start කරනවා"""
    bot_token = update.message.text.strip()
    owner_id = update.effective_user.id

    if not bot_token or ":" not in bot_token:
        await update.message.reply_text("❌ Invalid Bot Token. Please send the correct token from BotFather.")
        return

    await update.message.reply_text("⏳ Validating token and deploying your bot... Please wait.")

    try:
        # Token එක හරිද කියලා check කරනවා
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"https://api.telegram.org/bot{bot_token}/getMe")
            if resp.status_code != 200:
                await update.message.reply_text("❌ This token is invalid or already in use by another server.")
                return
            bot_username = resp.json()["result"]["username"]

        # Database එකේ save කරනවා
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO master_bots (owner_id, bot_token, bot_username, created_date) VALUES (?, ?, ?, ?)",
                  (owner_id, bot_token, bot_username, datetime.now().isoformat()))
        conn.commit()
        conn.close()

        # අලුත් Bot එක deploy කරනවා
        webhook_url = f"{RAILWAY_STATIC_URL}/webhook/{bot_token}"
        await start_new_clone_bot(bot_token, owner_id, webhook_url)

        await update.message.reply_text(
            f"✅ <b>Success!</b>\n\n"
            f"Your bot @{bot_username} is now live!\n"
            f"You are the Admin of this bot.\n\n"
            f"👉 Go to @{bot_username} and type /start",
            parse_mode="HTML"
        )

    except Exception as e:
        await update.message.reply_text(f"❌ Error: {str(e)}")
        logging.error(f"Clone error: {e}")

async def start_new_clone_bot(bot_token: str, owner_id: int, webhook_url: str):
    """Bot එකක් dynamically start කරන function එක"""
    if bot_token in BOT_INSTANCES:
        return

    application = Application.builder().token(bot_token).build()
    
    # අලුත් bot එකට handlers add කරනවා (මේකේ owner_id එක pass කරනවා)
    application.add_handler(CommandHandler("start", lambda u, c: clone_start(u, c, owner_id)))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & ~filters.User(owner_id), lambda u, c: clone_user_message(u, c, owner_id)))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.User(owner_id), lambda u, c: clone_admin_reply(u, c, owner_id)))

    # Webhook set කරනවා
    await application.bot.set_webhook(url=webhook_url)
    await application.initialize()
    await application.start()

    BOT_INSTANCES[bot_token] = application
    print(f"🚀 Clone Bot started: {bot_token} | Owner: {owner_id}")

# ========== CLONE BOT HANDLERS ==========
async def clone_start(update: Update, context: ContextTypes.DEFAULT_TYPE, owner_id: int):
    user = update.effective_user
    
    # අලුත් User ව register කරනවා
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO users (user_id, bot_owner_id, username, first_name, registered_date, last_active) VALUES (?, ?, ?, ?, ?, ?)",
              (user.id, owner_id, user.username or "N/A", user.first_name, datetime.now().isoformat(), datetime.now().isoformat()))
    conn.commit()
    conn.close()

    if user.id == owner_id:
        await update.message.reply_text("👑 Welcome Admin! You are now in control of this bot.")
        return

    await update.message.reply_text("👋 Welcome! Send your message and the admin will reply soon.")

async def clone_user_message(update: Update, context: ContextTypes.DEFAULT_TYPE, owner_id: int):
    user = update.effective_user
    message = update.message
    
    # Admin ට message එක forward කරනවා
    admin_msg = (
        f"📩 <b>New Message</b>\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>User:</b> {user.mention_html()}\n"
        f"🆔 <b>ID:</b> <code>{user.id}</code>\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"💬 {html.escape(message.text or 'Media')}\n"
        f"━━━━━━━━━━━━━━━━━\n"
        f"<i>Reply to respond</i>"
    )
    
    try:
        sent = await context.bot.send_message(chat_id=owner_id, text=admin_msg, parse_mode="HTML")
        context.bot_data[f"reply_{sent.message_id}"] = user.id
        await message.reply_text("✅ Your message has been sent to Admin.")
    except Exception:
        await message.reply_text("❌ Admin is currently unavailable.")

async def clone_admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE, owner_id: int):
    message = update.message
    if not message.reply_to_message:
        await message.reply_text("⚠️ Reply to a user's message to respond.")
        return

    user_id = context.bot_data.get(f"reply_{message.reply_to_message.message_id}")
    if not user_id:
        await message.reply_text("⚠️ Could not find User ID.")
        return

    try:
        await context.bot.send_message(chat_id=user_id, text=f"📢 <b>Admin:</b>\n{html.escape(message.text)}", parse_mode="HTML")
        await message.reply_text("✅ Reply sent!")
    except Exception as e:
        if "bot was blocked" in str(e):
            conn = get_db()
            c = conn.cursor()
            c.execute("INSERT INTO pending_messages (user_id, bot_owner_id, message_text, created_date) VALUES (?, ?, ?, ?)",
                      (user_id, owner_id, message.text, datetime.now().isoformat()))
            conn.commit(); conn.close()
            await message.reply_text("📨 User blocked the bot. Message saved.")
        else:
            await message.reply_text(f"❌ Error: {e}")

# ========== MASTER BOT HANDLERS ==========
async def master_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != MASTER_ADMIN_ID:
        await update.message.reply_text("⛔ Unauthorized.")
        return

    keyboard = [[InlineKeyboardButton("🤖 Create New Clone Bot", callback_data="create_clone")]]
    await update.message.reply_text(
        "👑 <b>Master Bot Control Panel</b>\n\n"
        "Welcome! Here you can manage your system.",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def master_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == "create_clone":
        await query.edit_message_text(
            "🔑 <b>Send me the Bot Token</b> from BotFather.\n\n"
            "Example: <code>123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ</code>",
            parse_mode="HTML"
        )
        context.user_data["awaiting_token"] = True

async def master_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("awaiting_token"):
        context.user_data["awaiting_token"] = False
        await handle_new_bot(update, context)

# ========== INITIALIZATION ==========
async def post_init(application: Application):
    await application.bot.set_my_commands([BotCommand("start", "Master Panel")])

async def start_master_bot():
    master_app = Application.builder().token(MASTER_BOT_TOKEN).build()
    master_app.add_handler(CommandHandler("start", master_start))
    master_app.add_handler(CallbackQueryHandler(master_callback))
    master_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, master_message))
    master_app.post_init = post_init

    # Master Bot එක Webhook එකෙන් run කරනවා
    webhook_url = f"{RAILWAY_STATIC_URL}/webhook/{MASTER_BOT_TOKEN}"
    await master_app.bot.set_webhook(url=webhook_url)
    await master_app.initialize()
    await master_app.start()
    
    BOT_INSTANCES[MASTER_BOT_TOKEN] = master_app
    print("👑 Master Bot is running!")

if __name__ == "__main__":
    init_database()
    
    # Master bot එක start කරනවා
    loop = asyncio.get_event_loop()
    loop.run_until_complete(start_master_bot())
    
    # FastAPI server එක run කරනවා (Railway PORT එකට)
    port = int(os.getenv("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
