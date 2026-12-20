package sh.boulderme.ios

import sh.boulderme.core.HoldReview
import sh.boulderme.core.Retry
import sh.boulderme.core.UploadState
import platform.UIKit.UIApplication
import platform.UIKit.UIBackgroundTaskInvalid
import platform.darwin.dispatch_async
import platform.darwin.dispatch_get_main_queue

/**
 * Sends captures to the server: a project of its own for each, its photos, then its record, then asks for it to be
 * meshed, then its scenery. Photos and scenery frames are handed to iOS to send (Sending), so that they go on with the
 * app out of sight or ended by iOS, which wakes it to carry on with the rest. What's been sent is written down as it
 * goes, so that one cut off carries on from there when asked again, or by itself as the app next starts (carryOn()).
 * All on the main thread, a step at a time as the server answers. Each thing sent that's cut off is sent again, a few
 * minutes at most (Retry), before the whole stops.
 */
class Uploader(private val store: IosStore, private val api: IosApi) {
    companion object {
        /** What one that's waiting says: captures are sent only over Wi-Fi (IosStore.uploadWifiOnly), and it isn't on one. */
        const val WAITING = "Waiting for Wi-Fi: captures are sent only over Wi-Fi (Settings)"
    }

    /** What each capture being sent is doing, in words, by its id. */
    val state = HashMap<String, String>()
    private val running = HashSet<String>()
    private val tries = HashMap<String, Int>()     // that failed in a row, of the thing each is sending
    private val fileTries = HashMap<String, Int>()     // that failed in a row, of each photo or frame handed to iOS (Sending)
    var onChange: (() -> Unit)? = null

    init { Sending.onSent = { sent(it) }; Sending.ready {} }        // hears of those handed over before the app last started

    fun busy(id: String) = id in running

    /**
     * The time iOS gives an app that leaves the screen with something to finish (about half a minute), asked for while
     * any is being sent: for what the app sends itself (its record, asking for a mesh), and for handing photos over.
     * Past that iOS suspends the app, which goes on with those when it's back or woken (sent()).
     */
    private var spare = UIBackgroundTaskInvalid

    private fun began(id: String): Boolean {
        if (!running.add(id)) return false
        keepSpare()
        return true
    }

    /** Asked for again at each step once it's run out, so that it's there each time the app leaves the screen. */
    private fun keepSpare() {
        if (spare == UIBackgroundTaskInvalid && running.isNotEmpty())
            spare = UIApplication.sharedApplication.beginBackgroundTaskWithName("upload") { spareEnds() }
    }

    private fun ended(id: String) {
        running.remove(id); tries.remove(id); fileTries.keys.removeAll { it.startsWith("$id\t") }
        if (running.isEmpty()) spareEnds()
    }

    private fun spareEnds() {
        if (spare == UIBackgroundTaskInvalid) return
        UIApplication.sharedApplication.endBackgroundTask(spare)
        spare = UIBackgroundTaskInvalid
    }

    /**
     * Those cut off by the app being ended part way (begun, not finished, and not stopped for a reason of their own),
     * carried on as it starts, once whether it's online is known.
     */
    fun carryOn() = Net.known {
        if (store.token.isEmpty() || !Net.online) return@known
        for (id in store.captureIds()) {
            val u = store.upload(id) ?: continue
            if (u.project != null && !u.done && u.note.isEmpty()) start(id)
        }
    }

    private fun say(id: String, text: String) { state[id] = text; onChange?.invoke() }

    private fun stop(id: String, why: String) {
        Sending.cancel(id)
        store.upload(id)?.let { store.saveUpload(id, it.copy(note = why)) }
        ended(id)
        say(id, "Stopped: $why")
    }

    /** What was being sent failed (`why`): tried again after a wait if it was cut off (`again`), else stopped. */
    private fun failed(id: String, why: String, again: () -> Unit) {
        val k = (tries[id] ?: 0) + 1
        if (!Retry.transient(api.lastStatus) || k >= Retry.TRIES) return stop(id, why)
        tries[id] = k
        val was = state[id]
        val wait = Retry.wait(k)
        say(id, Retry.said(why, k, wait))
        later(wait) { was?.let { say(id, it) }; again() }
    }

    fun start(id: String) {
        if (!began(id)) return
        val u = store.upload(id)?.let { if (it.note.isEmpty()) it else it.copy(note = "").also { c -> store.saveUpload(id, c) } }
        if (u == null) return stop(id, "this capture's record is missing")
        if (store.photos(id).size < 3 && !u.splat) return stop(id, "a mesh needs at least 3 photos")
        if (store.token.isEmpty()) return stop(id, "this phone isn't signed in (Settings)")
        if (!u.recordSent && HoldReview.parse(Files.readText("${store.captureDir(id)}/capture.json"))?.let { HoldReview.unchecked(it).isNotEmpty() } == true)
            return stop(id, "check the holds the app found first (Check its holds)")
        if (u.project != null) return next(id)
        say(id, "Starting…")
        wifi(id) { api.acceptTerms { create(id, u) } }
    }

    private fun create(id: String, u: UploadState) {
        api.createProject(u.name, u.splat) { project, why ->
            if (project == null) failed(id, why ?: "no project") { wifi(id) { create(id, u) } }
            else { store.saveUpload(id, u.copy(project = project)); next(id) }
        }
    }

    /** Before each thing sent: if it's to go only over Wi-Fi, waits for one, then on with what it was doing. */
    private fun wifi(id: String, then: () -> Unit) {
        val was = state[id]
        var waited = false
        Net.await({ store.uploadWifiOnly }, { waited = true; say(id, WAITING) }) { if (waited) was?.let { say(id, it) }; then() }
    }

    /** The next thing still to send, then this again once it's gone. */
    private fun next(id: String) { tries.remove(id); keepSpare(); step(id) }

    /** What's being sent again, after it was cut off. */
    private fun again(id: String) = step(id)

    /**
     * Photos and scenery frames are handed to iOS to send (Sending), which waits for Wi-Fi itself where it's to; the
     * rest, sent by the app, waits for it here (wifi()).
     */
    private fun step(id: String) {
        if (id !in running) return
        val u = store.upload(id)
        if (u?.project == null) return stop(id, "this capture's record is missing")
        val photos = store.photos(id)
        if (photos.any { it !in u.sent }) return hand(id, "photos", photos)
        // the scenery round the rock, once it's asked to be meshed, as it's the most to send and only a backdrop
        val frames = store.scenery(id)
        if ((u.meshAsked || u.splat) && frames.any { it !in u.scenerySent }) return hand(id, "scenery", frames)     // the scenery alone is never meshed
        wifi(id) { rest(id) }
    }

    /** Hands iOS those of a capture's photos or scenery frames (`kind`) not yet sent nor handed over, a file at a time. */
    private fun hand(id: String, kind: String, all: List<String>) = Sending.ready {
        val u = store.upload(id)
        val project = u?.project
        if (id !in running) return@ready
        if (u == null || project == null) return@ready stop(id, "this capture's record is missing")
        val sent = if (kind == "photos") u.sent else u.scenerySent
        val flying = Sending.flying(id, kind)
        val left = all.filter { it !in sent && it !in flying }
        if (all.all { it in sent }) return@ready next(id)
        progress(id, kind)
        val dir = store.captureDir(id)
        fun one(k: Int) {
            if (k >= left.size || id !in running) return
            val name = left[k]
            val form = api.form("/api/projects/$project/$kind", "$dir/$kind/$name", name) ?: return stop(id, "$name can't be read")
            Sending.send(id, kind, name, form, cellular = !store.uploadWifiOnly)?.let { return stop(id, it) }
            dispatch_async(dispatch_get_main_queue()) { one(k + 1) }     // the screen kept answering between them
        }
        one(0)
    }

    private fun progress(id: String, kind: String) {
        val u = store.upload(id) ?: return
        val (sent, all) = if (kind == "photos") u.sent.size to store.photos(id).size else u.scenerySent.size to store.scenery(id).size
        say(id, if (store.uploadWifiOnly && !Net.onWifi) WAITING
                else if (kind == "photos") "Sending photos: $sent of $all sent" else "Sending the scenery: $sent of $all sent")
    }

    /** One that was handed to iOS has gone, or failed: written down, and on to the rest once all have gone. */
    private fun sent(s: Sending.Sent) {
        if (s.cancelled) return
        val u = store.upload(s.id) ?: return
        if (u.done) return
        began(s.id)     // the app woken by iOS to hear of it, or started since: on with the rest
        val why = s.error ?: when {
            s.code !in 200..299 -> api.refusal(s.code, s.answer)
            s.answer.isNotEmpty() && s.name !in s.answer.decodeToString() -> "the server didn't keep ${s.name}"
            else -> null
        }
        val key = "${s.id}\t${s.kind}\t${s.name}"
        if (why == null) {
            fileTries.remove(key)
            store.saveUpload(s.id, if (s.kind == "photos") u.copy(sent = (u.sent + s.name).distinct()) else u.copy(scenerySent = (u.scenerySent + s.name).distinct()))
            if (Sending.flying(s.id, s.kind).isEmpty()) next(s.id) else progress(s.id, s.kind)
            return
        }
        // each counted on its own: a server's restart fails all those on their way at once
        val k = (fileTries[key] ?: 0) + 1
        if (!Retry.transient(s.code) || k >= Retry.TRIES) return stop(s.id, why)
        fileTries[key] = k
        val wait = Retry.wait(k)
        say(s.id, Retry.said(why, k, wait))
        later(wait) { step(s.id) }
    }

    /** Settings' "only over Wi-Fi" changed: what's been handed to iOS is handed over again, to go as it now says. */
    fun wifiChanged() {
        for (id in running.toList()) Sending.cancel(id) { step(id) }
    }

    private fun rest(id: String) {
        if (id !in running) return
        val u = store.upload(id)
        val project = u?.project
        if (u == null || project == null) return stop(id, "this capture's record is missing")
        val dir = store.captureDir(id)
        when {
            !u.recordSent -> {
                say(id, "Sending its record")
                val record = Files.readText("$dir/capture.json")
                if (record == null) stop(id, "this capture's record is missing")
                else api.sendRecord(project, record) { why -> if (why != null) failed(id, why) { again(id) } else { store.saveUpload(id, u.copy(recordSent = true)); next(id) } }
            }
            !u.pointsSent && Files.exists("$dir/points.bin") -> {
                say(id, "Sending what its tracking found")
                api.sendPoints(project, "$dir/points.bin") { why -> if (why != null) failed(id, why) { again(id) } else { store.saveUpload(id, u.copy(pointsSent = true)); next(id) } }
            }
            // how it went on the phone, and any crash since: for working out what happened; neither holds the rest up
            !u.logSent && Files.exists("$dir/capture-log.jsonl") -> {
                say(id, "Sending how it went")
                api.sendLog(project, "log", "$dir/capture-log.jsonl") { _ -> store.saveUpload(id, u.copy(logSent = true)); next(id) }
            }
            Files.list(Crashes.dir).isNotEmpty() -> {
                val crash = Files.list(Crashes.dir).first()
                api.sendLog(project, "crash", "${Crashes.dir}/$crash") { _ -> Files.delete("${Crashes.dir}/$crash"); next(id) }
            }
            !u.meshAsked && !u.splat -> {
                say(id, "Asking for it to be meshed")
                api.reconstruct(project) { why ->
                    if (why != null && "already running" !in why) failed(id, why) { again(id) } else { store.saveUpload(id, u.copy(meshAsked = true)); next(id) }
                }
            }
            store.scenery(id).isNotEmpty() && !u.sceneryDone -> api.sceneryDone(project) { why ->
                if (why != null) failed(id, why) { again(id) } else { store.saveUpload(id, u.copy(sceneryDone = true)); next(id) }
            }
            else -> {
                store.saveUpload(id, u.copy(done = true, note = ""))
                ended(id)
                say(id, if (u.splat) "Sent: the server is fitting its splat" else "Sent: the server is meshing it")
            }
        }
    }
}
