package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class TrailTest {
    private fun fix(s: Int, lat: Double = 34.0123456, vUp: Double = 0.0, vEast: Double = 0.0) = Fix(1_000_000L + s * 1000, lat, -116.5, 12.5, 90.0, 0.0, vEast, vUp, 55, 12, true)

    @Test fun aLineComesBackAsItWasAndACutOneDoesnt() {
        val f = fix(3, vUp = -4.0)
        assertEquals(f, Fix.parse(f.line()))
        for (n in 0 until f.line().length) assertNull(Fix.parse(f.line().take(n)), "$n")
        assertNull(Fix.parse(f.line().replace("34.0123456", "934.0")))
    }

    @Test fun theLastFewAreApart() {
        val got = Trail.last((0..60).map { fix(it) })
        assertEquals(listOf(60, 57, 54, 51, 48), got.map { ((it.wallMs - 1_000_000) / 1000).toInt() })
        assertEquals(emptyList(), Trail.last(emptyList()))
    }

    @Test fun whereAndWhichWay() {
        assertTrue(abs(Trail.metres(34.0, -116.0, 34.001, -116.0) - 111.2) < 0.5)
        assertEquals("east", Trail.way(34.0, -116.0, 34.0, -115.999))
        assertEquals("south-west", Trail.way(34.0, -116.0, 33.999, -116.0012))
        assertEquals("coming down at 6.0 m/s", Trail.moving(fix(0, vUp = -6.0)))
        assertEquals("going east at 2.0 m/s", Trail.moving(fix(0, vEast = 2.0)))
        assertEquals("hovering", Trail.moving(fix(0)))
        assertEquals("34.012346, -116.500000", Trail.coordinates(fix(0)))
        assertEquals("geo:34.012346,-116.500000?q=34.012346,-116.500000(Drone)", Trail.geo(fix(0)))
    }
}
