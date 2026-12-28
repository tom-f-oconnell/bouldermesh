package sh.boulderme.carrier

import sh.boulderme.core.carrier.Look
import sh.boulderme.core.carrier.Looked
import sh.boulderme.core.carrier.Wire
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.SocketTimeoutException
import java.security.MessageDigest
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import kotlin.concurrent.thread

/**
 * The two docking cameras' computer (drone-carrier's aboard/eyes.py), over the carrier's own Wi-Fi, which is Starlink's and is on whenever
 * the Mini is out. This calls out once a second to whoever has the key, saying what the cameras are to do, and hears about
 * eight looks a second. Every message is signed with the relay's key and numbered, as anyone near can send to a phone.
 */
class Eyes(key: String, private val said: (Looked) -> Unit) {
    companion object { const val PORT = 8751; private const val SIGNED = 64 }
    @Volatile var look = Look.OFF
    @Volatile private var on = true
    private val secret = SecretKeySpec(key.encodeToByteArray(), "HmacSHA256")
    private val socket = DatagramSocket().apply { broadcast = true; soTimeout = 1000 }
    private var last = 0L

    private fun sign(body: ByteArray): ByteArray = Mac.getInstance("HmacSHA256").run { init(secret); doFinal(body) }.joinToString("") { "%02x".format(it) }.encodeToByteArray()

    fun begin() {
        thread(name = "eyes-tell", isDaemon = true) {
            var n = System.currentTimeMillis()
            while (on) {
                val body = Wire.tell(look, ++n).encodeToByteArray()
                val all = sign(body) + body
                try { socket.send(DatagramPacket(all, all.size, InetAddress.getByName("255.255.255.255"), PORT)) } catch (e: java.io.IOException) { }      // no Wi-Fi: Starlink is off
                try { Thread.sleep(1000) } catch (e: InterruptedException) { return@thread }
            }
        }
        thread(name = "eyes-hear", isDaemon = true) {
            val p = DatagramPacket(ByteArray(2048), 2048)
            while (on) try {
                p.length = 2048
                socket.receive(p)
                if (p.length <= SIGNED) continue
                val body = p.data.copyOfRange(p.offset + SIGNED, p.offset + p.length)
                if (!MessageDigest.isEqual(sign(body), p.data.copyOfRange(p.offset, p.offset + SIGNED))) continue
                val l = Wire.looked(body.decodeToString()) ?: continue
                if (l.n > last) { last = l.n; said(l) }
            } catch (e: SocketTimeoutException) { } catch (e: java.io.IOException) { if (on) Thread.sleep(500) }
        }
    }
    fun end() { on = false; socket.close() }
}
