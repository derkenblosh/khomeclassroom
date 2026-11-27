package org.khome.classroom.watch

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class ReportWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result {
        Gate.init(applicationContext)
        val token = GateConfig.token(applicationContext)
        val host = GateConfig.host(applicationContext)
        val prefs = applicationContext.getSharedPreferences("watch", Context.MODE_PRIVATE)
        if (token.isBlank() || host.isBlank()) {
            prefs.edit().putString("last_status", "setup required (host/token)").apply()
            return Result.failure()
        }

        val extra = if (inputData.getString("event_type") != null) {
            JSONObject()
                .put("type", inputData.getString("event_type"))
                .put("package", inputData.getString("event_package") ?: "")
                .put("at", inputData.getLong("event_at", System.currentTimeMillis()))
        } else null

        val payload = Inventory.collect(applicationContext, extra)
        return try {
            val url = URL("https://$host/gate/api/v1/watch/report")
            val conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 20000
                readTimeout = 20000
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Authorization", "Bearer $token")
            }
            OutputStreamWriter(conn.outputStream, StandardCharsets.UTF_8).use { it.write(payload.toString()) }
            val code = conn.responseCode
            val body = try {
                (if (code in 200..299) conn.inputStream else conn.errorStream)
                    ?.bufferedReader(StandardCharsets.UTF_8)?.readText() ?: ""
            } catch (_: Exception) {
                ""
            }
            conn.disconnect()
            val whenStr = SimpleDateFormat("HH:mm", Locale.US).format(Date())
            if (code in 200..299) {
                try {
                    WatchCommands.apply(applicationContext, JSONObject(body.ifBlank { "{}" }))
                } catch (_: Exception) {
                }
                prefs.edit().putString("last_status", "ok $whenStr (${payload.getJSONArray("apps").length()} apps)").apply()
                Result.success()
            } else {
                prefs.edit().putString("last_status", "HTTP $code at $whenStr").apply()
                if (code in 500..599) Result.retry() else Result.failure()
            }
        } catch (e: Exception) {
            prefs.edit().putString("last_status", "error: ${e.message}").apply()
            Result.retry()
        }
    }
}
