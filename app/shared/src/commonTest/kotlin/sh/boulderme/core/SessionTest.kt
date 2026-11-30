package sh.boulderme.core

import kotlin.math.cos
import kotlin.math.sin
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import sh.boulderme.core.TestWorld.near

class SessionTest {
    private val truth = Similarity(1.25, Quat.yaw(0.6), Vec3(3.0, 0.2, -4.0))
    private val stats = ImageStats(1.0, 8.0, 0.0, 0.0, 120.0)

    private fun session(): CaptureSession {
        val s = CaptureSession(TestWorld.plan(), TestWorld.guide(), "t1", "test 0.1", "a phone", 100.0)
        val a = Vec3(-1.0, 0.5, 0.0); val b = Vec3(1.2, 2.0, 0.0)
        assertNull(s.tap(a, truth.apply(a)))
        assertNotNull(s.tap(b, truth.apply(b)))
        return s
    }

    private fun sensors(t: Double) = SensorSample(Vec3(0.0, 9.81, 0.0), Vec3.ZERO, Vec3(20.0, 5.0, -40.0), 3, 120.0, 5.0, GpsFix(34.01, -116.16, 1200.0, 3.0, t - 0.5), t)

    private fun take(s: CaptureSession, pose: CameraPose, t: Double, stats: ImageStats? = this.stats, gyro: Double = 0.0, exposure: Double = 0.004) =
        s.shot(ShotIn(pose, sensors(t), stats, exposure, 80.0, 2.0, true, "ar1", t, 1.7e9 + t, gyroRadS = gyro))

    @Test fun hintsAreTheScreens() {
        val cov = Coverage(TestWorld.plan(), TestWorld.guide())
        val hold = assertNotNull(cov.state("h0"))
        val aside = TestWorld.look(Vec3(-0.5, 1.0, 4.0), Vec3(9.0, 1.0, 0.0))     // the hold is off the picture's left
        assertTrue("left" in cov.hint(aside, hold).text && cov.hint(aside, hold).turnX < -0.9)
        // a phone held upright shows its picture a quarter turn clockwise: the picture's left is the screen's top
        val up = cov.hint(aside, hold, 90)
        assertTrue("up" in up.text && up.turnY > 0.9, up.text)
    }

    @Test fun orbitBlocksTheSideAskedFor() {
        val o = Orbit(Vec3.ZERO)
        val pose = TestWorld.look(Vec3(0.0, 1.0, 3.0), Vec3(0.0, 1.0, 0.0))
        repeat(Orbit.SECTOR_SHOTS) { o.add(pose) }
        val was = o.hint(pose)
        assertEquals(Hint.Kind.FACE, was.kind)
        // a wall that way: it sends you round the other way at once, not on to the next side beyond the wall
        val then = assertNotNull(o.blockNext(pose))
        assertEquals(1, o.ring.count { it.blocked })
        assertTrue(then.toDouble() == -was.turnX && o.hint(pose).turnX == -was.turnX, o.hint(pose).text)
        // and one the other way: what's left beyond both can't be walked to
        assertEquals(0, o.blockNext(pose))
        assertEquals(Hint.Kind.DONE, o.hint(pose).kind, "every other side is out of reach")
        assertNull(o.blockNext(pose))
    }

    @Test fun shootHintsSayWhatHappens() {
        val s = CaptureSession(null, null, "t9", "test", "phone", 0.0)
        val mid = Vec3(0.0, 1.0, 0.0)
        s.startOrbit(mid)
        val pose = TestWorld.look(Vec3(0.0, 1.0, 3.0), mid)
        assertTrue("takes itself" in s.frame(FrameIn(pose, 0.0, 0.004, true, 0.0)).hint.text)
        val out = s.frame(FrameIn(pose, 0.0, 0.004, true, 1.0))
        assertTrue(out.shoot && "Taking" in out.hint.text, out.hint.text)
        take(s, pose, 1.0)
        // the sector wants another, but not from just here: it asks for a step, rather than to hold still for nothing
        val same = s.frame(FrameIn(pose, 0.0, 0.004, true, 3.0))
        assertTrue(!same.shoot && same.redundant && same.hint.kind == Hint.Kind.ANGLE && "step along" in same.hint.text, same.hint.text)
        s.auto = false
        val aside = TestWorld.look(Vec3(0.6, 1.0, 2.9), mid)
        s.frame(FrameIn(aside, 0.0, 0.004, true, 4.0))
        assertTrue("press Take" in s.frame(FrameIn(aside, 0.0, 0.004, true, 5.0)).hint.text)
    }

    @Test fun ringsFromOtherHeights() {
        val mid = Vec3(0.0, 1.0, 0.0)
        val o = Orbit(mid)
        fun at(k: Int, y: Double): CameraPose { val a = (k + 0.5) * 2 * kotlin.math.PI / o.sectors; return TestWorld.look(Vec3(3 * sin(a), y, 3 * cos(a)), mid) }
        // one ring, at whatever height: then it's done
        for (k in 0 until o.sectors) repeat(Orbit.SECTOR_SHOTS) { o.add(at(k, 1.5 + 0.1 * (k % 3))) }
        assertTrue(o.progress().finished && "All round done" in o.hint(at(0, 1.5)).text)
        // another: nothing from the first one's height counts, nor is worth taking, until the phone is well away from it
        assertEquals(2, o.newRing().n)
        assertTrue(!o.progress().finished && o.progress().total == 2 * o.sectors)
        assertTrue(!o.useful(at(0, 1.8)) && o.add(at(0, 1.8)).isEmpty() && o.hint(at(0, 1.8)).kind == Hint.Kind.GO, o.hint(at(0, 1.8)).text)
        assertTrue(o.useful(at(0, 3.5)), "up on a pole")
        assertEquals(listOf("ring2_sector0"), o.add(at(0, 3.5)))
        // its height is now set: lower than that is pointed back up, and counts for nothing
        val low = o.hint(at(1, 2.6))
        assertTrue(low.kind == Hint.Kind.GO && "raise" in low.text && low.turnY > 0, low.text)
        assertTrue(o.add(at(1, 2.6)).isEmpty())
        for (k in 0 until o.sectors) repeat(Orbit.SECTOR_SHOTS) { o.add(at(k, 3.5 + 0.2 * (k % 2))) }
        assertTrue(o.progress().finished && "Ring 2 done" in o.hint(at(0, 3.5)).text)
        assertTrue(o.ring.all { it.shots == Orbit.SECTOR_SHOTS }, "the first ring's photos are its own")
    }

    @Test fun aRingRoundAMeshedRock() {
        val s = session()
        val far = TestWorld.look(truth.apply(Vec3(0.0, 1.5, 6.0)), truth.apply(Vec3(0.0, 1.0, 0.0)))
        s.frame(FrameIn(far, 0.0, 0.004, true, 0.0))
        take(s, far, 0.1)
        assertEquals(1, s.newRing())
        assertEquals(1, s.ringNow)
        // the ring goes first, kept away from where photos were taken from so far; the mesh's targets after it
        val same = s.frame(FrameIn(far, 0.0, 0.004, true, 1.0))
        assertTrue(same.hint.kind == Hint.Kind.GO && "higher or lower" in same.hint.text && same.redundant, same.hint.text)
        val pole = TestWorld.look(truth.apply(Vec3(0.0, 1.5, 6.0)) + Vec3(0.0, 2.0, 0.0), truth.apply(Vec3(0.0, 1.0, 0.0)))
        val up = (0..10).map { s.frame(FrameIn(pole, 0.0, 0.004, true, 2.0 + 0.1 * it)) }
        assertTrue(up.any { it.shoot } && up.none { it.redundant }, up.last().hint.text)
        assertTrue(take(s, pole, 3.1).helped.any { it.startsWith("sector") })
        assertTrue(s.frame(FrameIn(pole, 0.0, 0.004, true, 3.5)).redundant, "nothing more from just there")
    }

    @Test fun holdsMarkedOnThePhone() {
        val s = session()
        val before = assertNotNull(s.coverage).progress()
        val pose = TestWorld.look(truth.apply(Vec3(0.3, 1.2, 1.5)), truth.apply(Vec3(0.3, 1.2, 0.0)))
        s.frame(FrameIn(pose, 0.0, 0.004, true, 0.0))
        take(s, pose, 0.1)
        // with a mesh: a hold of its own to photograph close up, facing the way the rock does there
        val at = truth.apply(Vec3(0.3, 1.2, 0.0))
        assertEquals("p1", s.markHold(at, 2))
        val t = assertNotNull(s.coverage!!.state("p1")).target
        assertTrue(t.isHold && t.from == "phone" && near(Vec3.of(t.p), Vec3(0.3, 1.2, 0.0), 1e-6) && t.normal.z > 0.9, "$t")
        assertEquals(before.holds + 1, s.coverage!!.progress().holds)
        assertTrue(s.markers().any { it.id == "p1" && it.kind == "hold" })
        val rec = s.record(1.0).marked.single()
        assertTrue(rec.id == "p1" && rec.s == "ar1.2" && near(Vec3.of(rec.p), at, 1e-9) && near(Vec3.of(rec.m!!), Vec3(0.3, 1.2, 0.0), 1e-6), "$rec")
        assertTrue("\"marked\":[{\"id\":\"p1\"" in s.record(1.0).json())
        // with none: a spot of the orbit, in the world only
        val o = CaptureSession(null, null, "t9", "test", "phone", 0.0)
        assertNull(o.markHold(Vec3.ZERO, 1), "nothing to mark it on yet")
        o.startOrbit(Vec3(0.0, 1.0, 3.0))
        assertEquals("s0", o.markHold(Vec3(0.2, 1.1, 2.5), 1))
        assertTrue(o.record(1.0).marked.single().let { it.m == null && it.s == null }, "no photo yet, so no spell to tie it by")
    }

    @Test fun whereEarlierPhotosWereTakenComesFirst() {
        // an earlier photo was taken 4 units (5 m) out from the wall, looking at it
        val from = Target("v0", "view", listOf(0.5, 1.2, 4.0), listOf(0.0, 0.0, -1.0), 0.8, prio = 2)
        val cov = Coverage(TestWorld.plan().let { it.copy(targets = it.targets + from) }, TestWorld.guide())
        val view = assertNotNull(cov.state("v0"))
        val close = TestWorld.look(Vec3(-0.5, 1.0, 1.1), Vec3(-0.5, 1.0, 0.0))        // right at a hold
        assertEquals("v0", assertNotNull(cov.pick(close)).target.id, "asked for before the hold in front of the phone")
        val go = cov.hint(close, view, 90)
        assertTrue(go.kind == Hint.Kind.GO && "Walk" in go.text && "behind you" in go.text && TestWorld.near(go.moveM, 1.25 * Vec3(0.5, 1.2, 4.0).distance(Vec3(-0.5, 1.0, 1.1)), 1e-6), go.text)
        assertNull(cov.see(close, view))
        val there = Vec3(0.6, 1.3, 3.8)       // within a metre of where it was taken
        val away = TestWorld.look(there, there + Vec3(1.0, 0.0, 0.0))
        assertTrue(cov.see(away, view) == null && cov.hint(away, view).kind == Hint.Kind.TURN && cov.gain(away) == 0, "there, but looking along the wall")
        val asItDid = TestWorld.look(there, there + Vec3(0.1, 0.0, -1.0))
        assertTrue(cov.hint(asItDid, view).kind == Hint.Kind.SHOOT && cov.gain(asItDid) > 0)
        assertTrue("v0" in cov.addShot(asItDid) && cov.done(view) && cov.level(view) == Coverage.LEVEL_DONE)
        assertTrue(assertNotNull(cov.pick(close)).target.isHold, "then the holds")
        assertEquals(10, cov.progress().total)
        // in a session, standing where the photo was taken isn't judged as if the rock were at arm's length
        val s = CaptureSession(cov.plan, TestWorld.guide(), "t4", "test", "phone", 0.0)
        val a = Vec3(-1.0, 0.5, 0.0); val b = Vec3(1.2, 2.0, 0.0)
        s.tap(a, truth.apply(a)); s.tap(b, truth.apply(b))
        val pose = TestWorld.look(truth.apply(there), truth.apply(there + Vec3(0.1, 0.0, -1.0)))
        s.frame(FrameIn(pose, 0.0, 0.004, true, 0.0)); s.frame(FrameIn(pose, 0.0, 0.004, true, 0.5))
        val out = s.frame(FrameIn(pose, 0.0, 0.004, true, 1.0))
        assertTrue(out.shoot && out.hint.targetId == "v0" && out.blurPx < 0.5, "${out.hint.text} ${out.blurPx}")
        assertTrue(s.markers().any { it.id == "v0" && it.radiusM == CaptureSession.VIEW_RING_M && it.current })
    }

    @Test fun aPhotoAtEachStepOnTheWayIn() {
        // its earlier photos saw the hold at 2.5 mm a pixel and it needs 0.5: steps at 2 mm and 1 mm tie the two together
        val cov = Coverage(TestWorld.plan().let { it.copy(need = it.need + ("hold" to Need(0.5, 4, ladder = 2.0))) }, TestWorld.guide())
        val hold = assertNotNull(cov.state("h0"))
        assertEquals(2, cov.rungCount(hold))
        fun from(units: Double) = TestWorld.look(Vec3(-0.5, 1.0, units), Vec3(-0.5, 1.0, 0.0))
        // 4.8 units is 6 m: 2 mm a pixel
        assertTrue(cov.rungAt(hold, 0.002) == 2 && cov.rungAt(hold, 0.001) == 1 && cov.rungAt(hold, 0.0005) == null && cov.rungAt(hold, 0.006) == null)
        var hint = cov.hint(from(4.8), hold)
        assertTrue(hint.kind == Hint.Kind.SHOOT && "on the way in" in hint.text && cov.gain(from(4.8)) > 0, hint.text)
        assertTrue("h0" in cov.addShot(from(4.8)) && hold.rungs == setOf(2))
        hint = cov.hint(from(4.8), hold)
        assertTrue(hint.kind == Hint.Kind.CLOSER && TestWorld.near(hint.moveM, 3.0, 0.01), "to the next step, 3 m off, not all the way: ${hint.text}")
        hint = cov.hint(from(2.4), hold)
        assertTrue(hint.kind == Hint.Kind.SHOOT && "on the way in" in hint.text)
        cov.addShot(from(2.4))
        hint = cov.hint(from(2.4), hold)
        assertTrue(hold.rungs == setOf(1, 2) && hint.kind == Hint.Kind.CLOSER && TestWorld.near(hint.moveM, 1.5, 0.01), "and then all the way: ${hint.text}")
        // going straight in isn't held up: the steps are wanted, not needed
        val straight = Coverage(cov.plan, TestWorld.guide())
        val h = assertNotNull(straight.state("h0"))
        for (k in listOf(-2, -1, 0, 1, 2)) { val a = k * 20 * TestWorld.rad; straight.addShot(TestWorld.look(Vec3(-0.5 + 1.1 * sin(a), 1.0, 1.1 * cos(a)), Vec3(-0.5, 1.0, 0.0))) }
        assertTrue(straight.done(h) && h.rungs.isEmpty())
        // with no earlier photos of it, the ladder goes up to 8 mm a pixel
        val unseen = Coverage(cov.plan.let { p -> p.copy(targets = p.targets.map { if (it.isHold) it.copy(haveGsd = null, haveViews = 0) else it }) }, null)
        assertEquals(4, unseen.rungCount(assertNotNull(unseen.state("h0"))))
    }

    /** A photo is taken by itself only where it'd count for something: not of a hold hidden behind a flake, again and again. */
    @Test fun noGainFromWhatsHidden() {
        val wall = TestWorld.guide()
        val n = wall.vertices
        val flake = floatArrayOf(-0.7f, 0.8f, 0.6f, -0.3f, 0.8f, 0.6f, -0.3f, 1.2f, 0.6f, -0.7f, 1.2f, 0.6f)     // in front of h0
        val guide = GuideMesh(wall.positions + flake, wall.indices + intArrayOf(n, n + 1, n + 2, n, n + 2, n + 3),
            wall.patch + intArrayOf(GuideMesh.NO_PATCH, GuideMesh.NO_PATCH), wall.gsd + floatArrayOf(0f, 0f), wall.views + intArrayOf(0, 0), wall.patches)
        val cov = Coverage(TestWorld.plan(), guide).apply { scope = Scope(minPrio = 3) }
        val hold = assertNotNull(cov.state("h0"))
        val behind = TestWorld.look(Vec3(-0.5, 1.0, 1.1), Vec3(-0.5, 1.0, 0.0))
        assertTrue(cov.see(behind, hold, hidden = false) != null && cov.see(behind, hold) == null)
        repeat(3) { assertTrue(cov.gain(behind) == 0 && cov.addShot(behind).isEmpty(), "held still there, nothing to take") }
        val a = 30 * TestWorld.rad
        val beside = TestWorld.look(Vec3(-0.5 + 1.1 * sin(a), 1.0, 1.1 * cos(a)), Vec3(-0.5, 1.0, 0.0))
        assertTrue(cov.gain(beside, enough = 1) == 1 && "h0" in cov.addShot(beside), "seen past it, from the side")
    }

    @Test fun coverageOfAPlan() {
        val cov = Coverage(TestWorld.plan(), TestWorld.guide())
        val hold = assertNotNull(cov.state("h0"))
        assertTrue(near(assertNotNull(cov.needGsdM(hold)), 0.0005, 1e-9) && !cov.done(hold) && cov.goodViews(hold) == 0, "2.5 mm a pixel so far: none of its views count")
        // from 4 units (5 m) off: seen, at 5 m / 3000 = 1.7 mm a pixel: too coarse to count for a hold, fine for the rock
        val far = TestWorld.look(Vec3(-0.5, 1.0, 4.0), Vec3(-0.5, 1.0, 0.0))
        assertTrue(near(assertNotNull(cov.see(far, hold)).gsdM, 5.0 / 3000, 1e-6))
        assertNull(cov.see(TestWorld.look(Vec3(-0.5, 1.0, -4.0), Vec3(-0.5, 1.0, 0.0)), hold), "from behind")
        assertNull(cov.see(TestWorld.look(Vec3(-0.5, 1.0, 4.0), Vec3(9.0, 1.0, 0.0)), hold), "out of frame")
        assertEquals(Hint.Kind.CLOSER, cov.hint(far, hold).kind)
        assertTrue(cov.addShot(far).any { it.startsWith("p") } && "h0" !in cov.addShot(far).filter { cov.goodViews(hold) > 0 })
        // close: 1.1 units (1.4 m) off is 0.46 mm a pixel
        val close = TestWorld.look(Vec3(-0.5, 1.0, 1.1), Vec3(-0.5, 1.0, 0.0))
        assertTrue(cov.gain(close) > 0 && "h0" in cov.addShot(close) && cov.goodViews(hold) == 1)
        assertEquals(Hint.Kind.ANGLE, cov.hint(close, hold).kind, "the same direction again adds nothing")
        assertEquals(0, cov.addShot(close).count { it == "h0" })
        for (k in listOf(-2, -1, 1, 2)) {
            val a = k * 20 * TestWorld.rad
            cov.addShot(TestWorld.look(Vec3(-0.5 + 1.1 * sin(a), 1.0, 1.1 * cos(a)), Vec3(-0.5, 1.0, 0.0)))
        }
        assertTrue(cov.done(hold) && cov.level(hold) == Coverage.LEVEL_DONE, "four directions, finely enough")
        val p = cov.progress()
        assertTrue(p.total == 9 && p.holds == 2 && p.holdsDone == 1 && !p.finished, "$p")      // 6 patches on the climb, 2 holds, the edge
        cov.scope = Scope(minPrio = 1)
        assertEquals(15, cov.progress().total)
        cov.scope = Scope(climbs = setOf("nope"))
        assertEquals(0, cov.progress().total)
        // a hold 6 m up can't be had at half a millimetre from the ground: what a phone held up can do is asked instead
        val high = Coverage(TestWorld.plan().let { it.copy(targets = it.targets + Target("h9", "hold", listOf(0.0, 4.8, 0.0), listOf(0.0, 0.0, 1.0), 0.1, prio = 3)) }, null)
        assertTrue(assertNotNull(high.needGsdM(assertNotNull(high.state("h9")))) > 0.001)
        assertEquals(12, cov.patchLevels().size)
    }

    /** Someone doing what the hints say, until it's done. */
    @Test fun followingTheHints() {
        val s = session()
        val cov = assertNotNull(s.coverage)
        var at = truth.apply(Vec3(0.0, 1.5, 4.0))
        var aim = truth.apply(Vec3(0.0, 1.5, 0.0))
        var t = 0.0
        var steps = 0
        val kinds = HashSet<Hint.Kind>()
        var out = s.frame(FrameIn(TestWorld.look(at, aim), 0.0, 0.004, true, t))
        while (!out.progress.finished && steps < 400) {
            steps++; t += 1.0
            val pose = TestWorld.look(at, aim)
            out = s.frame(FrameIn(pose, 0.0, 0.004, true, t))
            kinds.add(out.hint.kind)
            if (out.shoot) { assertTrue(take(s, pose, t).kept); continue }
            val target = out.hint.targetId?.let { cov.state(it) } ?: break
            val p = truth.apply(target.target.point); val n = truth.dir(target.target.normal)
            val side = ((aim - at).unit() cross Vec3.UP).unit()
            when (out.hint.kind) {
                Hint.Kind.TURN -> aim = p
                Hint.Kind.CLOSER -> { aim = p; at += (p - at).unit() * (out.hint.moveM + 0.05) }
                Hint.Kind.BACK -> at -= (p - at).unit() * 0.2
                Hint.Kind.FACE -> { at = p + n * at.distance(p); aim = p }
                Hint.Kind.ANGLE, Hint.Kind.EDGE -> { at += side * (if (out.hint.kind == Hint.Kind.EDGE) 0.6 else out.hint.moveM); aim = p }
                Hint.Kind.SHOOT -> {}       // standing still, until the phone has settled
                Hint.Kind.GO -> { at = p; aim = p + n }        // to where an earlier photo was taken, looking as it did
                Hint.Kind.NONE -> { at += side * 0.3; aim = p }
                Hint.Kind.DONE -> break
            }
        }
        val p = s.coverage!!.progress()
        assertTrue(p.finished && p.holdsDone == 2, "done in $steps steps: $p; hints $kinds")
        assertTrue(s.shotCount in 8..60, "${s.shotCount} photos")
        assertTrue(Hint.Kind.CLOSER in kinds && Hint.Kind.ANGLE in kinds, "it asked to come closer and for other angles: $kinds")
        assertEquals(Hint.Kind.DONE, s.frame(FrameIn(TestWorld.look(at, aim), 0.0, 0.004, true, t + 1)).hint.kind)
        assertTrue(s.frame(FrameIn(TestWorld.look(at, aim), 0.0, 0.004, true, t + 1.5)).steadyS >= Steadiness.STRICT.dwellS, "still counted when done, for Take")
        val rec = s.record(900.0)
        assertTrue(rec.mode == "plan" && rec.mesh == "abc" && rec.shots.size == s.shotCount && rec.progress!!.done == p.done)
        assertTrue(near(rec.fit!!.scale, 1.25, 1e-6) && rec.fit!!.taps == 2 && rec.json().contains("\"tilt_deg\""))
        assertTrue(s.markers().count { it.kind == "hold" && it.level == Coverage.LEVEL_DONE } == 2)
    }

    @Test fun photosJudged() {
        val s = session()
        val pose = TestWorld.look(truth.apply(Vec3(-0.5, 1.0, 1.1)), truth.apply(Vec3(-0.5, 1.0, 0.0)))
        val unlined = CaptureSession(TestWorld.plan(), TestWorld.guide(), "t2", "test", "phone", 0.0)
        assertTrue("Line the mesh up" in unlined.frame(FrameIn(pose, 0.0, 0.004, true, 0.0)).hint.text)
        assertTrue(!s.frame(FrameIn(pose, 0.0, 0.004, false, 0.0)).shoot, "not while it's lost")
        assertTrue(!s.frame(FrameIn(pose, 0.0, 0.004, true, 0.8)).shoot, "nor the moment it's still: it waits to see it stay so")
        assertTrue(s.frame(FrameIn(pose, 0.0, 0.004, true, 0.8 + Steadiness.STRICT.dwellS)).shoot)
        assertTrue(!s.frame(FrameIn(pose, 0.5, 0.004, true, 2.0)).shoot, "nor while it's turning: 6 pixels of blur")
        val moved = TestWorld.look(pose.centre + Vec3(0.5, 0.0, 0.0), truth.apply(Vec3(-0.5, 1.0, 0.0)))
        assertTrue(!s.frame(FrameIn(moved, 0.0, 0.004, true, 2.1)).shoot, "nor while it's moving: half a metre in a tenth of a second")
        s.frame(FrameIn(pose, 0.0, 0.004, true, 2.5)); s.frame(FrameIn(pose, 0.0, 0.004, true, 2.9))      // back, and still
        val good = take(s, pose, 3.0)
        assertTrue(good.kept && "h0" in good.helped && good.userComment.startsWith("BMSH1:{") && good.record.name == "cap_t1_001.jpg")
        for (key in listOf("\"down\":[", "\"down_src\":\"ar\"", "\"ar\":{\"s\":\"ar1\",\"p\":[", "\"gps\":{\"lat\":34.01,\"lng\":-116.16", "\"acc\":3.0", "\"k\":{\"fx\":3000.0", "\"heading\":120.0", "\"q\":{"))
            assertTrue(key in good.userComment, "$key in ${good.userComment}")
        val blob = good.record.blob
        assertTrue(near(Vec3.of(blob.down!!), Vec3(0.0, 1.0, 0.0), 1e-6), "held level, down is down the picture")
        assertTrue(near(Vec3.of(blob.downAcc!!), Vec3(1.0, 0.0, 0.0), 1e-6), "(the made-up accelerometer says the phone was upright)")
        assertTrue(!s.frame(FrameIn(pose, 0.0, 0.004, true, 3.2)).shoot, "not again at once")
        assertTrue(!s.frame(FrameIn(pose, 0.0, 0.004, true, 9.0)).shoot, "nor from the same place: nothing to gain")
        s.frame(FrameIn(moved, 0.0, 0.004, true, 9.5)); s.frame(FrameIn(moved, 0.0, 0.004, true, 9.9))
        val soft = take(s, moved, 10.0, ImageStats(0.05, 8.0, 0.0, 0.0, 120.0))
        assertTrue(!soft.kept && soft.helped.isEmpty() && soft.why.single().contains("soft") && soft.record.name == "cap_t1_002.jpg")
        val turning = take(s, moved, 11.0, gyro = 0.6)
        assertTrue(!turning.kept && turning.why.any { "moving" in it })
        assertEquals(1, s.shotCount)
        assertEquals(3, s.record(20.0).shots.size)
        s.skipCurrent("out of reach")
        assertTrue(s.record(20.0).skipped.isEmpty() || s.record(20.0).skipped.values.all { it == "out of reach" })
    }

    @Test fun strictTurning() {
        val s = session()
        val pose = TestWorld.look(truth.apply(Vec3(-0.5, 1.0, 1.1)), truth.apply(Vec3(-0.5, 1.0, 0.0)))
        // 0.2 rad/s through 1/1000 s at 3000 pixels is 0.6 pixels of smear, within Strict's one: but the picture is
        // bent as it's read out, so no photo takes itself however long that lasts, until the phone turns slower
        assertTrue(!s.frame(FrameIn(pose, 0.2, 0.001, true, 1.0)).steady && !s.frame(FrameIn(pose, 0.2, 0.001, true, 1.6)).steady)
        assertTrue(s.frame(FrameIn(pose, 0.08, 0.001, true, 1.7)).steadyS == 0.0)
        val slower = s.frame(FrameIn(pose, 0.08, 0.001, true, 1.7 + Steadiness.STRICT.dwellS))
        assertTrue(slower.steady && slower.shoot, slower.hint.text)
        // one taken while it turned so (by Take) isn't kept, with half as much again let by, as with smear
        assertTrue(take(s, pose, 3.0, gyro = 0.2, exposure = 0.001).why.single().contains("turning"))
        assertTrue(take(s, pose, 4.0, gyro = 0.12, exposure = 0.001).kept)
        s.steadiness = Steadiness.RELAXED
        assertTrue(take(s, pose, 5.0, gyro = 0.2, exposure = 0.001).kept, "Relaxed keeps by a photo's pixels alone")
    }

    @Test fun steadinessAndLight() {
        val s = session()
        val aim = truth.apply(Vec3(-0.5, 1.0, 0.0))
        val pose = TestWorld.look(truth.apply(Vec3(-0.5, 1.0, 1.1)), aim)
        // turning 0.08 rad/s through a 1/125 s shutter at 3000 pixels: 1.9 pixels. Too much for Strict however long
        // it lasts; Relaxed takes it at its first frame, though not 3 pixels; Off takes whatever
        assertTrue(!s.frame(FrameIn(pose, 0.08, 0.008, true, 1.0)).shoot && !s.frame(FrameIn(pose, 0.08, 0.008, true, 1.5)).shoot)
        s.steadiness = Steadiness.RELAXED
        assertTrue(!s.frame(FrameIn(pose, 0.125, 0.008, true, 1.6)).steady)
        val relaxed = s.frame(FrameIn(pose, 0.08, 0.008, true, 1.7))
        assertTrue(relaxed.steady && relaxed.shoot && "aking the photo" in relaxed.hint.text, relaxed.hint.text)
        // nor while it turns faster than 0.09 rad/s, though a short shutter makes little smear of it: 0.2 rad/s
        // through 1/1000 s is 0.6 pixels, and bends the picture as it's read out
        assertTrue(!s.frame(FrameIn(pose, 0.2, 0.001, true, 1.75)).steady)
        s.steadiness = Steadiness.OFF
        assertTrue(s.frame(FrameIn(pose, 0.5, 0.004, true, 1.8)).shoot)
        // a sharp photo the phone was turning for (3 pixels expected): only Strict goes by the expectation
        s.steadiness = Steadiness.STRICT
        assertTrue(take(s, pose, 2.0, gyro = 0.25).why.single().contains("moving"))
        s.steadiness = Steadiness.RELAXED
        assertTrue(take(s, pose, 3.0, gyro = 0.25).kept)
        assertTrue(!take(s, pose, 3.5, ImageStats(0.05, 8.0, 0.0, 0.0, 120.0), gyro = 0.25).kept, "one that's soft still isn't kept")
        s.steadiness = Steadiness.STRICT
        // how fast the phone was moving as the picture was taken counts, not how fast it is by the time it's judged
        val moved = TestWorld.look(pose.centre + Vec3(0.5, 0.0, 0.0), aim)
        s.frame(FrameIn(moved, 0.0, 0.004, true, 4.0)); s.frame(FrameIn(moved, 0.0, 0.004, true, 4.4)); s.frame(FrameIn(moved, 0.0, 0.004, true, 4.8))
        val still = s.speedNow
        val on = TestWorld.look(moved.centre + Vec3(0.3, 0.0, 0.0), aim)
        s.frame(FrameIn(on, 0.0, 0.004, true, 4.9))       // 0.3 m in a tenth of a second, after the picture
        assertTrue(still < 0.05 && s.speedNow > 0.5, "$still, ${s.speedNow}")
        val late = s.shot(ShotIn(moved, sensors(5.0), stats, 0.004, 80.0, 2.0, true, "ar1", 5.0, 1.7e9 + 5.0))
        assertTrue(late.why.any { "moving" in it } && late.speedAfterMS!! > 0.5, "without the picture's own speed, the speed as it's judged: ${late.why}")
        val timely = s.shot(ShotIn(moved, sensors(5.1), stats, 0.004, 80.0, 2.0, true, "ar1", 5.1, 1.7e9 + 5.1, speedMS = still))
        assertTrue(timely.kept && timely.smear!!.movePx < 0.2, "${timely.why}")
        // too bright in its middle: Auto takes no other from there, and says what would help; Take still can
        val there = TestWorld.look(pose.centre + Vec3(-0.6, 0.3, 0.0), aim)
        for (t in listOf(8.0, 8.4, 8.8)) s.frame(FrameIn(there, 0.0, 0.004, true, t))
        val glare = take(s, there, 9.0, ImageStats(1.0, 8.0, 0.3, 0.0, 200.0))
        assertTrue(!glare.kept && glare.why.single().contains("bright"), "${glare.why}")
        s.frame(FrameIn(there, 0.0, 0.004, true, 10.0))
        val again = s.frame(FrameIn(there, 0.0, 0.004, true, 10.5))
        assertTrue(!again.shoot && again.steady, "not by itself from the same view, though Take would")
        if (again.hint.kind == Hint.Kind.SHOOT) assertTrue("too bright from here" in again.hint.text.lowercase() && "Take" in again.hint.text, again.hint.text)
        // sky at its edges alone is no reason
        assertTrue(Quality.judge(ImageStats(1.0, 8.0, 0.2, 0.0, 150.0, clipHighMid = 0.01), 0.2).ok)
        // from somewhere else, it's asked for again
        val elsewhere = TestWorld.look(there.centre + Vec3(0.0, 0.3, 0.0), aim)
        s.frame(FrameIn(elsewhere, 0.0, 0.004, true, 12.0)); s.frame(FrameIn(elsewhere, 0.0, 0.004, true, 12.2))
        val after = s.frame(FrameIn(elsewhere, 0.0, 0.004, true, 12.6))
        assertTrue("from here" !in after.hint.text, after.hint.text)
        val back = s.frame(FrameIn(there, 0.0, 0.004, true, 14.0))
        assertTrue("from here" !in back.hint.text, "forgotten once the phone has moved on: ${back.hint.text}")
    }

    @Test fun tightenedInASession() {
        val s = session()
        val rnd = kotlin.random.Random(4)
        val pts = List(600) { truth.apply(Vec3(rnd.nextDouble(-2.0, 2.0), rnd.nextDouble(0.0, 3.0), rnd.nextDouble(-0.01, 0.01))) }
        val r = assertNotNull(s.refine(pts))
        assertTrue(r.rmsM < 0.03 && near(s.fit!!.scale, 1.25, 0.02) && near(s.coverage!!.metresPerUnit, s.fit!!.scale, 1e-12))
        assertTrue(near(assertNotNull(s.scaleAgainstServer()), 1.0, 0.02))
        assertNull(s.refine(pts.map { it + Vec3(5.0, 0.0, 0.0) }), "points nowhere near it leave the fit alone")
    }

    @Test fun slidingOffTheMesh() {
        val s = session()
        val start = assertNotNull(s.fit)
        assertTrue(!s.held, "taps are tightened")
        val worse = Registration.Refined(start.copy(shift = start.shift + Vec3(0.1, 0.0, 0.0)), 100, 0.03, on = 99, before = 100)
        assertNull(s.refineWith(start, worse), "a fit that leaves points that were on the mesh off it isn't taken")
        assertEquals(start, s.fit)
        assertNotNull(s.refineWith(start, worse.copy(on = 100)))
        s.located(start)
        assertTrue(s.held)
        s.clearTaps()
        assertTrue(!s.held)
    }

    @Test fun aRockWithNoMesh() {
        val s = CaptureSession(null, null, "t3", "test", "phone", 0.0)
        val mid = Vec3(1.0, 1.0, -3.0)
        assertTrue("Tap the middle" in s.frame(FrameIn(TestWorld.look(Vec3.ZERO, mid), 0.0, 0.004, true, 0.0)).hint.text)
        s.startOrbit(mid)
        val orbit = assertNotNull(s.orbit)
        for (k in 3..5) orbit.block(k)       // a quarter of it backs onto another rock
        var t = 1.0
        var a = 0.0
        var guard = 0
        while (!orbit.progress().finished && guard++ < 300) {
            val pose = TestWorld.look(mid + Vec3(3 * sin(a), 0.3, 3 * cos(a)), mid)
            s.frame(FrameIn(pose, 0.0, 0.004, true, t)); t += 1.0       // stepping there, then standing
            s.frame(FrameIn(pose, 0.0, 0.004, true, t)); t += 0.5
            val out = s.frame(FrameIn(pose, 0.0, 0.004, true, t)); t += 0.5
            if (out.shoot) { take(s, pose, t); continue }
            a += when (out.hint.kind) { Hint.Kind.FACE -> 0.2 * out.hint.turnX; else -> 0.11 }
        }
        val p = orbit.progress()
        assertTrue(p.finished && p.total == 9 && s.shotCount >= 18, "$p after ${s.shotCount} photos")
        assertTrue(orbit.ring.filterIndexed { i, _ -> i in 3..5 }.all { it.shots == 0 }, "nothing asked of the side marked out of reach")
        // a hold marked on it: wanted close, from four directions
        val spot = orbit.addSpot(mid + Vec3(0.0, 0.2, 1.0))
        assertTrue(!orbit.progress().finished)
        val far = TestWorld.look(mid + Vec3(0.0, 0.2, 4.0), spot.p)
        assertEquals(Hint.Kind.CLOSER, s.frame(FrameIn(far, 0.0, 0.004, true, t)).hint.kind)
        for (k in -2..2) {
            val pose = TestWorld.look(spot.p + Vec3(1.2 * sin(k * 0.35), 0.0, 1.2 * cos(k * 0.35)), spot.p)
            t += 1.0; s.frame(FrameIn(pose, 0.0, 0.004, true, t)); t += 1.0; s.frame(FrameIn(pose, 0.0, 0.004, true, t)); t += 0.1
            take(s, pose, t)
        }
        assertTrue(spot.done() && orbit.progress().finished && s.record(t).mode == "orbit")
        assertTrue(s.markers().single().level == Coverage.LEVEL_DONE)
    }

    /** Holds of sets their owners keep private: spots with no name, left out until they're asked for. */
    @Test fun privateHoldsWaitToBeAskedFor() {
        val base = TestWorld.plan()
        val plan = base.copy(targets = base.targets + Target("h2", "hold", listOf(0.0, 2.2, 0.0), listOf(0.0, 0.0, 1.0), 0.12, prio = 3, anon = true))
        val cov = Coverage(plan, TestWorld.guide())
        val quiet = cov.state("h2")!!
        assertTrue(!cov.inScope(quiet) && cov.progress().holds == 2 && cov.anonLeft() == 1)
        cov.scope = Scope(anon = true)
        assertTrue(cov.inScope(quiet) && cov.progress().holds == 3)
        // a flow asks once everything else is done, and only once
        val flow = CaptureFlow(CaptureSession(plan, TestWorld.guide(), "f9", "test", "a phone", 0.0))
        flow.more(false)
        assertEquals(1, flow.session.coverage!!.anonLeft()); assertTrue(!flow.session.anon)
        val keen = CaptureFlow(CaptureSession(plan, TestWorld.guide(), "f8", "test", "a phone", 0.0), anonFromStart = true)
        assertTrue(keen.session.anon && keen.session.coverage!!.scope.anon)
        val later = CaptureFlow(CaptureSession(plan, TestWorld.guide(), "f7", "test", "a phone", 0.0))
        later.more(true)
        assertTrue(later.session.anon && later.session.coverage!!.inScope(later.session.coverage!!.state("h2")!!))
        assertTrue(TERMS_VERSION >= 1 && "CC BY 4.0" in TERMS)
    }
}
