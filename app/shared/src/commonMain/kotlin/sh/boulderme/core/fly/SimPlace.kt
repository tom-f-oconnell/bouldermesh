package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/**
 * Stands in for the camera while DJI's simulator runs: the drone sits on a desk, so its picture shows no wall to place
 * it by, and the pilot goes on nothing without that. Here it's placed by the simulator's own latitude, longitude and
 * height, as if it had been put down under the plan's start facing as the plan has it there. Rock is always ahead, and
 * there's never a climber. Never to be used for a real flight: GPS is metres out near rock.
 */
class SimPlace(private val plan: FlightPlan) {
    private var lat0: Double? = null
    private var lng0 = 0.0
    private var bearing = 0.0           // the compass bearing of turn 0, straight at the wall

    fun see(t: Telemetry): List<Seen> {
        val start = plan.start ?: return emptyList()
        val lat = t.lat ?: return emptyList(); val lng = t.lng ?: return emptyList()
        if (lat0 == null || !t.flying) { lat0 = lat; lng0 = lng; bearing = Pilot.wrap(t.yawDeg - start.turn) }      // until it takes off
        val from = lat0 ?: lat
        val north = (lat - from) * DEGREE_M; val east = (lng - lng0) * DEGREE_M * cos(from * PI / 180)
        val b = bearing * PI / 180
        val ahead = north * cos(b) + east * sin(b); val right = east * cos(b) - north * sin(b)
        val place = Place(start.x + right, start.y - ahead, t.heightM, Pilot.wrap(t.yawDeg - bearing), t.tiltDeg)
        return listOf(Seen.Pose(t.atMs, place, SD_M, MATCHES), Seen.Rock(t.atMs, 1.0))
    }

    companion object {
        private const val DEGREE_M = 111_320.0
        private const val SD_M = 0.1
        private const val MATCHES = 100
    }
}
