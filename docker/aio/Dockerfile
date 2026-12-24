# syntax=docker/dockerfile:1.7
# elvigilante-aio: OrpheusDL + abq (best quality across TIDAL/Qobuz/Deezer/Apple Music)
# + Wrapper-v2 binaries. Build context = repo root; run docker/aio/fetch_sources.sh
# first and put the wrapper binaries in docker/aio/wrapper/dist/<amd64|arm64>/
# (build_bins.sh). Multi-arch: linux/amd64 and linux/arm64 (Apple Silicon Macs, ARM NAS).
# This image contains NO Apple software: each user uploads their own Apple Music
# APK at first use and prepare_rootfs.py builds the rootfs in the "apple" volume.
FROM python:3.13-slim-trixie AS app
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg libcap2-bin curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# gamdl in its own venv (its dependencies must not move OrpheusDL's pins)
RUN python -m venv /opt/gamdl && /opt/gamdl/bin/pip install gamdl==4.1.2 \
    && ln -s /opt/gamdl/bin/gamdl /usr/local/bin/gamdl
WORKDIR /app
COPY requirements-core.txt aio/requirements.txt /tmp/req/
RUN python -m venv /app/.venv \
    && /app/.venv/bin/pip install -r /tmp/req/requirements-core.txt -r /tmp/req/requirements.txt \
    && rm -rf /tmp/req
COPY orpheus /app/orpheus
COPY utils /app/utils
COPY platforms /app/platforms
COPY tests /app/tests
COPY *.py pyproject.toml /app/
COPY aio /app/aio
COPY modules/__init__.py /app/modules/__init__.py
COPY docker/aio/build/modules /app/modules
# Wrapper-v2 (public domain) binaries for this architecture, checked against the
# committed SHA256SUMS.<arch>; Android runtime only for this architecture.
ARG TARGETARCH
RUN --mount=type=bind,source=docker/aio/wrapper,target=/w \
    --mount=type=bind,source=docker/aio/build/wrapper,target=/wsrc \
    set -eu; \
    case "$TARGETARCH" in amd64) abi=x86_64 ;; arm64) abi=arm64-v8a ;; \
      *) echo "unsupported arch $TARGETARCH" >&2; exit 1 ;; esac; \
    cd /w/dist/$TARGETARCH && sha256sum -c /w/SHA256SUMS.$TARGETARCH; \
    install -m 755 wrapperd worker-launch /usr/local/bin/; \
    install -D -m 755 apple-music-worker /srv/wrapper/bin/apple-music-worker; \
    setcap cap_sys_admin,cap_sys_chroot+ep /usr/local/bin/worker-launch; \
    mkdir -p /srv/wrapper/vendor/android-system; \
    cp -r /wsrc/tools /wsrc/profiles /wsrc/LICENSE /wsrc/THIRD_PARTY_NOTICES.md /srv/wrapper/; \
    cp -r /wsrc/vendor/android-system/$abi /srv/wrapper/vendor/android-system/
COPY --chmod=0755 docker/aio/bin/abq docker/aio/bin/orpheus /usr/local/bin/
COPY docker/aio/make_seed.py docker/aio/settings.house.json /tmp/
# make_seed runs OrpheusDL as root: drop what it leaves (config/, /tmp/orpheus-file-locks)
# or uid 1000 could not take its file locks at run time.
RUN /app/.venv/bin/python /tmp/make_seed.py && rm -rf /app/config && find /tmp -mindepth 1 -delete \
    && ln -s /data/config /app/config && ln -s /data/config/temp /app/temp \
    && mkdir -p /data/config/temp /data/apple /music && chown -R 1000:1000 /data /music
USER 1000:1000
ENV HOME=/data/config PYTHONPATH=/app
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD curl -sf -H 'Host: localhost' http://127.0.0.1:8765/health || exit 1
ENTRYPOINT ["/app/.venv/bin/python", "/app/aio/entrypoint.py"]
