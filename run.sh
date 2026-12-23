#!/bin/sh
# Запуск TUI-интерфейса story2video. TUI работает внутри контейнера app
# (там же, где core): контейнер поднимается при необходимости, затем
# TUI запускается через docker exec. Нужен интерактивный терминал (TTY).
set -e
cd "$(dirname "$0")"

# Путь к корню репозитория на хосте: монтируется в контейнер по тому
# же пути, чтобы вложенный `docker compose run` (music/voice) внутри
# контейнера корректно резолвил относительные пути (projects/, .env и т.д.)
export S2V_ROOT="$(pwd)"

docker compose up -d app
docker exec -it -e S2V_ROOT="$S2V_ROOT" app python /app/tui/app.py "$@"