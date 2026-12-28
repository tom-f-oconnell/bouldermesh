package sh.boulderme.core.carrier

import kotlin.math.PI
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin
import kotlin.math.tan

/**
 * Where the camera is over the tray, from the marks found in its picture (AprilTags, 36h11). The table of marks is
 * drone-carrier's analysis/marks.py, which draws them for printing.
 */
object Marks {
    /** Number: the middle's x (to the right) and y (towards the carrier's nose), and the side, in metres from the middle of where the Mini stands. */
    val ALL = mapOf(0 to Triple(-0.105, 0.075, 0.080), 1 to Triple(0.105, 0.075, 0.080), 2 to Triple(-0.105, -0.045, 0.080), 3 to Triple(0.105, -0.045, 0.080),
        4 to Triple(0.0, 0.095, 0.040), 5 to Triple(0.0, 0.040, 0.040), 6 to Triple(0.0, -0.015, 0.040))

    /** The tray's middle from the lens: metres ahead (up the picture), to the right and below; and how far the camera is turned clockwise from the carrier's nose. */
    data class Placed(val ahead: Double, val right: Double, val below: Double, val turnDeg: Double, val marks: Int)

    /**
     * `found`: each mark's four corners as x, y in pixels, from its top left clockwise. The gimbal keeps the camera looking
     * straight down to about a degree, better than small marks can say how it leans, so only the scale, turn and shift are
     * fitted. Null if there are none, or they aren't where they'd be on the tray.
     */
    fun place(found: Map<Int, List<Double>>, w: Int, h: Int, hfovDeg: Double): Placed? {
        val a = ArrayList<DoubleArray>()        // on the tray (y down, as in a picture), and in the picture from its middle
        var n = 0
        for ((id, c) in found) {
            val (x, y, side) = ALL[id] ?: continue
            if (c.size != 8) continue
            n++
            val s = side / 2
            val corner = listOf(x - s to y + s, x + s to y + s, x + s to y - s, x - s to y - s)
            for (i in 0..3) a += doubleArrayOf(corner[i].first, -corner[i].second, c[2 * i] - w / 2.0, c[2 * i + 1] - h / 2.0)
        }
        if (n == 0) return null
        val mx = a.sumOf { it[0] } / a.size; val my = a.sumOf { it[1] } / a.size; val mu = a.sumOf { it[2] } / a.size; val mv = a.sumOf { it[3] } / a.size
        var re = 0.0; var im = 0.0; var ww = 0.0
        for (q in a) {
            val x = q[0] - mx; val y = q[1] - my; val u = q[2] - mu; val v = q[3] - mv
            re += x * u + y * v; im += x * v - y * u; ww += x * x + y * y
        }
        re /= ww; im /= ww
        val scale = hypot(re, im)
        if (scale <= 0) return null
        val cu = mu - (re * mx - im * my); val cv = mv - (im * mx + re * my)
        val off = kotlin.math.sqrt(a.sumOf { q -> val du = re * q[0] - im * q[1] + cu - q[2]; val dv = im * q[0] + re * q[1] + cv - q[3]; du * du + dv * dv } / a.size)
        if (off > 0.004 * scale + 2) return null
        val f = w / 2.0 / tan(hfovDeg * PI / 360)
        // the tray's middle is at (cu, cv) in the picture; the picture's turned by the angle of (re, im)
        return Placed(-cv / scale, cu / scale, f / scale, -atan2(im, re) * 180 / PI, n)
    }

    /** What a camera would see: for tests. */
    fun picture(ahead: Double, right: Double, below: Double, turnDeg: Double, w: Int, h: Int, hfovDeg: Double): Map<Int, List<Double>> {
        val f = w / 2.0 / tan(hfovDeg * PI / 360) / below; val t = turnDeg * PI / 180
        return ALL.mapValues { (_, m) ->
            val s = m.third / 2
            listOf(-s to s, s to s, s to -s, -s to -s).flatMap { (dx, dy) ->
                val x = m.first + dx; val y = m.second + dy
                val r = right + x * cos(t) - y * sin(t); val u = ahead + x * sin(t) + y * cos(t)
                listOf(w / 2.0 + r * f, h / 2.0 - u * f)
            }
        }
    }
}
