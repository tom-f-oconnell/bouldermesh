package sh.boulderme.core.carrier

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** Against messages made by pymavlink. */
class MavTest {
    private fun hex(s: String) = ByteArray(s.length / 2) { s.substring(2 * it, 2 * it + 2).toInt(16).toByte() }
    private val all = listOf(
        "fd0900000001010000000a000000010381040385db",
        "fd1c0000000101210000e8030000790e781407b3b9b9a0f0190094880100dc0530f800002823eaf4",
        "fd1f0000000101010000000000000000000000000000000044acb004000000000000000000000000572d72",
        "fd080000000101a800000000b442000090400635",
        "fd0300000001014d000090010464b4",
        "fd260000000101f60000efcdab0000fd431400a1aab940420f0000000000000003000000004e31000000000000000101ed6f"
    )

    @Test fun readsWhatPymavlinkWritesInAnyPieces() {
        for (size in listOf(1, 7, 1000)) {
            val c = Mav.Carrier(); val lines = ArrayList<String>(); var n = 0
            val r = Mav.Reader({ lines += it }) { n++; c.hear(it, 5) }
            val bytes = hex("00fd13") + all.take(3).map(::hex).reduce(ByteArray::plus) + "{\"a\":1}\n".encodeToByteArray() + all.drop(3).map(::hex).reduce(ByteArray::plus)
            bytes.toList().chunked(size).forEach { r.take(it.toByteArray()) }
            assertEquals(6, n, "in pieces of $size"); assertEquals(listOf("{\"a\":1}"), lines)
            assertTrue(c.armed); assertEquals("auto", c.mode); assertEquals(44.1, c.volts); assertEquals(87, c.percent); assertEquals(4.5, c.windMs)
            assertNotNull(c.refused)
        }
    }

    @Test fun placesTheCarrier() {
        val c = Mav.Carrier(); val r = Mav.Reader { c.hear(it, 5) }
        for (m in listOf(0, 5, 1)) r.take(hex(all[m]))
        val s = c.said!!
        assertEquals(34.3412345, s.lat, 1e-9); assertEquals(-117.9012345, s.lng, 1e-9); assertEquals(100.5, s.heightM); assertEquals(25.0, s.speedMs); assertEquals(1, s.traffic)
    }

    @Test fun writesWhatPymavlinkWrites() {
        // but for the number in the row and so the checksum
        fun same(a: ByteArray, b: ByteArray) = assertEquals(b.toList().filterIndexed { i, _ -> i != 4 && i < b.size - 2 }, a.toList().filterIndexed { i, _ -> i != 4 && i < a.size - 2 })
        same(Mav.arm(), hex("fd2000000001bf4c00000000803f000000000000000000000000000000000000000000000000900101018451"))
        same(Mav.heartbeat(), hex("fd0900000001bf000000000000001208000403aec6"))
        var back = 0; Mav.Reader { back++ }.take(Mav.arm() + Mav.heartbeat() + Mav.mode(Mav.AUTO)); assertEquals(3, back)
    }
}
