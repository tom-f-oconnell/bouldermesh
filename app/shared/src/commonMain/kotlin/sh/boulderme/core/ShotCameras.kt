package sh.boulderme.core

/**
 * Where photos of the rock were taken from, drawn in the tracking's world over the camera's picture (Settings' "Where
 * photos were taken"): each a small outline of a camera, its point where the phone was and its open end the way it
 * looked, as wide as its picture. This capture's kept photos are cyan: those of this spell of tracking full, those of
 * this visit's earlier spells darker and fainter, as the world they were placed in may have shifted since. The mesh's
 * own photos (the plan's cameras, placed by the fit) are grey, outlined 4:3 and upright, as the plan has only where
 * each was and the way it looked. Those within NEAR_M of the phone are left out, as they would only cross the screen.
 *
 * An earlier visit's photos (Reopen) aren't drawn, being in another world: once meshed, the mesh's own are them.
 *
 * Each edge is two thin crossed ribbons (TUBE_M wide), as triangles: both apps draw them as they are, whatever width
 * of line their graphics allow.
 */
class ShotCameras {
    /** Triangles to draw: x, y, z and r, g, b, a for each corner; `version` changes whenever they do. */
    class Drawn(val xyz: FloatArray, val rgba: FloatArray, val version: Int) {
        val corners: Int get() = xyz.size / 3
    }

    private class Cam(val c: Vec3, val rot: Quat, val k: BlobLens?, val colour: FloatArray)

    private var shown = IntArray(0)
    private var shownSpell = 0
    private var meshShown = IntArray(0)
    private var shownFit: Similarity? = null
    private var drawn = Drawn(FloatArray(0), FloatArray(0), 0)

    /**
     * @param shots the capture's photos, as CaptureSession has them; spell: the spell of tracking now; first: this
     *   visit's first spell (spellNumber()); phone: where the phone is now, if tracked; earlier: the mesh's own
     *   cameras, in its coordinates, drawn where `fit` puts them (none without one).
     */
    fun of(shots: List<ShotRecord>, spell: Int, first: Int, phone: Vec3?, earlier: List<PlacedCamera> = emptyList(), fit: Similarity? = null): Drawn {
        fun near(p: Vec3) = phone != null && p.distance(phone) < NEAR_M
        val keep = ArrayList<Int>()
        for ((i, s) in shots.withIndex()) {
            val ar = s.blob.ar ?: continue
            if (!s.kept || spellNumber(ar.s) !in first..spell || near(Vec3.of(ar.p))) continue
            keep.add(i)
        }
        val mesh = ArrayList<Int>()
        if (fit != null) for ((i, c) in earlier.withIndex()) if (c.c.size == 3 && c.d.size == 3 && !near(fit.apply(Vec3.of(c.c)))) mesh.add(i)
        val now = keep.toIntArray(); val meshNow = mesh.toIntArray()
        if (now.contentEquals(shown) && spell == shownSpell && meshNow.contentEquals(meshShown) && fit == shownFit) return drawn
        shown = now; shownSpell = spell; meshShown = meshNow; shownFit = fit
        val cams = ArrayList<Cam>(now.size + meshNow.size)
        // the mesh's first, so this capture's are drawn over them
        for (i in meshNow) {
            val c = earlier[i]
            val f = fit!!.dir(Vec3.of(c.d)).unit()
            val right = (f cross Vec3.UP).let { if (it.norm < 1e-6) Vec3(1.0, 0.0, 0.0) else it.unit() }
            cams.add(Cam(fit.apply(Vec3.of(c.c)), Quat.fromAxes(right, f cross right, f), null, MESH))
        }
        for (i in now) {
            val b = shots[i].blob
            cams.add(Cam(Vec3.of(b.ar!!.p), Quat.of(b.ar.q), b.k, if (spellNumber(b.ar.s) == spell) THIS else EARLIER))
        }
        val n = cams.size * EDGES * CORNERS_PER_EDGE
        val xyz = FloatArray(n * 3); val rgba = FloatArray(n * 4)
        var at = 0
        for (cam in cams) for ((a, z) in outline(cam.c, cam.rot, cam.k)) at = ribbons(a, z, cam.colour, xyz, rgba, at)
        drawn = Drawn(xyz, rgba, drawn.version + 1)
        return drawn
    }

    companion object {
        const val DEPTH_M = 0.1         // how far from its point a camera's open end is
        const val NEAR_M = 0.4          // those nearer the phone than this aren't drawn
        const val TUBE_M = 0.005        // how wide each edge is
        private const val EDGES = 8
        private const val CORNERS_PER_EDGE = 12
        val THIS = floatArrayOf(0.5f, 0.83f, 1f, 0.9f)          // the lap map's stops' cyan
        val EARLIER = floatArrayOf(0.3f, 0.5f, 0.6f, 0.5f)       // darker as well as fainter: an app may draw it opaque
        val MESH = floatArrayOf(0.72f, 0.72f, 0.72f, 0.6f)

        /** A camera's eight edges: from its point to each corner of its picture, DEPTH_M along the way it looked, and round that picture. */
        fun outline(c: Vec3, rot: Quat, k: BlobLens?): List<Pair<Vec3, Vec3>> {
            val lens = k ?: BlobLens(800.0, 800.0, 500.0, 375.0, 1000, 750)      // none said: a 4:3 picture, about 64° across
            val corners = listOf(0.0 to 0.0, lens.w.toDouble() to 0.0, lens.w.toDouble() to lens.h.toDouble(), 0.0 to lens.h.toDouble()).map { (u, v) ->
                c + rot.rotate(Vec3((u - lens.cx) / lens.fx * DEPTH_M, (v - lens.cy) / lens.fy * DEPTH_M, DEPTH_M))
            }
            return corners.map { c to it } + corners.indices.map { corners[it] to corners[(it + 1) % 4] }
        }

        /** An edge from a to z as two ribbons crossed along it, each two triangles, written from corner `at` on; returns the corner after. */
        private fun ribbons(a: Vec3, z: Vec3, colour: FloatArray, xyz: FloatArray, rgba: FloatArray, at: Int): Int {
            val along = (z - a).unit()
            val other = if (kotlin.math.abs(along.y) < 0.9) Vec3(0.0, 1.0, 0.0) else Vec3(1.0, 0.0, 0.0)
            val u = (along cross other).unit() * (TUBE_M / 2)
            val v = (along cross u).unit() * (TUBE_M / 2)
            var i = at
            for (side in arrayOf(u, v)) for (p in arrayOf(a - side, a + side, z + side, a - side, z + side, z - side)) {
                xyz[3 * i] = p.x.toFloat(); xyz[3 * i + 1] = p.y.toFloat(); xyz[3 * i + 2] = p.z.toFloat()
                colour.copyInto(rgba, 4 * i)
                i++
            }
            return i
        }
    }
}
