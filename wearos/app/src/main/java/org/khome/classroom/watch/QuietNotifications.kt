package org.khome.classroom.watch

import android.app.Notification
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import java.util.concurrent.atomic.AtomicReference

/** Drops email, incoming-call cards, and missed-call notices. Does not hang up. */
class QuietNotifications : NotificationListenerService() {
    override fun onCreate() {
        super.onCreate()
        instance.set(this)
    }

    override fun onDestroy() {
        if (instance.get() === this) instance.set(null)
        super.onDestroy()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        val n = sbn ?: return
        if (shouldCancel(n)) {
            drop(n)
        }
    }

    override fun onListenerConnected() {
        instance.set(this)
        sweepNow()
    }

    internal fun sweepNow() {
        try {
            activeNotifications?.forEach { sbn ->
                if (shouldCancel(sbn)) drop(sbn)
            }
        } catch (_: Exception) {
        }
    }

    private fun drop(sbn: StatusBarNotification) {
        try {
            cancelNotification(sbn.key)
        } catch (_: Exception) {
        }
    }

    private fun shouldCancel(sbn: StatusBarNotification): Boolean {
        val pkg = sbn.packageName ?: return false
        if (PolicyStore.isEmail(pkg)) return true
        val n = sbn.notification
        val category = n.category.orEmpty()
        if (category == Notification.CATEGORY_EMAIL) return true
        if (category == Notification.CATEGORY_CALL) return true
        if (Build.VERSION.SDK_INT >= 34 && category == Notification.CATEGORY_MISSED_CALL) return true
        if (isMissedOrCallNotice(n)) return true
        if (PolicyStore.isPhoneUi(pkg)) return true
        return false
    }

    private fun isMissedOrCallNotice(n: Notification): Boolean {
        val extras = n.extras ?: return false
        val bits = listOf(
            extras.getCharSequence(Notification.EXTRA_TITLE),
            extras.getCharSequence(Notification.EXTRA_TEXT),
            extras.getCharSequence(Notification.EXTRA_BIG_TEXT),
            extras.getCharSequence(Notification.EXTRA_SUB_TEXT),
            extras.getCharSequence(Notification.EXTRA_INFO_TEXT),
            extras.getCharSequence(Notification.EXTRA_CONVERSATION_TITLE),
            extras.getCharSequence(Notification.EXTRA_TITLE_BIG),
            n.tickerText,
        ).joinToString(" ") { it?.toString().orEmpty() }.lowercase()
        if (bits.contains("missed call") || bits.contains("missed call from") ||
            bits.contains("missed") && bits.contains("call")
        ) {
            return true
        }
        if (bits.contains("incoming call")) return true
        val channel = n.channelId.orEmpty().lowercase()
        return channel.contains("missed") && (channel.contains("call") || channel.contains("phone"))
    }

    companion object {
        private val instance = AtomicReference<QuietNotifications?>(null)
        private val handler = Handler(Looper.getMainLooper())

        fun sweepSoon() {
            val runs = longArrayOf(0L, 400L, 1200L, 2800L, 6000L)
            for (delay in runs) {
                handler.postDelayed({ instance.get()?.sweepNow() }, delay)
            }
        }
    }
}
