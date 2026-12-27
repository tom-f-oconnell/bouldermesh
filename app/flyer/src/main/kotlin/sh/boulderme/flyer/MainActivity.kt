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
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.view.Gravity
import android.view.TextureView
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import sh.boulderme.core.fly.Nearer
import sh.boulderme.core.fly.PhotoEyes
import sh.boulderme.core.fly.Press
import sh.boulderme.core.fly.SimPlace
import sh.boulderme.core.fly.Trail
import sh.boulderme.core.fly.FlightPlan
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Flying, in plain views: choose a flight approved in the planner (PlannerActivity), connect, and fly it with the video in front of
 * you, a line saying what the pilot is doing, and Stop always the largest thing on the screen. Stop gives the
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
    private lateinit var flights: LinearLayout
    private lateinit var realButton: Button

    private fun say(text: String) { ui.post { said.text = text } }
    private fun button(text: String, colour: Int? = null, big: Boolean = false, tap: () -> Unit) = Button(this).apply {
        this.text = text; isAllCaps = false
        if (big) { textSize = 28f; minHeight = (96 * resources.displayMetrics.density).toInt() }
        colour?.let { setBackgroundColor(it); setTextColor(Color.WHITE) }
        setOnClickListener { tap() }
    }
    private fun row(vararg views: View) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        views.forEach { addView(it, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)) }
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        kept = Flights(this)
        LastSeen.open(this)
        val all = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(16, 16, 16, 16) }
        video = TextureView(this)
        status = TextView(this).apply { textSize = 13f }
        said = TextView(this).apply { textSize = 16f; gravity = Gravity.CENTER_HORIZONTAL }
        flights = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        all.addView(video, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 3f))
        all.addView(said)
        all.addView(status)
        // Stop: always there, always the biggest
        all.addView(button("STOP", Color.rgb(200, 0, 0), big = true) { stop("Stopped by you: the sticks are yours, the drone hovers.") })
        all.addView(row(button("Start / Go / Resume", Color.rgb(0, 110, 60)) { go() }, button("Pause") { press(Press.PAUSE, "Nothing to pause.") },
            button("Follow climber") { press(Press.FOLLOW, "This plan has no climber to follow, or it isn't the moment.") }))
        all.addView(row(button("Simulator on") { simulator(true) }, button("Take off (simulator)") { drone?.takeOff { it?.let { e -> say("No take-off: $e") } } }))
        all.addView(row(button("Photo") { drone?.shoot { say(it?.let { e -> "No photo: $e" } ?: "Photo taken.") } },
            button("Gimbal level") { drone?.tilt(0.0) }, button("Gimbal -30") { drone?.tilt(-30.0) }))
        all.addView(row(button("Distance from rock") { askDistance() }, button("Find the drone") { find() }))
        realButton = button("Fly for real…") { askReal() }
        all.addView(realButton)
        all.addView(button("Plan flights") { openPlanner() })
        all.addView(ScrollView(this).apply { addView(flights) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 2f))
        setContentView(all)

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
            .setMessage("Planning flights works without DJI's part. To help fix it, share this report:\n\n" + report.take(1500))
            .setPositiveButton("Share the report") { _, _ ->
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
            append(if (d?.real == true) "FOR REAL. " else if (d?.simulating == true) "simulator. " else "simulator off. ")
            if (t != null) append("%.1f m up, %d%% battery, %d satellites, heading %.0f, tilt %.0f. ".format(t.heightM, t.battery, t.satellites, t.yawDeg, t.tiltDeg))
            plan?.let { append("Plan: ${it.name}. ${distance(it)}. ") }
            if (l != null) {
                val c = l.last.command
                append("\n${if (l.holding) "THE APP IS FLYING" else if (l.running) "you have the sticks" else "ended"}: forward %.1f right %.1f up %.1f m/s, turn %.0f deg/s, %d photos."
                    .format(c.forward, c.right, c.up, c.yawRate, l.shots))
                append("\nPilot: ${l.last.says}")
            }
        }
        // the pilot hears the drone from the moment there's a plan and a drone, so its checks can be shown before Start
        if (l == null && plan != null && d?.connected == true) begin()
        if (d?.simulating == true && !d.real) {     // on a desk: placed by the simulator, as the camera sees no wall
            val p = plan ?: return
            val s = desk ?: SimPlace(p).also { desk = it }
            if (t != null && l != null && l.running) l.saw(s.see(t))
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
    private fun simulator(on: Boolean) {
        val d = drone ?: return say("No drone.")
        if (d.real) return say("This session was confirmed as flying for real: close the app and open it again for the simulator.")
        val start = plan?.start
        d.simulate(on, start?.lat ?: 46.0, start?.lng ?: 7.0) { say(it?.let { e -> "The simulator didn't start: $e" } ?: "Simulator on: the motors stay still.") }
    }

    private var brain: Brain? = null
    private fun brainAbout() = runCatching { brain?.about() }.getOrNull()

    /** Starts the pilot listening for the chosen plan. It commands nothing until Start and Go are pressed. */
    private fun begin() {
        val d = drone ?: return
        val p = plan ?: return
        val b = Wiring.brain(p)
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
        if (plan == null) return say("Choose an approved flight first (Plan flights makes them).")
        d.mayNot()?.let { return say("Not flying: $it. Turn the simulator on, or confirm flying for real.") }
        if (loop?.running != true) { loop = null; begin() }
        val l = loop ?: return
        if (!(l.press(Press.START) || l.press(Press.GO) || l.press(Press.RESUME))) say("Not yet: " + l.last.says)
    }

    private fun press(p: Press, otherwise: String) { if (loop?.press(p) != true) say(otherwise) }

    private fun stop(why: String) {
        loop?.let { it.press(Press.STOP); it.stop(why) }
        // and whether or not a plan was flying: give the sticks back
        drone?.sticks(false)
        say(why)
    }

    /** Flying for real: asked for each time the app is opened, never remembered, and only by typing the word. */
    private fun askReal() {
        val d = drone ?: return say("No drone.")
        if (d.real) return say("Already confirmed for this session.")
        val p = plan ?: return say("Choose an approved flight first (Plan flights makes them).")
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
                d.simulate(false, 0.0, 0.0) { failed ->
                    if (failed != null && d.simulating) say("The simulator wouldn't stop: $failed")
                    else { d.real = true; say("Confirmed: flying for real, until the app is closed.") }
                }
            }
            .setNegativeButton("No", null).show()
    }

    // ---- how near the rock ----------------------------------------------------------------------------------------
    private fun distance(p: FlightPlan) = "Never nearer the rock than ${Trail.tenths(p.rules.clear_m)} m, " +
        (if (p.rules.relief_m > 0) "with ${Trail.tenths(p.rules.relief_m)} m more for rock that stands out" else "the wall taken as flat")

    /** The chosen plan's distances, changed on this phone (kept until the plan is approved anew): Nearer.kt has what moves. */
    private fun askDistance() {
        val asked = planned ?: return say("Choose an approved flight first (Plan flights makes them).")
        val now = plan ?: asked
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
        showApproved()
    }

    private fun showApproved() {
        flights.removeAllViews()
        kept.approved().forEach { id ->
            runCatching { kept.plan(id) }.onSuccess { p -> flights.addView(button("Fly: ${p.name}, ${p.waypoints.size} places") { choose(id) }) }
        }
        if (flights.childCount == 0) flights.addView(TextView(this).apply { text = "No approved flights yet. Plan flights makes them, from a photo of the wall." })
    }

    private fun choose(id: String) {
        if (loop?.holding == true) return say("Stop first.")
        try {
            loop?.stop("Another flight was chosen.")
            val asked = kept.plan(id)
            val p = kept.distance(asked)?.let { (clear, relief) -> Nearer.of(asked, clear, relief) } ?: asked
            eyes = null; desk = null; loop = null; plan = p; planned = asked
            say("Chosen: ${p.name}, ${p.waypoints.size} places. " + distance(p) + if (p.rules != asked.rules) ", as set on this phone." else ".")
            val jpeg = kept.photo(id)
            looking.execute {
                try {
                    // the photo at about 2000 pixels across, as grey; the planner keeps flights' photos upright
                    val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }.also { BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, it) }
                    var sample = 1
                    while (maxOf(size.outWidth, size.outHeight) / (sample * 2) >= 1600) sample *= 2
                    val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, BitmapFactory.Options().apply { inSampleSize = sample }) ?: error("the photo isn't a picture")
                    val w = bitmap.width; val h = bitmap.height
                    val px = IntArray(w * h); bitmap.getPixels(px, 0, w, 0, 0, w, h); bitmap.recycle()
                    val grey = ByteArray(w * h) { i -> val c = px[i]; ((((c shr 16) and 255) * 77 + ((c shr 8) and 255) * 150 + (c and 255) * 29) shr 8).toByte() }
                    // looking for a person costs time in every frame: only for a plan that follows one
                    val people = if (p.follow != null) People.load(this) else null
                    if (p.follow != null && people == null) say("The model that finds people couldn't be loaded: this plan's climber can't be followed.")
                    if (planned === asked) eyes = Wiring.eyes(p, grey, w, h, people)
                } catch (e: Throwable) { say("Vision couldn't be made ready (${e.message}): the pilot will fly on GPS alone, and says when that's not enough.") }
            }
        } catch (e: Exception) { say("That plan can't be flown: ${e.message}") }
    }

    override fun onPause() { super.onPause(); stop("Stopped: the app was left.") }
    override fun onDestroy() { super.onDestroy(); drone?.hideVideo(); looking.shutdown() }

    private companion object { const val PLAN = 2 }
}
