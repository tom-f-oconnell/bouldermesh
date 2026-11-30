package sh.boulderme.core

import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/**
 * What the apps ask of a camera's exposure, where the phone lets them: a shutter no longer than CAP_S, with the gain
 * turned up instead, so that a hand's shake smears a full-size photo little; and in sunlight a little less exposure
 * than the camera would give, for sunlit rock not to blow out (its shadows have the room: the gain is at its least).
 */
object Exposure {
    const val CAP_S = 1.0 / 120       // a photo's shutter is open no longer than this, while the gain can make it up
    const val SUN_S = 1.0 / 250       // the camera's own shutter this short or shorter: sunlight
    const val SHADE_S = 1.0 / 160     // and this long or longer: not
    const val SUN_EV = -0.5           // how much less a photo in sunlight is exposed, in stops

    /**
     * The stops to expose by, off what the camera would choose: SUN_EV in sunlight, 0 out of it, and as it `was` in
     * between, so that it doesn't flicker.
     * @param exposureS the camera's shutter time now
     * @param told whether that's with `was` applied (a camera asked to expose so: the iPhone's), or the camera's own
     *   choice whatever `was` (one whose stills alone are exposed so: StillCamera's)
     */
    fun bias(was: Double, exposureS: Double, told: Boolean = true): Double {
        val unbiased = if (told) exposureS / 2.0.pow(was) else exposureS      // what it would be with none
        return when { unbiased <= SUN_S -> SUN_EV; unbiased >= SHADE_S -> 0.0; else -> was }
    }

    /**
     * A still's shutter time and gain (ISO), from the camera's own for the frames it's showing: as much light in all,
     * less `biasEv` stops, with the shutter no longer than CAP_S or than the camera's own, and the gain within what
     * the sensor has (the shutter makes up what the gain can't).
     */
    fun still(exposureS: Double, iso: Double, biasEv: Double, isoLeast: Double, isoMost: Double): Pair<Double, Double> {
        val light = exposureS * iso * 2.0.pow(biasEv)
        val gain = max(isoLeast, min(isoMost, light / min(exposureS, CAP_S)))
        return light / gain to gain
    }
}
