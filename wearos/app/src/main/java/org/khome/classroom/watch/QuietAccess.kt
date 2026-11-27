package org.khome.classroom.watch

import android.content.ComponentName
import android.content.Context
import android.provider.Settings

object QuietAccess {
    fun enableNotificationListener(context: Context) {
        if (!WirelessDebug.canWrite(context)) return
        val mine = ComponentName(context, QuietNotifications::class.java).flattenToString()
        val key = "enabled_notification_listeners"
        try {
            val cur = Settings.Secure.getString(context.contentResolver, key) ?: ""
            val parts = cur.split(":").filter { it.isNotBlank() }.toMutableSet()
            if (parts.contains(mine)) return
            parts.add(mine)
            Settings.Secure.putString(context.contentResolver, key, parts.joinToString(":"))
        } catch (_: Exception) {
        }
    }
}
