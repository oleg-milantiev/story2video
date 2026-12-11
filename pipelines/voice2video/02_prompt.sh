#!/bin/sh

# Этап 1: промпт + план границ сегментов + файлы *-segment.md
docker compose run --rm prompt python /app/plan_voice.py /projects/$1/$1-voice.md -o /projects/$1/$1-prompt.md

# Этап 2: визуализация каждого сегмента (промпты изображения и видео)
docker compose run --rm prompt python /app/visualize.py /projects/$1 --prompt /projects/$1/$1-prompt.md