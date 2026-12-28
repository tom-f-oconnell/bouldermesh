package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sin
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A scouting flight along a made-up wall that faces south, with a block standing out of it: the shape made of it against the real one. */
class ScoutTest {
    private val w = 480; private val h = 270
    private val lens = ScoutLens(w, h, w / 2.0 / kotlin.math.tan(75.0 * PI / 360), 0.0)
    private val out = 1.2                                       // how far the block stands out
    private fun onBlock(x: Double, z: Double) = abs(x) < 1.5 && z > 2.5 && z < 5.0
    /** How far from the rock a place in front of the wall is, about. */
    private fun off(x: Double, y: Double, z: Double): Double {
        val dx = max(0.0, abs(x) - 1.5); val dz = max(0.0, max(2.5 - z, z - 5.0)); val dy = max(0.0, y - out)
        return minOf(y, hypot(hypot(dx, dz), dy))
    }

    private fun hash(a: Int, b: Int, c: Int): Double { var n = a * 374761393 + b * 668265263 + c * 1274126177; n = (n xor (n ushr 13)) * 1274126177; return ((n xor (n ushr 16)) and 0xffff) / 65535.0 }
    private fun noise(x: Double, z: Double, c: Int): Double {
        val i = floor(x).toInt(); val j = floor(z).toInt(); val u = x - i; val v = z - j
        return (hash(i, j, c) * (1 - u) + hash(i + 1, j, c) * u) * (1 - v) + (hash(i, j + 1, c) * (1 - u) + hash(i + 1, j + 1, c) * u) * v
    }
    private fun look(x: Double, z: Double, c: Int) = 40 + 170 * (noise(x * 2, z * 2, c) * 0.3 + noise(x * 7, z * 7, c + 1) * 0.35 + noise(x * 19, z * 19, c + 2) * 0.35)

    private fun picture(cam: ScoutCamera, ms: Long): ScoutFrame {
        val grey = ByteArray(w * h); val r = cam.r
        for (v in 0 until h) for (u in 0 until w) {
            val a = (u - (w - 1) / 2.0) / lens.f; val b = (v - (h - 1) / 2.0) / lens.f
            val dx = r[0] * a + r[3] * b + r[6]; val dy = r[1] * a + r[4] * b + r[7]; val dz = r[2] * a + r[5] * b + r[8]
            var best = Double.MAX_VALUE; var c = 0.0
            fun hit(t: Double, ok: Boolean, value: () -> Double) { if (t > 0 && t < best && ok) { best = t; c = value() } }
            if (dy < 0) {
                val t = (out - cam.y) / dy; val x = cam.x + dx * t; val z = cam.z + dz * t; hit(t, onBlock(x, z)) { look(x, z, 10) }
                val t0 = -cam.y / dy; val x0 = cam.x + dx * t0; val z0 = cam.z + dz * t0; hit(t0, true) { look(x0, z0, 20) }
            }
            for (side in listOf(-1.5, 1.5)) { val t = (side - cam.x) / dx; val y = cam.y + dy * t; val z = cam.z + dz * t; hit(t, y in 0.0..out && z > 2.5 && z < 5.0) { look(y, z, 30) * 0.8 } }
            for (level in listOf(2.5, 5.0)) { val t = (level - cam.z) / dz; val x = cam.x + dx * t; val y = cam.y + dy * t; hit(t, y in 0.0..out && abs(x) < 1.5) { look(x, y, 40) * 0.8 } }
            grey[v * w + u] = c.coerceIn(0.0, 255.0).toInt().toByte()
        }
        return ScoutFrame(ms, grey, w, h)
    }

    // up, along, down, along, up; 7 m back, a second for each metre. y is south, so the wall's faced looking north
    private val stops = listOf(doubleArrayOf(-3.0, 2.0), doubleArrayOf(-3.0, 6.0), doubleArrayOf(0.0, 6.0), doubleArrayOf(0.0, 2.0), doubleArrayOf(3.0, 2.0), doubleArrayOf(3.0, 6.0))
    private fun at(s: Double): ScoutCamera {
        var left = max(0.0, s)
        for ((a, b) in stops.zipWithNext()) {
            val n = hypot(a[0] - b[0], a[1] - b[1])
            if (left <= n) return ScoutCamera(a[0] + (b[0] - a[0]) * left / n, 7 + 0.3 * sin(s), a[1] + (b[1] - a[1]) * left / n, 0.05 * sin(s / 2), 0.04 * sin(s / 3), 0.0)
            left -= n
        }
        return ScoutCamera(stops.last()[0], 7.0, stops.last()[1], 0.0, 0.0, 0.0)
    }
    private val words = (0..180).map { i ->
        val a = at(i * 0.1 - 0.05); val b = at(i * 0.1 + 0.05); val c = at(i * 0.1)
        fun told(v: Double) = kotlin.math.round(v * 10) / 10
        Telemetry(i * 100L, told((a.y - b.y) / 0.1), told((b.x - a.x) / 0.1), told((b.z - a.z) / 0.1), told(c.z + 0.2), told(c.yaw * 180 / PI + 2), told(c.tilt * 180 / PI),
            34.0 - c.y / 111_320, -118.0 + c.x / 111_320 / kotlin.math.cos(34 * PI / 180), 5, 14, 80, true, false, true, 50)
    }
    private val alone: Share = { n, job -> for (i in 0 until n) job(i) }

    @Test fun aWallIsMadeOut() {
        val times = LongArray(35) { 500L + it * 500 }
        val read = { i: Int -> picture(at(times[i] / 1000.0 - Scout.LAG_S), times[i]) }
        val path = Scout.path(times, words, 71.6, alone, {}, read)
        val truth = path.frames.map { at(times[it] / 1000.0 - Scout.LAG_S) }
        val size = path.cameras.zipWithNext().sumOf { (a, b) -> hypot(a.x - b.x, a.z - b.z) } / truth.zipWithNext().sumOf { (a, b) -> hypot(a.x - b.x, a.z - b.z) }
        assertTrue(abs(size - 1) < 0.03, "its size is $size of the real one")
        assertTrue(abs(path.lens.hfov - 75) < 1.5, "the lens takes in ${path.lens.hfov} degrees, not 75")

        val s = ScoutShape.make(path, alone, {}, read)
        // where the frame is on the wall: by the cameras. The compass is 2 degrees out, which turns it all
        val turn = path.cameras.indices.sumOf { path.cameras[it].yaw - truth[it].yaw } / truth.size
        fun mean(l: List<ScoutCamera>, f: (ScoutCamera) -> Double) = l.sumOf(f) / l.size
        val mx = mean(path.cameras) { it.x }; val my = mean(path.cameras) { it.y }; val mz = mean(path.cameras) { it.z }
        val tx = mean(truth) { it.x }; val ty = mean(truth) { it.y }; val tz = mean(truth) { it.z }
        val c = kotlin.math.cos(-turn); val q = sin(-turn)
        fun real(x: Double, y: Double, z: Double) = doubleArrayOf(tx + (x - mx) * c - (y - my) * q, ty + (x - mx) * q + (y - my) * c, tz + z - mz)
        var known = 0; var wrong = 0; var been = 0
        for (i in 0 until s.n[0]) for (k in 0 until s.n[1]) for (j in 0 until s.n[2]) {
            val e = s.empty[(i * s.n[1] + k) * s.n[2] + j].toInt()
            if (e == 0) continue
            val p = real(s.low[0] + (i + 0.5) * s.cell, s.low[2] + (j + 0.5) * s.cell, s.low[1] + (k + 0.5) * s.cell)
            known++; if (e == 2) been++
            if (p[1] < 0.0 || off(p[0], p[1], p[2]) <= 0.0) wrong++
            assertTrue(p[1] < 9.0, "nothing's known of what's behind the drone")
        }
        assertTrue(known > 2000 && been > 50, "$known cells seen to be empty, $been flown through")
        assertTrue(wrong < known / 500, "$wrong of $known cells told empty are rock")
        assertTrue(s.squareM > 40 && s.images.size > 3, "${s.squareM} square metres")

        val o = ScoutKeep.origin(path, times, words)!!
        val first = path.cameras[0]
        assertTrue(abs((o.first - first.y / 111_320 - (34.0 - truth[0].y / 111_320)) * 111_320) < 0.5, "its place by GPS")
        assertTrue("\"scouted\":{\"low\":[" in ScoutKeep.rock("ab".repeat(6), "A \"wall\"", 1.0, 5, s, path.lens, o))
    }

    @Test fun whatCantBeMadeSaysSo() {
        val still = words.map { it.copy(vNorth = 0.0, vEast = 0.0, vUp = 0.0, heightM = 2.0, yawDeg = 0.0, tiltDeg = 0.0) }
        assertFailsWith<ScoutFailed> { Scout.path(LongArray(30) { it * 500L }, still, 71.6, alone) { error("no picture's needed to tell") } }
        val times = LongArray(20) { 500L + it * 500 }
        assertFailsWith<ScoutFailed> { Scout.path(times, words, 71.6, alone) { ScoutFrame(times[it], ByteArray(w * h) { 90 }, w, h) } }       // sky, or fog
    }

    @Test fun theDronesWordsAreKept() {
        val text = words.joinToString("\n") { ScoutKeep.line(it) } + "\n" + ScoutKeep.line(words[3]) + "\n181,0.1,0."
        val back = ScoutKeep.lines(text)
        assertEquals(words.map { it.atMs }, back.map { it.atMs })
        assertEquals(words[40].vUp, back[40].vUp); assertEquals(words[40].lng, back[40].lng)
        assertNull(ScoutKeep.lines(ScoutKeep.line(words[0].copy(lat = null, lng = null))).single().lat)
    }
}
