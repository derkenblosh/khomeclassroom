package org.khome.classroom.watch.phone

import android.telecom.Call

object ActiveCall {
    @Volatile
    var outgoing: Call? = null

    fun hangUp() {
        try {
            outgoing?.disconnect()
        } catch (_: Exception) {
        }
        outgoing = null
    }

    fun number(): String {
        val handle = outgoing?.details?.handle?.schemeSpecificPart
        return handle?.takeIf { it.isNotBlank() } ?: "Call"
    }
}
