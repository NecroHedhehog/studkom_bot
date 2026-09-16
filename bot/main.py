"""
Telegram-бот Студкома ДСВ-ДСК-ДСЯ.
Меню по дереву из content/*.yaml, поиск по тексту, команды-разделы, статистика.
"""

import html
import logging
import re

from aiogram import Bot, Dispatcher, Router, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from core.config import ADMIN_IDS, BOT_TOKEN, CONTENT_DIR
from core.content import DORMS, ROOT, Content
from core.database import get_connection, get_dorm, get_stats, log_action, set_dorm, track_user

logging.basicConfig(level=logging.INFO)
log = logging.getLogger('studkom')
router = Router()

content = Content.load(CONTENT_DIR)

NODE_COMMAND_RE = re.compile(r'^[/\\]([a-z][a-z0-9_]*)(?:@\w+)?$')
SHORT_LABEL = 18    # короткие кнопки ставим по две в ряд


# === Пользователь ===

def remember(user, chat_id: int, action: str, detail: str = None) -> str | None:
    """Обновить профиль, записать действие и вернуть выбранное общежитие."""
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
        "/start — выбрать общежитие заново")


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
        await message.answer(
            '🤔 Ничего не нашёл. Попробуйте другими словами или загляните в меню.',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text='🏠 Меню', callback_data=f'n:{dorm if dorm in content.nodes else ROOT}'),
            ]]))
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
    await bot.set_my_commands([
        BotCommand(command='menu', description='Меню моего общежития'),
        BotCommand(command='start', description='Выбрать общежитие'),
        BotCommand(command='help', description='Как пользоваться ботом'),
    ])

    print("[bot] Started. Press Ctrl+C to stop.")
    await dp.start_polling(bot)
