package sh.boulderme.flyer

import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Seen
import sh.boulderme.core.fly.Telemetry
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class LoopTest {
    private class Fake : Craft {
        var t: Telemetry? = Telemetry(0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, null, null, 4, 12, 80, true, false, true, 100)
        var may: String? = null
        val sent = ArrayList<Command>(); val sticks = ArrayList<Boolean>(); val tilts = ArrayList<Double>(); var shots = 0
        override fun telemetry(nowMs: Long) = t?.let { if (it.atMs == 0L) it.copy(atMs = nowMs) else it }
        override fun mayNot() = may
        override fun sticks(on: Boolean, done: (String?) -> Unit) { sticks += on; done(null) }
        override fun send(c: Command, speed: Double) { sent += c }
        override fun tilt(deg: Double) { tilts += deg }
        override fun shoot(done: (String?) -> Unit) { shots++; done(null) }
        var landings = 0; val order = ArrayList<String>()
        override fun land(done: (String?) -> Unit) { landings++; order += "land after sticks ${sticks.lastOrNull()}"; done(null) }
    }
    private val go = Command(1.0, 0.0, 0.0, 0.0, -20.0)
    private class Mind(val go: Command) : Brain {
        var control = true; var shoot = false; var done = false; var fail = false; var land = false
        val heard = ArrayList<Telemetry>()
        override fun step(nowMs: Long, t: Telemetry, seen: List<Seen>): Step { heard += t; if (fail) error("boom"); return Step(go, control, shoot, "going", done, land) }
    }
    private fun loop(c: Fake, b: Brain, said: ArrayList<String> = ArrayList()) = Loop(c, b, 1.5) { said += it }

    @Test fun fliesWhatTheBrainSays() {
        val c = Fake(); val l = loop(c, Mind(go).apply { shoot = true }); l.start(); l.tick(10); l.tick(60)
        assertEquals(listOf(true), c.sticks); assertEquals(listOf(go, go), c.sent); assertEquals(listOf(-20.0), c.tilts)
        assertEquals(2, c.shots); assertTrue(l.holding)
    }

    @Test fun commandsNothingWhileTheBrainHasNoControl() {
        val c = Fake(); val m = Mind(go).apply { control = false }; val l = loop(c, m); l.start(); l.tick(10); l.tick(60)
        assertTrue(c.sent.isEmpty()); assertTrue(c.sticks.isEmpty()); assertTrue(c.tilts.isEmpty()); assertEquals(2, m.heard.size)
        m.control = true; l.tick(110); assertEquals(listOf(true), c.sticks); assertEquals(listOf(go), c.sent)
        m.control = false; l.tick(160); assertEquals(listOf(true, false), c.sticks); assertEquals(Command.HOLD, c.sent.last()); assertFalse(l.holding)
        l.tick(210); assertEquals(2, c.sent.size)
    }

    @Test fun nothingBeforeStartOrAfterStop() {
        val c = Fake(); val l = loop(c, Mind(go)); l.tick(10); assertTrue(c.sent.isEmpty())
        l.start(); l.tick(20); l.stop("x"); val n = c.sent.size; l.tick(30); l.start(); l.tick(40)
        assertEquals(n, c.sent.size); assertEquals(Command.HOLD, c.sent.last()); assertEquals(listOf(true, false), c.sticks); assertFalse(l.running)
    }

    @Test fun aTouchedStickGivesItBackWhateverTheBrainSays() {
        val c = Fake(); val l = loop(c, Mind(go)); l.start(); l.tick(10)
        c.t = c.t!!.copy(stickTouched = true); l.tick(60); l.tick(110)
        assertFalse(l.holding); assertEquals(listOf(true, false), c.sticks); assertEquals(listOf(go, Command.HOLD), c.sent); assertTrue(l.running)
    }

    @Test fun givesItBackWhenItMayNotCommand() {
        val c = Fake().apply { may = "the simulator isn't running" }; val l = loop(c, Mind(go)); l.start(); l.tick(10)
        assertTrue(c.sent.isEmpty()); assertTrue(c.sticks.isEmpty()); assertTrue("simulator" in l.last.says)
        c.may = null; l.tick(60); assertTrue(l.holding); c.may = "no"; l.tick(110)
        assertFalse(l.holding); assertEquals(listOf(true, false), c.sticks); assertEquals(Command.HOLD, c.sent.last())
    }

    @Test fun oldTelemetryIsALostLinkToTheBrainAndNoneGivesItBack() {
        val c = Fake(); val m = Mind(go); val l = loop(c, m); l.start(); l.tick(10)
        c.t = c.t!!.copy(atMs = 100); l.tick(900); assertTrue(m.heard.last().linkOk); l.tick(1200); assertFalse(m.heard.last().linkOk)
        c.t = null; l.tick(1250); assertFalse(l.holding); assertEquals(false, c.sticks.last())
    }

    @Test fun landsOnlyWhenTheBrainSaysAndAfterGivingTheSticksBack() {
        val c = Fake(); val m = Mind(go); val said = ArrayList<String>(); val l = loop(c, m, said); l.start(); l.tick(10)
        assertEquals(0, c.landings)
        m.control = false; m.land = true; l.tick(60)
        assertEquals(1, c.landings); assertEquals(listOf("land after sticks false"), c.order); assertFalse(l.holding); assertTrue(said.any { "Landing" in it })
        // a stick held that tick: the person has it, and it isn't told to land
        val d = Fake(); val n = Mind(go); val k = loop(d, n); k.start(); k.tick(10)
        d.t = d.t!!.copy(stickTouched = true); n.control = false; n.land = true; k.tick(60)
        assertEquals(0, d.landings); assertFalse(k.holding)
    }

    @Test fun aFailingOrFinishedBrainEndsIt() {
        val c = Fake(); val l = loop(c, Mind(go)); l.start(); l.tick(10)
        (Mind(go).apply { fail = true }).let { m -> val d = Fake(); val k = loop(d, m); k.start(); k.tick(10); assertFalse(k.running); assertTrue(d.sent.isEmpty()) }
        val d = Fake(); val m = Mind(go); val said = ArrayList<String>(); val k = loop(d, m, said); k.start(); k.tick(10); m.done = true; k.tick(60); k.tick(110)
        assertFalse(k.running); assertEquals(listOf(true, false), d.sticks); assertEquals(listOf(go, Command.HOLD), d.sent); assertEquals(listOf("going"), said)
    }
}
