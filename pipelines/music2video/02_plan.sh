#!/bin/sh
# Этап планирования: системный промпт + план границ сегментов
# (*-NNN-segment.md и общий обзор *-000-segment.md) через plan_music.py.
#
# Использование: ./02_plan.sh <проект> [доп. аргументы plan_music.py]
name=$1
shift
docker exec -it app python /app/prompt/plan_music.py \
  /projects/$name/music/struct/$name.json \
  -o /projects/$name/$name-prompt.md \
  --voice /projects/$name/$name-voice.md "$@"