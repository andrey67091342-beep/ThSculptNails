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
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove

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

# Расписание из твоего сообщения (декабрь 2026)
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
    "🦴 ПРАЙС 🦴\n\n"
    "🦴 Снятие покрытия — 350₽\n"
    "(включая чужое, переношенное, травмированное)\n\n"
    "🦴 Маникюр\n"
    "• стандартный комбинированный — 500₽\n"
    "• с полной зачисткой — 600₽\n\n"
    "🦴 Покрытие ногтевой пластины\n"
    "• короткая/средняя длина — 750₽\n"
    "• большая длина — 800₽\n"
    "снятие покрытия в подарок 🎁\n\n"
    "🦴 Наращивание\n"
    "• короткая (1–2) — 950₽\n"
    "• средняя (3–4) — 1100₽\n"
    "• экстра (5+) — 1500–1900₽\n\n"
    "🦴 Дизайн\n"
    "• лёгкий — +150₽\n"
    "• до двух ногтей — в подарок 🎁\n"
    "• сложный — +300₽\n"
    "• френч — +200₽ (менее чем на 10 пальцах — в подарок 🎁)"
)

class Booking(StatesGroup):
    service = State()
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

def service_kb():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=s)] for s in SERVICES],
        resize_keyboard=True,
    )

def date_kb():
    rows = [[KeyboardButton(text=d)] for d in SCHEDULE.keys()]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)

def time_kb(date_str):
    times = SCHEDULE.get(date_str, [])
    rows = []
    for i in range(0, len(times), 3):
        rows.append([KeyboardButton(text=t) for t in times[i:i+3]])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)

@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Привет! Это бот записи на ногти 💅\n\n"
        "Команды:\n"
        "/book — записаться\n"
        "/price — прайс\n"
        "/my — мои записи\n"
        "/admin — админ-панель",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer(PRICE_TEXT)

@dp.message(Command("price"))
async def price(message: Message):
    await message.answer(PRICE_TEXT)

@dp.message(Command("book"))
async def book(message: Message, state: FSMContext):
    await state.set_state(Booking.service)
    await message.answer("Выбери услугу:", reply_markup=service_kb())

@dp.message(Booking.service, F.text.in_(SERVICES.keys()))
async def choose_service(message: Message, state: FSMContext):
    await state.update_data(service=message.text)
    await state.set_state(Booking.date)
    await message.answer("Выбери дату:", reply_markup=date_kb())

@dp.message(Booking.date, F.text.in_(SCHEDULE.keys()))
async def choose_date(message: Message, state: FSMContext):
    await state.update_data(date=message.text)
    await state.set_state(Booking.time)
    await message.answer("Выбери время:", reply_markup=time_kb(message.text))

@dp.message(Booking.date)
async def choose_date_invalid(message: Message):
    await message.answer("Выбери дату из списка кнопками.")

@dp.message(Booking.time)
async def choose_time(message: Message, state: FSMContext):
    data = await state.get_data()
    available = SCHEDULE.get(data["date"], [])
    if message.text not in available:
        await message.answer("Этого времени нет в расписании. Выбери кнопкой.")
        return
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT 1 FROM appointments WHERE date=? AND time=?",
            (data["date"], message.text),
        )
        if await cur.fetchone():
            await message.answer("Это время уже занято, выбери другое.")
            return
    await state.update_data(time=message.text)
    await state.set_state(Booking.name)
    await message.answer("Как тебя зовут?", reply_markup=ReplyKeyboardRemove())

@dp.message(Booking.name)
async def choose_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    await state.set_state(Booking.phone)
    await message.answer("Оставь телефон для связи:")

@dp.message(Booking.phone)
async def choose_phone(message: Message, state: FSMContext):
    data = await state.get_data()
    async with aiosqlite.connect(DB) as db:
        await db.execute(
            "INSERT INTO appointments (user_id, username, service, date, time, name, phone, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                message.from_user.id,
                message.from_user.username,
                data["service"],
                data["date"],
                data["time"],
                data["name"],
                message.text,
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
    await state.clear()
    await message.answer(
        f"✅ Записала!\nУслуга: {data['service']}\nДата: {data['date']}\n"
        f"Время: {data['time']}\nИмя: {data['name']}\nТелефон: {message.text}"
    )

@dp.message(Command("my"))
async def my(message: Message):
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT service, date, time FROM appointments WHERE user_id=? ORDER BY date, time",
            (message.from_user.id,),
        )
        rows = await cur.fetchall()
    if not rows:
        await message.answer("У тебя пока нет записей.")
        return
    text = "Твои записи:\n" + "\n".join(f"• {s} — {d} в {t}" for s, d, t in rows)
    await message.answer(text)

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