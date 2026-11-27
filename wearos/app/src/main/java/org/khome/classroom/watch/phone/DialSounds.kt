package org.khome.classroom.watch.phone

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.ToneGenerator
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import kotlin.math.sin

object DialSounds {
    private const val RATE = 22050

    fun click(context: Context) {
        if (!PhoneSettings.sounds(context)) return
        buzz(context, 12)
        playTone(1900.0, 0.014, 0.38)
    }

    fun returnTick(context: Context) {
        if (!PhoneSettings.sounds(context)) return
        buzz(context, 8)
        playTone(1450.0, 0.010, 0.28)
    }

    fun dtmf(context: Context, digit: Char) {
        if (!PhoneSettings.sounds(context)) return
        val tone = when (digit) {
            '1' -> ToneGenerator.TONE_DTMF_1
            '2' -> ToneGenerator.TONE_DTMF_2
            '3' -> ToneGenerator.TONE_DTMF_3
            '4' -> ToneGenerator.TONE_DTMF_4
            '5' -> ToneGenerator.TONE_DTMF_5
            '6' -> ToneGenerator.TONE_DTMF_6
            '7' -> ToneGenerator.TONE_DTMF_7
            '8' -> ToneGenerator.TONE_DTMF_8
            '9' -> ToneGenerator.TONE_DTMF_9
            '0' -> ToneGenerator.TONE_DTMF_0
            '*' -> ToneGenerator.TONE_DTMF_S
            '#' -> ToneGenerator.TONE_DTMF_P
            else -> return
        }
        try {
            ToneGenerator(android.media.AudioManager.STREAM_DTMF, 55).startTone(tone, 90)
        } catch (_: Exception) {
        }
    }

    private fun playTone(hz: Double, seconds: Double, volume: Double) {
        try {
            val n = (RATE * seconds).toInt().coerceAtLeast(32)
            val buf = ShortArray(n)
            for (i in buf.indices) {
                val env = 1.0 - i.toDouble() / n
                val s = sin(2.0 * Math.PI * hz * i / RATE) * env * volume
                buf[i] = (s * Short.MAX_VALUE).toInt().toShort()
            }
            val track = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ASSISTANCE_SONIFICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build(),
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build(),
                )
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(n * 2)
                .build()
            track.write(buf, 0, n)
            track.play()
            track.setNotificationMarkerPosition(n)
            track.setPlaybackPositionUpdateListener(object : AudioTrack.OnPlaybackPositionUpdateListener {
                override fun onMarkerReached(t: AudioTrack?) {
                    try {
                        t?.release()
                    } catch (_: Exception) {
                    }
                }

                override fun onPeriodicNotification(t: AudioTrack?) {}
            })
        } catch (_: Exception) {
        }
    }

    @Suppress("DEPRECATION")
    private fun buzz(context: Context, ms: Long) {
        try {
            val vibrator = if (Build.VERSION.SDK_INT >= 31) {
                (context.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as VibratorManager).defaultVibrator
            } else {
                context.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
            }
            if (Build.VERSION.SDK_INT >= 26) {
                vibrator.vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE))
            } else {
                vibrator.vibrate(ms)
            }
        } catch (_: Exception) {
        }
    }
}
