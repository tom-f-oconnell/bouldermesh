package sh.boulderme.app

import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.runInterruptible
import sh.boulderme.core.HoldReview
import sh.boulderme.core.Retry
import java.io.File
import java.io.IOException

/**
 * Sends captures to the server: a project of its own for each, its photos one at a time, then its record, then asks for
 * it to be meshed. The owner's capture of the scenery alone (Store.Upload.splat) has no photos and isn't meshed: its
 * frames' coming all in is what has it fitted. What's been sent is written down as it goes (Store.Upload), so that one cut off (no signal, the app
 * closed) carries on from there when asked again, or by itself when the app is next opened (carryOn()). Each thing sent that's cut off is sent again, a few minutes at most
 * (Retry), before the whole stops.
 */
object Uploader {
    /** What one that's waiting says: captures are sent only over Wi-Fi (Store.uploadWifiOnly), and it isn't on one. */
    const val WAITING = "Waiting for Wi-Fi: captures are sent only over Wi-Fi (Settings)"

    /** What each capture being sent is doing, in words, by its id. */
    val state = MutableStateFlow<Map<String, String>>(emptyMap())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    /** The ids of those being sent. */
    val sending = MutableStateFlow<Set<String>>(emptySet())

    fun busy(id: String) = id in sending.value

    private fun say(id: String, text: String) = state.update { it + (id to text) }

    /**
     * Those cut off by the app being ended part way (begun, not finished, and not stopped for a reason of their own),
     * carried on when it's opened again.
     */
    fun carryOn(context: Context, store: Store, api: Api) {
        if (store.token.isEmpty() || !store.online()) return
        for (id in store.captureIds()) {
            val u = store.upload(id) ?: continue
            if (u.project != null && !u.done && u.note.isEmpty()) start(context, store, api, id)
        }
    }

    /** Sends it, kept going with the app out of sight by UploadService. */
    fun start(context: Context, store: Store, api: Api, id: String) {
        var added = false
        sending.update { if (id in it) it else { added = true; it + id } }
        if (!added) return
        UploadService.keep(context.applicationContext)
        scope.launch {
            // before each thing sent: if it's to go only over Wi-Fi, until there's one, then on with what it was doing
            suspend fun wifi() {
                val was = state.value[id]
                if (!store.uploadWifiOnly || store.onWifi()) return
                say(id, WAITING)
                while (true) {
                    val seen = store.changes
                    if (!store.uploadWifiOnly || store.onWifi()) break
                    runInterruptible { store.awaitChange(seen) }
                }
                was?.let { say(id, it) }
            }
            // one thing sent, once there may be (wifi()), and again while it's cut off
            suspend fun <T> send(what: () -> T): T {
                var k = 0
                while (true) {
                    wifi()
                    try { return what() } catch (e: IOException) { if (!Api.cutOff(e) || ++k >= Retry.TRIES) throw e
                        val was = state.value[id]
                        val wait = Retry.wait(k)
                        say(id, Retry.said(e.message ?: e.javaClass.simpleName, k, wait))
                        delay(wait * 1000L)
                        was?.let { say(id, it) }
                    }
                }
            }
            var u = store.upload(id)?.let { if (it.note.isEmpty()) it else it.copy(note = "").also { c -> store.saveUpload(id, c) } }
            try {
                if (u == null) throw IOException("this capture's record is missing")
                val dir = store.captureDir(id)
                val photos = (File(dir, "photos").listFiles() ?: emptyArray()).filter { it.name.endsWith(".jpg") }.sortedBy { it.name }
                if (photos.size < 3 && !u.splat) throw IOException("a mesh needs at least 3 photos")
                if (store.token.isEmpty()) throw IOException("this phone isn't signed in (Settings)")
                if (!u.recordSent && HoldReview.parse(File(dir, "capture.json").readText())?.let { HoldReview.unchecked(it).isNotEmpty() } == true)
                    throw IOException("check the holds the app found first (Check its holds)")
                var project = u.project
                if (project == null) {
                    say(id, "Starting…")
                    api.acceptTerms()
                    project = send { api.createProject(u!!.name, u!!.splat) }
                    u = u.copy(project = project); store.saveUpload(id, u)
                }
                for ((i, f) in photos.withIndex()) {
                    if (f.name in u!!.sent) continue
                    say(id, "Sending photo ${i + 1} of ${photos.size}")
                    send { api.uploadPhoto(project, f) }
                    u = u.copy(sent = u.sent + f.name); store.saveUpload(id, u)
                }
                if (!u!!.recordSent) {
                    say(id, "Sending its record")
                    send { api.sendRecord(project, File(dir, "capture.json").readText()) }
                    u = u.copy(recordSent = true); store.saveUpload(id, u)
                }
                val points = File(dir, "points.bin")
                if (!u.pointsSent && points.exists()) {
                    say(id, "Sending what its tracking found")
                    send { api.sendPoints(project, points) }
                    u = u.copy(pointsSent = true); store.saveUpload(id, u)
                }
                // how it went on the phone, and any crash since: for working out what happened; neither holds the rest up
                val log = File(dir, "capture-log.jsonl")
                if (!u.logSent && log.exists()) {
                    say(id, "Sending how it went")
                    runCatching { send { api.sendLog(project, "log", log) } }.onSuccess {
                        u = u!!.copy(logSent = true); store.saveUpload(id, u!!)
                    }
                }
                for (crash in store.crashes.listFiles().orEmpty().sortedBy { it.name }) runCatching { api.sendLog(project, "crash", crash); crash.delete() }
                if (!u!!.splat) {      // the scenery alone is never meshed
                    say(id, "Asking for it to be meshed")
                    try { send { api.reconstruct(project) } } catch (e: IOException) { if ("already running" !in (e.message ?: "")) throw e }      // asked before, and cut off
                    u = u!!.copy(meshAsked = true); store.saveUpload(id, u!!)
                }
                // then the scenery round the rock, last, as it's the most to send and only a backdrop
                val frames = (File(dir, "scenery").listFiles() ?: emptyArray()).filter { it.name.endsWith(".jpg") }.sortedBy { it.name }
                for ((i, f) in frames.withIndex()) {
                    if (f.name in u!!.scenerySent) continue
                    say(id, "Sending the scenery: ${i + 1} of ${frames.size}")
                    send { api.uploadScenery(project, f) }
                    u = u.copy(scenerySent = u.scenerySent + f.name); store.saveUpload(id, u)
                }
                if (frames.isNotEmpty() && !u!!.sceneryDone) { send { api.sceneryDone(project) }; u = u.copy(sceneryDone = true); store.saveUpload(id, u) }
                u = u!!.copy(done = true, note = ""); store.saveUpload(id, u)
                say(id, if (u!!.splat) "Sent: the server is fitting its splat" else "Sent: the server is meshing it")
            } catch (e: Exception) {
                val why = e.message ?: e.javaClass.simpleName
                u?.let { store.saveUpload(id, it.copy(note = why)) }
                say(id, "Stopped: $why")
            } finally {
                sending.update { it - id }
            }
        }
    }
}
