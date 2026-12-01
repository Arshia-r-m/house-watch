# Image for the house-watch watcher: Python + OpenVINO (runs the person detector)
# + Pillow (images). Versions pinned so a rebuild gives the same result.
# Build from the repository root (see .dockerignore for what is sent): docker build -t house-watch-watcher .
FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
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
