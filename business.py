"""Режим Telegram Business: бот, підключений до чатів користувача (за його згодою).

Що робить:
  1. перевіряє вхідні повідомлення співрозмовників на загрози;
  2. якщо повідомлення підозріле — надсилає власнику попередження;
  3. зберігає ТІЛЬКИ підозрілі повідомлення (на 24 години), щоб показати їх,
     якщо шахрай видалить повідомлення після відправки.
Звичайні повідомлення не зберігаються.
"""
import asyncio
import html
import time

from aiogram import Bot, Router
from aiogram.types import (BusinessConnection, BusinessMessagesDeleted,
                           Message)

from analyzer import analyze

router = Router()

TTL_SECONDS = 24 * 3600
ICONS = {"medium": "🟡 Середній ризик", "high": "🔴 Високий ризик"}

# (id підключення, id чату, id повідомлення) -> дані про підозріле повідомлення
flagged: dict[tuple[str, int, int], dict] = {}
# id підключення -> (id власника, id його приватного чату з ботом)
owners: dict[str, tuple[int, int]] = {}


def _purge_expired() -> None:
    """Видаляє записи, старші за TTL."""
    now = time.time()
    for key in [k for k, v in flagged.items() if now - v["ts"] > TTL_SECONDS]:
        del flagged[key]


async def _get_owner(bot: Bot, connection_id: str) -> tuple[int, int]:
    if connection_id not in owners:
        conn = await bot.get_business_connection(connection_id)
        owners[connection_id] = (conn.user.id, conn.user_chat_id)
    return owners[connection_id]


@router.business_connection()
async def on_connection(conn: BusinessConnection, bot: Bot):
    """Користувач підключив або відключив бота."""
    if conn.is_enabled:
        owners[conn.id] = (conn.user.id, conn.user_chat_id)
        await bot.send_message(
            conn.user_chat_id,
            "✅ Підключено! Я перевірятиму вхідні повідомлення у ваших чатах і "
            "попереджатиму в цьому діалозі, якщо побачу ознаки шахрайства.\n\n"
            "🔒 Зберігаю лише підозрілі повідомлення на 24 години. "
            "Відключити мене можна в будь-який момент: "
            "Налаштування → Telegram Business → Чат-боти.")
    else:
        owners.pop(conn.id, None)
        for key in [k for k in flagged if k[0] == conn.id]:
            del flagged[key]  # при відключенні стираємо все
        await bot.send_message(conn.user_chat_id,
                               "Бота відключено, всі збережені дані видалено.")


async def _check(message: Message, bot: Bot, edited: bool = False):
    conn_id = message.business_connection_id
    owner_id, owner_chat = await _get_owner(bot, conn_id)

    # Власні повідомлення користувача не аналізуємо
    if message.from_user and message.from_user.id == owner_id:
        return
    text = message.text or message.caption
    if not text:
        return

    result = await asyncio.to_thread(analyze, text)
    if result.level == "low":
        return

    _purge_expired()
    sender = message.from_user.full_name if message.from_user else "Невідомий"
    flagged[(conn_id, message.chat.id, message.message_id)] = {
        "text": text, "sender": sender, "level": result.level,
        "score": result.score, "ts": time.time(),
    }

    lines = [f"{ICONS[result.level]} ({result.score:.0%})"
             + (" — повідомлення відредаговано" if edited else ""),
             f"Від: <b>{html.escape(sender)}</b>",
             f"\n<blockquote>{html.escape(text[:400])}</blockquote>"]
    if result.reasons:
        lines.append("\n<b>Що насторожує:</b>")
        lines += [f"• {html.escape(r)}" for r in result.reasons[:5]]
    lines.append("\n💡 Не переходьте за посиланнями й не надсилайте дані та коди.")
    await bot.send_message(owner_chat, "\n".join(lines),
                           disable_web_page_preview=True)


@router.business_message()
async def on_message(message: Message, bot: Bot):
    await _check(message, bot)


@router.edited_business_message()
async def on_edited(message: Message, bot: Bot):
    # Шахраї інколи підміняють посилання вже після відправки
    await _check(message, bot, edited=True)


@router.deleted_business_messages()
async def on_deleted(event: BusinessMessagesDeleted, bot: Bot):
    _, owner_chat = await _get_owner(bot, event.business_connection_id)
    for msg_id in event.message_ids:
        item = flagged.pop((event.business_connection_id, event.chat.id, msg_id), None)
        if item:
            await bot.send_message(
                owner_chat,
                f"🗑 <b>{html.escape(item['sender'])}</b> видалив(-ла) повідомлення, "
                f"яке я позначив(-ла) як підозріле ({ICONS[item['level']]}):\n\n"
                f"<blockquote>{html.escape(item['text'][:400])}</blockquote>")
