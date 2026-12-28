package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.random.Random
import sh.boulderme.core.Sift

/*
 * A wall with no mesh: its shape, made on the phone from a flight along it by hand (a scouting flight). This file finds
 * where each picture was taken from; ScoutShape.kt makes the rock's surface, and what was seen to be empty, from them.
 *
 * The drone's own speeds, height and compass say roughly where it was, and alone give the size of things; the features
 * that pictures share say exactly how they were taken from one another. A least-squares fit holds both at once: the
 * cameras, the features' places, and the lens (whose field of view DJI doesn't state for its live video).
 *
 * The frame here is the flight frame's kind (Fly.kt), with compass directions for the wall's: x east, y south, z up from
 * where the drone took off, metres; turn is the compass's.
 */

/** A picture of the scouting video: grey, w*h bytes, and when the drone's words (Telemetry.atMs) were heard that came with it. */
class ScoutFrame(val atMs: Long, val grey: ByteArray, val w: Int, val h: Int)

/** A lens: focal length in pixels of a picture `w` wide, and how it bends (x (1 + k r^2), tangents). */
class ScoutLens(val w: Int, val h: Int, val f: Double, val k: Double) {
    val hfov: Double get() = 2 * kotlin.math.atan(w / 2.0 / f) * 180 / PI
    fun scaled(to: Int) = ScoutLens(to, h * to / w, f * to / w, k)
}

/** A camera: its place, and the rows (right, down, ahead) of the turn into it. */
class ScoutCamera(val x: Double, val y: Double, val z: Double, val yaw: Double, val tilt: Double, val roll: Double) {
    val r: DoubleArray = turn(yaw, tilt, roll)
    val place: Place get() = Place(x, y, z, yaw * 180 / PI, tilt * 180 / PI)

    companion object {
        /** Radians. */
        fun turn(t: Double, e: Double, o: Double): DoubleArray {
            val ct = cos(t); val st = sin(t); val ce = cos(e); val se = sin(e); val co = cos(o); val so = sin(o)
            val r0 = ct; val r1 = st; val d0 = st * se; val d1 = -ct * se; val d2 = -ce
            return doubleArrayOf(r0 * co + d0 * so, r1 * co + d1 * so, d2 * so, d0 * co - r0 * so, d1 * co - r1 * so, d2 * co, st * ce, -ct * ce, se)
        }
    }
}

/** Where the scouting's pictures were taken from: `frames` indexes those given, one a camera. points: x, y, z of each feature placed; sees: which cameras see each. */
class ScoutPath(val frames: IntArray, val cameras: List<ScoutCamera>, val lens: ScoutLens, val points: DoubleArray, val sees: List<IntArray>, val rmsPx: Double)

/** Why no shape could be made, in words for whoever flew it. */
class ScoutFailed(message: String) : Exception(message)

/** Runs a job for each of 0 until n, on as many threads as the caller has: this code has none of its own. */
typealias Share = (n: Int, job: (Int) -> Unit) -> Unit

object Scout {
    /** The pictures' width that features are found at. */
    const val SIDE = 960
    private const val FEATURES = 1500
    /** A picture is used once the drone has moved this far, or turned this much, since the last used. */
    private const val STEP_M = 0.7
    private const val STEP_DEG = 9.0
    const val MOST = 90
    /** How old the video is when it's shown, seconds: about what DJI's live view is. The fit makes up for the rest. */
    const val LAG_S = 0.2
    /** Pictures this near, looking this alike, are matched to each other, the nearest few of them. */
    private const val NEAR_M = 6.0
    private const val NEAR_DEG = 40.0
    private const val PAIRS = 9
    private const val LEAST = 18

    // how far off the drone's words are, about: speed between two pictures, height, compass, gimbal
    private const val SD_STEP_M = 0.06
    private const val SD_SPEED = 0.06
    private const val SD_HEIGHT_M = 0.4
    private const val SD_YAW = 4.0 / 180 * PI
    private const val SD_YAW_STEP = 1.0 / 180 * PI
    private const val SD_LEVEL = 0.7 / 180 * PI
    private const val SD_LENS = 0.1
    private const val SD_BEND = 0.02

    /** Where the drone was by its own words alone, at some moment. */
    private class Heard(private val t: List<Telemetry>) {
        private val x = DoubleArray(t.size); private val y = DoubleArray(t.size); private val yaw = DoubleArray(t.size)
        init {
            for (i in t.indices) {
                yaw[i] = t[i].yawDeg / 180 * PI
                if (i == 0) continue
                val dt = min((t[i].atMs - t[i - 1].atMs) / 1000.0, 1.0)
                x[i] = x[i - 1] + (t[i].vEast + t[i - 1].vEast) / 2 * dt
                y[i] = y[i - 1] - (t[i].vNorth + t[i - 1].vNorth) / 2 * dt
                yaw[i] = yaw[i - 1] + turned(yaw[i] - yaw[i - 1])
            }
        }
        fun at(ms: Double): ScoutCamera {
            var i = t.binarySearchBy(ms.toLong()) { it.atMs }.let { if (it < 0) -it - 2 else it }
            i = i.coerceIn(0, max(0, t.size - 2))
            val j = min(i + 1, t.size - 1)
            val k = if (i == j || t[j].atMs == t[i].atMs) 0.0 else ((ms - t[i].atMs) / (t[j].atMs - t[i].atMs)).coerceIn(0.0, 1.0)
            fun mix(a: Double, b: Double) = a + (b - a) * k
            return ScoutCamera(mix(x[i], x[j]), mix(y[i], y[j]), mix(t[i].heightM, t[j].heightM), mix(yaw[i], yaw[j]), mix(t[i].tiltDeg, t[j].tiltDeg) / 180 * PI, 0.0)
        }
    }

    internal fun turned(a: Double): Double { var b = a; while (b > PI) b -= 2 * PI; while (b < -PI) b += 2 * PI; return b }

    /** Which pictures to go by: `at` gives each one's place by the drone's words. */
    private fun chosen(at: List<ScoutCamera>): IntArray {
        for (grown in listOf(1.0, 1.3, 1.7, 2.2, 3.0, 4.0, 6.0)) {
            val out = ArrayList<Int>()
            for (i in at.indices) {
                val was = out.lastOrNull()?.let { at[it] }
                if (was == null || apart(was, at[i]) > STEP_M * grown || askew(was, at[i]) > STEP_DEG * grown) out.add(i)
            }
            if (out.size <= MOST) return out.toIntArray()
        }
        throw ScoutFailed("The flight is too long: scout less of the wall at a time.")
    }

    private fun apart(a: ScoutCamera, b: ScoutCamera) = hypot(hypot(a.x - b.x, a.y - b.y), a.z - b.z)
    private fun askew(a: ScoutCamera, b: ScoutCamera) = hypot(turned(a.yaw - b.yaw), a.tilt - b.tilt) * 180 / PI

    /**
     * @param hfov the live video's field of view across, degrees, as far as it's known.
     * @param read a frame's picture, SIDE wide: only those gone by are asked for.
     * @param said told how much of the work is done, 0..1.
     */
    fun path(times: LongArray, telemetry: List<Telemetry>, hfov: Double, share: Share, said: (Double) -> Unit = {}, read: (Int) -> ScoutFrame): ScoutPath {
        if (telemetry.size < 10 || times.size < 6) throw ScoutFailed("Too little was recorded: fly along the wall for a minute or so.")
        val heard = Heard(telemetry)
        val all = times.map { heard.at(it - LAG_S * 1000) }
        val use = chosen(all)
        val n = use.size
        if (n < 6) throw ScoutFailed("The drone hardly moved: fly along the wall and up it, not only turning.")
        val first = use.map { all[it] }
        val sifts = arrayOfNulls<Sift>(n)
        var w = 0; var h = 0
        share(n) { i -> val p = read(use[i]); if (i == 0) { w = p.w; h = p.h }; sifts[i] = Sift.of(p.grey, p.w, p.h, max = FEATURES) }
        said(0.35)
        var lens = ScoutLens(w, h, w / 2.0 / kotlin.math.tan(hfov * PI / 360), 0.0)

        // features matched between pictures near one another, kept where one movement between the two explains them
        val pairs = ArrayList<IntArray>()
        for (i in 0 until n) {
            val by = (i + 1 until n).filter { it <= i + 2 || apart(first[i], first[it]) < NEAR_M && askew(first[i], first[it]) < NEAR_DEG }
            for (j in (by.filter { it <= i + 2 } + by.filter { it > i + 2 }.sortedBy { abs(apart(first[i], first[it]) - 1.8) }).take(PAIRS)) pairs.add(intArrayOf(i, j))
        }
        val good = arrayOfNulls<List<Pair<Int, Int>>>(pairs.size)
        share(pairs.size) { k -> val (i, j) = pairs[k]; good[k] = agreeing(sifts[i]!!, sifts[j]!!, first[i], first[j], lens, Random(k)) }
        said(0.7)
        val tracks = tracks(n, sifts.map { it!!.size }, pairs, good.map { it!! })
        val linked = BooleanArray(n)
        for (t in tracks) for (o in t) linked[o[0]] = true
        if (linked.count { it } < 0.8 * n || tracks.size < 10 * n)
            throw ScoutFailed("The pictures don't match one another well enough: fly slower, keep the rock filling the picture, and avoid flying straight into the sun.")
        val fit = Fit(first, use.map { times[it] / 1000.0 }, lens, tracks.map { t -> t.map { (c, f) -> Obs(c, sifts[c]!!.xs[f] - (w - 1) / 2.0, sifts[c]!!.ys[f] - (h - 1) / 2.0) } })
        fit.place(2.0)
        fit.run(8, 8.0); fit.size(); fit.place(0.5); fit.run(8, 3.0); fit.size(); fit.place(0.5); fit.drop(5.0); fit.run(20, 1.5); fit.drop(3.0); fit.size(); fit.run(25, 1.0); fit.size()
        said(1.0)
        val rms = fit.rms()
        lens = fit.lens
        if (rms > 2.0) throw ScoutFailed("The pictures don't fit together (${(rms * 10).toInt() / 10.0} px): fly slower, and further along between ups and downs.")
        val kept = fit.obs.indices.filter { fit.on[it] }
        return ScoutPath(use, fit.cams, lens, DoubleArray(kept.size * 3) { fit.pts[kept[it / 3] * 3 + it % 3] }, kept.map { k -> fit.obs[k].map { it.cam }.toIntArray() }, rms)
    }

    /** Matches of two pictures that one movement between them explains: the turn is known to a degree or two, the way moved isn't. */
    private fun agreeing(a: Sift, b: Sift, ca: ScoutCamera, cb: ScoutCamera, lens: ScoutLens, random: Random): List<Pair<Int, Int>> {
        val m = EyesPose.match(a, b)
        if (m.size < LEAST) return emptyList()
        val cx = (lens.w - 1) / 2.0; val cy = (lens.h - 1) / 2.0; val f = lens.f; val n = m.size
        val p = DoubleArray(n * 3); val q = DoubleArray(n * 3)
        for ((k, e) in m.withIndex()) {
            p[3 * k] = (a.xs[e.first] - cx) / f; p[3 * k + 1] = (a.ys[e.first] - cy) / f; p[3 * k + 2] = 1.0
            q[3 * k] = (b.xs[e.second] - cx) / f; q[3 * k + 1] = (b.ys[e.second] - cy) / f; q[3 * k + 2] = 1.0
        }
        fun rays(c: DoubleArray, v: DoubleArray) = DoubleArray(n * 3).also { for (k in 0 until n) for (i in 0 until 3) it[3 * k + i] = c[i] * v[3 * k] + c[3 + i] * v[3 * k + 1] + c[6 + i] * v[3 * k + 2] }
        val ra = rays(ca.r, p)
        val tol = 2.5 / f
        var best = 0; var bestYaw = 0.0; val bestT = DoubleArray(3)
        /** How far off (tangents) a match is from the line the other picture's ray draws, with the way moved t and rays in the world. */
        fun off(rb: DoubleArray, t: DoubleArray, k: Int): Double {
            val ax = ra[3 * k]; val ay = ra[3 * k + 1]; val az = ra[3 * k + 2]; val bx = rb[3 * k]; val by = rb[3 * k + 1]; val bz = rb[3 * k + 2]
            val ex = t[1] * az - t[2] * ay; val ey = t[2] * ax - t[0] * az; val ez = t[0] * ay - t[1] * ax
            val gx = by * t[2] - bz * t[1]; val gy = bz * t[0] - bx * t[2]; val gz = bx * t[1] - by * t[0]
            val v = ex * bx + ey * by + ez * bz
            return abs(v) / sqrt(max(ex * ex + ey * ey + ez * ez + gx * gx + gy * gy + gz * gz, 1e-18))
        }
        val t = DoubleArray(3)
        for (step in -6..6) {
            val yaw = step * 0.5 / 180 * PI
            val rb = rays(ScoutCamera.turn(cb.yaw + yaw, cb.tilt, 0.0), q)
            repeat(60) {
                val i = random.nextInt(n); val j = random.nextInt(n)
                if (i == j) return@repeat
                fun normal(k: Int) = doubleArrayOf(ra[3 * k + 1] * rb[3 * k + 2] - ra[3 * k + 2] * rb[3 * k + 1], ra[3 * k + 2] * rb[3 * k] - ra[3 * k] * rb[3 * k + 2], ra[3 * k] * rb[3 * k + 1] - ra[3 * k + 1] * rb[3 * k])
                val u = normal(i); val v = normal(j)
                t[0] = u[1] * v[2] - u[2] * v[1]; t[1] = u[2] * v[0] - u[0] * v[2]; t[2] = u[0] * v[1] - u[1] * v[0]
                val l = sqrt(t[0] * t[0] + t[1] * t[1] + t[2] * t[2])
                if (l < 1e-9) return@repeat
                for (c in 0 until 3) t[c] /= l
                var got = 0
                for (k in 0 until n) if (off(rb, t, k) < tol) got++
                if (got > best) { best = got; bestYaw = yaw; t.copyInto(bestT) }
            }
        }
        if (best < LEAST || best < 0.25 * n) return emptyList()
        // what's a little out for a gimbal or compass a little off is let by: the fit has the last word
        val rb = rays(ScoutCamera.turn(cb.yaw + bestYaw, cb.tilt, 0.0), q)
        return m.filterIndexed { k, _ -> off(rb, bestT, k) < 2.5 * tol }
    }

    /** Matches joined up into features seen in several pictures: [(camera, its feature)]. One with two features of the same picture is a mistake, and left out. */
    private fun tracks(n: Int, sizes: List<Int>, pairs: List<IntArray>, good: List<List<Pair<Int, Int>>>): List<List<IntArray>> {
        val from = IntArray(n + 1); for (i in 0 until n) from[i + 1] = from[i] + sizes[i]
        val up = IntArray(from[n]) { it }
        fun root(a: Int): Int { var r = a; while (up[r] != r) { up[r] = up[up[r]]; r = up[r] }; return r }
        for ((k, p) in pairs.withIndex()) for ((a, b) in good[k]) { val x = root(from[p[0]] + a); val y = root(from[p[1]] + b); if (x != y) up[x] = y }
        val by = HashMap<Int, ArrayList<IntArray>>()
        for (c in 0 until n) for (f in 0 until sizes[c]) by.getOrPut(root(from[c] + f)) { ArrayList(4) }.add(intArrayOf(c, f))
        return by.values.filter { t -> t.size > 1 && t.map { it[0] }.toSet().size == t.size }
    }

    internal class Obs(val cam: Int, val u: Double, val v: Double)

    /** The fit: cameras, the lens and the features' places, by least squares with the features' places solved for first. */
    internal class Fit(first: List<ScoutCamera>, private val at: List<Double>, start: ScoutLens, val obs: List<List<Obs>>) {
        var cams = first; var lens = start
        private val said = first; private val f0 = start.f
        val pts = DoubleArray(obs.size * 3); val on = BooleanArray(obs.size)
        private val skip = obs.map { BooleanArray(it.size) }

        /** Puts each feature where its rays pass nearest one another; those whose rays are within `least` degrees of each other are left out. */
        fun place(least: Double) {
            val bound = cos(least / 180 * PI)
            for (k in obs.indices) {
                on[k] = false
                val a = Array(3) { DoubleArray(3) }; val b = DoubleArray(3); val rays = ArrayList<DoubleArray>()
                for ((i, o) in obs[k].withIndex()) {
                    if (skip[k][i]) continue
                    val c = cams[o.cam]; val r = c.r; val x0 = o.u / lens.f; val y0 = o.v / lens.f
                    var x = x0; var y = y0
                    repeat(3) { val g = 1 + lens.k * (x * x + y * y); x = x0 / g; y = y0 / g }
                    val d = DoubleArray(3) { r[it] * x + r[3 + it] * y + r[6 + it] }
                    val l = sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]); for (e in 0 until 3) d[e] /= l
                    rays.add(d)
                    val p = doubleArrayOf(c.x, c.y, c.z)
                    for (e in 0 until 3) for (g in 0 until 3) { val m = (if (e == g) 1.0 else 0.0) - d[e] * d[g]; a[e][g] += m; b[e] += m * p[g] }
                }
                if (rays.size < 2) continue
                var wide = 1.0
                for (i in rays.indices) for (j in 0 until i) wide = min(wide, rays[i][0] * rays[j][0] + rays[i][1] * rays[j][1] + rays[i][2] * rays[j][2])
                if (wide > bound) continue
                val p = EyesPose.solve(a, b) ?: continue
                p.copyInto(pts, 3 * k)
                on[k] = obs[k].withIndex().all { (i, o) -> skip[k][i] || ahead(cams[o.cam], k) in 0.5..150.0 }
            }
        }

        private fun ahead(c: ScoutCamera, k: Int) = c.r[6] * (pts[3 * k] - c.x) + c.r[7] * (pts[3 * k + 1] - c.y) + c.r[8] * (pts[3 * k + 2] - c.z)

        /** How far off, pixels, an observation is (into e), or null if its feature is behind the camera. */
        private fun miss(k: Int, o: Obs, e: DoubleArray): Boolean {
            val c = cams[o.cam]; val r = c.r; val dx = pts[3 * k] - c.x; val dy = pts[3 * k + 1] - c.y; val dz = pts[3 * k + 2] - c.z
            val z = r[6] * dx + r[7] * dy + r[8] * dz
            if (z < 0.2) return false
            val x = (r[0] * dx + r[1] * dy + r[2] * dz) / z; val y = (r[3] * dx + r[4] * dy + r[5] * dz) / z
            val g = lens.f * (1 + lens.k * (x * x + y * y))
            e[0] = x * g - o.u; e[1] = y * g - o.v
            return true
        }

        /**
         * Makes everything the size, and turned the way, that the drone's words have it: pictures say nothing of either, so
         * run()'s small steps, each of which must keep the pictures fitting, would be long in getting there.
         */
        fun size() {
            var sin = 0.0; var cos = 0.0; var up = 0.0; var down = 0.0; var across = 0.0
            for (i in 1 until cams.size) {
                val c = cams[i]; val p = cams[i - 1]; val s = said[i]; val q = said[i - 1]
                val sd = hypot(SD_STEP_M, SD_SPEED * (at[i] - at[i - 1])); val v = 1 / (sd * sd)
                val ax = c.x - p.x; val ay = c.y - p.y; val az = c.z - p.z; val bx = s.x - q.x; val by = s.y - q.y; val bz = s.z - q.z
                cos += v * (ax * bx + ay * by); sin += v * (ax * by - ay * bx); up += v * az * bz; down += v * (ax * ax + ay * ay + az * az)
            }
            // the compass has its say in the turn too
            for (i in cams.indices) { val d = turned(said[i].yaw - cams[i].yaw); across += d }
            across /= cams.size
            val way = 1 / (SD_YAW * SD_YAW); val by = kotlin.math.atan2(sin + way * sin(across), cos + way * cos(across))
            // heights, against their own middle
            val mz = cams.sumOf { it.z } / cams.size; val sz = said.sumOf { it.z } / cams.size; val v = 1 / (SD_HEIGHT_M * SD_HEIGHT_M)
            for (i in cams.indices) { up += v * (cams[i].z - mz) * (said[i].z - sz); down += v * (cams[i].z - mz) * (cams[i].z - mz) }
            val k = (cos * cos(by) + sin * sin(by) + up) / down
            if (!(k > 0.2 && k < 5)) return
            val x0 = cams[0].x; val y0 = cams[0].y; val co = cos(by) * k; val si = sin(by) * k
            fun moved(x: Double, y: Double, z: Double) = doubleArrayOf(said[0].x + co * (x - x0) - si * (y - y0), said[0].y + si * (x - x0) + co * (y - y0), sz + k * (z - mz))
            cams = cams.map { c -> val m = moved(c.x, c.y, c.z); ScoutCamera(m[0], m[1], m[2], c.yaw + by, c.tilt, c.roll) }
            for (n in obs.indices) moved(pts[3 * n], pts[3 * n + 1], pts[3 * n + 2]).copyInto(pts, 3 * n)
        }

        fun drop(px: Double) {
            val e = DoubleArray(2)
            for (k in obs.indices) if (on[k]) {
                for ((i, o) in obs[k].withIndex()) if (!skip[k][i] && (!miss(k, o, e) || hypot(e[0], e[1]) > px)) skip[k][i] = true
                if (skip[k].count { !it } < 2) on[k] = false
            }
        }

        fun rms(): Double {
            var s = 0.0; var n = 0; val e = DoubleArray(2)
            for (k in obs.indices) if (on[k]) for ((i, o) in obs[k].withIndex()) if (!skip[k][i] && miss(k, o, e)) { s += e[0] * e[0] + e[1] * e[1]; n++ }
            return sqrt(s / max(n, 1))
        }

        private fun cost(px: Double): Double {
            var s = 0.0; val e = DoubleArray(2)
            for (k in obs.indices) if (on[k]) for ((i, o) in obs[k].withIndex()) if (!skip[k][i])
                s += if (miss(k, o, e)) px * px * kotlin.math.ln(1 + (e[0] * e[0] + e[1] * e[1]) / (px * px)) else px * px * 12
            held { r, _, _ -> s += r * r }
            return s
        }

        /** What the drone said, as things to hold to: each (how far off, in its own usual errors; which unknowns; its slope by each). */
        private inline fun held(each: (Double, IntArray, DoubleArray) -> Unit) {
            for (i in cams.indices) {
                val c = cams[i]; val s = said[i]; val b = 6 * i
                each((c.z - s.z) / SD_HEIGHT_M, intArrayOf(b + 2), doubleArrayOf(1 / SD_HEIGHT_M))
                each((c.yaw - s.yaw) / SD_YAW, intArrayOf(b + 3), doubleArrayOf(1 / SD_YAW))
                each((c.tilt - s.tilt) / SD_LEVEL, intArrayOf(b + 4), doubleArrayOf(1 / SD_LEVEL))
                each(c.roll / SD_LEVEL, intArrayOf(b + 5), doubleArrayOf(1 / SD_LEVEL))
                if (i == 0) {
                    each((c.x - s.x) / 0.01, intArrayOf(b), doubleArrayOf(100.0)); each((c.y - s.y) / 0.01, intArrayOf(b + 1), doubleArrayOf(100.0))
                    continue
                }
                val p = cams[i - 1]; val q = said[i - 1]; val a = b - 6
                val sd = hypot(SD_STEP_M, SD_SPEED * (at[i] - at[i - 1]))
                each((c.x - p.x - s.x + q.x) / sd, intArrayOf(b, a), doubleArrayOf(1 / sd, -1 / sd))
                each((c.y - p.y - s.y + q.y) / sd, intArrayOf(b + 1, a + 1), doubleArrayOf(1 / sd, -1 / sd))
                each((c.z - p.z - s.z + q.z) / sd, intArrayOf(b + 2, a + 2), doubleArrayOf(1 / sd, -1 / sd))
                each((c.yaw - p.yaw - s.yaw + q.yaw) / SD_YAW_STEP, intArrayOf(b + 3, a + 3), doubleArrayOf(1 / SD_YAW_STEP, -1 / SD_YAW_STEP))
            }
            val g = 6 * cams.size
            each((lens.f / f0 - 1) / SD_LENS, intArrayOf(g), doubleArrayOf(1 / SD_LENS / f0))
            each(lens.k / SD_BEND, intArrayOf(g + 1), doubleArrayOf(1 / SD_BEND))
        }

        /** Some rounds of Levenberg-Marquardt; matches off by more than about `px` pixels count for less and less. */
        fun run(rounds: Int, px: Double) {
            val nc = cams.size; val size = 6 * nc + 2; var damp = 1e-4; var was = cost(px)
            var round = 0
            while (round++ < rounds) {
                val a = DoubleArray(size * size); val b = DoubleArray(size)
                held { r, at, by -> for (i in at.indices) { b[at[i]] -= by[i] * r; for (j in at.indices) a[at[i] * size + at[j]] += by[i] * by[j] } }
                val turns = cams.map { c -> val e = 1e-6
                    Array(3) { m -> val q = ScoutCamera.turn(c.yaw + if (m == 0) e else 0.0, c.tilt + if (m == 1) e else 0.0, c.roll + if (m == 2) e else 0.0); DoubleArray(9) { (q[it] - c.r[it]) / e } } }
                val inv = DoubleArray(obs.size * 9); val gp = DoubleArray(obs.size * 3); val ws = arrayOfNulls<Array<DoubleArray?>>(obs.size)
                val e = DoubleArray(2)
                for (k in obs.indices) if (on[k]) {
                    val h = DoubleArray(9); val g = DoubleArray(3); val some = obs[k]; val w = arrayOfNulls<DoubleArray>(some.size)
                    for ((n, o) in some.withIndex()) {
                        if (skip[k][n] || !miss(k, o, e)) continue
                        val c = cams[o.cam]; val r = c.r; val d0 = pts[3 * k] - c.x; val d1 = pts[3 * k + 1] - c.y; val d2 = pts[3 * k + 2] - c.z
                        val zz = r[6] * d0 + r[7] * d1 + r[8] * d2; val x = (r[0] * d0 + r[1] * d1 + r[2] * d2) / zz; val y = (r[3] * d0 + r[4] * d1 + r[5] * d2) / zz
                        val rr = x * x + y * y; val m = 1 + lens.k * rr; val f = lens.f
                        val uu = f * (m + 2 * lens.k * x * x); val uv = f * 2 * lens.k * x * y; val vv = f * (m + 2 * lens.k * y * y)
                        val weight = 1 / (1 + (e[0] * e[0] + e[1] * e[1]) / (px * px))
                        // slopes: 6 of the camera, 2 of the lens, 3 of the feature's place; for u then v
                        val j = DoubleArray(22)
                        fun by(col: Int, px_: Double, py: Double, pz: Double) {
                            val dx = (px_ - x * pz) / zz; val dy = (py - y * pz) / zz
                            j[col] = uu * dx + uv * dy; j[11 + col] = uv * dx + vv * dy
                        }
                        for (i in 0 until 3) { by(8 + i, r[i], r[3 + i], r[6 + i]); j[i] = -j[8 + i]; j[11 + i] = -j[19 + i] }
                        for (i in 0 until 3) { val q = turns[o.cam][i]; by(3 + i, q[0] * d0 + q[1] * d1 + q[2] * d2, q[3] * d0 + q[4] * d1 + q[5] * d2, q[6] * d0 + q[7] * d1 + q[8] * d2) }
                        j[6] = x * m; j[17] = y * m; j[7] = f * x * rr; j[18] = f * y * rr
                        val ww = DoubleArray(24)        // (camera and lens) x place
                        for (p in 0 until 8) {
                            val ip = if (p < 6) 6 * o.cam + p else 6 * nc + p - 6
                            b[ip] -= weight * (j[p] * e[0] + j[11 + p] * e[1])
                            for (q in 0 until 8) a[ip * size + (if (q < 6) 6 * o.cam + q else 6 * nc + q - 6)] += weight * (j[p] * j[q] + j[11 + p] * j[11 + q])
                            for (q in 0 until 3) ww[3 * p + q] = weight * (j[p] * j[8 + q] + j[11 + p] * j[19 + q])
                        }
                        for (p in 0 until 3) { g[p] -= weight * (j[8 + p] * e[0] + j[19 + p] * e[1]); for (q in 0 until 3) h[3 * p + q] += weight * (j[8 + p] * j[8 + q] + j[19 + p] * j[19 + q]) }
                        w[n] = ww
                    }
                    for (p in 0 until 3) h[4 * p] = h[4 * p] * (1 + damp) + 1e-6
                    val c0 = h[4] * h[8] - h[5] * h[7]; val c1 = h[5] * h[6] - h[3] * h[8]; val c2 = h[3] * h[7] - h[4] * h[6]
                    val det = h[0] * c0 + h[1] * c1 + h[2] * c2
                    if (abs(det) < 1e-18) continue
                    val v = doubleArrayOf(c0, h[2] * h[7] - h[1] * h[8], h[1] * h[5] - h[2] * h[4], c1, h[0] * h[8] - h[2] * h[6], h[2] * h[3] - h[0] * h[5], c2, h[1] * h[6] - h[0] * h[7], h[0] * h[4] - h[1] * h[3])
                    for (p in 0 until 9) { v[p] /= det; inv[9 * k + p] = v[p] }
                    g.copyInto(gp, 3 * k); ws[k] = w
                    for ((n, o) in some.withIndex()) {
                        val wn = w[n] ?: continue
                        val t = DoubleArray(24)
                        for (p in 0 until 8) for (q in 0 until 3) t[3 * p + q] = wn[3 * p] * v[q] + wn[3 * p + 1] * v[3 + q] + wn[3 * p + 2] * v[6 + q]
                        for (p in 0 until 8) b[if (p < 6) 6 * o.cam + p else 6 * nc + p - 6] -= t[3 * p] * g[0] + t[3 * p + 1] * g[1] + t[3 * p + 2] * g[2]
                        for ((l, o2) in some.withIndex()) {
                            val wl = w[l] ?: continue
                            for (p in 0 until 8) { val ip = (if (p < 6) 6 * o.cam + p else 6 * nc + p - 6) * size
                                for (q in 0 until 8) a[ip + (if (q < 6) 6 * o2.cam + q else 6 * nc + q - 6)] -= t[3 * p] * wl[3 * q] + t[3 * p + 1] * wl[3 * q + 1] + t[3 * p + 2] * wl[3 * q + 2] }
                        }
                    }
                }
                for (i in 0 until size) a[i * size + i] *= 1 + damp
                val step = cholesky(a, b, size)
                if (step == null) { damp *= 10; continue }
                val oldCams = cams; val oldLens = lens; val oldPts = pts.copyOf()
                cams = cams.mapIndexed { i, c -> val s = 6 * i; ScoutCamera(c.x + step[s], c.y + step[s + 1], c.z + step[s + 2], c.yaw + step[s + 3], c.tilt + step[s + 4], c.roll + step[s + 5]) }
                lens = ScoutLens(lens.w, lens.h, lens.f + step[6 * nc], lens.k + step[6 * nc + 1])
                for (k in obs.indices) { val w = ws[k] ?: continue
                    val g = DoubleArray(3) { gp[3 * k + it] }
                    for ((n, o) in obs[k].withIndex()) { val wn = w[n] ?: continue; for (p in 0 until 8) { val s = step[if (p < 6) 6 * o.cam + p else 6 * nc + p - 6]; for (q in 0 until 3) g[q] -= wn[3 * p + q] * s } }
                    for (p in 0 until 3) pts[3 * k + p] += inv[9 * k + 3 * p] * g[0] + inv[9 * k + 3 * p + 1] * g[1] + inv[9 * k + 3 * p + 2] * g[2]
                }
                val now = cost(px)
                if (now < was) { damp = max(damp / 20, 1e-12); if (was - now < 1e-6 * was) { was = now; break }; was = now }
                else { cams = oldCams; lens = oldLens; oldPts.copyInto(pts); damp *= 10 }
            }
        }

        /** Solves a x = b for a symmetric positive a (n x n, rows one after another), or null if it isn't. */
        private fun cholesky(a: DoubleArray, b: DoubleArray, n: Int): DoubleArray? {
            for (j in 0 until n) {
                for (i in j until n) {
                    var s = a[i * n + j]; val ii = i * n; val jj = j * n
                    for (k in 0 until j) s -= a[ii + k] * a[jj + k]
                    if (i == j) { if (s <= 0) return null; a[jj + j] = sqrt(s) } else a[ii + j] = s / a[jj + j]
                }
            }
            val x = b.copyOf()
            for (i in 0 until n) { for (k in 0 until i) x[i] -= a[i * n + k] * x[k]; x[i] /= a[i * n + i] }
            for (i in n - 1 downTo 0) { for (k in i + 1 until n) x[i] -= a[k * n + i] * x[k]; x[i] /= a[i * n + i] }
            return x
        }
    }
}
