package org.khome.classroom.watch

import android.content.Context
import org.mozilla.geckoview.GeckoRuntime
import org.mozilla.geckoview.GeckoRuntimeSettings

/** Shared Gecko runtime — the same engine WebLibre uses, without its address bar. */
object GeckoEngine {
    @Volatile
    private var runtime: GeckoRuntime? = null
    @Volatile
    var lastError: String? = null
        private set

    fun runtime(context: Context): GeckoRuntime? {
        runtime?.let { return it }
        synchronized(this) {
            runtime?.let { return it }
            return try {
                val settings = GeckoRuntimeSettings.Builder()
                    .javaScriptEnabled(true)
                    .aboutConfigEnabled(false)
                    .consoleOutput(false)
                    .debugLogging(false)
                    .remoteDebuggingEnabled(false)
                    .automaticFontSizeAdjustment(false)
                    .build()
                val created = GeckoRuntime.create(context.applicationContext, settings)
                runtime = created
                lastError = null
                created
            } catch (e: Throwable) {
                lastError = e.javaClass.simpleName + ": " + (e.message ?: "engine failed")
                null
            }
        }
    }
}
