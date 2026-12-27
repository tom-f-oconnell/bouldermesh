package sh.boulderme.flyer

import android.content.Context
import sh.boulderme.core.fly.Fix
import sh.boulderme.core.fly.Telemetry
import java.io.File
import java.io.FileOutputStream

/**
 * Where the drone was, kept on the phone each second it's heard from, plan or no plan, so that a lost one can be looked
 * for. Each line is on the phone's storage before the next is taken: it's there after the app or the phone dies.
 * Places in DJI's simulator aren't kept. Nothing here leaves the phone.
 */
object LastSeen {
    private const val EACH_MS = 1000L
    private const val KEEP = 20_000             // lines: some five hours of flying
    private var file: File? = null
    private var lastMs = 0L
    private val writer = java.util.concurrent.Executors.newSingleThreadExecutor()

    fun open(context: Context) = synchronized(this) {
        if (file != null) return@synchronized
        val f = File(context.filesDir, "lastseen.csv")
        runCatching {
            val all = if (f.isFile) f.readLines() else emptyList()
            if (all.size > KEEP) {              // through another file, so that dying half way loses nothing
                val part = File(f.path + ".part")
                part.writeText(all.takeLast(KEEP / 2).joinToString("\n", postfix = "\n"))
                part.renameTo(f)
            } else if (all.isNotEmpty()) f.appendText("\n")     // a line cut short stays on its own
        }
        file = f
    }

    /** From DJI's own thread, at each thing heard from the drone. */
    fun heard(t: Telemetry, simulating: Boolean) {
        val now = System.currentTimeMillis()
        if (simulating || now - lastMs < EACH_MS) return
        val fix = Fix.of(t, now) ?: return
        lastMs = now
        writer.execute {
            runCatching { file?.let { f -> FileOutputStream(f, true).use { it.write((fix.line() + "\n").toByteArray()); it.fd.sync() } } }
        }
    }

    /** All that's kept, oldest first. */
    fun all(): List<Fix> = runCatching { file?.takeIf { it.isFile }?.readLines()?.mapNotNull { Fix.parse(it) } }.getOrNull() ?: emptyList()
}
