package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tan
import kotlin.random.Random
import sh.boulderme.core.Quat
import sh.boulderme.core.Sift
import sh.boulderme.core.Vec3

/*
 * Where a camera is from a picture of a flat wall: features whose places on the wall are known (from the plan's
 * photo, or from an earlier frame that was itself placed) are matched to the live frame's, and the camera is put
 * where those places would be seen as they are. All in the flight frame (Fly.kt), metres.
 */

/** A pinhole camera's picture: `f` pixels of focal length, the middle at (cx, cy), in Sift's pixels (first centre at 0). */
class EyesLens(val w: Int, val h: Int, hfovDeg: Double) {
    val f = w / 2.0 / tan(hfovDeg * kotlin.math.PI / 360)
    val cx = (w - 1) / 2.0
    val cy = (h - 1) / 2.0
}

/** A camera in the flight frame: where it is, and its right, down and ahead as unit vectors. */
class EyesCamera(val at: Vec3, val right: Vec3, val down: Vec3, val ahead: Vec3) {
    val turn: Double get() = atan2(ahead.x, -ahead.y) * DEG
    val tilt: Double get() = asin(ahead.z.coerceIn(-1.0, 1.0)) * DEG
    /** How far the picture is turned about the way it looks, degrees: a gimbal keeps this near 0. */
    val roll: Double get() = atan2(right.z, -down.z) * DEG
    val place: Place get() = Place(at.x, at.y, at.z, turn, tilt)

    /** A point as the camera has it: x right, y down, z ahead. */
    fun see(p: Vec3): Vec3 { val d = p - at; return Vec3(d dot right, d dot down, d dot ahead) }

    fun turned(by: Vec3, moved: Vec3): EyesCamera {
        val a = by.norm
        val q = if (a < 1e-12) Quat.IDENTITY else Quat.axisAngle(by, a)
        val r = q.rotate(right).unit()
        val d0 = q.rotate(down)
        val d = (d0 - r * (d0 dot r)).unit()
        return EyesCamera(at + moved, r, d, d cross r)      // the flight frame is left-handed: ahead is down x right in its numbers
    }

    companion object {
        const val DEG = 180 / kotlin.math.PI

        /** The camera of a drone at a place: no roll, as its gimbal holds it. */
        fun of(p: Place): EyesCamera {
            val t = p.turn / DEG; val e = p.tilt / DEG
            val ahead = Vec3(sin(t) * cos(e), -cos(t) * cos(e), sin(e))
            val right = Vec3(cos(t), sin(t), 0.0)
            return EyesCamera(Vec3(p.x, p.y, p.z), right, right cross ahead, ahead)
        }
    }
}

/**
 * The wall's plane in the flight frame: through the frame's origin, `along` it to the right and `up` it (leaning
 * with the wall), `into` it square away from whoever faces it.
 */
class EyesPlane(val along: Vec3, val up: Vec3) {
    val into: Vec3 = along cross up

    fun at(s: Double, h: Double): Vec3 = along * s + up * h

    /** Where on the wall (s, h) a ray from `from` along `dir` lands, or null if it runs beside or away from it. */
    fun hit(from: Vec3, dir: Vec3): Pair<Double, Double>? {
        val across = dir dot into
        if (across < dir.norm * COS_MOST) return null
        val k = -(from dot into) / across
        if (k <= 0) return null
        val p = from + dir * k
        return (p dot along) to (p dot up)
    }

    companion object {
        /** A ray more than 80 degrees off square to the wall is taken as missing it (flightgeom.MOST_AWAY). */
        val COS_MOST = cos(80 / EyesCamera.DEG)

        /** The plane of a wall leaning `leanDeg` (over 0: overhanging), as flightgeom.Wall.flight() has it. */
        fun leaning(leanDeg: Double): EyesPlane {
            val l = leanDeg / EyesCamera.DEG
            return EyesPlane(Vec3(1.0, 0.0, 0.0), Vec3(0.0, sin(l), cos(l)))
        }
    }
}

/**
 * Features with known places on the wall, to place a frame by.
 *
 * @property s, h each feature's place on the wall, metres.
 * @property sdM how far off those places may be as a whole: 0 for the plan's photo (the plan is taken at its word),
 *   the placed frame's own sdM for an earlier frame.
 * @property from where the picture was taken from, if known.
 */
class EyesRef(val sift: Sift, val s: DoubleArray, val h: DoubleArray, val sdM: Double, val from: Vec3?, val name: String)

/** A frame placed against a reference: the camera, how many matches agreed, how far off they were, and the sd of the place. */
class EyesPlaced(val camera: EyesCamera, val inliers: Int, val matches: Int, val rmsPx: Double, val sdM: Double, val by: String)

object EyesPose {
    const val RATIO = 0.8
    /** How far, in pixels of a frame 640 wide, a match may be from where the place found puts it. */
    const val INLIER_PX = 2.5
    private const val ROUNDS = 400
    /** How far the gimbal's tilt and level are off, degrees: about this. */
    const val LEVEL_SD = 1.0

    /** Only the features of `f` for which `keep` is true. */
    fun only(f: Sift, keep: (Int) -> Boolean): Sift {
        val ix = (0 until f.size).filter(keep)
        val d = ByteArray(ix.size * 128)
        for ((n, i) in ix.withIndex()) f.desc.copyInto(d, n * 128, i * 128, i * 128 + 128)
        return Sift(FloatArray(ix.size) { f.xs[ix[it]] }, FloatArray(ix.size) { f.ys[ix[it]] }, FloatArray(ix.size) { f.response[ix[it]] }, d)
    }

    /**
     * Features of `a` matched to features of `b`: (a's, b's), each of b's once, by Lowe's ratio.
     */
    fun match(a: Sift, b: Sift, ratio: Double = RATIO): List<Pair<Int, Int>> {
        if (b.size < 2) return emptyList()
        val r2 = ratio * ratio
        val best = IntArray(a.size) { -1 }; val dist = LongArray(a.size)
        val d = b.desc; val q = a.desc; val qi = IntArray(128)
        for (i in 0 until a.size) {
            for (t in 0 until 128) qi[t] = q[i * 128 + t].toInt() and 0xff
            var one = Long.MAX_VALUE; var at = -1; var two = Long.MAX_VALUE
            for (e in 0 until b.size) {
                var sum = 0L; val base = e * 128; var t = 0
                while (t < 128) {
                    val end = t + 32
                    while (t < end) { val x = qi[t] - (d[base + t].toInt() and 0xff); sum += x * x; t++ }
                    if (sum >= two) break
                }
                if (sum < one) { two = one; one = sum; at = e } else if (sum < two) two = sum
            }
            if (at >= 0 && one <= r2 * two) { best[i] = at; dist[i] = one }
        }
        val taken = HashMap<Int, Int>()
        for (i in 0 until a.size) {
            val e = best[i]
            if (e < 0) continue
            val was = taken[e]
            if (was == null || dist[i] < dist[was]) taken[e] = i
        }
        return taken.map { (e, i) -> i to e }.sortedBy { it.first }
    }

    /**
     * Where the camera of a frame is, from its features matched to a reference's; null if too few agree or the
     * place they agree on is one a drone's camera can't have.
     *
     * @param least fewest agreeing matches to go by.
     * @param why told, in a few words, what stopped it when it returns null.
     */
    fun place(frame: Sift, lens: EyesLens, ref: EyesRef, plane: EyesPlane, least: Int, random: Random, why: (String) -> Unit = {}): EyesPlaced? {
        val pairs = match(frame, ref.sift)
        val n = pairs.size
        if (n < least) return null.also { why("$n of ${frame.size} features matched") }
        val s = DoubleArray(n) { ref.s[pairs[it].second] }; val h = DoubleArray(n) { ref.h[pairs[it].second] }
        val x = DoubleArray(n) { (frame.xs[pairs[it].first] - lens.cx) / lens.f }; val y = DoubleArray(n) { (frame.ys[pairs[it].first] - lens.cy) / lens.f }
        val tol = INLIER_PX * lens.w / 640.0 / lens.f
        var best: List<Int> = emptyList()
        var round = 0; var rounds = ROUNDS
        val pick = IntArray(4)
        while (round++ < rounds) {
            for (k in 0 until 4) { var v: Int; do { v = random.nextInt(n) } while ((0 until k).any { pick[it] == v }); pick[k] = v }
            val hm = homography(pick.asList(), s, h, x, y) ?: continue
            if (camera(hm, plane) == null) continue
            val agree = (0 until n).filter { off(hm, s[it], h[it], x[it], y[it]) < tol }
            if (agree.size > best.size) {
                best = agree
                val share = agree.size.toDouble() / n      // rounds enough to have found four good ones 99.9% of the time
                rounds = min(ROUNDS, max(30, (-6.9 / kotlin.math.ln(1 - share * share * share * share + 1e-12)).toInt() + 1))
            }
        }
        if (best.size < least) return null.also { why("${best.size} of $n matches agree") }
        var cam = homography(best, s, h, x, y)?.let { camera(it, plane) } ?: return null
        var agree = best
        var sd = 0.0; var rms = 0.0
        for (pass in 0 until 3) {
            val (c, spread) = refine(cam, plane, agree, s, h, x, y, lens.f) ?: return null
            cam = c
            agree = (0 until n).filter { i -> val e = miss(cam, plane, s[i], h[i], x[i], y[i]); e != null && e < tol }
            if (agree.size < least) return null.also { why("${agree.size} of $n matches agree") }
            rms = sqrt(agree.sumOf { i -> miss(cam, plane, s[i], h[i], x[i], y[i])!!.let { it * it } } / agree.size) * lens.f
            sd = spread * max(rms, 0.7 * lens.w / 640.0)
        }
        return EyesPlaced(cam, agree.size, n, rms, sd, ref.name)
    }

    /** The 3x3 (its last entry 1) taking places on the wall (s, h) to a camera's picture (x, y: tangents), least squares over `ix`. */
    private fun homography(ix: List<Int>, s: DoubleArray, h: DoubleArray, x: DoubleArray, y: DoubleArray): DoubleArray? {
        val a = Array(8) { DoubleArray(8) }; val b = DoubleArray(8)
        val r = DoubleArray(8)
        fun add(v: Double) { for (i in 0 until 8) { b[i] += r[i] * v; for (j in 0 until 8) a[i][j] += r[i] * r[j] } }
        for (i in ix) {
            r.fill(0.0); r[0] = s[i]; r[1] = h[i]; r[2] = 1.0; r[6] = -x[i] * s[i]; r[7] = -x[i] * h[i]; add(x[i])
            r.fill(0.0); r[3] = s[i]; r[4] = h[i]; r[5] = 1.0; r[6] = -y[i] * s[i]; r[7] = -y[i] * h[i]; add(y[i])
        }
        return solve(a, b)
    }

    private fun off(m: DoubleArray, s: Double, h: Double, x: Double, y: Double): Double {
        val z = m[6] * s + m[7] * h + 1
        if (z <= 1e-9) return Double.MAX_VALUE
        val dx = (m[0] * s + m[1] * h + m[2]) / z - x; val dy = (m[3] * s + m[4] * h + m[5]) / z - y
        return sqrt(dx * dx + dy * dy)
    }

    /** How far (as a tangent) a place on the wall is seen from where the camera would have it; null behind the camera. */
    private fun miss(c: EyesCamera, plane: EyesPlane, s: Double, h: Double, x: Double, y: Double): Double? {
        val p = c.see(plane.at(s, h))
        if (p.z <= 1e-6) return null
        val dx = p.x / p.z - x; val dy = p.y / p.z - y
        return sqrt(dx * dx + dy * dy)
    }

    /**
     * The camera a homography from the wall stands for, or null if none does: one that isn't nearly a rigid view of
     * the plane (its two columns unequal or far from square), or a view from behind the wall.
     */
    private fun camera(m: DoubleArray, plane: EyesPlane): EyesCamera? {
        val h1 = Vec3(m[0], m[3], m[6]); val h2 = Vec3(m[1], m[4], m[7]); val h3 = Vec3(m[2], m[5], 1.0)
        val n1 = h1.norm; val n2 = h2.norm
        if (n1 < 1e-9 || n2 < 1e-9 || n1 / n2 !in 0.8..1.25 || abs(h1 dot h2) / (n1 * n2) > 0.2) return null
        val k = 2 / (n1 + n2)
        val r1 = h1.unit()
        val r2 = (h2 - r1 * (h2 dot r1)).unit()
        val r3 = r2 cross r1        // `into` as the camera has it: the flight frame is left-handed, so not r1 x r2
        // the camera's axes in the flight frame: each row of the turn that takes along, up, into to r1, r2, r3
        fun row(i: (Vec3) -> Double) = plane.along * i(r1) + plane.up * i(r2) + plane.into * i(r3)
        val right = row { it.x }; val down = row { it.y }; val ahead = row { it.z }
        val t = h3 * k
        val at = (right * t.x + down * t.y + ahead * t.z) * -1.0
        if (at dot plane.into >= 0) return null
        return EyesCamera(at, right, down, ahead)
    }

    /** refine(), for places on the wall's plane. */
    private fun refine(start: EyesCamera, plane: EyesPlane, ix: List<Int>, s: DoubleArray, h: DoubleArray, x: DoubleArray, y: DoubleArray, f: Double) =
        refine(start, ix, { plane.at(s[it], h[it]) }, x, y, f)

    /**
     * The camera moved and turned to fit the matches `ix` best, and how far off its place is likely to be, in metres,
     * for each pixel the matches are off by (from how well they pin it down).
     *
     * @param at where each match is. tilt: the gimbal's, degrees, which the picture's own tilt, and no roll, are held to
     *   within about LEVEL_SD degrees; null: only the matches count.
     */
    internal fun refine(start: EyesCamera, ix: List<Int>, at: (Int) -> Vec3, x: DoubleArray, y: DoubleArray, f: Double, tilt: Double? = null): Pair<EyesCamera, Double>? {
        var cam = start
        var spread = 0.0
        val places = ix.map(at)
        val res = DoubleArray(ix.size * 2 + 2)
        val held = if (tilt == null) 0.0 else 1 / LEVEL_SD
        fun residuals(c: EyesCamera, out: DoubleArray): Boolean {
            for ((n, i) in ix.withIndex()) {
                val p = c.see(places[n])
                if (p.z <= 1e-6) return false
                out[2 * n] = (p.x / p.z - x[i]) * f; out[2 * n + 1] = (p.y / p.z - y[i]) * f
            }
            out[2 * ix.size] = (c.tilt - (tilt ?: 0.0)) * held; out[2 * ix.size + 1] = c.roll * held
            return true
        }
        fun moved(c: EyesCamera, d: DoubleArray) = c.turned(Vec3(d[0], d[1], d[2]), Vec3(d[3], d[4], d[5]))
        for (pass in 0 until 4) {
            if (!residuals(cam, res)) return null
            val jac = Array(6) { DoubleArray(res.size) }
            val d = DoubleArray(6)
            for (k in 0 until 6) {
                val eps = if (k < 3) 1e-6 else 1e-5
                d.fill(0.0); d[k] = eps
                if (!residuals(moved(cam, d), jac[k])) return null
                for (i in res.indices) jac[k][i] = (jac[k][i] - res[i]) / eps
            }
            val a = Array(6) { i -> DoubleArray(6) { j -> var v = 0.0; for (t in res.indices) v += jac[i][t] * jac[j][t]; v } }
            val b = DoubleArray(6) { i -> var v = 0.0; for (t in res.indices) v -= jac[i][t] * res[t]; v }
            val step = solve(a.map { it.copyOf() }.toTypedArray(), b.copyOf()) ?: return null
            cam = moved(cam, step)
            // the place's variance for residuals of one pixel: the last three of the inverse's diagonal
            var v = 0.0
            for (k in 3 until 6) { val e = DoubleArray(6); e[k] = 1.0; v += (solve(a.map { it.copyOf() }.toTypedArray(), e) ?: return null)[k] }
            spread = sqrt(max(v, 0.0))
        }
        return cam to spread
    }

    /** Solves a x = b in place (Gauss, pivoting); null if a is singular. */
    internal fun solve(a: Array<DoubleArray>, b: DoubleArray): DoubleArray? {
        val n = b.size
        for (c in 0 until n) {
            var p = c
            for (r in c + 1 until n) if (abs(a[r][c]) > abs(a[p][c])) p = r
            if (abs(a[p][c]) < 1e-12) return null
            if (p != c) { val t = a[p]; a[p] = a[c]; a[c] = t; val u = b[p]; b[p] = b[c]; b[c] = u }
            for (r in c + 1 until n) {
                val k = a[r][c] / a[c][c]
                if (k == 0.0) continue
                for (j in c until n) a[r][j] -= k * a[c][j]
                b[r] -= k * b[c]
            }
        }
        val x = DoubleArray(n)
        for (r in n - 1 downTo 0) { var v = b[r]; for (j in r + 1 until n) v -= a[r][j] * x[j]; x[r] = v / a[r][r] }
        return x
    }
}
