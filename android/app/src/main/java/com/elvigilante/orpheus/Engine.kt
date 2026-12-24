package com.elvigilante.orpheus

import android.content.Context
import android.net.Uri
import android.util.Log
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import java.util.function.BooleanSupplier
import java.util.function.Consumer
import java.util.function.Supplier

/** The music services, as the screen names them. The names on the left are the ones Python uses. */
val SERVICES = linkedMapOf("qobuz" to "Qobuz", "tidal" to "TIDAL", "deezer" to "Deezer", "applemusic" to "Apple Music")

/** Spotify only lists: there is nothing to sign in to. */
fun titleOf(service: String) = if (service == "spotify") "Spotify" else SERVICES[service] ?: service

enum class Account { IN, OUT, EXPIRED }

data class Request(
    val id: Long, val service: String, val kind: String, val title: String, val quality: String, val state: String,
    val reason: String, val artist: String, val songs: Int, val listed: Int, val total: Int, val bytes: Long,
    val jobsTotal: Int, val jobsDone: Int, val jobsSkipped: Int, val tracksReady: Int, val tracksNew: Int, val tracksFailed: Int,
    val current: String, val currentDone: Int, val currentTotal: Int,
    val unreadable: Int, val unread: Int,  // what is not a song in a Spotify list; the albums of an artist no service could open
    val sources: Map<String, Int>,  // who gave the songs
    val folder: String,  // the one of a playlist, inside the place where songs are saved
    val saved: String, val spread: Boolean,  // where its songs ended up, and whether in folders inside that one
    val songBySong: Boolean, val comparing: Boolean,  // each song from whoever has it best; an artist whose services are still to be compared
) {
    val active get() = state == "waiting" || state == "working"
}

data class Failure(val title: String, val artist: String, val reason: String)

enum class Why { NETWORK, BUSY, AUTH, SPACE, FOLDER }

/** Why nothing can go on, and which service is to blame. */
data class Pause(val why: Why, val service: String = "") {
    val title get() = titleOf(service)
}

data class UiState(
    val loaded: Boolean = false,
    val requests: List<Request> = emptyList(),
    val accounts: Map<String, Account> = emptyMap(),
    val free: Long = 0,
    val pause: Pause? = null,
    val message: String = "",
    val searching: Boolean = false,
    val signingIn: String? = null,  // the service
    val code: String? = null,  // once the browser is open: what TIDAL asks for, or nothing
    val spanish: Boolean = true,  // here too, so the notification changes with it
    val saveIn: String = Saving.DEFAULT, val folders: String = "", val names: String = "",
) {
    /** The one being downloaded or, in a pause, the next one. The newest request comes first. */
    val current get() = requests.firstOrNull { it.state == "working" }
        ?: requests.lastOrNull { it.state == "waiting" && it.service == pause?.service }
        ?: requests.lastOrNull { it.state == "waiting" }
}

/** The door to Python: the queue, the downloads and what the screen shows. One per process. */
object Engine {
    private lateinit var app: Context
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val refreshes = Channel<Unit>(Channel.CONFLATED)
    private val mutable = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = mutable

    private class Loaded(val bridge: PyObject, val worker: PyObject, val store: PyObject, val naming: PyObject)

    /** Starting Python takes seconds: never touch this on the main thread. */
    private val python by lazy {
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        // alac.py asks for it by name, and Android then gives the one already loaded.
        try { System.loadLibrary("alac2flac") } catch (e: UnsatisfiedLinkError) { Log.e("Orpheus", "Without Apple's converter", e) }
        val py = Python.getInstance()
        val zip = File(app.cacheDir, "orpheus.zip")
        app.assets.open("orpheus.zip").use { from -> zip.outputStream().use { from.copyTo(it) } }
        val bridge = py.getModule("bridge")
        bridge.callAttr("silence")
        bridge.callAttr("prepare", zip.path, app.filesDir.path)
        Loaded(bridge, py.getModule("worker"),
            py.getModule("store").callAttr("Store", File(app.filesDir, "queue.db").path),
            py.getModule("naming").apply { callAttr("choose", Saving.folders(app), Saving.names(app)) })
    }

    @Synchronized
    fun init(context: Context) {
        if (::app.isInitialized) return
        app = context.applicationContext
        Language.load(app)
        mutable.update { it.copy(spanish = Language.spanish) }
        showSaving()
        scope.launch {
            for (request in refreshes) {
                guarded { readState() }
                delay(500)  // a big label changes many times a second
            }
        }
        refresh()
    }

    fun refresh() {
        refreshes.trySend(Unit)
    }

    fun say(text: String) = mutable.update { it.copy(message = text) }

    fun setSigningIn(service: String?, code: String? = null) = mutable.update { it.copy(signingIn = service, code = code) }

    /** What the owner may read of an error: one line, without signed addresses. */
    fun explain(e: Exception): String {
        val detail = e.message?.lineSequence()?.firstOrNull()?.replace(Regex("\\?\\S+"), "?…") ?: e.javaClass.simpleName
        return both("Falló: ${pick(detail, true)}", "Failed: ${pick(detail, false)}")
    }

    fun switchLanguage() {
        Language.switch(app)
        mutable.update { it.copy(spanish = Language.spanish) }
        showSaving()  // it may say 'SD card'
    }

    private fun showSaving() =
        mutable.update { it.copy(saveIn = Saving.label(app), folders = Saving.folders(app), names = Saving.names(app)) }

    /** Null goes back to the usual folder. It counts from the next song on, and wakes a queue that waits for a folder. */
    fun saveIn(tree: Uri?) = act(resume = true) {
        say(if (Saving.setTree(app, tree)) "" else both("Elige una carpeta del teléfono o de su tarjeta SD", "Choose a folder of the phone or its SD card"))
        showSaving()
    }

    fun setNaming(folders: String, names: String) {
        Saving.setNaming(app, folders, names)
        showSaving()
        act(resume = false) { python.naming.callAttr("choose", Saving.folders(app), Saving.names(app)) }
    }

    fun setPause(pause: Pause?) = mutable.update { it.copy(pause = pause) }

    private fun guarded(action: () -> Unit) {
        try {
            action()
        } catch (e: Exception) {
            Log.e("Orpheus", e.javaClass.name)  // the text may carry a signed address
            say(explain(e))
        }
    }

    private fun readState() {
        val view = JSONObject(python.worker.callAttr("view", python.store).toString())
        val requests = view.getJSONArray("requests").objects().map {
            val info = it.getJSONObject("info")
            Request(
                it.getLong("id"), it.getString("service"), it.getString("kind"), it.getString("title"), it.getString("quality"),
                it.getString("state"), it.getString("reason"), info.getString("artist"), info.getInt("songs"),
                info.getInt("listed"), info.getInt("total"), info.getLong("bytes"), it.getInt("jobs_total"),
                it.getInt("jobs_done"), it.getInt("jobs_skipped"), it.getInt("tracks_ready"), it.getInt("tracks_new"),
                it.getInt("tracks_failed"), it.getString("current"), it.getInt("current_done"),
                it.getInt("current_total"), info.optInt("unreadable"), info.optInt("unread"),
                it.getJSONObject("sources").let { from -> SERVICES.keys.filter(from::has).associateWith(from::getInt) },
                it.getString("folder"), info.optString("saved"), info.optBoolean("spread"),
                it.getInt("by_song") == 1, it.getInt("comparing") == 1)
        }
        val accounts = view.getJSONObject("accounts").let { found ->
            SERVICES.keys.associateWith { Account.valueOf(found.getString(it).uppercase()) }
        }
        mutable.update {
            it.copy(loaded = true, requests = requests, accounts = accounts,
                free = Saving.free(app) ?: view.getLong("free"))
        }
    }

    private fun JSONArray.objects() = (0 until length()).map { getJSONObject(it) }

    // What the owner does. Each one is safe to call from the main thread.

    /** The id of the new request, or null when the link does not work: `message` says why. */
    suspend fun add(text: String, quality: String): Long? = withContext(Dispatchers.IO) {
        mutable.update { it.copy(searching = true, message = "") }
        var added: Long? = null
        guarded {
            val answer = JSONObject(python.worker.callAttr("add", python.store, text, quality).toString())
            if (answer.has("error")) say(answer.getString("error")) else added = answer.getLong("request")
            readState()
        }
        mutable.update { it.copy(searching = false) }
        resume()
        added
    }

    fun start(id: Long, inFolder: Boolean) = act(resume = true) {
        python.worker.callAttr("start", python.store, id, if (inFolder) "folder" else "library")
    }

    fun cancel(id: Long) = act(resume = true) { python.store.callAttr("cancel_request", id) }

    fun retry(id: Long) = act(resume = true) { python.store.callAttr("retry_request", id) }

    fun clearFinished() = act(resume = false) { python.store.callAttr("clear_finished") }

    /** The Deezer session, or the Apple email and password, wait here for the service: an intent could leave a copy in the system. */
    private val secret = AtomicReference("")
    private val appleCode = LinkedBlockingQueue<String>()

    /** The code Apple sent, or "" to give up. */
    fun giveCode(code: String) { appleCode.offer(code) }

    /** Shows the question and waits, at most five minutes, for the answer. */
    private fun askCode(stopping: BooleanSupplier): String {
        appleCode.clear()
        setSigningIn("applemusic", "code")
        try {
            repeat(300) {
                if (stopping.asBoolean) return ""
                appleCode.poll(1, TimeUnit.SECONDS)?.let { return it }
            }
            return ""
        } finally { setSigningIn("applemusic") }
    }

    fun signIn(service: String, session: String = "") {
        secret.set(session)
        setSigningIn(service)  // now: the service may still be finishing a song
        if (!DownloadService.start(app, DownloadService.SIGN_IN, service)) setSigningIn(null)
    }

    /** Go on with whatever is waiting. Called when the app opens too. */
    fun resumeWhenLoaded() = act(resume = true) {}

    suspend fun failures(id: Long): List<Failure> = withContext(Dispatchers.IO) {
        var found = emptyList<Failure>()
        guarded {
            found = JSONArray(python.worker.callAttr("failures", python.store, id).toString()).objects()
                .map { Failure(it.getString("title"), it.getString("artist"), it.getString("reason")) }
        }
        found
    }

    private fun act(resume: Boolean, action: () -> Unit) {
        scope.launch {
            guarded { action(); readState() }
            if (resume) resume()
        }
    }

    private fun resume() {
        // In a pause with nothing left (just cancelled), the service has to notice and end.
        val paused = state.value.pause.let { it != null && it.why != Why.AUTH }
        if (paused || state.value.requests.any { it.active }) DownloadService.start(app)
    }

    // What the download service does, on its own thread

    /** Do the queue until it is empty or has to pause; says why it ended. */
    fun work(host: Phone): String = python.worker.callAttr("work", python.store, host).toString()

    /** '' when signed in, or the reason why not. */
    fun signIn(service: String, openUrl: Consumer<String>, stopping: BooleanSupplier): String {
        val bridge = python.bridge
        return when (service) {
            "deezer" -> bridge.callAttr("sign_in", service, secret.getAndSet(""))
            "applemusic" -> bridge.callAttr("sign_in", service, secret.getAndSet(""), Supplier { askCode(stopping) })
            else -> bridge.callAttr("sign_in", service, openUrl, stopping)
        }.toString()
    }
}

/** What worker.py calls while it downloads. */
class Phone(private val music: MusicFolder, private val stop: () -> Boolean) {
    fun stopping() = stop()
    fun publish(path: String, folder: String, name: String) = music.publish(path, folder, name)
    fun exists(uri: String) = music.exists(uri)
    fun album(uri: String) = music.album(uri)
    fun delete(uri: String) = music.delete(uri)
    fun rename(uri: String, name: String) = music.rename(uri, name)
    fun trouble() = music.trouble()
    fun shown(folder: String) = music.shown(folder)
    fun changed() = Engine.refresh()
}
