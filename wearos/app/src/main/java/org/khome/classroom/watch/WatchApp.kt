package org.khome.classroom.watch

import android.app.Application
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

class WatchApp : Application() {
    override fun onCreate() {
        super.onCreate()
        // GeckoView starts :gpu / :tab processes that share this Application class.
        if (Application.getProcessName() != packageName) return
        Gate.init(this)
        schedule(this)
        GuardService.start(this)
        CallQuiet.start(this)
        QuietAccess.enableNotificationListener(this)
    }

    companion object {
        const val WORK_NAME = "classroom-watch-report"

        fun schedule(app: Application) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = PeriodicWorkRequestBuilder<ReportWorker>(15, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(app).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.UPDATE,
                req,
            )
        }
    }
}
