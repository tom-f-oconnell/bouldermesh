package sh.boulderme.app

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import sh.boulderme.core.HALF_ROLE
import sh.boulderme.core.MeshRow
import sh.boulderme.core.Retry
import sh.boulderme.core.UploadStatus
import sh.boulderme.core.AccountWrap
import sh.boulderme.core.FoundUsers
import sh.boulderme.core.Profile
import sh.boulderme.core.Profiles
import sh.boulderme.core.Sharing
import sh.boulderme.core.TaggedVideo
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** What the server answered, other than 2xx: `status`, and what it said of why. */
class ServerSaid(val status: Int, said: String) : IOException(said)

/** The server, as the app talks to it. Every call blocks: call from a background thread. Failures are IOExceptions, in words. */
class Api(internal val store: Store) {
    companion object {
        /** Whether a failure was the connection's, or the server's for a moment, and worth trying again (Retry). */
        fun cutOff(e: Throwable) = e is IOException && e !is java.io.FileNotFoundException && (e !is ServerSaid || Retry.transient(e.status))
    }

    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }

    private fun open(path: String, method: String = "GET"): HttpURLConnection {
        val c = URL(store.server + path).openConnection() as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = 15_000; c.readTimeout = 120_000
        c.setRequestProperty("User-Agent", "BoulderMeshApp/${BuildInfo.VERSION} (Android)")
        if (store.token.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer ${store.token}")
        return c
    }

    private fun read(c: HttpURLConnection, got: (Long) -> Unit = {}): ByteArray {
        val code = c.responseCode
        val body = (if (code in 200..299) c.inputStream else c.errorStream)?.use { it.readTelling(c.contentLength, got) } ?: ByteArray(0)
        if (code !in 200..299) {
            val said = runCatching { json.parseToJsonElement(body.decodeToString()).jsonObject["error"]?.jsonPrimitive?.content }.getOrNull()
            throw ServerSaid(code, said ?: "the server answered $code")
        }
        return body
    }

    private fun postJson(path: String, body: String): JsonObject {
        val c = open(path, "POST")
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/json")
        c.outputStream.use { it.write(body.toByteArray()) }
        return json.parseToJsonElement(read(c).decodeToString()).jsonObject
    }

    /** The current meshes made from photos, which a capture can add to. */
    fun meshes(): List<MeshRow> = json.decodeFromString<List<MeshRow>>(read(open("/api/capture/meshes")).decodeToString())

    /** How each of these uploads (project ids) stands on the server: whether it's meshed, and as what. */
    fun status(projects: Collection<String>): Map<String, UploadStatus> =
        json.decodeFromString(MapSerializer(String.serializer(), UploadStatus.serializer()), read(open("/api/capture/status?ids=" + projects.joinToString(","))).decodeToString())

    /** Whether each of these meshes kept on the phone is as the server has it now, or was rebuilt or is gone. */
    fun fresh(meshes: Collection<String>): Map<String, sh.boulderme.core.MeshFresh> =
        json.decodeFromString(MapSerializer(String.serializer(), sh.boulderme.core.MeshFresh.serializer()), read(open("/api/capture/fresh?ids=" + meshes.joinToString(","))).decodeToString())

    /**
     * The account's captures kept on the server, newest first; null where this phone's token isn't an account's (the
     * site's own) or there's none.
     */
    fun accountProjects(): List<sh.boulderme.core.SentCapture>? {
        if (store.token.isEmpty()) return null
        val c = open("/api/account/projects")
        if (c.responseCode == 401) { c.errorStream?.close(); return null }
        return json.decodeFromString(sh.boulderme.core.AccountProjects.serializer(), read(c).decodeToString()).projects
    }

    /**
     * The gym a place is in, if the server knows of one there, with its hold library as the server sends it
     * (HoldLibrary.parse() reads it); null if there's no gym there yet.
     */
    fun gymLibrary(lat: Double, lng: Double): Pair<sh.boulderme.core.NearGym, String>? {
        val near = sh.boulderme.core.HoldLibrary.near(read(open("/api/gyms/near?lat=$lat&lng=$lng").apply { connectTimeout = 8_000; readTimeout = 20_000 }).decodeToString()) ?: return null
        val path = near.library ?: return null
        return near to read(open(path).apply { connectTimeout = 8_000; readTimeout = 30_000 }).decodeToString()
    }

    /** Every file the site's viewer fetches to show a mesh, to keep for showing it with no signal (OfflineStore). */
    fun offline(mesh: String): sh.boulderme.core.OfflineBundle = json.decodeFromString(again { read(open("/api/capture/offline/$mesh")) }.decodeToString())

    /** `get` again while it's cut off (Retry), waiting between: for what's only got, the same however often it's asked. */
    private fun <T> again(get: () -> T): T {
        var k = 0
        while (true) {
            try { return get() } catch (e: IOException) { if (!cutOff(e) || ++k >= Retry.TRIES) throw e }
            Thread.sleep(Retry.wait(k) * 1000L)
        }
    }

    /**
     * Frames placed against a mesh on the server (ServerLocate's request), as its answer's text: within `seconds` all
     * told, or an IOException.
     */
    fun locate(mesh: String, body: String, seconds: Double): String {
        val c = open("/api/capture/locate/$mesh", "POST")
        c.connectTimeout = (seconds * 500).toInt(); c.readTimeout = (seconds * 1000).toInt()
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/json")
        val bytes = body.toByteArray()
        c.setFixedLengthStreamingMode(bytes.size)
        c.outputStream.use { it.write(bytes) }
        return read(c).decodeToString()
    }

    /** A mesh's locate pack (PhoneLocate), by its plan's locate_url; null if it names none or the pack isn't made yet. `got` is told the bytes come. */
    fun locatePack(plan: sh.boulderme.core.Plan, got: (Long) -> Unit = {}): ByteArray? {
        if (plan.locateUrl.isEmpty()) return null
        val c = open(plan.locateUrl)
        c.connectTimeout = 8_000; c.readTimeout = 30_000
        if (c.responseCode != 200) { c.errorStream?.close(); return null }
        return read(c, got)
    }

    /** A file kept on the phone for debugging (the owner's), to the server's debug/<kind>/<session>/<name>. */
    fun debugFile(kind: String, session: String, name: String, body: ByteArray) {
        val q = { s: String -> java.net.URLEncoder.encode(s, "UTF-8") }
        val c = open("/api/debug/files?kind=${q(kind)}&session=${q(session)}&name=${q(name)}", "POST")
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/octet-stream")
        c.setFixedLengthStreamingMode(body.size)
        c.outputStream.use { it.write(body) }
        read(c)
    }

    /** A mesh's plan and guide, as text and bytes, to keep. `got` is told the bytes come of the plan (false), then of the guide (true). */
    fun plan(mesh: String, got: (guide: Boolean, n: Long) -> Unit = { _, _ -> }): Pair<String, ByteArray> {
        val text = again { read(open("/api/capture/plan/$mesh")) { got(false, it) } }.decodeToString()
        val url = json.parseToJsonElement(text).jsonObject["guide_url"]?.jsonPrimitive?.content ?: throw IOException("the plan names no guide")
        return text to again { read(open(url)) { got(true, it) } }
    }

    /**
     * A token for this phone, from what was pasted: an invite link (an account is made, under `name`), a code from an
     * account's "Sign in another device", or the admin page's pairing code or link, which gives the site's own token.
     */
    fun pair(codeOrLink: String, name: String): String {
        fun q(s: String) = Json.encodeToString(kotlinx.serialization.serializer<String>(), s)
        Regex("invite=([\\w-]{16,})").find(codeOrLink)?.groupValues?.get(1)?.let { invite ->
            if (name.isBlank()) throw IOException("set the name your photos are credited to first: the account is made under it")
            return postJson("/api/account/join", "{\"invite\":${q(invite)},\"name\":${q(name)}}")["token"]?.jsonPrimitive?.content ?: throw IOException("the server gave no token")
        }
        // an account's "Sign in another device": its QR's link (#signin=), the site's link for this app (?code=), or the code typed
        Regex("(?:signin|[?&]code)=([\\w-]{6,})").find(codeOrLink)?.groupValues?.get(1)?.let { code ->
            return postJson("/api/account/pair/take", "{\"code\":${q(code)},\"label\":${q(android.os.Build.MODEL)}}")["token"]?.jsonPrimitive?.content
                ?: throw IOException("the server gave no token")
        }
        val code = Regex("pair=([\\w-]{16,})").find(codeOrLink)?.groupValues?.get(1) ?: codeOrLink.trim()
        if ("pair=" !in codeOrLink) runCatching {
            postJson("/api/account/pair/take", "{\"code\":${q(code)},\"label\":${q(android.os.Build.MODEL)}}")["token"]?.jsonPrimitive?.content
        }.getOrNull()?.let { return it }
        return postJson("/api/pair", "{\"code\":${Json.encodeToString(kotlinx.serialization.serializer<String>(), code)}}")["token"]?.jsonPrimitive?.content
            ?: throw IOException("the server gave no token")
    }

    /**
     * The name of the account this phone's token is for, or null for the site's own token (or none). Keeps whether
     * its role draws the app in the screen's top half only (Store.topHalf), as it goes.
     */
    fun accountName(): String? = runCatching {
        val user = json.parseToJsonElement(read(open("/api/account")).decodeToString()).jsonObject["user"]
        val u = (user as? JsonObject)
        store.topHalf = u?.get("role")?.jsonPrimitive?.content == HALF_ROLE
        // the owner's (an owner account, or the site's own token, which is no account's): Settings' debug tools
        store.owner = store.token.isNotEmpty() && (u == null || u["role"]?.jsonPrimitive?.content == "owner")
        u?.get("name")?.jsonPrimitive?.content
    }.getOrNull()?.takeIf { it.isNotBlank() }

    /**
     * Signs this phone in with a pairing code, and if photos aren't credited to anyone yet, credits them to the
     * account's name. Returns that name, or null for the site's own token.
     */
    fun signIn(codeOrLink: String): String? {
        store.token = pair(codeOrLink, store.credit)
        return accountName()?.also { if (store.credit.isBlank()) store.credit = it }
    }

    /** A code another device signs in to this phone's account with (the site's Edit…, Sign in with a code), once, for 10 minutes. */
    fun pairCode(): String = postJson("/api/account/pair", "{}")["code"]?.jsonPrimitive?.content ?: throw IOException("the server gave no code")

    /** Tells the server this phone's account accepts the terms, as it did on the phone: nothing, for the site's own token. */
    fun acceptTerms() { runCatching { postJson("/api/account/terms", "{\"version\":${sh.boulderme.core.TERMS_VERSION}}") } }

    /** splat: the owner's capture of the scenery alone, fitted as a splat and never meshed (refused for anyone else). */
    fun createProject(name: String, splat: Boolean = false): String =
        postJson("/api/projects", "{\"name\":${Json.encodeToString(kotlinx.serialization.serializer<String>(), name)}${if (splat) ",\"splat\":true" else ""}}")["id"]?.jsonPrimitive?.content
            ?: throw IOException("the server made no project")

    /** One photo, as a form upload. */
    fun uploadPhoto(project: String, file: File) = uploadTo("/api/projects/$project/photos", file)

    private fun uploadTo(path: String, file: File) {
        val boundary = "----bouldermesh${System.nanoTime()}"
        val c = open(path, "POST")
        c.doOutput = true
        c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
        val head = "--$boundary\r\nContent-Disposition: form-data; name=\"photos\"; filename=\"${file.name}\"\r\nContent-Type: image/jpeg\r\n\r\n".toByteArray()
        val tail = "\r\n--$boundary--\r\n".toByteArray()
        c.setFixedLengthStreamingMode(head.size + file.length() + tail.size)
        c.outputStream.use { out -> out.write(head); file.inputStream().use { it.copyTo(out) }; out.write(tail) }
        val saved = json.parseToJsonElement(read(c).decodeToString()).jsonObject["saved"]?.toString() ?: ""
        if (file.name !in saved) throw IOException("the server didn't keep ${file.name}")
    }

    fun sendRecord(project: String, record: String) { postJson("/api/projects/$project/capture", record) }

    /** The points the phone's tracking found during the capture, as CaptureFlow.points() wrote them. */
    /** How a capture went on the phone (its log), or a crash's report: kind "log" or "crash". */
    fun sendLog(project: String, kind: String, file: File) {
        val c = open("/api/projects/$project/capture/$kind", "POST")
        c.doOutput = true
        c.setRequestProperty("Content-Type", "text/plain; charset=utf-8")
        c.setFixedLengthStreamingMode(file.length())
        c.outputStream.use { out -> file.inputStream().use { it.copyTo(out) } }
        read(c)
    }

    /** A frame of the scenery round the rock (CaptureFlow's grab), kept apart from the photos it's meshed from. */
    fun uploadScenery(project: String, file: File) = uploadTo("/api/projects/$project/scenery", file)

    /** All the scenery's frames are there: the server fits the backdrop once its mesh is made. */
    fun sceneryDone(project: String) { postJson("/api/projects/$project/scenery/done", "{}") }
    /** Which of the areas close by an upload is in (UploadArea.choices[k]), as its uploader says. */
    fun chooseArea(project: String, k: Int) { postJson("/api/projects/$project/area", "{\"k\": $k}") }

    /** Whether an upload's gym is a public one (UploadGym.ask), as its uploader says. */
    fun answerGym(project: String, public: Boolean) { postJson("/api/projects/$project/gym", "{\"public\": $public}") }

    fun sendPoints(project: String, file: File) {
        val c = open("/api/projects/$project/capture/points", "POST")
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/octet-stream")
        c.setFixedLengthStreamingMode(file.length())
        c.outputStream.use { out -> file.inputStream().use { it.copyTo(out) } }
        read(c)
    }
    fun reconstruct(project: String) { postJson("/api/projects/$project/reconstruct", "{}") }

    // ---- the account's profile and sharing (ProfileScreen) -----------------------------------------------------------
    /** The account's own profile; null for the site's own token, which is no account's. */
    fun me(): Profile? = json.decodeFromString(AccountWrap.serializer(), read(open("/api/account")).decodeToString()).user

    fun sharing(): Sharing = json.decodeFromString(Sharing.serializer(), read(open("/api/account/sharing")).decodeToString())

    /** Accounts by name; none for a search too short to send. */
    fun findUsers(text: String): List<Profile> =
        Profiles.searchPath(text)?.let { json.decodeFromString(FoundUsers.serializer(), read(open(it)).decodeToString()).users } ?: emptyList()

    private fun user(obj: JsonObject): Profile = json.decodeFromJsonElement(Profile.serializer(), obj["user"] ?: throw IOException("the server's answer couldn't be read"))

    fun setSizes(heightCm: Double?, wingspanCm: Double?): Profile = user(postJson("/api/account/profile", Profiles.profileBody(heightCm, wingspanCm)))

    /** The account's picture, a JPEG as base64 (cut square on the server), or null to take it away. */
    fun setIcon(jpegBase64: String?): Profile = user(postJson("/api/account/icon", Profiles.iconBody(jpegBase64)))

    fun share(user: String, on: Boolean): Sharing = json.decodeFromJsonElement(Sharing.serializer(), postJson("/api/account/shares", Profiles.shareBody(user, on)))

    fun untag(t: TaggedVideo): Sharing = json.decodeFromJsonElement(Sharing.serializer(), postJson("/api/account/untag", Profiles.untagBody(t)))

    /** An account's picture, as JPEG bytes; null for one with none. */
    fun icon(p: Profile): ByteArray? = Profiles.iconPath(p)?.let { read(open(it).apply { connectTimeout = 8_000; readTimeout = 20_000 }) }
}

object BuildInfo {
    const val VERSION = "0.1.0"
    val COMMIT: String = BuildConfig.COMMIT     // the commit it was built from, and CI's build number (1 elsewhere)
    val BUILD: Int = BuildConfig.BUILD
    val APP = "android $VERSION ($COMMIT, build $BUILD)"
}
