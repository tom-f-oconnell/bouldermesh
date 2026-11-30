package sh.boulderme.app

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CameraMetadata
import android.hardware.camera2.CaptureFailure
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.CaptureResult
import android.hardware.camera2.TotalCaptureResult
import android.hardware.camera2.params.ColorSpaceTransform
import android.hardware.camera2.params.RggbChannelVector
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.util.Size
import android.view.Surface
import com.google.ar.core.Session
import sh.boulderme.core.Exposure
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * A full-size still as the camera gave it: a JPEG as the sensor reads its picture out (on its side, for a phone held
 * upright), when its exposure began on the camera's clock (which ARCore's frames are timed by too), and what the
 * camera says of it.
 */
class Still(val jpeg: ByteArray, val atNs: Long, val exposureS: Double?, val iso: Double?, val focusM: Double?, val readoutMs: Double?, val ois: Int?,
            val set: Boolean,           // its shutter and gain were asked for (Exposure.still()), not left to the camera
            val biasEv: Double, val white: Boolean, internal val result: TotalCaptureResult)

/**
 * The phone's camera opened here and lent to ARCore (its "shared camera"), so that a photo can be a full-size still
 * asked of the camera for itself, where ARCore alone gives only the frames it tracks with (1920 x 1080). ARCore asks
 * for its own frames as ever once it's resumed; a still is one more picture asked for between them, to its own
 * surface alone, so that ARCore misses a frame for it (as it does whenever the camera drops one) and is never handed
 * a picture it didn't ask for. Where the phone was for it is between where ARCore's frames either side have it.
 *
 * A still's exposure is the app's to ask, where the phone lets it be: its shutter no longer than Exposure.CAP_S with
 * the gain making it up, a little less in sunlight, and the white balance of the capture's first photo kept for the
 * rest. ARCore's own frames stay as ARCore asks for them.
 *
 * Everything here runs on one thread of its own, but start(), stop() and close(). `said` is for the capture's log;
 * `failed` is called once, with why, if the camera can't be had this way (the capture then goes back to ARCore's own).
 *
 * @throws IllegalStateException if this camera has no still worth the trouble, or none that Lens.recut() would be right for
 */
class StillCamera(activity: Activity, private val session: Session, private val said: (String, Array<out Pair<String, Any?>>) -> Unit,
                  private val failed: (String) -> Unit) {
    private val shared = session.sharedCamera
    private val cameraId: String = session.cameraConfig.cameraId
    private val manager = activity.getSystemService(Context.CAMERA_SERVICE) as CameraManager
    private val chars = manager.getCameraCharacteristics(cameraId)
    val size: Size = run {
        val frame = session.cameraConfig.imageSize
        val array = checkNotNull(chars.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)) { "the camera doesn't say its sensor's size" }
        val shape = array.width().toDouble() / array.height()
        val sizes = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)?.getOutputSizes(ImageFormat.JPEG) ?: emptyArray()
        // the sensor's whole picture, at the largest size a phone can turn about in memory
        val best = checkNotNull(sizes.filter { abs(it.width.toDouble() / it.height / shape - 1) < 0.02 && it.width.toLong() * it.height <= MOST_PIXELS }
            .maxByOrNull { it.width.toLong() * it.height }) { "the camera has no still of its sensor's whole picture" }
        check(best.width >= frame.width * 1.3) { "the camera's stills (${best.width} x ${best.height}) are no larger than its frames" }
        check(frame.width.toDouble() / frame.height >= shape * 0.98) { "the camera's frames aren't read across its sensor's whole width" }
        best
    }
    private val caps = chars.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES)?.toSet() ?: emptySet()
    private val canSet = CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR in caps &&
        chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_MODES)?.contains(CameraMetadata.CONTROL_AE_MODE_OFF) == true
    private val canWhite = CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_POST_PROCESSING in caps &&
        chars.get(CameraCharacteristics.CONTROL_AWB_AVAILABLE_MODES)?.contains(CameraMetadata.CONTROL_AWB_MODE_OFF) == true
    private val isoRange = chars.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE)
    private val timeRange = chars.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE)
    private val canBoost = chars.availableCaptureRequestKeys.contains(CaptureRequest.CONTROL_POST_RAW_SENSITIVITY_BOOST)

    private val thread = HandlerThread("still-camera").apply { start() }
    private val handler = Handler(thread.looper)
    private val gate = Any()                // round ARCore's resuming and pausing, which two threads ask for
    @Volatile private var want = false      // between start() and stop()
    /** Whether ARCore is tracking on this camera now. */
    @Volatile var active = false; private set
    /** Whether a still's shutter and gain are asked for (Exposure.still()), where the camera lets them be: else left to the camera. */
    @Volatile var setExposure = true
    private var opening = false
    private var gaveUp = false
    private var device: CameraDevice? = null
    private var capture: CameraCaptureSession? = null
    private var reader: ImageReader? = null
    private var arSurfaces: List<Surface> = emptyList()
    @Volatile private var last: TotalCaptureResult? = null      // of ARCore's newest frame: what the camera's own exposure is now
    private var ask: Ask? = null                                // the still asked for and not yet come: one at a time
    private var whiteGains: RggbChannelVector? = null
    private var whiteTransform: ColorSpaceTransform? = null

    private class Ask(val done: (Still?) -> Unit, val set: Boolean, val biasEv: Double, val white: Boolean) {
        var result: TotalCaptureResult? = null
        var jpeg: ByteArray? = null
    }

    /** The camera's shutter time for the frames it's showing now, in seconds, if it has said. */
    val exposureS: Double? get() = last?.get(CaptureResult.SENSOR_EXPOSURE_TIME)?.let { it / 1e9 }

    /** The shutter time a still would have now, where a frame's is `frameS`: for saying beforehand how the phone's motion would smear it. */
    fun shutter(frameS: Double): Double = if (setExposure && canSet) minOf(frameS, Exposure.CAP_S) else frameS

    /** Opens the camera and starts ARCore tracking on it. Returns at once: `active` says when it is. */
    fun start() { want = true; handler.post { open() } }

    /** Pauses ARCore and lets the camera go. */
    fun stop() {
        synchronized(gate) {
            want = false
            if (active) { active = false; runCatching { session.pause() } }
        }
        handler.post { shut() }
    }

    /** stop(), and its thread ended: waits a moment for the camera to be let go, as ARCore's session is closed next. */
    fun close() {
        stop()
        handler.post { thread.quitSafely() }
        runCatching { thread.join(1500) }
    }

    @SuppressLint("MissingPermission")      // ARCore has asked for the camera before a session exists
    private fun open() {
        if (!want || opening || device != null) return
        opening = true
        try {
            reader = ImageReader.newInstance(size.width, size.height, ImageFormat.JPEG, 2).also { it.setOnImageAvailableListener({ r -> image(r) }, handler) }
            manager.openCamera(cameraId, shared.createARDeviceStateCallback(deviceCallback, handler), handler)
        } catch (e: Exception) { fail("the camera couldn't be opened (${e.message ?: e.javaClass.simpleName})") }
    }

    private val deviceCallback = object : CameraDevice.StateCallback() {
        override fun onOpened(d: CameraDevice) {
            device = d
            if (!want) { shut(); return }
            try {
                arSurfaces = shared.arCoreSurfaces.toList()
                // the still's surface is this session's but not one of ARCore's own (SharedCamera.setAppSurfaces()), which it
                // would fill with every frame
                @Suppress("DEPRECATION")
                d.createCaptureSession(arSurfaces + reader!!.surface, shared.createARSessionStateCallback(sessionCallback, handler), handler)
            } catch (e: Exception) { fail("the camera couldn't be set up (${e.message ?: e.javaClass.simpleName})") }
        }
        override fun onDisconnected(d: CameraDevice) { fail("the camera was taken by something else") }
        override fun onError(d: CameraDevice, error: Int) { fail("the camera failed (error $error)") }
    }

    private val sessionCallback = object : CameraCaptureSession.StateCallback() {
        override fun onConfigured(s: CameraCaptureSession) {
            capture = s
            if (!want) { shut(); return }
            try {
                // frames as ARCore will ask for them itself once it's resumed (TEMPLATE_RECORD): until it is, these get the camera going
                val b = device!!.createCaptureRequest(CameraDevice.TEMPLATE_RECORD)
                arSurfaces.forEach { b.addTarget(it) }
                s.setRepeatingRequest(b.build(), null, handler)
            } catch (e: Exception) { fail("the camera couldn't be started (${e.message ?: e.javaClass.simpleName})") }
        }
        override fun onActive(s: CameraCaptureSession) {
            opening = false
            try {
                synchronized(gate) {
                    if (!want || active) return
                    session.resume()
                    active = true
                }
                shared.setCaptureCallback(results, handler)
                said("camera_shared", arrayOf("still" to "${size.width}x${size.height}", "set_exposure" to canSet, "lock_white" to canWhite,
                    "iso" to isoRange?.let { "${it.lower}-${it.upper}" }, "surfaces" to arSurfaces.size))
            } catch (e: Exception) { fail("tracking couldn't start on it (${e.message ?: e.javaClass.simpleName})") }
        }
        override fun onConfigureFailed(s: CameraCaptureSession) { fail("the camera can't give a full-size still while it tracks") }
    }

    /** ARCore's frames as they're taken, passed on by it. */
    private val results = object : CameraCaptureSession.CaptureCallback() {
        override fun onCaptureCompleted(session: CameraCaptureSession, request: CaptureRequest, result: TotalCaptureResult) { last = result }
    }

    private fun shut() {
        ask?.let { a -> ask = null; a.done(null) }
        runCatching { capture?.close() }; capture = null
        runCatching { device?.close() }; device = null
        runCatching { reader?.close() }; reader = null
        opening = false
        last = null
    }

    private fun fail(why: String) {
        opening = false
        if (!want || gaveUp) return
        gaveUp = true
        failed(why)
    }

    /**
     * Asks the camera for a still, `biasEv` stops off what its exposure is now (Exposure.bias()). `done` is called on
     * this camera's thread with it, or with null if none came within WAIT_MS.
     */
    fun shoot(biasEv: Double, done: (Still?) -> Unit) {
        handler.post {
            val s = capture; val d = device; val r = reader
            if (!active || s == null || d == null || r == null || ask != null) { done(null); return@post }
            try {
                val b = d.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE)
                b.addTarget(r.surface)
                b.set(CaptureRequest.JPEG_QUALITY, 95.toByte())
                b.set(CaptureRequest.JPEG_ORIENTATION, 0)       // as the sensor reads it out, as a frame is: turned upright when it's stored
                val now = last
                // as ARCore's frames are being taken, where a change for one picture would move the lens or its focus
                now?.get(CaptureResult.CONTROL_AF_MODE)?.let { b.set(CaptureRequest.CONTROL_AF_MODE, it) }
                now?.get(CaptureResult.LENS_OPTICAL_STABILIZATION_MODE)?.let { b.set(CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE, it) }
                now?.get(CaptureResult.CONTROL_VIDEO_STABILIZATION_MODE)?.let { b.set(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE, it) }
                now?.get(CaptureResult.CONTROL_AE_TARGET_FPS_RANGE)?.let { b.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, it) }
                var set = false
                val t = now?.get(CaptureResult.SENSOR_EXPOSURE_TIME)?.let { it / 1e9 }
                val iso = now?.get(CaptureResult.SENSOR_SENSITIVITY)
                if (setExposure && canSet && t != null && t > 0 && iso != null && isoRange != null) {
                    val boost = (if (canBoost) now.get(CaptureResult.CONTROL_POST_RAW_SENSITIVITY_BOOST) else null) ?: 100     // gain after the sensor's own, in hundredths
                    val (shutter, gain) = Exposure.still(t, iso * boost / 100.0, biasEv, isoRange.lower.toDouble(), isoRange.upper.toDouble())
                    if (shutter < t * 0.97 || biasEv != 0.0) {
                        set = true
                        b.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_OFF)
                        b.set(CaptureRequest.FLASH_MODE, CameraMetadata.FLASH_MODE_OFF)
                        val ns = (shutter * 1e9).toLong()
                        b.set(CaptureRequest.SENSOR_EXPOSURE_TIME, timeRange?.let { ns.coerceIn(it.lower, it.upper) } ?: ns)
                        b.set(CaptureRequest.SENSOR_SENSITIVITY, gain.roundToInt())
                        if (canBoost) b.set(CaptureRequest.CONTROL_POST_RAW_SENSITIVITY_BOOST, 100)
                    }
                }
                val gains = whiteGains; val transform = whiteTransform
                val white = canWhite && gains != null && transform != null
                if (white) {
                    b.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_OFF)
                    b.set(CaptureRequest.COLOR_CORRECTION_MODE, CameraMetadata.COLOR_CORRECTION_MODE_TRANSFORM_MATRIX)
                    b.set(CaptureRequest.COLOR_CORRECTION_GAINS, gains)
                    b.set(CaptureRequest.COLOR_CORRECTION_TRANSFORM, transform)
                }
                val a = Ask(done, set, if (set) biasEv else 0.0, white)
                ask = a
                s.capture(b.build(), object : CameraCaptureSession.CaptureCallback() {
                    override fun onCaptureCompleted(session: CameraCaptureSession, request: CaptureRequest, result: TotalCaptureResult) { a.result = result; finish(a) }
                    override fun onCaptureFailed(session: CameraCaptureSession, request: CaptureRequest, failure: CaptureFailure) { drop(a) }
                }, handler)
                handler.postDelayed({ drop(a) }, WAIT_MS)
            } catch (e: Exception) {
                ask = null
                said("still_failed", arrayOf("why" to (e.message ?: e.javaClass.simpleName)))
                done(null)
            }
        }
    }

    private fun drop(a: Ask) { if (ask === a) { ask = null; a.done(null) } }

    private fun image(r: ImageReader) {
        val image = runCatching { r.acquireNextImage() }.getOrNull() ?: return
        try {
            val a = ask ?: return       // one that came after it was given up on
            val buffer = image.planes[0].buffer
            a.jpeg = ByteArray(buffer.remaining()).also { buffer.get(it) }
            finish(a)
        } finally { image.close() }
    }

    /** Hands a still on once both its picture and what the camera says of it have come. */
    private fun finish(a: Ask) {
        if (ask !== a) return
        val result = a.result ?: return
        val jpeg = a.jpeg ?: return
        ask = null
        a.done(Still(jpeg, result.get(CaptureResult.SENSOR_TIMESTAMP) ?: 0L, result.get(CaptureResult.SENSOR_EXPOSURE_TIME)?.let { it / 1e9 },
            result.get(CaptureResult.SENSOR_SENSITIVITY)?.toDouble(), result.get(CaptureResult.LENS_FOCUS_DISTANCE)?.takeIf { it > 0 }?.let { 1.0 / it },
            result.get(CaptureResult.SENSOR_ROLLING_SHUTTER_SKEW)?.let { it / 1e6 }, result.get(CaptureResult.LENS_OPTICAL_STABILIZATION_MODE),
            a.set, a.biasEv, a.white, result))
    }

    /**
     * Keeps this still's white balance for every still after it, as the iPhone's is locked once photos start: one rock
     * photographed with one balance textures as one rock. Returns whether the camera lets it be kept.
     */
    fun keepWhite(of: Still): Boolean {
        if (!canWhite) return false
        val gains = of.result.get(CaptureResult.COLOR_CORRECTION_GAINS) ?: return false
        val transform = of.result.get(CaptureResult.COLOR_CORRECTION_TRANSFORM) ?: return false
        handler.post { if (whiteGains == null) { whiteGains = gains; whiteTransform = transform } }
        return true
    }

    companion object {
        const val MOST_PIXELS = 16_000_000L     // a still no larger than this: a sensor's 50 MP mode is slow, and no sharper by a phone's lens
        const val WAIT_MS = 4000L               // a still that hasn't come by now isn't coming
    }
}
