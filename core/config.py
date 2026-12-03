"""Загрузка конфигурации из .env файла."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent


def _load_env():
    env_path = PROJECT_ROOT / '.env'
    if not env_path.exists():
        print(f"[config] .env not found ({env_path})")
        return
    with open(env_path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' in line:
                key, value = line.split('=', 1)
                os.environ.setdefault(key.strip(), value.strip())

_load_env()

BOT_TOKEN = os.getenv('BOT_TOKEN', '')
DB_PATH = PROJECT_ROOT / os.getenv('DB_PATH', 'data/bot.db')
CONTENT_DIR = PROJECT_ROOT / os.getenv('CONTENT_DIR', 'content')

# Telegram ID админов через запятую: им доступны /stats, /check, /reload
_ADMIN_LIST = [int(x) for x in os.getenv('ADMIN_IDS', '').replace(' ', '').split(',') if x]
ADMIN_IDS = set(_ADMIN_LIST)

# Куда бот пересылает сообщения «ошибка или идея»: чат или группа.
# Не задан — первому из ADMIN_IDS, как и тревоги сторожа. Нет ни того ни другого — кнопки нет
FEEDBACK_CHAT_ID = int(os.getenv('FEEDBACK_CHAT_ID') or 0) or (_ADMIN_LIST[0] if _ADMIN_LIST else None)
