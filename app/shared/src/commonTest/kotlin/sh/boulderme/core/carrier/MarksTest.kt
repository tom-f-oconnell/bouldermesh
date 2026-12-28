package sh.boulderme.core.carrier

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class MarksTest {
    @Test fun placesTheCameraAsItWasPut() {
        for (turn in listOf(0.0, 30.0, -100.0)) for (some in listOf(listOf(0, 1, 2, 3, 4, 5, 6), listOf(5), listOf(1, 4))) {
            val p = Marks.place(Marks.picture(0.2, -0.1, 1.5, turn, 1280, 720, 66.0).filterKeys { it in some }, 1280, 720, 66.0)!!
            assertEquals(0.2, p.ahead, 1e-6); assertEquals(-0.1, p.right, 1e-6); assertEquals(1.5, p.below, 1e-6); assertEquals(turn, p.turnDeg, 1e-6)
        }
    }

    /** A camera turned clockwise sees the carrier's nose to the left: the same turn, and the same sign, as the landing's. */
    @Test fun agreesWithTheCarriersOwnView() {
        val a = fromCarrier(0, 0.3, -0.2, 1.0, 40.0)
        // the nose, a metre ahead of the middle on the tray, seen by a camera turned 40 degrees clockwise, is to the left
        val pic = Marks.picture(a.forward, a.right, a.below, 40.0, 1280, 720, 66.0)
        val up = pic.getValue(4)[0] - pic.getValue(6)[0]
        assertEquals(true, up < 0)
        val p = Marks.place(pic, 1280, 720, 66.0)!!
        assertEquals(a.forward, p.ahead, 1e-6); assertEquals(a.right, p.right, 1e-6)
    }

    @Test fun refusesMarksThatArentOnATray() {
        assertNull(Marks.place(emptyMap(), 1280, 720, 66.0)); assertNull(Marks.place(mapOf(99 to List(8) { 1.0 }), 1280, 720, 66.0))
        val pic = Marks.picture(0.0, 0.0, 1.0, 0.0, 1280, 720, 66.0).toMutableMap()
        pic[0] = pic.getValue(3); assertNull(Marks.place(pic, 1280, 720, 66.0))
    }
}
