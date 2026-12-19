#!/bin/sh

# Передаёт все аргументы в render.py:
#   ./03_render.sh <проект> [--mode all|image|video|final|slideshow|character] [--engine ltx|pika] [--seed N]
#
# Движок генерации видео по умолчанию — pika (Pika H3 ref2va):
# кадр подаётся первым изображением, сегментный wav (если есть) —
# аудио-референсом. Переопределяется аргументом --engine ltx (argparse
# берёт последнее значение, поэтому пользовательский флаг в "$@"
# перетирает наш).

if [ -n "$1" ]; then
  name=$1
  shift
  docker compose run --rm render --engine=pika /projects/$name "$@"
else
  docker compose run --rm render /projects/$1
fi