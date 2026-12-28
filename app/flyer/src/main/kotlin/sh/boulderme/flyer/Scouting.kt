package sh.boulderme.flyer

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.io.File
import java.io.FileWriter
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import sh.boulderme.core.fly.Scout
import sh.boulderme.core.fly.ScoutFailed
import sh.boulderme.core.fly.ScoutFrame
import sh.boulderme.core.fly.ScoutKeep
import sh.boulderme.core.fly.ScoutShape
import sh.boulderme.core.fly.Share
import sh.boulderme.core.fly.Telemetry

/**
 * Scouting flights, flown by hand along a wall that has no mesh: the live video's pictures and the drone's words are kept
 * in a folder as it's flown (so nothing's lost if the app dies), and once it has landed its shape is made of them
 * (core/fly's Scout.kt) and put where the planner finds the meshes kept on this phone (rocks.py).
 *
 * A recording is scouting/<id>/: name, telemetry (ScoutKeep.line()), and <when>.jpg for each picture. It's deleted once its shape is made.
 */
class Scouting(context: Context) {
    private val root = File(context.filesDir, "scouting")
    private val rocks = File(context.filesDir, "rocks")         // the planner's, beside its flights

    /** One being recorded. Its functions are called from one thread at a time. */
    inner class Recording(name: String) {
        val id: String = java.util.UUID.randomUUID().toString().replace("-", "").take(12)
        private val folder = File(root, id).apply { mkdirs(); File(this, "name").writeText(name) }
        private val words = FileWriter(File(folder, "telemetry"))
        private var last = 0L
        @Volatile var pictures = 0; private set
        val from = System.currentTimeMillis()

        @Synchronized fun heard(t: Telemetry) {
            if (t.atMs <= last) return
            last = t.atMs
            words.write(ScoutKeep.line(t) + "\n"); words.flush()
        }

        fun saw(atMs: Long, picture: Bitmap) {
            File(folder, "$atMs.jpg").outputStream().use { picture.compress(Bitmap.CompressFormat.JPEG, 88, it) }
            pictures++
        }

        @Synchronized fun end() = words.close()
    }

    /** Recordings whose shape isn't made yet, the last first: id and name. */
    fun waiting(): List<Pair<String, String>> = (root.listFiles() ?: emptyArray()).filter { File(it, "name").isFile }
        .sortedByDescending { it.lastModified() }.map { it.name to File(it, "name").readText() }

    fun delete(id: String) { File(root, id).deleteRecursively() }

    /**
     * Makes a recording's shape: a minute or a few, on a thread of the caller's. said: told how far it is, 0..1.
     *
     * @throws ScoutFailed no shape could be made of it, and why. The recording is kept.
     */
    fun make(id: String, said: (Double) -> Unit) {
        val folder = File(root, id)
        val words = ScoutKeep.lines(File(folder, "telemetry").readText())
        val times = (folder.list() ?: emptyArray()).mapNotNull { it.removeSuffix(".jpg").toLongOrNull() }.sorted().toLongArray()
        val name = File(folder, "name").readText()
        fun file(i: Int) = File(folder, "${times[i]}.jpg")
        fun read(i: Int): ScoutFrame {
            val whole = BitmapFactory.decodeFile(file(i).path) ?: throw ScoutFailed("A picture of the flight can't be read.")
            val small = Bitmap.createScaledBitmap(whole, Scout.SIDE, Scout.SIDE * whole.height / whole.width, true)
            if (small !== whole) whole.recycle()
            val w = small.width; val h = small.height
            return ScoutFrame(times[i], Wiring.grey(small), w, h)
        }
        // most of the phone's processors, not all: the screen stays usable
        val threads = Executors.newFixedThreadPool((Runtime.getRuntime().availableProcessors() - 2).coerceIn(2, 6))
        try {
            val share: Share = { n, job ->
                try { threads.invokeAll((0 until n).map { i -> Callable { job(i) } }).forEach { it.get() } }
                catch (e: java.util.concurrent.ExecutionException) { throw e.cause ?: e }
            }
            val path = Scout.path(times, words, HFOV, share, { said(it * 0.6) }, ::read)
            val shape = ScoutShape.make(path, share, { said(0.6 + it * 0.4) }, ::read)
            // here until it's whole, then the planner's at once
            val made = File(folder, "made").apply { deleteRecursively(); mkdirs() }
            File(made, "mesh.glb").writeBytes(shape.glb)
            File(made, "empty").writeBytes(shape.empty)
            shape.images.forEachIndexed { n, camera -> file(path.frames[camera]).copyTo(File(made, "image$n")) }
            val bytes = made.listFiles()!!.sumOf { it.length() }
            File(made, "rock.json").writeText(ScoutKeep.rock(id, name, System.currentTimeMillis() / 1000.0, bytes, shape, path.lens, ScoutKeep.origin(path, times, words)))
            rocks.mkdirs(); File(rocks, id).deleteRecursively()
            check(made.renameTo(File(rocks, id))) { "the shape couldn't be kept" }
            delete(id)
        } finally { threads.shutdownNow() }
    }

    companion object {
        /** Pictures are kept this often, this wide, and for this long at the most. */
        const val EVERY_MS = 380L
        const val WIDE = 1280
        const val HIGH = 720
        const val MOST_MS = 300_000L
        /** About what the Mini 2's live video takes in across, degrees: the shape's making finds it out better. */
        private const val HFOV = 71.6
    }
}
