package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

/** Where the drone said it was at a moment, by its own GPS: one line of the file it's kept in, to find a lost drone by. */
data class Fix(
    val wallMs: Long,           // the phone's clock, since 1970
    val lat: Double, val lng: Double,
    val heightM: Double,        // above where it took off
    val heading: Double, val vNorth: Double, val vEast: Double, val vUp: Double,
    val battery: Int, val satellites: Int, val flying: Boolean,
) {
    fun line(): String = listOf(wallMs, lat, lng, heightM, heading, vNorth, vEast, vUp, battery, satellites, if (flying) 1 else 0).joinToString(",")

    companion object {
        fun of(t: Telemetry, wallMs: Long): Fix? {
            val lat = t.lat ?: return null; val lng = t.lng ?: return null
            return Fix(wallMs, lat, lng, t.heightM, t.yawDeg, t.vNorth, t.vEast, t.vUp, t.battery, t.satellites, t.flying)
        }

        /** A line of the file; null for one cut short, as the last can be when the phone died writing it. */
        fun parse(line: String): Fix? {
            val f = line.trim().split(','); if (f.size != 11) return null
            return runCatching {
                Fix(f[0].toLong(), f[1].toDouble(), f[2].toDouble(), f[3].toDouble(), f[4].toDouble(), f[5].toDouble(), f[6].toDouble(), f[7].toDouble(),
                    f[8].toInt(), f[9].toInt(), when (f[10]) { "1" -> true; "0" -> false; else -> return null })
            }.getOrNull()?.takeIf { it.lat in -90.0..90.0 && it.lng in -180.0..180.0 }
        }
    }
}

/** What the last places a drone was at say about where to look for it. */
object Trail {
    /** The newest few, the last first, a few seconds apart so that they show which way it was going. */
    fun last(all: List<Fix>, n: Int = 5, apartMs: Long = 3000): List<Fix> {
        val out = ArrayList<Fix>()
        for (f in all.asReversed()) { if (out.size == n) break; if (out.isEmpty() || out.last().wallMs - f.wallMs >= apartMs) out += f }
        return out
    }

    fun metres(aLat: Double, aLng: Double, bLat: Double, bLng: Double): Double {
        val p = PI / 180; val s = sin((bLat - aLat) * p / 2); val t = sin((bLng - aLng) * p / 2)
        return 2 * 6_371_000.0 * asin(sqrt(s * s + cos(aLat * p) * cos(bLat * p) * t * t).coerceAtMost(1.0))
    }

    /** The compass direction from a to b, as a word. */
    fun way(aLat: Double, aLng: Double, bLat: Double, bLng: Double): String = word(atan2((bLng - aLng) * cos(aLat * PI / 180), bLat - aLat) * 180 / PI)

    private fun word(deg: Double) = listOf("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")[(((deg % 360) + 360) % 360 / 45).roundToInt() % 8]

    /** How it was moving, in words: what a drone that fell or flew off was doing when last heard. */
    fun moving(f: Fix): String {
        val level = sqrt(f.vNorth * f.vNorth + f.vEast * f.vEast)
        val out = ArrayList<String>()
        if (level >= 0.5) out += "going ${word(atan2(f.vEast, f.vNorth) * 180 / PI)} at ${tenths(level)} m/s"
        if (f.vUp <= -0.5) out += "coming down at ${tenths(-f.vUp)} m/s" else if (f.vUp >= 0.5) out += "going up at ${tenths(f.vUp)} m/s"
        return if (!f.flying) "on the ground" else if (out.isEmpty()) "hovering" else out.joinToString(", ")
    }

    /** A link phones' map apps open, with a pin at it. */
    fun geo(f: Fix): String = "geo:${six(f.lat)},${six(f.lng)}?q=${six(f.lat)},${six(f.lng)}(Drone)"
    fun coordinates(f: Fix): String = "${six(f.lat)}, ${six(f.lng)}"

    fun tenths(v: Double): String = ((v * 10).roundToInt() / 10.0).toString()
    private fun six(v: Double): String {
        val n = (kotlin.math.abs(v) * 1_000_000 + 0.5).toLong()
        return (if (v < 0) "-" else "") + (n / 1_000_000) + "." + (n % 1_000_000).toString().padStart(6, '0')
    }
}
