#!/usr/bin/env bash
# compose checks for elvigilante-aio (run where Docker runs; WSL on the owner's PC).
# usage: test_compose.sh [image]
set -u
IMG=${1:-elvigilante-aio:dev}
here=$(cd "$(dirname "$0")/.." && pwd)
P=aio-test; PORT=18765; MUSIC=$(mktemp -d); chmod 777 "$MUSIC"
export AIO_IMAGE=$IMG AIO_PORT=$PORT MUSIC_DIR=$MUSIC
dc() { docker compose -p $P -f "$here/compose.yaml" "$@"; }
fail=0
ok()  { echo "ok   $1"; }
bad() { echo "FAIL $1"; fail=1; }
cleanup() { dc down >/dev/null 2>&1; docker volume rm ${P}_config >/dev/null 2>&1; rm -rf "$MUSIC"; }
trap cleanup EXIT
H='-H Host:localhost -H Origin:http://localhost'
wait_health() { for i in $(seq 1 60); do curl -sf -H 'Host: localhost' 127.0.0.1:$PORT/health >/dev/null && return 0; sleep 1; done; return 1; }

dc up -d >/dev/null 2>&1 || { echo "FAIL compose up"; dc up -d; exit 1; }
wait_health && ok "health on 127.0.0.1" || { bad "health"; dc logs | tail -20; }
[ "$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: evil.com' 127.0.0.1:$PORT/health)" = 403 ] && ok "foreign Host refused" || bad "foreign Host refused"
ip=$(hostname -I | awk '{print $1}')
curl -s -m 3 -o /dev/null "http://$ip:$PORT/health" && bad "reachable from LAN IP $ip" || ok "not reachable from LAN IP $ip"
dc exec -T aio sh -c 'test -f /data/config/settings.json' && ok "settings seeded" || bad "settings seeded"
[ "$(curl -s $H 127.0.0.1:$PORT/api/apple)" = '{"state":"logged_out"}' ] && ok "apple logged out" || bad "apple logged out"
[ "$(curl -s $H 127.0.0.1:$PORT/api/accounts | tr -d ' ')" = '{"tidal":"missing","qobuz":"missing","deezer":"missing","spotify":"missing"}' ] && ok "accounts missing" || bad "accounts missing: $(curl -s $H 127.0.0.1:$PORT/api/accounts)"

dc exec -T aio sh -c 'echo keep > /data/config/marker'
dc down >/dev/null 2>&1; dc up -d >/dev/null 2>&1; wait_health
dc exec -T aio sh -c 'test "$(cat /data/config/marker)" = keep' && ok "config survives down/up" || bad "config survives down/up"
exit $fail
