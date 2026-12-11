#!/bin/sh
# Сборка образа транскрипции (тег из docker-compose.yml: voice).
# Опции:
#   --push  после успешного билда выполнить docker push образа
set -e
cd "$(dirname "$0")"

TAG="olegmilantiev/s2v-voice:latest"

PUSH=0
ARGS=""
for arg in "$@"; do
    case "$arg" in
        --push) PUSH=1 ;;
        *)      ARGS="$ARGS $arg" ;;
    esac
done

# shellcheck disable=SC2086
docker build -t "$TAG" . $ARGS

if [ "$PUSH" -eq 1 ]; then
    docker push "$TAG"
fi