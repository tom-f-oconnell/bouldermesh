package sh.boulderme.core

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.floor
import kotlin.math.hypot

/**
 * Capturing a rock there's no mesh of yet, as one lap of stops round it: at each, feet planted, photos fanned across
 * it and up and down (some with the phone held high, some low), closeups from there too; then a step along, about a
 * metre, and the same again, on round to past where it began.
 *
 * What The Crack V4's capture showed (Dec 3, 2026; 907 photos, every pair matched): photos match whenever they see the
 * same rock from within about 30 degrees, so what joins it up is how big each step between stops is, and corners: the
 * two weak links in it were a 2.2 m step with a 36 degree turn, and close stops in a tight spot. Photos from much the
 * same place and direction add little but matching time (1,812 of its pairs were under 15 cm apart, near-duplicates).
 *
 * So a photo is worth taking (useful()) from a new stop, or at a stop when it looks somewhere none of the stop's has
 * (VIEW_DEG round, or MOVE_M away), up to STOP_ENOUGH; and after a big step (bigStep()), one on the way. The hint says
 * what's next in a few words, and nudges where joining up is in doubt: a big step, a stop all closeups with nothing
 * from further back, a stop whose first photos don't match the last stop's (weakJoin, from the phone's own matching).
 *
 * Places are in the phone's tracking's world, and only comparable within one spell of it (newSpell()): the stops of
 * earlier spells are counted, and drawn no more.
 */
class Lap {
    class Photo(val p: Vec3, val f: Vec3, val depthM: Double?)
    class Stop { val photos = ArrayList<Photo>()
        /** Where the phone stood: the middle of its photos' places, on the ground's plane. */
        val at: Vec3 get() = photos.fold(Vec3.ZERO) { a, ph -> a + ph.p } / photos.size.toDouble()
    }

    val stops = ArrayList<Stop>()           // this spell's
    private var earlier = 0                 // stops of earlier spells
    private var earlierPhotos = 0
    private var last: Photo? = null
    /** The stop now being photographed from has photos, and none of its first few matched the last stop's: it may not join up. */
    var weakJoin = false
        private set
    private var centreFor = -1
    private var centreAt: Vec3? = null

    val stopCount: Int get() = earlier + stops.size
    val photoCount: Int get() = earlierPhotos + stops.sumOf { it.photos.size }

    /** The tracking lost its place, and its world may have moved: places from now on aren't compared with those before. */
    fun newSpell() {
        earlier += stops.size; earlierPhotos += stops.sumOf { it.photos.size }
        stops.clear(); last = null; weakJoin = false; centreFor = -1; centreAt = null
    }

    private fun flat(a: Vec3, b: Vec3) = hypot(a.x - b.x, a.z - b.z)
    private fun heading(v: Vec3) = atan2(v.x, v.z) * 180 / PI
    private fun turned(a: Vec3, b: Vec3): Double { val d = abs(heading(a) - heading(b)) % 360; return if (d > 180) 360 - d else d }

    /** The stop a photo from `p` would be of: the latest, if it's within STOP_M; else null (a new one). */
    fun stopAt(p: Vec3): Stop? = stops.lastOrNull()?.takeIf { flat(it.at, p) <= STOP_M }

    /** Whether the phone has gone a big step from the last photo without another: one on the way is worth having. */
    fun bigStep(pose: CameraPose): Boolean {
        val was = last ?: return false
        val d = flat(was.p, pose.centre)
        return d >= BIG_STEP_M || (d >= TURN_STEP_M && turned(was.f, pose.forward) >= BIG_TURN_DEG)
    }

    /** Whether a photo from here adds anything. */
    fun useful(pose: CameraPose): Boolean {
        if (bigStep(pose)) return true
        val s = stopAt(pose.centre) ?: return true
        if (s.photos.size >= STOP_ENOUGH) return false
        return s.photos.none { angleDeg(it.f, pose.forward) < VIEW_DEG && it.p.distance(pose.centre) < MOVE_M }
    }

    /** Counts a photo kept. `depthM`: how far off what it shows is (the tracked points in it), if known. */
    fun add(pose: CameraPose, depthM: Double?) {
        val s = stopAt(pose.centre) ?: Stop().also { stops.add(it); weakJoin = false }
        s.photos.add(Photo(pose.centre, pose.forward, depthM))
        last = s.photos.last()
    }

    /**
     * Whether a photo from `pose` is among the first JOIN_FIRST of a stop after another: those to match against the
     * last stop's, for whether the two join up. That stop's place, or null.
     */
    fun joinFrom(pose: CameraPose): Vec3? {
        val now = stopAt(pose.centre)
        val prev = if (now == null) stops.lastOrNull() else stops.getOrNull(stops.size - 2)
        if (prev == null || (now != null && now.photos.size >= JOIN_FIRST)) return null
        return prev.at
    }

    /** What the matching of a stop's first photos against the last stop's found: whether the best had enough. */
    fun joined(ok: Boolean) { if (ok) weakJoin = false else if (stops.lastOrNull()?.photos?.size == 1) weakJoin = true }

    /** The middle of the rock, as where the photos look: the point nearest their rays, on the ground's plane. */
    fun centre(): Vec3? {
        val all = stops.flatMap { it.photos }
        if (all.size == centreFor) return centreAt
        centreFor = all.size
        if (all.size < CENTRE_FROM) { centreAt = all.firstOrNull()?.let { it.p + Vec3(it.f.x, 0.0, it.f.z).unit() * ROCK_GUESS_M }; return centreAt }
        var a = 0.0; var b = 0.0; var c = 0.0; var bx = 0.0; var bz = 0.0
        for (ph in all) {
            val d = Vec3(ph.f.x, 0.0, ph.f.z).unit()
            if (d.norm < 0.5) continue      // straight up or down: no way across
            // (I - d d^T) in x, z
            val m11 = 1 - d.x * d.x; val m12 = -d.x * d.z; val m22 = 1 - d.z * d.z
            a += m11; b += m12; c += m22
            bx += m11 * ph.p.x + m12 * ph.p.z; bz += m12 * ph.p.x + m22 * ph.p.z
        }
        val det = a * c - b * b
        if (abs(det) < 1e-6 * (a * c + 1e-12)) return centreAt      // all looking one way: no crossing to go by
        val y = all.map { it.p.y }.sorted()[all.size / 2]
        centreAt = Vec3((c * bx - b * bz) / det, y, (a * bz - b * bx) / det)
        return centreAt
    }

    /** Which of SECTORS directions round the rock's middle have a stop. */
    fun covered(): BooleanArray {
        val got = BooleanArray(SECTORS)
        val c = centre() ?: return got
        for (s in stops) got[sectorOf(s.at, c)] = true
        return got
    }

    private fun sectorOf(p: Vec3, c: Vec3): Int {
        val a = (atan2(p.x - c.x, p.z - c.z) + 2 * PI) % (2 * PI)
        return floor(a / (2 * PI / SECTORS)).toInt().coerceIn(0, SECTORS - 1)
    }

    /** Whether the lap is round: back near the first stop, with photos from all but a few directions. */
    fun closed(at: Vec3): Boolean = stops.size >= 4 && flat(stops.first().at, at) <= CLOSE_M && covered().count { it } >= SECTORS - GAPS_OK

    /** What's left of a lap, for Finish to say: null if it's round, or nothing's been taken. */
    fun unfinished(): String? {
        if (stops.isEmpty()) return null
        val gaps = covered().count { !it }
        if (gaps <= GAPS_OK) return null
        return "Not all the way round: nothing yet from $gaps of the $SECTORS directions round the rock (the map's gaps)"
    }

    /** What to do next, standing at `pose`; null where nothing of the lap's own is to say. */
    fun hint(pose: CameraPose): Hint {
        if (stops.isEmpty()) return Hint(Hint.Kind.SHOOT, "Hold still")
        if (bigStep(pose)) return Hint(Hint.Kind.SHOOT, "Big step: hold still for one on the way")
        val s = stopAt(pose.centre)
        if (s == null) return Hint(Hint.Kind.SHOOT, if (closed(pose.centre)) "Back where you began: a few more here, then Finish" else "Hold still")
        if (useful(pose)) return Hint(Hint.Kind.SHOOT, "Hold still")
        val near = s.photos.mapNotNull { it.depthM }
        if (near.size >= CLOSE_SHOTS && near.count { it < CLOSE_DEPTH_M } >= CLOSE_SHOTS && near.none { it >= near.min() * BACK_RATIO })
            return Hint(Hint.Kind.GO, "One from a step back")
        if (weakJoin) return Hint(Hint.Kind.GO, "This spot may not join the last: one from between them")
        if (s.photos.size >= STOP_ENOUGH) return Hint(Hint.Kind.GO, if (closed(pose.centre)) "Back where you began. Finish?" else "Got this spot. Step along about ${Units.aMetre()}")
        return Hint(Hint.Kind.ANGLE, "More of the rock from here: across it, high and low")
    }

    /** What the map shows: this spell's stops and the phone, about the rock's middle, on the ground's plane. */
    fun map(pose: CameraPose): LapMap {
        val c = centre()
        val got = covered()
        return LapMap(stops.map { LapMap.Stop(it.at.x, it.at.z, it.photos.size) }, pose.centre.x, pose.centre.z,
            Vec3(pose.forward.x, 0.0, pose.forward.z).unit().let { listOf(it.x, it.z) }, c?.let { listOf(it.x, it.z) },
            if (c == null) emptyList() else (0 until SECTORS).filter { !got[it] }, SECTORS)
    }

    companion object {
        const val STOP_M = 0.6              // photos within this of a stop's middle (across the ground) are of it
        const val STOP_ENOUGH = 10          // photos from one stop: more add little but matching time
        const val VIEW_DEG = 15.0           // at a stop, a photo this far round from any of its others is a new view
        const val MOVE_M = 0.25             // or this far from where they were taken (held high or low)
        const val BIG_STEP_M = 1.5          // a step this long with no photo on the way, or a shorter one, over TURN_STEP_M,
        const val TURN_STEP_M = 0.8         // with the phone turned BIG_TURN_DEG round (as at a corner): one on the way is asked for
        const val BIG_TURN_DEG = 30.0
        const val JOIN_FIRST = 2            // the first photos of a stop are matched against the last stop's
        const val CLOSE_SHOTS = 3           // a stop's photos all closeups (under CLOSE_DEPTH_M), none from BACK_RATIO times
        const val CLOSE_DEPTH_M = 1.0       // as far: those tie in poorly (25-39% of The Crack's under 1 m had under 5 good
        const val BACK_RATIO = 1.5          // matches with other stops, against 1-2% beyond 1.5 m)
        const val SECTORS = 12              // directions round the rock, for the map and whether the lap is round
        const val GAPS_OK = 1
        const val CLOSE_M = 1.5             // back this near the first stop
        const val CENTRE_FROM = 6           // photos before their rays say where the middle is: in front of the first till then
        const val ROCK_GUESS_M = 3.0
    }
}

/** A lap's map (Lap.map()), for the screen: stops, the phone and the rock's middle in the world's x, z (metres). */
data class LapMap(val stops: List<Stop>, val x: Double, val z: Double, val facing: List<Double>, val centre: List<Double>?,
                  val gaps: List<Int>, val sectors: Int) {
    data class Stop(val x: Double, val z: Double, val photos: Int)
    /** A point on the screen, in pixels from the box's top left. */
    data class At(val x: Double, val y: Double)
    /**
     * What to draw, in a box: each stop (where, and a radius by how many photos it has), the phone and the tip of a line
     * the way it faces, the rock's middle, and each gap as points along an arc round it (a ring of radius ringR).
     */
    class Drawn(val stops: List<Pair<At, Double>>, val phone: At, val tip: At, val centre: At?, val ringR: Double, val gaps: List<List<At>>)

    /** Where to draw it in a `w` by `h` box (pixels), turned so that the way the phone faces is up the screen. */
    fun drawn(w: Double, h: Double): Drawn {
        val fx = facing.getOrElse(0) { 0.0 }; val fz = facing.getOrElse(1) { 1.0 }
        val ox = centre?.get(0) ?: x; val oz = centre?.get(1) ?: z
        val far = (stops.map { hypot(it.x - ox, it.z - oz) } + hypot(x - ox, z - oz)).max().coerceAtLeast(MIN_SPAN_M)
        val k = 0.45 * minOf(w, h) / far
        // seen from above with +Y up: the phone's right is (-fz, fx); up the screen is the way it faces
        fun at(px: Double, pz: Double): At { val vx = px - ox; val vz = pz - oz; return At(w / 2 + k * (-vx * fz + vz * fx), h / 2 - k * (vx * fx + vz * fz)) }
        val ring = if (centre == null || stops.isEmpty()) 0.0 else stops.map { hypot(it.x - ox, it.z - oz) }.sorted()[stops.size / 2] * k
        val gapAt = gaps.map { g -> (0..ARC_POINTS).map { i ->
            val a = (g + i.toDouble() / ARC_POINTS) * 2 * PI / sectors
            at(ox + kotlin.math.sin(a) * ring / k, oz + kotlin.math.cos(a) * ring / k) } }
        val phone = at(x, z)
        return Drawn(stops.map { at(it.x, it.z) to (2.0 + kotlin.math.sqrt(it.photos.toDouble()) * 1.5) }, phone,
            At(phone.x, phone.y - 0.12 * minOf(w, h)), centre?.let { at(ox, oz) }, ring, if (ring > 0) gapAt else emptyList())
    }

    companion object {
        const val MIN_SPAN_M = 3.0      // the map shows at least this far round the middle
        const val ARC_POINTS = 6
    }
}
