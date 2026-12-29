package sh.boulderme.carrier

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import org.opencv.android.OpenCVLoader
import sh.boulderme.core.carrier.Answer
import sh.boulderme.core.carrier.DockSaid
import sh.boulderme.core.carrier.Doing
import sh.boulderme.core.carrier.Errand
import sh.boulderme.core.carrier.Look
import sh.boulderme.core.carrier.Looked
import sh.boulderme.core.carrier.Mark
import sh.boulderme.core.carrier.Mav
import sh.boulderme.core.carrier.Power
import sh.boulderme.core.carrier.Report
import sh.boulderme.core.carrier.Stage
import sh.boulderme.core.carrier.Visit
import sh.boulderme.core.carrier.Wire
import sh.boulderme.core.carrier.Words
import sh.boulderme.core.carrier.with
import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Telemetry
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.PI
import kotlin.math.cos

/**
 * What runs while the phone rides in the carrier, screen off: ten times a second it gathers what everything last said, asks
 * the Visit (shared, tested in a simulator) what to do, and passes that on. All the deciding is Visit's.
 */
class Aboard : Service() {
    companion object {
        @Volatile var now: Doing? = null
        @Volatile var log: List<String> = emptyList(); private set
        @Volatile var running = false; private set
        const val FULL_WH = 1685.0
        const val HOME_WH = 380.0       // the way back from Horse Flats in still air, by drone-carrier's analysis/solar.py
        fun say(s: String) { synchronized(this) { log = (log + s).takeLast(40) } }
    }

    private lateinit var mini: Mini
    private lateinit var dock: DockLink
    private var home: Home? = null
    private val carrier = Mav.Carrier()
    private val clock: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor()
    private val seeing = Executors.newSingleThreadExecutor()
    private val looking = AtomicBoolean()
    @Volatile private var mark: Mark? = null
    @Volatile private var fins: Mark? = null
    @Volatile private var looked: Pair<Long, Looked>? = null
    private var eyes: Eyes? = null
    @Volatile private var dockSaid: DockSaid? = null
    @Volatile private var felt: Wire.Seen? = null
    private var start: Pair<Double, Double>? = null
    private var visit = Visit({ Hop() })
    private val answers = ArrayList<Answer>()
    private var n = 0L; private var step = 0L
    private var charge = ""
    private var wake: PowerManager.WakeLock? = null

    /** The first errand, for the bench: up a little, 20 seconds still, and back. The photo flights are the flyer's Pilot, which needs its vision moved to this SDK first. */
    private class Hop : Errand {
        private var from = -1L
        override fun step(nowMs: Long, t: Telemetry): Command? {
            if (from < 0) from = nowMs
            return if (nowMs - from > 20_000) null else Command.HOLD.copy(tilt = -90.0)
        }
    }

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(i: Intent?, flags: Int, id: Int): Int {
        if (running) return START_STICKY
        running = true
        getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel("aboard", "Aboard", NotificationManager.IMPORTANCE_LOW))
        val note = Notification.Builder(this, "aboard").setSmallIcon(android.R.drawable.ic_menu_compass).setContentTitle("Running the dock").setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE) else startForeground(1, note)
        wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "carrier:aboard").apply { acquire() }

        mini = Mini(this, ::say); if (BuildConfig.DJI_KEY_SET) mini.begin() else say("Built without DJI's key: the Mini can't be reached (README).")
        dock = DockLink(this, ::dockSays, { carrier.hear(it, System.currentTimeMillis()) }, ::say).also { it.open() }
        val kept = getSharedPreferences("relay", MODE_PRIVATE)
        val relay = kept.getString("url", "") ?: ""
        if (relay.startsWith("https://")) home = Home(relay, kept.getString("key", "") ?: "").also { it.begin() } else say("No relay is set: nobody at home can see this.")
        val key = kept.getString("key", "") ?: ""
        if (key.length >= 16) eyes = Eyes(key) { l -> val now2 = System.currentTimeMillis(); looked = now2 to l; l.mark(now2)?.let { fins = it } }.also { it.begin() }
        else say("No key is set: the docking cameras can't be heard, so it won't land by itself.")
        if (OpenCVLoader.initLocal()) {
            val tags = Tags()
            mini.onFrame = { grey, w, h, at -> if (looking.compareAndSet(false, true)) seeing.execute { try { tags.look(grey, w, h, at)?.let { mark = it } } finally { looking.set(false) } } }
        } else say("OpenCV didn't load: it can't see the marks, so it won't land by itself.")
        clock.scheduleAtFixedRate({ try { tick() } catch (e: Exception) { say("Failed: ${e.message ?: e::class.simpleName}"); if (running) mini.send(null, System.currentTimeMillis()) } }, 500, 100, TimeUnit.MILLISECONDS)
        return START_STICKY
    }

    /** The dock's lines: how it stands, or the wind that its small sensor feels. */
    private fun dockSays(line: String) {
        val now = System.currentTimeMillis()
        val said = Wire.said(line)          // stamped here: its clock isn't ours
        if (said != null) dockSaid = said.copy(atMs = now)
        else Wire.seen(line)?.let { s -> if (s.gustMs != null) felt = s }
    }

    private fun tick() {
        val now = System.currentTimeMillis()
        val t = mini.telemetry(now)
        if (t != null && !t.flying && t.lat != null && t.lng != null && t.gps >= 4) start = t.lat!! to t.lng!!       // it stands on the tray
        val from = start?.let { (a, b) -> t?.lat?.let { la -> t.lng?.let { lo -> (la - a) * 111_320.0 to (lo - b) * 111_320.0 * cos(a * PI / 180) } } }
        val c = carrier.said?.takeIf { now - carrier.heardMs < 5_000 }
        val power = if (carrier.percent < 0) null else Power(FULL_WH * carrier.percent / 100, FULL_WH, HOME_WH, dockSaid?.carrierTempC ?: -99.0, dockSaid?.sunW ?: 0.0)      // not known: too cold to charge
        val weather = home?.weather()?.with(felt?.windMs, felt?.gustMs)
        val d = visit.step(Words(now, now, dockSaid, power, weather, t, mark, fins, looked?.let { (at, l) -> l.deck == "other" && now - at < 1_000 } ?: false, from, c, home?.taken() ?: emptyList(), home?.heard() ?: false, home?.fire()))
        Aboard.now = d
        eyes?.look = Look.at(d.stage, from?.let { kotlin.math.hypot(it.first, it.second) })

        mini.send(d.mini, now)
        if (d.takeOff) mini.takeOff()
        if (d.confirmLanding) mini.confirmLanding()
        d.move?.let { say(sh.boulderme.core.carrier.Sequence.say(it)); dock.send(Wire.tell(it)) }
        d.charge?.let { c2 -> val s = Wire.tell(c2, d.dish); if (s != charge || step % 100 == 0L) { charge = s; dock.send(s) } }
        if (d.goHome) { dock.send(Mav.mode(Mav.AUTO)); dock.send(Mav.arm()); dock.send(Mav.begin()) }
        if (d.landCarrier) dock.send(Mav.mode(Mav.RTL))      // to the nearest rally point, and down: Q_RTL_MODE
        if (step % 10 == 0L) dock.send(Mav.heartbeat())

        answers += d.answers
        // often while something moves, and seldom while nothing does: a report is a few hundred bytes
        if (step++ % (if (d.stage in setOf(Stage.SHUT, Stage.STUCK)) 50L else 10L) == 0L || d.answers.isNotEmpty()) {
            home?.tell(Report(n = ++n, atMs = now, stage = d.stage, says = d.says, stuck = d.stuck, may = d.may, power = power, charging = d.charge, miniPercent = visit.miniPercent?.toInt(), weather = weather, dock = dockSaid,
                mini = t?.let { m -> Report.Mini(m.battery, m.heightM, from?.let { kotlin.math.hypot(it.first, it.second) } ?: 0.0, m.flying, m.linkOk) }, carrier = c, answers = answers.takeLast(8)))
            while (answers.size > 8) answers.removeAt(0)
        }
    }

    override fun onDestroy() {
        running = false
        clock.shutdownNow(); seeing.shutdown()
        mini.send(null, System.currentTimeMillis()); dock.close(); eyes?.end(); home?.end(); wake?.release()
        super.onDestroy()
    }
}
