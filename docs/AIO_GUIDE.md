# El Vigilante — Descargas (elvigilante-aio)

[Español](#español) · [English](#english)

Guía en línea: https://djelvigilante.com/aio

---

## Español

Descarga canciones, álbumes, artistas y playlists en la mejor calidad (FLAC) de TIDAL, Qobuz, Deezer y Apple Music.
El programa busca la misma canción en tus servicios y baja la mejor versión.
Se usa desde el navegador, y solo hace falta instalar Docker Desktop.

**Usa tus propias cuentas.** Hace falta una suscripción activa en cada servicio con el que quieras descargar.
Tus contraseñas se quedan en tu computadora.

### 1. Instala Docker Desktop (solo la primera vez)

1. Descárgalo gratis: https://www.docker.com/products/docker-desktop/
   - **Windows 10/11**: el instalador normal. Si te pregunta, deja marcado "WSL 2".
   - **Mac**: elige "Apple Silicon" si tu Mac tiene chip M1, M2, M3 o M4. Elige "Intel" si es más viejo.
   - **Linux**: sigue las instrucciones de la misma página.
2. Ábrelo una vez y espera a que abajo diga **"Engine running"** o **"Running"**.
3. Si en Windows dice que falta la virtualización, actívala en la BIOS. Busca "Virtualization", "VT-x" o "SVM" y ponla en "Enabled".

### 2. Descarga el programa

1. Descarga **elvigilante-aio.zip** desde https://djelvigilante.com/aio.
2. Descomprímelo en una carpeta que no vayas a borrar, por ejemplo `Documentos\elvigilante-aio`.

### 3. Ábrelo

- **Windows**: doble clic en **Iniciar.bat**.
- **Mac / Linux**: abre una Terminal en esa carpeta y escribe `./iniciar.sh`.

La primera vez:
1. Te pide la **carpeta de tu música**. Las canciones se guardan ahí, ordenadas así: `B/Bad Bunny/(2025) Nombre del álbum/`.
2. Descarga el programa (tarda unos minutos solo la primera vez).
3. Abre la página **http://localhost:8765** en tu navegador. Esa página es el programa.

### 4. Conecta tus cuentas (página "Cuentas")

Basta con una. Mientras más cuentas tengas, más posibilidades hay de encontrar la mejor calidad.

| Servicio | Qué pones |
|---|---|
| **TIDAL** | Pulsa "Conectar TIDAL", abre el enlace que aparece e inicia sesión allí. No escribes la contraseña en el programa. |
| **Qobuz** | Pulsa **Conectar Qobuz**, entra en la página de Qobuz y volverás al programa. |
| **Deezer** | Tu correo y contraseña. Otra opción es el "ARL" (un código de la sesión de Deezer en el navegador). |
| **Spotify** | Opcional. Solo sirve para leer enlaces y playlists de Spotify, no descarga de Spotify. |

Al pulsar "Guardar y probar", el programa comprueba la cuenta y te dice si funciona.

### 5. Apple Music (opcional, página "Apple Music")

Necesitas una cuenta de Apple con Apple Music activo. No hay que subir ningún archivo.

1. Escribe tu Apple ID y contraseña, y pulsa "Iniciar sesión". La contraseña solo se usa para entrar y no se guarda.
2. Si Apple te manda un código de 6 dígitos, escríbelo y pulsa "Enviar código". Tienes cinco minutos.

Apple cuenta este programa como un dispositivo más de tu cuenta, y permite un máximo de 10.
Si la sesión de Apple caduca, las descargas siguen con tus otros servicios. Vuelve a esta página para entrar otra vez.

**Si vienes de la versión 1:** ya no hace falta el archivo `.apkm`. Tus otras cuentas se conservan, pero en Apple tienes que entrar de nuevo.

### 6. Descarga música (página "Inicio")

1. Copia un enlace de TIDAL, Qobuz, Deezer, Apple Music o Spotify: una canción, un álbum, un artista o una playlist.
2. Pégalo, elige la calidad y pulsa **Descargar**.
3. Abajo ves el avance. Puedes poner varios enlaces y se bajan uno detrás de otro.

La primera vez, el programa revisa la música que ya tienes en tu carpeta, y eso puede tardar.
Lo que ya tienes no se vuelve a bajar.

### 7. Actualizar, cerrar y volver a abrir

- **Actualizar**: vuelve a abrir Iniciar.bat / iniciar.sh. Busca la versión nueva solo y conserva tus cuentas.
- **Cerrar**: puedes cerrar el navegador; el programa sigue en Docker sin molestar.
  Para pararlo del todo, en una Terminal dentro de la carpeta escribe `docker compose stop`.
- **Volver a abrir**: Iniciar.bat / iniciar.sh otra vez.

> **Nunca uses `docker compose down -v`.** Esa orden borra tus cuentas y la sesión de Apple.

### Problemas frecuentes

| Qué pasa | Qué hacer |
|---|---|
| "No encuentro Docker" | Instala Docker Desktop (paso 1) y vuelve a abrir Iniciar. |
| "Docker Desktop no está funcionando" | Abre Docker Desktop y espera a "Running". En Windows revisa la virtualización en la BIOS. |
| "La página no respondió" | Espera un minuto y vuelve a abrir Iniciar. Si sigue, reinicia Docker Desktop. |
| Una cuenta dice "Error al entrar" | Revisa usuario y contraseña. Comprueba que la suscripción está activa. |
| Quiero cambiar la carpeta de música | Borra el archivo `.env` de la carpeta del programa y vuelve a abrir Iniciar. Te la pregunta otra vez. |
| El puerto 8765 está ocupado | En el archivo `.env` añade la línea `AIO_PORT=8766` y vuelve a abrir Iniciar. |

### Aviso

Este programa es solo para uso personal, educativo y de archivo. No está afiliado a Tidal, Qobuz, Deezer, Apple Music ni Spotify. Cada usuario debe asegurarse de cumplir los términos de servicio de esas plataformas y las leyes de derechos de autor de su país. Lo descargado es para uso personal y no se puede compartir ni redistribuir. El desarrollador no se hace responsable del mal uso de este programa.

---

## English

Download songs, albums, artists and playlists in the best quality (FLAC) from TIDAL, Qobuz, Deezer and Apple Music.
The program looks for the same song on your services and gets the best version.
You use it from your browser, and you only need to install Docker Desktop.

**Use your own accounts.** You need an active subscription on each service you want to download from.
Your passwords stay on your computer.

### 1. Install Docker Desktop (first time only)

1. Download it for free: https://www.docker.com/products/docker-desktop/
   - **Windows 10/11**: the normal installer. If it asks, keep "WSL 2" ticked.
   - **Mac**: pick "Apple Silicon" if your Mac has an M1, M2, M3 or M4 chip. Pick "Intel" if it is older.
   - **Linux**: follow the instructions on the same page.
2. Open it once and wait until the bottom says **"Engine running"** or **"Running"**.
3. If Windows says virtualization is missing, turn it on in the BIOS. Look for "Virtualization", "VT-x" or "SVM" and set it to "Enabled".

### 2. Download the program

1. Download **elvigilante-aio.zip** from https://djelvigilante.com/aio.
2. Unzip it into a folder you will keep, for example `Documents\elvigilante-aio`.

### 3. Open it

- **Windows**: double-click **Iniciar.bat**.
- **Mac / Linux**: open a Terminal in that folder and type `./iniciar.sh`.

The first time:
1. It asks for your **music folder**. Songs are saved there, sorted like this: `B/Bad Bunny/(2025) Album name/`.
2. It downloads the program (a few minutes, first time only).
3. It opens **http://localhost:8765** in your browser. That page is the program.

### 4. Connect your accounts ("Accounts" page)

One is enough. The more accounts you have, the better the chance of finding the best quality.

| Service | What you enter |
|---|---|
| **TIDAL** | Press "Connect TIDAL", open the link it shows and sign in there. You never type the password into the program. |
| **Qobuz** | Press **Connect Qobuz**, sign in on the Qobuz page and you will come back to the program. |
| **Deezer** | Your email and password. You can use the "ARL" instead (a code from your Deezer browser session). |
| **Spotify** | Optional. Only used to read Spotify links and playlists; nothing is downloaded from Spotify. |

When you press "Save and test", the program checks the account and tells you whether it works.

### 5. Apple Music (optional, "Apple Music" page)

You need an Apple Account with an active Apple Music plan. There is no file to upload.

1. Enter your Apple ID and password and press "Sign in". The password is only used to sign in and is not kept.
2. If Apple sends a 6-digit code, type it and press "Send code". You have five minutes.

Apple counts this program as one more device of your account, and allows 10 at most.
If the Apple session expires, downloads go on with your other services. Come back to this page to sign in again.

**Coming from version 1:** the `.apkm` file is no longer needed. Your other accounts are kept, but you have to sign in to Apple again.

### 6. Download music ("Home" page)

1. Copy a TIDAL, Qobuz, Deezer, Apple Music or Spotify link: a song, album, artist or playlist.
2. Paste it, choose the quality and press **Download**.
3. Progress shows below. You can add several links; they download one after another.

The first time, the program checks the music already in your folder, which can take a while.
Songs you already have are not downloaded again.

### 7. Update, close and open again

- **Update**: open Iniciar.bat / iniciar.sh again. It finds the new version by itself and keeps your accounts.
- **Close**: you can close the browser; the program keeps running quietly in Docker.
  To stop it completely, type `docker compose stop` in a Terminal inside the folder.
- **Open again**: Iniciar.bat / iniciar.sh again.

> **Never run `docker compose down -v`.** It deletes your accounts and the Apple session.

### Common problems

| What happens | What to do |
|---|---|
| "Docker is not installed" | Install Docker Desktop (step 1) and open Iniciar again. |
| "Docker Desktop is not running" | Open Docker Desktop and wait for "Running". On Windows check virtualization in the BIOS. |
| "The page did not answer" | Wait a minute and open Iniciar again. If it persists, restart Docker Desktop. |
| An account says "Sign-in failed" | Check username and password. Check that the subscription is active. |
| I want another music folder | Delete the `.env` file in the program folder and open Iniciar again. It asks again. |
| Port 8765 is busy | Add the line `AIO_PORT=8766` to the `.env` file and open Iniciar again. |

### Warning

This app is for personal, educational, and archival purposes only. It is not affiliated with Tidal, Qobuz, Deezer, Apple Music or Spotify. Users must ensure their use complies with those services' terms of service and all applicable local copyright laws. Downloaded content is for personal use and may not be shared or redistributed. The developer assumes no responsibility for misuse of this app.
