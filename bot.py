import asyncio
import logging
import aiosqlite
from datetime import datetime
from aiogram import Bot, Dispatcher, F, html
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest

# ==========================================
# ⚙️ TIZIM KONFIGURATSIYASI
# ==========================================
BOT_TOKEN = "8992746911:AAEFgZWfdYgenApxTU3WXRbUEdjY7usKRtY"
ADMIN_ID = 7780311319
DB_FILE = "sofobuna.db"
CARD_NUMBER = "8600 1234 5678 9012"  # Admin plastik kartasi

# Moliyaviy va Bozor Limitlari
MAX_PRICE_LIMIT = 500  # 1 obunachi uchun maksimal narx
MIN_PRICE_LIMIT = 50   # 1 obunachi uchun minimal narx
ADMIN_COMMISSION = 10  # Tizim komissiyasi (%)
REFERRAL_BONUS = 200   # Referal uchun bonus (so'm)
MIN_WITHDRAW = 200000  # Minimal yechish summasi

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ==========================================
# 🗂 FSM HOLATLAR BOSQICHLARI
# ==========================================
class RegisterSteps(StatesGroup):
    waiting_for_name = State()
    waiting_for_phone = State()
    waiting_for_region = State()

class OrderSteps(StatesGroup):
    waiting_for_link = State()
    waiting_for_price = State()
    waiting_for_count = State()

class WalletSteps(StatesGroup):
    waiting_for_deposit_amount = State()
    waiting_for_receipt = State()

class AdminSteps(StatesGroup):
    waiting_for_broadcast = State()
    waiting_for_add_balance = State()
    waiting_for_rem_balance = State()
    waiting_for_freeze = State()
    waiting_for_unfreeze = State()
    waiting_for_reject_reason = State()

class ScreenshotSteps(StatesGroup):
    waiting_for_photo = State()

# ==========================================
# 🗄 BAZA STRUKTURASI
# ==========================================
async def init_db():
    async with aiosqlite.connect(DB_FILE) as db:
        # Tizim yangilanishi uchun eski jadvallarni drop qilamiz
        await db.execute("DROP TABLE IF EXISTS users")
        await db.execute("DROP TABLE IF EXISTS tasks")
        await db.execute("DROP TABLE IF EXISTS reports")
        
        await db.execute("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                name TEXT, phone TEXT, region TEXT,
                balance INTEGER DEFAULT 0,
                frozen_balance INTEGER DEFAULT 0,
                referrer_id INTEGER DEFAULT 0,
                status TEXT DEFAULT 'active'
            )
        """)
        await db.execute("""
            CREATE TABLE tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                advertiser_id INTEGER,
                platform TEXT, link TEXT, tg_chat_id TEXT,
                per_price INTEGER, total_count INTEGER,
                left_count INTEGER, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER, task_id INTEGER,
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, task_id)
            )
        """)
        await db.commit()

# ==========================================
# 🎛 KLAVIATURALAR TIZIMI
# ==========================================
def main_menu(user_id: int):
    kb = [
        [KeyboardButton(text="💰 Pul ishlash (Vazifalar)"), KeyboardButton(text="📢 Reklama berish (Zakaz)")],
        [KeyboardButton(text="👤 Kabinet / Balans"), KeyboardButton(text="💳 Hamyon (To'lovlar)")],
    ]
    if user_id == ADMIN_ID:
        kb.append([KeyboardButton(text="📊 Admin Panel")])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

# ==========================================
# 🚀 START VA RO'YXATDAN O'TISH (REFERAL BILAN)
# ==========================================
@dp.message(F.text.startswith("/start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    
    # Referal ID ni aniqlash (/start 1234567)
    args = message.text.split()
    referrer_id = 0
    if len(args) > 1 and args[1].isdigit():
        referrer_id = int(args[1])
        if referrer_id == message.from_user.id:
            referrer_id = 0

    async with aiosqlite.connect(DB_FILE) as db:
        cursor = await db.execute("SELECT name FROM users WHERE id = ?", (message.from_user.id,))
        user = await cursor.fetchone()
        
    if user:
        return await message.answer("👋 Xush kelibsiz! Asosiy menyudan foydalanishingiz mumkin:", reply_markup=main_menu(message.from_user.id))
        
    await state.update_data(referrer_id=referrer_id)
    await message.answer("👋 Assalomu alaykum! Tizimdan foydalanish uchun ro'yxatdan o'ting.\n\n✍️ Ism va familiyangizni kiriting:")
    await state.set_state(RegisterSteps.waiting_for_name)

@dp.message(RegisterSteps.waiting_for_name)
async def reg_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📱 Kontaktni ulash", request_contact=True)]], resize_keyboard=True)
    await message.answer("📞 Telefon raqamingizni yuboring yoki quyidagi tugmani bosing:", reply_markup=kb)
    await state.set_state(RegisterSteps.waiting_for_phone)

@dp.message(RegisterSteps.waiting_for_phone)
async def reg_phone(message: Message, state: FSMContext):
    phone = message.contact.phone_number if message.contact else message.text
    await state.update_data(phone=phone)
    await message.answer("🇺🇿 Qaysi viloyat yoki hududdansiz? (Masalan: Andijon):", reply_markup=ReplyKeyboardMarkup(keyboard=[[]], remove_keyboard=True))
    await state.set_state(RegisterSteps.waiting_for_region)

@dp.message(RegisterSteps.waiting_for_region)
async def reg_region(message: Message, state: FSMContext):
    data = await state.get_data()
    user_id = message.from_user.id
    ref_id = data.get('referrer_id', 0)
    
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute(
            "INSERT INTO users (id, name, phone, region, referrer_id) VALUES (?, ?, ?, ?, ?)",
            (user_id, data['name'], data['phone'], message.text, ref_id)
        )
        if ref_id > 0:
            # Taklif qilgan odamga bonus taqdim etish
            await db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (REFERRAL_BONUS, ref_id))
            try:
                await bot.send_message(chat_id=ref_id, text=f"🎉 Taklif qilgan do'stingiz ro'yxatdan o'tdi! Balansingizga {REFERRAL_BONUS} so'm qo'shildi.")
            except: pass
            
        await db.commit()
        
    await state.clear()
    await message.answer("🎉 Ro'yxatdan muvaffaqiyatli o'tdingiz! Balansingiz: 0 so'm", reply_markup=main_menu(user_id))

# ==========================================
# 💰 PUL ISHLASH (LIMITLAR VA ANTI-CHEAT BILAN)
# ==========================================
@dp.message(F.text == "💰 Pul ishlash (Vazifalar)")
async def list_tasks(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    
    async with aiosqlite.connect(DB_FILE) as db:
        # Muzlatilgan holatni tekshirish
        u_cur = await db.execute("SELECT status FROM users WHERE id = ?", (user_id,))
        u_row = await u_cur.fetchone()
        if u_row and u_row[0] == 'frozen':
            return await message.answer("🔒 Hisobingiz admin tomonidan muzlatilgan! Vazifa bajara olmaysiz.")

        # Kunlik va Oylik limitlarni hisoblash
        c_daily = await db.execute("SELECT COUNT(*) FROM reports WHERE user_id = ? AND DATE(created_at) = DATE('now')", (user_id,))
        daily_count = (await c_daily.fetchone())[0]
        
        c_month = await db.execute("SELECT COUNT(*) FROM reports WHERE user_id = ? AND STRFTIME('%Y-%m', created_at) = STRFTIME('%Y-%m', 'now')", (user_id,))
        monthly_count = (await c_month.fetchone())[0]

        if daily_count >= 3:
            return await message.answer("❌ Kunlik limitga yetdingiz! 1 kunda faqat 3 ta ish bajarish mumkin.")
        if monthly_count >= 450:
            return await message.answer("❌ Oylik limitga yetdingiz! 1 oyda faqat 450 ta ish bajarish mumkin.")

        # Avval bajarilmagan, faol, eng qimmat va eng yangi vazifalarni chiqarish
        cursor = await db.execute("""
            SELECT id, platform, link, per_price FROM tasks 
            WHERE left_count > 0 AND id NOT IN (SELECT task_id FROM reports WHERE user_id = ?)
            ORDER BY per_price DESC, id DESC LIMIT 10
        """, (user_id,))
        tasks = await cursor.fetchall()

    if not tasks:
        return await message.answer("🤷‍♂️ Hozircha siz bajarmagan yangi vazifalar mavjud emas.")

    await message.answer(f"👇 Vazifalar ro'yxati (Bugun bajardingiz: {daily_count}/3 ta):")
    for task_id, platform, link, per_price in tasks:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔗 Kanal/Sahifaga o'tish", url=link)],
            [InlineKeyboardButton(text="✅ Obunani tekshirish", callback_data=f"check_{platform}_{task_id}")]
        ])
        await message.answer(f"🌐 Tarmoq: {platform.upper()}\n💰 Sizga to'lanadi: {per_price} so'm", reply_markup=kb)

@dp.callback_query(F.data.startswith("check_"))
async def check_task(callback: CallbackQuery, state: FSMContext):
    _, platform, task_id = callback.data.split("_")
    task_id = int(task_id)
    user_id = callback.from_user.id
    
    async with aiosqlite.connect(DB_FILE) as db:
        cursor = await db.execute("SELECT tg_chat_id, per_price FROM tasks WHERE id = ?", (task_id,))
        task = await cursor.fetchone()

    if not task:
        return await callback.answer("Vazifa topilmadi!", show_alert=True)

    tg_chat_id, per_price = task

    # TELEGRAM UCHUN AVTOMATIK TEKSHIRISH (REAL MANTIQLI)
    if platform == "telegram":
        if not tg_chat_id:
            return await callback.answer("⚠️ Ushbu kanal uchun avtomat tekshiruv sozlanmagan, adminga xabar bering.", show_alert=True)
        try:
            member = await bot.get_chat_member(chat_id=tg_chat_id, user_id=user_id)
            if member.status in ['member', 'administrator', 'creator']:
                async with aiosqlite.connect(DB_FILE) as db:
                    # Reportga yozish (Dublicate oldini oladi UNIQUE cheklovi orqali)
                    await db.execute("INSERT INTO reports (user_id, task_id, status) VALUES (?, ?, 'approved')", (user_id, task_id))
                    await db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (per_price, user_id))
                    await db.execute("UPDATE tasks SET left_count = left_count - 1 WHERE id = ?", (task_id,))
                    await db.commit()
                await callback.message.edit_text("✅ Ajoyib! Obuna tasdiqlandi va hisobingizga pul o'tkazildi.")
            else:
                await callback.answer("❌ Siz hali kanalga obuna bo'lmagansiz!", show_alert=True)
        except TelegramBadRequest:
            await callback.answer("❌ Bot ushbu kanalda admin emas yoki kanal topilmadi. Avtomat tekshiruv imkonsiz.", show_alert=True)
        except Exception as e:
            await callback.answer(f"Xatolik yuz berdi: {str(e)}", show_alert=True)

    # INSTAGRAM VA YOUTUBE UCHUN MODERATSIYALI CHEK
    else:
        await state.update_data(task_id=task_id)
        await callback.message.answer("📸 Sahifaga obuna bo'lganingizni isbotlovchi skrinshot (rasm) yuklang:")
        await state.set_state(ScreenshotSteps.waiting_for_photo)
        await callback.answer()

@dp.message(ScreenshotSteps.waiting_for_photo, F.photo)
async def receive_screenshot(message: Message, state: FSMContext):
    data = await state.get_data()
    task_id = data['task_id']
    user_id = message.from_user.id
    await state.clear()

    async with aiosqlite.connect(DB_FILE) as db:
        try:
            await db.execute("INSERT INTO reports (user_id, task_id, status) VALUES (?, ?, 'pending')", (user_id, task_id))
            await db.commit()
        except aiosqlite.IntegrityError:
            return await message.answer("❌ Siz bu vazifa uchun allaqachon hisobot topshirgansiz!")

    await message.answer("⏳ Skrinshotingiz qabul qilindi va adminga moderatsiyaga yuborildi.")
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"scr_app_{user_id}_{task_id}"),
         InlineKeyboardButton(text="❌ Rad etish", callback_data=f"scr_rej_{user_id}_{task_id}")]
    ])
    
    await bot.send_photo(
        chat_id=ADMIN_ID,
        photo=message.photo[-1].file_id,
        caption=f"👤 **Yangi Vazifa Hisoboti (Skrinshot)**\n\n"
                f"Ishchi ID: `{user_id}`\n"
                f"Vazifa ID: `{task_id}`\n\n"
                f"Haqiqatdan obuna bo'lgan bo'lsa tasdiqlang:",
        reply_markup=kb
    )

# ==========================================
# 📢 REKLAMA BERISH (LIMITLAR VA KOMISSIYA)
# ==========================================
@dp.message(F.text == "📢 Reklama berish (Zakaz)")
async def order_reklama(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    
    async with aiosqlite.connect(DB_FILE) as db:
        c_daily = await db.execute("SELECT COUNT(*) FROM tasks WHERE advertiser_id = ? AND DATE(created_at) = DATE('now')", (user_id,))
        daily_orders = (await c_daily.fetchone())[0]
        
        c_month = await db.execute("SELECT COUNT(*) FROM tasks WHERE advertiser_id = ? AND STRFTIME('%Y-%m', created_at) = STRFTIME('%Y-%m', 'now')", (user_id,))
        monthly_orders = (await c_month.fetchone())[0]

    if daily_orders >= 3:
        return await message.answer("❌ Kunlik reklama berish limitingiz tugadi! (Kuniga maksimal 3 ta).")
    if monthly_orders >= 500:
        return await message.answer("❌ Oylik reklama berish limitingiz tugadi! (Oyiga maksimal 500 ta).")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Telegram", callback_data="order_telegram"),
         InlineKeyboardButton(text="YouTube", callback_data="order_youtube"),
         InlineKeyboardButton(text="Instagram", callback_data="order_instagram")]
    ])
    await message.answer("Qaysi ijtimoiy tarmoq uchun reklama buyurtma qilmoqchisiz?", reply_markup=kb)

@dp.callback_query(F.data.startswith("order_"))
async def order_plat(callback: CallbackQuery, state: FSMContext):
    platform = callback.data.split("_")[1]
    await state.update_data(platform=platform)
    
    text = f"🔗 {platform.capitalize()} havolasini (link) jo'nating:"
    if platform == "telegram":
        text += "\n\n⚠️ *Diqqat:* Agar avtomat tekshiruv ishlashini xohlasangiz, botni kanalingizga admin qiling va kanal ID sini ham link bilan birga yuboring (Masalan: `https://t.me/kanal -10012345678`):"
        
    await callback.message.edit_text(text, parse_mode="Markdown")
    await state.set_state(OrderSteps.waiting_for_link)

@dp.message(OrderSteps.waiting_for_link)
async def order_link(message: Message, state: FSMContext):
    parts = message.text.split()
    link = parts[0]
    tg_chat_id = parts[1] if len(parts) > 1 else ""
    
    await state.update_data(link=link, tg_chat_id=tg_chat_id)
    await message.answer(f"💰 1 ta obunachi uchun necha so'm to'laysiz?\n(Minimal: {MIN_PRICE_LIMIT} so'm, Maksimal: {MAX_PRICE_LIMIT} so'm):")
    await state.set_state(OrderSteps.waiting_for_price)

@dp.message(OrderSteps.waiting_for_price)
async def order_price(message: Message, state: FSMContext):
    try:
        price = int(message.text)
    except ValueError:
        return await message.answer("🔢 Iltimos, raqam kiriting:")

    if price < MIN_PRICE_LIMIT or price > MAX_PRICE_LIMIT:
        return await message.answer(f"❌ Narx belgilangan me'yordan tashqarida! \nQayta kiriting ({MIN_PRICE_LIMIT} - {MAX_PRICE_LIMIT} so'm):")

    await state.update_data(per_price=price)
    await message.answer("🔢 Jami nechta obunachi buyurtma qilmoqchisiz?")
    await state.set_state(OrderSteps.waiting_for_count)

@dp.message(OrderSteps.waiting_for_count)
async def order_count(message: Message, state: FSMContext):
    try:
        count = int(message.text)
    except ValueError:
        return await message.answer("🔢 Iltimos, raqam kiriting:")
        
    data = await state.get_data()
    await state.clear()
    
    per_price = data['per_price']
    advertiser_cost = per_price + (per_price * ADMIN_COMMISSION // 100)
    total_cost = advertiser_cost * count
    
    async with aiosqlite.connect(DB_FILE) as db:
        cursor = await db.execute("SELECT balance FROM users WHERE id = ?", (message.from_user.id,))
        balance = (await cursor.fetchone())[0]
        
        if balance < total_cost:
            return await message.answer(f"❌ Mablag' yetarli emas! Tizim komissiyasi (10%) bilan jami: {total_cost} so'm kerak. Balansingiz: {balance} so'm.")
            
        await db.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (total_cost, message.from_user.id))
        await db.execute(
            "INSERT INTO tasks (advertiser_id, platform, link, tg_chat_id, per_price, total_count, left_count) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (message.from_user.id, data['platform'], data['link'], data['tg_chat_id'], per_price, count, count)
        )
        await db.commit()
        
    await message.answer(f"✅ Reklamangiz qabul qilindi va tizimga eng yuqori reyting bilan joylashtirildi!")

# ==========================================
# 💳 HAMYON TIZIMI (CHEK SO'RASH VA MUDDATLAR)
# ==========================================
@dp.message(F.text == "💳 Hamyon (To'lovlar)")
async def wallet_menu(message: Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📥 Hisobni to'ldirish", callback_data="wallet_deposit"),
         InlineKeyboardButton(text="📤 Pulni yechib olish", callback_data="wallet_withdraw")]
    ])
    await message.answer("💳 Hamyon bo'limi. Quyidagi operatsiyalardan birini tanlang:", reply_markup=kb)

@dp.callback_query(F.data == "wallet_deposit")
async def deposit_init(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("📥 Balansni necha so'mga to'ldirmoqchisiz? (Faqat raqam):")
    await state.set_state(WalletSteps.waiting_for_deposit_amount)
    await callback.answer()

@dp.message(WalletSteps.waiting_for_deposit_amount)
async def deposit_amount(message: Message, state: FSMContext):
    try:
        amount = int(message.text)
        if amount <= 0: raise ValueError
    except ValueError:
        return await message.answer("🔢 Iltimos, to'g'ri summa kiriting:")

    await state.update_data(deposit_amount=amount)
    await message.answer(
        f"💳 **To'lov Tafsilotlari:**\n\n"
        f"Karta raqamimiz: `{CARD_NUMBER}`\n"
        f"O'tkaziladigan summa: **{amount} so'm**\n\n"
        f"📸 Pulni o'tkazgach, to'lov chekini (rasmini) shu yerga yuboring:",
        parse_mode="Markdown"
    )
    await state.set_state(WalletSteps.waiting_for_receipt)

@dp.message(WalletSteps.waiting_for_receipt, F.photo)
async def deposit_receipt(message: Message, state: FSMContext):
    data = await state.get_data()
    amount = data['deposit_amount']
    await state.clear()

    await message.answer("⏳ Chek adminga yuborildi. Balansingiz tez orada to'ldiriladi.")
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pay_app_{message.from_user.id}_{amount}"),
         InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pay_rej_{message.from_user.id}")]
    ])
    
    await bot.send_photo(
        chat_id=ADMIN_ID,
        photo=message.photo[-1].file_id,
        caption=f"💰 **Yangi To'lov So'rovi!**\n\n👤 Foydalanuvchi: `{message.from_user.id}`\n💵 Summa: **{amount} so'm**\n\nChekni tekshiring:",
        parse_mode="Markdown",
        reply_markup=kb
    )

@dp.callback_query(F.data == "wallet_withdraw")
async def withdraw_process(callback: CallbackQuery):
    current_day = datetime.now().day
    user_id = callback.from_user.id
    
    async with aiosqlite.connect(DB_FILE) as db:
        cursor = await db.execute("SELECT balance, frozen_balance FROM users WHERE id = ?", (user_id,))
        balance, frozen = await cursor.fetchone()

    # 4-5 sanada pullarni yechish uchun muzlatilgan balansga o'tkazish
    if current_day in [4, 5] and balance > 0:
        async with aiosqlite.connect(DB_FILE) as db:
            await db.execute("UPDATE users SET frozen_balance = frozen_balance + ?, balance = 0 WHERE id = ?", (balance, user_id))
            await db.commit()
        return await callback.message.answer("📥 Pullaringiz muvaffaqiyatli 'Muzlatilgan balans'ga o'tkazildi. Uni 21-22 sanada yechishingiz mumkin.")

    # 21-22 sanada pulni real yechish sharti
    if current_day in [21, 22]:
        if frozen >= MIN_WITHDRAW:
            # ANTI-CHEAT TIZIMI: Hamma bajargan kanallarini qayta tekshiruvdan o'tkazsa bo'ladi.
            await bot.send_message(chat_id=ADMIN_ID, text=f"💰 **Pul yechish so'rovi!**\n👤 User: `{user_id}`\n💵 Summa: {frozen} so'm.")
            async with aiosqlite.connect(DB_FILE) as db:
                await db.execute("UPDATE users SET frozen_balance = 0 WHERE id = ?", (user_id,))
                await db.commit()
            await callback.message.answer("✅ Yechish so'rovi qabul qilindi. 24 soat ichida kartangizga o'tkaziladi.")
        else:
            await callback.message.answer(f"❌ Balans yetarli emas. Minimal yechish summasi: {MIN_WITHDRAW} so'm. Sizda: {frozen} so'm bor.")
    else:
        await callback.message.answer("⏳ Hozir pul yechish vaqti emas. Pullar 4-5 sanada o'tkaziladi va 21-22 sanada yechib olinadi.")

# ==========================================
# 📊 SUPER ADMIN PANEL (BUNCHASINI BOSHQARISH)
# ==========================================
@dp.message(F.text == "📊 Admin Panel")
async def admin_panel(message: Message):
    if message.from_user.id != ADMIN_ID: return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Pul qo'shish", callback_data="adm_add_bal"), InlineKeyboardButton(text="➖ Pul ayirish", callback_data="adm_rem_bal")],
        [InlineKeyboardButton(text="🔒 Bloklash (Freeze)", callback_data="adm_freeze"), InlineKeyboardButton(text="🔓 Blokdan ochish", callback_data="adm_unfreeze")],
        [InlineKeyboardButton(text="📢 Barchaga xabar yuborish", callback_data="adm_broadcast")]
    ])
    
    async with aiosqlite.connect(DB_FILE) as db:
        c_users = await db.execute("SELECT COUNT(*) FROM users")
        t_users = (await c_users.fetchone())[0]
        c_income = await db.execute("SELECT SUM(per_price * 0.1) FROM tasks") # 10% Lik sof admin foydasi zaxirasi
        t_income = (await c_income.fetchone())[0] or 0

    await message.answer(
        f"🛠 **SofObuna Super Admin boshqaruv paneli:**\n\n"
        f"👥 Tizimda jami odamlar: **{t_users} ta**\n"
        f"📊 Botning jami sof komissiya daromadi: **{t_income} so'm**",
        parse_mode="Markdown",
        reply_markup=kb
    )

# MODERATSIYA CALLBACK QO'NG'IROQLARI
@dp.callback_query(F.data.startswith("scr_app_"))
async def approve_screenshot(callback: CallbackQuery):
    _, _, uid, tid = callback.data.split("_")
    uid, tid = int(uid), int(tid)
    
    async with aiosqlite.connect(DB_FILE) as db:
        cursor = await db.execute("SELECT per_price FROM tasks WHERE id = ?", (tid,))
        task = await cursor.fetchone()
        if task:
            await db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (task[0], uid))
            await db.execute("UPDATE tasks SET left_count = left_count - 1 WHERE id = ?", (tid,))
            await db.execute("UPDATE reports SET status = 'approved' WHERE id = ?", (tid,))
            await db.commit()
            
    try: await bot.send_message(chat_id=uid, text=f"✅ Hisobotingiz tasdiqlandi! Balansingizga {task[0]} so'm qo'shildi.")
    except: pass
    await callback.message.edit_caption(caption="✅ Skrinshot tasdiqlandi!")

@dp.callback_query(F.data.startswith("scr_rej_"))
async def reject_screenshot(callback: CallbackQuery, state: FSMContext):
    _, _, uid, tid = callback.data.split("_")
    await state.update_data(rej_uid=int(uid), rej_tid=int(tid), callback_msg=callback.message)
    await callback.message.answer("✍️ Rad etish sababini yozing:")
    await state.set_state(AdminSteps.waiting_for_reject_reason)
    await callback.answer()

@dp.message(AdminSteps.waiting_for_reject_reason)
async def reason_received(message: Message, state: FSMContext):
    data = await state.get_data()
    uid = data['rej_uid']
    tid = data['rej_tid']
    c_msg = data['callback_msg']
    await state.clear()

    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("DELETE FROM reports WHERE user_id = ? AND task_id = ?", (uid, tid))
        await db.commit()

    try: await bot.send_message(chat_id=uid, text=f"❌ Skrinshotingiz rad etildi.\n⚠️ Sabab: {message.text}")
    except: pass
    
    await c_msg.edit_caption(caption=f"❌ Rad etildi. Sabab: {message.text}")
    await message.answer("Tugallandi.")

# TO'LOV CHEKLARINI BAJARISH
@dp.callback_query(F.data.startswith("pay_app_"))
async def app_pay(callback: CallbackQuery):
    _, _, uid, amount = callback.data.split("_")
    uid, amount = int(uid), int(amount)
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, uid))
        await db.commit()
    try: await bot.send_message(chat_id=uid, text=f"🎉 Hisobingiz {amount} so'mga to'ldirildi!")
    except: pass
    await callback.message.edit_caption(caption="✅ To'lov tasdiqlandi.")

@dp.callback_query(F.data.startswith("pay_rej_"))
async def rej_pay(callback: CallbackQuery):
    uid = int(callback.data.split("_")[2])
    try: await bot.send_message(chat_id=uid, text="❌ Yuborgan to'lov chekingiz soxta deb topildi va rad etildi!")
    except: pass
    await callback.message.edit_caption(caption="❌ To'lov rad etildi.")

# ADMIN PANEL INTERFEKTI AMALLARI
@dp.callback_query(F.data.startswith("adm_"))
async def admin_actions(callback: CallbackQuery, state: FSMContext):
    action = callback.data
    if action == "adm_broadcast":
        await callback.message.answer("Xabar matnini kiriting:")
        await state.set_state(AdminSteps.waiting_for_broadcast)
    elif action == "adm_add_bal":
        await callback.message.answer("ID va summani kiriting (Masalan: 12345 50000):")
        await state.set_state(AdminSteps.waiting_for_add_balance)
    elif action == "adm_rem_bal":
        await callback.message.answer("ID va summani kiriting (Masalan: 12345 20000):")
        await state.set_state(AdminSteps.waiting_for_rem_balance)
    elif action == "adm_freeze":
        await callback.message.answer("Muzlatiladigan ID kiriting:")
        await state.set_state(AdminSteps.waiting_for_freeze)
    elif action == "adm_unfreeze":
        await callback.message.answer("Blokdan ochiladigan ID kiriting:")
        await state.set_state(AdminSteps.waiting_for_unfreeze)
    await callback.answer()

@dp.message(AdminSteps.waiting_for_broadcast)
async def adm_b(message: Message, state: FSMContext):
    await state.clear()
    async with aiosqlite.connect(DB_FILE) as db:
        c = await db.execute("SELECT id FROM users")
        users = await c.fetchall()
    for u in users:
        try: await bot.send_message(chat_id=u[0], text=message.text)
        except: pass
    await message.answer("Jo'natildi.")

@dp.message(AdminSteps.waiting_for_add_balance)
async def adm_add(message: Message, state: FSMContext):
    uid, amt = map(int, message.text.split())
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amt, uid))
        await db.commit()
    await message.answer("Bajarildi.")
    await state.clear()

@dp.message(AdminSteps.waiting_for_rem_balance)
async def adm_rem(message: Message, state: FSMContext):
    uid, amt = map(int, message.text.split())
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("UPDATE users SET balance = MAX(0, balance - ?) WHERE id = ?", (amt, uid))
        await db.commit()
    await message.answer("Bajarildi.")
    await state.clear()

@dp.message(AdminSteps.waiting_for_freeze)
async def adm_f(message: Message, state: FSMContext):
    uid = int(message.text)
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("UPDATE users SET status = 'frozen' WHERE id = ?", (uid,))
        await db.commit()
    await message.answer("Muzlatildi.")
    await state.clear()

@dp.message(AdminSteps.waiting_for_unfreeze)
async def adm_un(message: Message, state: FSMContext):
    uid = int(message.text)
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("UPDATE users SET status = 'active' WHERE id = ?", (uid,))
        await db.commit()
    await message.answer("Ochildi.")
    await state.clear()

# ==========================================
# 👤 USER PROFILI (KABINET) QISMI
# ==========================================
@dp.message(F.text == "👤 Kabinet / Balans")
async def show_cabinet(message: Message):
    user_id = message.from_user.id
    ref_link = f"https://t.me/{(await bot.get_me()).username}?start={user_id}"
    
    async with aiosqlite.connect(DB_FILE) as db:
        cursor = await db.execute("SELECT balance, frozen_balance, status FROM users WHERE id = ?", (user_id,))
        row = await cursor.fetchone()
        balance, frozen, status = row if row else (0, 0, "active")
        status_text = "🔒 Muzlatilgan (Frozen)" if status == "frozen" else "👤 Faol"

    await message.answer(
        f"👤 {html.bold('Sizning profilingiz:')}\n\n"
        f"🆔 Telegram ID: {user_id}\n"
        f"📊 Holatingiz: {status_text}\n"
        f"💰 Asosiy balans: {html.bold(balance)} so'm\n"
        f"❄️ Muzlatilgan balans (Yechishga tayyor): {html.bold(frozen)} so'm\n\n"
        f"🔗 **Sizning referal havolangiz:**\n`{ref_link}`\n\n"
        f"_(Har bir taklif qilingan faol do'stingiz uchun {REFERRAL_BONUS} so'm taqdim etiladi)_",
        parse_mode="HTML"
    )

# ==========================================
# ⚙️ TIZIMNI ISHGA TUSHIRISH
# ==========================================
async def main():
    await init_db()
    print("🚀 SofObuna PRO 10/10 versiyasi muvaffaqiyatli ishga tushdi...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())