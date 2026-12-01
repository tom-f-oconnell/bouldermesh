package sh.boulderme.core

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.sqrt
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer

/**
 * A hold of a gym's library as the server gives it to a phone (its /api/gyms/<gym>/library: app/FORMAT.md): the radius
 * of a circle as big as its footprint on the wall, how far it stands out, the colours it's been seen in (CIELAB) and
 * whether the library knows it all round (`full`: from a capture that photographed every side of it).
 */
@Serializable
data class LibraryHold(val id: String, val kind: String = "hold", @SerialName("r_m") val rM: Double = 0.0, @SerialName("h_m") val hM: Double = 0.0,
                       val full: Boolean = false, val labs: List<List<Double>> = emptyList())

/** A gym's library, for a phone. */
@Serializable
data class LibraryPack(val v: Int = 1, val gym: String? = null, val name: String? = null, val holds: List<LibraryHold> = emptyList())

/** The gym a place is in, as the server answers /api/gyms/near: `library` is where its library is, `m` how far its middle is. */
@Serializable
data class NearGym(val id: String, val name: String = "", val m: Double? = null, val holds: Int = 0, val full: Int = 0, val library: String? = null)

@Serializable
data class NearGymAnswer(val gym: NearGym? = null, @SerialName("radius_m") val radiusM: Double? = null)

/**
 * A gym's hold library on the phone, to tell a hold found in a capture from one that's new to the gym.
 *
 * A phone sees a hold as a patch of colour of some size, a few metres off; the server tells holds apart by their shape,
 * once the capture is meshed. So this is only a first look: a hold counts as known if the library has one of its colour
 * and about its size that it knows all round, and as new otherwise. It errs towards new, which costs a few photos; a
 * hold wrongly taken as known is caught by the server, which keeps it to be photographed next time.
 */
class HoldLibrary(val pack: LibraryPack) {
    val size: Int get() = pack.holds.size
    val full: Int get() = pack.holds.count { it.full }

    /**
     * The library's hold that a patch of colour (l, a, b: CIELAB) on a hold about `rM` in radius could be: one known all
     * round, of that colour (COLOUR_*) and within SIZE_RATIO of that size; the nearest in size, or null.
     */
    fun known(l: Double, a: Double, b: Double, rM: Double): LibraryHold? = pack.holds.filter { h ->
        h.full && h.rM > 0 && rM > 0 && maxOf(h.rM, rM) / minOf(h.rM, rM) <= SIZE_RATIO && h.labs.any { it.size == 3 && alike(it[0], it[1], it[2], l, a, b) }
    }.minByOrNull { abs(kotlin.math.ln(it.rM / rM)) }

    companion object {
        const val SIZE_RATIO = 1.7      // a patch's size is rough: seen from one side it's smaller than the hold's footprint
        const val HUE_DEG = 18.0        // colourful holds: within this of the library's hue,
        const val CHROMA_RATIO = 2.2    // this of how colourful it is,
        const val L_APART = 35.0        // and this of how bright: chalk and shade change that a lot
        const val GREY_L_APART = 14.0   // grey, black and white ones: this near in brightness

        /** Whether two colours could be one hold's, in two photos' light. */
        fun alike(l1: Double, a1: Double, b1: Double, l2: Double, a2: Double, b2: Double): Boolean {
            val c1 = hypot(a1, b1); val c2 = hypot(a2, b2)
            val grey1 = c1 < Blobs.C_MIN; val grey2 = c2 < Blobs.C_MIN
            if (grey1 != grey2) return false
            if (grey1) return abs(l1 - l2) <= GREY_L_APART
            var dh = abs(atan2(b1, a1) - atan2(b2, a2)) * 180 / PI
            if (dh > 180) dh = 360 - dh
            return dh <= HUE_DEG && maxOf(c1, c2) / minOf(c1, c2) <= CHROMA_RATIO && abs(l1 - l2) <= L_APART
        }

        /** Reads a library as the server sends it; null if it isn't one. */
        fun parse(text: String?): HoldLibrary? = text?.let { runCatching { Plan.json.decodeFromString(LibraryPack.serializer(), it) }.getOrNull() }?.let { HoldLibrary(it) }

        /** Reads the server's answer about the gym a place is in; null if there's none there, or it isn't an answer. */
        fun near(text: String?): NearGym? = text?.let { runCatching { Plan.json.decodeFromString(NearGymAnswer.serializer(), it) }.getOrNull() }?.gym
    }
}

/** A gym's library as a phone keeps it from one capture to the next, for when there's no signal: the gym, where it was asked about from, and what came. */
@Serializable
data class KeptLibrary(val id: String, val name: String = "", val lat: Double, val lng: Double, val pack: LibraryPack, val at: Double = 0.0)

/** The gyms' libraries a phone keeps (KeptLibrary), as its store has them: text, the newest KEEP_MOST. */
object KeptLibraries {
    const val RADIUS_M = 402.0      // as the server's: a kept library is a place's if it was got within this of it
    const val KEEP_MOST = 6

    fun parse(text: String?): List<KeptLibrary> = text?.let { runCatching { Plan.json.decodeFromString(ListSerializer(KeptLibrary.serializer()), it) }.getOrNull() } ?: emptyList()
    fun write(kept: List<KeptLibrary>): String = Plan.json.encodeToString(ListSerializer(KeptLibrary.serializer()), kept)

    /** Those kept with one more, in place of that gym's from before. */
    fun with(kept: List<KeptLibrary>, one: KeptLibrary): List<KeptLibrary> = (kept.filter { it.id != one.id } + one).sortedByDescending { it.at }.take(KEEP_MOST)

    /** The kept library of the gym a place is in: the nearest got within RADIUS_M of it. */
    fun near(kept: List<KeptLibrary>, lat: Double, lng: Double): KeptLibrary? =
        kept.map { it to metres(lat, lng, it.lat, it.lng) }.filter { it.second <= RADIUS_M }.minByOrNull { it.second }?.first

    /** How far apart two places are, over the ground. */
    fun metres(lat1: Double, lng1: Double, lat2: Double, lng2: Double): Double {
        val p1 = lat1 * PI / 180; val p2 = lat2 * PI / 180
        val a = kotlin.math.sin((p2 - p1) / 2).let { it * it } + kotlin.math.cos(p1) * kotlin.math.cos(p2) * kotlin.math.sin((lng2 - lng1) * PI / 360).let { it * it }
        return 2 * 6371008.8 * kotlin.math.asin(minOf(1.0, sqrt(a)))
    }
}

/**
 * The wall just round a spot, as the points the phone tracks have it: the unit normal of the plane most of those
 * within `reach` of the spot are near, facing `towards` (where the phone is). Null with too few points, or with no one
 * wall to speak of there (a corner, clutter): a gym's wall is flat panels, and a hold's sides are told by it.
 *
 * On the first real capture of a hold (a Pixel 6, Nov 2026) the points within reach were spread 10 cm either side of the
 * wall (each is kept as first seen, some from across the room), half of them on holds; this was 8 or 9 degrees from the
 * wall its mesh then gave.
 */
fun wallNormal(points: Collection<Vec3>, at: Vec3, towards: Vec3, reach: Double = 0.45, least: Int = 14): Vec3? {
    val near = points.filter { it.distance(at) <= reach }
    if (near.size < least) return null
    val wall = planeOf(near) ?: return null
    if (wall.on < maxOf(6.0, ON_LEAST * near.size) || wall.across < 1e-4 || sqrt(wall.across) < 2 * wall.thick) return null
    // a corner isn't a wall: the points off it making about as good a plane of their own, at an angle to it
    val other = planeOf(near.filter { abs((it - wall.mid) dot wall.n) > BAND_M })
    if (other != null && other.on >= OTHER_SHARE * wall.on && angleDeg(other.n, wall.n).let { it > CORNER_DEG && it < 180 - CORNER_DEG }) return null
    return if ((towards - at) dot wall.n >= 0) wall.n else -wall.n
}

/** A plane among points: its normal, a point on it, how many of the points are within BAND_M of it, how far those stray from it (RMS), and their spread across it the narrower way. */
private class Plane(val n: Vec3, val mid: Vec3, val on: Int, val thick: Double, val across: Double)

/** The plane through the middle of points that they stray least from, by their spread's two widest directions; null if they don't say. */
private fun fitted(on: List<Vec3>): Plane? {
    if (on.size < 6) return null
    var m = Vec3.ZERO
    for (p in on) m += p
    m = m / on.size.toDouble()
    val c = DoubleArray(9)
    for (p in on) {
        val d = doubleArrayOf(p.x - m.x, p.y - m.y, p.z - m.z)
        for (i in 0..2) for (j in 0..2) c[3 * i + j] += d[i] * d[j] / on.size
    }
    fun through(v: Vec3) = Vec3(c[0] * v.x + c[1] * v.y + c[2] * v.z, c[3] * v.x + c[4] * v.y + c[5] * v.z, c[6] * v.x + c[7] * v.y + c[8] * v.z)
    // each widest direction by multiplying a direction through the spread until it settles; the second from another
    // start, as points spread evenly both ways across a plane (made-up ones are) leave the first as its own start
    // flattened onto it, and the same start with that taken off is nothing
    fun widest(square: Vec3?): Pair<Vec3, Double> {
        var v = if (square == null) Vec3(0.61, 0.53, 0.59) else Vec3(0.37, -0.71, 0.6)
        var size = 0.0
        repeat(40) {
            if (square != null) v -= square * (v dot square)
            val w = through(v)
            size = w.norm
            if (size < 1e-15) return v.unit() to 0.0
            v = w / size
        }
        return v to size
    }
    val along = widest(null).first
    val (second, across) = widest(along)
    val n = (along cross second).unit()
    if (n.norm < 0.5) return null
    return Plane(n, m, on.size, sqrt(maxOf(0.0, n dot through(n))), across)
}

/** A plane fitted again to the points within each of `bands` of it in turn, and how many are within the last of where it ends. */
private fun closedIn(pts: List<Vec3>, from: Vec3, normal: Vec3, bands: List<Double>): Plane? {
    var mid = from; var n = normal
    var fit: Plane? = null
    for (b in bands) {
        fit = fitted(pts.filter { abs((it - mid) dot n) <= b }) ?: return null
        mid = fit.mid; n = fit.n
    }
    val f = fit ?: return null
    return Plane(f.n, f.mid, pts.count { abs((it - f.mid) dot f.n) <= bands.last() }, f.thick, f.across)
}

/**
 * The plane most of the points are within BAND_M of. From the plane through them all, closed in on those nearest it:
 * on a wall with holds, that's the wall. At a corner it's neither wall but a plane between them, so planes through
 * three of the points at a time are tried too, and the one with most points near it is taken instead where it has
 * clearly more (BETTER) once fitted to them. Null with too few points for one.
 */
private fun planeOf(pts: List<Vec3>): Plane? {
    val whole = fitted(pts) ?: return null
    var best = closedIn(pts, whole.mid, whole.n, listOf(2 * BAND_M, BAND_M))
    var seed = 0x2545F491L      // the same tries every time, so that the same points give the same wall
    fun pick(): Vec3 { seed = seed * 6364136223846793005L + 1442695040888963407L; return pts[((seed ushr 33) % pts.size).toInt()] }
    var most = 0; var by: Pair<Vec3, Vec3>? = null
    repeat(PLANE_TRIES) {
        val a = pick(); val cross = (pick() - a) cross (pick() - a)
        if (cross.norm < 1e-3) return@repeat        // three too near one line to say
        val n = cross.unit()
        val on = pts.count { abs((it - a) dot n) <= BAND_M }
        if (on > most) { most = on; by = a to n }
    }
    by?.let { (a, n) -> closedIn(pts, a, n, listOf(BAND_M, BAND_M)) }?.let { tried -> if (best.let { it == null || tried.on >= BETTER * it.on }) best = tried }
    return best
}

private const val BAND_M = 0.03         // a point within this of a plane is on it: tracked points on a wall are a centimetre or three off it
private const val ON_LEAST = 0.2        // a wall has this share of the points near on it, whatever holds stand out from it,
private const val OTHER_SHARE = 0.5     // and no other plane at more than CORNER_DEG to it with this share of as many: that's a corner
private const val CORNER_DEG = 30.0
private const val PLANE_TRIES = 160     // planes through three points tried for the one with most points on it,
private const val BETTER = 1.25         // taken where it has this many times as many on it as the one closed in on from them all
