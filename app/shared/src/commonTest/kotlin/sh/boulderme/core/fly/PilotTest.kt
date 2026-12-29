package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The pilot's rules, one at a time, in a simulator with no wind or noise unless the test wants some. */
class PilotTest {
    private fun speed(c: Command) = sqrt(c.forward * c.forward + c.right * c.right + c.up * c.up)

    private class Stop : RuntimeException()

    /** Flies on, a dutiful user pressing start and go, until `stop` says so or the plan's done. Gives the last step. */
    private fun until(pilot: Pilot, sim: Sim, maxS: Double = 600.0, stop: (Step) -> Boolean): Step {
        var last: Step? = null
        try { simFly(pilot, sim, sim.nowMs / 1000.0 + maxS) { s -> if (s != null) { last = s; if (stop(s)) throw Stop() } } } catch (_: Stop) {}
        return last!!
    }

    /** One more step by hand, the drone answering it. */
    private fun one(pilot: Pilot, sim: Sim): Step {
        val s = pilot.step(sim.nowMs, sim.telemetry(), sim.seen())
        sim.advance(if (s.control && sim.linkOk) s.command else null, 100)
        return s
    }

    private fun flying(plan: FlightPlan = TestPlans.wall(), world: World = TestPlans.CALM, seed: Long = 1, photos: Int = 2): Pair<Pilot, Sim> {
        val pilot = Pilot(plan); val sim = Sim(plan, seed, world)
        until(pilot, sim) { pilot.shots.size >= photos && it.phase == Phase.WAYPOINTS && it.photo == null }
        assertEquals(Phase.WAYPOINTS, pilot.phase)
        return pilot to sim
    }

    @Test fun readsThePlanFileAndRefusesOthers() {
        val plan = FlightPlan.parse(TestPlans.EXAMPLE)
        assertEquals(4.0, plan.rules.nearest_plane_m); assertEquals(3.0, plan.rules.clear_m); assertEquals(4, plan.waypoints.size)
        assertEquals("up", plan.waypoints[2].only_while_rock); assertNull(plan.rules.around); assertEquals(3, plan.follow!!.rail!!.size)
        assertEquals(120.0, plan.start!!.heading); assertTrue(Pilot.flaws(plan).isEmpty(), Pilot.flaws(plan).toString())
        assertFailsWith<IllegalArgumentException> { FlightPlan.parse(TestPlans.EXAMPLE.replace("\"version\":2", "\"version\":1")) }
        assertFailsWith<IllegalArgumentException> { FlightPlan.parse(TestPlans.EXAMPLE.replace("bouldermesh-flight", "something-else")) }
        assertFailsWith<IllegalArgumentException> { FlightPlan.parse("{}") }
        assertFailsWith<IllegalArgumentException> { FlightPlan.parse("not json") }
    }

    @Test fun aPlanThatBreaksItsOwnRulesIsNeverStarted() {
        val good = TestPlans.wall()
        val near = good.copy(waypoints = good.waypoints.mapIndexed { k, w -> if (k == 3) w.copy(y = good.rules.nearest_plane_m - 0.2) else w })
        val low = good.copy(waypoints = good.waypoints.mapIndexed { k, w -> if (k == 3) w.copy(z = 1.0) else w })
        val out = good.copy(waypoints = good.waypoints.mapIndexed { k, w -> if (k == 3) w.copy(x = 40.0) else w })
        val person = TestPlans.wall(follow = true).let { it.copy(follow = it.follow!!.copy(away_m = 3.0)) }
        for (bad in listOf(near, low, out, person)) {
            val pilot = Pilot(bad); val sim = Sim(bad, 1, TestPlans.CALM)
            assertTrue(pilot.problems.isNotEmpty())
            repeat(20) { one(pilot, sim); assertFalse(pilot.press(Press.START)); assertFalse(pilot.press(Press.GO)) }
            assertEquals(Phase.CHECKS, pilot.phase)
        }
        // a boulder's footprint counts as the plane does
        val b = TestPlans.boulder()
        assertTrue(Pilot.flaws(b).isEmpty(), Pilot.flaws(b).toString())
        assertTrue(Pilot.flaws(b.copy(waypoints = b.waypoints.map { if (it.n == 4) it.copy(x = it.x * 0.8, y = -1.5 + (it.y + 1.5) * 0.8) else it })).isNotEmpty())
    }

    @Test fun checksBeforeFlight() {
        val plan = TestPlans.wall(); val pilot = Pilot(plan); val sim = Sim(plan, 1, TestPlans.CALM)
        sim.gps = 2; one(pilot, sim); assertFalse(pilot.press(Press.START))
        sim.gps = 5; sim.battery = 20.0; one(pilot, sim); assertFalse(pilot.press(Press.START))
        sim.battery = 90.0; sim.videoOff = true; repeat(15) { one(pilot, sim) }; assertFalse(pilot.press(Press.START))
        sim.videoOff = false; one(pilot, sim); one(pilot, sim); assertTrue(pilot.press(Press.START)); assertEquals(Phase.LINING_UP, pilot.phase)
    }

    @Test fun liningUpWantsAGoodPoseAndTheUsersGo() {
        val plan = TestPlans.wall(); val pilot = Pilot(plan); val sim = Sim(plan, 1, TestPlans.CALM)
        sim.poseOff = true
        one(pilot, sim); assertTrue(pilot.press(Press.START))
        repeat(50) { val s = one(pilot, sim); assertFalse(s.ready); assertFalse(s.control); assertFalse(pilot.press(Press.GO)) }
        sim.poseOff = false
        var s = one(pilot, sim); repeat(20) { s = one(pilot, sim) }
        assertTrue(s.ready, s.say); assertFalse(s.control)
        repeat(30) { assertFalse(one(pilot, sim).control) }         // ready isn't go: it waits for the press
        // too far from the start: told which way, and go isn't taken
        sim.put(Place(6.0, 10.0, 3.0, 0.0, 0.0)); repeat(20) { s = one(pilot, sim) }
        assertFalse(s.ready); assertTrue("left" in s.say, s.say); assertFalse(pilot.press(Press.GO))
        sim.put(Place(0.5, 10.0, 3.0, 0.0, 0.0)); repeat(20) { s = one(pilot, sim) }
        assertTrue(pilot.press(Press.GO)); assertTrue(one(pilot, sim).control)
    }

    @Test fun aStickTouchHandsBackAtOnceAndOnlyResumeTakesItAgain() {
        val (pilot, sim) = flying()
        assertTrue(one(pilot, sim).control)
        sim.stick = true
        val s = one(pilot, sim)
        assertFalse(s.control); assertEquals(Phase.HANDED_BACK, s.phase); assertEquals(Command.HOLD, s.command)
        assertFalse(pilot.press(Press.RESUME))              // not with a hand on the sticks
        sim.stick = false
        val shots = pilot.shots.size
        repeat(600) { val q = one(pilot, sim); assertFalse(q.control); assertEquals(Phase.HANDED_BACK, q.phase); assertNull(q.photo) }
        assertFalse(pilot.press(Press.GO)); assertFalse(pilot.press(Press.PAUSE)); assertFalse(pilot.press(Press.START))
        assertFalse(one(pilot, sim).control)
        assertTrue(pilot.press(Press.RESUME))               // and then it lines up again before flying on
        assertEquals(Phase.LINING_UP, pilot.phase); assertFalse(one(pilot, sim).control)
        until(pilot, sim) { it.phase == Phase.WAYPOINTS }
        assertTrue(one(pilot, sim).control)
        until(pilot, sim) { pilot.shots.size > shots }
        // touched while paused, and while hovering for lost video: the same
        assertTrue(pilot.press(Press.PAUSE)); one(pilot, sim); sim.stick = true
        assertFalse(one(pilot, sim).control); sim.stick = false; assertFalse(one(pilot, sim).control)
        assertTrue(pilot.press(Press.RESUME)); until(pilot, sim) { it.phase != Phase.LINING_UP }
        assertEquals(Phase.WAYPOINTS, pilot.phase)
        sim.videoOff = true; repeat(20) { one(pilot, sim) }; sim.stick = true
        assertEquals(Phase.HANDED_BACK, one(pilot, sim).phase)
    }

    @Test fun hoversOnStaleVideo() {
        val (pilot, sim) = flying()
        sim.videoOff = true
        repeat(12) { one(pilot, sim) }
        val shots = pilot.shots.size
        repeat(100) { val s = one(pilot, sim); assertEquals(Hover.VIDEO, s.hover); assertEquals(Command.HOLD, s.command); assertTrue(s.control) }
        assertEquals(shots, pilot.shots.size)
        sim.videoOff = false
        until(pilot, sim) { pilot.shots.size > shots }
        assertTrue(pilot.shots.size > shots)
    }

    @Test fun hoversOnALostLink() {
        val (pilot, sim) = flying()
        sim.linkOk = false
        repeat(50) { val s = one(pilot, sim); assertEquals(Hover.LINK, s.hover); assertEquals(Command.HOLD, s.command) }
        sim.linkOk = true
        // telemetry that has stopped coming is a lost link too
        val old = sim.telemetry()
        val s = pilot.step(sim.nowMs + 3000, old, emptyList())
        assertEquals(Hover.LINK, s.hover); assertEquals(Command.HOLD, s.command)
    }

    @Test fun hoversOnPoorGpsUnlessVisionHoldsThePlace() {
        val (pilot, sim) = flying()
        sim.gps = 2
        repeat(50) { assertNull(one(pilot, sim).hover) }            // vision still places it: flies on
        sim.poseOff = true
        repeat(25) { one(pilot, sim) }
        repeat(50) { val s = one(pilot, sim); assertNotNull(s.hover); assertEquals(Command.HOLD, s.command) }
        sim.poseOff = false; repeat(10) { one(pilot, sim) }
        assertNull(one(pilot, sim).hover)
    }

    @Test fun hoversWhenTooUnsureForTheDistanceKept() {
        fun blindFor(plan: FlightPlan): Pair<Double, Double> {
            val (pilot, sim) = flying(plan)
            sim.poseOff = true
            val from = sim.nowMs
            val s = until(pilot, sim, 120.0) { it.hover == Hover.UNSURE }
            assertEquals(Hover.UNSURE, s.hover); assertEquals(Command.HOLD, one(pilot, sim).command)
            assertTrue(s.sdM > Pilot.UNSURE_SHARE * plan.rules.nearest_plane_m)
            return (sim.nowMs - from) / 1000.0 to pilot.unsureM
        }
        val (far, farM) = blindFor(TestPlans.wall(clear = 3.0, relief = 1.0))
        val (near, nearM) = blindFor(TestPlans.wall(clear = 0.5, relief = 0.5, faceAway = 3.0, lineAway = 2.0))
        println("flies blind for $far s keeping 4 m (unsure at $farM m), $near s keeping 1 m (unsure at $nearM m)")
        assertEquals(1.0, farM, 1e-9); assertEquals(0.25, nearM, 1e-9)
        assertTrue(near < far / 2, "$near $far"); assertTrue(near < 3.0)
    }

    @Test fun neverNearerThanTheRulesByItsEstimate() {
        // the hold's waypoints are at nearest_plane_m exactly; and a shove towards the rock is backed out of, not flown along
        for (plan in listOf(TestPlans.wall(), TestPlans.wall(clear = 0.5, relief = 0.5, faceAway = 3.0, lineAway = 2.0), TestPlans.boulder(out = 0.0))) {
            val pilot = Pilot(plan); val sim = Sim(plan, 3, TestPlans.CALM)
            val flown = simFly(pilot, sim)
            println("calm, keeping ${plan.rules.nearest_plane_m} m: nearest the planned rock ${flown.nearestPlaneM} m, ${flown.good()} of ${plan.waypoints.size} photographed in place")
            assertEquals(Phase.DONE, flown.ended)
            assertTrue(flown.nearestPlaneM >= plan.rules.nearest_plane_m - 0.02, "${flown.nearestPlaneM}")
            assertTrue(flown.breaches.none { "box" in it || "height" in it }, flown.breaches.toString())
            assertEquals(plan.waypoints.size, flown.photos.size)
        }
        val plan = TestPlans.wall(beyond = false, faceAway = 4.0)
        val (pilot, sim) = flying(plan)
        sim.shove(0.0, plan.rules.nearest_plane_m - 1.0 - sim.y, 0.0)          // a metre inside the limit
        repeat(8) { one(pilot, sim) }
        val th = sim.turn * kotlin.math.PI / 180
        repeat(20) {
            val s = one(pilot, sim)
            if (s.hover == null && sim.y < plan.rules.nearest_plane_m - 0.1) {
                val outwards = -s.command.forward * kotlin.math.cos(th) + s.command.right * kotlin.math.sin(th)
                assertTrue(outwards > 0.1, "should be backing out: ${s.command}")
            }
        }
        repeat(80) { one(pilot, sim) }
        assertTrue(sim.y >= plan.rules.nearest_plane_m - 0.05, "${sim.y}")
    }

    @Test fun stopsShortWhenRangeSaysTheRockIsNearer() {
        // the real rock 1.8 m nearer than the plan's plane: more than relief_m allows for. Only range can know.
        val plan = TestPlans.wall(beyond = false)
        val world = TestPlans.CALM.copy(rockNearerM = 1.8)
        val pilot = Pilot(plan); val sim = Sim(plan, 4, world)
        val flown = simFly(pilot, sim)
        println("rock 1.8 m nearer than planned: nearest the real rock ${flown.nearestRockM} m (clear_m ${plan.rules.clear_m}), " +
            "${flown.photos.count { it.short }} photos from short of their waypoint, ${flown.inTheWay.size} left out")
        assertEquals(Phase.DONE, flown.ended)
        assertTrue(flown.nearestRockM >= plan.rules.clear_m, "${flown.nearestRockM}")
        assertTrue(flown.photos.any { it.short } || flown.inTheWay.isNotEmpty())
        // and with range switched off the same flight would have gone nearer: the test tests something
        val blind = simFly(Pilot(plan), Sim(plan, 4, world.copy(rangeEveryMs = Long.MAX_VALUE / 4)))
        assertTrue(blind.nearestRockM < plan.rules.clear_m - 0.3, "${blind.nearestRockM}")
    }

    @Test fun keepsInsideTheBoxAndTheHeights() {
        val plan = TestPlans.wall(beyond = false)
        val r = plan.rules
        for ((dx, dy, dz) in listOf(Triple(20.0, 0.0, 0.0), Triple(-20.0, 0.0, 0.0), Triple(0.0, 20.0, 0.0), Triple(0.0, 0.0, 70.0), Triple(0.0, 0.0, -20.0))) {
            val (pilot, sim) = flying(plan)
            val before = pilot.shots.size
            // blown out of bounds (z by -20 is underground: only the sign matters here)
            sim.shove(if (dx > 0) r.box.x1 + 1 - sim.x else if (dx < 0) r.box.x0 - 1 - sim.x else 0.0, if (dy > 0) r.box.y1 + 1 - sim.y else 0.0,
                if (dz > 0) r.highest_m + 1 - sim.z else if (dz < 0) r.lowest_m - 0.8 - sim.z else 0.0)
            repeat(10) { one(pilot, sim) }
            val at = sim.place
            repeat(60) {
                val s = one(pilot, sim)
                if (s.photo != null) assertTrue(sim.x > r.box.x0 && sim.x < r.box.x1 && sim.y < r.box.y1 && sim.z > r.lowest_m - 0.1 && sim.z < r.highest_m)
            }
            // it comes straight back in, and takes no photo out there
            if (dx != 0.0) assertTrue(abs(sim.x) < abs(at.x) - 0.5); if (dy != 0.0) assertTrue(sim.y < at.y - 0.5)
            if (dz > 0) assertTrue(sim.z < at.z - 0.5); if (dz < 0) assertTrue(sim.z > at.z + 0.3)
            assertTrue(pilot.shots.size >= before)
        }
        // and by hand outside the box, go isn't taken
        val (pilot, sim) = flying(plan)
        sim.stick = true; one(pilot, sim); sim.stick = false
        sim.shove(r.box.x1 + 2 - sim.x, 0.0, 0.0); repeat(10) { one(pilot, sim) }
        assertTrue(pilot.press(Press.RESUME)); repeat(20) { assertFalse(one(pilot, sim).ready) }
        assertFalse(pilot.press(Press.GO))
    }

    @Test fun speedLimitsAndSlowerNearTheRock() {
        for (plan in listOf(TestPlans.wall(beyond = false), TestPlans.wall(clear = 0.5, relief = 0.5, faceAway = 3.0, lineAway = 2.0, beyond = false))) {
            val pilot = Pilot(plan); val sim = Sim(plan, 5, TestPlans.CALM)
            var fastest = 0.0; var fastestNear = 0.0
            simFly(pilot, sim) { s ->
                if (s != null && s.control) {
                    val v = speed(s.command); val d = max(0.0, sim.y)
                    fastest = max(fastest, v)
                    // no wind here, so what's asked is what's wanted over the ground (give or take the lean into wind it thinks it feels)
                    assertTrue(v <= plan.rules.speed_ms + 0.05, "$v m/s")
                    assertTrue(v <= max(Pilot.CREEP_MS, Pilot.NEAR_RATE * (d + 0.3)) + 0.05, "$v m/s at $d m")
                    assertTrue(abs(s.command.yawRate) <= Pilot.YAW_MAX); assertTrue(abs(s.command.up) <= Pilot.CLIMB_MS)
                    if (d < plan.rules.nearest_plane_m + 0.5) fastestNear = max(fastestNear, v)
                }
            }
            println("keeping ${plan.rules.nearest_plane_m} m: fastest $fastest m/s, fastest within 0.5 m of the limit $fastestNear m/s")
            assertTrue(fastestNear < fastest, "$fastestNear $fastest")
        }
    }

    @Test fun changesBatteryAndGoesOnFromTheSameWaypoint() {
        val plan = TestPlans.wall(beyond = false)
        val pilot = Pilot(plan); val sim = Sim(plan, 6, TestPlans.CALM)
        val first = plan.waypoints.count { it.battery == 0 }
        val s = until(pilot, sim) { it.phase == Phase.BATTERY }
        assertEquals(Phase.BATTERY, s.phase); assertFalse(s.control); assertEquals(first, s.waypoint); assertEquals(first, pilot.shots.size)
        repeat(100) { val q = pilot.step(sim.nowMs, sim.telemetry(), sim.seen()); sim.advance(null, 100); assertFalse(q.control) }     // it waits for the user
        val flown = simFly(pilot, sim)
        assertEquals(Phase.DONE, flown.ended)
        assertEquals(plan.waypoints.map { it.n }, pilot.shots.map { it.n })
    }

    @Test fun keepsEnoughBatteryToComeBack() {
        val plan = TestPlans.wall(beyond = false)
        val (pilot, sim) = flying(plan, photos = 6)
        val need = pilot.reserve()
        assertTrue(need > Pilot.LAND_PCT + 2 && need < 40, "$need")
        sim.battery = need + 3; assertTrue(one(pilot, sim).control)
        sim.battery = need - 1
        val s = one(pilot, sim)
        assertEquals(Phase.RETURNING, s.phase); assertTrue(s.control); assertTrue("low" in s.say)      // it comes home by itself: HomeTest
        sim.stick = true; assertEquals(Phase.HANDED_BACK, one(pilot, sim).phase); sim.stick = false; one(pilot, sim)
        // further from where it took over, more is kept back
        val far = Pilot(plan); val simFar = Sim(plan, 1, TestPlans.CALM)
        until(far, simFar) { far.shots.size >= 18 }
        assertTrue(far.reserve() > Pilot.LAND_PCT)
        // a resume on the same low battery goes nowhere
        assertTrue(pilot.press(Press.RESUME)); repeat(30) { one(pilot, sim) }; assertFalse(pilot.press(Press.GO))
    }

    @Test fun onlyWhileRock() {
        val plan = TestPlans.wall()
        // rock to 9 m up and 5.5 m each side: the shots at 10 and 12 m, and beyond 5.5 m, see none
        val world = TestPlans.CALM.copy(rockTopM = 9.0, rockLeftM = -5.5, rockRightM = 5.5)
        val pilot = Pilot(plan); val sim = Sim(plan, 7, world)
        val flown = simFly(pilot, sim)
        val beyond = plan.waypoints.filter { it.only_while_rock != null }.map { it.n }
        assertEquals(Phase.DONE, flown.ended)
        assertEquals(beyond.sorted(), flown.skipped.sorted())
        assertEquals(plan.waypoints.size - beyond.size, flown.photos.size)
        // the second of each column's two was never flown to: the drone never went above the first's height
        // rock to 11 m up, and on to the right but not the left
        val world2 = TestPlans.CALM.copy(rockTopM = 11.0, rockLeftM = -5.5, rockRightM = 100.0)
        val pilot2 = Pilot(plan); var top = 0.0
        val flown2 = simFly(pilot2, Sim(plan, 7, world2))
        val shot = flown2.photos.map { it.n }.toSet()
        for (w in plan.waypoints) when (w.only_while_rock) {
            "up" -> assertEquals(w.z < 11.0, w.n in shot, "waypoint ${w.n} at ${w.z} m")
            "right" -> assertTrue(w.n in shot)
            "left" -> assertFalse(w.n in shot)
            else -> assertTrue(w.n in shot)
        }
        // "left": once none is seen, every later one that way is left out without being flown to
        val sim3 = Sim(plan, 7, world); val pilot3 = Pilot(plan); var leftmost = 0.0
        simFly(pilot3, sim3) { s -> if (s != null && s.control) { leftmost = min(leftmost, sim3.x); top = max(top, sim3.z) } }
        assertTrue(leftmost > -7.0, "$leftmost"); assertTrue(top < 10.6, "$top")
    }

    @Test fun aViaWaypointIsFlownThroughAndNotPhotographed() {
        val b = TestPlans.boulder()
        val plan = b.copy(waypoints = b.waypoints.map { if (it.n == 3 || it.n == 7) it.copy(via = true) else it })
        val flown = simFly(Pilot(plan), Sim(plan, 9, TestPlans.CALM))
        assertEquals(Phase.DONE, flown.ended)
        assertEquals(plan.waypoints.filter { !it.via }.map { it.n }, flown.photos.map { it.n })
        assertTrue(flown.nearestPlaneM >= plan.rules.nearest_plane_m)
    }

    @Test fun pauseHoversAndResumeGoesOn() {
        val (pilot, sim) = flying()
        val shots = pilot.shots.size
        assertTrue(pilot.press(Press.PAUSE))
        repeat(100) { val s = one(pilot, sim); assertEquals(Phase.PAUSED, s.phase); assertEquals(Command.HOLD, s.command); assertTrue(s.control) }
        assertEquals(shots, pilot.shots.size)
        assertTrue(pilot.press(Press.RESUME))
        until(pilot, sim) { pilot.shots.size > shots }
        assertTrue(pilot.press(Press.STOP)); assertEquals(Phase.DONE, pilot.phase); assertFalse(one(pilot, sim).control)
    }

    /** Lines up and follows; gives the pilot and sim once it's on the rail with the climber climbing. */
    private fun following(world: World = TestPlans.CALM): Pair<Pilot, Sim> {
        val plan = TestPlans.onlyFollow()
        val pilot = Pilot(plan); val sim = Sim(plan, 8, world)
        sim.climbing = true
        until(pilot, sim, 60.0) { it.phase == Phase.FOLLOWING && it.say.startsWith("Following") }
        assertEquals(Phase.FOLLOWING, pilot.phase)
        return pilot to sim
    }

    @Test fun followsTheClimberAlongTheRailAtThePlansDistanceSlowly() {
        val (pilot, sim) = following()
        val rail = pilot.plan.follow!!.rail!!
        var nearest = Double.MAX_VALUE; var offRail = 0.0; var fastest = 0.0; var behind = 0.0
        repeat(1200) {
            val s = one(pilot, sim)
            val c = sim.climberAt()!!
            nearest = min(nearest, sqrt((sim.x - c[0]) * (sim.x - c[0]) + (sim.y - c[1]) * (sim.y - c[1]) + (sim.z - c[2]) * (sim.z - c[2])))
            // the rail here is a straight line up: x and y are the rail's own, z between its ends
            offRail = max(offRail, max(abs(sim.x - rail[0].x), abs(sim.y - rail[0].y)))
            assertTrue(sim.z > rail.first().z - 0.4 && sim.z < rail.last().z + 0.4)
            fastest = max(fastest, speed(s.command)); behind = max(behind, abs(pilot.along - sim.climbed))
        }
        println("following: nearest the climber $nearest m (plan ${pilot.plan.follow!!.away_m}), off the rail by at most $offRail m, " +
            "fastest $fastest m/s, at most $behind steps behind; climber at step ${sim.climbed}, drone at ${pilot.along}")
        assertTrue(sim.climbed > 13.9); assertTrue(abs(pilot.along - sim.climbed) < 1.5, "${pilot.along} ${sim.climbed}")
        assertTrue(nearest > pilot.plan.follow!!.away_m - 0.5, "$nearest"); assertTrue(nearest >= Pilot.PERSON_AWAY_M)
        assertTrue(offRail < 0.3, "$offRail"); assertTrue(fastest <= Pilot.FOLLOW_MS + 0.05); assertTrue(behind < 3.0, "$behind")
    }

    @Test fun hoversWhenTheClimberIsLost() {
        val (pilot, sim) = following()
        repeat(100) { one(pilot, sim) }
        sim.climberHidden = true
        repeat(25) { one(pilot, sim) }
        val along = pilot.along
        repeat(100) { val s = one(pilot, sim); assertEquals(Hover.CLIMBER_LOST, s.hover); assertEquals(Command.HOLD, s.command) }
        assertEquals(along, pilot.along)
        sim.climberHidden = false
        repeat(10) { one(pilot, sim) }
        assertNull(one(pilot, sim).hover)
        // a climber who looks much nearer than planned: hover too
        val t = sim.telemetry()
        val s = pilot.step(sim.nowMs, t, listOf(Seen.Climber(sim.nowMs, 0.5, 0.5, 0.9, 0.9)))
        assertEquals(Hover.CLIMBER_NEAR, s.hover); assertEquals(Command.HOLD, s.command)
        // and a stick touch while following hands back like any other
        sim.stick = true; assertFalse(one(pilot, sim).control); assertEquals(Phase.HANDED_BACK, pilot.phase)
    }

    @Test fun aWildPoseIsDoubtedButAMovedDroneIsBelieved() {
        val (pilot, sim) = flying()
        val before = pilot.place!!
        val t = sim.telemetry()
        pilot.step(sim.nowMs, t, listOf(Seen.Pose(sim.nowMs, Place(before.x + 4, before.y - 3, before.z, 0.0, 0.0), 0.1, 80)))
        assertTrue(abs(pilot.place!!.x - before.x) < 0.2 && abs(pilot.place!!.y - before.y) < 0.2)
        pilot.step(sim.nowMs, t, listOf(Seen.Pose(sim.nowMs, Place(before.x + 1, before.y, before.z, 0.0, 0.0), 0.1, 5)))        // too few matches
        assertTrue(abs(pilot.place!!.x - before.x) < 0.2)
        sim.shove(3.0, 0.0, 0.0)            // really moved, unseen by its velocities: vision keeps saying so
        repeat(15) { one(pilot, sim) }
        assertTrue(abs(pilot.place!!.x - sim.x) < 0.3, "${pilot.place!!.x} ${sim.x}")
    }
}
