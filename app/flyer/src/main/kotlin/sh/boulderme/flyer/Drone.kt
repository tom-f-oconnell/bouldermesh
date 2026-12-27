package sh.boulderme.flyer

import android.content.Context
import android.graphics.SurfaceTexture
import android.os.Handler
import android.os.Looper
import dji.common.camera.SettingsDefinitions
import dji.common.error.DJIError
import dji.common.error.DJISDKError
import dji.common.flightcontroller.simulator.InitializationData
import dji.common.flightcontroller.virtualstick.FlightControlData
import dji.common.flightcontroller.virtualstick.FlightCoordinateSystem
import dji.common.flightcontroller.virtualstick.RollPitchControlMode
import dji.common.flightcontroller.virtualstick.VerticalControlMode
import dji.common.flightcontroller.virtualstick.YawControlMode
import dji.common.gimbal.Rotation
import dji.common.gimbal.RotationMode
import dji.common.model.LocationCoordinate2D
import dji.common.util.CommonCallbacks
import dji.sdk.base.BaseComponent
import dji.sdk.base.BaseProduct
import dji.sdk.camera.VideoFeeder
import dji.sdk.codec.DJICodecManager
import dji.sdk.products.Aircraft
import dji.sdk.sdkmanager.DJISDKInitEvent
import dji.sdk.sdkmanager.DJISDKManager
import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Telemetry

/**
 * The DJI drone: the only file but FlyApp.kt that names DJI's SDK (Mobile SDK 4.18). It registers the app, listens to
 * what the drone's parts say, and does what a Craft is asked. Signs and axes are Sticks.kt's, not this file's.
 *
 * Nothing is commanded unless mayNot() is null: either DJI's simulator is running in the drone (the motors stay
 * still), or `real` was set, which only MainActivity's confirmation does, once for each time the app is opened.
 */
class Drone(private val context: Context, private val say: (String) -> Unit) : Craft {
    @Volatile var real = false
    @Volatile var registered = false; private set
    @Volatile var model: String? = null; private set
    @Volatile private var raw = Sticks.Raw()
    @Volatile private var heardMs = 0L
    @Volatile private var videoMs = 0L
    private var codec: DJICodecManager? = null
    private var screen: Triple<SurfaceTexture, Int, Int>? = null        // where the video goes, once there is any
    private val ui = Handler(Looper.getMainLooper())
    private val video = VideoFeeder.VideoDataListener { bytes, size -> videoMs = System.currentTimeMillis(); codec?.sendDataToDecoder(bytes, size) }

    /** What the drone says is wrong with it (DJI's own words): why it won't take off, as the call itself only says "Undefined Error". */
    @Volatile var troubles: List<String> = emptyList(); private set
    @Volatile private var landing = false

    private fun aircraft(): Aircraft? = DJISDKManager.getInstance().product as? Aircraft
    private fun done(then: (String?) -> Unit) = CommonCallbacks.CompletionCallback<DJIError> { e -> then(e?.description) }

    /** Registers with DJI (the key is in the manifest; the first time needs the internet), then waits for the drone. */
    fun register() {
        DJISDKManager.getInstance().registerApp(context.applicationContext, object : DJISDKManager.SDKManagerCallback {
            override fun onRegister(e: DJIError?) {
                registered = e == DJISDKError.REGISTRATION_SUCCESS
                if (registered) { DJISDKManager.getInstance().startConnectionToProduct(); say("Registered with DJI. Plug in the controller.") }
                else say("DJI wouldn't register the app: ${e?.description}. Check the key is for sh.boulderme.flyer, and the internet.")
            }
            override fun onProductDisconnect() { model = null; raw = raw.copy(linkOk = false); say("The drone is disconnected. If it's not where you can see it: Find the drone.") }
            override fun onProductConnect(p: BaseProduct?) { attach() }
            override fun onProductChanged(p: BaseProduct?) { attach() }
            override fun onComponentChange(k: BaseProduct.ComponentKey?, old: BaseComponent?, new: BaseComponent?) { attach() }
            override fun onInitProcess(e: DJISDKInitEvent?, total: Int) {}
            override fun onDatabaseDownloadProgress(now: Long, total: Long) {}
        })
    }

    /** Listens to the drone's parts, and sets the virtual sticks' meaning to what Sticks.kt is written for. */
    private fun attach() {
        val a = aircraft() ?: return
        model = a.model?.displayName
        a.flightController?.let { fc ->
            // DJI resets these when the flight controller reconnects (to ANGLE, ANGLE, VELOCITY, GROUND), hence here each time
            fc.rollPitchControlMode = RollPitchControlMode.VELOCITY
            fc.yawControlMode = YawControlMode.ANGULAR_VELOCITY
            fc.verticalControlMode = VerticalControlMode.VELOCITY
            fc.rollPitchCoordinateSystem = FlightCoordinateSystem.BODY
            fc.setStateCallback { s ->
                heardMs = System.currentTimeMillis()
                raw = raw.copy(velocityX = s.velocityX, velocityY = s.velocityY, velocityZ = s.velocityZ,
                    altitude = s.aircraftLocation?.altitude ?: 0f, yaw = s.attitude?.yaw ?: 0.0,
                    latitude = s.aircraftLocation?.latitude ?: Double.NaN, longitude = s.aircraftLocation?.longitude ?: Double.NaN,
                    gpsLevel = s.gpsSignalLevel?.value() ?: 255, satellites = s.satelliteCount, flying = s.isFlying, linkOk = true)
                // near the ground it asks whether to go on down: in practice, yes
                if (landing && simulating && s.isLandingConfirmationNeeded) fc.confirmLanding(null)
                if (!s.isFlying) landing = false
                LastSeen.heard(Sticks.telemetry(raw, heardMs), simulating)
            }
        }
        a.setDiagnosticsInformationCallback { all ->
            troubles = all?.mapNotNull { x -> x?.let { "${it.reason ?: "something wrong"} (${it.code})" } }?.distinct() ?: emptyList()
        }
        a.gimbal?.setStateCallback { g -> raw = raw.copy(gimbalPitch = g.attitudeInDegrees?.pitch ?: 0f) }
        a.battery?.setStateCallback { b -> raw = raw.copy(battery = b.chargeRemainingInPercent) }
        a.remoteController?.setHardwareStateCallback { h ->
            raw = raw.copy(leftH = h.leftStick?.horizontalPosition ?: 0, leftV = h.leftStick?.verticalPosition ?: 0,
                rightH = h.rightStick?.horizontalPosition ?: 0, rightV = h.rightStick?.verticalPosition ?: 0)
        }
        ui.post { startVideo() }
        say("Connected: ${model ?: "a DJI product"}.")
    }

    val connected: Boolean get() = aircraft()?.isConnected == true
    val simulating: Boolean get() = aircraft()?.flightController?.simulator?.isSimulatorActive == true

    /**
     * Starts DJI's simulator in the drone, or stops it. On the ground, motors off. Always at the same place, in open
     * country: only what it moves by from there is used (SimPlace), and the plan's own place could be one DJI won't fly at.
     */
    fun simulate(on: Boolean, then: (String?) -> Unit) {
        val sim = aircraft()?.flightController?.simulator ?: return then("no drone is connected")
        if (on) sim.start(InitializationData.createInstance(LocationCoordinate2D(46.0, 7.0), 10, 12), done(then)) else sim.stop(done(then))
    }

    /** Takes off (to DJI's 1.2 m hover). Only in the simulator: for real, the person takes off with the controller. */
    fun takeOff(then: (String?) -> Unit) {
        if (!simulating) return then("taking off from the app is for the simulator: for real, take off with the controller")
        aircraft()?.flightController?.startTakeoff(done(then)) ?: then("no drone is connected")
    }

    /** Lands, in the simulator only: ended in the air, the drone may go on thinking that it's flying. */
    fun land(then: (String?) -> Unit) {
        val fc = aircraft()?.flightController ?: return then("no drone is connected")
        if (!simulating) return then("landing from the app is for the simulator")
        landing = true
        fc.startLanding(done(then))
    }

    // ---- Craft ---------------------------------------------------------------------------------------------------
    override fun telemetry(nowMs: Long): Telemetry? {
        if (heardMs == 0L) return null
        return Sticks.telemetry(raw.copy(linkOk = raw.linkOk && connected, videoAgeMs = if (videoMs == 0L) Long.MAX_VALUE else nowMs - videoMs), heardMs)
    }

    override fun mayNot(): String? = when {
        !connected -> "no drone is connected"
        real && simulating -> "the simulator is still running, and this was confirmed as flying for real"
        !real && !simulating -> "the simulator isn't running, and flying for real wasn't confirmed"
        else -> null
    }

    override fun sticks(on: Boolean, done: (String?) -> Unit) {
        val fc = aircraft()?.flightController ?: return done("no drone is connected")
        if (on) mayNot()?.let { return done(it) }
        fc.setVirtualStickModeEnabled(on, done(done))
    }

    override fun send(c: Command, speed: Double) {
        if (mayNot() != null) return
        val fc = aircraft()?.flightController ?: return
        val s = Sticks.sent(c, speed)
        fc.sendVirtualStickFlightControlData(FlightControlData(s.pitch, s.roll, s.yaw, s.throttle), null)
    }

    override fun tilt(deg: Double) {
        val turn = Rotation.Builder().mode(RotationMode.ABSOLUTE_ANGLE).pitch(Sticks.tilt(deg)).roll(Rotation.NO_ROTATION).yaw(Rotation.NO_ROTATION).time(0.5).build()
        aircraft()?.gimbal?.rotate(turn, null)
    }

    /** One still, to the drone's card. The Mini 2 has "flat" camera modes; older cameras a mode and a photo mode. */
    override fun shoot(done: (String?) -> Unit) {
        val cam = aircraft()?.camera ?: return done("no camera")
        val go = { failed: String? -> if (failed != null) done(failed) else cam.startShootPhoto(done(done)) }
        if (photoReady) return go(null)
        val ready = { failed: String? -> photoReady = failed == null; go(failed) }
        if (cam.isFlatCameraModeSupported) cam.setFlatMode(SettingsDefinitions.FlatCameraMode.PHOTO_SINGLE, done(ready))
        else cam.setMode(SettingsDefinitions.CameraMode.SHOOT_PHOTO, done { failed ->
            if (failed != null) ready(failed) else cam.setShootPhotoMode(SettingsDefinitions.ShootPhotoMode.SINGLE, done(ready))
        })
    }
    @Volatile private var photoReady = false

    // ---- the live video --------------------------------------------------------------------------------------------
    /** Decodes the drone's video onto a TextureView's surface; frames for vision are read back off that view. */
    fun showVideo(surface: SurfaceTexture, w: Int, h: Int) { screen = Triple(surface, w, h); if (connected) startVideo() }

    private fun startVideo() {
        val (surface, w, h) = screen ?: return
        if (codec == null) codec = DJICodecManager(context, surface, w, h)
        VideoFeeder.getInstance()?.primaryVideoFeed?.run { removeVideoDataListener(video); addVideoDataListener(video) }     // once, however often it connects
    }

    fun hideVideo() {
        screen = null
        VideoFeeder.getInstance()?.primaryVideoFeed?.removeVideoDataListener(video)
        codec?.cleanSurface(); codec?.destroyCodec(); codec = null
    }
}
