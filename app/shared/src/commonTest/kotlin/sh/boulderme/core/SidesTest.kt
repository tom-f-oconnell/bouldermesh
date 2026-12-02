package sh.boulderme.core

import kotlin.test.Test
import kotlin.test.assertEquals

/** The sides of a hold a close capture asks for, where the plan says which (a gym library's hold: what it hasn't seen of it faces). */
class SidesTest {
    private fun wanted(sides: List<String>?, y: Double = 1.0): Set<Int> {
        val base = TestWorld.plan()
        val hold = Target("g1", "hold", listOf(0.0, y, 0.0), listOf(0.0, 0.0, 1.0), 0.12, prio = 3, sets = listOf("s1"), holds = listOf("aaaaaa01"), detailM = 0.04, sides = sides)
        val cov = Coverage(base.copy(targets = base.targets + hold, sets = listOf(PlanSet("s1", "New to the gym's library", targets = listOf("g1")))), null)
        cov.scope = Scope(minPrio = 3, set = "s1")
        return cov.sidesWanted(cov.state("g1")!!)
    }

    @Test fun onlyTheSidesAskedFor() {
        val all = setOf(Coverage.SIDE_FRONT, Coverage.SIDE_LEFT, Coverage.SIDE_RIGHT, Coverage.SIDE_ABOVE, Coverage.SIDE_BELOW)
        assertEquals(all, wanted(null))
        assertEquals(setOf(Coverage.SIDE_FRONT, Coverage.SIDE_BELOW), wanted(listOf("below")), "straight on, as ever, and below")
        assertEquals(setOf(Coverage.SIDE_FRONT, Coverage.SIDE_LEFT, Coverage.SIDE_ABOVE), wanted(listOf("left", "above")))
        assertEquals(setOf(Coverage.SIDE_FRONT), wanted(listOf("front")))
        assertEquals(all, wanted(emptyList()))
        assertEquals(all, wanted(listOf("sideways")), "none it knows: every side")
        // a hold 20 cm off the floor: below is where no phone can be, so every side that can be had is asked for instead
        assertEquals(all - Coverage.SIDE_BELOW, wanted(listOf("below"), y = 0.16))
    }
}
