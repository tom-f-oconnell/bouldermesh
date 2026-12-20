package sh.boulderme.ios

import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import platform.Foundation.NSData
import platform.Foundation.NSHTTPURLResponse
import platform.Foundation.NSMutableData
import platform.Foundation.NSMutableURLRequest
import platform.Foundation.NSURL
import platform.Foundation.NSURLSession
import platform.Foundation.appendData
import platform.Foundation.dataTaskWithRequest
import platform.Foundation.dataWithContentsOfFile
import platform.Foundation.setHTTPBody
import platform.Foundation.setHTTPMethod
import platform.Foundation.setValue
import platform.darwin.DISPATCH_TIME_NOW
import platform.darwin.dispatch_after
import platform.darwin.dispatch_async
import platform.darwin.dispatch_get_main_queue
import platform.darwin.dispatch_time
import sh.boulderme.core.Retry
import sh.boulderme.core.AccountProjects
import sh.boulderme.core.MeshRow
import sh.boulderme.core.SentCapture
import sh.boulderme.core.UploadStatus

/**
 * The server, as the app talks to it. Nothing here blocks: each call answers later, on the main thread, with what it
 * got or else why not, in words.
 */
class IosApi(private val store: IosStore) {
    private val json = IosStore.json

    /**
     * The status of the last answer to come (0: none came, the connection's failure), set just before its `done` is
     * called: for the Uploader to tell, in its `done`, whether a failure is worth trying again (Retry.transient()).
     */
    var lastStatus = 0
        private set

    private fun call(path: String, method: String = "GET", body: NSData? = null, type: String? = null, done: (ByteArray?, String?) -> Unit) =
        fetch(path, method, body, type) { bytes, why, _ -> done(bytes, why) }

    /** As call(), also answering the HTTP status (0: none came); `got` is told how many bytes have come, a few times a second. */
    private fun fetch(path: String, method: String = "GET", body: NSData? = null, type: String? = null, timeout: Double = 120.0,
                      got: ((Long) -> Unit)? = null, done: (ByteArray?, String?, Int) -> Unit) {
        val req = request(path, method, type)
        if (req == null) { lastStatus = -1; done(null, "the server's address isn't one", 0); return }
        req.setTimeoutInterval(timeout)
        if (body != null) req.setHTTPBody(body)
        var watch: platform.Foundation.NSTimer? = null
        val task = NSURLSession.sharedSession.dataTaskWithRequest(req) { data, response, error ->
            val code = (response as? NSHTTPURLResponse)?.statusCode?.toInt() ?: 0
            val bytes = data?.toBytes() ?: ByteArray(0)
            val why = when {
                error != null -> error.localizedDescription
                code !in 200..299 -> refusal(code, bytes)
                else -> null
            }
            dispatch_async(dispatch_get_main_queue()) { watch?.invalidate(); lastStatus = if (error != null) 0 else code; if (why == null) done(bytes, null, code) else done(null, why, code) }
        }
        if (got != null) watch = platform.Foundation.NSTimer.scheduledTimerWithTimeInterval(0.25, repeats = true) { _ -> got(task.countOfBytesReceived) }
        task.resume()
    }

    /** A request to the server's `path`, as the app makes them (its name, the token); null if the server's address isn't one. */
    fun request(path: String, method: String = "GET", type: String? = null): NSMutableURLRequest? {
        val url = NSURL.URLWithString(store.server + path) ?: return null
        val req = NSMutableURLRequest.requestWithURL(url)
        req.setHTTPMethod(method)
        req.setValue("BoulderMeshApp/${IosStore.VERSION} (iOS)", forHTTPHeaderField = "User-Agent")
        if (store.token.isNotEmpty()) req.setValue("Bearer ${store.token}", forHTTPHeaderField = "Authorization")
        if (type != null) req.setValue(type, forHTTPHeaderField = "Content-Type")
        return req
    }

    /** Why the server refused (an answer other than 2xx): its own words, else its status. */
    fun refusal(code: Int, bytes: ByteArray): String =
        runCatching { json.parseToJsonElement(bytes.decodeToString()).jsonObject["error"]?.jsonPrimitive?.content }.getOrNull() ?: "the server answered $code"

    /** As fetch(), for what's only got (the same however often it's asked): again while it's cut off (Retry), waiting between. */
    private fun fetchAgain(path: String, timeout: Double = 120.0, got: ((Long) -> Unit)? = null, k: Int = 0, done: (ByteArray?, String?, Int) -> Unit) {
        fetch(path, timeout = timeout, got = got) { bytes, why, code ->
            if (bytes == null && Retry.transient(code) && k + 1 < Retry.TRIES) later(Retry.wait(k + 1)) { fetchAgain(path, timeout, got, k + 1, done) }
            else done(bytes, why, code)
        }
    }

    private fun post(path: String, body: String, done: (JsonObject?, String?) -> Unit) =
        call(path, "POST", body.encodeToByteArray().toData(), "application/json") { bytes, why ->
            val obj = bytes?.let { runCatching { json.parseToJsonElement(it.decodeToString()).jsonObject }.getOrNull() }
            if (obj != null) done(obj, null) else done(null, why ?: "the server's answer couldn't be read")
        }

    private fun quoted(s: String) = JsonPrimitive(s).toString()

    /** A request for a set of beta (BetaSync): its status (0: none came) and body, or why not. */
    fun beta(method: String, path: String, body: String?, done: (Int, String?, String?) -> Unit) =
        fetch(path, method, body?.encodeToByteArray()?.toData(), body?.let { "application/json" }, 60.0) { bytes, why, code -> done(code, bytes?.decodeToString(), why) }

    /**
     * Frames placed against a mesh on the server (ServerLocate's request): its answer's text, or null with why, within
     * `seconds`.
     */
    fun locate(mesh: String, body: String, seconds: Double, done: (String?, String?) -> Unit) =
        fetch("/api/capture/locate/$mesh", "POST", body.encodeToByteArray().toData(), "application/json", seconds) { bytes, why, _ ->
            done(bytes?.decodeToString(), why)
        }

    /**
     * The gym a place is in, with its hold library as the server sends it (HoldLibrary.parse() reads it): neither, if
     * the server knows of no gym there; `failed` if it couldn't be asked (no signal).
     */
    fun gymLibrary(lat: Double, lng: Double, done: (near: sh.boulderme.core.NearGym?, pack: String?, failed: Boolean) -> Unit) =
        fetch("/api/gyms/near?lat=$lat&lng=$lng", timeout = 20.0) { bytes, _, _ ->
            val near = bytes?.let { sh.boulderme.core.HoldLibrary.near(it.decodeToString()) }
            val path = near?.library
            if (bytes == null) done(null, null, true)
            else if (near == null || path == null) done(null, null, false)
            else fetch(path, timeout = 30.0) { pack, _, _ -> if (pack == null) done(null, null, true) else done(near, pack.decodeToString(), false) }
        }

    /** The current meshes made from photos, which a capture can add to. */
    fun meshes(done: (List<MeshRow>?, String?) -> Unit) = call("/api/capture/meshes") { bytes, why ->
        val rows = bytes?.let { runCatching { json.decodeFromString(ListSerializer(MeshRow.serializer()), it.decodeToString()) }.getOrNull() }
        if (rows != null) done(rows, null) else done(null, why ?: "the list couldn't be read")
    }

    /** Every file the site's viewer fetches to show a mesh, to keep for showing it with no signal (IosOffline). */
    fun offline(mesh: String, done: (sh.boulderme.core.OfflineBundle?, String?) -> Unit) = fetchAgain("/api/capture/offline/$mesh") { bytes, why, _ ->
        val b = bytes?.let { runCatching { json.decodeFromString(sh.boulderme.core.OfflineBundle.serializer(), it.decodeToString()) }.getOrNull() }
        if (b != null) done(b, null) else done(null, why ?: "the server's answer couldn't be read")
    }

    /** A mesh's locate pack (PhoneLocate), by its plan's locate_url; null if it names none or the pack isn't made yet. */
    fun locatePack(plan: sh.boulderme.core.Plan, done: (ByteArray?) -> Unit) {
        if (plan.locateUrl.isEmpty()) { done(null); return }
        fetch(plan.locateUrl, timeout = 30.0) { bytes, _, code -> done(if (code == 200) bytes else null) }
    }

    /** A mesh's plan and guide, as text and bytes, to keep. `got` is told the bytes come of the plan (false), then of the guide (true). */
    fun plan(mesh: String, got: ((guide: Boolean, n: Long) -> Unit)? = null, done: (String?, ByteArray?, String?) -> Unit) =
        fetchAgain("/api/capture/plan/$mesh", got = got?.let { g -> { n -> g(false, n) } }) { bytes, why, _ ->
        val text = bytes?.decodeToString()
        val url = text?.let { runCatching { json.parseToJsonElement(it).jsonObject["guide_url"]?.jsonPrimitive?.content }.getOrNull() }
        if (text == null || url == null) done(null, null, why ?: "the plan names no guide")
        else fetchAgain(url, got = got?.let { g -> { n -> g(true, n) } }) { guide, whyNot, _ -> if (guide != null) done(text, guide, null) else done(null, null, whyNot) }
    }

    /**
     * A token for this phone, from what was pasted: an invite link (an account is made, under `name`), a code from an
     * account's "Sign in another device", or the admin page's pairing code or link, which gives the site's own token.
     */
    fun pair(codeOrLink: String, name: String, done: (String?, String?) -> Unit) {
        fun token(obj: kotlinx.serialization.json.JsonObject?) = obj?.get("token")?.jsonPrimitive?.content
        val invite = Regex("invite=([\\w-]{16,})").find(codeOrLink)?.groupValues?.get(1)
        if (invite != null) {
            if (name.isBlank()) return done(null, "set the name your photos are credited to first: the account is made under it")
            return post("/api/account/join", "{\"invite\":${quoted(invite)},\"name\":${quoted(name)}}") { obj, why -> token(obj)?.let { done(it, null) } ?: done(null, why ?: "the server gave no token") }
        }
        val code = Regex("pair=([\\w-]{16,})").find(codeOrLink)?.groupValues?.get(1) ?: codeOrLink.trim()
        if ("pair=" in codeOrLink) return pairSite(code, done)
        post("/api/account/pair/take", "{\"code\":${quoted(code)},\"label\":\"iPhone\"}") { obj, _ -> token(obj)?.let { done(it, null) } ?: pairSite(code, done) }
    }

    /** Tells the server this phone's account accepts the terms, as it did on the phone: nothing, for the site's own token. */
    /**
     * Asks who this phone's token is for, and keeps whether its role draws the app in the top half only
     * (IosStore.topHalf), crediting photos to the account's name if they're credited to nobody yet; then done(that),
     * on the main thread. Without an answer, what was kept stays.
     */
    fun account(done: (Boolean) -> Unit) = call("/api/account") { bytes, _ ->
        val user = bytes?.let { runCatching { json.parseToJsonElement(it.decodeToString()).jsonObject["user"] }.getOrNull() }
        if (bytes != null) store.topHalf = (user as? JsonObject)?.get("role")?.jsonPrimitive?.content == sh.boulderme.core.HALF_ROLE
        // the owner's (an owner account, or the site's own token, which is no account's)
        if (bytes != null) store.owner = store.token.isNotEmpty() && (user !is JsonObject || user["role"]?.jsonPrimitive?.content == "owner")
        (user as? JsonObject)?.get("name")?.jsonPrimitive?.content?.takeIf { store.credit.isBlank() }?.let { store.credit = it }
        done(store.topHalf)
    }

    fun acceptTerms(done: () -> Unit) = post("/api/account/terms", "{\"version\":${sh.boulderme.core.TERMS_VERSION}}") { _, _ -> done() }

    private fun pairSite(code: String, done: (String?, String?) -> Unit) {
        post("/api/pair", "{\"code\":${quoted(code)}}") { obj, why -> val t = obj?.get("token")?.jsonPrimitive?.content; if (t != null) done(t, null) else done(null, why ?: "the server gave no token") }
    }

    /** splat: the owner's capture of the scenery alone, fitted as a splat and never meshed (refused for anyone else). */
    fun createProject(name: String, splat: Boolean = false, done: (String?, String?) -> Unit) =
        post("/api/projects", "{\"name\":${quoted(name)}${if (splat) ",\"splat\":true" else ""}}") { obj, why -> val id = obj?.get("id")?.jsonPrimitive?.content; if (id != null) done(id, null) else done(null, why ?: "the server made no project") }

    /** All the scenery's frames are there: the server fits the backdrop once its mesh is made. */
    fun sceneryDone(project: String, done: (String?) -> Unit) = post("/api/projects/$project/scenery/done", "{}") { obj, why -> done(if (obj != null) null else why ?: "it wasn't taken") }
    /** Which of the areas close by an upload is in (UploadArea.choices[k]), as its uploader says. */
    fun chooseArea(project: String, k: Int, done: (String?) -> Unit) = post("/api/projects/$project/area", "{\"k\": $k}") { obj, why -> done(if (obj != null) null else why) }

    /** Whether an upload's gym is a public one (UploadGym.ask), as its uploader says. */
    fun answerGym(project: String, public: Boolean, done: (String?) -> Unit) = post("/api/projects/$project/gym", "{\"public\": $public}") { obj, why -> done(if (obj != null) null else why) }

    /**
     * A request sending the JPEG at `path` (photos or scenery: `route`) as a form, as the server takes them, and the
     * form's body, for writing to a file of its own (Sending); null if it can't be read.
     */
    fun form(route: String, path: String, name: String): Pair<NSMutableURLRequest, NSData>? {
        val file = NSData.dataWithContentsOfFile(path) ?: return null
        val boundary = "----bouldermesh${name.hashCode().toUInt()}${file.length}"
        val req = request(route, "POST", "multipart/form-data; boundary=$boundary") ?: return null
        val body = NSMutableData()
        body.appendData("--$boundary\r\nContent-Disposition: form-data; name=\"photos\"; filename=\"$name\"\r\nContent-Type: image/jpeg\r\n\r\n".encodeToByteArray().toData())
        body.appendData(file)
        body.appendData("\r\n--$boundary--\r\n".encodeToByteArray().toData())
        return req to body
    }

    /** The points the phone's tracking found during the capture, as CaptureFlow.points() wrote them. Answers why it failed, or null. */
    /** How a capture went on the phone (its log), or a crash's report: kind "log" or "crash". */
    fun sendLog(project: String, kind: String, path: String, done: (String?) -> Unit) {
        val file = NSData.dataWithContentsOfFile(path)
        if (file == null) { lastStatus = -1; done("it can't be read") }
        else call("/api/projects/$project/capture/$kind", "POST", file, "text/plain; charset=utf-8") { bytes, why -> done(if (bytes != null) null else why ?: "it wasn't taken") }
    }

    fun sendPoints(project: String, path: String, done: (String?) -> Unit) {
        val file = NSData.dataWithContentsOfFile(path)
        if (file == null) { lastStatus = -1; done("its points can't be read") }
        else call("/api/projects/$project/capture/points", "POST", file, "application/octet-stream") { bytes, why -> done(if (bytes != null) null else why ?: "they weren't sent") }
    }

    fun sendRecord(project: String, record: String, done: (String?) -> Unit) = post("/api/projects/$project/capture", record) { obj, why -> done(if (obj != null) null else why) }
    fun reconstruct(project: String, done: (String?) -> Unit) = post("/api/projects/$project/reconstruct", "{}") { obj, why -> done(if (obj != null) null else why) }

    /**
     * The account's captures kept on the server, newest first; or null with no reason where this phone's token isn't an
     * account's (the site's own) or there's none; or null and why it couldn't ask.
     */
    fun accountProjects(done: (List<SentCapture>?, String?) -> Unit) {
        if (store.token.isEmpty()) return done(null, null)
        fetch("/api/account/projects") { bytes, why, code ->
            if (code == 401) return@fetch done(null, null)
            val got = bytes?.let { runCatching { json.decodeFromString(AccountProjects.serializer(), it.decodeToString()).projects }.getOrNull() }
            if (got != null) done(got, null) else done(null, why ?: "the answer couldn't be read")
        }
    }

    // ---- the account's profile and sharing (ProfileForm) -------------------------------------------------------------
    private fun <T> read(bytes: ByteArray?, why: String?, s: kotlinx.serialization.KSerializer<T>, done: (T?, String?) -> Unit) {
        val got = bytes?.let { runCatching { json.decodeFromString(s, it.decodeToString()) }.getOrNull() }
        if (got != null) done(got, null) else done(null, why ?: "the server's answer couldn't be read")
    }

    private fun <T> send(path: String, body: String, s: kotlinx.serialization.KSerializer<T>, done: (T?, String?) -> Unit) =
        call(path, "POST", body.encodeToByteArray().toData(), "application/json") { bytes, why -> read(bytes, why, s, done) }

    /** The account's own profile: null with no reason for the site's own token, which is no account's. */
    fun me(done: (sh.boulderme.core.Profile?, String?) -> Unit) = call("/api/account") { bytes, why ->
        read(bytes, why, sh.boulderme.core.AccountWrap.serializer()) { w, whyNot -> done(w?.user, whyNot) }
    }

    fun sharing(done: (sh.boulderme.core.Sharing?, String?) -> Unit) = call("/api/account/sharing") { bytes, why -> read(bytes, why, sh.boulderme.core.Sharing.serializer(), done) }

    /** Accounts by name; none for a search too short to send. */
    fun findUsers(text: String, done: (List<sh.boulderme.core.Profile>?, String?) -> Unit) {
        val path = sh.boulderme.core.Profiles.searchPath(text) ?: return done(emptyList(), null)
        call(path) { bytes, why -> read(bytes, why, sh.boulderme.core.FoundUsers.serializer()) { f, whyNot -> done(f?.users, whyNot) } }
    }

    fun setSizes(heightCm: Double?, wingspanCm: Double?, done: (sh.boulderme.core.Profile?, String?) -> Unit) =
        send("/api/account/profile", sh.boulderme.core.Profiles.profileBody(heightCm, wingspanCm), sh.boulderme.core.AccountWrap.serializer()) { w, why -> done(w?.user, why) }

    /** The account's picture, a JPEG as base64 (cut square on the server), or null to take it away. */
    fun setIcon(jpegBase64: String?, done: (sh.boulderme.core.Profile?, String?) -> Unit) =
        send("/api/account/icon", sh.boulderme.core.Profiles.iconBody(jpegBase64), sh.boulderme.core.AccountWrap.serializer()) { w, why -> done(w?.user, why) }

    fun share(user: String, on: Boolean, done: (sh.boulderme.core.Sharing?, String?) -> Unit) =
        send("/api/account/shares", sh.boulderme.core.Profiles.shareBody(user, on), sh.boulderme.core.Sharing.serializer(), done)

    fun untag(t: sh.boulderme.core.TaggedVideo, done: (sh.boulderme.core.Sharing?, String?) -> Unit) =
        send("/api/account/untag", sh.boulderme.core.Profiles.untagBody(t), sh.boulderme.core.Sharing.serializer(), done)

    /** An account's picture, as JPEG bytes; null for one with none, or that couldn't be got. */
    fun icon(p: sh.boulderme.core.Profile, done: (ByteArray?) -> Unit) {
        val path = sh.boulderme.core.Profiles.iconPath(p) ?: return done(null)
        fetch(path, timeout = 20.0) { bytes, _, _ -> done(bytes) }
    }

    /** Whether each of these meshes kept on the phone is as the server has it now, or was rebuilt or is gone. */
    fun fresh(meshes: Collection<String>, done: (Map<String, sh.boulderme.core.MeshFresh>?, String?) -> Unit) = call("/api/capture/fresh?ids=" + meshes.joinToString(",")) { bytes, why ->
        val got = bytes?.let { runCatching { json.decodeFromString(MapSerializer(String.serializer(), sh.boulderme.core.MeshFresh.serializer()), it.decodeToString()) }.getOrNull() }
        if (got != null) done(got, null) else done(null, why ?: "the answer couldn't be read")
    }

    /** How each of these uploads (project ids) stands on the server: whether it's meshed, and as what. */
    fun status(projects: Collection<String>, done: (Map<String, UploadStatus>?, String?) -> Unit) = call("/api/capture/status?ids=" + projects.joinToString(",")) { bytes, why ->
        val got = bytes?.let { runCatching { json.decodeFromString(MapSerializer(String.serializer(), UploadStatus.serializer()), it.decodeToString()) }.getOrNull() }
        if (got != null) done(got, null) else done(null, why ?: "the answer couldn't be read")
    }
}

/** Runs `then` on the main thread after `seconds`. */
fun later(seconds: Int, then: () -> Unit) = dispatch_after(dispatch_time(DISPATCH_TIME_NOW, seconds * 1_000_000_000L), dispatch_get_main_queue(), then)
