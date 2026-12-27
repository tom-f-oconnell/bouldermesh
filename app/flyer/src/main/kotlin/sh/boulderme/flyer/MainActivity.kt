package sh.boulderme.flyer

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.SurfaceTexture
import android.os.Build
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
import sh.boulderme.core.fly.PhotoEyes
import sh.boulderme.core.fly.Press
import sh.boulderme.core.fly.FlightPlan
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The whole app, in plain views: sign in, choose an approved flight, connect, and fly it with the video in front of
 * you, a line saying what the pilot is doing, and Stop always the largest thing on the screen. Stop gives the
 * controller's sticks back at once (the drone hovers); so does moving a stick.
 */
class MainActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())
    private val work = Executors.newSingleThreadExecutor()       // the server
    private val looking = Executors.newSingleThreadExecutor()    // vision
    private val busyLooking = AtomicBoolean(false)
    private lateinit var server: Server
    private var drone: Drone? = null
    private var plan: FlightPlan? = null
    @Volatile private var eyes: PhotoEyes? = null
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
        server = Server(this)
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
        realButton = button("Fly for real…") { askReal() }
        all.addView(realButton)
        all.addView(row(button("Sign in") { askSignIn() }, button("Approved flights") { list() }))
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
                "Signing in and fetching flights work without it.")
        } else {
            val need = arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.READ_PHONE_STATE)
                .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
            if (need.isEmpty()) connect() else requestPermissions(need.toTypedArray(), 1)
        }
        showKept()
        ui.post(object : Runnable { override fun run() { refresh(); ui.postDelayed(this, 200) } })
    }

    override fun onRequestPermissionsResult(code: Int, asked: Array<out String>, got: IntArray) { connect() }   // DJI says itself what it lacks

    private fun connect() {
        if (drone != null) return
        drone = Drone(this, ::say).also { d ->
            d.register()
            video.surfaceTexture?.let { d.showVideo(it, video.width, video.height) }
        }
    }

    /** Five times a second: the line of numbers, and a small copy of the video's picture for vision. */
    private fun refresh() {
        val d = drone
        val t = d?.telemetry(System.currentTimeMillis())
        val l = loop
        status.text = buildString {
            append(if (d == null) "No DJI key. " else if (!d.connected) "No drone. " else "${d.model ?: "Drone"}: ")
            append(if (d?.real == true) "FOR REAL. " else if (d?.simulating == true) "simulator. " else "simulator off. ")
            if (t != null) append("%.1f m up, %d%% battery, %d satellites, heading %.0f, tilt %.0f. ".format(t.heightM, t.battery, t.satellites, t.yawDeg, t.tiltDeg))
            plan?.let { append("Plan: ${it.name}, nearest to rock ${it.rules.nearest_plane_m} m. ") }
            if (l != null) {
                val c = l.last.command
                append("\n${if (l.holding) "THE APP IS FLYING" else if (l.running) "you have the sticks" else "ended"}: forward %.1f right %.1f up %.1f m/s, turn %.0f deg/s, %d photos."
                    .format(c.forward, c.right, c.up, c.yawRate, l.shots))
                append("\nPilot: ${l.last.says}")
            }
        }
        // the pilot hears the drone from the moment there's a plan and a drone, so its checks can be shown before Start
        if (l == null && plan != null && d?.connected == true) begin()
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
        if (plan == null) return say("Choose an approved flight first.")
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
        val p = plan ?: return say("Choose an approved flight first.")
        val word = EditText(this).apply { inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS; hint = "FLY" }
        val near = p.rules.nearest_plane_m
        AlertDialog.Builder(this).setTitle("Fly for real?")
            .setMessage("The motors will turn and the drone will move by itself, as near as $near m to the rock" +
                (if (near < 2.0) " (under 2 m: the Mini 2 can't see ahead and its GPS is off by a metre or more)" else "") +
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

    // ---- the server ------------------------------------------------------------------------------------------------
    private fun askSignIn() {
        val code = EditText(this).apply { hint = "A code or link from the site's Sign in another device" }
        AlertDialog.Builder(this).setTitle("Sign in to ${server.server}").setView(code).setPositiveButton("Sign in") { _, _ ->
            work.execute {
                try { say("Signed in" + (server.signIn(code.text.toString(), Build.MODEL)?.let { " as $it." } ?: ".")) }
                catch (e: Exception) { say("Not signed in: ${e.message}") }
            }
        }.setNegativeButton("Cancel", null).show()
    }

    private fun list() = work.execute {
        try {
            val got = server.approved()
            ui.post {
                flights.removeAllViews()
                if (got.isEmpty()) say("No approved flights: approve one on the site (a flight's page, Approve).")
                got.forEach { f -> flights.addView(button("${f.name.ifEmpty { f.id }}: ${f.shots ?: "?"} photos, ${f.minutes ?: "?"} min") { fetch(f.id) }) }
            }
        } catch (e: Exception) { say("The flights couldn't be listed: ${e.message}"); ui.post { showKept() } }
    }

    private fun fetch(id: String) = work.execute {
        try { server.download(id); ui.post { choose(id) } } catch (e: Exception) { say("Not fetched: ${e.message}") }
    }

    /** With no signal: the flights already on the phone. */
    private fun showKept() {
        flights.removeAllViews()
        server.kept().forEach { id -> flights.addView(button("On this phone: " + (runCatching { server.plan(id).name }.getOrNull() ?: id)) { choose(id) }) }
    }

    private fun choose(id: String) {
        if (loop?.holding == true) return say("Stop first.")
        try {
            loop?.stop("Another flight was chosen.")
            val p = server.plan(id)
            eyes = null; loop = null; plan = p
            say("Chosen: ${p.name}, ${p.waypoints.size} places.")
            val jpeg = server.photo(id)
            looking.execute {
                try {
                    // the photo at about 2000 pixels across, as grey; the server keeps flights' photos upright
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
                    if (plan === p) eyes = Wiring.eyes(p, grey, w, h, people)
                } catch (e: Throwable) { say("Vision couldn't be made ready (${e.message}): the pilot will fly on GPS alone, and says when that's not enough.") }
            }
        } catch (e: Exception) { say("That plan can't be flown: ${e.message}") }
    }

    override fun onPause() { super.onPause(); stop("Stopped: the app was left.") }
    override fun onDestroy() { super.onDestroy(); drone?.hideVideo(); work.shutdown(); looking.shutdown() }
}
