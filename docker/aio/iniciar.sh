#!/usr/bin/env bash
# elvigilante-aio launcher for Mac and Linux. Double-click (Mac: open it with Terminal) or run ./iniciar.sh
# 1) checks Docker  2) asks for the music folder the first time (.env)  3) gets the latest
# version and starts it  4) opens the page. Accounts are kept: never "down -v".
GUIDE=https://djelvigilante.com/aio

write_env() {  # dir music_dir -> .env with MUSIC_DIR (double quotes, $ doubled for compose)
  local dir=$1 value=${2//\$/\$\$} env=$1/.env
  value=${value//\"/\\\"}
  if [ -f "$env" ]; then grep -v '^[[:space:]]*MUSIC_DIR[[:space:]]*=' "$env" > "$env.tmp" || true; else : > "$env.tmp"; fi
  printf 'MUSIC_DIR="%s"\n' "$value" >> "$env.tmp" && mv "$env.tmp" "$env"
}

env_value() {  # dir name
  [ -f "$1/.env" ] || return 0
  sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*\"\{0,1\}\([^\"]*\)\"\{0,1\}[[:space:]]*$/\1/p" "$1/.env" | tail -1
}

stop_with() { printf '\n%s\nGuia / Guide: %s\n' "$1" "$GUIDE"; exit "$2"; }

pick_folder() {
  if [ "$(uname)" = Darwin ]; then
    osascript -e 'POSIX path of (choose folder with prompt "Elige la carpeta de tu musica / Choose your music folder")' 2>/dev/null
  elif command -v zenity >/dev/null; then
    zenity --file-selection --directory --title 'Elige la carpeta de tu musica / Choose your music folder' 2>/dev/null
  else
    read -r -p 'Carpeta de tu musica / Music folder: ' f && printf '%s' "$f"
  fi
}

[ -n "${AIO_LAUNCHER_LIB:-}" ] && return 0   # tests load only the functions above

here=$(cd "$(dirname "$0")" && pwd); cd "$here" || exit 1
echo 'El Vigilante - Descargas'
command -v docker >/dev/null || stop_with "No encuentro Docker. Instala Docker Desktop y vuelve a abrir iniciar.sh.
Docker is not installed. Install Docker Desktop and open iniciar.sh again." 2
if ! docker info >/dev/null 2>&1; then
  if [ "$(uname)" = Darwin ]; then echo 'Abriendo Docker Desktop... / Starting Docker Desktop...'; open -a Docker || true; fi
  for _ in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 3; done
  docker info >/dev/null 2>&1 || stop_with "Docker Desktop no esta funcionando. Abrelo y espera a que diga 'Running'.
Docker Desktop is not running. Open it and wait for 'Running'." 3
fi

if [ -z "$(env_value "$here" MUSIC_DIR)" ]; then
  echo 'Elige la carpeta de tu musica... / Choose your music folder...'
  folder=$(pick_folder); folder=${folder%/}
  [ -n "$folder" ] && [ -d "$folder" ] || stop_with 'No elegiste carpeta. / No folder chosen.' 4
  write_env "$here" "$folder"
fi

echo 'Buscando la version nueva... / Checking for a new version...'
docker compose pull || echo '(sin conexion: uso la version que ya tienes / offline: using the version you have)'
docker compose up -d || stop_with 'No se pudo arrancar. / Could not start.' 5

port=$(env_value "$here" AIO_PORT); url="http://localhost:${port:-8765}"
for _ in $(seq 1 45); do
  if curl -sf -H 'Host: localhost' "$url/health" >/dev/null 2>&1; then
    echo "Listo: $url / Ready: $url"
    if [ "$(uname)" = Darwin ]; then open "$url"; else xdg-open "$url" >/dev/null 2>&1 || true; fi
    exit 0
  fi
  sleep 2
done
docker compose logs --tail 30
stop_with 'La pagina no respondio. / The page did not answer.' 6
