#!/bin/sh
# Композитор сборки: вызывает build.sh в каждом docker/* каталоге,
# тегая образы текущими тегами из docker-compose.yml.
#
# Использование:
#   ./docker/build.sh                      # все образы
#   ./docker/build.sh prompt voice         # только указанные образы
#   ./docker/build.sh --no-cache           # все образы + аргументы docker build
#   ./docker/build.sh prompt --no-cache    # только prompt с аргументами
#   ./docker/build.sh --push               # все образы + docker push после билта
#   ./docker/build.sh prompt --push        # только prompt, затем push
#
# Аргументы, начинающиеся с «-», передаются в docker build; из них
# --push вычитывается каждым docker/*/build.sh и означает docker push
# образа после успешного билта.

set -e

DOCKER_DIR="$(cd "$(dirname "$0")" && pwd)"

# Все каталоги docker/* с build.sh
ALL_TARGETS=""
for dir in "$DOCKER_DIR"/*/; do
    [ -f "$dir/build.sh" ] && ALL_TARGETS="$ALL_TARGETS $(basename "$dir")"
done
[ -n "$ALL_TARGETS" ] || { echo "Ошибка: не найдено ни одного docker/*/build.sh" >&2; exit 1; }

# Разделяем аргументы: имена образов и аргументы docker build (с «-»).
TARGETS=""
BUILD_ARGS=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -*) BUILD_ARGS="$BUILD_ARGS $1"; shift ;;
        *)  TARGETS="$TARGETS $1"; shift ;;
    esac
done

if [ -z "$TARGETS" ]; then
    TARGETS="$ALL_TARGETS"
fi

for target in $TARGETS; do
    build="$DOCKER_DIR/$target/build.sh"
    if [ ! -f "$build" ]; then
        echo "Ошибка: нет build.sh для образа '$target'" >&2
        echo "Доступные образы:$ALL_TARGETS" >&2
        exit 1
    fi
    echo "=== Сборка образа: $target ==="
    # shellcheck disable=SC2086
    sh "$build" $BUILD_ARGS
    echo "=== Готово: $target ==="
    echo
done