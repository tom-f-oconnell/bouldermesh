package sh.boulderme.core.fly

import kotlin.math.PI
import kotlin.math.cos
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.add
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject

/** What a scouting flight is kept as: the drone's words as lines of text while it's flown, and its shape as the planner's folder of a mesh (rocks.py). */
object ScoutKeep {
    /** Telemetry as a line: what Scout needs of it. */
    fun line(t: Telemetry): String = listOf(t.atMs, t.vNorth, t.vEast, t.vUp, t.heightM, t.yawDeg, t.tiltDeg, t.lat ?: "", t.lng ?: "").joinToString(",")

    /** The lines read back, in order of time, each moment once; one cut short, as when the app died writing it, is left out. */
    fun lines(text: String): List<Telemetry> = text.lineSequence().mapNotNull { l ->
        val c = l.split(",")
        if (c.size != 9) return@mapNotNull null
        val n = c.drop(1).take(6).map { it.toDoubleOrNull() ?: return@mapNotNull null }
        Telemetry(c[0].toLongOrNull() ?: return@mapNotNull null, n[0], n[1], n[2], n[3], n[4], n[5], c[7].toDoubleOrNull(), c[8].toDoubleOrNull(), 0, 0, 0,
            flying = true, stickTouched = false, linkOk = true, videoAgeMs = 0)
    }.sortedBy { it.atMs }.distinctBy { it.atMs }.toList()

    /** Where the frame's origin is by GPS (latitude, longitude): the middling answer of all the pictures, as each fix is a metre or more off. Null without GPS. */
    fun origin(path: ScoutPath, times: LongArray, telemetry: List<Telemetry>): Pair<Double, Double>? {
        val got = path.frames.indices.mapNotNull { i ->
            val ms = times[path.frames[i]] - (Scout.LAG_S * 1000).toLong()
            val t = telemetry.minByOrNull { kotlin.math.abs(it.atMs - ms) } ?: return@mapNotNull null
            val lat = t.lat ?: return@mapNotNull null; val lng = t.lng ?: return@mapNotNull null
            val c = path.cameras[i]
            Pair(lat + c.y / DEGREE_M, lng - c.x / (DEGREE_M * cos(lat * PI / 180)))
        }
        if (got.isEmpty()) return null
        return Pair(got.map { it.first }.sorted()[got.size / 2], got.map { it.second }.sorted()[got.size / 2])
    }

    /** rock.json, as rocks.py has it. The shape is in metres, with north along its -Z. bytes: of its files together. */
    fun rock(id: String, name: String, atS: Double, bytes: Long, shape: ScoutRock, lens: ScoutLens, origin: Pair<Double, Double>?): String = buildJsonObject {
        put("id", id); put("name", name); put("area", "Scouted with the drone"); put("at", atS); put("bytes", bytes)
        putJsonArray("climbs") {}
        put("mpu", 1.0); put("heading", 0.0)
        if (origin == null) put("place", JsonNull) else putJsonArray("place") {
            add(origin.first - shape.middle[2] / DEGREE_M); add(origin.second + shape.middle[0] / (DEGREE_M * cos(origin.first * PI / 180)))
        }
        putJsonArray("images") { shape.images.indices.forEach { add("image$it") } }
        putJsonArray("hidden") {}
        put("label_bytes", 2)
        putJsonArray("lines") {}
        putJsonArray("sets") {}
        putJsonObject("scouted") {
            put("low", buildJsonArray { shape.low.forEach { add(JsonPrimitive(it)) } })
            put("cell", shape.cell)
            put("n", buildJsonArray { shape.n.forEach { add(JsonPrimitive(it)) } })
            put("hfov", lens.hfov)
        }
    }.toString()

    private const val DEGREE_M = 111_320.0
}
