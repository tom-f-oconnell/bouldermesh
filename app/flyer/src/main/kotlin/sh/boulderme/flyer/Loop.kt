package sh.boulderme.flyer

import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Place
import sh.boulderme.core.fly.Press
import sh.boulderme.core.fly.Seen
import sh.boulderme.core.fly.Telemetry

/** The drone as the loop needs it (Drone.kt is DJI's; tests have their own). */
interface Craft {
    fun telemetry(nowMs: Long): Telemetry?
    /** Null, or why nothing may be commanded now: the simulator isn't running and flying for real wasn't confirmed. */
    fun mayNot(): String?
    /** Takes the sticks (true) or gives them back to the controller (false), where the drone hovers. */
    fun sticks(on: Boolean, done: (String?) -> Unit = {})
    fun send(c: Command, speed: Double)
    fun tilt(deg: Double)
    fun shoot(done: (String?) -> Unit)
    /** Lands where it is, by the drone's own landing. Asked only over where it took off (Pilot.kt). */
    fun land(done: (String?) -> Unit) { done("this drone can't be told to land") }
}

/** What the pilot wants this instant. `control` false: the app must not be commanding at all (the person is flying). */
data class Step(val command: Command, val control: Boolean, val shoot: Boolean = false, val says: String = "", val done: Boolean = false, val land: Boolean = false)

/** The deciding: sh.boulderme.core.fly's Pilot, through Wiring.kt. */
interface Brain {
    fun step(nowMs: Long, t: Telemetry, seen: List<Seen>): Step
    /** A button; true if it was taken. */
    fun press(p: Press): Boolean = false
    /** Where it thinks the drone is, for vision to start from. */
    fun about(): Place? = null
}

/**
 * Runs a Brain against a Craft: tick() once every Sticks.PERIOD_MS, from before the flight (the brain's checks need
 * the drone's words) to its end. The sticks are taken only while the brain says it has control, and whatever it says
 * they're given back the same tick when the person touches one, or when the craft may not be commanded (no simulator,
 * not confirmed as real). When the brain says to land (over where it took off), the sticks are given back first and the
 * drone's own landing is asked for, once; a stick touched that tick, and it isn't. Telemetry older than a second is told to the brain as a lost link. A brain that fails, or
 * stop(), ends it for good: the drone hovers, the controller's sticks work, and nothing more is sent.
 */
class Loop(private val craft: Craft, private val brain: Brain, private val speed: Double, private val say: (String) -> Unit) {
    @Volatile var running = false; private set
    @Volatile var holding = false; private set      // the app has the sticks
    @Volatile var last: Step = Step(Command.HOLD, false); private set
    private val seen = ArrayList<Seen>()
    private var tilt = Double.NaN
    @Volatile private var shooting = false
    @Volatile var shots = 0; private set
    private var ended = false

    /** From the vision thread. */
    fun saw(some: List<Seen>) { synchronized(seen) { seen.addAll(some) } }

    fun start() { if (!ended) running = true }

    fun press(p: Press): Boolean = synchronized(this) { running && brain.press(p) }

    /** Hover, and the controller's sticks are the person's again. Nothing is sent after it. */
    fun stop(why: String) = synchronized(this) {
        if (ended) return@synchronized
        ended = true; running = false
        release()
        say(why)
    }

    private fun release(then: () -> Unit = {}) {
        if (!holding) return then()
        holding = false
        craft.send(Command.HOLD, speed)
        craft.sticks(false) { then() }
    }

    fun tick(nowMs: Long): Unit = synchronized(this) {
        if (!running) return
        val heard = craft.telemetry(nowMs) ?: return release()
        val t = if (nowMs - heard.atMs > STALE_MS) heard.copy(linkOk = false) else heard
        val got = synchronized(seen) { ArrayList(seen).also { seen.clear() } }
        val step = try { brain.step(nowMs, t, got) } catch (e: Exception) { return stop("Stopped: the pilot failed (${e.message ?: e::class.simpleName}).") }
        last = step
        if (step.done) return stop(step.says.ifEmpty { "Done." })
        val mayNot = if (step.control) craft.mayNot() else null
        if (!step.control || t.stickTouched || mayNot != null) {
            if (mayNot != null) last = step.copy(says = "Not commanding: $mayNot.")
            if (step.land && !t.stickTouched) return release {
                craft.land { failed -> say(if (failed == null) "Landing where it took off." else "The drone wouldn't land by itself ($failed): land it with the controller.") }
            }
            return release()
        }
        if (!holding) {
            holding = true
            craft.sticks(true) { failed -> if (failed != null) { holding = false; say("The drone wouldn't hand over control: $failed") } }
        }
        craft.send(step.command, speed)
        if (tilt.isNaN() || kotlin.math.abs(step.command.tilt - tilt) >= 0.5) { tilt = step.command.tilt; craft.tilt(tilt) }
        if (step.shoot && !shooting) {
            shooting = true
            craft.shoot { failed -> shooting = false; if (failed == null) shots++ else say("A photo wasn't taken: $failed") }
        }
    }

    companion object { const val STALE_MS = 1000L }
}
