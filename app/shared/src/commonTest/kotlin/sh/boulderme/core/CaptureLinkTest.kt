package sh.boulderme.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class CaptureLinkTest {
    private val plan = Plan(
        mesh = "abcdef01", frame = Frame(metresPerUnit = 0.5),
        sets = listOf(PlanSet("5e7aaaaa", "New to the gym's library", targets = listOf("h0", "h1", "h2"))),
        targets = listOf(
            Target("h0", "hold", listOf(0.0, 1.0, 0.0), listOf(1.0, 0.0, 0.0), 0.3, prio = 3, sets = listOf("5e7aaaaa"), holds = listOf("aaaaaa01")),
            Target("h1", "hold", listOf(1.0, 1.0, 0.0), listOf(1.0, 0.0, 0.0), 0.3, prio = 3, sets = listOf("5e7aaaaa"), holds = listOf("aaaaaa02", "aaaaaa03")),
            Target("h2", "hold", listOf(2.0, 1.0, 0.0), listOf(1.0, 0.0, 0.0), 0.3, prio = 3, sets = listOf("5e7aaaaa"), holds = listOf("aaaaaa04"))))

    private fun link(vararg q: Pair<String, String?>, scheme: String = "bouldermesh", host: String = "capture") = CaptureLink.of(scheme, host, q.toMap())

    @Test fun readsALink() {
        val l = link("mesh" to "abcdef01", "name" to " Wall 2 ", "set" to "5e7aaaaa", "hold" to "aaaaaa03", "server" to "https://boulderme.sh")!!
        assertEquals(CaptureLink("abcdef01", "Wall 2", "5e7aaaaa", "aaaaaa03", "https://boulderme.sh"), l)
        assertTrue(l.oneHold)
        assertFalse(l.elsewhere("https://boulderme.sh/"))
        assertTrue(l.elsewhere("http://10.0.2.2:8470"))
        assertNull(link("mesh" to "abcdef01", host = "pair"))
        assertNull(link("mesh" to "abcdef01", scheme = "https"))
        assertNull(link("mesh" to "../etc"), "a mesh's id, or nothing")
        val whole = link("mesh" to "abcdef01", "set" to "5e7aaaaa")!!       // a set with no hold: the whole mesh
        assertEquals("A mesh", whole.name)
        assertFalse(whole.oneHold)
        assertNull(whole.focus(plan))
    }

    @Test fun focusIsTheHoldAlone() {
        val f = link("mesh" to "abcdef01", "set" to "5e7aaaaa", "hold" to "aaaaaa03")!!.focus(plan)!!
        assertEquals(Focus(listOf("5e7aaaaa"), left = listOf("h0", "h2")), f)
        val p = BetaDrafts.focused(plan, f)
        assertEquals(listOf("h1"), p.sets.first { it.id == BetaDrafts.FOCUS }.targets)       // the target the hold is one of, merged with another
        assertNull(link("mesh" to "abcdef01", "set" to "5e7aaaaa", "hold" to "aaaaaa09")!!.focus(plan), "not in this copy of the plan")
        assertNull(link("mesh" to "abcdef01", "set" to "5e7bbbbb", "hold" to "aaaaaa01")!!.focus(plan))
    }
}
