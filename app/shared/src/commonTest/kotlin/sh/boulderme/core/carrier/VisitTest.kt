package sh.boulderme.core.carrier

import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Telemetry
import kotlin.math.hypot
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class VisitTest {
    /** A whole parked carrier, stepped ten times a second. */
    private class Site(seed: Long = 1, air: Air = Air(), errandS: Double = 40.0) {
        val dock = FakeDock(); val mini = FakeMini(seed, air)
        var now = 0L; val clock0 = 1_798_000_000_000L
        var weather: Weather? = Weather(2.0, 3.0, 5.0)
        var power: Power? = Power(1400.0, 1685.0, 380.0, 15.0, 60.0)
        var fire: Fire? = Fire(emptyList())
        var blocked = false
        var heard = true; private var n = 0L
        var left = false
        val visit = Visit({ object : Errand {
            private var t0 = -1L
            override fun step(nowMs: Long, t: Telemetry): Command? { if (t0 < 0) t0 = nowMs; val s = (nowMs - t0) / 1000.0; return if (s > errandS) null else Command(if (s < 12) 0.8 else 0.0, 0.3, 0.1, 5.0, -20.0) }
        } })
        var last: Doing? = null
        val stages = ArrayList<Stage>()
        private var presses = 0

        fun step(vararg asks: Ask, madeMsAgo: Long = 500): Doing {
            val clock = clock0 + now
            val orders = asks.map { Order(++n, it, clock - madeMsAgo) }
            val d = visit.step(Words(now, clock, dock.said(now), power, weather, mini.says(now), mini.mark(now).takeIf { mini.flying }, mini.fins(now).takeIf { mini.flying }, blocked,
                mini.n to mini.e, null, orders, heard, fire))
            d.move?.let { dock.ask(it) }
            if (dock.pressed > presses) { presses = dock.pressed; mini.on = !mini.on; if (mini.on) mini.battery = dock.inMini; dock.miniOn = mini.on; check(dock.watts() == 0.0) }
            dock.offered = d.charge?.mini == true
            if (mini.flying) dock.inMini = mini.battery
            if (d.takeOff && mini.h == 0.0) { check(dock.bars < 0.03 && dock.doors > 0.98 && dock.tray > 83) { "took off from a shut dock" }; mini.flying = true; dock.mini = false }
            check(d.mini == null || mini.flying) { "commanded on the ground" }
            check(!d.goHome || (dock.doors == 0.0 && (!dock.mini || dock.bars > 0.98))) { "left with the dock open" }
            if (d.goHome) left = true
            repeat(5) { mini.fly(d.mini ?: if (d.takeOff || d.stage == Stage.RISING) Command(0.0, 0.0, 0.6, 0.0, -90.0) else null, 0.02, now); now += 20 }
            dock.props = !mini.flying
            if (!mini.flying && !dock.mini && hypot(mini.n, mini.e) < 0.10) { dock.mini = true }
            dock.run(0.1)
            if (dock.mini && dock.bars > 0.98) { mini.n = 0.0; mini.e = 0.0 }
            if (stages.lastOrNull() != d.stage) stages += d.stage
            last = d
            return d
        }
        fun until(s: Stage, maxS: Int = 600) { var i = 0; while (visit.stage != s) { step(); check(i++ < maxS * 10) { "still ${visit.stage} (${last?.says}; ${visit.stuck}) after $maxS s, waiting for $s" } } }
        /** The Mini wakes for a moment at this charge, so that the visit has heard it. */
        fun drained(p: Double) { mini.battery = p; mini.on = true; step(); mini.on = false }
        fun ask(a: Ask): Answer = step(a).answers.single()
    }

    @Test fun aWholeVisitTwice() {
        val s = Site()
        s.dock.inMini = 96.0
        assertTrue(s.ask(Ask.OPEN).done); s.until(Stage.READY)
        repeat(2) {
            assertTrue(s.ask(Ask.FLY).done, "${s.last}"); s.until(Stage.WORKING); s.until(Stage.LANDING); s.until(Stage.READY)
            assertTrue(s.dock.mini && s.dock.bars > 0.98)
            assertTrue(s.dock.reach < 1.1 && s.dock.tray < 1.6)
            s.dock.inMini = 30.0; s.drained(30.0)
            assertFalse(s.ask(Ask.FLY).done, "at 30%")
            var min = 0; while (s.dock.inMini < 100) { repeat(600) { s.step() }; check(++min < 150) }
            println("charged from 30% in $min min"); repeat(1200) { s.step() }
            assertEquals(100.0, s.visit.miniPercent); assertFalse(s.last!!.charge!!.mini)
        }
        assertTrue(s.ask(Ask.SHUT).done); s.until(Stage.SHUT)
        assertTrue(s.ask(Ask.HOME).done, "${s.last}"); repeat(50) { s.step() }; assertTrue(s.left); assertTrue(s.dock.reach > 95)
        assertNull(s.visit.stuck)
    }

    @Test fun manyVisitsInDifferentAirNeverBreakAnything() {
        var landed = 0; val stuck = ArrayList<String>()
        for (seed in 1L..60L) {
            val s = Site(seed, Air(windMs = seed % 4 * 0.6, gustMs = 0.05 + seed % 5 * 0.05), errandS = 10.0)
            s.dock.inMini = 96.0
            s.ask(Ask.OPEN); s.until(Stage.READY); s.ask(Ask.FLY); s.until(Stage.LANDING)
            var i = 0
            while (s.visit.stage != Stage.READY && s.visit.stage != Stage.STUCK && i++ < 3000) s.step()
            if (s.visit.stage == Stage.READY) landed++ else stuck += "$seed: ${s.visit.stage} ${s.visit.stuck ?: s.last?.says}"
        }
        println("visits: $landed of 60 back in the dock; $stuck")
        assertTrue(landed >= 58, "$landed: $stuck")
    }

    @Test fun waitsAboveWhileSomethingIsOnTheTray() {
        val s = Site(errandS = 10.0); s.dock.inMini = 96.0
        s.ask(Ask.OPEN); s.until(Stage.READY); s.ask(Ask.FLY); s.until(Stage.LANDING)
        s.blocked = true
        repeat(300) { s.step() }
        assertEquals(Stage.LANDING, s.visit.stage); assertTrue(s.mini.h > Visit.BLOCKED_M, "${s.mini.h}"); assertTrue("on the tray" in s.last!!.says)
        s.blocked = false
        s.until(Stage.READY); assertTrue(s.dock.mini)
    }

    @Test fun theDockingCamerasLinesAreRead() {
        val l = Wire.looked("""{"n": 5, "ageMs": 80, "deck": "mini", "x": 0.05, "y": -0.02, "z": 0.3, "turn": 4.0}""")!!
        val m = l.mark(1000)!!
        assertEquals(920, m.atMs); assertEquals(0.3, m.below); assertTrue(hypot(m.forward, m.right) in 0.053..0.055 && m.right < 0)
        assertNull(Wire.looked("""{"n": 6, "ageMs": 80, "deck": "other"}""")!!.mark(1000))
        assertEquals("""{"eyes":"away","n":7}""", Wire.tell(Look.at(Stage.WORKING, 9.0), 7))
        assertEquals(Look.WATCH, Look.at(Stage.LANDING, 0.2)); assertEquals(Look.OFF, Look.at(Stage.READY, null))
    }

    @Test fun comesBackByItselfWhenThePersonCantBeHeard() {
        val s = Site(errandS = 1000.0); s.dock.inMini = 96.0
        s.ask(Ask.OPEN); s.until(Stage.READY); s.ask(Ask.FLY); s.until(Stage.WORKING)
        s.heard = false
        s.until(Stage.RETURNING, 20); s.until(Stage.READY)
    }

    @Test fun comesBackOnAWeakBatteryAndInGusts() {
        val s = Site(errandS = 3000.0); s.dock.inMini = 96.0
        s.ask(Ask.OPEN); s.until(Stage.READY); s.ask(Ask.FLY); s.until(Stage.WORKING); s.mini.battery = 34.0; s.until(Stage.RETURNING, 2)
        val g = Site(errandS = 3000.0); g.dock.inMini = 96.0
        g.ask(Ask.OPEN); g.until(Stage.READY); g.ask(Ask.FLY); g.until(Stage.WORKING); g.weather = Weather(4.0, 7.0, 7.0); g.until(Stage.RETURNING, 2)
    }

    @Test fun stopMeansStopUntilComeBack() {
        val s = Site(errandS = 1000.0); s.dock.inMini = 96.0
        s.ask(Ask.OPEN); s.until(Stage.READY); s.ask(Ask.FLY); s.until(Stage.WORKING); repeat(30) { s.step() }
        assertTrue(s.ask(Ask.STOP).done)
        repeat(100) { val d = s.step(); assertEquals(0.0, d.mini!!.forward); assertEquals(0.0, d.mini!!.up) }
        assertTrue(s.ask(Ask.BACK_OFF).done)
        val at = s.mini.n to s.mini.e; repeat(100) { s.step() }
        assertTrue(hypot(s.mini.n - at.first, s.mini.e - at.second) in 2.5..6.0)
        assertTrue(s.ask(Ask.COME_BACK).done); s.until(Stage.READY)
    }

    @Test fun lateAndRepeatedOrdersArentDone() {
        val s = Site()
        val late = s.step(Ask.OPEN, madeMsAgo = 60_000).answers.single()
        assertFalse(late.done); assertEquals(Stage.SHUT, s.visit.stage)
        val o = Orders(); val one = Order(5, Ask.OPEN, 1000)
        assertNull(o.take(one, 1500)); assertNotNull(o.take(one, 1600)); assertNotNull(o.take(Order(4, Ask.FLY, 1500), 1600))
    }

    @Test fun aJamStopsEverythingAndTheMiniStaysHeld() {
        val s = Site(); s.dock.inMini = 96.0
        s.ask(Ask.OPEN); s.until(Stage.READY); s.dock.jam = Move.Reach(false)
        s.ask(Ask.FLY); s.until(Stage.STUCK, 60)
        assertTrue("too long" in s.visit.stuck!!); val made = s.dock.made.size
        repeat(300) { s.step(Ask.FLY) }
        assertEquals(made, s.dock.made.size); assertTrue(s.dock.bars > 0.98)
        s.dock.jam = null
        assertNull(s.visit.clear(s.dock.said(s.now)!!, s.now)); s.until(Stage.READY)
    }

    @Test fun aPlugThatGivesNothingIsSaid() {
        val s = Site(); s.dock.badPlug = true; s.drained(40.0); s.ask(Ask.OPEN); s.until(Stage.READY); repeat(1000) { s.step() }
        assertTrue("takes no charge" in s.last!!.charge!!.why, s.last!!.charge!!.why); assertEquals(40.0, s.visit.miniPercent)
    }

    @Test fun aSilentDockStopsIt() { val s = Site(); s.ask(Ask.OPEN); s.dock.silent = true; s.until(Stage.STUCK, 10) }

    @Test fun shutsItselfWhenTheWindGetsUpAndWontLeaveWithTooLittle() {
        val s = Site(); s.ask(Ask.OPEN); s.until(Stage.READY)
        s.weather = Weather(7.0, 9.0, 12.0); s.until(Stage.SHUT, 60)
        s.weather = Weather(2.0, 3.0, 3.0); s.power = Power(300.0, 1685.0, 380.0, 15.0)
        assertFalse(s.ask(Ask.HOME).done); assertFalse(s.left)
        s.power = Power(900.0, 1685.0, 380.0, 15.0); s.weather = null
        assertFalse(s.ask(Ask.HOME).done, "nothing known of the weather")
    }

    @Test fun fireDangerKeepsBothOnTheGround() {
        val s = Site(); s.dock.inMini = 96.0
        for (f in listOf(null, Fire(listOf("Red Flag Warning")))) {
            s.fire = f
            val a = s.ask(Ask.HOME); assertFalse(a.done); assertTrue("fire danger" in a.says, a.says); assertFalse(Ask.HOME in s.last!!.may)
        }
        assertTrue(s.ask(Ask.OPEN).done, "the dock may still open"); s.until(Stage.READY)
        assertTrue("Red Flag" in s.ask(Ask.FLY).says)
        assertNotNull(Gate.leave(Weather(2.0, 3.0, 5.0), Power(1685.0, 1685.0, 380.0, 15.0), 380.0, null))
        assertNull(Gate.leave(Weather(2.0, 3.0, 5.0), Power(1685.0, 1685.0, 380.0, 15.0), 380.0, Fire(emptyList())))
    }

    @Test fun aWarningBringsTheMiniBackAndSilenceDoesnt() {
        val s = Site(errandS = 1000.0); s.dock.inMini = 96.0
        s.ask(Ask.OPEN); s.until(Stage.READY); s.ask(Ask.FLY)
        s.until(Stage.WORKING); s.fire = null; repeat(50) { s.step() }; assertEquals(Stage.WORKING, s.visit.stage)
        s.fire = Fire(listOf("Red Flag Warning")); s.until(Stage.RETURNING, 2); s.until(Stage.READY)
        assertFalse(s.ask(Ask.FLY).done)
    }

    @Test fun aWarningBeforeItLetsGoOfTheMiniStopsTheFlight() {
        val s = Site(); s.dock.inMini = 96.0
        s.ask(Ask.OPEN); s.until(Stage.READY); assertTrue(s.ask(Ask.FLY).done)
        s.fire = Fire(listOf("Red Flag Warning")); s.until(Stage.SLEEPING); s.until(Stage.READY)
        assertFalse(s.mini.flying); assertTrue(s.dock.mini)
    }

    @Test fun charging() {
        assertTrue(Charger.decide(Power(1200.0, 1685.0, 380.0, 15.0), 20, true, 18.0).mini)
        assertFalse(Charger.decide(Power(500.0, 1685.0, 380.0, 15.0), 20, true, 18.0).mini, "kept for the way home")
        assertTrue(Charger.decide(Power(500.0, 1685.0, 380.0, 15.0, 100.0), 20, true, 18.0).mini, "from the sun")
        assertFalse(Charger.decide(Power(1200.0, 1685.0, 380.0, 15.0), 20, true, 2.0).mini, "too cold")
        assertFalse(Charger.decide(Power(1200.0, 1685.0, 380.0, 15.0), 98, true, 18.0).mini, "full")
        assertFalse(Charger.decide(Power(1200.0, 1685.0, 380.0, 15.0), 20, false, 18.0).mini, "on, or not plugged in")
        assertFalse(Charger.decide(Power(1200.0, 1685.0, 380.0, -3.0), 20, true, 18.0).carrier, "too cold")
        val on = (0L until 1440L).count { Dish.on(it * 60_000, false, false, Power(1000.0, 1685.0, 380.0, 15.0)) }
        assertEquals(24 * Dish.ON_MIN, on)
    }

    @Test fun everyMoveIsRefusedWhenItWouldBreakSomething() {
        // each reachable-looking state against each movement: what mayNot() lets through, the made-up dock must survive
        val moves = listOf(Move.Doors(true), Move.Doors(false), Move.TrayTo(0.0), Move.TrayTo(85.0), Move.Bars(true), Move.Bars(false), Move.Reach(true), Move.Reach(false))
        var let = 0; var all = 0
        for (doors in listOf(0.0, 0.5, 1.0)) for (tray in listOf(0.0, 30.0, 85.0)) for (bars in listOf(0.0, 1.0)) for (reach in listOf(0.0, 40.0, 96.0)) for (there in listOf(true, false)) for (m in moves) {
            if (tray > 0 && (doors < 1.0 || reach < 90)) continue       // can't be
            val d = FakeDock(there); d.doors = doors; d.tray = tray; d.bars = bars; d.reach = reach
            all++
            if (Dock.mayNot(m, d.said(0)!!) != null) continue
            let++
            d.ask(m); repeat(200) { d.run(0.1) }
        }
        println("$let of $all movements let through, none broke it")
        assertTrue(let in 40 until all)
    }

    @Test fun theLinksWords() {
        assertEquals(Fire(listOf("a")), Wire.fire("""{"no":["a"],"notes":["b"]}""")); assertNull(Wire.fire("{}"))
        val r = Report(n = 3, atMs = 5, stage = Stage.READY, says = "Open.", may = listOf(Ask.FLY), dock = FakeDock().said(5), power = Power(1.0, 2.0, 3.0, 4.0))
        val s = Wire.write(r); assertEquals(r, Wire.report(s)); println("a report is ${s.length} bytes: $s")
        assertEquals(Order(2, Ask.STOP, 10), Wire.order("""{"n":2,"ask":"STOP","madeMs":10,"later":true}""")); assertNull(Wire.order("nonsense")); assertNull(Wire.order("""{"n":2,"ask":"DANCE","madeMs":10}"""))
        assertEquals("""{"do":{"type":"tray","mm":85.0}}""", Wire.tell(Move.TrayTo(85.0)))
    }
}
