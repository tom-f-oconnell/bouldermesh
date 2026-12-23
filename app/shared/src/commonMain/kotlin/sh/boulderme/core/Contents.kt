package sh.boulderme.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * One purpose a capture's data was for: the photos of one climb, the card for size, the scenery round the rock, or the
 * readings sent beside them. `photos` are file names in the capture's photos/ (or scenery/, for `scenery`); `files`
 * are its other files, each with what it holds.
 */
data class ContentGroup(val key: String, val title: String, val about: String, val photos: List<String> = emptyList(),
                        val scenery: Boolean = false, val files: List<Pair<String, String>> = emptyList())

/** What a capture holds, grouped by what each part of it was for (the upload's own screen in both apps). */
object CaptureContents {
    /**
     * Groups a capture's photos by what each was taken for, from the targets it helped (the record's `helped`) and the
     * plan the capture went by: a hold or rock on a climb goes under that climb, then the card, the photos that tie it to
     * the mesh's earlier ones, the rest of the rock, the ground. A photo that helped several goes under the one that
     * counts most. Without the plan (a capture from before the apps kept it), climbs can't be named, so holds and rock
     * go by kind alone.
     *
     * Args:
     *     record: the capture's record (capture.json), or null if it can't be read: every photo then goes in one group
     *     plan: the plan the capture went by, if kept
     *     photos: the photos on the phone; scenery: the scenery's frames
     *     others: the capture's other files there are, each with its size in bytes
     */
    fun group(record: CaptureRecord?, plan: Plan?, photos: List<String>, scenery: List<String>, others: Map<String, Long>): List<ContentGroup> {
        val targets = plan?.targets?.associateBy { it.id } ?: emptyMap()
        val climbNames = plan?.climbs?.associate { c -> c.id to listOfNotNull(c.name ?: c.id, c.grade).joinToString(" ") } ?: emptyMap()
        val shots = record?.shots?.associateBy { it.name } ?: emptyMap()
        val detailTargets = record?.detail?.holds?.map { it.target }?.toSet() ?: emptySet()
        val setName = record?.detail?.let { d ->
            plan?.sets?.firstOrNull { it.id == d.set }?.name
                ?: plan?.sets?.filter { it.id in d.sets }?.mapNotNull { it.name }?.takeIf { it.isNotEmpty() }?.joinToString(" + ") ?: "A set of beta" }
        val by = LinkedHashMap<String, MutableList<String>>()

        fun purpose(name: String): String {
            val shot = shots[name] ?: return if (record == null) "unknown" else "other"
            if (shot.blob.ref == CaptureSession.CARD) return "card"
            if (record?.mode == "orbit") return "orbit"
            val helped = shot.helped
            if (helped.any { it in detailTargets }) return "detail"
            if (helped.isEmpty()) return "other"
            if (plan == null) return when {          // by the target's id alone: h<i> a hold, v<i> a view, p<k> and e<i> rock
                helped.any { it.startsWith("h") } -> "holds"
                helped.any { it.startsWith("v") } -> "view"
                else -> "rock"
            }
            val known = helped.mapNotNull { targets[it] }
            val top = known.sortedWith(compareByDescending<Target> { it.prio }.thenByDescending { it.climbs.isNotEmpty() }).firstOrNull() ?: return "other"
            return when {
                top.climbs.isNotEmpty() && !top.isView -> "climb:" + top.climbs.first()
                top.isView -> "view"
                top.isHold -> "holds"
                top.prio == 0 -> "ground"
                else -> "rock"
            }
        }
        for (name in photos.sorted()) by.getOrPut(purpose(name)) { ArrayList() }.add(name)

        val out = ArrayList<ContentGroup>()
        fun add(key: String, title: String, about: String) { by[key]?.let { out.add(ContentGroup(key, title, about, it)) } }
        add("detail", "$setName: its holds in detail", "From close, all round each hold, with photos from further off tying them to the rest")
        for (key in by.keys.filter { it.startsWith("climb:") }.sortedBy { climbNames[it.removePrefix("climb:")] ?: it }) {
            val id = key.removePrefix("climb:")
            add(key, climbNames[id] ?: "A climb", "Its holds and the rock it goes up")
        }
        add("holds", "Holds", "Holds marked on the mesh")
        add("orbit", "All round the rock", "A rock with no mesh yet: photos from every side")
        add("card", "A card for size", "A bank card on the rock beside a hold, to tell its size by")
        add("view", "Tying to the mesh's photos", "From where its earlier photos were taken, so the new ones join up with them")
        add("rock", "The rest of the rock", "Rock no climb goes up, and where the mesh ran out")
        add("ground", "The ground", "Round the rock's foot")
        add("other", "Along the way", "Kept, though nothing was still wanted where they look")
        add("unknown", "Photos", "This capture's record couldn't be read, so what each was for isn't known")

        val walk = scenery.filter { it.startsWith("scn_") }.sorted()
        val pano = scenery.filter { !it.startsWith("scn_") }.sorted()
        if (walk.isNotEmpty()) out.add(ContentGroup("walk", "The scenery round the rock", "A walk round it, for the site's backdrop: never meshed", walk, scenery = true))
        if (pano.isNotEmpty()) out.add(ContentGroup("pano", "A panorama", "From the turn on the spot at the start, for the site's backdrop", pano, scenery = true))

        val files = ArrayList<Pair<String, String>>()
        fun about(name: String, what: String) { others[name]?.let { files.add(name to "$what (${size(it)})") } }
        about("capture.json", "Each photo's readings (where the phone was, which way it faced and which way was down), how the mesh was lined up, and what each photo was for")
        about("points.bin", "What the phone's tracking found of the rock, as points")
        about("capture-log.jsonl", "How the capture went on the phone, for working out what went wrong if anything did")
        if (files.isNotEmpty()) out.add(ContentGroup("readings", "Readings", "Sent beside the photos", files = files))
        return out
    }

    /** A file's size in words: "840 kB", "3.1 MB". */
    fun size(bytes: Long): String = when {
        bytes < 1_000 -> "$bytes bytes"
        bytes < 1_000_000 -> "${bytes / 1_000} kB"
        else -> "${bytes / 100_000 / 10.0} MB"
    }

    /** What a photo's readings say, a line each, for its own screen. */
    fun readings(shot: ShotRecord?): List<String> {
        val b = shot?.blob ?: return emptyList()
        val out = ArrayList<String>()
        b.gps?.let { out.add("Where: ${round(it.lat, 6)}, ${round(it.lng, 6)}, to about ${Units.metres(it.acc)}") }
        b.heading?.let { out.add("Facing ${it.toInt()}° from north") }
        b.down?.let { out.add("Which way was down: known" + (b.downSrc?.let { s -> mapOf("turn" to " from the turn on the spot", "ar" to " from the tracking", "accel" to " from the accelerometer")[s] ?: "" } ?: "")) }
        b.q?.let { out.add("Sharpness: blurred by ${round(it.blurPx, 1)} pixels" + if (it.ok) "" else " (too much)") }
        out.addAll(shot.notes)
        return out
    }

    private fun round(x: Double, places: Int): Double {
        var f = 1.0; repeat(places) { f *= 10 }
        return kotlin.math.round(x * f) / f
    }
}

/** One of the areas an upload's GPS is close to, for its uploader to say which it's in. */
@Serializable
data class AreaChoice(val name: String = "", val boulders: Int? = null, val routes: Int? = null) {
    /** As its button says it: its name, and what Mountain Project lists in it. */
    fun label(): String = name + if (boulders != null && routes != null) " ($boulders problems, $routes routes)" else ""
}

/**
 * The area the server put an upload in, by where its photos were taken; with ask, several are close by and nobody has
 * said which, so its uploader is asked (its choices, the one it's in first; POST /api/projects/<id>/area {k}).
 */
@Serializable
data class UploadArea(val name: String? = null, val auto: Boolean = false, val ask: Boolean = false, val choices: List<AreaChoice> = emptyList()) {
    fun said(): String? = name?.let { "In the area $it" + if (auto) ", by where its photos were taken" else "" }
}

/**
 * The gym a gym capture was put in, by where it was taken; with ask, it's a new one nobody has said who sees, so its
 * uploader is asked whether it's a public gym (POST /api/projects/<id>/gym {public}). Asked once for a gym: a later
 * capture taken there is of the same gym, which has its answer.
 */
@Serializable
data class UploadGym(val id: String = "", val name: String = "", val ask: Boolean = false, val public: Boolean = false) {
    fun said(): String = "A capture of $name" + if (ask) "" else if (public) ", which everyone sees" else ", which only its uploaders and BoulderMesh's editors see"

    companion object {
        const val QUESTION = "Who should see this gym on the site? Public: everyone sees its place on the gyms' map, its walls and its holds. " +
            "Private (a wall at home, say): only you and BoulderMesh's editors, who check uploads."
        const val PUBLIC_ANSWER = "Public: anyone can see it"
        const val PRIVATE_ANSWER = "Private: me and BoulderMesh editors"
    }
}

/**
 * How far the fit of a capture of the scenery alone has got, while it's on a machine: percent of its steps (its frames
 * placed, read, and fitted), the seconds it has left where the server can tell, and the step it's on, in the site's words.
 */
@Serializable
data class FitProgress(val percent: Double = 0.0, @SerialName("left_s") val leftS: Double? = null, val step: String? = null) {
    /** As an upload's status says it: "43%, about 12 min left". */
    fun said(): String = "${percent.toInt()}%" + (leftS?.let { s ->
        ", about " + (if (s < 90) "a minute" else if (s < 5400) "${((s + 30) / 60).toInt()} min" else "${((s + 900) / 1800).toInt() / 2.0} hours".replace(".0 ", " ")) + " left"
    } ?: "")
}

/** What the server says of one of this phone's uploads (its /api/capture/status). */
@Serializable
data class UploadStatus(val status: String = "", val mesh: String? = null, val approved: Boolean = false, val left: List<String> = emptyList(),
                        val failure: String? = null, @SerialName("mesh_gone") val meshGone: Boolean = false, val area: UploadArea? = null, val gym: UploadGym? = null,
                        val splat: Boolean = false,     // a capture of the scenery alone (the owner's Splat only): its mesh is its splat, fitted
                        val fit: FitProgress? = null) {     // and how far its fit has got, while it's being fitted
    /** Its mesh, to view, if it has one still there: while it's being made again too. */
    val meshed: String? get() = mesh?.takeIf { !meshGone }

    /** How it stands, in words, and how it's coloured: "good", "bad", "warn" or "wait". */
    fun said(): Pair<String, String> = if (splat) splatSaid() else when {
        status == "done" -> if (meshed != null) ("Meshed" + (if (left.isNotEmpty()) "; ${left.joinToString(", ")}" else "") +
            if (approved) "" else ". Only you can see it until it's approved") to "good"
            else "Finished, but no mesh came of it" to "bad"
        meshed != null && status in WAITING -> "Meshed; waiting its turn to be made again" to "good"
        meshed != null && status in RUNNING -> "Meshed; being made again now" to "good"
        else -> notMeshed()
    }

    private fun splatSaid(): Pair<String, String> = when {
        meshed != null && status in RUNNING -> ("Splat fitted; being fitted again now" + fitSaid()) to "good"
        meshed != null && status in WAITING -> "Splat fitted; waiting its turn to be fitted again" to "good"
        meshed != null -> "Splat fitted: only you can see it" to "good"
        status in RUNNING -> ("Its splat is being fitted now" + fitSaid()) to "wait"
        status == "failed" -> ("Fitting its splat failed" + (failure?.let { ": $it" } ?: "")) to "bad"
        status == "gone" -> "It isn't on the server any more" to "bad"
        status == "done" -> "Finished, but no splat came of it" to "bad"
        else -> "Waiting its turn to fit its splat" to "wait"
    }

    private fun fitSaid(): String = fit?.let { " (${it.said()})" } ?: ""

    private fun notMeshed(): Pair<String, String> = when (status) {
        in WAITING -> "Waiting its turn to be meshed" to "wait"
        in RUNNING -> "Being meshed now" to "wait"
        "failed" -> ("Meshing failed" + (failure?.let { ": $it" } ?: "")) to "bad"
        "interrupted" -> "Meshing was interrupted: it will be tried again" to "warn"
        "stopped", "stopping" -> "Meshing was stopped on the server" to "warn"
        "gone" -> "It isn't on the server any more" to "bad"
        else -> "On the server ($status)" to "wait"
    }
}

private val WAITING = setOf("new", "queued", "pending", "held", "waiting", "harvested")     // an upload's statuses, by what they say
private val RUNNING = setOf("running", "harvesting")

/** What the apps add to a capture's name. */
const val CAPTURE_SUFFIX = " (capture)"

/** `name` as a capture's, once: a capture adding to one ("Capture more") is named after it, suffix and all. */
fun captureName(name: String): String = oneCaptureSuffix(name).removeSuffix(CAPTURE_SUFFIX) + CAPTURE_SUFFIX

/** `name` with the suffix the apps before e5b54e6 added again ("Capture more" of a capture's mesh) only once. */
fun oneCaptureSuffix(name: String): String {
    var n = name
    while (n.endsWith(CAPTURE_SUFFIX + CAPTURE_SUFFIX)) n = n.removeSuffix(CAPTURE_SUFFIX)
    return n
}

/**
 * One of the account's captures as the server keeps it (an entry of its /api/account/projects): listed by the apps when
 * it isn't among the phone's own, as after the app was uninstalled, or for one sent from another phone.
 */
@Serializable
data class SentCapture(val id: String, val name: String = "", val created: Double = 0.0, val status: String = "", val mesh: String? = null,
                       val photos: Int = 0) {
    /** Its name without the " (capture)" the apps add to a new rock's. */
    val title: String get() = oneCaptureSuffix(name).removeSuffix(CAPTURE_SUFFIX).ifEmpty { id }

    companion object {
        /** Those of `all` that aren't any of the phone's own captures (`here`: their projects), newest first. */
        fun notOnPhone(all: List<SentCapture>, here: Collection<String?>): List<SentCapture> {
            val have = here.filterNotNull().toSet()
            return all.filter { it.id !in have }.sortedByDescending { it.created }
        }
    }
}

/** /api/account/projects, as the apps read it. */
@Serializable
data class AccountProjects(val projects: List<SentCapture> = emptyList())
