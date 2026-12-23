#!/bin/sh
# Рендеринг: render.py по папке проекта.
#
# Передаёт все аргументы в render.py:
#   ./04_render.sh <проект> [--mode all|image|video|final|slideshow|character]
#                  [--seed N] [--segment N]

if [ -z "$1" ]; then
  echo "Использование: ./04_render.sh <проект> [аргументы render.py]" >&2
  exit 1
fi

name=$1
shift
docker exec -it app python /app/render/render.py /projects/$name "$@"