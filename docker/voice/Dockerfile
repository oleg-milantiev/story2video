FROM python:3.11-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Скачать whisper-модель large-v3-turbo внутрь образа (используем уже установленный faster_whisper)
RUN python3 -c "from faster_whisper.utils import download_model; download_model('large-v3-turbo', output_dir='/app/models/large-v3-turbo')"

COPY voice.py .

ENTRYPOINT ["python", "voice.py"]
