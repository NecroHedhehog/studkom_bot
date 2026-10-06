#!/usr/bin/env bash
# Сторож studkom: раз в 5 минут проверяет контейнер, поднимает его при падении
# и пишет админу этим же ботом. Устроен как сторожа mailtg и vk2tg на том же VPS.
#
# Cron ставит deploy.sh:
#   */5 * * * * /opt/studkom/watchdog.sh >> /var/log/studkom-watchdog.log 2>&1
# Проверка связи: /opt/studkom/watchdog.sh test
set -uo pipefail

# папка проекта — та, где лежит сам скрипт: deploy.sh кладёт его в $DIR из deploy.env
DIR="$(cd "$(dirname "$0")" && pwd)"
NAME="studkom"
STATE="$DIR/data/watchdog.state"

env_get() { grep -E "^$1=" "$DIR/.env" | head -1 | cut -d= -f2- | tr -d '\r\n '; }

BOT_TOKEN="$(env_get BOT_TOKEN)"
# Тревоги — в WATCHDOG_CHAT_ID, а если он не задан, первому из ADMIN_IDS:
# админов у бота может стать несколько, а про сервер нужно знать одному.
# Получатель должен хоть раз нажать /start у этого бота, иначе Telegram не даст написать
CHAT_ID="$(env_get WATCHDOG_CHAT_ID)"
[ -n "$CHAT_ID" ] || CHAT_ID="$(env_get ADMIN_IDS | cut -d, -f1)"

notify() {
  [ -n "$BOT_TOKEN" ] && [ -n "$CHAT_ID" ] || return 0
  curl -s -m 15 "https://api.telegram.org/bot${BOT_TOKEN}/sendMessage" \
    -d "chat_id=${CHAT_ID}" --data-urlencode "text=$1" >/dev/null
}

if [ "${1:-}" = "test" ]; then
  notify "🔧 studkom watchdog: проверка связи, $(date '+%d.%m %H:%M')"
  echo "тестовое сообщение отправлено в ${CHAT_ID:-никуда: нет BOT_TOKEN или ADMIN_IDS}"
  exit 0
fi

prev="$(cat "$STATE" 2>/dev/null || echo up)"

# В журнал пишем только перемены состояния: строка «ok» каждые 5 минут
# за год раздула бы лог до мегабайтов без пользы
if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  if [ "$prev" = "down" ]; then
    notify "✅ studkom снова работает ($(date '+%d.%m %H:%M'))"
    echo "$(date '+%F %T') снова работает"
  fi
  echo up > "$STATE"
else
  echo "$(date '+%F %T') контейнер не запущен, поднимаю"
  cd "$DIR" && docker compose up -d >/dev/null 2>&1
  sleep 10
  if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
    if [ "$prev" = "down" ]; then
      notify "✅ studkom снова работает ($(date '+%d.%m %H:%M'))"
    else
      notify "⚠️ studkom падал, поднял автоматически ($(date '+%d.%m %H:%M'))"
    fi
    echo "$(date '+%F %T') поднят"
    echo up > "$STATE"
  else
    [ "$prev" = "down" ] || notify "🔴 studkom не запускается. Смотрите: cd $DIR && docker compose logs --tail 50"
    echo "$(date '+%F %T') не поднимается"
    echo down > "$STATE"
  fi
fi
