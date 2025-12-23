import asyncio
import logging
import sys
import aiosqlite
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    ReplyKeyboardMarkup, KeyboardButton, 
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardRemove
)
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest

# ==========================================
# ⚙️ НАСТРОЙКИ (ЗАМЕНИ НА СВОИ!)
# ==========================================
BOT_TOKEN = "8422030879:AAHKNq5uuiIR0wiVi5fn_YYnV7jPCWhb4VU" 
ADMIN_ID = 8518489868           
DB_NAME = "cinema_final_v2.db" # Новое имя, чтобы база создалась с нуля

logging.basicConfig(level=logging.INFO)

# ==========================================
# 🗄 БАЗА ДАННЫХ
# ==========================================
async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        # Пользователи
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                is_blocked INTEGER DEFAULT 0
            )
        """)
        # Фильмы (ссылка)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS movies (
                code TEXT PRIMARY KEY,
                genre TEXT,
                trailer_id TEXT,
                description TEXT,
                full_url TEXT
            )
        """)
        # Каналы
        await db.execute("""
            CREATE TABLE IF NOT EXISTS channels (
                channel_id TEXT PRIMARY KEY,
                url TEXT
            )
        """)
        # Тексты
        await db.execute("""
            CREATE TABLE IF NOT EXISTS texts (
                id INTEGER PRIMARY KEY,
                welcome_text TEXT
            )
        """)
        await db.execute("INSERT OR IGNORE INTO texts (id, welcome_text) VALUES (1, '👋 Salom, kino kodini yuboring:')")
        await db.commit()

# --- SQL ФУНКЦИИ ---
async def db_add_user(user_id, username):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)", (user_id, username))
        await db.commit()

async def db_get_all_users():
    async with aiosqlite.connect(DB_NAME) as db:
        return await (await db.execute("SELECT user_id FROM users")).fetchall()

async def db_get_user_status(user_id):
    async with aiosqlite.connect(DB_NAME) as db:
        res = await (await db.execute("SELECT is_blocked FROM users WHERE user_id = ?", (user_id,))).fetchone()
        return res[0] if res else 0

async def db_ban_user(user_id, block=True):
    status = 1 if block else 0
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET is_blocked = ? WHERE user_id = ?", (status, user_id))
        await db.commit()

async def db_save_movie(data):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO movies (code, genre, trailer_id, description, full_url) VALUES (?, ?, ?, ?, ?)", 
                         (data['code'], data['genre'], data['trailer'], data['description'], data['full_url']))
        await db.commit()

async def db_delete_movie(code):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM movies WHERE code=?", (code,))
        await db.commit()

async def db_add_channel(channel_id, url):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT OR REPLACE INTO channels (channel_id, url) VALUES (?, ?)", (channel_id, url))
        await db.commit()

async def db_delete_channel(channel_id):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM channels WHERE channel_id = ?", (channel_id,))
        await db.commit()

async def db_get_channels():
    async with aiosqlite.connect(DB_NAME) as db:
        return await (await db.execute("SELECT channel_id, url FROM channels")).fetchall()

async def db_set_welcome(text):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE texts SET welcome_text = ? WHERE id = 1", (text,))
        await db.commit()

async def db_get_welcome():
    async with aiosqlite.connect(DB_NAME) as db:
        res = await (await db.execute("SELECT welcome_text FROM texts WHERE id=1")).fetchone()
        return res[0]

# ==========================================
# 🎹 КЛАВИАТУРЫ
# ==========================================
def admin_kb():
    kb = [
        [KeyboardButton(text="📊 Statistika"), KeyboardButton(text="📝 Matnlar")],
        [KeyboardButton(text="🎬 Kino qo'shish"), KeyboardButton(text="🗑 Kino o'chirsh")],
        [KeyboardButton(text="👤 Adminlar"), KeyboardButton(text="💬 Kanallar")],
        [KeyboardButton(text="🔴 Blocklash"), KeyboardButton(text="🟢 Blockdan olish")],
        [KeyboardButton(text="✍️ Post xabar"), KeyboardButton(text="📨 Forward xabar")],
        [KeyboardButton(text="⬇️ Panelni yopish")]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def cancel_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❌ Bekor qilish")]], resize_keyboard=True)

def channels_managment_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="➕ Kanal qo'shish"), KeyboardButton(text="➖ Kanal o'chirish")],
        [KeyboardButton(text="⬅️ Orqaga")]
    ], resize_keyboard=True)

async def get_check_sub_kb():
    channels = await db_get_channels()
    kb = []
    for ch_id, url in channels:
        kb.append([InlineKeyboardButton(text="➕ A'zo bo'lish", url=url)])
    kb.append([InlineKeyboardButton(text="✅ Obunani tekshirish", callback_data="check_sub")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

# ==========================================
# 🔄 FSM STATES
# ==========================================
class AdminState(StatesGroup):
    add_movie_code = State()
    add_movie_genre = State()
    add_movie_trailer = State()
    add_movie_desc = State()
    add_movie_url = State()
    del_movie = State()
    
    add_channel_id = State()
    add_channel_url = State()
    del_channel_id = State()
    
    ban_user = State()
    unban_user = State()
    
    broadcast_msg = State()
    
    edit_welcome = State()

# ==========================================
# 🛠 ПРОВЕРКА ПОДПИСКИ
# ==========================================
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

async def is_subscribed(user_id):
    channels = await db_get_channels()
    if not channels: return True
    for ch_id, url in channels:
        try:
            member = await bot.get_chat_member(chat_id=ch_id, user_id=user_id)
            if member.status in ['left', 'kicked']: return False
        except TelegramBadRequest: pass # Если бот не админ или канал удален
        except Exception: pass
    return True

# ==========================================
# 📩 ХЕНДЛЕРЫ
# ==========================================

# --- START ---
@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    await db_add_user(message.from_user.id, message.from_user.username)
    if await db_get_user_status(message.from_user.id):
        await message.answer("🚫 Siz bloklangansiz.")
        return
    if not await is_subscribed(message.from_user.id):
        text = "⚠️ <b>Botdan foydalanish uchun quyidagi kanallarga a'zo bo'ling:</b>"
        await message.answer(text, parse_mode="HTML", reply_markup=await get_check_sub_kb())
        return
    welcome = await db_get_welcome()
    await message.answer(welcome, reply_markup=ReplyKeyboardRemove())

@dp.callback_query(F.data == "check_sub")
async def on_check_sub(callback: types.CallbackQuery):
    if await is_subscribed(callback.from_user.id):
        await callback.message.delete()
        welcome = await db_get_welcome()
        await callback.message.answer(f"✅ <b>Obuna tasdiqlandi!</b>\n\n{welcome}", parse_mode="HTML")
    else:
        await callback.answer("❌ Hali hamma kanallarga a'zo bo'lmadingiz!", show_alert=True)

# --- PANEL ---
@dp.message(Command("panel"))
async def cmd_panel(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.clear()
        await message.answer("👮‍♂️ Admin panel:", reply_markup=admin_kb())

@dp.message(F.text == "❌ Bekor qilish")
async def cancel_all(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.clear()
        await message.answer("Bekor qilindi.", reply_markup=admin_kb())

@dp.message(F.text == "⬇️ Panelni yopish")
async def close_panel(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.clear()
        await message.answer("Panel yopildi.", reply_markup=ReplyKeyboardRemove())

# --- KANALLAR ---
@dp.message(F.text == "💬 Kanallar")
async def channels_menu(message: types.Message):
    if message.from_user.id == ADMIN_ID:
        channels = await db_get_channels()
        text = "📢 <b>Ulangan kanallar:</b>\n\n"
        for ch in channels:
            text += f"🆔 <code>{ch[0]}</code>\n🔗 {ch[1]}\n\n"
        await message.answer(text if channels else "Kanallar yo'q.", parse_mode="HTML", reply_markup=channels_managment_kb())

@dp.message(F.text == "⬅️ Orqaga")
async def go_back(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.clear()
        await message.answer("Bosh menyu", reply_markup=admin_kb())

@dp.message(F.text == "➕ Kanal qo'shish")
async def add_ch_step1(message: types.Message, state: FSMContext):
    await state.set_state(AdminState.add_channel_id)
    await message.answer("1️⃣ Kanal ID (masalan: -100...):", reply_markup=cancel_kb())

@dp.message(AdminState.add_channel_id)
async def add_ch_step2(message: types.Message, state: FSMContext):
    await state.update_data(id=message.text)
    await state.set_state(AdminState.add_channel_url)
    await message.answer("2️⃣ Kanal ssilkasi (Link):")

@dp.message(AdminState.add_channel_url)
async def add_ch_finish(message: types.Message, state: FSMContext):
    data = await state.get_data()
    await db_add_channel(data['id'], message.text)
    await state.clear()
    await message.answer("✅ Kanal qo'shildi!", reply_markup=channels_managment_kb())

@dp.message(F.text == "➖ Kanal o'chirish")
async def del_ch_step1(message: types.Message, state: FSMContext):
    await state.set_state(AdminState.del_channel_id)
    await message.answer("🗑 O'chiriladigan kanal ID:", reply_markup=cancel_kb())

@dp.message(AdminState.del_channel_id)
async def del_ch_finish(message: types.Message, state: FSMContext):
    await db_delete_channel(message.text)
    await state.clear()
    await message.answer("✅ Kanal o'chirildi.", reply_markup=channels_managment_kb())

# --- BLOCKLASH ---
@dp.message(F.text == "🔴 Blocklash")
async def ban_start(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.set_state(AdminState.ban_user)
        await message.answer("🚫 User ID yuboring:", reply_markup=cancel_kb())

@dp.message(AdminState.ban_user)
async def ban_process(message: types.Message, state: FSMContext):
    try:
        uid = int(message.text)
        await db_ban_user(uid, True)
        await state.clear()
        await message.answer(f"✅ {uid} bloklandi.", reply_markup=admin_kb())
    except: await message.answer("ID raqam bo'lishi kerak.")

@dp.message(F.text == "🟢 Blockdan olish")
async def unban_start(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.set_state(AdminState.unban_user)
        await message.answer("🔓 User ID yuboring:", reply_markup=cancel_kb())

@dp.message(AdminState.unban_user)
async def unban_process(message: types.Message, state: FSMContext):
    try:
        uid = int(message.text)
        await db_ban_user(uid, False)
        await state.clear()
        await message.answer(f"✅ {uid} blokdan olindi.", reply_markup=admin_kb())
    except: await message.answer("ID raqam bo'lishi kerak.")

# --- RASSYLKA (POST / FORWARD) ---
@dp.message(F.text.in_({"✍️ Post xabar", "📨 Forward xabar"}))
async def start_broadcast(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.clear()
        is_forward = (message.text == "📨 Forward xabar")
        await state.update_data(is_forward=is_forward)
        text = "Forward qiling:" if is_forward else "xabarni yuboring:"
        await state.set_state(AdminState.broadcast_msg)
        await message.answer(f"📢 Tarqatiladigan {text}", reply_markup=cancel_kb())

@dp.message(AdminState.broadcast_msg)
async def process_broadcast(message: types.Message, state: FSMContext):
    data = await state.get_data()
    is_fwd = data['is_forward']
    users = await db_get_all_users()
    
    count, blocked = 0, 0
    wait = await message.answer("⏳ Yuborilmoqda...")
    
    for user in users:
        user_id = user[0]
        try:
            if is_fwd: await message.forward(chat_id=user_id)
            else: await message.copy_to(chat_id=user_id)
            count += 1
            await asyncio.sleep(0.05)
        except TelegramForbiddenError: blocked += 1
        except Exception: pass
    
    await wait.delete()
    await state.clear()
    await message.answer(f"✅ Tugadi.\n➕ Yetib bordi: {count}\n🚫 Bloklagan: {blocked}", reply_markup=admin_kb())

# --- MATNLAR ---
@dp.message(F.text == "📝 Matnlar")
async def edit_text_start(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        curr = await db_get_welcome()
        await state.set_state(AdminState.edit_welcome)
        await message.answer(f"Hozirgi matn:\n\n<i>{curr}</i>\n\nYangi matnni yuboring:", parse_mode="HTML", reply_markup=cancel_kb())

@dp.message(AdminState.edit_welcome)
async def edit_text_finish(message: types.Message, state: FSMContext):
    await db_set_welcome(message.text)
    await state.clear()
    await message.answer("✅ Matn o'zgartirildi.", reply_markup=admin_kb())

# --- KINO QO'SHISH ---
@dp.message(F.text == "🎬 Kino qo'shish")
async def add_m_start(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.set_state(AdminState.add_movie_code)
        await message.answer("Kino KODI:", reply_markup=cancel_kb())

@dp.message(AdminState.add_movie_code)
async def add_m_code(message: types.Message, state: FSMContext):
    await state.update_data(code=message.text)
    await state.set_state(AdminState.add_movie_genre)
    await message.answer("JANRI:")

@dp.message(AdminState.add_movie_genre)
async def add_m_genre(message: types.Message, state: FSMContext):
    await state.update_data(genre=message.text)
    await state.set_state(AdminState.add_movie_trailer)
    await message.answer("TREYLER (Video):")

@dp.message(AdminState.add_movie_trailer, F.video)
async def add_m_trailer(message: types.Message, state: FSMContext):
    await state.update_data(trailer=message.video.file_id)
    await state.set_state(AdminState.add_movie_desc)
    await message.answer("TAVSIF (Opisaniya):")

@dp.message(AdminState.add_movie_desc)
async def add_m_desc(message: types.Message, state: FSMContext):
    await state.update_data(description=message.text)
    await state.set_state(AdminState.add_movie_url)
    await message.answer("TO'LIQ KINO SSILKASI (URL):")

@dp.message(AdminState.add_movie_url)
async def add_m_finish(message: types.Message, state: FSMContext):
    await state.update_data(full_url=message.text)
    data = await state.get_data()
    await db_save_movie(data)
    await state.clear()
    await message.answer(f"✅ Kino {data['code']} saqlandi!", reply_markup=admin_kb())

# --- KINO O'CHIRISH ---
@dp.message(F.text == "🗑 Kino o'chirsh")
async def del_m_start(message: types.Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await state.set_state(AdminState.del_movie)
        await message.answer("Kino kodini yuboring:", reply_markup=cancel_kb())

@dp.message(AdminState.del_movie)
async def del_m_finish(message: types.Message, state: FSMContext):
    await db_delete_movie(message.text)
    await state.clear()
    await message.answer("🗑 O'chirildi.", reply_markup=admin_kb())

# --- STATISTIKA ---
@dp.message(F.text == "📊 Statistika")
async def show_stats(message: types.Message):
    if message.from_user.id == ADMIN_ID:
        async with aiosqlite.connect(DB_NAME) as db:
            uc = (await (await db.execute("SELECT COUNT(*) FROM users")).fetchone())[0]
            mc = (await (await db.execute("SELECT COUNT(*) FROM movies")).fetchone())[0]
            bc = (await (await db.execute("SELECT COUNT(*) FROM users WHERE is_blocked=1")).fetchone())[0]
        await message.answer(f"👥 Users: {uc}\n🚫 Blocked: {bc}\n🎬 Movies: {mc}")

@dp.message(F.text == "👤 Adminlar")
async def show_admins(message: types.Message):
    if message.from_user.id == ADMIN_ID:
        await message.answer(f"👮‍♂️ Admin ID: <code>{ADMIN_ID}</code>", parse_mode="HTML")

# --- ПОИСК КИНО (USER) ---
@dp.message(F.text)
async def user_search(message: types.Message):
    # Игнорируем кнопки админа
    if message.from_user.id == ADMIN_ID:
        if message.text in ["📊 Statistika", "📝 Matnlar", "🎬 Kino qo'shish", "🗑 Kino o'chirsh", "👤 Adminlar", "💬 Kanallar", "🔴 Blocklash", "🟢 Blockdan olish", "⬇️ Panelni yopish", "✍️ Post xabar", "📨 Forward xabar", "➕ Kanal qo'shish", "➖ Kanal o'chirish", "⬅️ Orqaga"]:
            return

    if await db_get_user_status(message.from_user.id): return
    if not await is_subscribed(message.from_user.id):
        text = "⚠️ <b>Kino ko'rish uchun quyidagi kanallarga a'zo bo'ling:</b>"
        await message.answer(text, parse_mode="HTML", reply_markup=await get_check_sub_kb())
        return

    code = message.text.strip()
    async with aiosqlite.connect(DB_NAME) as db:
        res = await (await db.execute("SELECT * FROM movies WHERE code=?", (code,))).fetchone()
    
    if res:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="▶️ To'liq videoni ko'rish", url=res[4])]])
        caption = f"🎬 <b>Kino:</b> {code}\n🎭 <b>Janr:</b> {res[1]}\n\n📜 {res[3]}"
        try: await message.answer_video(video=res[2], caption=caption, parse_mode="HTML", reply_markup=kb)
        except: await message.answer(f"📹 <b>Kino topildi!</b>\n\n{caption}", parse_mode="HTML", reply_markup=kb)
    else:
        if not message.text.startswith("/"):
            await message.answer("❌ Bunday kodli kino topilmadi.")

# --- RUN ---
async def main():
    await init_db()
    print("Bot ishga tushdi (FULL VERSION)...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        if sys.platform == "win32": asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(main())
    except: pass