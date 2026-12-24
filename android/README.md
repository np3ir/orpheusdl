# elvigilante para Android / for Android

[Español](#español) · [English](#english)

## Español

Baja música en FLAC directo a tu teléfono desde Qobuz, TIDAL, Deezer y Apple Music, con tus propias cuentas.
Pegas un enlace, la app busca la misma canción en todos tus servicios y baja la mejor calidad.
También lee enlaces de Spotify.

**Necesitas:** Android 10 o más nuevo, un teléfono de 64 bits (arm64) y una suscripción en los servicios que uses.

### Instalar

1. En el teléfono, baja el archivo `.apk` de la [última versión](https://github.com/np3ir/orpheusdl/releases/latest).
2. Ábrelo. Android te pedirá permiso para instalar apps desde ese sitio: acéptalo solo para tu navegador o tu gestor de archivos.
3. Abre **elvigilante** y toca un servicio para entrar en tu cuenta.

La app no está en Google Play. Google está empezando a exigir que los desarrolladores se verifiquen, también para apps
instaladas por fuera de la tienda. Eso puede añadir pasos o bloquear la instalación en algunos países.
Google lo explica [aquí](https://developer.android.com/developer-verification/guides).

### Usar

1. Pega un enlace, o usa "Compartir" desde la app de música y elige elvigilante.
2. Elige **Mejor calidad** o **CD** y toca **Bajar**.
3. En **Cambiar** eliges la carpeta, el orden de las carpetas y los nombres de los archivos.

Acepta canciones, álbumes, playlists y artistas. Los sellos, solo con enlaces de Qobuz.
Para actualizar, instala el `.apk` nuevo encima: tus cuentas y tu música se quedan.

### Aviso

Este programa es solo para uso personal, educativo y de archivo. No está afiliado a Tidal, Qobuz, Deezer, Apple Music ni Spotify. Cada usuario debe asegurarse de cumplir los términos de servicio de esas plataformas y las leyes de derechos de autor de su país. Lo descargado es para uso personal y no se puede compartir ni redistribuir. El desarrollador no se hace responsable del mal uso de este programa.

---

## English

Download music in FLAC straight to your phone from Qobuz, TIDAL, Deezer and Apple Music, with your own accounts.
Paste a link and the app looks for the same song on all your services and downloads the best quality.
It also reads Spotify links.

**You need:** Android 10 or newer, a 64-bit (arm64) phone, and a subscription to the services you use.

### Install

1. On the phone, get the `.apk` file from the [latest release](https://github.com/np3ir/orpheusdl/releases/latest).
2. Open it. Android asks for permission to install apps from that source: allow it only for your browser or file manager.
3. Open **elvigilante** and tap a service to sign in.

The app is not on Google Play. Google is starting to require developers to be verified, also for apps installed
from outside the store. That may add steps or block the install in some countries.
Google explains it [here](https://developer.android.com/developer-verification/guides).

### Use

1. Paste a link, or use "Share" in your music app and choose elvigilante.
2. Choose **Best quality** or **CD** and tap **Download**.
3. Under **Change** you choose the folder, how folders are arranged and how files are named.

It takes tracks, albums, playlists and artists. Labels, only from Qobuz links.
To update, install the new `.apk` on top: your accounts and music stay.

### Warning

This app is for personal, educational, and archival purposes only. It is not affiliated with Tidal, Qobuz, Deezer, Apple Music or Spotify. Users must ensure their use complies with those services' terms of service and all applicable local copyright laws. Downloaded content is for personal use and may not be shared or redistributed. The developer assumes no responsibility for misuse of this app.

---

## Build it yourself

Needs JDK 17, the Android SDK (platform 36, build-tools 36.0.0) and Python 3.12.

```bash
python tools/fetch_orpheus.py   # packs the pinned OrpheusDL commits into the app
./gradlew assembleRelease       # unsigned unless signing/keystore.properties exists
```

The native pieces are already built; `native/` has their sources and build scripts
(`alac2flac`, and [gamdl](https://github.com/glomatico/gamdl) 5.0, MIT, patched for Android).
