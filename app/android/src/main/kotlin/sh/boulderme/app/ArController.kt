package sh.boulderme.app

import android.app.Activity
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.Image
import android.opengl.GLES20
import android.opengl.GLSurfaceView
import android.opengl.Matrix
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.Surface
import androidx.exifinterface.media.ExifInterface
import com.google.ar.core.ArCoreApk
import com.google.ar.core.CameraConfigFilter
import com.google.ar.core.Config
import com.google.ar.core.DepthPoint
import com.google.ar.core.Frame
import com.google.ar.core.ImageMetadata
import com.google.ar.core.Plane
import com.google.ar.core.Point
import com.google.ar.core.Session
import com.google.ar.core.TrackingState
import com.google.ar.core.exceptions.NotYetAvailableException
import sh.boulderme.core.Locate
import sh.boulderme.core.Locator
import sh.boulderme.core.PhoneLocate
import sh.boulderme.core.Axes
import sh.boulderme.core.Blobs
import sh.boulderme.core.HoldLibrary
import sh.boulderme.core.HoldModel
import sh.boulderme.core.KeptLibraries
import sh.boulderme.core.KeptLibrary
import sh.boulderme.core.Picture
import sh.boulderme.core.CameraPose
import sh.boulderme.core.CaptureFlow
import sh.boulderme.core.Reopen
import sh.boulderme.core.Features
import sh.boulderme.core.LICENCE
import sh.boulderme.core.CaptureSession
import sh.boulderme.core.CaptureUi
import sh.boulderme.core.Exposure
import sh.boulderme.core.GuideMesh
import sh.boulderme.core.ImuClock
import sh.boulderme.core.Lens
import sh.boulderme.core.Plan
import sh.boulderme.core.Quality
import sh.boulderme.core.Quat
import sh.boulderme.core.SeeingLocator
import sh.boulderme.core.ShotIn
import sh.boulderme.core.Steadiness
import sh.boulderme.core.TimedLocator
import sh.boulderme.core.Trace
import sh.boulderme.core.Vec3
import java.io.File
import java.io.FileOutputStream
import java.util.EnumSet
import java.util.concurrent.Executors
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10

/**
 * A capture on the phone: ARCore tracks where the phone is, the shared CaptureFlow says what to draw, what to say and
 * when to take a photo, and judges each one; this feeds it ARCore's frames and taps, draws the mesh and its targets
 * over the camera's picture, and saves the photos, each with its readings in its EXIF.
 *
 * Photos are the frames ARCore itself reads from the camera (it gives no larger while it tracks): 1920 x 1080 on most
 * phones, so a hold needs photographing from nearer than a phone's full-size photo would. Or, with Settings' full-size
 * photos on (Store.fullPhotos), stills asked of the camera itself, which is then opened here and lent to ARCore
 * (StillCamera): if that can't be had, or gives nothing, the capture goes back to ARCore's frames by itself and says so.
 */
class ArController(
    private val activity: Activity, private val store: Store, private val sensors: PhoneSensors,
    private val plan: Plan?, guide: GuideMesh?, private val name: String, set: String?,
    reopen: String? = null,         // the id of a capture finished earlier, to carry on (Reopen)
    private val locators: List<Pair<String, Locator>> = emptyList(),   // what places frames against the mesh, by name ("phone", "server")
    gym: Boolean = false,           // a gym climb: its holds found by their colour (CaptureFlow's gym)
    holds: Boolean = false,         // holds for the gym's library: every colour, from every side, with no turn on the spot (CaptureFlow's holds)
    sweep: String? = null,          // a gym capture with no tapping (CaptureFlow's sweep): gym is then true too, for the gym's settings
    locateTest: Boolean = false,    // the owner's test of lining up by itself: no turn on the spot, no taps asked for
    splat: Boolean = false,         // the owner's capture of the scenery alone (CaptureFlow's splat): the turn and the walk round, no photos
    private val onUi: (CaptureUi) -> Unit,
) : GLSurfaceView.Renderer {
    val id: String = reopen ?: (java.lang.Long.toString(System.currentTimeMillis() / 1000, 36) + (100..999).random())
    private val dir = store.captureDir(id)
    init { plan?.let { store.keepPlan(id, it) } }
    private val guide = guide.takeIf { plan != null }
    private val core = CaptureSession(plan, this.guide, id, BuildInfo.APP, "${Build.MANUFACTURER} ${Build.MODEL}", System.currentTimeMillis() / 1000.0)
    private val flow = CaptureFlow(core.apply { licence = LICENCE; credit = store.credit.ifBlank { null }; steadiness = Steadiness.of(store.steadiness) }, set, store.anonFirst, store.levelLimit, store.levelTilts, gym = gym && plan == null && sweep == null,
        panorama = !(gym || plan?.gym == true) || store.gymPanorama, sceneryOn = !(gym || plan?.gym == true) || store.gymScenery, holds = holds && plan == null, sweep = sweep, splat = splat)
        .apply { onSettings = { limit, tilts -> store.levelLimit = limit; store.levelTilts = tilts }; showCameras = store.shotCameras; showHints = store.moveHints }
    init {
        if (reopen != null) flow.reopen(Reopen.record(File(dir, "capture.json").readText()) ?: error("the record of $reopen can't be read"),
            File(dir, "points.bin").takeIf { it.exists() }?.readBytes(), File(dir, "capture-log.jsonl").takeIf { it.exists() }?.readText() ?: "")
    }
    // the owner's timing trace (Trace), unless Settings has it off: held in memory, written as the capture pauses or ends
    private val trace: Trace? = if (store.owner && store.traceOn) Trace() else null
    private val traceStarted = System.currentTimeMillis() / 1000.0
    private val traceDir = trace?.let { store.debugDir("capture", id) }
    init {
        flow.trace = trace
        trace?.add("start", "id" to id, "name" to name, "mesh" to plan?.mesh, "gym" to gym, "locate_test" to locateTest, "reopen" to reopen,
            "locators" to locators.map { it.first }, "device" to "${Build.MANUFACTURER} ${Build.MODEL}", "android" to Build.VERSION.SDK_INT, "app" to BuildInfo.APP)
    }
    init { flow.canLocate = plan != null && locators.isNotEmpty(); if (locateTest) { flow.locateTest = true; flow.skipLevel() } }
    // the owner's view of lining up, unless Settings has it off: each Locator says what it made of each frame's features
    init { if (store.owner && store.locateFeatures && flow.canLocate) { flow.seeLocate = true; flow.seenLinesWithin = store.locateLines.toDouble()
        locators.forEach { (it.second as? SeeingLocator)?.see = true } } }
    private val locating = locators.map { Executors.newSingleThreadExecutor() }      // one thread each, and a frame only to one that's free
    private val locBusy = locators.map { java.util.concurrent.atomic.AtomicBoolean(false) }
    private val lock = Any()        // round every use of the flow: frames are drawn on one thread, photos judged on another
    private val gymOn = flow.isGym
    private val holdFinder: HoldFinder? = if (gymOn) { val t0 = System.nanoTime(); HoldFinder.load(activity).also { trace?.add("model_load", "ms" to ms(t0), "found" to (it != null)) } } else null      // B, where the APK has the model
    init { flow.gymModel = holdFinder != null }
    @Volatile private var closed = false
    init {
        if (gymOn) {
            flow.gymNewOnly(store.gymNewOnly, quiet = true)
            Thread({ gymLibrary() }, "gym-library").start()
        }
    }

    /**
     * The gym's hold library, for telling the holds found from those new to it: asked of the server for where the phone
     * is, once it has a fix (it waits up to a minute for one: indoors they come slowly), and kept for next time; with no
     * signal, the one kept from a capture within the gym's reach of here, if there is one.
     */
    private fun gymLibrary() {
        var fix = sensors.sample().gps
        var waited = 0
        while (fix == null && waited < 30 && !closed) { Thread.sleep(2000); waited++; fix = sensors.sample().gps }
        if (fix == null || closed) return
        val t0 = System.nanoTime()
        val kept = KeptLibraries.parse(store.gymLibraries)
        var how = "server"
        val got: Pair<HoldLibrary, String>? = try {
            Api(store).gymLibrary(fix.lat, fix.lng)?.let { (near, text) ->
                HoldLibrary.parse(text)?.let { lib ->
                    store.gymLibraries = KeptLibraries.write(KeptLibraries.with(kept, KeptLibrary(near.id, near.name, fix.lat, fix.lng, lib.pack, System.currentTimeMillis() / 1000.0)))
                    lib to near.name
                }
            }
        } catch (e: Exception) {      // no signal, or the server didn't answer: what's kept
            how = "kept"
            KeptLibraries.near(kept, fix.lat, fix.lng)?.let { HoldLibrary(it.pack) to it.name }
        }
        if (closed) return
        synchronized(lock) { flow.gymLibrary(got?.first, got?.second ?: "") }
        trace?.add("gym_library", "from" to how, "ms" to ms(t0), "holds" to got?.first?.size, "waited_s" to waited * 2)
    }
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    // full-size stills (StillCamera): as Settings has it, unless it failed here before; a capture carried on, as its photos are
    private val reopenedFull = reopen?.let { Reopen.record(runCatching { File(dir, "capture.json").readText() }.getOrNull())?.shots?.firstOrNull { it.kept }?.blob?.k }
        ?.let { maxOf(it.w, it.h) > FRAME_MOST }
    private var fullWanted = reopenedFull ?: (store.fullPhotos && store.fullPhotosFailed.isEmpty())
    // why stills were or weren't tried, for the camera's line in the log: "on", "off" (Settings), "blocked" (they failed
    // in an earlier capture: full_blocked says why), or "reopened" (as the capture's photos so far are)
    private val fullSaid = when {
        reopenedFull != null -> "reopened"
        !store.fullPhotos -> "off"
        store.fullPhotosFailed.isNotEmpty() -> "blocked"
        else -> "on"
    }
    private val fullBlocked = store.fullPhotosFailed.takeIf { fullSaid == "blocked" }
    @Volatile private var stills: StillCamera? = null
    @Volatile private var stillsOn = false      // photos are its stills, not ARCore's frames
    @Volatile private var startDue = false      // its camera is to be opened, once there's a texture for its picture
    @Volatile private var resumed = false
    @Volatile private var gotFrame = false
    @Volatile private var everStill = false               // a still has come: from then on a capture's photos are all stills, for one size
    private var stillFails = 0
    private var stillLight = 0                  // stills in a row with the exposure asked for (Exposure.still()) that came out too bright or too dark
    private var stillBias = 0.0
    /** A frame ARCore gave: when its picture was taken on the camera's clock, where the phone was, and how fast it was moving. */
    private class Seen(val atNs: Long, val pose: CameraPose, val tracking: Boolean, val speed: Double)
    private val seen = ArrayDeque<Seen>()       // the last few seconds' frames, for where a still between two of them was taken: drawing thread only
    private class Came(val still: Still, val asked: Long, val came: Long)
    private val came = java.util.concurrent.ConcurrentLinkedQueue<Came>()
    private val drawing = Any()                 // held while a frame is drawn: ARCore's session isn't closed under one (fullFailed())
    private val sounds = Sounds()
    private val dingKept = store.dingKept; private val tickSame = store.tickSame
    private var session: Session? = null
    private var installAsked = false
    private var background: Background? = null
    private var guideRenderer: GuideRenderer? = null
    private var markerRenderer: MarkerRenderer? = null
    private var featureRenderer: FeatureRenderer? = null
    private var cameraRenderer: CameraRenderer? = null
    private val modelView = FloatArray(16)
    private val view = FloatArray(16); private val proj = FloatArray(16); private val viewProj = FloatArray(16); private val mvp = FloatArray(16)
    private var width = 1; private var height = 1
    private var sensorOrientation = 90
    private val arSession = flow.arBase ?: ("a" + (System.nanoTime() % 100000))
    @Volatile private var pendingTap: FloatArray? = null

    /** How the screen is turned from the way the phone is naturally held, in quarter turns (Surface.ROTATION_*). */
    @Suppress("DEPRECATION")
    private fun rotation(): Int = activity.windowManager.defaultDisplay.rotation

    /** How far clockwise the camera's picture is turned to be shown upright on the screen as it is now. */
    private fun uprightDeg(): Int = ((sensorOrientation - rotation() * 90) % 360 + 360) % 360
    private var lastUi = 0.0
    private var frames = 0
    private val imu = ImuClock()        // the accelerometer's readings, lined up with the frames: drawing thread only
    private var clockSaid = 0
    private var clockUsed = 0.0
    private var exposure = UNKNOWN_EXPOSURE_S      // the shutter time last read: asked for now and then, as each asking holds something of ARCore's

    // ---- from the screen ---------------------------------------------------------------------------------------------
    /** Starts or carries on tracking. Returns why it can't, in words, or null. */
    fun resume(): String? {
        try {
            if (session == null) {
                if (ArCoreApk.getInstance().requestInstall(activity, !installAsked) == ArCoreApk.InstallStatus.INSTALL_REQUESTED) { installAsked = true; return null }
                var lent: Session? = null
                if (fullWanted) try {
                    val l = newSession(true)
                    try { stills = StillCamera(activity, l, { e, fields -> synchronized(lock) { flow.event(e, *fields) } }, ::fullFailed) }
                    catch (e: Exception) { runCatching { l.close() }; throw e }
                    stillsOn = true
                    lent = l
                } catch (e: Exception) {     // no session of that kind here, or no still worth having from this camera: ARCore's frames, as without
                    noFull(e.message ?: e.javaClass.simpleName)
                }
                val s = lent ?: newSession(false)
                val cfg = s.cameraConfig
                synchronized(lock) {
                    flow.event("camera", "device" to "${Build.MANUFACTURER} ${Build.MODEL}", "android" to Build.VERSION.SDK_INT, "app" to BuildInfo.APP,
                        "image" to "${cfg.imageSize.width}x${cfg.imageSize.height}", "texture" to "${cfg.textureSize.width}x${cfg.textureSize.height}",
                        "fps" to "${cfg.fpsRange.lower}-${cfg.fpsRange.upper}", "depth_sensor" to cfg.depthSensorUsage.name,
                        "depth" to s.isDepthModeSupported(Config.DepthMode.AUTOMATIC), "configs" to s.getSupportedCameraConfigs(CameraConfigFilter(s)).size,
                        "still" to stills?.size?.let { "${it.width}x${it.height}" }, "full_photos" to fullSaid, "full_blocked" to fullBlocked)
                    flow.trace("camera", "image" to "${cfg.imageSize.width}x${cfg.imageSize.height}", "fps" to "${cfg.fpsRange.lower}-${cfg.fpsRange.upper}")
                }
                sensorOrientation = runCatching {
                    (activity.getSystemService(Context.CAMERA_SERVICE) as CameraManager).getCameraCharacteristics(s.cameraConfig.cameraId).get(CameraCharacteristics.SENSOR_ORIENTATION)
                }.getOrNull() ?: 90
                session = s
            }
            resumed = true
            // lent to ARCore, the camera is opened from the drawing thread once there's a texture for its picture, and ARCore resumed on it
            if (stills != null) {
                startDue = true
                if (!gotFrame) main.postDelayed({ if (stills != null && resumed && !gotFrame) fullFailed("no picture came from the camera in ${NO_FRAME_MS / 1000} s") }, NO_FRAME_MS)
            } else session?.resume()
            synchronized(lock) { flow.trace("resume") }
            return null
        } catch (e: Exception) {
            synchronized(lock) { flow.event("start_failed", "what" to e.javaClass.simpleName, "message" to e.message) }
            return when (e.javaClass.simpleName) {
                "UnavailableDeviceNotCompatibleException" -> "This phone can't track its own position (it doesn't support ARCore), which guided capture needs."
                "UnavailableUserDeclinedInstallationException", "UnavailableArcoreNotInstalledException" -> "Guided capture needs Google Play Services for AR installed."
                "CameraNotAvailableException" -> "The camera is in use by something else."
                else -> "Couldn't start tracking: ${e.message ?: e.javaClass.simpleName}"
            }
        }
    }

    /** ARCore's session, set up as a capture wants it: on a camera this opens itself (`shared`, for StillCamera), or on ARCore's own. */
    private fun newSession(shared: Boolean): Session {
        val s = if (shared) Session(activity, EnumSet.of(Session.Feature.SHARED_CAMERA)) else Session(activity)
        // the largest picture ARCore will read out while it tracks
        s.getSupportedCameraConfigs(CameraConfigFilter(s)).maxByOrNull { it.imageSize.width.toLong() * it.imageSize.height }?.let { s.cameraConfig = it }
        s.configure(Config(s).apply {
            focusMode = Config.FocusMode.AUTO          // holds are photographed from well under a metre
            updateMode = Config.UpdateMode.BLOCKING    // a frame drawn for each the camera gives, and none twice
            planeFindingMode = Config.PlaneFindingMode.HORIZONTAL_AND_VERTICAL
            if (s.isDepthModeSupported(Config.DepthMode.AUTOMATIC)) depthMode = Config.DepthMode.AUTOMATIC     // taps then land on bare rock
        })
        return s
    }

    /** Full-size photos can't be had on this phone, and why: said in the log, and kept for Settings to say, so that the next capture doesn't try. */
    private fun noFull(why: String) {
        fullWanted = false
        stillsOn = false
        synchronized(lock) { flow.event("camera_shared_failed", "why" to why, "stills" to everStill); flow.trace("camera_shared_failed", "why" to why) }
        if (!everStill) store.fullPhotosFailed = why
    }

    /**
     * The camera lent to ARCore failed, or gave nothing (StillCamera's `failed`, on its thread; or no frame in
     * NO_FRAME_MS): the capture goes on with ARCore's own camera and its frames, on a new session, once this one is closed.
     */
    private fun fullFailed(why: String) {
        main.post {
            val st = stills ?: return@post
            val s = session
            noFull(why)
            stills = null; session = null; startDue = false
            synchronized(lock) { flow.say("Full-size photos didn't work here ($why): taking the camera's frames instead.") }
            // closing ARCore's session takes seconds, and a new one can't be had till it's done
            Thread({
                synchronized(drawing) {     // not under a frame being drawn with it
                    st.close()
                    runCatching { s?.close() }
                }
                main.post { if (!closed && resumed) resume()?.let { said -> synchronized(lock) { flow.say(said) } } }
            }, "camera-fallback").start()
        }
    }

    fun pause() {
        resumed = false
        startDue = false
        stills?.stop() ?: session?.pause()
        if (trace != null) { synchronized(lock) { flow.trace("pause") }; runCatching { worker.execute { writeTrace() } } }
    }

    /** Writes the owner's trace to its debug folder (Store.debugDir), for DebugSender to send once the capture's over. */
    private fun writeTrace() {
        val d = traceDir ?: return
        val text = synchronized(lock) { trace?.text() } ?: return
        runCatching {
            d.mkdirs()
            File(d, "info.json").writeText(kotlinx.serialization.json.buildJsonObject {
                put("name", kotlinx.serialization.json.JsonPrimitive(name)); put("mesh", kotlinx.serialization.json.JsonPrimitive(plan?.mesh))
                put("gym", kotlinx.serialization.json.JsonPrimitive(gymOn)); put("started", kotlinx.serialization.json.JsonPrimitive(traceStarted))
            }.toString())
            File(d, Trace.FILE + ".partial").writeText(text)
            File(d, Trace.FILE + ".partial").renameTo(File(d, Trace.FILE))
            // and the log and the points tracked, which a capture left with no photos kept would otherwise lose
            val (log, points) = synchronized(lock) { flow.logText() to flow.points() }
            for ((file, bytes) in listOf("capture-log.jsonl" to log.encodeToByteArray(), "points.bin" to points)) {
                File(d, "$file.partial").writeBytes(bytes)
                File(d, "$file.partial").renameTo(File(d, file))
            }
        }
    }
    /** Says in the owner's trace that the capture was left with nothing kept: its debug files stay, though the capture goes. */
    fun left() = synchronized(lock) { flow.event("left"); flow.trace("left") }

    /** Lets the camera go. Closing ARCore's session takes seconds, so it's done after the photos still being saved, off the main thread. */
    fun close() {
        closed = true
        val s = session; val st = stills
        session = null; stills = null
        worker.execute { st?.close(); s?.close(); sounds.release() }
        worker.shutdown()
        locating.forEach { it.shutdown() }
    }

    fun tap(x: Float, y: Float) { pendingTap = floatArrayOf(x, y) }     // met with the world on the drawing thread, in its next frame

    // the small model turned, zoomed and moved by fingers, as the site's viewer does a mesh: on the drawing thread too,
    // where the screen's rays are known
    private val gestures = java.util.concurrent.ConcurrentLinkedQueue<() -> Unit>()
    fun modelShown() = synchronized(lock) { flow.modelShown }
    /** One finger dragged by dx, dy pixels: a drag the screen's height is a whole turn. */
    fun orbit(dx: Float, dy: Float) { gestures.add { if (height > 0) flow.orbitGhost(360.0 * dx / height, 360.0 * dy / height) } }
    fun zoom(factor: Float, x: Float, y: Float) { gestures.add { val (from, along) = ray(x, y); flow.zoomGhost(factor.toDouble(), from, along) } }
    /** Two fingers whose middle moved from x0, y0 to x1, y1. */
    fun pan(x0: Float, y0: Float, x1: Float, y1: Float) { gestures.add { val (from, now) = ray(x1, y1); flow.panGhost(from, ray(x0, y0).second, now) } }
    fun skipLevel() = synchronized(lock) { flow.skipLevel() }
    fun skipWarning(): String = synchronized(lock) { flow.skipWarning() }
    fun looser() = synchronized(lock) { flow.looser() }
    fun stricter() = synchronized(lock) { flow.stricter() }
    fun turnAgain() = synchronized(lock) { flow.turnAgain() }
    fun dismissDownNote() = synchronized(lock) { flow.dismissDownNote() }
    fun shutter() = synchronized(lock) { flow.shutter() }
    fun setAuto(on: Boolean) = synchronized(lock) { flow.setAuto(on) }
    fun skip() = synchronized(lock) { flow.skip() }
    fun toggleMarking() = synchronized(lock) { flow.toggleMarking() }
    fun unmark() = synchronized(lock) { flow.unmark() }
    fun gymTap(mode: String) = synchronized(lock) { flow.gymTap(mode) }
    fun gymWider() = synchronized(lock) { flow.gymWider() }
    fun gymNarrower() = synchronized(lock) { flow.gymNarrower() }
    fun gymFinder(f: String) = synchronized(lock) { flow.gymFinder(f) }
    fun gymOthers(on: Boolean) = synchronized(lock) { flow.gymOthers(on) }
    fun gymNewOnly(on: Boolean) { store.gymNewOnly = on; synchronized(lock) { flow.gymNewOnly(on) } }
    fun gymToCheck() = synchronized(lock) { flow.gymToCheck() }
    fun gymCheck(keep: Collection<String>?, reject: Collection<String>?) = synchronized(lock) { flow.gymCheck(keep, reject) }
    fun toggleWide() = synchronized(lock) { flow.toggleWide() }
    fun toggleCard() = synchronized(lock) { flow.toggleCard() }
    val sceneryOn: Boolean get() = flow.sceneryOn
    fun startScenery() = synchronized(lock) { flow.startScenery()?.let { flow.say(it) } }
    fun endScenery() = synchronized(lock) { flow.endScenery() }
    fun resizeWalk(wider: Boolean) = synchronized(lock) { flow.resizeWalk(wider) }
    fun more(yes: Boolean) = synchronized(lock) { flow.more(yes) }
    fun turnGhost(degrees: Double) = synchronized(lock) { flow.turnGhost(degrees) }
    fun bringGhost() = synchronized(lock) { flow.bringGhost() }
    fun confirmFit() = synchronized(lock) { flow.confirmFit() }
    fun restartAlign() = synchronized(lock) { flow.restartAlign() }
    fun addSpot() = synchronized(lock) { flow.addSpot() }
    fun blockSide() = synchronized(lock) { flow.blockSide() }

    /** Writes the capture's record and what's to upload beside its photos: after each photo kept, so that one cut short isn't lost. */
    private fun save(last: Boolean = false): Int = synchronized(lock) {
        core.place = sensors.placed()
        File(dir, "capture.json").writeText(core.record(System.currentTimeMillis() / 1000.0).json())
        File(dir, "capture-log.jsonl").writeText(flow.logText())
        // and the points ARCore tracked, for whatever places the photos on the server: now and then, and at the end
        if (last || core.shotCount % 8 == 1) File(dir, "points.bin").writeBytes(flow.points())
        store.saveUpload(id, (store.upload(id) ?: Store.Upload(name = name)).copy(name = name, mesh = plan?.mesh, photos = core.shotCount, splat = flow.splat))     // a capture carried on keeps its project
        core.shotCount
    }

    /** Ends the capture. Returns how many photos were kept. */
    fun finish(): Int = save(last = true).also { synchronized(lock) { flow.trace("end", "photos" to it) }; writeTrace() }

    // ---- drawing, on the GL thread -----------------------------------------------------------------------------------
    override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) {
        GLES20.glClearColor(0.05f, 0.05f, 0.05f, 1f)
        background = Background()
        guideRenderer = guide?.let { GuideRenderer(it) }
        markerRenderer = MarkerRenderer()
        cameraRenderer = CameraRenderer()
        featureRenderer = if (flow.seeLocate) runCatching { FeatureRenderer(activity.resources.displayMetrics.density) }.getOrNull() else null     // the owner's alone: never what stops a capture
    }

    override fun onSurfaceChanged(gl: GL10?, w: Int, h: Int) {
        width = w; height = h
        GLES20.glViewport(0, 0, w, h)
        session?.setDisplayGeometry(rotation(), w, h)
    }

    override fun onDrawFrame(gl: GL10?) = synchronized(drawing) { draw() }

    private fun draw() {
        GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT or GLES20.GL_DEPTH_BUFFER_BIT)
        val s = session ?: return
        val bg = background ?: return
        val st = stills
        if (st != null) {
            if (startDue) { startDue = false; runCatching { s.setCameraTextureName(bg.texture) }; st.start() }
            if (!st.active) return      // its camera is still opening: ARCore has nothing yet
        }
        val frame = try { s.setCameraTextureName(bg.texture); s.setDisplayGeometry(rotation(), width, height); s.update() } catch (e: Exception) { return }
        if (frame.timestamp != 0L) gotFrame = true
        bg.draw(frame)
        val camera = frame.camera
        val tracking = camera.trackingState == TrackingState.TRACKING
        val now = sensors.now()
        val pose = corePose(camera)
        // what the flow is shown is the photo's picture: a still's, where photos are stills (taller than a frame, and larger)
        val full = st != null && stillsOn
        val shown = if (full) pose.copy(lens = pose.lens.recut(st!!.size.width, st.size.height)) else pose
        val tap = pendingTap
        pendingTap = null
        if (tracking) {
            camera.getViewMatrix(view, 0)
            camera.getProjectionMatrix(proj, 0, 0.05f, 100f)
            Matrix.multiplyMM(viewProj, 0, proj, 0, view, 0)
            collect(frame)
        }
        if (frames++ % 10 == 0) runCatching { frame.imageMetadata.getLong(ImageMetadata.SENSOR_EXPOSURE_TIME) / 1e9 }.getOrNull()?.takeIf { it > 0 }?.let { exposure = it }
        val exposure = exposure
        // the accelerometer and the gyroscope as they read when this frame's picture was taken, not as they read now: a
        // frame is about 0.18 s old by here (a Pixel 6), and a photo is this frame, so a tap on Take jolts the phone after it
        sensors.drain(imu)
        val shotAt = runCatching { frame.androidCameraTimestamp / 1e9 }.getOrNull()?.takeIf { kotlin.math.abs(it - now) < 1.0 } ?: now
        val clocked = if (tracking) imu.frame(shotAt, pose.rot) else null
        val accel = imu.accelAt(shotAt) ?: sensors.accel
        val gyro = (imu.gyroAt(shotAt) ?: sensors.gyro)?.norm ?: 0.0
        val out = synchronized(lock) {
            // the first few tries, and then each time what's used changes: not a line every two seconds
            clocked?.takeIf { clockSaid++ < 5 || kotlin.math.abs(it.usedS - clockUsed) > 0.002 }?.let { clockUsed = it.usedS; flow.event("imu_clock", "offset_s" to it.offsetS, "fit_rad_s" to it.fitRadS, "motion_rad_s" to it.motionRadS, "taken" to it.taken,
                "used_s" to it.usedS, "newest_after_s" to it.lagS, "frame_age_s" to now - shotAt) }
            if (tap != null && tracking) { val (from, along) = ray(tap[0], tap[1]); flow.tap(from, along, if (gymOn) ({ picture(frame, pose) }) else null) { hit(frame, tap) } }
            while (true) { val g = gestures.poll() ?: break; if (tracking) g() }
            // the slow half of tightening the fit holds no lock: frames go on being drawn meanwhile
            flow.refineDue(now)?.let { work -> worker.execute { val t0 = System.nanoTime(); val found = flow.tighter(work)
                synchronized(lock) { flow.trace("refine", "ms" to ms(t0), "points" to work.points.size, "found" to (found != null), "matched" to found?.matched, "rms_m" to found?.rmsM); flow.tightened(work, found) } } }
            flow.frame(shown, tracking, gyro, if (full) st!!.shutter(exposure) else exposure, now, uprightDeg(), accel, sensorOrientation).also {
                if (full) { seen.addLast(Seen(runCatching { frame.androidCameraTimestamp }.getOrDefault(0L), pose, tracking, flow.speedNow())); while (seen.size > SEEN_FRAMES) seen.removeFirst() }
            }
        }
        if (st != null) settle(st, now)
        out.levels?.let { guideRenderer?.setLevels(it) }
        out.guide?.let { fit ->
            Matrix.multiplyMM(mvp, 0, viewProj, 0, fit.matrix(), 0)
            guideRenderer?.draw(mvp, out.alpha, out.solid)
        }
        if (tracking) out.cameras?.let { cameraRenderer?.draw(it, viewProj) }
        markerRenderer?.draw(out.markers, viewProj, height * proj[5], plan)       // a metre across at a metre off, in pixels
        out.seen?.let { seen ->
            val on = out.guide?.let { fit -> modelView.also { Matrix.multiplyMM(it, 0, view, 0, fit.matrix(), 0) } }
            featureRenderer?.draw(seen, view, on, proj, out.solid, out.lines)
        }
        if (out.tick && tickSame) sounds.tick()
        if (out.shoot) { if (full) askStill(st!!, exposure) else takeStill(frame, pose, exposure, gyro, now) }
        else out.grab?.let { if (it == "locate") locateGrab(frame, pose) else grabFrame(frame, pose, exposure, gyro, now, it) }
        if (now - lastUi > 0.12) { lastUi = now; main.post { onUi(out.ui) } }
    }

    private fun corePose(camera: com.google.ar.core.Camera): CameraPose {
        val p = camera.pose
        val q = p.rotationQuaternion       // x, y, z, w
        val k = camera.imageIntrinsics
        val f = k.focalLength; val c = k.principalPoint; val d = k.imageDimensions
        return CameraPose.fromGl(Vec3(p.tx().toDouble(), p.ty().toDouble(), p.tz().toDouble()), Quat(q[3].toDouble(), q[0].toDouble(), q[1].toDouble(), q[2].toDouble()),
            Lens(f[0].toDouble(), f[1].toDouble(), c[0].toDouble(), c[1].toDouble(), d[0], d[1]))
    }

    /** Where a tap on the screen meets the world, by ARCore: on a plane it's found, a point it tracks, or its depth map. */
    private fun hit(frame: Frame, tap: FloatArray): Vec3? {
        for (h in frame.hitTest(tap[0], tap[1])) {
            val t = h.trackable
            val ok = (t is Plane && t.isPoseInPolygon(h.hitPose)) || t is Point || t is DepthPoint
            if (ok) return h.hitPose.let { Vec3(it.tx().toDouble(), it.ty().toDouble(), it.tz().toDouble()) }
        }
        return null
    }

    /** The camera's picture now, small and in colour, upright as a photo is stored, with the camera as that picture has it: for a tap on a gym climb's hold. */
    private fun picture(frame: Frame, pose: CameraPose): Pair<Picture, CameraPose>? {
        val image: Image = try { frame.acquireCameraImage() } catch (e: Exception) { return null }
        val w = image.width; val h = image.height
        val nv21 = try { toNv21(image) } finally { image.close() }
        val turn = Axes.uprightTurn(Axes.downInImage(pose), uprightDeg())
        return Picture.ofYuv(nv21, w, nv21, w * h, w, w, h, vFirst = true, turn = turn) to pose.turned(turn)
    }

    /** The ray a point of the screen looks along, in the world. */
    private fun ray(x: Float, y: Float): Pair<Vec3, Vec3> {
        val inv = FloatArray(16)
        Matrix.invertM(inv, 0, viewProj, 0)
        fun unproject(z: Float): Vec3 {
            val v = floatArrayOf(2 * x / width - 1, 1 - 2 * y / height, z, 1f); val o = FloatArray(4)
            Matrix.multiplyMV(o, 0, inv, 0, v, 0)
            return Vec3((o[0] / o[3]).toDouble(), (o[1] / o[3]).toDouble(), (o[2] / o[3]).toDouble())
        }
        val near = unproject(-1f); val far = unproject(1f)
        return near to (far - near).unit()
    }

    /** Hands the points ARCore tracks to the flow: for tightening the mesh's fit against, and to send with the capture. */
    private fun collect(frame: Frame) {
        runCatching {
            frame.acquirePointCloud().use { pc ->
                val b = pc.points
                synchronized(lock) {
                    var n = 0
                    while (b.remaining() >= 4) {
                        val x = b.get(); val y = b.get(); val z = b.get(); val conf = b.get()
                        if (conf >= 0.3f) { flow.addPoint(x.toDouble(), y.toDouble(), z.toDouble()); n++ }
                    }
                    flow.tracked(n)
                }
            }
        }
    }

    // ---- a photo -----------------------------------------------------------------------------------------------------
    private fun takeStill(frame: Frame, pose: CameraPose, exposure: Double, gyro: Double, now: Double) {
        val g0 = System.nanoTime()
        val speed = synchronized(lock) { flow.speedNow() }      // as of this frame, which is the photo
        val image: Image = try { frame.acquireCameraImage() } catch (e: Exception) {
            synchronized(lock) { flow.noShot(if (e is NotYetAvailableException) null else "The camera gave no picture: ${e.message}") }
            return
        }
        val acquireMs = ms(g0)
        val w = image.width; val h = image.height
        val nv21 = try { toNv21(image) } finally { image.close() }
        val copyMs = ms(g0) - acquireMs
        val sample = sensors.sample()
        val meta = runCatching { frame.imageMetadata }.getOrNull()
        val shutter = meta?.let { m -> runCatching { m.getLong(ImageMetadata.SENSOR_EXPOSURE_TIME) / 1e9 }.getOrNull() }?.takeIf { it > 0 }?.also { this.exposure = it } ?: exposure
        val iso = meta?.let { m -> runCatching { m.getInt(ImageMetadata.SENSOR_SENSITIVITY).toDouble() }.getOrNull() }
        val focus = meta?.let { m -> runCatching { m.getFloat(ImageMetadata.LENS_FOCUS_DISTANCE).toDouble() }.getOrNull() }?.takeIf { it > 0 }?.let { 1 / it }
        // for the log: how long the sensor says it took to read this picture out, top line to bottom (a phone turning
        // meanwhile bends it: Steadiness.turnRadS), and whether its lens and its picture were being held steady (0 is off)
        val readoutMs = meta?.let { m -> runCatching { m.getLong(ImageMetadata.SENSOR_ROLLING_SHUTTER_SKEW) / 1e6 }.getOrNull() }
        fun mode(key: Int) = meta?.let { m -> runCatching { m.getByte(key).toInt() }.recoverCatching { m.getInt(key) }.getOrNull() }
        val ois = mode(ImageMetadata.LENS_OPTICAL_STABILIZATION_MODE); val eis = mode(ImageMetadata.CONTROL_VIDEO_STABILIZATION_MODE)
        val upright = uprightDeg()
        val unix = System.currentTimeMillis() / 1000.0
        val grabMs = ms(g0)     // on the drawing thread: a frame held up this long
        val queued = System.nanoTime()
        worker.execute {
            develop(nv21, w, h, pose, true, sample, shutter, iso, focus, gyro, speed, now, unix, upright, g0, queued,
                listOf("grab_ms" to grabMs, "acquire_ms" to acquireMs, "copy_ms" to copyMs), listOf("readout_ms" to readoutMs, "ois" to ois, "eis" to eis))
        }
    }

    /**
     * Judges a photo and, if it's kept, stores it: on the worker's thread, for a frame of ARCore's or a still alike.
     * @param nv21 its pixels as the sensor read them out, w by h; `pose` the camera for that picture
     * @param cost what it took so far, for the owner's trace and the log; `more` what else the log's line is to say of it
     * @return what the flow made of it, or null if it couldn't be judged
     */
    private fun develop(nv21: ByteArray, w: Int, h: Int, pose: CameraPose, tracking: Boolean, sample: sh.boulderme.core.SensorSample, shutter: Double, iso: Double?,
                        focus: Double?, gyro: Double, speed: Double, now: Double, unix: Double, upright: Int, g0: Long, queued: Long,
                        cost: List<Pair<String, Any?>>, more: List<Pair<String, Any?>>): sh.boulderme.core.ShotOut? {
            try {
                val took = if (trace != null) LinkedHashMap<String, Any?>() else null
                var at = System.nanoTime()
                cost.forEach { took?.set(it.first, it.second) }; took?.set("queue_ms", (at - queued) / 1e6)
                fun step(name: String) { if (took != null) { val n = System.nanoTime(); took[name] = (n - at) / 1e6; at = n } }
                val stats = Quality.imageStats(nv21, w, h, w)       // NV21 starts with its brightness, a byte a pixel
                step("stats_ms")
                // stored upright (the sensor reads its picture out on its side), with the camera and its lens as that picture has them
                val turn = Axes.uprightTurn(Axes.downInImage(pose), upright)
                val stored = pose.turned(turn)
                val features = runCatching { Features.of(nv21, w, h, w, turn) }.getOrNull()     // for a warning if it won't match the photos near it
                step("features_ms")
                // a gym climb's: its patches of one colour (A), and those within the holds the model finds (B), to find the climb's holds in
                val pic = if (gymOn) runCatching { Picture.ofYuv(nv21, w, nv21, w * h, w, w, h, vFirst = true, turn = turn) }.getOrNull() else null
                if (gymOn) step("picture_ms")
                val blobs = pic?.let { runCatching { Blobs.find(it) }.getOrNull() }
                if (gymOn) { step("colour_ms"); took?.set("colour_found", blobs != null) }
                val modelBlobs = pic?.let { p -> holdFinder?.let { HoldModel.blobs(p, it) } }
                if (gymOn && holdFinder != null) { step("model_ms"); took?.set("model_found", modelBlobs != null) }
                val out = synchronized(lock) { flow.shot(ShotIn(stored, sample, stats, shutter, iso, focus, tracking, arSession, now, unix, sensorOrientation, gyro, turn,
                    features = features, blobs = blobs, modelBlobs = modelBlobs, speedMS = speed)) }
                step("judge_ms")
                if (out.kept) {
                    if (dingKept) sounds.ding()
                    val file = File(File(dir, "photos"), out.record.name)
                    val pixels = turnNv21(nv21, w, h, turn)
                    val (sw, sh) = if (turn == 90 || turn == 270) h to w else w to h
                    FileOutputStream(file).use { YuvImage(pixels, ImageFormat.NV21, sw, sh, null).compressToJpeg(Rect(0, 0, sw, sh), 93, it) }
                    step("jpeg_ms")
                    writeExif(file, out.userComment, sample, stored.lens, unix)
                    step("exif_ms")
                    save()
                    step("save_ms")
                }
                // what a photo cost the drawing thread (a frame held up that long), and all of it: in every capture's log
                synchronized(lock) { flow.event("photo_ms", "name" to out.record.name, *cost.toTypedArray(), "total_ms" to ms(g0), "size" to "${w}x$h", *more.toTypedArray()) }
                if (took != null) synchronized(lock) { flow.trace("photo", "name" to out.record.name, "kept" to out.kept, "size" to "${w}x$h", "total_ms" to ms(g0), *took.toList().toTypedArray()) }
                return out
            } catch (e: Exception) {
                synchronized(lock) { flow.say("A photo couldn't be saved: ${e.message}") }
                return null
            }
    }

    // ---- a photo that's a full-size still (StillCamera) --------------------------------------------------------------
    /** Asks the camera for a still: it comes a moment later, on the camera's thread, and settle() places it. */
    private fun askStill(st: StillCamera, exposure: Double) {
        val asked = System.nanoTime()
        stillBias = Exposure.bias(stillBias, st.exposureS ?: exposure, told = false)     // ARCore's frames are exposed as the camera chooses
        st.shoot(stillBias) { still ->
            if (still != null) { came.add(Came(still, asked, System.nanoTime())); return@shoot }
            val off = synchronized(lock) {
                flow.noShot("The camera gave no full-size picture.")
                // none has ever come: this capture's photos are ARCore's frames after all (one that has, and a capture stays with stills, for one size)
                (!everStill && ++stillFails >= STILL_TRIES).also { if (it) { flow.event("stills_off", "tries" to stillFails); flow.say("Full-size photos didn't come: taking the camera's frames instead.") } }
            }
            if (off) { stillsOn = false; store.fullPhotosFailed = "the camera gave no full-size picture" }
        }
    }

    /**
     * Places each still that has come, once ARCore has given a frame from after it (the still is a picture between two
     * of ARCore's), and hands it to the worker: on the drawing thread, where the frames and the motion sensors'
     * history are.
     */
    private fun settle(st: StillCamera, now: Double) {
        while (true) {
            val c = came.peek() ?: return
            val newest = seen.lastOrNull()
            if ((newest == null || newest.atNs < c.still.atNs) && System.nanoTime() - c.came < FRAME_WAIT_NS) return
            came.poll()
            val after = seen.firstOrNull { it.atNs >= c.still.atNs }
            val before = seen.lastOrNull { it.atNs < c.still.atNs }
            // between the two frames either side of it, if it's neither's; else the nearer one's, if that's near
            val (at, tracking, how) = when {
                after != null && after.atNs == c.still.atNs -> Triple(after.pose, after.tracking, "frame")
                after != null && before != null && after.atNs - before.atNs < NEAR_NS ->
                    Triple(before.pose.towards(after.pose, (c.still.atNs - before.atNs).toDouble() / (after.atNs - before.atNs)), before.tracking && after.tracking, "between")
                else -> (listOfNotNull(before, after).minByOrNull { kotlin.math.abs(it.atNs - c.still.atNs) }?.takeIf { kotlin.math.abs(it.atNs - c.still.atNs) < NEAR_NS })
                    ?.let { Triple(it.pose, it.tracking, "near") } ?: Triple(seen.lastOrNull()?.pose, false, "none")
            }
            if (at == null) { synchronized(lock) { flow.noShot("The camera's picture couldn't be placed.") }; continue }
            val speed = (after ?: before)?.speed ?: 0.0
            val gyro = (imu.gyroAt(c.still.atNs / 1e9) ?: sensors.gyro)?.norm ?: 0.0
            val pose = at.copy(lens = at.lens.recut(st.size.width, st.size.height))
            val sample = sensors.sample()
            val upright = uprightDeg()
            val unix = System.currentTimeMillis() / 1000.0
            val queued = System.nanoTime()
            val still = c.still
            worker.execute {
                val g0 = c.asked
                val (nv21, w, h) = try { jpegNv21(still.jpeg) } catch (e: Throwable) {       // out of memory, too
                    synchronized(lock) { flow.noShot("The camera's picture couldn't be read: ${e.message ?: e.javaClass.simpleName}") }
                    return@execute
                }
                val out = develop(nv21, w, h, pose, tracking, sample, still.exposureS ?: exposure, still.iso, still.focusM, gyro, speed, now, unix, upright, g0, queued,
                    listOf("wait_ms" to (c.came - c.asked) / 1e6, "placed" to how, "decode_ms" to ms(queued)),
                    listOf("readout_ms" to still.readoutMs, "ois" to still.ois, "exp_s" to still.exposureS, "iso" to still.iso, "set" to still.set, "bias_ev" to still.biasEv, "white" to still.white))
                    ?: return@execute
                everStill = true
                // the first one kept sets the white balance for the rest
                if (out.kept && !still.white && st.keepWhite(still)) synchronized(lock) { flow.event("white_kept", "name" to out.record.name) }
                // an exposure asked for that keeps coming out wrong is left to the camera
                if (still.set) {
                    if (out.why.any { "too bright" in it || "too dark" in it }) {
                        if (++stillLight >= STILL_TRIES && st.setExposure) { st.setExposure = false; synchronized(lock) { flow.event("still_exposure_auto", "after" to stillLight) } }
                    } else stillLight = 0
                }
            }
        }
    }

    /** A JPEG's pixels as NV21 (its brightness, then its colour in pairs of bytes to four pixels, V first), full range as a JPEG's are. */
    private fun jpegNv21(jpeg: ByteArray): Triple<ByteArray, Int, Int> {
        val bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size, BitmapFactory.Options().apply { inPreferredConfig = Bitmap.Config.ARGB_8888 })
            ?: error("not a picture")
        try {
            val w = bitmap.width and 1.inv(); val h = bitmap.height and 1.inv()
            val out = ByteArray(w * h * 3 / 2)
            val rows = 32
            val px = IntArray(w * rows)     // a few rows at a time: all of it at once is 50 MB
            var y = 0
            while (y < h) {
                val n = minOf(rows, h - y)
                bitmap.getPixels(px, 0, w, 0, y, w, n)
                for (r in 0 until n) {
                    val row = y + r
                    var i = r * w; var o = row * w
                    val even = row and 1 == 0
                    var c = w * h + (row / 2) * w
                    for (x in 0 until w) {
                        val p = px[i++]
                        val red = (p shr 16) and 0xff; val green = (p shr 8) and 0xff; val blue = p and 0xff
                        out[o++] = ((77 * red + 150 * green + 29 * blue + 128) shr 8).toByte()
                        if (even && x and 1 == 0) {
                            out[c++] = (((128 * red - 107 * green - 21 * blue + 128) shr 8) + 128).toByte()
                            out[c++] = (((-43 * red - 85 * green + 128 * blue + 128) shr 8) + 128).toByte()
                        }
                    }
                }
                y += n
            }
            return Triple(out, w, h)
        } finally { bitmap.recycle() }
    }

    /**
     * Keeps the frame the tracking has now for the scenery round the rock (CaptureFlow's grab): stored upright as a photo
     * is, in the capture's scenery/, never with its photos.
     */
    private fun grabFrame(frame: Frame, pose: CameraPose, exposure: Double, gyro: Double, now: Double, kind: String) {
        val image: Image = try { frame.acquireCameraImage() } catch (e: Exception) {
            synchronized(lock) { flow.noGrab(e.javaClass.simpleName) }
            return
        }
        val w = image.width; val h = image.height
        val nv21 = try { toNv21(image) } finally { image.close() }
        val upright = uprightDeg()
        val unix = System.currentTimeMillis() / 1000.0
        worker.execute {
            try {
                val stats = Quality.imageStats(nv21, w, h, w)
                val turn = Axes.uprightTurn(Axes.downInImage(pose), upright)
                val stored = pose.turned(turn)
                val shot = synchronized(lock) { flow.scenery(kind, stored, now, arSession, turn, stats, gyro, exposure) }
                if (shot.hand && dingKept) sounds.ding()
                val folder = File(dir, "scenery").apply { mkdirs() }
                val file = File(folder, shot.name)
                val pixels = turnNv21(nv21, w, h, turn)
                val (sw, sh) = if (turn == 90 || turn == 270) h to w else w to h
                FileOutputStream(file).use { YuvImage(pixels, ImageFormat.NV21, sw, sh, null).compressToJpeg(Rect(0, 0, sw, sh), SCENERY_QUALITY, it) }
                ExifInterface(file).apply {
                    setAttribute(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL.toString())
                    setAttribute(ExifInterface.TAG_MAKE, Build.MANUFACTURER); setAttribute(ExifInterface.TAG_MODEL, Build.MODEL)
                    setAttribute(ExifInterface.TAG_DATETIME_ORIGINAL, java.text.SimpleDateFormat("yyyy:MM:dd HH:mm:ss", java.util.Locale.US).format(java.util.Date((unix * 1000).toLong())))
                    saveAttributes()
                }
                if (kind == "walk" && synchronized(lock) { flow.session.sceneryCount } % 20 == 1) save()
            } catch (e: Exception) {
                // said, as a photo that couldn't be saved is: a walk goes on as long as its walker does, and on a phone
                // with no room left it went on with nothing kept
                synchronized(lock) { flow.noGrab("${e.javaClass.simpleName}: ${e.message}"); flow.say("A frame of the scenery couldn't be saved: ${e.message}") }
            }
        }
    }

    /** Hands the frame the tracking has now to each Locator that isn't busy with another (CaptureFlow.locateFrame()). */
    private fun locateGrab(frame: Frame, pose: CameraPose) {
        val g0 = System.nanoTime()
        val image: Image = try { frame.acquireCameraImage() } catch (e: Exception) {
            synchronized(lock) { flow.noGrab(e.javaClass.simpleName) }
            return
        }
        val w = image.width; val h = image.height
        val grey = try {
            val y = image.planes[0]; val buf = y.buffer; val stride = y.rowStride
            ByteArray(w * h).also { out -> for (r in 0 until h) { buf.position(r * stride); buf.get(out, r * w, w) } }
        } finally { image.close() }
        val (small, sw, sh) = PhoneLocate.shrink(grey, w, h)
        val f = synchronized(lock) { flow.locateFrame(small, sw, sh, pose).also { flow.trace("locate_grab", "id" to it.id, "grab_ms" to ms(g0), "size" to "${sw}x$sh") } }
        val p = plan ?: return
        for ((i, named) in locators.withIndex()) {
            if (!locBusy[i].compareAndSet(false, true)) { if (trace != null) synchronized(lock) { flow.trace("locate_busy", "by" to named.first, "id" to f.id) }; continue }
            val queued = System.nanoTime()
            locating[i].execute {
                val began = System.nanoTime()
                Locate.start(named.second, p, listOf(f)) { found ->
                    val took = (named.second as? TimedLocator)?.took?.takeIf { trace != null }
                    val seen = (named.second as? SeeingLocator)?.takeIf { it.see }?.seen?.firstOrNull { it.id == f.id }
                    locBusy[i].set(false)
                    synchronized(lock) {
                        seen?.let { flow.locateSeen(it) }
                        flow.trace("locate", "by" to named.first, "id" to f.id, "wait_ms" to (began - queued) / 1e6, "ms" to ms(began), "placed" to found.size,
                            "inliers" to found.map { it.inliers }, "rms_px" to found.map { it.rmsPx }, "took" to took)
                        flow.located(found, named.first)
                    }
                }
            }
        }
    }

    /** NV21 pixels w wide and h high, turned clockwise by a quarter (90), a half or three quarters: then h wide and w high, for a quarter. */
    private fun turnNv21(src: ByteArray, w: Int, h: Int, deg: Int): ByteArray {
        if (deg != 90 && deg != 180 && deg != 270) return src
        val out = ByteArray(src.size)
        val nw = if (deg == 180) w else h
        val cw = w / 2; val ch = h / 2; val ncw = nw / 2
        val chroma = w * h      // where the colour starts: pairs of bytes, one pair to four pixels
        when (deg) {
            90 -> {     // (x, y) goes to (h - 1 - y, x)
                for (y in 0 until h) { val nx = h - 1 - y; var from = y * w; for (x in 0 until w) out[x * nw + nx] = src[from++] }
                for (y in 0 until ch) { val nx = ch - 1 - y; var from = chroma + y * cw * 2; for (x in 0 until cw) { val to = chroma + (x * ncw + nx) * 2; out[to] = src[from++]; out[to + 1] = src[from++] } }
            }
            180 -> {    // (x, y) goes to (w - 1 - x, h - 1 - y)
                for (i in 0 until w * h) out[w * h - 1 - i] = src[i]
                val pairs = cw * ch
                for (i in 0 until pairs) { val to = chroma + (pairs - 1 - i) * 2; out[to] = src[chroma + i * 2]; out[to + 1] = src[chroma + i * 2 + 1] }
            }
            else -> {   // (x, y) goes to (y, w - 1 - x)
                for (y in 0 until h) { var from = y * w; for (x in 0 until w) out[(w - 1 - x) * nw + y] = src[from++] }
                for (y in 0 until ch) { var from = chroma + y * cw * 2; for (x in 0 until cw) { val to = chroma + ((cw - 1 - x) * ncw + y) * 2; out[to] = src[from++]; out[to + 1] = src[from++] } }
            }
        }
        return out
    }

    private fun toNv21(image: Image): ByteArray {
        val w = image.width; val h = image.height
        val out = ByteArray(w * h * 3 / 2)
        val y = image.planes[0]; val u = image.planes[1]; val v = image.planes[2]
        val yb = y.buffer
        for (row in 0 until h) { yb.position(row * y.rowStride); yb.get(out, row * w, w) }
        // each colour plane read out whole, then woven from the copies: a read of the buffer a pixel was what held a
        // frame up for most of the 0.4 s a photo's grab took
        val ub = u.buffer; val vb = v.buffer
        ub.position(0); vb.position(0)
        val ua = ByteArray(ub.remaining()); val va = ByteArray(vb.remaining())
        ub.get(ua); vb.get(va)
        var at = w * h
        for (row in 0 until h / 2) {
            var ui = row * u.rowStride; var vi = row * v.rowStride
            for (col in 0 until w / 2) {
                out[at++] = va[vi]; out[at++] = ua[ui]
                ui += u.pixelStride; vi += v.pixelStride
            }
        }
        return out
    }

    private fun writeExif(file: File, comment: String, s: sh.boulderme.core.SensorSample, lens: Lens, unix: Double) {
        val exif = ExifInterface(file)
        exif.setAttribute(ExifInterface.TAG_USER_COMMENT, comment)
        exif.setAttribute(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL.toString())     // its pixels are upright as stored
        exif.setAttribute(ExifInterface.TAG_MAKE, Build.MANUFACTURER); exif.setAttribute(ExifInterface.TAG_MODEL, Build.MODEL)
        exif.setAttribute(ExifInterface.TAG_SOFTWARE, "BoulderMesh ${BuildInfo.VERSION}")
        exif.setAttribute(ExifInterface.TAG_FOCAL_LENGTH_IN_35MM_FILM, Math.round(lens.fx / maxOf(lens.w, lens.h) * 36.0).toString())
        exif.setAttribute(ExifInterface.TAG_DATETIME_ORIGINAL, java.text.SimpleDateFormat("yyyy:MM:dd HH:mm:ss", java.util.Locale.US).format(java.util.Date((unix * 1000).toLong())))
        s.gps?.let { g ->
            exif.setLatLong(g.lat, g.lng)
            g.alt?.let { exif.setAltitude(it) }
            exif.setAttribute(ExifInterface.TAG_GPS_H_POSITIONING_ERROR, "${Math.round(g.accM * 100)}/100")
        }
        s.headingDeg?.let {
            exif.setAttribute(ExifInterface.TAG_GPS_IMG_DIRECTION, "${Math.round(it * 100)}/100")
            exif.setAttribute(ExifInterface.TAG_GPS_IMG_DIRECTION_REF, "T")
        }
        exif.saveAttributes()
    }

    /** Milliseconds since a System.nanoTime(). */
    private fun ms(from: Long): Double = (System.nanoTime() - from) / 1e6

    companion object {
        const val SCENERY_QUALITY = 85     // JPEG quality of the scenery's frames: a backdrop, not the rock
        const val UNKNOWN_EXPOSURE_S = 1.0 / 120     // until the camera says: about the longest it uses out of doors in daylight
        const val FRAME_MOST = 2000         // a photo with a side longer than this is a still, not one of ARCore's frames
        const val NO_FRAME_MS = 8000L       // no frame from a camera lent to ARCore by now: it isn't working
        const val STILL_TRIES = 2           // stills that didn't come, before any has: ARCore's frames instead
        const val SEEN_FRAMES = 150         // frames kept for placing stills by: five seconds of them
        const val FRAME_WAIT_NS = 500_000_000L      // how long a still waits for ARCore's frame of its own moment
        const val NEAR_NS = 250_000_000L    // frames this far apart or less are near enough to place a still between, or by
    }
}
