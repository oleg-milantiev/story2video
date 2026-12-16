#!/bin/sh

# Этап 1: промпт + план границ сегментов + файлы *-segment.md
docker compose run --rm prompt python /app/plan_music.py /projects/$1/music/struct/$1.json -o /projects/$1/$1-prompt.md --voice /projects/$1/$1-voice.md

# Этап 1.5: сегментация входного mp3 по границам сегментов ({basename}-NNN.wav)
docker compose run --rm music python /app/app/segmentation.py $1

# Этап 2: визуализация каждого сегмента (промпты изображения и видео)
docker compose run --rm prompt python /app/visualize.py /projects/$1 --prompt /projects/$1/$1-prompt.md