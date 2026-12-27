package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tan
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.TimeSource
import sh.boulderme.core.Vec3

/**
 * A made-up wall: a flat plane with a rock-like pattern at every size from metres to a centimetre, seen from known
 * places through blur, noise, JPEG-like loss and other light. What PhotoEyes says is held against where the camera
 * really was. Each test prints its numbers (a line starting "EYES").
 * On the JVM only: a minute there, but some 19 more of the iPhone job when these ran natively too (Dec 27).
 */
class EyesTest {
    /** The pattern on a wall, by where on it (metres): 0..1. */
    private class Rock(private val seed: Int) {
        // a hash of the lattice point and of which size of detail it's for: a table of 256 repeated every 2.5 m at the
        // finest size, and one pattern for every size made the wall look the same from 1.9 times as far
        private fun lattice(x: Int, y: Int, o: Int): Double {
            var v = x * 374761393 + y * 668265263 + (seed + 101 * o) * 1442695041
            v = (v xor (v ushr 13)) * 1274126177
            return ((v xor (v ushr 16)) and 0xffff) / 65535.0
        }
        private fun smooth(x: Double, y: Double, o: Int): Double {
            val x0 = floor(x); val y0 = floor(y); val fx = x - x0; val fy = y - y0
            val ux = fx * fx * (3 - 2 * fx); val uy = fy * fy * (3 - 2 * fy)
            val a = lattice(x0.toInt(), y0.toInt(), o); val b = lattice(x0.toInt() + 1, y0.toInt(), o)
            val c = lattice(x0.toInt(), y0.toInt() + 1, o); val d = lattice(x0.toInt() + 1, y0.toInt() + 1, o)
            return a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy
        }
        /** @param fine the smallest detail to draw, metres (what a pixel covers): finer is averaged out, as a lens does. */
        fun at(s: Double, h: Double, fine: Double): Double {
            var v = 0.0; var power = 0.0; var size = 1.6; var weight = 1.0; var o = 0
            while (size > 0.004) {
                val k = weight * ((size / fine - 1.0) / 1.5).coerceIn(0.0, 1.0)     // fades out as it nears a pixel's size
                if (k > 0) { v += k * (smooth(s / size + 31.7, h / size + 11.3, o) - 0.5); power += k * k }
                size /= 1.9; weight *= 0.9; o++
            }
            // as much contrast from any distance: rock has grain at every size
            return if (power == 0.0) 0.5 else (0.5 + 1.1 * v / sqrt(power)).coerceIn(0.0, 1.0)
        }
    }

    private class Picture(val w: Int, val h: Int, val grey: ByteArray, val rgb: ByteArray)

    private class Harm(val blur: Int = 0, val noise: Double = 0.0, val jpeg: Double = 0.0, val gain: Double = 1.0, val gamma: Double = 1.0, val shade: Double = 0.0)

    private val away = 7.0; private val turn = 8.0; private val lean = 6.0; private val eye = 1.6
    private val photoHfov = 66.0; private val pitch = 9.0
    private val liveHfov = 71.6

    /** The wall as flightgeom.Wall has it, in the photo camera's frame. */
    private val wallAlong = Vec3(cos(turn * PI / 180), 0.0, sin(turn * PI / 180))
    private val wallOut = Vec3(sin(turn * PI / 180), 0.0, -cos(turn * PI / 180))
    private val wallOrigin = Vec3(0.0, -eye, away)
    private val wallUp = Vec3(0.0, cos(lean * PI / 180), 0.0) + wallOut * sin(lean * PI / 180)
    private val wallNormal = Vec3(0.0, -sin(lean * PI / 180), 0.0) + wallOut * cos(lean * PI / 180)
    private val plane = EyesPlane.leaning(lean)

    private fun plan(): FlightPlan = FlightPlan(
        format = FlightPlan.FORMAT, version = FlightPlan.VERSION,
        photo = FlightPlan.Photo(1280, 960, photoHfov, pitch, 0.0),
        wall = FlightPlan.Wall(wallOrigin.toList(), wallAlong.toList(), wallUp.toList(), wallNormal.toList(), lean, turn, away),
        rules = FlightPlan.Rules(nearest_plane_m = 4.0, lowest_m = 1.0, highest_m = 20.0, box = FlightPlan.Box(-20.0, 20.0, 0.0, 30.0)),
    )

    /** The photographer's camera in the flight frame: at the camera frame's origin, looking up by `pitch`. */
    private fun photographer(): EyesCamera {
        fun flight(v: Vec3) = Vec3(v dot wallAlong, v dot wallOut, v.y)
        val p = pitch * PI / 180
        val ahead = flight(Vec3(0.0, sin(p), cos(p))); val right = flight(Vec3(1.0, 0.0, 0.0))
        return EyesCamera(flight(wallOrigin * -1.0), right, right cross ahead, ahead)
    }

    /** What a camera sees of a wall: sky above it and beside it (beyond `wide` metres either way and above `high`). */
    private fun render(rock: Rock, cam: EyesCamera, w: Int, h: Int, hfov: Double, harm: Harm = Harm(), random: Random = Random(7), wide: Double = 40.0, high: Double = 40.0): Picture {
        val f = w / 2.0 / tan(hfov * PI / 360); val cx = (w - 1) / 2.0; val cy = (h - 1) / 2.0
        val lum = DoubleArray(w * h); val sky = BooleanArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            var sum = 0.0; var n = 0
            for (k in 0 until 4) {      // four rays a pixel
                val px = x + (k % 2) * 0.5 - 0.25; val py = y + (k / 2) * 0.5 - 0.25
                val dir = cam.ahead + cam.right * ((px - cx) / f) + cam.down * ((py - cy) / f)
                val at = plane.hit(cam.at, dir)
                if (at == null || abs(at.first) > wide || at.second > high || at.second < -0.5) continue
                val far = (plane.at(at.first, at.second) - cam.at).norm
                sum += rock.at(at.first, at.second, far / f); n++
            }
            if (n < 2) { sky[y * w + x] = true; lum[y * w + x] = 0.86 } else lum[y * w + x] = 0.15 + 0.6 * sum / n
        }
        var img = lum
        repeat(harm.blur) { img = box(img, w, h) }
        for (i in img.indices) {
            var v = img[i]
            if (!sky[i]) v = (v * harm.gain * (1 + harm.shade * ((i % w).toDouble() / w - 0.5))).coerceIn(0.0, 1.0).pow(harm.gamma)
            img[i] = v + harm.noise * gauss(random)
        }
        if (harm.jpeg > 0) img = lossy(img, w, h, harm.jpeg)
        val grey = ByteArray(w * h) { (img[it] * 255).roundToInt().coerceIn(0, 255).toByte() }
        val rgb = ByteArray(w * h * 3)
        for (i in 0 until w * h) {
            val v = grey[i].toInt() and 0xff
            if (sky[i]) { rgb[3 * i] = (v * 0.62).toInt().toByte(); rgb[3 * i + 1] = (v * 0.8).toInt().toByte(); rgb[3 * i + 2] = v.toByte() }
            else { rgb[3 * i] = v.toByte(); rgb[3 * i + 1] = (v * 0.95).toInt().toByte(); rgb[3 * i + 2] = (v * 0.88).toInt().toByte() }
        }
        return Picture(w, h, grey, rgb)
    }

    private fun gauss(r: Random): Double { var s = 0.0; repeat(6) { s += r.nextDouble() }; return (s - 3) * sqrt(2.0) }

    private fun box(a: DoubleArray, w: Int, h: Int): DoubleArray {
        val out = DoubleArray(a.size)
        for (y in 0 until h) for (x in 0 until w) {
            var s = 0.0; var n = 0
            for (dy in -1..1) for (dx in -1..1) { val xx = x + dx; val yy = y + dy; if (xx in 0 until w && yy in 0 until h) { s += a[yy * w + xx]; n++ } }
            out[y * w + x] = s / n
        }
        return out
    }

    /** JPEG's loss: each 8x8 block's cosine transform rounded to steps that grow with frequency (`q` times JPEG's own at about quality 50). */
    private fun lossy(a: DoubleArray, w: Int, h: Int, q: Double): DoubleArray {
        val out = a.copyOf()
        val c = Array(8) { u -> DoubleArray(8) { x -> (if (u == 0) sqrt(0.125) else 0.5) * cos((2 * x + 1) * u * PI / 16) } }
        val blk = Array(8) { DoubleArray(8) }; val t = Array(8) { DoubleArray(8) }
        var by = 0
        while (by + 8 <= h) {
            var bx = 0
            while (bx + 8 <= w) {
                for (y in 0 until 8) for (x in 0 until 8) blk[y][x] = a[(by + y) * w + bx + x] * 255 - 128
                for (u in 0 until 8) for (v in 0 until 8) { var s = 0.0; for (y in 0 until 8) for (x in 0 until 8) s += c[u][y] * c[v][x] * blk[y][x]; t[u][v] = s }
                for (u in 0 until 8) for (v in 0 until 8) { val step = q * (10 + 9.0 * (u + v)); t[u][v] = (t[u][v] / step).roundToInt() * step }
                for (y in 0 until 8) for (x in 0 until 8) { var s = 0.0; for (u in 0 until 8) for (v in 0 until 8) s += c[u][y] * c[v][x] * t[u][v]; out[(by + y) * w + bx + x] = (s + 128) / 255 }
                bx += 8
            }
            by += 8
        }
        return out
    }

    private fun telemetry(ms: Long, p: Place, v: Vec3 = Vec3.ZERO, yaw: Double = p.turn) =
        Telemetry(ms, v.x, v.y, v.z, p.z, yaw, p.tilt, null, null, 4, 14, 80, true, false, true, 50)

    private fun eyes(rock: Rock, photoHarm: Harm = Harm(blur = 1, noise = 0.01, jpeg = 0.6), detector: PersonDetector? = null): PhotoEyes {
        val photo = render(rock, photographer(), 1280, 960, photoHfov, photoHarm, wide = 9.0, high = 9.0)
        return PhotoEyes(plan(), photo.grey, 1280, 960, detector)
    }

    private fun harms(i: Int) = when (i % 4) {
        0 -> Harm(blur = 1, noise = 0.015, jpeg = 1.0)
        1 -> Harm(blur = 2, noise = 0.02, jpeg = 1.5, gain = 0.7, gamma = 1.2)
        2 -> Harm(blur = 1, noise = 0.03, jpeg = 2.0, gain = 1.25, gamma = 0.8, shade = 0.5)
        else -> Harm(blur = 2, noise = 0.02, jpeg = 1.2, gain = 0.85, shade = -0.6)
    }

    private fun randomPlace(r: Random, y0: Double, y1: Double): Place {
        val y = y0 + (y1 - y0) * r.nextDouble()
        return Place(-3 + 6 * r.nextDouble(), y, 1.5 + 4 * r.nextDouble(), -15 + 30 * r.nextDouble(), -12 + 20 * r.nextDouble())
    }

    private fun off(a: Place, b: Place) = sqrt((a.x - b.x).pow(2) + (a.y - b.y).pow(2) + (a.z - b.z).pow(2))

    @Test fun placesFromThePhoto() {
        val rock = Rock(3)
        val eyes = eyes(rock)
        val r = Random(11)
        val errs = ArrayList<Double>(); val ratios = ArrayList<Double>(); val turns = ArrayList<Double>(); var none = 0; val n = 20
        var ms = 0.0
        for (i in 0 until n) {
            val p = randomPlace(r, 3.5, 8.0)
            val pic = render(rock, EyesCamera.of(p), 1280, 720, liveHfov, harms(i), Random(i))
            val t0 = TimeSource.Monotonic.markNow()
            val seen = eyes.look(pic.grey, pic.rgb, 1280, 720, telemetry(i * 1000L, p), null)
            ms += t0.elapsedNow().inWholeMicroseconds / 1000.0
            val pose = seen.filterIsInstance<Seen.Pose>().firstOrNull()
            if (pose == null) { none++; println("EYES   no pose at $p: ${eyes.said}"); continue }
            errs.add(off(pose.place, p)); ratios.add(off(pose.place, p) / pose.sdM)
            turns.add(max(abs(pose.place.turn - p.turn), abs(pose.place.tilt - p.tilt)))
        }
        errs.sort(); ratios.sort()
        println("EYES photo: $n frames 3.5-8 m off, no pose $none; error median ${cm(errs[errs.size / 2])} worst ${cm(errs.last())}; " +
            "error/sd median ${ratios[ratios.size / 2].r2()} worst ${ratios.last().r2()}; worst angle ${turns.max().r2()} deg; look() ${(ms / n).roundToInt()} ms")
        assertTrue(none <= n / 5, "no pose for $none of $n")
        assertTrue(errs.last() < 0.35, "worst ${errs.last()}")
        assertTrue(ratios.last() < 3.0, "an error ${ratios.last()} sd")
    }

    @Test fun noPoseOnAnotherWall() {
        val eyes = eyes(Rock(3))
        val other = Rock(99)
        val r = Random(5)
        var poses = 0; val n = 12
        for (i in 0 until n) {
            val p = randomPlace(r, 3.0, 8.0)
            val pic = render(other, EyesCamera.of(p), 1280, 720, liveHfov, harms(i), Random(i))
            if (eyes.look(pic.grey, pic.rgb, 1280, 720, telemetry(i * 1000L, p), null).any { it is Seen.Pose }) poses++
        }
        println("EYES unrelated wall: $n frames, false poses $poses")
        assertEquals(0, poses)
    }

    @Test fun closerThanThePhotoMatchesByEarlierFrames() {
        val rock = Rock(3)
        val eyes = eyes(rock)
        var lines = ""; var given = 0; var worst = 0.0; var chained = 0
        val ys = listOf(4.5, 3.6, 2.9, 2.3, 1.9, 1.5, 1.2, 1.0, 0.8)
        for ((i, y) in ys.withIndex()) {
            val p = Place(0.4 + 0.05 * i, y, 2.6, 3.0, -2.0)
            val pic = render(rock, EyesCamera.of(p), 1280, 720, liveHfov, harms(i), Random(i))
            val pose = eyes.look(pic.grey, pic.rgb, 1280, 720, telemetry(i * 1000L, p), p).filterIsInstance<Seen.Pose>().firstOrNull()
            lines += "\nEYES   $y m: " + (pose?.let { "off ${cm(off(it.place, p))}, sd ${cm(it.sdM)}, ${it.inliers} agree; " } ?: "no pose; ") + eyes.said
            if (pose != null) {
                given++; worst = max(worst, off(pose.place, p) / pose.sdM)
                if (!eyes.said.startsWith("photo")) chained++
            }
        }
        println("EYES approach: ${ys.size} frames 4.5 m down to 0.8 m, poses $given, by earlier frames $chained, worst error/sd ${worst.r2()}, kept ${eyes.kept}$lines")
        assertTrue(chained >= 1, "no pose by an earlier frame")
        assertTrue(worst < 3.0, "an error $worst sd")
    }

    @Test fun rangeFromParallax() {
        val rock = Rock(3)
        val eyes = PhotoEyes(plan(), null, 0, 0)
        var lines = ""
        for ((n, y) in listOf(2.0, 4.0, 6.0).withIndex()) {
            val v = Vec3(0.0, 0.5, 0.1)     // east at 0.5 m/s: with yaw 0 (north) at turn 0, east is the wall's right
            var got: Seen.Range? = null
            for (i in 0..3) {
                val ms = n * 100_000L + i * 400L
                val p = Place(i * 0.4 * 0.5, y, 2.5 + i * 0.4 * 0.1, 0.0, 0.0)
                val pic = render(rock, EyesCamera.of(p), 1280, 720, liveHfov, harms(i), Random(i))
                eyes.look(pic.grey, null, 1280, 720, telemetry(ms, p, v, yaw = 0.0), null).filterIsInstance<Seen.Range>().firstOrNull()?.let { got = it }
            }
            val g = assertNotNull(got, "no range at $y m")
            val truth = y - 2.6 * tan(lean * PI / 180)       // the wall overhangs: at the drone's height it's nearer than at its foot
            lines += " ${truth.r2()} m: ${g.metres.r2()} +- ${g.sdM.r2()};"
            assertTrue(abs(g.metres - truth) < 2 * g.sdM, "$truth m read as ${g.metres} +- ${g.sdM}")
            assertTrue(g.sdM < 0.25 * y)
        }
        println("EYES range, 0.2 m moved sideways between frames:$lines")
    }

    @Test fun rockOrSky() {
        val rock = Rock(3)
        val on = render(rock, EyesCamera.of(Place(0.0, 5.0, 3.0, 0.0, 0.0)), 640, 360, liveHfov, harms(0))
        val above = render(rock, EyesCamera.of(Place(0.0, 5.0, 9.0, 0.0, 10.0)), 640, 360, liveHfov, harms(0), high = 8.0)
        val edge = render(rock, EyesCamera.of(Place(4.0, 5.0, 3.0, 0.0, 0.0)), 640, 360, liveHfov, harms(1), wide = 4.0)
        val a = EyesRock.share(on.grey, on.rgb, 640, 360); val b = EyesRock.share(above.grey, above.rgb, 640, 360); val c = EyesRock.share(edge.grey, edge.rgb, 640, 360)
        val grey = EyesRock.share(above.grey, null, 640, 360)
        println("EYES rock: on the wall ${a.r2()}, above its top ${b.r2()} (grey only ${grey.r2()}), at its right edge ${c.r2()}")
        assertTrue(a > 0.95); assertTrue(b < 0.1); assertTrue(c in 0.35..0.65); assertTrue(grey < 0.1)
        val green = ByteArray(64 * 64 * 3) { if (it % 3 == 1) 120 else 60 }
        assertTrue(EyesRock.share(ByteArray(64 * 64) { 100 }, green, 64, 64) < 0.05)
    }

    @Test fun climberIsFollowed() {
        val track = ClimberTrack()
        fun box(u: Double, v: Double, score: Double) = PersonBox(u - 0.04, v - 0.1, u + 0.04, v + 0.1, score)
        assertNull(track.update(listOf(box(0.5, 0.6, 0.8)), 0), "told of at first sight")
        val second = assertNotNull(track.update(listOf(box(0.5, 0.58, 0.8), box(0.2, 0.8, 0.9)), 100))
        assertTrue(abs(second.u - 0.5) < 0.01 && abs(second.h - 0.2) < 0.01)
        // missed for a frame: still told, where they were heading, less surely; someone surer elsewhere doesn't take over
        val coast = assertNotNull(track.update(listOf(box(0.2, 0.8, 0.95)), 200))
        assertTrue(abs(coast.u - 0.5) < 0.02 && coast.score < second.score)
        val back = assertNotNull(track.update(listOf(box(0.51, 0.54, 0.7), box(0.2, 0.8, 0.95)), 300))
        assertTrue(abs(back.u - 0.51) < 0.01)
        // gone for long: nothing told, then whoever is there starts afresh
        assertNull(track.update(emptyList(), 1200))
        assertNull(track.update(emptyList(), 2500))
        assertNull(track.update(listOf(box(0.2, 0.8, 0.95)), 2600))
        assertNotNull(track.update(listOf(box(0.2, 0.8, 0.95)), 2700))
        // a weak box alone starts nothing
        val fresh = ClimberTrack()
        assertNull(fresh.update(listOf(box(0.5, 0.5, 0.3)), 0)); assertNull(fresh.update(listOf(box(0.5, 0.5, 0.3)), 100))
        // through PhotoEyes: the detector is given the frame, and the climber comes out among what's seen
        val eyes = PhotoEyes(plan(), null, 0, 0, detector = { _, _, _ -> listOf(box(0.4, 0.5, 0.9)) })
        val rgb = ByteArray(64 * 36 * 3); val grey = ByteArray(64 * 36)
        val p = Place(0.0, 5.0, 2.0, 0.0, 0.0)
        eyes.look(grey, rgb, 64, 36, telemetry(0, p), null)
        assertTrue(eyes.look(grey, rgb, 64, 36, telemetry(100, p), null).any { it is Seen.Climber && abs(it.u - 0.4) < 0.01 })
        assertTrue(eyes.look(grey, null, 64, 36, telemetry(200, p), null).none { it is Seen.Pose })
    }

    private fun cm(m: Double) = "${(m * 100).roundToInt()} cm"
    private fun Double.r2() = (this * 100).roundToInt() / 100.0
}
