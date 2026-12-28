package sh.boulderme.core.carrier

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class TagLandingTest {
    private data class End(val phase: Landing, val offM: Double, val tries: Int, val s: Double)

    private val why = HashMap<String, Int>()
    private fun land(seed: Long, air: Air, fins: Boolean = true): End {
        val r = kotlin.random.Random(seed)
        val m = FakeMini(seed, air, n = r.nextDouble(-0.8, 0.8), e = r.nextDouble(-0.8, 0.8), h = 3.0, yaw = r.nextDouble(-40.0, 40.0))
        m.on = true
        val l = TagLanding()
        var now = 0L
        var was = Landing.SEARCH
        while (now < 240_000) {
            val s = l.step(now, m.mark(now), m.h, m.flying, m.fins(now), fins, own(m.says(now)!!))
            if (s.phase == Landing.LANDED || s.phase == Landing.GAVE_UP) { why[s.says] = (why[s.says] ?: 0) + 1; return End(s.phase, hypot(m.n, m.e), l.tried, now / 1000.0) }
            if (s.phase == Landing.UP && was != Landing.UP) why[s.says] = (why[s.says] ?: 0) + 1
            was = s.phase
            repeat(5) { m.fly(s.command, 0.02, now); now += 20 }
        }
        return End(l.phase, 9.9, l.tried, 240.0)
    }

    @Test fun landsWithinTheBarsReach() {
        for ((name, air) in listOf("calm" to Air(0.0, 0.05), "breezy" to Air(), "gusty" to Air(2.0, 0.3))) {
            val all = (1L..300L).map { land(it, air) }
            val down = all.filter { it.phase == Landing.LANDED }
            val off = down.map { it.offM }.sorted()
            println("$name: ${down.size} of ${all.size} landed, middling ${(off[off.size / 2] * 100).toInt()} cm off, 95% within ${(off[off.size * 95 / 100] * 100).toInt()}, worst ${(off.last() * 100).toInt()}; " +
                "${down.count { it.tries == 0 }} at the first try; middling ${down.map { it.s }.sorted()[down.size / 2].toInt()} s; $why"); why.clear()
            val near = off.count { it < 0.10 }.toDouble() / all.size     // what the bars can take; the rest go up again (Visit)
            // gusty: mostly it can't, and gives up. What's asked of it is that it never comes down beside the carrier: Gate.mini() is what keeps it from trying
            println("$name: ${(near * 100).toInt()}% within the bars' reach")
            assertTrue(near >= mapOf("calm" to 0.97, "breezy" to 0.75, "gusty" to 0.0)[name]!!, "$name: $near")
            assertTrue(off.last() < 0.35, "$name: always on the tray or a door")
        }
    }

    @Test fun goesUpAndGivesUpWhenTheCarriersCamerasDisagree() {
        val all = (1L..40L).map { land(it, Air(finsOff = 0.25)) }
        assertTrue(all.all { it.phase == Landing.GAVE_UP }, "$all")
        assertTrue(all.all { it.tries == TagLanding.TRIES })
    }

    @Test fun neverComesDownOnMarksItCantSee() {
        val l = TagLanding()
        var up = 0.0
        for (i in 0..400) { val s = l.step(i * 100L, null, 3.0, true); assertTrue(s.command.up >= 0); up += s.command.up }
        assertEquals(Landing.GAVE_UP, l.phase)
    }

    @Test fun theCarriersViewIsTheMinisOwnTurnedRound() {
        // the Mini 1 m to the right of the tray's middle and facing right: the middle is behind it
        val m = fromCarrier(0, 1.0, 0.0, 2.0, 90.0)
        assertTrue(abs(m.forward + 1) < 1e-9 && abs(m.right) < 1e-9)
        val s = fromCarrier(0, 0.0, 1.0, 2.0, 90.0)      // ahead of the middle, facing right: it's to the right
        assertTrue(abs(s.right - 1) < 1e-9 && abs(s.forward) < 1e-9)
    }
}
