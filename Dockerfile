# StudyMate AI — Docker image.
#
# This single file lets you run the app on any container host that offers
# enough RAM for PyTorch (Hugging Face Spaces free tier = 16 GB, a VPS, etc.).
# The free Render tier only has 512 MB, which is too small for local embeddings.
#
# Build:  docker build -t studymate-ai .
# Run:    docker run -p 8000:7860 --env-file .env studymate-ai

FROM python:3.12-slim

# Keep Python logs unbuffered and skip writing .pyc files.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# A few Python wheels need a C compiler while building.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*

# 1) Install the Python dependencies first. Docker caches this layer, so
#    rebuilding after a code change does not reinstall PyTorch every time.
COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

# 2) Copy the application code.
COPY app ./app
COPY frontend ./frontend
COPY run.py ./

# Make the runtime data folder writable. Hugging Face Spaces runs
# containers as user 1000, so the app must be able to create ./data there.
RUN mkdir -p /app/data \
 && chown -R 1000:1000 /app

# Hugging Face Spaces expects the app on port 7860. On other hosts the
# PORT environment variable (e.g. Render's $PORT) overrides it.
ENV PORT=7860
EXPOSE 7860

# Start the FastAPI app (serves both the API and the frontend).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
