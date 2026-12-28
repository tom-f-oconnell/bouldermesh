package sh.boulderme.flyer

import android.graphics.Bitmap
import sh.boulderme.core.fly.EyesPicture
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

    /** `grey`: the plan's photo, upright, w*h bytes. `people`: null tells of no climber. Rock is told by colour alone. `view` reads a view of the plan's mesh. */
    fun eyes(plan: FlightPlan, grey: ByteArray, w: Int, h: Int, people: PersonDetector?, view: (FlightPlan.View) -> EyesPicture): PhotoEyes =
        PhotoEyes(plan, grey, w, h, people, pictures = if (plan.views.isEmpty()) null else view)

    /** A picture as grey, a byte a pixel; it's no longer usable after. */
    fun grey(bitmap: Bitmap): ByteArray {
        val w = bitmap.width; val h = bitmap.height
        val px = IntArray(w * h); bitmap.getPixels(px, 0, w, 0, 0, w, h); bitmap.recycle()
        return ByteArray(w * h) { i -> val c = px[i]; ((((c shr 16) and 255) * 77 + ((c shr 8) and 255) * 150 + (c and 255) * 29) shr 8).toByte() }
    }
}
