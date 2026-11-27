package org.khome.classroom.watch.phone

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.telecom.TelecomManager
import android.view.LayoutInflater
import android.view.View
import android.widget.EditText
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import org.khome.classroom.watch.CallQuiet
import org.khome.classroom.watch.EdgeSwipeLayout
import org.khome.classroom.watch.R

class DialerActivity : Activity() {
    private lateinit var contacts: LinearLayout
    private lateinit var contactsPane: View
    private lateinit var keypad: View
    private lateinit var rotary: RotaryDialView
    private lateinit var digits: EditText
    private lateinit var status: TextView
    private var showingDialer = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_dialer)
        CallQuiet.start(this)
        contacts = findViewById(R.id.contacts)
        contactsPane = findViewById(R.id.contactsPane)
        keypad = findViewById(R.id.keypad)
        rotary = findViewById(R.id.rotaryDial)
        digits = findViewById(R.id.digits)
        status = findViewById(R.id.phoneStatus)
        val swipe = findViewById<EdgeSwipeLayout>(R.id.phoneSwipe)
        swipe.navMode = true
        swipe.onSwipeHome = { showDialer(false) }
        swipe.onSwipeSettings = { showDialer(true) }
        swipe.onSwipeBack = { showDialer(!showingDialer) }
        click(R.id.btnAdd) {
            startActivity(Intent(this, AddContactActivity::class.java))
        }
        click(R.id.btnCall) { placeCall(digits.text.toString()) }
        click(R.id.btnSaveNum) {
            val num = digits.text.toString().trim()
            startActivity(
                Intent(this, AddContactActivity::class.java).putExtra(AddContactActivity.EXTRA_NUMBER, num),
            )
        }
        findViewById<ImageButton>(R.id.btnSettings).setOnClickListener { v ->
            PhoneMotion.press(v) {
                startActivity(Intent(this, PhoneSettingsActivity::class.java))
            }
        }
        rotary.onCall = { placeCall(it) }
        rotary.onNumberChanged = { digits.setText(it) }
        bindKeys()
        handleDialIntent(intent)
        requestContactPerms()
        showDialer(false)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleDialIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        CallQuiet.start(this)
        loadContacts()
        showDialer(showingDialer)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        loadContacts()
    }

    private fun handleDialIntent(intent: Intent?) {
        val data = intent?.data
        if (data?.scheme == "tel") {
            val number = data.schemeSpecificPart.orEmpty()
            if (number.isNotBlank()) {
                digits.setText(number)
                rotary.setNumber(number)
                showDialer(true)
            }
        }
    }

    private fun requestContactPerms() {
        val need = mutableListOf<String>()
        if (checkSelfPermission(Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.READ_CONTACTS)
        }
        if (checkSelfPermission(Manifest.permission.WRITE_CONTACTS) != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.WRITE_CONTACTS)
        }
        if (checkSelfPermission(Manifest.permission.CALL_PHONE) != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.CALL_PHONE)
        }
        if (need.isNotEmpty()) requestPermissions(need.toTypedArray(), 2)
    }

    private fun showDialer(on: Boolean) {
        showingDialer = on
        val rotaryOn = on && PhoneSettings.rotary(this)
        rotary.visibility = if (rotaryOn) View.VISIBLE else View.GONE
        keypad.visibility = if (on && !rotaryOn) View.VISIBLE else View.GONE
        contactsPane.visibility = if (on) View.GONE else View.VISIBLE
        if (rotaryOn) rotary.setNumber(digits.text.toString())
    }

    private fun bindKeys() {
        val keys = listOf(
            R.id.k1 to "1", R.id.k2 to "2", R.id.k3 to "3",
            R.id.k4 to "4", R.id.k5 to "5", R.id.k6 to "6",
            R.id.k7 to "7", R.id.k8 to "8", R.id.k9 to "9",
            R.id.kStar to "*", R.id.k0 to "0", R.id.kHash to "#",
        )
        for ((id, ch) in keys) {
            click(id) {
                digits.append(ch)
                DialSounds.dtmf(this, ch[0])
            }
        }
        click(R.id.kDel) {
            val t = digits.text
            if (t.isNotEmpty()) digits.text.delete(t.length - 1, t.length)
            DialSounds.click(this)
        }
    }

    private fun click(id: Int, action: () -> Unit) {
        findViewById<View>(id).setOnClickListener { v ->
            PhoneMotion.press(v, action)
        }
    }

    private fun loadContacts() {
        contacts.removeAllViews()
        if (checkSelfPermission(Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) {
            status.text = "Contacts permission needed."
            return
        }
        val rows = Contacts.list(this)
        status.text = if (rows.isEmpty()) "No contacts yet." else ""
        val inflater = LayoutInflater.from(this)
        for (row in rows) {
            val tile = inflater.inflate(R.layout.item_contact, contacts, false)
            tile.findViewById<TextView>(R.id.contactName).text = row.name
            tile.findViewById<TextView>(R.id.contactNumber).text = row.number
            tile.setOnClickListener { v ->
                PhoneMotion.press(v) { placeCall(row.number) }
            }
            contacts.addView(tile)
        }
    }

    private fun placeCall(raw: String) {
        val number = raw.filter { it.isDigit() || it == '+' || it == '*' || it == '#' }
        if (number.isEmpty()) {
            if (!showingDialer) {
                showDialer(true)
            }
            status.text = "Enter a number."
            return
        }
        if (checkSelfPermission(Manifest.permission.CALL_PHONE) != PackageManager.PERMISSION_GRANTED) {
            status.text = "Call permission needed."
            requestPermissions(arrayOf(Manifest.permission.CALL_PHONE), 3)
            return
        }
        try {
            val tm = getSystemService(TELECOM_SERVICE) as TelecomManager
            val extras = android.os.Bundle()
            extras.putBoolean(TelecomManager.EXTRA_START_CALL_WITH_SPEAKERPHONE, true)
            tm.placeCall(Uri.fromParts("tel", number, null), extras)
        } catch (e: Exception) {
            try {
                startActivity(Intent(Intent.ACTION_CALL, Uri.fromParts("tel", number, null)))
            } catch (e2: Exception) {
                status.text = "Could not place call."
            }
        }
    }
}
