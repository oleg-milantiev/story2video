#!/bin/sh
# Поиск и описание персонажей (characters.py): {name}-character-N.md
# с визуальным описанием и разделом «Image Prompt».
#
# Использование: ./04_characters.sh <проект> [доп. аргументы characters.py]
name=$1
shift
docker exec -it app python /app/prompt/characters.py /projects/$name "$@"