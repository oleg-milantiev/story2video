#!/bin/sh
# Рендеринг: render.py по папке проекта.
#
# Передаёт все аргументы в render.py:
#   ./07_render.sh <проект> [--mode all|image|video|final|slideshow|character]
#                  [--engine ltx|pika] [--seed N] [--segment N]
#
# Движок генерации видео по умолчанию — pika (Pika H3 ref2va):
# кадр подаётся первым изображением, сегментный wav (если есть) —
# аудио-референсом. Переопределяется аргументом --engine ltx (argparse
# берёт последнее значение, поэтому пользовательский флаг в "$@"
# перетирает наш).

if [ -z "$1" ]; then
  echo "Использование: ./07_render.sh <проект> [аргументы render.py]" >&2
  exit 1
fi

name=$1
shift
docker exec -it app python /app/render/render.py --engine=pika /projects/$name "$@"