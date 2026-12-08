# OrpheusDL "todo en uno" en Docker — diseño (2026-12-07)

## Para qué
El dueño quiere que **otra persona, sin conocimientos técnicos**, tenga en su computadora
todo lo que él usa (descargar la mejor calidad entre TIDAL, Qobuz, Deezer y Apple Music),
**instalando Docker y nada más**, y usándolo con clics. Cada persona usa **sus propias
cuentas**: nunca se comparten las del dueño. Para el dueño, además, es más fácil de mantener
que un instalador de Windows, y la misma imagen sirve para el proyecto pendiente de
descargar directo en el NAS (memoria `nas-descargas-docker`).

## Objetivos
- **Un solo contenedor** con todo: OrpheusDL + `abq` + módulos de los 4 servicios + FFmpeg +
  `gamdl` + Wrapper-v2 (Apple).
- **Imagen pública** (GitHub Container Registry, `ghcr.io/np3ir/...`), multi-arquitectura si
  sale barato (amd64 obligatorio; arm64 para un NAS ARM, opcional).
- **Se usa desde el navegador** en `http://localhost:<puerto>`: pegar enlace → descargar →
  ver progreso y resultado.
- **Asistente de primera vez** en la misma página: carpeta de música (la elige el lanzador),
  inicio de sesión en cada servicio que la persona tenga, y Apple opcional.
- **Actualizar con un clic** (bajar la imagen nueva) sin perder sesiones ni configuración.
- Español e inglés en la interfaz (los docs del proyecto ya son bilingües).

## No objetivos (v1)
- El proceso nocturno de biblioteca (`tools/nas_library`), tidmon, el vigilante de playlists,
  Mixed In Key: son del flujo del dueño, no del usuario final.
- Acceso desde otras máquinas de la red o desde internet.
- Instalador de Windows (.exe). Se descartó a favor de Docker (decisión del dueño).

## Anti-objetivos (sería un fracaso aunque funcione)
- Que la imagen pública contenga **software de Apple** (la app Android de Apple Music o sus
  librerías). Wrapper-v2 avisa explícitamente "do not publish" la imagen que construye.
- Que la página quede expuesta en la red sin contraseña.
- Que una actualización borre la sesión de Apple (no usar `docker compose down -v`).
- Que la persona tenga que abrir una terminal para el uso normal.

## Restricciones conocidas (verificadas 2026-12-07)
- **Wrapper-v2** (glomatico, auditado c87379d) se construye desde la app Android de Apple Music
  (`.apkm`, versión **fijada**: perfil `apple-music-1109` = 3.6.0-beta-1109). `prepare_rootfs.py`
  extrae las librerías de Apple y verifica hashes del manifiesto; otra versión del APK es
  rechazada. Si Apple cambia la versión, hay que actualizar el perfil y publicar imagen nueva.
- El worker nativo se **enlaza** contra el `libc++_shared.so` de Apple al compilar
  (`-DAPPLE_LIBCXX`) y necesita el NDK r23b + Rust. El rootfs final lleva las librerías de Apple.
- El contenedor del wrapper necesita `cap_add: SYS_ADMIN, SYS_CHROOT`,
  `security_opt: apparmor:unconfined`, `init: true` y un `tmpfs` en `rootfs/tmp`; el binario
  `worker-launch` lleva capacidades de archivo (`setcap`).
- El wrapper ya expone HTTP para iniciar sesión: `POST /session/login`, `GET/POST
  /session/challenge` (2FA), `GET /session`, `POST /session/restore`, `GET /session/credentials`.
- Inicio de sesión de los módulos: Deezer = email+contraseña o ARL; Qobuz = usuario+contraseña
  o token; TIDAL = (verificar, ver abajo); Spotify = solo metadatos, opcional.
- OrpheusDL necesita Python 3.13 y `librespot==0.0.10` / `protobuf==3.20.1` (requirements-core).
- El módulo `applemusic` está hoy en un repo **privado**; el dueño decidió "todo público".

## Enfoques considerados
1. **Instalador de Windows con Python incluido (Inno Setup).** Programa "normal", Apple como
   opción. Descartado por el dueño: más difícil de mantener que una imagen.
2. **Docker todo en uno (elegido).** Un entorno único para la persona, para el dueño y para un
   NAS. A cambio, la persona instala Docker Desktop y necesita la virtualización activada.
3. **PyInstaller .exe.** Descartado: OrpheusDL carga módulos desde carpetas y librespot suele
   romperse empaquetado.
Variante descartada dentro de Docker: **dos contenedores** (orpheus + wrapper). El dueño
prefiere uno solo; se acepta que el contenedor único lleve las capacidades que pide el wrapper.

## Diseño (lo decidido)
### Imagen
- Una imagen pública con: Python 3.13 + OrpheusDL (np3ir/orpheusdl main) + módulos qobuz,
  deezer, tidal, spotify (repos públicos ya existentes, ramas actuales) + `applemusic` (repo
  hecho público) + FFmpeg + `gamdl` 4.1.x + binarios del Wrapper-v2 (`wrapperd`,
  `worker-launch`, `apple-music-worker`) + el sistema Android **público** que trae el wrapper en
  `vendor/` + `prepare_rootfs.py` + la app web.
- **Sin** APK ni librerías de Apple dentro.
- Los binarios del worker se compilan en la máquina del dueño (o en CI) **contra** el
  `libc++_shared.so` de Apple (necesario para el enlace) y se publican solos: no contienen
  código de Apple, solo lo referencian. Si el enlace resultara exigir el lib en la imagen,
  ver "Riesgos".
- Un supervisor mínimo dentro (p. ej. el propio servidor web lanzando `wrapperd` como hijo, o
  `tini` + script) arranca la web siempre y el wrapper solo cuando el rootfs de Apple existe.

### Primer uso de Apple (en el contenedor, sin terminal)
1. La página explica de dónde sacar **exactamente** la versión fijada del `.apkm` y pide
   subirlo.
2. El contenedor corre `prepare_rootfs.py` → rootfs en un **volumen** persistente (con las
   librerías de Apple extraídas del archivo de la propia persona), verifica hashes y borra el
   `.apkm` subido.
3. Arranca `wrapperd`; la página pide Apple ID + contraseña y, si llega, el código 2FA
   (endpoints `/session/login` y `/session/challenge`). La sesión queda en el volumen.

### Página web
- Solo en `127.0.0.1` (el `compose.yaml` publica `127.0.0.1:<puerto>`), y además la app
  rechaza peticiones cuyo `Host`/`Origin` no sea localhost (protección contra DNS rebinding y
  CSRF). Sin cuentas de usuario.
- Pantallas: Inicio (pegar enlace, calidad, botón Descargar, cola con progreso y resultado),
  Cuentas (estado y login de cada servicio), Apple (subir APK, login, 2FA), Ajustes (calidad,
  servicios activos), Actualizar.
- Las descargas usan `abq` tal cual (mejor calidad entre los servicios con sesión), una a la
  vez; el progreso se lee de su salida.

### Datos y carpetas
- Volumen `config`: `settings.json`, sesiones de módulos, índice ISRC, alias de carpetas.
- Volumen `apple`: rootfs y sesión del wrapper.
- Carpeta de música de la persona montada como `/music` (destino de `abq`), con el mismo
  orden de carpetas que hoy (inicial/artista/(año) álbum).
- Índice ISRC: se construye solo la primera vez sobre `/music` y se mantiene al descargar.

### Instalar y arrancar (lo que ve la persona)
- Un zip pequeño (o una página de descarga) con `compose.yaml` + `Iniciar.bat` (Windows) /
  `iniciar.sh` (Mac/Linux): pregunta la carpeta de música la primera vez (selector de
  carpetas), la guarda en `.env`, hace `docker compose up -d` y abre el navegador.
- `Actualizar` = `docker compose pull` + `up -d` (botón en la página que avisa y lo pide al
  lanzador, o el propio `Iniciar.bat` lo hace al abrir).

### Dónde se publica (propuesta, pendiente del dueño)
- **Imagen:** GitHub Container Registry (`ghcr.io/np3ir/orpheusdl-aio`), gratis y sin límite de
  descargas para imágenes públicas, ligado a la cuenta np3ir y publicable con GitHub Actions.
  **Además** Docker Hub (`np3ir/orpheusdl-aio`) desde el mismo CI: es el registro que busca
  Docker Desktop en su barra de búsqueda, así la persona puede encontrarlo por nombre con clics.
- **Página de descarga, lanzador (zip con `compose.yaml` + `Iniciar.bat`/`iniciar.sh`) y guía
  con capturas: en la página web del dueño** (decisión 2026-12-07), con copia del zip en GitHub
  Releases. La imagen en sí no va en la web: Docker solo la baja de un registro (GHCR/Docker
  Hub); un registro propio en el VPS mínimo ($3) no aguanta imágenes de ~1 GB.
- Wrapper-v2 es de dominio público (LICENSE), así que sus binarios se pueden republicar; el
  worker enlaza al libc++ de Apple de forma dinámica (`-rpath /system/lib64`), sin copiarlo.
- Riesgo: GitHub y Docker Hub retiran contenido ante reclamos (DMCA). Si una plataforma lo
  retira, la otra sigue; el `compose.yaml` puede apuntar a cualquiera de las dos.

## Riesgos y lo que hay que comprobar primero (spike)
1. **Worker sin librerías de Apple en la imagen**: confirmar que `apple-music-worker`
   compilado contra el libc++ de Apple carga en otra máquina con el rootfs que genera
   `prepare_rootfs.py` del APK del usuario. Si no, alternativa: compilar el worker dentro del
   contenedor en el primer uso (exige NDK+Rust en la imagen: varios GB) — evitar si se puede.
2. **Wrapper en contenedor único**: que `worker-launch` (setcap) funcione con el usuario de la
   app y con `read_only`/`tmpfs` combinados con el resto de procesos.
3. **Login de TIDAL sin terminal**: comprobar qué flujo usa el módulo (enlace + código de
   dispositivo encaja en una página; si pide algo interactivo por consola, adaptarlo).
4. **Docker Desktop en Windows**: comprobar en una VM limpia que `cap_add`/`apparmor` del
   compose no fallan en Docker Desktop (WSL2).
5. **Versión fijada del APK**: si apkmirror deja de ofrecer la 1109, el usuario no puede activar
   Apple hasta que se actualice el perfil del wrapper.

## Lo que queda al constructor
- Framework de la web (preferir lo que ya hay en dependencias; FastAPI o Flask mínimo; sin
  JS pesado), diseño de la cola, formato de progreso.
- Estructura del Dockerfile (multi-etapa), base Debian/Python, tamaño final.
- CI para publicar la imagen (GitHub Actions) o publicación manual desde el PC.
- Nombre de la imagen y del puerto por defecto.

## Llamadas hechas por Claude (revisables)
- Puerto solo en localhost + comprobación de Host/Origin, sin contraseña.
- v1 sin proceso nocturno ni tidmon.
- Una descarga a la vez.
- Spotify opcional (solo metadatos).
- Hacer público `np3ir/orpheusdl-applemusic` se confirma con el dueño en el momento de
  hacerlo (es irreversible en la práctica).
