#!/bin/sh

docker compose run --rm voice /projects/$1/music/demix/htdemucs/$1/vocals.wav
mv ../../projects/$1/music/demix/htdemucs/$1/vocals-voice.md ../../projects/$1/$1-voice.md
