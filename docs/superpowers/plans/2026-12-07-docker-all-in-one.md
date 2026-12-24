# OrpheusDL todo en uno (Docker) — plan de construcción

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Una imagen Docker pública y un lanzador de doble clic para que una persona sin conocimientos descargue la mejor calidad de TIDAL, Qobuz, Deezer y Apple Music con sus propias cuentas, desde el navegador.

**Architecture:** Un contenedor: app web (FastAPI) que lanza `abq` por cada enlace, guarda cuentas en `settings.json` y gestiona Apple (sube el `.apkm` del usuario → `prepare_rootfs.py` → arranca `wrapperd` → login/2FA por su HTTP). Un `entrypoint` arranca la web siempre y el wrapper cuando existe su rootfs. Imagen en GHCR + Docker Hub; página, zip y guía en la web del dueño.

**Tech Stack:** Python 3.13, FastAPI + uvicorn, Jinja2, pytest + httpx (TestClient), Docker multi-etapa (Debian 13), Wrapper-v2 1.0.1 (dominio público), GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-07-docker-all-in-one-design.md`

## Global Constraints
- La imagen NO contiene el APK ni librerías de Apple. Nunca se publica una imagen construida con `tools/build-docker.sh` del wrapper.
- Perfil Apple fijado: `apple-music-1109` (`com.apple.android.music` 3.6.0-beta-1109); otra versión → rechazo con mensaje claro.
- Web solo en `127.0.0.1` (compose) y la app rechaza `Host`/`Origin` que no sean `localhost`/`127.0.0.1`.
- Capacidades del contenedor: `cap_add: [SYS_ADMIN, SYS_CHROOT]`, `security_opt: [apparmor:unconfined]`, `init: true`, `tmpfs` en el `rootfs/tmp` del wrapper.
- Volúmenes: `config` → `/data/config`, `apple` → `/data/apple`; música del usuario → `/music`. Nunca `docker compose down -v` en lanzadores ni docs.
- Python 3.13; OrpheusDL con `requirements-core.txt` (`librespot==0.0.10`, `protobuf==3.20.1`).
- Cuentas siempre del usuario: la imagen no lleva ningún `settings.json` con credenciales.
- Interfaz en español e inglés.
- Código nuevo en `C:\OrpheusDl` bajo `aio/` (app) y `docker/aio/` (imagen y lanzadores).

## Review Focus
1. APK de otra versión o archivo dañado → mensaje "versión no compatible, se necesita la 1109" y Apple queda desactivado; nada a medio instalar (test en Task 5).
2. Carpeta de música con espacios, acentos o `＂` en Windows (montaje de Docker Desktop) → el lanzador la cita bien y las descargas llegan (test en Task 8 + VM en Task 10).
3. Sesión de Apple caducada → la página lo muestra y pide login; las descargas siguen con los otros servicios (test en Task 5).
4. Contenedor reiniciado a mitad de una descarga → al arrancar se recuperan los restos del staging (`recover_leftovers`) y la cola no queda colgada (test en Task 3).
5. Docker sin virtualización/WSL o Docker cerrado → el lanzador lo dice en palabras simples y no abre una página rota (test en Task 8).

---

### Task 0: Spike — wrapper de Apple sin librerías de Apple en la imagen (GO/NO-GO)

**Files:**
- Create: `docker/aio/wrapper/build_bins.sh` (compila en el PC del dueño, en WSL, `wrapperd`, `worker-launch`, `apple-music-worker` x86_64 con el libc++ del APK local; deja los 3 binarios + `SHA256SUMS` en `docker/aio/wrapper/dist/`, ignorado por git)
- Create: `docker/aio/wrapper/SPIKE.md` (resultado)

- [ ] **Step 1:** Escribir `build_bins.sh` reutilizando las etapas `builder` del `Dockerfile` de wrapper-v2 (c87379d) pero exportando solo los binarios (`docker buildx build --target builder --output type=local`), nunca `/opt/wrapper/rootfs`.
- [ ] **Step 2:** Contenedor de prueba `debian:13.2` con los 3 binarios + `vendor/android-system` + `tools/prepare_rootfs.py` y **sin** rootfs; dentro: `prepare_rootfs.py --arch x86_64 --apk /tmp/AppleMusic.apkm --output /data/apple/rootfs`, `setcap` en `worker-launch`, arrancar `wrapperd`.
- [ ] **Step 3:** Verificar: `curl 127.0.0.1/health` → 200 y `GET /session` responde (sin login todavía). Con la sesión real del dueño restaurada desde una copia del volumen `wrapper-v2_wrapper_data`: `GET /session/credentials` devuelve tokens.
- [ ] **Step 4:** Escribir GO (sigue el plan) o NO-GO (parar y volver al dueño con la alternativa "compilar el worker en el primer uso", que añade NDK+Rust a la imagen) en `SPIKE.md`. Commit.

### Task 1: Imagen base con OrpheusDL, módulos, FFmpeg y gamdl

**Files:**
- Create: `docker/aio/Dockerfile`, `docker/aio/.dockerignore`, `docker/aio/modules.lock` (repo + commit de cada módulo)
- Test: `docker/aio/tests/test_image.sh`

**Interfaces:**
- Produces: imagen `orpheusdl-aio:dev`; OrpheusDL en `/app`, venv en `/app/.venv`, `abq` = `/app/.venv/bin/python /app/artist_best_quality.py`, `gamdl` en el PATH, binarios del wrapper en `/usr/local/bin/` (desde `dist/` de Task 0, copiados con sha256 comprobado), Android público en `/srv/wrapper/vendor`, `prepare_rootfs.py` en `/srv/wrapper/tools/`.
- `settings.json` por defecto apunta `download_path` a `/music`, config a `/data/config` (symlink `/app/config` → `/data/config`), `applemusic.wrapper_url` = `http://127.0.0.1:8080`, `wsl_distro` vacío, `gamdl_path` = `gamdl`.

- [ ] **Step 1:** `test_image.sh`: `docker run --rm orpheusdl-aio:dev abq --help` sale 0; `ffmpeg -version` sale 0; `python -c "import librespot"` sale 0; `ls /app/modules` contiene `qobuz deezer tidal spotify applemusic`; `find / -name 'libandroidappmusic*' -o -name '*.apkm'` vacío.
- [ ] **Step 2:** Correrlo → falla (no hay imagen).
- [ ] **Step 3:** Dockerfile multi-etapa (`python:3.13-slim-trixie`), módulos clonados por commit desde `modules.lock`.
- [ ] **Step 4:** `test_image.sh` pasa; además `docker run --rm orpheusdl-aio:dev /app/.venv/bin/python -m pytest -q` en `/app` pasa entero. Commit.

### Task 2: App web: esqueleto y seguridad local

**Files:**
- Create: `aio/__init__.py`, `aio/app.py`, `aio/security.py`
- Test: `aio/tests/test_security.py`

**Interfaces:**
- Produces: `create_app(data_dir: Path, music_dir: Path, abq_cmd: list[str]) -> FastAPI`; middleware `LocalOnly` en `security.py`; `GET /health` → `{"ok": true}`.

- [ ] **Step 1:** Tests: `Host: localhost:8765` → 200; `Host: evil.com` → 403; `POST` con `Origin: http://evil.com` → 403; `POST` sin `Origin` desde TestClient con `Host: 127.0.0.1` → permitido.
- [ ] **Step 2:** Fallan.
- [ ] **Step 3:** Implementar; dependencias `fastapi`, `uvicorn`, `jinja2`, `python-multipart` en `aio/requirements.txt` (y en el Dockerfile).
- [ ] **Step 4:** Pasan. Commit.

### Task 3: Cola de descargas

**Files:**
- Create: `aio/jobs.py`
- Test: `aio/tests/test_jobs.py` (con un `abq` falso: script que imprime líneas como las reales y sale con código dado)

**Interfaces:**
- Produces: `class JobQueue(abq_cmd: list[str], music_dir: Path, log_dir: Path)`, `.submit(url: str, quality: str) -> str` (id), `.get(id) -> Job`, `.list() -> list[Job]`; `Job(id, url, state: "queued"|"running"|"done"|"failed", progress: str, summary: str)`; un trabajo a la vez; al iniciar llama a `recover_leftovers` de `utils/stage_publish.py`. Rutas `POST /api/jobs`, `GET /api/jobs`, `GET /api/jobs/{id}`.
- Al primer arranque, si el índice ISRC de `/music` no está construido, lo construye en segundo plano (`isrc_index_tool.py --dir /music --build`) y la página muestra "preparando biblioteca"; las descargas esperan a que termine.
- `summary` sale de la línea `To download: N ... | already in library: M` y del resultado final de `abq`.

- [ ] **Step 1:** Tests: dos enlaces → el segundo espera al primero; `abq` sale 1 → `failed` con las últimas líneas en `summary`; URL que no es http(s) → 400; reinicio (nueva `JobQueue` con restos en staging) → `recover_leftovers` llamado una vez (Review Focus 4).
- [ ] **Step 2:** Fallan. **Step 3:** Implementar con `subprocess.Popen` y un hilo. **Step 4:** Pasan. Commit.

### Task 4: Cuentas de TIDAL, Qobuz, Deezer (y Spotify opcional)

**Files:**
- Create: `aio/accounts.py`
- Test: `aio/tests/test_accounts.py`

**Interfaces:**
- Produces: `status(data_dir) -> dict[str, "ok"|"missing"|"error"]`; `save_qobuz(data_dir, username, password) / save_deezer(data_dir, email, password, arl) / save_spotify(...)` escriben solo su sección de `settings.json` (con respaldo `.bak`); `check(service) -> (ok: bool, message: str)` carga el módulo y prueba la sesión; TIDAL: `tidal_start() -> {"url", "code"}` y `tidal_poll() -> "pending"|"ok"|"error"` (flujo de dispositivo del módulo; si el módulo solo lo hace por consola, adaptarlo aquí sin tocar el módulo). Rutas `GET /api/accounts`, `POST /api/accounts/{service}`, `POST /api/accounts/tidal/start`, `GET /api/accounts/tidal/poll`.

- [ ] **Step 1:** Tests: guardar Qobuz no toca la sección de Deezer; `status` con settings vacío → todo `missing`; el JSON sigue siendo válido tras un guardado interrumpido (escritura atómica); nunca se devuelve una contraseña por la API.
- [ ] **Step 2:** Fallan. **Step 3:** Implementar. **Step 4:** Pasan; prueba manual con cuentas reales del dueño en un contenedor de prueba (no se guardan en la imagen). Commit.

### Task 5: Apple: subir APK, preparar wrapper, login y 2FA

**Files:**
- Create: `aio/apple.py`
- Test: `aio/tests/test_apple.py` (con `prepare_rootfs` y wrapper falsos)

**Interfaces:**
- Produces: `install_apk(upload_path: Path, apple_dir: Path) -> (ok, message)` (corre `prepare_rootfs.py --arch x86_64 --apk <upload> --output <apple_dir>/rootfs.tmp`, renombra a `rootfs` solo si sale 0, borra siempre el upload); `wrapper_status() -> "absent"|"starting"|"logged_out"|"logged_in"|"error"`; `login(apple_id, password) -> "ok"|"challenge"|"error"`, `challenge(code) -> "ok"|"error"` (proxy a `/session/login`, `/session/challenge`). Rutas `POST /api/apple/apk` (multipart), `GET /api/apple`, `POST /api/apple/login`, `POST /api/apple/challenge`.

- [ ] **Step 1:** Tests: APK con versión no fijada → mensaje que menciona la 1109, no queda `rootfs` ni `rootfs.tmp`, upload borrado (Review Focus 1); APK válido → `rootfs` existe; login con 2FA → `challenge` y luego `ok`; wrapper responde sesión caducada → `logged_out` y `abq` se lanza sin `applemusic` en `--services` (Review Focus 3).
- [ ] **Step 2:** Fallan. **Step 3:** Implementar. **Step 4:** Pasan. Commit.

### Task 6: Entrypoint, wrapper en el mismo contenedor y compose

**Files:**
- Create: `aio/entrypoint.py`, `docker/aio/compose.yaml`
- Modify: `docker/aio/Dockerfile` (ENTRYPOINT, usuario 1000, `setcap` en `worker-launch`)
- Test: `docker/aio/tests/test_compose.sh`

**Interfaces:**
- Consumes: `create_app` (Task 2), `apple.wrapper_status` (Task 5).
- Produces: el entrypoint lanza uvicorn en `0.0.0.0:8765` dentro y, si existe `/data/apple/rootfs`, `wrapperd` con `WRAPPER_ROOTFS=/data/apple/rootfs`, `WRAPPER_PORT=8080`, `WRAPPER_HOST=127.0.0.1`; lo relanza si cae (máx. 3 por minuto); tras `install_apk` la app le pide arrancarlo. `compose.yaml` publica `127.0.0.1:${AIO_PORT:-8765}:8765`, monta `${MUSIC_DIR}:/music`, volúmenes `config` y `apple`, capacidades de Global Constraints, `restart: unless-stopped`.

- [ ] **Step 1:** `test_compose.sh`: `docker compose up -d`; `curl -H 'Host: localhost' 127.0.0.1:8765/health` → 200; desde otra IP de la red no responde; con un rootfs preparado (Task 0) `GET /api/apple` → `logged_out` o `logged_in`; `docker compose down` (sin `-v`) + `up` conserva `/data/config/settings.json`.
- [ ] **Step 2:** Falla. **Step 3:** Implementar. **Step 4:** Pasa. Commit.

### Task 7: Páginas (es/en)

**Files:**
- Create: `aio/templates/{base,inicio,cuentas,apple,ajustes}.html`, `aio/static/app.css`, `aio/static/app.js`, `aio/i18n.py`
- Test: `aio/tests/test_pages.py`

- [ ] **Step 1:** Tests: cada página responde 200 en `es` y `en` (`?lang=` o `Accept-Language`); la de inicio sin ninguna cuenta muestra el enlace al asistente; ningún texto en inglés en la versión `es` (lista de claves de `i18n.py` completa en ambos idiomas).
- [ ] **Step 2:** Fallan. **Step 3:** Implementar (HTML simple, JS mínimo que consulta `/api/jobs` cada 2 s). **Step 4:** Pasan; revisión manual en el navegador. Commit.

### Task 8: Lanzadores y actualización

**Files:**
- Create: `docker/aio/Iniciar.bat`, `docker/aio/iniciar.sh`, `docker/aio/LEEME.txt`
- Test: `docker/aio/tests/test_launcher.ps1`

**Interfaces:**
- `Iniciar.bat`: comprueba `docker info` (si falla: mensaje "Abre Docker Desktop" / "activa la virtualización" con enlace a la guía y sale, Review Focus 5); la primera vez abre un selector de carpeta (PowerShell `FolderBrowserDialog`) y escribe `.env` con `MUSIC_DIR="<ruta>"`; `docker compose pull` + `up -d`; espera `/health` y abre `http://localhost:8765`.

- [ ] **Step 1:** `test_launcher.ps1`: ruta con espacios, acentos y `＂` en `.env` → `docker compose config` la resuelve bien (Review Focus 2); con Docker parado el bat sale con el mensaje y código ≠ 0.
- [ ] **Step 2:** Falla. **Step 3:** Implementar. **Step 4:** Pasa. Commit.

### Task 9: Publicación

**Files:**
- Create: `.github/workflows/aio-image.yml`, `docs/AIO_GUIDE.md` (es/en con capturas), `docker/aio/web/index.html` (página de descarga para la web del dueño)

- [ ] **Step 1:** Preguntar al dueño antes de hacer público `np3ir/orpheusdl-applemusic` (irreversible en la práctica); no seguir sin su sí.
- [ ] **Step 2:** Workflow: en tag `aio-v*` construye la imagen amd64 (binarios del wrapper desde un release asset con sha256 del Task 0) y la publica en `ghcr.io/np3ir/orpheusdl-aio` y `docker.io/np3ir/orpheusdl-aio` (secretos `DOCKERHUB_USERNAME`/`DOCKERHUB_TOKEN` los crea el dueño); adjunta `orpheusdl-aio.zip` (compose + lanzadores + LEEME) al release. Comprobar que la imagen publicada pasa `test_image.sh` (sin APK ni librerías de Apple).
- [ ] **Step 3:** Página de descarga + guía para subir a la web del dueño (él decide dónde; se le entrega el HTML y el zip). Commit.

### Task 10: Prueba en una PC limpia

- [ ] **Step 1:** VM Windows 11 limpia: instalar Docker Desktop, descargar el zip desde la página, doble clic en `Iniciar.bat`, elegir una carpeta con espacios y acentos.
- [ ] **Step 2:** Asistente: cuentas de prueba del dueño en TIDAL/Qobuz/Deezer; subir el `.apkm` 1109, login de Apple con 2FA.
- [ ] **Step 3:** Descargar un álbum por enlace de cada servicio; comprobar FLAC en la carpeta, etiquetas y que una segunda vez se salta ("already in library").
- [ ] **Step 4:** Reiniciar la VM, abrir `Iniciar.bat`: sesiones conservadas, sin pedir nada. Actualizar a un tag nuevo: sesiones conservadas.
- [ ] **Step 5:** Anotar resultado en `docs/AIO_GUIDE.md` y en la memoria del proyecto.
