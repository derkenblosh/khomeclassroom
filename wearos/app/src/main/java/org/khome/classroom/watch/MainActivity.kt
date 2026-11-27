package org.khome.classroom.watch

import android.Manifest
import android.app.Activity
import android.app.AppOpsManager
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Process
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.TextView
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkManager

class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        GuardService.start(this)
        findViewById<Button>(R.id.grantUsage).setOnClickListener {
            startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS))
        }
        findViewById<Button>(R.id.grantAdmin).visibility = View.GONE
        findViewById<Button>(R.id.syncNow).setOnClickListener {
            val req = OneTimeWorkRequestBuilder<ReportWorker>()
                .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
                .build()
            WorkManager.getInstance(this).enqueue(req)
            findViewById<TextView>(R.id.status).text = "Sync queued…"
        }
        findViewById<Button>(R.id.openBrowser).setOnClickListener {
            startActivity(Intent(this, BrowserActivity::class.java))
        }
        findViewById<Button>(R.id.openPhone).setOnClickListener {
            startActivity(Intent(this, org.khome.classroom.watch.phone.DialerActivity::class.java))
        }
        findViewById<Button>(R.id.changeServer).setOnClickListener {
            startActivity(Intent(this, SetupActivity::class.java))
        }
        val need = mutableListOf<String>()
        if (checkSelfPermission(Manifest.permission.READ_PHONE_STATE) != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.READ_PHONE_STATE)
        }
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            need.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (need.isNotEmpty()) {
            requestPermissions(need.toTypedArray(), 1)
        }
        CallQuiet.start(this)
        QuietAccess.enableNotificationListener(this)
        render()
    }

    override fun onResume() {
        super.onResume()
        CallQuiet.start(this)
        QuietAccess.enableNotificationListener(this)
        render()
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        CallQuiet.start(this)
        render()
    }

    private fun requestAdmin() {
        val dpm = getSystemService(DEVICE_POLICY_SERVICE) as DevicePolicyManager
        val admin = ComponentName(this, AdminReceiver::class.java)
        if (dpm.isAdminActive(admin) || dpm.isDeviceOwnerApp(packageName)) {
            return
        }
        val intent = Intent(DevicePolicyManager.ACTION_ADD_DEVICE_ADMIN)
        intent.putExtra(DevicePolicyManager.EXTRA_DEVICE_ADMIN, admin)
        intent.putExtra(
            DevicePolicyManager.EXTRA_ADD_EXPLANATION,
            getString(R.string.admin_explain),
        )
        try {
            startActivity(intent)
        } catch (_: Exception) {
        }
    }

    private fun render() {
        val usageOk = hasUsageAccess()
        val dpm = getSystemService(DEVICE_POLICY_SERVICE) as DevicePolicyManager
        val admin = ComponentName(this, AdminReceiver::class.java)
        val adminOn = dpm.isAdminActive(admin)
        val ownerOn = dpm.isDeviceOwnerApp(packageName)
        val last = getSharedPreferences("watch", MODE_PRIVATE).getString("last_status", "never synced")
        findViewById<TextView>(R.id.status).text =
            "Host: ${GateConfig.host(this).ifBlank { "(none)" }}\n" +
                "Device: ${GateConfig.device(this)}\n" +
                "Token: ${if (GateConfig.token(this).isNotBlank()) "set" else "missing"}\n" +
                "Usage access: ${if (usageOk) "yes" else "NO"}\n" +
                "Device admin: ${if (adminOn) "yes" else "no"}\n" +
                "Device owner: ${if (ownerOn) "yes" else "no (Google account blocks this)"}\n" +
                "Wireless debug: ${if (WirelessDebug.isEnabled(this)) "on" else "off"}" +
                " (${if (WirelessDebug.canWrite(this)) "remote ok" else "need ADB grant"})\n" +
                "${getString(R.string.guard_note)}\n" +
                "$last"
        findViewById<Button>(R.id.grantUsage).visibility =
            if (usageOk) View.GONE else View.VISIBLE
        findViewById<Button>(R.id.grantAdmin).visibility = View.GONE
    }

    private fun hasUsageAccess(): Boolean {
        val ops = getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager
        val mode = ops.checkOpNoThrow(
            AppOpsManager.OPSTR_GET_USAGE_STATS,
            Process.myUid(),
            packageName,
        )
        return mode == AppOpsManager.MODE_ALLOWED
    }
}
