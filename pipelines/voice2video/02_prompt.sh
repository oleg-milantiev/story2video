#!/bin/sh

#docker compose run --rm prompt python /app/plan_voice.py /projects/$1/$1-voice.md -o /projects/$1/$1-prompt.md
docker compose run --rm prompt python /app/segmentation.py /projects/$1/$1-voice.md --prompt /projects/$1/$1-prompt.md