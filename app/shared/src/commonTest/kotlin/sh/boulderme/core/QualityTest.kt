package sh.boulderme.core

import kotlin.math.abs
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertTrue

class QualityTest {
    private val w = 1200; private val h = 900

    /** Rock, more or less: blotches at several sizes, down to a pixel. */
    private fun texture(seed: Int): ByteArray {
        val rnd = Random(seed)
        val out = DoubleArray(w * h)
        for (size in intArrayOf(64, 16, 4, 1)) {
            val gw = w / size + 2; val gh = h / size + 2
            val grid = DoubleArray(gw * gh) { rnd.nextDouble(-1.0, 1.0) }
            for (y in 0 until h) for (x in 0 until w) out[y * w + x] += grid[(y / size) * gw + x / size] * 22
        }
        return ByteArray(w * h) { (128 + out[it]).coerceIn(0.0, 255.0).toInt().toByte() }
    }

    /** The picture with across and down swapped (it's then h wide; only its middle square is looked at for sharpness). */
    private fun turned(src: ByteArray): ByteArray {
        val side = h
        val out = src.copyOf()
        for (y in 0 until side) for (x in 0 until side) out[y * w + x] = src[x * w + y]
        return out
    }

    private fun blurred(src: ByteArray, r: Int): ByteArray {
        val out = ByteArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            var sum = 0; var n = 0
            for (dx in -r..r) { val xx = x + dx; if (xx in 0 until w) { sum += src[y * w + xx].toInt() and 0xff; n++ } }
            out[y * w + x] = (sum / n).toByte()
        }
        return out
    }

    @Test fun sharpness() {
        val sharp = Quality.imageStats(texture(1), w, h)
        val other = Quality.imageStats(texture(9), w, h)
        val soft = Quality.imageStats(blurred(texture(1), 2), w, h)       // smeared 5 pixels sideways
        val softer = Quality.imageStats(blurred(texture(1), 5), w, h)
        assertTrue(sharp.sharp > 0.8 && other.sharp > 0.8 && kotlin.math.abs(sharp.sharp / other.sharp - 1) < 0.1, "sharp: ${sharp.sharp}, ${other.sharp}")
        assertTrue(soft.sharp < 0.4 * sharp.sharp && softer.sharp < 0.4 * sharp.sharp, "soft: ${soft.sharp}, ${softer.sharp}, of ${sharp.sharp}")
        val downwards = Quality.imageStats(turned(blurred(turned(texture(1)), 2)), w, h)
        assertTrue(downwards.sharp < 0.4 * sharp.sharp, "smeared down the picture, not across: ${downwards.sharp}")
        assertTrue(sharp.detail > Quality.DETAIL_LEAST && sharp.clipHigh < 0.01 && sharp.clipLow < 0.01)
        assertTrue(Quality.judge(sharp, 0.4).ok)
        assertTrue(Quality.judge(soft, 0.4, usualSharp = sharp.sharp).reasons.single().contains("soft"), "against what's usual for this capture")
        assertTrue(Quality.judge(sharp.copy(sharp = 0.07), 0.4).reasons.single().contains("soft"), "or, before that's known, against a floor")
        val blank = Quality.imageStats(ByteArray(w * h) { 200.toByte() }, w, h)
        assertTrue(blank.detail < Quality.DETAIL_LEAST && Quality.judge(blank, 0.2).ok, "nothing in it to be sharp or not: not called soft")
    }

    @Test fun exposureAndMotion() {
        val bright = Quality.imageStats(ByteArray(w * h) { if (it % 3 == 0) 255.toByte() else 120.toByte() }, w, h)
        val v = Quality.judge(bright, 0.2)
        assertTrue(bright.clipHigh > 0.2 && !v.ok && v.reasons.any { "bright" in it } && v.light == "too bright", "$bright")
        // sky across the top fifth of the picture: blown out, but not where the rock is
        val sky = Quality.imageStats(ByteArray(w * h) { if (it / w < h / 5) 255.toByte() else (90 + it % 7 * 9).toByte() }, w, h)
        assertTrue(sky.clipHigh > 0.15 && sky.clipHighMid < 0.01 && Quality.judge(sky, 0.2).ok, "$sky")
        // a tenth of its middle blown out, and little of the rest
        val glare = Quality.imageStats(ByteArray(w * h) { if (it / w in h * 4 / 10 until h * 5 / 10 && it % w in w / 4 until w * 3 / 4) 255.toByte() else (90 + it % 7 * 9).toByte() }, w, h)
        assertTrue(glare.clipHigh < 0.1 && glare.clipHighMid > 0.15 && Quality.judge(glare, 0.2).reasons.single().contains("middle"), "$glare")
        // and most of it blown out, wherever
        val white = ImageStats(1.0, 8.0, 0.3, 0.0, 220.0, clipHighMid = 0.0)
        assertTrue(Quality.judge(white, 0.2).reasons.single().contains("30% of it"))
        assertTrue(Quality.judge(null, 2.4, motionLimit = null).ok, "with no limit on its motion, only its pixels decide")
        assertTrue(Quality.judge(null, 0.4, turnRadS = 0.2, turnLimit = 0.135).reasons.single().contains("turning") && Quality.judge(null, 0.4, turnRadS = 0.2).ok)
        assertTrue(Quality.judge(null, 3.0, turnRadS = 0.2, turnLimit = 0.135).reasons.single().contains("moving"), "one reason for the phone's motion, not two")
        assertTrue(Steadiness.of("relaxed") == Steadiness.RELAXED && Steadiness.of(null) == Steadiness.RELAXED && Steadiness.OFF.next() == Steadiness.STRICT)
        val dark = Quality.imageStats(ByteArray(w * h) { if (it % 2 == 0) 2 else 90 }, w, h)
        assertTrue(Quality.judge(dark, 0.2).reasons.any { "dark" in it })
        // turning 0.2 rad/s through a 1/250 s shutter at 3000 pixels of focal length: 2.4 pixels
        assertTrue(TestWorld.near(Quality.blurPx(0.2, 0.0, 0.004, 3000.0, null), 2.4, 1e-9))
        // walking at 0.5 m/s past rock 2 m off through the same shutter: 3 pixels
        assertTrue(TestWorld.near(Quality.blurPx(0.0, 0.5, 0.004, 3000.0, 2.0), 3.0, 1e-9))
        // both at once, in its parts
        val both = Quality.smear(0.2, 0.5, 0.004, 3000.0, 2.0)
        assertTrue(TestWorld.near(both.turnPx, 2.4, 1e-9) && TestWorld.near(both.movePx, 3.0, 1e-9) && TestWorld.near(both.px, 5.4, 1e-9), "$both")
        assertTrue(!Quality.judge(null, 2.4).ok && Quality.judge(null, 0.5).ok && !Quality.judge(null, 0.5, tracking = false).ok)
    }

    @Test fun exposureAsked() {
        // indoors at 1/30 s and ISO 200: a still at 1/120 s and ISO 800, as bright
        val (t, g) = Exposure.still(1.0 / 30, 200.0, 0.0, 50.0, 3200.0)
        assertTrue(abs(t - 1.0 / 120) < 1e-9 && abs(g - 800.0) < 1e-6, "$t $g")
        // darker than the gain can make up: the gain at its most, and the shutter as long as that needs
        val (t2, g2) = Exposure.still(1.0 / 15, 1600.0, 0.0, 50.0, 3200.0)
        assertTrue(g2 == 3200.0 && abs(t2 - 1.0 / 30) < 1e-9, "$t2 $g2")
        // sunlight at the least gain: half a stop less, by the shutter
        assertTrue(Exposure.bias(0.0, 1.0 / 500) == Exposure.SUN_EV && Exposure.bias(0.0, 1.0 / 60) == 0.0)
        val (t3, g3) = Exposure.still(1.0 / 500, 50.0, Exposure.SUN_EV, 50.0, 3200.0)
        assertTrue(g3 == 50.0 && abs(t3 * 500 - 0.7071) < 1e-3, "$t3 $g3")
        // a camera told of the bias shows a shorter shutter for it: 1/250 s becomes 1/354 s, and that doesn't end it,
        // nor does light between sun and shade change it either way
        assertTrue(Exposure.bias(Exposure.SUN_EV, 1.0 / 354) == Exposure.SUN_EV && Exposure.bias(Exposure.SUN_EV, 1.0 / 260) == Exposure.SUN_EV)
        assertTrue(Exposure.bias(0.0, 1.0 / 200) == 0.0 && Exposure.bias(Exposure.SUN_EV, 1.0 / 200) == 0.0, "1/200 s with the bias is 1/141 without: shade")
        assertTrue(Exposure.bias(Exposure.SUN_EV, 1.0 / 200, told = false) == Exposure.SUN_EV, "a camera not told of it: 1/200 s is its own, between the two")
    }

    @Test fun stillBetweenFrames() {
        // a 16:9 frame's lens for the 4:3 still of the same sensor: as wide, with as much more above as below
        val still = Lens(1357.0, 1357.0, 961.0, 544.0, 1920, 1080).recut(4080, 3072)
        assertTrue(abs(still.fx - 1357.0 * 2.125) < 1e-9 && abs(still.cx - 961.0 * 2.125) < 1e-9 && abs(still.cy - (544.0 * 2.125 + 388.5)) < 1e-9 && still.h == 3072, "$still")
        // and the camera for a still taken a quarter of the way from one frame to the next
        val lens = Lens(1000.0, 1000.0, 500.0, 500.0, 1000, 1000)
        val a = CameraPose(Vec3(0.0, 0.0, 0.0), Quat.axisAngle(Vec3(0.0, 1.0, 0.0), 0.0), lens)
        val b = CameraPose(Vec3(0.4, 0.0, 0.0), Quat.axisAngle(Vec3(0.0, 1.0, 0.0), 0.02), lens)
        val q = a.towards(b, 0.25)
        val want = Quat.axisAngle(Vec3(0.0, 1.0, 0.0), 0.005)
        assertTrue(abs(q.centre.x - 0.1) < 1e-12 && abs(q.rot.w - want.w) < 1e-7 && abs(q.rot.y - want.y) < 1e-7, "$q")
        val flipped = a.towards(b.copy(rot = Quat(-b.rot.w, -b.rot.x, -b.rot.y, -b.rot.z)), 0.25)
        assertTrue(abs(abs(flipped.rot.y) - want.y) < 1e-7, "the same rotation written the other way round: $flipped")
    }
}
