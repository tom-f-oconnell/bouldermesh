package sh.boulderme.flyer

import sh.boulderme.core.fly.Command
import sh.boulderme.core.fly.Own
import sh.boulderme.core.fly.Telemetry

/*
 * Every sign and axis between the pilot's words and DJI's, in this one file, because they're a well known trap
 * (tests: SticksTest). Nothing else in the app may build a FlightControlData or read a velocity's sign.
 *
 * To the drone (virtual sticks, set up by Drone.kt as roll/pitch VELOCITY in the BODY frame, yaw ANGULAR_VELOCITY,
 * vertical VELOCITY). DJI's FlightControlData(pitch, roll, yaw, verticalThrottle) in that mode means:
 *   roll  = m/s along the body's X axis = FORWARD      (not a roll at all)
 *   pitch = m/s along the body's Y axis = to the RIGHT (not a pitch at all)
 *   yaw   = deg/s, positive clockwise seen from above
 *   verticalThrottle = m/s, positive UP
 * DJI's API reference says "roll: velocity along the x-axis, pitch: velocity along the y-axis", and its Flight
 * Controller guide's table has, for Body + Velocity with the nose north: positive roll goes north, positive pitch east.
 *
 * From the drone (FlightControllerState): velocityX north, velocityY east, velocityZ DOWN, all m/s (N-E-D), so up is
 * minus Z. Attitude yaw is degrees from true north, clockwise, -180..180. The gimbal's pitch is 0 level, below 0 down,
 * which is the plan's tilt as it is. Altitude is metres above the take-off point.
 */
object Sticks {
    /** How often commands go: DJI asks for between 5 and 25 a second, and hovers when they come too slowly. */
    const val HZ = 20
    const val PERIOD_MS = 1000L / HZ

    /** The most this app ever asks, whatever the pilot says: far under DJI's own limits, for flying beside rock. */
    const val MOST_ALONG_MS = 3.0
    const val MOST_UP_MS = 1.5
    const val MOST_YAW_DEGS = 45.0

    /** How far a controller's stick (-660..660) is off its middle before it counts as touched. */
    const val STICK_TOUCHED = 60

    /** A FlightControlData's four numbers, in its constructor's order. */
    data class Sent(val pitch: Float, val roll: Float, val yaw: Float, val throttle: Float)

    /** The pilot's command as DJI's four numbers; `speed` is the plan's own limit (rules.speed_ms). Not a number: zero. */
    fun sent(c: Command, speed: Double = MOST_ALONG_MS): Sent {
        val along = minOf(MOST_ALONG_MS, maxOf(0.0, speed))
        fun within(v: Double, most: Double) = if (v.isNaN()) 0f else v.coerceIn(-most, most).toFloat()
        return Sent(pitch = within(c.right, along), roll = within(c.forward, along),
            yaw = within(c.yawRate, MOST_YAW_DEGS), throttle = within(c.up, MOST_UP_MS))
    }

    /** What the drone's parts last said, in DJI's own signs and units, as Drone.kt gathers it. */
    data class Raw(
        val velocityX: Float = 0f, val velocityY: Float = 0f, val velocityZ: Float = 0f,
        val altitude: Float = 0f, val yaw: Double = 0.0, val gimbalPitch: Float = 0f,
        val latitude: Double = Double.NaN, val longitude: Double = Double.NaN,
        val gpsLevel: Int = 255,            // GPSSignalLevel.value(): 0..10, 255 for none
        val satellites: Int = 0, val battery: Int = 0, val flying: Boolean = false,
        val leftH: Int = 0, val leftV: Int = 0, val rightH: Int = 0, val rightV: Int = 0,   // the controller's sticks
        val linkOk: Boolean = false, val videoAgeMs: Long = Long.MAX_VALUE,
        val goingHome: Boolean = false,     // DJI's own return to home is flying it
        val landingItself: Boolean = false, // or its own landing, which the app didn't ask for
        val wind: Int = 0,                  // FlightWindWarning: 0 none, 1 take care, 2 too strong
        val ground: Float = Float.NaN,      // metres to the ground by the downward sensor, when it's reading
    )

    fun telemetry(r: Raw, atMs: Long): Telemetry {
        val placed = !r.latitude.isNaN() && !r.longitude.isNaN() && kotlin.math.abs(r.latitude) <= 90 &&
            kotlin.math.abs(r.longitude) <= 180 && !(r.latitude == 0.0 && r.longitude == 0.0)
        return Telemetry(
            atMs = atMs, vNorth = r.velocityX.toDouble(), vEast = r.velocityY.toDouble(), vUp = -r.velocityZ.toDouble(),
            heightM = r.altitude.toDouble(), yawDeg = compass(r.yaw), tiltDeg = r.gimbalPitch.toDouble(),
            lat = if (placed) r.latitude else null, lng = if (placed) r.longitude else null,
            gps = if (r.gpsLevel in 0..10) minOf(5, r.gpsLevel) else 0, satellites = r.satellites, battery = r.battery,
            flying = r.flying, stickTouched = listOf(r.leftH, r.leftV, r.rightH, r.rightV).any { kotlin.math.abs(it) > STICK_TOUCHED },
            linkOk = r.linkOk, videoAgeMs = r.videoAgeMs,
            own = if (r.goingHome) Own.GOING_HOME else if (r.landingItself) Own.LANDING else Own.NONE,
            wind = r.wind.coerceIn(0, 2), groundM = if (r.ground.isNaN() || r.ground <= 0f) null else r.ground.toDouble(),
        )
    }

    /** DJI's yaw (-180..180 from true north, clockwise) as a compass bearing, 0..360. */
    fun compass(yaw: Double): Double = ((yaw % 360.0) + 360.0) % 360.0

    /** A gimbal tilt the Mini 2 can reach: straight down to level (its upward 20 degrees need a setting, and aren't used). */
    fun tilt(deg: Double): Float = if (deg.isNaN()) 0f else deg.coerceIn(-90.0, 0.0).toFloat()
}
