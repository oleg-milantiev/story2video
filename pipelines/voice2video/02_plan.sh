#!/bin/sh
# Этап планирования: системный промпт + план границ сегментов
# (*-NNN-segment.md и общий обзор *-000-segment.md) через plan_voice.py
# (без музыкального анализа).
#
# Использование: ./02_plan.sh <проект> [доп. аргументы plan_voice.py]
name=$1
shift
docker exec -it app python /app/prompt/plan_voice.py \
  /projects/$name/$name-voice.md \
  -o /projects/$name/$name-prompt.md "$@"