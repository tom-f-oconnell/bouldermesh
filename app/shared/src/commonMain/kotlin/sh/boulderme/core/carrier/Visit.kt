package sh.boulderme.core.carrier

import kotlinx.serialization.Serializable
import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Telemetry
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sin

/*
 * One visit to a crag, from the carrier's landing to its leaving: what the phone on board runs. No threads and no clock
 * of its own, like the Pilot: step() is called about ten times a second with what everything last said, and answers with
 * what to ask of each. The same words in always give the same words out, so whole visits are run in tests.
 *
 * What it never does by itself: fly the Mini, or fly home. Each takes an order from the person that was made in the last
 * few seconds. Once the Mini is in the air it needs nobody: if the person can't be heard it comes back and lands.
 * Whatever fails, the Mini's own controller aboard (RC_LOST and DJI's low-battery landing) is still under it.
 */

@Serializable enum class Stage { TRAVELLING, SHUT, OPENING, READY, WAKING, LETTING_GO, RISING, WORKING, RETURNING, LANDING, HOLDING, SLEEPING, SHUTTING, LEAVING, STUCK }

/** What flies the Mini over the rock between leaving the dock and coming back: the flying app's Pilot, or a test. */
interface Errand {
    /** Null once it's done. */
    fun step(nowMs: Long, t: Telemetry): Command?
    val shots: Int get() = 0
}

data class Words(
    val nowMs: Long,
    val clockMs: Long,
    val dock: DockSaid?,
    val power: Power?,
    val weather: Weather?,
    val mini: Telemetry?,               // null: DJI's SDK hasn't found it
    val mark: Mark? = null,             // the tray's marks, by the Mini's camera
    val fins: Mark? = null,             // the Mini, by the carrier's cameras
    val blocked: Boolean = false,       // those cameras see something else on the tray
    val from: Pair<Double, Double>? = null,     // the Mini from the dock by its own reckoning: metres north, east
    val carrier: Report.Carrier? = null,
    val orders: List<Order> = emptyList(),
    val heard: Boolean = false,         // the relay answered since the last step
    val fire: Fire? = null,             // null: not heard lately
)

data class Doing(
    val stage: Stage,
    val says: String,
    val move: Move? = null,             // for the dock, once
    val mini: Command? = null,          // null: the app must not be commanding the Mini
    val takeOff: Boolean = false,       // for the Mini, once
    val confirmLanding: Boolean = false,
    val goHome: Boolean = false,        // for the carrier's autopilot, once: arm, and fly the way home that it holds
    val landCarrier: Boolean = false,
    val charge: Charging? = null,
    val dish: Boolean = true,
    val answers: List<Answer> = emptyList(),
    val may: List<Ask> = emptyList(),
    val stuck: String? = null,
)

class Visit(private val errand: () -> Errand, private val needFins: Boolean = true) {
    companion object {
        const val RISE_M = 3.0
        const val WAKE_MS = 60_000L         // for the Mini to start and DJI's SDK to find it
        const val BACK_AT = 35              // percent: comes back whatever it's doing
        const val NEAR_M = 0.8              // over the dock by its own reckoning: near enough to look for the marks
        const val BACK_MS = 3.0
        const val SETTLE_MS = 3_000L
        const val AWAKE_MS = 15 * 60_000L
        const val BACK_OFF_M = 4.0
        const val HOPS = 3
        const val FULL_MS = 60_000L
        const val FULL_FROM = 85.0          // takes no charge below this: a bad plug, not a full battery
        const val BLOCKED_M = 1.2           // above this it waits for the tray to be clear; lower, it's the Mini that's in the way
        const val BLOCKED_MS = 1_500L       // for this long, not at one odd look
    }

    var stage = Stage.SHUT; private set
    var stuck: String? = null; private set
    private var says = "Parked, and shut."
    private val orders = Orders()
    private val beat = Heartbeat()
    private var sinceMs = -1L
    private var seq: Sequence? = null
    private var landing: TagLanding? = null
    private var job: Errand? = null
    private var stopped = false
    private var backing: Pair<Double, Double>? = null
    private var awakeUntil = 0L
    private var charging = false
    /** The Mini's battery while it's off: as last heard, plus what the plug has given it. Null: never heard. */
    var miniPercent: Double? = null; private set
    private var lastMs = -1L
    private var fullSince = -1L
    private var sent = false
    private var asleep = true               // the Mini is off
    private var landedMs = -1L
    private var hops = 0
    private var blockedMs = -1L

    private fun to(s: Stage, now: Long, why: String, moves: List<Move>? = null) { stage = s; sinceMs = now; says = why; seq = moves?.let { Sequence(it) } }
    private fun stick(why: String, now: Long) { stuck = why; to(Stage.STUCK, now, why) }

    /** Towards the dock from `n` metres north and `e` east of it: up first, so that it comes in over things and not through them. */
    private fun back(t: Telemetry, n: Double, e: Double): Command {
        val far = hypot(n, e)
        val up = if (t.heightM < RISE_M - 0.3) 0.8 else if (t.heightM > RISE_M + 1 && far < 5) -0.8 else 0.0
        val v = if (t.heightM < RISE_M - 0.6 && t.heightM > 0.3 && far > 2) 0.0 else (far * 0.6).coerceAtMost(BACK_MS)
        val a = t.yawDeg * PI / 180
        val north = -n / max(far, 0.01) * v; val east = -e / max(far, 0.01) * v
        return Command(north * cos(a) + east * sin(a), -north * sin(a) + east * cos(a), up, 0.0, if (far < 8) -90.0 else -30.0)
    }

    /** With the Mini there and held, whatever is needed to have it plugged in. */
    private fun plug(w: Words) = if (w.dock?.miniSeated == true && w.dock.barsHold >= 0.98) Dock.PLUG else emptyList()

    val aloft get() = stage in setOf(Stage.RISING, Stage.WORKING, Stage.RETURNING, Stage.LANDING)

    /** Null, or why it won't be done now. */
    fun mayNot(a: Ask, w: Words): String? {
        val d = w.dock
        val p = w.power
        fun weather(f: (Weather) -> String?) = if (w.weather == null) "nothing is known of the weather there" else f(w.weather)
        return when (a) {
            Ask.STAY_AWAKE -> null
            Ask.STOP, Ask.BACK_OFF -> if (stage == Stage.WORKING || stage == Stage.RETURNING) null else "the Mini isn't out flying"
            Ask.COME_BACK -> if (stage == Stage.WORKING) null else "the Mini isn't out flying"
            Ask.OPEN -> if (stage != Stage.SHUT) "it isn't shut" else weather { Gate.open(it) }
            Ask.SHUT -> when { stage != Stage.READY -> "the Mini isn't held in an open dock"; !asleep -> "the Mini is still on"; else -> null }
            Ask.FLY -> when {
                stage != Stage.READY -> "the dock isn't open and ready"
                d == null -> "the dock doesn't answer"
                d.fault != null -> d.fault
                else -> weather { Gate.mini(it, w.mini?.battery ?: miniPercent?.toInt() ?: 100, w.fire) }
            }
            Ask.HOME -> when {
                stage != Stage.SHUT -> "the dock isn't shut"
                d == null || w.nowMs - d.atMs > Dock.STALE_MS -> "the dock doesn't answer"
                d.fault != null -> d.fault
                d.doorsOpen > 0.01 -> "the doors aren't shut"
                d.miniSeated && d.barsHold < 0.98 -> "the Mini isn't held"
                p == null -> "nothing is known of its battery"
                else -> weather { Gate.home(it, p, w.fire) }
            }
            Ask.CARRIER_LAND -> if (stage == Stage.TRAVELLING || stage == Stage.LEAVING) null else "the carrier isn't flying"
        }
    }

    fun step(w: Words): Doing {
        val now = w.nowMs
        if (sinceMs < 0) sinceMs = now
        if (w.heard) beat.heard(now)
        var move: Move? = null; var mini: Command? = null
        var takeOff = false; var confirm = false; var goHome = false; var landCarrier = false
        val answers = ArrayList<Answer>()

        for (o in w.orders) {
            val old = orders.take(o, w.clockMs)
            if (old != null) { answers += old; continue }
            val no = mayNot(o.ask, w)
            if (no != null) { answers += Answer(o.n, false, no); continue }
            answers += Answer(o.n, true, "doing it")
            awakeUntil = now + AWAKE_MS
            when (o.ask) {
                Ask.STAY_AWAKE -> {}
                Ask.STOP -> { stopped = true; backing = null; says = "Stopped where it is, as asked." }
                Ask.BACK_OFF -> { stopped = true; backing = w.from }
                Ask.COME_BACK -> to(Stage.RETURNING, now, "Coming back, as asked.")
                Ask.OPEN -> to(Stage.OPENING, now, "Opening the dock.", Dock.OPEN + plug(w))
                Ask.SHUT -> to(Stage.SHUTTING, now, "Shutting the dock.", Dock.SHUT)
                Ask.FLY -> { stopped = false; to(Stage.WAKING, now, "Turning the Mini on.", if (asleep) Dock.PRESS else emptyList()) }
                Ask.HOME -> { sent = false; to(Stage.LEAVING, now, "Leaving for home.", listOf(Move.Reach(false))) }      // the plug isn't left to shake in the Mini's port
                Ask.CARRIER_LAND -> landCarrier = true
            }
        }

        // whatever list of movements this stage has
        seq?.let { s ->
            // the Mini can't be turned on while it charges: that's switched off first, and seen to be
            if (stage == Stage.WAKING && (w.dock?.chargeW ?: 0.0) > Dock.CHARGING_W && now - sinceMs < WAKE_MS) says = "Waiting for it to stop charging."
            else move = s.step(now, w.dock)
            s.now?.let { if (!s.finished) says = "${Sequence.say(it)}." }
            s.stuck?.let { stick(it, now) }
        }
        val moved = seq?.finished ?: true
        val t = w.mini
        val lost = beat.lost(now)

        when (stage) {
            Stage.SHUT, Stage.READY, Stage.STUCK -> {}
            Stage.TRAVELLING -> if (w.dock?.parked == true) to(Stage.SHUT, now, "Landed. Parked, and shut.", plug(w))
            Stage.LEAVING -> if (!moved || stage != Stage.LEAVING) {} else if (!sent) { sent = true; goHome = true; sinceMs = now; says = "Leaving for home." }
                else if (w.carrier?.armed == true && w.dock?.parked != true) to(Stage.TRAVELLING, now, "Flying home.")
                else if (now - sinceMs > 60_000) stick("the carrier didn't take off", now)
            Stage.OPENING -> if (moved) to(Stage.READY, now, "Open. The Mini is held and plugged in.")
            Stage.WAKING -> if (moved && stage == Stage.WAKING) {
                asleep = false
                if (t != null && t.linkOk) {
                    val no = w.weather?.let { Gate.mini(it, t.battery, w.fire) } ?: "nothing is known of the weather there".takeIf { w.weather == null }
                    if (no != null) to(Stage.SLEEPING, now, "Not flying: $no.", Dock.PRESS)
                    else to(Stage.LETTING_GO, now, "Letting go of the Mini.", Dock.LET_GO)
                } else if (now - sinceMs > WAKE_MS) stick("the Mini didn't answer after it was turned on", now)
                else says = "Waiting for the Mini to answer."
            }
            Stage.LETTING_GO -> if (moved && stage == Stage.LETTING_GO) {
                // the last moment to say no: the order to fly may be a minute old by now
                if (lost) to(Stage.HOLDING, now, "You couldn't be heard any more, so it stays.", Dock.HOLD)
                else { takeOff = true; to(Stage.RISING, now, "Taking off.") }
            }
            Stage.RISING -> when {
                t == null -> if (now - sinceMs > 20_000) stick("the Mini stopped answering as it took off", now)
                !t.flying -> if (now - sinceMs > 15_000) to(Stage.HOLDING, now, "It didn't take off.", Dock.HOLD)
                t.heightM < RISE_M -> mini = Command(0.0, 0.0, 0.6, 0.0, -90.0)
                else -> { job = errand(); to(Stage.WORKING, now, "Flying the plan.") }
            }
            Stage.WORKING -> if (t != null) {
                val bk = backing
                when {
                    lost -> to(Stage.RETURNING, now, "You can't be heard: coming back.")
                    t.battery <= BACK_AT -> to(Stage.RETURNING, now, "The battery is at ${t.battery}%: coming back.")
                    w.weather != null && w.weather.gustMs > Gate.MINI_GUST_MS -> to(Stage.RETURNING, now, "It's getting gusty: coming back.")
                    // only on hearing a reason: silence about it doesn't end a flight that was allowed
                    w.fire?.no?.isNotEmpty() == true -> to(Stage.RETURNING, now, "Fire danger has gone up: coming back.")
                    bk != null && w.from != null && hypot(w.from.first - bk.first, w.from.second - bk.second) < BACK_OFF_M -> { mini = Command(-0.8, 0.0, 0.0, 0.0, t.tiltDeg); says = "Backing off, as asked." }
                    stopped -> { backing = null; mini = Command.HOLD.copy(tilt = t.tiltDeg); if (now - sinceMs > 0) says = "Hovering, as asked. Come back is what's left." }
                    else -> { val c = job?.step(now, t); if (c == null) to(Stage.RETURNING, now, "The plan is flown: coming back.") else mini = c }
                }
                if (mini == null && stage == Stage.RETURNING) mini = Command.HOLD
            }
            Stage.RETURNING -> if (t != null) {
                val f = w.from
                if (f == null) { mini = Command.HOLD; if (now - sinceMs > 60_000) says = "It doesn't know where the dock is: hovering." }
                else {
                    val (n, e) = f
                    val far = hypot(n, e)
                    if (far < NEAR_M || (w.mark != null && far < 3)) { landing = TagLanding(); landedMs = -1; hops = 0; to(Stage.LANDING, now, "Looking for the marks.") }
                    mini = back(t, n, e)
                }
            }
            Stage.LANDING -> if (t != null) {
                val l = landing ?: TagLanding().also { landing = it }
                var s = l.step(now, w.mark, t.heightM, t.flying, w.fins, needFins, own(t))
                // no marks in view, and it reckons that it has strayed: nearer first
                if (s.phase == Landing.SEARCH && w.from != null && hypot(w.from.first, w.from.second) > 0.4 && (w.mark == null || now - w.mark.atMs > 1000))
                    s = s.copy(command = back(t, w.from.first, w.from.second))
                if (!w.blocked) blockedMs = -1 else if (blockedMs < 0) blockedMs = now
                if (blockedMs >= 0 && now - blockedMs >= BLOCKED_MS && t.flying && t.heightM > BLOCKED_M) {
                    // it starts over once it's clear. If it never is, DJI's own low-battery landing is what's left, as when it gives up
                    landing = null
                    s = s.copy(command = Command.HOLD.copy(tilt = -90.0), phase = Landing.SEARCH, says = "Something is on the tray: waiting for it to go.")
                }
                says = s.says
                when (s.phase) {
                    Landing.LANDED -> {
                        if (landedMs < 0) landedMs = now
                        when {
                            w.dock?.miniSeated == true -> to(Stage.HOLDING, now, "Landed. Holding it.", Dock.HOLD)
                            now - landedMs < SETTLE_MS -> {}
                            // on the tray, but too far from the middle for the bars: up and again, while the battery lasts
                            hops < HOPS && t.battery > BACK_AT / 2 -> { hops++; landing = null; landedMs = -1; takeOff = true; says = "Down, but not in the middle: once more." }
                            else -> stick("the Mini landed, but not where the bars can hold it", now)
                        }
                    }
                    Landing.GAVE_UP -> { mini = s.command; says = "${s.says} It hovers until its battery is low, then DJI's own landing puts it down where it is." }
                    else -> { mini = s.command; confirm = s.phase == Landing.COMMIT }
                }
            } else if (now - sinceMs > 60_000) stick("the Mini stopped answering while it landed", now)
            Stage.HOLDING -> if (moved && stage == Stage.HOLDING && now - sinceMs > SETTLE_MS) to(Stage.SLEEPING, now, "Turning the Mini off.", Dock.PRESS)
            Stage.SLEEPING -> if (moved && stage == Stage.SLEEPING) {
                if (t == null || !t.linkOk) { asleep = true; job = null; to(Stage.READY, now, "The Mini is held, off and plugged in.") }
                else if (now - sinceMs > WAKE_MS) stick("the Mini wouldn't turn off", now)
            }
            Stage.SHUTTING -> if (moved && stage == Stage.SHUTTING) to(Stage.SHUT, now, "Parked, and shut.")
        }

        // the dock closes itself if the wind gets up with the Mini held and off
        if (stage == Stage.READY && asleep && w.weather != null && Gate.open(w.weather) != null) to(Stage.SHUTTING, now, "Shutting the dock: ${Gate.open(w.weather)}.", Dock.SHUT)

        if (t != null && t.linkOk) { miniPercent = t.battery.toDouble(); fullSince = -1 }
        val d = w.dock
        val inW = if (asleep && d != null && now - d.atMs <= Dock.STALE_MS) d.chargeW else 0.0
        if (lastMs >= 0) miniPercent = miniPercent?.let { (it + inW * Charger.IN * (now - lastMs) / 3_600_000.0 / Charger.MINI_WH * 100).coerceAtMost(96.0.coerceAtLeast(it)) }
        lastMs = now
        // full is when the Mini stops taking any, though it's offered: reckoning alone never says so
        if (!charging || inW > Dock.CHARGING_W || d == null) fullSince = -1 else if (fullSince < 0) fullSince = now
        val home = d != null && abs(d.reachMm) <= Slide.NEAR
        if (fullSince >= 0 && now - fullSince > FULL_MS && home && (miniPercent ?: 0.0) >= FULL_FROM) miniPercent = 100.0
        val ready = asleep && home && d!!.miniSeated && d.barsHold >= 0.98 && stage in setOf(Stage.SHUT, Stage.READY, Stage.OPENING, Stage.SHUTTING)
        val c = w.power?.let { p -> Charger.decide(p, miniPercent?.toInt(), ready, d?.bayTempC, charging) }?.let {
            if (fullSince >= 0 && now - fullSince > FULL_MS && (miniPercent ?: 0.0) < FULL_FROM) it.copy(why = "the plug is in, but the Mini takes no charge") else it }
        charging = c?.mini == true
        val busy = stage !in setOf(Stage.SHUT, Stage.STUCK)
        val dish = w.power == null || Dish.on(w.clockMs, busy, now < awakeUntil, w.power)
        return Doing(stage, says, move, mini, takeOff, confirm, goHome, landCarrier, c, dish, answers, Ask.entries.filter { mayNot(it, w) == null }, stuck)
    }

    /** After someone has looked at what's stuck and put it right by hand. The next stage is what the dock says it is. */
    fun clear(d: DockSaid, nowMs: Long): String? {
        if (stage != Stage.STUCK) return "nothing is stuck"
        if (d.fault != null) return d.fault
        stuck = null; asleep = true
        if (d.doorsOpen <= 0.01) to(Stage.SHUT, nowMs, "Parked, and shut.") else to(Stage.OPENING, nowMs, "Opening the dock.", listOf(Move.Reach(false)) + Dock.OPEN + (if (d.miniSeated) Dock.HOLD + Dock.PLUG else emptyList()))
        return null
    }
}
