package org.khome.classroom.watch

import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build

object Uninstaller {
    fun request(context: Context, packageName: String) {
        if (packageName.isBlank() || packageName == context.packageName) return
        try {
            val installer = context.packageManager.packageInstaller
            val callback = PendingIntent.getBroadcast(
                context,
                packageName.hashCode(),
                Intent("org.khome.classroom.watch.UNINSTALL_STATUS").setPackage(context.packageName),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            ).intentSender
            installer.uninstall(packageName, callback)
        } catch (_: Exception) {
            val intent = Intent(Intent.ACTION_DELETE, Uri.parse("package:$packageName"))
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            if (Build.VERSION.SDK_INT >= 28) {
                intent.putExtra(Intent.EXTRA_RETURN_RESULT, false)
            }
            try {
                context.startActivity(intent)
            } catch (_: Exception) {
            }
        }
    }
}
