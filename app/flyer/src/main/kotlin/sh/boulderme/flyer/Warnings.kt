package sh.boulderme.flyer

/**
 * One thing the drone says is wrong, as DJI's own app would show it: what, what to do about it where that's known, and
 * the code it came with (DJI's diagnostics code, or the name of the flag in the drone's state that it was read from).
 */
data class Warning(val text: String, val advice: String, val code: String, val serious: Boolean, val sinceMs: Long = 0)

/** What the drone's own state says, in plain values (Drone.kt reads them off DJI's FlightControllerState). */
data class Flags(
    val flying: Boolean = false, val mode: String = "",
    val batteryLow: Boolean = false, val batterySerious: Boolean = false,
    val wantsHome: Boolean = false, val wantsLand: Boolean = false,         // what it means to do about its battery
    val failsafe: Boolean = false, val goingHome: String? = null,           // the stage of its own return to home, if it's on one
    val landingItself: Boolean = false, val confirmLanding: Boolean = false,
    val wind: Int = 0, val atMaxHeight: Boolean = false, val atMaxRadius: Boolean = false,
    val homeSet: Boolean = true, val imuWarming: Boolean = false, val downwardError: Boolean = false,
    val gpsLevel: Int = 5, val atti: Boolean = false,
)

/**
 * What's wrong now, and what was earlier in this session, from the two places the drone tells of it: DJI's diagnostics
 * (its own words and codes) and its state's flags (put into words here). Shown as a strip over the video, and in full
 * on a tap (MainActivity). Nothing here acts on any of it: what the pilot does about wind, or the drone going home by
 * itself, it does from the telemetry (Pilot.kt).
 */
class Warnings {
    private val by = HashMap<String, List<Warning>>()
    private val past = ArrayDeque<Pair<Warning, Long>>()
    @Volatile var now: List<Warning> = emptyList(); private set

    /** All that one source says now. What it no longer says goes to `earlier`; what it still says keeps its time. */
    @Synchronized fun set(source: String, all: List<Warning>, atMs: Long) {
        val was = by[source] ?: emptyList()
        val kept = all.distinctBy { it.text to it.code }.map { w -> was.firstOrNull { it.text == w.text && it.code == w.code } ?: w.copy(sinceMs = atMs) }
        for (w in was) if (kept.none { it.text == w.text && it.code == w.code }) { past.addFirst(w to atMs); if (past.size > KEEP) past.removeLast() }
        by[source] = kept
        now = by.values.flatten().sortedWith(compareByDescending<Warning> { it.serious }.thenBy { it.sinceMs })
    }

    /** What it said earlier and no longer does, the newest first, each with when it ended. */
    @Synchronized fun earlier(): List<Pair<Warning, Long>> = past.toList()

    /** One line for the strip over the video; null with nothing wrong. */
    fun strip(): String? {
        val all = now
        val first = all.firstOrNull() ?: return null
        return first.text + (if (all.size > 1) " (and ${all.size - 1} more)" else "") + ". Tap for more."
    }

    /** All of it, for the tap. */
    fun text(time: (Long) -> String): String = buildString {
        val all = now
        if (all.isEmpty()) append("The drone reports nothing wrong now.\n")
        for (w in all) append(one(w)).append("  Since ${time(w.sinceMs)}.\n\n")
        val before = earlier()
        if (before.isNotEmpty()) {
            append("Earlier, and over now:\n\n")
            for ((w, end) in before) append(one(w)).append("  From ${time(w.sinceMs)} to ${time(end)}.\n\n")
        }
    }

    private fun one(w: Warning) = (if (w.serious) "‼ " else "• ") + w.text + ".\n" + (if (w.advice.isBlank()) "" else "  ${w.advice.trim().trimEnd('.')}.\n") + "  Code: ${w.code}.\n"

    companion object {
        private const val KEEP = 30
        private const val S = "FlightControllerState."

        /** The state's flags as warnings. On the ground only what matters before taking off is said. */
        fun of(f: Flags): List<Warning> {
            val out = ArrayList<Warning>()
            fun add(text: String, advice: String, flag: String, serious: Boolean = false) { out += Warning(text, advice, S + flag, serious) }
            if (f.batterySerious) add("The battery is critically low", "The drone lands by itself where it is. That can't be stopped: the sticks can only steer it and slow it. Steer it clear of the rock", "isLowerThanSeriousBatteryWarningThreshold", true)
            else if (f.batteryLow) add("The battery is low", "Bring it back and land. The drone's own return to home may start by itself", "isLowerThanBatteryWarningThreshold", true)
            if (f.wantsLand && !f.batterySerious) add("The drone means to land now, for its battery", "Steer it clear of the rock as it comes down", "getBatteryThresholdBehavior = LAND_IMMEDIATELY", true)
            if (f.wantsHome) add("The drone means to return to home now, for its battery", "Its own return is a straight line at its return height, after a climb straight up. The controller's return button stops it", "getBatteryThresholdBehavior = GO_HOME", true)
            if (f.goingHome != null) add("The drone is returning to home by itself", "A straight line at its return height, after a climb straight up: not the way it came. The app has let go. The controller's return button stops it", "getGoHomeExecutionState = ${f.goingHome}", true)
            if (f.landingItself) add("The drone is landing by itself", "The app has let go. The sticks steer it", "getFlightMode = ${f.mode}", true)
            if (f.confirmLanding) add("The drone is waiting just over the ground to be told to land", "Pull the left stick down to land there, or fly it elsewhere", "isLandingConfirmationNeeded")
            if (f.failsafe) add("The drone has lost the controller", "It's doing what it's set to do for a lost link", "isFailsafeEnabled", true)
            if (f.wind >= 2) add("The wind is too strong for the drone", "Bring it down and back now. The app's pilot backs away from the rock and hovers", "getFlightWindWarning = LEVEL_2", true)
            else if (f.wind == 1) add("The wind is strong", "Fly with care, and keep further from the rock", "getFlightWindWarning = LEVEL_1")
            if (f.atti) add("The drone isn't holding its place by GPS", "It drifts with the wind and must be flown by hand. Keep it away from the rock", "getFlightMode = ${f.mode}", true)
            else if (f.flying && f.gpsLevel < 3) add("GPS is weak", "The drone holds its place less well. The app's pilot flies on only while the picture places it", "getGPSSignalLevel = ${f.gpsLevel}")
            if (f.flying && !f.homeSet) add("The drone has no home point", "Its own return to home can't work. The app's Return home goes by where it took off, and still works", "isHomeLocationSet = false")
            if (f.atMaxHeight) add("The drone is at its height limit", "It won't climb further", "hasReachedMaxFlightHeight")
            if (f.atMaxRadius) add("The drone is at its distance limit", "It won't fly further out", "hasReachedMaxFlightRadius")
            if (f.imuWarming) add("The drone's motion sensor is warming up", "Wait before taking off", "isIMUPreheating")
            if (f.downwardError) add("The drone's downward sensor has an error", "It can't tell how far the ground is: land with care", "doesUltrasonicHaveError")
            return out
        }
    }
}
