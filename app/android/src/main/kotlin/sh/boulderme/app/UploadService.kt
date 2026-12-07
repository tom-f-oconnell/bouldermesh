package sh.boulderme.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch

/**
 * Keeps the app running while captures are sent (Uploader), so that one goes on with the app in the background or the
 * screen off: Android freezes or ends an app out of sight that has nothing in the foreground. A notification says
 * what's being sent, and the phone is kept awake for it; the service ends itself once nothing is.
 */
class UploadService : Service() {
    companion object {
        private const val CHANNEL = "uploads"
        private const val ID = 1

        /** Starts it, if it isn't running: while the app is in sight, as Android lets a foreground service start only then. */
        fun keep(context: Context) {
            runCatching { ContextCompat.startForegroundService(context, Intent(context, UploadService::class.java)) }
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var awake: PowerManager.WakeLock? = null
    private var started = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (started) return START_NOT_STICKY
        started = true
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Uploads", NotificationManager.IMPORTANCE_LOW)
            .apply { description = "Captures being sent to the server" })
        ServiceCompat.startForeground(this, ID, said("Sending…"),
            if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0)
        awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "bouldermesh:upload")
            .apply { setReferenceCounted(false) }
        scope.launch {
            Uploader.state.combine(Uploader.sending) { state, ids -> state to ids }.collect { (state, ids) ->
                if (ids.isEmpty()) { stopSelf(); return@collect }
                awake?.acquire(15 * 60_000L)        // renewed at each step, so a stuck one lets the phone sleep in time
                val text = ids.mapNotNull { state[it] }.joinToString("\n").ifEmpty { "Sending…" }
                nm.notify(ID, said(text, if (ids.size > 1) "Sending ${ids.size} captures" else "Sending a capture"))
            }
        }
        return START_NOT_STICKY
    }

    private fun said(text: String, title: String = "Sending a capture"): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return Notification.Builder(this, CHANNEL).setSmallIcon(android.R.drawable.stat_sys_upload).setContentTitle(title)
            .setContentText(text.lineSequence().first()).setStyle(Notification.BigTextStyle().bigText(text))
            .setContentIntent(open).setOngoing(true).setOnlyAlertOnce(true).build()
    }

    /** Android 15's daily limit on a data-sync service (6 hours) reached: it ends, and what's left is sent once asked again. */
    override fun onTimeout(startId: Int, fgsType: Int) { stopSelf() }

    override fun onDestroy() {
        scope.cancel()
        awake?.takeIf { it.isHeld }?.release()
        super.onDestroy()
    }
}
