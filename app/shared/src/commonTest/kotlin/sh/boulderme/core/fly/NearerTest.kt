package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** The distance from the rock changed on the phone. */
class NearerTest {
    private val holds = TestPlans.wall().waypoints.filter { it.kind == "hold" }

    @Test fun nearerMovesOnlyTheHoldsPhotos() {
        val plan = TestPlans.wall()
        assertTrue(holds.isNotEmpty())
        val near = Nearer.of(plan, 1.0, 0.0)
        assertEquals(1.0, near.rules.nearest_plane_m)
        assertEquals(emptyList(), Pilot.flaws(near))
        assertNotNull(Pilot(near).notice)
        var moved = 0
        for ((a, b) in plan.waypoints.zip(near.waypoints)) {
            if (a.kind != "hold") { assertEquals(a, b); continue }
            assertTrue(b.y >= 1.0 && b.y <= a.y && a.y - b.y <= 3.0 + 1e-6 && a.turn == b.turn && a.tilt == b.tilt, "$a $b")
            // still along its own look: nothing it had in the middle has left it
            val th = a.turn * kotlin.math.PI / 180
            assertTrue(abs((b.x - a.x) * kotlin.math.cos(th) + (b.y - a.y) * kotlin.math.sin(th)) < 1e-6)
            if (hypot(b.y - a.y, b.x - a.x) > 0.5) moved++
        }
        assertTrue(moved > 0)
    }

    @Test fun furtherBacksAwayWhatsTooNear() {
        val plan = TestPlans.wall(); val far = Nearer.of(plan, 5.0, 1.0)
        assertEquals(emptyList(), Pilot.flaws(far))
        for ((a, b) in plan.waypoints.zip(far.waypoints)) if (a.y >= 6.0) assertEquals(a, b)
        val followed = Nearer.of(TestPlans.onlyFollow(), 7.0, 1.0); assertEquals(emptyList(), Pilot.flaws(followed))
        val round = Nearer.of(TestPlans.boulder(), 6.0, 1.0); assertEquals(emptyList(), Pilot.flaws(round))
        assertEquals(6.0, far.rules.nearest_plane_m)
        val flown = simFly(Pilot(far), Sim(far, 2))
        assertTrue(flown.ended == Phase.DONE && flown.nearestRockM >= 5.0, "${flown.nearestRockM} ${flown.ended}")
    }

    @Test fun aMetreIsFlownInTheSimulator() {
        val near = Nearer.of(TestPlans.wall(), 1.0, 0.5)
        val all = (0L until 10L).map { simFly(Pilot(near), Sim(near, it)) }
        println("NEARER 1 m + 0.5 m: nearest real rock ${all.minOf { it.nearestRockM }.toFloat()} m, planned ${all.minOf { it.nearestPlaneM }.toFloat()} m")
        assertTrue(all.all { it.ended == Phase.DONE && it.nearestRockM >= 1.0 })
    }

    @Test fun roundABoulderNoWayBetweenCutsACorner() {
        val b = TestPlans.boulder()
        val near = Nearer.of(b.copy(waypoints = b.waypoints.map { it.copy(kind = "hold") }), 0.5, 0.0)
        for ((p, q) in near.waypoints.zipWithNext()) for (k in 0..100) {
            val u = k / 100.0
            assertTrue(Pilot.rockAway(near.rules, p.x + u * (q.x - p.x), p.y + u * (q.y - p.y), p.z).d >= 0.48)
        }
        assertEquals(emptyList(), Pilot.flaws(near))
    }

    @Test fun outOfRangeIsRefused() {
        assertFailsWith<IllegalArgumentException> { Nearer.of(TestPlans.wall(), 0.4, 0.0) }
        assertFailsWith<IllegalArgumentException> { Nearer.of(TestPlans.wall(), 1.0, -1.0) }
        assertFailsWith<IllegalArgumentException> { Nearer.of(TestPlans.wall(), Double.NaN, 0.0) }
    }
}
