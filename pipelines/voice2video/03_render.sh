#!/bin/sh

# Передаёт все аргументы в render.py:
#   ./03_render.sh <проект> [--mode all|image|video|draft] [--seed N]

if [ -n "$1" ]; then
  name=$1
  shift
  docker compose run --rm render /projects/$name "$@"
else
  docker compose run --rm render /projects/$1
fi