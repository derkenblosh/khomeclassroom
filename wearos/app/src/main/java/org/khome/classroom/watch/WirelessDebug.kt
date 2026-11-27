package org.khome.classroom.watch

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.provider.Settings

object WirelessDebug {
    private const val WIFI_KEY = "adb_wifi_enabled"
    private const val DEV_KEY = "development_settings_enabled"

    fun isEnabled(context: Context): Boolean = try {
        Settings.Global.getInt(context.contentResolver, WIFI_KEY, 0) == 1
    } catch (_: Exception) {
        false
    }

    fun canWrite(context: Context): Boolean =
        context.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) ==
            PackageManager.PERMISSION_GRANTED

    fun apply(context: Context, enabled: Boolean): String {
        if (isEnabled(context) == enabled) return "already"
        if (!canWrite(context)) return "no-permission"
        return try {
            if (enabled) {
                Settings.Global.putInt(context.contentResolver, DEV_KEY, 1)
            }
            val ok = Settings.Global.putInt(context.contentResolver, WIFI_KEY, if (enabled) 1 else 0)
            if (ok) "ok" else "denied"
        } catch (_: SecurityException) {
            "denied"
        } catch (_: Exception) {
            "error"
        }
    }
}
