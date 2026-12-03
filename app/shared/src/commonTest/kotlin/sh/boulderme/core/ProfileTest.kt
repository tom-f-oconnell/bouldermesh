package sh.boulderme.core

import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class ProfileTest {
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true }

    @Test
    fun readsTheServersAnswers() {
        val got = json.decodeFromString(Sharing.serializer(), """{"shares": [{"id": "a1", "name": "Rye", "height_cm": 165, "wingspan_cm": 170.5, "icon": null}],
            "shared_with_me": [{"id": "b2", "name": "Sam", "height_cm": null, "wingspan_cm": null, "icon": 1764800000.123}],
            "shown": [{"project": "p1", "name": "Garage wall", "mesh": "m1", "by": "Sam"}],
            "tagged": [{"project": "p2", "project_name": "Johnny", "name": "lead.mp4", "mesh": null, "by": "Sam"}]}""")
        assertEquals(Profile("a1", "Rye", 165.0, 170.5, null), got.shares.single())
        assertEquals("/api/users/b2/icon?v=1764800000123", Profiles.iconPath(got.sharedWithMe.single()))
        assertNull(Profiles.iconPath(got.shares.single()))
        assertEquals("Garage wall by Sam", Profiles.shownSaid(got.shown.single()))
        assertEquals("lead.mp4 in Johnny by Sam", Profiles.taggedSaid(got.tagged.single()))
        assertEquals("Sam", json.decodeFromString(AccountWrap.serializer(), """{"user": {"id": "b2", "name": "Sam", "role": "user"}, "owner": false}""").user?.name)
        assertNull(json.decodeFromString(AccountWrap.serializer(), """{"user": null}""").user)
    }

    @Test
    fun sizesInWords() {
        assertEquals("172 cm tall, 178 cm wingspan (ape index +6)", Profiles.sizeSaid(Profile("x", heightCm = 172.0, wingspanCm = 178.2)))
        assertEquals("180 cm tall, 175 cm wingspan (ape index −5)", Profiles.sizeSaid(Profile("x", heightCm = 180.0, wingspanCm = 175.0)))
        assertEquals("165 cm tall", Profiles.sizeSaid(Profile("x", heightCm = 165.0)))
        assertEquals("", Profiles.sizeSaid(Profile("x")))
    }

    @Test
    fun initialsAndHuesAsTheSitesAre() {
        assertEquals("SO", Profiles.initials("Sam  Okafor Jones"))
        assertEquals("R", Profiles.initials("rye"))
        assertEquals("?", Profiles.initials(" "))
        // as the site's hueOf() gives them (node, Dec 2026)
        assertEquals(185, Profiles.hue("a1b2c3d4e5f6"))
        assertEquals(275, Profiles.hue("0123456789ab"))
        assertEquals(185, Profiles.hue("ffffffffffff"))
        // hsl(275, 30%, 45%) is rgb(120, 80, 149) (CSS Color 4)
        val (r, g, b) = Profiles.rgb("0123456789ab")
        assertEquals(listOf(120, 80, 149), listOf(r, g, b).map { kotlin.math.round(it * 255).toInt() })
    }

    @Test
    fun heightsAsTyped() {
        assertEquals(null to null, Profiles.cm(" ", Profiles.HEIGHT_CM, "Height"))
        assertEquals(172.5 to null, Profiles.cm("172,5", Profiles.HEIGHT_CM, "Height"))
        assertEquals("Height is from 100 to 230 cm", Profiles.cm("99", Profiles.HEIGHT_CM, "Height").second)
        assertEquals("Wingspan is a number of cm", Profiles.cm("tall", Profiles.SPAN_CM, "Wingspan").second)
        assertEquals("""{"height_cm":172.5,"wingspan_cm":null}""", Profiles.profileBody(172.5, null))
        assertEquals("""{"data":null}""", Profiles.iconBody(null))
        assertEquals("""{"user":"a\"1","share":true}""", Profiles.shareBody("a\"1", true))
    }

    @Test
    fun searches() {
        assertNull(Profiles.searchPath(" a "))
        assertEquals("/api/users?q=al%20c", Profiles.searchPath("al   c"))
        assertEquals("/api/users?q=%C3%A9l%26x", Profiles.searchPath("él&x"))
    }
}
