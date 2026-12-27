package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.ln
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class EyesPeopleTest {
    private fun put(out: FloatArray, row: Int, cx: Float, cy: Float, w: Float, h: Float, there: Float, person: Float) {
        floatArrayOf(cx, cy, ln(w), ln(h), there, person).copyInto(out, row * EyesPeople.ROW)
    }

    @Test fun boxesAreInFractionsOfThePictureAndMerged() {
        val out = FloatArray(EyesPeople.CELLS * EyesPeople.ROW)
        val first = 52 * 52                                     // the grid of 16s: its cell (10, 5)
        put(out, first + 5 * 26 + 10, 0.5f, 0.5f, 2f, 4f, 0.9f, 0.9f)
        put(out, first + 5 * 26 + 11, -0.4f, 0.5f, 2f, 4f, 0.8f, 0.8f)      // the same person from the next cell
        put(out, first + 9 * 26 + 2, 0.5f, 0.5f, 2f, 4f, 0.9f, 0.1f)        // something, but no person
        var given: FloatArray? = null
        val people = EyesPeople { given = it; out }.find(ByteArray(640 * 360 * 3) { if (it % 3 == 0) 200.toByte() else 10 }, 640, 360)
        assertEquals(1, people.size)
        val b = people[0]
        assertTrue(abs(b.u - 168.0 / 416) < 1e-6 && abs(b.v - 88.0 / 234) < 1e-6 && abs(b.h - 64.0 / 234) < 1e-6, "$b")
        val x = given!!; val n = EyesPeople.SIDE * EyesPeople.SIDE
        assertEquals(listOf(10f, 10f, 200f), listOf(x[0], x[n], x[2 * n]), "blue first, red last")
        assertEquals(114f, x[n - 1], "under the picture")
    }

    @Test fun anAnswerOfAnotherShapeIsNobody() {
        assertEquals(emptyList(), EyesPeople { FloatArray(7) }.find(ByteArray(12), 2, 2))
        assertEquals(emptyList(), EyesPeople { null }.find(ByteArray(12), 2, 2))
    }
}
