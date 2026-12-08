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

    @Test
    fun keptOnesOfThisVisitAreDrawnAndNearOnesLeftOut() {
        val c = ShotCameras()
        val shots = listOf(shot(1, listOf(0.0, 0.0, 0.0)), shot(2, listOf(2.0, 0.0, 0.0)), shot(3, listOf(4.0, 0.0, 0.0), kept = false),
            shot(4, listOf(6.0, 0.0, 0.0), spell = "a1.2"), shot(5, listOf(8.0, 0.0, 0.0), spell = "a1.3"))
        val perCamera = 8 * 12
        // spells 2 and 3 of this visit (the first, an earlier visit's, left out), the phone far from them all
        val d = c.of(shots, spell = 3, first = 2, phone = Vec3(0.0, 10.0, 0.0))
        assertEquals(2 * perCamera, d.corners)
        assertEquals(d.corners * 4, d.rgba.size)
        // this spell's in its own colour, the earlier one's fainter
        assertTrue(d.rgba.toList().chunked(4).map { it[3] }.toSet() == setOf(ShotCameras.THIS[3], ShotCameras.EARLIER[3]))
        // nothing changed: the same, with no new version
        assertSame(d, c.of(shots, 3, 2, Vec3(0.0, 10.0, 0.0)))
        // the phone at one of them: that one's left out
        val near = c.of(shots, 3, 2, Vec3(6.1, 0.0, 0.0))
        assertEquals(perCamera, near.corners)
        assertTrue(near.version > d.version)
        // from the first spell on, with no phone tracked: all four kept
        assertEquals(4 * perCamera, c.of(shots, 3, 1, null).corners)
    }

    @Test
    fun theMeshsOwnAreGreyWhereTheFitPutsThem() {
        val c = ShotCameras()
        val earlier = listOf(PlacedCamera(listOf(0.0, 1.0, 2.0), listOf(0.0, 0.0, -1.0)), PlacedCamera(listOf(1.0, 1.0, 2.0), listOf(0.0, 0.0, -1.0)))
        assertEquals(0, c.of(emptyList(), 1, 1, null, earlier, null).corners, "no fit: nowhere to put them")
        val fit = Similarity(2.0, Quat.IDENTITY, Vec3(10.0, 0.0, 0.0))
        val d = c.of(emptyList(), 1, 1, null, earlier, fit)
        assertEquals(2 * 8 * 12, d.corners)
        assertTrue(d.rgba.toList().chunked(4).all { it == ShotCameras.MESH.toList() })
        // the first's point, where the fit puts it (10, 2, 4), and opening the way it looked (-z), upright
        val outline = ShotCameras.outline(Vec3(10.0, 2.0, 4.0), Quat.IDENTITY, null)
        val xs = (0 until d.corners).map { d.xyz[3 * it].toDouble() }; val zs = (0 until d.corners).map { d.xyz[3 * it + 2].toDouble() }
        assertTrue(xs.minOrNull()!! > 9.9 && zs.maxOrNull()!! < 4.01 && zs.minOrNull()!! < 4.0 - 0.9 * ShotCameras.DEPTH_M, "$outline")
        // the phone at one: it's left out; the fit tightened: drawn again
        assertEquals(8 * 12, c.of(emptyList(), 1, 1, Vec3(10.0, 2.0, 4.1), earlier, fit).corners)
        val moved = c.of(emptyList(), 1, 1, Vec3(10.0, 2.0, 4.1), earlier, fit.copy(shift = Vec3(10.0, 0.0, 0.1)))
        assertTrue(moved.version > d.version + 1)
    }
}
