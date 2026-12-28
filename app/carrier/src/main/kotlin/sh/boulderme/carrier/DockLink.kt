package sh.boulderme.carrier

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.ParcelUuid
import sh.boulderme.core.carrier.Mav
import java.util.UUID
import java.util.concurrent.ConcurrentLinkedQueue

/**
 * The dock's controller (an ESP32), over Bluetooth: the phone's one USB port has the Mini's controller in it, and its Wi-Fi
 * is Starlink's, which is off most of the day. It's Nordic's "UART" service: bytes both ways. The ESP32 passes on the
 * autopilot's MAVLink with its own lines of JSON between; what this writes that begins with 0xFD it passes to the autopilot.
 */
@SuppressLint("MissingPermission")      // MainActivity asks before this starts
class DockLink(private val context: Context, line: (String) -> Unit, message: (Mav.Frame) -> Unit, private val say: (String) -> Unit) {
    companion object {
        val UART: UUID = UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
        val WRITE: UUID = UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e")
        val NOTIFY: UUID = UUID.fromString("6e400003-b5a3-f393-e0a9-e50e24dcca9e")
        val CONFIG: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        const val NAME = "BM-DOCK"
    }

    private val reader = Mav.Reader(line, message)
    private val adapter = (context.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter
    private var gatt: BluetoothGatt? = null
    private val waiting = ConcurrentLinkedQueue<ByteArray>()
    @Volatile private var writing = false
    @Volatile private var room = 20
    @Volatile var linked = false; private set
    @Volatile private var closed = false

    private val found = object : ScanCallback() {
        override fun onScanResult(type: Int, r: ScanResult) { adapter?.bluetoothLeScanner?.stopScan(this); join(r.device) }
        override fun onScanFailed(code: Int) = say("The dock can't be looked for (Bluetooth error $code).")
    }

    fun open() {
        val s = adapter?.bluetoothLeScanner ?: return say("Bluetooth is off: the dock can't be reached.")
        s.startScan(listOf(ScanFilter.Builder().setServiceUuid(ParcelUuid(UART)).setDeviceName(NAME).build()), ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), found)
    }

    private fun join(d: BluetoothDevice) { if (!closed) gatt = d.connectGatt(context, true, calls, BluetoothDevice.TRANSPORT_LE) }     // true: joins again by itself

    private val calls = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, state: Int) {
            if (state == BluetoothProfile.STATE_CONNECTED) g.requestMtu(247) else { linked = false; writing = false; waiting.clear(); say("The dock is out of reach.") }
        }
        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) { room = mtu - 3; g.discoverServices() }
        @Suppress("DEPRECATION")
        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            val c = g.getService(UART)?.getCharacteristic(NOTIFY) ?: return say("That isn't the dock's controller.")
            g.setCharacteristicNotification(c, true)
            c.getDescriptor(CONFIG)?.let { it.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE; g.writeDescriptor(it) }
        }
        override fun onDescriptorWrite(g: BluetoothGatt, d: BluetoothGattDescriptor, status: Int) { linked = true; say("The dock is linked."); next() }
        @Deprecated("Android 13 has another, which calls this")
        @Suppress("DEPRECATION")
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) { c.value?.let { reader.take(it) } }
        override fun onCharacteristicWrite(g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int) { writing = false; next() }
    }

    fun send(line: String) = send((line + "\n").encodeToByteArray())
    fun send(bytes: ByteArray) {
        if (!linked) return
        var at = 0
        while (at < bytes.size) { val to = minOf(bytes.size, at + room); waiting += bytes.copyOfRange(at, to); at = to }
        next()
    }

    @Synchronized @Suppress("DEPRECATION")
    private fun next() {
        if (writing || !linked) return
        val g = gatt ?: return
        val c = g.getService(UART)?.getCharacteristic(WRITE) ?: return
        c.value = waiting.poll() ?: return
        writing = true
        if (!g.writeCharacteristic(c)) writing = false
    }

    fun close() { closed = true; adapter?.bluetoothLeScanner?.stopScan(found); gatt?.close(); gatt = null; linked = false }
}
