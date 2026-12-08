package sh.boulderme.core

/**
 * Where a capture's kept photos were taken from, drawn in the tracking's world over the camera's picture (Settings'
 * "Where photos were taken"): each a small outline of a camera, its point where the phone was and its open end the way
 * it looked, as wide as its picture. The photos of this spell of tracking are drawn full; those of this visit's earlier
 * spells fainter, as the world they were placed in may have shifted since; an earlier visit's (Reopen) not at all, being
 * in another world. Those within NEAR_M of the phone are left out, as they would only cross the screen.
 *
 * Each edge is two thin crossed ribbons (TUBE_M wide), as triangles: both apps draw them as they are, whatever width
 * of line their graphics allow.
 */
class ShotCameras {
    /** Triangles to draw: x, y, z and r, g, b, a for each corner; `version` changes whenever they do. */
    class Drawn(val xyz: FloatArray, val rgba: FloatArray, val version: Int) {
        val corners: Int get() = xyz.size / 3
    }

    private var shown = IntArray(0)
    private var shownSpell = 0
    private var drawn = Drawn(FloatArray(0), FloatArray(0), 0)

    /**
     * @param shots the capture's photos, as CaptureSession has them; spell: the spell of tracking now; first: this
     *   visit's first spell (spellNumber()); phone: where the phone is now, if tracked.
     */
    fun of(shots: List<ShotRecord>, spell: Int, first: Int, phone: Vec3?): Drawn {
        val keep = ArrayList<Int>()
        for ((i, s) in shots.withIndex()) {
            val ar = s.blob.ar ?: continue
            if (!s.kept || spellNumber(ar.s) !in first..spell) continue
            if (phone != null && Vec3.of(ar.p).distance(phone) < NEAR_M) continue
            keep.add(i)
        }
        val now = keep.toIntArray()
        if (now.contentEquals(shown) && spell == shownSpell) return drawn
        shown = now; shownSpell = spell
        val xyz = ArrayList<Float>(now.size * EDGES * CORNERS_PER_EDGE * 3)
        val rgba = ArrayList<Float>(now.size * EDGES * CORNERS_PER_EDGE * 4)
        for (i in now) {
            val b = shots[i].blob
            val colour = if (spellNumber(b.ar!!.s) == spell) THIS else EARLIER
            for ((a, z) in outline(Vec3.of(b.ar.p), Quat.of(b.ar.q), b.k)) ribbons(a, z, colour, xyz, rgba)
        }
        drawn = Drawn(xyz.toFloatArray(), rgba.toFloatArray(), drawn.version + 1)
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

        /** A camera's eight edges: from its point to each corner of its picture, DEPTH_M along the way it looked, and round that picture. */
        fun outline(c: Vec3, rot: Quat, k: BlobLens?): List<Pair<Vec3, Vec3>> {
            val lens = k ?: BlobLens(800.0, 800.0, 500.0, 375.0, 1000, 750)      // none said: a 4:3 picture, about 64° across
            val corners = listOf(0.0 to 0.0, lens.w.toDouble() to 0.0, lens.w.toDouble() to lens.h.toDouble(), 0.0 to lens.h.toDouble()).map { (u, v) ->
                c + rot.rotate(Vec3((u - lens.cx) / lens.fx * DEPTH_M, (v - lens.cy) / lens.fy * DEPTH_M, DEPTH_M))
            }
            return corners.map { c to it } + corners.indices.map { corners[it] to corners[(it + 1) % 4] }
        }

        /** An edge from a to z as two ribbons crossed along it, each two triangles. */
        private fun ribbons(a: Vec3, z: Vec3, colour: FloatArray, xyz: MutableList<Float>, rgba: MutableList<Float>) {
            val along = (z - a).unit()
            val other = if (kotlin.math.abs(along.y) < 0.9) Vec3(0.0, 1.0, 0.0) else Vec3(1.0, 0.0, 0.0)
            val u = (along cross other).unit() * (TUBE_M / 2)
            val v = (along cross u).unit() * (TUBE_M / 2)
            for (side in listOf(u, v)) for (p in listOf(a - side, a + side, z + side, a - side, z + side, z - side)) {
                xyz.add(p.x.toFloat()); xyz.add(p.y.toFloat()); xyz.add(p.z.toFloat())
                for (ch in colour) rgba.add(ch)
            }
        }
    }
}
