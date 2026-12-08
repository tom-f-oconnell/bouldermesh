package sh.boulderme.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import sh.boulderme.core.TestWorld.near

/** A capture as its screen goes through it: the small model tapped, then the rock, the fit checked, and photos. */
class FlowTest {
    private val truth = Similarity(1.25, Quat.yaw(0.6), Vec3(3.0, 0.2, -4.0))
    private val sharp = ImageStats(1.0, 8.0, 0.0, 0.0, 120.0)
    private fun shot(pose: CameraPose, t: Double, stats: ImageStats = sharp) =
        ShotIn(pose, SensorSample(Vec3(0.0, 9.81, 0.0), Vec3.ZERO, t = t), stats, 0.004, 80.0, 1.3, true, "a", t, 1.7e9 + t)

    @Test fun theSmallModelTurnsZoomsAndMoves() {
        val flow = CaptureFlow(CaptureSession(TestWorld.plan(), TestWorld.guide(), "f1", "test", "a phone", 0.0))
        flow.skipLevel()
        val eye = truth.apply(Vec3(0.0, 1.5, 4.0))
        val pose = TestWorld.look(eye, truth.apply(Vec3(0.0, 1.5, 0.0)))
        assertFalse(flow.modelShown, "not until a frame has put it in front")
        val ghost = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.1, 90).guide)
        assertTrue(flow.modelShown)
        val spot = Vec3(-1.0, 0.5, 0.0)
        // a pinch on a spot of it: that spot stays put as it grows, and only so far
        flow.zoomGhost(3.0, eye, (ghost.apply(spot) - eye).unit())
        var g = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.2, 90).guide)
        assertTrue(near(g.scale, ghost.scale * 3, 1e-9) && near(g.apply(spot), ghost.apply(spot), 0.02), "zoomed about the pinch: $g")
        repeat(10) { flow.zoomGhost(3.0, eye, pose.forward) }
        g = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.3, 90).guide)
        assertTrue(near(g.scale, ghost.scale * CaptureFlow.ZOOM_MOST, 1e-9), "no bigger than ZOOM_MOST")
        // two fingers moved together: what was under them goes with them, at its middle's depth
        flow.bringGhost()
        val before = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.35, 90).guide)
        val middle = before.apply(Vec3(0.0, 1.5, 0.0))
        val side = pose.rot.rotate(Vec3(1.0, 0.0, 0.0))
        flow.panGhost(eye, (middle - eye).unit(), (middle + side * 0.2 - eye).unit())
        g = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.4, 90).guide)
        assertTrue(near(g.apply(Vec3(0.0, 1.5, 0.0)), middle + side * 0.2, 1e-6) && g.scale == before.scale, "moved 20 cm sideways")
        // a finger dragged turns it about its middle, which stays put; a spot tapped on it then is where it's drawn now
        flow.orbitGhost(90.0, 20.0)
        val turned = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.5, 90).guide)
        assertTrue(near(turned.apply(Vec3(0.0, 1.5, 0.0)), g.apply(Vec3(0.0, 1.5, 0.0)), 0.05) && !near(turned.apply(spot), g.apply(spot), 0.05))
        flow.tap(eye, (turned.apply(Vec3(0.0, 1.5, 0.0)) - eye).unit()) { error("a tap on the model asks nothing of the world") }
        assertEquals(Phase.ROCK, flow.phase)
        flow.orbitGhost(30.0, 0.0)
        val out = flow.frame(pose, true, 0.0, 0.004, 0.6, 90)
        val aligns = out.markers.filter { it.kind == CaptureFlow.ALIGN }
        assertTrue(aligns.size == 1 && near(aligns[0].world, out.guide!!.apply(Vec3(0.0, 1.5, 0.0)), 0.1), "its mark goes round with it")
        flow.bringGhost()
        assertTrue(near(assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.7, 90).guide).scale, ghost.scale, 1e-9), "Bring it here: as first put")
        flow.orbitGhost(180.0, 0.0)
        assertTrue(flow.frame(pose, true, 0.0, 0.004, 0.8, 90).markers.none { it.kind == CaptureFlow.MODEL_HOLD }, "holds on its far side aren't drawn through it")
    }

    /**
     * The owner's view of lining up: the last view's features are handed on to draw, the frame's own along the rays they
     * were seen on and the mesh's points with the mesh, and counted, until photos start.
     */
    @Test fun theOwnerSeesTheFeaturesItLinesUpBy() {
        val eye = truth.apply(Vec3(0.0, 1.5, 4.0))
        val pose = TestWorld.look(eye, truth.apply(Vec3(0.0, 1.5, 0.0)))
        fun flow(see: Boolean) = CaptureFlow(CaptureSession(TestWorld.plan(), TestWorld.guide(), "f1", "test", "a phone", 0.0)).apply {
            canLocate = true; seeLocate = see; skipLevel()
            val rnd = kotlin.random.Random(5)      // what the tracking has found of the wall
            repeat(60) { truth.apply(Vec3(rnd.nextDouble(-1.0, 1.0), rnd.nextDouble(0.5, 2.5), 0.0)).let { addPoint(it.x, it.y, it.z) } }
        }
        /** A view grabbed and answered about: two matches that agree (a, b, where they are), one that doesn't, a feature matched to nothing. */
        val a = Vec3(-1.0, 0.5, 0.0); val b = Vec3(1.2, 2.0, 0.0); val wrong = Vec3(0.3, 2.9, 0.0)
        fun seen(f: LocateFrame): LocateSeen {
            val pa = f.world.project(truth.apply(a))!!; val pb = f.world.project(truth.apply(b))!!
            return LocateSeen(f.id, "phone", f.world.lens, 900, 3, 2, floatArrayOf(10f, 20f),
                floatArrayOf(pa.u.toFloat(), pa.v.toFloat(), a.x.toFloat(), a.y.toFloat(), a.z.toFloat(), pb.u.toFloat(), pb.v.toFloat(), b.x.toFloat(), b.y.toFloat(), b.z.toFloat(),
                    200f, 150f, wrong.x.toFloat(), wrong.y.toFloat(), wrong.z.toFloat()),
                booleanArrayOf(true, true, false), false, floatArrayOf(1.5f, 2.5f, 0f))
        }
        fun at(xyz: FloatArray, i: Int) = Vec3(xyz[3 * i].toDouble(), xyz[3 * i + 1].toDouble(), xyz[3 * i + 2].toDouble())

        val plain = flow(false)
        assertEquals("locate", plain.frame(pose, true, 0.0, 0.004, 0.1, 90).grab)
        plain.locateSeen(seen(plain.locateFrame(ByteArray(400 * 300), 400, 300, pose)))
        plain.frame(pose, true, 0.0, 0.004, 0.2, 90).let { assertTrue(it.seen == null && it.ui.locate == null, "nobody else's phone draws or counts any of it") }

        val flow = flow(true)
        var out = flow.frame(pose, true, 0.0, 0.004, 0.1, 90)
        assertTrue(out.grab == "locate" && out.seen == null && out.ui.locate == LocateUi(), "nothing answered about yet: ${out.ui.locate}")
        val f = flow.locateFrame(ByteArray(400 * 300), 400, 300, pose)
        flow.locateSeen(seen(f))
        flow.located(emptyList(), "phone")
        out = flow.frame(pose, true, 0.0, 0.004, 0.2, 90)
        val ui = assertNotNull(out.ui.locate)
        assertEquals(LocateUi(1, "phone", 900, 3, 2, false, 1, 0, false, ui.why), ui)
        assertTrue("25 matches" in ui.why && "2 agreeing on one place (25 needed)" in ui.viewText() && ui.allText().startsWith("0 of 1 view placed: "), "${ui.viewText()} / ${ui.allText()}")
        val small = assertNotNull(out.seen)
        // the least telling first, so that the rest are drawn over them
        assertEquals(listOf(CaptureFlow.SEEN_REST, CaptureFlow.SEEN_MATCHED, CaptureFlow.SEEN_AGREE, CaptureFlow.SEEN_AGREE), small.liveKind.map { it.toInt() })
        assertEquals(small.liveKind.toList(), small.modelKind.toList())
        // the frame's features: on the wall, as far off as the tracking's points there; the mesh's: as the pack has them
        assertTrue(near(at(small.live, 2), truth.apply(a), 0.02) && near(at(small.live, 3), truth.apply(b), 0.02), "${at(small.live, 2)} for ${truth.apply(a)}")
        assertTrue(near(at(small.model, 0), Vec3(1.5, 2.5, 0.0), 1e-6) && near(at(small.model, 1), wrong, 1e-6) && near(at(small.model, 2), a, 1e-6))
        assertTrue(out.guide != null && out.solid, "drawn on the small model")
        assertTrue(flow.frame(pose, true, 0.0, 0.004, 0.3, 90).seen === small, "made once for each view")
        // a line from each matched feature to its point on the small model, only while the model is near the features
        // in the picture (here it's a metre in front of the phone, a good way off them), or whatever, if set to
        assertEquals(3, small.pairs)
        flow.seenLinesWithin = 0.05
        assertNull(flow.frame(pose, true, 0.0, 0.004, 0.31, 90).lines, "the small model is nowhere near the rock in the picture")
        flow.seenLinesWithin = 99.0
        out = flow.frame(pose, true, 0.0, 0.004, 0.32, 90)
        val joined = assertNotNull(out.lines)
        assertEquals(listOf(CaptureFlow.SEEN_MATCHED, CaptureFlow.SEEN_AGREE, CaptureFlow.SEEN_AGREE), joined.kind.map { it.toInt() })
        assertTrue(near(at(joined.ends, 2), at(small.live, 2), 1e-6) && near(at(joined.ends, 3), out.guide!!.apply(a), 1e-4), "from the feature to its point as the model has it")
        flow.seenLinesWithin = 0.0
        assertNull(flow.frame(pose, true, 0.0, 0.004, 0.33, 90).lines, "never, if set so")
        flow.seenLinesWithin = 0.05

        // lined up by that view: over the rock, each feature is drawn as far off as its point of the mesh, so the two
        // meet where the fit is right; the mesh's points matched to nothing are left out
        flow.located(listOf(Located(f.id, f.world.into(truth), 120, 1.0, "phone")), "phone")
        assertEquals(Phase.CONFIRM, flow.phase)
        out = flow.frame(pose, true, 0.0, 0.004, 0.4, 90)
        val over = assertNotNull(out.seen)
        val fit = assertNotNull(out.guide)
        assertTrue(over.version != small.version && over.modelKind.none { it.toInt() == CaptureFlow.SEEN_REST } && over.modelKind.size == 3)
        assertTrue(near(at(over.live, 2), fit.apply(at(over.model, 1)), 1e-3) && near(at(over.live, 3), fit.apply(at(over.model, 2)), 1e-3), "a feature on its point")
        assertTrue(!near(at(over.live, 1), fit.apply(at(over.model, 0)), 0.3), "but for the match that's wrong")
        assertTrue(out.ui.locate!!.let { it.linedUp && it.placedViews == 1 && it.allText() == "1 of 1 view placed: lined up" }, out.ui.locate!!.allText())
        // and the lines are drawn, as the mesh is on its features: nothing long but the wrong match's
        val stubs = assertNotNull(out.lines)
        assertTrue(near(at(stubs.ends, 2), at(stubs.ends, 3), 1e-3) && near(at(stubs.ends, 4), at(stubs.ends, 5), 1e-3) && !near(at(stubs.ends, 0), at(stubs.ends, 1), 0.3))

        // Start again: views from before are forgotten, and answers about them come to nothing
        flow.restartAlign()
        flow.locateSeen(seen(f))
        out = flow.frame(pose, true, 0.0, 0.004, 5.0, 90)
        assertTrue(out.seen == null && out.ui.locate == LocateUi(), "${out.ui.locate}")
        flow.locateSeen(seen(flow.locateFrame(ByteArray(400 * 300), 400, 300, pose)))
        assertNotNull(flow.frame(pose, true, 0.0, 0.004, 5.1, 90).seen)
        // and none of it once photos start
        flow.located(listOf(Located(f.id + 1, f.world.into(truth), 120, 1.0, "phone")), "phone")
        flow.confirmFit()
        assertEquals(Phase.CAPTURE, flow.phase)
        flow.frame(pose, true, 0.0, 0.004, 5.2, 90).let { assertTrue(it.seen == null && it.ui.locate == null) }
    }

    @Test fun hintsOffLeaveOutWhereToGo() {
        fun capturing(hints: Boolean): CaptureFlow {
            val flow = CaptureFlow(CaptureSession(TestWorld.plan(), TestWorld.guide(), "f1", "test", "a phone", 0.0)).apply { showHints = hints }
            flow.skipLevel()
            val eye = truth.apply(Vec3(0.0, 1.5, 4.0))
            val pose = TestWorld.look(eye, truth.apply(Vec3(0.0, 1.5, 0.0)))
            val ghost = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.1, 90).guide)
            for (spot in listOf(Vec3(-1.0, 0.5, 0.0), Vec3(1.2, 2.0, 0.0))) { flow.tap(eye, (ghost.apply(spot) - eye).unit()) { null }; flow.tap(eye, pose.forward) { truth.apply(spot) } }
            flow.confirmFit()
            assertEquals(Phase.CAPTURE, flow.phase)
            return flow
        }
        // looking away from the wall: told to turn, with the arrow; or, with hints off, neither
        val eye = truth.apply(Vec3(0.0, 1.5, 4.0))
        val away = TestWorld.look(eye, truth.apply(Vec3(0.0, 1.5, 9.0)))
        val on = capturing(true).frame(away, true, 0.0, 0.004, 1.0, 90).ui
        assertTrue(kotlin.math.hypot(on.turnX, on.turnY) > 0.3 && on.text != CaptureFlow.QUIET_AUTO, on.text)
        val off = capturing(false).frame(away, true, 0.0, 0.004, 1.0, 90).ui
        assertTrue(off.turnX == 0.0 && off.turnY == 0.0 && off.text == CaptureFlow.QUIET_AUTO, off.text)
    }

    @Test fun fromTheSmallModelToPhotos() {
        val flow = CaptureFlow(CaptureSession(TestWorld.plan(), TestWorld.guide(), "f1", "test", "a phone", 0.0))
        var clock = 0.0
        flow.trace = Trace { clock++ }      // the owner's: a second each line
        assertEquals(Phase.LEVEL, flow.phase)
        flow.skipLevel()
        assertEquals(Phase.GHOST, flow.phase)
        // standing 5 m back from the wall, looking at it
        val eye = truth.apply(Vec3(0.0, 1.5, 4.0))
        val pose = TestWorld.look(eye, truth.apply(Vec3(0.0, 1.5, 0.0)))
        assertNull(flow.frame(pose, false, 0.0, 0.004, 0.0, 90).guide, "not tracking yet: nothing is drawn")
        var out = flow.frame(pose, true, 0.0, 0.004, 0.1, 90)
        val ghost = assertNotNull(out.guide)
        assertTrue(out.solid && near(ghost.scale * 4.0, CaptureFlow.GHOST_ACROSS_M, 1e-9) && out.levels != null, "a small model, coloured")
        val middle = ghost.apply(Vec3(0.0, 1.5, 0.0))
        assertTrue(middle.distance(eye) in 1.0..1.3 && ((middle - eye).unit() dot pose.forward) > 0.95, "a metre in front")
        assertTrue(flow.frame(pose, true, 0.0, 0.004, 0.2, 90).guide == ghost, "and it stays where it was put")

        fun tapModel(mesh: Vec3) = flow.tap(eye, (ghost.apply(mesh) - eye).unit()) { error("a tap on the model asks nothing of the world") }
        flow.tap(eye, Vec3.UP) { null }
        assertTrue(flow.phase == Phase.GHOST && "missed" in flow.frame(pose, true, 0.0, 0.004, 0.3, 90).ui.note)
        val a = Vec3(-1.0, 0.5, 0.0); val b = Vec3(1.2, 2.0, 0.0)
        tapModel(a)
        assertEquals(Phase.ROCK, flow.phase)
        flow.tap(eye, pose.forward) { null }
        assertTrue(flow.phase == Phase.ROCK && "made out" in flow.frame(pose, true, 0.0, 0.004, 0.4, 90).ui.note, "nothing found there: asked again")
        flow.tap(eye, pose.forward) { truth.apply(a) }
        out = flow.frame(pose, true, 0.0, 0.004, 0.5, 90)
        assertTrue(flow.phase == Phase.GHOST && out.ui.pairs == 1 && "2 of 2" in out.ui.text && out.markers.count { it.kind == CaptureFlow.ALIGN } == 2, out.ui.text)
        val onModel = out.markers.filter { it.kind == CaptureFlow.MODEL_HOLD }
        assertTrue(onModel.map { it.role }.toSet() == setOf("start", "finish") && near(onModel.first { it.role == "start" }.world, out.guide!!.apply(Vec3(-0.5, 1.0, 0.0)), 1e-9),
            "the beta's holds on the small model, in their roles: $onModel")
        tapModel(b)
        flow.tap(eye, pose.forward) { truth.apply(b) }
        assertEquals(Phase.CONFIRM, flow.phase)
        val fit = assertNotNull(flow.session.fit)
        assertTrue(near(fit.apply(Vec3(0.5, 1.0, 0.0)), truth.apply(Vec3(0.5, 1.0, 0.0)), 1e-4) && near(fit.scale, 1.25, 1e-4), "the mesh is on the rock: $fit")
        out = flow.frame(pose, true, 0.0, 0.004, 0.6, 90)
        assertTrue(!out.solid && out.guide == fit && out.levels != null && !out.shoot, "shown over the rock to check; no photos yet")

        // the points the phone tracks on the wall tighten it, every few seconds
        assertNull(flow.refineDue(5.0), "nothing tracked yet")
        val rnd = kotlin.random.Random(3)
        repeat(900) { truth.apply(Vec3(rnd.nextDouble(-2.0, 2.0), rnd.nextDouble(0.0, 3.0), rnd.nextDouble(-0.01, 0.01))).let { flow.addPoint(it.x, it.y, it.z) } }
        val work = assertNotNull(flow.refineDue(5.0))
        assertTrue(work.points.size > 300 && flow.refineDue(6.0) == null && flow.refineDue(60.0) == null, "${work.points.size} points; and not again until that's back")
        flow.tightened(work, flow.tighter(work))
        assertTrue("Fitted to" in flow.frame(pose, true, 0.0, 0.004, 6.5, 90).ui.note && near(flow.session.fit!!.scale, 1.25, 0.02))
        // work handed out before the fit was set afresh comes back to nothing
        val stale = assertNotNull(flow.refineDue(60.0))
        val found = assertNotNull(flow.tighter(stale))
        flow.addSpot()
        assertEquals(Phase.GHOST, flow.phase)
        flow.restartAlign()
        assertTrue(flow.session.fit == null && flow.frame(pose, true, 0.0, 0.004, 7.0, 90).ui.pairs == 0)
        val again = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 7.1, 90).guide)
        for (spot in listOf(a, b)) { flow.tap(eye, (again.apply(spot) - eye).unit()) { null }; flow.tap(eye, pose.forward) { truth.apply(spot) } }
        val afresh = assertNotNull(flow.session.fit)
        flow.tightened(stale, found)
        assertTrue(flow.session.fit == afresh, "the fit tapped since stays as it is")
        flow.confirmFit()
        assertEquals(Phase.CAPTURE, flow.phase)

        // close to a hold and still: it asks for a photo, and for no other until that one is back
        val hold = truth.apply(Vec3(-0.5, 1.0, 0.0))
        val close = TestWorld.look(hold + truth.dir(Vec3(0.0, 0.0, 1.0)) * 1.3, hold)
        var t = 20.0
        out = flow.frame(close, true, 0.0, 0.004, t, 90)
        while (!out.shoot && t < 30.0) { t += 0.2; out = flow.frame(close, true, 0.0, 0.004, t, 90) }
        assertTrue(out.shoot && out.ui.total == 15 && out.ui.holds == 2 && out.ui.guided && out.ui.wide && out.ui.reach == "whole rock", "${out.ui}")
        assertFalse(flow.frame(close, true, 0.0, 0.004, t + 0.1, 90).shoot, "one at a time")
        flow.shutter()
        assertFalse(flow.frame(close, true, 0.0, 0.004, t + 0.2, 90).shoot, "even by the button")
        assertTrue(flow.shot(shot(close, t + 0.3)).kept)
        out = flow.frame(close, true, 0.0, 0.004, t + 0.4, 90)
        assertTrue(out.shoot && out.ui.kept == 1 && out.levels != null, "the button's photo, now the first is back; and the mesh coloured afresh")
        assertTrue(out.ui.flash && out.ui.note == "", "a photo taken by itself is seen to be, by the flash and the count: ${out.ui.note}")
        assertTrue(out.ui.sensors.isEmpty() && "GPS: no fix" in flow.session.record(99.0).shots.first().notes, "kept, though the phone had no fix: in the record, not on the screen")
        assertFalse(flow.shot(shot(close, t + 0.5, ImageStats(0.05, 8.0, 0.0, 0.0, 120.0))).kept)
        val ui = flow.frame(close, true, 0.0, 0.004, t + 2.0, 90).ui
        assertTrue(ui.kept == 1 && ui.rejected == 1 && ui.note.startsWith("Not kept") && "blurred" in ui.note, ui.note)
        flow.shutter()
        assertTrue(flow.frame(close, true, 0.0, 0.004, t + 3.0, 90).shoot)
        flow.noShot("The camera gave no picture.")
        assertTrue("no picture" in flow.frame(close, true, 0.0, 0.004, t + 4.0, 90).ui.note)
        flow.toggleWide()
        assertTrue(flow.frame(close, true, 0.0, 0.004, t + 5.0, 90).ui.let { it.total == 9 && it.reach == "its climbs" && !it.wide })
        flow.toggleWide(); assertTrue(flow.wide, "with no set of beta chosen: the whole rock, or its climbs")
        assertTrue(ui.canSkip)
        flow.frame(close, true, 0.0, 0.004, t + 6.0, 90)
        flow.skip()
        assertTrue(flow.session.record(99.0).skipped.isNotEmpty())
        // and how it went, a line for each change: JSON with its time from the first frame
        flow.event("camera", "image" to "1920x1080", "fps" to 30)
        val lines = flow.logText().trim().lines()
        val kinds = lines.map { Regex("\"e\":\"(\\w+)\"").find(it)!!.groupValues[1] }
        assertTrue(lines.all { it.startsWith("{\"t\":") && it.endsWith("}") } && lines.first().startsWith("{\"t\":0.0,"), lines.take(3).joinToString("\n"))
        for (k in listOf("start", "phase", "tracking", "tap_model", "tap_rock", "fit_confirmed", "hint", "shoot", "shot", "shutter", "no_shot", "reach", "skip", "camera"))
            assertTrue(k in kinds, "$k: $kinds")
        assertTrue(lines.any { "\"kept\":false" in it && "soft" in it }, "a photo not kept, and why")
        // a photo's smear in its two parts, as it was asked for and as it was judged
        for (k in listOf("shoot", "shot")) assertTrue(lines.filter { "\"e\":\"$k\"" in it }.all { l -> listOf("blur_px", "turn_px", "move_px", "gyro_rad_s", "speed_m_s", "far_m").all { "\"$it\":" in l } },
            lines.first { "\"e\":\"$k\"" in it })
        assertTrue(kinds.count { it == "phase" } < 10 && lines.size < 80, "a line a change, not a line a frame: ${lines.size}")
        // and the owner's trace: each phase with how long the last took, how it was lined up, each target and photo
        flow.frame(close, true, 0.0, 0.004, t + 7.0, 90)     // the next target, once skipped
        val traced = flow.trace!!.text().trim().lines()
        val tk = traced.map { Regex("\"e\":\"(\\w+)\"").find(it)!!.groupValues[1] }
        for (k in listOf("phase", "tap_model", "tap_rock", "aligned", "align_restart", "fit_confirmed", "target", "target_end", "shoot", "shot"))
            assertTrue(k in tk, "$k: $tk")
        assertTrue(traced.any { "\"e\":\"phase\"" in it && "\"to\":\"CAPTURE\"" in it && "\"from_s\":" in it }, traced.joinToString("\n"))
        assertTrue(traced.count { "\"e\":\"aligned\"" in it && "\"how\":\"taps\"" in it } == 2, "once, and again after Start again")
        assertTrue(traced.any { "\"e\":\"target_end\"" in it && "\"shots\":2" in it && "\"kept\":1" in it }, "a target's photos, kept or not: " + traced.filter { "target" in it })
    }

    @Test fun anUnsteadyDirectionIsFacedAgain() {
        val flow = CaptureFlow(CaptureSession(null, null, "f4", "test", "a phone", 0.0))
        val down = Quat.axisAngle(Vec3(0.0, 0.0, 1.0), 1.0 * TestWorld.rad).rotate(Vec3(0.0, -1.0, 0.0))
        // facing 60 to 90 degrees round, the phone is swung sideways the whole time: 0.3 m/s2, nearly 2 degrees' worth,
        // which would leave the whole turn agreeing to only half a degree
        fun at(deg: Int, swung: Boolean): Pair<CameraPose, Vec3> {
            val yaw = deg * TestWorld.rad
            val pose = TestWorld.look(Vec3.ZERO, Vec3(kotlin.math.sin(yaw), 0.1, kotlin.math.cos(yaw)))
            val push = if (swung) Vec3(0.3, 0.0, 0.0) else Vec3.ZERO
            return pose to (Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G + push)) + Vec3(0.2, 0.0, 0.1))
        }
        var t = 0.0
        var out = flow.frame(at(0, false).first, true, 0.0, 0.004, t, 90)
        var clearedAt = -1
        for (i in 0 until 240) {
            val (pose, accel) = at(i, i in 60 until 90)
            t += 0.05; out = flow.frame(pose, true, 0.3, 0.004, t, 90, accel)
            val lvl = assertNotNull(out.ui.level)
            if (clearedAt < 0 && lvl.faced[2] == 3) clearedAt = i
        }
        // found out early, well before the turn is done; and only that direction is to face again, the rest kept
        assertTrue(clearedAt in 0 until 160, "cleared at $clearedAt degrees")
        val lvl = assertNotNull(out.ui.level)
        assertTrue(lvl.faced[2] == 3 && lvl.faced.count { it == 2 } == 7 && out.ui.done == 7, "${lvl.faced}")
        assertTrue(lvl.agreeDeg!! < 0.1 && lvl.wobbleNow < 0.2 && "unsteadily" in out.ui.note, "$lvl ${out.ui.note}")
        assertTrue(flow.log.text().contains("\"e\":\"level_redo\""))
        // the rest of the way round, and back to face that direction again, steadily: done
        for (i in 240 until 360) { val (pose, accel) = at(i, false); t += 0.05; out = flow.frame(pose, true, 0.3, 0.004, t, 90, accel) }
        assertEquals(Phase.LEVEL, flow.phase)
        for (i in 359 downTo 50) {
            val (pose, accel) = at(i, false); t += 0.05; out = flow.frame(pose, true, 0.3, 0.004, t, 90, accel)
            if (flow.phase != Phase.LEVEL) break
        }
        val level = assertNotNull(flow.session.level)
        assertTrue(flow.phase == Phase.CAPTURE && angleDeg(level.down, down) < 0.05, "$level")
    }

    @Test fun howSteadyTheTurnIs() {
        val flow = CaptureFlow(CaptureSession(null, null, "f5", "test", "a phone", 0.0))
        val down = Vec3(0.0, -1.0, 0.0)
        var t = 0.0
        fun frame(deg: Int, shake: Double, gyro: Double = 0.3): LevelUi {
            val yaw = deg * TestWorld.rad
            val pose = TestWorld.look(Vec3.ZERO, Vec3(kotlin.math.sin(yaw), 0.1, kotlin.math.cos(yaw)))
            val wobble = Vec3(shake * kotlin.math.sin(t * 40), 0.0, shake * kotlin.math.cos(t * 31))
            t += 0.033
            return assertNotNull(flow.frame(pose, true, gyro, 0.004, t, 90, Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G + wobble))).ui.level)
        }
        var lvl = frame(0, 0.0)
        for (i in 0 until 30) lvl = frame(i, 0.0)
        assertTrue(lvl.wobbleNow < 0.1 && lvl.wobbleNow < lvl.wobbleOk && !lvl.tooFast && lvl.facing == 0, "$lvl")
        for (i in 30 until 60) lvl = frame(i, 0.5)       // shaken: half a metre a second squared, about 3 degrees
        assertTrue(lvl.wobbleNow > lvl.wobbleOk && lvl.wobbleTurn > 0.5 && lvl.facing == 1, "$lvl")
        assertTrue(frame(60, 0.0, gyro = 2.0).tooFast)
    }

    @Test fun firstWhichWayIsDown() {
        val flow = CaptureFlow(CaptureSession(null, null, "f3", "test", "a phone", 0.0))
        // the tracking's world is a degree off level, and the accelerometer reads 0.2 m/s2 off sideways
        val down = Quat.axisAngle(Vec3(0.0, 0.0, 1.0), 1.0 * TestWorld.rad).rotate(Vec3(0.0, -1.0, 0.0))
        fun at(yaw: Double): Pair<CameraPose, Vec3> {
            val pose = TestWorld.look(Vec3.ZERO, Vec3(kotlin.math.sin(yaw), 0.1, kotlin.math.cos(yaw)))
            return pose to (Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G)) + Vec3(0.2, 0.0, 0.1))
        }
        var t = 0.0
        var out = flow.frame(at(0.0).first, true, 0.0, 0.004, t, 90)
        assertTrue(out.ui.phase == Phase.LEVEL && "urn slowly" in out.ui.text && out.ui.total == 12 && out.ui.done == 0 && !out.shoot)
        for (i in 0 until 180) {
            val (pose, accel) = at(i * TestWorld.rad)
            t += 0.05; out = flow.frame(pose, true, 0.3, 0.004, t, 90, accel)
        }
        assertTrue(out.ui.phase == Phase.LEVEL && out.ui.done == 6, "half way round: ${out.ui.done} of 12")
        for (i in 180 until 360) {
            val (pose, accel) = at(i * TestWorld.rad)
            t += 0.05; out = flow.frame(pose, true, 0.3, 0.004, t, 90, accel)
        }
        val level = assertNotNull(flow.session.level)
        assertTrue(flow.phase == Phase.CAPTURE && angleDeg(level.down, down) < 0.05 && TestWorld.near(level.tiltDeg, 1.0, 0.05), "$level")
        assertTrue("Down found" in flow.frame(at(0.0).first, true, 0.0, 0.004, t + 1, 90).ui.note)
        // photos then carry down as the turn found it, with the tracking's own beside it; and the record says how it went
        val mid = Vec3(0.0, 1.0, 3.0)
        val pose = TestWorld.look(Vec3(0.0, 1.5, 0.0), mid)
        flow.setAuto(false)
        for (k in 1..9) flow.frame(pose, true, 0.0, 0.004, t + 1 + 0.1 * k, 90)      // walked over to it: still now
        flow.shutter()
        assertTrue(flow.frame(pose, true, 0.0, 0.004, t + 2, 90).shoot)
        val accel = Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G)) + Vec3(0.2, 0.0, 0.1)
        val shot = flow.shot(ShotIn(pose, SensorSample(accel, Vec3.ZERO, t = t + 2), sharp, 0.004, 80.0, 1.3, true, "a", t + 2, 1.7e9))
        val blob = shot.record.blob
        assertTrue(shot.kept && blob.downSrc == "turn" && near(Vec3.of(blob.down!!), pose.rot.conj().rotate(down), 1e-3), "${blob.downSrc} ${blob.down}")
        assertTrue(TestWorld.near(angleDeg(Vec3.of(blob.downTrack!!), Vec3.of(blob.down!!)), 1.0, 0.05), "the tracking's own, a degree off, is kept beside it")
        // the accelerometer's own reading for the photo, less what the turn found the phone adds, agrees to a few tenths of
        // a degree: not better, as the part of the phone's error that lay along gravity during the turn, and so couldn't be
        // told from it, no longer does once the phone looks down from where it looked level
        assertTrue(angleDeg(Vec3.of(blob.downAcc!!), Vec3.of(blob.down!!)) < 0.5, "${angleDeg(Vec3.of(blob.downAcc!!), Vec3.of(blob.down!!))}")
        val record = flow.session.record(99.0)
        val lv = record.levels.single()
        assertTrue(TestWorld.near(lv.tiltDeg, 1.0, 0.05) && lv.sectors == 12 && lv.s == "a" && lv.expectedDeg!! < 0.1 && lv.limitDeg == CaptureFlow.LEVEL_SPREAD_MOST &&
            record.level == null && record.downAgreeDeg!! < 0.5 && "\"down_agree_deg\"" in record.json(), "$lv")
        assertTrue(blob.downExp == lv.expectedDeg, "a photo says how far off its down likely is")
        // the log says everything the fit found
        val line = flow.logText().lines().first { "\"e\":\"level\"" in it }
        assertTrue(listOf("gravity", "force_mean", "axis_tilt_deg", "expected_deg", "offset", "sector_wobbles", "limit_deg").all { "\"$it\"" in line }, line)
    }

    @Test fun aBlinkKeepsTheTurnsDown() {
        val flow = CaptureFlow(CaptureSession(null, null, "f9", "test", "a phone", 0.0))
        val down = Quat.axisAngle(Vec3(0.0, 0.0, 1.0), 1.0 * TestWorld.rad).rotate(Vec3(0.0, -1.0, 0.0))
        var t = 0.0
        for (i in 0 until 400) {
            val yaw = i * TestWorld.rad
            val pose = TestWorld.look(Vec3.ZERO, Vec3(kotlin.math.sin(yaw), 0.1, kotlin.math.cos(yaw)))
            t += 0.05; flow.frame(pose, true, 0.3, 0.004, t, 90, Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G)) + Vec3(0.2, 0.0, 0.1))
            if (flow.phase != Phase.LEVEL) break
        }
        assertEquals(Phase.CAPTURE, flow.phase)
        flow.setAuto(false)
        val pose = TestWorld.look(Vec3(0.0, 1.5, 0.0), Vec3(0.0, 1.0, 3.0))
        fun take(): ShotRecord {
            for (k in 1..4) { t += 0.1; flow.frame(pose, true, 0.0, 0.004, t, 90) }
            flow.shutter()
            assertTrue((0 until 3).any { t += 0.5; flow.frame(pose, true, 0.0, 0.004, t, 90).shoot }, "held still, the photo is taken")
            val accel = Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G)) + Vec3(0.2, 0.0, 0.1)
            return flow.shot(ShotIn(pose, SensorSample(accel, Vec3.ZERO, t = t), sharp, 0.004, 80.0, 1.3, true, "a", t, 1.7e9)).record
        }
        assertEquals("turn", take().blob.downSrc)
        // a blink: a spell of its own for places, which may have jumped, but the turn's down holds, and nothing's said
        flow.frame(pose, false, 0.0, 0.004, t + 0.05, 90); t += 0.1
        val ui = flow.frame(pose, true, 0.0, 0.004, t, 90).ui
        assertTrue(ui.downNote.isEmpty() && !ui.turnAgain, ui.downNote)
        val after = take()
        assertTrue(after.blob.ar!!.s == "a.2" && after.blob.downSrc == "turn", "${after.blob}")
        val levels = flow.session.record(99.0).levels
        assertTrue(levels.size == 2 && levels[1].s == "a.2" && levels[1].fromS == "a" && levels[1].down == levels[0].down, "$levels")
        assertEquals(2, flow.session.keptWithTurn())
    }

    @Test fun downHoldsInItsOwnSpellOfTracking() {
        val said = ArrayList<Pair<Double, List<Double>>>()
        val flow = CaptureFlow(CaptureSession(null, null, "f6", "test", "a phone", 0.0), ownTilts = listOf(0.3, 0.5, 0.9))
        flow.onSettings = { limit, tilts -> said.add(limit to tilts) }
        // what the turn's agreement asks for, and what going without it costs, said as numbers
        assertTrue("0.5° off (this phone's last 3 turns)" in flow.skipWarning() && "within 0.16°" in flow.skipWarning(), flow.skipWarning())
        assertEquals(0.7, flow.looser()); assertEquals(0.4, flow.stricter()); assertEquals(0.4, flow.stricter())
        assertTrue(said.map { it.first } == listOf(0.7, 0.4) && "\"e\":\"level_limit\"" in flow.logText())
        // not looser than the phone's own down (0.5° by its last turns): 1.0° gives 0.4°, 1.5° would give 0.6°
        repeat(4) { flow.looser() }
        val note = flow.frame(TestWorld.look(Vec3.ZERO, Vec3(0.0, 0.1, 1.0)), true, 0.0, 0.004, 0.01, 90).ui
        assertTrue(flow.levelLimit == 1.0 && "Not looser" in note.note && note.level?.canLooser == false && note.level?.helps == true, "${flow.levelLimit} ${note.note}")
        assertTrue("\"e\":\"level_limit_refused\"" in flow.logText())
        val loose = LevelUi(emptyList(), 0, 0.0, 0.0, 0.8, null, 2.5, false, 0.5, "x", canStricter = true, helps = false)
        assertTrue("within 1.0°" in loose.limitText() && "Warning" in loose.limitText() && "Stricter" in loose.limitText(), loose.limitText())
        // a limit kept from before that no longer helps is tightened at the start
        assertEquals(1.0, CaptureFlow(CaptureSession(null, null, "f7", "test", "a phone", 0.0), levelLimit = 2.5, ownTilts = listOf(0.5)).levelLimit)
        assertEquals(0.4, CaptureFlow(CaptureSession(null, null, "f8", "test", "a phone", 0.0), levelLimit = 2.5, ownTilts = listOf(0.05)).levelLimit, "none helps: the strictest")
        repeat(4) { flow.stricter() }
        // a world a degree off level, a turn in it, then photos round a rock with no mesh
        var down = Quat.axisAngle(Vec3(0.0, 0.0, 1.0), 1.0 * TestWorld.rad).rotate(Vec3(0.0, -1.0, 0.0))
        var t = 0.0
        fun turnRound() {
            for (i in 0 until 400) {
                val yaw = i * TestWorld.rad
                val pose = TestWorld.look(Vec3.ZERO, Vec3(kotlin.math.sin(yaw), 0.1, kotlin.math.cos(yaw)))
                t += 0.05; flow.frame(pose, true, 0.3, 0.004, t, 90, Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G)) + Vec3(0.2, 0.0, 0.1))
                if (flow.phase != Phase.LEVEL) return
            }
        }
        turnRound()
        assertEquals(Phase.CAPTURE, flow.phase)
        val rock = Vec3(0.0, 1.0, 3.0)
        val pose = TestWorld.look(Vec3(0.0, 1.5, 0.0), rock)
        flow.setAuto(false)     // only the photos asked for
        fun take(): ShotRecord {
            flow.shutter()
            var seen: CaptureUi? = null
            assertTrue((0 until 3).any { t += 0.5; flow.frame(pose, true, 0.0, 0.004, t, 90).also { seen = it.ui }.shoot }, "held still, the photo is taken: $seen")
            val accel = Axes.forceInImage(pose.rot.conj().rotate(-down * Sensors.G)) + Vec3(0.2, 0.0, 0.1)
            return flow.shot(ShotIn(pose, SensorSample(accel, Vec3.ZERO, t = t), sharp, 0.004, 80.0, 1.3, true, "a", t, 1.7e9)).record
        }
        repeat(2) { assertEquals("turn", take().blob.downSrc) }
        // the tracking loses its place and comes back in a world of its own, two degrees off the other way
        flow.frame(pose, false, 0.0, 0.004, t + 0.1, 90); t += 2.0
        down = Quat.axisAngle(Vec3(0.0, 0.0, 1.0), -2.0 * TestWorld.rad).rotate(Vec3(0.0, -1.0, 0.0))
        var ui = flow.frame(pose, true, 0.0, 0.004, t, 90).ui
        assertTrue(ui.turnAgain && "only 2 photos" in ui.downNote && "Turn on the spot again?" in ui.downNote, ui.downNote)
        assertTrue("\"e\":\"down_note\"" in flow.logText() && "\"kept_in_level_spell\":2" in flow.logText())
        // photos now aren't given the first world's down
        val lost = take()
        assertTrue(lost.blob.ar!!.s == "a.2" && lost.blob.downSrc == "ar" && lost.blob.downExp == null, "${lost.blob}")
        // turned again, in this world: then back to the photos, and theirs is this turn's
        flow.turnAgain()
        assertEquals(Phase.LEVEL, flow.phase)
        turnRound()
        ui = flow.frame(pose, true, 0.0, 0.004, t + 0.1, 90).ui
        assertTrue(flow.phase == Phase.CAPTURE && !ui.turnAgain && ui.downNote.isEmpty() && flow.session.levelSpell == 2, "${flow.phase}")
        val again = take()
        assertTrue(again.blob.downSrc == "turn" && near(Vec3.of(again.blob.down!!), pose.rot.conj().rotate(down), 2e-3), "${again.blob.down}")
        // the record has both turns, each with its spell
        val record = flow.session.record(99.0)
        assertEquals(listOf("a", "a.2"), record.levels.map { it.s })
        assertTrue(near(record.levels[1].tiltDeg, 2.0, 0.05) && flow.ownTilts.takeLast(2).let { near(it[0], 1.0, 0.05) && near(it[1], 2.0, 0.05) })
        // with enough photos before it was lost, it says so, and asks nothing
        repeat(CaptureSession.TIE_SHOTS) { take() }
        flow.frame(pose, false, 0.0, 0.004, t + 0.1, 90); t += 2.0
        ui = flow.frame(pose, true, 0.0, 0.004, t, 90).ui
        assertTrue(!ui.turnAgain && "holds for the ${CaptureSession.TIE_SHOTS + 1} photos taken since it" in ui.downNote, ui.downNote)
        flow.dismissDownNote()
        assertTrue(flow.frame(pose, true, 0.0, 0.004, t + 0.1, 90).ui.downNote.isEmpty())
    }

    @Test fun takeWaitsForTheButtonsPhotoToBeSteady() {
        val flow = CaptureFlow(CaptureSession(null, null, "f5", "test", "a phone", 0.0))
        flow.skipLevel()
        val mid = Vec3(0.0, 1.0, 3.0)
        val pose = TestWorld.look(Vec3(0.0, 1.5, 0.0), mid)
        flow.frame(pose, true, 0.0, 0.004, 0.0, 90)
        flow.tap(pose.centre, pose.forward) { mid }
        flow.setAuto(false)
        // pressed with the phone turning: no photo yet, and it says to hold still; pressed again, it still waits for the one
        flow.shutter()
        var out = flow.frame(pose, true, 1.0, 0.004, 1.0, 90)
        assertTrue(!out.shoot && out.ui.waiting && "Hold still" in out.ui.text, "${out.ui}")
        flow.shutter()
        assertFalse(flow.frame(pose, true, 1.0, 0.004, 1.5, 90).shoot)
        out = flow.frame(pose, true, 0.0, 0.004, 1.7, 90)
        assertTrue(!out.shoot && out.ui.waiting, "not the moment it's still: it waits to see it stay so")
        out = flow.frame(pose, true, 0.0, 0.004, 2.0, 90)
        assertTrue(out.shoot && !out.ui.waiting, "taken once still for long enough")
        assertTrue(flow.shot(shot(pose, 2.0)).kept)
        assertFalse(flow.frame(pose, true, 0.0, 0.004, 2.5, 90).shoot, "one press, one photo")
        // never still: the press lapses, and says why
        flow.shutter()
        flow.frame(pose, true, 1.0, 0.004, 3.0, 90)
        out = flow.frame(pose, true, 1.0, 0.004, 3.0 + CaptureFlow.WAIT_S + 0.1, 90)
        assertTrue(!out.ui.waiting && "didn't hold still" in out.ui.note, "${out.ui}")
        assertFalse(flow.frame(pose, true, 0.0, 0.004, 20.0, 90).shoot)
    }

    @Test fun ticksWhileThereIsNothingNewHere() {
        val flow = CaptureFlow(CaptureSession(null, null, "f6", "test", "a phone", 0.0))
        flow.skipLevel()
        val mid = Vec3(0.0, 1.0, 3.0)
        val pose = TestWorld.look(Vec3(0.0, 1.5, 0.0), mid)
        flow.frame(pose, true, 0.0, 0.004, 0.0, 90)
        flow.tap(pose.centre, pose.forward) { mid }
        // somewhere new: no ticking, and the photo taken once still
        var t = 0.0
        val first = (0..10).map { t = 0.1 * it; flow.frame(pose, true, 0.0, 0.004, t, 90) }
        assertTrue(first.none { it.tick } && first.any { it.shoot })
        assertTrue(flow.shot(shot(pose, t)).kept)
        // then, staying put: ticks, TICK_S apart, none in the moment after the photo
        val after = (1..40).map { flow.frame(pose, true, 0.0, 0.004, t + 0.1 * it, 90) }
        val ticks = after.withIndex().filter { it.value.tick }.map { t + 0.1 * (it.index + 1) }
        assertTrue(ticks.size in 3..5 && ticks.first() >= t + CaptureFlow.TICK_S - 1e-9 && ticks.zipWithNext().all { (a, b) -> b - a >= CaptureFlow.TICK_S - 1e-9 }, "$ticks")
        assertTrue(after.none { it.shoot })
        // stepped round somewhere new: quiet again
        val moved = TestWorld.look(Vec3(1.0, 1.5, 0.3), mid)
        assertFalse(flow.frame(moved, true, 0.0, 0.004, t + 10.0, 90).tick)
    }

    @Test fun theSoundsAreWavs() {
        val wav = Chime.wav(Chime.ding)
        assertEquals("RIFF", wav.copyOfRange(0, 4).decodeToString())
        assertEquals(44 + Chime.ding.size * 2, wav.size)
        assertTrue(Chime.tick.size < Chime.ding.size && Chime.ding.maxOf { kotlin.math.abs(it.toInt()) } < Short.MAX_VALUE * 0.6)
    }

    @Test fun trackingLostAndBack() {
        val plan = TestWorld.plan().copy(key = "abc123def456", made = 1.7e9, guide = GuideInfo(patches = 12, sha1 = "0123abcd"))
        val flow = CaptureFlow(CaptureSession(plan, TestWorld.guide(), "f4", "test", "a phone", 0.0))
        flow.skipLevel()
        val eye = truth.apply(Vec3(0.0, 1.5, 4.0))
        val pose = TestWorld.look(eye, truth.apply(Vec3(0.0, 1.5, 0.0)))
        val ghost = assertNotNull(flow.frame(pose, true, 0.0, 0.004, 0.1, 90).guide)
        for (spot in listOf(Vec3(-1.0, 0.5, 0.0), Vec3(1.2, 2.0, 0.0))) { flow.tap(eye, (ghost.apply(spot) - eye).unit()) { null }; flow.tap(eye, pose.forward) { truth.apply(spot) } }
        flow.confirmFit()
        flow.addPoint(1.0, 2.0, 3.0); flow.addPoint(1.01, 2.0, 3.0); flow.addPoint(1.5, 2.0, 3.0)
        assertEquals(2, flow.pointCount, "one to each 5 cm")
        fun take(t: Double): ShotOut {
            flow.shutter()
            val at = (0..4).map { t - 0.4 + it * 0.1 }.firstOrNull { flow.frame(pose, true, 0.0, 0.004, it, 90).shoot }
            return flow.shot(shot(pose, assertNotNull(at, "held still, the photo is taken")))
        }
        assertEquals("a", take(2.0).record.blob.ar!!.s)
        // a blink of lost tracking starts another spell too, as places may jump in it, but without the note a longer loss
        // gives (no turn to lose here); two seconds of it starts another
        flow.frame(pose, false, 0.0, 0.004, 3.0, 90); flow.frame(pose, true, 0.0, 0.004, 3.3, 90)
        assertTrue("\"blink\":true" in flow.logText())
        assertEquals("a.2", take(4.0).record.blob.ar!!.s)
        flow.frame(pose, false, 0.0, 0.004, 5.0, 90); flow.frame(pose, false, 0.0, 0.004, 6.5, 90); flow.frame(pose, true, 0.0, 0.004, 7.0, 90)
        assertEquals("a.3", take(8.0).record.blob.ar!!.s)
        flow.addPoint(40.0, 0.5, 0.25)
        assertEquals(2, flow.pointCount, "far off: not kept")
        flow.addPoint(4.0, 0.5, 0.25)
        // the points go with the record, each with the spell that found it
        val bytes = flow.points()
        assertTrue(bytes.size == 8 + 3 * 14 && bytes.decodeToString(0, 4) == "BMP1" && bytes[4].toInt() == 3)
        fun float(at: Int) = Float.fromBits((bytes[at].toInt() and 0xff) or ((bytes[at + 1].toInt() and 0xff) shl 8) or ((bytes[at + 2].toInt() and 0xff) shl 16) or ((bytes[at + 3].toInt() and 0xff) shl 24))
        val last = 8 + 2 * 14
        assertTrue(float(last) == 4.0f && float(last + 4) == 0.5f && float(last + 8) == 0.25f && bytes[last + 12].toInt() == 3 && bytes[8 + 12].toInt() == 1)
        assertNull(flow.refineDue(100.0), "and the fit isn't tightened against points from before, whose world may not be this one")
        // the record names the plan it went by
        val record = flow.session.record(99.0)
        assertTrue(record.v == 11 && record.plan == RecordPlan("abc123def456", 1.7e9, "0123abcd") && "\"plan\":{\"key\":\"abc123def456\"" in record.json(), record.json().take(300))
        assertEquals(listOf("a", "a.2", "a.3"), record.shots.map { it.blob.ar!!.s })
    }

    @Test fun aRockWithNoMesh() {
        // a lap of stops: started as soon as down is found, with nothing to tap
        val flow = CaptureFlow(CaptureSession(null, null, "f2", "test", "a phone", 0.0))
        flow.skipLevel()
        assertEquals(Phase.CAPTURE, flow.phase)
        val mid = Vec3(0.0, 1.0, 0.0)
        val pose = TestWorld.look(Vec3(0.0, 1.5, 4.0), mid)
        flow.frame(pose, true, 0.0, 0.004, 0.6, 90)
        var out = flow.frame(pose, true, 0.0, 0.004, 1.0, 90)
        assertTrue(!out.ui.guided && out.ui.map != null && out.guide == null && !out.ui.canSkip, "${out.ui}")
        assertTrue(out.shoot && flow.shot(shot(pose, 1.1)).kept, "the first photo takes itself")
        out = flow.frame(pose, true, 0.0, 0.004, 1.5, 90)
        assertTrue(out.ui.stops == 1 && out.ui.note == "" && !out.shoot && out.ui.map!!.stops.size == 1, "kept, said by the count and the flash alone: ${out.ui}")
        flow.tap(pose.centre, pose.forward) { Vec3(0.3, 1.2, 0.5) }
        assertEquals(0, flow.frame(pose, true, 0.0, 0.004, 1.6, 90).markers.size, "a tap marks nothing unless asked to")
        flow.toggleMarking()
        flow.tap(pose.centre, pose.forward) { Vec3(0.3, 1.2, 0.5) }
        out = flow.frame(pose, true, 0.0, 0.004, 2.0, 90)
        assertTrue(!flow.marking && out.markers.size == 1 && out.ui.canUnmark, "a hold marked, and Undo mark offered: ${out.ui}")
        assertTrue("4.0 m closer" !in out.ui.text && "closer" !in out.ui.text, "a mark out of reach doesn't take the hint over: ${out.ui.text}")
        flow.unmark()
        out = flow.frame(pose, true, 0.0, 0.004, 2.5, 90)
        assertTrue(out.markers.isEmpty() && !out.ui.canUnmark && flow.session.record(9.0).marked.isEmpty(), "taken back, as if never marked")
        flow.toggleMarking()
        flow.tap(pose.centre, pose.forward) { Vec3(0.3, 1.2, 0.5) }
        assertTrue(!flow.frame(pose, true, 0.0, 0.004, 2.0 + CaptureFlow.UNDO_MARK_S + 1, 90).ui.canUnmark, "Undo mark only for a while")
        assertEquals(1, flow.session.record(99.0).shots.size)
    }
}
