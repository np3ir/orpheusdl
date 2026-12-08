#!/usr/bin/env bash
# Run OrpheusDL's pytest suite inside the image (pytest added in a throwaway container).
IMG=${1:-elvigilante-aio:dev}
docker run --rm --user root --entrypoint "" "$IMG" sh -c \
  '/app/.venv/bin/pip install -q pytest >/dev/null && cd /app && /app/.venv/bin/python -m pytest -q -p no:cacheprovider tests --ignore=tests/test_windows_install.py 2>&1 | tail -25'
