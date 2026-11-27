package org.khome.classroom.watch.phone

import android.content.Context

object PhoneSettings {
    private const val PREFS = "phone_ui"
    private const val ROTARY = "rotary"
    private const val SOUNDS = "sounds"

    fun rotary(context: Context): Boolean =
        prefs(context).getBoolean(ROTARY, false)

    fun setRotary(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(ROTARY, on).apply()
    }

    fun sounds(context: Context): Boolean =
        prefs(context).getBoolean(SOUNDS, true)

    fun setSounds(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(SOUNDS, on).apply()
    }

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
}
