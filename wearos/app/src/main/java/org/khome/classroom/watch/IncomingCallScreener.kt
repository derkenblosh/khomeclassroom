package org.khome.classroom.watch

import android.telecom.Call
import android.telecom.CallScreeningService

/**
 * Incoming calls are silenced and not shown on the watch. They are not rejected,
 * so a shared/phone number can still ring the phone. Outgoing dialing is unchanged.
 */
class IncomingCallScreener : CallScreeningService() {
    override fun onScreenCall(details: Call.Details) {
        val incoming = details.callDirection == Call.Details.DIRECTION_INCOMING
        val response = if (incoming) {
            CallResponse.Builder()
                .setDisallowCall(false)
                .setRejectCall(false)
                .setSilenceCall(true)
                .setSkipCallLog(false)
                .setSkipNotification(true)
                .build()
        } else {
            CallResponse.Builder().build()
        }
        respondToCall(details, response)
    }
}
