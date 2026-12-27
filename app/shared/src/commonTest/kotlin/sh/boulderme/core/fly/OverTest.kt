package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.test.Test
import kotlin.test.assertTrue

/** Distances from a boulder that may be flown over: rules.around with rules.around_top_m. */
class OverTest {
    private val square = listOf(listOf(-2.0, -4.0), listOf(2.0, -4.0), listOf(2.0, 0.0), listOf(-2.0, 0.0))
    private fun rules(top: Double?) = FlightPlan.Rules(nearest_plane_m = 4.0, lowest_m = 2.0, highest_m = 30.0,
        box = FlightPlan.Box(-20.0, 20.0, -20.0, 20.0), around = square, around_top_m = top)

    @Test fun aboveItOnlyWhereItsTopIsKnown() {
        assertTrue(Pilot.rockAway(rules(null), 0.0, -2.0, 25.0).d < 0)
        val a = Pilot.rockAway(rules(3.0), 0.0, -2.0, 8.0)
        assertTrue(abs(a.d - 5.0) < 1e-9 && abs(a.nz - 1.0) < 1e-9)
    }

    @Test fun besideItAndOffItsEdge() {
        val beside = Pilot.rockAway(rules(3.0), 7.0, -2.0, 2.5)
        assertTrue(abs(beside.d - 5.0) < 1e-9 && beside.nz == 0.0 && abs(beside.nx - 1.0) < 1e-9)
        val corner = Pilot.rockAway(rules(3.0), 5.0, -2.0, 7.0)         // 3 m out, 4 m up
        assertTrue(abs(corner.d - 5.0) < 1e-9 && abs(hypot(corner.nx, corner.nz) - 1.0) < 1e-9)
    }

    @Test fun inItIsNearerThanNothing() {
        assertTrue(Pilot.rockAway(rules(3.0), 0.0, -2.0, 2.9).let { it.d < 0 && it.nz == 1.0 })     // just under the top: up is the way out
        assertTrue(Pilot.rockAway(rules(3.0), 1.9, -2.0, 0.5).let { it.d < 0 && it.nz == 0.0 && it.nx > 0.99 })
    }
}
