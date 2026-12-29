package sh.boulderme.carrier

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import sh.boulderme.core.carrier.Fire
import sh.boulderme.core.carrier.Order
import sh.boulderme.core.carrier.Report
import sh.boulderme.core.carrier.Weather
import sh.boulderme.core.carrier.Wire
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.ConcurrentLinkedQueue
import kotlin.concurrent.thread

/**
 * The person at home, by way of the relay (drone-carrier's ground/relay.py). Two threads: one posts the newest report every
 * second or so, and the other keeps a request open that's answered the moment there's an order. Both dial out, as Starlink
 * gives nothing that could be dialled.
 */
class Home(private val relay: String, private val key: String) {
    private val orders = ConcurrentLinkedQueue<Order>()
    @Volatile private var news: String? = null
    @Volatile private var on = true
    @Volatile private var heard = false
    /** The newest forecast for where the carrier is, which the relay looks up; null once it's two hours old. */
    @Volatile private var forecast: Pair<Long, Weather>? = null
    fun weather(): Weather? = forecast?.takeIf { System.currentTimeMillis() - it.first < 2 * 3_600_000 }?.second
    /** The relay's fire check; null once it's an hour old. */
    @Volatile private var danger: Pair<Long, Fire>? = null
    fun fire(): Fire? = danger?.takeIf { System.currentTimeMillis() - it.first < 3_600_000 }?.second
    @Volatile var lastMs = 0L; private set

    fun tell(r: Report) { news = Wire.write(r) }
    fun taken(): List<Order> { val all = ArrayList<Order>(); while (true) all += orders.poll() ?: break; return all }
    /** Whether the relay said, since this was last asked, that a person's page is open: only then is there anyone to hear. */
    fun heard(): Boolean = heard.also { heard = false }

    private fun call(path: String, body: String?, waitMs: Int): JsonObject? {
        val c = URL(relay.trimEnd('/') + path).openConnection() as HttpURLConnection
        try {
            c.connectTimeout = 8_000; c.readTimeout = waitMs
            c.setRequestProperty("Authorization", "Bearer $key")
            if (body != null) { c.requestMethod = "POST"; c.doOutput = true; c.setRequestProperty("Content-Type", "application/json"); c.outputStream.use { it.write(body.encodeToByteArray()) } }
            if (c.responseCode != 200) return null
            val got = c.inputStream.use { it.readBytes() }.decodeToString()
            lastMs = System.currentTimeMillis()
            val a = Json.parseToJsonElement(got).jsonObject
            a["weather"]?.let { Wire.weather(it.toString()) }?.let { forecast = lastMs to it }
            a["fire"]?.let { Wire.fire(it.toString()) }?.let { danger = lastMs to it }
            return a
        } finally { c.disconnect() }
    }

    private fun repeat(name: String, everyMs: Long, what: () -> Unit) = thread(name = name, isDaemon = true) {
        var wait = everyMs
        while (on) {
            try { what(); wait = everyMs } catch (e: Exception) { wait = minOf(15_000, wait * 2 + 500) }     // no signal, or Starlink is off
            Thread.sleep(wait)
        }
    }

    fun begin() {
        repeat("reports", 1000) { news?.let { news = null; call("/aboard/report", it, 10_000)?.let { a -> if (a["watched"]?.toString() == "true") heard = true } } }
        repeat("orders", 50) {
            val a = call("/aboard/orders", null, 40_000) ?: throw IllegalStateException("no relay")
            if (a["watched"]?.toString() == "true") heard = true
            a["orders"]?.jsonArray?.forEach { o -> Wire.order(o.toString())?.let { orders += it } }
        }
    }
    fun end() { on = false }
}
