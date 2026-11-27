package org.khome.classroom.watch

import android.content.Context
import org.json.JSONObject

object WatchCommands {
    fun apply(context: Context, json: JSONObject) {
        val uninstall = json.optJSONArray("uninstall")
        if (uninstall != null) {
            for (i in 0 until uninstall.length()) {
                Uninstaller.request(context, uninstall.optString(i))
            }
        }
        // "hide" is applied over ADB (disable-user). Do not prompt uninstall for system apps.
        val policies = json.optJSONArray("policies")
        if (policies != null) {
            PolicyStore.replaceFromJson(context, policies)
        }
        if (json.has("web_hours")) {
            WebHours.replaceFromJson(context, json.optJSONObject("web_hours"))
        }
        if (json.has("wireless_debug")) {
            val want = json.optBoolean("wireless_debug", false)
            val result = WirelessDebug.apply(context, want)
            context.getSharedPreferences("watch", Context.MODE_PRIVATE)
                .edit()
                .putString(
                    "wireless_debug",
                    (if (want) "on" else "off") + ":" + result,
                )
                .apply()
        }
    }
}
