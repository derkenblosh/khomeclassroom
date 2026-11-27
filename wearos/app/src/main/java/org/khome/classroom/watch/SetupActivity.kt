package org.khome.classroom.watch

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * First-run (and re-run from settings): point this watch at your classroom gate.
 * Host and watch token come from your self-hosted server — nothing is hard-coded for Play.
 */
class SetupActivity : Activity() {
    private val io = Executors.newSingleThreadExecutor()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)
        val host = findViewById<EditText>(R.id.setupHost)
        val token = findViewById<EditText>(R.id.setupToken)
        val device = findViewById<EditText>(R.id.setupDevice)
        val status = findViewById<TextView>(R.id.setupStatus)
        host.setText(GateConfig.host(this))
        if (GateConfig.token(this).isNotBlank()) token.setText(GateConfig.token(this))
        device.setText(GateConfig.device(this))
        findViewById<Button>(R.id.setupSave).setOnClickListener {
            val h = GateConfig.normalizeHost(host.text.toString())
            val t = token.text.toString().trim()
            val d = device.text.toString().trim().ifBlank { "Classroom-Watch" }
            if (h.isBlank() || t.isBlank()) {
                status.text = getString(R.string.setup_need_both)
                return@setOnClickListener
            }
            status.text = getString(R.string.setup_testing)
            io.execute {
                val ok = testConnection(h, t)
                runOnUiThread {
                    if (!ok) {
                        status.text = getString(R.string.setup_fail)
                        return@runOnUiThread
                    }
                    GateConfig.save(this, h, t, d)
                    status.text = getString(R.string.setup_ok)
                    startActivity(Intent(this, BrowserActivity::class.java))
                    finish()
                }
            }
        }
    }

    private fun testConnection(host: String, token: String): Boolean {
        return try {
            val url = URL("https://$host/gate/api/v1/watch/commands")
            val conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 15000
                readTimeout = 15000
                setRequestProperty("Authorization", "Bearer $token")
            }
            val code = conn.responseCode
            // 200 = ok; 401/403 = reachable but bad token
            val body = try {
                (if (code in 200..299) conn.inputStream else conn.errorStream)
                    ?.bufferedReader()?.readText().orEmpty()
            } catch (_: Exception) {
                ""
            }
            conn.disconnect()
            if (code in 200..299) {
                try {
                    WatchCommands.apply(this, JSONObject(body.ifBlank { "{}" }))
                } catch (_: Exception) {
                }
                true
            } else {
                false
            }
        } catch (_: Exception) {
            false
        }
    }
}
