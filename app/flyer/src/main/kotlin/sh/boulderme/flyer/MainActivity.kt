package sh.boulderme.flyer

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.SurfaceTexture
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.content.res.ColorStateList
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.TextureView
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Nearer
import sh.boulderme.core.fly.PhotoEyes
import sh.boulderme.core.fly.Place
import sh.boulderme.core.fly.Press
import sh.boulderme.core.fly.ScoutFailed
import sh.boulderme.core.fly.Seen
import sh.boulderme.core.fly.SimPlace
import sh.boulderme.core.fly.Telemetry
import sh.boulderme.core.fly.Trail
import sh.boulderme.core.fly.FlightPlan
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Flying, in plain views, on its side as DJI's own app is (either way up): choose a flight approved in the planner
 * (PlannerActivity), connect, and fly it with the video in front of you, a line saying what the pilot is doing, and Stop
 * always the largest thing on the screen, under the right thumb. Stop gives the
 * controller's sticks back at once (the drone hovers); so does moving a stick.
 */
class MainActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())
    private val looking = Executors.newSingleThreadExecutor()    // vision
    private val busyLooking = AtomicBoolean(false)
    private lateinit var kept: Flights
    private var drone: Drone? = null
    private var plan: FlightPlan? = null                        // as it's flown: with the distances set on this phone
    private var planned: FlightPlan? = null                     // as it was approved
    @Volatile private var eyes: PhotoEyes? = null
    @Volatile private var desk: SimPlace? = null        // in its place while DJI's simulator runs
    @Volatile private var loop: Loop? = null
    private var ticker: Thread? = null

    private lateinit var video: TextureView
    private lateinit var status: TextView
    private lateinit var said: TextView
    private lateinit var warn: TextView          // what the drone says is wrong, over the video
    private lateinit var practice: PracticeView
    private lateinit var practiceButton: Button
    private lateinit var scoutButton: Button
    private lateinit var scouting: Scouting
    @Volatile private var recording: Scouting.Recording? = null
    private var pictured = 0L                   // when the last picture of it was taken
    private val picturing = AtomicBoolean(false)
    private var toMake: String? = null          // a recording whose shape is to be made once the drone's down
    @Volatile private var making: String? = null          // what's said of the one being made
    private var practising = false              // the simulator was on when last looked at

    private fun say(text: String) { ui.post { said.text = text } }
    private fun dp(n: Int) = (n * resources.displayMetrics.density).toInt()
    private fun button(text: String, colour: Int = Color.argb(200, 62, 66, 72), most: Int = 15, tap: () -> Unit) = Button(this).apply {
        this.text = text; isAllCaps = false; setTextColor(Color.WHITE)
        minHeight = 0; minimumHeight = 0; minWidth = 0; minimumWidth = 0; stateListAnimator = null
        setPadding(dp(6), 0, dp(6), 0); maxLines = 2
        setAutoSizeTextTypeUniformWithConfiguration(10, most, 1, TypedValue.COMPLEX_UNIT_SP)
        background = RippleDrawable(ColorStateList.valueOf(Color.argb(90, 255, 255, 255)), GradientDrawable().apply { setColor(colour); cornerRadius = dp(8).toFloat() }, null)
        setOnClickListener { tap() }
    }
    /** Buttons one under another, sharing the height out by weight, so that all of them fit on any phone. */
    private fun column(vararg views: Pair<View, Float>) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        views.forEach { (v, weight) -> addView(v, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, weight).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) }) }
    }
    private fun row(vararg views: View) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        views.forEachIndexed { n, v -> addView(v, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f).apply { if (n > 0) marginStart = dp(6) }) }
    }

    /** The whole screen, as DJI's app has it: the phone's own bars come back with a swipe from the edge. */
    private fun fill() {
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
            View.SYSTEM_UI_FLAG_LAYOUT_STABLE or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
    }
    override fun onWindowFocusChanged(has: Boolean) { super.onWindowFocusChanged(has); if (has) fill() }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        kept = Flights(this)
        scouting = Scouting(this)
        LastSeen.open(this)
        video = TextureView(this)
        practice = PracticeView(this).apply { visibility = View.GONE }
        fun over(size: Float) = TextView(this).apply { textSize = size; setTextColor(Color.WHITE); setBackgroundColor(Color.argb(140, 0, 0, 0)); setPadding(dp(8), dp(3), dp(8), dp(3)) }
        status = over(12f)
        said = over(15f).apply { gravity = Gravity.CENTER_HORIZONTAL }
        warn = over(14f).apply { gravity = Gravity.CENTER_HORIZONTAL; visibility = View.GONE; setOnClickListener { droneSays() } }
        practiceButton = button("Practice") { practise() }
        scoutButton = button("Scout a wall") { scout() }
        val picture = object : FrameLayout(this) {      // always 16:9, as the drone's video is: vision reads the view back whole
            override fun onMeasure(w: Int, h: Int) {
                val most = MeasureSpec.getSize(w); val high = MeasureSpec.getSize(h)
                val wide = minOf(most, high * 16 / 9)
                super.onMeasure(MeasureSpec.makeMeasureSpec(wide, MeasureSpec.EXACTLY), MeasureSpec.makeMeasureSpec(wide * 9 / 16, MeasureSpec.EXACTLY))
            }
        }.apply { addView(video) }
        val match = FrameLayout.LayoutParams.MATCH_PARENT; val wrap = FrameLayout.LayoutParams.WRAP_CONTENT
        val stage = FrameLayout(this).apply {
            addView(picture, FrameLayout.LayoutParams(match, match, Gravity.CENTER))
            addView(practice, match, match)
            addView(column(button("Flights") { pick() } to 1f, scoutButton to 1f, practiceButton to 1f, button("Distance from rock") { askDistance() } to 1f,
                button("Find the drone") { find() } to 1f, button("Drone's warnings") { droneSays() } to 1f, button("Fly for real…") { askReal() } to 1f),
                FrameLayout.LayoutParams(dp(130), match).apply { topMargin = dp(56); bottomMargin = dp(4) })
            addView(status, FrameLayout.LayoutParams(match, wrap, Gravity.TOP))
            addView(LinearLayout(this@MainActivity).apply { orientation = LinearLayout.VERTICAL; addView(warn, match, wrap); addView(said, match, wrap) },
                FrameLayout.LayoutParams(match, wrap, Gravity.BOTTOM).apply { marginStart = dp(134) })
        }
        // Stop: always there, always the biggest
        val right = column(button("STOP", Color.rgb(200, 0, 0), 30) { stopPressed() } to 3f,
            button("Start / Go / Resume", Color.rgb(0, 110, 60)) { go() } to 1.3f,
            row(button("Pause") { press(Press.PAUSE, "Nothing to pause.") },
                button("Follow climber") { press(Press.FOLLOW, "This plan has no climber to follow, or it isn't the moment.") }) to 1f,
            row(button("Return home", Color.rgb(20, 80, 150)) { home() },
                button("Land") { press(Press.LAND, "Land is for when it has come home and hovers over where it took off. Anywhere else, land it with the controller.") }) to 1.2f,
            button("Photo") { drone?.shoot { say(it?.let { e -> "No photo: $e" } ?: "Photo taken.") } ?: say("No drone.") } to 1f,
            row(button("Camera level") { drone?.tilt(0.0) ?: say("No drone.") }, button("Camera down 30°") { drone?.tilt(-30.0) ?: say("No drone.") }) to 1f)
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; setBackgroundColor(Color.BLACK)
            addView(stage, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f))
            addView(right, LinearLayout.LayoutParams(dp(190), LinearLayout.LayoutParams.MATCH_PARENT))
        })
        fill()

        video.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(s: SurfaceTexture, w: Int, h: Int) { drone?.showVideo(s, w, h) }
            override fun onSurfaceTextureSizeChanged(s: SurfaceTexture, w: Int, h: Int) {}
            override fun onSurfaceTextureDestroyed(s: SurfaceTexture): Boolean { drone?.hideVideo(); return true }
            override fun onSurfaceTextureUpdated(s: SurfaceTexture) {}
        }
        if (!BuildConfig.DJI_KEY_SET) {
            say("This build has no DJI app key, so it can't talk to a drone. Register an app for the package sh.boulderme.flyer at " +
                "developer.dji.com, put its key in app/local.properties as dji.key=… (or BM_DJI_KEY in the environment), and build again. " +
                "Planning flights works without it.")
        } else if (Crash.off) {
            say("DJI's part is off, as the app crashed. Planning flights works without it.")
            crashed()
        } else {
            val need = arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.READ_PHONE_STATE)
                .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
            if (need.isEmpty()) connect() else requestPermissions(need.toTypedArray(), 1)
        }
        ui.post(object : Runnable { override fun run() { refresh(); ui.postDelayed(this, 200) } })
    }

    override fun onRequestPermissionsResult(code: Int, asked: Array<out String>, got: IntArray) { connect() }   // DJI says itself what it lacks

    private fun connect() {
        if (drone != null) return
        try {
            drone = Drone(this, ::say).also { d ->
                d.register()
                video.surfaceTexture?.let { d.showVideo(it, video.width, video.height) }
            }
        } catch (e: Throwable) {        // a class of DJI's that isn't there is an Error, not an Exception
            drone = null
            say("DJI's SDK didn't start: $e")
            android.util.Log.e("flyer", "DJI's SDK didn't start", e)
            showReport("DJI's SDK didn't start on this phone", "DJI's SDK didn't start:\n${e.stackTraceToString()}\n\n${Crash.report(this)}")
        }
    }

    private fun crashed() = showReport("The app crashed last time", Crash.report(this), again = true)

    private fun showReport(title: String, report: String, again: Boolean = false) {
        val box = AlertDialog.Builder(this).setTitle(title)
            .setMessage("Planning flights works without DJI's part. To help fix it, share this report:\n\n" + report.take(500) + "…")
            .setPositiveButton("Share") { _, _ ->
                startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, "BoulderMesh Flyer crash")
                    .putExtra(Intent.EXTRA_TEXT, report), "Share the report"))
            }.setNegativeButton("Close", null)
        if (again) box.setNeutralButton("Try DJI again") { _, _ -> Crash.tryAgain(this) }
        box.show()
    }

    /** Five times a second: the line of numbers, and a small copy of the video's picture for vision. */
    private fun refresh() {
        val d = drone
        val t = d?.telemetry(System.currentTimeMillis())
        val l = loop
        status.text = buildString {
            append(if (d == null) (if (BuildConfig.DJI_KEY_SET) "DJI is off. " else "No DJI key. ") else if (!d.connected) "No drone. " else "${d.model ?: "Drone"}: ")
            append(if (d?.real == true) "FOR REAL. " else if (d?.simulating == true) "PRACTICE, motors still. " else "")
            if (t != null) append("%.1f m above take-off%s, %d%% battery, %d satellites, heading %.0f, tilt %.0f. ".format(t.heightM,
                t.groundM?.let { ", ground %.1f m below".format(it) } ?: "", t.battery, t.satellites, t.yawDeg, t.tiltDeg))
            plan?.let { append("Plan: ${it.name}. ") }
            if (l != null) {
                val c = l.last.command
                append("\n${if (l.holding) "THE APP IS FLYING" else if (l.running) "you have the sticks" else "ended"}: forward %.1f right %.1f up %.1f m/s, turn %.0f deg/s, %d photos."
                    .format(c.forward, c.right, c.up, c.yawRate, l.shots))
                if (recording == null) append("\nPilot: ${l.last.says}")
            }
            making?.let { append("\n$it") }
        }
        val wrong = d?.takeIf { it.connected }?.warnings
        val strip = wrong?.strip()
        warn.visibility = if (strip == null) View.GONE else View.VISIBLE
        if (strip != null) {
            warn.text = "⚠ $strip"
            warn.setBackgroundColor(if (wrong.now.any { it.serious }) Color.argb(225, 190, 20, 20) else Color.argb(225, 190, 120, 0))
        }
        recording?.let { return record(it, d, t) }
        toMake?.let { id -> if (d?.connected != true || t?.flying != true) { toMake = null; makeShape(id) } }
        val sim = d?.simulating == true && !d.real
        if (sim != practising) {
            practising = sim; practice.clear(); desk = null; loose = null
            practice.visibility = if (sim) View.VISIBLE else View.GONE
            practiceButton.text = if (sim) "End practice" else "Practice"
        }
        // the pilot hears the drone from the moment there's a plan and a drone, so its checks can be shown before Start
        if (l == null && plan != null && d?.connected == true) begin()
        if (d?.simulating == true && !d.real) {     // on a desk: placed by the simulator, as the camera sees no wall
            val p = plan
            if (t == null) return
            if (p == null) return practice.show(null, adrift(t), 0)
            val s = desk ?: SimPlace(p).also { desk = it }
            val seen = s.see(t)
            practice.show(p, seen.firstNotNullOfOrNull { (it as? Seen.Pose)?.place }, l?.shots ?: 0)
            if (l != null && l.running) l.saw(seen)
            return
        }
        desk = null
        val e = eyes ?: return
        if (t == null || l == null || !l.running || !video.isAvailable || !busyLooking.compareAndSet(false, true)) return
        val w = 640; val h = 360        // the Mini 2's live video is 16:9, whatever shape the view is
        val bitmap = video.getBitmap(w, h) ?: return busyLooking.set(false)
        val pixels = IntArray(w * h); bitmap.getPixels(pixels, 0, w, 0, 0, w, h); bitmap.recycle()
        val about = brainAbout()
        looking.execute {
            try {
                val rgb = ByteArray(w * h * 3); val grey = ByteArray(w * h)
                for (i in pixels.indices) {
                    val p = pixels[i]; val r = (p shr 16) and 255; val g = (p shr 8) and 255; val b = p and 255
                    rgb[3 * i] = r.toByte(); rgb[3 * i + 1] = g.toByte(); rgb[3 * i + 2] = b.toByte()
                    grey[i] = ((r * 77 + g * 150 + b * 29) shr 8).toByte()
                }
                l.saw(e.look(grey, rgb, w, h, t, about))
            } catch (x: Exception) { say("Vision failed: ${x.message}") } finally { busyLooking.set(false) }
        }
    }

    // ---- flying ----------------------------------------------------------------------------------------------------
    private var loose: Pair<Double, Double>? = null
    /** With no plan: where the simulated drone is from where it was first heard, right and back as it faced north. */
    private fun adrift(t: Telemetry): Place? {
        val lat = t.lat ?: return null; val lng = t.lng ?: return null
        val (lat0, lng0) = loose ?: Pair(lat, lng).also { loose = it }
        return Place((lng - lng0) * 111_320 * kotlin.math.cos(Math.toRadians(lat0)), 2 - (lat - lat0) * 111_320, t.heightM, t.yawDeg, t.tiltDeg)
    }

    /** One button for DJI's simulator: starts it, takes off in it and goes to the plan's start; or lands and ends it. The motors stay still. */
    private fun practise() {
        val d = drone ?: return say("No drone: plug in the controller and turn the drone on.")
        if (!d.connected) return say("No drone: plug in the controller and turn the drone on.")
        if (recording != null) return say("End scouting first.")
        if (d.real) return say("This session was confirmed as flying for real: close the app and open it again to practise.")
        if (d.simulating) return endPractice(d)
        if (flying(d)) return say("Land first: practice starts with the drone on the ground.")
        say("Starting practice…")
        d.simulate(true) { failed ->
            if (failed != null) say("Practice didn't start: $failed${troubles(d)}") else ui.postDelayed({ practiceTakeOff(3) }, 2000)
        }
    }

    private fun flying(d: Drone) = d.telemetry(System.currentTimeMillis())?.flying == true
    private fun troubles(d: Drone) = d.troubles.take(3).let { if (it.isEmpty()) "" else ". The drone says: " + it.joinToString("; ") }

    private var ending = false
    private fun endPractice(d: Drone) {
        loop?.stop("Practice ended."); loop = null
        climb = null
        val end = { ending = false; d.simulate(false) { failed -> say(failed?.let { "Practice wouldn't end: $it" } ?: "Practice ended.") } }
        if (ending || !flying(d)) return end()          // pressed again: without waiting for it to land
        ending = true
        say("Landing the practice drone, then ending. Press End practice again to end it at once.")
        d.land { failed -> if (failed != null) ui.post { if (ending) end() } }
        val from = System.currentTimeMillis()
        ui.postDelayed(object : Runnable {
            override fun run() {
                if (!ending) return
                if (flying(d) && d.connected && System.currentTimeMillis() - from < 60_000) ui.postDelayed(this, 500) else end()
            }
        }, 1000)
    }

    private fun practiceTakeOff(tries: Int) {
        val d = drone ?: return
        if (d.real || ending || flying(d)) return
        d.takeOff { failed ->
            if (failed == null) { say("The practice drone is taking off; the real one stays still."); ui.post { toStart() } }
            else if (tries > 1) ui.postDelayed({ practiceTakeOff(tries - 1) }, 1500)
            else say("The practice drone wouldn't take off: $failed${troubles(d)}. Press End practice, turn the drone off and on, and press Practice again.")
        }
    }

    @Volatile private var climb: Any? = null        // the climb under way, if one is; null or another ends it
    /**
     * In practice only: once it has taken off, the practice drone goes up to the height of the plan's start by itself (it
     * takes off right under it). For real, the person flies it there. A stick, STOP, or the pilot's taking over ends it.
     */
    private fun toStart() {
        val d = drone ?: return
        val p = plan ?: return say("The practice drone took off. Choose a flight (Flights) to see it flown; the real one stays still.")
        val z = p.start?.z ?: return
        val me = Any(); climb = me
        fun mine() = climb === me && d.simulating && !d.real && plan === p && loop?.holding != true
        Thread {
            fun now() = d.telemetry(System.currentTimeMillis())
            var end = System.currentTimeMillis() + 20_000
            while (mine() && System.currentTimeMillis() < end && now()?.let { it.flying && it.heightM > 0.9 && kotlin.math.abs(it.vUp) < 0.15 } != true) Thread.sleep(200)
            if (!mine()) return@Thread
            var refused: String? = null
            d.sticks(true) { refused = it }
            end = System.currentTimeMillis() + 20_000 + (kotlin.math.abs(z) * 2000).toLong()
            var there = false; var touched = false
            while (mine() && refused == null && System.currentTimeMillis() < end) {
                val t = now() ?: break
                if (t.stickTouched) { touched = true; break }
                val up = z - t.heightM
                if (kotlin.math.abs(up) < 0.2) { there = true; break }
                d.send(Command(0.0, 0.0, up.coerceIn(-1.0, 1.0), 0.0, 0.0), 1.0)
                Thread.sleep(Sticks.PERIOD_MS)
            }
            if (loop?.holding != true && !d.real) { d.send(Command.HOLD, 1.0); d.sticks(false) }
            if (climb !== me) return@Thread
            climb = null
            say(if (there) "At the start. Press Start, and again once it says it's lined up." else if (touched) "You have the sticks. Fly the red dot to the yellow ring, then press Start."
                else "It didn't get to the start by itself${refused?.let { " ($it)" } ?: ""}: fly the red dot to the yellow ring with the sticks, then press Start.")
        }.apply { name = "to the start"; start() }
    }

    private var brain: Brain? = null
    private fun brainAbout() = runCatching { brain?.about() }.getOrNull()

    /** Starts the pilot listening for the chosen plan. It commands nothing until Start and Go are pressed. */
    private fun begin() {
        val d = drone ?: return
        val p = plan ?: return
        val b = Wiring.brain(p, d.way)
        b.pilot.notice?.let { say(it) }
        brain = b
        val l = Loop(d, b, p.rules.speed_ms, ::say)
        loop = l
        l.start()
        // DJI asks for 5 to 25 commands a second: Sticks.HZ of them, from a thread of their own, by the clock
        Thread {
            var next = System.currentTimeMillis(); var n = 0
            while (l.running) {
                val now = System.currentTimeMillis()
                l.tick(now)
                if (n++ % 2 == 0) d.telemetry(now)?.let { t -> eyes?.let { e -> runCatching { looking.execute { e.moved(t) } } } }
                next += Sticks.PERIOD_MS
                val wait = next - System.currentTimeMillis()
                if (wait > 0) Thread.sleep(wait) else next = System.currentTimeMillis()
            }
        }.apply { name = "pilot"; priority = Thread.MAX_PRIORITY; start() }
    }

    /** The one green button: Start (after the checks), Go (once lined up), or Resume, whichever the pilot takes now. */
    private fun go() {
        val d = drone ?: return say("No drone.")
        if (recording != null) return say("End scouting first: it's flown by hand.")
        if (making != null) return say("Wait until the scouted wall's shape is made: the phone is busy with it.")
        if (plan == null) return say("Choose an approved flight first (under Flights).")
        d.mayNot()?.let { return say("Not flying: $it. Press Practice, or confirm flying for real.") }
        if (d.simulating && !flying(d)) return practiceTakeOff(3)
        if (loop?.running != true || (brain as? Wiring.PilotBrain)?.over == true) {     // a new pilot, which must hear the drone before it can start
            loop?.stop("The plan again."); loop = null; begin()
            ui.postDelayed({ if (loop?.running == true) go() }, 400)
            return
        }
        val l = loop ?: return
        if (!(l.press(Press.START) || l.press(Press.GO) || l.press(Press.RESUME))) say("Not yet: " + l.last.says)
    }

    private fun press(p: Press, otherwise: String) { if (loop?.press(p) != true) say(otherwise) }

    /**
     * Return home: the pilot flies it back the way it came (Pilot.kt) and hovers over where it took off. Also after STOP,
     * or with the plan done, for which a new pilot is made: it goes by the way the drone has flown since it took off,
     * which the drone keeps whatever pilot there is.
     */
    private fun home(again: Boolean = true) {
        val d = drone ?: return say("No drone.")
        if (recording != null) return say("End scouting first: it's flown by hand.")
        if (plan == null) return say("Choose a flight first (under Flights): coming home is flown by its pilot. Without one, fly it back by hand.")
        d.mayNot()?.let { return say("Not flying: $it.") }
        if (!flying(d)) return say("The drone isn't in the air.")
        if (loop?.running != true) {
            if (!again) return say("The pilot didn't start: fly it back by hand.")
            loop = null; begin()
            ui.postDelayed({ home(false) }, 500)
            return
        }
        climb = null
        if (loop?.press(Press.HOME) != true) say(if (d.telemetry(System.currentTimeMillis())?.stickTouched == true) "Let go of the sticks, then press Return home." else "It's coming home already, or can't be told to now: " + (loop?.last?.says ?: ""))
    }

    // ---- what the drone says is wrong ------------------------------------------------------------------------------
    private fun lostLinkWords(d: Drone) = when (d.lostLink) {
        "GO_HOME" -> "returns to home by itself: a climb straight up to ${d.homeHeightM?.let { "$it m" } ?: "its return height"} above where it took off (if it's lower), then a straight line, then a landing"
        "HOVER" -> "hovers where it is until the link is back, or the battery is so low that it lands there"
        "LANDING" -> "lands where it is"
        else -> "does what it's set to in DJI's own app (it didn't tell this app${d.lostLinkUnknown?.let { ": $it" } ?: ""})"
    }

    /** All the drone says is wrong, with DJI's advice and codes; and what it will do by itself where the app can't act. */
    private fun droneSays() {
        val d = drone ?: return say("No drone.")
        val time = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault())
        val t = d.telemetry(System.currentTimeMillis())
        val text = buildString {
            append(d.warnings.text { time.format(java.util.Date(it)) })
            if (t != null) append("Height: %.1f m above where it took off, by air pressure (it wanders by a metre or so). ".format(t.heightM) +
                (t.groundM?.let { "Its downward sensor has the ground %.1f m below.".format(it) } ?: "Its downward sensor gives no distance to the ground now (it reads only within some metres of it).") + "\n\n")
            append("If the link between the controller and the drone is lost, the app can do nothing, and the drone ${lostLinkWords(d)}.\n\n")
            append("If the phone or the app dies, the drone stops and hovers, and the controller flies it (its mode switch or pause button takes it back if the sticks don't answer).\n\n")
            append("When its battery is nearly empty, the drone lands by itself wherever it is; the app's pilot comes home well before that.")
        }
        AlertDialog.Builder(this).setTitle(if (d.warnings.now.isEmpty()) "The drone's warnings: none now" else "The drone's warnings").setMessage(text)
            .setPositiveButton("Close", null)
            .setNeutralButton("If the link is lost…") { _, _ -> askLostLink(d) }
            .setNegativeButton("Share") { _, _ ->
                runCatching { startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), "Share")) }
            }.show()
    }

    /** DJI's own setting, kept in the drone: what it does with no link to the controller. Beside rock, its return climbs straight up first. */
    private fun askLostLink(d: Drone) {
        if (!d.connected) return say("No drone.")
        val choices = listOf("GO_HOME" to "Return to home (DJI's own: straight up to its return height, then straight back)", "HOVER" to "Hover where it is", "LANDING" to "Land where it is")
        val height = "Set the return height (now ${d.homeHeightM?.let { "$it m" } ?: "unknown"})…"
        AlertDialog.Builder(this).setTitle("With no link, the drone now ${lostLinkWords(d).substringBefore(":").substringBefore(" until")}. Change it to:")
            .setItems((choices.map { it.second } + height).toTypedArray()) { _, n ->
                if (n == choices.size) return@setItems askHomeHeight(d)
                d.setLostLink(choices[n].first) { failed -> say(if (failed == null) "Set in the drone: with no link, it ${lostLinkWords(d).substringBefore(":")}." else "The drone wouldn't take that setting: $failed. Set it in DJI's own app.") }
            }.setNegativeButton("Leave it", null).show()
    }

    private fun askHomeHeight(d: Drone) {
        val box = EditText(this).apply { inputType = InputType.TYPE_CLASS_NUMBER; setText((d.homeHeightM ?: 30).toString()) }
        AlertDialog.Builder(this).setTitle("Return height, metres")
            .setMessage("How high above where it took off DJI's own return to home climbs before it comes back: higher than the top of the rock and the trees between. 20 to 500.")
            .setView(box)
            .setPositiveButton("Set") { _, _ ->
                val m = box.text.toString().toIntOrNull()?.takeIf { it in 20..500 } ?: return@setPositiveButton say("Not changed: 20 to 500 metres.")
                d.setHomeHeight(m) { failed -> say(if (failed == null) "Set in the drone: its own return climbs to $m m." else "The drone wouldn't take that height: $failed. Set it in DJI's own app.") }
            }.setNegativeButton("Cancel", null).show()
    }

    private fun stopPressed() = stop(if (drone?.simulating == true) "Stopped: the practice drone hovers where it is. End practice turns the simulator off."
        else "Stopped by you: the sticks are yours, the drone hovers.")

    private fun stop(why: String) {
        climb = null
        loop?.let { it.press(Press.STOP); it.stop(why) }
        drone?.way?.let { w -> synchronized(w) { w.near = false } }      // flown by hand from here
        // and whether or not a plan was flying: give the sticks back
        drone?.sticks(false)
        say(why)
    }

    /** Flying for real: asked for each time the app is opened, never remembered, and only by typing the word. */
    private fun askReal() {
        val d = drone ?: return say("No drone.")
        if (d.real) return say("Already confirmed for this session.")
        val p = plan ?: return say("Choose an approved flight first (under Flights).")
        if (d.simulating) return say("End practice first.")
        val word = EditText(this).apply { inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS; hint = "FLY" }
        val near = p.rules.clear_m
        AlertDialog.Builder(this).setTitle("Fly for real?")
            .setMessage("The motors will turn and the drone will move by itself, as near as $near m to the rock" +
                (if (near < Nearer.WARN_M) " (under 2 m: the Mini 2 can't see ahead and its GPS is off by a metre or more)" else "") +
                ". Keep it in sight with your thumbs on the sticks: moving a stick, or STOP, takes it back at once. " +
                "Take off with the controller and bring it to the start yourself. Type FLY to confirm, for this session only.")
            .setView(word)
            .setPositiveButton("Confirm") { _, _ ->
                if (word.text.toString().trim() != "FLY") return@setPositiveButton say("Not confirmed.")
                if (d.simulating) return@setPositiveButton say("End practice first.")
                climb = null
                d.real = true
                say("Confirmed: flying for real, until the app is closed.")
            }
            .setNegativeButton("No", null).show()
    }

    // ---- scouting a wall with no mesh -----------------------------------------------------------------------------
    private fun scout() {
        if (recording != null) return endScouting("Recorded.")
        if (making != null) return say("The last scouting's shape is still being made.")
        if (loop?.holding == true) return say("Stop first: the app is flying the drone.")
        val left = scouting.waiting()
        if (left.isEmpty() || toMake != null) return askScout()
        val (id, name) = left.first()
        AlertDialog.Builder(this).setTitle("$name has no shape yet")
            .setMessage("It was recorded, but its shape isn't made: that was stopped, or failed. Try it again, or scout anew.")
            .setPositiveButton("Make its shape") { _, _ -> if (drone?.let { flying(it) } == true) { toMake = id; say("Its shape is made once the drone has landed.") } else makeShape(id) }
            .setNeutralButton("Delete it") { _, _ -> scouting.delete(id); say("Deleted: $name.") }
            .setNegativeButton("Scout anew") { _, _ -> askScout() }.show()
    }

    private fun askScout() {
        val d = drone
        val name = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            setText("Scouted " + java.text.SimpleDateFormat("d MMM HH:mm", java.util.Locale.getDefault()).format(java.util.Date())); setSelectAllOnFocus(true)
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(48, 8, 48, 0)
            addView(TextView(this@MainActivity).apply { textSize = 15f; text = "For a wall that has no mesh. You fly, the app only watches, and makes a rough shape of the wall to plan flights on.\n\n" +
                "1. Take off with the controller, face the wall from 8 to 12 m back, and start recording.\n" +
                "2. Tilt the camera down for a moment, so that the ground in front of the wall is seen, then level it.\n" +
                "3. Fly slowly (1 m a second) straight up to the top, about 3 m to the side, down again, and so on, facing the wall all the while and with rock filling most of the picture. " +
                "At each end, turn a little to look back along the wall.\n" +
                "4. End scouting after 1 to 3 minutes, and land. The shape takes a few minutes, with no signal needed.\n\n" +
                "Later flights go only where this one saw there was nothing in the way." })
            addView(name)
        }
        AlertDialog.Builder(this).setTitle("Scout a wall").setView(ScrollView(this).apply { addView(box) }).setNegativeButton("Cancel", null)
            .setPositiveButton("Start recording") { _, _ ->
                if (d == null || !d.connected) return@setPositiveButton say("No drone: plug in the controller and turn the drone on.")
                if (d.simulating) return@setPositiveButton say("End practice first: scouting needs the real wall in the picture.")
                if (!video.isAvailable) return@setPositiveButton say("There's no video yet.")
                if (loop?.holding == true || recording != null) return@setPositiveButton
                val r = runCatching { scouting.Recording(name.text.toString().trim().ifEmpty { "A scouted wall" }.take(80)) }.getOrElse { return@setPositiveButton say("Recording can't start: ${it.message}") }
                recording = r; pictured = 0
                scoutButton.text = "End scouting"
                Thread {        // the drone's words, ten times a second
                    while (recording === r) { runCatching { d.telemetry(System.currentTimeMillis())?.let { r.heard(it) } }; Thread.sleep(100) }
                    r.end()
                }.apply { this.name = "scouting"; start() }
            }.show()
    }

    /** While a scouting is recorded, five times a second: a picture of the video when it's time for one. */
    private fun record(r: Scouting.Recording, d: Drone?, t: Telemetry?) {
        val now = System.currentTimeMillis()
        if (d?.connected != true) return endScouting("The drone is disconnected: scouting ended.")
        if (now - r.from > Scouting.MOST_MS) return endScouting("That's ${Scouting.MOST_MS / 60_000} minutes, the most one scouting takes: it ended.")
        val fast = t != null && kotlin.math.hypot(kotlin.math.hypot(t.vNorth, t.vEast), t.vUp) > 1.8
        said.text = "RECORDING ${(now - r.from) / 1000} s, ${r.pictures} pictures. " + if (fast) "SLOWER: about 1 m a second." else "Up and down the wall, 3 m apart, facing it."
        if (!video.isAvailable || t == null || t.videoAgeMs > 500 || now - pictured < Scouting.EVERY_MS || !picturing.compareAndSet(false, true)) return
        val bitmap = video.getBitmap(Scouting.WIDE, Scouting.HIGH) ?: return picturing.set(false)
        pictured = now
        looking.execute {
            try { r.saw(now, bitmap) } catch (e: Exception) { ui.post { if (recording === r) endScouting("Recording failed (${e.message}).") } } finally { bitmap.recycle(); picturing.set(false) }
        }
    }

    private fun endScouting(why: String) {
        val r = recording ?: return
        recording = null
        scoutButton.text = "Scout a wall"
        toMake = r.id
        say("$why Its shape is made once the drone has landed: leave the app open.")
    }

    private fun makeShape(id: String) {
        making = "Making the wall's shape…"
        say("Making the scouted wall's shape: a few minutes. Leave the app open.")
        Thread {
            Thread.sleep(500)       // for the last words and picture to be written
            val end = try {
                scouting.make(id) { share -> making = "Making the wall's shape: ${(share * 100).toInt()}%" }
                "The wall's shape is ready: Flights, then Plan flights, has it under New flight from a climb's mesh."
            } catch (e: ScoutFailed) { "No shape could be made. ${e.message}" } catch (e: Throwable) {
                android.util.Log.e("flyer", "the shape failed", e); "The shape couldn't be made ($e). Scout a wall tries it again."
            }
            making = null
            say(end)
        }.apply { name = "shape"; start() }
    }

    // ---- how near the rock ----------------------------------------------------------------------------------------
    private fun distance(p: FlightPlan) = "Never nearer the rock than ${Trail.tenths(p.rules.clear_m)} m, " +
        (if (p.rules.relief_m > 0) "with ${Trail.tenths(p.rules.relief_m)} m more for rock that stands out" else "the wall taken as flat")

    /** The chosen plan's distances, changed on this phone (kept until the plan is approved anew): Nearer.kt has what moves. */
    private fun askDistance() {
        val asked = planned ?: return say("Choose an approved flight first (under Flights).")
        val now = plan ?: asked
        if (asked.views.isNotEmpty()) return say("${distance(asked)}. This flight was planned on a mesh, and every place checked against it: change the distance in Plan flights, and approve it again.")
        if (loop?.holding == true) return say("Stop first: the distance can't change while the app is flying.")
        fun number(v: Double) = EditText(this).apply { inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL; setText(v.toString()) }
        fun label(t: String) = TextView(this).apply { text = t; textSize = 15f }
        val clear = number(now.rules.clear_m); val relief = number(now.rules.relief_m)
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(48, 16, 48, 0)
            addView(label("Never nearer the rock than (metres, ${Nearer.LEAST_M} at the least)")); addView(clear)
            addView(label("Rock may stand out from the flat wall by (metres)")); addView(relief)
            addView(label("The two together are what's kept from the flat wall. Set nearer, the photos of holds come in; the rest stay where they were " +
                "planned, as nearer they'd leave gaps. Approved: ${asked.rules.clear_m} m and ${asked.rules.relief_m} m."))
        }
        AlertDialog.Builder(this).setTitle("Distance from the rock").setView(ScrollView(this).apply { addView(box) })
            .setPositiveButton("Set") { _, _ ->
                val c = clear.text.toString().replace(',', '.').toDoubleOrNull(); val r = relief.text.toString().replace(',', '.').toDoubleOrNull()
                if (c == null || r == null) return@setPositiveButton say("Not changed: that isn't a number.")
                if (c < Nearer.WARN_M) AlertDialog.Builder(this).setTitle("$c m is very close")
                    .setMessage("The Mini 2 can't see what's ahead of it, and its GPS can be off by a metre or more. Only the camera holds this distance. " +
                        "Fly it with a hand on the sticks, in still air.")
                    .setPositiveButton("Use $c m") { _, _ -> setDistance(asked, c, r) }.setNegativeButton("Leave it as it was", null).show()
                else setDistance(asked, c, r)
            }
            .setNeutralButton("As approved") { _, _ -> setDistance(asked, null, null) }
            .setNegativeButton("Cancel", null).show()
    }

    private fun setDistance(asked: FlightPlan, clear: Double?, relief: Double?) {
        if (loop?.holding == true || planned !== asked) return say("Not changed: the flight has moved on.")
        try {
            val p = if (clear == null || relief == null) asked else Nearer.of(asked, clear, relief)
            kept.keepDistance(asked, clear, relief)
            loop?.stop("The distance was changed.")
            loop = null; desk = null; plan = p          // a new pilot is made for it, which lines up afresh
            say(distance(p) + if (p === asked) ", as approved." else ", as set on this phone.")
        } catch (e: IllegalArgumentException) { say("Not changed: ${e.message}") }
    }

    // ---- a lost drone ----------------------------------------------------------------------------------------------
    /** The last places it was heard from (LastSeen.kt), the newest first, to look for it by. */
    private fun find() {
        if (loop?.holding == true) return say("Stop first: the app is flying the drone.")
        val all = LastSeen.all()
        val last = Trail.last(all)
        val f = last.firstOrNull() ?: return say("The drone hasn't been heard from with a GPS place yet.")
        val time = java.text.SimpleDateFormat("EEE d MMM HH:mm:ss", java.util.Locale.getDefault())
        // where that flight began: back until it was last on the ground, or silent for ten minutes
        var from = f
        for (x in all.asReversed()) { if (from.wallMs - x.wallMs > 600_000) break; from = x; if (!x.flying && x.wallMs < f.wallMs) break }
        val text = buildString {
            append("Last heard from ${time.format(java.util.Date(f.wallMs))}, ${Trail.moving(f)}, ${Trail.tenths(f.heightM)} m above where it took off, battery ${f.battery}%.\n\n")
            append("${Trail.coordinates(f)}\n")
            val far = Trail.metres(from.lat, from.lng, f.lat, f.lng)
            if (from !== f) append("${far.toInt()} m ${if (far >= 1) Trail.way(from.lat, from.lng, f.lat, f.lng) + " " else ""}of where it took off\n")
            append("\nGPS can be a few metres out" + (if (f.satellites < 8) ", and more here (${f.satellites} satellites)" else "") + ". Before that, the newest first:\n")
            last.drop(1).forEach { append("${(f.wallMs - it.wallMs) / 1000} s earlier: ${Trail.coordinates(it)}, ${Trail.tenths(it.heightM)} m up, ${Trail.moving(it)}\n") }
        }
        AlertDialog.Builder(this).setTitle("Find the drone").setMessage(text)
            .setPositiveButton("Open in a map") { _, _ ->
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(Trail.geo(f)))) }.onFailure { say("No map app: ${Trail.coordinates(f)}") }
            }
            .setNeutralButton("Share") { _, _ ->
                runCatching { startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), "Share")) }
            }
            .setNegativeButton("Close", null).show()
    }

    // ---- the flights -----------------------------------------------------------------------------------------------
    private fun openPlanner() {
        if (loop?.holding == true) return say("Stop first: the app is flying the drone.")
        @Suppress("DEPRECATION") startActivityForResult(Intent(this, PlannerActivity::class.java), PLAN)
    }

    @Deprecated("Activity's own way, as this app has no AndroidX activities")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        super.onActivityResult(code, result, data)
        if (code == PLAN && result == RESULT_OK) data?.getStringExtra(PlannerActivity.FLIGHT)?.let { choose(it) }
    }

    override fun onResume() {
        super.onResume()
        // the chosen flight may have been changed in the planner since: what's no longer approved isn't flown
        val was = planned
        if (was != null && runCatching { kept.plan(was.flight).key }.getOrNull() != was.key) {
            loop?.stop("The flight was changed.")
            eyes = null; desk = null; loop = null; plan = null; planned = null
            say("${was.name} was changed since it was chosen: approve it and choose it again.")
        }
    }

    /** The approved flights, and the way to the planner. */
    private fun pick() {
        if (loop?.holding == true) return say("Stop first: the app is flying the drone.")
        val some = kept.approved().mapNotNull { id -> runCatching { id to kept.plan(id) }.getOrNull() }
        val box = AlertDialog.Builder(this).setTitle(if (some.isEmpty()) "No approved flights yet" else "Choose a flight")
            .setPositiveButton("Plan flights") { _, _ -> openPlanner() }.setNegativeButton("Close", null)
        if (some.isEmpty()) box.setMessage("Plan flights makes them, from a photo of the wall.")
        else box.setItems(some.map { (_, p) -> "Fly: ${p.name}, ${p.waypoints.size} places" }.toTypedArray()) { _, n -> choose(some[n].first) }
        box.show()
    }

    private fun choose(id: String) {
        if (loop?.holding == true) return say("Stop first.")
        try {
            loop?.stop("Another flight was chosen.")
            val asked = kept.plan(id)
            val p = kept.distance(asked)?.let { (clear, relief) -> Nearer.of(asked, clear, relief) } ?: asked
            eyes = null; desk = null; loop = null; plan = p; planned = asked
            say("Chosen: ${p.name}, ${p.waypoints.size} places. " + distance(p) + if (p.rules != asked.rules) ", as set on this phone." else ".")
            if (drone?.let { it.simulating && !it.real && flying(it) } == true) toStart()
            val jpeg = kept.photo(id)
            looking.execute {
                try {
                    // the photo at about 2000 pixels across, as grey; the planner keeps flights' photos upright
                    val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }.also { BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, it) }
                    var sample = 1
                    while (maxOf(size.outWidth, size.outHeight) / (sample * 2) >= 1600) sample *= 2
                    val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, BitmapFactory.Options().apply { inSampleSize = sample }) ?: error("the photo isn't a picture")
                    val w = bitmap.width; val h = bitmap.height
                    val grey = Wiring.grey(bitmap)
                    // looking for a person costs time in every frame: only for a plan that follows one
                    val people = if (p.follow != null) People.load(this) else null
                    if (p.follow != null && people == null) say("The model that finds people couldn't be loaded: this plan's climber can't be followed.")
                    val made = Wiring.eyes(p, grey, w, h, people) { kept.view(id, it) }
                    made.prepare { n, of -> check(planned === asked) { "another flight was chosen" }; say("Getting the mesh ready to find the drone by: $n of $of.") }
                    if (p.views.isNotEmpty()) say("Ready: ${p.name}, ${p.waypoints.size} places. The drone is placed by the mesh's own shape.")
                    if (planned === asked) eyes = made
                } catch (e: Throwable) { if (planned === asked) say("Vision couldn't be made ready (${e.message}): the pilot will fly on GPS alone, and says when that's not enough.") }
            }
        } catch (e: Exception) { say("That plan can't be flown: ${e.message}") }
    }

    override fun onPause() {
        super.onPause()
        stop("Stopped: the app was left.")
        endScouting("The app was left: scouting ended.")
    }
    override fun onDestroy() { super.onDestroy(); drone?.hideVideo(); looking.shutdown() }

    private companion object { const val PLAN = 2 }
}
