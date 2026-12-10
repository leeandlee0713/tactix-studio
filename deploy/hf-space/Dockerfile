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
COPY --chown=user backend/app backend/app
COPY --chown=user shared shared
COPY --chown=user config config
RUN pip install --no-cache-dir 'fastapi>=0.110' 'uvicorn[standard]>=0.27' 'python-multipart>=0.0.9' 'httpx>=0.27' 'pydantic>=2.6' 'jsonschema>=4.21'
RUN mkdir -p /home/user/tactix-data && chown user:user /home/user/tactix-data

USER user
ENV TACTIX_ANALYSIS_DIR=/home/user/tactix-data \
    PYTHONUNBUFFERED=1 \
    PORT=7860
WORKDIR /app/backend
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.orchestration.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
