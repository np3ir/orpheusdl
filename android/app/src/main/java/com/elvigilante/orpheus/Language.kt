package com.elvigilante.orpheus

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.Locale

/** Spanish or English: the phone's language until the owner picks one in the app. */
object Language {
    var spanish by mutableStateOf(true)
        private set

    fun load(context: Context) {
        spanish = (memory(context).getString("language", null) ?: Locale.getDefault().language) == "es"
    }

    fun switch(context: Context) {
        spanish = !spanish
        memory(context).edit().putString("language", if (spanish) "es" else "en").apply()
    }

    private fun memory(context: Context) = context.getSharedPreferences("screen", Context.MODE_PRIVATE)
}

fun t(es: String, en: String) = if (Language.spanish) es else en

/** A message that is stored or comes from Python carries both languages; bridge.py has the same function. */
fun both(es: String, en: String) = "$es\u001f$en"

/** The right half of such a message, or all of it when it has only one language. */
fun pick(text: String, spanish: Boolean = Language.spanish): String {
    val halves = text.split('\u001f')
    return if (halves.size == 2) halves[if (spanish) 0 else 1] else text
}
