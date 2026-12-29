package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tan

/*
 * The pilot: what flies an approved plan on a drone with no forward sensing and GPS good to a metre and a half at best.
 *
 * It's a state machine with no threads and no clock of its own: the app calls step() about ten times a second with
 * the time, the drone's newest telemetry and whatever vision saw since, and gets back what to ask of the drone,
 * whether to take a photo, and a sentence for the user. The same inputs always give the same outputs, so whole flights
 * are replayed in tests (Sim.kt).
 *
 * Where it thinks the drone is: the drone's own velocities added up (which drift), put right by vision's Seen.Pose
 * whenever one comes; it carries how unsure that is (a standard deviation, metres) and won't fly on when that's too big
 * for the distance the plan keeps from the rock. Seen.Range, the distance to the rock ahead, is never used to move
 * nearer than the plan would, only to stop short where the rock turns out nearer than the plan thinks.
 * What the drone moves by beyond what was asked is taken for wind: it leans into it, and keeps further from every limit
 * the gustier it has been (marginM), so a waypoint planned right at a limit is photographed from a little outside it.
 *
 * What it never does, whatever the plan or vision say: keep control after a stick is touched (only the user's resume
 * gives it back); come nearer the rock than rules.nearest_plane_m by its own estimate, or than rules.clear_m by range;
 * leave rules.box or lowest_m..highest_m; fly on blind (old video, lost link, poor GPS with no vision, an estimate
 * too unsure, a climber it can't see). No distance from the rock is written in this file: all come from the plan's rules.
 *
 * When something's wrong. Too unsure of its place, or the drone itself warns of strong wind: it backs straight out from
 * the rock to BACK_TO_M from it (BACK_M at most), hovers there, and goes on when it's placed again. A low battery, or
 * the user's asking: it comes home, first back the way the pilot itself flew beside the rock (its own places, by the
 * picture: never blind), then back the way it was flown here from where it took off (Way.kt, by GPS), and hovers
 * over that; it lands there by itself only for a low battery. The drone flying itself (its own return to home or
 * landing): the app lets go at once. A lost link it can do nothing about: that's the drone's own setting.
 */

enum class Phase { CHECKS, LINING_UP, WAYPOINTS, BATTERY, FOLLOWING, PAUSED, HANDED_BACK, RETURNING, HOME, DONE }

/** Why it's hovering rather than flying on, when it is. */
enum class Hover { LINK, VIDEO, WIND, GPS, UNSURE, CLIMBER_LOST, CLIMBER_NEAR }

/** What the user can press. */
enum class Press { START, GO, PAUSE, RESUME, FOLLOW, STOP, HOME, LAND }

/** A photo it asked for: the waypoint, where it thought it was, and whether it had stopped short of the waypoint. */
data class Shot(val n: Int, val at: Place, val short: Boolean)

/**
 * One step's answer. `control` false means the app must not be sending stick commands at all: the user is flying.
 * `photo` is the waypoint number to photograph now (once), `at` and `sdM` where it thinks the drone is and how
 * unsure, `ready` (lining up only) that GO would be taken. `land` (once): the drone is over where it took off and is to
 * land there now, by its own landing.
 */
data class Step(
    val command: Command, val control: Boolean, val photo: Int?, val say: String, val phase: Phase,
    val hover: Hover?, val at: Place?, val sdM: Double, val waypoint: Int, val ready: Boolean = false, val land: Boolean = false,
)

class Pilot(val plan: FlightPlan, val way: Way = Way()) {
    companion object {
        // ---- when it won't fly on
        const val VIDEO_STALE_MS = 1000L        // video older than this is no video
        const val LINK_STALE_MS = 1000L         // telemetry older than this is a lost link
        const val GPS_POOR = 3                  // a GPS level below this, with no vision, isn't flown on
        const val GPS_GOOD = 4                  // the level wanted before starting
        const val SATELLITES_GOOD = 8           // and this many satellites
        const val POSE_FRESH_MS = 1500L         // vision counts as holding the place for this long after a Pose
        const val UNSURE_SHARE = 0.25           // hover when the estimate's sd is over this share of rules.nearest_plane_m
        const val SD_MARGIN = 2.0               // the estimate must clear nearest_plane_m, and the heights, by this many sd as well
        const val RANGE_SDS = 2.0               // and a range must clear clear_m by this many of its own sd
        const val FRESH_MS = 1000L              // a Range, Rock or Climber older than this is forgotten

        // ---- vision's Pose
        const val POSE_INLIERS = 20             // fewer matched points than this isn't believed
        const val POSE_SD_MAX = 1.0             // nor one vision itself calls worse than this, metres
        const val POSE_OLD_MS = 1000L           // nor one this old
        const val POSE_ODD_SDS = 3.0            // a Pose further than this many sd (+ POSE_ODD_M) from the estimate is doubted...
        const val POSE_ODD_M = 0.5
        const val POSE_ODD_RUN = 3              // ...until this many in a row agree with each other: then the estimate was wrong
        const val LINE_UP_POSES = 5             // lining up wants this many Poses running that agree
        const val LINE_UP_SD = 0.5              // lining up wants the place known this well, at most (and within UNSURE_SHARE)
        const val NEAR_START_M = 3.0            // and the drone this near where it takes over

        // ---- how the added-up velocities drift
        const val DRIFT_MS = 0.10               // m/s the drone's velocities may be out by, steadily
        const val WALK_M2S = 0.01               // and their noise, m2 a second
        const val DRIFT_BLIND_MS = 0.6          // with poor GPS the velocities are worth much less
        const val HEIGHT_WALK_M2S = 0.0004      // the barometer's wander, m2 a second

        // ---- flying
        const val GAIN = 1.0                    // m/s asked per metre still to go
        const val LAG_S = 0.4                   // about how late the drone answers a command
        const val GUST_S = 0.5                  // what it moves by beyond what was asked, smoothed over this long, is taken for wind and leant into
        const val GUST_MAX_MS = 3.0             // up to this much
        const val GUST_REACH_S = 1.5            // a gust carries it for about this long before the lean catches up: that far is kept spare too
        const val GUST_FORGET_S = 20.0          // the worst gust felt is remembered about this long
        const val RANGE_KEEP_MS = 1200L         // the least of the ranges of this long is the one believed
        const val APPROACH = 0.5                // m/s allowed towards rock or an edge per metre of room left
        const val RETREAT_MS = 0.5              // how fast it backs out when too near
        const val FILE_M = 0.002                // the plan's file gives places to the millimetre: a limit may be crossed by the rounding
        const val NEAR_RATE = 0.3               // m/s of speed allowed per metre from the rock: slower near it
        const val CREEP_MS = 0.2                // the least speed limit, so it can always back away
        const val CLIMB_MS = 1.0                // up and down
        const val YAW_GAIN = 1.5                // deg/s per degree
        const val YAW_MAX = 40.0                // deg/s
        const val CARROT_M = 1.0                // it aims this far ahead along the leg, so drift is steered back to the leg
        const val POS_TOL_M = 0.3               // at a waypoint when this near (less when the rock is near: POS_TOL_SHARE)
        const val POS_TOL_SHARE = 0.15          // ... of nearest_plane_m
        const val YAW_TOL = 4.0                 // degrees
        const val TILT_TOL = 3.0
        const val STILL_MS = 0.25               // and moving no faster than this
        const val SETTLE_MS = 600L              // for this long, then the photo
        const val SHOT_MS = 1500L               // held still after asking for a photo
        const val STUCK_MS = 2500L              // held off a waypoint by the rock for this long: shoot from here or skip
        const val SHORT_SHARE = 0.5             // shoot when stopped short by less than this share of nearest_plane_m, else skip
        const val NO_ROCK = 0.15                // less rock than this in the middle of the picture is no rock
        const val ROCK_WAIT_MS = 3000L          // with no word on rock for this long, it's taken as none

        // ---- when something's wrong
        const val BACK_TO_M = 4.0               // too unsure of its place, it backs out to this far from the rock
        const val BACK_M = 3.0                  // but by no more than this
        const val BACK_WAIT_MS = 1000L          // once it has been too unsure for this long
        const val BACK_KEEP_MS = 5000L          // placed again for this long, the next time counts afresh
        const val CRUMB_M = 0.5                 // its own places beside the rock are kept this far apart
        const val CRUMB_SHORT_M = 1.0           // and flown between directly when this near each other
        const val CRUMBS_MOST = 4000
        const val RETURN_MS = 1.5               // the fastest it comes home
        const val WAY_TOL_M = 0.6               // a place on the way home is reached when this near
        const val HOME_M = 2.0                  // it hovers this high over where it took off
        const val HOME_NEAR_M = 2.0             // and comes no lower than that within this of it
        const val HOME_WAIT_MS = 5000L          // before landing there by itself, for a low battery
        const val BACK_EVERY_MS = 3000L         // how often the way home is measured, for the battery

        // ---- battery
        const val LAND_PCT = 20.0               // what must be left on landing
        const val START_PCT = 30                // not started on less
        const val RETURN_SPARE = 1.5            // the way back is reckoned this many times as costly as it should be
        const val RETURN_EXTRA_S = 30.0         // plus this, to land

        // ---- following a climber
        const val PERSON_AWAY_M = 4.0           // never nearer a person than this: the plan's away_m can't be less
        const val FOLLOW_MS = 0.5               // the fastest it moves while following
        const val FOLLOW_GAIN = 0.5             // m/s along the climb per metre the climber is off the picture's middle
        const val FOLLOW_DEAD = 0.05            // an error under this share of the picture isn't chased
        const val CLIMBER_SCORE = 0.5           // a climber less sure than this isn't one
        const val CLIMBER_LOST_MS = 2000L       // unseen for this long: lost
        const val PERSON_M = 1.7                // how tall a person is taken to be
        const val NEAR_SHARE = 0.6              // looking nearer than this share of away_m: hover

        private val HOLDING = setOf(Phase.WAYPOINTS, Phase.FOLLOWING, Phase.PAUSED, Phase.RETURNING, Phase.HOME)
        private val WORKING = setOf(Phase.WAYPOINTS, Phase.FOLLOWING, Phase.PAUSED)

        fun wrap(deg: Double): Double { var d = deg % 360.0; if (d > 180) d -= 360; if (d <= -180) d += 360; return d }
        private fun rad(deg: Double) = deg * kotlin.math.PI / 180.0

        /** What's wrong with a plan in itself: sentences, none if it can be flown. It's never flown with any. */
        fun flaws(plan: FlightPlan): List<String> {
            val r = plan.rules
            val out = ArrayList<String>()
            if (r.nearest_plane_m <= 0 || r.clear_m <= 0 || r.clear_m > r.nearest_plane_m + 1e-9) out += "The plan's distances from the rock make no sense."
            if (r.lowest_m >= r.highest_m) out += "The plan's lowest height isn't below its highest."
            if (r.box.x0 >= r.box.x1 || r.box.y0 >= r.box.y1) out += "The plan's bounds are empty."
            if (r.speed_ms <= 0 || r.battery_min <= 0) out += "The plan's speed or battery time is nothing."
            if (r.around != null && r.around.size < 3) out += "The boulder's footprint isn't a shape."
            if (plan.waypoints.isEmpty() && plan.follow == null) out += "The plan has nothing to fly."
            if (out.isNotEmpty()) return out
            fun bad(x: Double, y: Double, z: Double): String? = when {
                rockAway(r, x, y, z).d < r.nearest_plane_m - FILE_M -> "nearer the rock than its own rules allow"
                z < r.lowest_m - FILE_M || z > r.highest_m + FILE_M -> "outside its own heights"
                x < r.box.x0 || x > r.box.x1 || y < r.box.y0 || y > r.box.y1 -> "outside its own bounds"
                else -> null
            }
            plan.waypoints.firstNotNullOfOrNull { w -> bad(w.x, w.y, w.z)?.let { "Waypoint ${w.n} is $it." } }?.let { out += it }
            plan.follow?.let { f ->
                if (f.away_m < PERSON_AWAY_M) out += "The plan follows a climber from ${f.away_m} m: never nearer than $PERSON_AWAY_M m."
                if (f.rail == null && f.sheet == null) out += "The plan follows a climber but doesn't say where."
                if (f.rail != null && f.rail.size < 2) out += "The climber's rail is too short to follow."
                if (f.rail?.any { it.climber.size < 3 } == true) out += "The climber's rail doesn't say where the climber is."
                f.rail?.firstNotNullOfOrNull { s -> bad(s.x, s.y, s.z) }?.let { out += "The rail for following a climber is $it." }
            }
            return out
        }

        /** How far a place is from the rock as the plan has it, and the direction straight away from it (level, but over a boulder). */
        internal class Away(val d: Double, val nx: Double, val ny: Double, val nz: Double = 0.0)

        internal fun rockAway(r: FlightPlan.Rules, x: Double, y: Double, z: Double): Away {
            val side = sideAway(r, x, y)
            val top = r.around_top_m?.takeIf { r.around != null } ?: return side
            if (z <= top) return if (side.d < 0 && top - z < -side.d) Away(z - top, 0.0, 0.0, 1.0) else side
            // higher than the boulder: from the nearest of its top
            val level = max(side.d, 0.0); val d = hypot(level, z - top)
            return Away(d, side.nx * level / d, side.ny * level / d, (z - top) / d)
        }

        private fun sideAway(r: FlightPlan.Rules, x: Double, y: Double): Away {
            val poly = r.around ?: return Away(y, 0.0, 1.0)         // a wall: its plane is y = 0
            var best = Double.MAX_VALUE; var bx = 0.0; var by = 0.0
            var pos = 0; var neg = 0
            for (i in poly.indices) {
                val a = poly[i]; val b = poly[(i + 1) % poly.size]
                val ex = b[0] - a[0]; val ey = b[1] - a[1]
                val cross = ex * (y - a[1]) - ey * (x - a[0])
                if (cross > 0) pos++ else if (cross < 0) neg++
                val len2 = ex * ex + ey * ey
                val u = if (len2 > 1e-12) (((x - a[0]) * ex + (y - a[1]) * ey) / len2).coerceIn(0.0, 1.0) else 0.0
                val cx = a[0] + u * ex; val cy = a[1] + u * ey
                val d = hypot(x - cx, y - cy)
                if (d < best) { best = d; bx = cx; by = cy }
            }
            val inside = pos == 0 || neg == 0
            if (best < 1e-9) {          // on the edge: away from the middle
                val mx = poly.sumOf { it[0] } / poly.size; val my = poly.sumOf { it[1] } / poly.size
                val m = hypot(x - mx, y - my).coerceAtLeast(1e-9)
                return Away(0.0, (x - mx) / m, (y - my) / m)
            }
            val nx = (x - bx) / best; val ny = (y - by) / best
            return if (inside) Away(-best, -nx, -ny) else Away(best, nx, ny)
        }
    }

    private val rules = plan.rules
    private val wps = plan.waypoints

    /** What's wrong with the plan itself; with any, START is never taken. */
    val problems: List<String> = flaws(plan)

    /** Said once before starting when the plan may come nearer the rock than Nearer.WARN_M. */
    val notice: String? = if (rules.clear_m < Nearer.WARN_M) "This plan may come within ${rules.clear_m} m of the rock. The drone can't " +
        "see ahead and its GPS is out by a metre or more: it flies on only while the picture holds the distance. Keep a hand on the sticks." else null

    var phase = Phase.CHECKS; private set
    val shots = ArrayList<Shot>()
    val skipped = ArrayList<Int>()          // waypoints left out because there was no rock there
    val inTheWay = ArrayList<Int>()         // and because the rock was too much nearer than planned to shoot from short of them

    // ---- where it is
    private var has = false                 // a Pose has ever been taken
    private var x = 0.0; private var y = 0.0; private var z = 0.0
    private var vx = 0.0; private var vy = 0.0; private var vz = 0.0     // the drone's own velocities, flight frame
    private var varH = 1e6                  // of x and of y, m2
    private var zOff = 0.0; private var varZ = 1e6      // z = the drone's height above take-off + zOff
    private var north: Double? = plan.start?.let { s -> s.heading?.let { wrap(it - s.turn) } }     // the compass bearing of turn 0
    private var turn = 0.0
    private var lastT: Telemetry? = null
    private var lastPoseMs = Long.MIN_VALUE / 2
    private var odd: Seen.Pose? = null; private var oddRun = 0
    private var agreed = 0                  // how many Poses running have agreed with the estimate
    private var range: Seen.Range? = null
    private var rock: Seen.Rock? = null
    private var climber: Seen.Climber? = null
    private var lastStepMs = -1L
    private var sentX = 0.0; private var sentY = 0.0        // the level velocity last asked, flight frame
    private var modelX = 0.0; private var modelY = 0.0      // what the drone would be doing by now if it did as asked
    private var gustX = 0.0; private var gustY = 0.0        // and what it does beyond that: the wind
    private var gustWorst = 0.0             // the strongest of late, m/s
    private var mine = false                // the last step's command was the pilot's
    private val ranges = ArrayList<Seen.Range>()

    // ---- what it's doing
    private var back = Phase.WAYPOINTS      // what resume goes back to
    private var i = 0                       // the waypoint it's going to
    private var battery = wps.firstOrNull()?.battery ?: 0
    private var lowBattery = false
    private var from: Place? = null         // where the leg to waypoint i began
    private var lineAt: Place? = plan.start?.place ?: wps.firstOrNull()?.place ?: plan.follow?.rail?.firstOrNull()?.place
    // ---- coming home, and backing out
    private val crumbs = ArrayList<Place>() // where the pilot itself has flown since it last took over, the first where it took over
    private var hBackM = 0.0                // how far it is home from the first of them, by the way it was flown here
    private var backM = 0.0; private var backAtMs = Long.MIN_VALUE / 2     // the way home from here, and when that was measured
    private var unsureAt: Long? = null      // since when it has been too unsure to stay beside the rock
    private var sureAt: Long? = null        // since when it's been placed again
    private var backFrom: Place? = null; private var backWay = doubleArrayOf(0.0, 1.0, 0.0); private var backBy = 0.0
    private var trace: List<Place> = emptyList(); private var traceI = 0       // its own places to go back through
    private var wayBack: List<Way.At>? = null; private var wayLeft = DoubleArray(0); private var wayI = 0
    private var homeWhy = ""; private var landAtHome = false; private var landNow = false
    private var homeAt: Long? = null
    private var landed = false              // it was told to land where it took off
    private var settledAt: Long? = null
    private var shotAt: Long? = null
    private var blockedAt: Long? = null
    private var blocked = false
    private val leftOut = HashSet<String>() // "left"/"right" once no rock was seen that way
    private var wantFollow = false
    private var onRail = false
    private var railS = 0.0                 // how far along the rail, in steps
    private var sheetS = 0.0; private var sheetH = 0.0      // or where on the sheet the climber is taken to be

    val sdM: Double get() = if (has) sqrt(varH) else Double.POSITIVE_INFINITY
    val place: Place? get() = if (has) Place(x, y, z, turn, lastT?.tiltDeg ?: 0.0) else null
    val waypoint: Int get() = i

    /** The most the estimate may be unsure by and still be flown on: a share of the distance kept from the rock. */
    val unsureM: Double get() = UNSURE_SHARE * rules.nearest_plane_m

    // ---------------------------------------------------------------------------------------------------- the user

    /** A button. True if it was taken. Control is only ever taken here, never in step(). */
    fun press(p: Press): Boolean {
        val t = lastT
        when (p) {
            Press.START -> if (phase == Phase.CHECKS && t != null && checks(t).isEmpty()) { phase = Phase.LINING_UP; return true }
            Press.GO -> if (phase == Phase.LINING_UP && t != null && ready(t.atMs, t) == null) {
                crumbs.clear(); place?.let { crumbs += it }
                hBackM = way.at(t)?.let { way.lengthBack(it) } ?: 0.0; backAtMs = Long.MIN_VALUE / 2
                from = place; settledAt = null; shotAt = null; blockedAt = null; onRail = false
                phase = if (wantFollow || next() >= wps.size) Phase.FOLLOWING.also { wantFollow = true } else Phase.WAYPOINTS
                if (phase == Phase.FOLLOWING && plan.follow == null) phase = Phase.DONE
                return true
            }
            Press.PAUSE -> if (phase == Phase.WAYPOINTS || phase == Phase.FOLLOWING) { back = phase; phase = Phase.PAUSED; return true }
            Press.RESUME -> when (phase) {
                Phase.PAUSED -> { phase = back; from = place; settledAt = null; return true }
                // after the user has flown by hand: only with the sticks let go, and by lining up again from wherever it is now
                Phase.HANDED_BACK -> if (t != null && !t.stickTouched) { lineUp(back); return true }
                Phase.BATTERY -> { lowBattery = false; lineUp(Phase.WAYPOINTS); return true }
                // over where it took off: on with the plan, by lining up again
                Phase.HOME -> { lineUp(back); return true }
                else -> {}
            }
            Press.FOLLOW -> if (plan.follow != null && problems.isEmpty() && phase in setOf(Phase.DONE, Phase.PAUSED, Phase.WAYPOINTS, Phase.LINING_UP)) {
                wantFollow = true
                if (phase != Phase.LINING_UP) lineUp(Phase.FOLLOWING)
                return true
            }
            Press.STOP -> if (phase != Phase.CHECKS) { phase = Phase.DONE; return true }
            // home: from anything, as long as it's in the air and the sticks are let go
            Press.HOME -> if (t != null && t.flying && !t.stickTouched && phase != Phase.RETURNING && phase != Phase.HOME) {
                if (phase == Phase.WAYPOINTS || phase == Phase.FOLLOWING) back = phase
                else if (phase != Phase.PAUSED && phase != Phase.HANDED_BACK && phase != Phase.BATTERY) back = Phase.WAYPOINTS
                goHome("Coming home", false); return true
            }
            Press.LAND -> if (phase == Phase.HOME && t != null && t.flying) { landNow = true; return true }
        }
        return false
    }

    private fun lineUp(to: Phase) {
        wantFollow = to == Phase.FOLLOWING || (to == Phase.PAUSED && back == Phase.FOLLOWING)
        lineAt = if (wantFollow) followPlace() else wps.getOrNull(next())?.place
        landed = false; unsureAt = null; backFrom = null
        phase = Phase.LINING_UP
    }

    /** What stands in the way of starting, as sentences: the plan's own problems, then the drone's state. */
    fun checks(t: Telemetry): List<String> {
        val out = ArrayList(problems)
        if (!t.linkOk) out += "No link to the drone."
        if (t.videoAgeMs > VIDEO_STALE_MS) out += "No video from the drone."
        if (t.gps < GPS_GOOD || t.satellites < SATELLITES_GOOD) out += "GPS is weak (${t.satellites} satellites): wait, or move into the open."
        if (t.battery < START_PCT) out += "The battery is at ${t.battery}%: start on a fuller one."
        return out
    }

    // ---------------------------------------------------------------------------------------------------- one step

    fun step(nowMs: Long, t: Telemetry, seen: List<Seen>): Step {
        val dt = if (lastStepMs < 0) 0.0 else ((nowMs - lastStepMs) / 1000.0).coerceIn(0.0, 0.5)
        lastStepMs = nowMs
        predict(t)
        for (s in seen) when (s) {
            is Seen.Pose -> fix(s, nowMs, t)
            is Seen.Range -> { range = s; ranges += s }
            is Seen.Rock -> rock = s
            is Seen.Climber -> if (s.score >= CLIMBER_SCORE) climber = s
        }
        // what it moves by that wasn't asked for is wind
        gustWorst *= kotlin.math.exp(-dt / GUST_FORGET_S)
        if (dt > 0 && mine) {
            val k = 1 - kotlin.math.exp(-dt / LAG_S); val g = min(1.0, dt / GUST_S)
            modelX += (sentX - modelX) * k; modelY += (sentY - modelY) * k
            gustX += ((vx - modelX) - gustX) * g; gustY += ((vy - modelY) - gustY) * g
            val n = hypot(gustX, gustY); if (n > GUST_MAX_MS) { gustX *= GUST_MAX_MS / n; gustY *= GUST_MAX_MS / n }
            gustWorst = max(gustWorst, min(n, GUST_MAX_MS))
        } else { modelX = vx; modelY = vy; gustX = 0.0; gustY = 0.0 }      // the user's flying isn't wind
        // where it has been: by GPS since it took off, and by its own reckoning where the pilot has flown it
        way.near = mine && phase in WORKING
        way.heard(t)
        if (t.stickTouched) crumbs.clear()          // flown by hand from here: its own places no longer lead to where it is
        else if (mine && has && phase in WORKING) place?.let { p ->
            val last = crumbs.lastOrNull()
            if (last == null || sqrt((p.x - last.x) * (p.x - last.x) + (p.y - last.y) * (p.y - last.y) + (p.z - last.z) * (p.z - last.z)) >= CRUMB_M) {
                if (crumbs.size >= CRUMBS_MOST) { val keep = crumbs.filterIndexed { k, _ -> k == 0 || k % 2 == 1 }; crumbs.clear(); crumbs += keep }
                crumbs += p
            }
        }
        sentX = 0.0; sentY = 0.0
        ranges.removeAll { nowMs - it.atMs > RANGE_KEEP_MS }
        // the drone flying itself (its own return to home, its own landing): never fought
        if (phase in HOLDING && t.own != Own.NONE) return handBack((if (t.own == Own.GOING_HOME) "The drone is returning to home by itself, straight and at its own height: " +
            "the app has let go. The controller's return button stops it." else "The drone is landing by itself: the app has let go.") + " Press resume to give the flight back.")
        // a stick touched: theirs at once, whatever else is true, and it stays theirs until they press resume
        if (phase in HOLDING && t.stickTouched) return handBack("You have the sticks. Press resume to give the flight back.")
        if (phase in HOLDING && !t.flying) return handBack("The drone has landed.")
        return when (phase) {
            Phase.CHECKS -> checks(t).let { out(Command.HOLD, false, if (it.isEmpty()) "Ready: take off, fly to the start by hand, and press start." else it.first()) }
            Phase.LINING_UP -> ready(nowMs, t).let { why -> out(Command.HOLD, false, why ?: "Lined up. Press go and let go of the sticks.", ready = why == null) }
            Phase.WAYPOINTS -> waypoints(nowMs, t)
            Phase.FOLLOWING -> follow(nowMs, t, dt)
            Phase.PAUSED -> out(Command.HOLD, true, "Paused: hovering. Press resume to go on.")
            Phase.BATTERY -> out(Command.HOLD, false, if (landed) (if (t.flying) "Landing where it took off." else "Landed where it took off.") +
                " For the rest of the plan: a fresh battery if it needs one, take off, fly near the next place and press resume."
                else if (lowBattery) "The battery is low: bring it back now. Press resume with a fresh one in the air." else
                "That's this battery's part done. Bring it back (or press Return home), change the battery, take off and press resume.")
            Phase.RETURNING -> returning(nowMs, t)
            Phase.HOME -> atHome(nowMs, t)
            Phase.HANDED_BACK -> out(Command.HOLD, false, "You're flying. Press resume to give the flight back.")
            Phase.DONE -> if (landed) out(Command.HOLD, false, if (t.flying) "Landing where it took off." else "Landed where it took off: ${shots.size} photos.")
                else out(Command.HOLD, false, "Done: ${shots.size} photos" + (if (skipped.size + inTheWay.size == 0) "" else ", ${skipped.size + inTheWay.size} left out") + ". Bring it back" + (if (t.flying) ", or press Return home." else ".") +
                if (plan.follow != null) " Or press follow for the climber." else "")
        }
    }

    private fun out(c: Command, control: Boolean, say: String, hover: Hover? = null, photo: Int? = null, ready: Boolean = false, land: Boolean = false): Step {
        mine = control && hover != Hover.LINK
        return Step(c, control, photo, say, phase, hover, place, sdM, i, ready, land)
    }

    /**
     * How much room is kept beyond each limit: the estimate's doubt, and how far the gusts of late would carry it
     * before it could answer.
     */
    val marginM: Double get() = SD_MARGIN * sdM + GUST_REACH_S * gustWorst

    /** The least the rock ahead may be away, going by the ranges of late: each less RANGE_SDS of its own sd. */
    private fun rangeLeast(nowMs: Long): Double? = ranges.filter { fresh(it.atMs, nowMs, RANGE_KEEP_MS) }.minOfOrNull { it.metres - RANGE_SDS * it.sdM }

    private fun handBack(say: String): Step {
        if (phase in setOf(Phase.WAYPOINTS, Phase.FOLLOWING)) back = phase      // paused, or coming home: what it was doing before stands
        phase = Phase.HANDED_BACK
        unsureAt = null; backFrom = null
        settledAt = null; shotAt = null; blockedAt = null
        return out(Command.HOLD, false, say)
    }

    // ---------------------------------------------------------------------------------------------------- where it is

    private fun predict(t: Telemetry) {
        val last = lastT
        lastT = t
        north?.let { turn = wrap(t.yawDeg - it) }
        // the drone's north and east speeds, as forward and right of its nose, then along the flight frame's axes
        val yaw = rad(t.yawDeg); val th = rad(turn)
        val fwd = t.vNorth * cos(yaw) + t.vEast * sin(yaw); val right = -t.vNorth * sin(yaw) + t.vEast * cos(yaw)
        vx = fwd * sin(th) + right * cos(th); vy = -fwd * cos(th) + right * sin(th); vz = t.vUp
        z = t.heightM + zOff
        if (last == null || !has || t.atMs <= last.atMs) return
        val gap = (t.atMs - last.atMs) / 1000.0
        val dt = gap.coerceAtMost(1.0)
        x += vx * dt; y += vy * dt
        val drift = if (t.gps < GPS_POOR) DRIFT_BLIND_MS else DRIFT_MS
        val sd = sqrt(varH) + drift * dt + (gap - dt) * rules.speed_ms         // a gap in telemetry: it may have gone anywhere at full speed
        varH = sd * sd + WALK_M2S * dt
        varZ += HEIGHT_WALK_M2S * gap
    }

    private fun fix(p: Seen.Pose, nowMs: Long, t: Telemetry) {
        val age = nowMs - p.atMs
        if (p.inliers < POSE_INLIERS || p.sdM > POSE_SD_MAX || p.sdM.isNaN() || age > POSE_OLD_MS || age < -LINK_STALE_MS) return
        val r = max(p.sdM, 0.03)
        if (north == null) north = wrap(t.yawDeg - p.place.turn)
        // the picture is from a moment ago: carry it forward by what the drone has moved since
        val lag = age.coerceAtLeast(0) / 1000.0
        val px = p.place.x + vx * lag; val py = p.place.y + vy * lag
        val off = hypot(px - x, py - y)
        if (!has || off > POSE_ODD_SDS * sqrt(varH + r * r) + POSE_ODD_M) {
            // the first it's had, or far from where it thinks it is: a bad match, unless the next ones say the same
            agreed = 0
            val o = odd
            oddRun = if (o != null && hypot(o.place.x - p.place.x, o.place.y - p.place.y) < POSE_ODD_M + 2 * r + rules.speed_ms * abs(p.atMs - o.atMs) / 1000.0) oddRun + 1 else 1
            odd = p
            if (oddRun >= POSE_ODD_RUN) take(p, nowMs, t, 2 * r)
            return
        }
        odd = null; oddRun = 0; agreed++
        val k = varH / (varH + r * r)
        x += k * (px - x); y += k * (py - y)
        varH = max((1 - k) * varH, (r / 2) * (r / 2))       // vision's errors aren't independent frame to frame: never surer than half of one
        val kz = varZ / (varZ + r * r)
        zOff += kz * (p.place.z + vz * lag - z); z = t.heightM + zOff
        varZ = max((1 - kz) * varZ, r * r)          // height has only vision to go by against the limits: never surer than one Pose
        north = north?.let { wrap(it + 0.2 * wrap(wrap(t.yawDeg - p.place.turn) - it)) }
        lastPoseMs = nowMs
    }

    private fun take(p: Seen.Pose, nowMs: Long, t: Telemetry, r: Double) {
        x = p.place.x; y = p.place.y; zOff = p.place.z - t.heightM; z = p.place.z
        varH = r * r; varZ = r * r
        north = wrap(t.yawDeg - p.place.turn); turn = p.place.turn
        has = true; odd = null; oddRun = 0; agreed = 1; lastPoseMs = nowMs
    }

    private fun fresh(atMs: Long?, nowMs: Long, forMs: Long = FRESH_MS) = atMs != null && nowMs - atMs <= forMs

    /** Why it must hover rather than fly on, if it must. */
    private fun hover(nowMs: Long, t: Telemetry): Hover? = when {
        !t.linkOk || nowMs - t.atMs > LINK_STALE_MS -> Hover.LINK
        t.videoAgeMs > VIDEO_STALE_MS -> Hover.VIDEO
        t.wind >= 2 -> Hover.WIND
        t.gps < GPS_POOR && !fresh(lastPoseMs, nowMs, POSE_FRESH_MS) -> Hover.GPS
        !has || sdM > unsureM -> Hover.UNSURE
        else -> null
    }

    private fun hovering(h: Hover, before: String = "", after: String = ""): Step {
        settledAt = null; blockedAt = null
        return out(Command.HOLD, true, before + said(h) + after, h)
    }

    private fun said(h: Hover) = when (h) {
            Hover.LINK -> "The link to the drone is lost: it's hovering."
            Hover.VIDEO -> "The video has stopped: hovering until it's back."
            Hover.WIND -> "The drone warns that the wind is too strong: hovering. Bring it down and back."
            Hover.GPS -> "GPS is poor and the picture isn't placing the drone: hovering."
            Hover.UNSURE -> "Not sure enough where the drone is for this near the rock: hovering until the picture places it."
            Hover.CLIMBER_LOST -> "Can't see the climber: hovering."
            Hover.CLIMBER_NEAR -> "The climber looks nearer than planned: hovering."
    }

    /** It's placed and may fly on: the next time it isn't counts afresh, once this has lasted. */
    private fun sure(nowMs: Long) {
        unsureAt = null
        if (backFrom == null) return
        val since = sureAt ?: nowMs.also { sureAt = it }
        if (nowMs - since >= BACK_KEEP_MS) { backFrom = null; sureAt = null }
    }

    /**
     * It can't fly on. Hovers; and where that's for being too unsure of its place beside the rock, or for the wind,
     * first backs straight out from the rock, by its own reckoning, to BACK_TO_M from it (BACK_M at most, and never out
     * of the plan's bounds): hovering on GPS a metre from rock is how a drone comes to touch it.
     */
    private fun troubled(h: Hover, nowMs: Long, t: Telemetry, before: String = ""): Step {
        sureAt = null
        if (h == Hover.LINK || !has || !(h == Hover.WIND || sdM > unsureM || (h == Hover.GPS))) return hovering(h, before)
        val since = unsureAt ?: nowMs.also { unsureAt = it }
        if (nowMs - since < BACK_WAIT_MS) return hovering(h, before)
        if (backFrom == null) {
            val a = rockAway(rules, x, y, z)
            backFrom = place; backWay = doubleArrayOf(a.nx, a.ny, a.nz); backBy = (BACK_TO_M - a.d).coerceIn(0.0, BACK_M)
        }
        val f = backFrom!!
        val gone = (x - f.x) * backWay[0] + (y - f.y) * backWay[1] + (z - f.z) * backWay[2]
        val v = if (gone >= backBy - 0.1) null else guard(RETREAT_MS * backWay[0], RETREAT_MS * backWay[1], RETREAT_MS * backWay[2], RETREAT_MS, nowMs, t)
        settledAt = null; blockedAt = null
        // done, or held by the plan's bounds: there it stays
        if (v == null || sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) < 0.05) {
            if (v != null) backBy = gone
            return hovering(h, before, if (gone >= 0.3) " It has backed ${fmt(gone)} m out from the rock. Take the sticks if it doesn't go on." else "")
        }
        return out(asked(v, 0.0, t.tiltDeg), true, before + said(h).substringBefore(": hovering") + ": backing away from the rock.", h)
    }

    /** A velocity in the flight frame (over the ground) as what's asked of the drone: less the wind, in its own frame. */
    private fun asked(v: DoubleArray, yawRate: Double, tilt: Double): Command {
        val ax = v[0] - gustX; val ay = v[1] - gustY
        sentX = ax; sentY = ay
        val th = rad(turn)
        return Command(forward = ax * sin(th) - ay * cos(th), right = ax * cos(th) + ay * sin(th), up = v[2], yawRate = yawRate, tilt = tilt)
    }

    /** Lining up: what's still wanted before GO, or null when ready. The user is flying; nothing is commanded. */
    private fun ready(nowMs: Long, t: Telemetry): String? {
        if (!t.flying) return "Take off and fly to the start by hand."
        if (!t.linkOk) return "No link to the drone."
        if (t.videoAgeMs > VIDEO_STALE_MS) return "No video from the drone."
        if (!has || !fresh(lastPoseMs, nowMs, POSE_FRESH_MS) || agreed < LINE_UP_POSES) return "Point the camera at the rock as in the plan's photo: the picture hasn't placed the drone yet."
        if (sdM > min(LINE_UP_SD, unsureM)) return "Hold it steady facing the rock: not sure enough yet where the drone is."
        val away = rockAway(rules, x, y, z)
        val r = rangeLeast(nowMs)
        if (away.d - marginM < rules.nearest_plane_m || (r != null && r < rules.clear_m)) return "Too near the rock: back away."
        if (z < rules.lowest_m) return "Too low: climb ${fmt(rules.lowest_m - z)} m."
        if (z > rules.highest_m) return "Too high: come down ${fmt(z - rules.highest_m)} m."
        val b = rules.box
        if (x < b.x0 || x > b.x1 || y < b.y0 || y > b.y1) return "Outside the plan's bounds: fly back towards the start."
        if (t.battery <= reserve()) return "The battery is too low to go on."
        val at = lineAt ?: return null
        val dx = at.x - x; val dy = at.y - y; val dz = at.z - z
        if (sqrt(dx * dx + dy * dy + dz * dz) <= NEAR_START_M) return null
        val parts = ArrayList<String>()
        if (abs(dx) > 0.5) parts += "${fmt(abs(dx))} m ${if (dx > 0) "right" else "left"}"
        if (abs(dy) > 0.5) parts += "${fmt(abs(dy))} m ${if (dy > 0) "back from the rock" else "towards the rock"}"
        if (abs(dz) > 0.5) parts += "${fmt(abs(dz))} m ${if (dz > 0) "up" else "down"}"
        return "Fly " + parts.joinToString(", ") + " (as you face the rock)."
    }

    private fun fmt(v: Double): String = ((v * 10).toLong() / 10.0).toString()

    /**
     * The battery percent below which it must turn back: what landing wants, and the way home as it would be flown
     * (back through its own places, then the way it was flown here), measured every few seconds.
     */
    fun reserve(): Double {
        if (lastStepMs - backAtMs >= BACK_EVERY_MS || lastStepMs < backAtMs) { backAtMs = lastStepMs; backM = homeM() }
        val secs = backM / (0.7 * min(rules.speed_ms, RETURN_MS)) + RETURN_EXTRA_S
        return LAND_PCT + secs / 60.0 * ((100.0 - LAND_PCT) / rules.battery_min) * RETURN_SPARE
    }

    private fun homeM(): Double {
        val here = place
        val own = if (here == null) emptyList() else traced(here)
        if (own.isEmpty()) return lastT?.let { way.at(it) }?.let { way.lengthBack(it) } ?: 0.0
        var m = hBackM; var at = here!!
        for (p in own) { m += sqrt((p.x - at.x) * (p.x - at.x) + (p.y - at.y) * (p.y - at.y) + (p.z - at.z) * (p.z - at.z)); at = p }
        return m
    }

    // ---------------------------------------------------------------------------------------------------- coming home

    /** The pilot's own places to go back through from here to where it took over; none if they don't lead here. */
    private fun traced(here: Place): List<Place> = when {
        !has || crumbs.isEmpty() -> emptyList()
        // a flat wall's allowed space has no corners to go round: straight to where it took over
        rules.around == null && plan.views.isEmpty() -> listOf(crumbs.first())
        else -> Way.path(crumbs.map { Way.At(it.x, it.y, it.z) }, Way.At(here.x, here.y, here.z), CRUMB_SHORT_M).map { crumbs[it] }
    }

    private fun goHome(why: String, land: Boolean) {
        if (shotAt != null && i < wps.size) advance(1)      // the photo just asked for is taken: not again when the plan's gone on with
        homeWhy = why; landAtHome = land; landNow = false; landed = false
        trace = place?.let { traced(it) } ?: emptyList(); traceI = 0
        wayBack = null; wayI = 0; homeAt = null
        from = place; settledAt = null; shotAt = null; blockedAt = null
        phase = Phase.RETURNING
    }

    private fun returning(nowMs: Long, t: Telemetry): Step {
        val lost = hover(nowMs, t)
        val cap = min(rules.speed_ms, RETURN_MS)
        if (traceI < trace.size) {
            // beside the rock, back through its own places: only while the picture places it
            if (lost != null) return troubled(lost, nowMs, t, "$homeWhy, but: ")
            sure(nowMs)
            val to = allowed(trace[traceI])
            val cmd = flyTo(to, from, cap, nowMs, t)
            if (off(to) <= WAY_TOL_M) { from = to; traceI++; blockedAt = null }
            else if (blocked && still()) {
                if (blockedAt == null) blockedAt = nowMs
                if (nowMs - blockedAt!! >= STUCK_MS) { from = place; traceI++; blockedAt = null }
            } else blockedAt = null
            return out(cmd, true, "$homeWhy: back the way it came beside the rock. Touch a stick to take over.")
        }
        // then the way it was flown here, by GPS
        if (lost == Hover.LINK) return hovering(lost, "$homeWhy, but: ")
        val here = way.at(t); val home = way.home
        if (here == null || home == null || t.gps < GPS_POOR) return out(Command.HOLD, true, "$homeWhy, but GPS is too poor to come back by: hovering. Take the sticks.", Hover.GPS)
        val path = wayBack ?: way.back(here).map { Way.level(it, home, HOME_M, HOME_NEAR_M) }.also { p ->
            wayBack = p; wayI = 0; blockedAt = null
            wayLeft = DoubleArray(p.size); for (k in p.size - 2 downTo 0) wayLeft[k] = wayLeft[k + 1] + Way.apart(p[k], p[k + 1])
        }
        while (wayI < path.size && Way.apart(path[wayI], here) <= (if (wayI == path.size - 1) WAY_TOL_M / 2 else WAY_TOL_M)) wayI++
        if (wayI >= path.size) { phase = Phase.HOME; homeAt = nowMs; return atHome(nowMs, t) }
        val p = path[wayI]
        // a stretch the pilot flew beside the rock isn't gone back through blind
        if (p.near && has && lost != null) return troubled(lost, nowMs, t, "$homeWhy, but: ")
        val d = Way.apart(p, here); val left = d + wayLeft[wayI]
        val want = min(cap, max(CREEP_MS, GAIN * left))
        val vN = want * (p.n - here.n) / d; val vE = want * (p.e - here.e) / d
        // as the pilot's own frame has velocities (predict()), so that the same guard and lean into the wind serve
        val yaw = rad(t.yawDeg); val th = rad(turn)
        val fwd = vN * cos(yaw) + vE * sin(yaw); val right = -vN * sin(yaw) + vE * cos(yaw)
        var v = doubleArrayOf(fwd * sin(th) + right * cos(th), -fwd * cos(th) + right * sin(th), (want * (p.u - here.u) / d).coerceIn(-CLIMB_MS, CLIMB_MS))
        if (has && lost == null) {
            // placed by the picture: never nearer the rock than the rules, wherever GPS says the way went
            sure(nowMs)
            v = guard(v[0], v[1], v[2], want, nowMs, t, bounds = false)
            if (blocked && still()) {
                if (blockedAt == null) blockedAt = nowMs
                if (nowMs - blockedAt!! >= 2 * STUCK_MS) return out(Command.HOLD, true, "$homeWhy, but the way it came is nearer the rock than it may go now: hovering. Take the sticks.", Hover.UNSURE)
            } else blockedAt = null
        }
        return out(asked(v, 0.0, t.tiltDeg), true, "$homeWhy: back the way it was flown here, ${fmt(left)} m to go. Touch a stick to take over.")
    }

    /** Over where it took off. It lands there by itself only for a low battery, and only where that's truly where it took off. */
    private fun atHome(nowMs: Long, t: Telemetry): Step {
        val since = homeAt ?: nowMs.also { homeAt = it }
        val where = if (way.fromTakeOff) "where it took off" else "where the app first heard from it"
        val must = landAtHome || t.battery <= LAND_PCT
        if (landNow || (must && way.fromTakeOff && nowMs - since >= HOME_WAIT_MS)) {
            landNow = false; landed = true
            phase = if (i < wps.size || plan.follow != null) Phase.BATTERY else Phase.DONE
            return out(Command.HOLD, false, "Landing $where.", land = true)
        }
        return out(Command.HOLD, true, "Over $where: " + when {
            must && way.fromTakeOff -> "landing in ${((HOME_WAIT_MS - (nowMs - since)) / 1000 + 1)} s, as the battery is low. Touch a stick to stop it."
            must -> "the battery is low. Land it."
            else -> "hovering. Press Land, or take the sticks."
        })
    }

    // ---------------------------------------------------------------------------------------------------- flying

    /**
     * Takes a wanted velocity (flight frame, m/s) and gives back the nearest one that's allowed: not out of the box or
     * the heights, not towards rock that's as near as the rules let it be (by the estimate less its doubt, and by
     * range), backing out if it's nearer, and no faster than the plan's speed, less near the rock.
     */
    private fun guard(wx: Double, wy: Double, wz: Double, cap: Double, nowMs: Long, t: Telemetry, bounds: Boolean = true): DoubleArray {
        var ax = wx; var ay = wy; var az = wz
        blocked = false
        if (bounds) {       // (the way home from the plan's space to where it took off leaves them)
            val b = rules.box
            ax = ax.coerceIn(APPROACH * (b.x0 - x), APPROACH * (b.x1 - x))
            ay = ay.coerceIn(APPROACH * (b.y0 - y), APPROACH * (b.y1 - y))
            val sdZ = SD_MARGIN * min(sqrt(varZ), (rules.highest_m - rules.lowest_m) / 8)
            az = az.coerceIn(APPROACH * (rules.lowest_m + sdZ - z), APPROACH * (rules.highest_m - sdZ - z))
        }
        val away = rockAway(rules, x, y, z)
        fun hold(room: Double, nx: Double, ny: Double, nz: Double = 0.0) {
            val most = max(APPROACH * room, -RETREAT_MS)        // below zero: it must be going the other way
            val toward = -(ax * nx + ay * ny + az * nz)
            if (toward > most) { ax += (toward - most) * nx; ay += (toward - most) * ny; az += (toward - most) * nz; blocked = true }
        }
        hold(away.d - marginM - rules.nearest_plane_m, away.nx, away.ny, away.nz)
        var near = away.d
        val r = range?.takeIf { fresh(it.atMs, nowMs) }
        if (r != null && t.tiltDeg > -60) {
            // what's ahead of the camera, whatever the plan thinks is there
            val th = rad(turn); val level = r.metres * cos(rad(t.tiltDeg))
            hold((rangeLeast(nowMs) ?: (r.metres - RANGE_SDS * r.sdM)) - GUST_REACH_S * gustWorst - rules.clear_m, -sin(th), cos(th))
            hold(away.d - marginM - rules.nearest_plane_m, away.nx, away.ny, away.nz)
            near = min(near, level + (rules.nearest_plane_m - rules.clear_m))
        }
        val most = min(min(cap, rules.speed_ms), max(CREEP_MS, NEAR_RATE * near))
        az = az.coerceIn(-CLIMB_MS, CLIMB_MS)
        val v = sqrt(ax * ax + ay * ay + az * az)
        if (v > most) { ax *= most / v; ay *= most / v; az *= most / v }
        return doubleArrayOf(ax, ay, az)
    }

    /**
     * A place as near the wanted one as the estimate's doubt lets it go: a waypoint planned right at a limit is flown
     * from marginM inside it.
     */
    private fun allowed(to: Place): Place {
        val sdZ = min(sqrt(varZ), (rules.highest_m - rules.lowest_m) / 8)
        val z = to.z.coerceIn(rules.lowest_m + SD_MARGIN * sdZ, rules.highest_m - SD_MARGIN * sdZ)
        val away = rockAway(rules, to.x, to.y, z)
        val lack = rules.nearest_plane_m + marginM - away.d
        return if (lack > 0) to.copy(x = to.x + lack * away.nx, y = to.y + lack * away.ny,
            z = (z + lack * away.nz).coerceAtMost(rules.highest_m - SD_MARGIN * sdZ)) else to.copy(z = z)
    }

    /** The command that flies towards a place along the leg from `leg`, guarded, and leaning into the wind. */
    private fun flyTo(to: Place, leg: Place?, cap: Double, nowMs: Long, t: Telemetry): Command {
        var tx = to.x; var ty = to.y; var tz = to.z
        if (leg != null) {
            val lx = to.x - leg.x; val ly = to.y - leg.y; val lz = to.z - leg.z
            val len = sqrt(lx * lx + ly * ly + lz * lz)
            if (len > CARROT_M) {
                val u = (((x - leg.x) * lx + (y - leg.y) * ly + (z - leg.z) * lz) / len + CARROT_M).coerceIn(0.0, len) / len
                tx = leg.x + u * lx; ty = leg.y + u * ly; tz = leg.z + u * lz
            }
        }
        // towards the point a little ahead on the leg, at a speed that falls away as the waypoint nears
        val toGo = off(to); val aim = sqrt((tx - x) * (tx - x) + (ty - y) * (ty - y) + (tz - z) * (tz - z)).coerceAtLeast(1e-9)
        val want = GAIN * max(toGo, min(aim, CARROT_M / 4))
        val v = guard(want * (tx - x) / aim, want * (ty - y) / aim, want * (tz - z) / aim, cap, nowMs, t)
        // the limits are on how it moves over the ground: what's asked of the drone is that less the wind, so that it does
        return asked(v, (YAW_GAIN * wrap(to.turn - turn)).coerceIn(-YAW_MAX, YAW_MAX), to.tilt)
    }

    private fun off(to: Place) = sqrt((to.x - x) * (to.x - x) + (to.y - y) * (to.y - y) + (to.z - z) * (to.z - z))

    private fun still() = sqrt(vx * vx + vy * vy + vz * vz) <= STILL_MS

    private fun there(to: Place, t: Telemetry) = off(to) <= min(POS_TOL_M, POS_TOL_SHARE * rules.nearest_plane_m) && still() &&
        abs(wrap(to.turn - turn)) <= YAW_TOL && abs(to.tilt - t.tiltDeg) <= TILT_TOL

    /** The next waypoint not left out, from i on. */
    private fun next(): Int {
        var k = i
        while (k < wps.size && wps[k].only_while_rock in leftOut) { skipped += wps[k].n; k++ }
        i = k
        return k
    }

    private fun waypoints(nowMs: Long, t: Telemetry): Step {
        if (next() >= wps.size) {
            phase = Phase.DONE
            return out(Command.HOLD, false, "That's every waypoint. Take the sticks and bring it back, or press Return home.")
        }
        val w = wps[i]
        if (w.battery != battery) { battery = w.battery; return handBattery(false) }
        if (t.battery <= reserve()) return lowBattery(nowMs, t)
        hover(nowMs, t)?.let { return troubled(it, nowMs, t) }
        sure(nowMs)
        val to = allowed(w.place)
        val cmd = flyTo(to, from, rules.speed_ms, nowMs, t)
        val name = "${i + 1} of ${wps.size}"
        shotAt?.let { at ->
            if (nowMs - at >= SHOT_MS) { shotAt = null; advance(1) }
            return out(cmd, true, "Photo $name.")
        }
        if (w.via) {
            // only on the way: through it, near enough, and on
            if (off(to) <= 2 * min(POS_TOL_M, POS_TOL_SHARE * rules.nearest_plane_m)) { from = to; i++; settledAt = null; blockedAt = null }
            else if (blocked && still()) {
                if (blockedAt == null) blockedAt = nowMs
                if (nowMs - blockedAt!! >= STUCK_MS) { from = place; i++; blockedAt = null }
            } else blockedAt = null
            return out(cmd, true, "Flying to waypoint $name.")
        }
        var short = false
        if (there(to, t)) {
            if (settledAt == null) settledAt = nowMs
            blockedAt = null
        } else {
            settledAt = null
            // held off it by the rock (or the rules) and not moving: after a while, make do
            if (blocked && still()) { if (blockedAt == null) blockedAt = nowMs } else blockedAt = null
            if (blockedAt?.let { nowMs - it >= STUCK_MS } == true) {
                blockedAt = null
                if (off(to) > SHORT_SHARE * rules.nearest_plane_m || abs(wrap(to.turn - turn)) > YAW_TOL) {
                    inTheWay += w.n; advance(1)
                    return out(Command.HOLD, true, "The rock is nearer than planned at waypoint $name: left out.")
                }
                short = true
            }
        }
        val settled = settledAt
        if (!short && (settled == null || nowMs - settled < SETTLE_MS)) return out(cmd, true, "Flying to waypoint $name.")
        w.only_while_rock?.let { way ->
            val seenRock = rock?.takeIf { fresh(it.atMs, nowMs) }
            if (seenRock == null && settled != null && nowMs - settled < SETTLE_MS + ROCK_WAIT_MS) return out(cmd, true, "Looking for rock at waypoint $name.")
            if (seenRock == null || seenRock.share < NO_ROCK) {
                // no rock here: the rest of this column if it's upwards, everything further that way if it's sideways
                var k = i
                if (way == "up") while (k < wps.size && wps[k].only_while_rock == "up" && wps[k].battery == w.battery && wps[k].kind == w.kind &&
                    wps[k].name == w.name && abs(wps[k].x - w.x) < 0.01) { skipped += wps[k].n; k++ }
                else { leftOut += way; skipped += w.n; k++ }
                advance(k - i)
                return out(Command.HOLD, true, "No more rock ${if (way == "up") "above" else "to the $way"}: going on.")
            }
        }
        shotAt = nowMs
        shots += Shot(w.n, place!!, short || off(w.place) > POS_TOL_M)
        return out(cmd, true, "Photo $name.", photo = w.n)
    }

    private fun advance(by: Int) {
        from = wps.getOrNull(i + by - 1)?.place?.takeIf { by == 1 && shots.lastOrNull()?.n == wps[i].n && !shots.last().short } ?: place
        i += by; settledAt = null; blockedAt = null
    }

    private fun handBattery(low: Boolean): Step {
        lowBattery = low; phase = Phase.BATTERY; back = Phase.WAYPOINTS; settledAt = null; shotAt = null
        return out(Command.HOLD, false, if (low) "The battery is low: take the sticks and bring it back now." else "Time for the next battery: take the sticks and bring it back, or press Return home.")
    }

    /** The battery is down to what coming home wants: it comes home by itself, and lands where it took off. */
    private fun lowBattery(nowMs: Long, t: Telemetry): Step {
        lowBattery = true; back = phase
        goHome("The battery is low", true)
        return returning(nowMs, t)
    }

    // ---------------------------------------------------------------------------------------------------- following

    /** Where the drone belongs for where the climber is taken to be: on the rail, or facing the sheet. */
    private fun followPlace(): Place? {
        val f = plan.follow ?: return null
        f.rail?.let { rail ->
            val k = railS.toInt().coerceIn(0, rail.size - 2); val u = (railS - k).coerceIn(0.0, 1.0)
            val a = rail[k]; val b = rail[k + 1]
            return Place(a.x + u * (b.x - a.x), a.y + u * (b.y - a.y), a.z + u * (b.z - a.z), wrap(a.turn + u * wrap(b.turn - a.turn)), a.tilt + u * (b.tilt - a.tilt))
        }
        f.sheet ?: return null
        // no line: out from the climber's place on the wall at the plan's angles, looking back at them; clamped into what the rules allow
        val tu = rad(f.turn); val up = rad(f.up)
        return Place(
            (sheetS + f.away_m * sin(tu) * cos(up)).coerceIn(rules.box.x0, rules.box.x1),
            (f.away_m * cos(tu) * cos(up)).coerceIn(max(rules.box.y0, rules.nearest_plane_m), rules.box.y1),
            (sheetH + f.away_m * sin(up)).coerceIn(rules.lowest_m, rules.highest_m), wrap(-f.turn), -f.up,
        )
    }

    private fun follow(nowMs: Long, t: Telemetry, dt: Double): Step {
        val f = plan.follow
        val first = followPlace()
        if (f == null || first == null) { phase = Phase.DONE; return out(Command.HOLD, false, "There's no climber to follow in this plan.") }
        if (t.battery <= reserve()) return lowBattery(nowMs, t)
        hover(nowMs, t)?.let { return troubled(it, nowMs, t) }
        sure(nowMs)
        if (!onRail) {
            // first to where following starts, as to any waypoint
            if (f.rail == null && sheetH == 0.0) { sheetS = (f.sheet!!.s0 + f.sheet.s1) / 2; sheetH = f.sheet.h0 }
            val to = followPlace()!!
            if (off(to) <= POS_TOL_M && abs(wrap(to.turn - turn)) <= YAW_TOL) onRail = true
            return out(flyTo(to, from, rules.speed_ms, nowMs, t), true, "Flying to where the climb starts.")
        }
        val c = climber?.takeIf { fresh(it.atMs, nowMs) }
        if (c == null) {
            if (!fresh(climber?.atMs, nowMs, CLIMBER_LOST_MS)) return hovering(Hover.CLIMBER_LOST)
            return out(flyTo(first, null, FOLLOW_MS, nowMs, t), true, "Following ${f.name.ifEmpty { "the climber" }}.")
        }
        // how much of the wall the picture takes in at the plan's distance, from the camera's 35 mm-equivalent lens
        val tall = 2 * f.away_m * (12.98 / plan.camera.f35); val wide = tall * 16 / 9
        if (c.h > 0 && PERSON_M / (c.h * tall / f.away_m) < NEAR_SHARE * f.away_m) return hovering(Hover.CLIMBER_NEAR)
        val du = (c.u - 0.5).let { if (abs(it) < FOLLOW_DEAD) 0.0 else it }; val dv = (0.5 - c.v).let { if (abs(it) < FOLLOW_DEAD) 0.0 else it }
        val rail = f.rail
        if (rail != null) {
            // the climber moves along the line: how the next step of it looks in the picture says which way they've gone
            val k = railS.toInt().coerceIn(0, rail.size - 2)
            val a = rail[k]; val b = rail[k + 1]
            val cx = b.climber[0] - a.climber[0]; val cy = b.climber[1] - a.climber[1]; val cz = b.climber[2] - a.climber[2]
            val len = sqrt(cx * cx + cy * cy + cz * cz).coerceAtLeast(1e-6)
            val th = rad(first.turn); val ti = rad(first.tilt)
            val inRight = (cx * cos(th) + cy * sin(th)) / len
            val inUp = (-cx * sin(th) * sin(ti) + cy * cos(th) * sin(ti) + cz * cos(ti)) / len
            val errM = du * wide * inRight + dv * tall * inUp
            val droneStep = sqrt((b.x - a.x) * (b.x - a.x) + (b.y - a.y) * (b.y - a.y) + (b.z - a.z) * (b.z - a.z))
            val ms = (FOLLOW_GAIN * errM).coerceIn(-FOLLOW_MS, FOLLOW_MS)
            railS = (railS + ms * dt / max(len, droneStep)).coerceIn(0.0, (rail.size - 1).toDouble())
        } else {
            val sh = f.sheet!!
            sheetS = (sheetS + (FOLLOW_GAIN * du * wide).coerceIn(-FOLLOW_MS, FOLLOW_MS) * dt).coerceIn(sh.s0, sh.s1)
            sheetH = (sheetH + (FOLLOW_GAIN * dv * tall).coerceIn(-FOLLOW_MS, FOLLOW_MS) * dt).coerceIn(sh.h0, sh.h1)
        }
        return out(flyTo(followPlace()!!, null, FOLLOW_MS, nowMs, t), true, "Following ${f.name.ifEmpty { "the climber" }}.")
    }

    /** How far along the rail it has followed, in steps (for the app's display and for tests). */
    val along: Double get() = railS
}
