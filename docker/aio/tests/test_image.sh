#!/usr/bin/env bash
# Image checks for elvigilante-aio. usage: test_image.sh [image] [version it must say]
# Also run against the PUBLISHED image (Task 9): it must hold no Apple software.
set -u
IMG=${1:-elvigilante-aio:dev}
fail=0
check() { local name=$1; shift
  if out=$("$@" 2>&1); then echo "ok   $name"; else echo "FAIL $name"; echo "$out" | tail -5; fail=1; fi; }
run() { docker run --rm --entrypoint "" "$IMG" "$@"; }

check "abq --help"              run abq --help
check "orpheus --help"          run orpheus --help
check "ffmpeg"                  run ffmpeg -version
check "gamdl 5"                 run sh -c 'gamdl --version | grep -q "5\."'
check "gamdl sign-in library"   run /app/.venv/bin/python -c "from gamdl.api.apple_music.app.client import store_library; store_library()"
check "no pip conflicts"        run /app/.venv/bin/python -m pip check
check "librespot import"        run /app/.venv/bin/python -c "import librespot"
check "modules present"         run sh -c 'cd /app/modules && for m in qobuz deezer tidal spotify applemusic; do test -f $m/interface.py || { echo missing $m; exit 1; }; done'
check "no Apple software"       run sh -c 'out=$(find / -xdev \( -name "libandroidappmusic*" -o -name "libstoreservicescore*" -o -name "libCoreADI*" -o -name "libc++_shared.so" -o -name "*.apk" -o -name "*.apkm" \) 2>/dev/null); test -z "$out" || { echo "$out"; exit 1; }'
check "config symlink"          run sh -c 'test "$(readlink /app/config)" = /data/config'
check "seed settings"           run /app/.venv/bin/python -c "
import json; s=json.load(open('/app/settings.seed.json'))
g=s['global']; m=s['modules']
assert g['general']['download_path'].rstrip('/')=='/music', g['general']['download_path']
assert g['artist_best_quality']['library_root'].rstrip('/')=='/music'
assert 'wrapper_url' not in m['applemusic'] and m['applemusic']['apple_auth_path']==''
secret=[(k,f) for k in ('qobuz','deezer','spotify') for f in ('username','password','email','arl','auth_token','user_id') if m.get(k,{}).get(f)]
assert not secret, secret
f=g['formatting']
assert f['album_format']=='{artist_initials}/{album_artist}/({release_year}) {name}', f['album_format']
assert f['single_full_path_format'].startswith('{artist_initials}/{album_artist}/'), f['single_full_path_format']
assert f['force_album_format'] is True and g['codecs']['flac_only'] is True
assert g['general']['isrc_library_dedup'] is True and g['general']['concurrent_downloads']==1
assert not g['general'].get('staging_dir')
"
check "nothing left in /tmp"   run sh -c 'out=$(find /tmp -mindepth 1 -maxdepth 1); test -z "$out" || { ls -la /tmp; exit 1; }'
check "abq can take its locks" run sh -c 'cd /app && /app/.venv/bin/python -c "from utils.atomic_io import file_lock
with file_lock(\"/data/config/x\"): pass"'
check "orpheus temp/ writable" run sh -c 'cd /app && mkdir -p temp/123 && rmdir temp/123'
check "says its version"        run sh -c "test \"\$AIO_VERSION\" = \"${2:-dev}\""
check "runs as uid 1000"        run sh -c 'test "$(id -u)" = 1000'
exit $fail
