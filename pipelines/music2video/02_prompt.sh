#!/bin/sh

docker compose run --rm prompt python /app/plan_music.py -o /projects/$1/$1-prompt.md /projects/$1/music/struct/$1.json
docker compose run --rm prompt python /app/segmentation.py /projects/$1/$1-voice.md --prompt /projects/$1/$1-prompt.md