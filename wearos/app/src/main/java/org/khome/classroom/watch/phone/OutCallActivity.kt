package org.khome.classroom.watch.phone

import android.app.Activity
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.telecom.Call
import android.widget.Button
import android.widget.TextView
import org.khome.classroom.watch.R

class OutCallActivity : Activity() {
    private val handler = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            render()
            if (!isFinishing) handler.postDelayed(this, 500)
        }
    }
    private val callback = object : Call.Callback() {
        override fun onStateChanged(call: Call, state: Int) {
            if (state == Call.STATE_DISCONNECTED) {
                finish()
            } else {
                render()
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_out_call)
        findViewById<Button>(R.id.btnEnd).setOnClickListener { v ->
            PhoneMotion.press(v) {
                ActiveCall.hangUp()
                finish()
            }
        }
        ActiveCall.outgoing?.registerCallback(callback)
        handler.post(tick)
    }

    override fun onDestroy() {
        handler.removeCallbacks(tick)
        try {
            ActiveCall.outgoing?.unregisterCallback(callback)
        } catch (_: Exception) {
        }
        super.onDestroy()
    }

    private fun render() {
        val call = ActiveCall.outgoing
        findViewById<TextView>(R.id.outNumber).text = ActiveCall.number()
        findViewById<TextView>(R.id.outState).text = when (call?.state) {
            Call.STATE_DIALING, Call.STATE_CONNECTING -> "Calling…"
            Call.STATE_ACTIVE -> "On the call"
            Call.STATE_HOLDING -> "On hold"
            Call.STATE_DISCONNECTED -> "Ended"
            null -> "Ended"
            else -> "Call"
        }
        if (call == null) finish()
    }
}
