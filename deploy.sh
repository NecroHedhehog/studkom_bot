#!/usr/bin/env bash
# Выкладка на VPS. Запускать из Git Bash в папке проекта:
#   ./deploy.sh            — код + контент, пересборка контейнера
#   ./deploy.sh content    — только тексты, без перезапуска (потом /reload в боте)
#
# Всё за одно SSH-подключение: на частые подключения сервер обрывает соединение.
set -euo pipefail

cd "$(dirname "$0")"
# SERVER и DIR — из deploy.env (образец: deploy.env.example)
[ -f deploy.env ] || { echo "Нет deploy.env — скопируй deploy.env.example"; exit 1; }
source deploy.env

.venv/Scripts/python tools/check_content.py > /dev/null || {
    echo "В контенте ошибки — сначала: .venv/Scripts/python tools/check_content.py"; exit 1; }

if [ "${1:-}" = content ]; then
    tar czf - content | ssh "$SERVER" "cd $DIR && rm -rf content && tar xzf - && echo 'Контент залит. Отправь /reload боту.'"
    exit 0
fi

.venv/Scripts/python -m pytest -q

# .env едет как .env.local и кладётся на место, только если на сервере его ещё нет:
# боевой может отличаться от локального
tar czf - --exclude=__pycache__ --transform 's/^\.env$/.env.local/' \
    Dockerfile .dockerignore docker-compose.yml run_bot.py core bot content watchdog.sh .env \
    | ssh "$SERVER" "set -e
        mkdir -p $DIR/data && cd $DIR
        rm -rf core bot content
        tar xzf -
        [ -f .env ] || mv .env.local .env
        rm -f .env.local && chmod 600 .env
        chown 10001:10001 data
        chmod +x watchdog.sh
        # строка сторожа в cron root: старая убирается, новая ставится — повторный деплой не плодит дублей
        (crontab -l 2>/dev/null | grep -v 'studkom/watchdog.sh'; \
         echo '*/5 * * * * $DIR/watchdog.sh >> /var/log/studkom-watchdog.log 2>&1') | crontab -
        docker compose up -d --build
        sleep 5
        docker compose ps
        docker compose logs --tail 20"
