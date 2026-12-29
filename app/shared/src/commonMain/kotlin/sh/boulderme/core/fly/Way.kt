package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Where the drone has flown since it took off, by its own GPS and its height above take-off: the only air known to
 * have nothing in it, because the drone has been through it. Coming home goes back along it (Pilot.kt), with a short
 * cut wherever two stretches of it pass within SHORT_M of each other, so a loop flown out isn't flown back.
 *
 * It's as good as the GPS: a place flown through five minutes ago may be given a metre or two from where it was.
 * That's fine in the open, where a person flew it by hand, and not beside rock: places the pilot flew are marked
 * `near`, and the pilot goes back through those only while the picture places it.
 *
 * Not for two threads at once: the app holds one lock around every use of it (Drone.kt, Wiring.kt).
 */
class Way {
    /** Metres east and north of the first place, and above take-off. `near`: the pilot was flying it there, beside the rock. */
    data class At(val e: Double, val n: Double, val u: Double, val near: Boolean = false)

    private val pts = ArrayList<At>()
    private var lat0 = 0.0; private var lng0 = 0.0
    private var down = false            // it was last heard on the ground

    /** The pilot is flying it beside the rock: what's added now is marked so. */
    var near = false

    /** The first place is where it took off (it was heard on the ground before): else it's only where it was first heard. */
    var fromTakeOff = false; private set

    val size: Int get() = pts.size
    val home: At? get() = pts.firstOrNull()

    fun heard(t: Telemetry) {
        if (!t.flying) { down = true; return }
        val lat = t.lat ?: return; val lng = t.lng ?: return
        if (down || pts.isEmpty()) {
            // a new flight. Only a first place low over the ground it left is where it took off: GPS may have come late
            fromTakeOff = down && t.heightM <= TAKE_OFF_M
            pts.clear(); lat0 = lat; lng0 = lng; down = false
        }
        val at = of(lat, lng, t.heightM)
        val last = pts.lastOrNull()
        if (last == null || apart(last, at) >= STEP_M) {
            if (pts.size >= MOST) thin()
            pts += at
        } else if (near && !last.near && pts.size > 1) pts[pts.size - 1] = last.copy(near = true)
    }

    private fun of(lat: Double, lng: Double, up: Double) = At((lng - lng0) * DEGREE_M * cos(lat0 * PI / 180), (lat - lat0) * DEGREE_M, up, near)

    /** Where the drone is now, as the way has places; null with no GPS place, or before any was heard. */
    fun at(t: Telemetry): At? {
        if (pts.isEmpty()) return null
        return of(t.lat ?: return null, t.lng ?: return null, t.heightM).copy(near = false)
    }

    /** Every other place but the first and the newest: what's between two kept ones was flown too. */
    private fun thin() {
        val keep = pts.filterIndexed { i, _ -> i == 0 || i == pts.size - 1 || i % 2 == 0 }
        pts.clear(); pts += keep
    }

    /** The places to go through from `from` back to the first, the first last. Empty before anything was heard. */
    fun back(from: At): List<At> = path(pts, from, SHORT_M).map { pts[it] }

    /** How far that is, metres. */
    fun lengthBack(from: At): Double {
        var m = 0.0; var at = from
        for (p in back(from)) { m += apart(at, p); at = p }
        return m
    }

    companion object {
        const val STEP_M = 1.0              // a place is kept each time it has moved this far
        const val SHORT_M = 1.5             // two places this near are flown between directly
        const val TAKE_OFF_M = 2.0
        const val MOST = 3000
        private const val DEGREE_M = 111_320.0

        fun apart(a: At, b: At): Double = sqrt((a.e - b.e) * (a.e - b.e) + (a.n - b.n) * (a.n - b.n) + (a.u - b.u) * (a.u - b.u))

        /**
         * The shortest way from `from` to the first of `pts` that only goes where they did: from each to the one
         * before or after it, or to any within `shortM`. `from` joins at any of them within `shortM`, or else at the
         * nearest. Gives their numbers in the order to fly them, the first place's (0) last.
         */
        fun path(pts: List<At>, from: At, shortM: Double): List<Int> {
            val n = pts.size
            if (n == 0) return emptyList()
            val far = DoubleArray(n) { Double.MAX_VALUE }; val by = IntArray(n) { -1 }; val done = BooleanArray(n)
            var nearest = 0; var least = Double.MAX_VALUE
            for (i in 0 until n) { val d = apart(from, pts[i]); if (d <= shortM) far[i] = d; if (d < least) { least = d; nearest = i } }
            far[nearest] = least
            while (true) {
                var u = -1
                for (i in 0 until n) if (!done[i] && far[i] < Double.MAX_VALUE && (u < 0 || far[i] < far[u])) u = i
                if (u <= 0) break
                done[u] = true
                for (j in 0 until n) {
                    if (done[j]) continue
                    val d = apart(pts[u], pts[j])
                    if (d <= shortM || j == u - 1 || j == u + 1) { val to = far[u] + d; if (to < far[j]) { far[j] = to; by[j] = u } }
                }
            }
            val out = ArrayList<Int>()
            var k = 0
            while (k >= 0) { out += k; k = by[k] }
            out.reverse()
            return out
        }

        /** A place of the way as it's flown to: over where it took off it comes no lower than `floorM`. */
        fun level(p: At, home: At, floorM: Double, withinM: Double): At =
            if (sqrt((p.e - home.e) * (p.e - home.e) + (p.n - home.n) * (p.n - home.n)) <= withinM) p.copy(u = max(p.u, floorM)) else p
    }
}
