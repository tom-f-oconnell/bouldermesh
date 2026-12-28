package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/*
 * The rock's surface from a scouting flight whose pictures Scout.kt has placed. For each picture: how far off the rock is
 * at each pixel of a small copy, by sliding its neighbours' pictures over it as if the rock were at one distance after
 * another; only what other pictures' distances bear out is kept. All of them are then averaged in a grid of small cubes,
 * and the surface is drawn where the grid goes from empty to rock.
 *
 * The same grid says what was seen through to rock behind it, and so is empty. Everywhere else nothing is known: a tree, or
 * rock that no picture showed. The planner keeps out of it (flightrock.Solid.dark).
 */

/**
 * A scouted wall as the planner's meshes are: a GLB (x east, y up, z south, metres) and what's known to be empty.
 *
 * @property images which cameras of the path the GLB's images 0, 1, … are, as their pictures were (not straightened).
 * @property low the first corner of the grid of `n` cells of `cell` metres (x, y, z as the GLB's); empty: a byte each, 1 for
 *   seen to be empty, 2 where the drone itself was, x changing slowest.
 * @property middle the middle of the surface's box.
 */
class ScoutRock(val glb: ByteArray, val images: List<Int>, val low: DoubleArray, val cell: Double, val n: IntArray, val empty: ByteArray, val middle: DoubleArray, val faces: Int, val squareM: Double)

object ScoutShape {
    private const val SIDE = 240            // the small copies' width
    private const val STEPS = 96            // distances tried
    private const val HALF = 3              // half the patch compared, less its middle
    private const val BY = 4                // neighbours each picture is compared with
    private const val LIKE = 0.55           // least likeness (-1..1) of patches to go by
    private const val AGREE = 0.03          // distances within this share are the same
    private const val VOXEL_M = 0.12
    private const val MOST_VOXELS = 5_000_000
    private const val FAR_M = 40.0          // rock further than this from the drone is left out
    private const val FREE_CELL = 3         // voxels to a side of a cell of what's empty
    private const val TRAIL_M = 0.8         // where the drone itself has been is empty, this far round
    private const val LEAST_SQUARE_M = 0.4  // smaller loose bits aren't kept as surface
    private const val IMAGES = 24

    /** A small copy of a picture, straightened, and the distances ahead at its pixels (0: not known). */
    private class Small(val cam: ScoutCamera, val grey: FloatArray) { var far = FloatArray(0) }

    fun make(path: ScoutPath, share: Share, said: (Double) -> Unit = {}, read: (Int) -> ScoutFrame): ScoutRock {
        val n = path.cameras.size
        val lens = path.lens.scaled(SIDE); val w = lens.w; val h = lens.h
        val small = arrayOfNulls<Small>(n)
        share(n) { i -> small[i] = Small(path.cameras[i], shrunk(read(path.frames[i]), lens)) }
        val s = small.map { it!! }
        // what each camera sees of the features says which are its neighbours, and how far off the rock may be
        val sees = Array(n) { ArrayList<Int>() }
        for ((k, by) in path.sees.withIndex()) for (c in by) sees[c].add(k)
        val near = List(n) { i -> neighbours(i, path, sees) }
        share(n) { i -> s[i].far = distances(s[i], near[i].take(BY).map { s[it] }, range(i, path, sees), lens) }
        said(0.6)
        val sure = arrayOfNulls<FloatArray>(n)
        share(n) { i -> sure[i] = borneOut(s[i], near[i].map { s[it] }, lens) }
        for (i in 0 until n) s[i].far = sure[i]!!
        said(0.7)
        return fuse(path, s, lens, share).also { said(1.0) }
    }

    private fun shrunk(p: ScoutFrame, lens: ScoutLens): FloatArray {
        val w = lens.w; val h = lens.h; val k = p.w.toDouble() / w; val out = FloatArray(w * h)
        val box = max(1, (k + 0.5).toInt())
        for (v in 0 until h) for (u in 0 until w) {
            val x = (u + 0.5 - w / 2.0) / lens.f; val y = (v + 0.5 - h / 2.0) / lens.f; val g = 1 + lens.k * (x * x + y * y)
            val a = ((x * g * lens.f + w / 2.0) * k - box / 2.0 + 0.5).toInt(); val b = ((y * g * lens.f + h / 2.0) * k - box / 2.0 + 0.5).toInt()
            var sum = 0; var n = 0
            for (j in b until b + box) for (i in a until a + box) if (i >= 0 && j >= 0 && i < p.w && j < p.h) { sum += p.grey[j * p.w + i].toInt() and 255; n++ }
            out[v * w + u] = if (n > 0) sum.toFloat() / n else -1f
        }
        return out
    }

    private fun ahead(c: ScoutCamera, x: Double, y: Double, z: Double) = c.r[6] * (x - c.x) + c.r[7] * (y - c.y) + c.r[8] * (z - c.z)

    private fun range(i: Int, path: ScoutPath, sees: Array<ArrayList<Int>>): Pair<Double, Double> {
        val z = sees[i].map { ahead(path.cameras[i], path.points[3 * it], path.points[3 * it + 1], path.points[3 * it + 2]) }.sorted()
        if (z.isEmpty()) return 3.0 to 30.0
        return max(0.8, z[z.size / 50] * 0.7) to min(FAR_M, z[z.size - 1 - z.size / 50] * 1.5)
    }

    /** The pictures to compare one with, best first: those that see the same features from far enough apart to tell distances, and not so far that they look unlike. */
    private fun neighbours(i: Int, path: ScoutPath, sees: Array<ArrayList<Int>>): List<Int> {
        val c = path.cameras[i]; val count = IntArray(path.cameras.size)
        for (k in sees[i]) for (j in path.sees[k]) if (j != i) count[j]++
        val z = sees[i].map { ahead(c, path.points[3 * it], path.points[3 * it + 1], path.points[3 * it + 2]) }.sorted().let { if (it.isEmpty()) 8.0 else it[it.size / 2] }
        return count.indices.filter { count[it] > 15 }.sortedByDescending { j ->
            val o = path.cameras[j]; val b = hypot(hypot(o.x - c.x, o.y - c.y), o.z - c.z) / z
            count[j] * (if (b < 0.1) b / 0.1 else if (b > 0.3) max(0.05, 1 - (b - 0.3) * 3) else 1.0)
        }.take(8)
    }

    private fun distances(a: Small, by: List<Small>, range: Pair<Double, Double>, lens: ScoutLens): FloatArray {
        val w = lens.w; val h = lens.h; val m = w * h
        val far = FloatArray(m)
        if (by.size < 2) return far
        val near = 1 / range.first; val step = (1 / range.first - 1 / range.second) / (STEPS - 1)
        val mean = FloatArray(m); val dev = FloatArray(m); val area = (2 * HALF + 1) * (2 * HALF + 1).toFloat()
        val tmp = FloatArray(m)
        box(a.grey, mean, tmp, w, h); val sq = FloatArray(m) { a.grey[it] * a.grey[it] }; box(sq, dev, tmp, w, h)
        for (i in 0 until m) { mean[i] /= area; dev[i] = sqrt(max(dev[i] / area - mean[i] * mean[i], 0f)) }
        val best = FloatArray(m) { -1f }; val bestAt = IntArray(m) { -1 }; val all = Array(STEPS) { FloatArray(m) }
        val seen = FloatArray(m); val one = FloatArray(m); val b1 = FloatArray(m); val b2 = FloatArray(m); val ab = FloatArray(m); val top = FloatArray(m); val next = FloatArray(m)
        for (s in 0 until STEPS) {
            val z = 1 / (near - s * step)
            top.fill(-1f); next.fill(-1f)
            for (o in by) {
                // the pixel's ray, z ahead, as the other camera sees it: linear in u and v
                val r = a.cam.r; val q = o.cam.r
                val t = DoubleArray(9); for (i in 0 until 3) for (j in 0 until 3) t[3 * i + j] = q[3 * i] * r[3 * j] + q[3 * i + 1] * r[3 * j + 1] + q[3 * i + 2] * r[3 * j + 2]
                val dx = a.cam.x - o.cam.x; val dy = a.cam.y - o.cam.y; val dz = a.cam.z - o.cam.z
                val e = DoubleArray(3) { q[3 * it] * dx + q[3 * it + 1] * dy + q[3 * it + 2] * dz }
                for (v in 0 until h) {
                    val y = (v + 0.5 - h / 2.0) / lens.f
                    for (u in 0 until w) {
                        val x = (u + 0.5 - w / 2.0) / lens.f
                        val cz = z * (t[6] * x + t[7] * y + t[8]) + e[2]
                        var g = -1f
                        if (cz > 0.2) {
                            val pu = (z * (t[0] * x + t[1] * y + t[2]) + e[0]) / cz * lens.f + w / 2.0 - 0.5; val pv = (z * (t[3] * x + t[4] * y + t[5]) + e[1]) / cz * lens.f + h / 2.0 - 0.5
                            if (pu >= 0 && pv >= 0 && pu < w - 1 && pv < h - 1) {
                                val iu = pu.toInt(); val iv = pv.toInt(); val fu = (pu - iu).toFloat(); val fv = (pv - iv).toFloat(); val at = iv * w + iu; val p = o.grey
                                if (p[at] >= 0 && p[at + 1] >= 0 && p[at + w] >= 0 && p[at + w + 1] >= 0)
                                    g = (p[at] * (1 - fu) + p[at + 1] * fu) * (1 - fv) + (p[at + w] * (1 - fu) + p[at + w + 1] * fu) * fv
                            }
                        }
                        val i = v * w + u
                        if (g < 0 || a.grey[i] < 0) { one[i] = 0f; seen[i] = 0f } else { one[i] = 1f; seen[i] = g }
                    }
                }
                val full = b1; box(one, full, tmp, w, h)
                for (i in 0 until m) if (full[i] < area - 0.5f) full[i] = 0f
                box(seen, b2, tmp, w, h)
                for (i in 0 until m) { ab[i] = seen[i] * a.grey[i]; seen[i] = seen[i] * seen[i] }
                box(ab, one, tmp, w, h); box(seen, ab, tmp, w, h)
                for (i in 0 until m) {
                    if (full[i] == 0f) continue
                    val mb = b2[i] / area; val vb = ab[i] / area - mb * mb
                    if (vb < 4f || dev[i] < 2f) continue        // nothing on it to tell by: sky, deep shade
                    val c = (one[i] / area - mean[i] * mb) / (dev[i] * sqrt(vb))
                    if (c > top[i]) { next[i] = top[i]; top[i] = c } else if (c > next[i]) next[i] = c
                }
            }
            val here = all[s]
            for (i in 0 until m) { here[i] = (top[i] + next[i]) / 2; if (here[i] > best[i]) { best[i] = here[i]; bestAt[i] = s } }      // the two that show it best: others may have it hidden
        }
        for (i in 0 until m) {
            val s = bestAt[i]
            if (best[i] < LIKE || s <= 0 || s >= STEPS - 1) continue
            val l = all[s - 1][i]; val r = all[s + 1][i]; val d = l - 2 * best[i] + r
            val off = if (d < -1e-6f) ((l - r) / (2 * d)).coerceIn(-0.5f, 0.5f) else 0f
            far[i] = (1 / (near - (s + off) * step)).toFloat()
        }
        return far
    }

    /** Sums over a square round each pixel; at the edges, over what there is. */
    private fun box(a: FloatArray, out: FloatArray, tmp: FloatArray, w: Int, h: Int) {
        for (v in 0 until h) { var s = 0f; val r = v * w
            for (u in 0 until min(HALF, w)) s += a[r + u]
            for (u in 0 until w) { if (u + HALF < w) s += a[r + u + HALF]; if (u - HALF - 1 >= 0) s -= a[r + u - HALF - 1]; tmp[r + u] = s } }
        for (u in 0 until w) { var s = 0f
            for (v in 0 until min(HALF, h)) s += tmp[v * w + u]
            for (v in 0 until h) { if (v + HALF < h) s += tmp[(v + HALF) * w + u]; if (v - HALF - 1 >= 0) s -= tmp[(v - HALF - 1) * w + u]; out[v * w + u] = s } }
    }

    /** Only the distances that two other pictures' own bear out. */
    private fun borneOut(a: Small, by: List<Small>, lens: ScoutLens): FloatArray {
        val w = lens.w; val h = lens.h; val out = FloatArray(w * h); val c = a.cam; val r = c.r
        for (v in 0 until h) for (u in 0 until w) {
            val z = a.far[v * w + u].toDouble()
            if (z <= 0) continue
            val x = (u + 0.5 - w / 2.0) / lens.f * z; val y = (v + 0.5 - h / 2.0) / lens.f * z
            val px = c.x + r[0] * x + r[3] * y + r[6] * z; val py = c.y + r[1] * x + r[4] * y + r[7] * z; val pz = c.z + r[2] * x + r[5] * y + r[8] * z
            var n = 0
            for (o in by) {
                val i = pixel(o.cam, lens, px, py, pz)
                if (i >= 0 && o.far[i] > 0) { val d = ahead(o.cam, px, py, pz); if (abs(o.far[i] - d) < AGREE * d) n++ }
            }
            if (n >= 2) out[v * w + u] = z.toFloat()
        }
        return out
    }

    /** Which pixel of a small copy a place is seen at, or -1. */
    private fun pixel(c: ScoutCamera, lens: ScoutLens, x: Double, y: Double, z: Double): Int {
        val r = c.r; val dx = x - c.x; val dy = y - c.y; val dz = z - c.z
        val d = r[6] * dx + r[7] * dy + r[8] * dz
        if (d < 0.2) return -1
        val u = (r[0] * dx + r[1] * dy + r[2] * dz) / d * lens.f + lens.w / 2.0; val v = (r[3] * dx + r[4] * dy + r[5] * dz) / d * lens.f + lens.h / 2.0
        return if (u < 0 || v < 0 || u >= lens.w || v >= lens.h) -1 else v.toInt() * lens.w + u.toInt()
    }

    private fun fuse(path: ScoutPath, s: List<Small>, lens: ScoutLens, share: Share): ScoutRock {
        // the box: what was seen, but for a few strays, and where the drone went
        val lo = DoubleArray(3); val hi = DoubleArray(3); val w = lens.w
        val some = Array(3) { ArrayList<Double>() }
        for (a in s) for (v in 2 until lens.h step 6) for (u in 2 until w step 6) {
            val z = a.far[v * w + u].toDouble(); if (z <= 0 || z > FAR_M) continue
            val x = (u + 0.5 - w / 2.0) / lens.f * z; val y = (v + 0.5 - lens.h / 2.0) / lens.f * z; val r = a.cam.r
            some[0].add(a.cam.x + r[0] * x + r[3] * y + r[6] * z); some[1].add(a.cam.y + r[1] * x + r[4] * y + r[7] * z); some[2].add(a.cam.z + r[2] * x + r[5] * y + r[8] * z)
        }
        if (some[0].size < 500) throw ScoutFailed("Too little of the rock could be made out: fly slower, with the rock filling the picture, and up or along it by several metres.")
        for (k in 0 until 3) {
            some[k].sort(); val m = some[k].size
            val c = s.map { when (k) { 0 -> it.cam.x; 1 -> it.cam.y; else -> it.cam.z } }
            lo[k] = min(some[k][m / 200], c.min()) - 1.0; hi[k] = max(some[k][m - 1 - m / 200], c.max()) + 1.0
        }
        val voxel = max(VOXEL_M, kotlin.math.cbrt((hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2]) / MOST_VOXELS))
        val n = IntArray(3) { ceil((hi[it] - lo[it]) / voxel / FREE_CELL).toInt() * FREE_CELL }
        val nx = n[0]; val ny = n[1]; val nz = n[2]; val thick = (3.5 * voxel).toFloat()
        val dist = FloatArray(nx * ny * nz); val weight = FloatArray(nx * ny * nz)
        share(nx) { i ->
            val x = lo[0] + (i + 0.5) * voxel
            for (a in s) for (j in 0 until ny) { val y = lo[1] + (j + 0.5) * voxel; for (k in 0 until nz) {
                val z = lo[2] + (k + 0.5) * voxel
                val at = pixel(a.cam, lens, x, y, z)
                if (at < 0) continue
                val far = a.far[at]
                if (far <= 0f) continue
                val d = far - ahead(a.cam, x, y, z).toFloat()
                if (d < -thick) continue
                val v = (i * ny + j) * nz + k; val g = 1 / max(far, 2f) / max(far, 2f)
                dist[v] = (dist[v] * weight[v] + min(d / thick, 1f) * g) / (weight[v] + g); weight[v] += g
            } }
        }
        val (at, faces) = surface(dist, weight, n, lo, voxel)
        val (pts, kept, square) = whole(at, faces)
        if (kept.size < 300) throw ScoutFailed("Too little of the rock could be made out: fly slower, with the rock filling the picture.")

        // what's empty, in the GLB's axes (x, up, south): cells all of whose voxels were seen through, and the drone's own way
        val c = FREE_CELL; val m = intArrayOf(nx / c, nz / c, ny / c); val empty = ByteArray(m[0] * m[1] * m[2])
        for (i in 0 until m[0]) for (j in 0 until m[2]) for (k in 0 until m[1]) {
            var all = true
            for (a in 0 until c) for (b in 0 until c) for (d in 0 until c) { val v = ((i * c + a) * ny + j * c + b) * nz + k * c + d; if (weight[v] <= 0f || dist[v] < 0.5f) all = false }
            if (all) empty[(i * m[1] + k) * m[2] + j] = 1
        }
        val cell = voxel * c
        for (q in 0 until s.size) for (e in 0..4) {
            val a = s[q].cam; val b = s[min(q + 1, s.size - 1)].cam; val f = e / 5.0
            val p = doubleArrayOf(a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f, a.z + (b.z - a.z) * f); val far = ceil(TRAIL_M / cell).toInt()
            val g = IntArray(3) { ((p[it] - lo[it]) / cell).toInt() }
            for (i in -far..far) for (j in -far..far) for (k in -far..far) {
                val x = g[0] + i; val y = g[1] + j; val z = g[2] + k
                if (x < 0 || y < 0 || z < 0 || x >= m[0] || y >= m[2] || z >= m[1]) continue
                if (hypot(hypot(lo[0] + (x + 0.5) * cell - p[0], lo[1] + (y + 0.5) * cell - p[1]), lo[2] + (z + 0.5) * cell - p[2]) <= TRAIL_M) empty[(x * m[1] + z) * m[2] + y] = 2
            }
        }
        val (glb, images) = dressed(path, s, lens, pts, kept)
        val box = DoubleArray(3) { k -> var a = Double.MAX_VALUE; var b = -Double.MAX_VALUE; for (f in kept) { val v = pts[3 * f + k].toDouble(); a = min(a, v); b = max(b, v) }; (a + b) / 2 }
        return ScoutRock(glb, images, doubleArrayOf(lo[0], lo[2], lo[1]), cell, m, empty, doubleArrayOf(box[0], box[2], box[1]), kept.size / 3, square)
    }

    /** The surface between empty (over 0) and rock: a point in each cube of eight voxels that it passes through, and two faces round each edge it crosses. */
    private fun surface(dist: FloatArray, weight: FloatArray, n: IntArray, lo: DoubleArray, voxel: Double): Pair<FloatArray, IntArray> {
        val (nx, ny, nz) = n; val step = intArrayOf(ny * nz, nz, 1)
        val which = HashMap<Int, Int>(); var pts = FloatArray(30000); var count = 0
        val corner = IntArray(8) { (it and 1) * step[0] + (it shr 1 and 1) * step[1] + (it shr 2) }
        for (i in 0 until nx - 1) for (j in 0 until ny - 1) for (k in 0 until nz - 1) {
            val v = (i * ny + j) * nz + k
            if (weight[v] <= 0f) continue
            var out = 0; var known = true
            for (c in corner) { if (weight[v + c] <= 0f) { known = false; break }; if (dist[v + c] > 0) out++ }
            if (!known || out == 0 || out == 8) continue
            var x = 0.0; var y = 0.0; var z = 0.0; var m = 0
            for (a in 0 until 8) for (e in 0 until 3) {
                val b = a or (1 shl e)
                if (b == a) continue
                val p = dist[v + corner[a]]; val q = dist[v + corner[b]]
                if (p > 0 == q > 0) continue
                val f = (p / (p - q)).toDouble()
                x += (a and 1) + if (e == 0) f else 0.0; y += (a shr 1 and 1) + if (e == 1) f else 0.0; z += (a shr 2) + if (e == 2) f else 0.0; m++
            }
            if (3 * count + 3 > pts.size) pts = pts.copyOf(pts.size * 2)
            pts[3 * count] = (lo[0] + (i + 0.5 + x / m) * voxel).toFloat(); pts[3 * count + 1] = (lo[1] + (j + 0.5 + y / m) * voxel).toFloat(); pts[3 * count + 2] = (lo[2] + (k + 0.5 + z / m) * voxel).toFloat()
            which[v] = count++
        }
        var faces = IntArray(60000); var f = 0
        for (v in which.keys.sorted()) for (e in 0 until 3) {
            // the edge from this cube's first corner along axis e, and the four cubes round it
            val p = dist[v]; val q = dist[v + step[e]]
            if (p > 0 == q > 0) continue
            val a = step[(e + 1) % 3]; val b = step[(e + 2) % 3]
            val i0 = which[v] ?: continue; val i1 = which[v - a] ?: continue; val i2 = which[v - a - b] ?: continue; val i3 = which[v - b] ?: continue
            if (f + 6 > faces.size) faces = faces.copyOf(faces.size * 2)
            // facing the empty side; turned over once more as the GLB's axes are the other hand
            for (t in if (p > 0) intArrayOf(i0, i1, i2, i0, i2, i3) else intArrayOf(i0, i2, i1, i0, i3, i2)) faces[f++] = t
        }
        return pts.copyOf(3 * count) to faces.copyOf(f)
    }

    /** The surface without its small loose bits, and its area. */
    private fun whole(pts: FloatArray, faces: IntArray): Triple<FloatArray, IntArray, Double> {
        val up = IntArray(pts.size / 3) { it }
        fun root(a: Int): Int { var r = a; while (up[r] != r) { up[r] = up[up[r]]; r = up[r] }; return r }
        for (f in faces.indices step 3) { val a = root(faces[f]); val b = root(faces[f + 1]); if (a != b) up[a] = b; val c = root(faces[f + 2]); val d = root(faces[f]); if (c != d) up[c] = d }
        val area = DoubleArray(pts.size / 3)
        fun size(f: Int): Double {
            fun d(a: Int, b: Int, k: Int) = (pts[3 * b + k] - pts[3 * a + k]).toDouble()
            val a = faces[f]; val b = faces[f + 1]; val c = faces[f + 2]; val ux = d(a, b, 0); val uy = d(a, b, 1); val uz = d(a, b, 2); val vx = d(a, c, 0); val vy = d(a, c, 1); val vz = d(a, c, 2)
            return hypot(hypot(uy * vz - uz * vy, uz * vx - ux * vz), ux * vy - uy * vx) / 2
        }
        for (f in faces.indices step 3) area[root(faces[f])] += size(f)
        val out = ArrayList<Int>(); var all = 0.0
        for (f in faces.indices step 3) if (area[root(faces[f])] >= LEAST_SQUARE_M) { all += size(f); for (k in 0 until 3) out.add(faces[f + k]) }
        return Triple(pts, out.toIntArray(), all)
    }

    /** The surface as a GLB, each face with the picture that shows it best. */
    private fun dressed(path: ScoutPath, s: List<Small>, lens: ScoutLens, pts: FloatArray, faces: IntArray): Pair<ByteArray, List<Int>> {
        val nf = faces.size / 3
        /** How well a camera shows each face: about how many pixels a metre of it takes, 0 for hidden. */
        fun shows(q: Int): FloatArray {
            val a = s[q]; val out = FloatArray(nf)
            for (f in 0 until nf) {
                val p = DoubleArray(9) { pts[3 * faces[3 * f + it / 3] + it % 3].toDouble() }
                val x = (p[0] + p[3] + p[6]) / 3; val y = (p[1] + p[4] + p[7]) / 3; val z = (p[2] + p[5] + p[8]) / 3
                val i = pixel(a.cam, lens, x, y, z)
                if (i < 0 || (0 until 3).any { pixel(a.cam, lens, p[3 * it], p[3 * it + 1], p[3 * it + 2]) < 0 }) continue
                val d = ahead(a.cam, x, y, z); val far = a.far[i]
                if (far <= 0f || abs(far - d) > 2 * AGREE * d + 0.1) continue
                val ux = p[3] - p[0]; val uy = p[4] - p[1]; val uz = p[5] - p[2]; val vx = p[6] - p[0]; val vy = p[7] - p[1]; val vz = p[8] - p[2]
                val nx = uy * vz - uz * vy; val ny = uz * vx - ux * vz; val nzz = ux * vy - uy * vx; val l = hypot(hypot(nx, ny), nzz)
                if (l < 1e-12) continue
                val e = hypot(hypot(x - a.cam.x, y - a.cam.y), z - a.cam.z)
                out[f] = (abs(nx * (x - a.cam.x) + ny * (y - a.cam.y) + nzz * (z - a.cam.z)) / l / e / d).toFloat()
            }
            return out
        }
        // the few pictures that between them show the most, one at a time
        val left = s.indices.toMutableList(); val all = Array(s.size) { shows(it) }; val best = FloatArray(nf); val by = IntArray(nf) { -1 }; val used = ArrayList<Int>()
        while (used.size < IMAGES && left.isNotEmpty()) {
            val (q, gain) = left.map { q -> q to all[q].let { a -> var g = 0.0; for (f in 0 until nf) if (a[f] > best[f] * 1.15f) g += (a[f] - best[f]) * if (best[f] == 0f) 3 else 1; g } }.maxBy { it.second }
            if (gain < 1e-3 * nf * 0.1) break
            left.remove(q)
            for (f in 0 until nf) if (all[q][f] > best[f] * 1.15f) { best[f] = all[q][f]; by[f] = used.size }
            used.add(q)
        }
        val bin = Bytes(); val views = ArrayList<String>(); val accessors = ArrayList<String>(); val parts = ArrayList<String>()
        fun view(from: Int) { views.add("""{"buffer":0,"byteOffset":$from,"byteLength":${bin.size - from}}""") }
        for (g in -1 until used.size) {
            val mine = (0 until nf).filter { by[it] == g }
            if (mine.isEmpty()) continue
            val at = HashMap<Int, Int>(); val order = ArrayList<Int>(); val index = IntArray(mine.size * 3)
            for ((k, f) in mine.withIndex()) for (e in 0 until 3) { val v = faces[3 * f + e]; index[3 * k + e] = at.getOrPut(v) { order.add(v); order.size - 1 } }
            var from = bin.size; val lo = FloatArray(3) { Float.MAX_VALUE }; val hi = FloatArray(3) { -Float.MAX_VALUE }
            for (v in order) for (k in 0 until 3) { val x = pts[3 * v + intArrayOf(0, 2, 1)[k]]; lo[k] = min(lo[k], x); hi[k] = max(hi[k], x); bin.int(x.toRawBits()) }
            view(from)
            accessors.add("""{"bufferView":${views.size - 1},"componentType":5126,"count":${order.size},"type":"VEC3","min":[${lo.joinToString(",")}],"max":[${hi.joinToString(",")}]}""")
            var uv = ""
            if (g >= 0) {
                from = bin.size; val c = path.cameras[used[g]]; val r = c.r
                for (v in order) {
                    val dx = pts[3 * v] - c.x; val dy = pts[3 * v + 1] - c.y; val dz = pts[3 * v + 2] - c.z; val d = r[6] * dx + r[7] * dy + r[8] * dz
                    val x = (r[0] * dx + r[1] * dy + r[2] * dz) / d; val y = (r[3] * dx + r[4] * dy + r[5] * dz) / d; val m = 1 + lens.k * (x * x + y * y)
                    bin.int((x * m * lens.f / lens.w + 0.5).toFloat().toRawBits()); bin.int((y * m * lens.f / lens.h + 0.5).toFloat().toRawBits())
                }
                view(from); accessors.add("""{"bufferView":${views.size - 1},"componentType":5126,"count":${order.size},"type":"VEC2"}"""); uv = ""","TEXCOORD_0":${accessors.size - 1}"""
            }
            from = bin.size; for (i in index) bin.int(i)
            view(from); accessors.add("""{"bufferView":${views.size - 1},"componentType":5125,"count":${index.size},"type":"SCALAR"}""")
            parts.add("""{"attributes":{"POSITION":${accessors.size - if (g >= 0) 3 else 2}$uv},"indices":${accessors.size - 1}${if (g >= 0) ""","material":$g""" else ""}}""")
        }
        fun list(f: (Int) -> String) = used.indices.joinToString(",", "[", "]") { f(it) }
        val json = """{"asset":{"version":"2.0","generator":"BoulderMesh Flyer"},"scene":0,"scenes":[{"nodes":[0]}],"nodes":[{"mesh":0}],"meshes":[{"primitives":[${parts.joinToString(",")}]}],""" +
            """"materials":${list { """{"pbrMetallicRoughness":{"baseColorTexture":{"index":$it},"metallicFactor":0}}""" }},"textures":${list { """{"source":$it}""" }},"images":${list { """{"uri":"image$it"}""" }},""" +
            """"accessors":[${accessors.joinToString(",")}],"bufferViews":[${views.joinToString(",")}],"buffers":[{"byteLength":${bin.size}}]}"""
        val head = json.encodeToByteArray().let { it + ByteArray((4 - it.size % 4) % 4) { 32 } }
        val out = Bytes()
        out.int(0x46546c67); out.int(2); out.int(12 + 8 + head.size + 8 + bin.size); out.int(head.size); out.int(0x4e4f534a); out.all(head, head.size); out.int(bin.size); out.int(0x004e4942); out.all(bin.b, bin.size)
        return out.b.copyOf(out.size) to used
    }

    /** Bytes written one after another, numbers with their lowest first. */
    private class Bytes { var b = ByteArray(1 shl 16); var size = 0
        private fun room(n: Int) { if (size + n > b.size) b = b.copyOf(max(b.size * 2, size + n)) }
        fun int(v: Int) { room(4); for (k in 0 until 4) b[size++] = (v shr 8 * k).toByte() }
        fun all(a: ByteArray, n: Int) { room(n); a.copyInto(b, size, 0, n); size += n }
    }
}
