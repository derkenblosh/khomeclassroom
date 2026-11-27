package org.khome.classroom.watch

import android.content.Context
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

object Gate {
    @Volatile
    private var app: Context? = null

    fun init(context: Context) {
        app = context.applicationContext
        GateConfig.seedFromBuildConfig(context)
    }

    private fun ctx(): Context =
        app ?: throw IllegalStateException("Gate.init() not called")

    val host: String
        get() = GateConfig.host(ctx())

    val device: String
        get() = GateConfig.device(ctx())

    val token: String
        get() = GateConfig.token(ctx())

    val portalUrl: String
        get() = "https://$host/gate/?device=${java.net.URLEncoder.encode(device, "UTF-8")}"

    fun get(path: String): JSONObject? = request("GET", path, null, auth = true)

    fun post(path: String, body: JSONObject): JSONObject? = request("POST", path, body, auth = true)

    fun postPublic(path: String, body: JSONObject): JSONObject? = request("POST", path, body, auth = false)

    private fun request(method: String, path: String, body: JSONObject?, auth: Boolean): JSONObject? {
        val authToken = this.token
        val server = this.host
        if (server.isBlank()) return null
        if (auth && authToken.isBlank()) return null
        val url = URL("https://$server$path")
        val conn = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 15000
            readTimeout = 15000
            if (auth) setRequestProperty("Authorization", "Bearer $authToken")
            if (body != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }
        }
        return try {
            if (body != null) {
                OutputStreamWriter(conn.outputStream, StandardCharsets.UTF_8).use { it.write(body.toString()) }
            }
            val code = conn.responseCode
            val text = try {
                (if (code in 200..299) conn.inputStream else conn.errorStream)
                    ?.bufferedReader(StandardCharsets.UTF_8)?.readText() ?: ""
            } catch (_: Exception) {
                ""
            }
            if (code !in 200..299) null else JSONObject(text.ifBlank { "{}" })
        } catch (_: Exception) {
            null
        } finally {
            conn.disconnect()
        }
    }
}
