#!/bin/sh
# Полный конвейер music2video: music -> voice -> plan -> segwav ->
# characters -> visualize -> render.
set -e
cd "$(dirname "$0")"

./00_music.sh "$1"
./01_voice.sh "$1"
./02_plan.sh "$1"
./03_segwav.sh "$1"
./04_characters.sh "$1"
./05_visualize.sh "$1"
./07_render.sh "$1"