package sh.boulderme.carrier

import android.content.Context
import dji.sdk.keyvalue.key.BatteryKey
import dji.sdk.keyvalue.key.DJIKey
import dji.sdk.keyvalue.key.DJIKeyInfo
import dji.sdk.keyvalue.key.FlightControllerKey
import dji.sdk.keyvalue.key.GimbalKey
import dji.sdk.keyvalue.key.KeyTools
import dji.sdk.keyvalue.key.RemoteControllerKey
import dji.sdk.keyvalue.value.common.ComponentIndexType
import dji.sdk.keyvalue.value.common.EmptyMsg
import dji.sdk.keyvalue.value.flightcontroller.FailsafeAction
import dji.sdk.keyvalue.value.flightcontroller.FlightControlAuthorityChangeReason
import dji.sdk.keyvalue.value.flightcontroller.FlightCoordinateSystem
import dji.sdk.keyvalue.value.flightcontroller.RollPitchControlMode
import dji.sdk.keyvalue.value.flightcontroller.VerticalControlMode
import dji.sdk.keyvalue.value.flightcontroller.VirtualStickFlightControlParam
import dji.sdk.keyvalue.value.flightcontroller.YawControlMode
import dji.sdk.keyvalue.value.gimbal.GimbalAngleRotation
import dji.sdk.keyvalue.value.gimbal.GimbalAngleRotationMode
import dji.v5.common.callback.CommonCallbacks
import dji.v5.common.error.IDJIError
import dji.v5.common.register.DJISDKInitEvent
import dji.v5.manager.KeyManager
import dji.v5.manager.SDKManager
import dji.v5.manager.aircraft.virtualstick.VirtualStickManager
import dji.v5.manager.aircraft.virtualstick.VirtualStickState
import dji.v5.manager.aircraft.virtualstick.VirtualStickStateListener
import dji.v5.manager.datacenter.MediaDataCenter
import dji.v5.manager.interfaces.ICameraStreamManager
import dji.v5.manager.interfaces.SDKManagerCallback
import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Telemetry

/**
 * The Mini 3, by its controller plugged into this phone: the only file but CarrierApp.kt that names DJI's SDK (Mobile SDK
 * 5.21). The meaning of the four stick numbers is taken to be SDK 4's (the flyer's Sticks.kt explains it: in BODY and
 * VELOCITY, "roll" is ahead and "pitch" is to the right). DJI doesn't say so for SDK 5: see it in DJI's simulator, propellers
 * off, before anything flies. The README has how.
 */
class Mini(private val context: Context, private val say: (String) -> Unit) {
    @Volatile var registered = false; private set
    @Volatile private var linked = false
    @Volatile private var heardMs = 0L
    @Volatile private var frameMs = 0L
    @Volatile private var holding = false
    @Volatile private var askedMs = 0L
    @Volatile var whyLost: String? = null; private set
    private var tilt = Double.NaN
    private val keys get() = KeyManager.getInstance()
    private var vx = 0.0; private var vy = 0.0; private var vz = 0.0; private var high = 0.0; private var yaw = 0.0; private var pitch = 0.0
    private var lat = Double.NaN; private var lng = Double.NaN; private var gps = 0; private var sats = 0; private var battery = 0
    @Volatile private var flying = false
    private val sticks = IntArray(4)
    /** Each frame of the live video: grey bytes, one after another in rows. */
    @Volatile var onFrame: ((ByteArray, Int, Int, Long) -> Unit)? = null

    fun begin() {
        SDKManager.getInstance().init(context.applicationContext, object : SDKManagerCallback {
            override fun onRegisterSuccess() { registered = true; say("Registered with DJI.") }
            override fun onRegisterFailure(e: IDJIError?) = say("DJI wouldn't register the app: ${e?.description()}. Check the key is for sh.boulderme.carrier, and the internet.")
            override fun onProductDisconnect(id: Int) { linked = false; holding = false; say("The Mini is disconnected.") }
            override fun onProductConnect(id: Int) = listen()
            override fun onProductChanged(id: Int) = listen()
            override fun onInitProcess(e: DJISDKInitEvent?, total: Int) { if (e == DJISDKInitEvent.INITIALIZE_COMPLETE) SDKManager.getInstance().registerApp() }
            override fun onDatabaseDownloadProgress(now: Long, total: Long) {}
            override fun onRemoteServerStateUpdated(s: dji.open.pilot.client.manager.ServerState?) {}
            override fun onRemoteServerCompatibleError(e: IDJIError?) {}
        })
    }

    private fun <T : Any> on(info: DJIKeyInfo<T>, then: (T) -> Unit) = keys.listen(KeyTools.createKey(info), this, true) { _, v -> if (v != null) { heardMs = System.currentTimeMillis(); then(v) } }

    private fun listen() {
        keys.cancelListen(this)
        on(FlightControllerKey.KeyConnection) { linked = it; if (it) ready() }
        // N-E-D, as in SDK 4: up is minus z
        on(FlightControllerKey.KeyAircraftVelocity) { vx = it.x ?: 0.0; vy = it.y ?: 0.0; vz = it.z ?: 0.0 }
        on(FlightControllerKey.KeyAltitude) { high = it }
        on(FlightControllerKey.KeyAircraftAttitude) { yaw = it.yaw ?: 0.0 }
        on(FlightControllerKey.KeyAircraftLocation3D) { lat = it.latitude ?: Double.NaN; lng = it.longitude ?: Double.NaN }
        on(FlightControllerKey.KeyGPSSignalLevel) { gps = it.value().let { v -> if (v in 0..10) minOf(5, v) else 0 } }
        on(FlightControllerKey.KeyGPSSatelliteCount) { sats = it }
        on(FlightControllerKey.KeyIsFlying) { flying = it }
        on(GimbalKey.KeyGimbalAttitude) { pitch = it.pitch ?: 0.0 }
        on(BatteryKey.KeyChargeRemainingInPercent) { battery = it }
        on(RemoteControllerKey.KeyStickLeftHorizontal) { sticks[0] = it }
        on(RemoteControllerKey.KeyStickLeftVertical) { sticks[1] = it }
        on(RemoteControllerKey.KeyStickRightHorizontal) { sticks[2] = it }
        on(RemoteControllerKey.KeyStickRightVertical) { sticks[3] = it }
        VirtualStickManager.getInstance().clearAllVirtualStickStateListener()
        VirtualStickManager.getInstance().setVirtualStickStateListener(object : VirtualStickStateListener {
            override fun onVirtualStickStateUpdate(s: VirtualStickState) { holding = s.isVirtualStickEnable }
            override fun onChangeReasonUpdate(r: FlightControlAuthorityChangeReason) {
                whyLost = if (r == FlightControlAuthorityChangeReason.MSDK_REQUEST) null else r.name.lowercase().replace('_', ' ')
            }
        })
        val streams = MediaDataCenter.getInstance().cameraStreamManager
        streams.removeFrameListener(frames)
        streams.addFrameListener(ComponentIndexType.LEFT_OR_MAIN, ICameraStreamManager.FrameFormat.NV21, frames)
    }

    /** If this app dies in mid-flight the controller aboard is still linked, so the Mini hovers; if that goes too, it goes home by itself. */
    private fun ready() = keys.setValue(KeyTools.createKey(FlightControllerKey.KeyFailsafeAction), FailsafeAction.GOHOME, done("its failsafe wasn't set"))

    private val frames = ICameraStreamManager.CameraFrameListener { data, offset, length, w, h, _ ->
        val now = System.currentTimeMillis()
        frameMs = now
        if (length >= w * h) onFrame?.invoke(data.copyOfRange(offset, offset + w * h), w, h, now)      // NV21 begins with the grey
    }

    private fun done(what: String) = object : CommonCallbacks.CompletionCallback {
        override fun onSuccess() {}
        override fun onFailure(e: IDJIError) = say("$what: ${e.description() ?: e.errorCode()}")
    }
    private fun act(key: DJIKey.ActionKey<EmptyMsg, EmptyMsg>, what: String) = keys.performAction(key, object : CommonCallbacks.CompletionCallbackWithParam<EmptyMsg> {
        override fun onSuccess(r: EmptyMsg?) {}
        override fun onFailure(e: IDJIError) = say("$what: ${e.description() ?: e.errorCode()}")
    })

    /** Null when it's off, or not linked. */
    fun telemetry(now: Long): Telemetry? = if (!linked || heardMs == 0L) null else Telemetry(
        atMs = heardMs, vNorth = vx, vEast = vy, vUp = -vz, heightM = high, yawDeg = ((yaw % 360) + 360) % 360, tiltDeg = pitch,
        lat = lat.takeIf { !it.isNaN() && it != 0.0 }, lng = lng.takeIf { !it.isNaN() && it != 0.0 }, gps = gps, satellites = sats, battery = battery, flying = flying,
        stickTouched = sticks.any { kotlin.math.abs(it) > 60 }, linkOk = now - heardMs < 1500, videoAgeMs = if (frameMs == 0L) Long.MAX_VALUE else now - frameMs)

    fun takeOff() = act(KeyTools.createKey(FlightControllerKey.KeyStartTakeoff), "It wouldn't take off")

    /** Near the ground it waits to be told that it may go on down. */
    fun confirmLanding() { if (keys.getValue(KeyTools.createKey(FlightControllerKey.KeyIsLandingConfirmationNeeded), false) == true) act(KeyTools.createKey(FlightControllerKey.KeyConfirmLanding), "It wouldn't finish landing") }

    /** About ten times a second or more; null gives the sticks back to its controller, where it hovers. */
    fun send(c: Command?, now: Long) {
        val v = VirtualStickManager.getInstance()
        if (c == null || !flying) { if (holding) { holding = false; v.disableVirtualStick(done("It kept the sticks")) }; return }
        if (!holding) {
            if (now - askedMs > 1000) { askedMs = now; v.enableVirtualStick(done("It wouldn't hand over the sticks")); v.setVirtualStickAdvancedModeEnabled(true) }
            return
        }
        fun within(x: Double, most: Double) = if (x.isNaN()) 0.0 else x.coerceIn(-most, most)
        v.sendVirtualStickAdvancedParam(VirtualStickFlightControlParam().apply {
            roll = within(c.forward, 3.0); pitch = within(c.right, 3.0); yaw = within(c.yawRate, 45.0); verticalThrottle = within(c.up, 1.5)
            rollPitchControlMode = RollPitchControlMode.VELOCITY; yawControlMode = YawControlMode.ANGULAR_VELOCITY
            verticalControlMode = VerticalControlMode.VELOCITY; rollPitchCoordinateSystem = FlightCoordinateSystem.BODY
        })
        if (tilt.isNaN() || kotlin.math.abs(tilt - c.tilt) >= 0.5) {
            tilt = c.tilt
            val turn = GimbalAngleRotation().apply { mode = GimbalAngleRotationMode.ABSOLUTE_ANGLE; this.pitch = tilt.coerceIn(-90.0, 0.0); rollIgnored = true; yawIgnored = true; duration = 0.5 }
            keys.performAction(KeyTools.createKey(GimbalKey.KeyRotateByAngle), turn, object : CommonCallbacks.CompletionCallbackWithParam<EmptyMsg> {
                override fun onSuccess(r: EmptyMsg?) {}
                override fun onFailure(e: IDJIError) { tilt = Double.NaN }
            })
        }
    }
}
