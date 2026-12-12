#!/bin/sh
# Запуск TUI-интерфейса story2video (сервис tui в docker-compose.yml).
# Нужен интерактивный терминал (TTY).
set -e
cd "$(dirname "$0")"

docker compose run --rm tui "$@"