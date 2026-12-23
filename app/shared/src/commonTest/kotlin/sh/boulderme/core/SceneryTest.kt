package sh.boulderme.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SceneryTest {
    private val rock = Vec3(0.0, 1.0, 0.0)

    /** A camera at `from`, held level, looking the way given (horizontally). */
    private fun facing(from: Vec3, way: Vec3) = TestWorld.look(from, from + Vec3(way.x, 0.0, way.z).unit())

    @Test fun aWalkRoundTheRock() {
        val w = SceneryWalk(rock, 2.0)
        assertTrue(w.ringM == 5.0 && w.nearestM == 2.4)
        val close = facing(Vec3(0.0, 1.5, 1.5), Vec3(0.0, 0.0, 1.0))
        assertEquals(Hint.Kind.BACK, w.hint(close, 90).kind)
        assertTrue(w.wanted(close, 1.0, 0.0), "near the rock too: what's seen from there may be seen from nowhere else")
        val out = facing(Vec3(0.0, 1.5, 5.0), Vec3(0.0, 0.0, 1.0))
        assertTrue(w.outward(out) > 0.99 && w.wanted(out, 1.0, 0.5))
        w.add(out, 1.0)
        val s = w.sectorOf(out.centre)
        assertTrue(w.outDone[s] && !w.inDone[s] && w.done == 1 && w.lap == 1)
        assertTrue(!w.wanted(out, 1.3, 0.0), "not again without moving or turning")
        // moved a step but turning: held back a moment, then taken once the bar has risen past its smear
        val step = facing(Vec3(0.35, 1.5, 5.0), Vec3(0.0, 0.0, 1.0))
        assertTrue(!w.wanted(step, 1.5, 5.0, Steadiness.RELAXED) && w.holding == "steady", "too smeared at first")
        assertTrue("steadier" in w.hint(step, 90).text)
        assertTrue(w.wanted(step, 2.2, 5.0, Steadiness.RELAXED), "the bar rises while it's due")
        assertTrue(!w.wanted(facing(Vec3(0.7, 1.5, 5.0), Vec3(0.0, 0.0, 1.0)), 2.3, 9.0), "not past the loosest, till it's overdue")
        assertTrue(w.wanted(step, 3.0, 40.0), "overdue: taken however smeared")
        assertTrue(w.barPx(0.0, Steadiness.STRICT) == SceneryWalk.FIRST_PX && w.barPx(5.0, Steadiness.STRICT) == SceneryWalk.LOOSEST_PX)
        // the first lap faces away: facing the rock in it, it asks to turn round
        val back = facing(Vec3(0.0, 1.5, 5.0), Vec3(0.0, 0.0, -1.0))
        assertTrue(w.outward(back) < -0.99 && "face away" in w.hint(back, 90).text)
        // then round to the next sector, by an arrow across the screen, with how many frames are in
        val next = w.hint(out, 90)
        assertTrue(next.kind == Hint.Kind.GO && "Lap 1 of 2" in next.text && "1 frame" in next.text && kotlin.math.hypot(next.turnX, next.turnY) > 0.9, next.toString())
        // too far out: back nearer (frames still taken there)
        val far = facing(Vec3(0.0, 1.5, 12.0), Vec3(0.0, 0.0, 1.0))
        assertTrue("nearer" in w.hint(far, 90).text && w.wanted(far, 9.0, 0.0))
        // once every sector has a frame facing away, the second lap faces the rock
        for (k in 0 until SceneryWalk.SECTORS) w.outDone[k] = true
        assertTrue(w.lap == 2 && "face the rock" in w.hint(out, 90).text)
        assertTrue("Lap 2 of 2" in w.hint(back, 90).text)
    }

    /** The times frames are taken at over `seconds` at 30 a second, the phone going as `at` says, smeared `blurPx`. */
    private fun taken(w: SceneryWalk, seconds: Double, blurPx: Double, at: (Double) -> CameraPose): List<Double> {
        val times = ArrayList<Double>()
        for (k in 0..(seconds * 30).toInt()) {
            val t = 100 + k / 30.0; val pose = at(t - 100)
            if (w.wanted(pose, t, blurPx)) { w.add(pose, t, blurPx); times.add(t - 100) }
        }
        return times
    }
    private fun heading(from: Vec3, deg: Double) = facing(from, Vec3(kotlin.math.sin(deg * kotlin.math.PI / 180), 0.0, kotlin.math.cos(deg * kotlin.math.PI / 180)))

    @Test fun framesKeepComing() {
        val away = Vec3(0.0, 1.5, 5.0); val north = Vec3(0.0, 0.0, 1.0)
        fun gaps(times: List<Double>) = times.zipWithNext { a, b -> b - a }
        // turning at 40 degrees a second, smeared 15 px throughout: none came at all but the first when that was a limit
        val pan = taken(SceneryWalk(rock, 2.0), 9.0, 15.0) { heading(away, 40 * it) }
        assertTrue(pan.size >= 16 && gaps(pan).max() * 40 < 22, "never a gap in what's seen: $pan")
        // walking, smeared as much
        val walk = taken(SceneryWalk(rock, 2.0), 10.0, 15.0) { facing(Vec3(it, 1.5, 5.0), north) }
        assertTrue(walk.size >= 9 && gaps(walk).max() < 1.1, "$walk")
        // right over the middle, and far off
        assertTrue(taken(SceneryWalk(rock, 2.0), 3.0, 1.0) { facing(Vec3(0.5 * it, 1.5, 0.0), north) }.size >= 5)
        assertTrue(taken(SceneryWalk(rock, 2.0), 3.0, 1.0) { facing(Vec3(0.5 * it, 1.5, 60.0), north) }.size >= 5)
        // hardly moving: every couple of seconds; not at all, only the first
        val slow = taken(SceneryWalk(rock, 2.0), 20.0, 1.0) { facing(Vec3(0.02 * it, 1.5, 5.0), north) }
        assertTrue(slow.size in 8..11, "$slow")
        assertEquals(1, taken(SceneryWalk(rock, 2.0), 20.0, 1.0) { facing(away, north) }.size)
        // steady, the pace is as it was: a step apart
        assertTrue(gaps(taken(SceneryWalk(rock, 2.0), 10.0, 1.0) { facing(Vec3(it, 1.5, 5.0), north) }).all { it > 0.29 })
        // smeared, it says so; and past the most it takes by itself (far more than a walk has), more only by hand
        val w = SceneryWalk(rock, 2.0)
        w.add(facing(away, north), 1.0, blurPx = 20.0)
        assertTrue("steadier" in w.hint(facing(away, north), 90).text)
        for (k in 1 until SceneryWalk.MOST) w.add(facing(away, north), 1.0 + k)
        val on = facing(Vec3(3.0, 1.5, 5.0), north)
        assertTrue(w.full && !w.wanted(on, 5000.0, 0.0) && "Take still adds one" in w.hint(on, 90).text)
        w.askNow(5000.0)
        assertTrue(w.wanted(on, 5000.1, 0.0) && w.why == "hand")
        w.add(on, 5000.1, hand = true)
        assertTrue(!w.asked && w.frames == SceneryWalk.MOST + 1 && !w.wanted(on, 5001.0, 0.0))
    }

    @Test fun aFrameByHand() {
        // on both walks alike: the scenery alone's and a rock's, whose Take is for photos of it until the walk starts
        for (splat in listOf(true, false)) {
            val flow = CaptureFlow(CaptureSession(null, null, "f8", "test", "a phone", 0.0), splat = splat)
            flow.skipLevel()
            val at = TestWorld.look(Vec3(0.0, 1.5, 4.0), rock)
            flow.frame(at, true, 0.0, 0.004, 1.0, 90)
            flow.tap(at.centre, at.forward) { rock }
            if (!splat) assertNull(flow.startScenery())
            assertEquals(Phase.SCENERY, flow.phase)
            val here = facing(Vec3(0.0, 1.5, 6.0), Vec3(0.0, 0.0, 1.0))
            assertEquals("walk", flow.frame(here, true, 0.0, 0.004, 2.0, 90).grab)
            assertTrue(!flow.scenery("walk", here, 2.0, "a", 90, null, 0.0, 0.004).hand)
            assertNull(flow.frame(here, true, 0.0, 0.004, 3.0, 90).grab, "nothing new to see")
            // asked for: at once if the phone's still, or once it's had a moment to be
            flow.shutter()
            val still = flow.frame(here, true, 0.0, 0.004, 3.1, 90)
            assertTrue(still.grab == "walk" && !still.shoot && still.ui.flash)
            assertTrue(flow.scenery("walk", here, 3.1, "a", 90, null, 0.0, 0.004).hand)
            assertTrue(!flow.frame(here, true, 0.0, 0.004, 4.0, 90).ui.waiting)
            flow.shutter()
            val held = flow.frame(here, true, 2.0, 0.02, 4.1, 90)
            assertTrue(held.grab == null && held.ui.waiting)
            assertEquals("walk", flow.frame(here, true, 2.0, 0.02, 4.7, 90).grab, "however smeared, by then")
            flow.scenery("walk", here, 4.7, "a", 90, null, 2.0, 0.02)
            // with the tracking lost it can't be placed: let go of, and said
            flow.shutter()
            val lost = flow.frame(here, false, 0.0, 0.004, 5.0, 90).ui
            assertTrue("Not taken" in lost.note && !lost.waiting)
            assertNull(flow.frame(here, true, 0.0, 0.004, 5.3, 90).grab)
            val record = flow.session.record(9.0)
            assertTrue(record.scenery.map { it.hand } == listOf(false, true, true) && record.shots.isEmpty() && "\"hand\":true" in record.json())
            assertTrue("\"why\":\"hand\"" in flow.logText())
            // a while with none is noted, with why
            flow.frame(here, true, 0.0, 0.004, 12.0, 90)
            assertTrue("\"e\":\"scenery_gap\"" in flow.logText())
        }
    }

    @Test fun aWalkResized() {
        val w = SceneryWalk(rock, 2.0, "the middle")
        w.add(facing(Vec3(0.0, 1.5, 5.0), Vec3(0.0, 0.0, 1.0)), 1.0)
        w.resize(4.0)
        assertTrue(w.ringM == 10.0 && w.nearestM == 4.8 && w.done == 1, "further out, the sector done still done")
        assertTrue("further from the middle" in w.hint(facing(Vec3(0.0, 1.5, 4.0), Vec3(0.0, 0.0, 1.0)), 90).text)
        w.resize(100.0)
        assertTrue(w.ringM == SceneryWalk.RING_MOST_M && SceneryWalk.ringFor(0.1) == SceneryWalk.RING_LEAST_M)
    }

    @Test fun theSceneryAlone() {
        // the owner's Splat only: the turn's panorama and the walk round, whatever the settings say of them, and no photos
        val flow = CaptureFlow(CaptureSession(null, null, "f7", "test", "a phone", 0.0), panorama = false, sceneryOn = false, splat = true)
        assertTrue(flow.splat && !flow.lapped && flow.session.mode == "splat")
        assertEquals("pano", flow.frame(facing(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 0.0, 90, Vec3(0.0, 9.81, 0.0)).grab)
        flow.scenery("pano", facing(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 1.0)), 0.0, "a", 90, null, 0.0, 0.004)
        flow.skipLevel()
        assertEquals(Phase.CENTRE, flow.phase)
        val at = TestWorld.look(Vec3(0.0, 1.5, 4.0), rock)
        val asked = flow.frame(at, true, 0.0, 0.004, 1.0, 90).ui
        assertTrue("middle of what you'll walk round" in asked.text && "keeps 5 m" in asked.text && asked.splat && asked.ringM == 5.0, asked.text)
        // further out, before the tap and while walking; the tap starts the walk at once
        assertTrue(flow.resizeWalk(true))
        flow.tap(at.centre, at.forward) { rock }
        assertEquals(Phase.SCENERY, flow.phase)
        val out = flow.frame(facing(Vec3(0.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 2.0, 90)
        assertTrue(out.grab == "walk" && !out.shoot && kotlin.math.abs(out.ui.ringM - 7.0) < 1e-9 && "rock" !in out.ui.text, "${out.ui}")
        flow.scenery("walk", facing(Vec3(0.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), 2.0, "a", 90, null, 0.0, 0.004)
        assertTrue(flow.resizeWalk(false))
        repeat(10) { flow.resizeWalk(false) }
        assertTrue(!flow.resizeWalk(false), "no nearer than the least ring")
        // never back to photos of a rock; a blink of the tracking starts no new spell, as nothing would tie it, but the frames
        // after it say so, and how far the phone seemed to jump in it is kept
        flow.endScenery()
        assertEquals(Phase.SCENERY, flow.phase)
        flow.frame(facing(Vec3(0.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), false, 0.0, 0.004, 3.0, 90)
        flow.frame(facing(Vec3(1.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 3.2, 90)
        val after = flow.scenery("walk", facing(Vec3(1.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), 3.3, "a", 90, null, 0.0, 0.004)
        assertTrue(after.ar.s == "a" && after.blink == SceneryBlink(1, 0.1), "${after.blink}")
        val record = flow.session.record(9.0)
        assertTrue(record.mode == "splat" && record.shots.isEmpty() && record.scenery.size == 3 && "\"mode\":\"splat\"" in record.json())
        assertTrue(record.scenery.take(2).all { it.blink == null } && "\"blink\":{\"n\":1,\"after_s\":0.1}" in record.json(), "before it, none")
        val blink = record.blinks.single()
        assertTrue(blink.t == 3.2 && blink.s == "a" && kotlin.math.abs(blink.lostS - 0.2) < 1e-9 && kotlin.math.abs(blink.movedM!! - 1.0) < 1e-9 && blink.turnedDeg == 0.0, "$blink")
        val said = record.splat!!
        assertTrue(said.centre == rock.toList() && kotlin.math.abs(said.rockM - 1.6) < 1e-9 && kotlin.math.abs(said.ringM - SceneryWalk.RING_LEAST_M) < 1e-9 && said.s == "a", "$said")
        val now = flow.frame(facing(Vec3(1.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 4.0, 90).ui
        assertTrue(now.unplaced == 0 && now.settling == 1 && "1 frame was taken within 2 s of the phone's tracking blinking" in now.unplacedSaid(), now.unplacedSaid())
        // a real loss: its world may have moved, so the middle is tapped again, and frames after it are another spell's
        flow.frame(facing(Vec3(1.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), false, 0.0, 0.004, 5.0, 90)
        val back = flow.frame(facing(Vec3(1.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 7.0, 90)
        assertTrue(flow.phase == Phase.CENTRE && "tap the middle again" in back.ui.note, back.ui.note)
        flow.tap(at.centre, at.forward) { rock }
        val later = flow.scenery("walk", facing(Vec3(0.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), 7.5, "a", 90, null, 0.0, 0.004)
        assertTrue(later.ar.s == "a.2" && flow.session.record(9.0).splat?.s == "a.2")
        val left = flow.frame(facing(Vec3(0.0, 1.5, 8.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 8.0, 90).ui
        assertTrue(left.unplaced == 1 && left.settling == 1 && "only the stretch with the most frames" in left.unplacedSaid() && "left out of the fit" in left.unplacedSaid(), left.unplacedSaid())
        assertNull(later.blink, "the blink was another spell's")
    }

    @Test fun aPanoramaFromTheTurn() {
        val p = PanoTurn()
        val north = facing(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 1.0))
        assertTrue(p.wanted(north, true) && !p.wanted(north, false))
        p.add(north)
        assertTrue(!p.wanted(north, true) && p.count == 1)
        assertTrue(p.wanted(facing(Vec3(0.0, 1.5, 0.0), Vec3(1.0, 0.0, 1.0)), true), "a step round")
        assertNull(p.bucketOf(TestWorld.look(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 0.3))), "looking down at the ground")
    }

    @Test fun noSceneryWhenTurnedOff() {
        // as for a gym climb, unless Settings has them: no panorama frames during the turn, and no walk round
        val flow = CaptureFlow(CaptureSession(null, null, "f6", "test", "a phone", 0.0), panorama = false, sceneryOn = false)
        assertNull(flow.frame(facing(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 0.0, 90, Vec3(0.0, 9.81, 0.0)).grab)
        flow.skipLevel()
        val at = TestWorld.look(Vec3(0.0, 1.5, 4.0), rock)
        flow.frame(at, true, 0.0, 0.004, 1.0, 90)
        flow.tap(at.centre, at.forward) { rock }
        assertEquals(Phase.CAPTURE, flow.phase)
        assertTrue(flow.startScenery() != null && flow.phase == Phase.CAPTURE)
    }

    @Test fun aFlowTakesFramesForTheScenery() {
        val flow = CaptureFlow(CaptureSession(null, null, "f5", "test", "a phone", 0.0))
        // during the turn on the spot: a frame for the panorama, asked for once for each step of the turn
        val first = flow.frame(facing(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 0.0, 90, Vec3(0.0, 9.81, 0.0))
        assertEquals("pano", first.grab)
        assertNull(flow.frame(facing(Vec3(0.0, 1.5, 0.0), Vec3(1.0, 0.0, 1.0)), true, 0.0, 0.004, 0.1, 90).grab, "not while one's being taken")
        val pano = flow.scenery("pano", facing(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 1.0)), 0.0, "a", 90, null, 0.0, 0.004)
        assertEquals("pano_f5_01.jpg", pano.name)
        assertNull(flow.frame(facing(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 0.2, 90).grab, "the same step of the turn")
        assertEquals("pano", flow.frame(facing(Vec3(0.0, 1.5, 0.0), Vec3(1.0, 0.0, 1.0)), true, 0.0, 0.004, 0.3, 90).grab)
        assertNull(flow.frame(facing(Vec3(0.0, 1.5, 0.0), Vec3(-1.0, 0.0, 1.0)), true, 2.0, 0.01, 0.4, 90).grab, "turning too fast to be sharp")
        flow.noGrab()
        flow.skipLevel()
        // a rock with no mesh: its middle tapped, then the walk round it
        val at = TestWorld.look(Vec3(0.0, 1.5, 4.0), rock)
        flow.frame(at, true, 0.0, 0.004, 1.0, 90)
        flow.tap(at.centre, at.forward) { rock }
        assertEquals(Phase.CAPTURE, flow.phase)
        assertNull(flow.startScenery())
        assertEquals(Phase.SCENERY, flow.phase)
        val out = flow.frame(facing(Vec3(0.0, 1.5, 6.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 2.0, 90)
        assertTrue(out.grab == "walk" && !out.shoot && out.ui.total == 2 * SceneryWalk.SECTORS, "${out.ui}")
        val shot = flow.scenery("walk", facing(Vec3(0.0, 1.5, 6.0), Vec3(0.0, 0.0, 1.0)), 2.0, "a", 90, ImageStats(1.0, 5.0, 0.0, 0.0, 100.0), 0.0, 0.004)
        assertEquals("scn_f5_001.jpg", shot.name)
        assertEquals(2, flow.frame(facing(Vec3(0.0, 1.5, 6.0), Vec3(0.0, 0.0, 1.0)), true, 0.0, 0.004, 2.5, 90).ui.scenery, "the panorama's and the walk's")
        flow.endScenery()
        assertEquals(Phase.CAPTURE, flow.phase)
        // kept in the record, apart from the photos, each with where the tracking had it
        val record = flow.session.record(9.0)
        assertTrue(record.v == 14 && record.scenery.map { it.name } == listOf("pano_f5_01.jpg", "scn_f5_001.jpg") && record.shots.isEmpty())
        assertTrue(record.scenery.all { it.downSrc == "ar" && it.down != null }, "with no turn, the tracking's own down")
        assertTrue(record.scenery[1].ar.p == listOf(0.0, 1.5, 6.0) && record.scenery[1].kind == "walk" && record.scenery[1].sharp == 1.0 && "\"scenery\":[" in record.json())
        assertTrue(listOf("scenery_start", "scenery", "scenery_end").all { "\"e\":\"$it\"" in flow.logText() })
    }
}
