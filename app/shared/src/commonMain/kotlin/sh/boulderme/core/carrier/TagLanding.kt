package sh.boulderme.core.carrier

import kotlinx.serialization.Serializable
import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Telemetry
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/*
 * Puts the Mini down on the marks on the carrier's tray, by its own camera looking straight down.
 *
 * step() is called about 10 times a second with what the camera last saw of the marks, and says what to ask of the
 * drone. It comes down only while it's inside a cone over the middle, which narrows with height, waits at COMMIT_M until
 * it's near the middle and still, and then goes down quickly, as the air off the tray pushes it about. Anything else and it goes back up and tries again, TRIES times, and then hovers
 * high and says so. The carrier's two cameras on its fins are a second opinion (`fins`): below FINS_M they must agree
 * with the Mini's own camera, or it goes up.
 */

/** Where the tray's middle is from the Mini, in the Mini's own frame, metres, and how far the Mini is turned from facing the carrier's nose. */
@Serializable data class Mark(val atMs: Long, val forward: Double, val right: Double, val below: Double, val turnDeg: Double)

enum class Landing { SEARCH, OVER, DOWN, COMMIT, UP, LANDED, GAVE_UP }

data class LandingStep(val command: Command, val phase: Landing, val says: String)

/**
 * Where the marks are now along one of the carrier's axes (towards its nose, or its right), metres from the Mini, from looks at them that come late, noisy and not always.
 * Between looks it goes by what the drone was asked, answered LAG_S late, and by the push of the wind: what the drone
 * says of its own speed beyond that, and what the looks show.
 */
private class Axis {
    var at = 0.0; private set
    var push = 0.0; private set             // m/s that it's carried along by, whatever it's asked
    private var asked = 0.0
    val speed get() = asked + push
    private val was = ArrayDeque<Pair<Long, Double>>()

    fun begin(v: Double) { at = v; push = 0.0; was.clear() }
    fun pass(now: Long, dt: Double, command: Double, own: Double?) {
        asked += (1 - exp(-dt / LAG_S)) * (command - asked)
        if (own != null) push += (1 - exp(-dt / OWN_S)) * (own - speed)
        at -= speed * dt
        was += now to at
        while (was.size > 20) was.removeFirst()
    }
    fun look(t: Long, v: Double, high: Double) {
        val then = was.minByOrNull { abs(it.first - t) }?.second ?: at
        val off = v - then
        val k = if (high > 1) 0.25 else 0.35
        at += k * off
        push = (push - PUSH * off).coerceIn(-PUSH_MAX, PUSH_MAX)
        for (i in was.indices) was[i] = was[i].first to was[i].second + k * off
    }
    companion object { const val LAG_S = 0.35; const val PUSH = 0.12; const val OWN_S = 0.3; const val PUSH_MAX = 0.8 }
}

class TagLanding(private val tries: Int = TRIES) {
    companion object {
        const val HIGH_M = 3.0          // where it lines up from, and goes back up to
        const val LOOK_M = 1.5          // the lowest that it starts coming down from
        const val COMMIT_M = 0.25
        const val COMMIT_OFF_M = 0.04   // no further than this from the middle, to go down for good
        const val COMMIT_MS = 0.12      // and moving no faster than this
        const val STILL_MS = 300L       // for this long
        const val COMMIT_TURN = 8.0
        const val CONE = 0.12           // comes down while within 5 cm plus this share of the height
        const val LOST_MS = 700L
        const val GONE_MS = 3000L
        const val FINS_M = 0.6         // the highest that they surely have it in view
        const val FINS_AGREE_M = 0.10
        const val FINS_OLD_MS = 500L
        const val FINS_BAD_MS = 400L    // for this long, not at one odd look
        const val TRIES = 6
        const val ALONG_MS = 0.6        // the fastest it moves across
        const val GAIN = 1.0
        const val SEARCH_S = 25.0
        const val BLIND_S = 4.0         // to touch down in, from COMMIT_M
    }

    var phase = Landing.SEARCH; private set
    var tried = 0; private set
    private var mark: Mark? = null
    private val ahead = Axis(); private val aside = Axis()      // towards the carrier's nose, and its right
    private var goodMs = -1L
    private var sinceMs = -1L
    private var lastMs = -1L
    private var heldMs = -1L
    private var badMs = -1L
    private var asked = Command.HOLD

    private fun go(p: Landing, now: Long) { phase = p; sinceMs = now }
    private fun up(now: Long) { tried++; go(if (tried >= tries) Landing.GAVE_UP else Landing.UP, now); heldMs = -1; badMs = -1 }

    /**
     * `height` is the drone's own, above the tray (its take-off point); `flying` false once its motors have stopped;
     * `fins` what the carrier's cameras make of it, or null if they can't see it; `own` its speed ahead and to the right as it
     * reckons it itself, m/s.
     */
    fun step(now: Long, seen: Mark?, height: Double, flying: Boolean, fins: Mark? = null, needFins: Boolean = false, own: Pair<Double, Double>? = null): LandingStep {
        if (sinceMs < 0) sinceMs = now
        if (!flying && phase != Landing.SEARCH) { phase = Landing.LANDED; return LandingStep(Command.HOLD, phase, "Landed.") }
        val dt = if (lastMs < 0) 0.1 else ((now - lastMs) / 1000.0).coerceIn(0.01, 0.5)
        lastMs = now
        val a = (mark?.turnDeg ?: 0.0) * PI / 180
        ahead.pass(now, dt, asked.forward * cos(a) - asked.right * sin(a), own?.let { it.first * cos(a) - it.second * sin(a) })
        aside.pass(now, dt, asked.forward * sin(a) + asked.right * cos(a), own?.let { it.first * sin(a) + it.second * cos(a) })
        val last = mark
        if (seen != null && seen.atMs > (last?.atMs ?: Long.MIN_VALUE)) {
            val b = seen.turnDeg * PI / 180
            val n = seen.forward * cos(b) - seen.right * sin(b); val e = seen.forward * sin(b) + seen.right * cos(b)
            if (last == null || seen.atMs - last.atMs > 2000) { ahead.begin(n); aside.begin(e) }
            else { ahead.look(seen.atMs, n, seen.below); aside.look(seen.atMs, e, seen.below) }
            mark = seen
        }
        val s = decide(now, height, fins, needFins)
        asked = s.command
        return s
    }

    /** Over the middle, and turned to the carrier's nose. With no marks in view it keeps still by itself. */
    private fun across(m: Mark?, up: Double): Command {
        if (m == null) return Command(0.0, 0.0, up, 0.0, -90.0)
        return over(m, up, (-m.turnDeg * 1.2).coerceIn(-25.0, 25.0))
    }

    private fun over(m: Mark, up: Double, yawRate: Double): Command {
        var n = GAIN * ahead.at - ahead.push; var e = GAIN * aside.at - aside.push
        val c = hypot(n, e)
        if (c > ALONG_MS) { n *= ALONG_MS / c; e *= ALONG_MS / c }
        val a = m.turnDeg * PI / 180
        return Command(n * cos(a) + e * sin(a), -n * sin(a) + e * cos(a), up, yawRate, -90.0)
    }

    private fun finsOff(f: Mark): Double {
        val a = f.turnDeg * PI / 180
        return hypot(f.forward * cos(a) - f.right * sin(a) - ahead.at, f.forward * sin(a) + f.right * cos(a) - aside.at)
    }

    private fun decide(now: Long, height: Double, fins: Mark?, needFins: Boolean): LandingStep {
        val m = mark?.takeIf { now - it.atMs <= LOST_MS }
        val off = hypot(ahead.at, aside.at)
        val high = m?.below ?: height
        fun say(up: Double, says: String) = LandingStep(across(m, up), phase, says)

        val odd = m != null && high < FINS_M && (if (fins != null && now - fins.atMs <= FINS_OLD_MS) finsOff(fins) > FINS_AGREE_M else needFins)
        if (!odd) badMs = -1 else if (badMs < 0) badMs = now
        val finsBad = badMs >= 0 && now - badMs >= FINS_BAD_MS

        return when (phase) {
            Landing.SEARCH -> when {
                m != null && high >= LOOK_M -> { go(Landing.OVER, now); say(0.0, "The marks are in view.") }
                now - sinceMs > SEARCH_S * 1000 -> { go(Landing.GAVE_UP, now); LandingStep(Command.HOLD.copy(tilt = -90.0), phase, "The marks can't be found.") }
                else -> say(if (height < HIGH_M) 0.5 else 0.0, "Looking for the marks.")
            }
            Landing.OVER, Landing.DOWN -> when {
                // near the tray a push is enough to lose them: a little higher they're back in view, and it still knows roughly where they are
                m == null && mark?.let { now - it.atMs < GONE_MS } == true -> LandingStep(over(mark!!, 0.5, 0.0), phase, "The marks are out of view: a little higher.")
                m == null -> { up(now); say(0.5, "The marks were lost: going up.") }
                finsBad -> { up(now); say(0.5, "The carrier's cameras disagree: going up.") }
                high <= COMMIT_M + 0.03 -> {
                    val good = !odd && off <= COMMIT_OFF_M && hypot(ahead.speed, aside.speed) <= COMMIT_MS && abs(m.turnDeg) <= COMMIT_TURN
                    if (heldMs < 0) heldMs = now
                    if (!good) goodMs = -1 else if (goodMs < 0) goodMs = now
                    when {
                        good && now - goodMs >= STILL_MS -> { go(Landing.COMMIT, now); say(-0.7, "Down.") }
                        now - heldMs > 20_000 -> { up(now); say(0.5, "Not still enough: going up.") }
                        else -> say(((COMMIT_M - high) * 1.5).coerceIn(-0.2, 0.3), "Waiting to be still over the middle.")
                    }
                }
                off <= 0.05 + CONE * high && abs(m.turnDeg) < 25 -> {
                    phase = Landing.DOWN; heldMs = -1
                    say(-min(0.5, max(0.12, 0.5 * (high - COMMIT_M))), "Coming down.")
                }
                else -> { phase = Landing.OVER; say(0.0, "Moving over the middle.") }
            }
            // it still steers by what it can see of the marks, but doesn't change its mind
            Landing.COMMIT ->
                if (now - sinceMs > BLIND_S * 1000) { up(now); say(0.5, "It didn't touch down: going up.") }
                else say(-0.7, "Down.")
            Landing.UP ->
                if (high >= HIGH_M - 0.3 || now - sinceMs > 12_000) { go(Landing.SEARCH, now); say(0.0, "Trying again (${tried + 1} of $tries).") }
                else say(0.6, "Going up to try again.")
            Landing.LANDED -> LandingStep(Command.HOLD, phase, "Landed.")
            Landing.GAVE_UP -> LandingStep(Command(0.0, 0.0, if (height < HIGH_M) 0.5 else 0.0, 0.0, -90.0), phase, "It couldn't land on the tray after $tried tries.")
        }
    }
}

/** What the drone says of its own speed, ahead and to the right. */
fun own(t: Telemetry): Pair<Double, Double> { val a = t.yawDeg * PI / 180; return (t.vNorth * cos(a) + t.vEast * sin(a)) to (-t.vNorth * sin(a) + t.vEast * cos(a)) }

/** From the camera to the Mini's middle: the lens is ahead of it. A mark `f` ahead of the lens is this much further ahead of the middle. */
fun fromCamera(atMs: Long, ahead: Double, right: Double, below: Double, turnDeg: Double, lensAheadM: Double = 0.07, lensAboveFeetM: Double = 0.04) =
    Mark(atMs, ahead + lensAheadM, right, below - lensAboveFeetM, turnDeg)

/** The carrier's cameras' answer, in the carrier's frame (x right, y towards the nose, from the tray's middle), as the Mini's own would say it. */
fun fromCarrier(atMs: Long, x: Double, y: Double, up: Double, turnDeg: Double): Mark {
    val a = turnDeg * PI / 180
    return Mark(atMs, -(y * cos(a) + x * sin(a)), -(x * cos(a) - y * sin(a)), up, turnDeg)
}
