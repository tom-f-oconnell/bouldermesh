package sh.boulderme.core

import kotlin.math.cos
import kotlin.math.sin
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A gym's hold library on the phone: read as the server sends it, and what counts as a hold it knows. */
class HoldLibraryTest {
    private val yellow = listOf(84.0, -5.0, 80.0); private val blue = listOf(46.0, 10.0, -53.0); private val black = listOf(8.0, 0.0, 0.0)

    @Test fun aHoldIsKnownByItsColourAndAboutItsSize() {
        val lib = HoldLibrary(LibraryPack(gym = "0a1b2c3d", name = "The Wall", holds = listOf(
            LibraryHold("y-jug", rM = 0.08, hM = 0.06, full = true, labs = listOf(yellow)),
            LibraryHold("y-crimp", rM = 0.03, hM = 0.015, full = true, labs = listOf(yellow)),
            LibraryHold("b-part", rM = 0.08, hM = 0.06, full = false, labs = listOf(blue)),
            LibraryHold("two", rM = 0.06, hM = 0.04, full = true, labs = listOf(blue, black)))))
        assertTrue(lib.size == 4 && lib.full == 3)
        assertEquals("y-jug", lib.known(80.0, -2.0, 70.0, 0.07)?.id, "its colour in another light, about its size")
        assertEquals("y-crimp", lib.known(84.0, -5.0, 80.0, 0.035)?.id, "the nearest in size")
        assertNull(lib.known(84.0, -5.0, 80.0, 0.2), "far bigger than any yellow one it has")
        assertNull(lib.known(60.0, 45.0, 55.0, 0.08), "orange: no hold of that colour")
        assertNull(lib.known(46.0, 10.0, -53.0, 0.12), "a blue one it has only seen part of isn't known")
        assertEquals("two", lib.known(46.0, 10.0, -53.0, 0.07)?.id, "but one of a shape it knows all round, in blue or black, is")
        assertEquals("two", lib.known(12.0, 1.0, -1.0, 0.07)?.id)
        assertNull(lib.known(92.0, 0.0, 2.0, 0.07), "white isn't black")
        assertTrue(HoldLibrary.alike(84.0, -5.0, 80.0, 60.0, -3.0, 55.0) && !HoldLibrary.alike(84.0, -5.0, 80.0, 84.0, 0.0, 5.0), "chalked or shaded is still it; grey isn't yellow")
    }

    @Test fun whatTheServerSendsIsRead() {
        val lib = assertNotNull(HoldLibrary.parse("""{"v": 1, "gym": "0a1b2c3d", "name": "Gym near 34.1601, -118.1353", "holds": [
            {"id": "aa11bb22", "kind": "hold", "r_m": 0.0612, "h_m": 0.0431, "full": true, "labs": [[57.8, -54.5, 41.7]]},
            {"id": "cc33dd44", "kind": "volume", "r_m": 0.31, "h_m": 0.2, "full": false, "labs": [], "more": 1}]}"""))
        assertTrue(lib.pack.gym == "0a1b2c3d" && lib.size == 2 && lib.full == 1 && lib.pack.holds[1].kind == "volume" && lib.pack.holds[0].rM == 0.0612)
        assertEquals("aa11bb22", lib.known(55.0, -50.0, 40.0, 0.06)?.id)
        assertNull(HoldLibrary.parse("not json")); assertNull(HoldLibrary.parse(null))
        val near = assertNotNull(HoldLibrary.near("""{"gym": {"id": "0a1b2c3d", "name": "The Wall", "m": 212.4, "captures": 3, "holds": 6, "full": 5, "library": "/api/gyms/0a1b2c3d/library"}, "radius_m": 402.0}"""))
        assertTrue(near.id == "0a1b2c3d" && near.library == "/api/gyms/0a1b2c3d/library" && near.holds == 6 && near.m == 212.4)
        assertNull(HoldLibrary.near("""{"gym": null, "radius_m": 402.0}"""))
    }

    @Test fun aLibraryIsKeptForNoSignal() {
        val pack = LibraryPack(gym = "0a1b2c3d", holds = listOf(LibraryHold("aa11bb22", rM = 0.06, hM = 0.04, full = true, labs = listOf(yellow))))
        val here = KeptLibrary("0a1b2c3d", "The Wall", 34.1601, -118.1353, pack, at = 10.0)
        var kept = KeptLibraries.with(emptyList(), here)
        kept = KeptLibraries.with(kept, KeptLibrary("ffff0000", "Another", 34.2, -118.2, LibraryPack(), at = 20.0))
        kept = KeptLibraries.parse(KeptLibraries.write(kept))
        assertTrue(kept.size == 2 && kept[0].id == "ffff0000", "the newest first")
        assertTrue(kotlin.math.abs(KeptLibraries.metres(34.1601, -118.1353, 34.1601 + 400 / 111195.0, -118.1353) - 400) < 1)
        assertEquals("0a1b2c3d", KeptLibraries.near(kept, 34.1601 + 300 / 111195.0, -118.1353)?.id)
        assertNull(KeptLibraries.near(kept, 34.1601 + 500 / 111195.0, -118.1353), "further than the gym reaches")
        assertEquals(1, KeptLibraries.near(kept, 34.1601, -118.1353)!!.pack.holds.size)
        // got again, a gym's library takes its old one's place; only the newest few are kept
        kept = KeptLibraries.with(kept, here.copy(pack = LibraryPack(gym = "0a1b2c3d"), at = 30.0))
        assertTrue(kept.size == 2 && kept[0].id == "0a1b2c3d" && kept[0].pack.holds.isEmpty())
        for (i in 0 until 9) kept = KeptLibraries.with(kept, KeptLibrary("gym$i", lat = 1.0 * i, lng = 0.0, pack = LibraryPack(), at = 40.0 + i))
        assertEquals(KeptLibraries.KEEP_MOST, kept.size)
        assertTrue(KeptLibraries.parse("nonsense").isEmpty() && KeptLibraries.parse(null).isEmpty())
    }

    @Test fun theWallRoundASpotFromTrackedPoints() {
        // a wall overhanging by 20 degrees, its points a centimetre rough, with a hold's own points standing out from it
        val lean = 20 * kotlin.math.PI / 180
        val n = Vec3(0.0, -sin(lean), cos(lean)); val up = Vec3(0.0, cos(lean), sin(lean)); val right = Vec3(1.0, 0.0, 0.0)
        var seed = 7L
        fun rnd(): Double { seed = (seed * 6364136223846793005L + 1442695040888963407L); return ((seed ushr 33) % 2001L - 1000L) / 1000.0 }
        val at = Vec3(0.3, 1.8, 0.1)
        val wall = (0 until 160).map { at + right * (0.6 * rnd()) + up * (0.6 * rnd()) + n * (0.01 * rnd()) }
        val hold = (0 until 6).map { at + right * (0.03 * rnd()) + up * (0.03 * rnd()) + n * 0.04 }
        val eye = at + n * 1.5 + Vec3(0.2, -0.4, 0.0)
        val found = assertNotNull(wallNormal(wall + hold, at, eye))
        assertTrue(angleDeg(found, n) < 4, "within ${angleDeg(found, n)} degrees")
        assertTrue(angleDeg(assertNotNull(wallNormal(wall, at, at - n * 2.0)), -n) < 4, "it faces the phone, whichever side that is")
        assertNull(wallNormal(wall.take(8), at, eye), "too few points to say")
        assertNull(wallNormal(wall.filter { it.distance(at) > 0.5 }, at, eye), "none near it")
        // a corner isn't a wall: two panels at right angles
        val corner = wall.filter { (it - at) dot right < 0 } + (0 until 80).map { at + n * (0.4 * kotlin.math.abs(rnd())) + up * (0.6 * rnd()) + right * (0.01 * rnd()) }
        assertNull(wallNormal(corner, at, eye), "points on two panels are flat in no one way")
    }
}
