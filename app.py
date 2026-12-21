import asyncio
import os
import threading
from datetime import datetime, timedelta, timezone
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
MSK = timezone(timedelta(hours=3))

SERVICES = {
    "Снятие покрытия": 350,
    "Маникюр стандартный": 500,
    "Маникюр с зачисткой": 600,
    "Покрытие (коротк./средн.)": 750,
    "Покрытие (большая длина)": 800,
    "Наращивание 1-2": 950,
    "Наращивание 3-4": 1100,
    "Наращивание 5+": None,
}

LONG_NAIL_OPTIONS = {5: 1500, 6: 1600, 7: 1700, 8: 1800, 9: 1900}
DESIGN_OPTIONS = {"Лёгкий дизайн": 150, "Сложный дизайн": 300, "Френч": 200}

SCHEDULE_DEC = {
    "21.12.2026": ["11:00", "11:30", "18:00"],
    "25.12.2026": ["17:00", "21:00"],
    "26.12.2026": ["17:00", "21:00"],
    "28.12.2026": ["11:00", "18:00"],
    "30.12.2026": ["17:00"],
    "31.12.2026": ["12:00"],
}
SCHEDULE_JAN = {
    "10.01.2027": ["9:00", "12:00", "17:00"],
    "11.01.2027": ["17:00"],
    "14.01.2027": ["17:00", "21:00"],
    "15.01.2027": ["17:00"],
    "18.01.2027": ["17:00", "21:00"],
    "19.01.2027": ["17:00"],
    "22.01.2027": ["17:00", "21:00"],
    "23.01.2027": ["9:00", "12:00"],
    "26.01.2027": ["17:00"],
    "27.01.2027": ["17:00", "21:00"],
    "30.01.2027": ["9:00", "14:00", "17:00"],
    "31.01.2027": ["14:00", "17:00"],
}

REMIND_DAY_TEXT = (
    "🔒 Секретное сообщение для тебя\n\n"
    "Расшифровка: «Завтра твой визит».\n"
    "Детали: {service}\n"
    "Когда: {date} в {time}\n\n"
    "До встречи 💅"
)

REMIND_21_TEXT = (
    "🔒 Секретное сообщение для тебя\n\n"
    "Расшифровка: «Пора обновить ноготочки».\n"
    "Срок годности покрытия подходит к концу.\n\n"
    "/book — записаться"
)

def get_schedule(month_key):
    return SCHEDULE_DEC if month_key == "dec" else SCHEDULE_JAN

PRICE_TEXT = (
    "ПРАЙС-ЛИСТ\n"
    "────────────────────\n\n"
    "Снятие покрытия\n"
    "350 ₽\n"
    "включая чужое, переношенное, травмированное\n\n"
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
    "• френч — +200 ₽\n"
    "френч менее чем на 10 пальцах — в подарок"
)

class Booking(StatesGroup):
    long_size = State()
    design = State()
    date = State()
    time = State()
    name = State()
    phone = State()

class Reschedule(StatesGroup):
    appt_id = State()
    date = State()
    time = State()

def parse_dt(date_str, time_str):
    return datetime.strptime(f"{date_str} {time_str}", "%d.%m.%Y %H:%M")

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
                created_at TEXT,
                reminded INTEGER DEFAULT 0,
                reminded_day INTEGER DEFAULT 0
            )
        """)
        await db.commit()
        for col in ("reminded", "reminded_day"):
            try:
                await db.execute(f"ALTER TABLE appointments ADD COLUMN {col} INTEGER DEFAULT 0")
                await db.commit()
            except Exception:
                pass

async def get_free_times(date_str):
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute("SELECT time FROM appointments WHERE date=?", (date_str,))
        booked = {row[0] for row in await cur.fetchall()}
    all_times = SCHEDULE_DEC.get(date_str) or SCHEDULE_JAN.get(date_str) or []
    return [t for t in all_times if t not in booked]

async def notify_admins_new(appt):
    text = (
        "НОВАЯ ЗАПИСЬ\n\n"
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
        "ОТМЕНА ЗАПИСИ\n\n"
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

async def notify_admins_reschedule(appt, old_date, old_time):
    text = (
        "ПЕРЕНОС ЗАПИСИ\n\n"
        f"Услуга: {appt['service']}\n"
        f"Было: {old_date} {old_time}\n"
        f"Стало: {appt['date']} {appt['time']}\n"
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
            [KeyboardButton(text="Записаться")],
            [KeyboardButton(text="Прайс и Услуги"), KeyboardButton(text="Мои записи")],
            [
                KeyboardButton(
                    text="Фото работ",
                    web_app=WebAppInfo(url="https://andrey67091342-beep.github.io/ThSculptNails/")
                )
            ],
        ],
        resize_keyboard=True,
    )

def service_kb():
    buttons = []
    for name, price in SERVICES.items():
        label = f"{name} — от 1500 ₽" if price is None else f"{name} — {price} ₽"
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"svc|{name}")])
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def long_size_kb():
    items = list(LONG_NAIL_OPTIONS.items())
    buttons = []
    for i in range(0, len(items), 2):
        row = [
            InlineKeyboardButton(text=f"{size} — {price} ₽", callback_data=f"lsize|{size}")
            for size, price in items[i:i+2]
        ]
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def design_kb():
    buttons = [
        [InlineKeyboardButton(text=f"{name} — +{price} ₽", callback_data=f"design|{name}")]
        for name, price in DESIGN_OPTIONS.items()
    ]
    buttons.append([InlineKeyboardButton(text="Без дизайна", callback_data="design|none")])
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def date_kb(month_key="dec", prefix="date"):
    schedule = get_schedule(month_key)
    buttons = [[InlineKeyboardButton(text=d, callback_data=f"{prefix}|{d}")] for d in schedule.keys()]
    if month_key == "dec":
        buttons.append([InlineKeyboardButton(text="Январь 2027 →", callback_data=f"{prefix}month|jan")])
    else:
        buttons.append([InlineKeyboardButton(text="← Декабрь 2026", callback_data=f"{prefix}month|dec")])
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def time_kb_from_list(times, date_str, prefix="time"):
    if not times:
        return None
    buttons = []
    for i in range(0, len(times), 2):
        row = [
            InlineKeyboardButton(text=t, callback_data=f"{prefix}|{date_str}|{t}")
            for t in times[i:i+2]
        ]
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Привет! Это бот записи на ногти.\nВыбери нужный раздел внизу:",
        reply_markup=main_menu_kb(),
    )

@dp.message(Command("book"))
async def book_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Выбери услугу:", reply_markup=service_kb())

@dp.message(F.text == "Прайс и Услуги")
async def price_btn(message: Message):
    await message.answer(PRICE_TEXT, reply_markup=main_menu_kb())

@dp.message(F.text == "Записаться")
async def book(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Выбери услугу:", reply_markup=service_kb())

@dp.callback_query(F.data.startswith("svc|"))
async def choose_service(callback: CallbackQuery, state: FSMContext):
    _, name = callback.data.split("|", 1)
    if name == "Наращивание 5+":
        await state.update_data(service="Наращивание 5+")
        await state.set_state(Booking.long_size)
        await callback.message.edit_text("Наращивание 5+\n\nВыбери длину:", reply_markup=long_size_kb())
        await callback.answer()
        return

    await state.update_data(service=name)
    if name == "Снятие покрытия":
        await state.set_state(Booking.date)
        await callback.message.edit_text("Выбери дату:", reply_markup=date_kb("dec", "date"))
    else:
        await state.set_state(Booking.design)
        await callback.message.edit_text(f"{name}\n\nВыбери дизайн:", reply_markup=design_kb())
    await callback.answer()

@dp.callback_query(F.data.startswith("lsize|"))
async def choose_long_size(callback: CallbackQuery, state: FSMContext):
    _, size = callback.data.split("|")
    size_int = int(size)
    price = LONG_NAIL_OPTIONS.get(size_int)
    if not price:
        await callback.answer("Неверный размер.", show_alert=True)
        return
    service = f"Наращивание {size_int} — {price} ₽"
    await state.update_data(service=service)
    await state.set_state(Booking.design)
    await callback.message.edit_text(f"{service}\n\nВыбери дизайн:", reply_markup=design_kb())
    await callback.answer()

@dp.callback_query(F.data.startswith("design|"))
async def choose_design(callback: CallbackQuery, state: FSMContext):
    _, name = callback.data.split("|", 1)
    data = await state.get_data()
    base_service = data.get("service", "")
    if name == "none":
        final_service = base_service
    else:
        price = DESIGN_OPTIONS.get(name)
        final_service = f"{base_service} + {name} (+{price} ₽)"
    await state.update_data(service=final_service)
    await state.set_state(Booking.date)
    await callback.message.edit_text(f"{final_service}\n\nВыбери дату:", reply_markup=date_kb("dec", "date"))
    await callback.answer()

@dp.callback_query(F.data == "datemonth|jan")
async def switch_month_jan(callback: CallbackQuery):
    await callback.message.edit_text("Выбери дату (январь):", reply_markup=date_kb("jan", "date"))
    await callback.answer()

@dp.callback_query(F.data == "datemonth|dec")
async def switch_month_dec(callback: CallbackQuery):
    await callback.message.edit_text("Выбери дату (декабрь):", reply_markup=date_kb("dec", "date"))
    await callback.answer()

@dp.callback_query(F.data == "rdatemonth|jan")
async def switch_month_jan_r(callback: CallbackQuery):
    await callback.message.edit_text("Выбери новую дату (январь):", reply_markup=date_kb("jan", "rdate"))
    await callback.answer()

@dp.callback_query(F.data == "rdatemonth|dec")
async def switch_month_dec_r(callback: CallbackQuery):
    await callback.message.edit_text("Выбери новую дату (декабрь):", reply_markup=date_kb("dec", "rdate"))
    await callback.answer()

@dp.callback_query(F.data.startswith("date|"))
async def choose_date(callback: CallbackQuery, state: FSMContext):
    _, d = callback.data.split("|", 1)
    await state.update_data(date=d)
    await state.set_state(Booking.time)
    free_times = await get_free_times(d)
    if not free_times:
        await callback.answer("На эту дату всё занято. Выбери другую.", show_alert=True)
        return
    await callback.message.edit_text("Выбери время:", reply_markup=time_kb_from_list(free_times, d, "time"))
    await callback.answer()

@dp.callback_query(F.data.startswith("time|"))
async def choose_time(callback: CallbackQuery, state: FSMContext):
    _, d, t = callback.data.split("|")
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute("SELECT 1 FROM appointments WHERE date=? AND time=?", (d, t))
        if await cur.fetchone():
            free_times = await get_free_times(d)
            if not free_times:
                await callback.message.edit_text("На эту дату всё занято. Выбери другую.")
            else:
                await callback.message.edit_text(
                    "Это время уже занято. Выбери другое:",
                    reply_markup=time_kb_from_list(free_times, d, "time"),
                )
            await callback.answer()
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
        f"Запись оформлена!\n\n"
        f"Услуга: {appt['service']}\n"
        f"Дата: {appt['date']}\n"
        f"Время: {appt['time']}\n"
        f"Имя: {appt['name']}\n"
        f"Телефон: {appt['phone']}",
        reply_markup=main_menu_kb(),
    )
    await notify_admins_new(appt)

@dp.message(F.text == "Мои записи")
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
            inline_keyboard=[
                [InlineKeyboardButton(text="Перенести", callback_data=f"resched|{appt_id}")],
                [InlineKeyboardButton(text="Отменить запись", callback_data=f"mycancel|{appt_id}")],
            ]
        )
        await message.answer(f"{service} — {date} в {time}", reply_markup=kb)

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
        dt = parse_dt(appt["date"], appt["time"])
        if dt - datetime.now() < timedelta(hours=24):
            await callback.answer(
                "Отменить запись можно не позднее чем за 24 часа до визита. Свяжитесь напрямую.",
                show_alert=True,
            )
            return
        await db.execute("DELETE FROM appointments WHERE id=?", (appt_id,))
        await db.commit()
    await callback.message.edit_text("Запись отменена.")
    await callback.answer()
    await notify_admins_cancel(appt)

@dp.callback_query(F.data.startswith("resched|"))
async def resched_start(callback: CallbackQuery, state: FSMContext):
    appt_id = int(callback.data.split("|")[1])
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT user_id, service, date, time FROM appointments WHERE id=?",
            (appt_id,),
        )
        row = await cur.fetchone()
    if not row or row[0] != callback.from_user.id:
        await callback.answer("Эта запись не твоя.", show_alert=True)
        return
    dt = parse_dt(row[2], row[3])
    if dt - datetime.now() < timedelta(hours=24):
        await callback.answer(
            "Перенести запись можно не позднее чем за 24 часа до визита. Свяжитесь напрямую.",
            show_alert=True,
        )
        return
    await state.update_data(appt_id=appt_id)
    await state.set_state(Reschedule.date)
    await callback.message.edit_text("Выбери новую дату:", reply_markup=date_kb("dec", "rdate"))
    await callback.answer()

@dp.callback_query(F.data.startswith("rdate|"))
async def resched_date(callback: CallbackQuery, state: FSMContext):
    _, d = callback.data.split("|", 1)
    await state.update_data(date=d)
    await state.set_state(Reschedule.time)
    free_times = await get_free_times(d)
    if not free_times:
        await callback.answer("На эту дату всё занято. Выбери другую.", show_alert=True)
        return
    await callback.message.edit_text(
        "Выбери новое время:",
        reply_markup=time_kb_from_list(free_times, d, "rtime"),
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("rtime|"))
async def resched_time(callback: CallbackQuery, state: FSMContext):
    _, d, t = callback.data.split("|")
    data = await state.get_data()
    appt_id = data.get("appt_id")
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute("SELECT 1 FROM appointments WHERE date=? AND time=?", (d, t))
        if await cur.fetchone():
            free_times = await get_free_times(d)
            if not free_times:
                await callback.message.edit_text("На эту дату всё занято. Выбери другую.")
            else:
                await callback.message.edit_text(
                    "Это время уже занято. Выбери другое:",
                    reply_markup=time_kb_from_list(free_times, d, "rtime"),
                )
            await callback.answer()
            return
        cur = await db.execute(
            "SELECT user_id, username, service, date, time, name, phone FROM appointments WHERE id=?",
            (appt_id,),
        )
        row = await cur.fetchone()
        if not row:
            await callback.answer("Запись не найдена.", show_alert=True)
            return
        old_date, old_time = row[3], row[4]
        await db.execute(
            "UPDATE appointments SET date=?, time=?, reminded_day=0 WHERE id=?",
            (d, t, appt_id),
        )
        await db.commit()
    appt = {
        "service": row[2],
        "date": d,
        "time": t,
        "name": row[5],
        "phone": row[6],
        "username": row[1],
    }
    await state.clear()
    await callback.message.edit_text(
        f"Запись перенесена.\n\n"
        f"Услуга: {appt['service']}\n"
        f"Было: {old_date} {old_time}\n"
        f"Стало: {appt['date']} {appt['time']}"
    )
    await callback.answer()
    await notify_admins_reschedule(appt, old_date, old_time)

# --- Админка ---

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

    for appt_id, service, date_str, time_str, name, phone, username in rows:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Отменить запись", callback_data=f"admincancel|{appt_id}")]
            ]
        )
        await message.answer(
            f"#{appt_id} {service}\n"
            f"Дата: {date_str} {time_str}\n"
            f"Имя: {name}\n"
            f"Телефон: {phone}\n"
            f"Telegram: @{username or '—'}",
            reply_markup=kb,
        )

@dp.callback_query(F.data.startswith("admincancel|"))
async def admincancel(callback: CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Нет доступа.", show_alert=True)
        return
    appt_id = int(callback.data.split("|")[1])
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT user_id, username, service, date, time, name, phone FROM appointments WHERE id=?",
            (appt_id,),
        )
        row = await cur.fetchone()
        if not row:
            await callback.answer("Запись не найдена.", show_alert=True)
            return
        appt = {
            "user_id": row[0],
            "username": row[1],
            "service": row[2],
            "date": row[3],
            "time": row[4],
            "name": row[5],
            "phone": row[6],
        }
        await db.execute("DELETE FROM appointments WHERE id=?", (appt_id,))
        await db.commit()
    await callback.message.edit_text(
        f"Запись #{appt_id} отменена администратором.\n\n"
        f"Услуга: {appt['service']}\n"
        f"Дата: {appt['date']} {appt['time']}\n"
        f"Имя: {appt['name']}\n"
        f"Телефон: {appt['phone']}"
    )
    await callback.answer()
    try:
        await bot.send_message(
            appt["user_id"],
            f"Твоя запись отменена.\n\n"
            f"Услуга: {appt['service']}\n"
            f"Дата: {appt['date']} {appt['time']}\n\n"
            f"Если хочешь записаться заново — /book",
        )
    except Exception:
        pass

# --- Напоминания ---

async def reminder_loop():
    while True:
        try:
            now_msk = datetime.now(MSK)
            if 11 <= now_msk.hour <= 20:
                now_utc = datetime.now()

                async with aiosqlite.connect(DB) as db:
                    cur = await db.execute(
                        "SELECT id, user_id, service, date, time FROM appointments WHERE reminded_day=0"
                    )
                    rows = await cur.fetchall()
                    for appt_id, user_id, service, date_str, time_str in rows:
                        try:
                            dt = parse_dt(date_str, time_str)
                        except Exception:
                            continue
                        delta = dt - now_utc
                        if timedelta(hours=20) <= delta <= timedelta(hours=28):
                            text = REMIND_DAY_TEXT.format(
                                service=service, date=date_str, time=time_str
                            )
                            try:
                                await bot.send_message(user_id, text)
                            except Exception:
                                pass
                            await db.execute(
                                "UPDATE appointments SET reminded_day=1 WHERE id=?",
                                (appt_id,),
                            )

                    cutoff = now_utc - timedelta(days=21)
                    cur = await db.execute(
                        "SELECT id, user_id, date, time FROM appointments WHERE reminded=0"
                    )
                    rows = await cur.fetchall()
                    for appt_id, user_id, date_str, time_str in rows:
                        try:
                            dt = parse_dt(date_str, time_str)
                        except Exception:
                            continue
                        if dt <= cutoff:
                            try:
                                await bot.send_message(user_id, REMIND_21_TEXT)
                            except Exception:
                                pass
                            await db.execute(
                                "UPDATE appointments SET reminded=1 WHERE id=?",
                                (appt_id,),
                            )
                    await db.commit()
        except Exception:
            pass
        await asyncio.sleep(3600)

async def run_bot():
    await init_db()
    asyncio.create_task(reminder_loop())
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