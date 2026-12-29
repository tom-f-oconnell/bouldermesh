package sh.boulderme.flyer

import sh.boulderme.core.fly.Own
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class WarningsTest {
    @Test fun nothingWrongSaysNothing() {
        assertTrue(Warnings.of(Flags(flying = true)).isEmpty())
        assertTrue(Warnings.of(Flags(flying = false, homeSet = false, gpsLevel = 0)).isEmpty())      // on the ground, GPS still to come
        val w = Warnings(); assertNull(w.strip()); assertTrue("nothing wrong" in w.text { "$it" })
    }

    @Test fun theStatesFlagsInWordsWithTheFlagAsTheCode() {
        val all = Warnings.of(Flags(flying = true, batteryLow = true, wind = 2, gpsLevel = 2, homeSet = false, goingHome = "GO_UP_TO_HEIGHT", confirmLanding = true))
        assertEquals(6, all.size)
        assertTrue(all.all { it.code.startsWith("FlightControllerState.") && it.advice.isNotBlank() })
        assertTrue(all.first { "wind" in it.text }.serious); assertTrue("LEVEL_2" in all.first { "wind" in it.text }.code)
        assertTrue("GO_UP_TO_HEIGHT" in all.first { "returning" in it.text }.code)
        assertFalse(all.first { "GPS" in it.text }.serious)
        // the worse battery warning stands for both; a caution about wind isn't serious
        assertEquals(1, Warnings.of(Flags(batteryLow = true, batterySerious = true)).size)
        assertFalse(Warnings.of(Flags(wind = 1)).single().serious)
    }

    @Test fun keepsWhenEachBeganAndWhatIsOver() {
        val w = Warnings()
        val wind = Warning("The wind is strong", "Fly with care", "x", false); val motor = Warning("Motor 2 is blocked", "Check it", "DJI FLIGHT_CONTROLLER 30021", false)
        w.set("state", listOf(wind), 1000); w.set("dji", listOf(motor, motor), 2000)
        assertEquals(listOf(1000L, 2000L), w.now.map { it.sinceMs })
        w.set("state", listOf(wind, Warning("The battery is low", "Land", "y", true)), 3000)
        assertEquals(listOf("The battery is low", "The wind is strong", "Motor 2 is blocked"), w.now.map { it.text })       // the serious first
        assertEquals(1000L, w.now.first { it.text == wind.text }.sinceMs)
        assertEquals("The battery is low (and 2 more). Tap for more.", w.strip())
        w.set("dji", emptyList(), 4000)
        assertEquals(2, w.now.size); assertEquals(listOf(motor.copy(sinceMs = 2000) to 4000L), w.earlier())
        val text = w.text { "t$it" }
        assertTrue("Code: DJI FLIGHT_CONTROLLER 30021." in text && "From t2000 to t4000." in text && "‼ The battery is low." in text && "Since t3000." in text, text)
    }

    @Test fun whatTheDroneDoesItselfReachesThePilot() {
        assertEquals(Own.GOING_HOME, Sticks.telemetry(Sticks.Raw(goingHome = true, landingItself = true), 0).own)
        assertEquals(Own.LANDING, Sticks.telemetry(Sticks.Raw(landingItself = true), 0).own)
        val t = Sticks.telemetry(Sticks.Raw(wind = 7, ground = 3.5f), 0)
        assertEquals(Own.NONE, t.own); assertEquals(2, t.wind); assertEquals(3.5, t.groundM!!, 1e-6)
        assertNull(Sticks.telemetry(Sticks.Raw(), 0).groundM); assertNull(Sticks.telemetry(Sticks.Raw(ground = 0f), 0).groundM)
    }
}
