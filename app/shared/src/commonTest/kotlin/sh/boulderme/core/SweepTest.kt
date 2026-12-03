package sh.boulderme.core

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SweepTest {
    private val phone = Lens(1365.0, 1365.0, 540.0, 960.0, 1080, 1920)

    /** A wall `wide` by `high` metres facing +Z (leaning out at the top by `overhangDeg`), a point every 5 cm; and a floor in front of it. */
    private fun gym(wide: Double = 3.0, high: Double = 4.0, overhangDeg: Double = 0.0): List<Vec3> {
        val out = ArrayList<Vec3>()
        val a = overhangDeg * PI / 180
        var y = 0.0
        while (y <= high) { var x = -wide / 2; while (x <= wide / 2) { out.add(Vec3(x, y * cos(a), y * sin(a))); x += 0.05 }; y += 0.05 }
        var z = 0.2
        while (z <= 4.0) { var x = -wide / 2; while (x <= wide / 2) { out.add(Vec3(x, 0.0, z)); x += 0.1 }; z += 0.1 }
        return out
    }

    @Test fun theSectionIsTheWallInThePicture() {
        val pose = TestWorld.look(Vec3(0.0, 1.4, 3.0), Vec3(0.0, 1.8, 0.0), phone)
        val s = assertNotNull(Sweep.section(pose, gym()))
        assertTrue(angleDeg(s.normal, Vec3(0.0, 0.0, 1.0)) < 2, "faces the camera, not the floor: ${s.normal}")
        assertTrue(s.cells.all { kotlin.math.abs(it.z) < 0.03 }, "on the wall")
        assertTrue(s.cells.all { c -> pose.project(c)!!.let { it.u in 0.0..1080.0 && it.v in 0.0..1920.0 } }, "in the picture")
        // 3 m off, a portrait picture of a phone's main camera is about 2 m across and 4 m up
        assertTrue(s.widthM in 1.6..2.4 && s.heightM in 3.4..4.6 && s.cells.size in 30..70, "${s.widthM} x ${s.heightM}, ${s.cells.size} cells")
        assertTrue(!s.tooBig)
    }

    @Test fun anOverhangingBoardIsFoundLeaningOut() {
        val pose = TestWorld.look(Vec3(0.0, 1.3, 3.2), Vec3(0.0, 1.8, 1.2), phone)
        val s = assertNotNull(Sweep.section(pose, gym(overhangDeg = 40.0)))
        val n = Vec3(0.0, -sin(40 * PI / 180), cos(40 * PI / 180))
        assertTrue(angleDeg(s.normal, n) < 2, "${s.normal}")
    }

    @Test fun tooLittleOrTooMuchIsSaid() {
        assertNull(Sweep.section(TestWorld.look(Vec3(0.0, 1.4, 3.0), Vec3(0.0, 1.8, 0.0), phone), gym().take(10)), "too few points to say where the wall is")
        val far = TestWorld.look(Vec3(0.0, 4.0, 14.0), Vec3(0.0, 4.0, 0.0), phone)
        val s = assertNotNull(Sweep.section(far, gym(wide = 20.0, high = 12.0)))
        assertTrue(s.tooBig, "${s.cells.size} cells")
    }

    @Test fun aFramedWallIsPhotographedPartByPart() {
        val flow = CaptureFlow(CaptureSession(null, null, "s1", "test", "a phone", 0.0), sweep = Sweep.WALL)
        flow.skipLevel()
        assertEquals(Phase.CENTRE, flow.phase)
        for (p in gym(wide = 2.0, high = 3.5)) flow.addPoint(p.x, p.y, p.z)
        val back = TestWorld.look(Vec3(0.0, 1.4, 3.0), Vec3(0.0, 1.7, 0.0), phone)
        val first = flow.frame(back, true, 0.0, 0.004, 0.0, 0)
        assertTrue(first.markers.isNotEmpty() && "hold still" in first.ui.text, first.ui.text)
        flow.frame(back, true, 0.5, 0.004, 0.5, 0)
        assertEquals(Phase.CENTRE, flow.phase, "moving: not started")
        var t = 1.0
        while (flow.phase == Phase.CENTRE && t < 5) { flow.frame(back, true, 0.0, 0.004, t, 0); t += 0.1 }
        assertEquals(Phase.CAPTURE, flow.phase, "held still: started")
        val o = assertNotNull(flow.session.orbit)
        assertTrue(o.sweep && o.spots.size >= 10 && o.spots.all { it.wantDirs == Sweep.VIEWS })
        assertTrue(o.spots.maxOf { it.needGsdM } > Sweep.GSD_M, "the parts too high to reach ask for less")
        val h = flow.frame(back, true, 0.0, 0.004, t, 0).ui
        assertTrue("part of the wall" in h.text && h.sweep, h.text)
        // a part from three directions, a metre off, each photo counting
        for (s in o.spots) for (deg in listOf(-20.0, 0.0, 20.0)) {
            val far = 0.9 * (s.needGsdM / Sweep.GSD_M)
            val from = s.p + Vec3(sin(deg * PI / 180), 0.0, cos(deg * PI / 180)) * far
            o.add(TestWorld.look(from, s.p, phone))
        }
        assertTrue(o.spots.all { it.done() }, "${o.spots.count { !it.done() }} not done")
        assertEquals(o.spots.size, o.progress().done)
        assertTrue("Done" in o.hint(back).text)
        val rec = flow.session.record(10.0)
        assertEquals("orbit", rec.mode)
        val g = assertNotNull(rec.gym)
        assertTrue(g.sweep == Sweep.WALL && g.holds.isEmpty() && g.cells!!.n == o.spots.size && g.cells!!.done == o.spots.size)
        assertTrue(Plan.json.encodeToString(CaptureRecord.serializer(), rec).contains("\"sweep\":\"wall\""))
    }

    @Test fun aPartIsKeptTillDoneAndCentimetresArentAskedFor() {
        val o = Orbit(Vec3(0.0, 1.5, 0.0), sweep = true)
        for (i in 0 until 6) o.spots.add(Orbit.Spot("c$i", Vec3(-1.0 + 0.4 * i, 1.5, 0.0)).also { it.rM = 0.14; it.wantDirs = Sweep.VIEWS; it.needGsdM = Sweep.GSD_M })
        val fine = Sweep.GSD_M * phone.fx      // as far off as each part is wanted
        val first = o.hint(TestWorld.look(Vec3(-0.15, 1.5, fine), Vec3(-0.2, 1.5, 0.0), phone))
        assertEquals("c2", first.targetId)
        // moving across to where another part is nearer, the one being asked for stays while it's in the picture
        val across = o.hint(TestWorld.look(Vec3(0.05, 1.5, fine), Vec3(0.0, 1.5, 0.0), phone))
        assertEquals("c2", across.targetId, across.text)
        // 3 cm further than wanted: no "Move 5 cm closer"
        val nearly = o.hint(TestWorld.look(Vec3(-0.2, 1.5, fine + 0.03), Vec3(-0.2, 1.5, 0.0), phone))
        assertTrue(nearly.kind != Hint.Kind.CLOSER, nearly.text)
        for (deg in listOf(-20.0, 0.0, 20.0)) o.add(TestWorld.look(Vec3(-0.2, 1.5, 0.0) + Vec3(sin(deg * PI / 180), 0.0, cos(deg * PI / 180)) * (fine + 0.03), Vec3(-0.2, 1.5, 0.0), phone))
        assertTrue(o.spots[2].done(), "counted from there")
        assertTrue(o.hint(TestWorld.look(Vec3(0.05, 1.5, fine), Vec3(0.0, 1.5, 0.0), phone)).targetId != "c2", "done: on to another")
    }

    @Test fun aTapDoesNothingInOne() {
        val flow = CaptureFlow(CaptureSession(null, null, "s2", "test", "a phone", 0.0), sweep = Sweep.CLIMB)
        flow.skipLevel()
        flow.tap(Vec3(0.0, 1.4, 3.0), Vec3(0.0, 0.0, -1.0)) { Vec3(0.0, 1.4, 0.0) }
        assertEquals(Phase.CENTRE, flow.phase)
        assertEquals(CaptureGuide.Kind.GYM_SWEEP, CaptureGuide.kind(null, null, gym = true, sweep = Sweep.CLIMB))
    }
}
