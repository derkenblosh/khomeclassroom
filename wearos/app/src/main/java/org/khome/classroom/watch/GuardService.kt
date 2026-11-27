package org.khome.classroom.watch

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets

/**
 * Stays running when Classroom Watch is not on screen so open-app limits still apply.
 * Cannot force-stop other apps' background work without device owner or ADB `am force-stop`.
 */
class GuardService : Service() {
    private lateinit var worker: HandlerThread
    private lateinit var handler: Handler
    private var lastFg = ""
    private var lastBounceAt = 0L

    private val checkRunnable = object : Runnable {
        override fun run() {
            checkForeground()
            handler.postDelayed(this, 2_000L)
        }
    }

    private val commandRunnable = object : Runnable {
        override fun run() {
            fetchCommands()
            handler.postDelayed(this, 15_000L)
        }
    }

    override fun onCreate() {
        super.onCreate()
        worker = HandlerThread("classroom-guard")
        worker.start()
        handler = Handler(worker.looper)
        startInForeground()
        CallQuiet.start(this)
        handler.post(checkRunnable)
        handler.post(commandRunnable)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startInForeground()
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        worker.quitSafely()
        super.onDestroy()
    }

    private fun startInForeground() {
        val nm = getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(CHANNEL, "Classroom Watch", NotificationManager.IMPORTANCE_LOW)
        nm.createNotificationChannel(channel)
        val notification = Notification.Builder(this, CHANNEL)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(getString(R.string.guard_notify))
            .setSmallIcon(R.drawable.ic_launcher)
            .setOngoing(true)
            .build()
        try {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(
                    NOTIFY_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE or
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
                )
            } else {
                startForeground(NOTIFY_ID, notification)
            }
        } catch (_: Exception) {
        }
    }

    private fun checkForeground() {
        CallQuiet.start(this)
        val usm = getSystemService(USAGE_STATS_SERVICE) as? UsageStatsManager ?: return
        val now = System.currentTimeMillis()
        val q = usm.queryEvents(now - 15_000L, now)
        val ev = UsageEvents.Event()
        var latest = 0L
        var pkg = lastFg
        while (q.hasNextEvent()) {
            q.getNextEvent(ev)
            val resumed = ev.eventType == UsageEvents.Event.ACTIVITY_RESUMED ||
                ev.eventType == UsageEvents.Event.MOVE_TO_FOREGROUND
            if (resumed && ev.timeStamp >= latest && !ev.packageName.isNullOrBlank()) {
                latest = ev.timeStamp
                pkg = ev.packageName
            }
        }
        if (pkg.isNotBlank()) lastFg = pkg
        if (lastFg.isBlank()) return
        if (CallQuiet.isRinging() && PolicyStore.isPhoneUi(lastFg)) {
            if (now - lastBounceAt < 1_500L) return
            lastBounceAt = now
            goHome()
            return
        }
        if (PolicyStore.isPhoneUi(lastFg) && (CallQuiet.isInCall() || !CallQuiet.isRinging())) {
            if (CallQuiet.isInCall()) return
        }
        if (PolicyStore.isProtected(lastFg) && !PolicyStore.isEmail(lastFg)) return
        val (ok, reason) = PolicyStore.isAllowed(this, lastFg, usm)
        if (ok) return
        if (now - lastBounceAt < 1_500L) return
        lastBounceAt = now
        bounceHome(lastFg, reason)
    }

    private fun goHome() {
        try {
            val home = Intent(Intent.ACTION_MAIN)
                .addCategory(Intent.CATEGORY_HOME)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(home)
        } catch (_: Exception) {
        }
    }

    private fun bounceHome(pkg: String, reason: String) {
        goHome()
        try {
            val block = Intent(this, BlockActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                .putExtra(BlockActivity.EXTRA_PACKAGE, pkg)
                .putExtra(BlockActivity.EXTRA_REASON, reason)
            startActivity(block)
        } catch (_: Exception) {
        }
    }

    private fun fetchCommands() {
        Gate.init(this)
        val token = GateConfig.token(this)
        val host = GateConfig.host(this)
        if (token.isBlank() || host.isBlank()) return
        try {
            val url = URL("https://$host/gate/api/v1/watch/commands")
            val conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 15000
                readTimeout = 15000
                setRequestProperty("Authorization", "Bearer $token")
            }
            val code = conn.responseCode
            val body = try {
                (if (code in 200..299) conn.inputStream else conn.errorStream)
                    ?.bufferedReader(StandardCharsets.UTF_8)?.readText() ?: ""
            } catch (_: Exception) {
                ""
            }
            conn.disconnect()
            if (code !in 200..299) return
            val json = JSONObject(body.ifBlank { "{}" })
            WatchCommands.apply(this, json)
            CallQuiet.start(this)
            QuietAccess.enableNotificationListener(this)
        } catch (_: Exception) {
        }
    }

    companion object {
        private const val CHANNEL = "classroom-guard"
        private const val NOTIFY_ID = 17

        fun start(context: Context) {
            val intent = Intent(context, GuardService::class.java)
            try {
                context.startForegroundService(intent)
            } catch (_: Exception) {
                try {
                    context.startService(intent)
                } catch (_: Exception) {
                }
            }
        }
    }
}
