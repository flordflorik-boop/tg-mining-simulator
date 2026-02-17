import asyncio
import logging
import sqlite3
import random
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from aiogram import Bot, Dispatcher, Router, F, types
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder
from aiogram.types import (
    Message, CallbackQuery, ReplyKeyboardMarkup, 
    KeyboardButton, FSInputFile
)

# ==========================================
# 1. КОНФИГУРАЦИЯ И ДАННЫЕ
# ==========================================

# ⚠️ ВСТАВЬТЕ СЮДА СВОЙ ТОКЕН
import os

API_TOKEN = os.getenv("BOT_TOKEN")

if not API_TOKEN:
    API_TOKEN = "ТВОЙ_ТОКЕН"

ADMIN_PASSWORD = "Flord333"
START_BALANCE = 2000  # Стартовый баланс

# Список видеокарт
GPUS = [
    {"index": 0, "name": "GTX 1050 Ti", "price": 1000, "rate": 100},
    {"index": 1, "name": "GTX 1060 3GB", "price": 2000, "rate": 200},
    {"index": 2, "name": "GTX 1070", "price": 5000, "rate": 500},
    {"index": 3, "name": "RTX 2060", "price": 10000, "rate": 1000},
    {"index": 4, "name": "RTX 2080 Ti", "price": 15000, "rate": 1500},
    {"index": 5, "name": "RTX 3060", "price": 20000, "rate": 2000},
    {"index": 6, "name": "RTX 3080", "price": 30000, "rate": 3000},
    {"index": 7, "name": "A100", "price": 50000, "rate": 5000},
    {"index": 8, "name": "H100", "price": 150000, "rate": 15000},
    {"index": 9, "name": "L40", "price": 200000, "rate": 20000},
]

# Список товаров (Звезды)
STARS_SHOP = [
    {"amount": 15, "price": 100000},
    {"amount": 25, "price": 200000},
    {"amount": 50, "price": 350000},
    {"amount": 100, "price": 500000},
    {"amount": 1000, "price": 2000000},
]

# Логирование
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Инициализация бота
bot = Bot(token=API_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)


# ==========================================
# 2. БАЗА ДАННЫХ (SQLite)
# ==========================================

class Database:
    def __init__(self, db_file="mining_bot.db"):
        self.connection = sqlite3.connect(db_file)
        # Включаем доступ по названиям колонок (row['balance']) вместо индексов (row[3])
        self.connection.row_factory = sqlite3.Row 
        self.cursor = self.connection.cursor()
        self.create_tables()

    def create_tables(self):
        # Таблица пользователей
        self.cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                balance INTEGER DEFAULT {START_BALANCE},
                referrer_id INTEGER,
                referral_count INTEGER DEFAULT 0,
                last_bonus_date TEXT,
                bonus_streak INTEGER DEFAULT 0,
                last_activity TEXT,
                passed_captcha BOOLEAN DEFAULT 0
            )
        """)
        # Таблица видеокарт пользователей
        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_gpus (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                gpu_index INTEGER,
                quantity INTEGER,
                FOREIGN KEY(user_id) REFERENCES users(user_id)
            )
        """)
        # Таблица заявок на вывод
        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS withdraw_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                stars_amount INTEGER,
                status TEXT DEFAULT 'pending',
                created_at TEXT
            )
        """)
        self.connection.commit()

    def user_exists(self, user_id):
        result = self.cursor.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return bool(result)

    def add_user(self, user_id, username, referrer_id=None):
        if not self.user_exists(user_id):
            now = datetime.now().isoformat()
            # Явно вставляем стартовый баланс, чтобы избежать путаницы
            self.cursor.execute(
                "INSERT INTO users (user_id, username, balance, referrer_id, last_activity) VALUES (?, ?, ?, ?, ?)",
                (user_id, username, START_BALANCE, referrer_id, now)
            )
            # Логика рефералов
            if referrer_id:
                # Награда пригласившему
                self.cursor.execute("UPDATE users SET balance = balance + 5000, referral_count = referral_count + 1 WHERE user_id = ?", (referrer_id,))
                # Награда новичку (база + бонус 10000)
                self.cursor.execute("UPDATE users SET balance = balance + 10000 WHERE user_id = ?", (user_id,))
            
            self.connection.commit()

    def get_user(self, user_id):
        return self.cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

    def update_balance(self, user_id, amount):
        self.cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        self.connection.commit()

    def set_captcha_passed(self, user_id):
        self.cursor.execute("UPDATE users SET passed_captcha = 1 WHERE user_id = ?", (user_id,))
        self.connection.commit()

    def get_user_gpus(self, user_id):
        # Возвращает список строк
        return self.cursor.execute("SELECT gpu_index, quantity FROM user_gpus WHERE user_id = ?", (user_id,)).fetchall()

    def add_gpu(self, user_id, gpu_index):
        record = self.cursor.execute("SELECT quantity FROM user_gpus WHERE user_id = ? AND gpu_index = ?", (user_id, gpu_index)).fetchone()
        if record:
            self.cursor.execute("UPDATE user_gpus SET quantity = quantity + 1 WHERE user_id = ? AND gpu_index = ?", (user_id, gpu_index))
        else:
            self.cursor.execute("INSERT INTO user_gpus (user_id, gpu_index, quantity) VALUES (?, ?, 1)", (user_id, gpu_index))
        self.connection.commit()

    def update_last_activity(self, user_id):
        now = datetime.now().isoformat()
        self.cursor.execute("UPDATE users SET last_activity = ? WHERE user_id = ?", (now, user_id))
        self.connection.commit()

    def update_bonus(self, user_id, new_streak, last_date):
        self.cursor.execute("UPDATE users SET bonus_streak = ?, last_bonus_date = ? WHERE user_id = ?", (new_streak, last_date, user_id))
        self.connection.commit()

    def add_withdraw_request(self, user_id, stars_amount):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cursor.execute("INSERT INTO withdraw_requests (user_id, stars_amount, created_at) VALUES (?, ?, ?)", (user_id, stars_amount, now))
        self.connection.commit()

    def get_pending_requests(self):
        return self.cursor.execute("SELECT id, user_id, stars_amount FROM withdraw_requests WHERE status = 'pending'").fetchall()

    def update_request_status(self, req_id, status):
        self.cursor.execute("UPDATE withdraw_requests SET status = ? WHERE id = ?", (status, req_id))
        self.connection.commit()

db = Database()

# ==========================================
# 3. FSM (МАШИНЫ СОСТОЯНИЙ)
# ==========================================

class Registration(StatesGroup):
    solving_captcha = State()

class ShopStates(StatesGroup):
    browsing_gpus = State()
    browsing_stars = State()

class AdminStates(StatesGroup):
    waiting_for_password = State()
    in_panel = State()
    waiting_for_balance_data = State()

# ==========================================
# 4. ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ==========================================

def calculate_passive_income(user_id):
    user = db.get_user(user_id)
    if not user:
        return 0
    
    last_activity_str = user['last_activity']
    if not last_activity_str:
        db.update_last_activity(user_id)
        return 0

    last_activity = datetime.fromisoformat(last_activity_str)
    now = datetime.now()
    diff = now - last_activity
    hours_passed = diff.total_seconds() / 3600

    if hours_passed <= 0:
        return 0

    user_gpus = db.get_user_gpus(user_id)
    profit_per_hour = 0
    for row in user_gpus:
        profit_per_hour += GPUS[row['gpu_index']]["rate"] * row['quantity']
    
    income = int(hours_passed * profit_per_hour)
    
    if income > 0:
        db.update_balance(user_id, income)
        
    db.update_last_activity(user_id)
    return income

def get_total_profit_per_hour(user_id):
    user_gpus = db.get_user_gpus(user_id)
    profit = 0
    for row in user_gpus:
        profit += GPUS[row['gpu_index']]["rate"] * row['quantity']
    return profit

# ==========================================
# 5. КЛАВИАТУРЫ (REPLY - ВНИЗУ ЭКРАНА)
# ==========================================

def get_subscription_keyboard():
    # Кнопки подписки должны быть Inline (ссылки), но "Проверить" сделаем Reply для согласованности,
    # хотя обычно проверка тоже Inline. Оставим ссылки Inline, так как Reply кнопки не могут открывать ссылки напрямую.
    builder = InlineKeyboardBuilder()
    builder.button(text="1️⃣ Канал 1", url="https://t.me/FREEFARMSTAR")
    builder.button(text="2️⃣ Канал 2", url="https://t.me/+Mh_zXbNziLI3NzMx")
    builder.button(text="3️⃣ Канал 3", url="https://t.me/+6ygHmtQWOAkyNWRh")
    # Кнопка проверки внизу экрана
    return builder.as_markup()

def get_check_sub_reply_kb():
    # Специальная клавиатура для проверки
    kb = ReplyKeyboardBuilder()
    kb.button(text="✅ Я подписался")
    return kb.as_markup(resize_keyboard=True)

def get_main_menu():
    kb = ReplyKeyboardBuilder()
    kb.button(text="👤 Профиль")
    kb.button(text="🎮 Видеокарты")
    kb.button(text="💰 Бонус")
    kb.button(text="🛍️ Магазин")
    kb.adjust(2)
    return kb.as_markup(resize_keyboard=True)

def get_gpu_shop_keyboard():
    # Создаем Reply клавиатуру для покупки видеокарт
    builder = ReplyKeyboardBuilder()
    for gpu in GPUS:
        # Текст кнопки: "Купить GTX 1050 Ti"
        builder.button(text=f"Купить {gpu['name']}")
    builder.button(text="🔙 Назад")
    builder.adjust(2) # По 2 кнопки в ряд
    return builder.as_markup(resize_keyboard=True)

def get_stars_shop_keyboard():
    builder = ReplyKeyboardBuilder()
    for item in STARS_SHOP:
        builder.button(text=f"Купить {item['amount']} ⭐️")
    builder.button(text="🔙 Назад")
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)

def get_admin_keyboard():
    kb = ReplyKeyboardBuilder()
    kb.button(text="💰 Выдать баланс")
    kb.button(text="📦 Заявки на вывод")
    kb.button(text="🔙 Выход")
    kb.adjust(2)
    return kb.as_markup(resize_keyboard=True)

# ==========================================
# 6. HANDLERS: START & REGISTRATION
# ==========================================

@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    user_id = message.from_user.id
    
    if not db.user_exists(user_id):
        args = message.text.split()
        referrer_id = None
        if len(args) > 1:
            try:
                referrer_id = int(args[1])
                if referrer_id == user_id: 
                    referrer_id = None
            except ValueError:
                pass
        
        db.add_user(user_id, message.from_user.username, referrer_id)

    user = db.get_user(user_id)
    # Теперь обращаемся по имени колонки
    if user['passed_captcha']:
        await message.answer("С возвращением!", reply_markup=get_main_menu())
        return

    text = (
        "🤖 Добро пожаловать в Mining Bot!\n"
        "📢 Пожалуйста, подпишитесь на наши каналы, затем нажмите кнопку «Я подписался» внизу."
    )
    # Отправляем ссылки инлайн кнопками, а кнопку проверки - в клавиатуру
    await message.answer(text, reply_markup=get_subscription_keyboard())
    await message.answer("⬇️ Нажмите кнопку внизу для проверки:", reply_markup=get_check_sub_reply_kb())

@router.message(F.text == "✅ Я подписался")
async def check_subs_handler(message: Message, state: FSMContext):
    user_id = message.from_user.id
    
    is_subscribed = False
    try:
        member = await bot.get_chat_member(chat_id="@FREEFARMSTAR", user_id=user_id)
        if member.status in ["member", "administrator", "creator"]:
            is_subscribed = True
    except Exception as e:
        logger.error(f"Error checking sub: {e}")
        is_subscribed = False # Для теста можно поставить True

    if is_subscribed:
        a, b = random.randint(1, 30), random.randint(1, 30)
        res = a + b
        await state.update_data(captcha_result=res)
        await state.set_state(Registration.solving_captcha)
        await message.answer(f"🔒 Проверка на бота.\nРешите пример: {a} + {b} = ?", reply_markup=types.ReplyKeyboardRemove())
    else:
        await message.answer("❌ Вы не подписаны на первый канал! Подпишитесь и нажмите кнопку снова.")

@router.message(Registration.solving_captcha)
async def captcha_handler(message: Message, state: FSMContext):
    data = await state.get_data()
    correct_result = data.get("captcha_result")
    
    try:
        user_answer = int(message.text)
    except ValueError:
        user_answer = None
        
    if user_answer == correct_result:
        db.set_captcha_passed(message.from_user.id)
        await state.clear()
        
        welcome_text = (
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "🎉 Добро пожаловать в Mining Bot!\n"
            "Вы готовы начать зарабатывать.\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "💡 Вам доступны:\n"
            "• 👤 Профиль\n"
            "• 🎮 Видеокарты для майнинга\n"
            "• 💰 Ежедневные бонусы\n"
            "• 🛍️ Магазин звезд\n"
            "━━━━━━━━━━━━━━━━━━━━━"
        )
        await message.answer("Спасибо, доступ открыт!")
        await message.answer(welcome_text, reply_markup=get_main_menu())
    else:
        a, b = random.randint(1, 30), random.randint(1, 30)
        res = a + b
        await state.update_data(captcha_result=res)
        await message.answer(f"❌ Неверно. Решите новый пример: {a} + {b} = ?")

# ==========================================
# 7. HANDLERS: MAIN MENU
# ==========================================

@router.message(F.text == "🔙 Назад")
async def back_handler(message: Message, state: FSMContext):
    # Универсальная кнопка назад
    await state.clear()
    await message.answer("Главное меню:", reply_markup=get_main_menu())

@router.message(F.text == "👤 Профиль")
async def profile_handler(message: Message):
    user_id = message.from_user.id
    calculate_passive_income(user_id)
    user = db.get_user(user_id)
    
    # Теперь корректно берем данные по именам колонок
    balance = user['balance']
    referral_count = user['referral_count']
    
    user_gpus = db.get_user_gpus(user_id)
    total_gpus_count = sum([row['quantity'] for row in user_gpus])
    
    profit_per_hour = get_total_profit_per_hour(user_id)
    
    bot_username = (await bot.get_me()).username
    ref_link = f"https://t.me/{bot_username}?start={user_id}"
    
    text = (
        "👤 Ваш профиль:\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 {user_id}\n"
        f"💰 Баланс: {balance}₿\n"
        f"👥 Рефералов: {referral_count}\n"
        f"🎮 Видеокарт: {total_gpus_count}\n"
        f"📊 Суммарный доход: {profit_per_hour}₿/час\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔗 Ваша реферальная ссылка:\n{ref_link}\n\n"
        "💎 Бонусы за приглашение:\n"
        "✨ Вам: 5000₿\n"
        "✨ Другу: 10000₿"
    )
    await message.answer(text, disable_web_page_preview=True)

@router.message(F.text == "🎮 Видеокарты")
async def gpus_menu_handler(message: Message, state: FSMContext):
    user_id = message.from_user.id
    user_gpus_list = db.get_user_gpus(user_id)
    user_gpus = {row['gpu_index']: row['quantity'] for row in user_gpus_list}
    
    text = "🎮 Каталог видеокарт:\n━━━━━━━━━━━━━━━━━━━━━\n"
    
    for gpu in GPUS:
        idx = gpu['index']
        qty = user_gpus.get(idx, 0)
        text += (
            f"{idx+1}. {gpu['name']}\n"
            f"   💵 Цена: {gpu['price']}₿\n"
            f"   📈 Доход: {gpu['rate']}₿/час\n"
            f"   ✓ У вас: {qty} шт.\n\n"
        )
    text += "⬇️ Выберите видеокарту для покупки в меню ниже:"
    
    await state.set_state(ShopStates.browsing_gpus)
    await message.answer(text, reply_markup=get_gpu_shop_keyboard())

@router.message(ShopStates.browsing_gpus, F.text.startswith("Купить "))
async def buy_gpu_text_handler(message: Message):
    # Парсим название карты из текста кнопки "Купить GTX 1050 Ti"
    gpu_name = message.text[7:] # Отрезаем "Купить "
    
    # Ищем карту в списке
    gpu = next((g for g in GPUS if g['name'] == gpu_name), None)
    
    if not gpu:
        await message.answer("Неизвестная видеокарта.")
        return

    user_id = message.from_user.id
    user = db.get_user(user_id)
    balance = user['balance']
    
    user_gpus_list = db.get_user_gpus(user_id)
    user_gpus = {row['gpu_index']: row['quantity'] for row in user_gpus_list}
    current_qty = user_gpus.get(gpu['index'], 0)
    
    if current_qty >= 3:
        await message.answer(f"❌ У вас уже максимум (3 шт.) видеокарты {gpu['name']}!")
        return
    
    if balance < gpu['price']:
        await message.answer(f"❌ Недостаточно средств! Нужно {gpu['price']}₿, у вас {balance}₿.")
        return
    
    db.update_balance(user_id, -gpu['price'])
    db.add_gpu(user_id, gpu['index'])
    
    await message.answer(f"✅ Вы успешно купили {gpu['name']}!")

@router.message(F.text == "💰 Бонус")
async def bonus_handler(message: Message):
    user_id = message.from_user.id
    user = db.get_user(user_id)
    
    last_bonus_str = user['last_bonus_date']
    streak = user['bonus_streak']
    
    now = datetime.now()
    can_take = False
    
    if last_bonus_str is None:
        can_take = True
        streak = 1
    else:
        last_bonus_date = datetime.fromisoformat(last_bonus_str)
        delta = now - last_bonus_date
        
        if delta.days == 0 and now.day == last_bonus_date.day:
            await message.answer("❌ Бонус уже получен сегодня!")
            return
        elif delta.days == 1 or (delta.days == 0 and now.day != last_bonus_date.day):
            can_take = True
            streak += 1
        else:
            can_take = True
            streak = 1
            
    if can_take:
        reward = streak * 1000
        db.update_balance(user_id, reward)
        db.update_bonus(user_id, streak, now.isoformat())
        await message.answer(f"🎁 Вы получили бонус {reward}₿! День серии: {streak}.")

@router.message(F.text == "🛍️ Магазин")
async def shop_menu_handler(message: Message, state: FSMContext):
    text = (
        "🛍️ Магазин Telegram звезд:\n"
        "Выберите количество звезд для покупки в меню ниже:"
    )
    await state.set_state(ShopStates.browsing_stars)
    await message.answer(text, reply_markup=get_stars_shop_keyboard())

@router.message(ShopStates.browsing_stars, F.text.startswith("Купить "))
async def buy_stars_text_handler(message: Message):
    # Текст "Купить 15 ⭐️" -> парсим число
    try:
        parts = message.text.split()
        amount = int(parts[1]) # Берем второе слово
    except:
        await message.answer("Ошибка чтения товара.")
        return

    item = next((i for i in STARS_SHOP if i["amount"] == amount), None)
    if not item:
        await message.answer("Товар не найден.")
        return
    
    user_id = message.from_user.id
    user = db.get_user(user_id)
    balance = user['balance']
    
    if balance < item['price']:
        await message.answer("❌ Недостаточно средств!")
        return
    
    db.update_balance(user_id, -item['price'])
    db.add_withdraw_request(user_id, amount)
    
    await message.answer(f"✅ Заявка на {amount} звезд создана!")

# ==========================================
# 8. HANDLERS: ADMIN PANEL
# ==========================================

@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    await message.answer("🔒 Введите пароль:", reply_markup=types.ReplyKeyboardRemove())
    await state.set_state(AdminStates.waiting_for_password)

@router.message(AdminStates.waiting_for_password)
async def admin_auth(message: Message, state: FSMContext):
    if message.text == ADMIN_PASSWORD:
        await message.answer("✅ Пароль верный.", reply_markup=get_admin_keyboard())
        await state.set_state(AdminStates.in_panel)
    else:
        await message.answer("❌ Неверный пароль.", reply_markup=get_main_menu())
        await state.clear()

@router.message(AdminStates.in_panel, F.text == "💰 Выдать баланс")
async def admin_give_balance_ask(message: Message, state: FSMContext):
    await message.answer("Введите ID пользователя и сумму через пробел:", reply_markup=types.ReplyKeyboardRemove())
    await state.set_state(AdminStates.waiting_for_balance_data)

@router.message(AdminStates.waiting_for_balance_data)
async def admin_give_balance(message: Message, state: FSMContext):
    try:
        parts = message.text.split()
        target_id = int(parts[0])
        amount = int(parts[1])
        
        if db.user_exists(target_id):
            db.update_balance(target_id, amount)
            await message.answer(f"✅ Баланс пополнен.")
        else:
            await message.answer("❌ Пользователь не найден.")
            
    except Exception:
        await message.answer("❌ Ошибка ввода.")
    
    await message.answer("Админ панель:", reply_markup=get_admin_keyboard())
    await state.set_state(AdminStates.in_panel)

@router.message(AdminStates.in_panel, F.text == "📦 Заявки на вывод")
async def admin_requests(message: Message):
    requests = db.get_pending_requests()
    if not requests:
        await message.answer("Заявок нет.")
        return
    
    for req in requests:
        # req это теперь Row объект
        req_id = req['id']
        uid = req['user_id']
        amount = req['stars_amount']
        
        user = db.get_user(uid)
        username = user['username'] if user and user['username'] else "Без юзернейма"
        
        text = (
            f"Заявка #{req_id}\n"
            f"Пользователь: @{username} (ID: {uid})\n"
            f"Запросил: {amount} ⭐️"
        )
        
        kb = InlineKeyboardBuilder()
        kb.button(text="✅ Выплатить", callback_data=f"pay_req_{req_id}")
        kb.button(text="❌ Отклонить", callback_data=f"reject_req_{req_id}")
        
        await message.answer(text, reply_markup=kb.as_markup())

@router.callback_query(F.data.startswith("pay_req_"))
async def admin_pay_req(callback: CallbackQuery):
    req_id = int(callback.data.split("_")[2])
    db.update_request_status(req_id, "paid")
    await callback.message.edit_text(f"✅ Заявка #{req_id} выплачена.")

@router.callback_query(F.data.startswith("reject_req_"))
async def admin_reject_req(callback: CallbackQuery):
    req_id = int(callback.data.split("_")[2])
    db.update_request_status(req_id, "rejected")
    await callback.message.edit_text(f"❌ Заявка #{req_id} отклонена.")

# ==========================================
# 9. ЗАПУСК
# ==========================================

async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    if not API_TOKEN:
        print("ОШИБКА: Укажите API_TOKEN в начале файла!")
    else:
        try:
            asyncio.run(main())
        except KeyboardInterrupt:
            print("Бот остановлен")