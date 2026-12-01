# Image for the house-watch watcher: Python + OpenVINO (runs the person detector)
# + Pillow (images). Versions pinned so a rebuild gives the same result.
# Build from the repository root (see .dockerignore for what is sent): docker build -t house-watch-watcher .
FROM python:3.13.17-slim-trixie@sha256:d98cc29d3266e535dd9da1099688d9cb3ca4753813571e071763d17725460962
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt
WORKDIR /app
LABEL org.opencontainers.image.licenses="AGPL-3.0-only"
COPY LICENSE THIRD_PARTY.md /app/
COPY housewatch /app/housewatch
# No .pyc files: under Compose the container's root filesystem is read-only
ENV PYTHONDONTWRITEBYTECODE=1
# Unbuffered output so `docker logs` shows lines immediately
CMD ["python", "-u", "-m", "housewatch"]
