package com.elvigilante.orpheus

import android.annotation.SuppressLint
import android.app.Activity
import android.os.Bundle
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.LinearLayout
import android.widget.TextView

/** Deezer's own sign-in page. The password goes from the page to Deezer: the app only takes the
 *  session that Deezer leaves in a cookie, and then forgets everything the page kept. */
class DeezerSignIn : Activity() {
    private lateinit var page: WebView

    @SuppressLint("SetJavaScriptEnabled")  // the page does not work without it
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)  // no screenshots of a password
        page = WebView(this)
        page.settings.javaScriptEnabled = true
        page.settings.domStorageEnabled = true
        page.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) =
                request.isForMainFrame && !isDeezer(request)
        }
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            fitsSystemWindows = true
            addView(TextView(context).apply {
                text = t("Entra con correo y contraseña. El botón de Google no funciona aquí.",
                    "Use email and password. The Google button does not work here.")
                val space = (12 * resources.displayMetrics.density).toInt()
                setPadding(space, space, space, space)
            })
            addView(page, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        })
        CookieManager.getInstance().removeAllCookies {
            if (isDestroyed) return@removeAllCookies
            page.loadUrl("https://www.deezer.com/login")
            page.postDelayed(::lookForSession, 1000)
        }
    }

    private fun isDeezer(request: WebResourceRequest): Boolean {
        val host = request.url.host.orEmpty()
        return request.url.scheme == "https" && (host == "deezer.com" || host.endsWith(".deezer.com"))
    }

    private fun lookForSession() {
        if (isFinishing || isDestroyed) return
        val session = CookieManager.getInstance().getCookie("https://www.deezer.com").orEmpty()
            .split("; ").firstOrNull { it.startsWith("arl=") }?.removePrefix("arl=").orEmpty()
        if (session.isEmpty()) {
            page.postDelayed(::lookForSession, 1000)
            return
        }
        Engine.signIn("deezer", session)
        finish()
    }

    override fun onDestroy() {
        CookieManager.getInstance().removeAllCookies(null)
        WebStorage.getInstance().deleteAllData()
        page.clearCache(true)
        page.destroy()
        super.onDestroy()
    }
}
