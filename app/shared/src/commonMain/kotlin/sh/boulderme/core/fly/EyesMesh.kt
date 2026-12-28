package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt
import kotlin.math.tan
import kotlin.random.Random
import sh.boulderme.core.Sift
import sh.boulderme.core.Vec3

/*
 * Placing a video frame by a mesh, for flights planned on one (FlightPlan.views): the planner drew what cameras near the
 * flight's places would see of the mesh, with how far off the rock at each pixel is. A frame's features are matched to
 * the pictures drawn from nearest where the drone is thought to be; each match is then a point of the rock, wherever it
 * stands out or falls back, where a photo alone has only a flat wall to go by (EyesPlane.kt).
 *
 * A gimbal keeps the picture level and says its tilt, so only the way it's turned and its place are to be found: two
 * matches give those, not the four a wall's homography takes, so far fewer true matches among false ones are enough.
 */

/** A picture of the mesh as the planner kept it: from where, how wide it sees (degrees), its grey bytes, and the metres ahead of a picture half as wide, in millimetres (0: no rock). */
class EyesPicture(val from: Place, val hfov: Double, val w: Int, val h: Int, val grey: ByteArray, val far: ShortArray, val fw: Int, val fh: Int, val name: String = "")

/** A picture's features that are on the rock, and the point of it (flight frame, metres) each is. */
class EyesRock3(val sift: Sift, val at: Array<Vec3>, val from: Place, val name: String) {
    companion object {
        /** A feature where the rock's distance jumps by more than this share of it within a pixel or two is at an edge: it isn't on one surface. */
        private const val JUMP = 0.04

        fun of(p: EyesPicture, features: Int): EyesRock3 {
            val all = Sift.of(p.grey, p.w, p.h, max = features)
            val cam = EyesCamera.of(p.from)
            val f = p.w / 2.0 / tan(p.hfov / 2 / EyesCamera.DEG)
            val at = arrayOfNulls<Vec3>(all.size)
            for (i in 0 until all.size) {
                val u = ((all.xs[i] + 0.5) * p.fw / p.w).toInt(); val v = ((all.ys[i] + 0.5) * p.fh / p.h).toInt()
                if (u < 1 || v < 1 || u >= p.fw - 1 || v >= p.fh - 1) continue
                fun mm(a: Int, b: Int) = p.far[b * p.fw + a].toInt() and 0xffff
                var least = Int.MAX_VALUE; var most = 0
                for (b in v - 1..v + 1) for (a in u - 1..u + 1) { val d = mm(a, b); least = min(least, d); most = max(most, d) }
                if (least == 0 || most - least > JUMP * least) continue
                val z = mm(u, v) / 1000.0
                at[i] = cam.at + (cam.ahead + cam.right * ((all.xs[i] + 0.5 - p.w / 2.0) / f) + cam.down * ((all.ys[i] + 0.5 - p.h / 2.0) / f)) * z
            }
            val ix = (0 until all.size).filter { at[it] != null }
            return EyesRock3(EyesPose.only(all) { at[it] != null }, Array(ix.size) { at[ix[it]]!! }, p.from, p.name)
        }
    }
}

object EyesMesh {
    private const val ROUNDS = 1500
    /** The mesh is the rock to within a few centimetres and its pictures aren't quite what a camera sees: matches are let be off by this, in pixels of a frame 640 wide. */
    const val INLIER_PX = 4.0

    /**
     * Where the camera of a frame is, from its features matched to pictures of the mesh, all of whose matches count
     * together; null if too few agree.
     *
     * @param tilt the gimbal's, degrees. least: fewest agreeing matches to go by. why: told what stopped it.
     */
    fun place(frame: Sift, lens: EyesLens, by: List<EyesRock3>, tilt: Double, least: Int, random: Random, why: (String) -> Unit = {}): EyesPlaced? {
        val from = ArrayList<Int>(); val at = ArrayList<Vec3>()
        for (r in by) for ((i, e) in EyesPose.match(frame, r.sift)) { from.add(i); at.add(r.at[e]) }
        val n = from.size
        if (n < least) return null.also { why("$n of ${frame.size} features matched") }
        val x = DoubleArray(n) { (frame.xs[from[it]] - lens.cx) / lens.f }; val y = DoubleArray(n) { (frame.ys[from[it]] - lens.cy) / lens.f }
        // each match's way of looking, with the camera turned 0: across, out from the wall, up
        val flat = EyesCamera.of(Place(0.0, 0.0, 0.0, 0.0, tilt))
        val ray = Array(n) { flat.ahead + flat.right * x[it] + flat.down * y[it] }
        val tol = INLIER_PX * lens.w / 640.0 / lens.f
        fun agreeing(c: EyesCamera): List<Int> {
            // one feature matched in several pictures counts once, by whichever of its points is nearest
            val best = HashMap<Int, Int>(); val off = DoubleArray(n)
            for (i in 0 until n) {
                val p = c.see(at[i])
                if (p.z <= 0.1) continue
                val dx = p.x / p.z - x[i]; val dy = p.y / p.z - y[i]
                off[i] = dx * dx + dy * dy
                if (off[i] < tol * tol) { val was = best[from[i]]; if (was == null || off[i] < off[was]) best[from[i]] = i }
            }
            return best.values.sorted()
        }
        var agree: List<Int> = emptyList(); var cam: EyesCamera? = null
        var round = 0; var rounds = ROUNDS
        while (round++ < rounds) {
            val a = random.nextInt(n); val b = random.nextInt(n)
            if (from[a] == from[b]) continue
            for (place in two(ray[a], ray[b], at[a], at[b], tilt)) {
                val c = EyesCamera.of(place); val got = agreeing(c)
                if (got.size > agree.size) {
                    agree = got; cam = c
                    val share = got.size.toDouble() / n      // rounds enough to have found two good ones 99.9% of the time, several times over: two near each other place it badly
                    rounds = min(ROUNDS, max(60, (-6.9 / kotlin.math.ln(1 - share * share + 1e-12)).toInt() * 5))
                }
            }
        }
        if (cam == null || agree.size < least) return null.also { why("${agree.size} of $n matches agree") }
        var sd = 0.0; var rms = 0.0; var now: EyesCamera = cam
        for (pass in 0 until 4) {
            val (c, spread) = EyesPose.refine(now, agree, { at[it] }, x, y, lens.f, tilt) ?: return null.also { why("they pin no place down") }
            now = c
            agree = agreeing(now)
            if (agree.size < least) return null.also { why("${agree.size} of $n matches agree") }
            rms = sqrt(agree.sumOf { i -> val p = now.see(at[i]); val dx = p.x / p.z - x[i]; val dy = p.y / p.z - y[i]; dx * dx + dy * dy } / agree.size) * lens.f
            sd = spread * max(rms, 0.7 * lens.w / 640.0)
        }
        return EyesPlaced(now, agree.size, n, rms, sd, "mesh")
    }

    /**
     * The level cameras with this tilt that see two points of the rock where two rays (ways of looking with the camera
     * turned 0) go: none, one or two.
     */
    internal fun two(r: Vec3, q: Vec3, p: Vec3, o: Vec3, tilt: Double): List<Place> {
        // p = c + turned(r) j, o = c + turned(q) k: how far apart they are in height, and seen from above, doesn't depend on the turn
        val dz = p.z - o.z; val dx = p.x - o.x; val dy = p.y - o.y; val level = dx * dx + dy * dy
        val swap = abs(q.z) > abs(r.z)
        val (u, v) = if (swap) q to r else r to q          // u's height is divided by
        val h = if (swap) -dz else dz
        if (abs(u.z) < 1e-6) return emptyList()
        // l u.z - m v.z = h, |l u - m v|^2 (level) = level: l = (h + m v.z) / u.z
        val a = h / u.z; val b = v.z / u.z
        val gx = u.x * b - v.x; val gy = u.y * b - v.y; val fx = u.x * a; val fy = u.y * a
        val aa = gx * gx + gy * gy; val bb = 2 * (gx * fx + gy * fy); val cc = fx * fx + fy * fy - level
        val disc = bb * bb - 4 * aa * cc
        if (aa < 1e-12 || disc < 0) return emptyList()
        val out = ArrayList<Place>(2)
        for (sign in listOf(-1, 1)) {
            val m = (-bb + sign * sqrt(disc)) / (2 * aa); val l = a + b * m
            if (m <= 0.1 || l <= 0.1) continue
            val ex = l * u.x - m * v.x; val ey = l * u.y - m * v.y      // from o to p (or the other way), with the camera turned 0
            val wx = if (swap) -dx else dx; val wy = if (swap) -dy else dy
            val turn = atan2(ex * wy - ey * wx, ex * wx + ey * wy)
            val c = kotlin.math.cos(turn); val s = kotlin.math.sin(turn)
            val end = if (swap) o else p
            out.add(Place(end.x - l * (c * u.x - s * u.y), end.y - l * (s * u.x + c * u.y), end.z - l * u.z, turn * EyesCamera.DEG, tilt))
        }
        return out
    }
}
