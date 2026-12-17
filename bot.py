"""Telegram-бот для виявлення потенційних кіберзагроз."""
import asyncio
import html
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

import business
from analyzer import analyze

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")

dp = Dispatcher()
dp.include_router(business.router)

LEVELS = {
    "low": ("🟢", "Низький ризик",
            "Явних ознак загрози не знайдено, але залишайтеся уважними."),
    "medium": ("🟡", "Середній ризик",
               "Є підозрілі ознаки. Не переходьте за посиланнями й не надсилайте дані, "
               "поки не перевірите відправника іншим способом."),
    "high": ("🔴", "Високий ризик",
             "Схоже на шахрайство. Не переходьте за посиланням, не вводьте дані "
             "картки чи коди з SMS, заблокуйте відправника."),
}

START_TEXT = (
    "👋 Привіт! Я аналізую повідомлення та посилання на ознаки фішингу й шахрайства.\n\n"
    "Просто надішліть або перешліть мені підозріле повідомлення — я оціню ризик і "
    "поясню, чому.\n\n"
    "/help — як це працює\n/connect — підключити до чатів (Business)\n/about — про проєкт"
)

HELP_TEXT = (
    "<b>Як користуватися</b>\n"
    "Надішліть текст повідомлення або посилання (можна переслати чужий лист чи SMS).\n\n"
    "<b>Як я оцінюю</b>\n"
    "• аналізую текст: тиск, обіцянки призів, запити кодів та даних картки;\n"
    "• аналізую посилання: підозрілі домени, скорочувачі, імітація брендів;\n"
    "• поєдную обидва сигнали в одну оцінку.\n\n"
    "⚠️ Це допоміжний інструмент, він може помилятися. Остаточне рішення завжди за вами."
)

ABOUT_TEXT = (
    "Навчальний дослідницький проєкт: інтелектуальний Telegram-бот для виявлення "
    "та аналізу потенційних кіберзагроз із використанням штучного інтелекту.\n\n"
    "Бот використовує комбінацію правил і класифікатора тексту; оцінка є "
    "експериментальною та може помилятися. У звичайному режимі повідомлення не "
    "зберігаються. У Telegram Business підозрілі повідомлення тимчасово зберігаються "
    "в пам’яті процесу до 24 годин або до перезапуску бота."
)


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(START_TEXT)


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(HELP_TEXT)


CONNECT_TEXT = (
    "<b>Автоматичний захист чатів (Telegram Business)</b>\n\n"
    "Потрібен Telegram Premium. Підключення:\n"
    "1. Налаштування → Telegram Business → Чат-боти\n"
    "2. Вкажіть мене й оберіть чати, які я можу перевіряти\n"
    "3. Готово: я попереджатиму, якщо в чаті з'явиться підозріле повідомлення\n\n"
    "🔒 Я бачу лише обрані чати, не бачу вхідні сеанси й секретні чати. "
    "Зберігаю тільки підозрілі повідомлення на 24 години. Відключити можна будь-коли."
)


@dp.message(Command("connect"))
async def cmd_connect(message: Message):
    await message.answer(CONNECT_TEXT)


@dp.message(Command("about"))
async def cmd_about(message: Message):
    await message.answer(ABOUT_TEXT)


@dp.message(F.text | F.caption)
async def check_message(message: Message):
    text = message.text or message.caption or ""
    if len(text) > 3000:
        await message.answer("Повідомлення задовге. Надішліть до 3000 символів.")
        return

    # Аналіз виконуємо в окремому потоці, щоб не блокувати бота
    result = await asyncio.to_thread(analyze, text)
    icon, title, advice = LEVELS[result.level]

    lines = [f"{icon} <b>{title}</b> ({result.score:.0%})"]
    if result.reasons:
        lines.append("\n<b>Що насторожує:</b>")
        lines += [f"• {html.escape(r)}" for r in result.reasons[:6]]
    if result.urls:
        lines.append("\n<b>Знайдені посилання:</b>")
        lines += [f"• <code>{html.escape(u)}</code>" for u in result.urls[:5]]
    lines.append(f"\n💡 {advice}")

    await message.answer("\n".join(lines), disable_web_page_preview=True)


async def main():
    if not TOKEN:
        raise SystemExit("Не знайдено BOT_TOKEN. Створіть файл .env (див. .env.example).")
    logging.basicConfig(level=logging.INFO)
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
