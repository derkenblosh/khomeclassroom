package org.khome.classroom.watch

import android.app.usage.UsageStatsManager
import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId

data class AppPolicy(
    val packageName: String,
    val label: String,
    val blocked: Boolean,
    val dailyLimitMin: Int?,
    val windowStart: String,
    val windowEnd: String,
)

object PolicyStore {
    private const val PREFS = "watch_policies"
    private const val KEY = "policies_json"

    private val neverBlock = setOf(
        "org.khome.classroom.watch",
        "com.watchtastic",
        "android",
        "com.android.systemui",
        "com.google.android.gms",
        "com.google.android.gsf",
        "com.google.android.permissioncontroller",
        "com.android.permissioncontroller",
        "com.google.android.packageinstaller",
        "com.google.android.wearable.app",
        "com.google.android.apps.wearable.settings",
        "com.google.android.apps.wearable.systemui",
        "com.google.android.wearable.sysui",
        "com.google.android.clockwork.settings",
        "com.android.phone",
        "com.android.server.telecom",
        "com.google.android.dialer",
        "com.google.android.apps.wearable.phone",
        "com.google.android.apps.dialer",
    )

    private val emailBlocked = setOf(
        "com.google.android.gm",
        "com.google.android.gm.lite",
        "com.google.android.apps.gmail",
        "com.google.android.apps.gmail.go",
        "com.google.android.apps.inbox",
        "com.microsoft.office.outlook",
        "com.samsung.android.email.provider",
        "com.samsung.android.email.ui",
        "com.yahoo.mobile.client.android.mail",
        "com.fsck.k9",
        "ch.protonmail.android",
    )

    private val phoneUi = setOf(
        "com.android.phone",
        "com.android.server.telecom",
        "com.google.android.dialer",
        "com.google.android.apps.wearable.phone",
        "com.google.android.apps.dialer",
    )

    fun replaceFromJson(context: Context, arr: JSONArray) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY, arr.toString())
            .apply()
    }

    fun all(context: Context): List<AppPolicy> {
        val raw = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY, "[]") ?: "[]"
        return try {
            val arr = JSONArray(raw)
            val out = ArrayList<AppPolicy>(arr.length())
            for (i in 0 until arr.length()) {
                parse(arr.optJSONObject(i))?.let { out.add(it) }
            }
            out
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun get(context: Context, packageName: String): AppPolicy? =
        all(context).firstOrNull { it.packageName == packageName }

    fun isProtected(packageName: String): Boolean {
        if (packageName in neverBlock) return true
        if (packageName.startsWith("com.android.systemui")) return true
        if (packageName.contains("permissioncontroller")) return true
        return false
    }

    fun isEmail(packageName: String): Boolean {
        if (packageName in emailBlocked) return true
        val p = packageName.lowercase()
        return p.contains("gmail") || p.endsWith(".gm") || p.endsWith(".gm.lite")
    }

    fun isPhoneUi(packageName: String): Boolean {
        if (packageName == "org.khome.classroom.watch") return false
        if (packageName in phoneUi) return true
        return packageName.contains("dialer") ||
            packageName == "com.android.phone" ||
            packageName.contains("telecom")
    }

    fun isAllowed(context: Context, packageName: String, usm: UsageStatsManager?): Pair<Boolean, String> {
        if (packageName.isBlank()) return true to ""
        if (isEmail(packageName)) return false to "never"
        if (isProtected(packageName)) return true to ""
        val policy = get(context, packageName) ?: return true to ""
        if (policy.blocked) return false to "never"
        if (!inWindow(policy.windowStart, policy.windowEnd)) return false to "window"
        val cap = policy.dailyLimitMin
        if (cap != null && usm != null) {
            val used = todayForegroundMs(usm, packageName)
            if (used >= cap * 60_000L) return false to "daily"
        }
        return true to ""
    }

    fun todayForegroundMs(usm: UsageStatsManager, packageName: String): Long {
        val zone = ZoneId.systemDefault()
        val start = LocalDate.now(zone).atStartOfDay(zone).toInstant().toEpochMilli()
        val now = System.currentTimeMillis()
        val stats = usm.queryAndAggregateUsageStats(start, now)
        return stats[packageName]?.totalTimeInForeground ?: 0L
    }

    fun inWindow(start: String, end: String): Boolean {
        if (start.isBlank() && end.isBlank()) return true
        val now = LocalTime.now()
        val s = parseHHmm(start) ?: LocalTime.MIN
        val e = parseHHmm(end) ?: LocalTime.of(23, 59, 59)
        return if (!s.isAfter(e)) {
            !now.isBefore(s) && !now.isAfter(e)
        } else {
            !now.isBefore(s) || !now.isAfter(e)
        }
    }

    private fun parse(obj: JSONObject?): AppPolicy? {
        if (obj == null) return null
        val pkg = obj.optString("package").trim()
        if (pkg.isEmpty()) return null
        val daily = if (obj.has("daily_limit_min") && !obj.isNull("daily_limit_min")) {
            obj.optInt("daily_limit_min")
        } else {
            null
        }
        return AppPolicy(
            packageName = pkg,
            label = obj.optString("label", pkg),
            blocked = obj.optBoolean("blocked", false) || obj.optInt("blocked", 0) != 0,
            dailyLimitMin = daily,
            windowStart = obj.optString("window_start", ""),
            windowEnd = obj.optString("window_end", ""),
        )
    }

    private fun parseHHmm(value: String): LocalTime? {
        val s = value.trim()
        if (s.isEmpty()) return null
        return try {
            val parts = s.split(":")
            LocalTime.of(parts[0].toInt(), parts[1].toInt())
        } catch (_: Exception) {
            null
        }
    }
}
