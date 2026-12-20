package sh.boulderme.core

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * What's around the rock, for the site to draw behind its mesh (a Gaussian splat, fitted on the server: backend/splat.py),
 * which needn't be exact but has to sit where the rock does: frames taken while walking a loop a few rock-widths out,
 * in the same tracking as the rock's own photos, which is what places them.
 *
 * Two laps: the first facing away from the rock, the second facing it. The loop is split into SECTORS by bearing from the
 * rock's middle, each lap filling them in turn. Frames are taken as the phone moves (every STEP_M or TURN_DEG, or EVERY_S
 * while it's moving at all), not only for a sector still to fill: a splat wants many overlapping views.
 *
 * A frame due is taken at the first moment the phone's smear is under a bar that starts at the steadiness setting's and
 * rises to LOOSEST_PX over SETTLE_S: walking, the smear was a median 6 px, and a bar fixed at 1.5 px let only 4 of 90
 * moments through on the Crack (Dec 6, 2026), which got a third of the frames meant. All in the tracking's world, +Y up.
 *
 * @param centre the rock's middle; rockM: about how far its sides are from that, in metres. subject: what the hints call
 *   that middle ("the rock"; a capture of the scenery alone has none).
 */
class SceneryWalk(val centre: Vec3, rockM: Double, private val subject: String = "the rock") {
    /** About how far the middle's sides are from it: what the walk keeps out of, and is a few times out from (resize()). */
    var rockM: Double = rockM.coerceIn(ROCK_LEAST_M, ROCK_MOST_M)
        private set
    /** About how far out to walk. */
    val ringM: Double get() = ringFor(rockM)
    val nearestM: Double get() = max(rockM * 1.2, 2.0)
    /** Further than this, a hint asks to come back nearer (frames are still taken). */
    val farM: Double get() = ringM * 2

    /** The walk taken further out or nearer in, for a middle reaching rockM: the sectors done stay done, as they go by bearing from it. */
    fun resize(rockM: Double) { this.rockM = rockM.coerceIn(ROCK_LEAST_M, ROCK_MOST_M) }
    val outDone = BooleanArray(SECTORS)
    val inDone = BooleanArray(SECTORS)
    private var last: CameraPose? = null
    private var lastT = -1e9
    private var dueAt: Double? = null       // when a frame fell due and hasn't been taken yet
    var frames = 0
        private set
    /** Why a frame due isn't taken yet ("steady": the phone's turning), or null. */
    var holding: String? = null
        private set

    val total: Int get() = 2 * SECTORS
    val done: Int get() = outDone.count { it } + inDone.count { it }
    /** The lap being walked: 1 facing away from the rock, until every sector has a frame that way; then 2, facing it. */
    val lap: Int get() = if (outDone.all { it }) 2 else 1

    private fun flat(v: Vec3) = Vec3(v.x, 0.0, v.z)
    fun sectorOf(p: Vec3): Int {
        val a = (atan2(p.x - centre.x, p.z - centre.z) + 2 * PI) % (2 * PI)
        return floor(a / (2 * PI / SECTORS)).toInt().coerceIn(0, SECTORS - 1)
    }
    private fun distance(p: Vec3) = flat(p - centre).norm

    /** Which way the camera looks, against the way out from the rock: 1 straight out, -1 straight at the rock. */
    fun outward(pose: CameraPose): Double {
        val out = flat(pose.centre - centre).unit(); val f = flat(pose.forward).unit()
        return if (out.norm < 0.5 || f.norm < 0.5) 0.0 else out dot f
    }

    private fun inRange(pose: CameraPose) = distance(pose.centre) >= nearestM && distance(pose.centre) <= max(ringM * 4, MOST_M)

    /** The most smear (pixels) a frame due for `waitedS` may have, as `steadiness` starts it. */
    fun barPx(waitedS: Double, steadiness: Steadiness): Double {
        val from = steadiness.gatePx?.let { max(it, FIRST_PX) } ?: LOOSEST_PX
        return from + (LOOSEST_PX - from) * (waitedS / SETTLE_S).coerceIn(0.0, 1.0)
    }

    /**
     * Whether to take a frame from here now: far enough out, moved or turned enough since the last (or a while since it,
     * moving), and the phone's smear (`blurPx`) under the bar for how long the frame's been due.
     */
    fun wanted(pose: CameraPose, t: Double, blurPx: Double, steadiness: Steadiness = Steadiness.RELAXED): Boolean {
        if (!inRange(pose) || frames >= MOST || t - lastT < MIN_GAP_S) { dueAt = null; holding = null; return false }
        val was = last
        val due = was == null || was.centre.distance(pose.centre) >= STEP_M || angleDeg(was.forward, pose.forward) >= TURN_DEG ||
            (t - lastT >= EVERY_S && was.centre.distance(pose.centre) >= STEP_M / 4)
        if (!due) { dueAt = null; holding = null; return false }
        val since = dueAt ?: t.also { dueAt = it }
        if (blurPx > barPx(t - since, steadiness)) { holding = "steady"; return false }
        holding = null
        return true
    }

    /** Counts a frame taken from here. */
    fun add(pose: CameraPose, t: Double) {
        last = pose; lastT = t; frames++; dueAt = null; holding = null
        if (!inRange(pose)) return
        val s = sectorOf(pose.centre); val o = outward(pose)
        if (o >= COS_FACING) outDone[s] = true else if (o <= -COS_FACING) inDone[s] = true
    }

    /**
     * What to do next, in words, with the way to go across the screen: further out or back nearer, turned to face out (the
     * first lap) or in (the second) if it isn't, or round to the nearest sector the lap still wants. Each says how many
     * frames are in, and when the phone's turning holds one back.
     */
    fun hint(pose: CameraPose, uprightDeg: Int): Hint {
        val d = distance(pose.centre)
        val count = " · $frames frame${if (frames == 1) "" else "s"}" + if (holding == "steady") ", hold the phone steadier" else ""
        if (d < nearestM) return Hint(Hint.Kind.BACK, "Walk further from $subject: about ${metres(ringM)} out$count", moveM = ringM - d)
        if (done >= total) return Hint(Hint.Kind.DONE, "Both laps done: that's the scenery. Finish, or carry on for more.$count")
        if (d > farM) return Hint(Hint.Kind.GO, "Come back nearer $subject: about ${metres(ringM)} out$count", moveM = d - ringM)
        val o = outward(pose)
        val lapNow = lap
        if (lapNow == 1 && o < COS_FACING) return Hint(Hint.Kind.TURN, "Lap 1 of 2: face away from $subject and walk slowly round it$count")
        if (lapNow == 2 && o > -COS_FACING) return Hint(Hint.Kind.TURN, "Lap 2 of 2: face $subject and walk slowly round it$count")
        val want = if (lapNow == 1) outDone else inDone
        val here = sectorOf(pose.centre)
        // the nearest sector the lap still wants, round the loop: which way across the screen
        var best = -1; var bestSteps = SECTORS
        for (k in 0 until SECTORS) for (sgn in intArrayOf(1, -1)) {
            val s = ((here + sgn * k) % SECTORS + SECTORS) % SECTORS
            if (!want[s] && k < bestSteps) { best = s; bestSteps = k }
        }
        val left = want.count { !it }
        val lapWords = "Lap $lapNow of 2, ${if (lapNow == 1) "facing away" else "facing $subject"}: walk slowly round, ${metres(ringM)} or so out"
        if (best < 0 || bestSteps == 0) return Hint(Hint.Kind.NONE, "$lapWords ($left of $SECTORS to go)$count")
        val a = (best + 0.5) * 2 * PI / SECTORS
        val spot = centre + Vec3(kotlin.math.sin(a), 0.0, kotlin.math.cos(a)) * max(d, nearestM)
        val c = pose.rot.conj().rotate(spot - pose.centre)
        val (sx, sy) = Coverage.toScreen(c.x, c.y, uprightDeg)
        val n = hypot(sx, sy).let { if (it > 1e-9) it else 1.0 }
        val word = if (c.z < 0 && abs(sx) < abs(c.z)) "behind you" else if (sx >= 0) "to the right" else "to the left"
        return Hint(Hint.Kind.GO, "$lapWords: more to see $word ($left of $SECTORS to go)$count", turnX = sx / n, turnY = -sy / n,
            moveM = spot.distance(pose.centre))
    }

    private fun metres(m: Double) = Units.metres(if (m >= 10) m else kotlin.math.round(m * 2) / 2)

    companion object {
        const val SECTORS = 16
        const val ROCK_LEAST_M = 0.5
        const val ROCK_MOST_M = 15.0
        /** How far out a walk round a middle reaching rockM goes. */
        fun ringFor(rockM: Double): Double = (rockM.coerceIn(ROCK_LEAST_M, ROCK_MOST_M) * 2.5).coerceIn(RING_LEAST_M, RING_MOST_M)
        const val RING_LEAST_M = 4.0
        const val RING_MOST_M = 25.0
        const val STEP_M = 0.3
        const val TURN_DEG = 8.0
        const val EVERY_S = 0.6         // a frame this long after the last, if the phone's moved at all
        const val MIN_GAP_S = 0.25
        const val FIRST_PX = 1.5        // the least smear bar a frame due starts at (strict's 1 px is for the rock's photos)
        const val LOOSEST_PX = 8.0      // the most smear a frame due is taken with, after SETTLE_S: at the fit's half size, 4 px
        const val SETTLE_S = 1.0
        const val MOST = 600            // frames a walk takes at most: about 100 MB
        const val MOST_M = 30.0         // nor further than this (or 4 rings) out: a walk past the rock's neighbours
        val COS_FACING = kotlin.math.cos(55 * PI / 180)
    }
}

/**
 * Frames for a panorama of what's far off, taken during the turn on the spot that starts a capture: one for each
 * BUCKETS of the turn, when the phone is steady and held near level. What's far off needs only which way each looked.
 */
class PanoTurn {
    private val taken = BooleanArray(BUCKETS)
    val count: Int get() = taken.count { it }

    fun bucketOf(pose: CameraPose): Int? {
        val f = pose.forward
        if (abs(f.y) > kotlin.math.sin(MAX_PITCH_DEG * PI / 180)) return null
        val a = (atan2(f.x, f.z) + 2 * PI) % (2 * PI)
        return floor(a / (2 * PI / BUCKETS)).toInt().coerceIn(0, BUCKETS - 1)
    }

    fun wanted(pose: CameraPose, steady: Boolean): Boolean = steady && bucketOf(pose)?.let { !taken[it] } == true
    fun add(pose: CameraPose) { bucketOf(pose)?.let { taken[it] = true } }

    companion object {
        const val BUCKETS = 24
        const val MAX_PITCH_DEG = 25.0
    }
}

/** How a frame for the scenery is taken: smear from the phone's own turning, for something a few metres or more off. */
internal fun sceneryBlurPx(gyroRadS: Double, exposureS: Double, fx: Double): Double = gyroRadS * exposureS * fx
