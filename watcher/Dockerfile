# Image for the house-watch watcher: Python + OpenVINO (runs the person detector)
# + Pillow (images). Versions pinned so a rebuild gives the same result.
FROM python:3.13.17-slim-trixie
RUN pip install --no-cache-dir openvino==2026.4.1 numpy==2.5.4 pillow==13.0.0
COPY watcher.py /app/watcher.py
# Unbuffered output so `docker logs` shows lines immediately
CMD ["python", "-u", "/app/watcher.py"]
