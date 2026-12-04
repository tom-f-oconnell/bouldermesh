package sh.boulderme.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class UnitsTest {
    @Test
    fun lengths() {
        assertEquals("30 cm", Units.step(0.34, false)); assertEquals("1.4 m", Units.step(1.42, false)); assertEquals("2 m", Units.step(2.0, false))
        assertEquals("13 in", Units.step(0.34, true)); assertEquals("4.5 ft", Units.step(1.42, true))
        assertEquals("2.4 m", Units.metres(2.43, false)); assertEquals("12 m", Units.metres(12.4, false))
        assertEquals("8 ft", Units.metres(2.43, true)); assertEquals("41 ft", Units.metres(12.4, true))
        assertEquals("40 m", Units.distance(43.0, false)); assertEquals("1.3 km", Units.distance(1270.0, false))
        assertEquals("140 ft", Units.distance(43.0, true)); assertEquals("0.8 mi", Units.distance(1270.0, true))
        assertEquals("0.7 mm", Units.small(0.0007, false)); assertEquals("3.2 cm", Units.small(0.032, false))
        assertEquals("0.03 in", Units.small(0.0007, true)); assertEquals("1.3 in", Units.small(0.032, true))
    }

    @Test
    fun heights() {
        assertEquals("178 cm", Units.height(178.0, false)); assertEquals("5'10\"", Units.height(178.0, true))
        assertEquals("+6 cm", Units.diff(6.0, false)); assertEquals("−2 in", Units.diff(-5.0, true))
        assertEquals("5'9\"", Units.heightText(175.3, true)); assertEquals("172.5", Units.heightText(172.5, false))
        for (t in listOf("5'9\"", "5' 9", "5 9", "5ft 9in", "69 in", "69", "5′9″", "5'9''")) assertEquals(175.3, Units.parseHeight(t, true), t)
        assertEquals(182.9, Units.parseHeight("6'", true)); assertEquals(182.9, Units.parseHeight("6", true))
        assertEquals(172.5, Units.parseHeight("172,5", false)); assertEquals(172.0, Units.parseHeight("172 cm", false))
        assertNull(Units.parseHeight("tall", true)); assertNull(Units.parseHeight("", false))
    }

    @Test
    fun profilesInEither() {
        assertEquals("5'8\" tall, 5'10\" wingspan (ape index +2 in)", Profiles.sizeSaid(Profile("x", heightCm = 172.0, wingspanCm = 178.0), imperial = true))
        assertEquals(175.3 to null, Profiles.cm("5'9\"", Profiles.HEIGHT_CM, "Height", imperial = true))
        assertEquals(175.0 to null, Profiles.cm("5'9\"", 175.0, Profiles.HEIGHT_CM, "Height", imperial = true))     // as it began: not rounded
        assertEquals("Height is from 3'3\" to 7'7\"", Profiles.cm("2'", Profiles.HEIGHT_CM, "Height", imperial = true).second)
        assertEquals("Height is in feet and inches, as 5'9\"", Profiles.cm("tall", Profiles.HEIGHT_CM, "Height", imperial = true).second)
        assertEquals("&units=imperial", run { val was = Units.imperial; Units.imperial = true; Units.param().also { Units.imperial = was } })
        assertEquals(true, Units.resolve(Units.Choice.LOCAL, true)); assertEquals(false, Units.resolve(Units.Choice.METRIC, true))
        assertEquals(Units.Choice.LOCAL, Units.Choice.of("nonsense"))
    }
}
