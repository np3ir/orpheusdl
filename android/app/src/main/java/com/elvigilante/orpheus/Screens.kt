package com.elvigilante.orpheus

import android.Manifest
import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import java.util.Locale

private fun kindName(kind: String) = when (kind) {
    "track" -> t("canción", "track")
    "album" -> t("álbum", "album")
    "artist" -> t("artista", "artist")
    "label" -> t("sello", "label")
    else -> "playlist"
}

fun size(bytes: Long): String =
    if (bytes < 1_000_000_000) "${maxOf(1, bytes / 1_000_000)} MB"
    else if (bytes < 10_000_000_000) String.format(Locale.getDefault(), "%.1f GB", bytes / 1e9)
    else "${bytes / 1_000_000_000} GB"

fun pauseText(pause: Pause?) = when (pause?.why) {
    Why.NETWORK -> t("Sin conexión con ${pause.title}. Sigue sola cuando vuelva.", "No connection to ${pause.title}. It goes on by itself when it is back.")
    Why.BUSY -> t("${pause.title} pide esperar. Sigue sola en unos minutos.", "${pause.title} asks to wait. It goes on by itself in a few minutes.")
    Why.AUTH -> t("${pause.title} cerró tu sesión. Entra otra vez para seguir.", "${pause.title} closed your session. Sign in again to go on.")
    Why.SPACE -> t("Casi no queda espacio. Libera un poco para seguir.", "There is almost no space left. Free some to go on.")
    Why.FOLDER -> t("No encuentro la carpeta donde guardas. Pon la tarjeta SD o elige otra carpeta.", "The folder where you save is not there. Put the SD card back or choose another folder.")
    null -> null
}

fun progressText(request: Request) = buildList {
    if (request.comparing) add(t("Comparando tus servicios. Puede tardar unos minutos", "Comparing your services. It may take a few minutes"))
    if (request.songBySong) add(t("${request.jobsDone}/${request.jobsTotal} canciones", "${request.jobsDone}/${request.jobsTotal} songs"))
    else if (request.jobsTotal > 1) add(t("${request.jobsDone}/${request.jobsTotal} álbumes", "${request.jobsDone}/${request.jobsTotal} albums"))
    if (request.currentTotal > 0 && !request.songBySong && !request.comparing) add(t("${request.currentDone}/${request.currentTotal} canciones", "${request.currentDone}/${request.currentTotal} songs"))
    if (request.jobsTotal > 1 && request.current.isNotEmpty()) add(request.current)
}.joinToString(" · ").ifEmpty { t("Preparando…", "Getting ready…") }

private fun songs(count: Int) = if (count == 1) t("1 canción", "1 song") else t("$count canciones", "$count songs")

/** Which services gave the songs. */
private fun sourcesText(request: Request) = t("Desde ", "From ") +
    request.sources.entries.joinToString(" · ") { (service, count) -> "${titleOf(service)} ($count)" }

private fun stateText(request: Request, state: UiState): String {
    val failed = if (request.tracksFailed > 0) t(" · fallaron ${request.tracksFailed}", " · ${request.tracksFailed} failed") else ""
    val skipped = if (request.jobsSkipped > 0) t(" · ${request.jobsSkipped} álbumes de otros artistas no se bajaron", " · ${request.jobsSkipped} albums by other artists not downloaded") else ""
    return when (request.state) {
        "needs_ok" -> t("Toca para confirmar", "Tap to confirm")
        "waiting" -> if (request.songBySong || state.accounts[request.service] != Account.EXPIRED) t("En espera", "Waiting")
            else t("Espera a que entres otra vez en ${titleOf(request.service)}", "Waiting for you to sign in to ${titleOf(request.service)} again")
        "working" -> if (state.pause == null) progressText(request) + failed else t("En pausa", "Paused")
        "cancelled" -> t("Cancelada · ${songs(request.tracksReady)} guardadas", "Cancelled · ${songs(request.tracksReady)} saved")
        "failed" -> t("Falló", "Failed") + if (request.reason.isEmpty()) "" else ": ${pick(request.reason)}"
        else -> when {
            request.tracksReady == 0 && request.tracksFailed == 0 -> t("Terminó sin canciones de este artista", "Finished with no songs by this artist")
            request.tracksReady == 0 -> t("No bajó ninguna", "None downloaded")
            request.tracksNew == 0 -> t("Ya estaba", "Already there")
            request.tracksNew == request.tracksReady -> t("Lista · ${songs(request.tracksReady)}", "Done · ${songs(request.tracksReady)}")
            else -> t("Lista · ${request.tracksNew} nuevas, ${request.tracksReady - request.tracksNew} ya estaban", "Done · ${request.tracksNew} new, ${request.tracksReady - request.tracksNew} already there")
        } + if (request.state == "done_with_failures") failed + t(" · toca para ver", " · tap to see") else skipped
    }
}

private fun notice() = t(
    "Este programa es solo para uso personal, educativo y de archivo. No está afiliado a Tidal, Qobuz, Deezer, Apple Music ni Spotify. Cada usuario debe asegurarse de cumplir los términos de servicio de esas plataformas y las leyes de derechos de autor de su país. Lo descargado es para uso personal y no se puede compartir ni redistribuir. El desarrollador no se hace responsable del mal uso de este programa.",
    "This app is for personal, educational, and archival purposes only. It is not affiliated with Tidal, Qobuz, Deezer, Apple Music or Spotify. Users must ensure their use complies with those services' terms of service and all applicable local copyright laws. Downloaded content is for personal use and may not be shared or redistributed. The developer assumes no responsibility for misuse of this app.",
)

@Composable
fun App(shared: String?, onSharedTaken: () -> Unit) {
    val context = LocalContext.current
    val dark = isSystemInDarkTheme()
    val colors = when {
        Build.VERSION.SDK_INT >= 31 -> if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        dark -> darkColorScheme()
        else -> lightColorScheme()
    }
    MaterialTheme(colorScheme = colors) { Home(shared, onSharedTaken) }
}

@Composable
private fun Home(shared: String?, onSharedTaken: () -> Unit) {
    val context = LocalContext.current
    val memory = remember { context.getSharedPreferences("screen", Context.MODE_PRIVATE) }
    val scope = rememberCoroutineScope()
    val state by Engine.state.collectAsState()
    var link by rememberSaveable { mutableStateOf("") }
    var quality by remember { mutableStateOf(memory.getString("quality", null) ?: "hifi") }
    var opened by rememberSaveable { mutableStateOf<Long?>(null) }
    var askPermissions by rememberSaveable { mutableStateOf(false) }
    var apple by remember { mutableStateOf(false) }
    var saving by rememberSaveable { mutableStateOf(false) }
    var notice by remember { mutableStateOf(!memory.getBoolean("notice", false)) }

    fun started() {
        if (!memory.getBoolean("asked", false)) askPermissions = true
    }

    fun add(text: String) {
        scope.launch {
            val id = Engine.add(text, quality) ?: return@launch
            link = ""
            if (Engine.state.value.requests.any { it.id == id && it.state == "needs_ok" }) opened = id else started()
        }
    }

    LaunchedEffect(shared) {
        if (shared != null) {
            link = shared
            onSharedTaken()
            add(shared)
        }
    }

    Scaffold { insets ->
        LazyColumn(
            Modifier.fillMaxSize().padding(insets).imePadding(),
            contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("elvigilante", Modifier.weight(1f), style = MaterialTheme.typography.headlineMedium)
                    TextButton(onClick = { Engine.switchLanguage() }) { Text(if (state.spanish) "EN" else "ES") }
                    if (!state.loaded) CircularProgressIndicator(Modifier.size(24.dp))
                }
            }
            if (state.loaded) item { Accounts(state) { apple = true } }
            pauseText(state.pause)?.let { text ->
                item {
                    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(MaterialTheme.colorScheme.errorContainer)) {
                        Text(text, Modifier.padding(16.dp))
                    }
                }
            }
            item {
                OutlinedTextField(link, { link = it }, Modifier.fillMaxWidth(), maxLines = 3,
                    label = { Text(t("Enlace de Spotify, Qobuz, TIDAL, Deezer o Apple", "Spotify, Qobuz, TIDAL, Deezer or Apple link")) },
                    supportingText = { Text(t("Canción, álbum, playlist o artista. Sellos, solo de Qobuz.", "Track, album, playlist or artist. Labels, only from Qobuz.")) })
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for ((value, name) in listOf("hifi" to t("Mejor calidad", "Best quality"), "lossless" to "CD")) {
                        FilterChip(quality == value, onClick = {
                            quality = value
                            memory.edit().putString("quality", value).apply()
                        }, label = { Text(name) })
                    }
                    Spacer(Modifier.weight(1f))
                    Button(onClick = { add(link) }, enabled = link.isNotBlank() && !state.searching) {
                        Text(if (state.searching) t("Buscando…", "Searching…") else t("Bajar", "Download"))
                    }
                }
            }
            item {
                Text(if (quality == "hifi") t("Busca en todos tus servicios y baja de donde esté mejor. Ocupa más espacio.", "Looks in all your services and downloads from the best one. It takes more space.")
                    else t("Calidad CD: ocupa menos espacio.", "CD quality: it takes less space."), style = MaterialTheme.typography.bodySmall)
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(t("Guarda en ${state.saveIn}", "Saves in ${state.saveIn}"), Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                    TextButton(onClick = { saving = true }) { Text(t("Cambiar", "Change")) }
                }
            }
            signInText(state)?.let { text -> item { Text(text) } }
            if (state.message.isNotEmpty()) item { Text(pick(state.message), color = MaterialTheme.colorScheme.primary) }
            if (state.requests.any { !it.active && it.state != "needs_ok" }) item {
                TextButton(onClick = { Engine.clearFinished() }) { Text(t("Quitar las terminadas de la lista", "Clear finished")) }
            }
            items(state.requests, key = { it.id }) { request -> Row(request, state) { opened = request.id } }
            item { Text(notice(), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
    }

    state.requests.firstOrNull { it.id == opened }?.let { request ->
        if (request.state == "needs_ok") Confirm(request, state, { opened = null }) { inFolder ->
            opened = null
            Engine.start(request.id, inFolder)
            started()
        } else Details(request, state) { opened = null }
    }
    if (apple) AppleSignIn { apple = false }
    if (saving) SavingChoices(state) { saving = false }
    if (notice) AlertDialog(
        onDismissRequest = {},
        title = { Text(t("Aviso", "Warning")) },
        text = { Text(notice(), Modifier.verticalScroll(rememberScrollState())) },
        confirmButton = { TextButton(onClick = {
            notice = false
            memory.edit().putBoolean("notice", true).apply()
        }) { Text(t("Entendido", "Understood")) } },
    )
    if (state.signingIn == "applemusic" && state.code != null) AppleCode()
    if (askPermissions) Permissions {
        askPermissions = false
        memory.edit().putBoolean("asked", true).apply()
    }
}

/** Where songs are saved, in which folders and with which names. Each choice counts at once, for the next songs. */
@Composable
private fun SavingChoices(state: UiState, onClose: () -> Unit) {
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { if (it != null) Engine.saveIn(it) }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(t("Dónde y cómo guardar", "Where and how to save")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(t("Lugar", "Place"), style = MaterialTheme.typography.titleSmall)
                Text(state.saveIn)
                TextButton(onClick = {
                    try { picker.launch(null) } catch (e: ActivityNotFoundException) {
                        Engine.say(both("Este teléfono no tiene selector de carpetas", "This phone has no folder picker"))
                    }
                }) { Text(t("Elegir otra carpeta", "Choose another folder")) }
                if (state.saveIn != Saving.DEFAULT) TextButton(onClick = { Engine.saveIn(null) }) { Text(t("Volver a ${Saving.DEFAULT}", "Back to ${Saving.DEFAULT}")) }
                Text(t("Android no deja usar Download ni la raíz: crea una carpeta dentro.", "Android does not allow Download itself or the root: create a folder inside."),
                    style = MaterialTheme.typography.bodySmall)
                Choices(t("Carpetas", "Folders"), FOLDERS, state.folders, PIECES - listOf("track_number", "name", "explicit"), "") { Engine.setNaming(it, state.names) }
                Choices(t("Nombre del archivo", "File name"), NAMES, state.names, PIECES - "cd", "name") { Engine.setNaming(state.folders, it) }
                Text(t("Vale para lo próximo que bajes. Lo ya bajado se queda donde está. Una playlist en su propia carpeta no usa esto: va dentro de Playlists, numerada en orden.",
                    "It counts for what you download next. What you have stays where it is. A playlist in its own folder does not use this: it goes inside Playlists, numbered in order."),
                    style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(t("Listo", "Done")) } },
    )
}

/** The pieces a format may have, as naming.py calls them, with what the owner reads. */
private val PIECES = linkedMapOf(
    "album_artist" to ("Artista del álbum" to "Album artist"), "artist" to ("Artista" to "Artist"), "artist_initials" to ("Letra" to "Letter"),
    "album" to ("Álbum" to "Album"), "name" to ("Título" to "Title"), "track_number" to ("Número" to "Number"), "disc_number" to ("Disco" to "Disc"),
    "cd" to ("Carpeta CD 1, CD 2" to "Folder CD 1, CD 2"), "release_year" to ("Año" to "Year"), "genre" to ("Género" to "Genre"),
    "label" to ("Sello" to "Label"), "quality" to ("Calidad" to "Quality"), "isrc" to ("ISRC" to "ISRC"), "explicit" to ("Explícita" to "Explicit"))

/** What each piece puts, for the owner. */
private fun meaning(piece: String) = when (piece) {
    "album_artist" -> t("El artista principal del disco. Mantiene junto un álbum con invitados.", "The main artist of the album. It keeps an album with guests together.")
    "artist" -> t("Quien canta esa canción, con sus invitados.", "Who sings that song, with the guests.")
    "artist_initials" -> t("La primera letra del artista. Si empieza con número, pone #.", "The first letter of the artist. If it starts with a number, #.")
    "album" -> t("El nombre del disco.", "The name of the album.")
    "name" -> t("El nombre de la canción. Es obligatorio en el archivo.", "The name of the song. A file cannot go without it.")
    "track_number" -> t("El lugar de la canción en el disco.", "The place of the song in the album.")
    "disc_number" -> t("El número del disco, útil en álbumes de varios discos.", "The number of the disc, useful in albums with several.")
    "cd" -> t("Una carpeta por disco. Solo aparece si el álbum tiene varios.", "A folder for each disc. Only there when the album has several.")
    "release_year" -> t("El año en que salió.", "The year it came out.")
    "genre" -> t("El género que dice el servicio. Cambia de un servicio a otro.", "The genre the service gives. It changes from one service to another.")
    "label" -> t("La casa disquera.", "The record label.")
    "quality" -> t("La calidad real: bits y kHz.", "The real quality: bits and kHz.")
    "isrc" -> t("El código único de la grabación.", "The unique code of the recording.")
    else -> t("Añade (explicit) solo a las canciones explícitas.", "Adds (explicit) only to explicit songs.")
}

private val SAMPLE = mapOf("album_artist" to "Coldplay", "artist" to "Coldplay", "artist_initials" to "C", "album" to "Parachutes", "name" to "Yellow",
    "track_number" to "05", "disc_number" to "1", "cd" to "CD 1", "release_year" to "2000", "genre" to "Rock", "label" to "Parlophone",
    "quality" to "24-96", "isrc" to "GBAYE0000267", "explicit" to " (explicit)")

private val PIECE = Regex("\\{(\\w+)\\}")

/** What is kept of each choice, and its format. The named ones are in naming.py. */
private val FOLDERS = listOf("" to "{album_artist}/{album}", "artist_year" to "{album_artist}/({release_year}) {album}",
    "pc" to "{artist_initials}/{album_artist}/({release_year}) {album}", "artist" to "{album_artist}",
    "{album_artist} - {album}/{cd}" to "{album_artist} - {album}", "{genre}/{album_artist}/{album}/{cd}" to "{genre}/{album_artist}/{album}",
    "{release_year}/{album_artist}/{album}/{cd}" to "{release_year}/{album_artist}/{album}", "none" to "")
private val NAMES = listOf("" to "{track_number}. {artist} - {name}", "number_title" to "{track_number}. {name}", "artist_title" to "{artist} - {name}",
    "title_artist" to "{name} - {artist}", "pc" to "{disc_number}-{track_number}. {name}",
    "{artist} - {album} - {track_number} - {name}" to "{artist} - {album} - {track_number} - {name}",
    "{artist} - {name} [{quality}]" to "{artist} - {name} [{quality}]", "{name}" to "{name}")

private fun sample(format: String) = PIECE.replace(format) { SAMPLE[it.groupValues[1]].orEmpty() }.replace("/", " / ")

/** Where the songs that are not in a playlist's own folder go, with the names of the pieces. */
private fun usualPlace(state: UiState): String {
    val format = FOLDERS.firstOrNull { it.first == state.folders }?.second ?: state.folders
    if (format.isEmpty()) return state.saveIn + t(" (todo junto, sin carpetas)", " (all together, no folders)")
    return state.saveIn + "/" + PIECE.replace(format) { piece -> PIECES[piece.groupValues[1]]?.let { t(it.first, it.second) }.orEmpty() }
}

/** What is wrong with a format, or null. `needed` is a piece it cannot go without. */
private fun problem(format: String, needed: String): String? {
    val used = PIECE.findAll(format).map { it.groupValues[1] }.toList()
    val unknown = used.firstOrNull { it !in PIECES }
    return when {
        unknown != null -> t("No conozco la pieza {$unknown}", "There is no piece called {$unknown}")
        PIECE.replace(format, "").any { it == '{' || it == '}' } -> t("Hay una llave sin cerrar", "A brace is not closed")
        used.isEmpty() -> t("Añade al menos una pieza", "Add at least one piece")
        needed.isNotEmpty() && needed !in used -> t("Falta el título", "The title is missing")
        else -> null
    }
}

@Composable
private fun Choices(title: String, choices: List<Pair<String, String>>, chosen: String, pieces: Map<String, Pair<String, String>>, needed: String, onChoose: (String) -> Unit) {
    val known = choices.firstOrNull { it.first == chosen }
    var custom by rememberSaveable { mutableStateOf(known == null) }
    var format by rememberSaveable(stateSaver = TextFieldValue.Saver) { mutableStateOf(TextFieldValue(known?.second ?: chosen)) }

    fun write(new: TextFieldValue) {
        format = new
        if (problem(new.text, needed) == null) onChoose(new.text.trim())  // until it is right, the last good one counts
    }

    Text(title, Modifier.padding(top = 8.dp), style = MaterialTheme.typography.titleSmall)
    for ((value, example) in choices) Choice(sample(example).ifEmpty { t("Todo junto, sin carpetas", "All together, no folders") }, !custom && value == chosen) {
        custom = false
        onChoose(value)
    }
    Choice(t("Personalizado", "Custom"), custom) {
        if (!custom) {
            custom = true
            val start = known?.second.orEmpty()
            write(TextFieldValue(start, TextRange(start.length)))
        }
    }
    if (custom) {
        val wrong = problem(format.text, needed)
        var explain by rememberSaveable { mutableStateOf(false) }
        Text(t("Toca las piezas para añadirlas. Cada una se cambia por el dato de la canción. Entre ellas escribe lo que quieras: espacios, guiones, paréntesis. Debajo ves cómo queda.",
            "Tap the pieces to add them. Each one becomes that detail of the song. Between them write what you like: spaces, dashes, brackets. Below you see the result."),
            style = MaterialTheme.typography.bodySmall)
        OutlinedTextField(format, ::write, Modifier.fillMaxWidth(), isError = wrong != null,
            supportingText = { Text(wrong ?: t("Queda así: ${sample(format.text)}", "Result: ${sample(format.text)}")) })
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for ((piece, name) in pieces) AssistChip(onClick = {
                val (from, to) = format.selection.min to format.selection.max
                write(TextFieldValue(format.text.replaceRange(from, to, "{$piece}"), TextRange(from + piece.length + 2)))
            }, label = { Text(t(name.first, name.second)) })
        }
        if (needed.isEmpty()) Text(t("Una barra / abre otra carpeta dentro. Ejemplo: {genre}/{album_artist} pone cada artista dentro de su género.",
            "A slash / opens another folder inside. Example: {genre}/{album_artist} puts each artist inside its genre."), style = MaterialTheme.typography.bodySmall)
        Text(t("Si a una canción le falta un dato, esa pieza se quita sola.", "If a song lacks a detail, that piece is left out."), style = MaterialTheme.typography.bodySmall)
        TextButton(onClick = { explain = !explain }) {
            Text(if (explain) t("Ocultar la explicación", "Hide the explanation") else t("¿Qué es cada pieza?", "What is each piece?"))
        }
        if (explain) for ((piece, name) in pieces) Column(Modifier.padding(bottom = 8.dp)) {
            Text("${t(name.first, name.second)}  {$piece}", style = MaterialTheme.typography.titleSmall)
            Text(meaning(piece) + t(" Ejemplo: ", " Example: ") + SAMPLE[piece].orEmpty().trim(), style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun Choice(text: String, chosen: Boolean, onChoose: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).selectable(chosen, role = Role.RadioButton, onClick = onChoose), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(chosen, onClick = null)
        Text(text, Modifier.padding(start = 12.dp))
    }
}

/** What happens, or what to do in the browser, while a sign-in is waiting. */
private fun signInText(state: UiState) = when {
    state.signingIn == null -> null
    state.code == null -> t("Entrando en ${SERVICES[state.signingIn]}… Si se está bajando una canción, primero termina.",
        "Signing in to ${SERVICES[state.signingIn]}… If a song is downloading, it finishes first.")
    state.signingIn == "applemusic" -> null  // its question is on top of everything
    state.signingIn == "qobuz" -> t("Termina de entrar en el navegador. Si lo cerraste, espera hasta 3 minutos y toca Entrar otra vez.",
        "Finish signing in in the browser. If you closed it, wait up to 3 minutes and tap Sign in again.")
    else -> t("Aprueba el ingreso en el navegador y vuelve aquí. Si lo cerraste, abre link.tidal.com y escribe ${state.code}.",
        "Approve the sign-in in the browser and come back here. If you closed it, open link.tidal.com and type ${state.code}.")
}

@Composable
private fun Accounts(state: UiState, onApple: () -> Unit) {
    val context = LocalContext.current
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
            for ((service, title) in SERVICES) Row(
                Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(title, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                val account = state.accounts[service]
                if (account == Account.IN) Text(t("Conectada", "Connected"), style = MaterialTheme.typography.labelLarge)
                else Button(enabled = state.signingIn == null, onClick = {
                    when (service) {
                        "deezer" -> context.startActivity(Intent(context, DeezerSignIn::class.java))
                        "applemusic" -> onApple()
                        else -> Engine.signIn(service)
                    }
                }) {
                    Text(when {
                        state.signingIn == service -> t("Esperando…", "Waiting…")
                        account == Account.EXPIRED -> t("Entrar otra vez", "Sign in again")
                        else -> t("Entrar", "Sign in")
                    })
                }
            }
        }
    }
}

@Composable
private fun Row(request: Request, state: UiState, onClick: () -> Unit) {
    Card(Modifier.fillMaxWidth().clickable(onClick = onClick)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(request.title, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(listOf(request.artist, titleOf(request.service), kindName(request.kind), if (request.quality == "hifi") t("Mejor calidad", "Best quality") else "CD")
                .filter { it.isNotEmpty() }.joinToString(" · "), style = MaterialTheme.typography.bodySmall)
            Text(stateText(request, state), maxLines = 3, overflow = TextOverflow.Ellipsis)
            if (request.sources.isNotEmpty()) Text(sourcesText(request), style = MaterialTheme.typography.bodySmall)
            if (request.state == "working") {
                val (done, total) = if (request.jobsTotal > 1) request.jobsDone to request.jobsTotal
                    else request.currentDone to request.currentTotal
                LinearProgressIndicator({ if (total > 0) done.toFloat() / total else 0f }, Modifier.fillMaxWidth())
            }
        }
    }
}

@Composable
private fun Confirm(request: Request, state: UiState, onClose: () -> Unit, onStart: (Boolean) -> Unit) {
    val context = LocalContext.current
    val memory = remember { context.getSharedPreferences("screen", Context.MODE_PRIVATE) }
    var inFolder by rememberSaveable(request.id) { mutableStateOf(memory.getBoolean("in_folder", true)) }
    val playlist = request.kind == "playlist"
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("${request.title} (${kindName(request.kind)})") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                val amount = if (playlist || request.comparing) songs(request.songs) + if (request.comparing) t(" en ", " on ") + titleOf(request.service) else "" else t("${request.jobsTotal} álbumes", "${request.jobsTotal} albums")
                Text("$amount · " + t("unos", "about") + " ${size(request.bytes)}")
                if (request.listed < request.total && (!playlist || request.songBySong))
                    Text(t("${titleOf(request.service)} dice que hay ${request.total} y solo entregó ${request.listed}.", "${titleOf(request.service)} says there are ${request.total} but listed only ${request.listed}."))
                if (request.songBySong) Text(t("Cada canción baja del servicio que la tenga mejor.", "Each song comes from the service that has it best."))
                if (request.comparing) Text(t("Primero busca los discos en todos tus servicios. Luego baja cada canción de donde esté mejor. El total puede cambiar.",
                    "First it looks for the albums in all your services. Then each song comes from where it is best. The total may change."))
                if (request.unreadable > 0) Text(t("${request.unreadable} no se pueden bajar: son podcasts, archivos locales o canciones que ya no existen.",
                    "${request.unreadable} cannot be downloaded: they are podcasts, local files or songs that no longer exist."))
                Text(t("Libre en el teléfono: ${size(state.free)}", "Free on the phone: ${size(state.free)}"))
                if (request.bytes > state.free) Text(t("No cabe todo. Se pausará cuando se llene.", "Not everything fits. It will pause when the phone is full."),
                    color = MaterialTheme.colorScheme.error)
                if (playlist) {
                    Text(t("Guardar en:", "Save to:"))
                    for ((value, name, where) in listOf(
                            Triple(true, t("En su propia carpeta, en orden", "In its own folder, in order"), "${state.saveIn}/${request.folder}"),
                            Triple(false, t("Con el resto de tu música, sin repetir canciones", "With the rest of your music, without repeating songs"), usualPlace(state)))) {
                        Row(Modifier.fillMaxWidth().selectable(inFolder == value, role = Role.RadioButton) { inFolder = value }
                            .padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                            RadioButton(inFolder == value, onClick = null)
                            Column(Modifier.padding(start = 12.dp)) {
                                Text(name)
                                Text(where, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                } else Text(t("Se guarda en: ", "Saved in: ") + usualPlace(state), style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = { TextButton(onClick = {
            if (playlist) memory.edit().putBoolean("in_folder", inFolder).apply()
            onStart(inFolder)
        }) { Text(t("Empezar", "Start")) } },
        dismissButton = { TextButton(onClick = { onClose(); Engine.cancel(request.id) }) { Text(t("Cancelar", "Cancel")) } },
    )
}

@Composable
private fun Details(request: Request, state: UiState, onClose: () -> Unit) {
    val failures by produceState(emptyList<Failure>(), request.id, request.tracksFailed, request.jobsDone) {
        value = Engine.failures(request.id)
    }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(request.title) },
        text = {
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                item { Text(stateText(request, state)) }
                if (request.saved.isNotEmpty()) item {
                    Text((if (request.spread) t("Guardada en carpetas dentro de: ", "Saved in folders inside: ") else t("Guardada en: ", "Saved in: ")) + request.saved +
                        if (request.tracksNew < request.tracksReady) t("\nLas que ya estaban siguen en su carpeta de antes.", "\nThe ones already there stay in their earlier folder.") else "")
                }
                if (request.sources.isNotEmpty()) item { Text(sourcesText(request), style = MaterialTheme.typography.bodySmall) }
                if (request.unread > 0) item {
                    Text(t("${request.unread} álbumes no se pudieron leer. Vuelve a poner el enlace más tarde: baja solo lo que falte.",
                        "${request.unread} albums could not be read. Add the link again later: it downloads only what is missing."), style = MaterialTheme.typography.bodySmall)
                }
                items(failures) {
                    Column {
                        Text(it.title, style = MaterialTheme.typography.titleSmall)
                        Text(pick(it.reason), style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text(t("Cerrar", "Close")) } },
        dismissButton = {
            if (request.active) TextButton(onClick = { onClose(); Engine.cancel(request.id) }) { Text(t("Cancelar descarga", "Cancel download")) }
            else if (request.state != "done")
                TextButton(onClick = { onClose(); Engine.retry(request.id) }) { Text(t("Reintentar", "Try again")) }
        },
    )
}

/** Shown once, with the first download. Refusing is fine: the app goes on. */
@SuppressLint("BatteryLife")  // the app is installed by hand, not from a store
@Composable
private fun Permissions(onDone: () -> Unit) {
    val context = LocalContext.current
    val battery = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { onDone() }
    fun askBattery() {
        if (context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)) return onDone()
        try {
            battery.launch(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${context.packageName}")))
        } catch (e: Exception) {  // some phones do not have this screen
            onDone()
        }
    }
    val notifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { askBattery() }
    AlertDialog(
        onDismissRequest = onDone,
        title = { Text(t("Bajar con la pantalla apagada", "Download with the screen off")) },
        text = { Text(t("Android te va a preguntar dos cosas: mostrar el progreso en las notificaciones, y dejar que elvigilante " +
            "trabaje sin el ahorro de batería. Sin eso, puede parar las descargas largas.",
            "Android will ask you two things: to show the progress in the notifications, and to let elvigilante work " +
            "without battery saving. Without that, it may stop long downloads.")) },
        confirmButton = {
            TextButton(onClick = {
                if (Build.VERSION.SDK_INT >= 33) notifications.launch(Manifest.permission.POST_NOTIFICATIONS) else askBattery()
            }) { Text(t("Continuar", "Continue")) }
        },
        dismissButton = { TextButton(onClick = onDone) { Text(t("Ahora no", "Not now")) } },
    )
}
