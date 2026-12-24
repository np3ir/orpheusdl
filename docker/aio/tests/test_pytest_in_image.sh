#!/usr/bin/env bash
# Run OrpheusDL's pytest suite inside the image (pytest added in a throwaway container).
# Left out: the Windows installer and tools/ (not in the image); the Windows CI runs those.
IMG=${1:-elvigilante-aio:dev}
docker run --rm --user root --entrypoint "" "$IMG" sh -c \
  '/app/.venv/bin/pip install -q pytest >/dev/null && cd /app && /app/.venv/bin/python -m pytest -q -p no:cacheprovider tests --ignore=tests/test_windows_install.py --ignore=tests/test_library_nightly_zeros.py 2>&1 | tail -25'
