package sh.boulderme.core

import kotlin.math.hypot
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A gym climb's holds found by their colour: on a made-up wall with holds of a few colours, photographed from in front. */
class GymTest {
    private class Hold(val x: Double, val y: Double, val r: Double, val rgb: Int)
    private val wall = 0xB4B4AF
    private val yellow = 0xF0D020; private val blue = 0x2050C0; private val black = 0x202020
    private val orange = 0xF0A020      // amber: 19 degrees of hue from the yellow
    // the wall is the plane z = 0, facing +z; holds stand 4 cm out from it
    private val holds = listOf(Hold(-0.6, 1.0, 0.06, yellow), Hold(0.0, 1.6, 0.07, yellow), Hold(0.5, 2.3, 0.06, yellow), Hold(-0.2, 2.9, 0.08, yellow),
        Hold(0.3, 1.1, 0.06, blue), Hold(-0.5, 2.0, 0.07, blue), Hold(0.75, 1.7, 0.06, orange), Hold(-1.0, 1.5, 0.07, black))
    private val yellows = holds.filter { it.rgb == yellow }
    private val lens = Lens(500.0, 500.0, 320.0, 240.0, 640, 480)
    private val sharp = ImageStats(1.0, 8.0, 0.0, 0.0, 120.0)

    /** The wall as a camera sees it, at half its picture's size, with a tint over it all (a camera's white balance). */
    private fun picture(pose: CameraPose, tint: Int = 0): Picture {
        val w = lens.w / 2; val h = lens.h / 2
        val rgb = IntArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            val d = Gym.rayOf(pose, x * 2.0 + 1, y * 2.0 + 1)
            val t = -pose.centre.z / d.z
            val p = pose.centre + d * t
            val c = holds.firstOrNull { hypot(p.x - it.x, p.y - it.y) <= it.r }?.rgb ?: wall
            rgb[y * w + x] = if (tint == 0) c else (((c shr 16 and 0xff) + tint).coerceIn(0, 255) shl 16) or (c and 0xff00) or ((c and 0xff) - tint).coerceIn(0, 255)
        }
        return Picture.ofRgb(rgb, w, h, step = 2.0)
    }

    /** What the phone's tracking finds: a point on each hold, and the wall every 10 cm but where the holds are. */
    private val cloud: List<Vec3> = holds.map { Vec3(it.x, it.y, 0.04) } +
        (0 until 30).flatMap { i -> (0 until 40).map { j -> Vec3(-1.5 + 0.1 * i, 0.1 * j, 0.0) } }.filter { p -> holds.none { hypot(p.x - it.x, p.y - it.y) < 0.12 } }

    private fun at(x: Double) = TestWorld.look(Vec3(x, 1.5, 2.5), Vec3(x * 0.3, 1.9, 0.0), lens)

    @Test fun patchesOfOneColourAreFoundAndMatched() {
        val pose = at(0.0)
        val blobs = Blobs.find(picture(pose))
        // each hold in view is a patch, where it projects to; the wall isn't one
        for (hd in holds) {
            val p = pose.project(Vec3(hd.x, hd.y, 0.0)) ?: continue
            if (p.u !in 0.0..640.0 || p.v !in 0.0..480.0) continue
            assertTrue(blobs.any { hypot(it.u - p.u, it.v - p.v) < 8 }, "a patch at the hold at ${hd.x}, ${hd.y}: $blobs")
        }
        val first = blobs.minByOrNull { b -> pose.project(Vec3(-0.6, 1.0, 0.0))!!.let { hypot(b.u - it.u, b.v - it.v) } }!!
        val colour = HoldColour(first)
        assertEquals("yellow", colour.name)
        val matched = blobs.filter { colour.matches(it) }
        assertEquals(yellows.size, matched.size, "the yellow holds, not the orange, blue or black: $matched")
        // a warm tint over the whole picture (another white balance) changes nothing: the wall is grey again
        val tinted = Blobs.find(picture(pose, tint = 18)).filter { colour.matches(it) }
        assertEquals(yellows.size, tinted.size)
        // a black hold is found by how dark it is against the wall; grey wall alone never is
        val dark = blobs.minByOrNull { b -> pose.project(Vec3(-1.0, 1.5, 0.0))!!.let { hypot(b.u - it.u, b.v - it.v) } }!!
        assertEquals("black", HoldColour(dark).name)
        assertEquals(1, blobs.count { HoldColour(dark).matches(it) })
    }

    @Test fun aPictureFromTheCamerasYuvIsTurnedAsThePhotoIs() {
        // a picture 64 wide and 48 high, read out sideways, with a yellow square near its top left
        val w = 64; val h = 48
        val y = ByteArray(w * h); val uv = ByteArray(w * h / 2)
        fun yuv(rgb: Int): Triple<Int, Int, Int> {
            val r = rgb shr 16 and 0xff; val g = rgb shr 8 and 0xff; val b = rgb and 0xff
            val yy = 0.299 * r + 0.587 * g + 0.114 * b
            return Triple(yy.toInt(), ((b - yy) / 1.772 + 128).toInt(), ((r - yy) / 1.402 + 128).toInt())
        }
        for (row in 0 until h) for (col in 0 until w) {
            val c = if (col in 4..11 && row in 4..11) yellow else wall
            val (yy, u, v) = yuv(c)
            y[row * w + col] = yy.toByte()
            if (row % 2 == 0 && col % 2 == 0) { uv[(row / 2) * w + col] = v.toByte(); uv[(row / 2) * w + col + 1] = u.toByte() }      // NV21: V first
        }
        val p = Picture.ofYuv(y, w, uv, 0, w, w, h, vFirst = true, turn = 90, side = 64)
        assertEquals(48, p.w); assertEquals(64, p.h)
        val blob = assertNotNull(Blobs.find(p).singleOrNull(), "the square, alone")
        assertEquals("yellow", HoldColour(blob).name)
        // turned a quarter clockwise, the top left goes to the top right
        assertTrue(blob.u > 36 && blob.v < 12, "$blob")
    }

    @Test fun holdsOfTheColourArePlacedFromThePhotos() {
        val gym = Gym()
        val first = at(0.0)
        val tap = first.project(Vec3(-0.6, 1.0, 0.0))!!
        assertNotNull(gym.pick(picture(first), first, tap.u, tap.v, Vec3(-0.6, 1.0, 0.04), 1, add = false))
        assertEquals(1, gym.holds.size, "the one tapped, at once")
        // a tap on the wall itself picks nothing
        assertNull(Gym().pick(picture(first), first, 600.0, 470.0, null, 1, add = false))
        for ((i, x) in listOf(-0.8, -0.3, 0.3, 0.8).withIndex()) { val pose = at(x); gym.addPhoto("p$i", pose, 1, Blobs.find(picture(pose)), null, cloud) }
        assertEquals(yellows.size, gym.holds.size, "${gym.holds.map { it.p }}")
        for (hd in yellows) assertTrue(gym.holds.any { it.p.distance(Vec3(hd.x, hd.y, 0.04)) < 0.05 }, "a hold at ${hd.x}, ${hd.y}")
        assertTrue(gym.holds.all { it.rM in 0.04..0.12 }, "about their size: ${gym.holds.map { it.rM }}")
        // ids stay with their holds as more photos come
        val ids = gym.holds.associate { it.id to it.p }
        gym.addPhoto("p9", at(0.1), 1, Blobs.find(picture(at(0.1))), null, cloud)
        assertTrue(gym.holds.all { h -> ids[h.id]?.let { it.distance(h.p) < 0.03 } == true }, "the same ids")
        // narrowed, the colour still has its holds; widened a lot, orange counts too
        gym.narrow(); assertEquals(yellows.size, gym.holds.size)
        repeat(4) { gym.widen() }
        assertTrue(gym.holds.size > yellows.size, "the amber too, taken widely")
        repeat(2) { gym.narrow() }
        assertEquals(yellows.size, gym.holds.size)
        // one left out stays out
        val top = gym.holds.maxByOrNull { it.p.y }!!
        val eye = Vec3(0.0, 1.5, 2.5)
        assertEquals(top.id, gym.drop(eye, (top.p - eye).unit()))
        assertEquals(yellows.size - 1, gym.holds.size)
        assertNull(gym.drop(eye, (Vec3(1.4, 0.2, 0.0) - eye).unit()), "nothing near")
        // the record has its colour and holds
        // found holds are unchecked until kept; rejecting all leaves out only those, never the one tapped
        assertTrue(gym.unchecked.size == yellows.size - 2 && gym.holds.single { it.ok }.picked)
        gym.keep(listOf(gym.unchecked.first().id))
        assertEquals(yellows.size - 3, gym.unchecked.size)
        assertEquals(yellows.size - 3, gym.reject())
        assertTrue(gym.holds.size == 2 && gym.unchecked.isEmpty(), "${gym.holds.map { it.id to it.ok }}")
        val r = assertNotNull(gym.record())
        assertTrue(r.name == "yellow" && r.holds.size == 2 && r.rgb.startsWith("#") && r.colourBlobs > 0, "$r")
    }

    @Test fun holdsWithNoTrackedPointsAreFoundWhereThreePhotosAgree() {
        val gym = Gym()
        val first = at(0.0)
        val tap = first.project(Vec3(0.0, 1.6, 0.0))!!
        gym.pick(picture(first), first, tap.u, tap.v, null, 1, add = false)
        for ((i, x) in listOf(-0.9, -0.3, 0.3, 0.9).withIndex()) { val pose = at(x); gym.addPhoto("p$i", pose, 1, Blobs.find(picture(pose)), null, emptyList()) }
        for (hd in yellows) assertTrue(gym.holds.any { it.p.distance(Vec3(hd.x, hd.y, 0.0)) < 0.06 }, "a hold at ${hd.x}, ${hd.y}: ${gym.holds.map { it.p }}")
        assertEquals(yellows.size, gym.holds.size)
    }

    @Test fun aModelFindsHoldsTheWallsOwnColour() {
        // a blue hold on a blue wall: one patch with the wall to the colour finder, too big to be a hold
        val w = 80; val h = 60
        fun inHold(x: Int, y: Int) = hypot(x - 40.0, y - 30.0) <= 6
        val coarse = Picture.ofRgb(IntArray(w * h) { blue }, w, h, step = 4.0)
        assertEquals(0, Blobs.find(coarse).size)
        // the model says where the hold is: a patch of it alone, a hold whatever its colour
        assertEquals(3 * w * h, HoldModel.input(coarse).size)
        val seg = HoldSegmenter { _, fw, fh -> FloatArray(3 * fw * fh) { i -> val k = i / (fw * fh); val px = i % (fw * fh)
            if (k == HoldModel.HOLD) (if (inHold(px % fw, px / fw)) 2f else -2f) else 0f } }
        val found = assertNotNull(HoldModel.blobs(coarse, seg)).single()
        assertTrue(found.src == "model" && hypot(found.u - 40.5 * 4, found.v - 30.5 * 4) < 8 && found.areaPx in 80.0 * 16..140.0 * 16, "$found")
        assertNull(HoldModel.blobs(coarse) { _, _, _ -> null }, "a model that couldn't run")
    }

    @Test fun aHoldOutOfReachAsksForWhatAPhoneHeldUpCanDo() {
        val gym = Gym()
        gym.addPhoto("p", at(0.0), 1, emptyList(), null, emptyList())      // held at 1.5 m: the floor is about at 0
        assertEquals(Orbit.SPOT_GSD_M, gym.bestGsdM(Vec3(0.0, 1.0, 0.0), 1500.0))
        val high = gym.bestGsdM(Vec3(0.0, 4.2, 0.0), 1500.0)
        assertTrue(high > 3 * Orbit.SPOT_GSD_M && gym.high(Vec3(0.0, 4.2, 0.0)) && !gym.high(Vec3(0.0, 1.8, 0.0)), "$high")
    }

    @Test fun aWallIsWalkedAlongNotRound() {
        val o = Orbit(Vec3(0.0, 1.0, 0.0))
        o.blockBehind(Vec3(0.0, 1.5, 3.0))
        assertEquals(o.sectors, o.ring.size)
        assertTrue(!o.ring[o.sectorOf(Vec3(0.0, 1.0, 3.0))].blocked && !o.ring[o.sectorOf(Vec3(2.0, 1.0, 2.0))].blocked, "in front: open")
        assertTrue(o.ring[o.sectorOf(Vec3(0.0, 1.0, -3.0))].blocked && o.ring[o.sectorOf(Vec3(3.0, 1.0, -0.5))].blocked, "behind and beside: out of reach")
    }

    @Test fun aGymCaptureFindsItsHoldsAndAsksForThem() {
        val flow = CaptureFlow(CaptureSession(null, null, "g1", "test", "a phone", 0.0), gym = true)
        flow.skipLevel()
        var t = 0.0
        val first = at(0.0)
        assertTrue("Tap a hold" in flow.frame(first, true, 0.0, 0.004, t, 0).ui.text)
        for (p in cloud) flow.addPoint(p.x, p.y, p.z)
        // a tap on the wall: no colour there
        val wallSpot = Vec3(1.2, 0.3, 0.0)
        flow.tap(first.centre, (wallSpot - first.centre).unit(), { picture(first) to first }) { wallSpot }
        assertEquals(Phase.CENTRE, flow.phase)
        val spot = Vec3(-0.6, 1.0, 0.04)
        flow.tap(first.centre, (spot - first.centre).unit(), { picture(first) to first }) { spot }
        assertEquals(Phase.CAPTURE, flow.phase)
        var ui = flow.frame(first, true, 0.0, 0.004, t, 0).ui
        assertTrue(ui.gym?.name == "yellow" && ui.gym?.holds == 1, "${ui.gym}")
        fun take(pose: CameraPose) {
            flow.shutter()
            assertTrue((0 until 3).any { t += 0.5; flow.frame(pose, true, 0.0, 0.004, t, 0).shoot })
            flow.shot(ShotIn(pose, SensorSample(Vec3(0.0, 9.81, 0.0), Vec3.ZERO, magAccuracy = 0, t = t), sharp, 0.004, 80.0, 1.3, true, "a", t, 1.7e9 + t, blobs = Blobs.find(picture(pose))))
        }
        for (x in listOf(-0.8, -0.3, 0.3, 0.8)) take(at(x))
        ui = flow.frame(at(0.0), true, 0.0, 0.004, t + 0.1, 0).ui
        // those found, not tapped, are to check first: drawn grey, and not asked for until kept
        assertTrue(ui.gym?.holds == 1 && ui.gym?.unchecked == yellows.size - 1, "${ui.gym}")
        assertEquals(1, flow.session.orbit!!.spots.count { it.gym })
        assertEquals(yellows.size - 1, flow.session.markers().count { it.rgb != null && it.level == Coverage.LEVEL_OUT })
        val toCheck = flow.gymToCheck()
        assertTrue(toCheck.size == yellows.size - 1 && toCheck.all { it.found && it.how.startsWith("Found by its colour (yellow") && it.view != null }, "$toCheck")
        val no = flow.session.gym!!.unchecked.maxByOrNull { it.p.distance(Vec3(0.0, 1.6, 0.0)) }!!.id     // one away from the close-up below
        flow.gymCheck(toCheck.map { it.id } - no, listOf(no))
        ui = flow.frame(at(0.0), true, 0.0, 0.004, t + 0.1, 0).ui
        assertTrue(ui.gym?.holds == yellows.size - 1 && ui.gym?.unchecked == 0, "${ui.gym}")
        assertTrue(flow.session.gym!!.holds.none { it.id == no }, "the one rejected is left out")
        assertTrue(flow.session.record(99.0).let { r -> r.checked.toSet() == toCheck.map { it.id }.toSet() - no && HoldReview.unchecked(r).isEmpty() })
        assertTrue("compass" !in ui.sensors, "a gym capture doesn't ask for the compass to be calibrated: ${ui.sensors}")
        val spots = flow.session.orbit!!.spots.filter { it.gym }
        assertEquals(yellows.size - 1, spots.size)
        val markers = flow.session.markers().filter { it.rgb != null }
        assertTrue(markers.size == yellows.size - 1 && markers.all { it.rgb == flow.session.gym!!.colour!!.rgb }, "drawn in the climb's colour")
        // it asks for them close up, and one can be skipped
        val close = TestWorld.look(Vec3(0.0, 1.6, 0.6), Vec3(0.0, 1.6, 0.0), lens)
        ui = flow.frame(close, true, 0.0, 0.004, t + 0.2, 0).ui
        assertTrue("yellow hold" in ui.text && ui.canSkip, ui.text)
        flow.skip()
        assertTrue(flow.session.orbit!!.spots.count { it.skipped } == 1)
        // and they're sent as holds marked on the phone, with the climb's colour
        val record = flow.session.record(99.0)
        assertTrue(record.gym?.name == "yellow" && record.marked.count { it.id.startsWith("g") } == yellows.size - 1, "${record.marked}")
        assertTrue("\"e\":\"gym_photo\"" in flow.logText() && "\"e\":\"gym_pick\"" in flow.logText())
    }

    // ---- holds for the gym's library: every colour, from every side ----------------------------------------------------
    /** What a hold-finding model would give of a picture of the made-up wall: its patches that aren't wall. */
    private fun modelBlobs(p: Picture): List<Blob> = Blobs.find(p, BooleanArray(p.rgb.size) { p.rgb[it] != wall })
    private val lab = DoubleArray(3)
    private fun labOf(rgb: Int): List<Double> { Picture.rgbToLab((rgb shr 16 and 0xff).toDouble(), (rgb shr 8 and 0xff).toDouble(), (rgb and 0xff).toDouble(), lab); return lab.toList() }

    @Test fun withAModelEveryHoldCountsWhateverItsColour() {
        val gym = Gym().apply { all = true; useFinder(Gym.FINDER_MODEL) }
        for ((i, x) in listOf(-0.8, -0.3, 0.3, 0.8).withIndex()) { val pose = at(x); val pic = picture(pose); gym.addPhoto("p$i", pose, 1, Blobs.find(pic), modelBlobs(pic), cloud) }
        assertTrue(gym.holds.isEmpty() && !gym.others, "as it comes, only holds tapped count")
        gym.others = true
        assertEquals(holds.size, gym.holds.size, "all eight, with nothing tapped: ${gym.holds.map { it.p }}")
        for (hd in holds) {
            val found = assertNotNull(gym.holds.firstOrNull { it.p.distance(Vec3(hd.x, hd.y, 0.04)) < 0.05 }, "a hold at ${hd.x}, ${hd.y}")
            val (l, a, b) = assertNotNull(found.lab)
            val want = labOf(hd.rgb)
            assertTrue(HoldLibrary.alike(l, a, b, want[0], want[1], want[2]), "its own colour: $l $a $b for $want")
            assertTrue(found.normal?.let { angleDeg(it, Vec3(0.0, 0.0, 1.0)) < 8 } == true, "the wall faces +z there: ${found.normal}")
        }
        assertTrue(gym.unchecked.size == holds.size && "hold-finding model" in gym.how(gym.holds[0]))
        assertEquals("the blue hold", gym.called(gym.holds.minByOrNull { it.p.distance(Vec3(0.3, 1.1, 0.04)) }))
        // the colour finder alone: only holds of the colours tapped, as it can't tell a hold from a painted panel
        val byColour = Gym().apply { all = true; others = true }
        val first = at(0.0)
        for (spot in listOf(Vec3(-0.6, 1.0, 0.04), Vec3(0.3, 1.1, 0.04))) { val tap = first.project(spot)!!; assertNotNull(byColour.pick(picture(first), first, tap.u, tap.v, spot, 1, add = false)) }
        for ((i, x) in listOf(-0.8, -0.3, 0.3, 0.8).withIndex()) { val pose = at(x); byColour.addPhoto("p$i", pose, 1, Blobs.find(picture(pose)), null, cloud) }
        assertEquals(holds.count { it.rgb == yellow || it.rgb == blue }, byColour.holds.size, "the yellow and the blue: each tap adds its colour")
        val r = assertNotNull(byColour.record())
        assertTrue(r.all == 1 && r.tapped.size == 2 && r.holds.all { it.lab?.size == 3 } && r.library == null, "$r")
        // those found are sent only once kept: a capture of holds has no check of them later
        assertTrue(assertNotNull(gym.record()).let { it.name == Gym.ANY && it.all == 1 && it.others == 1 && it.tapped.isEmpty() && it.holds.isEmpty() })
        gym.keep()
        assertEquals(holds.size, gym.record()!!.holds.size)
    }

    @Test fun aSpotWantedFromEverySide() {
        val o = Orbit(Vec3(0.0, 1.5, 0.0))
        val s = o.addSpot(Vec3(0.0, 1.5, 0.0), "g1", gym = true)
        s.front = Vec3(0.0, 0.0, 1.0); s.sides = (Coverage.SIDE_FRONT..Coverage.SIDE_BELOW).toSet()
        val phone = Lens(1400.0, 1400.0, 540.0, 960.0, 1080, 1920)
        fun from(side: Int) = TestWorld.look(s.sideSpot(side, 0.4), s.p, phone)
        assertEquals(Coverage.SIDE_FRONT, s.sideOf(Vec3(0.1, 0.1, 1.0).unit()))
        assertEquals(Coverage.SIDE_LEFT, s.sideOf(Vec3(-1.0, 0.2, 1.0).unit())); assertEquals(Coverage.SIDE_RIGHT, s.sideOf(Vec3(1.0, 0.2, 1.0).unit()))
        assertEquals(Coverage.SIDE_ABOVE, s.sideOf(Vec3(0.2, 1.0, 1.0).unit())); assertEquals(Coverage.SIDE_BELOW, s.sideOf(Vec3(0.2, -1.0, 1.0).unit()))
        assertEquals(Hint.Kind.SHOOT, o.hint(from(Coverage.SIDE_FRONT)).kind)
        assertTrue("g1" in o.add(from(Coverage.SIDE_FRONT)) && !s.done())
        // straight on is had: now its left, with which way to move the phone
        val next = o.hint(from(Coverage.SIDE_FRONT))
        assertTrue(next.kind == Hint.Kind.ANGLE && "from its left" in next.text && "to the left" in next.text && next.turnX < -0.9, "$next")
        assertTrue("g1" !in o.add(from(Coverage.SIDE_FRONT)), "another from straight on adds nothing")
        assertEquals(Hint.Kind.SHOOT, o.hint(from(Coverage.SIDE_LEFT)).kind)
        assertEquals(Coverage.SIDE_LEFT, next.side, "the side it asks for, for Can't get that side")
        for (side in listOf(Coverage.SIDE_LEFT, Coverage.SIDE_RIGHT, Coverage.SIDE_ABOVE)) { assertTrue("g1" in o.add(from(side))); assertTrue(!s.done()) }
        val last = o.hint(from(Coverage.SIDE_ABOVE))
        assertTrue("from below" in last.text && "lower the phone" in last.text && last.turnY < -0.9, "$last")
        o.add(from(Coverage.SIDE_BELOW))
        assertTrue(s.done() && s.had.size == 5)
        // a side a phone can't get to isn't wanted; and with nothing saying which way the wall faces, it's as first seen close
        val t = o.addSpot(Vec3(1.0, 1.5, 0.0), "g2", gym = true)
        t.sides = setOf(Coverage.SIDE_FRONT, Coverage.SIDE_LEFT, Coverage.SIDE_RIGHT)
        val seen = TestWorld.look(t.p + Vec3(0.1, -0.1, 0.4), t.p, phone)
        o.add(seen)
        assertTrue(t.front?.let { angleDeg(it, (seen.centre - t.p).unit()) < 1e-6 } == true && t.had == setOf(Coverage.SIDE_FRONT))
        // from too far to see it finely, a view counts for no side
        val u = o.addSpot(Vec3(-1.0, 1.5, 0.0), "g3", gym = true)
        u.front = Vec3(0.0, 0.0, 1.0); u.sides = setOf(Coverage.SIDE_FRONT)
        o.add(TestWorld.look(u.p + Vec3(0.0, 0.0, 2.5), u.p, phone))
        assertTrue(u.had.isEmpty() && !u.done())
    }

    @Test fun aCaptureOfHoldsForTheLibrary() {
        val flow = CaptureFlow(CaptureSession(null, null, "h1", "test", "a phone", 0.0), holds = true)
        flow.gymModel = true
        assertTrue(flow.phase == Phase.CENTRE && flow.isHolds && flow.isGym && !flow.sceneryOn, "no turn on the spot, and no scenery")
        var t = 0.0
        val first = at(0.0)
        assertTrue("library" in flow.frame(first, true, 0.0, 0.004, t, 0).ui.text)
        for (p in cloud) flow.addPoint(p.x, p.y, p.z)
        val spot = Vec3(-0.6, 1.0, 0.04)
        flow.tap(first.centre, (spot - first.centre).unit(), { picture(first) to first }) { spot }
        assertEquals(Phase.CAPTURE, flow.phase)
        fun take(pose: CameraPose) {
            flow.shutter()
            assertTrue((0 until 8).any { t += 0.5; flow.frame(pose, true, 0.0, 0.004, t, 0).shoot }, "a photo, once the phone has held still there")
            val pic = picture(pose)
            flow.shot(ShotIn(pose, SensorSample(Vec3(0.0, 9.81, 0.0), Vec3.ZERO, magAccuracy = 0, t = t), sharp, 0.004, 80.0, 1.3, true, "a", t, 1.7e9 + t,
                blobs = Blobs.find(pic), modelBlobs = modelBlobs(pic)))
        }
        for (x in listOf(-0.8, -0.3, 0.3, 0.8)) take(at(x))
        val gym = flow.session.gym!!
        var ui = flow.frame(at(0.0), true, 0.0, 0.004, t + 0.1, 0).ui
        // as it comes: only the hold tapped, however many the model sees in the photos; and no stricter than relaxed
        assertTrue(gym.holds.size == 1 && gym.holds[0].picked && gym.unchecked.isEmpty(), "${gym.holds.map { it.p }}")
        assertTrue(ui.gym!!.let { it.all && !it.others && it.holds == 1 && it.unchecked == 0 && it.sides == 5 && "1 hold tapped: 0 of the 5 sides" in it.line() && it.othersLabel() == "Find others: off" }, "${ui.gym} ${ui.gym!!.line()}")
        assertEquals(Steadiness.RELAXED, ui.steadiness)
        assertTrue(flow.session.orbit!!.spotsOnly && ui.total == 5 && ui.done == 0, "its sides are all there is to do: ${ui.done}/${ui.total}")
        assertEquals(1, flow.session.record(98.0).let { it.marked.size + (it.gym!!.holds.size - 1) }, "and only it is sent")
        // Find others: every hold in the photos, of every colour, to check
        flow.gymOthers(true)
        assertEquals(holds.size, gym.holds.size, "every hold, of every colour")
        ui = flow.frame(at(0.0), true, 0.0, 0.004, t + 0.15, 0).ui
        assertTrue(ui.gym!!.let { it.all && it.others && it.holds == 1 && it.unchecked == holds.size - 1 && it.finder == Gym.FINDER_MODEL && it.library == -1 && it.libraryLine() == null }, "${ui.gym}")
        assertTrue(ui.gym!!.let { it.addLabel() == "Add a hold" && it.dropLabel() == "Not a hold" && "7 holds found to check" in it.uncheckedLine() && !it.colourMatters })
        assertEquals(1, flow.session.record(98.5).gym!!.holds.size, "those found and not kept aren't sent")
        flow.gymCheck(null, emptyList())
        val spots = flow.session.orbit!!.spots.filter { it.gym }
        assertEquals(holds.size, spots.size)
        // each within reach is wanted from every side; the wall's normal there is which way it faces
        val low = spots.minByOrNull { it.p.distance(Vec3(-0.6, 1.0, 0.04)) }!!
        assertTrue(low.sides.size == 5 && angleDeg(low.front!!, Vec3(0.0, 0.0, 1.0)) < 8, "${low.sides} ${low.front}")
        assertTrue(flow.session.markers().filter { it.rgb != null }.map { it.rgb }.toSet().size >= 3, "each ringed in its own colour")
        // close to one, it's asked for from its sides in turn
        val phone = Lens(1400.0, 1400.0, 540.0, 960.0, 1080, 1920)
        take(TestWorld.look(low.sideSpot(Coverage.SIDE_FRONT, 0.45), low.p, phone))
        ui = flow.frame(TestWorld.look(low.sideSpot(Coverage.SIDE_FRONT, 0.45), low.p, phone), true, 0.0, 0.004, t + 0.1, 0).ui
        assertTrue("from its left" in ui.text && "yellow hold" in ui.text, ui.text)
        assertTrue("Have it from straight on. Still wanted: its left, its right, above, below" in ui.target, ui.target)
        // a side that can't be had is left out: the one being asked for
        flow.blockSide()
        ui = flow.frame(TestWorld.look(low.sideSpot(Coverage.SIDE_FRONT, 0.45), low.p, phone), true, 0.0, 0.004, t + 0.2, 0).ui
        assertTrue("Left out" in ui.note && "its left" in ui.note && "its left" !in ui.target && "from its right" in ui.text, "${ui.note} / ${ui.target} / ${ui.text}")
        assertEquals(setOf(Coverage.SIDE_FRONT, Coverage.SIDE_RIGHT, Coverage.SIDE_ABOVE, Coverage.SIDE_BELOW), flow.session.orbit!!.spot(low.id)!!.sides)
        val sp = flow.session.orbit!!.spot(low.id)!!
        for (side in Coverage.SIDE_RIGHT..Coverage.SIDE_BELOW) repeat(Orbit.SIDE_PHOTOS) {
            assertTrue(side !in sp.had, "one photo doesn't make a side")
            take(TestWorld.look(sp.p + sp.nextView(side) * 0.45, sp.p, phone))
        }
        assertTrue(flow.session.orbit!!.spot(low.id)!!.done(), "${flow.session.orbit!!.spot(low.id)!!.had}")
        assertTrue("\"e\":\"drop_side\"" in flow.logText() && "\"side\":\"left\"" in flow.logText() && "\"e\":\"hold\"" in flow.logText() && "\"front_from\":\"wall\"" in flow.logText() &&
            "\"photo_side\":\"below\"" in flow.logText(), "what each photo did for each hold is in the log")
        // the gym's library, as the phone got it: the yellow holds look known (its colour, about its size); the rest are new
        val lib = HoldLibrary(LibraryPack(gym = "0a1b2c3d", holds = listOf(LibraryHold("aa11bb22", rM = 0.065, hM = 0.04, full = true, labs = listOf(labOf(yellow))),
            LibraryHold("cc33dd44", rM = 0.065, hM = 0.04, full = false, labs = listOf(labOf(blue))))))
        flow.gymLibrary(lib, "The Wall")
        ui = flow.frame(at(0.0), true, 0.0, 0.004, t + 0.2, 0).ui
        assertTrue(ui.gym!!.let { it.library == 2 && it.libraryFull == 1 && it.known == yellows.size && it.gymName == "The Wall" }, "${ui.gym}")
        assertTrue("The Wall's library: 2 holds, 1 known all round" in ui.gym!!.libraryLine()!!, ui.gym!!.libraryLine())
        assertEquals(holds.size, flow.session.orbit!!.spots.count { it.gym }, "all still asked for, until only new ones are wanted")
        flow.gymNewOnly(true)
        ui = flow.frame(at(0.0), true, 0.0, 0.004, t + 0.3, 0).ui
        val asked = flow.session.orbit!!.spots.filter { it.gym }
        assertTrue(asked.size == holds.size - yellows.size && ui.gym!!.newOnly && ui.gym!!.holds == asked.size && "the library knows, left" in ui.gym!!.line(), "${asked.size} ${ui.gym}")
        val rings = flow.session.markers().filter { it.rgb != null }
        assertEquals(asked.size, rings.count { it.rgb == Gym.NEW_RGB && it.level != Coverage.LEVEL_OUT }, "new ones in the one colour that says so")
        assertEquals(yellows.size, rings.count { m -> m.rgb != Gym.NEW_RGB && m.level == Coverage.LEVEL_OUT && gym.unchecked.none { it.id == m.id } }, "known ones faint, in their own")
        flow.gymNewOnly(false)
        assertEquals(holds.size, flow.session.orbit!!.spots.count { it.gym })
        // sent as a capture of holds: no turn on the spot in it, each hold with its colour and what it was taken to be
        val record = flow.session.record(99.0)
        assertTrue(record.mode == "holds" && record.v == 11 && record.levels.isEmpty() && record.shots.all { it.blob.downSrc != "turn" }, record.mode)
        val g = assertNotNull(record.gym)
        assertTrue(g.all == 1 && g.name == "yellow" && g.library == RecordLibrary("0a1b2c3d", 2, 1, null) && g.holds.size == holds.size, "$g")
        assertTrue(g.holds.count { it.lib == "aa11bb22" } == yellows.size && g.holds.all { it.lab != null })
        // and what the capture got of each: the sides it has of those wanted, and what said which way it faces
        val sent = g.holds.minByOrNull { Vec3.of(it.p).distance(low.p) }!!
        assertTrue(sent.sides == listOf("front", "right", "above", "below") && sent.sidesOf == sent.sides && sent.sidesOut == listOf("left") && sent.frontFrom == "wall" && sent.front?.size == 3 && (sent.views ?: 0) >= 4 &&
            (sent.gsdMm ?: 9.0) < 0.5, "$sent")
        assertTrue(g.others == 1)
        assertTrue("\"mode\":\"holds\"" in flow.logText() && "\"e\":\"gym_library\"" in flow.logText() && "\"e\":\"gym_new_only\"" in flow.logText())
        assertTrue("compass" !in ui.sensors)
    }

    @Test fun aHoldTappedFromAcrossTheRoomIsPutWhereItsRayMeetsTheTrackedPoints() {
        val flow = CaptureFlow(CaptureSession(null, null, "h2", "test", "a phone", 0.0), holds = true)
        var t = 0.0
        val first = at(0.0)
        flow.frame(first, true, 0.0, 0.004, t, 0)
        for (p in cloud) flow.addPoint(p.x, p.y, p.z)
        // the tap meets the world half a metre behind the hold (as the phone guessed on the first real capture, from 4.3 m)
        val spot = Vec3(-0.6, 1.0, 0.04)
        val along = (spot - first.centre).unit()
        flow.tap(first.centre, along, { picture(first) to first }) { spot + along * 0.5 }
        val hold = { flow.session.gym!!.holds.single() }
        assertTrue(hold().p.distance(spot) > 0.45, "with no points on it yet, where the tap said")
        assertTrue(flow.session.orbit!!.spot(hold().id)!!.p.distance(spot) > 0.45)
        // walking up to it, the phone tracks points on the hold: within the second, it's put there, and so is what's asked for
        for (dx in listOf(-0.03, 0.03)) for (dy in listOf(-0.03, 0.0, 0.03)) flow.addPoint(spot.x + dx, spot.y + dy, 0.04)
        for (i in 0 until 4) { t += 0.4; flow.frame(first, true, 0.0, 0.004, t, 0) }
        assertTrue(hold().p.distance(spot) < 0.05 && hold().id == "g1" && hold().picked, "${hold().p}")
        assertTrue(flow.session.orbit!!.spot("g1")!!.p.distance(spot) < 0.05)
        assertTrue(Regex("\"e\":\"hold\",\"id\":\"g1\",\"p\":\"-0\\.6\\d* ").containsMatchIn(flow.logText()), flow.logText().lines().filter { "\"hold\"" in it }.joinToString("\n"))
        // its size is the patch tapped's, for how far off it now is; and a second hold tapped is another, with its own colour's name
        assertTrue(hold().rM in 0.04..0.09, "${hold().rM}")
        flow.gymTap("add")
        val other = Vec3(0.3, 1.1, 0.04)
        flow.tap(first.centre, (other - first.centre).unit(), { picture(first) to first }) { other }
        val both = flow.session.gym!!.holds
        assertTrue(both.size == 2 && both.all { it.picked } && both.map { it.id }.toSet() == setOf("g1", "g2"), "${both.map { it.id to it.p }}")
        assertEquals(setOf("the yellow hold", "the blue hold"), both.map { flow.session.gym!!.called(it) }.toSet())
        assertEquals(2, flow.session.orbit!!.spots.count { it.gym && it.sides.size == 5 }, "each asked for from its sides")
        // Not a hold, then a tap on one: it's gone, tap and all, and the tracked points don't bring it back; tapped again, it's one again
        flow.gymTap("drop")
        flow.tap(first.centre, (other - first.centre).unit(), { picture(first) to first }) { other }
        for (i in 0 until 4) { t += 0.4; flow.frame(first, true, 0.0, 0.004, t, 0) }
        assertEquals(listOf("g1"), flow.session.gym!!.holds.map { it.id })
        assertEquals(1, flow.session.orbit!!.spots.count { it.gym })
        flow.gymTap("add")
        flow.tap(first.centre, (other - first.centre).unit(), { picture(first) to first }) { other }
        assertEquals(setOf("g1", "g3"), flow.session.gym!!.holds.map { it.id }.toSet())
    }

    @Test fun holdsAloneAreAskedForWithNothingToWalkRound() {
        val phone = Lens(1400.0, 1400.0, 540.0, 960.0, 1080, 1920)
        val o = Orbit(Vec3(0.0, 1.5, 0.0), spotsOnly = true)
        assertTrue(o.rings.isNotEmpty() && o.hint(TestWorld.look(Vec3(0.0, 1.5, 3.0), Vec3(0.0, 1.5, 0.0), phone)).let { it.kind == Hint.Kind.DONE && "Tap a hold" in it.text })
        val s = o.addSpot(Vec3(0.0, 1.5, 0.0), "g1", gym = true)
        s.front = Vec3(0.0, 0.0, 1.0); s.sides = (Coverage.SIDE_FRONT..Coverage.SIDE_BELOW).toSet(); s.rM = 0.11; s.needGsdM = 0.4 / 1400
        assertEquals(Progress(5, 0, 0, 1, 0), o.progress())
        // on the way in: a photo wherever it's seen from somewhere new, from up to a few times as far as is close
        val far = TestWorld.look(Vec3(0.0, 1.5, 3.0), s.p, phone)
        assertTrue(!o.useful(far) && o.hint(far).let { it.kind == Hint.Kind.CLOSER && "closer" in it.text }, "from across the room, nothing yet")
        val nearer = TestWorld.look(Vec3(0.0, 1.5, 1.4), s.p, phone)
        assertTrue(o.useful(nearer) && "g1" in o.add(nearer) && s.views.size == 1 && s.had.isEmpty(), "a photo on the way in counts for no side")
        assertTrue(!o.useful(nearer), "another from the same place adds nothing")
        assertTrue(o.useful(TestWorld.look(Vec3(0.0, 1.5, 0.9), s.p, phone)), "from half as far again nearer, it does")
        assertTrue(o.useful(TestWorld.look(Vec3(0.4, 1.5, 1.35), s.p, phone)), "and from 16 degrees round")
        // from 55 cm on its right, before any photo from straight on: none is taken (it couldn't join up with anything
        // yet), and straight on is asked for, saying both ways to move where both are worth a step
        val close = TestWorld.look(s.sideSpot(Coverage.SIDE_RIGHT, 0.55), s.p, phone)
        val next = o.hint(close)
        assertTrue(!o.useful(close) && next.kind == Hint.Kind.ANGLE && next.side == Coverage.SIDE_FRONT && "straight on" in next.text && "to the left" in next.text, "$next")
        val high = TestWorld.look(s.p + (s.sideSpot(Coverage.SIDE_RIGHT, 1.0) - s.p + Vec3(0.0, 0.45, 0.0)).unit() * 0.5, s.p, phone)
        assertTrue(o.hint(high).text.let { "to the left and" in it && "down" in it }, o.hint(high).text)
        // straight on, from 55 cm (inside one and a half times what's finest), it isn't asked to be nearer: a photo there counts
        val straight = TestWorld.look(s.sideSpot(Coverage.SIDE_FRONT, 0.55), s.p, phone)
        assertEquals(Hint.Kind.SHOOT, o.hint(straight).kind)
        o.add(straight)
        assertTrue(s.had == setOf(Coverage.SIDE_FRONT) && s.close.size == 1, "${s.had}")
        assertTrue(o.useful(close), "then a side's photo joins up with it, and is taken")
        // a big hold is looked at while any of it is in the picture, not only its middle
        val beside = TestWorld.look(s.sideSpot(Coverage.SIDE_FRONT, 0.4), s.p + Vec3(0.2, 0.0, 0.0), phone)
        assertTrue(beside.project(s.p)!!.u < 0 && o.hint(beside).targetId == "g1", "${beside.project(s.p)}")
        // a side that can't be had is dropped, and then isn't counted; the last one can't be
        assertTrue(o.dropSide("g1", Coverage.SIDE_BELOW) && !o.dropSide("g1", Coverage.SIDE_BELOW) && s.sides.size == 4)
        assertEquals(Progress(4, 1, 0, 1, 0), o.progress())
        // followed from there, its hints end with every side had, each photo it asks for one that counts
        var shots = 1; var at = close
        while (!s.done() && shots < 20) {
            val h = o.hint(at)
            if (h.kind != Hint.Kind.SHOOT) { val k = s.sides.filter { it !in s.had }.maxByOrNull { (s.nextView(it) dot (at.centre - s.p).unit()) - 1e-6 * it }!!
                assertEquals(k, h.side, "$h"); at = TestWorld.look(s.p + s.nextView(k) * 0.5, s.p, phone) }
            assertEquals(Hint.Kind.SHOOT, o.hint(at).kind, "${o.hint(at)}")
            assertTrue("g1" in o.add(at)); shots++
        }
        assertTrue(shots in 8..12, "$shots photos for four sides")
        for (v in s.close) assertTrue(s.close.any { it !== v && angleDeg(it, v) <= Orbit.LINK_DEG }, "each overlaps with another")
        assertTrue(s.done() && o.progress() == Progress(4, 4, 0, 1, 1) && "Done" in o.hint(close).text, "${o.progress()}")
        // with another to do out of the picture: which way to point the camera, never "at the rock"
        val t = o.addSpot(Vec3(2.5, 1.5, 0.0), "g2", gym = true)
        t.sides = setOf(Coverage.SIDE_FRONT); t.front = Vec3(0.0, 0.0, 1.0)
        val away = o.hint(TestWorld.look(s.sideSpot(Coverage.SIDE_FRONT, 0.4), s.p, phone))
        assertTrue(away.kind == Hint.Kind.TURN && away.targetId == "g2" && "rock" !in away.text, "$away")
    }

    @Test fun aSideTakesPhotosThatJoinUp() {
        val phone = Lens(1400.0, 1400.0, 540.0, 960.0, 1080, 1920)
        val o = Orbit(Vec3(0.0, 1.5, 0.0), spotsOnly = true)
        val s = o.addSpot(Vec3(0.0, 1.5, 0.0), "g1", gym = true)
        s.front = Vec3(0.0, 0.0, 1.0); s.sides = (Coverage.SIDE_FRONT..Coverage.SIDE_BELOW).toSet(); s.rM = 0.1; s.needGsdM = 0.0005
        fun below(deg: Double) = (deg * kotlin.math.PI / 180).let { TestWorld.look(s.p + Vec3(0.0, -kotlin.math.sin(it), kotlin.math.cos(it)) * 0.6, s.p, phone) }
        o.add(below(0.0))
        assertEquals(setOf(Coverage.SIDE_FRONT), s.had)
        // the first real capture's: from below in jumps too big to overlap
        for (d in listOf(49.0, 68.0, 84.0)) o.add(below(d))
        assertTrue(Coverage.SIDE_BELOW !in s.had && s.linked().size == 1, "${s.had}")
        // it asks for what's between, and that's what makes it a side
        val next = s.nextView(Coverage.SIDE_BELOW)
        assertTrue(angleDeg(next, s.front!!) in 14.0..25.0 && angleDeg(next, s.close[1]) < 49, "${angleDeg(next, s.front!!)}")
        assertTrue(o.useful(below(25.0)) && "from below" in o.hint(below(60.0)).text, o.hint(below(60.0)).text)
        o.add(below(25.0))
        assertTrue(Coverage.SIDE_BELOW in s.had, "25, 49, 68 and 84 round, each within reach of the next: ${s.had}")
        // too near to have the hold in the picture: back
        s.rM = 0.25
        val near = TestWorld.look(s.p + Vec3(-0.3, 0.0, 0.0) + Vec3(0.0, 0.0, 0.3), s.p, phone)
        assertTrue(o.hint(near).let { it.kind == Hint.Kind.BACK && "Move back" in it.text } && near.centre.let { c -> o.add(near); s.close.none { angleDeg(it, (c - s.p)) < 1 } }, "${o.hint(near)}")
    }

    @Test fun onlyNewHoldsOfAClimbAreAskedForFromEverySide() {
        val flow = CaptureFlow(CaptureSession(null, null, "g2", "test", "a phone", 0.0), gym = true)
        assertEquals(Phase.LEVEL, flow.phase, "a climb's capture still finds which way is down")
        flow.skipLevel()
        var t = 0.0
        val first = at(0.0)
        flow.frame(first, true, 0.0, 0.004, t, 0)
        for (p in cloud) flow.addPoint(p.x, p.y, p.z)
        val spot = Vec3(-0.6, 1.0, 0.04)
        flow.tap(first.centre, (spot - first.centre).unit(), { picture(first) to first }) { spot }
        for (x in listOf(-0.8, -0.3, 0.3, 0.8)) {
            val pose = at(x)
            flow.shutter()
            assertTrue((0 until 3).any { t += 0.5; flow.frame(pose, true, 0.0, 0.004, t, 0).shoot })
            flow.shot(ShotIn(pose, SensorSample(Vec3(0.0, 9.81, 0.0), Vec3.ZERO, magAccuracy = 0, t = t), sharp, 0.004, 80.0, 1.3, true, "a", t, 1.7e9 + t, blobs = Blobs.find(picture(pose))))
        }
        flow.gymCheck(null, emptyList())
        val spots = { flow.session.orbit!!.spots.filter { it.gym } }
        assertTrue(spots().size == yellows.size && spots().all { it.sides.isEmpty() }, "as ever: four views of each will do")
        flow.gymNewOnly(true)
        assertTrue(spots().size == yellows.size && spots().all { it.sides.isEmpty() } && "no library" in flow.frame(first, true, 0.0, 0.004, t + 0.1, 0).ui.note, "with no library, nothing changes")
        // a library that knows only bigger yellow holds: these are new to it, and wanted from every side
        flow.gymLibrary(HoldLibrary(LibraryPack(gym = "0a1b2c3d", holds = listOf(LibraryHold("aa11bb22", rM = 0.2, hM = 0.1, full = true, labs = listOf(labOf(yellow)))))))
        // those a phone can get all round, from every side; one too high for that, from the sides it can; one out of reach, as ever
        assertTrue(spots().size == yellows.size && spots().count { it.sides.size == 5 } == 2 && spots().count { it.sides.isEmpty() } == 1, "${spots().map { it.p.y to it.sides }}")
        assertTrue(spots().single { it.sides.size in 1..4 }.sides == setOf(Coverage.SIDE_BELOW), "the hold at 2.3 m: only from below")
        assertTrue(flow.session.markers().filter { it.rgb != null }.all { it.rgb == Gym.NEW_RGB })
        // one that knows them: none is asked for
        flow.gymLibrary(HoldLibrary(LibraryPack(gym = "0a1b2c3d", holds = listOf(LibraryHold("aa11bb22", rM = 0.065, hM = 0.04, full = true, labs = listOf(labOf(yellow)))))))
        assertTrue(spots().isEmpty() && flow.session.markers().count { it.level == Coverage.LEVEL_OUT } == yellows.size)
        assertEquals("orbit", flow.session.record(9.0).mode)
    }
}
