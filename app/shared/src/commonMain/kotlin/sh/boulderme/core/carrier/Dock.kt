package sh.boulderme.core.carrier

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlin.math.abs

/*
 * The dock in the larger drone that carries a Mini: what its small controller says and is asked, what must be true
 * before each movement, and the movements that plug the Mini in to charge where it stands. The shapes and heights are the drone-carrier
 * repository's (carrier/story.py there shows the same steps as pictures).
 *
 * mayNot() is asked twice on purpose: here before a movement is sent, and in the dock's own controller, which must
 * refuse the same things with nobody to ask. Neither trusts the other.
 */

/** Heights of the tray above its lowest, mm. */
object Tray {
    const val LOW = 0.0         // the charging slide meets the Mini
    const val DECK = 85.0       // level with the open doors: launching and landing
    const val NEAR = 1.5        // near enough to count as there
}

/** The charging slide behind the Mini: a magnetic USB-C plug, and a finger over the power button. `reach` 0 plugged in, BACK clear of the tray. */
object Slide {
    const val BACK = 96.0
    const val NEAR = 1.0
}

/** What the dock's controller says, a few times a second. Positions are from its switches and encoders, not from what it was asked. */
@Serializable
data class DockSaid(
    val atMs: Long,
    val doorsOpen: Double,              // 0 shut .. 1 flat
    val trayMm: Double,
    val barsHold: Double,               // 0 apart .. 1 holding
    val reachMm: Double = Slide.BACK,
    val chargeW: Double = 0.0,          // what the plug gives the Mini now
    val miniSeated: Boolean = false,    // both of the Mini's rear feet and a front one press their switches
    val propsStill: Boolean = true,     // as the docking cameras see it
    val parked: Boolean = true,         // the carrier: on the ground, disarmed, its rotors stopped
    val carrierTempC: Double? = null,   // the carrier's own battery
    val bayTempC: Double? = null,       // the air round the Mini, which says nothing of its battery while it's off
    val sunW: Double = 0.0,             // what the wings give now
    val fault: String? = null,
)

@Serializable
sealed interface Move {
    @Serializable @SerialName("doors") data class Doors(val open: Boolean) : Move
    @Serializable @SerialName("tray") data class TrayTo(val mm: Double) : Move
    @Serializable @SerialName("bars") data class Bars(val hold: Boolean) : Move
    @Serializable @SerialName("reach") data class Reach(val into: Boolean) : Move
    /** The Mini's own button: a short press, then a long one, which is how DJI's turn on and off. */
    @Serializable @SerialName("power") data object Power : Move
}

object Dock {
    const val STALE_MS = 1500L
    const val CHARGING_W = 1.0          // more than this through the plug, and the Mini is charging

    private fun DockSaid.trayAt(mm: Double) = abs(trayMm - mm) <= Tray.NEAR
    private fun DockSaid.back() = abs(reachMm - Slide.BACK) <= Slide.NEAR
    private fun DockSaid.into() = abs(reachMm) <= Slide.NEAR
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
                !d.trayAt(Tray.LOW) -> "the tray is up"
                d.miniSeated && !d.held() -> "the Mini isn't held"
                else -> null
            }
            is Move.TrayTo -> when {
                m.mm < 0 || m.mm > Tray.DECK -> "there's no such height"
                !d.open() -> "the doors aren't open"
                !d.back() -> "the charging slide is out"
                d.miniSeated && !d.held() -> "the Mini isn't held"
                else -> null
            }
            is Move.Bars -> when {
                !d.open() -> "the doors aren't open"
                m.hold && !d.miniSeated && !d.trayAt(Tray.DECK) -> "the tray isn't up"
                !m.hold && !d.trayAt(Tray.DECK) -> "the tray isn't up"
                !m.hold && !d.back() -> "the charging slide is out"
                else -> null
            }
            is Move.Reach -> when {
                !m.into -> null
                !d.trayAt(Tray.LOW) -> "the tray is up"
                !d.miniSeated -> "the Mini isn't there"
                !d.held() -> "the Mini isn't held"
                else -> null
            }
            is Move.Power -> when {
                !d.trayAt(Tray.LOW) || !d.into() -> "the slide isn't at the Mini"
                !d.held() -> "the Mini isn't held"
                d.chargeW > CHARGING_W -> "it's still charging"
                else -> null
            }
        }
    }

    /** Whether the dock says the movement is finished. Power can't be seen by the dock: the Mini's own link says so. */
    fun done(m: Move, d: DockSaid): Boolean = when (m) {
        is Move.Doors -> if (m.open) d.open() else d.doorsOpen <= 0.01
        is Move.TrayTo -> d.trayAt(m.mm)
        is Move.Bars -> if (m.hold) d.held() else d.barsHold <= 0.02
        is Move.Reach -> if (m.into) d.into() else d.back()
        is Move.Power -> false
    }

    /** How long each may take before it's stuck. */
    fun allowedMs(m: Move): Long = when (m) {
        is Move.Doors, is Move.TrayTo -> 20_000
        is Move.Bars, is Move.Reach -> 10_000
        is Move.Power -> 5_000
    }

    /** Plugged in: how the Mini stands whenever it's held and not about to fly. */
    val PLUG = listOf(Move.TrayTo(Tray.LOW), Move.Reach(true))
    /** From wherever a parked dock is, shut or open. The tray stays down, out of the wind, until the Mini is let go. */
    val OPEN = listOf<Move>(Move.Doors(true))
    val HOLD = listOf<Move>(Move.Bars(true))
    val LET_GO = listOf(Move.Reach(false), Move.TrayTo(Tray.DECK), Move.Bars(false))
    /** Turns the Mini on or off, and leaves it plugged in. */
    val PRESS = PLUG + Move.Power
    val SHUT = listOf(Move.TrayTo(Tray.LOW), Move.Doors(false))
}

/**
 * Makes a list of movements, one at a time: each only if mayNot() allows it, and the next only once the dock says that
 * the last is done. A movement that takes too long, isn't allowed, or meets silence from the dock stops the whole list:
 * nothing is tried again by itself, because a jammed slide pushed twice breaks something.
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
            is Move.Reach -> if (m.into) "Plugging the Mini in" else "Drawing the plug back"
            is Move.Power -> "Pressing the Mini's power button"
        }
    }
}
