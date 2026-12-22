FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Native libraries for Discord voice encryption/codec support.
# When adding yt-dlp later, append 'ffmpeg' to the apt-get install list below.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        libopus0 \
        libsodium23 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash botuser
WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

COPY bot.py .
RUN chown -R botuser:botuser /app

USER botuser

CMD ["python", "bot.py"]
