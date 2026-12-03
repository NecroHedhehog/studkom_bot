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
RESTARTS="$DIR/data/watchdog.restarts"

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
now() { date '+%d.%m %H:%M'; }
LOGS_HINT="Смотрите: cd $DIR && docker compose logs --tail 50"

# Статус контейнера и сколько раз Docker сам его перезапускал (restart: unless-stopped).
# Одного «есть в docker ps» мало: контейнер, который падает по кругу
# (например, отозван токен), там тоже виден — между падениями он «работает».
inspect() {
  read -r status restarts < <(docker inspect -f '{{.State.Status}} {{.RestartCount}}' "$NAME" 2>/dev/null)
  status="${status:-missing}"
  restarts="${restarts:-0}"
}

inspect
# Первый запуск после обновления сторожа: счётчика ещё нет — берём текущий, чтобы
# старые перезапуски не подняли ложную тревогу. Пересоздание контейнера (деплой)
# сбрасывает счётчик в 0 — тогда новых перезапусков просто нет
prev_restarts="$(cat "$RESTARTS" 2>/dev/null)"
[[ "$prev_restarts" =~ ^[0-9]+$ ]] || prev_restarts="$restarts"
new_restarts=$(( restarts > prev_restarts ? restarts - prev_restarts : 0 ))

mark_up() {
  if [ "$prev" = "down" ]; then
    notify "✅ studkom снова работает ($(now))"
    echo "$(date '+%F %T') снова работает"
  elif [ -n "${1:-}" ]; then
    notify "$1"
    echo "$(date '+%F %T') $2"
  fi
  echo up > "$STATE"
}

mark_down() {
  # тревога одна на весь простой, а не каждые 5 минут
  [ "$prev" = "down" ] || notify "$1"
  echo "$(date '+%F %T') $2"
  echo down > "$STATE"
}

# В журнал пишем только перемены состояния: строка «ok» каждые 5 минут
# за год раздула бы лог до мегабайтов без пользы
if [ "$status" = "restarting" ] || [ "$new_restarts" -ge 2 ]; then
  # docker compose up тут не поможет: контейнер есть, он сам падает при старте
  mark_down "🔴 studkom падает и перезапускается по кругу (перезапусков за 5 минут: $new_restarts). $LOGS_HINT" \
            "падает по кругу, перезапусков с прошлой проверки: $new_restarts"
elif [ "$status" = "running" ]; then
  if [ "$new_restarts" -eq 1 ]; then
    mark_up "⚠️ studkom падал, Docker перезапустил его сам ($(now))" "падал, Docker перезапустил сам"
  else
    mark_up
  fi
else
  echo "$(date '+%F %T') контейнер в состоянии $status, поднимаю"
  cd "$DIR" && docker compose up -d >/dev/null 2>&1
  sleep 10
  inspect
  if [ "$status" = "running" ]; then
    mark_up "⚠️ studkom падал, поднял автоматически ($(now))" "поднят"
  else
    mark_down "🔴 studkom не запускается. $LOGS_HINT" "не поднимается (состояние: $status)"
  fi
fi
echo "$restarts" > "$RESTARTS"
