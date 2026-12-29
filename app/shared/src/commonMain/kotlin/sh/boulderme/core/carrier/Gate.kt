package sh.boulderme.core.carrier

import kotlinx.serialization.Serializable
import kotlin.math.max
import kotlin.math.min

/*
 * What says no: to leaving, to opening the dock, to flying the Mini, to charging. Each answers null, or the reason in
 * a sentence. The numbers are from drone-carrier's analysis/ (nothing there has been measured on a real aircraft yet).
 */

/** Wind in m/s at the site: now from the Mini's or the carrier's own sensing, ahead from a forecast. */
@Serializable data class Weather(val windMs: Double, val gustMs: Double, val gustAheadMs: Double, val rainAhead: Double = 0.0, val tempC: Double = 15.0)

/** Fire danger at the site and along the way, as drone-carrier's ground/fire.py judges it: every reason not to fly. Never heard, or old, is a no as well: see Gate.fire(). */
@Serializable data class Fire(val no: List<String>)

/** Energy, watt-hours. `homeWh` is what the way home takes in today's wind. */
@Serializable data class Power(val leftWh: Double, val fullWh: Double, val homeWh: Double, val tempC: Double, val sunW: Double = 0.0)

/** The forecast, and what's felt there where that's worse. */
fun Weather.with(windMs: Double?, gustMs: Double?) = copy(windMs = max(this.windMs, windMs ?: 0.0), gustMs = max(this.gustMs, gustMs ?: 0.0))

object Gate {
    const val PARK_GUST_MS = 14.0       // parked side-on it starts to slide at about 18
    const val OPEN_GUST_MS = 8.0        // open doors are sails
    const val MINI_GUST_MS = 6.0        // beside rock: DJI's own limit in the open is 10.7
    const val FLY_GUST_MS = 12.0
    const val WET = 0.2                 // chance of rain
    const val RESERVE = 1.3             // arrive home with a third of the trip's energy still in it

    /** No flying, of the Mini either, on a day when a crash could start a wildfire. */
    fun fire(f: Fire?): String? = when {
        f == null -> "nothing is known of the fire danger"
        f.no.isNotEmpty() -> "fire danger: ${f.no.joinToString("; ")}"
        else -> null
    }

    fun leave(w: Weather, p: Power, tripWh: Double, fire: Fire?): String? = fire(fire) ?: when {
        w.gustAheadMs > PARK_GUST_MS -> "gusts of ${w.gustAheadMs.toInt()} m/s are forecast there: it could be blown over the ground while parked"
        w.gustMs > FLY_GUST_MS -> "it's too gusty to fly now"
        w.rainAhead > WET -> "rain is forecast"
        p.leftWh < tripWh * RESERVE -> "there isn't enough in its battery to get there with some to spare"
        else -> null
    }

    fun home(w: Weather, p: Power, fire: Fire?): String? = fire(fire) ?: when {
        w.gustMs > FLY_GUST_MS -> "it's too gusty to fly now"
        w.rainAhead > WET -> "rain is forecast"
        p.leftWh < p.homeWh * RESERVE -> "it needs ${(p.homeWh * RESERVE - p.leftWh).toInt()} Wh more to get home"
        else -> null
    }

    fun open(w: Weather): String? = when {
        w.gustMs > OPEN_GUST_MS -> "it's too gusty to open the doors"
        w.rainAhead > WET -> "rain is forecast"
        else -> null
    }

    fun mini(w: Weather, battery: Int, fire: Fire?): String? = fire(fire) ?: open(w) ?: when {
        w.gustMs > MINI_GUST_MS -> "it's too gusty for the Mini beside rock"
        battery < 80 -> "the Mini's battery is at $battery%"
        w.tempC < 0 || w.tempC > 40 -> "it's ${w.tempC.toInt()} C, outside what the Mini may fly in"
        else -> null
    }

    /** Whether something should be charging at this temperature: lithium cells are damaged by it when cold. */
    fun mayCharge(tempC: Double?, low: Double, high: Double) = tempC != null && tempC >= low && tempC <= high
}

/** What the dock's controller is to switch on. */
@Serializable data class Charging(val carrier: Boolean, val mini: Boolean, val why: String)

object Charger {
    const val PLUG_W = 33.0     // what a 30 W USB-C charger takes from the carrier
    const val MINI_WH = 28.4    // a Plus battery
    const val IN = 0.85         // of what goes through the plug, the share that ends up in the battery: a guess
    const val FULL = 97

    /**
     * The carrier's own battery charges from the wings whenever it's warm enough. The Mini takes from it only what
     * the way home can spare, or what the sun gives beyond that; and the Mini itself stops at full, and outside 5 to 40 C.
     * `percent` is the Mini's battery as last heard plus what has gone in since; null when it isn't known, which is charged. `ready`: held, off and plugged in.
     */
    fun decide(p: Power, percent: Int?, ready: Boolean, bayTempC: Double?, wasOn: Boolean = false): Charging {
        val carrier = Gate.mayCharge(p.tempC, 0.0, 45.0) && p.leftWh < p.fullWh * 0.98
        val wants = percent == null || percent < FULL
        val warm = Gate.mayCharge(bayTempC, 5.0, 40.0)
        val need = p.homeWh * Gate.RESERVE
        val spare = p.leftWh - need
        val enough = spare > if (wasOn) 30.0 else 80.0      // two levels, so that it doesn't flicker on and off
        val sunny = p.sunW > PLUG_W * 1.3 && p.leftWh > need * 0.5
        return when {
            !ready -> Charging(carrier, false, "the Mini isn't off and plugged in")
            !wants -> Charging(carrier, false, "the Mini is full")
            !warm -> Charging(carrier, false, "it's too cold or too hot to charge the Mini")
            enough -> Charging(carrier, true, "charging the Mini")
            sunny -> Charging(carrier, true, "charging the Mini from the sun")
            else -> Charging(carrier, false, "kept for the way home")
        }
    }

    /** Hours of sun like now's until it can go home; null with no sun to speak of. */
    fun hoursToGo(p: Power): Double? {
        val short = p.homeWh * Gate.RESERVE - p.leftWh
        return if (short <= 0) 0.0 else if (p.sunW < 5) null else short / p.sunW
    }
}

/**
 * When Starlink is on. It takes about 25 W, more than everything else parked, so with nothing going on it's on for a few
 * minutes an hour, at fixed minutes of the clock, so that a person knows when a command gets through.
 */
object Dish {
    const val ON_MIN = 5
    fun on(clockMs: Long, busy: Boolean, watched: Boolean, power: Power): Boolean {
        if (busy || watched) return true                    // anything moving, or a person looking
        val minute = ((clockMs / 60_000) % 60).toInt()
        val sparse = power.leftWh < power.homeWh            // low: every third hour
        val hour = ((clockMs / 3_600_000) % 3).toInt()
        return minute < ON_MIN && (!sparse || hour == 0)
    }
    fun nextOnMs(clockMs: Long): Long = min(3_600_000L, max(0L, 3_600_000L - clockMs % 3_600_000L))
}
