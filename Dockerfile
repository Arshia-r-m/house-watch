# Image for the house-watch watcher: Python + OpenVINO (runs the person detector)
# + Pillow (images). Versions pinned so a rebuild gives the same result.
# Build from the repository root (see .dockerignore for what is sent): docker build -t house-watch-watcher .
FROM python:3.13.17-slim-trixie
RUN pip install --no-cache-dir openvino==2026.4.1 numpy==2.5.4 pillow==13.0.0
WORKDIR /app
COPY housewatch /app/housewatch
# No .pyc files: under Compose the container's root filesystem is read-only
ENV PYTHONDONTWRITEBYTECODE=1
# Unbuffered output so `docker logs` shows lines immediately
CMD ["python", "-u", "-m", "housewatch"]
