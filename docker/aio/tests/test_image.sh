#!/usr/bin/env bash
# Image checks for elvigilante-aio. usage: test_image.sh [image]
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
check "gamdl"                   run gamdl --version
check "librespot import"        run /app/.venv/bin/python -c "import librespot"
check "modules present"         run sh -c 'cd /app/modules && for m in qobuz deezer tidal spotify applemusic; do test -f $m/interface.py || { echo missing $m; exit 1; }; done'
check "wrapper binaries"        run sh -c 'cd /usr/local/bin && test -x wrapperd && test -x worker-launch && test -x /srv/wrapper/bin/apple-music-worker'
check "worker-launch has caps"  run sh -c 'getcap /usr/local/bin/worker-launch | grep -q cap_sys_admin'
check "android vendor + tools"  run sh -c 'test -f /srv/wrapper/tools/prepare_rootfs.py && case $(uname -m) in x86_64) a=x86_64;; aarch64) a=arm64-v8a;; esac; test -f /srv/wrapper/profiles/apple-music-1109-$a.json && test -d /srv/wrapper/vendor/android-system/$a && test $(ls /srv/wrapper/vendor/android-system | wc -l) = 1'
check "no Apple software"       run sh -c 'out=$(find / -xdev \( -name "libandroidappmusic*" -o -name "libstoreservicescore*" -o -name "libCoreADI*" -o -name "libc++_shared.so" -o -name "*.apk" -o -name "*.apkm" \) 2>/dev/null); test -z "$out" || { echo "$out"; exit 1; }'
check "config symlink"          run sh -c 'test "$(readlink /app/config)" = /data/config'
check "seed settings"           run /app/.venv/bin/python -c "
import json; s=json.load(open('/app/settings.seed.json'))
g=s['global']; m=s['modules']
assert g['general']['download_path'].rstrip('/')=='/music', g['general']['download_path']
assert g['artist_best_quality']['library_root'].rstrip('/')=='/music'
assert m['applemusic']['wrapper_url']=='http://127.0.0.1:8080'
assert m['applemusic']['wsl_distro']=='' and m['applemusic']['gamdl_path'] in ('','gamdl')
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
check "runs as uid 1000"        run sh -c 'test "$(id -u)" = 1000'
exit $fail
