# Единый образ приложения story2video (сервис app в docker-compose.yml).
# Точка входа контейнера — core (HTTP-ядро, порт 7979). Остальные
# компоненты запускаются внутри контейнера локально:
#   /app/core/    — HTTP-ядро (точка входа)
#   /app/prompt/  — план границ и визуализация (LLM)
#   /app/render/  — рендер PNG/MP4 через ComfyUI (render.py, renderlib, comfy)
#   /app/tui/     — TUI-приложение (Textual)
#
# Docker-доступ контейнеру нужен: docker CLI и compose-плагин ставятся,
# docker.sock монтируется в compose — из контейнера запускаются отдельные
# контейнеры music/voice (docker compose run --rm music|voice ...).
# Скрипты prompt/render/tui выполняются локально из /app.
#
# Сборка из каталога app (корень проекта):
#   docker build -t olegmilantiev/s2v-app:latest .
# см. также app/build.sh.

FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1

# ffmpeg — для render (ffprobe/монтаж); docker CLI (статический бинарник)
# и compose-плагин — запуск контейнеров music/voice через проброшенный
# /var/run/docker.sock
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL https://download.docker.com/linux/static/stable/x86_64/docker-27.5.1.tgz \
       | tar xz --strip-components=1 -C /usr/local/bin docker/docker \
    && mkdir -p /usr/local/lib/docker/cli-plugins \
    && curl -fsSL https://github.com/docker/compose/releases/download/v2.32.4/docker-compose-linux-x86_64 \
       -o /usr/local/lib/docker/cli-plugins/docker-compose \
    && chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY core/ prompt/ render/ tui/ /app/

# Порт только внутри docker-сети (не публикуется на хост)
EXPOSE 7979

# Точка входа контейнера — core; остальные команды запускаются
# через docker exec (см. docker-compose.yml и pipelines/):
#   docker exec -it app python /app/tui/app.py
CMD ["python", "/app/core/server.py"]