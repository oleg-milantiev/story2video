#!/bin/sh
# Композитор сборки: вызывает build.sh в каждом docker/* каталоге
# и в корневом app/ (образ s2v-app), тегая образы текущими тегами
# из docker-compose.yml.
#
# Использование:
#   ./docker/build.sh                      # все образы
#   ./docker/build.sh app voice            # только указанные образы
#   ./docker/build.sh --no-cache           # все образы + аргументы docker build
#   ./docker/build.sh app --no-cache       # только app с аргументами
#   ./docker/build.sh --push               # все образы + docker push после билта
#   ./docker/build.sh app --push           # только app, затем push
#
# Аргументы, начинающиеся с «-», передаются в docker build; из них
# --push вычитывается каждым build.sh и означает docker push
# образа после успешного билта.

set -e

DOCKER_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$DOCKER_DIR/.." && pwd)"

# Все каталоги docker/* с build.sh + корневой app/
ALL_TARGETS=""
for dir in "$DOCKER_DIR"/*/ "$ROOT_DIR/app/"; do
    [ -f "$dir/build.sh" ] && ALL_TARGETS="$ALL_TARGETS $(basename "$dir")"
done
[ -n "$ALL_TARGETS" ] || { echo "Ошибка: не найдено ни одного build.sh" >&2; exit 1; }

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
    if [ "$target" = "app" ]; then
        build="$ROOT_DIR/app/build.sh"
    else
        build="$DOCKER_DIR/$target/build.sh"
    fi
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