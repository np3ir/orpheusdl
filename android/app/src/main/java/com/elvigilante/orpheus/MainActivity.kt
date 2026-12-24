package com.elvigilante.orpheus

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.mutableStateOf

class MainActivity : ComponentActivity() {
    /** Text shared from another app, until the screen takes it. */
    private val shared = mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Engine.init(this)
        // Reopening from the recent apps list repeats the old intent: that is not a new share.
        val repeated = intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0
        if (savedInstanceState == null && !repeated) takeSharedText(intent)
        enableEdgeToEdge()
        setContent { App(shared.value) { shared.value = null } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        takeSharedText(intent)
    }

    override fun onStart() {
        super.onStart()
        Engine.resumeWhenLoaded()
    }

    private fun takeSharedText(intent: Intent) {
        if (intent.action == Intent.ACTION_SEND) shared.value = intent.getStringExtra(Intent.EXTRA_TEXT)
    }
}
