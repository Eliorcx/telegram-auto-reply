
import os
import re
import sqlite3
import asyncio

from telethon import TelegramClient, events, utils
from telethon.sessions import StringSession
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters
)

# ========== CONFIGURATION ==========
API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
SESSION_STRING = os.environ["SESSION_STRING"]
OWNER_ID = int(os.environ["OWNER_ID"])

# ========== DATABASE ==========
db = sqlite3.connect("autoreply.db", check_same_thread=False)
db.execute("""
CREATE TABLE IF NOT EXISTS chats(
    chat_id INTEGER PRIMARY KEY,
    title TEXT
)
""")
db.execute("""
CREATE TABLE IF NOT EXISTS rules(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    keyword TEXT,
    reply TEXT
)
""")
db.commit()

# ========== TELEGRAM CLIENT ==========
client = TelegramClient(
    StringSession(SESSION_STRING),
    API_ID,
    API_HASH
)

# ========== BOT STATE ==========
states = {}
away_mode = False
sent_replies = set()
menu = ReplyKeyboardMarkup(
    [
        ["Connect Chat", "Create Rule"],
        ["Connected Chats", "Manage Rules"],
        ["Available", "Away"]
    ],
    resize_keyboard=True
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return

    await update.message.reply_text(
        "🤖 AUTO REPLY MANAGER\n\n"
        "Connect chats and create your automatic replies.\n"
        "Use Away to enable your DM auto-reply.",
        reply_markup=menu
    )


async def handle_control(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global away_mode

    if update.effective_user.id != OWNER_ID:
        return

    text = update.message.text.strip()
    state = states.get(OWNER_ID)

    if text == "Connect Chat":
        states[OWNER_ID] = "connect"
        await update.message.reply_text("Send your group or channel link.")
        return

    if text == "Create Rule":
        chats = db.execute(
            "SELECT chat_id, title FROM chats"
        ).fetchall()

        if not chats:
            await update.message.reply_text("Connect a chat first.")
            return

        states[OWNER_ID] = ("choose", chats)
        result = "Choose a chat by sending its number:\n\n"

        for i, chat in enumerate(chats, 1):
            result += f"{i}. {chat[1]}\n"

        await update.message.reply_text(result)
        return

    if text == "Connected Chats":
        chats = db.execute(
            "SELECT title FROM chats"
        ).fetchall()

        result = "\n".join("• " + c[0] for c in chats)
        await update.message.reply_text(result or "No connected chats.")
        return

    if text == "Manage Rules":
        rules = db.execute(
            "SELECT id, keyword, reply FROM rules"
        ).fetchall()

        if not rules:
            await update.message.reply_text("No rules created.")
            return

        result = "YOUR RULES:\n\n"
        for rule in rules:
            result += (
                f"ID: {rule[0]}\n"
                f"Keyword: {rule[1]}\n"
                f"Reply: {rule[2]}\n\n"
            )

        result += "Delete a rule using /delete ID"
        await update.message.reply_text(result)
        return

    if text == "Away":
        away_mode = True
        await update.message.reply_text(
            "🌙 Away mode enabled. DM auto-replies are ON."
        )
        return

    if text == "Available":
        away_mode = False
        await update.message.reply_text(
            "🟢 Available mode enabled. DM auto-replies are OFF."
        )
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
                    raise ValueError(
                        "Join this private chat manually first, "
                        "then send its public username or supported link."
                    )

                username = path.split("/")[0].split("?")[0]
                entity = await client.get_entity("@" + username)

            chat_id = utils.get_peer_id(entity)
            title = getattr(entity, "title", None) or getattr(
                entity, "username", None
            ) or str(chat_id)

            db.execute(
                "INSERT OR REPLACE INTO chats VALUES(?,?)",
                (chat_id, title)
            )
            db.commit()

            states[OWNER_ID] = ("keyword", chat_id)

            await update.message.reply_text(
                f"✅ Connected successfully!\n\n"
                f"Chat: {title}\n\n"
                "Kindly enter the message you want to detect."
            )

        except Exception as error:
            await update.message.reply_text(
                f"Could not connect: {error}"
            )
        return

    if isinstance(state, tuple) and state[0] == "choose":
        try:
            index = int(text) - 1
            chat_id = state[1][index][0]
            states[OWNER_ID] = ("keyword", chat_id)
            await update.message.reply_text(
                "Kindly enter the message you want to detect."
            )
        except (ValueError, IndexError):
            await update.message.reply_text("Enter a valid number.")
        return

    if isinstance(state, tuple) and state[0] == "keyword":
        states[OWNER_ID] = ("reply", state[1], text)
        await update.message.reply_text(
            "✅ Message saved.\n\n"
            "Kindly enter the reply you want to send."
        )
        return

    if isinstance(state, tuple) and state[0] == "reply":
        chat_id = state[1]
        keyword = state[2]

        db.execute(
            "INSERT INTO rules(chat_id, keyword, reply) VALUES(?,?,?)",
            (chat_id, keyword, text)
        )
        db.commit()

        states.pop(OWNER_ID, None)

        await update.message.reply_text(
            "🎉 AUTO-REPLY RULE SAVED!\n\n"
            f"Detect: {keyword}\n"
            f"Reply: {text}"
        )
        return


async def delete_rule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return

    if not context.args:
        await update.message.reply_text("Use /delete RULE_ID")
        return

    try:
        rule_id = int(context.args[0])
        db.execute("DELETE FROM rules WHERE id=?", (rule_id,))
        db.commit()
        await update.message.reply_text("Rule deleted.")
    except ValueError:
        await update.message.reply_text("Invalid rule ID.")


# ========== PERSONAL ACCOUNT LISTENER ==========
@client.on(events.NewMessage)
async def message_listener(event):
    global away_mode

    if not event.is_private and event.chat_id is None:
        return

    text = event.raw_text or ""
    if not text:
        return

    # Personal DM auto-reply: only while Away
    if event.is_private:
        if event.out or not away_mode:
            return

        try:
            await client.send_message(
                event.chat_id,
                "I'm currently away. I'll get back to you later."
            )
        except Exception as error:
            print("DM reply error:", error)
        return

    # Group keyword rules: incoming and outgoing messages
    rules = db.execute(
        "SELECT id, keyword, reply FROM rules WHERE chat_id=?",
        (event.chat_id,)
    ).fetchall()

    for rule_id, keyword, reply in rules:
        if keyword.casefold() not in text.casefold():
            continue

        # Prevent the automatic reply from triggering itself
        if event.out and text.strip() == reply.strip():
            continue

        key = (event.chat_id, event.id, rule_id)
        if key in sent_replies:
            continue

        sent_replies.add(key)

        try:
            await client.send_message(
                event.chat_id,
                reply,
                reply_to=event.id
            )
        except Exception as error:
            print("Group reply error:", error)


# ========== START APPLICATION ==========
async def main():
    await client.start()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("delete", delete_rule))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_control)
    )

    await app.initialize()
    await app.start()
    await app.updater.start_polling()

    print("Auto Reply Manager is running.")

    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
