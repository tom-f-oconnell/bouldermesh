package sh.boulderme.core.fly

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * Whole plans flown in the simulator's weather over many seeds. The numbers are printed to be read (and reported as
 * they come): the asserts are only the limits that must hold whatever the seed.
 */
class SimTest {
    private val seeds = 0L until 40L
    private val OUTSIDE_M = 0.3

    private fun campaign(title: String, plan: FlightPlan, world: World): List<Flown> {
        val all = seeds.map { seed -> simFly(Pilot(plan), Sim(plan, seed, world)) }
        val r = plan.rules
        val planned = plan.waypoints.size
        fun f(v: Double) = ((v * 100).toLong() / 100.0).toString()
        println("== $title: ${seeds.count()} seeds, $planned waypoints, keeping ${r.nearest_plane_m} m from the planned rock and ${r.clear_m} m from the real one")
        println("   nearest the real rock: least ${f(all.minOf { it.nearestRockM })} m, middle ${f(all.map { it.nearestRockM }.sorted()[all.size / 2])} m" +
            "; nearest the planned rock: least ${f(all.minOf { it.nearestPlaneM })} m")
        println("   photographed within 0.5 m and 6 degrees of where they should be: ${all.sumOf { it.good() }} of ${all.sumOf { it.photos.size }} photos taken" +
            " (${planned * all.size} planned; ${all.sumOf { it.skipped.size }} left out for no rock there, ${all.sumOf { it.inTheWay.size }} for rock in the way; ${all.sumOf { f -> f.photos.count { it.short } }} taken from short of the waypoint)")
        println("   worst photo ${f(all.maxOf { f -> f.photos.maxOfOrNull { it.offM } ?: 0.0 })} m off; flights finished: ${all.count { it.ended == Phase.DONE }}" +
            "; time ${f(all.map { it.seconds }.average() / 60)} min a flight, of it hovering blind ${f(all.map { it.hoverSeconds }.average())} s" +
            "; fastest over the ground ${f(all.maxOf { it.fastestMs })} m/s; estimate's sd while flying at most ${f(all.maxOf { it.worstSdM })} m; furthest outside the box or heights ${f(all.maxOf { it.outsideM })} m")
        val broke = all.withIndex().filter { it.value.breaches.isNotEmpty() }
        println("   seeds that broke a limit in truth: ${broke.size}" + broke.joinToString("") { "\n     seed ${it.index}: ${it.value.breaches.joinToString("; ")} (nearest real ${f(it.value.nearestRockM)} m)" })
        // what must hold whatever the seed: every flight ends, the real rock is never nearer than clear_m, and the truth is
        // never further outside the box or the heights than vision's own error can put it (the pilot keeps them by its estimate)
        assertTrue(all.all { it.ended == Phase.DONE }, "a flight didn't finish")
        assertTrue(all.all { it.nearestRockM >= r.clear_m }, "nearer the real rock than clear_m")
        assertTrue(all.all { it.outsideM <= OUTSIDE_M }, "outside the box or heights by more than $OUTSIDE_M m")
        return all
    }

    @Test fun aWallAsPlanned() {
        val plan = TestPlans.wall()
        campaign("a wall, the rock 0.4 m nearer than planned and 0.3 m bumpy", plan, World())
    }

    @Test fun aWallMuchNearerThanPlanned() {
        val plan = TestPlans.wall()
        campaign("a wall, the rock 1.5 m nearer than planned (more than relief_m)", plan, World(rockNearerM = 1.5))
    }

    @Test fun aWallFromOneMetre() {
        val plan = TestPlans.wall(clear = 0.5, relief = 0.5, faceAway = 3.0, lineAway = 2.0)
        assertEquals(1.0, plan.rules.nearest_plane_m)
        campaign("a wall from 1 m (clear 0.5 + relief 0.5), the rock 0.2 m nearer and 0.1 m bumpy", plan, World(rockNearerM = 0.2, bumpM = 0.1))
    }

    @Test fun aWallInRoughWeatherWithPoorVision() {
        val plan = TestPlans.wall()
        campaign("a wall, gusts 0.6 m/s, answering in 0.7 s, vision twice as noisy and 10% wild, video lost every 15 s", plan,
            World(gustMs = 0.6, lagS = 0.7, poseSdM = 0.25, poseBiasM = 0.15, poseWildShare = 0.10, dropEveryS = 15.0, velBiasMs = 0.1))
    }

    @Test fun roundABoulder() {
        val plan = TestPlans.boulder()
        campaign("round a boulder, 0.4 m bigger than its footprint", plan, World())
    }

    @Test fun theSameSeedFliesTheSameFlight() {
        val plan = TestPlans.wall()
        val a = simFly(Pilot(plan), Sim(plan, 11, World())); val b = simFly(Pilot(plan), Sim(plan, 11, World()))
        assertEquals(a.nearestRockM, b.nearestRockM); assertEquals(a.seconds, b.seconds); assertEquals(a.photos.map { it.offM }, b.photos.map { it.offM })
    }
}
