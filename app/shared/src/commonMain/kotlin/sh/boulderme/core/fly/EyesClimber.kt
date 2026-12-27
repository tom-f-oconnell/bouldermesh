package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** A person found in a picture: a box in fractions of it (x right, y down from the top left) and how sure, 0..1. */
data class PersonBox(val x0: Double, val y0: Double, val x1: Double, val y1: Double, val score: Double) {
    val u: Double get() = (x0 + x1) / 2
    val v: Double get() = (y0 + y1) / 2
    val w: Double get() = x1 - x0
    val h: Double get() = y1 - y0
}

/**
 * Finds people in a frame: `rgb` is 3 bytes a pixel (red, green, blue), rows w pixels apart. The Android app gives one
 * that runs a small ONNX model (see Eyes.kt for which); tests give made-up ones. Boxes overlapping the same person
 * should already be merged (non-maximum suppression), and only people returned.
 */
fun interface PersonDetector {
    fun find(rgb: ByteArray, w: Int, h: Int): List<PersonBox>
}

/**
 * One person followed from frame to frame over a detector's boxes: a box that turns up once isn't a climber yet, a
 * climber missed for a frame or two is still where they were heading, and someone else walking into the picture
 * doesn't take the track over.
 */
class ClimberTrack(
    private val startScore: Double = 0.45,      // a box this sure may start a track
    private val keepScore: Double = 0.2,        // one this sure may carry it on
    private val hitsToTell: Int = 2,            // seen this many times before it's told
    private val lostAfterMs: Long = 1500,       // not seen for this long: gone
) {
    private var u = 0.0; private var v = 0.0; private var w = 0.0; private var h = 0.0
    private var du = 0.0; private var dv = 0.0          // fractions of the picture a second
    private var score = 0.0
    private var hits = 0
    private var seenMs = 0L; private var atMs = 0L
    private var live = false

    /** Whether someone is being followed now (told or not yet). */
    val following: Boolean get() = live

    fun reset() { live = false; hits = 0 }

    /** The detector's boxes for the frame at `ms`: the climber as now followed, or null if there's none to tell of. */
    fun update(boxes: List<PersonBox>, ms: Long): Seen.Climber? {
        if (live && ms - seenMs > lostAfterMs) reset()
        if (!live) {
            // the surest; of those nearly as sure, the highest in the picture (a climber is above whoever spots them)
            val top = boxes.maxOfOrNull { it.score } ?: return null
            if (top < startScore) return null
            val b = boxes.filter { it.score >= top - 0.15 }.minBy { it.v }
            u = b.u; v = b.v; w = b.w; h = b.h; du = 0.0; dv = 0.0; score = b.score; hits = 1; seenMs = ms; atMs = ms; live = true
            return if (hits >= hitsToTell) told(ms) else null
        }
        val dt = ((ms - atMs) / 1000.0).coerceIn(0.0, 1.0)
        val pu = u + du * dt; val pv = v + dv * dt
        atMs = ms
        // the box most like where the climber should be now: it must overlap that, or be within half their height
        val near = boxes.filter { it.score >= keepScore }.map { it to overlap(it, pu, pv) }
            .filter { (b, o) -> o > 0.15 || (abs(b.u - pu) < 0.5 * h && abs(b.v - pv) < 0.5 * h && b.h in 0.5 * h..2.0 * h) }
            .maxByOrNull { (b, o) -> o + 0.2 * b.score }?.first
        if (near == null) {
            u = pu; v = pv; score *= 0.7
            return if (hits >= hitsToTell && ms - seenMs <= lostAfterMs / 3) told(ms) else null
        }
        val since = ((ms - seenMs) / 1000.0).coerceAtLeast(0.02)
        val a = 0.6
        du = (1 - a) * du + a * (near.u - u) / since; dv = (1 - a) * dv + a * (near.v - v) / since
        u = near.u; v = near.v
        w += a * (near.w - w); h += a * (near.h - h)
        score += a * (near.score - score)
        hits++; seenMs = ms
        return if (hits >= hitsToTell) told(ms) else null
    }

    private fun told(ms: Long) = Seen.Climber(ms, u.coerceIn(0.0, 1.0), v.coerceIn(0.0, 1.0), h.coerceIn(0.0, 1.0), score.coerceIn(0.0, 1.0))

    /** How much a box and the followed one, moved to (pu, pv), overlap: their shared area over their joint area. */
    private fun overlap(b: PersonBox, pu: Double, pv: Double): Double {
        val ix = min(b.x1, pu + w / 2) - max(b.x0, pu - w / 2); val iy = min(b.y1, pv + h / 2) - max(b.y0, pv - h / 2)
        if (ix <= 0 || iy <= 0) return 0.0
        val both = ix * iy
        return both / (b.w * b.h + w * h - both)
    }
}
