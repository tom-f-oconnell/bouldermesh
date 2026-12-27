package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * A plan with its distances from the rock changed on the phone: `clear` is the nearest anything may come to the rock,
 * `relief` how far rock may stand out from the flat wall the plan takes it as.
 *
 * Further than planned: every place now too near is backed away along its camera's own look, or straight out from the rock
 * where that isn't enough; so is the way kept while following a climber. Nearer: the close passes on holds come in, each along its camera's own look so that it still has its hold in the middle, by as much
 * as the distance was cut or until it's at the new one. Nothing else moves: photos of the face and of lines are spaced
 * for the distance they were planned at, and nearer they'd leave gaps (plan those again on the site).
 */
object Nearer {
    const val LEAST_M = 0.5                 // the site's least, too (flightplan.NUMBERS)
    const val MOST_M = 20.0
    const val MOST_RELIEF_M = 10.0
    const val WARN_M = 2.0                  // nearer than this is said before it's set and before it's flown
    private const val STEP_M = 0.05
    private const val BOX_M = 2.0           // round every place, as the site leaves

    /** Throws IllegalArgumentException, with a sentence, for distances out of range. */
    fun of(plan: FlightPlan, clear: Double, relief: Double): FlightPlan {
        require(clear in LEAST_M..MOST_M) { "The nearest it may come is from $LEAST_M to ${MOST_M.toInt()} m." }
        require(relief in 0.0..MOST_RELIEF_M) { "How far the rock stands out is from 0 to ${MOST_RELIEF_M.toInt()} m." }
        val old = plan.rules
        val rules = old.copy(nearest_plane_m = clear + relief, clear_m = clear, relief_m = relief)
        val cut = old.nearest_plane_m - rules.nearest_plane_m
        if (cut <= 0) return further(plan, rules)
        fun safe(p: Place) = Pilot.rockAway(rules, p.x, p.y, p.z).d >= rules.nearest_plane_m && p.z >= rules.lowest_m && p.z <= rules.highest_m
        val moved = plan.waypoints.map { w ->
            if (w.kind != "hold" || w.via) return@map w
            val th = w.turn * PI / 180; val ti = w.tilt * PI / 180
            var best = w.place; var d = STEP_M
            while (d <= cut + 1e-9) {
                val p = w.place.copy(x = w.x + sin(th) * cos(ti) * d, y = w.y - cos(th) * cos(ti) * d, z = w.z + sin(ti) * d)
                if (!safe(p)) break
                best = p; d += STEP_M
            }
            w.copy(x = best.x, y = best.y, z = best.z)
        }.toMutableList()
        // round a boulder a straight way between two places can cut its corner: where one now would, both stay as planned
        if (rules.around != null) {
            var again = true
            while (again) {
                again = false
                for (i in 1 until moved.size) {
                    val was = moved[i - 1] == plan.waypoints[i - 1] && moved[i] == plan.waypoints[i]
                    if (was || clear(rules, moved[i - 1].place, moved[i].place)) continue
                    moved[i - 1] = plan.waypoints[i - 1]; moved[i] = plan.waypoints[i]; again = true
                }
            }
        }
        val b = rules.box
        val near = moved.filter { it.kind == "hold" }
        val box = if (near.isEmpty()) b else FlightPlan.Box(min(b.x0, near.minOf { it.x } - BOX_M), max(b.x1, near.maxOf { it.x } + BOX_M),
            min(b.y0, near.minOf { it.y } - BOX_M), max(b.y1, near.maxOf { it.y } + BOX_M))
        return plan.copy(rules = rules.copy(box = box), waypoints = moved)
    }

    private fun further(plan: FlightPlan, r: FlightPlan.Rules): FlightPlan {
        fun lack(x: Double, y: Double, z: Double) = r.nearest_plane_m - Pilot.rockAway(r, x, y, z).d
        fun out(p: Place): Place {
            val need = lack(p.x, p.y, p.z)
            if (need <= 0) return p
            val th = p.turn * PI / 180; val ti = p.tilt * PI / 180
            var d = need
            while (d <= 2 * need) {
                val q = p.copy(x = p.x - sin(th) * cos(ti) * d, y = p.y + cos(th) * cos(ti) * d, z = p.z - sin(ti) * d)
                if (lack(q.x, q.y, q.z) <= 0 && q.z in r.lowest_m..r.highest_m) return q
                d += STEP_M
            }
            val a = Pilot.rockAway(r, p.x, p.y, p.z)
            return p.copy(x = p.x + a.nx * (need + 0.001), y = p.y + a.ny * (need + 0.001), z = min(p.z + a.nz * (need + 0.001), r.highest_m))
        }
        val ws = plan.waypoints.map { w -> out(w.place).let { w.copy(x = it.x, y = it.y, z = it.z) } }
        val follow = plan.follow?.let { f -> f.copy(rail = f.rail?.map { s ->
            val need = lack(s.x, s.y, s.z); val a = Pilot.rockAway(r, s.x, s.y, s.z)
            if (need <= 0) s else s.copy(x = s.x + a.nx * (need + 0.001), y = s.y + a.ny * (need + 0.001))
        }) }
        val b = r.box
        val xs = ws.map { it.x } + (follow?.rail?.map { it.x } ?: emptyList()); val ys = ws.map { it.y } + (follow?.rail?.map { it.y } ?: emptyList())
        val box = if (xs.isEmpty()) b else FlightPlan.Box(min(b.x0, xs.min() - BOX_M), max(b.x1, xs.max() + BOX_M), min(b.y0, ys.min() - BOX_M), max(b.y1, ys.max() + BOX_M))
        return plan.copy(rules = r.copy(box = box), waypoints = ws, follow = follow)
    }

    private fun clear(r: FlightPlan.Rules, a: Place, b: Place): Boolean = (0..40).all { k ->
        val u = k / 40.0
        Pilot.rockAway(r, a.x + u * (b.x - a.x), a.y + u * (b.y - a.y), a.z + u * (b.z - a.z)).d >= r.nearest_plane_m - 0.01
    }
}
