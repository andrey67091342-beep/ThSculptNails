import asyncio
import os
import threading
from datetime import datetime
from dotenv import load_dotenv
import aiosqlite
from flask import Flask
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    KeyboardButton,
    WebAppInfo,
)

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [int(x.strip()) for x in os.getenv("ADMIN_ID").split(",")]

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

DB = "nail_bot.db"

SERVICES = {
    "Снятие покрытия": 350,
    "Маникюр стандартный": 500,
    "Маникюр с зачисткой": 600,
    "Покрытие (коротк./средн.)": 750,
    "Покрытие (большая длина)": 800,
    "Наращивание 1-2": 950,
    "Наращивание 3-4": 1100,
    "Наращивание 5+": 1500,
}

SCHEDULE = {
    "10.12.2026": ["17:00"],
    "11.12.2026": ["17:00"],
    "13.12.2026": ["11:00"],
    "14.12.2026": ["11:00"],
    "16.12.2026": ["17:00", "21:00"],
    "17.12.2026": ["17:00", "21:00"],
    "20.12.2026": ["17:00", "21:00"],
    "21.12.2026": ["11:00", "11:30", "18:00"],
    "25.12.2026": ["17:00", "21:00"],
    "26.12.2026": ["17:00", "21:00"],
    "28.12.2026": ["11:00", "18:00"],
    "30.12.2026": ["17:00"],
    "31.12.2026": ["12:00"],
}

PRICE_TEXT = (
    "ПРАЙС-ЛИСТ\n\n"
    "Снятие покрытия — 350 ₽\n"
    "(включая чужое, переношенное, травмированное)\n\n"
    "Маникюр\n"
    "• стандартный комбинированный — 500 ₽\n"
    "• с полной зачисткой — 600 ₽\n\n"
    "Покрытие ногтевой пластины\n"
    "• короткая/средняя длина — 750 ₽\n"
    "• большая длина — 800 ₽\n"
    "снятие покрытия в подарок\n\n"
    "Наращивание ногтей\n"
    "• короткая длина (1–2) — 950 ₽\n"
    "• средняя длина (3–4) — 1100 ₽\n"
    "• экстра длина (5 и более) — 1500–1900 ₽\n\n"
    "Дизайн\n"
    "• лёгкий — +150 ₽\n"
    "• до двух ногтей — в подарок\n"
    "• сложный — +300 ₽\n"
    "• френч — +200 ₽ (менее чем на 10 пальцах — в подарок)"
)

class Booking(StatesGroup):
    date = State()
    time = State()
    name = State()
    phone = State()

async def init_db():
    async with aiosqlite.connect(DB) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                username TEXT,
                service TEXT,
                date TEXT,
                time TEXT,
                name TEXT,
                phone TEXT,
                created_at TEXT
            )
        """)
        await db.commit()

async def notify_admins_new(appt):
    text = (
        "🆕 НОВАЯ ЗАПИСЬ\n\n"
        f"Услуга: {appt['service']}\n"
        f"Дата: {appt['date']}\n"
        f"Время: {appt['time']}\n"
        f"Имя: {appt['name']}\n"
        f"Телефон: {appt['phone']}\n"
        f"Telegram: @{appt['username'] or '—'}"
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            pass

async def notify_admins_cancel(appt):
    text = (
        "❌ ОТМЕНА ЗАПИСИ\n\n"
        f"Услуга: {appt['service']}\n"
        f"Дата: {appt['date']}\n"
        f"Время: {appt['time']}\n"
        f"Имя: {appt['name']}\n"
        f"Телефон: {appt['phone']}\n"
        f"Telegram: @{appt['username'] or '—'}"
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            pass

def main_menu_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="💅 Записаться")],
            [KeyboardButton(text="📋 Прайс и Услуги"), KeyboardButton(text="📅 Мои записи")],
            [
                KeyboardButton(
                    text="📸 Фото работ",
                    web_app=WebAppInfo(url="https://andrey67091342-beep.github.io/ThSculptNails/")
                )
            ],
        ],
        resize_keyboard=True,
    )

def service_kb():
    buttons = []
    for name, price in SERVICES.items():
        buttons.append([InlineKeyboardButton(text=f"{name} — {price} ₽", callback_data=f"svc|{name}")])
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def date_kb():
    buttons = [[InlineKeyboardButton(text=d, callback_data=f"date|{d}")] for d in SCHEDULE.keys()]
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def time_kb(date_str):
    times = SCHEDULE.get(date_str, [])
    buttons = []
    for i in range(0, len(times), 2):
        row = []
        for t in times[i:i+2]:
            row.append(InlineKeyboardButton(text=t, callback_data=f"time|{date_str}|{t}"))
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Привет! Это бот записи на ногти 💅\nВыбери нужный раздел внизу:",
        reply_markup=main_menu_kb(),
    )

@dp.message(F.text == "📋 Прайс и Услуги")
async def price_btn(message: Message):
    await message.answer(PRICE_TEXT, reply_markup=main_menu_kb())

@dp.message(F.text == "💅 Записаться")
async def book(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Выбери услугу:", reply_markup=service_kb())

@dp.callback_query(F.data.startswith("svc|"))
async def choose_service(callback: CallbackQuery, state: FSMContext):
    _, name = callback.data.split("|", 1)
    await state.update_data(service=name)
    await state.set_state(Booking.date)
    await callback.message.edit_text("Выбери дату:", reply_markup=date_kb())
    await callback.answer()

@dp.callback_query(F.data.startswith("date|"))
async def choose_date(callback: CallbackQuery, state: FSMContext):
    _, d = callback.data.split("|", 1)
    await state.update_data(date=d)
    await state.set_state(Booking.time)
    await callback.message.edit_text("Выбери время:", reply_markup=time_kb(d))
    await callback.answer()

@dp.callback_query(F.data.startswith("time|"))
async def choose_time(callback: CallbackQuery, state: FSMContext):
    _, d, t = callback.data.split("|")
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute("SELECT 1 FROM appointments WHERE date=? AND time=?", (d, t))
        if await cur.fetchone():
            await callback.answer("Это время уже занято!", show_alert=True)
            return
    await state.update_data(time=t)
    await state.set_state(Booking.name)
    await callback.message.edit_text("Как тебя зовут?")
    await callback.answer()

@dp.callback_query(F.data == "cancel")
async def cancel_booking(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Запись отменена.")
    await callback.answer()

@dp.message(Booking.name)
async def choose_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    await state.set_state(Booking.phone)
    await message.answer("Оставь телефон для связи:")

@dp.message(Booking.phone)
async def choose_phone(message: Message, state: FSMContext):
    data = await state.get_data()
    appt = {
        "service": data.get("service", ""),
        "date": data.get("date", ""),
        "time": data.get("time", ""),
        "name": data.get("name", ""),
        "phone": message.text,
        "username": message.from_user.username,
    }
    async with aiosqlite.connect(DB) as db:
        await db.execute(
            "INSERT INTO appointments (user_id, username, service, date, time, name, phone, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                message.from_user.id,
                message.from_user.username,
                appt["service"],
                appt["date"],
                appt["time"],
                appt["name"],
                appt["phone"],
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
    await state.clear()
    await message.answer(
        f"✅ Записала!\nУслуга: {appt['service']}\nДата: {appt['date']}\n"
        f"Время: {appt['time']}\nИмя: {appt['name']}\nТелефон: {appt['phone']}",
        reply_markup=main_menu_kb(),
    )
    await notify_admins_new(appt)

@dp.message(F.text == "📅 Мои записи")
async def my(message: Message):
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT id, service, date, time FROM appointments WHERE user_id=? ORDER BY date, time",
            (message.from_user.id,),
        )
        rows = await cur.fetchall()
    if not rows:
        await message.answer("У тебя пока нет записей.", reply_markup=main_menu_kb())
        return
    for appt_id, service, date, time in rows:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="❌ Отменить запись", callback_data=f"mycancel|{appt_id}")]]
        )
        await message.answer(f"• {service} — {date} в {time}", reply_markup=kb)

@dp.callback_query(F.data.startswith("mycancel|"))
async def mycancel(callback: CallbackQuery):
    appt_id = int(callback.data.split("|")[1])
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT user_id, username, service, date, time, name, phone FROM appointments WHERE id=?",
            (appt_id,),
        )
        row = await cur.fetchone()
        if not row or row[0] != callback.from_user.id:
            await callback.answer("Эта запись не твоя.", show_alert=True)
            return
        appt = {
            "username": row[1],
            "service": row[2],
            "date": row[3],
            "time": row[4],
            "name": row[5],
            "phone": row[6],
        }
        await db.execute("DELETE FROM appointments WHERE id=?", (appt_id,))
        await db.commit()
    await callback.message.edit_text("❌ Запись отменена.")
    await callback.answer()
    await notify_admins_cancel(appt)

@dp.message(Command("admin"))
async def admin(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Нет доступа.")
        return
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT id, service, date, time, name, phone, username FROM appointments ORDER BY date, time"
        )
        rows = await cur.fetchall()
    if not rows:
        await message.answer("Записей нет.")
        return
    text = "Все записи:\n" + "\n".join(
        f"#{i} {s} — {d} {t} — {n} ({p}, @{u})" for i, s, d, t, n, p, u in rows
    )
    await message.answer(text)

async def run_bot():
    await init_db()
    await dp.start_polling(bot)

app = Flask(__name__)

@app.route("/")
def health():
    return "ok"

def run_flask():
    port = int(os.getenv("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

if __name__ == "__main__":
    threading.Thread(target=run_flask, daemon=True).start()
    asyncio.run(run_bot())