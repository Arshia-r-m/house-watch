# Image for the house-watch watcher: Python + OpenVINO (runs the person detector)
# + Pillow (images). Versions pinned so a rebuild gives the same result.
# Build from the repository root (see .dockerignore for what is sent): docker build -t house-watch-watcher .
FROM python:3.15.2-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt
WORKDIR /app
COPY housewatch /app/housewatch
# No .pyc files: under Compose the container's root filesystem is read-only
ENV PYTHONDONTWRITEBYTECODE=1
# Unbuffered output so `docker logs` shows lines immediately
CMD ["python", "-u", "-m", "housewatch"]
