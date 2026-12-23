#!/bin/sh
# Сегментация входного mp3 по границам из *-NNN-segment.md:
# для каждого сегмента — {name}-NNN.wav (аудио-референс для pika_h3).
#
# Использование: ./03_segwav.sh <проект>
docker compose run --rm music python /app/app/segmentation.py "$1"