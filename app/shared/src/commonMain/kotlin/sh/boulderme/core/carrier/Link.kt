package sh.boulderme.core.carrier

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/*
 * What goes between the carrier and the person at home, over Starlink.
 *
 * Starlink gives no address that can be dialled, so the phone on board does all the dialling: it posts a Report to a relay
 * (drone-carrier's ground/relay.py) and is answered with any Orders waiting, and keeps one request open for the next, so
 * that Stop isn't kept waiting for a report. Both are one line of JSON.
 *
 * An order says what to do, never how to move: sticks over a link that can stall for seconds are how drones hit rock.
 * Each has a number and a time it's no good after, so one that was stuck somewhere isn't carried out late, or twice.
 */

enum class Ask {
    STOP,           // the Mini hovers where it is
    BACK_OFF,       // and moves straight back from the rock
    COME_BACK,      // the Mini returns and lands on the tray
    OPEN, SHUT,     // the dock, with the Mini in it
    FLY,            // the Mini flies the plan that's loaded
    SWAP,           // the Mini's battery
    STAY_AWAKE,     // Starlink stays on for the next quarter of an hour
    HOME,           // the carrier flies the way home that's already in its autopilot
    CARRIER_LAND,   // the carrier, in flight: the nearest of its planned places to land
}

@Serializable data class Order(val n: Long, val ask: Ask, val madeMs: Long, val goodForMs: Long = 20_000, val by: String = "")

/** Answered for every order, so that the person sees what became of it. */
@Serializable data class Answer(val n: Long, val done: Boolean, val says: String)

@Serializable
data class Report(
    val v: Int = 1,
    val n: Long,
    val atMs: Long,
    val stage: Stage,
    val says: String,
    val stuck: String? = null,
    val may: List<Ask> = emptyList(),           // what would be done if asked now: the buttons to show
    val power: Power? = null,
    val charging: Charging? = null,
    val weather: Weather? = null,
    val dock: DockSaid? = null,
    val mini: Mini? = null,
    val carrier: Carrier? = null,
    val answers: List<Answer> = emptyList(),
    val nextOnMs: Long? = null,                 // when Starlink's next on, before it's switched off
) {
    @Serializable data class Mini(val battery: Int, val heightM: Double, val awayM: Double, val flying: Boolean, val linked: Boolean, val shots: Int = 0)
    @Serializable data class Carrier(val lat: Double, val lng: Double, val heightM: Double, val speedMs: Double, val armed: Boolean, val mode: String = "", val traffic: Int = 0)
}

object Wire {
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = false; explicitNulls = false }
    fun write(r: Report): String = json.encodeToString(Report.serializer(), r)
    fun report(s: String): Report = json.decodeFromString(Report.serializer(), s)
    fun write(o: Order): String = json.encodeToString(Order.serializer(), o)
    fun order(s: String): Order? = try { json.decodeFromString(Order.serializer(), s) } catch (e: IllegalArgumentException) { null }
    fun said(s: String): DockSaid? = try { json.decodeFromString(DockSaid.serializer(), s) } catch (e: IllegalArgumentException) { null }
    @Serializable private data class Told(@SerialName("do") val move: Move? = null, val charge: Charging? = null, val dish: Boolean? = null)
    /** The dock's other lines: the Mini as the cameras on the fins see it, and the wind there. */
    @Serializable data class Seen(val fins: Mark? = null, val gustMs: Double? = null, val windMs: Double? = null)
    fun seen(s: String): Seen? = try { json.decodeFromString(Seen.serializer(), s) } catch (e: IllegalArgumentException) { null }
    fun weather(s: String): Weather? = try { json.decodeFromString(Weather.serializer(), s) } catch (e: IllegalArgumentException) { null }
    /** One line for the dock's controller: a movement, or what to have switched on. */
    fun tell(m: Move) = json.encodeToString(Told.serializer(), Told(move = m))
    fun tell(c: Charging, dish: Boolean) = json.encodeToString(Told.serializer(), Told(charge = c, dish = dish))
}

/** Which orders still count: in number order, once each, not too old. The clocks at both ends are set by the internet; `slackMs` is how far apart they may be. */
class Orders(private val slackMs: Long = 2_000) {
    private var last = 0L
    fun take(o: Order, nowMs: Long): Answer? = when {
        o.n <= last -> Answer(o.n, false, "had already")
        nowMs - o.madeMs > o.goodForMs + slackMs -> { last = o.n; Answer(o.n, false, "came too late to do") }
        o.madeMs - nowMs > 60_000 -> { last = o.n; Answer(o.n, false, "is from the future: a clock is wrong") }
        else -> { last = o.n; null }
    }
}

/** Whether the person can be heard. They count as there while an answer from the relay is newer than this. */
class Heartbeat(private val lostMs: Long = 15_000) {
    private var heard = -1L
    private var since = -1L
    fun heard(nowMs: Long) { heard = nowMs }
    fun lost(nowMs: Long): Boolean { if (since < 0) since = nowMs; return nowMs - (if (heard < 0) since else heard) > lostMs }
}
