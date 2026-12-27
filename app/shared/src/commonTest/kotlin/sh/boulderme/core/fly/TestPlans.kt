package sh.boulderme.core.fly

import kotlin.math.cos
import kotlin.math.sin

/*
 * Plans for the pilot's tests. Version 2 of backend/flightplan.py's to_fly() hadn't landed when these were written,
 * so EXAMPLE is written by hand to the contract (/tmp/flight/contract2.md) and the rest are built the way the
 * planner builds them: every distance from the rock is relief_m + what was asked.
 */
object TestPlans {
    /** A small plan file as the server would give it, with every field the contract names. */
    const val EXAMPLE = """{"format":"bouldermesh-flight","version":2,"flight":"0123456789ab","name":"Example wall","key":"k1",
 "approved":{"at":"2026-12-27T15:00:00Z","by":"tom","key":"k1"},"drone":"DJI Mini 2","units":"metres and degrees",
 "frame":"x: right along the wall, facing it; y: out from the wall; z: up from the wall's foot.",
 "camera":{"f35":24,"width":4000,"height":3000},
 "photo":{"w":4000,"h":3000,"hfov":66,"pitch":5,"roll":0},
 "wall":{"origin":[0,-1.6,12],"along":[1,0,0],"up":[0,1,0],"normal":[0,0,-1],"lean":0,"turn":0,"away":12},
 "face":[[-5,0],[5,0],[5,8],[-5,8]],
 "photographer":{"x":0,"y":12,"z":1.6},
 "start":{"x":0,"y":10,"z":3,"turn":0,"tilt":0,"lat":45.0001,"lng":7.0001,"heading":120},
 "rules":{"nearest_plane_m":4,"clear_m":3,"relief_m":1,"lowest_m":2,"highest_m":60,"speed_ms":1.5,"battery_min":18,
          "box":{"x0":-6,"x1":6,"y0":2,"y1":12},"around":null},
 "batteries":[{"from":0,"to":3,"minutes":2.5}],
 "waypoints":[
  {"n":0,"battery":0,"kind":"face","name":"The face","x":-2,"y":9,"z":3,"turn":0,"tilt":0},
  {"n":1,"battery":0,"kind":"face","name":"The face","x":-2,"y":9,"z":6,"turn":0,"tilt":0},
  {"n":2,"battery":0,"kind":"face","name":"The face","x":-2,"y":9,"z":11,"turn":0,"tilt":0,"only_while_rock":"up"},
  {"n":3,"battery":0,"kind":"hold","name":"Crimp","x":1,"y":4,"z":3,"turn":10,"tilt":-10,"lat":45.00012,"lng":7.00011,"heading":130}],
 "follow":{"line":"a1","name":"Left arete","turn":30,"up":10,"away_m":6,"length_m":1.0,"rail":[
  {"x":3,"y":5.1,"z":2.5,"turn":-30,"tilt":-10,"climber":[0,0.3,1.5]},
  {"x":3,"y":5.1,"z":3.0,"turn":-30,"tilt":-10,"climber":[0,0.3,2.0]},
  {"x":3,"y":5.1,"z":3.5,"turn":-30,"tilt":-10,"climber":[0,0.3,2.5]}]},
 "something_new":true}"""

    private fun rad(d: Double) = d * kotlin.math.PI / 180

    private fun finish(ws: List<FlightPlan.Waypoint>, start: Place, rules: FlightPlan.Rules, follow: FlightPlan.Follow?): FlightPlan {
        val all = ws.map { it.place } + start + (follow?.rail?.map { it.place } ?: emptyList())
        val box = FlightPlan.Box(all.minOf { it.x } - 2, all.maxOf { it.x } + 2, all.minOf { it.y } - 2, all.maxOf { it.y } + 2)
        val numbered = ws.mapIndexed { n, w -> w.copy(n = n) }
        return FlightPlan(
            format = FlightPlan.FORMAT, version = FlightPlan.VERSION, name = "Test", drone = "DJI Mini 2",
            start = FlightPlan.Start(start.x, start.y, start.z, start.turn, start.tilt), rules = rules.copy(box = box),
            batteries = numbered.groupBy { it.battery }.map { (_, v) -> FlightPlan.Battery(v.first().n, v.last().n, 5.0) },
            waypoints = numbered, follow = follow,
        )
    }

    /**
     * A wall 10 m wide and 8 m high as the photo shows it: the face in columns (and on up, and out to the sides, while
     * there's rock), then on a second battery a line from three angles and a hold from as near as the rules allow.
     */
    fun wall(clear: Double = 3.0, relief: Double = 1.0, faceAway: Double = 8.0, lineAway: Double = 5.0, holdAway: Double = clear,
             beyond: Boolean = true, follow: Boolean = false): FlightPlan {
        val ws = ArrayList<FlightPlan.Waypoint>()
        fun add(battery: Int, kind: String, name: String, x: Double, y: Double, z: Double, turn: Double = 0.0, tilt: Double = 0.0, rock: String? = null) {
            ws += FlightPlan.Waypoint(0, battery, kind, name, x, y, z, turn, tilt, rock)
        }
        for (x in listOf(-4.0, -2.0, 0.0, 2.0, 4.0)) {
            for (z in listOf(2.0, 4.0, 6.0, 8.0)) add(0, "face", "The face", x, relief + faceAway, z)
            if (beyond) for (z in listOf(10.0, 12.0)) add(0, "face", "The face", x, relief + faceAway, z, rock = "up")
        }
        if (beyond) {
            for (x in listOf(6.5, 8.5)) add(0, "face", "The face", x, relief + faceAway, 4.0, rock = "right")
            for (x in listOf(-6.5, -8.5)) add(0, "face", "The face", x, relief + faceAway, 4.0, rock = "left")
        }
        for (a in listOf(-20.0, 0.0, 20.0)) for (z in listOf(2.5, 4.0, 5.5, 7.0)) {
            add(1, "line", "Left arete", -(relief + lineAway) * sin(rad(a)) / cos(rad(a)), relief + lineAway, z, a)
        }
        for ((dx, tilt) in listOf(-0.5 to 0.0, 0.5 to 0.0, 0.0 to -15.0)) add(1, "hold", "Crimp", 1.0 + dx, relief + holdAway, 3.0 - (relief + holdAway) * sin(rad(tilt)), 0.0, tilt)
        val rules = FlightPlan.Rules(clear + relief, clear, relief, 2.0, 60.0, 1.5, 18.0, FlightPlan.Box(0.0, 0.0, 0.0, 0.0))
        return finish(ws, Place(0.0, relief + faceAway + 1, 3.0, 0.0, 0.0), rules, if (follow) rail(relief) else null)
    }

    /** A climber's way straight up the wall at x = 0, and the drone's rail 6 m off it, 30 degrees round and 10 up. */
    fun rail(relief: Double = 1.0, away: Double = 6.0): FlightPlan.Follow {
        val steps = (0..14).map { k ->
            val h = 1.0 + 0.5 * k
            FlightPlan.RailStep(away * sin(rad(30.0)) * cos(rad(10.0)), 0.3 + away * cos(rad(30.0)) * cos(rad(10.0)), h + away * sin(rad(10.0)), -30.0, -10.0, listOf(0.0, 0.3, h))
        }
        return FlightPlan.Follow("a1", "Left arete", 30.0, 10.0, away, steps, null, 7.0)
    }

    /** Only following: no waypoints at all. */
    fun onlyFollow(): FlightPlan = wall().let { p -> finish(emptyList(), Place(3.0, 6.5, 2.5, -30.0, -10.0), p.rules, rail()) }

    /** A boulder 3 m square flown round in one ring, each waypoint looking at its middle. */
    fun boulder(clear: Double = 3.0, relief: Double = 1.0, out: Double = 0.5): FlightPlan {
        val foot = listOf(listOf(-1.5, 0.0), listOf(1.5, 0.0), listOf(1.5, -3.0), listOf(-1.5, -3.0))
        val r = 2.1214 + clear + relief + out
        val ws = (0 until 12).map { k ->
            val a = 30.0 * k
            FlightPlan.Waypoint(0, 0, "around", "Round the boulder", r * sin(rad(a)), -1.5 + r * cos(rad(a)), 2.5, Pilot.wrap(-a), -10.0)
        }
        val rules = FlightPlan.Rules(clear + relief, clear, relief, 2.0, 60.0, 1.5, 18.0, FlightPlan.Box(0.0, 0.0, 0.0, 0.0), foot)
        return finish(ws, Place(0.0, -1.5 + r + 1.0, 2.5, 0.0, -10.0), rules, null)
    }

    /** No wind, no noise, no dropouts, the rock where the plan says: for tests of one rule at a time. */
    val CALM = World(rockNearerM = 0.0, bumpM = 0.0, rockTopM = 100.0, rockLeftM = -100.0, rockRightM = 100.0, gustMs = 0.0, velNoiseMs = 0.0,
        velBiasMs = 0.0, gpsDriftM = 0.0, baroDriftM = 0.0, compassOffDeg = 0.0, poseSdM = 0.02, poseBiasM = 0.0, poseWildShare = 0.0,
        dropEveryS = 1e12, startOffM = 0.5)
}
