#!/bin/sh
# Визуализация сегментов (visualize.py): по каждому *-NNN-segment.md —
# промпты изображения и видео (*-NNN-prompt-image.md / -prompt-video.md).
# Готовые фрагменты пропускаются.
#
# Использование: ./05_visualize.sh <проект> [--segment N] [прочее]
# Файл стиля {проект}-style.md подхватывается visualize.py автоматически.
name=$1
shift
docker exec -it app python /app/prompt/visualize.py /projects/$name \
  --prompt /projects/$name/$name-prompt.md "$@"