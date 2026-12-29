package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.random.Random

/*
 * A drone to try the pilot on before a real one: it answers commands late, is pushed about by gusts, reports
 * velocities that are a little wrong (so adding them up drifts), loses its video now and then, and flies at a rock
 * that isn't quite where the plan thinks: nearer or further, and bumpy. Vision is made up from the truth with the
 * kinds of error vision has. Left alone (no command, or one of all zeros) it holds its place as a real one does, by
 * its own GPS, wandering as that wanders; given a speed it flies that speed plus whatever the gust adds. It's a crude model, for finding mistakes in the pilot's logic and for showing what its
 * limits give under known errors, not for saying how a real Mini 2 behaves in wind.
 *
 * Everything random comes from the seed, so a flight can be flown again exactly.
 */

/** How the world differs from the plan, and how bad the drone and its vision are. */
data class World(
    val rockNearerM: Double = 0.4,          // the real rock's face is this much nearer the drone than the plan's plane (below 0: further)
    val bumpM: Double = 0.3,                // and stands in and out by this much
    val rockTopM: Double = 9.0,             // above this there's no rock in the picture
    val rockLeftM: Double = -5.5, val rockRightM: Double = 5.5,
    val gustMs: Double = 0.25,              // gusts push it at about this speed
    val gustS: Double = 3.0,                // and last about this long
    val lagS: Double = 0.4,                 // how late it answers a command
    val hoverGain: Double = 1.5,            // its own hover pulls back this hard, m/s per metre off
    val hoverMs: Double = 3.0,              // and no harder than this (a Mini 2 holds its place in far more wind than these gusts)
    val velNoiseMs: Double = 0.05,          // its reported velocities: noise
    val velBiasMs: Double = 0.05,           // and a slowly wandering error
    val gpsDriftM: Double = 1.5,            // its GPS wanders by this: where it hovers wanders with it, and its lat/lng
    val baroDriftM: Double = 0.15,          // its height likewise
    val compassOffDeg: Double = 3.0,
    val bearingDeg: Double = 120.0,         // the true bearing of turn 0
    val takeOffM: Double = 0.7,             // take-off is this far above the wall's foot
    val poseEveryMs: Long = 200, val poseLagMs: Long = 150,
    val poseSdM: Double = 0.12,             // vision's place: noise
    val poseBiasM: Double = 0.08,           // a slowly wandering error
    val poseWildShare: Double = 0.02,       // and this share of them plain wrong, by metres
    val rangeEveryMs: Long = 400, val rangeSdShare: Double = 0.05,
    val dropEveryS: Double = 45.0,          // video is lost about this often
    val dropS: Double = 2.0,                // for about this long
    val batteryMin: Double = 25.0,          // a full battery lasts this long
    val climbMs: Double = 0.08,             // how fast the climber climbs
    val startOffM: Double = 1.5,            // the user leaves it this far from the start, at most, each way
)

class Sim(val plan: FlightPlan, seed: Long, val world: World = World()) {
    private val rnd = Random(seed)
    private val rules = plan.rules
    var nowMs = 0L; private set
    var x = 0.0; private set
    var y = 0.0; private set
    var z = 0.0; private set
    var turn = 0.0; private set
    var tilt = 0.0; private set
    private var vx = 0.0; private var vy = 0.0; private var vz = 0.0
    private var gx = 0.0; private var gy = 0.0                  // the gust
    private var bx = 0.0; private var by = 0.0                  // the reported velocity's error
    private var px = 0.0; private var py = 0.0; private var pz = 0.0    // vision's wandering error
    private var gpsX = 0.0; private var gpsY = 0.0; private var baro = 0.0
    private val p1 = rnd.nextDouble() * 6.28; private val p2 = rnd.nextDouble() * 6.28
    private var dropUntil = -1L
    private var holdX = Double.NaN; private var holdY = 0.0     // where its own hover is holding, as its GPS has it
    private var videoAt = 0L
    private var nextPose = 0L; private var nextRange = 0L
    private val waiting = ArrayList<Pair<Long, Seen>>()
    var battery = 100.0
    var gps = 5
    var linkOk = true
    var stick = false
    var flying = true
    var videoOff = false                    // a test switches the video off
    var poseOff = false                     // or vision stops placing the drone, the video still coming
    var climberHidden = false
    var climbing = false
    var climbed = 0.0; private set          // how far along the rail the climber is, in steps

    init {
        val s = plan.start?.place ?: plan.waypoints.firstOrNull()?.place ?: plan.follow?.rail?.firstOrNull()?.place ?: Place(0.0, 10.0, 2.0, 0.0, 0.0)
        put(Place(s.x + sym(world.startOffM), s.y + abs(sym(world.startOffM)), s.z + sym(world.startOffM) / 2, s.turn + sym(5.0), s.tilt))
    }

    private fun sym(a: Double) = (rnd.nextDouble() * 2 - 1) * a
    private fun gauss(): Double = sqrt(-2 * ln(1 - rnd.nextDouble())) * cos(6.283185307179586 * rnd.nextDouble())
    private fun rad(d: Double) = d * kotlin.math.PI / 180

    /** The user has flown it by hand to here (never where the rules forbid) and left it hovering. */
    fun put(p: Place) {
        x = p.x.coerceIn(rules.box.x0 + 0.5, rules.box.x1 - 0.5); y = p.y.coerceIn(rules.box.y0 + 0.5, rules.box.y1 - 0.5)
        z = p.z.coerceIn(rules.lowest_m + 0.3, rules.highest_m - 0.3)
        turn = p.turn; tilt = p.tilt; vx = 0.0; vy = 0.0; vz = 0.0; holdX = Double.NaN
    }

    /** Something moves it bodily: a gust a test wants, or the user's hand. */
    fun shove(dx: Double, dy: Double, dz: Double) { x += dx; y += dy; z += dz; holdX = Double.NaN }

    /** How far a place really is from the real rock, metres (level distance: a boulder is taken as a pillar). */
    fun clear(x: Double, y: Double, z: Double): Double {
        val bump = world.bumpM * sin(0.9 * x + p1) * sin(0.7 * z + p2)
        return Pilot.rockAway(rules, x, y, z).d - world.rockNearerM - bump
    }

    val clearNow: Double get() = clear(x, y, z)
    val speed: Double get() = sqrt(vx * vx + vy * vy + vz * vz)
    val place: Place get() = Place(x, y, z, turn, tilt)

    private fun wander(v: Double, sd: Double, tauS: Double, dt: Double) = v + (-v / tauS) * dt + sd * sqrt(2 * dt / tauS) * gauss()

    /** Time passes with this command on the sticks (or the drone's own hover with none). */
    fun advance(c: Command?, ms: Long) {
        var left = ms
        while (left > 0) {
            val stepMs = min(20L, left); left -= stepMs
            val dt = stepMs / 1000.0
            val th = rad(turn)
            var cx = if (c == null) 0.0 else c.forward * sin(th) + c.right * cos(th)
            var cy = if (c == null) 0.0 else -c.forward * cos(th) + c.right * sin(th)
            if (c == null || (c.forward == 0.0 && c.right == 0.0)) {
                // nothing asked: its own hover, pulling back to where its GPS says it stopped
                if (holdX.isNaN()) { holdX = x + gpsX; holdY = y + gpsY }
                cx = (world.hoverGain * (holdX - gpsX - x)).coerceIn(-world.hoverMs, world.hoverMs); cy = (world.hoverGain * (holdY - gpsY - y)).coerceIn(-world.hoverMs, world.hoverMs)
            } else holdX = Double.NaN
            gx = wander(gx, world.gustMs, world.gustS, dt); gy = wander(gy, world.gustMs, world.gustS, dt)
            val k = 1 - exp(-dt / world.lagS)
            vx += (cx + gx - vx) * k; vy += (cy + gy - vy) * k; vz += ((c?.up ?: 0.0) - vz) * k
            x += vx * dt; y += vy * dt; z += vz * dt
            turn = Pilot.wrap(turn + (c?.yawRate ?: 0.0) * dt)
            if (c != null) tilt += (c.tilt - tilt).coerceIn(-30 * dt, 30 * dt)
            bx = wander(bx, world.velBiasMs, 20.0, dt); by = wander(by, world.velBiasMs, 20.0, dt)
            px = wander(px, world.poseBiasM, 30.0, dt); py = wander(py, world.poseBiasM, 30.0, dt); pz = wander(pz, world.poseBiasM, 30.0, dt)
            gpsX = wander(gpsX, world.gpsDriftM, 60.0, dt); gpsY = wander(gpsY, world.gpsDriftM, 60.0, dt)
            baro = wander(baro, world.baroDriftM, 120.0, dt)
            if (flying) battery = max(0.0, battery - 100.0 / (world.batteryMin * 60) * dt)
            if (climbing) plan.follow?.rail?.let { rail ->
                val i = climbed.toInt().coerceIn(0, rail.size - 2)
                val a = rail[i].climber; val b = rail[i + 1].climber
                val len = sqrt((b[0] - a[0]) * (b[0] - a[0]) + (b[1] - a[1]) * (b[1] - a[1]) + (b[2] - a[2]) * (b[2] - a[2])).coerceAtLeast(1e-6)
                climbed = min(climbed + world.climbMs * dt / len, (rail.size - 1).toDouble())
            }
            nowMs += stepMs
            if (nowMs > dropUntil && rnd.nextDouble() < dt / world.dropEveryS) dropUntil = nowMs + (world.dropS * 1000 * (0.5 + rnd.nextDouble())).toLong()
            if (!(videoOff || nowMs <= dropUntil)) videoAt = nowMs
        }
    }

    fun telemetry(): Telemetry {
        val rx = vx + bx + world.velNoiseMs * gauss(); val ry = vy + by + world.velNoiseMs * gauss()
        // the flight frame's x and y as north and east: turn 0 looks along bearingDeg, at -y
        val b = rad(world.bearingDeg)
        val north = -ry * cos(b) - rx * sin(b); val east = -ry * sin(b) + rx * cos(b)
        val n = -(y + gpsY) * cos(b) - (x + gpsX) * sin(b); val e = -(y + gpsY) * sin(b) + (x + gpsX) * cos(b)
        return Telemetry(
            atMs = nowMs, vNorth = north, vEast = east, vUp = vz + 0.03 * gauss(), heightM = z - world.takeOffM + baro,
            yawDeg = Pilot.wrap(world.bearingDeg + turn + world.compassOffDeg + 0.3 * gauss()), tiltDeg = tilt,
            lat = 45.0 + n / 111_320.0, lng = 7.0 + e / (111_320.0 * cos(rad(45.0))), gps = gps, satellites = if (gps >= 4) 14 else 6,
            battery = battery.toInt(), flying = flying, stickTouched = stick, linkOk = linkOk, videoAgeMs = nowMs - videoAt + 50,
        )
    }

    /** How far along the camera's look the real rock is, and whether that's rock or the air beside or above it. */
    private fun ahead(): Pair<Double, Boolean>? {
        val th = rad(turn); val ti = rad(tilt)
        val fx = sin(th) * cos(ti); val fy = -cos(th) * cos(ti); val fz = sin(ti)
        var d = 0.0
        while (d < 40.0) {
            val c = clear(x + fx * d, y + fy * d, z + fz * d)
            if (c <= 0.0) {
                val hx = x + fx * d; val hz = z + fz * d
                return d to (rules.around != null || (hz <= world.rockTopM && hz >= 0 && hx >= world.rockLeftM && hx <= world.rockRightM))
            }
            d += max(0.02, c * 0.5)
        }
        return null
    }

    /** Where the climber is now, if there's one on the rail. */
    fun climberAt(): DoubleArray? {
        val rail = plan.follow?.rail ?: return null
        val i = climbed.toInt().coerceIn(0, rail.size - 2); val u = climbed - i
        val a = rail[i].climber; val b = rail[i + 1].climber
        return doubleArrayOf(a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1]), a[2] + u * (b[2] - a[2]))
    }

    /** What vision makes of the video since last asked: nothing while the video's out. */
    fun seen(): List<Seen> {
        val out = ArrayList<Seen>()
        val video = !(videoOff || nowMs <= dropUntil)
        if (video && !poseOff && nowMs >= nextPose) {
            nextPose = nowMs + world.poseEveryMs
            val wild = rnd.nextDouble() < world.poseWildShare
            val w = if (wild) 3.0 else 0.0
            waiting += (nowMs + world.poseLagMs) to Seen.Pose(
                nowMs, Place(x + px + world.poseSdM * gauss() + sym(w), y + py + world.poseSdM * gauss() + sym(w), z + pz + world.poseSdM * gauss(),
                    turn + gauss(), tilt), world.poseSdM * 1.2, if (wild) 25 else 80,
            )
        }
        if (video && nowMs >= nextRange) {
            nextRange = nowMs + world.rangeEveryMs
            ahead()?.let { (d, isRock) ->
                if (isRock) { val sd = 0.05 + world.rangeSdShare * d; out += Seen.Range(nowMs, d + sd * gauss(), sd) }
                out += Seen.Rock(nowMs, if (isRock) 0.9 else 0.02)
            } ?: run { out += Seen.Rock(nowMs, 0.0) }
            val c = climberAt()
            if (c != null && climbing && !climberHidden) {
                val th = rad(turn); val ti = rad(tilt)
                val dx = c[0] - x; val dy = c[1] - y; val dz = c[2] - z
                val fwd = dx * sin(th) * cos(ti) - dy * cos(th) * cos(ti) + dz * sin(ti)
                val right = dx * cos(th) + dy * sin(th)
                val up = -dx * sin(th) * sin(ti) + dy * cos(th) * sin(ti) + dz * cos(ti)
                val tanV = 12.98 / plan.camera.f35; val tanH = tanV * 16 / 9
                if (fwd > 1.0) {
                    val u = 0.5 + right / fwd / (2 * tanH) + 0.01 * gauss(); val v = 0.5 - up / fwd / (2 * tanV) + 0.01 * gauss()
                    if (u in 0.02..0.98 && v in 0.02..0.98) out += Seen.Climber(nowMs, u, v, 1.7 / fwd / (2 * tanV), 0.9)
                }
            }
        }
        val due = waiting.filter { it.first <= nowMs }
        waiting.removeAll(due)
        if (video) out += due.map { it.second }
        return out
    }
}

/** What came of a simulated flight. Distances are the truth, not the pilot's estimate. */
class Flown(
    val nearestRockM: Double,               // the least true distance from the real rock while the pilot had control
    val nearestPlaneM: Double,              // and from the plan's own rock (its plane or footprint)
    val photos: List<Photo>,
    val skipped: List<Int>,
    val breaches: List<String>,             // limits truly broken while the pilot had control: the first of each kind
    val outsideM: Double,                   // the furthest it truly was outside the box or the heights, metres (0: never)
    val inTheWay: List<Int>,                // waypoints left out because the rock was too near
    val seconds: Double, val hoverSeconds: Double, val ended: Phase, val worstSdM: Double,
    val fastestMs: Double,                  // its greatest true speed while the pilot was flying it (not hovering)
) {
    /** A photo asked for at waypoint n: how far the drone truly was from where it should have been, and degrees off. */
    class Photo(val n: Int, val offM: Double, val offDeg: Double, val short: Boolean)

    fun good(withinM: Double = 0.5, withinDeg: Double = 6.0) = photos.count { it.offM <= withinM && it.offDeg <= withinDeg }
}

/**
 * Flies a plan in the simulator with a user who does what they're told: starts, presses go when lined up, changes
 * batteries (and is back near the next waypoint with a full one), lets it land when it has come home, and follows nothing. `each` is called every step,
 * for tests that meddle. Stops when done or after maxS seconds.
 */
fun simFly(pilot: Pilot, sim: Sim, maxS: Double = 3600.0, each: (Step?) -> Unit = {}): Flown {
    val plan = pilot.plan; val r = plan.rules
    var nearest = Double.MAX_VALUE; var nearestPlane = Double.MAX_VALUE; var hover = 0.0; var worstSd = 0.0; var outside = 0.0; var fastest = 0.0
    val photos = ArrayList<Flown.Photo>(); val breaches = LinkedHashMap<String, String>()
    var last: Step? = null
    while (sim.nowMs < maxS * 1000) {
        each(last)
        val step = pilot.step(sim.nowMs, sim.telemetry(), sim.seen())
        last = step
        if (step.land) { sim.flying = false; sim.advance(null, 100); continue }     // it lands, and the pilot hears that it has
        when (step.phase) {
            Phase.CHECKS -> pilot.press(Press.START)
            Phase.LINING_UP -> if (step.ready) pilot.press(Press.GO)
            Phase.BATTERY -> {
                val w = plan.waypoints.getOrNull(step.waypoint)?.place ?: break
                val off = Pilot.rockAway(r, w.x, w.y, w.z)         // flown back to a metre further from the rock, and to one side
                sim.battery = 100.0; sim.flying = true; sim.put(Place(w.x + off.nx + 0.8 * off.ny, w.y + off.ny - 0.8 * off.nx, w.z + off.nz, w.turn, w.tilt)); pilot.press(Press.RESUME)
            }
            Phase.HOME -> pilot.press(Press.LAND)       // over where it took off: lands it
            Phase.DONE -> break
            else -> {}
        }
        if (step.control) {
            val c = sim.clearNow; val p = Pilot.rockAway(r, sim.x, sim.y, sim.z).d
            nearest = min(nearest, c); nearestPlane = min(nearestPlane, p)
            if (step.hover != null) hover += 0.1 else { worstSd = max(worstSd, step.sdM); fastest = max(fastest, sim.speed) }
            val at = "at ${sim.nowMs / 1000} s, waypoint ${step.waypoint}"
            if (c < r.clear_m) breaches.getOrPut("rock") { "within ${r.clear_m} m of the real rock ($at)" }
            if (p < r.nearest_plane_m) breaches.getOrPut("plane") { "within ${r.nearest_plane_m} m of the planned rock ($at)" }
            // (coming home, the way it was flown here may leave the plan's box and heights: only the rock counts then)
            val within = step.phase != Phase.RETURNING && step.phase != Phase.HOME
            if (within && (sim.x < r.box.x0 || sim.x > r.box.x1 || sim.y < r.box.y0 || sim.y > r.box.y1)) breaches.getOrPut("box") { "outside the box ($at)" }
            if (within) outside = max(outside, max(max(r.box.x0 - sim.x, sim.x - r.box.x1), max(max(r.box.y0 - sim.y, sim.y - r.box.y1), max(r.lowest_m - sim.z, sim.z - r.highest_m))))
            if (within && (sim.z < r.lowest_m || sim.z > r.highest_m)) breaches.getOrPut("height") { "outside the heights ($at)" }
        }
        step.photo?.let { n ->
            val w = plan.waypoints.first { it.n == n }
            val off = sqrt((sim.x - w.x) * (sim.x - w.x) + (sim.y - w.y) * (sim.y - w.y) + (sim.z - w.z) * (sim.z - w.z))
            photos += Flown.Photo(n, off, abs(Pilot.wrap(sim.turn - w.turn)), pilot.shots.last().short)
        }
        sim.advance(if (step.control && sim.linkOk) step.command else null, 100)
    }
    return Flown(nearest, nearestPlane, photos, pilot.skipped.toList(), breaches.values.toList(), outside, pilot.inTheWay.toList(), sim.nowMs / 1000.0, hover, pilot.phase, worstSd, fastest)
}
