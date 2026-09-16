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
ADMIN_IDS = {int(x) for x in os.getenv('ADMIN_IDS', '').replace(' ', '').split(',') if x}
