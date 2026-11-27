package org.khome.classroom.watch

import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject

object Inventory {
    fun collect(context: Context, extraEvent: JSONObject?): JSONObject {
        val pm = context.packageManager
        val apps = JSONArray()
        val flags = PackageManager.GET_PERMISSIONS or PackageManager.MATCH_DISABLED_COMPONENTS
        val packages = pm.getInstalledPackages(flags)
        for (pkg in packages) {
            val ai = pkg.applicationInfo ?: continue
            val obj = JSONObject()
            obj.put("package", pkg.packageName)
            obj.put("label", ai.loadLabel(pm).toString())
            obj.put("installed_at", pkg.firstInstallTime)
            obj.put("updated_at", pkg.lastUpdateTime)
            obj.put("version_name", pkg.versionName ?: "")
            obj.put("version_code", if (Build.VERSION.SDK_INT >= 28) pkg.longVersionCode else pkg.versionCode.toLong())
            obj.put("system", (ai.flags and ApplicationInfo.FLAG_SYSTEM) != 0)
            obj.put("enabled", ai.enabled)
            obj.put(
                "hidden",
                pm.getApplicationEnabledSetting(pkg.packageName) == PackageManager.COMPONENT_ENABLED_STATE_DISABLED_USER ||
                    !ai.enabled,
            )
            val perms = pkg.requestedPermissions
            obj.put("internet", perms?.contains(android.Manifest.permission.INTERNET) == true)
            apps.put(obj)
        }

        val prefs = context.getSharedPreferences("watch", Context.MODE_PRIVATE)
        var cursor = prefs.getLong("usage_cursor", System.currentTimeMillis() - 24L * 60 * 60 * 1000)
        val now = System.currentTimeMillis()
        val events = JSONArray()
        val usage = JSONArray()

        val usm = context.getSystemService(Context.USAGE_STATS_SERVICE) as? UsageStatsManager
        if (usm != null) {
            val stats = usm.queryAndAggregateUsageStats(now - 24L * 60 * 60 * 1000, now)
            for ((pkgName, st) in stats) {
                val row = JSONObject()
                row.put("package", pkgName)
                row.put("last_used", st.lastTimeUsed)
                row.put("total_ms", st.totalTimeInForeground)
                usage.put(row)
            }
            val q = usm.queryEvents(cursor, now)
            val ev = UsageEvents.Event()
            var maxTs = cursor
            while (q.hasNextEvent()) {
                q.getNextEvent(ev)
                val kind = when (ev.eventType) {
                    UsageEvents.Event.ACTIVITY_RESUMED, UsageEvents.Event.MOVE_TO_FOREGROUND -> "open"
                    UsageEvents.Event.ACTIVITY_PAUSED, UsageEvents.Event.MOVE_TO_BACKGROUND -> "close"
                    else -> continue
                }
                val row = JSONObject()
                row.put("type", kind)
                row.put("package", ev.packageName)
                row.put("class", ev.className ?: "")
                row.put("at", ev.timeStamp)
                events.put(row)
                if (ev.timeStamp > maxTs) maxTs = ev.timeStamp
            }
            if (maxTs > cursor) {
                prefs.edit().putLong("usage_cursor", maxTs).apply()
            }
        }

        if (extraEvent != null) {
            events.put(extraEvent)
        }

        val body = JSONObject()
        body.put("device", Build.MODEL)
        body.put("manufacturer", Build.MANUFACTURER)
        body.put("android_sdk", Build.VERSION.SDK_INT)
        body.put("reporter", context.packageName)
        body.put("reported_at", now)
        body.put("apps", apps)
        body.put("events", events)
        body.put("usage", usage)
        body.put("adb_wifi_enabled", WirelessDebug.isEnabled(context))
        body.put("secure_settings", WirelessDebug.canWrite(context))
        return body
    }
}
