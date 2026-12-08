# TactiX Studio analysis server for a free Hugging Face Docker Space.
# Build context = the staged folder made by .github/workflows/deploy-server.yml
# (backend/, shared/, config/ from the repository plus this file).
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

# Spaces run the container as uid 1000
RUN useradd -m -u 1000 user
WORKDIR /app
COPY --chown=user backend/pyproject.toml backend/pyproject.toml
COPY --chown=user backend/app backend/app
# the demo endpoint builds its sample match with the synthetic generator
COPY --chown=user backend/tests backend/tests
RUN pip install --no-cache-dir ./backend
COPY --chown=user shared shared
COPY --chown=user config config

USER user
ENV TACTIX_DATA_DIR=/tmp/tactix-data \
    PYTHONUNBUFFERED=1 \
    PORT=7860
WORKDIR /app/backend
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
