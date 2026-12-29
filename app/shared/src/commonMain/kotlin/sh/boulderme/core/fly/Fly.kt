package sh.boulderme.core.fly

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement

/*
 * What the parts of the flying app say to each other: the approved plan as the planner leaves it
 * (its plan.json, version 2), what the drone reports, what vision sees, and what the pilot
 * asks of the drone. Nothing here does anything; Pilot.kt decides, Eyes.kt looks, the Android app carries them out.
 *
 * The flight frame, in metres: x right along the wall as someone facing it has it, y out from the wall towards the
 * photographer, z up from the wall's foot. Turn 0 faces the wall, positive clockwise from above. Tilt is the
 * gimbal's: 0 level, below 0 down.
 */

/** A place and a way of looking, in the flight frame. */
data class Place(val x: Double, val y: Double, val z: Double, val turn: Double, val tilt: Double)

/** What the drone says about itself, as often as it says it (about ten times a second). */
data class Telemetry(
    val atMs: Long,
    val vNorth: Double, val vEast: Double, val vUp: Double,     // m/s
    val heightM: Double,            // above take-off
    val yawDeg: Double,             // true-ish compass
    val tiltDeg: Double,            // the gimbal's
    val lat: Double?, val lng: Double?,
    val gps: Int,                   // 0..5, DJI's signal level
    val satellites: Int,
    val battery: Int,               // percent
    val flying: Boolean,
    val stickTouched: Boolean,      // the user moved a stick on the controller
    val linkOk: Boolean,
    val videoAgeMs: Long,           // how old the newest video frame is
    val own: Own = Own.NONE,        // what the drone is doing of its own accord, which the app must not fight
    val wind: Int = 0,              // the drone's own wind warning: 0 none, 1 take care, 2 too strong
    val groundM: Double? = null,    // how far the ground is below, where its downward sensor says (some ten metres at most)
)

/** The drone flying itself: its own return to home (lost link, low battery, the controller's button), or its own landing. */
enum class Own { NONE, GOING_HOME, LANDING }

/** What the pilot asks: speeds in the drone's own frame (m/s), a turning rate (deg/s) and the gimbal's tilt (deg). */
data class Command(val forward: Double, val right: Double, val up: Double, val yawRate: Double, val tilt: Double) {
    companion object {
        /** Stay where you are. */
        val HOLD = Command(0.0, 0.0, 0.0, 0.0, 0.0)
    }
}

/** What vision says of one video frame. */
sealed interface Seen {
    val atMs: Long

    /** Where the drone is, from matching the live picture to the plan's photo or to earlier frames. */
    data class Pose(override val atMs: Long, val place: Place, val sdM: Double, val inliers: Int) : Seen

    /** The distance to the rock ahead, from parallax. */
    data class Range(override val atMs: Long, val metres: Double, val sdM: Double) : Seen

    /** How much of the middle of the picture is rock, 0..1. */
    data class Rock(override val atMs: Long, val share: Double) : Seen

    /** A climber in the picture: the middle (u, v) and height (h) as fractions of it, and how sure (0..1). */
    data class Climber(override val atMs: Long, val u: Double, val v: Double, val h: Double, val score: Double) : Seen
}

/** Vision: one frame in, what it shows out. `about` is where the pilot thinks the drone is, if it has an idea. */
interface Eyes {
    fun look(grey: ByteArray, rgb: ByteArray?, w: Int, h: Int, t: Telemetry, about: Place?): List<Seen>
}

/** The approved plan a flying app reads. Only format "bouldermesh-flight" version 2 is taken: see parse(). */
@Serializable
data class FlightPlan(
    val format: String,
    val version: Int,
    val flight: String = "",
    val name: String = "",
    val key: String = "",
    val approved: JsonElement? = null,          // {at, by, key}: shown, never acted on
    val drone: String = "",
    val units: JsonElement? = null,
    val frame: String = "",
    val camera: Camera = Camera(),
    val photo: Photo? = null,
    val wall: Wall? = null,
    val face: List<List<Double>>? = null,       // the outline on the wall, [s, h] metres
    val photographer: Xyz? = null,
    val start: Start? = null,
    val rules: Rules,
    val batteries: List<Battery> = emptyList(),
    val waypoints: List<Waypoint> = emptyList(),
    val follow: Follow? = null,
    val views: List<View> = emptyList(),
    @SerialName("live_hfov") val liveHfov: Double? = null,      // the live video's field of view, where a scouting flight measured it
) {
    /** For a flight planned on a mesh: a picture of the mesh from near the flight's places (EyesMesh.kt). Its files are beside the plan: a JPEG, and
     *  how far ahead the rock is in a picture dw x dh, two bytes each (millimetres, the low byte first; 0: none). */
    @Serializable
    data class View(
        val picture: String, val far: String, val w: Int, val h: Int, val dw: Int, val dh: Int, val hfov: Double,
        val x: Double, val y: Double, val z: Double, val turn: Double = 0.0, val tilt: Double = 0.0,
    ) {
        val place: Place get() = Place(x, y, z, turn, tilt)
    }

    /** The drone's camera: 35 mm-equivalent focal length and the still's pixels. */
    @Serializable
    data class Camera(val f35: Double = 24.0, val width: Int = 4000, val height: Int = 3000)

    /** The plan's photo and the camera that took it (degrees). */
    @Serializable
    data class Photo(val w: Int = 0, val h: Int = 0, val hfov: Double = 66.0, val pitch: Double = 0.0, val roll: Double = 0.0)

    /** The wall's plane in the photo camera's frame (X right, Y up, Z ahead). */
    @Serializable
    data class Wall(
        val origin: List<Double> = emptyList(), val along: List<Double> = emptyList(), val up: List<Double> = emptyList(),
        val normal: List<Double> = emptyList(), val lean: Double = 0.0, val turn: Double = 0.0, val away: Double = 0.0,
    )

    @Serializable
    data class Xyz(val x: Double = 0.0, val y: Double = 0.0, val z: Double = 0.0)

    /** Where the flight begins; lat, lng and heading (the true bearing looked along from here) only if the plan was placed on the map. */
    @Serializable
    data class Start(
        val x: Double, val y: Double, val z: Double, val turn: Double = 0.0, val tilt: Double = 0.0,
        val lat: Double? = null, val lng: Double? = null, val heading: Double? = null,
    ) {
        val place: Place get() = Place(x, y, z, turn, tilt)
    }

    @Serializable
    data class Box(val x0: Double, val x1: Double, val y0: Double, val y1: Double)

    /**
     * The limits the pilot keeps whatever the waypoints say. nearest_plane_m is the least y (distance from the
     * wall's plane) anywhere; with `around` (a boulder's convex footprint) it's the least distance from that instead,
     * level or, over it, above `around_top_m` (its highest point; null: it's never flown over).
     */
    @Serializable
    data class Rules(
        val nearest_plane_m: Double,
        val clear_m: Double = nearest_plane_m,
        val relief_m: Double = 0.0,
        val lowest_m: Double,
        val highest_m: Double,
        val speed_ms: Double = 1.5,
        val battery_min: Double = 18.0,
        val box: Box,
        val around: List<List<Double>>? = null,
        val around_top_m: Double? = null,
    )

    @Serializable
    data class Battery(val from: Int = 0, val to: Int = 0, val minutes: Double = 0.0)

    @Serializable
    data class Waypoint(
        val n: Int = 0, val battery: Int = 0, val kind: String = "", val name: String = "",
        val x: Double, val y: Double, val z: Double, val turn: Double = 0.0, val tilt: Double = 0.0,
        val only_while_rock: String? = null,        // "up" | "left" | "right"
        val via: Boolean = false,                   // only on the way (round a boulder): flown through, not photographed
        val lat: Double? = null, val lng: Double? = null, val heading: Double? = null,
    ) {
        val place: Place get() = Place(x, y, z, turn, tilt)
    }

    /** One step of the rail a climber is followed along: where the drone is while the climber is at `climber`. */
    @Serializable
    data class RailStep(
        val x: Double, val y: Double, val z: Double, val turn: Double = 0.0, val tilt: Double = 0.0,
        val climber: List<Double> = emptyList(),
    ) {
        val place: Place get() = Place(x, y, z, turn, tilt)
    }

    /** With no line: the part of the wall (s along, h up, metres) the climber may be on. */
    @Serializable
    data class Sheet(val s0: Double, val s1: Double, val h0: Double, val h1: Double)

    @Serializable
    data class Follow(
        val line: String? = null, val name: String = "",
        val turn: Double = 0.0, val up: Double = 0.0, val away_m: Double,
        val rail: List<RailStep>? = null, val sheet: Sheet? = null, val length_m: Double = 0.0,
    )

    companion object {
        const val FORMAT = "bouldermesh-flight"
        const val VERSION = 2
        private val json = Json { ignoreUnknownKeys = true; isLenient = true }

        /** Reads a plan file. Throws IllegalArgumentException, with a sentence to show, for anything that isn't one. */
        fun parse(text: String): FlightPlan {
            val plan = try {
                json.decodeFromString(serializer(), text)
            } catch (e: Exception) {
                throw IllegalArgumentException("This isn't a flight plan the app can read: ${e.message?.lineSequence()?.firstOrNull()}")
            }
            require(plan.format == FORMAT) { "This file isn't a BoulderMesh flight plan." }
            require(plan.version == VERSION) {
                "This plan is version ${plan.version} and the app flies version $VERSION: " +
                    if (plan.version < VERSION) "approve it again on the site." else "update the app."
            }
            return plan
        }
    }
}
