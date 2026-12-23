package sh.boulderme.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** What goes into each photo's own file, in its EXIF UserComment after MARK (app/FORMAT.md; backend/phonedata.py reads it). */
@Serializable
data class ShotBlob(
    val v: Int = 1,
    val app: String,
    val device: String,
    val cap: String,
    val i: Int,
    val t: Double,
    val down: List<Double>? = null,
    @SerialName("down_src") val downSrc: String? = null,
    @SerialName("down_acc") val downAcc: List<Double>? = null,
    @SerialName("down_track") val downTrack: List<Double>? = null,
    @SerialName("down_exp") val downExp: Double? = null,    // with down_src "turn": how far off that turn's down likely is (Level.expectedDeg)
    val turn: Int = 0,                      // how far clockwise the sensor's picture was turned to store it upright
    val heading: Double? = null,
    @SerialName("heading_acc") val headingAcc: Double? = null,
    val gps: BlobGps? = null,
    val ar: BlobAr? = null,
    val k: BlobLens? = null,
    val exp: BlobExposure? = null,
    val q: BlobQuality? = null,
    val ref: String? = null,                // "id1-card": a bank card lies flat on the rock in it, for size; of which hold (ref_hold)
    @SerialName("ref_hold") val refHold: String? = null,
    val still: Int? = null,                 // 1: a full-size still, where the phone's other photos are its tracking's frames
    @SerialName("k_src") val kSrc: String? = null,      // "derived": its lens (k) was worked out from the tracking camera's, not given
    val feat: BlobFeat? = null,             // whether it looks likely to match the photos near it (Features): for warnings and tuning only
    val lic: String? = null,                // the licence it's given under, and who to credit
    val by: String? = null,
) {
    /** As it goes into the photo: plain ASCII, so that whatever writes the EXIF keeps it a byte a character. */
    fun userComment(): String = MARK + ascii(Plan.json.encodeToString(serializer(), this))

    companion object {
        const val MARK = "BMSH1:"

        /** JSON with every character past ASCII written as its escape (they're only ever inside its strings). */
        internal fun ascii(json: String): String = if (json.all { it.code < 128 }) json else buildString {
            for (c in json) if (c.code < 128) append(c) else append("\\u").append(c.code.toString(16).padStart(4, '0'))
        }
    }
}

@Serializable data class BlobGps(val lat: Double, val lng: Double, val alt: Double? = null, val acc: Double, val age: Double)
@Serializable data class BlobAr(val s: String, val p: List<Double>, val q: List<Double>, val track: String = "normal",
                                val span: BlobSpan? = null, val paused: Int? = null)
/**
 * A photo's corners (n), the photos near it it was matched against (tried) and the most matches it shares with one of
 * them that agree with the tracking (best, with `to`); and the points the phone's tracking was following as it was taken
 * (ar_pts) and those it had found, all told, in what the photo shows (ar_cells, one to each 5 cm).
 */
@Serializable data class BlobFeat(val n: Int, val tried: Int = 0, val best: Int? = null, val to: String? = null,
                                  @SerialName("ar_pts") val arPts: Int? = null, @SerialName("ar_cells") val arCells: Int? = null)

/** A full-size still's pose is the tracking's either side of it: how long apart those were, and how far the phone moved and turned between. */
@Serializable data class BlobSpan(@SerialName("dt_s") val dtS: Double, @SerialName("moved_m") val movedM: Double, @SerialName("turned_deg") val turnedDeg: Double)
@Serializable data class BlobLens(val fx: Double, val fy: Double, val cx: Double, val cy: Double, val w: Int, val h: Int)
@Serializable data class BlobExposure(val t: Double? = null, val iso: Double? = null, @SerialName("focus_m") val focusM: Double? = null)
@Serializable data class BlobQuality(val sharp: Double? = null, @SerialName("blur_px") val blurPx: Double, @SerialName("clip_hi") val clipHi: Double? = null,
                                     @SerialName("clip_lo") val clipLo: Double? = null, val ok: Boolean,
                                     @SerialName("clip_mid") val clipMid: Double? = null)     // clip_hi of the picture's middle alone

/** A photo in a capture's record: its file, its readings, the verdict on it and the targets it helped. */
@Serializable
data class ShotRecord(val name: String, val blob: ShotBlob, val kept: Boolean, val why: List<String> = emptyList(),
                      val notes: List<String> = emptyList(), val helped: List<String> = emptyList())

/**
 * What a capture got of a hold: its finest view (mm of rock a pixel), the directions that count of those it needs, and
 * for one wanted in detail the sides it has close views from of those wanted, the photos from further off that tie
 * them in, and whether one has a card beside it. `ids`: which holds of the mesh's sets of beta it is; p: where, in the
 * mesh's coordinates; r_m: how far round it was wanted in detail.
 */
@Serializable
data class RecordHold(
    val target: String, val ids: List<String> = emptyList(), val p: List<Double> = emptyList(), @SerialName("r_m") val rM: Double? = null,
    @SerialName("gsd_mm") val gsdMm: Double? = null, val views: Int = 0, @SerialName("views_of") val viewsOf: Int = 0,
    val sides: List<String> = emptyList(), @SerialName("sides_of") val sidesOf: List<String> = emptyList(),
    val ties: Int = 0, @SerialName("ties_of") val tiesOf: Int = 0, val card: Boolean = false, val done: Boolean = false,
)

/** The set of beta a capture was for, and what it got of each of its holds. */
// sets, left: for the phone's FOCUS set (BetaDrafts.focused()), the sets chosen and the holds (targets) of theirs left out
@Serializable data class RecordDetail(val set: String, val holds: List<RecordHold>, val sets: List<String> = emptyList(), val left: List<String> = emptyList())

/**
 * A frame for the scenery round the rock (SceneryWalk, PanoTurn), not for its mesh: its file (in the capture's
 * scenery/, never with its photos), "walk" or "pano", when, where the tracking had it (ar, as a photo's: for the
 * picture as stored, turned by `turn`), its lens (k), how sharp it was and how much the phone's turning smeared it, and
 * which way down was in it as a photo's is (down, down_src "turn" or "ar", down_exp). For the scenery alone (mode
 * "splat"), blink: the last of its spell's blinks before it, if any (CaptureRecord.blinks). hand: it was asked for by hand,
 * with Take on the walk.
 */
@Serializable
data class SceneryShot(val name: String, val kind: String, val t: Double, val ar: BlobAr, val k: BlobLens, val turn: Int = 0,
                       val sharp: Double? = null, @SerialName("blur_px") val blurPx: Double? = null,
                       val down: List<Double>? = null, @SerialName("down_src") val downSrc: String? = null, @SerialName("down_exp") val downExp: Double? = null,
                       val blink: SceneryBlink? = null, val hand: Boolean = false)

/** A frame taken after its spell of tracking blinked: n, how many blinks of that spell came before it; after_s, how long after the last it was taken. */
@Serializable data class SceneryBlink(val n: Int, @SerialName("after_s") val afterS: Double)

/** A whole capture, as sent to the server beside its photos (POST /api/projects/<id>/capture). */
@Serializable
data class CaptureRecord(
    val v: Int = 14,                        // 2: plan, level, down_agree_deg; `ar.s` changes when tracking was lost and came back; accel_bias gone
                                            // 3: detail, licence, credit; a photo's ref, still, ar.span
                                            // 4: scenery
                                            // 5: marked
                                            // 6: levels (each turn on the spot, with its spell) in place of level
                                            // 7: gym
                                            // 8: checked
                                            // 9: mode "holds"; gym.all, gym.library; a gym hold's lab and lib
                                            // 11: gym.sweep, gym.cells (a gym capture with no tapping)
                                            // 10: a gym hold's sides, sides_of, sides_out, views, front, front_from, gsd_mm; gym.others; a capture of holds sends only those tapped or kept
                                            // 12: mode "splat", splat
                                            // 13: blinks; a scenery frame's blink (mode "splat")
                                            // 14: a scenery frame's hand
    val id: String,
    val app: String,
    val device: String,
    val mesh: String? = null,
    val climbs: List<String> = emptyList(),
    val plan: RecordPlan? = null,           // which plan of that mesh the capture went by
    val started: Double,
    val ended: Double,
    val mode: String,                       // "plan" (guided by a mesh there already was), "orbit" (a rock with none), "holds"
                                            // (holds of a gym's, each photographed from every side for its library: no mesh, no turn on the spot),
                                            // or "splat" (the site owner's: the scenery alone, the turn and the walk round, no photos, never meshed)
    val fit: RecordFit? = null,
    val place: RecordPlace? = null,
    val calibration: RecordCalibration? = null,
    val levels: List<RecordLevel> = emptyList(),    // each turn on the spot that found down, in the world of its spell (s)
    val level: RecordLevel? = null,                 // before v 6: the one turn, in the first spell; read, never written
    @SerialName("down_agree_deg") val downAgreeDeg: Double? = null,
    val skipped: Map<String, String> = emptyMap(),
    val progress: RecordProgress? = null,
    val detail: RecordDetail? = null,       // the set of beta it was for, if one was chosen
    val licence: String? = null,            // what its photos are given under by whoever took them, and who to credit
    val credit: String? = null,
    val shots: List<ShotRecord>,
    val scenery: List<SceneryShot> = emptyList(),   // frames of what's around the rock, for the site's backdrop
    val marked: List<RecordMarked> = emptyList(),   // holds marked on the phone, to add to the mesh as a set of beta
    val gym: RecordGym? = null,             // a gym climb's, found by their colour: its holds are in marked too
    val checked: List<String> = emptyList(),    // holds of marked the app found (not tapped), kept by the uploader looking them over (HoldReview)
    val splat: RecordSplat? = null,         // mode "splat": the middle its walk went round
    val blinks: List<RecordBlink> = emptyList(),    // mode "splat": each time its tracking blinked, its world kept
) {
    fun json(): String = Plan.json.encodeToString(serializer(), this)
}

/**
 * A capture of the scenery alone's middle (mode "splat"): where it was tapped (centre), in the world of the phone's
 * tracking in spell `s`, about how far its sides are from that (rock_m), and how far out the walk round it went (ring_m).
 */
@Serializable data class RecordSplat(val centre: List<Double>, @SerialName("rock_m") val rockM: Double, @SerialName("ring_m") val ringM: Double, val s: String? = null)

/**
 * A blink of a capture of the scenery alone's tracking (lost for under CaptureFlow.LOST_S, lost_s): its world kept, as
 * no photos tie another spell's, though places in it may have jumped. t: when it came back, in spell s; moved_m and
 * turned_deg: from where the phone was last tracked before it to where it was first after (its walking in that time too).
 */
@Serializable data class RecordBlink(val t: Double, val s: String? = null, @SerialName("lost_s") val lostS: Double,
                                     @SerialName("moved_m") val movedM: Double? = null, @SerialName("turned_deg") val turnedDeg: Double? = null)

/**
 * A hold marked on the phone (its target or spot `id`): where it was tapped (p), in the world of the phone's tracking in
 * spell `s` (as a photo's ar.s, null if no photo was taken), which the server ties to its mesh by the photos of that
 * spell it placed; and, with a mesh to go by, where in that mesh's coordinates the phone's fit put it (m).
 */
@Serializable data class RecordMarked(val id: String, val s: String?, val p: List<Double>, val m: List<Double>? = null)

/**
 * A gym climb captured by its holds' colour (Gym): what the colour was called and drawn in, how widely it was taken
 * (tolerance), which finder's patches counted, the colours of the holds tapped as being of it (CIELAB), the holds found
 * (in the world of the spell the last photo was in; `picked` if tapped), and how many patches each finder found in all.
 */
@Serializable data class RecordGym(val name: String, val rgb: String, val tolerance: Double, val finder: String, val tapped: List<List<Double>>,
                                   val holds: List<RecordGymHold>, @SerialName("colour_blobs") val colourBlobs: Int, @SerialName("model_blobs") val modelBlobs: Int,
                                   val all: Int? = null,                // 1: holds of every colour (a capture to add holds: mode "holds"); name is then "any"
                                   val others: Int? = null,             // 1: of every colour, with the others in the photos found too (else only those tapped)
                                   val library: RecordLibrary? = null,  // the gym's library the phone had, if it had one
                                   val sweep: String? = null,           // v 11: a capture with no tapping: "climb" or "wall" (Sweep); name is then "any", no holds
                                   val cells: RecordCells? = null)      // and what it framed
/** A gym capture with no tapping's section of wall: how many cells it was cut into, how many were photographed from enough directions, how far apart, which way it faced. */
@Serializable data class RecordCells(val n: Int, val done: Int, @SerialName("cell_m") val cellM: Double, val normal: List<Double>? = null)
/** A hold found: where, how far round, in how many photos; `picked` if tapped; its colour (CIELAB) and the library's hold it was taken to be (v 9). */
@Serializable data class RecordGymHold(val id: String, val p: List<Double>, @SerialName("r_m") val rM: Double, val photos: Int, val picked: Int? = null,
                                       val lab: List<Double>? = null, val lib: String? = null,
                                       // what the capture got of it (v 10): the sides it has close views from, of those wanted (none wanted: any few
                                       // directions did); how many photos had it in view; which way it was taken to face, by the wall
                                       // round it ("wall") or its first close photo ("view"); and its finest view
                                       val sides: List<String>? = null, @SerialName("sides_of") val sidesOf: List<String>? = null,
                                       @SerialName("sides_out") val sidesOut: List<String>? = null,      // those left out on the phone (Can't get that side)
                                       val views: Int? = null,
                                       val front: List<Double>? = null, @SerialName("front_from") val frontFrom: String? = null,
                                       @SerialName("gsd_mm") val gsdMm: Double? = null)
/** The gym's library as the phone had it during a capture: its gym, how many holds, how many known all round, and whether only new holds were asked for. */
@Serializable data class RecordLibrary(val gym: String? = null, val holds: Int = 0, val full: Int = 0, @SerialName("new_only") val newOnly: Int? = null)

/** The plan a capture went by: what it was made from (its key), when, and its guide. A mesh's frame can change between a plan's download and a capture's upload. */
@Serializable data class RecordPlan(val key: String, val made: Double, val guide: String)

/** How the mesh was lined up with the world: metres a unit, how far off level it turned out, and how well it fitted. */
@Serializable
data class RecordFit(val scale: Double, val rot: List<Double>, val shift: List<Double>, @SerialName("tilt_deg") val tiltDeg: Double,
                     val taps: Int, val matched: Int? = null, @SerialName("rms_m") val rmsM: Double? = null)

@Serializable data class RecordPlace(val lat: Double, val lng: Double, val alt: Double? = null, @SerialName("acc_m") val accM: Double, val n: Int, val seconds: Double)
/**
 * Which way is down, as a turn on the spot found it (Level): in the world of the tracking's spell `s` (as a photo's
 * ar.s) and only there, with how far the tracking's own was off, how well the turn's directions agreed, and how far off
 * it likely is (expected_deg; null before v 6, as are the rest after samples).
 */
@Serializable data class RecordLevel(val down: List<Double>, @SerialName("tilt_deg") val tiltDeg: Double, val offset: List<Double>, @SerialName("offset_deg") val offsetDeg: Double,
                                     @SerialName("spread_deg") val spreadDeg: Double, val sectors: Int, val samples: Int, val s: String? = null,
                                     @SerialName("expected_deg") val expectedDeg: Double? = null, @SerialName("axis_tilt_deg") val axisTiltDeg: Double? = null,
                                     val gravity: Double? = null, @SerialName("force_mean") val forceMean: Double? = null,
                                     @SerialName("limit_deg") val limitDeg: Double? = null,
                                     @SerialName("from_s") val fromS: String? = null)     // carried over a blink of the tracking from that spell's turn
@Serializable data class RecordCalibration(@SerialName("mag_offset") val magOffset: List<Double>? = null,
                                           @SerialName("mag_field_ut") val magFieldUt: Double? = null, @SerialName("mag_rms_ut") val magRmsUt: Double? = null)
@Serializable data class RecordProgress(val total: Int, val done: Int, val skipped: Int, val holds: Int, @SerialName("holds_done") val holdsDone: Int)
