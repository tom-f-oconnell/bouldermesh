package sh.boulderme.flyer

import android.content.Context
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import sh.boulderme.core.fly.FlightPlan
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** A flight as the server lists it (GET /api/flights). */
data class Listed(val id: String, val name: String, val shots: Int?, val minutes: Double?)

/**
 * The server, as the main app talks to it (its Api.kt): the same pairing codes, the same Bearer token, kept in this
 * app's own preferences (two apps can't share them). Every call blocks: call from a background thread. Failures are
 * IOExceptions, in words. Plans and their photos are kept on the phone, as there's often no signal at the rock.
 */
class Server(private val context: Context) {
    private val prefs = context.getSharedPreferences("flyer", Context.MODE_PRIVATE)
    var server: String
        get() = prefs.getString("server", DEFAULT) ?: DEFAULT
        set(v) { prefs.edit().putString("server", v.trim().trimEnd('/')).apply() }
    var token: String
        get() = prefs.getString("token", "") ?: ""
        set(v) { prefs.edit().putString("token", v.trim()).apply() }

    private fun open(path: String, method: String = "GET"): HttpURLConnection {
        val c = URL(server + path).openConnection() as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = 15_000; c.readTimeout = 60_000
        c.setRequestProperty("User-Agent", "BoulderMeshFlyer/$VERSION (Android)")
        if (token.isNotEmpty()) c.setRequestProperty("Authorization", "Bearer $token")
        return c
    }

    private fun read(c: HttpURLConnection): ByteArray {
        val code = c.responseCode
        val body = (if (code in 200..299) c.inputStream else c.errorStream)?.use { it.readBytes() } ?: ByteArray(0)
        if (code !in 200..299) {
            val said = runCatching { Json.parseToJsonElement(body.decodeToString()).jsonObject["error"]?.jsonPrimitive?.content }.getOrNull()
            throw IOException(said ?: "the server answered $code")
        }
        return body
    }

    private fun postJson(path: String, body: String): JsonObject {
        val c = open(path, "POST")
        c.doOutput = true
        c.setRequestProperty("Content-Type", "application/json")
        c.outputStream.use { it.write(body.toByteArray()) }
        return Json.parseToJsonElement(read(c).decodeToString()).jsonObject
    }

    /**
     * Signs in with what was pasted: a code or link from an account's "Sign in another device", or the admin page's
     * pairing code or link. (An invite makes an account: do that in the main app.) Returns the account's name, if any.
     */
    fun signIn(codeOrLink: String, model: String): String? {
        fun q(s: String) = JsonPrimitive(s).toString()
        val take = { code: String -> postJson("/api/account/pair/take", "{\"code\":${q(code)},\"label\":${q("$model (flyer)")}}")["token"]?.jsonPrimitive?.content }
        if ("invite=" in codeOrLink) throw IOException("that's an invite: make the account in the BoulderMesh app or on the site, then sign this one in with a code from it")
        val signin = Regex("(?:signin|[?&]code)=([\\w-]{6,})").find(codeOrLink)?.groupValues?.get(1)
        val code = Regex("pair=([\\w-]{16,})").find(codeOrLink)?.groupValues?.get(1) ?: codeOrLink.trim()
        token = when {
            signin != null -> take(signin)
            "pair=" in codeOrLink -> null
            else -> runCatching { take(code) }.getOrNull()
        } ?: postJson("/api/pair", "{\"code\":${q(code)}}")["token"]?.jsonPrimitive?.content ?: throw IOException("the server gave no token")
        return runCatching { (Json.parseToJsonElement(read(open("/api/account")).decodeToString()).jsonObject["user"] as? JsonObject)?.get("name")?.jsonPrimitive?.content }.getOrNull()
    }

    /** The flights approved as they are now, the last changed first. Drafts aren't for flying and aren't listed. */
    fun approved(): List<Listed> =
        (Json.parseToJsonElement(read(open("/api/flights")).decodeToString()).jsonObject["flights"]?.jsonArray ?: emptyList()).map { it.jsonObject }
            .filter { it["status"]?.jsonPrimitive?.content == "approved" }
            .map { f ->
                Listed(f["id"]!!.jsonPrimitive.content, f["name"]?.jsonPrimitive?.content ?: "", f["shots"]?.jsonPrimitive?.content?.toIntOrNull(),
                    f["minutes"]?.jsonPrimitive?.content?.toDoubleOrNull())
            }

    private fun folder(id: String) = File(context.filesDir, "flights/$id")

    /** Fetches a flight's plan and photo and keeps them; the plan is read first, so a file the app can't fly isn't kept. */
    fun download(id: String): FlightPlan {
        require(Regex("[0-9a-f]{12}").matches(id)) { "not a flight's id" }
        val text = read(open("/api/flights/$id/plan.json")).decodeToString()
        val plan = try { FlightPlan.parse(text) } catch (e: IllegalArgumentException) { throw IOException(e.message) }
        val photo = read(open("/api/flights/$id/photo"))
        folder(id).mkdirs()
        File(folder(id), "photo.jpg").writeBytes(photo)
        File(folder(id), "plan.json").writeText(text)       // last: a kept plan always has its photo
        return plan
    }

    /** The flights kept on the phone, by id. */
    fun kept(): List<String> = File(context.filesDir, "flights").list()?.filter { File(folder(it), "plan.json").isFile }?.sorted() ?: emptyList()

    fun plan(id: String): FlightPlan = FlightPlan.parse(File(folder(id), "plan.json").readText())
    /** The distances set on this phone for a plan, if any: for the plan as approved then (its key), not a later one. */
    fun distance(p: FlightPlan): Pair<Double, Double>? = prefs.getString("distance-${p.flight}", null)?.split(' ')
        ?.takeIf { it.size == 3 && it[0] == p.key }?.let { (_, c, r) -> (c.toDoubleOrNull() ?: return null) to (r.toDoubleOrNull() ?: return null) }
    fun keepDistance(p: FlightPlan, clear: Double?, relief: Double?) {
        prefs.edit().apply { if (clear == null || relief == null) remove("distance-${p.flight}") else putString("distance-${p.flight}", "${p.key} $clear $relief") }.apply()
    }
    fun photo(id: String): ByteArray = File(folder(id), "photo.jpg").readBytes()

    companion object {
        const val DEFAULT = "https://boulderme.sh"
        const val VERSION = "0.1.0"
    }
}
