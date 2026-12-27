package sh.boulderme.flyer

import sh.boulderme.core.fly.Command
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SticksTest {
    // the trap: in velocity mode DJI's "roll" is forward speed and its "pitch" is speed to the right
    @Test fun forwardGoesInRollAndRightInPitch() {
        assertEquals(Sticks.Sent(pitch = 0f, roll = 1f, yaw = 0f, throttle = 0f), Sticks.sent(Command(1.0, 0.0, 0.0, 0.0, 0.0)))
        assertEquals(Sticks.Sent(pitch = 1f, roll = 0f, yaw = 0f, throttle = 0f), Sticks.sent(Command(0.0, 1.0, 0.0, 0.0, 0.0)))
        assertEquals(Sticks.Sent(pitch = -0.5f, roll = -0.25f, yaw = 0f, throttle = 0f), Sticks.sent(Command(-0.25, -0.5, 0.0, 0.0, 0.0)))
    }

    @Test fun upIsPositiveThrottleAndClockwiseIsPositiveYaw() {
        assertEquals(Sticks.Sent(0f, 0f, 20f, 0.5f), Sticks.sent(Command(0.0, 0.0, 0.5, 20.0, 0.0)))
        assertEquals(Sticks.Sent(0f, 0f, -20f, -0.5f), Sticks.sent(Command(0.0, 0.0, -0.5, -20.0, 0.0)))
    }

    @Test fun holdIsAllZeros() { assertEquals(Sticks.Sent(0f, 0f, 0f, 0f), Sticks.sent(Command.HOLD)) }

    @Test fun nothingPastThePlansSpeedOrTheAppsOwnLimits() {
        val s = Sticks.sent(Command(99.0, -99.0, 99.0, -999.0, 0.0), speed = 1.5)
        assertEquals(Sticks.Sent(pitch = -1.5f, roll = 1.5f, yaw = -45f, throttle = 1.5f), s)
        assertEquals(3f, Sticks.sent(Command(99.0, 0.0, 0.0, 0.0, 0.0), speed = 50.0).roll)
        assertEquals(0f, Sticks.sent(Command(99.0, 0.0, 0.0, 0.0, 0.0), speed = -1.0).roll)
    }

    @Test fun notANumberIsZero() {
        assertEquals(Sticks.Sent(0f, 0f, 0f, 0f), Sticks.sent(Command(Double.NaN, Double.NaN, Double.NaN, Double.NaN, Double.NaN)))
    }

    @Test fun djiVelocityIsNorthEastDownSoUpIsMinusZ() {
        val t = Sticks.telemetry(Sticks.Raw(velocityX = 1f, velocityY = 2f, velocityZ = 3f, altitude = 4f), 7)
        assertEquals(1.0, t.vNorth); assertEquals(2.0, t.vEast); assertEquals(-3.0, t.vUp); assertEquals(4.0, t.heightM); assertEquals(7L, t.atMs)
    }

    @Test fun yawIsACompassBearing() {
        assertEquals(0.0, Sticks.compass(0.0)); assertEquals(90.0, Sticks.compass(90.0))
        assertEquals(270.0, Sticks.compass(-90.0)); assertEquals(180.0, Sticks.compass(-180.0)); assertEquals(180.0, Sticks.compass(180.0))
        assertEquals(270.0, Sticks.telemetry(Sticks.Raw(yaw = -90.0), 0).yawDeg)
    }

    @Test fun gimbalDownIsBelowZeroAsThePlanHasIt() {
        assertEquals(-30.0, Sticks.telemetry(Sticks.Raw(gimbalPitch = -30f), 0).tiltDeg)
        assertEquals(-30f, Sticks.tilt(-30.0)); assertEquals(-90f, Sticks.tilt(-120.0)); assertEquals(0f, Sticks.tilt(15.0)); assertEquals(0f, Sticks.tilt(Double.NaN))
    }

    @Test fun aPlaceOnlyWhenDjiHasOne() {
        assertNull(Sticks.telemetry(Sticks.Raw(), 0).lat)
        assertNull(Sticks.telemetry(Sticks.Raw(latitude = 0.0, longitude = 0.0), 0).lng)
        assertNull(Sticks.telemetry(Sticks.Raw(latitude = 181.0, longitude = 7.0), 0).lat)
        assertEquals(46.5, Sticks.telemetry(Sticks.Raw(latitude = 46.5, longitude = 7.5), 0).lat)
    }

    @Test fun gpsLevelIsNoughtToFive() {
        assertEquals(0, Sticks.telemetry(Sticks.Raw(gpsLevel = 255), 0).gps)
        assertEquals(3, Sticks.telemetry(Sticks.Raw(gpsLevel = 3), 0).gps)
        assertEquals(5, Sticks.telemetry(Sticks.Raw(gpsLevel = 9), 0).gps)
    }

    @Test fun aStickOffItsMiddleIsTouched() {
        assertFalse(Sticks.telemetry(Sticks.Raw(leftH = 20, rightV = -40), 0).stickTouched)
        assertTrue(Sticks.telemetry(Sticks.Raw(rightV = -200), 0).stickTouched)
        assertTrue(Sticks.telemetry(Sticks.Raw(leftH = 61), 0).stickTouched)
    }

    @Test fun theRateIsWhatDjiAsksFor() { assertTrue(Sticks.HZ in 5..25); assertEquals(50L, Sticks.PERIOD_MS) }
}
