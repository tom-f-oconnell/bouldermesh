package sh.boulderme.ios

import platform.Foundation.NSDate
import platform.Foundation.timeIntervalSince1970
import kotlinx.serialization.json.Json
import platform.Foundation.NSUserDefaults
import platform.Foundation.NSLocale
import platform.Foundation.currentLocale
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
import sh.boulderme.core.UploadState

/** What the app keeps on the phone: its settings, the plans and guides downloaded for use with no signal, and captures. */
class IosStore {
    private val prefs = NSUserDefaults.standardUserDefaults
    private val plans = Files.docs + "/plans"
    val captures = Files.docs + "/captures"

    init { Files.mkdirs(plans); Files.mkdirs(captures) }

    var server: String
        get() = prefs.stringForKey("server")?.takeIf { it.isNotBlank() } ?: DEFAULT_SERVER
        set(v) = prefs.setObject(v.trim().trimEnd('/'), forKey = "server")
    var terms: Int          // the version of the terms accepted on this phone (0: none): nothing else works until the current one is
        get() = prefs.integerForKey("terms").toInt()
        set(v) = prefs.setInteger(v.toLong(), forKey = "terms")
    var signInAsked: Boolean    // the first-opening prompt to sign in (Home's) was left once: not shown again
        get() = prefs.boolForKey("sign_in_asked")
        set(v) = prefs.setBool(v, forKey = "sign_in_asked")
    var guidesHidden: String    // the kinds of capture whose guide (CaptureGuide) isn't shown as one starts: "Don't show again"
        get() = prefs.stringForKey("guides_hidden") ?: ""
        set(v) = prefs.setObject(v, forKey = "guides_hidden")
    var compassAsked: Boolean   // whether to calibrate the compass was asked before an outdoor capture: not again
        get() = prefs.boolForKey("compass_asked")
        set(v) = prefs.setBool(v, forKey = "compass_asked")
    var tipsAgain: Int      // how often "Show tips again" was pressed: the viewer's page forgets its tips once for each (ViewerTips)
        get() = prefs.integerForKey("tips_again").toInt()
        set(v) = prefs.setInteger(v.toLong(), forKey = "tips_again")
    var anonFirst: Boolean  // holds others marked privately are asked for from the start of a capture, not at its end
        get() = prefs.boolForKey("anon_first")
        set(v) = prefs.setBool(v, forKey = "anon_first")
    var dingKept: Boolean   // a soft bell each time a photo is kept
        get() = prefs.boolForKey("ding_kept")
        set(v) = prefs.setBool(v, forKey = "ding_kept")
    // stored under a new name each time every phone is to start from the default again, the choice under the old one
    // left unread: "steadiness_2" when the default became relaxed (Dec 1)
    private val STEADINESS = "steadiness_2"
    var steadiness: String  // how still the phone has to be for a photo (core Steadiness' key), as the capture screen was left
        get() = prefs.stringForKey(STEADINESS) ?: sh.boulderme.core.Steadiness.DEFAULT.key
        set(v) = prefs.setObject(v, forKey = STEADINESS)
    var units: String       // lengths in the phone's own units, or imperial or metric (core Units.Choice's key)
        get() = prefs.stringForKey("units") ?: sh.boulderme.core.Units.Choice.LOCAL.key
        set(v) { prefs.setObject(v, forKey = "units"); applyUnits() }
    /** Units.imperial as the choice and the phone's own units say. */
    fun applyUnits() {
        sh.boulderme.core.Units.imperial = sh.boulderme.core.Units.resolve(sh.boulderme.core.Units.Choice.of(units), phoneImperial())
    }
    fun phoneImperial(): Boolean =
        (NSLocale.currentLocale.objectForKey(platform.Foundation.NSLocaleUsesMetricSystem) as? Boolean)?.not()
            ?: sh.boulderme.core.Units.countryImperial(NSLocale.currentLocale.objectForKey(platform.Foundation.NSLocaleCountryCode) as? String)
    var moveHints: Boolean  // the capture screen says where to go next: its arrow and words (core CaptureFlow.showHints; on unless turned off)
        get() = !prefs.boolForKey("move_hints_off")
        set(v) = prefs.setBool(!v, forKey = "move_hints_off")
    var shotCameras: Boolean    // the capture screen draws where the kept photos were taken from (core ShotCameras; on unless turned off)
        get() = !prefs.boolForKey("shot_cameras_off")
        set(v) = prefs.setBool(!v, forKey = "shot_cameras_off")
    var tickSame: Boolean   // a tick over and over while a photo from where the phone is would add nothing
        get() = prefs.boolForKey("tick_same")
        set(v) = prefs.setBool(v, forKey = "tick_same")
    var gymPanorama: Boolean    // a gym capture keeps frames for a panorama during its turn on the spot, as an outdoor one does
        get() = prefs.boolForKey("gym_panorama")
        set(v) = prefs.setBool(v, forKey = "gym_panorama")
    var gymScenery: Boolean     // a gym capture offers the walk round for the scenery, as an outdoor one does
        get() = prefs.boolForKey("gym_scenery")
        set(v) = prefs.setBool(v, forKey = "gym_scenery")
    var gymNewOnly: Boolean     // a gym capture asks only for the holds new to the gym's library, as the capture screen was left
        get() = prefs.boolForKey("gym_new_only")
        set(v) = prefs.setBool(v, forKey = "gym_new_only")
    var gymLibraries: String    // the gyms' hold libraries got so far (core KeptLibraries), for a gym capture with no signal
        get() = Files.readText("${Files.docs}/gym-libraries.json") ?: ""
        set(v) { Files.write("${Files.docs}/gym-libraries.json", v) }
    var credit: String      // who photos are credited to, under the licence they're sent with
        get() = prefs.stringForKey("credit") ?: ""
        set(v) = prefs.setObject(v.trim(), forKey = "credit")
    var token: String
        get() = prefs.stringForKey("token") ?: ""
        set(v) = prefs.setObject(v.trim(), forKey = "token")
    var topHalf: Boolean    // the account's role (HALF_ROLE) has the app drawn in the screen's top half only
        get() = prefs.boolForKey("top_half")
        set(v) = prefs.setBool(v, forKey = "top_half")
    var owner: Boolean      // the phone's token is the site owner's (an account of that role, or the site's own): Home's Splat only
        get() = prefs.boolForKey("owner")
        set(v) = prefs.setBool(v, forKey = "owner")
    var downloadWifiOnly: Boolean   // meshes are got only over Wi-Fi, waiting for it if need be (Net)
        get() = prefs.boolForKey("download_wifi_only")
        set(v) { prefs.setBool(v, forKey = "download_wifi_only"); Net.changed() }
    var uploadWifiOnly: Boolean     // captures are sent only over Wi-Fi, waiting for it if need be
        get() = prefs.boolForKey("upload_wifi_only")
        set(v) { prefs.setBool(v, forKey = "upload_wifi_only"); Net.changed() }
    var autoGet: sh.boulderme.core.AutoGet      // whether a capture's mesh is got by itself once it's meshed (AutoGets)
        get() = sh.boulderme.core.AutoGet.of(prefs.stringForKey("auto_get"))
        set(v) = prefs.setObject(v.key, forKey = "auto_get")
    var autoUpdate: sh.boulderme.core.AutoGet   // whether kept meshes changed on the server are brought up to date by themselves (MeshUpdates.auto())
        get() = sh.boulderme.core.AutoGet.of(prefs.stringForKey("auto_update"))
        set(v) = prefs.setObject(v.key, forKey = "auto_update")
    var autoGot: Set<String>        // the meshes got by themselves so far: not got again once removed
        get() = (prefs.stringForKey("auto_got") ?: "").split(",").filter { it.isNotEmpty() }.toSet()
        set(v) = prefs.setObject(v.joinToString(","), forKey = "auto_got")
    var plansFolded: Boolean        // Home's list of meshes kept here, folded away
        get() = prefs.boolForKey("plans_folded")
        set(v) = prefs.setBool(v, forKey = "plans_folded")
    var magNote: String
        get() = prefs.stringForKey("mag_note") ?: ""
        set(v) = prefs.setObject(v, forKey = "mag_note")
    var levelLimit: Double          // degrees the turn on the spot's directions are asked to agree within, as last chosen
        get() = prefs.stringForKey("level_limit")?.toDoubleOrNull() ?: sh.boulderme.core.CaptureFlow.LEVEL_SPREAD_MOST
        set(v) = prefs.setObject(v.toString(), forKey = "level_limit")
    var levelTilts: List<Double>    // how far off this phone's own down was in its last turns on the spot, in degrees
        get() = (prefs.stringForKey("level_tilts") ?: "").split(",").mapNotNull { it.toDoubleOrNull() }
        set(v) = prefs.setObject(v.joinToString(","), forKey = "level_tilts")

    // ---- meshes kept for use with no signal ---------------------------------------------------------------------------
    fun savePlan(mesh: String, plan: String, guide: ByteArray) {
        Files.delete("$plans/$mesh.locate")             // a pack from before may be of the mesh before it was made again
        Files.write("$plans/$mesh.bin", guide)
        Files.write("$plans/$mesh.json", plan)       // last, so that a plan there is one with its guide
    }

    /** A mesh's plan, with the sets of beta changed on the phone and not yet sent in it (BetaDrafts). */
    fun plan(mesh: String): Plan? = Files.readText("$plans/$mesh.json")?.let { runCatching { sh.boulderme.core.BetaDrafts.applied(Plan.parse(it), drafts(mesh)) }.getOrNull() }
    fun guide(mesh: String): GuideMesh? = Files.readBytes("$plans/$mesh.bin")?.let { runCatching { GuideMesh.parse(it) }.getOrNull() }
    /** A copy of the plan a capture goes by, kept with it: what each of its photos was for is told from it, after the plan's gone. */
    fun keepPlan(id: String, plan: Plan) { Files.write("${captureDir(id)}/plan.json", Plan.write(plan)) }

    // ---- sets of beta changed in the viewer with no signal, to send once there is (BetaDrafts): beside the plans,
    // and kept when a mesh is removed, until they're sent
    fun drafts(mesh: String): List<sh.boulderme.core.DraftSet> = sh.boulderme.core.BetaDrafts.parse(Files.readText("$plans/$mesh.drafts"))
    fun saveDrafts(mesh: String, drafts: List<sh.boulderme.core.DraftSet>) {
        if (drafts.isEmpty()) Files.delete("$plans/$mesh.drafts") else Files.write("$plans/$mesh.drafts", sh.boulderme.core.BetaDrafts.write(drafts))
    }
    fun draftMeshes(): List<String> = Files.list(plans).filter { it.endsWith(".drafts") }.map { it.removeSuffix(".drafts") }

    /** A mesh's locate pack, kept beside its plan once fetched (fetchLocatePack()); null if none is kept or it can't be read. */
    fun locatePack(mesh: String): sh.boulderme.core.LocatePack? =
        Files.readBytes("$plans/$mesh.locate")?.let { runCatching { sh.boulderme.core.LocatePack.parse(it) }.getOrNull() }
    fun saveLocatePack(mesh: String, pack: ByteArray) = Files.write("$plans/$mesh.locate", pack)

    fun removePlan(mesh: String) { Files.delete("$plans/$mesh.json"); Files.delete("$plans/$mesh.bin"); Files.delete("$plans/$mesh.locate"); offline.remove(mesh) }
    /** Meshes kept for the viewer with no signal. */
    val offline: IosOffline by lazy { IosOffline(this) }
    fun downloaded(): List<Plan> = Files.list(plans).filter { it.endsWith(".json") }.mapNotNull { plan(it.removeSuffix(".json")) }.sortedBy { it.name.lowercase() }

    // ---- captures -----------------------------------------------------------------------------------------------------
    fun captureDir(id: String): String = "$captures/$id".also { Files.mkdirs("$it/photos") }
    fun upload(id: String): UploadState? = Files.readText("$captures/$id/upload.json")?.let { runCatching { json.decodeFromString(UploadState.serializer(), it) }.getOrNull() }
        ?.let { it.copy(name = oneCaptureSuffix(it.name)) }
    fun saveUpload(id: String, u: UploadState) { Files.write("${captureDir(id)}/upload.json", json.encodeToString(UploadState.serializer(), u)) }
    fun captureIds(): List<String> = Files.list(captures).filter { Files.exists("$captures/$it/upload.json") }.sortedByDescending { Files.modified("$captures/$it/upload.json") }
    fun photos(id: String): List<String> = Files.list("$captures/$id/photos").filter { it.endsWith(".jpg") }
    fun scenery(id: String): List<String> = Files.list("$captures/$id/scenery").filter { it.endsWith(".jpg") }
    fun deleteCapture(id: String) { Files.delete("$captures/$id") }

    /** What a capture holds, grouped by what each part was for (CaptureContents), with its record if it can be read. */
    fun contents(id: String): Pair<List<ContentGroup>, CaptureRecord?> {
        val dir = "$captures/$id"
        val record = Files.readText("$dir/capture.json")?.let { runCatching { json.decodeFromString(CaptureRecord.serializer(), it) }.getOrNull() }
        val plan = Files.readText("$dir/plan.json")?.let { runCatching { Plan.parse(it) }.getOrNull() }
            ?: record?.mesh?.let { plan(it) }?.takeIf { p -> record.plan?.key.let { it == null || it == p.key } }
        val others = listOf("capture.json", "points.bin", "capture-log.jsonl").associateWith { Files.size("$dir/$it") }.filterValues { it > 0 }
        return CaptureContents.group(record, plan, photos(id), scenery(id), others) to record
    }

    /** What the server last said of each upload (UploadStatus, by project id), and when it was asked (Unix seconds; 0: never). */
    var statuses: Map<String, UploadStatus>
        get() = runCatching { json.decodeFromString(STATUSES, prefs.stringForKey("statuses") ?: "{}") }.getOrDefault(emptyMap())
        set(v) { prefs.setObject(json.encodeToString(STATUSES, v), forKey = "statuses"); prefs.setDouble(NSDate().timeIntervalSince1970, forKey = "statuses_at") }
    val statusesAt: Double get() = prefs.doubleForKey("statuses_at")
    /** The account's captures on the server that aren't on this phone, as last heard (Statuses). */
    var sent: List<SentCapture>
        get() = runCatching { json.decodeFromString(SENT, prefs.stringForKey("sent") ?: "[]") }.getOrDefault(emptyList())
        set(v) = prefs.setObject(json.encodeToString(SENT, v), forKey = "sent")

    companion object {
        const val DEFAULT_SERVER = "https://boulderme.sh"
        const val VERSION = "0.1.0"
        const val APP = "ios $VERSION"
        val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; coerceInputValues = true }
        private val STATUSES = MapSerializer(String.serializer(), UploadStatus.serializer())
        private val SENT = ListSerializer(SentCapture.serializer())
    }
}
