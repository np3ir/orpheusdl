# Settings guide · Guía de ajustes (`config/settings.json`)

Plain-language explanation of every option. You don't need to understand all of
them — the defaults work. Change one, save the file, done.

Explicación en lenguaje sencillo de cada opción. No necesitas entenderlas todas:
los valores por defecto funcionan. Cambia una, guarda el archivo, y listo.

**[English](#english) · [Español](#español)**

> Open it with: `notepad "$HOME\orpheusdl\config\settings.json"`
> Ábrelo con: `notepad "$HOME\orpheusdl\config\settings.json"`

---

## English

The file has two big parts: **`global`** (how the program behaves) and
**`modules`** (your accounts for each service).

### general — the basics
| Option | What it does |
|---|---|
| `download_path` | The folder where your music is saved (e.g. `Z:\` or `D:/Music`). |
| `download_quality` | The quality to download. Use `lossless` (16-bit CD FLAC) or `hifi` (hi-res). |
| `search_limit` | How many results to show when you search. |
| `disabled_search_platforms` | Services to hide from search (a list, e.g. `["spotify"]`). |
| `concurrent_downloads` | How many tracks download at the same time. Higher = faster but heavier. |
| `progress_bar` | Show a progress bar while downloading (`true`/`false`). |
| `throttle_batch_size` | Pause after this many tracks to avoid hammering a service (`0` = off). |
| `throttle_pause_seconds` | How long that pause lasts, in seconds. |
| `create_platform_folder` | Put downloads in a subfolder named after the service. |
| `disable_subscription_checks` | Skip checking your plan before downloading (leave `false`). |
| `ignore_existing_files` | Skip files you already downloaded (recommended `true`). |
| `reverify_existing_files` | Re-check existing files every time (slower; usually `false`). |
| `isrc_library_dedup` | Don't download a song you already have, even in another folder (matched by ISRC). |
| `isrc_library_upgrade` | Keep only the best copy. When a song you already have is offered in higher quality (more bits or a higher sample rate), `abq` downloads it, checks the real file, puts it in place of the old one and deletes every lower-quality copy of that same recording (same ISRC and duration). If the new file turns out not to be better, it is dropped and your copy is left alone. |

### artist_downloading — when you download a whole artist
| Option | What it does |
|---|---|
| `return_credited_albums` | Also include albums where the artist only "appears on" (not their own). |
| `separate_tracks_skip_downloaded` | Skip singles you already have when grabbing an artist. |
| `prefer_highest_quality_edition` | If an album has several editions, pick the best-quality one. |
| `merge_same_name_albums` | Put different editions of the same album in one folder. |
| `explicit_content` | Which version to get: `both`, `prefer_explicit`, or clean only. |

### artist_best_quality — options for the `abq` command
| Option | What it does |
|---|---|
| `default_quality` | Quality used when you don't pass `-q`: `best`, `hires`/`24`, or `lossless`/`16`. |
| `disabled_services` | Services never downloaded from, e.g. `["qobuz"]` after cancelling a subscription. A link of such a service is still read (track list, ISRCs) and its songs come from the other services. `prefer_order` alone cannot do this: missing services are appended to it. Default `[]`. |
| `alternate_ties` | `true`: when services tie on quality, each song goes to one of them picked from its ISRC (split evenly among only the services that tie, same choice every run) instead of always the first of `prefer_order`, so no single account carries every download. Default `false`. |
| `search_only_services` | Services searched but never downloaded from, e.g. `["qobuz","deezer"]` after cancelling their subscriptions: their catalogues still add songs to the list, each song comes from the other services, and songs found only there are listed at the end of the run and in `not_downloadable.tsv`. Default `[]`. |
| `lyrics_folder` | Folder for the songs' lyrics, kept apart from the music (a lyrics file next to a song makes VirtualDJ treat it as karaoke), e.g. `E:\Letras`. Same artist/album layout and file name as the song in the library: time-synced lyrics as `.lrc` (preferred, TIDAL then Deezer), plain lyrics as `.txt`. Every abq run saves the missing lyrics of the link's songs that are in the library; `abq --lrc-only <link>` saves only lyrics, no audio. Plain `orpheus.py` downloads also save each new song's lyrics there (from the service it downloads from), never next to the song, even with `lyrics.save_synced_lyrics` on. Songs with no lyrics anywhere are retried after 30 days. Empty (default) = no lyrics. |
| `prefer_order` | Which service wins when quality ties (list, e.g. `["qobuz","tidal","deezer"]`). |
| `dedup_with_library` | Skip songs you already own (by ISRC). |
| `library_root` | Folder to compare against; empty = your download folder. |
| `credited_albums` | Include "appears on" albums by default for artist links. |
| `own_albums_only` | `true` = only the artist's own albums (skips compilations and collabs). Default `false` keeps every song the artist performs (including features) and drops only other artists' songs. |

### codecs — audio format
| Option | What it does |
|---|---|
| `flac_only` | Only download lossless FLAC; refuse lower-quality formats (recommended `true`). |
| `proprietary_codecs` | Allow special formats like MQA (usually `false`). |
| `spatial_codecs` | Allow surround/spatial audio like Dolby Atmos (usually `false`). |
| `include_dolby_atmos` | Also grab Atmos versions when available. |

### formatting — folder and file names
These are name patterns; the words in `{ }` are filled in automatically (artist,
album, year, track number, title…). You rarely need to change them.
| Option | What it does |
|---|---|
| `album_format` | Folder pattern for an album, e.g. `{album_artist}/({release_year}) {name}`. |
| `discography_format` | Folder pattern when downloading a whole artist. |
| `playlist_format` | Folder pattern for a playlist. |
| `track_filename_format` | File name pattern for each song. |
| `playlist_track_filename_format` | File name pattern for songs inside a playlist. |
| `single_full_path_format` | Path pattern for a single track download. |
| `metadata_separator` | Symbol between multiple artists/genres inside the tags. |
| `filename_separator` | Symbol between multiple artists in file names. |
| `split_metadata` | Store multiple artists/genres as separate values. |
| `enable_zfill` | Pad track numbers with a leading zero (01, 02…). |
| `force_album_format` | Always use the album folder pattern. |
| `use_album_artist_for_discography` | Group an artist's discography by album-artist. |
| `use_playlist_position` | Number files by their position in the playlist. |
| `use_album_position` | Number files by their position in the album. |
| `isrc_fallback` | If a track fails, try to get the same recording from another service (by ISRC). |
| `spotify_metadata_only` | Never stream audio from Spotify; use it only to read song info. |

#### Placeholders you can use in the name patterns
Write them exactly like `{name}`. Anything outside `{ }` is kept as-is, e.g.
`{album_artist}/({release_year}) {name}` → `Nat King Cole/(1957) Love Is the Thing`.
A `/` starts a new subfolder.

**Album folder** (`album_format`, `discography_format`):
| Placeholder | Meaning |
|---|---|
| `{name}` | Album title |
| `{artist}` / `{album_artist}` | The album's artist |
| `{release_year}` | Release year |
| `{quality}` | Quality badge, e.g. `[🅷 HI-RES]` |
| `{explicit}` | ` (explicit)` when the album is explicit |
| `{label}` | Record label |
| `{catalog_number}` | Catalog number |
| `{upc}` | Album barcode (UPC) |
| `{artist_initials}` | First letter of the artist (for A–Z folders) |
| `{platform}` | Service name (Qobuz/Tidal/…) |
| `{id}` | Album id on the service |

**Track file name** (`track_filename_format`, `playlist_track_filename_format`, `single_full_path_format`):
| Placeholder | Meaning |
|---|---|
| `{name}` | Song title |
| `{artist}` | Song artist(s) |
| `{album}` | Album name |
| `{album_artist}` | Album's main artist |
| `{track_number}` / `{total_tracks}` | Track number / total on the disc |
| `{disc_number}` / `{total_discs}` | Disc number / total discs |
| `{cd}` | `CD 1`, `CD 2`… only when the album has several discs |
| `{release_year}` / `{release_date}` | Year / full date |
| `{genres}` | Genre(s) |
| `{genre}` | First genre only (good for folders) |
| `{isrc}` | Recording code (ISRC) |
| `{upc}` | Album barcode |
| `{composer}` | Composer |
| `{label}` / `{catalog_number}` | Label / catalog number |
| `{quality}` | Codec, e.g. `FLAC` (or a badge for single tracks) |
| `{explicit}` | ` (explicit)` when explicit |
| `{playlist_position}` | Position in the playlist |
| `{platform}` | Service name |

**Playlist folder** (`playlist_format`):
| Placeholder | Meaning |
|---|---|
| `{name}` | Playlist name |
| `{creator}` | Who made the playlist |
| `{release_year}` | Year the playlist was created |
| `{num_tracks}` | Number of songs |
| `{explicit}` | ` (explicit)` when it contains explicit songs |
| `{platform}` | Service name |
| `{id}` | Playlist id |

### codec_conversion — converting after download
| Option | What it does |
|---|---|
| `codec_conversions` | Rules to convert one format into another (e.g. `alac` → `flac`). |
| `conversion_flags` | Extra quality settings for the conversion. |
| `conversion_keep_original` | Keep the original file after converting. |
| `ffmpeg_path` | Where FFmpeg is (leave `ffmpeg` if it's on your PATH). |
| `enable_undesirable_conversions` | Allow conversions that could lower quality (usually `false`). |

### module_defaults — where extra info comes from
| Option | What it does |
|---|---|
| `lyrics` | Which service to get lyrics from (`default` = the same as the download). |
| `covers` | Which service to get cover art from. |
| `credits` | Which service to get credits from. |

### lyrics — song lyrics
| Option | What it does |
|---|---|
| `embed_lyrics` | Save lyrics inside the music file. |
| `embed_synced_lyrics` | Save time-synced (karaoke) lyrics inside the file. |
| `save_synced_lyrics` | Also save a separate `.lrc` lyrics file. |

### covers — album art
| Option | What it does |
|---|---|
| `embed_cover` | Put the cover image inside the music file. |
| `main_compression` | Quality of the embedded cover (`high`/`low`). |
| `main_resolution` | Size in pixels of the embedded cover. |
| `save_original_cover_size` | Keep the full-size original cover too. |
| `save_external` | Also save the cover as a separate image file. |
| `external_format` | Format of that separate image (`jpg`/`png`). |
| `external_compression` | Quality of that separate image. |
| `external_resolution` | Size in pixels of that separate image. |
| `save_animated_cover` | Save the animated cover when a service has one. |

### playlist — playlist files
| Option | What it does |
|---|---|
| `save_m3u` | Create an `.m3u` playlist file. |
| `paths_m3u` | Use `absolute` or `relative` paths inside the playlist. |
| `extended_m3u` | Include extra info (title/artist) in the playlist file. |
| `group_by_album` | Organize the playlist's songs by album. |
| `m3u_only` | Only make the playlist file, don't download the songs. |
| `sync` | Keep a local folder matching the playlist. |
| `sync_remove_orphaned` | When syncing, delete local songs no longer in the playlist. |

### advanced
| Option | What it does |
|---|---|
| `advanced_login_system` | An alternative login handling (leave `false` unless you know you need it). |
| `debug_mode` | Print extra technical detail for troubleshooting. |

### modules — your accounts
Each service (`qobuz`, `tidal`, `deezer`, `spotify`) has its own fields for your
login (user/password, tokens or keys). Fill them in following each service's
README. One shared option:
| Option | What it does |
|---|---|
| `rate_limit_rpm` | Max requests per minute to that service, to protect your account (lower = gentler; `0` = no limit). |

`applemusic` (optional module) has no login in this file: sign in once with
`gamdl auth`. Its fields are `gamdl_path` (empty = the one next to Orpheus' Python),
`apple_auth_path` (gamdl's login file; empty = `~/.gamdl/apple-auth.json`), `storefront`
(empty = the account's own) and `download_interval` (minimum seconds between two downloads).

Your accounts are private and this file is **not** uploaded to GitHub.

---

## Español

El archivo tiene dos partes grandes: **`global`** (cómo se comporta el programa) y
**`modules`** (tus cuentas de cada servicio).

### general — lo básico
| Opción | Qué hace |
|---|---|
| `download_path` | La carpeta donde se guarda tu música (p. ej. `Z:\` o `D:/Music`). |
| `download_quality` | La calidad a descargar. Usa `lossless` (FLAC de CD, 16-bit) o `hifi` (hi-res). |
| `search_limit` | Cuántos resultados mostrar al buscar. |
| `disabled_search_platforms` | Servicios a ocultar en la búsqueda (una lista, p. ej. `["spotify"]`). |
| `concurrent_downloads` | Cuántos temas se bajan a la vez. Más = más rápido pero más pesado. |
| `progress_bar` | Mostrar barra de progreso al descargar (`true`/`false`). |
| `throttle_batch_size` | Pausar tras esta cantidad de temas para no saturar el servicio (`0` = desactivado). |
| `throttle_pause_seconds` | Cuánto dura esa pausa, en segundos. |
| `create_platform_folder` | Guardar las descargas en una subcarpeta con el nombre del servicio. |
| `disable_subscription_checks` | Saltar la comprobación de tu plan antes de bajar (déjalo en `false`). |
| `ignore_existing_files` | Saltar archivos que ya descargaste (recomendado `true`). |
| `reverify_existing_files` | Volver a comprobar los archivos existentes cada vez (más lento; normalmente `false`). |
| `isrc_library_dedup` | No bajar una canción que ya tienes, aunque esté en otra carpeta (por ISRC). |
| `isrc_library_upgrade` | Quedarse solo con la mejor copia. Si una canción que ya tienes aparece en mayor calidad (más bits o mayor frecuencia), `abq` la baja, comprueba el archivo real, la pone en lugar de la vieja y borra las copias de peor calidad de esa misma grabación (mismo ISRC y duración). Si el archivo nuevo no resulta mejor, se descarta y tu copia queda intacta. |
| `stage_network_downloads` | Si `download_path` es una unidad de red (como un NAS), `abq` **descarga y etiqueta primero en una carpeta local** y entrega los archivos terminados a la red con verificación (tamaño y SHA-256), sin sobrescribir nunca. Así el NAS recibe una escritura ordenada por archivo y un proceso cortado no deja archivos a medio etiquetar en tu biblioteca. Es automático con el mismo comando `abq <enlace>` (por defecto `true`; si el destino es un disco local no hace nada). |
| `staging_dir` | Carpeta local de preparación. Vacío = `temp/staging` junto a `abq`. Cada ejecución usa una subcarpeta corta; lo que no se pudo entregar se conserva y se reintenta solo en la siguiente ejecución. |
| `genre_fallback` | Si el servicio no da género (Tidal nunca lo da), buscarlo en Deezer por ISRC y escribirlo en el archivo (por defecto `true`). Las descargas hi-res siguen igual; solo se rellena un género vacío. |
| `genre_qobuz` | Si Deezer no lo tiene, buscar el género en Qobuz por ISRC (búsqueda de catálogo pública, sin iniciar sesión; por defecto `true`). Usa los mismos nombres que ya tiene tu biblioteca. |
| `genre_spotify` | Si Deezer tampoco lo tiene, probar los géneros del artista en Spotify (por defecto `false`). Los términos de Spotify limitan guardar su contenido; los resultados no se guardan en la caché en disco, pero sí quedarían en las etiquetas del archivo. Actívalo bajo tu responsabilidad. |

Para rellenar el género de lo que **ya tienes**: `python genre_backfill.py --dir Z:\ --dry --limit 200` (vista previa) y luego sin `--dry`. Solo toca archivos FLAC con el género vacío, se puede reanudar, y lo que no se encuentre queda en `config/genre_backfill_missing.csv`. Orden de fuentes: Deezer, Qobuz y (solo con `--spotify`) Spotify. Para repetir solo lo que una pasada anterior no pudo rellenar: `python genre_backfill.py --dir Z:\ --retry-missing` (añade `--spotify` para incluirlo cuando no esté bloqueado). Si Spotify está bloqueado el script se detiene y deja esos archivos pendientes.

### artist_downloading — al descargar un artista completo
| Opción | Qué hace |
|---|---|
| `return_credited_albums` | Incluir también álbumes donde el artista solo "aparece" (no son suyos). |
| `separate_tracks_skip_downloaded` | Saltar singles que ya tienes al bajar un artista. |
| `prefer_highest_quality_edition` | Si un álbum tiene varias ediciones, elegir la de mejor calidad. |
| `merge_same_name_albums` | Juntar distintas ediciones del mismo álbum en una carpeta. |
| `explicit_content` | Qué versión bajar: `both`, `prefer_explicit`, o solo limpia. |

### artist_best_quality — opciones del comando `abq`
| Opción | Qué hace |
|---|---|
| `default_quality` | Calidad cuando no pasas `-q`: `best`, `hires`/`24` o `lossless`/`16`. |
| `disabled_services` | Servicios de los que nunca se descarga, p. ej. `["qobuz"]` tras cancelar la suscripción. Un enlace de ese servicio se sigue leyendo (lista de canciones, ISRC) y sus canciones se bajan de los demás servicios. `prefer_order` por sí sola no lo logra: los servicios que faltan se le añaden. Por defecto `[]`. |
| `alternate_ties` | `true`: cuando los servicios empatan en calidad, cada canción va a uno de ellos elegido por su ISRC (repartido por igual solo entre los que empatan, siempre el mismo para la misma canción) en vez de siempre el primero de `prefer_order`, para que una sola cuenta no cargue con todas las descargas. Por defecto `false`. |
| `search_only_services` | Servicios en los que se busca pero de los que nunca se descarga, p. ej. `["qobuz","deezer"]` tras cancelar sus suscripciones: sus catálogos siguen añadiendo canciones a la lista, cada canción se baja de los demás servicios, y las que solo están ahí se listan al final y en `not_downloadable.tsv`. Por defecto `[]`. |
| `lyrics_folder` | Carpeta para las letras, separada de la música (un archivo de letra junto a la canción hace que VirtualDJ la trate como karaoke), p. ej. `E:\Letras`. Misma estructura de artista/álbum y mismo nombre que la canción en la biblioteca: letra sincronizada como `.lrc` (preferida, TIDAL y luego Deezer), letra sin tiempos como `.txt`. Cada ejecución de abq guarda las letras que faltan de las canciones del enlace que están en la biblioteca; `abq --lrc-only <enlace>` guarda solo letras, sin audio. Las descargas normales con `orpheus.py` también guardan ahí la letra de cada canción nueva (del servicio del que descargan), nunca junto a la canción, aunque `lyrics.save_synced_lyrics` esté encendido. Las canciones sin letra en ningún sitio se reintentan a los 30 días. Vacío (por defecto) = sin letras. |
| `prefer_order` | Qué servicio gana cuando hay empate de calidad (lista, p. ej. `["qobuz","tidal","deezer"]`). |
| `dedup_with_library` | Saltar canciones que ya tienes (por ISRC). |
| `library_root` | Carpeta con la que comparar; vacío = tu carpeta de descargas. |
| `credited_albums` | Incluir álbumes de "aparece en" por defecto en enlaces de artista. |
| `own_albums_only` | `true` = solo los álbumes propios del artista (salta recopilatorios y colaboraciones). Por defecto `false` conserva cada canción que el artista interpreta (incluidas colaboraciones) y descarta solo las ajenas. |

### codecs — formato de audio
| Opción | Qué hace |
|---|---|
| `flac_only` | Descargar solo FLAC sin pérdida; rechazar formatos peores (recomendado `true`). |
| `proprietary_codecs` | Permitir formatos especiales como MQA (normalmente `false`). |
| `spatial_codecs` | Permitir audio envolvente/espacial como Dolby Atmos (normalmente `false`). |
| `include_dolby_atmos` | Bajar también versiones Atmos cuando existan. |

### formatting — nombres de carpetas y archivos
Son patrones de nombre; las palabras entre `{ }` se rellenan solas (artista,
álbum, año, número de pista, título…). Rara vez hace falta cambiarlos.
| Opción | Qué hace |
|---|---|
| `album_format` | Patrón de carpeta de un álbum, p. ej. `{album_artist}/({release_year}) {name}`. |
| `discography_format` | Patrón de carpeta al descargar un artista completo. |
| `playlist_format` | Patrón de carpeta de una playlist. |
| `track_filename_format` | Patrón de nombre de archivo de cada canción. |
| `playlist_track_filename_format` | Patrón de nombre para canciones dentro de una playlist. |
| `single_full_path_format` | Patrón de ruta al bajar un tema suelto. |
| `metadata_separator` | Símbolo entre varios artistas/géneros dentro de las etiquetas. |
| `filename_separator` | Símbolo entre varios artistas en el nombre del archivo. |
| `split_metadata` | Guardar varios artistas/géneros como valores separados. |
| `enable_zfill` | Rellenar el número de pista con un cero delante (01, 02…). |
| `force_album_format` | Usar siempre el patrón de carpeta de álbum. |
| `use_album_artist_for_discography` | Agrupar la discografía por artista del álbum. |
| `use_playlist_position` | Numerar los archivos por su posición en la playlist. |
| `use_album_position` | Numerar los archivos por su posición en el álbum. |
| `isrc_fallback` | Si una canción falla, intentar la misma grabación en otro servicio (por ISRC). |
| `spotify_metadata_only` | No transmitir audio de Spotify; usarlo solo para leer la info de las canciones. |

#### Placeholders que puedes usar en los patrones de nombre
Escríbelos tal cual `{name}`. Lo que esté fuera de `{ }` se mantiene igual, p. ej.
`{album_artist}/({release_year}) {name}` → `Nat King Cole/(1957) Love Is the Thing`.
Una `/` crea una subcarpeta.

**Carpeta de álbum** (`album_format`, `discography_format`):
| Placeholder | Significado |
|---|---|
| `{name}` | Título del álbum |
| `{artist}` / `{album_artist}` | El artista del álbum |
| `{release_year}` | Año de publicación |
| `{quality}` | Distintivo de calidad, p. ej. `[🅷 HI-RES]` |
| `{explicit}` | ` (explicit)` si el álbum es explícito |
| `{label}` | Sello discográfico |
| `{catalog_number}` | Número de catálogo |
| `{upc}` | Código de barras del álbum (UPC) |
| `{artist_initials}` | Inicial del artista (para carpetas A–Z) |
| `{platform}` | Nombre del servicio (Qobuz/Tidal/…) |
| `{id}` | Id del álbum en el servicio |

**Nombre de archivo de pista** (`track_filename_format`, `playlist_track_filename_format`, `single_full_path_format`):
| Placeholder | Significado |
|---|---|
| `{name}` | Título de la canción |
| `{artist}` | Artista(s) de la canción |
| `{album}` | Nombre del álbum |
| `{album_artist}` | Artista principal del álbum |
| `{track_number}` / `{total_tracks}` | Nº de pista / total del disco |
| `{disc_number}` / `{total_discs}` | Nº de disco / total de discos |
| `{cd}` | `CD 1`, `CD 2`… solo si el álbum tiene varios discos |
| `{release_year}` / `{release_date}` | Año / fecha completa |
| `{genres}` | Género(s) |
| `{genre}` | Solo el primer género (útil para carpetas) |
| `{isrc}` | Código de grabación (ISRC) |
| `{upc}` | Código de barras del álbum |
| `{composer}` | Compositor |
| `{label}` / `{catalog_number}` | Sello / número de catálogo |
| `{quality}` | Códec, p. ej. `FLAC` (o distintivo en temas sueltos) |
| `{explicit}` | ` (explicit)` si es explícito |
| `{playlist_position}` | Posición en la playlist |
| `{platform}` | Nombre del servicio |

**Carpeta de playlist** (`playlist_format`):
| Placeholder | Significado |
|---|---|
| `{name}` | Nombre de la playlist |
| `{creator}` | Quién creó la playlist |
| `{release_year}` | Año de creación de la playlist |
| `{num_tracks}` | Número de canciones |
| `{explicit}` | ` (explicit)` si contiene temas explícitos |
| `{platform}` | Nombre del servicio |
| `{id}` | Id de la playlist |

### codec_conversion — convertir tras descargar
| Opción | Qué hace |
|---|---|
| `codec_conversions` | Reglas para convertir un formato en otro (p. ej. `alac` → `flac`). |
| `conversion_flags` | Ajustes extra de calidad para la conversión. |
| `conversion_keep_original` | Conservar el archivo original tras convertir. |
| `ffmpeg_path` | Dónde está FFmpeg (deja `ffmpeg` si está en el PATH). |
| `enable_undesirable_conversions` | Permitir conversiones que podrían bajar la calidad (normalmente `false`). |

### module_defaults — de dónde sale la info extra
| Opción | Qué hace |
|---|---|
| `lyrics` | De qué servicio sacar las letras (`default` = el mismo de la descarga). |
| `covers` | De qué servicio sacar las portadas. |
| `credits` | De qué servicio sacar los créditos. |

### lyrics — letras
| Opción | Qué hace |
|---|---|
| `embed_lyrics` | Guardar las letras dentro del archivo de música. |
| `embed_synced_lyrics` | Guardar letras sincronizadas (karaoke) dentro del archivo. |
| `save_synced_lyrics` | Guardar además un archivo de letras `.lrc` aparte. |

### covers — portadas
| Opción | Qué hace |
|---|---|
| `embed_cover` | Poner la portada dentro del archivo de música. |
| `main_compression` | Calidad de la portada incrustada (`high`/`low`). |
| `main_resolution` | Tamaño en píxeles de la portada incrustada. |
| `save_original_cover_size` | Guardar también la portada original a tamaño completo. |
| `save_external` | Guardar además la portada como imagen aparte. |
| `external_format` | Formato de esa imagen aparte (`jpg`/`png`). |
| `external_compression` | Calidad de esa imagen aparte. |
| `external_resolution` | Tamaño en píxeles de esa imagen aparte. |
| `save_animated_cover` | Guardar la portada animada cuando el servicio la tenga. |

### playlist — archivos de playlist
| Opción | Qué hace |
|---|---|
| `save_m3u` | Crear un archivo de playlist `.m3u`. |
| `paths_m3u` | Usar rutas `absolute` (absolutas) o `relative` (relativas) en la playlist. |
| `extended_m3u` | Incluir info extra (título/artista) en el archivo de playlist. |
| `group_by_album` | Organizar las canciones de la playlist por álbum. |
| `m3u_only` | Crear solo el archivo de playlist, sin descargar las canciones. |
| `sync` | Mantener una carpeta local igual a la playlist. |
| `sync_remove_orphaned` | Al sincronizar, borrar canciones locales que ya no están en la playlist. |

### advanced — avanzado
| Opción | Qué hace |
|---|---|
| `advanced_login_system` | Un manejo de login alternativo (déjalo en `false` salvo que lo necesites). |
| `debug_mode` | Mostrar detalle técnico extra para diagnosticar problemas. |

### modules — tus cuentas
Cada servicio (`qobuz`, `tidal`, `deezer`, `spotify`) tiene sus propios campos de
acceso (usuario/contraseña, tokens o claves). Rellénalos siguiendo el README de
cada servicio. Una opción común:
| Opción | Qué hace |
|---|---|
| `rate_limit_rpm` | Máximo de peticiones por minuto a ese servicio, para proteger tu cuenta (menor = más suave; `0` = sin límite). |

`applemusic` (módulo opcional) no guarda el login en este archivo: se entra una vez con
`gamdl auth`. Sus campos son `gamdl_path` (vacío = el que está junto al Python de Orpheus),
`apple_auth_path` (archivo de sesión de gamdl; vacío = `~/.gamdl/apple-auth.json`), `storefront`
(vacío = la tienda de la propia cuenta) y `download_interval` (segundos mínimos entre dos descargas).

**MusicLink** (opcional): para que `abq` lea enlaces de plataformas que no conoce (Apple Music, YouTube Music, Amazon Music, Pandora…) y también enlaces de pista o álbum de Spotify sin gastar la cuota de su API.

Necesita tu clave gratuita de https://musiclink.one (300 consultas al mes, 10 por minuto, uso no comercial). **No va en `settings.json`** (orpheus reescribe ese archivo y puede borrar entradas que no conoce): guárdala sola, en una línea, en el archivo `config/musiclink_key.txt`, o en la variable de entorno `MUSICLINK_API_KEY`.

MusicLink devuelve el **ISRC** de la pista y sus enlaces en Qobuz/Tidal/Deezer, y `abq` sigue desde ahí como siempre. Funciona con pistas, álbumes y artistas (no con playlists). Cada enlace se consulta una sola vez: el resultado se guarda en `config/musiclink_cache.json`. Con `--musiclink` también se usa para enlaces de Spotify (pista/álbum), y lo hace solo si la API de Spotify está bloqueada.

Tus cuentas son privadas y este archivo **no** se sube a GitHub.

**Preparación local (opcional, para casos puntuales):** `abq --no-stage ...` descarga directamente en el destino, y `abq --stage-dir RUTA ...` fuerza la preparación en otra carpeta, aunque el destino sea local.
