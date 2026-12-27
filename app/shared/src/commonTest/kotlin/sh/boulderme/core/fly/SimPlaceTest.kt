package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** A plan flown as it would be in DJI's simulator: placed by latitude and longitude alone, no picture of a wall. */
class SimPlaceTest {
    @Test fun aWholePlanIsFlown() {
        val plan = TestPlans.wall()
        val sim = Sim(plan, 1, World(rockNearerM = 0.0, bumpM = 0.0, gustMs = 0.0, velNoiseMs = 0.0, velBiasMs = 0.0, gpsDriftM = 0.0, baroDriftM = 0.0,
            takeOffM = 0.0, compassOffDeg = 0.0, dropEveryS = 1e9, startOffM = 0.0, batteryMin = 200.0))
        sim.put(plan.start!!.place)
        val desk = SimPlace(plan); val pilot = Pilot(plan)
        var worst = 0.0; var photos = 0
        while (sim.nowMs < 3_600_000 && pilot.phase != Phase.DONE) {
            val t = sim.telemetry()
            val step = pilot.step(sim.nowMs, t, desk.see(t))
            when (step.phase) {
                Phase.CHECKS -> pilot.press(Press.START)
                Phase.LINING_UP -> if (step.ready) pilot.press(Press.GO)
                Phase.BATTERY -> { sim.battery = 100.0; sim.put(plan.waypoints[step.waypoint].place); pilot.press(Press.RESUME) }     // flown there by hand
                else -> {}
            }
            step.photo?.let { n ->
                val w = plan.waypoints.first { it.n == n }; photos++
                if (!pilot.shots.last().short) worst = maxOf(worst, abs(sim.x - w.x), abs(sim.y - w.y), abs(sim.z - w.z))
            }
            sim.advance(if (step.control) step.command else null, 100)
        }
        println("SIMPLACE $photos of ${plan.waypoints.size} photos, worst ${worst.toFloat()} m off")
        assertEquals(Phase.DONE, pilot.phase)
        assertEquals(plan.waypoints.count { !it.via }, photos)
        assertTrue(worst < 0.5, "$worst")
    }

    @Test fun itStartsAgainFromWhereverItStandsOnTheGround() {
        val plan = TestPlans.wall(); val desk = SimPlace(plan); val s = plan.start!!
        fun at(lat: Double, yaw: Double, flying: Boolean) = Telemetry(0, 0.0, 0.0, 0.0, 1.2, yaw, 0.0, lat, 7.0, 5, 12, 90, flying, false, true, 0)
        desk.see(at(46.0, 10.0, false))
        val p = (desk.see(at(46.001, 90.0, false)).first() as Seen.Pose).place
        assertTrue(abs(p.x - s.x) < 1e-6 && abs(p.y - s.y) < 1e-6 && abs(p.turn - s.turn) < 1e-6, "$p")
        val q = (desk.see(at(46.001 + 1 / 111_320.0, 90.0, true)).first() as Seen.Pose).place     // a metre north, facing east
        assertTrue(abs(q.x - (s.x - 1)) < 1e-3 || s.turn != 0.0, "to the left: $q")
    }
}
