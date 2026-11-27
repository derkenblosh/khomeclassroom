package org.khome.classroom.watch

import android.content.Context
import org.json.JSONObject

/** Server-synced bedtime window for Classroom Watch websites. */
object WebHours {
    private const val PREFS = "watch_web_hours"
    private const val KEY = "hours_json"

    fun replaceFromJson(context: Context, obj: JSONObject?) {
        if (obj == null) return
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY, obj.toString())
            .apply()
    }

    fun status(context: Context): Triple<Boolean, Boolean, String> {
        val raw = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY, "") ?: ""
        if (raw.isBlank()) return Triple(false, true, "")
        return try {
            val obj = JSONObject(raw)
            val enabled = obj.optBoolean("enabled", false)
            if (!enabled) return Triple(false, true, "")
            val start = obj.optString("start", "07:00")
            val end = obj.optString("end", "21:30")
            val open = PolicyStore.inWindow(start, end)
            val message = obj.optString("message").ifBlank {
                "Websites are closed until $start. Bedtime is $end."
            }
            Triple(true, open, message)
        } catch (_: Exception) {
            Triple(false, true, "")
        }
    }

    fun isOpen(context: Context): Boolean = status(context).second

    fun closedMessage(context: Context): String {
        val (_, open, message) = status(context)
        if (open) return ""
        return message.ifBlank { "Websites are closed for bedtime." }
    }
}
