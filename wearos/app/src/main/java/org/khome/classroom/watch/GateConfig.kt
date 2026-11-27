package org.khome.classroom.watch

import android.content.Context

/**
 * Runtime connection to a self-hosted classroom gate.
 * Play builds ship with empty BuildConfig defaults; first-run setup fills prefs.
 * Private sideload builds may bake host/token into BuildConfig — those seed prefs once.
 */
object GateConfig {
    private const val PREFS = "gate_config"
    private const val KEY_HOST = "host"
    private const val KEY_TOKEN = "token"
    private const val KEY_DEVICE = "device"
    private const val KEY_SEEDED = "seeded_buildconfig"

    fun seedFromBuildConfig(context: Context) {
        val prefs = prefs(context)
        if (prefs.getBoolean(KEY_SEEDED, false)) return
        val host = normalizeHost(BuildConfig.REPORT_HOST)
        val token = BuildConfig.WATCH_TOKEN.trim()
        val device = BuildConfig.WATCH_DEVICE.trim().ifBlank { "Classroom-Watch" }
        if (host.isNotBlank() || token.isNotBlank()) {
            prefs.edit()
                .putString(KEY_HOST, host)
                .putString(KEY_TOKEN, token)
                .putString(KEY_DEVICE, device)
                .putBoolean(KEY_SEEDED, true)
                .apply()
        } else {
            prefs.edit().putBoolean(KEY_SEEDED, true).apply()
        }
    }

    fun isConfigured(context: Context): Boolean {
        seedFromBuildConfig(context)
        return host(context).isNotBlank() && token(context).isNotBlank()
    }

    fun host(context: Context): String {
        seedFromBuildConfig(context)
        return normalizeHost(prefs(context).getString(KEY_HOST, "") ?: "")
    }

    fun token(context: Context): String {
        seedFromBuildConfig(context)
        return (prefs(context).getString(KEY_TOKEN, "") ?: "").trim()
    }

    fun device(context: Context): String {
        seedFromBuildConfig(context)
        val d = (prefs(context).getString(KEY_DEVICE, "") ?: "").trim()
        return d.ifBlank { "Classroom-Watch" }
    }

    fun save(context: Context, host: String, token: String, device: String = "Classroom-Watch") {
        prefs(context).edit()
            .putString(KEY_HOST, normalizeHost(host))
            .putString(KEY_TOKEN, token.trim())
            .putString(KEY_DEVICE, device.trim().ifBlank { "Classroom-Watch" })
            .putBoolean(KEY_SEEDED, true)
            .apply()
    }

    fun clear(context: Context) {
        prefs(context).edit().clear().putBoolean(KEY_SEEDED, true).apply()
    }

    fun normalizeHost(raw: String): String {
        var h = raw.trim()
        h = h.removePrefix("https://").removePrefix("http://")
        h = h.trimEnd('/')
        // Drop path if someone pastes a full gate URL
        val slash = h.indexOf('/')
        if (slash > 0) h = h.substring(0, slash)
        return h.trim()
    }

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
