package sh.boulderme.core

import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertSame
import kotlin.test.assertTrue

class ShotCamerasTest {
    private val lens = BlobLens(1000.0, 1000.0, 500.0, 400.0, 1000, 800)

    private fun shot(i: Int, at: List<Double>, spell: String = "a1", kept: Boolean = true) = ShotRecord("cap_$i.jpg",
        ShotBlob(app = "test", device = "a phone", cap = "k", i = i, t = 0.0, ar = BlobAr(spell, at, listOf(1.0, 0.0, 0.0, 0.0)), k = lens), kept)

    @Test
    fun outlineOpensTheWayThePhotoLooked() {
        val edges = ShotCameras.outline(Vec3(1.0, 2.0, 3.0), Quat.IDENTITY, lens)
        assertEquals(8, edges.size)
        val ends = edges.take(4).map { it.second }
        for (e in ends) assertTrue(abs(e.z - (3.0 + ShotCameras.DEPTH_M)) < 1e-9)       // looking along +z, DEPTH_M out
        // the picture's corners, as wide as its lens has it: 1000 px over fx 1000 is a DEPTH_M wide
        assertTrue(abs(ends.maxOf { it.x } - ends.minOf { it.x } - ShotCameras.DEPTH_M) < 1e-9)
        assertTrue(abs(ends.maxOf { it.y } - ends.minOf { it.y } - 0.8 * ShotCameras.DEPTH_M) < 1e-9)
    }

    /** The phone at `at`, looking along -y (at nothing these tests draw). */
    private fun phone(at: Vec3) = TestWorld.look(at, at + Vec3(0.01, -1.0, 0.0))

    @Test
    fun keptOnesOfThisVisitAreDrawnAndNearOnesLeftOut() {
        val c = ShotCameras()
        val shots = listOf(shot(1, listOf(0.0, 0.0, 0.0)), shot(2, listOf(2.0, 0.0, 0.0)), shot(3, listOf(4.0, 0.0, 0.0), kept = false),
            shot(4, listOf(6.0, 0.0, 0.0), spell = "a1.2"), shot(5, listOf(8.0, 0.0, 0.0), spell = "a1.3"))
        val perCamera = 8 * 12
        // spells 2 and 3 of this visit (the first, an earlier visit's, left out), the phone far from them all
        val far = phone(Vec3(0.0, 10.0, 0.0))
        val d = c.of(shots, spell = 3, first = 2, pose = far)
        assertEquals(2 * perCamera, d.corners)
        assertEquals(d.corners * 4, d.rgba.size)
        // this spell's in its own colour, the earlier one's fainter
        assertTrue(d.rgba.toList().chunked(4).map { it[3] }.toSet() == setOf(ShotCameras.THIS[3], ShotCameras.EARLIER[3]))
        // nothing changed: the same, with no new version
        assertSame(d, c.of(shots, 3, 2, far))
        // the phone at one of them: that one's left out
        val near = c.of(shots, 3, 2, phone(Vec3(6.1, 0.0, 0.0)))
        assertEquals(perCamera, near.corners)
        assertTrue(near.version > d.version)
        // from the first spell on, with no phone tracked: all four kept
        assertEquals(4 * perCamera, c.of(shots, 3, 1, null).corners)
    }

    @Test
    fun theMeshsOwnAreGreyWhereTheFitPutsThemIfTheyLookedAtRockInView() {
        val guide = TestWorld.guide()       // a wall 4 wide and 3 high, at z 0, facing +z
        val perCamera = 8 * 12
        // looking at the wall from the front, at its left and right ends; one looking away from it; one behind it
        val earlier = listOf(PlacedCamera(listOf(-1.5, 1.0, 2.0), listOf(0.0, 0.0, -1.0)), PlacedCamera(listOf(1.5, 1.0, 2.0), listOf(0.0, 0.0, -1.0)),
            PlacedCamera(listOf(0.0, 1.0, 2.0), listOf(0.0, 0.0, 1.0)), PlacedCamera(listOf(0.0, 1.0, -2.0), listOf(0.0, 0.0, 1.0)))
        val fit = Similarity(2.0, Quat.IDENTITY, Vec3(10.0, 0.0, 0.0))
        fun world(x: Double, y: Double, z: Double) = fit.apply(Vec3(x, y, z))
        val c = ShotCameras()
        val whole = TestWorld.look(world(0.0, 1.5, 6.0), world(0.0, 1.5, 0.0))
        assertEquals(0, c.of(emptyList(), 1, 1, whole, earlier, null, guide).corners, "no fit: nowhere to put them")
        // the whole wall in view from the front: the two that looked at it from there, grey
        var d = c.of(emptyList(), 1, 1, whole, earlier, fit, guide)
        assertEquals(2 * perCamera, d.corners)
        assertTrue(d.rgba.toList().chunked(4).all { it == ShotCameras.MESH.toList() })
        val zs = (0 until d.corners).map { d.xyz[3 * it + 2].toDouble() }
        assertTrue(zs.maxOrNull()!! < 4.01 && zs.minOrNull()!! < 4.0 - 0.9 * ShotCameras.DEPTH_M, "at z 4 in the world, opening towards the wall")
        // close in on its left end: only the one that looked at that
        d = c.of(emptyList(), 1, 1, TestWorld.look(world(-1.5, 1.0, 1.0), world(-1.5, 1.0, 0.0)), earlier, fit, guide)
        assertEquals(perCamera, d.corners)
        assertTrue((0 until d.corners).all { d.xyz[3 * it] < 10.0 }, "the left one")
        // from behind the wall: only the one that photographed its back
        d = c.of(emptyList(), 1, 1, TestWorld.look(world(0.0, 1.5, -6.0), world(0.0, 1.5, 0.0)), earlier, fit, guide)
        assertTrue(d.corners == perCamera && (0 until d.corners).all { d.xyz[3 * it + 2] < 0f }, "the one behind")
        // the fit tightened: drawn again
        val before = c.of(emptyList(), 1, 1, whole, earlier, fit, guide)
        assertTrue(c.of(emptyList(), 1, 1, whole, earlier, fit.copy(shift = Vec3(10.0, 0.0, 0.1)), guide).version > before.version)
    }

    @Test
    fun anEarlierVisitsAreDrawnWhereTheFitsTieItsWorldToThisOnes() {
        val c = ShotCameras()
        val shots = listOf(shot(1, listOf(0.0, 0.0, 0.0)), shot(2, listOf(0.0, 0.0, 0.0), spell = "a1.2"))
        val far = phone(Vec3(0.0, 10.0, 0.0))
        assertEquals(8 * 12, c.of(shots, 2, 2, far).corners, "with nothing to tie it by, this visit's alone")
        // the earlier visit had the mesh 5 m further along x than this one has it, a quarter turned
        val was = Similarity(1.0, Quat(kotlin.math.sqrt(0.5), 0.0, kotlin.math.sqrt(0.5), 0.0), Vec3(5.0, 0.0, 0.0))
        val now = Similarity(1.0, Quat.IDENTITY, Vec3.ZERO)
        val tie = ShotCameras.tie(was, now)
        val p = Vec3(1.0, 2.0, 3.0)
        assertTrue(tie.apply(was.apply(p)).distance(now.apply(p)) < 1e-9, "the mesh's points meet")
        val d = c.of(shots, 2, 2, far, tie = tie)
        assertEquals(2 * 8 * 12, d.corners)
        assertTrue(d.rgba.toList().chunked(4).all { it == ShotCameras.THIS.toList() }, "cyan, as this visit's")
        // the earlier one's point is where the tie puts its (0, 0, 0)
        val at = tie.apply(Vec3.ZERO)
        assertTrue((0 until d.corners).any { Vec3(d.xyz[3 * it].toDouble(), d.xyz[3 * it + 1].toDouble(), d.xyz[3 * it + 2].toDouble()).distance(at) < 0.01 })
    }
}
