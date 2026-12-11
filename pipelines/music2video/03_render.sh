#!/bin/sh

if [ -n "$2" ]; then
  docker compose run --rm render /projects/$1 "$2"
else
  docker compose run --rm render /projects/$1
fi
