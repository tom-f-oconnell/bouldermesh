package sh.boulderme.core

import kotlin.math.cos
import kotlin.math.sin
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class LapTest {
    private val mid = Vec3(0.0, 1.0, 0.0)

    /** Standing `r` metres out at `deg` round the rock, looking `turn` degrees off its middle and `up` metres above it. */
    private fun at(deg: Double, r: Double = 2.5, turn: Double = 0.0, up: Double = 0.0, y: Double = 1.5): CameraPose {
        val a = deg * TestWorld.rad
        val from = Vec3(r * sin(a), y, r * cos(a))
        val b = (deg + 180 + turn) * TestWorld.rad
        return TestWorld.look(from, from + Vec3(sin(b), up - 0.2, cos(b)))
    }

    @Test fun stopsAndSteps() {
        val lap = Lap()
        assertTrue(lap.useful(at(0.0)) && lap.hint(at(0.0)).kind == Hint.Kind.SHOOT, "the first photo")
        lap.add(at(0.0), 2.4)
        assertTrue(!lap.useful(at(0.0)), "nothing new from just here")
        assertTrue(lap.hint(at(0.0)).kind == Hint.Kind.ANGLE, lap.hint(at(0.0)).text)
        assertTrue(lap.useful(at(0.0, turn = 20.0)) && lap.useful(at(0.0, up = 1.0)) && lap.useful(at(0.0, y = 1.9)), "fanned across, up, or held high")
        // a stop of STOP_ENOUGH: on to the next
        for (k in 1 until Lap.STOP_ENOUGH) lap.add(at(0.0, turn = -40.0 + 9 * k), 2.4)
        assertTrue(!lap.useful(at(0.0, turn = 50.0)) && "Step along" in lap.hint(at(0.0, turn = 50.0)).text, lap.hint(at(0.0)).text)
        // a step along is a new stop; a big one asks for one on the way
        assertTrue(lap.useful(at(25.0)) && lap.stopAt(at(25.0).centre) == null)
        assertTrue(lap.bigStep(at(40.0)) && "Big step" in lap.hint(at(40.0)).text && !lap.bigStep(at(20.0)))
        lap.add(at(25.0), 2.4)
        assertEquals(2, lap.stopCount)
        assertTrue(!lap.bigStep(at(40.0)), "from the last photo, it isn't")
    }

    @Test fun closeupsAskForOneFromBack() {
        val lap = Lap()
        repeat(Lap.CLOSE_SHOTS) { lap.add(at(0.0, r = 1.0, turn = 20.0 * it - 20), 0.7) }
        assertEquals("One from a step back", lap.hint(at(0.0, r = 1.0)).text)
        lap.add(at(0.0, r = 1.3, turn = 50.0), 1.6)
        assertTrue("step back" !in lap.hint(at(0.0, r = 1.0)).text)
    }

    @Test fun theMiddleTheMapAndTheLap() {
        val lap = Lap()
        assertNull(lap.centre())
        for (k in 0 until 16) repeat(3) { lap.add(at(k * 22.5, turn = 12.0 * it - 12), 2.5) }
        val c = assertNotNull(lap.centre())
        assertTrue(kotlin.math.hypot(c.x, c.z) < 0.1, "where the photos look: $c")
        assertTrue(lap.covered().all { it } && lap.unfinished() == null && lap.closed(at(5.0).centre))
        val map = lap.map(at(0.0))
        assertTrue(map.gaps.isEmpty() && map.stops.size == 16)
        val d = map.drawn(100.0, 100.0)
        assertTrue(d.phone.y > 50 && kotlin.math.abs(d.phone.x - 50) < 1 && d.tip.y < d.phone.y, "the phone faces up the screen, the middle ahead of it")
        // half way round: the rest is gaps, said at Finish
        val half = Lap()
        for (k in 0 until 8) repeat(3) { half.add(at(k * 22.5, turn = 12.0 * it - 12), 2.5) }
        assertTrue(half.covered().count { !it } >= 5 && half.unfinished()!!.startsWith("Not all the way round"), half.unfinished())
        assertTrue(half.map(at(0.0)).drawn(100.0, 100.0).gaps.isNotEmpty())
    }

    @Test fun aNewSpellStartsAfresh() {
        val lap = Lap()
        lap.add(at(0.0), 2.4); lap.add(at(30.0), 2.4)
        lap.newSpell()
        assertTrue(lap.stopCount == 2 && lap.stops.isEmpty() && !lap.bigStep(at(90.0)), "places before a blink aren't compared with those after")
    }
}
