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
            "p8" to UploadStatus("done", "m8", splat = true),       // the scenery alone: a splat, no mesh to get
        )
        assertEquals(listOf("m1", "m6"), AutoGet.due(listOf("p1", null, "p2", "p3", "p4", "p5", "p6", "p7", "p8"), statuses, setOf("m4"), setOf("m5")))
    }

    @Test
    fun updatesOnlyChangedNotBeingCapturedGotOrTried() {
        val have = listOf("same", "changed", "rebuilt", "gone", "unsent", "getting", "newer-getting", "tried", "tried-older", "unasked").associateWith { "k1" }
        val fresh = mapOf("same" to MeshFresh("k1"), "changed" to MeshFresh("k2"), "rebuilt" to MeshFresh(newer = "r2"), "gone" to MeshFresh(gone = true),
            "unsent" to MeshFresh("k2"), "getting" to MeshFresh("k2"), "newer-getting" to MeshFresh(newer = "n2"), "tried" to MeshFresh("k2"), "tried-older" to MeshFresh("k3"))
        assertEquals(listOf("changed", "rebuilt", "tried-older"),
            AutoGet.updates(have, fresh, listOf("unsent", null), setOf("getting", "n2"), setOf("tried k2", "tried-older k2")))
    }
}
