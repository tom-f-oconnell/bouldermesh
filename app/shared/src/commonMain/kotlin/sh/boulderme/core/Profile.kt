package sh.boulderme.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive

/**
 * An account as anyone may see it (the server's accounts.profile()): its name, height and wingspan in cm, and when its
 * icon was set (its link's version), or null for none.
 */
@Serializable
data class Profile(val id: String, val name: String = "", @SerialName("height_cm") val heightCm: Double? = null,
                   @SerialName("wingspan_cm") val wingspanCm: Double? = null, val icon: Double? = null)

/** An upload another account showed this one (POST /api/projects/<id>/grants on the site). */
@Serializable
data class ShownUpload(val project: String, val name: String = "", val mesh: String? = null, val by: String? = null)

/** An uploaded video this account is said to climb in (the site's Add climber), which it may take its name off. */
@Serializable
data class TaggedVideo(val project: String, val name: String, @SerialName("project_name") val projectName: String? = null,
                       val mesh: String? = null, val by: String? = null)

/** GET /api/account/sharing: whom the account shares everything with, who shares with it, and what it was shown. */
@Serializable
data class Sharing(val shares: List<Profile> = emptyList(), @SerialName("shared_with_me") val sharedWithMe: List<Profile> = emptyList(),
                   val shown: List<ShownUpload> = emptyList(), val tagged: List<TaggedVideo> = emptyList())

/** GET /api/users?q=: accounts found by name. */
@Serializable
data class FoundUsers(val users: List<Profile> = emptyList())

/** The account's own (GET /api/account's user), for its profile. */
@Serializable
data class AccountWrap(val user: Profile? = null)

/** The profile and sharing screen's words and decisions, the same in both apps as on the site's account panel. */
object Profiles {
    val HEIGHT_CM = 100..230        // as the server takes them (accounts.HEIGHT_CM, SPAN_CM)
    val SPAN_CM = 100..250
    const val SEARCH_MIN = 2        // characters a search needs
    const val ICON_PX = 512         // a picture is sent at most this across its shorter side; the server cuts it square

    const val SIZES_SAID = "Anyone can see these. They size the meshes of videos you're said to climb in."
    const val SHARES_SAID = "Everything I add (uploads kept from visitors, their photos and videos, and beta set to show only to me and people I share with) is shared with:"
    const val NO_ONE = "No one yet."
    const val NOT_FOUND = "No one of that name has an account."
    const val NO_ACCOUNT = "This phone is signed in with the site's own token, which is no one's account: profiles and sharing are for accounts."

    fun shareAsk(name: String) = "Share everything you add with $name? They'll see your uploads kept from visitors, their photos and videos, " +
        "and beta you set to show only to you and people you share with. You can stop at any time."
    fun stopAsk(name: String) = "Stop sharing everything you add with $name? Uploads you showed them one by one stay shown."
    fun taggedSaid(t: TaggedVideo) = "${t.name} in ${t.projectName ?: "an upload"}" + (t.by?.let { " by $it" } ?: "")
    fun shownSaid(s: ShownUpload) = s.name.ifEmpty { "An upload" } + (s.by?.let { " by $it" } ?: "")

    /**
     * Height and wingspan in words ("172 cm tall, 178 cm wingspan (ape index +6)"; 5'8" tall, 5'10" wingspan (ape index
     * +2 in)), or "" for neither.
     */
    fun sizeSaid(p: Profile, imperial: Boolean = Units.imperial): String {
        if (imperial) {
            val h = p.heightCm?.let { Units.height(it, true) }; val s = p.wingspanCm?.let { Units.height(it, true) }
            return when {
                h != null && s != null -> "$h tall, $s wingspan (ape index ${Units.diff(p.wingspanCm!! - p.heightCm!!, true)})"
                h != null -> "$h tall"
                s != null -> "$s wingspan"
                else -> ""
            }
        }
        val h = p.heightCm?.let { kotlin.math.round(it).toInt() }
        val s = p.wingspanCm?.let { kotlin.math.round(it).toInt() }
        return when {
            h != null && s != null -> "$h cm tall, $s cm wingspan (ape index ${if (s >= h) "+" else "−"}${kotlin.math.abs(s - h)})"
            h != null -> "$h cm tall"
            s != null -> "$s cm wingspan"
            else -> ""
        }
    }

    /** Up to two initials, for an account with no picture. */
    fun initials(name: String): String =
        name.split(Regex("\\s+")).filter { it.isNotEmpty() }.take(2).joinToString("") { it.first().uppercase() }.ifEmpty { "?" }

    private val HUES = intArrayOf(200, 215, 230, 245, 260, 275, 290, 185)

    /** The hue (degrees) of an account's initials' circle, as the site picks it (hueOf()): blues to purples alone. */
    fun hue(id: String): Int {
        var h = 7L
        for (c in id) h = (h * 31 + c.code) and 0xffffffffL
        return HUES[(h % HUES.size).toInt()]
    }

    /** The colour of an account's initials' circle as red, green and blue (0 to 1): hsl(hue(id), 30%, 45%), as the site's. */
    fun rgb(id: String): Triple<Double, Double, Double> {
        val h = hue(id) / 360.0; val s = 0.30; val l = 0.45
        val q = if (l < 0.5) l * (1 + s) else l + s - l * s
        val p = 2 * l - q
        fun part(t0: Double): Double {
            val t = (t0 % 1.0 + 1.0) % 1.0
            return when { t < 1.0 / 6 -> p + (q - p) * 6 * t; t < 0.5 -> q; t < 2.0 / 3 -> p + (q - p) * (2.0 / 3 - t) * 6; else -> p }
        }
        return Triple(part(h + 1.0 / 3), part(h), part(h - 1.0 / 3))
    }

    /** The path of an account's picture, versioned so a phone may keep it; null for one with none. */
    fun iconPath(p: Profile): String? = p.icon?.let { "/api/users/${p.id}/icon?v=${kotlin.math.round(it * 1000).toLong()}" }

    /**
     * A height or wingspan as typed (in cm, or feet and inches: Units.parseHeight()): null for nothing (taking it away),
     * the cm if it's in range, else why not. The first is whether it's to be sent.
     */
    fun cm(text: String, range: IntRange, what: String, imperial: Boolean = Units.imperial): Pair<Double?, String?> {
        if (text.isBlank()) return null to null
        val v = Units.parseHeight(text, imperial)
            ?: return null to if (imperial) "$what is in feet and inches, as 5'9\"" else "$what is a number of cm"
        if (v < range.first || v > range.last)
            return null to if (imperial) "$what is from ${Units.height(range.first.toDouble(), true)} to ${Units.height(range.last.toDouble(), true)}"
                else "$what is from ${range.first} to ${range.last} cm"
        return v to null
    }

    /** cm() of a field that began as `was` (Units.heightText()): the same where it's as it began, not rounded through feet and inches. */
    fun cm(text: String, was: Double?, range: IntRange, what: String, imperial: Boolean = Units.imperial): Pair<Double?, String?> =
        if (was != null && text.trim() == Units.heightText(was, imperial)) was to null else cm(text, range, what, imperial)

    /** A height or wingspan field's label: "Height, cm", or Height, ft and in. */
    fun label(what: String, imperial: Boolean = Units.imperial) = "$what, ${if (imperial) "ft and in" else "cm"}"

    /** POST /api/account/profile's body: both, either null to take it away. */
    fun profileBody(heightCm: Double?, wingspanCm: Double?): String =
        "{\"height_cm\":${heightCm?.let { JsonPrimitive(it) } ?: JsonNull},\"wingspan_cm\":${wingspanCm?.let { JsonPrimitive(it) } ?: JsonNull}}"

    fun shareBody(user: String, on: Boolean) = "{\"user\":${JsonPrimitive(user)},\"share\":$on}"
    fun untagBody(t: TaggedVideo) = "{\"project\":${JsonPrimitive(t.project)},\"name\":${JsonPrimitive(t.name)}}"
    fun iconBody(jpegBase64: String?) = "{\"data\":${jpegBase64?.let { JsonPrimitive("data:image/jpeg;base64,$it") } ?: JsonNull}}"

    /** The search's query string, or null where it's too short to send. */
    fun searchPath(text: String): String? {
        val t = text.trim().split(Regex("\\s+")).joinToString(" ")
        if (t.length < SEARCH_MIN) return null
        return "/api/users?q=" + t.encodeToByteArray().joinToString("") { b ->
            val c = b.toInt() and 0xff
            if (c in 'a'.code..'z'.code || c in 'A'.code..'Z'.code || c in '0'.code..'9'.code || c == '-'.code || c == '.'.code || c == '_'.code) c.toChar().toString()
            else "%" + c.toString(16).uppercase().padStart(2, '0')
        }
    }
}
