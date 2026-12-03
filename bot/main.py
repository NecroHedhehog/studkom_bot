"""
Telegram-бот Студкома ДСВ-ДСК-ДСЯ.
Меню по дереву из content/*.yaml, поиск по тексту, команды-разделы, статистика.
"""

import html
import logging
import re
import time

from aiogram import Bot, Dispatcher, Router, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from core.config import ADMIN_IDS, BOT_TOKEN, CONTENT_DIR, FEEDBACK_CHAT_ID
from core.content import DORMS, ROOT, Content
from core.database import (
    add_feedback, feedback_author, get_connection, get_dorm, get_stats, last_context,
    log_action, set_dorm, track_user,
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger('studkom')
router = Router()

content = Content.load(CONTENT_DIR)

NODE_COMMAND_RE = re.compile(r'^[/\\]([a-z][a-z0-9_]*)(?:@\w+)?$')
SHORT_LABEL = 18    # короткие кнопки ставим по две в ряд

FEEDBACK_BUTTON = '💬 Сообщить об ошибке или идее'
FEEDBACK_COOLDOWN = 60      # секунд между сообщениями от одного человека
# Кто сейчас пишет сообщение о боте. В памяти: после перезапуска бота человек
# просто нажмёт кнопку ещё раз
awaiting_feedback: set[int] = set()
last_feedback: dict[int, float] = {}


# === Пользователь ===

def remember(user, chat_id: int, action: str, detail: str = None) -> str | None:
    """Обновить профиль, записать действие и вернуть выбранное общежитие."""
    # любое действие в боте (кнопка, команда) отменяет начатое сообщение о боте
    awaiting_feedback.discard(chat_id)
    conn = get_connection()
    track_user(conn, chat_id, user.username, user.first_name)
    log_action(conn, chat_id, action, detail)
    dorm = get_dorm(conn, chat_id)
    conn.close()
    return dorm


def choose_dorm(chat_id: int, key: str, dorm: str | None) -> str | None:
    """Открыли раздел одного конкретного общежития — запоминаем его."""
    dorms = content.dorms_of(key)
    if key in DORMS:
        new = key
    elif len(dorms) == 1:
        new = next(iter(dorms))
    else:
        return dorm
    if new != dorm:
        conn = get_connection()
        set_dorm(conn, chat_id, new)
        conn.close()
    return new


# === Отрисовка ===

def build_keyboard(key: str, dorm: str | None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    pending: list[InlineKeyboardButton] = []
    for child in content.visible_children(key):
        label = content.button_label(child.id)
        button = InlineKeyboardButton(text=label, callback_data=f'n:{child.id}')
        # в главных меню по одной кнопке в ряд — так читается как оглавление
        if len(label) <= SHORT_LABEL and key != ROOT and key not in DORMS:
            pending.append(button)
            if len(pending) == 2:
                rows.append(pending)
                pending = []
        else:
            if pending:
                rows.append(pending)
                pending = []
            rows.append([button])
    if pending:
        rows.append(pending)

    nav = []
    back = content.back_target(key, dorm)
    if back:
        nav.append(InlineKeyboardButton(text='⬅️ Назад', callback_data=f'n:{back}'))
    home = dorm if dorm in content.nodes else ROOT
    if key not in (ROOT, home) and back != home:
        nav.append(InlineKeyboardButton(text='🏠 Меню', callback_data=f'n:{home}'))
    if key in DORMS:
        if FEEDBACK_CHAT_ID:
            rows.append([InlineKeyboardButton(text=FEEDBACK_BUTTON, callback_data='fb')])
        nav = [InlineKeyboardButton(text='🔄 Сменить общежитие', callback_data=f'n:{ROOT}')]
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_node(message: Message, key: str, dorm: str | None):
    chunks = Content.split_message(content.render_text(key))
    for chunk in chunks[:-1]:
        await message.answer(chunk)
    await message.answer(chunks[-1], reply_markup=build_keyboard(key, dorm))


async def edit_node(callback: CallbackQuery, key: str, dorm: str | None):
    chunks = Content.split_message(content.render_text(key))
    if len(chunks) == 1:
        try:
            await callback.message.edit_text(chunks[0], reply_markup=build_keyboard(key, dorm))
            return
        except TelegramBadRequest as e:
            if 'message is not modified' in str(e):
                return
            log.warning('edit failed for %s: %s', key, e)
    # длинный раздел не помещается в одно сообщение — присылаем заново
    try:
        await callback.message.delete()
    except TelegramBadRequest:
        pass
    await send_node(callback.message, key, dorm)


# === Команды ===

@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject):
    # t.me/бот?start=stirka_dsv — сразу в раздел (удобно для QR-кодов на дверях)
    key = command.args if command.args in content.nodes else None
    dorm = remember(message.from_user, message.chat.id, 'open', key or 'start')
    if key:
        dorm = choose_dorm(message.chat.id, key, dorm)
    else:
        key = dorm if dorm in content.nodes else ROOT
    await send_node(message, key, dorm)


@router.message(Command('menu'))
async def cmd_menu(message: Message):
    dorm = remember(message.from_user, message.chat.id, 'open', 'menu')
    await send_node(message, dorm if dorm in content.nodes else ROOT, dorm)


@router.message(Command('help'))
async def cmd_help(message: Message):
    remember(message.from_user, message.chat.id, 'help')
    await message.answer(
        "🤖 <b>Как пользоваться ботом</b>\n\n"
        "• Ходите по разделам кнопками, «⬅️ Назад» возвращает на шаг.\n"
        "• Или просто напишите, что ищете: <i>прачечная</i>, <i>пропуск гостей</i>, <i>касса</i>.\n"
        "• Команды в текстах вроде /stirka_dsv кликабельны и открывают раздел.\n\n"
        "/menu — меню вашего общежития\n"
        "/start — выбрать общежитие заново"
        + ("\n/feedback — сообщить об ошибке в боте или предложить идею" if FEEDBACK_CHAT_ID else ''))


# === Админские команды ===

def is_admin(message: Message) -> bool:
    return message.from_user.id in ADMIN_IDS


@router.message(Command('stats'), F.func(is_admin))
async def cmd_stats(message: Message):
    conn = get_connection()
    s = get_stats(conn, exclude=ADMIN_IDS)
    conn.close()
    lines = [
        '📊 <b>Статистика</b>\n',
        f"Пользователей: {s['users']}",
        f"Активных сегодня: {s['active_today']}, за неделю: {s['active_week']}",
        f"Сообщений о боте за 30 дней: {s['feedback_month']}",
        '\n<b>По общежитиям:</b>',
        *[f"  {DORMS.get(r['dorm'], r['dorm'])}: {r['c']}" for r in s['by_dorm']],
        '\n<b>Популярные разделы за неделю:</b>',
        *[f"  /{r['detail']} — {r['c']}" for r in s['top_nodes']],
        '\n<b>Искали и не нашли (30 дней):</b>',
        *[f"  «{html.escape(r['detail'])}» — {r['c']}" for r in s['missed_searches']],
    ]
    await message.answer('\n'.join(lines))


@router.message(Command('check'), F.func(is_admin))
async def cmd_check(message: Message):
    report = content.validate()
    parts = [f"🔎 Разделов: {len(content.nodes)}. Ошибок: {len(report.errors)}, "
             f"предупреждений: {len(report.warnings)}, TODO: {len(report.todos)}"]
    for name, items in (('❌ Ошибки', report.errors), ('📝 TODO', report.todos),
                        ('⚠️ Предупреждения', report.warnings)):
        if items:
            parts.append(f'\n<b>{name}</b>\n' + '\n'.join(f'• {html.escape(i)}' for i in items))
    for chunk in Content.split_message('\n'.join(parts)):
        await message.answer(chunk)


@router.message(Command('reload'), F.func(is_admin))
async def cmd_reload(message: Message):
    """Перечитать content/*.yaml без перезапуска бота."""
    global content
    try:
        fresh = Content.load(CONTENT_DIR)
    except Exception as e:
        await message.answer(f'❌ Не загрузилось, работает старая версия:\n{html.escape(str(e))}')
        return
    report = fresh.validate()
    if report.errors:
        await message.answer('❌ В контенте ошибки, работает старая версия:\n'
                             + '\n'.join(f'• {html.escape(e)}' for e in report.errors[:20]))
        return
    content = fresh
    await message.answer(f'✅ Контент обновлён: {len(content.nodes)} разделов, '
                         f'предупреждений {len(report.warnings)}. Подробнее — /check')


# === Обратная связь: ошибка в боте или идея ===
# Человек пишет одно сообщение (можно с фото) → оно уходит в FEEDBACK_CHAT_ID с подписью,
# кто и откуда. Реплай админа на это сообщение бот пересылает автору.

FEEDBACK_PROMPT = (
    '💬 <b>Сообщить об ошибке или идее</b>\n\n'
    'Напишите одним сообщением, что не так или чего не хватает: неверный график, '
    'устаревший телефон, нужный раздел. Можно приложить фото.\n\n'
    'Сообщение получит администратор бота, ответ придёт сюда.')


async def ask_feedback(message: Message, user, chat_id: int):
    if not FEEDBACK_CHAT_ID:
        await message.answer('Обратная связь пока не настроена.')
        return
    remember(user, chat_id, 'feedback_start')
    awaiting_feedback.add(chat_id)
    await message.answer(FEEDBACK_PROMPT, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text='✖️ Отмена', callback_data='fb:x')]]))


@router.message(Command('feedback'))
async def cmd_feedback(message: Message):
    await ask_feedback(message, message.from_user, message.chat.id)


@router.callback_query(F.data == 'fb')
async def on_feedback_button(callback: CallbackQuery):
    await callback.answer()
    await ask_feedback(callback.message, callback.from_user, callback.message.chat.id)


@router.callback_query(F.data == 'fb:x')
async def on_feedback_cancel(callback: CallbackQuery):
    awaiting_feedback.discard(callback.message.chat.id)
    await callback.answer('Отменено')
    try:
        await callback.message.delete()
    except TelegramBadRequest:
        pass


def feedback_header(user, dorm: str | None, context: tuple[str, str] | None) -> str:
    who = html.escape(user.full_name or '—')
    if user.username:
        who += f' @{user.username}'
    lines = ['💬 <b>Сообщение о боте</b>',
             f'От: {who} (id <code>{user.id}</code>)',
             f'Общежитие: {DORMS.get(dorm, "не выбрано")}']
    if context:
        action, detail = context
        if action == 'open' and detail in content.nodes and detail != ROOT:
            lines.append(f'Последний раздел: /{detail} — {html.escape(content.nodes[detail].title)}')
        elif action == 'search_miss':
            lines.append(f'Перед этим искал и не нашёл: «{html.escape(detail or "")}»')
        elif action == 'search':
            lines.append(f'Перед этим искал: «{html.escape(detail or "")}»')
    lines.append('\n<i>Ответьте реплаем на это или следующее сообщение — бот перешлёт ответ.</i>')
    return '\n'.join(lines)


async def feedback_reply_author(message: Message) -> dict | bool:
    """Фильтр: реплай админа на пересланный отзыв. Отдаёт хендлеру автора отзыва."""
    if not (FEEDBACK_CHAT_ID and message.chat.id == FEEDBACK_CHAT_ID and message.reply_to_message):
        return False
    if (message.text or '').startswith('/'):
        return False
    conn = get_connection()
    author = feedback_author(conn, message.chat.id, message.reply_to_message.message_id)
    conn.close()
    return {'author': author} if author else False


@router.message(feedback_reply_author)
async def on_feedback_reply(message: Message, bot: Bot, author: int):
    try:
        await bot.send_message(author, '💬 <b>Ответ на ваше сообщение о боте:</b>')
        await message.copy_to(author)
    except TelegramAPIError as e:
        await message.reply(f'❌ Не доставлено: {html.escape(str(e))}')
        return
    conn = get_connection()
    log_action(conn, author, 'feedback_reply')
    conn.close()
    await message.reply('✅ Ответ отправлен')


def waiting_feedback(message: Message) -> bool:
    return message.chat.id in awaiting_feedback and not (message.text or '').startswith('/')


@router.message(F.func(waiting_feedback))
async def on_feedback(message: Message, bot: Bot):
    chat_id = message.chat.id
    awaiting_feedback.discard(chat_id)
    now = time.monotonic()
    if now - last_feedback.get(chat_id, float('-inf')) < FEEDBACK_COOLDOWN:
        await message.answer('⏳ Вы только что писали. Подождите минуту и нажмите кнопку ещё раз.')
        return

    conn = get_connection()
    header = feedback_header(message.from_user, get_dorm(conn, chat_id), last_context(conn, chat_id))
    try:
        head = await bot.send_message(FEEDBACK_CHAT_ID, header)
        copy = await message.copy_to(FEEDBACK_CHAT_ID)
    except TelegramAPIError as e:
        conn.close()
        log.warning('feedback from %s not delivered: %s', chat_id, e)
        await message.answer('😔 Не получилось отправить. Попробуйте ещё раз чуть позже.')
        return
    add_feedback(conn, chat_id, FEEDBACK_CHAT_ID, [head.message_id, copy.message_id])
    conn.close()
    last_feedback[chat_id] = now

    dorm = remember(message.from_user, chat_id, 'feedback',
                    (message.text or message.caption or '[без текста]')[:200])
    await message.answer(
        '✅ Спасибо! Сообщение передано. Если понадобится уточнить, ответ придёт сюда.',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text='🏠 Меню', callback_data=f'n:{dorm if dorm in content.nodes else ROOT}'),
        ]]))


# === Разделы как команды: /stirka_dsv ===

@router.message(F.text.regexp(NODE_COMMAND_RE))
async def cmd_node(message: Message):
    key = NODE_COMMAND_RE.match(message.text).group(1)
    if key not in content.nodes:
        dorm = remember(message.from_user, message.chat.id, 'unknown_command', key)
        await message.answer('🤷 Такого раздела нет. Откройте /menu или напишите, что ищете.')
        return
    dorm = remember(message.from_user, message.chat.id, 'open', key)
    dorm = choose_dorm(message.chat.id, key, dorm)
    await send_node(message, key, dorm)


# === Кнопки ===

@router.callback_query(F.data.startswith('n:'))
async def on_node(callback: CallbackQuery):
    key = callback.data[2:]
    if key not in content.nodes:
        # кнопка из старого сообщения, раздел удалили
        await callback.answer('Раздел больше не существует, открываю меню')
        key = ROOT
    else:
        await callback.answer()
    dorm = remember(callback.from_user, callback.message.chat.id, 'open', key)
    dorm = choose_dorm(callback.message.chat.id, key, dorm)
    await edit_node(callback, key, dorm)


# === Поиск по тексту ===

@router.message(F.text & ~F.text.startswith('/'))
async def on_text(message: Message):
    query = message.text.strip()[:100]
    conn = get_connection()
    dorm = get_dorm(conn, message.chat.id)
    conn.close()
    found = content.search(query, dorm)
    remember(message.from_user, message.chat.id, 'search' if found else 'search_miss', query.lower())

    if not found:
        buttons = [[InlineKeyboardButton(text='🏠 Меню', callback_data=f'n:{dorm if dorm in content.nodes else ROOT}')]]
        if FEEDBACK_CHAT_ID:
            # запрос подхватится в подпись к сообщению из журнала (search_miss)
            buttons.append([InlineKeyboardButton(text='💬 Написать, чего не хватает', callback_data='fb')])
        await message.answer(
            '🤔 Ничего не нашёл. Попробуйте другими словами или загляните в меню.',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        return
    if len(found) == 1:
        await send_node(message, found[0].id, dorm)
        return
    buttons = [[InlineKeyboardButton(text=n.title, callback_data=f'n:{n.id}')] for n in found]
    await message.answer(f'🔍 По запросу «{html.escape(query)}» нашлось:',
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


# === Запуск ===

async def main():
    if not BOT_TOKEN:
        print("[bot] BOT_TOKEN not set in .env")
        return

    report = content.validate()
    print(f"[bot] content: {len(content.nodes)} nodes, {len(report.errors)} errors, "
          f"{len(report.warnings)} warnings, {len(report.todos)} todo")
    for error in report.errors:
        print(f"[bot] content error: {error}")

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(
        parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    dp = Dispatcher()
    dp.include_router(router)
    commands = [
        BotCommand(command='menu', description='Меню моего общежития'),
        BotCommand(command='start', description='Выбрать общежитие'),
        BotCommand(command='help', description='Как пользоваться ботом'),
    ]
    if FEEDBACK_CHAT_ID:
        commands.append(BotCommand(command='feedback', description='Сообщить об ошибке или идее'))
    await bot.set_my_commands(commands)

    print("[bot] Started. Press Ctrl+C to stop.")
    await dp.start_polling(bot)
