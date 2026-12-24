# Task 0 spike — Wrapper-v2 sin librerías de Apple en la imagen (2026-12-07)

**Resultado: GO.**

## Qué se probó
1. `build_bins.sh` (WSL del dueño) construye la etapa `builder` del `Dockerfile` de
   wrapper-v2 c87379d con el `.apkm` 1109 del dueño y copia **solo** 3 binarios a `dist/`:

   | binario | tamaño | sha256 |
   |---|---|---|
   | `wrapperd` | 3,3 MB | `ef2dc1ec834bdeedf0b313ebe73f84c5d7b3a1d32c9865985a99e7c2b2eebd33` |
   | `worker-launch` | 22 KB | `9fc343b6ffc5abd361fbe1686768929d62b16981ac86975142fdbd4519c35bd8` |
   | `apple-music-worker` | 424 KB | `c10642d9eabd95f65b6476d93deab2cd551733faae8982d2eabbfe3205715ed4` |

   Son idénticos byte a byte a los de la imagen privada `wrapper-v2:local`.
   `apple-music-worker` enlaza `libc++_shared.so` de forma **dinámica**
   (`NEEDED libc++_shared.so`, `RUNPATH /system/lib64`, intérprete `/system/bin/linker64`):
   no lleva código de Apple dentro, lo carga del rootfs en tiempo de ejecución.
2. Imagen de prueba `debian:13.2` + los 3 binarios + `vendor/android-system` público +
   `tools/` + `profiles/`, `setcap` en `worker-launch`, `USER 1000`. Búsqueda de
   `libandroidappmusic*`, `libstoreservicescore*`, `libc++_shared.so`, `*.apk*` en la
   imagen: **vacía**.
3. Contenedor con `--init --cap-drop ALL --cap-add SYS_ADMIN --cap-add SYS_CHROOT
   --security-opt apparmor:unconfined` y un volumen en `/data/apple`, **sin tmpfs**:
   - `prepare_rootfs.py --arch x86_64 --apk /tmp/AppleMusic.apkm --worker
     /srv/wrapper/bin/apple-music-worker --output /data/apple/rootfs` como uid 1000 → rc 0
     ("Staged verified x86_64 rootfs"), 117 MB.
   - `wrapperd` con `WRAPPER_ROOTFS=/data/apple/rootfs WRAPPER_LAUNCHER=/usr/local/bin/worker-launch
     WRAPPER_HOST=127.0.0.1 WRAPPER_PORT=8080` → `GET /health` 200, `GET /session` 200
     `logged_out`, log `worker.started`.
   - Con una copia (tar, solo lectura) del volumen `wrapper-v2_wrapper_data` en
     `rootfs/data/data/com.apple.android.music/files`: `POST /session/restore` → 200,
     `state: authenticated`, `GET /session/credentials` → 200 con `dev_token` y
     `music_user_token`.
   - El wrapper real del dueño siguió `authenticated` durante y después de la prueba.
   - Contenedor, volumen de prueba (con la copia de la sesión) e imagen de prueba borrados.

## Lo que esto cambia en el plan (para Task 1, 5, 6)
- `prepare_rootfs.py` necesita `--worker <ruta del apple-music-worker>`; por defecto busca
  `build/x86_64/android/apple-music-worker`.
- Necesita `tools/` **y** `profiles/` (los perfiles se leen de `<raíz>/profiles`).
- El `tmpfs` en `rootfs/tmp` no hace falta cuando el rootfs vive en un volumen escribible
  (el tmpfs del compose original es por `read_only: true`). Con el rootfs creado en tiempo
  de ejecución, un tmpfs de Docker en esa ruta además rompería `prepare_rootfs.py`
  ("output must not exist").
- `wrapperd` no restaura la sesión al arrancar: hay que llamar `POST /session/restore`
  (el entrypoint/app lo hace tras arrancarlo; el módulo `applemusic` ya lo hace también).
- La imagen no trae `pkill`: el entrypoint debe guardar el PID del hijo `wrapperd`.

## No probado aquí
- Descarga/descifrado real de una canción a través de este wrapper (se probará en Task 6
  con el contenedor completo).
