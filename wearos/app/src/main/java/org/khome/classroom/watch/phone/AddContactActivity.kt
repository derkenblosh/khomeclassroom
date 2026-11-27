package org.khome.classroom.watch.phone

import android.app.Activity
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import org.khome.classroom.watch.R

class AddContactActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_add_contact)
        val name = findViewById<EditText>(R.id.contactName)
        val number = findViewById<EditText>(R.id.contactNumber)
        val status = findViewById<TextView>(R.id.addStatus)
        number.setText(intent.getStringExtra(EXTRA_NUMBER).orEmpty())
        findViewById<Button>(R.id.btnSave).setOnClickListener { v ->
            PhoneMotion.press(v) {
                try {
                    Contacts.add(this, name.text.toString(), number.text.toString())
                    finish()
                } catch (e: SecurityException) {
                    status.text = "Need contacts permission."
                } catch (e: Exception) {
                    status.text = e.message ?: "Could not save."
                }
            }
        }
    }

    companion object {
        const val EXTRA_NUMBER = "number"
    }
}
