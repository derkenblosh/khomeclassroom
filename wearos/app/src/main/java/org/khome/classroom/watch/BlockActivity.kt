package org.khome.classroom.watch

import android.app.Activity
import android.os.Bundle
import android.widget.TextView

class BlockActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_block)
        val reason = intent.getStringExtra(EXTRA_REASON) ?: ""
        val pkg = intent.getStringExtra(EXTRA_PACKAGE) ?: ""
        val policy = PolicyStore.get(this, pkg)
        val name = policy?.label?.ifBlank { pkg } ?: pkg
        findViewById<TextView>(R.id.blockReason).text = when (reason) {
            "never" -> getString(R.string.blocked_never)
            "window" -> getString(R.string.blocked_window)
            "daily" -> getString(R.string.blocked_daily)
            else -> getString(R.string.blocked_never)
        } + if (name.isNotBlank()) "\n$name" else ""
    }

    companion object {
        const val EXTRA_PACKAGE = "package"
        const val EXTRA_REASON = "reason"
    }
}
