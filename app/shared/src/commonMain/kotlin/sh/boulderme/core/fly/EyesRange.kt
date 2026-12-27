package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tan
import sh.boulderme.core.Sift
import sh.boulderme.core.Vec3

/**
 * How far the rock ahead is, from how its features shift between two frames as the drone moves a known way: the
 * drone's own speeds (Telemetry's, added up between the frames) say how far it moved, its compass and gimbal how it
 * turned, and each feature seen in both is then where the two lines of sight meet.
 *
 * It needs sideways or up-and-down movement (straight at the rock nothing shifts in the middle), and it's only as
 * good as the speeds: sdM counts the spread between features, a twentieth of the movement and 2 cm as
 * unknown, and a third of a degree of unknown turning, which at 5 m with 30 cm moved is already a tenth of the answer.
 */
class EyesRange(
    private val leastMoveM: Double = 0.25,      // sideways to the view, before two frames are compared
    private val mostMoveM: Double = 2.0,
    private val mostAgeMs: Long = 4000,
    private val least: Int = 12,                // fewest features in the middle of the picture to go by
    private val turnSdDeg: Double = 0.33,
) {
    private class Frame(val sift: Sift, val at: Vec3, val yaw: Double, val tilt: Double, val ms: Long)

    private var base: Frame? = null
    private var at = Vec3.ZERO                  // north, east, up, metres, from wherever adding up began
    private var last: Telemetry? = null

    /** Telemetry between frames, so that movement is added up from every reading and not only the frames' own. */
    fun moved(t: Telemetry) {
        val l = last
        if (l != null && t.atMs > l.atMs && t.atMs - l.atMs < 1000) {
            val dt = (t.atMs - l.atMs) / 1000.0
            at += Vec3((t.vNorth + l.vNorth) / 2, (t.vEast + l.vEast) / 2, (t.vUp + l.vUp) / 2) * dt
        } else if (l != null && t.atMs - l.atMs >= 1000) base = null       // a gap: what was added up means nothing
        if (l == null || t.atMs > l.atMs) last = t
    }

    /** Right, down and ahead of a camera with this compass bearing and gimbal tilt, as north, east, up. */
    private fun axes(yawDeg: Double, tiltDeg: Double): Triple<Vec3, Vec3, Vec3> {
        val y = yawDeg / EyesCamera.DEG; val e = tiltDeg / EyesCamera.DEG
        val ahead = Vec3(cos(y) * cos(e), sin(y) * cos(e), sin(e))
        val right = Vec3(-sin(y), cos(y), 0.0)
        return Triple(right, right cross ahead, ahead)
    }

    /** A frame's features and its telemetry: the range, when there's been enough movement since an earlier frame. */
    fun look(sift: Sift, lens: EyesLens, t: Telemetry): Seen.Range? {
        moved(t)
        val now = Frame(sift, at, t.yawDeg, t.tiltDeg, t.atMs)
        val b = base
        if (b == null || !t.flying) { base = now; return null }
        val (r2, d2, a2) = axes(now.yaw, now.tilt)
        val move = now.at - b.at
        val side = (move - a2 * (move dot a2)).norm
        if (now.ms - b.ms > mostAgeMs || move.norm > mostMoveM) { base = now; return null }
        if (side < leastMoveM) return null
        base = now
        val (r1, d1, a1) = axes(b.yaw, b.tilt)
        val depths = ArrayList<Double>()
        for ((i, j) in EyesPose.match(now.sift, b.sift)) {
            val x2 = (now.sift.xs[i] - lens.cx) / lens.f; val y2 = (now.sift.ys[i] - lens.cy) / lens.f
            if (abs(x2) > 0.6 * lens.cx / lens.f || abs(y2) > 0.6 * lens.cy / lens.f) continue      // the middle of the picture
            val x1 = (b.sift.xs[j] - lens.cx) / lens.f; val y1 = (b.sift.ys[j] - lens.cy) / lens.f
            val p = r1 * x1 + d1 * y1 + a1          // from the earlier camera (at 0): k p
            val q = r2 * x2 + d2 * y2 + a2          // from this one (at move): move + c q
            // k p - c q = move, least squares
            val pp = p dot p; val qq = q dot q; val pq = p dot q
            val det = pp * qq - pq * pq
            if (det < 1e-12) continue
            val pm = p dot move; val qm = q dot move
            val k = (pm * qq - qm * pq) / det; val c = (pm * pq - qm * pp) / det
            if (k <= 0.2 || c <= 0.2) continue
            val gap = (p * k - q * c - move).norm
            if (gap > 0.01 * c + 0.05 * side) continue       // lines of sight that don't meet: a wrong match
            depths.add(c)
        }
        if (depths.size < least) return null
        depths.sort()
        val mid = depths[depths.size / 2]
        val spread = 1.4826 * depths.map { abs(it - mid) }.sorted()[depths.size / 2]
        val turn = tan(turnSdDeg / EyesCamera.DEG) * mid / side
        val moveOff = 0.05 + 0.02 / side
        val sd = sqrt(spread * spread / depths.size * 2.5 + mid * mid * (turn * turn + moveOff * moveOff))
        if (sd > 0.4 * mid || spread > 0.35 * mid) return null       // features at all depths: not one rock ahead
        return Seen.Range(t.atMs, mid, max(sd, 0.05))
    }
}
