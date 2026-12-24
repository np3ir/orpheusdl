# OrpheusDL (np3ir fork)

Download music in **FLAC (top quality)** from **Tidal, Qobuz, Deezer and Apple Music**, also starting from **Spotify** links.
Paste a link and it downloads. With one extra command (`abq`) it downloads a whole
**artist, album, playlist or track**, picking — track by track — the service with
the **best FLAC**.

**[English](#english) · [Español](#español)**

> You need your own accounts for those services (a subscription for hi-res).
> Necesitas tus propias cuentas de esos servicios (con suscripción para el hi-res).

> [!WARNING]
> This app is for personal, educational, and archival purposes only. It is not affiliated
> with Tidal, Qobuz, Deezer, Apple Music or Spotify. Users must ensure their use complies
> with those services' terms of service and all applicable local copyright laws. Downloaded
> content is for personal use and may not be shared or redistributed. The developer assumes
> no responsibility for misuse of this app.

> [!WARNING]
> **Aviso.** Este programa es solo para uso personal, educativo y de archivo. No está
> afiliado a Tidal, Qobuz, Deezer, Apple Music ni Spotify. Cada usuario debe asegurarse de
> cumplir los términos de servicio de esas plataformas y las leyes de derechos de autor de
> su país. Lo descargado es para uso personal y no se puede compartir ni redistribuir. El
> desarrollador no se hace responsable del mal uso de este programa.

---

## English

There are **three versions** of the same program. All of them are in the [latest release](https://github.com/np3ir/orpheusdl/releases/latest).

| Version | Who it is for | How to install it |
|---|---|---|
| **Windows (original)** | You use the terminal and want every option | [Step by step, just below](#1-install-on-windows-step-by-step) |
| **elvigilante-aio** | Windows, Mac or Linux, all from the browser | Get `elvigilante-aio.zip` and follow the [guide](docs/AIO_GUIDE.md#english) (uses Docker Desktop) |
| **elvigilante for Android** | Download music straight to your phone | Get the `.apk` and follow the [guide](android/README.md#english) |

### 1) Install on Windows (step by step)

**Step A — install 3 programs** (once). Easiest: open **PowerShell** and paste:

```powershell
winget install Git.Git Python.Python.3.13 Gyan.FFmpeg
```

When it finishes, **close and reopen PowerShell** so it picks up what you installed.

> No `winget`? Download them by hand: [Git](https://git-scm.com/download/win),
> [Python 3.13](https://www.python.org/downloads/) (tick *"Add python.exe to PATH"*),
> [FFmpeg](https://www.gyan.dev/ffmpeg/builds/).

**Step B — download and install OrpheusDL.** Paste this in PowerShell:

```powershell
git clone https://github.com/np3ir/orpheusdl.git
cd orpheusdl
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

When it says **"Ready"**, **open a new terminal** and the commands work from any folder.

### 2) Add your accounts

Open the config file and fill in your details for each service:

```powershell
notepad "$HOME\orpheusdl\config\settings.json"
```

Find the `"modules"` section and fill in the user/password or tokens for Qobuz,
Tidal, Deezer and/or Spotify. Save and close. (That file is private and is **not**
uploaded to GitHub.)

**Apple Music** signs in with one command instead. It asks for your Apple Account and,
if Apple sends one, the 6-digit code. The password is not stored:

```powershell
cd $HOME\orpheusdl
.\.venv\Scripts\gamdl.exe auth
```

Every option in that file is explained in plain language here:
[docs/SETTINGS.md](docs/SETTINGS.md).

### 3) Use

**`orpheus`** — download whatever the link points to (track, album, playlist or artist):

```powershell
orpheus "https://open.qobuz.com/track/441053229"
```

**`abq`** — download an **artist, album, playlist or track** as the best FLAC,
searching all your services by ISRC (it picks, per track, where the best quality is):

```powershell
abq "https://tidal.com/artist/10411"              # a whole artist
abq "https://www.deezer.com/album/1603029"        # an album
abq "https://www.deezer.com/playlist/123456"      # a playlist
abq "https://tidal.com/browse/track/96594261"     # a single track
abq "https://open.spotify.com/playlist/6C6Es..."  # a Spotify playlist
```

A **Spotify** link works too: Spotify has no FLAC, so it's used only to read the
songs (by ISRC) and the audio is downloaded from your other services.

Tip: add `--dry` to **preview** what it would download, without downloading anything.

Choose quality (optional): `-q best` (default, the best) · `-q 24` (hi-res) · `-q 16` (CD).
Full `abq` guide: [docs/ARTIST_BEST_QUALITY.md](docs/ARTIST_BEST_QUALITY.md).

Everything is saved to the folder in `download_path` (in the config). You can stop
with **Ctrl-C** anytime; running it again skips what's already downloaded.

### Update to the latest version

```powershell
cd $HOME\orpheusdl
git pull --ff-only
Get-ChildItem modules -Directory | Where-Object { Test-Path "$($_.FullName)\.git" } | ForEach-Object { $_.Name; git -C $_.FullName pull --ff-only --recurse-submodules }
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

The third line updates the services (Qobuz, Tidal, Deezer, Spotify and Apple Music), which live
in their own folders. The last one adds anything missing. Your accounts and settings are kept.

### If something doesn't work

- **"orpheus/abq not recognized"** → open a **new terminal** (or restart Windows Terminal).
- Put the URL **in quotes** and without brackets: `"https://..."`, not `[text](url)`.
- Install **FFmpeg** and open a new terminal if it asks for it.
- More help: [docs/WINDOWS_COMMAND.md](docs/WINDOWS_COMMAND.md) ·
  [manual install](docs/INSTALL_WINDOWS.md).

---

## Español

Hay **tres versiones** del mismo programa. Todas están en la [última versión publicada](https://github.com/np3ir/orpheusdl/releases/latest).

| Versión | Para quién | Cómo se instala |
|---|---|---|
| **Windows (original)** | Usas la terminal y quieres todas las opciones | [Paso a paso, aquí abajo](#1-instalar-en-windows-paso-a-paso) |
| **elvigilante-aio** | Windows, Mac o Linux, todo desde el navegador | Baja `elvigilante-aio.zip` y sigue la [guía](docs/AIO_GUIDE.md#español) (usa Docker Desktop) |
| **elvigilante para Android** | Bajar música directo al teléfono | Baja el `.apk` y sigue la [guía](android/README.md#español) |

### 1) Instalar en Windows (paso a paso)

**Paso A — Instala 3 programas** (una sola vez). Lo más fácil: abre **PowerShell** y pega:

```powershell
winget install Git.Git Python.Python.3.13 Gyan.FFmpeg
```

Cuando termine, **cierra y vuelve a abrir PowerShell** (para que reconozca lo instalado).

> ¿No tienes `winget`? Descárgalos a mano: [Git](https://git-scm.com/download/win),
> [Python 3.13](https://www.python.org/downloads/) (marca *"Add python.exe to PATH"*),
> [FFmpeg](https://www.gyan.dev/ffmpeg/builds/).

**Paso B — Descarga e instala OrpheusDL.** Pega esto en PowerShell:

```powershell
git clone https://github.com/np3ir/orpheusdl.git
cd orpheusdl
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

Al terminar dirá **"Ready"**. **Abre una terminal nueva** y ya puedes usar los comandos
desde cualquier carpeta.

### 2) Poner tus cuentas

Abre el archivo de configuración y escribe tus datos de cada servicio:

```powershell
notepad "$HOME\orpheusdl\config\settings.json"
```

Busca la sección `"modules"` y rellena usuario/contraseña o tokens de Qobuz, Tidal,
Deezer y/o Spotify. Guarda y cierra. (Ese archivo es privado y **no** se sube a GitHub.)

**Apple Music** se conecta con un comando. Te pide tu cuenta de Apple y, si Apple lo
manda, el código de 6 dígitos. La contraseña no se guarda:

```powershell
cd $HOME\orpheusdl
.\.venv\Scripts\gamdl.exe auth
```

Cada opción de ese archivo está explicada en lenguaje sencillo aquí:
[docs/SETTINGS.md](docs/SETTINGS.md).

### 3) Usar

**`orpheus`** — baja lo que sea del enlace (canción, álbum, playlist o artista):

```powershell
orpheus "https://open.qobuz.com/track/441053229"
```

**`abq`** — baja **artista, álbum, playlist o track** al mejor FLAC, buscando en todos
tus servicios por ISRC (elige, tema por tema, dónde está la mejor calidad):

```powershell
abq "https://tidal.com/artist/10411"              # artista completo
abq "https://www.deezer.com/album/1603029"        # un álbum
abq "https://www.deezer.com/playlist/123456"      # una playlist
abq "https://tidal.com/browse/track/96594261"     # un solo tema
abq "https://open.spotify.com/playlist/6C6Es..."  # una playlist de Spotify
```

Un enlace de **Spotify** también sirve: Spotify no tiene FLAC, así que solo se usa
para leer los temas (por ISRC) y el audio se baja de tus otros servicios.

Truco: añade `--dry` para **ver primero** qué bajaría, sin descargar nada.

Elegir calidad (opcional): `-q best` (por defecto, la mejor) · `-q 24` (hi-res) · `-q 16` (CD).
Guía completa de `abq`: [docs/ARTIST_BEST_QUALITY.md](docs/ARTIST_BEST_QUALITY.md).

Todo se guarda en la carpeta que pusiste en `download_path` (en la config).
Puedes cortar con **Ctrl-C** cuando quieras; al volver a lanzarlo salta lo ya descargado.

### Actualizar a la última versión

```powershell
cd $HOME\orpheusdl
git pull --ff-only
Get-ChildItem modules -Directory | Where-Object { Test-Path "$($_.FullName)\.git" } | ForEach-Object { $_.Name; git -C $_.FullName pull --ff-only --recurse-submodules }
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

La tercera línea actualiza los servicios (Qobuz, Tidal, Deezer, Spotify y Apple Music), que van
en carpetas aparte. La última añade lo que falte. Tus cuentas y ajustes se conservan.

### Si algo no funciona

- **"orpheus/abq no se reconoce"** → abre una **terminal nueva** (o reinicia Windows Terminal).
- Pega la URL **entre comillas** y sin corchetes: `"https://..."`, no `[texto](url)`.
- Instala **FFmpeg** y ábrelo en una terminal nueva si te lo pide.
- Más ayuda: [docs/WINDOWS_COMMAND.md](docs/WINDOWS_COMMAND.md) ·
  [instalación manual](docs/INSTALL_WINDOWS.md).

---

<details>
<summary><b>Technical details (advanced) · Detalles técnicos</b></summary>

A hardened, quality-first fork of [OrpheusDL](https://github.com/bascurtiz/OrpheusDL)
(based on OrfiTeam/OrpheusDL), tuned for **building a large, clean, high-quality
library automatically**, where correctness and account safety matter more than speed.

### What this fork adds
- **Per-service rate limiting** (`utils/rate_limit.py`, `modules.<svc>.rate_limit_rpm`):
  spaces API requests so an account is not flagged. `0` = disabled. Only metadata is
  paced; audio streams at full speed.
- **FLAC-only** (`global.codecs.flac_only`, default `true`): the modules refuse
  non-FLAC transfers.
- **Cross-service ISRC de-duplication**: reuses an album folder when tracks match by
  ISRC (avoids `(2)/(3)` copies of the same recording).
- **Library-wide ISRC index** (opt-in): see [docs/DEDUPE_OPERATIONS.md](docs/DEDUPE_OPERATIONS.md)
  and [docs/DEDUPE_DESIGN.md](docs/DEDUPE_DESIGN.md).
- **Crash-safe config**: `settings.json` is written atomically with a `.bak` copy.
- **A-Z folder buckets by album artist**: `{artist_initials}` in a path template is the
  album artist's **literal first letter** — `The Weeknd` → `T` (no article stripping), and
  a track's featured guests never change the bucket (it follows `{album_artist}`, not the
  first credited artist). Pair them, e.g.
  `album_format = "{artist_initials}/{album_artist}/({release_year}) {name}"`, so every
  album by an artist lands under one letter.
- **Qobuz token precedence**: a token pasted into `settings.json`
  (`modules.qobuz.auth_token`) wins over any stale token cached in `loginstorage.bin`.
  When the token expires (~monthly), paste a fresh one into the config and it works
  immediately — nothing else to do. (Qobuz accounts that authenticate only by token/OAuth
  can't be auto-refreshed from email/password.)
- **`artist_best_quality.py` (command `abq`)**: any Tidal/Deezer/Qobuz/Apple Music link
  (artist/album/playlist/track) → best FLAC across your services by ISRC.
  Permanent options in `settings.json → global.artist_best_quality`. See
  [docs/ARTIST_BEST_QUALITY.md](docs/ARTIST_BEST_QUALITY.md).

### The two commands
`orpheus.cmd` and `abq.cmd` live in the install folder, which the installer adds to
PATH, so both commands work from anywhere. On Linux/macOS use the equivalents
`python orpheus.py <url>` / `python artist_best_quality.py <url>`.

### Service modules (separate repos)
The installer clones them into `modules/` automatically. For a manual install:

| Module | Repo | Branch |
|---|---|---|
| Qobuz  | [np3ir/orpheusdl-qobuz](https://github.com/np3ir/orpheusdl-qobuz)   | `feat/rate-limit-flac-only` |
| Deezer | [np3ir/OrpheusDL-deezer](https://github.com/np3ir/OrpheusDL-deezer) | `feat/rate-limit-flac-only` |
| Tidal  | [np3ir/orpheusdl-tidal](https://github.com/np3ir/orpheusdl-tidal)   | `feat/rate-limit-flac-only` |
| Spotify| [np3ir/orpheusdl-spotify](https://github.com/np3ir/orpheusdl-spotify) | `codex/flac-only` |
| Apple Music | [np3ir/orpheusdl-applemusic](https://github.com/np3ir/orpheusdl-applemusic) | `main` |

### Manual installation (Linux/macOS or without `install.ps1`)
```bash
git clone https://github.com/np3ir/orpheusdl.git
cd orpheusdl
git clone -b feat/rate-limit-flac-only https://github.com/np3ir/orpheusdl-qobuz.git  modules/qobuz
git clone -b feat/rate-limit-flac-only https://github.com/np3ir/OrpheusDL-deezer.git modules/deezer
git clone --recurse-submodules -b feat/rate-limit-flac-only https://github.com/np3ir/orpheusdl-tidal.git modules/tidal
git clone -b codex/flac-only https://github.com/np3ir/orpheusdl-spotify.git modules/spotify
git clone https://github.com/np3ir/orpheusdl-applemusic.git modules/applemusic
python -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements-core.txt -r modules/applemusic/requirements.txt
python orpheus.py <url>            # the first run creates config/settings.json
```

### Key configuration (`config/settings.json`)
- `general.download_path` — library root (e.g. `Z:\`).
- `general.download_quality` — `lossless`.
- `codecs.flac_only` — refuse non-FLAC transfers.
- `global.artist_best_quality` — `abq` options (`default_quality`, `prefer_order`, …).
- `modules.<service>.rate_limit_rpm` — per-service request pacing.

### Credits
Upstream: [bascurtiz/OrpheusDL](https://github.com/bascurtiz/OrpheusDL) and
[OrfiTeam/OrpheusDL](https://github.com/OrfiTeam/OrpheusDL). For personal, lossless,
quality-first archival use — respect each platform's terms of service.

</details>
