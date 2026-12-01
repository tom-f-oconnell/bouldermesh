package sh.boulderme.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ListingTest {
    @Test
    fun newestFirstThenByName() {
        val rows = listOf(MeshRow("a", "Bravo", created = 10.0), MeshRow("b", "alpha", created = 10.0), MeshRow("c", "Old"), MeshRow("d", "New", created = 50.0))
        assertEquals(listOf("d", "b", "a", "c"), newestFirst(rows, { it.created }, { it.name }).map { it.id })
    }

    @Test
    fun planFinishedFallsBackToWhenItWasMade() {
        assertEquals(7.0, Plan(made = 7.0).finished)
        assertEquals(3.0, Plan(made = 7.0, created = 3.0).finished)
    }

    @Test
    fun autoGetSettingAndWhenItMay() {
        assertEquals(AutoGet.WIFI, AutoGet.of(null))
        assertEquals(AutoGet.WIFI, AutoGet.of("nonsense"))
        assertEquals(AutoGet.NEVER, AutoGet.of("never"))
        assertEquals(AutoGet.ALWAYS, AutoGet.NEVER.next)
        assertTrue(AutoGet.ALWAYS.allows(online = true, onWifi = false))
        assertFalse(AutoGet.ALWAYS.allows(online = false, onWifi = false))
        assertFalse(AutoGet.WIFI.allows(online = true, onWifi = false))
        assertTrue(AutoGet.WIFI.allows(online = true, onWifi = true))
        assertFalse(AutoGet.NEVER.allows(online = true, onWifi = true))
    }

    @Test
    fun autoGetDueOnlyMeshedNotHeldAndNotGotBefore() {
        val statuses = mapOf(
            "p1" to UploadStatus("done", "m1"),
            "p2" to UploadStatus("running"),                        // not meshed yet
            "p3" to UploadStatus("done", "m3", meshGone = true),    // its mesh is gone
            "p4" to UploadStatus("done", "m4"),                     // on the phone already
            "p5" to UploadStatus("done", "m5"),                     // got before, then removed
            "p6" to UploadStatus("queued", "m6"),                   // meshed, being made again
            "p7" to UploadStatus("done", "m1"),                     // two captures into one mesh
        )
        assertEquals(listOf("m1", "m6"), AutoGet.due(listOf("p1", null, "p2", "p3", "p4", "p5", "p6", "p7", "p8"), statuses, setOf("m4"), setOf("m5")))
    }
}
