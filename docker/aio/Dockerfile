# syntax=docker/dockerfile:1.7
# elvigilante-aio: OrpheusDL + abq (best quality across TIDAL/Qobuz/Deezer/Apple Music)
# with a web page. Build context = repo root; run docker/aio/fetch_sources.sh first.
# Multi-arch: linux/amd64 and linux/arm64 (Apple Silicon Macs, ARM NAS).
# Apple Music works through gamdl 5: this image contains NO Apple software.
FROM python:3.13-slim-trixie AS app
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-core.txt aio/requirements.txt /tmp/req/
COPY docker/aio/build/modules/applemusic/requirements.txt /tmp/req/applemusic.txt
RUN python -m venv /app/.venv \
    && /app/.venv/bin/pip install -r /tmp/req/requirements-core.txt -r /tmp/req/requirements.txt -r /tmp/req/applemusic.txt \
    && ln -s /app/.venv/bin/gamdl /usr/local/bin/gamdl \
    && rm -rf /tmp/req
COPY orpheus /app/orpheus
COPY utils /app/utils
COPY platforms /app/platforms
COPY tests /app/tests
COPY *.py pyproject.toml /app/
COPY aio /app/aio
COPY modules/__init__.py /app/modules/__init__.py
COPY docker/aio/build/modules /app/modules
COPY --chmod=0755 docker/aio/bin/abq docker/aio/bin/orpheus /usr/local/bin/
COPY docker/aio/make_seed.py docker/aio/settings.house.json /tmp/
# make_seed runs OrpheusDL as root: drop what it leaves (config/, /tmp/orpheus-file-locks)
# or uid 1000 could not take its file locks at run time.
RUN /app/.venv/bin/python /tmp/make_seed.py && rm -rf /app/config && find /tmp -mindepth 1 -delete \
    && ln -s /data/config /app/config && ln -s /data/config/temp /app/temp \
    && mkdir -p /data/config/temp /music && chown -R 1000:1000 /data /music
USER 1000:1000
ARG VERSION=dev
ENV HOME=/data/config PYTHONPATH=/app AIO_VERSION=$VERSION
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD curl -sf -H 'Host: localhost' http://127.0.0.1:8765/health || exit 1
ENTRYPOINT ["/app/.venv/bin/python", "/app/aio/entrypoint.py"]
