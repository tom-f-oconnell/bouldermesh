package sh.boulderme.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import sh.boulderme.core.CaptureContents
import sh.boulderme.core.CaptureRecord
import sh.boulderme.core.oneCaptureSuffix
import sh.boulderme.core.ContentGroup
import sh.boulderme.core.GuideMesh
import sh.boulderme.core.SentCapture
import sh.boulderme.core.UploadStatus
import sh.boulderme.core.Plan
import sh.boulderme.core.BetaDrafts
import sh.boulderme.core.DraftSet
import java.io.File

/** What the app keeps on the phone: its settings, the plans and guides downloaded for use with no signal, and captures. */
class Store(context: Context) {
    private val connectivity = context.getSystemService(ConnectivityManager::class.java)
    private val prefs = context.getSharedPreferences("bouldermesh", Context.MODE_PRIVATE)
    private val root: File = context.getExternalFilesDir(null) ?: context.filesDir
    private val plans = File(root, "plans").apply { mkdirs() }
    val captures = File(root, "captures").apply { mkdirs() }

    var terms: Int          // the version of the terms accepted on this phone (0: none): nothing else works until the current one is
        get() = prefs.getInt("terms", 0)
        set(v) = prefs.edit().putInt("terms", v).apply()
    var signInAsked: Boolean    // the first-opening prompt to sign in (SignInScreen) was left once: not shown again
        get() = prefs.getBoolean("sign_in_asked", false)
        set(v) = prefs.edit().putBoolean("sign_in_asked", v).apply()
    var notificationsAsked: Boolean     // whether to show notifications was asked, as a capture was first sent: not again
        get() = prefs.getBoolean("notifications_asked", false)
        set(v) = prefs.edit().putBoolean("notifications_asked", v).apply()
    var guidesHidden: String    // the kinds of capture whose guide (CaptureGuide) isn't shown as one starts: "Don't show again"
        get() = prefs.getString("guides_hidden", "") ?: ""
        set(v) = prefs.edit().putString("guides_hidden", v).apply()
    var compassAsked: Boolean   // whether to calibrate the compass was asked before an outdoor capture: not again
        get() = prefs.getBoolean("compass_asked", false)
        set(v) = prefs.edit().putBoolean("compass_asked", v).apply()
    var tipsAgain: Int      // how often "Show tips again" was pressed: the viewer's page forgets its tips once for each (ViewerTips)
        get() = prefs.getInt("tips_again", 0)
        set(v) = prefs.edit().putInt("tips_again", v).apply()
    var anonFirst: Boolean  // holds others marked privately are asked for from the start of a capture, not at its end
        get() = prefs.getBoolean("anon_first", false)
        set(v) = prefs.edit().putBoolean("anon_first", v).apply()
    var dingKept: Boolean   // a soft bell each time a photo is kept
        get() = prefs.getBoolean("ding_kept", false)
        set(v) = prefs.edit().putBoolean("ding_kept", v).apply()
    // stored under a new name each time every phone is to start from the default again, the choice under the old one
    // left unread: "steadiness_2" when the default became relaxed (Dec 1)
    private val STEADINESS = "steadiness_2"
    var steadiness: String  // how still the phone has to be for a photo (core Steadiness' key), as the capture screen was left
        get() = prefs.getString(STEADINESS, null) ?: sh.boulderme.core.Steadiness.DEFAULT.key
        set(v) = prefs.edit().putString(STEADINESS, v).apply()
    var units: String       // lengths in the phone's own units, or imperial or metric (core Units.Choice's key)
        get() = prefs.getString("units", null) ?: sh.boulderme.core.Units.Choice.LOCAL.key
        set(v) { prefs.edit().putString("units", v).apply(); applyUnits() }
    /** Units.imperial as the choice and the phone's own units say. */
    fun applyUnits() {
        sh.boulderme.core.Units.imperial = sh.boulderme.core.Units.resolve(sh.boulderme.core.Units.Choice.of(units), phoneImperial())
    }
    fun phoneImperial(): Boolean =
        if (android.os.Build.VERSION.SDK_INT >= 28) android.icu.util.LocaleData.getMeasurementSystem(android.icu.util.ULocale.getDefault()) == android.icu.util.LocaleData.MeasurementSystem.US
        else sh.boulderme.core.Units.countryImperial(java.util.Locale.getDefault().country)
    var fullPhotos: Boolean // photos are full-size stills asked of the camera itself (StillCamera), not the frames ARCore tracks with
        get() = prefs.getBoolean("full_photos", false)
        set(v) = prefs.edit().putBoolean("full_photos", v).apply()
    var fullPhotosFailed: String    // why they couldn't be had on this phone, the last time a capture tried: none is tried while this is set
        get() = prefs.getString("full_photos_failed", "") ?: ""
        set(v) = prefs.edit().putString("full_photos_failed", v).apply()
    var moveHints: Boolean  // the capture screen says where to go next: its arrow and words (core CaptureFlow.showHints)
        get() = prefs.getBoolean("move_hints", true)
        set(v) = prefs.edit().putBoolean("move_hints", v).apply()
    var shotCameras: Boolean    // the capture screen draws where the kept photos were taken from (core ShotCameras)
        get() = prefs.getBoolean("shot_cameras", true)
        set(v) = prefs.edit().putBoolean("shot_cameras", v).apply()
    var tickSame: Boolean   // a tick over and over while a photo from where the phone is would add nothing
        get() = prefs.getBoolean("tick_same", false)
        set(v) = prefs.edit().putBoolean("tick_same", v).apply()
    var gymPanorama: Boolean    // a gym capture keeps frames for a panorama during its turn on the spot, as an outdoor one does
        get() = prefs.getBoolean("gym_panorama", false)
        set(v) = prefs.edit().putBoolean("gym_panorama", v).apply()
    var gymScenery: Boolean     // a gym capture offers the walk round for the scenery, as an outdoor one does
        get() = prefs.getBoolean("gym_scenery", false)
        set(v) = prefs.edit().putBoolean("gym_scenery", v).apply()
    var gymNewOnly: Boolean     // a gym capture asks only for the holds new to the gym's library, as the capture screen was left
        get() = prefs.getBoolean("gym_new_only", false)
        set(v) = prefs.edit().putBoolean("gym_new_only", v).apply()
    var gymLibraries: String    // the gyms' hold libraries got so far (core KeptLibraries), for a gym capture with no signal
        get() = File(root, "gym-libraries.json").takeIf { it.exists() }?.readText() ?: ""
        set(v) { File(root, "gym-libraries.json.part").let { it.writeText(v); it.renameTo(File(root, "gym-libraries.json")) } }
    var topHalf: Boolean    // the account's role (HALF_ROLE) has the app drawn in the screen's top half only
        get() = prefs.getBoolean("top_half", false)
        set(v) { prefs.edit().putBoolean("top_half", v).apply(); onTopHalf?.invoke(v) }
    var onTopHalf: ((Boolean) -> Unit)? = null      // the activity, to redraw at once
    var owner: Boolean      // the phone's token is the site owner's (an account of that role, or the site's own): Settings' debug tools
        get() = prefs.getBoolean("owner", false)
        set(v) = prefs.edit().putBoolean("owner", v).apply()
    var traceOn: Boolean    // the owner's: each capture keeps a trace of how long its parts took (Trace), in debugDir("capture", <its id>)
        get() = prefs.getBoolean("trace_on", true)
        set(v) = prefs.edit().putBoolean("trace_on", v).apply()
    var traceSend: Boolean  // and DebugSender sends those once a capture is over, by itself
        get() = prefs.getBoolean("trace_send", true)
        set(v) = prefs.edit().putBoolean("trace_send", v).apply()
    var locateFeatures: Boolean     // the owner's: while a mesh is lined up, the features it's lined up by are drawn (CaptureFlow.seeLocate)
        get() = prefs.getBoolean("locate_features", true)
        set(v) = prefs.edit().putBoolean("locate_features", v).apply()
    var locateLines: Float          // and a line joins each matched feature to its point while the mesh is drawn this near them (CaptureFlow.seenLinesWithin)
        get() = prefs.getFloat("locate_lines", sh.boulderme.core.CaptureFlow.SEEN_LINES_WITHIN.toFloat())
        set(v) = prefs.edit().putFloat("locate_lines", v).apply()
    var credit: String      // who photos are credited to, under the licence they're sent with
        get() = prefs.getString("credit", "") ?: ""
        set(v) = prefs.edit().putString("credit", v.trim()).apply()
    var server: String
        get() = prefs.getString("server", DEFAULT_SERVER) ?: DEFAULT_SERVER
        set(v) = prefs.edit().putString("server", v.trim().trimEnd('/')).apply()
    var token: String
        get() = prefs.getString("token", "") ?: ""
        set(v) = prefs.edit().putString("token", v.trim()).apply()

    var downloadWifiOnly: Boolean   // meshes are got only over Wi-Fi, waiting for it if need be
        get() = prefs.getBoolean("download_wifi_only", false)
        set(v) { prefs.edit().putBoolean("download_wifi_only", v).apply(); changed() }
    var uploadWifiOnly: Boolean     // captures are sent only over Wi-Fi, waiting for it if need be
        get() = prefs.getBoolean("upload_wifi_only", false)
        set(v) { prefs.edit().putBoolean("upload_wifi_only", v).apply(); changed() }
    var autoGet: sh.boulderme.core.AutoGet      // whether a capture's mesh is got by itself once it's meshed (AutoGets)
        get() = sh.boulderme.core.AutoGet.of(prefs.getString("auto_get", null))
        set(v) = prefs.edit().putString("auto_get", v.key).apply()
    var autoUpdate: sh.boulderme.core.AutoGet   // whether kept meshes changed on the server are brought up to date by themselves (MeshUpdates.auto())
        get() = sh.boulderme.core.AutoGet.of(prefs.getString("auto_update", null))
        set(v) = prefs.edit().putString("auto_update", v.key).apply()
    var autoGot: Set<String>        // the meshes got by themselves so far: not got again once removed
        get() = prefs.getStringSet("auto_got", null)?.toSet() ?: emptySet()
        set(v) = prefs.edit().putStringSet("auto_got", v).apply()
    var plansFolded: Boolean        // Home's list of meshes kept here, folded away
        get() = prefs.getBoolean("plans_folded", false)
        set(v) = prefs.edit().putBoolean("plans_folded", v).apply()

    /** Whether the phone is on Wi-Fi (or a cable) that isn't metered, as a phone's hotspot is: what "only over Wi-Fi" waits for. */
    fun onWifi(): Boolean {
        val caps = connectivity?.let { it.getNetworkCapabilities(it.activeNetwork) } ?: return false
        return (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) &&
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
    }

    /** Whether the phone has a connection that reaches the internet: nothing is asked of the server without one, unless pressed for. */
    fun online(): Boolean {
        val caps = connectivity?.let { it.getNetworkCapabilities(it.activeNetwork) } ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    // waiting for Wi-Fi sleeps until Android says the network changed (or a Wi-Fi-only setting did), rather than looking
    // every few seconds: `changes` counts those, for a waiter to sleep only if none came since it last looked
    private val lock = Object()
    @Volatile var changes = 0L
        private set
    private fun changed() = synchronized(lock) { changes++; lock.notifyAll() }
    private val watching by lazy {
        runCatching {
            connectivity?.registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) = changed()
                override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) = changed()
                override fun onLost(network: Network) = changed()
            })
        }
    }

    /** Blocks until the network or a Wi-Fi-only setting has changed since `seen` (a value of `changes`), or `ms` at most. */
    fun awaitChange(seen: Long, ms: Long = 30_000) {
        watching
        synchronized(lock) { if (changes == seen) lock.wait(ms) }
    }

    /**
     * Blocks until meshes may be got: at once, unless they're got only over Wi-Fi and it isn't on it. Calls `waiting`
     * first if it has to wait; raises CancellationException once `alive` says the one waiting has gone (looked at each
     * time the network changes, and every 30 s).
     */
    fun awaitDownloads(alive: () -> Boolean, waiting: () -> Unit = {}) {
        var told = false
        while (true) {
            val seen = changes
            if (!downloadWifiOnly || onWifi()) return
            if (!alive()) throw kotlinx.coroutines.CancellationException("no longer wanted")
            if (!told) { told = true; waiting() }
            awaitChange(seen)
        }
    }

    var magNote: String
        get() = prefs.getString("mag_note", "") ?: ""
        set(v) = prefs.edit().putString("mag_note", v).apply()
    var levelLimit: Double          // degrees the turn on the spot's directions are asked to agree within, as last chosen
        get() = prefs.getFloat("level_limit", sh.boulderme.core.CaptureFlow.LEVEL_SPREAD_MOST.toFloat()).toDouble()
        set(v) = prefs.edit().putFloat("level_limit", v.toFloat()).apply()
    var levelTilts: List<Double>    // how far off this phone's own down was in its last turns on the spot, in degrees
        get() = (prefs.getString("level_tilts", "") ?: "").split(",").mapNotNull { it.toDoubleOrNull() }
        set(v) = prefs.edit().putString("level_tilts", v.joinToString(",")).apply()

    // ---- meshes kept for use with no signal ---------------------------------------------------------------------------
    fun savePlan(mesh: String, plan: String, guide: ByteArray) {
        File(plans, "$mesh.locate").delete()            // a pack from before may be of the mesh before it was made again
        File(plans, "$mesh.bin").writeBytes(guide)
        File(plans, "$mesh.json").writeText(plan)       // last, so that a plan there is one with its guide
    }

    /** A mesh's plan, with the sets of beta changed on the phone and not yet sent in it (BetaDrafts). */
    fun plan(mesh: String): Plan? = runCatching { BetaDrafts.applied(Plan.parse(File(plans, "$mesh.json").readText()), drafts(mesh)) }.getOrNull()
    fun guide(mesh: String): GuideMesh? = runCatching { GuideMesh.parse(File(plans, "$mesh.bin").readBytes()) }.getOrNull()
    /** A copy of the plan a capture goes by, kept with it: what each of its photos was for is told from it, after the plan's gone. */
    fun keepPlan(id: String, plan: Plan) = runCatching { File(captureDir(id), "plan.json").writeText(Plan.write(plan)) }

    // ---- sets of beta changed in the viewer with no signal, to send once there is (BetaDrafts): beside the plans,
    // and kept when a mesh is removed, until they're sent
    fun drafts(mesh: String): List<DraftSet> = BetaDrafts.parse(runCatching { File(plans, "$mesh.drafts").readText() }.getOrNull())
    @Synchronized fun saveDrafts(mesh: String, drafts: List<DraftSet>) {
        val f = File(plans, "$mesh.drafts")
        if (drafts.isEmpty()) f.delete() else File(plans, "$mesh.drafts.tmp").apply { writeText(BetaDrafts.write(drafts)) }.renameTo(f)
    }
    fun draftMeshes(): List<String> = (plans.listFiles { f -> f.name.endsWith(".drafts") } ?: emptyArray()).map { it.name.removeSuffix(".drafts") }

    /** A mesh's locate pack, kept beside its plan once fetched (PackLocator); null if none is kept or it can't be read. */
    fun locatePack(mesh: String): sh.boulderme.core.LocatePack? =
        runCatching { sh.boulderme.core.LocatePack.parse(File(plans, "$mesh.locate").readBytes()) }.getOrNull()
    fun saveLocatePack(mesh: String, pack: ByteArray) {
        val tmp = File(plans, "$mesh.locate.tmp"); tmp.writeBytes(pack); tmp.renameTo(File(plans, "$mesh.locate"))
    }

    fun removePlan(mesh: String) { File(plans, "$mesh.json").delete(); File(plans, "$mesh.bin").delete(); File(plans, "$mesh.locate").delete(); offline.remove(mesh) }
    /** Meshes kept for the viewer with no signal. */
    val offline = OfflineStore(File(root, "viewer"))
    fun downloaded(): List<Plan> = (plans.listFiles { f -> f.name.endsWith(".json") } ?: emptyArray())
        .mapNotNull { f -> plan(f.name.removeSuffix(".json")) }.sortedBy { it.name.lowercase() }

    // ---- captures -----------------------------------------------------------------------------------------------------
    /** Reports of the app crashing, written as it did (Crashes), each sent with the next capture uploaded and then gone. */
    val crashes: File get() = File(root, "crashes").apply { mkdirs() }
    fun captureDir(id: String) = File(captures, id).apply { File(this, "photos").mkdirs() }

    @Serializable
    data class Upload(val name: String, val mesh: String? = null, val project: String? = null, val sent: List<String> = emptyList(),
                      val recordSent: Boolean = false, val pointsSent: Boolean = false, val logSent: Boolean = false,
                      val scenerySent: List<String> = emptyList(), val sceneryDone: Boolean = false, val meshAsked: Boolean = false, val done: Boolean = false,
                      val photos: Int = 0, val note: String = "",
                      val splat: Boolean = false)       // the owner's capture of the scenery alone: sent with no photos, fitted as a splat, never meshed

    fun upload(id: String): Upload? = runCatching { json.decodeFromString(Upload.serializer(), File(captureDir(id), "upload.json").readText()) }.getOrNull()
        ?.let { it.copy(name = oneCaptureSuffix(it.name)) }
    fun saveUpload(id: String, u: Upload) = File(captureDir(id), "upload.json").writeText(json.encodeToString(Upload.serializer(), u))
    fun captureIds(): List<String> = (captures.listFiles { f -> f.isDirectory && File(f, "upload.json").exists() } ?: emptyArray()).sortedByDescending { it.lastModified() }.map { it.name }
    fun deleteCapture(id: String) { File(captures, id).deleteRecursively() }
    /** The owner's line-up tests, kept apart from captures (never uploaded as one): files/lineup/<id>/, newest first. */
    val lineups = File(root, "lineup")
    fun keepLineupTest(id: String) { lineups.mkdirs(); File(captures, id).renameTo(File(lineups, id)) }
    fun lineupTests(): List<File> = (lineups.listFiles { f -> f.isDirectory } ?: emptyArray()).sortedByDescending { debugAt(it) }

    /**
     * When a kept test or trace began (Unix ms): as its record or info.json says, else when its trace was written, for
     * one from before info.json said. Not its folder's own time, which sending it changes.
     */
    fun debugAt(d: File): Long {
        fun started(name: String) = runCatching {
            (json.parseToJsonElement(File(d, name).readText()) as kotlinx.serialization.json.JsonObject)["started"]
                ?.let { (it as kotlinx.serialization.json.JsonPrimitive).content.toDouble() }?.let { (it * 1000).toLong() }
        }.getOrNull()
        return started("capture.json") ?: started("info.json") ?: File(d, sh.boulderme.core.Trace.FILE).lastModified().takeIf { it > 0 } ?: d.lastModified()
    }

    /** The owner's debug files of one kind (a capture's trace: "capture"), each session's in a folder of its own: files/debug/<kind>/<session>/. */
    fun debugDir(kind: String, session: String) = File(File(File(root, "debug"), kind), session)
    fun debugSessions(kind: String): List<File> = (File(File(root, "debug"), kind).listFiles { f -> f.isDirectory } ?: emptyArray()).sortedByDescending { debugAt(it) }

    /** What a capture holds, grouped by what each part was for (CaptureContents), with its record if it can be read. */
    fun contents(id: String): Pair<List<ContentGroup>, CaptureRecord?> {
        val dir = File(captures, id)
        val record = runCatching { json.decodeFromString(CaptureRecord.serializer(), File(dir, "capture.json").readText()) }.getOrNull()
        val plan = runCatching { Plan.parse(File(dir, "plan.json").readText()) }.getOrNull()
            ?: record?.mesh?.let { plan(it) }?.takeIf { p -> record.plan?.key.let { it == null || it == p.key } }
        fun jpgs(sub: String) = (File(dir, sub).listFiles() ?: emptyArray()).filter { it.name.endsWith(".jpg") }.map { it.name }
        val others = listOf("capture.json", "points.bin", "capture-log.jsonl").associateWith { File(dir, it).length() }.filterValues { it > 0 }
        return CaptureContents.group(record, plan, jpgs("photos"), jpgs("scenery"), others) to record
    }

    /** What the server last said of each upload (UploadStatus, by project id), and when it was asked (Unix ms; 0: never). */
    var statuses: Map<String, UploadStatus>
        get() = runCatching { json.decodeFromString(STATUSES, prefs.getString("statuses", "{}") ?: "{}") }.getOrDefault(emptyMap())
        set(v) = prefs.edit().putString("statuses", json.encodeToString(STATUSES, v)).putLong("statuses_at", System.currentTimeMillis()).apply()
    val statusesAt: Long get() = prefs.getLong("statuses_at", 0)
    /** The account's captures on the server that aren't on this phone, as last heard (Statuses). */
    var sent: List<SentCapture>
        get() = runCatching { json.decodeFromString(SENT, prefs.getString("sent", "[]") ?: "[]") }.getOrDefault(emptyList())
        set(v) = prefs.edit().putString("sent", json.encodeToString(SENT, v)).apply()

    companion object {
        const val DEFAULT_SERVER = "https://boulderme.sh"
        val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; coerceInputValues = true }
        private val STATUSES = MapSerializer(String.serializer(), UploadStatus.serializer())
        private val SENT = ListSerializer(SentCapture.serializer())
    }
}
