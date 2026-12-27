package sh.boulderme.flyer

import sh.boulderme.core.fly.FlightPlan
import sh.boulderme.core.fly.PersonDetector
import sh.boulderme.core.fly.Phase
import sh.boulderme.core.fly.PhotoEyes
import sh.boulderme.core.fly.Pilot
import sh.boulderme.core.fly.Place
import sh.boulderme.core.fly.Press
import sh.boulderme.core.fly.Seen
import sh.boulderme.core.fly.Telemetry

/*
 * The one place the shared pilot and vision (sh.boulderme.core.fly: Pilot, PhotoEyes) are made for a plan, and the
 * pilot's answers put as the loop wants them. Nothing here decides anything.
 */
object Wiring {
    class PilotBrain(val pilot: Pilot) : Brain {
        override fun step(nowMs: Long, t: Telemetry, seen: List<Seen>): Step {
            val s = pilot.step(nowMs, t, seen)
            return Step(s.command, s.control, s.photo != null, s.phase.name.lowercase().replace('_', ' ') + ": " + s.say, s.phase == Phase.DONE)
        }
        override fun press(p: Press): Boolean = pilot.press(p)
        override fun about(): Place? = pilot.place
    }

    fun brain(plan: FlightPlan): PilotBrain = PilotBrain(Pilot(plan))

    /** `grey`: the plan's photo, upright, w*h bytes. `people`: null tells of no climber. Rock is told by colour alone. */
    fun eyes(plan: FlightPlan, grey: ByteArray, w: Int, h: Int, people: PersonDetector?): PhotoEyes = PhotoEyes(plan, grey, w, h, people)
}
