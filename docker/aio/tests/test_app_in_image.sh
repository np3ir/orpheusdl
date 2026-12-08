#!/usr/bin/env bash
# Run the web app's pytest suite (aio/tests) inside the image, on Linux like in production.
IMG=${1:-elvigilante-aio:dev}
here=$(cd "$(dirname "$0")/../../.." && pwd)
docker run --rm --user root --entrypoint "" -v "$here/aio/tests:/app/aio/tests:ro" "$IMG" sh -c \
  '/app/.venv/bin/pip install -q pytest httpx >/dev/null && cd /app && /app/.venv/bin/python -m pytest -q -p no:cacheprovider aio/tests 2>&1 | tail -15'
