#!/bin/sh

docker compose run --rm music allin1 /projects/$1/$1.mp3 \
  --out-dir /projects/$1/music/struct \
  --keep-byproducts \
  --demix-dir /projects/$1/music/demix
