package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.min
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** What the pilot does when something's wrong: backing out from the rock, coming home the way it came, landing there. */
class HomeTest {
    private class Stop : RuntimeException()

    private fun until(pilot: Pilot, sim: Sim, maxS: Double = 600.0, stop: (Step) -> Boolean): Step {
        var last: Step? = null
        try { simFly(pilot, sim, sim.nowMs / 1000.0 + maxS) { s -> if (s != null) { last = s; if (stop(s)) throw Stop() } } } catch (_: Stop) {}
        return last!!
    }

    private fun one(pilot: Pilot, sim: Sim, change: (Telemetry) -> Telemetry = { it }): Step {
        val s = pilot.step(sim.nowMs, change(sim.telemetry()), sim.seen())
        sim.advance(if (s.control && sim.linkOk) s.command else null, 100)
        return s
    }

    /** Steps on, nobody pressing anything, until `stop`; gives the last step. Fails if `maxS` pass first. */
    private fun on(pilot: Pilot, sim: Sim, maxS: Double, each: (Step) -> Unit = {}, stop: (Step) -> Boolean): Step {
        val end = sim.nowMs + (maxS * 1000).toLong()
        while (sim.nowMs < end) { val s = one(pilot, sim); each(s); if (stop(s)) return s }
        throw AssertionError("not within $maxS s: ${pilot.phase}")
    }

    /**
     * Takes off in a corner of the plan's space, is flown by hand up and across to the plan's start, and the pilot
     * then flies the plan until `photos` are taken. Gives where it took off, in truth.
     */
    private fun flown(plan: FlightPlan, photos: Int, world: World = TestPlans.CALM, seed: Long = 1): Triple<Pilot, Sim, Place> {
        val pilot = Pilot(plan); val sim = Sim(plan, seed, world)
        val r = plan.rules; val start = plan.start!!.place
        sim.put(Place(r.box.x1 - 1.0, r.box.y1 - 1.0, r.lowest_m + 0.3, start.turn, start.tilt))
        val off = sim.place
        sim.flying = false; one(pilot, sim); sim.flying = true; one(pilot, sim)
        var at = off
        fun fly(to: Place) {
            val d = hypot(hypot(to.x - at.x, to.y - at.y), to.z - at.z); val n = (d / 0.4).toInt() + 1
            for (k in 1..n) { val u = k.toDouble() / n; sim.put(Place(at.x + u * (to.x - at.x), at.y + u * (to.y - at.y), at.z + u * (to.z - at.z), start.turn, start.tilt)); one(pilot, sim) }
            at = to
        }
        fly(off.copy(z = start.z + 1)); fly(Place(start.x + 0.5, start.y + 0.5, start.z + 1, start.turn, start.tilt)); fly(Place(start.x + 0.5, start.y + 0.5, start.z, start.turn, start.tilt))
        assertTrue(pilot.way.fromTakeOff); assertTrue(pilot.way.size > 5, "${pilot.way.size}")
        until(pilot, sim) { pilot.shots.size >= photos && it.phase == Phase.WAYPOINTS && it.photo == null }
        assertEquals(Phase.WAYPOINTS, pilot.phase)
        return Triple(pilot, sim, off)
    }

    private fun near(clear: Double = 1.0) = TestPlans.wall(clear = clear, relief = 0.0, faceAway = 1.5, lineAway = 1.5, beyond = false)

    @Test fun theWayBackCutsLoopsShortAndStartsAfreshAtEachTakeOff() {
        fun t(n: Double, e: Double, up: Double, flying: Boolean = true) = Telemetry(0, 0.0, 0.0, 0.0, up, 0.0, 0.0, 45.0 + n / 111_320.0, 7.0 + e / (111_320.0 * kotlin.math.cos(45.0 * kotlin.math.PI / 180)),
            5, 14, 80, flying, false, true, 0)
        val w = Way()
        assertNull(w.at(t(0.0, 0.0, 1.0)))
        // heard first in the air: where it is isn't where it took off
        w.heard(t(0.0, 0.0, 5.0)); assertFalse(w.fromTakeOff)
        w.heard(t(0.0, 0.0, 0.0, flying = false)); w.heard(t(0.0, 0.0, 0.5)); assertTrue(w.fromTakeOff); assertEquals(1, w.size)
        // up 5 m, 10 m north, a loop 10 m east and back to within a metre of where the loop began, then 5 m more north
        for (k in 1..5) w.heard(t(0.0, 0.0, 0.5 + k))
        for (k in 1..10) w.heard(t(k.toDouble(), 0.0, 5.5))
        for (k in 1..10) w.heard(t(10.0, k.toDouble(), 5.5)); for (k in 1..5) w.heard(t(10.0 + k, 10.0, 5.5)); for (k in 1..10) w.heard(t(15.0, 10.0 - k, 5.5))
        for (k in 1..4) w.heard(t(15.0 - k, 0.5, 5.5))
        val here = w.at(t(10.5, 0.5, 5.5))!!
        val back = w.back(here)
        assertEquals(w.home, back.last())
        val length = w.lengthBack(here)
        assertTrue(length < 17.5, "$length")           // 10.5 m back and 5 m down, not the 30 m loop again
        assertTrue(length > 15.0, "$length")
        // every step of it is between places it has been, or a short cut
        var at = here
        for (p in back) { assertTrue(Way.apart(at, p) <= 2.1, "${Way.apart(at, p)}"); at = p }
        // over where it took off it comes no lower than asked
        assertEquals(2.0, Way.level(back.last(), w.home!!, 2.0, 2.0).u, 1e-9)
        // landing and taking off again: afresh
        w.heard(t(3.0, 3.0, 0.0, flying = false)); w.heard(t(3.0, 3.0, 0.3))
        assertEquals(1, w.size); assertEquals(0.0, w.at(t(3.0, 3.0, 0.3))!!.n, 1e-6)
    }

    @Test fun comesHomeTheWayItWasFlownAndHoversOverWhereItTookOff() {
        val plan = TestPlans.wall(beyond = false)
        val (pilot, sim, off) = flown(plan, 6)
        assertFalse(pilot.press(Press.LAND))            // only over where it took off
        assertTrue(pilot.press(Press.HOME))
        var nearest = Double.MAX_VALUE; var highest = 0.0
        val home = on(pilot, sim, 120.0, { s -> assertTrue(s.control); assertFalse(s.land); nearest = min(nearest, sim.clearNow); highest = maxOf(highest, sim.z) }) { it.phase == Phase.HOME }
        assertTrue(nearest >= plan.rules.nearest_plane_m - 0.05, "$nearest")
        assertTrue(highest <= plan.start!!.z + 1.5, "$highest")       // by the way it came, not up and over
        assertTrue(hypot(sim.x - off.x, sim.y - off.y) < 0.8, "${sim.x - off.x} ${sim.y - off.y}")
        assertEquals(sim.world.takeOffM + Pilot.HOME_M, sim.z, 0.4)
        assertTrue("took off" in home.say, home.say)
        // it waits there: it wasn't the battery
        repeat(100) { val s = one(pilot, sim); assertEquals(Phase.HOME, s.phase); assertTrue(s.control); assertEquals(Command.HOLD, s.command); assertFalse(s.land) }
        assertTrue(hypot(sim.x - off.x, sim.y - off.y) < 0.8)
        assertTrue(pilot.press(Press.LAND))
        val s = one(pilot, sim)
        assertTrue(s.land); assertFalse(s.control); assertEquals(Phase.BATTERY, s.phase)
        assertFalse(one(pilot, sim).land)               // asked once
        sim.flying = false
        assertTrue("Landed" in one(pilot, sim).say)
        // and the rest of the plan is flown after, from the place it had got to
        val flown = simFly(pilot, sim)
        assertEquals(Phase.DONE, flown.ended)
        assertEquals(plan.waypoints.map { it.n }, pilot.shots.map { it.n })
    }

    @Test fun aLowBatteryComesHomeByItselfAndLandsWhereItTookOff() {
        val plan = TestPlans.wall(beyond = false)
        val (pilot, sim, off) = flown(plan, 8)
        // the way home it was flown is counted in what's kept back
        val plain = Pilot(plan).also { p -> until(p, Sim(plan, 1, TestPlans.CALM)) { p.shots.size >= 8 } }
        assertTrue(pilot.reserve() > plain.reserve() + 0.5, "${pilot.reserve()} ${plain.reserve()}")
        sim.battery = pilot.reserve() - 1
        val first = one(pilot, sim)
        assertEquals(Phase.RETURNING, first.phase); assertTrue(first.control); assertTrue("battery is low" in first.say, first.say)
        assertFalse(pilot.press(Press.PAUSE)); assertFalse(pilot.press(Press.RESUME))
        on(pilot, sim, 120.0) { it.phase == Phase.HOME }
        val from = sim.nowMs
        val s = on(pilot, sim, 10.0, { if (!it.land) { assertEquals(Phase.HOME, it.phase); assertTrue("landing in" in it.say, it.say) } }) { it.land }
        assertTrue(sim.nowMs - from in 4500..6000, "${sim.nowMs - from}")
        assertFalse(s.control); assertEquals(Phase.BATTERY, s.phase)
        assertTrue(hypot(sim.x - off.x, sim.y - off.y) < 0.8)
    }

    @Test fun heardFirstInTheAirItComesBackToThereButNeverLandsByItself() {
        val plan = TestPlans.wall(beyond = false)
        val pilot = Pilot(plan); val sim = Sim(plan, 1, TestPlans.CALM)
        val first = sim.place
        until(pilot, sim) { pilot.shots.size >= 8 && it.phase == Phase.WAYPOINTS && it.photo == null }
        assertFalse(pilot.way.fromTakeOff)
        sim.battery = pilot.reserve() - 1
        on(pilot, sim, 120.0) { it.phase == Phase.HOME }
        assertTrue(hypot(sim.x - first.x, sim.y - first.y) < 0.8)
        repeat(100) { val s = one(pilot, sim); assertFalse(s.land); assertEquals(Phase.HOME, s.phase); assertTrue("Land it" in s.say, s.say) }
    }

    @Test fun aStickTakesOverOnTheWayHomeAndTheDronesOwnReturnIsNeverFought() {
        val plan = TestPlans.wall(beyond = false)
        val (pilot, sim, _) = flown(plan, 6)
        assertTrue(pilot.press(Press.HOME)); repeat(20) { assertEquals(Phase.RETURNING, one(pilot, sim).phase) }
        sim.stick = true
        val s = one(pilot, sim); assertEquals(Phase.HANDED_BACK, s.phase); assertFalse(s.control)
        assertFalse(pilot.press(Press.HOME))            // not with a stick held
        sim.stick = false; repeat(5) { assertFalse(one(pilot, sim).control) }
        // home again, though its own places no longer lead to where the user left it: by the way it was flown, the rock's limits kept
        assertTrue(pilot.press(Press.HOME))
        var nearest = Double.MAX_VALUE
        repeat(30) { val q = one(pilot, sim); assertEquals(Phase.RETURNING, q.phase); assertTrue(q.control); nearest = min(nearest, sim.clearNow) }
        // the drone goes home of its own accord: the app lets go at once, and stays let go
        val own = one(pilot, sim) { it.copy(own = Own.GOING_HOME) }
        assertEquals(Phase.HANDED_BACK, own.phase); assertFalse(own.control); assertTrue("by itself" in own.say, own.say)
        repeat(5) { assertFalse(one(pilot, sim) { it.copy(own = Own.GOING_HOME) }.control) }
        // resume goes on with the plan, by lining up again
        assertTrue(pilot.press(Press.RESUME)); assertEquals(Phase.LINING_UP, pilot.phase)
        assertTrue(nearest >= plan.rules.nearest_plane_m - 0.05, "$nearest")
        // and flying the plan, its own landing takes it from the app too
        val (p2, s2, _) = flown(plan, 3)
        val landing = one(p2, s2) { it.copy(own = Own.LANDING) }
        assertEquals(Phase.HANDED_BACK, landing.phase); assertFalse(landing.control)
    }

    @Test fun roundABoulderItComesBackTheWayItWent() {
        val plan = TestPlans.boulder()
        val (pilot, sim, off) = flown(plan, 7)          // more than half way round
        val r = plan.rules
        assertTrue(pilot.press(Press.HOME))
        var nearest = Double.MAX_VALUE
        on(pilot, sim, 180.0, { nearest = min(nearest, Pilot.rockAway(r, sim.x, sim.y, sim.z).d) }) { it.phase == Phase.HOME }
        assertTrue(nearest >= r.nearest_plane_m - 0.1, "$nearest")     // round it, not across it
        assertTrue(hypot(sim.x - off.x, sim.y - off.y) < 0.8)
    }

    @Test fun tooUnsureBesideTheRockItBacksOutAndGoesOnWhenPlacedAgain() {
        val plan = near()
        assertEquals(1.0, plan.rules.nearest_plane_m)
        val (pilot, sim) = Pilot(plan) to Sim(plan, 1, TestPlans.CALM)
        until(pilot, sim) { pilot.shots.size >= 2 && it.phase == Phase.WAYPOINTS && it.photo == null }
        val y0 = sim.y; val shots = pilot.shots.size
        assertEquals(1.5, y0, 0.3)
        sim.poseOff = true
        var least = y0; var backing = 0
        repeat(250) { val s = one(pilot, sim); least = min(least, sim.y); if (s.hover != null && s.command != Command.HOLD) { backing++; assertTrue("backing away" in s.say, s.say) } }
        assertTrue(backing > 20, "$backing")
        assertTrue(least >= y0 - 0.15, "$least")                    // never nearer on the way
        assertEquals(Pilot.BACK_TO_M, sim.y, 0.5)                   // out to 4 m, and there it hovers
        val s = one(pilot, sim)
        assertNotNull(s.hover); assertEquals(Command.HOLD, s.command); assertTrue(s.control); assertTrue("backed" in s.say, s.say)
        assertEquals(shots, pilot.shots.size)
        // blind, it won't go home past the rock either: it stays out there
        assertTrue(pilot.press(Press.HOME))
        repeat(50) { val q = one(pilot, sim); assertEquals(Phase.RETURNING, q.phase); assertNotNull(q.hover); assertEquals(Command.HOLD, q.command) }
        // (taken back by the user, who flies it near the next place and resumes)
        sim.stick = true; one(pilot, sim); sim.stick = false; sim.poseOff = false
        sim.put(plan.waypoints[pilot.waypoint].place.let { it.copy(y = it.y + 1.0) })
        repeat(20) { one(pilot, sim) }
        assertTrue(pilot.press(Press.RESUME))
        until(pilot, sim, 60.0) { pilot.shots.size > shots }
        assertTrue(pilot.shots.size > shots)
    }

    @Test fun placedAgainItGoesOnByItself() {
        val plan = near()
        val (pilot, sim) = Pilot(plan) to Sim(plan, 2, TestPlans.CALM)
        until(pilot, sim) { pilot.shots.size >= 2 && it.phase == Phase.WAYPOINTS && it.photo == null }
        val shots = pilot.shots.size
        sim.poseOff = true; repeat(120) { one(pilot, sim) }
        assertTrue(sim.y > 3.0, "${sim.y}")
        sim.poseOff = false
        var least = Double.MAX_VALUE
        on(pilot, sim, 60.0, { least = min(least, sim.clearNow) }) { pilot.shots.size > shots }
        assertTrue(least >= plan.rules.clear_m - 0.05, "$least")
    }

    @Test fun theDronesOwnWindWarningBacksItOutToo() {
        val plan = near()
        val (pilot, sim) = Pilot(plan) to Sim(plan, 3, TestPlans.CALM)
        until(pilot, sim) { pilot.shots.size >= 2 && it.phase == Phase.WAYPOINTS && it.photo == null }
        val shots = pilot.shots.size
        repeat(20) { assertNull(one(pilot, sim) { it.copy(wind = 1) }.hover) }     // a caution isn't a stop
        repeat(150) { val s = one(pilot, sim) { it.copy(wind = 2) }; assertEquals(Hover.WIND, s.hover); assertTrue("wind" in s.say, s.say) }
        assertEquals(Pilot.BACK_TO_M, sim.y, 0.5)
        on(pilot, sim, 60.0) { pilot.shots.size > shots }
        // far from the rock already, it only hovers
        val far = TestPlans.wall(beyond = false)
        val (p2, s2) = Pilot(far) to Sim(far, 3, TestPlans.CALM)
        until(p2, s2) { p2.shots.size >= 2 && it.phase == Phase.WAYPOINTS && it.photo == null }
        repeat(50) { val s = one(p2, s2) { it.copy(wind = 2) }; assertEquals(Hover.WIND, s.hover); assertEquals(Command.HOLD, s.command) }
    }

    @Test fun inWeatherItComesHomeWithoutComingNearTheRock() {
        val plan = TestPlans.wall(beyond = false)
        var worst = 0.0
        for (seed in 0L until 12L) {
            val (pilot, sim, off) = flown(plan, 5 + seed.toInt(), World(), seed)
            assertTrue(pilot.press(Press.HOME))
            var nearest = Double.MAX_VALUE
            on(pilot, sim, 240.0, { nearest = min(nearest, sim.clearNow) }) { it.phase == Phase.HOME }
            repeat(50) { one(pilot, sim) }
            assertTrue(nearest >= plan.rules.clear_m, "seed $seed: $nearest")
            worst = maxOf(worst, hypot(sim.x - off.x, sim.y - off.y))
            assertTrue(abs(sim.z - sim.world.takeOffM - Pilot.HOME_M) < 1.0, "seed $seed: ${sim.z}")
        }
        println("home in the simulator's weather (GPS wandering ${World().gpsDriftM} m): at most $worst m from where it took off")
        assertTrue(worst < 4.0, "$worst")
    }
}
