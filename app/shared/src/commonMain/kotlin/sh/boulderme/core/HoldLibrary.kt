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
 * The wall just round a spot, as the points the phone tracks have it: the unit normal of the plane nearest those
 * within `reach` of the spot, facing `towards` (where the phone is). Null with too few points, or points that aren't
 * flat enough to say (a corner, clutter): a gym's wall is flat panels, and a hold's sides are told by it.
 */
fun wallNormal(points: Collection<Vec3>, at: Vec3, towards: Vec3, reach: Double = 0.45, least: Int = 14): Vec3? {
    val near = points.filter { it.distance(at) <= reach }
    if (near.size < least) return null
    var mid = Vec3.ZERO
    for (p in near) mid += p
    mid = mid / near.size.toDouble()
    // their spread, and its two widest directions (each by multiplying a direction through it until it settles): the
    // plane's normal is square to both
    val c = DoubleArray(9)
    for (p in near) {
        val d = doubleArrayOf(p.x - mid.x, p.y - mid.y, p.z - mid.z)
        for (i in 0..2) for (j in 0..2) c[3 * i + j] += d[i] * d[j] / near.size
    }
    fun through(v: Vec3) = Vec3(c[0] * v.x + c[1] * v.y + c[2] * v.z, c[3] * v.x + c[4] * v.y + c[5] * v.z, c[6] * v.x + c[7] * v.y + c[8] * v.z)
    fun widest(square: Vec3?): Pair<Vec3, Double> {
        var v = Vec3(0.61, 0.53, 0.59)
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
    val first = widest(null).first
    val (second, across) = widest(first)
    val n = (first cross second).unit()
    val thick = sqrt(maxOf(0.0, n dot through(n)))      // how far the points stray from the plane, RMS
    if (n.norm < 0.5 || across < 1e-4 || thick > FLAT_M || sqrt(across) < 2 * thick) return null
    return if ((towards - at) dot n >= 0) n else -n
}

private const val FLAT_M = 0.035        // tracked points are a centimetre or two off, and holds stand out from the wall: flatter than this is a wall
