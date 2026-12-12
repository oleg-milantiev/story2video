#!/bin/sh
# Запуск TUI-интерфейса story2video (сервис tui в docker-compose.yml).
# Нужен интерактивный терминал (TTY).
set -e
cd "$(dirname "$0")"

# Путь к корню репозитория на хосте: монтируется в контейнер tui по тому
# же пути, чтобы вложенный `docker compose run` внутри контейнера
# корректно резолвил относительные пути (projects/, .env и т.д.)
export S2V_ROOT="$(pwd)"

docker compose run --rm tui "$@"