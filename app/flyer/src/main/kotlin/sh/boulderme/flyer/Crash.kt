package sh.boulderme.flyer

import android.app.ActivityManager
import android.app.Application
import android.app.ApplicationExitInfo
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Process
import java.io.File
import java.util.Date
import kotlin.system.exitProcess

/**
 * What to do about a crash: DJI's SDK is closed, packed and no longer developed, and what it does on a phone newer than
 * it can only be found out there. After a crash the app opens without it (`off`), so that planning flights still works,
 * and says what happened, in a report that can be shared. DJI's is tried again when asked.
 */
object Crash {
    /** Whether the app last ended in a crash that hasn't been tried again since: DJI's SDK is then left alone. */
    @Volatile var off = false; private set
    private fun file(c: Context) = File(c.filesDir, "crash.txt")
    private fun tried(c: Context) = File(c.filesDir, "tried")       // its time: crashes before it are done with

    /** Called before anything else in the app, DJI's included. */
    fun watch(app: Application) {
        val base: Context = app.baseContext
        val updated = runCatching { base.packageManager.getPackageInfo(base.packageName, 0).lastUpdateTime }.getOrDefault(0L)
        val since = maxOf(updated, tried(base).lastModified())
        off = file(base).lastModified() > since || last(base)?.let { it.timestamp > since } == true
        val before = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, e ->
            runCatching { file(base).writeText("${Date()}, in ${thread.name}\n${e.stackTraceToString()}") }
            before?.uncaughtException(thread, e)
        }
    }

    /** The app's last crash as Android kept it (from Android 11): this also has those in native code, which nothing here can catch. */
    private fun last(c: Context): ApplicationExitInfo? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return null
        return runCatching {
            c.getSystemService(ActivityManager::class.java).getHistoricalProcessExitReasons(null, 0, 10)
                .firstOrNull { it.processName == c.packageName && it.reason in listOf(ApplicationExitInfo.REASON_CRASH, ApplicationExitInfo.REASON_CRASH_NATIVE, ApplicationExitInfo.REASON_ANR) }
        }.getOrNull()
    }

    /** All that's known of it, to share: the phone, the error, and the app's own last log lines, without DJI's key. */
    fun report(c: Context): String {
        val key = runCatching { c.packageManager.getApplicationInfo(c.packageName, PackageManager.GET_META_DATA).metaData.getString("com.dji.sdk.API_KEY") }.getOrNull()
        val text = buildString {
            append("BoulderMesh Flyer build ${BuildConfig.VERSION_CODE}, ${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE} (${Build.VERSION.SDK_INT}), ${Build.DISPLAY}\n\n")
            file(c).takeIf { it.isFile }?.let { append(it.readText().take(12_000)).append("\n\n") }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) last(c)?.let { x ->
                append("Android says: ${Date(x.timestamp)}, reason ${x.reason}, status ${x.status}, ${x.description}\n")
                // a native crash's trace is a protobuf (Android 12 on): the words in it name the libraries and functions
                runCatching { x.traceInputStream?.use { it.readBytes() } }.getOrNull()?.let { b ->
                    append(Regex("[ -~]{6,}").findAll(String(b, Charsets.ISO_8859_1)).map { it.value }.take(400).joinToString("\n").take(15_000)).append("\n")
                }
            }
            append("\nLog:\n")
            append(runCatching { ProcessBuilder("logcat", "-d", "-t", "400", "-v", "time").redirectErrorStream(true).start().inputStream.bufferedReader().readText().takeLast(20_000) }
                .getOrElse { "none (${it.message})" })
        }
        return if (key.isNullOrBlank()) text else text.replace(key, "[DJI's key]")
    }

    /** Starts the app afresh with DJI's SDK, which can only be loaded as an app starts. */
    fun tryAgain(c: Context) {
        tried(c).run { writeText(""); setLastModified(System.currentTimeMillis()) }
        c.startActivity(Intent(c, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        Process.killProcess(Process.myPid())
        exitProcess(0)
    }
}
