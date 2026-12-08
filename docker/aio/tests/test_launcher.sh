#!/usr/bin/env bash
# Launcher checks (Mac/Linux): run where Docker runs.
# 1) a music folder with spaces, accents, ＂, $ and ' survives .env + compose (Review Focus 2)
# 2) without Docker, iniciar.sh explains it and exits non-zero (Review Focus 5)
set -u
here=$(cd "$(dirname "$0")/.." && pwd); fail=0
ok() { echo "ok   $1"; }; bad() { echo "FAIL $1"; fail=1; }
AIO_LAUNCHER_LIB=1 . "$here/iniciar.sh"
tmp=$(mktemp -d); cp "$here/compose.yaml" "$tmp/"
tricky="/home/dj/Música/Mis ＂Favoritas＂/Bad Bunny \$\$ y D'Angelo"
write_env "$tmp" "$tricky"
src=$(docker compose --project-directory "$tmp" -f "$tmp/compose.yaml" config --format json \
      | python3 -c 'import json,sys; print([v["source"] for v in json.load(sys.stdin)["services"]["aio"]["volumes"] if v["target"]=="/music"][0])')
# compose config prints its result as compose again, where a literal $ is written $$
[ "$src" = "${tricky//\$/\$\$}" ] && ok "music folder path survives .env + compose" || bad "path: got '$src'"
rm -rf "$tmp"
fakebin=$(mktemp -d); for c in bash sh dirname cat grep sed mktemp uname printf; do p=$(command -v $c) && ln -s "$p" "$fakebin/$c"; done
out=$(PATH=$fakebin bash "$here/iniciar.sh" 2>&1); code=$?; rm -rf "$fakebin"
[ $code -ne 0 ] && echo "$out" | grep -q 'Docker Desktop' && ok "no Docker: plain message, exit $code" || bad "no Docker: exit $code: $out"
exit $fail
