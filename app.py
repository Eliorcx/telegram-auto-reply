
import os
import re
import asyncio
import sqlite3
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters
)
from telethon import TelegramClient, events, utils
from telethon.sessions import StringSession

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
SESSION_STRING = os.environ["SESSION_STRING"]
OWNER_ID = int(os.environ["OWNER_ID"])

db = sqlite3.connect("autoreply.db", check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY, title TEXT)")
db.execute("""CREATE TABLE IF NOT EXISTS rules(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER, keyword TEXT, reply TEXT
)""")
db.commit()

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

states = {}
away_mode = False
processed = set()

menu = ReplyKeyboardMarkup([
    ["Connect Chat", "Create Rule"],
    ["Connected Chats", "Manage Rules"],
    ["Away", "Available"]
], resize_keyboard=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    await update.message.reply_text(
        "AUTO REPLY MANAGER\nChoose an option:",
        reply_markup=menu
    )


async def control(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global away_mode

    if update.effective_user.id != OWNER_ID:
        return

    text = update.message.text.strip()
    state = states.get(OWNER_ID)

    if text == "Connect Chat":
        states[OWNER_ID] = "connect"
        await update.message.reply_text("Send the group or channel link.")
        return

    if text == "Create Rule":
        rows = db.execute("SELECT id,title FROM chats").fetchall()
        if not rows:
            await update.message.reply_text("Connect a chat first.")
            return
        states[OWNER_ID] = ("choose", rows)
        await update.message.reply_text(
            "\n".join(f"{i+1}. {r[1]}" for i, r in enumerate(rows))
        )
        return

    if text == "Connected Chats":
        rows = db.execute("SELECT title FROM chats").fetchall()
        await update.message.reply_text(
            "\n".join("• " + r[0] for r in rows) or "No chats connected."
        )
        return

    if text == "Manage Rules":
        rows = db.execute(
            "SELECT id,keyword,reply FROM rules"
        ).fetchall()
        result = "\n\n".join(
            f"ID: {r[0]}\nDetect: {r[1]}\nReply: {r[2]}"
            for r in rows
        )
        await update.message.reply_text(result or "No rules saved.")
        return

    if text == "Away":
        away_mode = True
        await update.message.reply_text("Away mode ON. DM replies enabled.")
        return

    if text == "Available":
        away_mode = False
        await update.message.reply_text("Available mode ON. DM replies disabled.")
        return

    if text.startswith("/delete"):
        return

    if state == "connect":
        try:
            link = text.strip()
            if link.startswith("@"):
                entity = await client.get_entity(link)
            else:
                clean = re.sub(r"^https?://(www\.)?", "", link)
                if not clean.startswith("t.me/"):
                    raise ValueError("Invalid Telegram link")
                path = clean[5:].strip("/")
                if path.startswith("+") or path.startswith("joinchat/"):
                    raise ValueError("Join private chats manually first.")
                username = path.split("/")[0].split("?")[0]
                entity = await client.get_entity("@" + username)

            chat_id = utils.get_peer_id(entity)
            title = getattr(entity, "title", None) or str(chat_id)
            db.execute("INSERT OR REPLACE INTO chats VALUES(?,?)",
                       (chat_id, title))
            db.commit()
            states[OWNER_ID] = ("keyword", chat_id)
            await update.message.reply_text(
                f"Connected successfully!\n{title}\n\n"
                "Kindly enter the message you want to detect."
            )
        except Exception:
            await update.message.reply_text(
                "Could not connect. Check the link and your account access."
            )
        return

    if isinstance(state, tuple) and state[0] == "choose":
        try:
            chat_id = state[1][int(text)-1][0]
            states[OWNER_ID] = ("keyword", chat_id)
            await update.message.reply_text(
                "Kindly enter the message you want to detect."
            )
        except (ValueError, IndexError):
            await update.message.reply_text("Enter a valid number.")
        return

    if isinstance(state, tuple) and state[0] == "keyword":
        states[OWNER_ID] = ("reply", state[1], text)
        await update.message.reply_text("Kindly enter the reply.")
        return

    if isinstance(state, tuple) and state[0] == "reply":
        db.execute(
            "INSERT INTO rules(chat_id,keyword,reply) VALUES(?,?,?)",
            (state[1], state[2], text)
        )
        db.commit()
        states.pop(OWNER_ID, None)
        await update.message.reply_text("Auto-reply rule saved successfully!")
        return


@client.on(events.NewMessage)
async def listener(event):
    global away_mode

    text = event.raw_text or ""
    if not text:
        return

    # DM auto-reply only while Away.
    if event.is_private:
        if not event.out and away_mode:
            try:
                await client.send_message(
                    event.chat_id,
                    "I'm currently away. I'll get back to you later."
                )
            except Exception as e:
                print("DM error:", e)
        return

    # Group rules match messages from all senders, including your own.
    rows = db.execute(
        "SELECT id,keyword,reply FROM rules WHERE chat_id=?",
        (event.chat_id,)
    ).fetchall()

    for rule_id, keyword, reply in rows:
        if keyword.casefold() not in text.casefold():
            continue

        key = (event.chat_id, event.id, rule_id)
        if key in processed:
            continue

        # Avoid replying to the automatic reply itself.
        if event.out and text.strip() == reply.strip():
            continue

        processed.add(key)
        try:
            await client.send_message(
                event.chat_id, reply, reply_to=event.id
            )
        except Exception as e:
            print("Group reply error:", e)


async def main():
    await client.connect()
    if not await client.is_user_authorized():
        raise RuntimeError("Telegram session is not authorized.")

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, control))

    await app.initialize()
    await app.start()
    await app.updater.start_polling()

    print("Auto Reply bot is running.")

    try:
        await asyncio.Event().wait()
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
