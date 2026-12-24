package com.elvigilante.orpheus

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.PowerManager
import android.os.SystemClock
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import java.util.concurrent.Executors
import java.util.function.BooleanSupplier
import java.util.function.Consumer

/** Works through the queue with the screen off. The sign-in runs here too, so Android does
 *  not freeze the app while the browser is on top. */
class DownloadService : Service() {
    companion object {
        const val SIGN_IN = "sign_in"
        private const val CANCEL = "cancel"
        private const val WORK = 1
        private const val ATTENTION = 2

        /** One thread for the whole process: a new service waits for the song of the old one. */
        private val worker = Executors.newSingleThreadExecutor()

        fun start(context: Context, action: String? = null, service: String? = null): Boolean {
            return try {
                context.startForegroundService(Intent(context, DownloadService::class.java).setAction(action).putExtra("service", service))
                true
            } catch (e: IllegalStateException) {
                // Android 12+ refuses when the app is not on screen. The queue is saved: opening the app resumes it.
                false
            }
        }
    }

    private val screen = MainScope()
    private val notifications by lazy { getSystemService(NotificationManager::class.java) }
    private val signal = Object()  // guards the four below
    private var stopped = false
    private var signInWanted: String? = null
    private var woken = false
    private var online = true

    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) =
            tell { online = capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) }

        override fun onLost(network: Network) = tell { online = false }
    }

    private fun tell(change: () -> Unit) = synchronized(signal) { change(); signal.notifyAll() }

    override fun onBind(intent: Intent?) = null

    override fun onCreate() {
        Engine.init(this)
        notifications.createNotificationChannel(
            NotificationChannel("work", t("Descargas", "Downloads"), NotificationManager.IMPORTANCE_LOW))
        notifications.createNotificationChannel(
            NotificationChannel("attention", t("Avisos", "Alerts"), NotificationManager.IMPORTANCE_DEFAULT))
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(network)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            startForeground(WORK, progress(Engine.state.value), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } catch (e: IllegalStateException) {  // restarted by Android while in the background
            stopSelf(startId)
            return START_NOT_STICKY
        }
        if (intent?.action == CANCEL) Engine.cancel(intent.getLongExtra("request", 0))
        else tell { woken = true; if (intent?.action == SIGN_IN) signInWanted = intent.getStringExtra("service") }
        screen.launch {
            Engine.state.collect { notifications.notify(WORK, progress(it)) }
        }.also { follower?.cancel(); follower = it }
        worker.execute {
            try {
                run()
            } catch (e: Exception) {
                Engine.say(Engine.explain(e))
            } finally {
                stopSelf(startId)  // only stops when no newer request is waiting
            }
        }
        return START_STICKY
    }

    private var follower: kotlinx.coroutines.Job? = null

    override fun onDestroy() {
        tell { stopped = true; if (signInWanted != null) Engine.setSigningIn(null) }
        screen.cancel()
        notifications.cancel(WORK)  // the last update may arrive after Android removed it
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(network)
    }

    private fun run() {
        val phone = Phone(MusicFolder(this)) { synchronized(signal) { stopped || signInWanted != null } }
        var patience = 10_000L
        while (!synchronized(signal) { stopped }) {
            synchronized(signal) { signInWanted.also { signInWanted = null } }?.let { signIn(it) }
            synchronized(signal) { woken = false }
            Engine.setPause(null)
            val began = SystemClock.elapsedRealtime()
            val result = awake { Engine.work(phone) }.split(":")
            val service = result.getOrElse(1) { "" }
            when (result[0]) {
                "stopped" -> continue
                "network" -> {
                    Engine.setPause(Pause(Why.NETWORK, service))
                    // With Internet on but the service down, ask less and less often.
                    patience = if (SystemClock.elapsedRealtime() - began > 60_000) 10_000 else minOf(patience * 2, 300_000)
                    waitForInternet(patience)
                }
                "busy" -> {
                    Engine.setPause(Pause(Why.BUSY, service))
                    awake { pause(300_000) { false } }
                }
                "space", "folder" -> {
                    Engine.setPause(Pause(if (result[0] == "space") Why.SPACE else Why.FOLDER))
                    pause(300_000) { false }
                }
                "auth" -> {
                    val pause = Pause(Why.AUTH, service)
                    Engine.setPause(pause)
                    notifications.notify(ATTENTION, notification("attention")
                        .setContentTitle(t("Entra otra vez en ${pause.title}", "Sign in to ${pause.title} again"))
                        .setContentText(t("La cola espera por ti", "The queue is waiting for you")).setAutoCancel(true).build())
                    return
                }
                else -> return
            }
        }
    }

    /** With Internet on, the service is the one failing: try again after `time` ms, with the processor
     *  awake because a sleeping one stops the clock. Without it, sleep until Android says it is back. */
    private fun waitForInternet(time: Long) {
        if (synchronized(signal) { online }) awake { pause(time) { !online } }
        synchronized(signal) { while (!online && !stopped && !woken) signal.wait() }
    }

    /** Wait `time` ms, or until `early` or until the owner does something. */
    private fun pause(time: Long, early: () -> Boolean) = synchronized(signal) {
        val end = SystemClock.elapsedRealtime() + time
        while (!stopped && !woken && !early()) {
            val left = end - SystemClock.elapsedRealtime()
            if (left <= 0) break
            signal.wait(left)
        }
    }

    /** Keep the processor and the Wi-Fi on, only while there is work. */
    private fun <T> awake(work: () -> T): T {
        val processor = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "orpheus:download")
        @Suppress("DEPRECATION")  // the newer mode only works with the screen on
        val wifi = getSystemService(WifiManager::class.java)
            .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "orpheus:download")
        processor.acquire()
        wifi.acquire()
        try {
            return work()
        } finally {
            wifi.release()
            processor.release()
        }
    }

    private fun signIn(service: String) {
        val title = SERVICES[service]
        Engine.say("")
        Engine.setSigningIn(service)
        val problem = try { awake { Engine.signIn(service, { url ->
            Engine.setSigningIn(service, if (service == "tidal") url.substringAfterLast('/') else "")
            // Only a browser will do: the app of the service could claim this link.
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                selector = Intent(Intent.ACTION_VIEW, Uri.fromParts("http", "", null))
                    .addCategory(Intent.CATEGORY_BROWSABLE)
            })
        }, { synchronized(signal) { stopped } }) } } catch (e: Exception) {
            Engine.explain(e)
        } finally { Engine.setSigningIn(null) }
        if (problem.isEmpty()) {
            Engine.setPause(null)
            notifications.cancel(ATTENTION)
        }
        Engine.say(if (problem.isEmpty()) both("Conectado a $title", "Connected to $title")
            else both("No se pudo entrar. ${pick(problem, true)}", "Could not sign in. ${pick(problem, false)}"))
        Engine.refresh()
    }

    private fun notification(channel: String) = Notification.Builder(this, channel)
        .setSmallIcon(R.drawable.ic_note)
        .setContentIntent(PendingIntent.getActivity(this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE))

    private fun progress(state: UiState): Notification {
        val request = state.current
        val builder = notification("work").setOnlyAlertOnce(true).setOngoing(true)
        if (request == null) return builder.setContentTitle(t("elvigilante está trabajando", "elvigilante is working")).build()
        builder.setContentTitle(request.title).setContentText(pauseText(state.pause) ?: progressText(request))
        if (state.pause == null) {
            if (request.jobsTotal > 1) builder.setProgress(request.jobsTotal, request.jobsDone, false)
            else if (request.currentTotal > 0) builder.setProgress(request.currentTotal, request.currentDone, false)
        }
        val cancel = PendingIntent.getForegroundService(this, 1,
            Intent(this, DownloadService::class.java).setAction(CANCEL).putExtra("request", request.id),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return builder.addAction(Notification.Action.Builder(null, t("Cancelar", "Cancel"), cancel).build()).build()
    }
}
