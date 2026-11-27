package org.khome.classroom.watch

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.Build
import android.provider.Settings
import android.telephony.PhoneStateListener
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Incoming eSIM / number-share calls stay silent on the watch and the incoming UI
 * is dismissed. The call is not rejected. Outgoing dialing and in-call audio stay on.
 */
object CallQuiet {
    private val ringing = AtomicBoolean(false)
    private val inCall = AtomicBoolean(false)
    @Volatile
    private var registered = false

    fun isRinging(): Boolean = ringing.get()
    fun isInCall(): Boolean = inCall.get()

    @Synchronized
    fun start(context: Context) {
        val app = context.applicationContext
        QuietAccess.enableNotificationListener(app)
        applyIncomingQuiet(app)
        registerListener(app)
    }

    internal fun applyIncomingQuiet(context: Context) {
        val cr = context.contentResolver
        try {
            Settings.Global.putInt(cr, "call_twinning_state", 0)
        } catch (_: Exception) {
        }
        try {
            Settings.System.putInt(cr, Settings.System.VIBRATE_WHEN_RINGING, 0)
        } catch (_: Exception) {
            try {
                Settings.System.putInt(cr, "vibrate_when_ringing", 0)
            } catch (_: Exception) {
            }
        }
        val am = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager ?: return
        try {
            am.ringerMode = AudioManager.RINGER_MODE_SILENT
            if (!inCall.get()) {
                am.setStreamVolume(AudioManager.STREAM_RING, 0, 0)
                am.setStreamVolume(AudioManager.STREAM_NOTIFICATION, 0, 0)
                am.setStreamMuteCompat(AudioManager.STREAM_RING, true)
                am.setStreamMuteCompat(AudioManager.STREAM_NOTIFICATION, true)
            }
        } catch (_: Exception) {
        }
    }

    private fun registerListener(app: Context) {
        if (registered) return
        if (app.checkSelfPermission(Manifest.permission.READ_PHONE_STATE) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val tm = app.getSystemService(Context.TELEPHONY_SERVICE) as? TelephonyManager ?: return
        try {
            if (Build.VERSION.SDK_INT >= 31) {
                tm.registerTelephonyCallback(app.mainExecutor, StateCallback(app))
            } else {
                @Suppress("DEPRECATION")
                tm.listen(LegacyListener(app), PhoneStateListener.LISTEN_CALL_STATE)
            }
            registered = true
        } catch (_: Exception) {
        }
    }

    internal fun onState(context: Context, state: Int) {
        when (state) {
            TelephonyManager.CALL_STATE_RINGING -> {
                ringing.set(true)
                inCall.set(false)
                applyIncomingQuiet(context)
                hideIncoming(context)
            }
            TelephonyManager.CALL_STATE_OFFHOOK -> {
                ringing.set(false)
                inCall.set(true)
                unmuteInCallAudio(context)
            }
            else -> {
                val wasRinging = ringing.get()
                ringing.set(false)
                inCall.set(false)
                applyIncomingQuiet(context)
                if (wasRinging) QuietNotifications.sweepSoon()
            }
        }
    }

    private fun unmuteInCallAudio(context: Context) {
        val am = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager ?: return
        try {
            am.setStreamMuteCompat(AudioManager.STREAM_VOICE_CALL, false)
        } catch (_: Exception) {
        }
    }

    private fun hideIncoming(context: Context) {
        try {
            context.startActivity(
                Intent(Intent.ACTION_MAIN)
                    .addCategory(Intent.CATEGORY_HOME)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            )
        } catch (_: Exception) {
        }
    }

    @Suppress("DEPRECATION")
    private fun AudioManager.setStreamMuteCompat(stream: Int, mute: Boolean) {
        try {
            adjustStreamVolume(
                stream,
                if (mute) AudioManager.ADJUST_MUTE else AudioManager.ADJUST_UNMUTE,
                0,
            )
        } catch (_: Exception) {
            try {
                setStreamMute(stream, mute)
            } catch (_: Exception) {
            }
        }
    }

    @Suppress("DEPRECATION")
    private class LegacyListener(private val context: Context) : PhoneStateListener() {
        override fun onCallStateChanged(state: Int, phoneNumber: String?) {
            onState(context, state)
        }
    }

    private class StateCallback(private val context: Context) : TelephonyCallback(),
        TelephonyCallback.CallStateListener {
        override fun onCallStateChanged(state: Int) {
            onState(context, state)
        }
    }
}
