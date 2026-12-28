package sh.boulderme.core.carrier

/*
 * As much of MAVLink 2 as the phone needs to hear the carrier's autopilot (ArduPlane) and to ask three things of it. The
 * autopilot holds its own missions, limits, geofence and places to land: nothing here steers it.
 */
object Mav {
    const val HEARTBEAT = 0; const val SYS_STATUS = 1; const val POSITION = 33; const val COMMAND = 76; const val ACK = 77
    const val BATTERY = 147; const val WIND = 168; const val ADSB = 246
    /** Each message's checksum seed, from the MAVLink definitions; others are passed over. */
    private val EXTRA = mapOf(HEARTBEAT to 50, SYS_STATUS to 124, POSITION to 104, COMMAND to 152, ACK to 143, BATTERY to 154, WIND to 1, ADSB to 184)

    const val AUTO = 10; const val RTL = 11; const val QLAND = 20       // ArduPlane's mode numbers
    val MODES = mapOf(0 to "manual", 5 to "FBWA", 10 to "auto", 11 to "going home", 12 to "circling", 15 to "guided", 17 to "hovering", 19 to "hovering", 20 to "landing", 21 to "going home")

    data class Frame(val id: Int, val system: Int, val body: ByteArray) {
        // a sender leaves off zeros at the end
        private fun b(i: Int) = if (i < body.size) body[i].toInt() and 0xff else 0
        fun u8(i: Int) = b(i)
        fun i16(i: Int) = (b(i) or (b(i + 1) shl 8)).toShort().toInt()
        fun u16(i: Int) = b(i) or (b(i + 1) shl 8)
        fun i32(i: Int) = b(i) or (b(i + 1) shl 8) or (b(i + 2) shl 16) or (b(i + 3) shl 24)
        fun f32(i: Int) = Float.fromBits(i32(i))
    }

    fun crc(bytes: ByteArray, from: Int, to: Int, extra: Int): Int {
        var c = 0xffff
        fun add(v: Int) { var t = (v xor c) and 0xff; t = (t xor (t shl 4)) and 0xff; c = ((c ushr 8) xor (t shl 8) xor (t shl 3) xor (t ushr 4)) and 0xffff }
        for (i in from until to) add(bytes[i].toInt() and 0xff)
        add(extra)
        return c
    }

    /** Takes bytes as they come and gives whole messages. Lines of the dock's JSON may be between them: those come out as `line`. */
    class Reader(private val line: (String) -> Unit = {}, private val message: (Frame) -> Unit) {
        private var had = ByteArray(0)
        fun take(more: ByteArray) {
            had += more
            var at = 0
            while (at < had.size) {
                val c = had[at].toInt() and 0xff
                if (c == 0xfd) {
                    if (had.size - at < 12) break
                    val n = had[at + 1].toInt() and 0xff
                    val signed = if (had[at + 2].toInt() and 1 != 0) 13 else 0
                    if (had.size - at < 12 + n + signed) break
                    val id = (had[at + 7].toInt() and 0xff) or ((had[at + 8].toInt() and 0xff) shl 8) or ((had[at + 9].toInt() and 0xff) shl 16)
                    val extra = EXTRA[id]
                    val said = (had[at + 10 + n].toInt() and 0xff) or ((had[at + 11 + n].toInt() and 0xff) shl 8)
                    if (extra == null || crc(had, at + 1, at + 10 + n, extra) != said) { at++; continue }     // not one that's known, or not one at all
                    message(Frame(id, had[at + 5].toInt() and 0xff, had.copyOfRange(at + 10, at + 10 + n)))
                    at += 12 + n + signed
                } else if (c == '{'.code && (at + 1 == had.size || had[at + 1] == '"'.code.toByte())) {
                    var end = at
                    while (end < had.size && had[end] != '\n'.code.toByte()) end++
                    if (end == had.size) { if (end - at > 2000) { at++; continue }; break }
                    line(had.decodeToString(at, end)); at = end + 1
                } else at++
            }
            had = had.copyOfRange(at, had.size)
        }
    }

    private var seq = 0
    fun frame(id: Int, body: ByteArray, system: Int = 1, component: Int = 191): ByteArray {
        var n = body.size
        while (n > 1 && body[n - 1] == 0.toByte()) n--
        val out = ByteArray(12 + n)
        out[0] = 0xfd.toByte(); out[1] = n.toByte(); out[4] = (seq++ and 0xff).toByte(); out[5] = system.toByte(); out[6] = component.toByte()
        out[7] = id.toByte(); out[8] = (id shr 8).toByte(); out[9] = (id shr 16).toByte()
        body.copyInto(out, 10, 0, n)
        val c = crc(out, 1, 10 + n, EXTRA.getValue(id))
        out[10 + n] = c.toByte(); out[11 + n] = (c shr 8).toByte()
        return out
    }

    private fun put(b: ByteArray, at: Int, v: Int, bytes: Int = 4) { for (k in 0 until bytes) b[at + k] = (v shr (8 * k)).toByte() }

    /** This phone, as a computer aboard: once a second. */
    fun heartbeat() = frame(HEARTBEAT, ByteArray(9).also { it[4] = 18; it[5] = 8; it[7] = 4; it[8] = 3 })

    fun command(what: Int, vararg p: Float): ByteArray {
        val b = ByteArray(33)
        for (i in 0 until 7) put(b, 4 * i, (p.getOrNull(i) ?: 0f).toRawBits())
        put(b, 28, what, 2); b[30] = 1; b[31] = 1
        return frame(COMMAND, b)
    }
    fun mode(m: Int) = command(176, 1f, m.toFloat())
    /** Arm: the autopilot makes its own checks first, and may refuse. */
    fun arm() = command(400, 1f)
    /** Begins the mission that's loaded at its first item (its take-off). */
    fun begin() = command(300, 0f, 0f)

    /** What the carrier says of itself, gathered from its messages. */
    class Carrier {
        var armed = false; private set
        var mode = ""; private set
        var said: Report.Carrier? = null; private set
        var volts = 0.0; private set
        var percent = -1; private set
        var windMs = 0.0; private set
        var heardMs = 0L; private set
        var refused: String? = null; private set
        private val near = HashMap<Int, Long>()

        fun hear(f: Frame, now: Long) {
            when (f.id) {
                HEARTBEAT -> if (f.u8(5) == 3) { heardMs = now; armed = f.u8(6) and 128 != 0; mode = MODES[f.i32(0)] ?: "mode ${f.i32(0)}" }
                SYS_STATUS -> { volts = f.u16(14) / 1000.0; percent = f.body.getOrNull(30)?.toInt() ?: 0 }
                WIND -> windMs = f.f32(4).toDouble()
                ADSB -> near[f.i32(0)] = now
                ACK -> refused = if (f.u8(2) == 0) null else "the autopilot refused (command ${f.u16(0)}, answer ${f.u8(2)})"
                POSITION -> {
                    near.entries.removeAll { now - it.value > 15_000 }
                    val vx = f.i16(20) / 100.0; val vy = f.i16(22) / 100.0
                    said = Report.Carrier(f.i32(4) / 1e7, f.i32(8) / 1e7, f.i32(16) / 1000.0, kotlin.math.sqrt(vx * vx + vy * vy), armed, mode, near.size)
                }
            }
        }
    }
}
