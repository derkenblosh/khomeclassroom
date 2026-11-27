package org.khome.classroom.watch.phone

import android.app.Activity
import android.os.Bundle
import android.widget.Switch
import org.khome.classroom.watch.R

class PhoneSettingsActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_phone_settings)
        val rotary = findViewById<Switch>(R.id.switchRotary)
        val sounds = findViewById<Switch>(R.id.switchSounds)
        rotary.isChecked = PhoneSettings.rotary(this)
        sounds.isChecked = PhoneSettings.sounds(this)
        rotary.setOnCheckedChangeListener { view, on ->
            PhoneMotion.press(view)
            PhoneSettings.setRotary(this, on)
            if (on && PhoneSettings.sounds(this)) DialSounds.click(this)
        }
        sounds.setOnCheckedChangeListener { view, on ->
            PhoneMotion.press(view)
            PhoneSettings.setSounds(this, on)
            if (on) DialSounds.click(this)
        }
    }
}
