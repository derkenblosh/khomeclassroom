package org.khome.classroom.watch.phone

import android.content.Intent
import android.telecom.Call
import android.telecom.InCallService
import org.khome.classroom.watch.CallQuiet
import org.khome.classroom.watch.QuietNotifications

/**
 * Default in-call UI. Incoming ringing is swallowed (no screen). Outgoing gets a hang-up page.
 * The call is not rejected.
 */
class ClassroomInCallService : InCallService() {
    override fun onCallAdded(call: Call) {
        CallQuiet.start(this)
        QuietNotifications.sweepSoon()
        if (isIncoming(call)) {
            return
        }
        ActiveCall.outgoing = call
        val shown = Intent(this, OutCallActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        startActivity(shown)
    }

    override fun onCallRemoved(call: Call) {
        if (ActiveCall.outgoing === call) {
            ActiveCall.outgoing = null
        }
        QuietNotifications.sweepSoon()
    }

    private fun isIncoming(call: Call): Boolean {
        if (call.state == Call.STATE_RINGING) return true
        return try {
            call.details?.callDirection == Call.Details.DIRECTION_INCOMING &&
                call.state != Call.STATE_ACTIVE &&
                call.state != Call.STATE_DIALING &&
                call.state != Call.STATE_CONNECTING
        } catch (_: Exception) {
            false
        }
    }
}
