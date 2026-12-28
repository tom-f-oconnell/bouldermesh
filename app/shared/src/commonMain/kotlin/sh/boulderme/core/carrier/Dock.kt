package sh.boulderme.core.carrier

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlin.math.abs

/*
 * The dock in the larger drone that carries a Mini: what its small controller says and is asked, what must be true
 * before each movement, and the movements that swap the Mini's battery. The shapes and heights are the drone-carrier
 * repository's (carrier/story.py there shows the same steps as pictures).
 *
 * mayNot() is asked twice on purpose: here before a movement is sent, and in the dock's own controller, which must
 * refuse the same things with nobody to ask. Neither trusts the other.
 */

/** Heights of the tray above its lowest, mm. */
object Tray {
    const val SWAP = 0.0        // the gripper meets the battery in the Mini
    const val SLOTS = 54.0      // the gripper meets the magazine's slots
    const val DECK = 85.0       // level with the open doors: launching and landing
    const val NEAR = 1.5        // near enough to count as there
}

/** The gripper: `reach` 0 with its jaws round a battery, BACK clear of everything; `side` 0 behind the Mini and the middle slot. */
object Gripper {
    const val BACK = 96.0
    const val SLOT = 52.0       // between the middles of the magazine's slots
    const val NEAR = 1.0
    fun side(slot: Int) = (slot - 1) * SLOT
}

/** One place of the magazine: null percent when empty. */
@Serializable data class Slot(val percent: Int? = null, val tempC: Double? = null)

/** What the dock's controller says, a few times a second. Positions are from its switches and encoders, not from what it was asked. */
@Serializable
data class DockSaid(
    val atMs: Long,
    val doorsOpen: Double,              // 0 shut .. 1 flat
    val trayMm: Double,
    val barsHold: Double,               // 0 apart .. 1 holding
    val reachMm: Double = Gripper.BACK,
    val sideMm: Double = 0.0,
    val jawsShut: Boolean = false,
    val gripped: Boolean = false,       // a battery is between the jaws
    val miniSeated: Boolean = false,    // both of the Mini's rear feet and a front one press their switches
    val miniBattery: Boolean = false,   // a battery is home in the Mini
    val propsStill: Boolean = true,     // as the docking cameras see it
    val slots: List<Slot> = List(3) { Slot() },
    val parked: Boolean = true,         // the carrier: on the ground, disarmed, its rotors stopped
    val carrierTempC: Double? = null,   // the carrier's own battery
    val sunW: Double = 0.0,             // what the wings give now
    val fault: String? = null,
)

@Serializable
sealed interface Move {
    @Serializable @SerialName("doors") data class Doors(val open: Boolean) : Move
    @Serializable @SerialName("tray") data class TrayTo(val mm: Double) : Move
    @Serializable @SerialName("bars") data class Bars(val hold: Boolean) : Move
    @Serializable @SerialName("reach") data class Reach(val into: Boolean) : Move
    @Serializable @SerialName("side") data class Side(val slot: Int) : Move
    @Serializable @SerialName("jaws") data class Jaws(val shut: Boolean) : Move
    /** The battery's own button: a short press, then a long one, which is how DJI's turn on and off. */
    @Serializable @SerialName("power") data object Power : Move
}

object Dock {
    const val STALE_MS = 1500L

    private fun DockSaid.trayAt(mm: Double) = abs(trayMm - mm) <= Tray.NEAR
    private fun DockSaid.back() = abs(reachMm - Gripper.BACK) <= Gripper.NEAR
    private fun DockSaid.sideAt(slot: Int) = abs(sideMm - Gripper.side(slot)) <= Gripper.NEAR
    private fun DockSaid.open() = doorsOpen >= 0.99
    private fun DockSaid.held() = barsHold >= 0.98

    /** Null, or why the movement mustn't be made now. */
    fun mayNot(m: Move, d: DockSaid): String? {
        d.fault?.let { return "the dock reports: $it" }
        if (!d.parked) return "the carrier isn't parked with its rotors stopped"
        if (d.miniSeated && !d.propsStill) return "the Mini's propellers are turning"
        return when (m) {
            is Move.Doors -> when {
                m.open -> null
                !d.trayAt(Tray.SWAP) -> "the tray is up"
                !d.back() -> "the gripper is out"
                d.gripped -> "the gripper is holding a battery"
                d.miniSeated && !d.held() -> "the Mini isn't held"
                else -> null
            }
            is Move.TrayTo -> when {
                m.mm < 0 || m.mm > Tray.DECK -> "there's no such height"
                !d.open() -> "the doors aren't open"
                !d.back() -> "the gripper is out"
                d.miniSeated && !d.held() -> "the Mini isn't held"
                else -> null
            }
            is Move.Bars -> when {
                !d.open() -> "the doors aren't open"
                m.hold && !d.miniSeated && !d.trayAt(Tray.DECK) -> "the tray isn't up"
                !m.hold && !d.trayAt(Tray.DECK) -> "the tray isn't up"
                !m.hold && !d.back() -> "the gripper is out"
                !m.hold && d.miniSeated && !d.miniBattery -> "the Mini has no battery in"
                else -> null
            }
            is Move.Side -> when {
                m.slot !in 0..2 -> "there's no such slot"
                !d.back() -> "the gripper is out"
                else -> null
            }
            is Move.Reach -> when {
                !m.into -> null
                !d.open() -> "the doors aren't open"
                d.trayAt(Tray.SWAP) -> when {
                    !d.sideAt(1) -> "the gripper isn't behind the Mini"
                    !d.held() -> "the Mini isn't held"
                    d.gripped && d.miniBattery -> "the Mini has a battery in already"
                    else -> null
                }
                d.trayAt(Tray.SLOTS) -> {
                    val slot = (0..2).firstOrNull { d.sideAt(it) }
                    if (slot == null) "the gripper isn't at a slot"
                    else if (d.gripped && d.slots[slot].percent != null) "that slot has a battery in"
                    else null
                }
                else -> "the tray is at neither of the gripper's heights"
            }
            // opened only where the battery stays put
            is Move.Jaws -> if (!m.shut && d.gripped && abs(d.reachMm) > Gripper.NEAR) "the battery would drop" else null
            is Move.Power -> when {
                !d.miniBattery -> "the Mini has no battery in"
                !d.trayAt(Tray.SWAP) || !d.sideAt(1) || abs(d.reachMm) > Gripper.NEAR -> "the gripper isn't at the Mini's battery"
                !d.held() -> "the Mini isn't held"
                else -> null
            }
        }
    }

    /** Whether the dock says the movement is finished. Power can't be seen by the dock: the Mini's own link says so. */
    fun done(m: Move, d: DockSaid): Boolean = when (m) {
        is Move.Doors -> if (m.open) d.open() else d.doorsOpen <= 0.01
        is Move.TrayTo -> d.trayAt(m.mm)
        is Move.Bars -> if (m.hold) d.held() else d.barsHold <= 0.02
        is Move.Side -> d.sideAt(m.slot)
        is Move.Reach -> if (m.into) abs(d.reachMm) <= Gripper.NEAR else d.back()
        is Move.Jaws -> d.jawsShut == m.shut
        is Move.Power -> false
    }

    /** How long each may take before it's stuck. */
    fun allowedMs(m: Move): Long = when (m) {
        is Move.Doors, is Move.TrayTo -> 20_000
        is Move.Bars, is Move.Side, is Move.Reach -> 10_000
        is Move.Jaws -> 3_000
        is Move.Power -> 5_000
    }

    /** The empty place and the fullest battery of the magazine, or why a swap can't be made. */
    fun swap(d: DockSaid, least: Int = 90): Pair<String?, List<Move>> {
        val empty = d.slots.indexOfFirst { it.percent == null }
        val fresh = d.slots.indices.filter { (d.slots[it].percent ?: -1) >= least }.maxByOrNull { d.slots[it].percent!! }
        if (!d.miniBattery) return "the Mini has no battery in" to emptyList()
        if (empty < 0) return "the magazine has no empty place" to emptyList()
        if (fresh == null) return "no battery in the magazine is charged to $least%" to emptyList()
        return null to listOf(
            Move.TrayTo(Tray.SWAP), Move.Side(1), Move.Jaws(false), Move.Reach(true), Move.Jaws(true), Move.Reach(false),
            Move.TrayTo(Tray.SLOTS), Move.Side(empty), Move.Reach(true), Move.Jaws(false), Move.Reach(false),
            Move.Side(fresh), Move.Reach(true), Move.Jaws(true), Move.Reach(false),
            Move.Side(1), Move.TrayTo(Tray.SWAP), Move.Reach(true), Move.Jaws(false),
        )
    }

    /** From wherever a parked, shut dock is: open, and the tray up with the Mini still held. */
    val OPEN = listOf(Move.Doors(true), Move.TrayTo(Tray.DECK))
    val HOLD = listOf(Move.Bars(true))
    val LET_GO = listOf(Move.TrayTo(Tray.DECK), Move.Bars(false))
    /** Turns the Mini on or off: `off` it's still in the same press. */
    val PRESS = listOf(Move.TrayTo(Tray.SWAP), Move.Side(1), Move.Jaws(false), Move.Reach(true), Move.Power, Move.Reach(false))
    val SHUT = listOf(Move.Reach(false), Move.TrayTo(Tray.SWAP), Move.Doors(false))
}

/**
 * Makes a list of movements, one at a time: each only if mayNot() allows it, and the next only once the dock says that
 * the last is done. A movement that takes too long, isn't allowed, or meets silence from the dock stops the whole list:
 * nothing is tried again by itself, because a jammed gripper pushed twice breaks something.
 */
class Sequence(private val moves: List<Move>) {
    private var at = 0
    private var sinceMs = -1L
    var stuck: String? = null; private set
    val finished: Boolean get() = stuck == null && at >= moves.size
    val now: Move? get() = moves.getOrNull(at)

    /** The movement to ask for now, once each; null while waiting, finished or stuck. */
    fun step(nowMs: Long, d: DockSaid?): Move? {
        if (stuck != null || at >= moves.size) return null
        if (d == null || nowMs - d.atMs > Dock.STALE_MS) {
            if (sinceMs < 0) sinceMs = nowMs
            if (nowMs - sinceMs > 5_000) stuck = "the dock doesn't answer"
            return null
        }
        val m = moves[at]
        if (asked) {
            if (d.fault != null) { stuck = "${say(m)}: ${d.fault}"; return null }
            val over = if (m is Move.Power) nowMs - sinceMs >= POWER_MS else Dock.done(m, d) && d.atMs > sinceMs
            if (over) { at++; asked = false; sinceMs = -1; return step(nowMs, d) }
            if (nowMs - sinceMs > Dock.allowedMs(m)) stuck = "${say(m)} took too long"
            return null
        }
        if (m !is Move.Power && Dock.done(m, d)) { at++; sinceMs = -1; return step(nowMs, d) }
        Dock.mayNot(m, d)?.let { stuck = "${say(m)}: $it"; return null }
        asked = true; sinceMs = nowMs
        return m
    }
    private var asked = false

    companion object {
        const val POWER_MS = 4_000L         // the short press and the long one
        fun say(m: Move): String = when (m) {
            is Move.Doors -> if (m.open) "Opening the doors" else "Shutting the doors"
            is Move.TrayTo -> "Moving the tray to ${m.mm.toInt()} mm"
            is Move.Bars -> if (m.hold) "Holding the Mini" else "Letting go of the Mini"
            is Move.Reach -> if (m.into) "Reaching in" else "Drawing back"
            is Move.Side -> "Moving to slot ${m.slot + 1}"
            is Move.Jaws -> if (m.shut) "Gripping" else "Letting go of the battery"
            is Move.Power -> "Pressing the Mini's power button"
        }
    }
}
