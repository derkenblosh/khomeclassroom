package org.khome.classroom.watch

import android.app.Activity
import android.content.Intent
import android.os.Bundle

/** Routes to setup or the school browser. */
class LaunchActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        GateConfig.seedFromBuildConfig(this)
        val next = if (GateConfig.isConfigured(this)) {
            Intent(this, BrowserActivity::class.java)
        } else {
            Intent(this, SetupActivity::class.java)
        }
        intent?.data?.let { next.data = it }
        intent?.extras?.let { next.putExtras(it) }
        startActivity(next)
        finish()
    }
}
