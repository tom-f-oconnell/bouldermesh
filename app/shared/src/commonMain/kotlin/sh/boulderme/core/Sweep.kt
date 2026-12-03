package sh.boulderme.core

import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.sqrt
import kotlin.random.Random

/**
 * A gym capture with no tapping: a climb, or a section of wall, framed in the picture from where all of it is seen.
 * The wall there is the plane most of the points the phone tracks in the picture lie on, and the part of it in the
 * picture that has such points is cut into cells (CELL_M across), each then wanted from VIEWS directions as finely as GSD_M (or as a phone
 * held up can, for one out of reach). Nothing is told apart on the phone: the server finds the holds in the mesh, as
 * it does in any gym capture's.
 */
object Sweep {
    const val CLIMB = "climb"
    const val WALL = "wall"
    /** How a gym capture goes, as the apps offer it: by a tapped hold's colour (null), or with no tapping. */
    val KINDS: List<Pair<String?, String>> = listOf(
        null to "Tap a hold: its colour finds the climb's others",
        CLIMB to "No tapping: all holds of a climb",
        WALL to "No tapping: a section of wall")

    const val CELL_M = 0.4              // cells this far apart: a photo from the distance GSD_M asks for has a few of them in
    const val GSD_M = 0.0007            // what each cell is wanted at, metres a pixel: about a metre off, on a phone's main camera
    const val VIEWS = 3                 // directions, Orbit.VIEW_DEG apart: enough for the holds' relief
    const val MOST_CELLS = 150          // more than this is more wall than one capture should take
    const val LEAST_POINTS = 30         // points on the wall's plane before it's believed
    const val ON_PLANE_M = 0.05         // a point this near the plane is on it
    const val HAS_POINTS = 4            // tracked points on the wall in and round a cell (its own count twice) for it to be part of it
    const val SNAP_M = 0.12             // a cell is put on the tracked points within this of its line of sight, where there are some
    const val INSET = 0.06              // of the picture's sides left out: what's at its edges is rarely meant
    const val PHONE_Y_M = 1.4           // how high above the floor a phone is held, for where the floor is when nothing says
    const val STEADY_S = 1.2            // held this still for this long, a framed section starts
    const val STEADY_RAD_S = 0.12

    /**
     * A section of wall as framed: its middle, which way it faces, its cells (none if there'd be more than MOST_CELLS:
     * `tooBig`), its size across and up, and how many tracked points said where it is.
     */
    class Section(val centre: Vec3, val normal: Vec3, val cells: List<Vec3>, val widthM: Double, val heightM: Double, val onPlane: Int, val tooBig: Boolean = false)

    /**
     * The section of wall a camera frames, from the points the phone tracks; null if too few of those in the picture
     * lie on one plane to say where the wall is.
     */
    fun section(pose: CameraPose, points: Collection<Vec3>, random: Random = Random(1)): Section? {
        val l = pose.lens
        val all = points.filter { p ->
            val at = pose.project(p) ?: return@filter false
            at.depth in 0.3..30.0 && at.u in l.w * INSET..l.w * (1 - INSET) && at.v in l.h * INSET..l.h * (1 - INSET)
        }
        val inView = if (all.size > 600) all.shuffled(random).take(600) else all
        if (inView.size < LEAST_POINTS) return null
        // the plane most of them lie on (RANSAC), facing the camera
        var best: Pair<Vec3, Double>? = null; var bestN = 0
        repeat(200) {
            val a = inView[random.nextInt(inView.size)]; val b = inView[random.nextInt(inView.size)]; val c = inView[random.nextInt(inView.size)]
            val n = ((b - a) cross (c - a)).takeIf { it.norm > 1e-6 }?.unit() ?: return@repeat
            val d = n dot a
            val count = inView.count { abs((it dot n) - d) <= ON_PLANE_M }
            if (count > bestN) { bestN = count; best = n to d }
        }
        val (n0, d0) = best ?: return null
        if (bestN < LEAST_POINTS) return null
        val on = inView.filter { abs((it dot n0) - d0) <= ON_PLANE_M }
        val (n1, d1) = fit(on) ?: (n0 to d0)
        val n = if ((pose.centre dot n1) - d1 < 0) -n1 else n1
        val d = if (n == n1) d1 else -d1
        // the part of the plane in the picture that the phone has found points on: a plane goes on past the wall's
        // edges, and seen at a slant, the picture's edges meet it far off
        var across = Vec3.UP cross n
        if (across.norm < 0.3) across = Vec3(1.0, 0.0, 0.0) cross n
        across = across.unit(); val up = n cross across
        val wall = all.filter { abs((it dot n) - d) <= ON_PLANE_M }.map { (it dot across) to (it dot up) }
        val x0 = wall.minOf { it.first }; val x1 = wall.maxOf { it.first }; val y0 = wall.minOf { it.second }; val y1 = wall.maxOf { it.second }
        val nx = max(1, ceil((x1 - x0) / CELL_M).toInt()); val ny = max(1, ceil((y1 - y0) / CELL_M).toInt())
        val mid = across * ((x0 + x1) / 2) + up * ((y0 + y1) / 2) + n * d
        if (nx * ny > MOST_CELLS * 4) return Section(mid, n, emptyList(), x1 - x0, y1 - y0, on.size, tooBig = true)
        // points counted by cell, and a cell kept with HAS_POINTS in it or next to it
        val count = Array(ny) { IntArray(nx) }
        for ((x, y) in wall) count[((y - y0) / (y1 - y0 + 1e-9) * ny).toInt().coerceIn(0, ny - 1)][((x - x0) / (x1 - x0 + 1e-9) * nx).toInt().coerceIn(0, nx - 1)]++
        val kept = ArrayList<Pair<Double, Double>>()
        for (j in 0 until ny) for (i in 0 until nx) {
            var near = 0
            for (dj in -1..1) for (di in -1..1) if (j + dj in 0 until ny && i + di in 0 until nx) near += count[j + dj][i + di] * (if (di == 0 && dj == 0) 2 else 1)
            if (near >= HAS_POINTS) kept.add(x0 + (x1 - x0) * (i + 0.5) / nx to y0 + (y1 - y0) * (j + 0.5) / ny)
        }
        if (kept.isEmpty()) return null
        val kx0 = kept.minOf { it.first } - CELL_M / 2; val kx1 = kept.maxOf { it.first } + CELL_M / 2
        val ky0 = kept.minOf { it.second } - CELL_M / 2; val ky1 = kept.maxOf { it.second } + CELL_M / 2
        val centre = across * ((kx0 + kx1) / 2) + up * ((ky0 + ky1) / 2) + n * d
        if (kept.size > MOST_CELLS) return Section(centre, n, emptyList(), kx1 - kx0, ky1 - ky0, on.size, tooBig = true)
        val cells = kept.map { (x, y) -> snap(pose.centre, across * x + up * y + n * d, points) }
        return Section(centre, n, cells, kx1 - kx0, ky1 - ky0, on.size)
    }

    /** The plane through points by least squares: its unit normal and offset (n·p = d); null for too few, or a line. */
    private fun fit(ps: List<Vec3>): Pair<Vec3, Double>? {
        if (ps.size < 3) return null
        val c = ps.fold(Vec3.ZERO) { s, p -> s + p } / ps.size.toDouble()
        val m = Array(3) { DoubleArray(3) }
        for (p in ps) { val r = (p - c).toList(); for (i in 0..2) for (j in 0..2) m[i][j] += r[i] * r[j] }
        // the smallest eigenvector: the largest of the inverse by power iteration (shifted to stay well away from singular)
        val tr = m[0][0] + m[1][1] + m[2][2]
        val a = Array(3) { i -> DoubleArray(3) { j -> (if (i == j) tr else 0.0) - m[i][j] } }
        var v = doubleArrayOf(0.3, 0.5, 0.8)
        repeat(60) {
            val w = DoubleArray(3) { i -> a[i][0] * v[0] + a[i][1] * v[1] + a[i][2] * v[2] }
            val nn = sqrt(w.sumOf { it * it }); if (nn < 1e-12) return null
            v = DoubleArray(3) { w[it] / nn }
        }
        val n = Vec3(v[0], v[1], v[2]).unit()
        return n to (n dot c)
    }

    /** A cell put where the tracked points along its line of sight from `eye` are (the nearest of them), if any are. */
    private fun snap(eye: Vec3, cell: Vec3, points: Collection<Vec3>): Vec3 {
        val dir = (cell - eye).unit(); val far = (cell - eye).norm
        val near = points.mapNotNull { p ->
            val t = (p - eye) dot dir
            if (t < 0.2 || abs(t - far) > 1.0) null else if ((eye + dir * t).distance(p) <= SNAP_M) t else null
        }.sorted()
        if (near.size < 3) return cell
        return eye + dir * near[near.size / 2]
    }

    /** What a sweep's cell is wanted at: GSD_M, or as finely as a phone held up below it can, for one out of reach. */
    fun gsdFor(p: Vec3, floorY: Double, fx: Double): Double {
        val above = max(0.0, p.y - (floorY + Gym.REACH_M))
        return max(GSD_M, kotlin.math.hypot(above, Gym.STANDOFF_M) / fx * Gym.BEST_SLACK)
    }

    /** What a part of it is called in the words at the top. */
    fun called(kind: String?): String = if (kind == CLIMB) "this part of the climb" else "this part of the wall"
}
