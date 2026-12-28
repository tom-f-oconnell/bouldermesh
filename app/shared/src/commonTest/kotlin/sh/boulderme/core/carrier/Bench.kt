package sh.boulderme.core.carrier

import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Telemetry
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sign
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.random.Random

/** A dock to try the software on: it moves at a real one's speeds, and fails the test if it's made to break itself. */
class FakeDock(var mini: Boolean = true) {
    var doors = 0.0; var tray = 0.0; var bars = 1.0; var reach = Gripper.BACK; var side = 0.0
    var jaws = false; var carried: Int? = null; var inMini: Int? = 20
    val slots = arrayOf<Int?>(97, null, 98)
    var props = true; var parked = true; var fault: String? = null; var silent = false
    var jam: Move? = null
    val made = ArrayList<Move>()
    private var goal: Move? = null
    var pressed = 0

    fun ask(m: Move) { made += m; goal = m; if (m is Move.Power) pressed++ }

    private fun toward(v: Double, to: Double, by: Double) = if (abs(to - v) <= by) to else v + sign(to - v) * by

    fun run(s: Double) {
        val m = goal ?: return
        if (m == jam) return
        val slot = (0..2).firstOrNull { abs(side - Gripper.side(it)) < 1.5 }
        when (m) {
            is Move.Doors -> { check(tray < 2 || doors == (if (m.open) 1.0 else 0.0)) { "the doors hit the tray" }; check(m.open || !mini || bars > 0.95) { "the Mini was loose" }; doors = toward(doors, if (m.open) 1.0 else 0.0, s / 4) }
            is Move.TrayTo -> { if (tray == m.mm) return; check(doors > 0.98) { "the tray hit the doors" }; check(reach > 90) { "the tray hit the gripper" }; tray = toward(tray, m.mm, 12 * s) }
            is Move.Bars -> bars = toward(bars, if (m.hold) 1.0 else 0.0, s / 3)
            is Move.Side -> { check(reach > 90) { "the gripper was dragged sideways" }; side = toward(side, Gripper.side(m.slot), 30 * s) }
            is Move.Reach -> {
                check(doors > 0.98 || !m.into) { "the gripper hit the doors" }
                if (m.into) check(slot != null && (abs(tray) < 2 || abs(tray - Tray.SLOTS) < 2)) { "the gripper hit the tray" }
                val was = reach
                reach = toward(reach, if (m.into) 0.0 else Gripper.BACK, 40 * s)
                if (reach == 0.0 && was > 0 && carried != null) {
                    if (abs(tray) < 2) { check(inMini == null) { "two batteries in the Mini" } } else check(slots[slot!!] == null) { "two batteries in a slot" }
                }
            }
            is Move.Jaws -> {
                if (m.shut && !jaws && reach == 0.0) { if (abs(tray) < 2) { carried = inMini; inMini = null } else { carried = slots[slot!!]; slots[slot] = null } }
                if (!m.shut && jaws && carried != null) { check(reach == 0.0) { "the battery fell" }; if (abs(tray) < 2) inMini = carried else slots[slot!!] = carried; carried = null }
                jaws = m.shut
            }
            is Move.Power -> {}
        }
    }

    fun said(now: Long) = if (silent) null else DockSaid(now, doors, tray, bars, reach, side, jaws, carried != null, mini, inMini != null, props,
        slots.map { Slot(it, if (it == null) null else 20.0) }, parked, fault = fault)
}

/** How bad the air and the seeing are. */
data class Air(
    val windMs: Double = 1.0,           // what's left of a steady wind after the Mini's own leaning: m/s
    val gustMs: Double = 0.15, val gustS: Double = 1.5,
    val lagS: Double = 0.35,
    val seeSd: Double = 0.01,           // of the marks: metres, plus a share of the height
    val seeSdShare: Double = 0.012,
    val seeLagMs: Long = 150, val seeMiss: Double = 0.08,
    val biasM: Double = 0.02,           // the camera not quite straight down: metres a metre up
    val finsSd: Double = 0.015, val finsOff: Double = 0.0,
)

/** The Mini over the dock: north and east of the tray's middle, facing `yaw`; the carrier's nose is north. */
class FakeMini(seed: Long, val air: Air = Air(), var n: Double = 0.0, var e: Double = 0.0, var h: Double = 0.0, var yaw: Double = 0.0) {
    private val rnd = Random(seed)
    var vn = 0.0; var ve = 0.0; var vh = 0.0; var flying = h > 0; var on = false; var battery = 95.0
    private var gn = 0.0; private var ge = 0.0
    private val wn: Double; private val we: Double; private val bn = air.biasM * gauss(); private val be = air.biasM * gauss()
    init { val a = rnd.nextDouble() * 2 * PI; wn = air.windMs * 0.2 * cos(a); we = air.windMs * 0.2 * sin(a) }
    private val seen = ArrayDeque<Mark>()
    private fun gauss(): Double = sqrt(-2 * kotlin.math.ln(1 - rnd.nextDouble())) * cos(2 * PI * rnd.nextDouble())

    fun fly(c: Command?, s: Double, now: Long) {
        if (!flying) return
        battery -= s / 60 * 3.2
        val a = yaw * PI / 180
        val cmd = c ?: Command.HOLD
        val still = cmd.forward == 0.0 && cmd.right == 0.0          // with no stick its own hover takes the wind out
        val k = 1 - exp(-s / air.lagS)
        gn += -gn * s / air.gustS + air.gustMs * sqrt(2 * s / air.gustS) * gauss(); ge += -ge * s / air.gustS + air.gustMs * sqrt(2 * s / air.gustS) * gauss()
        val near = 1 + max(0.0, 0.5 - h)        // the air off the tray pushes it about more
        vn += k * (cmd.forward * cos(a) - cmd.right * sin(a) + (if (still) 0.0 else wn) + gn * near - vn)
        ve += k * (cmd.forward * sin(a) + cmd.right * cos(a) + (if (still) 0.0 else we) + ge * near - ve)
        vh += k * (cmd.up - vh)
        n += vn * s; e += ve * s; h += vh * s; yaw += cmd.yawRate * s
        if (h <= 0 && cmd.up < 0) { h = 0.0; vn = 0.0; ve = 0.0; vh = 0.0; flying = false }
        h = max(h, 0.0)
        if (hypot(n, e) < h * 0.55 + 0.12 && h < 8 && rnd.nextDouble() > air.seeMiss) {
            val sd = air.seeSd + air.seeSdShare * h
            val y = yaw * PI / 180; val dn = -n + bn * h + sd * gauss(); val de = -e + be * h + sd * gauss()
            seen += Mark(now, dn * cos(y) + de * sin(y), -dn * sin(y) + de * cos(y), h + sd * gauss(), ((yaw + 180) % 360 + 360) % 360 - 180 + gauss())
        }
    }

    fun mark(now: Long): Mark? { while (seen.size > 1 && seen[1].atMs <= now - air.seeLagMs) seen.removeFirst(); return seen.firstOrNull()?.takeIf { it.atMs <= now - air.seeLagMs } }
    fun fins(now: Long): Mark? = if (h > 2.5 || hypot(n, e) > 1) null else
        fromCarrier(now, e + air.finsSd * gauss() + air.finsOff, n + air.finsSd * gauss(), h, ((yaw + 180) % 360 + 360) % 360 - 180)
    /** DJI gives speeds to a tenth of a metre a second. */
    private fun tenth(v: Double) = kotlin.math.round((v + 0.03 * gauss()) * 10) / 10
    fun says(now: Long): Telemetry? = if (!on) null else Telemetry(now, tenth(vn), tenth(ve), tenth(vh), h, (yaw % 360 + 360) % 360, -90.0, 34.3, -117.9, 5, 14, battery.toInt(), flying, false, true, 60)
}
