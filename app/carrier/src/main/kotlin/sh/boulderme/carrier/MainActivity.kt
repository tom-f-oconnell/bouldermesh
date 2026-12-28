package sh.boulderme.carrier

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** To set it up on the ground, and see that everything answers. In the air nobody's here: the screen is off, and Aboard runs. */
class MainActivity : Activity() {
    private lateinit var status: TextView
    private val ui = Handler(Looper.getMainLooper())
    private val needs get() = listOfNotNull(Manifest.permission.ACCESS_FINE_LOCATION,
        if (Build.VERSION.SDK_INT >= 31) Manifest.permission.BLUETOOTH_SCAN else null, if (Build.VERSION.SDK_INT >= 31) Manifest.permission.BLUETOOTH_CONNECT else null,
        if (Build.VERSION.SDK_INT >= 33) Manifest.permission.POST_NOTIFICATIONS else null).filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        val kept = getSharedPreferences("relay", MODE_PRIVATE)
        val url = EditText(this).apply { hint = "Relay address (https://…)"; setText(kept.getString("url", "")); inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI }
        val key = EditText(this).apply { hint = "Relay key"; setText(kept.getString("key", "")); inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
        status = TextView(this).apply { textSize = 16f; setPadding(0, 24, 0, 24) }
        val go = Button(this).apply { text = "Start"; setOnClickListener {
            kept.edit().putString("url", url.text.toString().trim()).putString("key", key.text.toString().trim()).apply()
            val n = needs
            if (n.isNotEmpty()) requestPermissions(n.toTypedArray(), 1) else startForegroundService(Intent(this@MainActivity, Aboard::class.java))
        } }
        val stop = Button(this).apply { text = "Stop"; setOnClickListener { stopService(Intent(this@MainActivity, Aboard::class.java)) } }
        setContentView(ScrollView(this).apply { addView(LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL; setPadding(48, 96, 48, 48)
            for (v in listOf(url, key, go, stop, status)) addView(v)
        }) })
    }

    override fun onRequestPermissionsResult(code: Int, asked: Array<out String>, given: IntArray) {
        super.onRequestPermissionsResult(code, asked, given)
        if (needs.isEmpty()) startForegroundService(Intent(this, Aboard::class.java)) else status.text = "It needs those to reach the dock and the Mini."
    }

    private val show = object : Runnable {
        override fun run() {
            val d = Aboard.now
            status.text = (if (!Aboard.running) "Not running." else d?.let { "${it.stage}: ${it.says}" + (it.stuck?.let { s -> "\nStuck: $s" } ?: "") } ?: "Starting…") +
                "\n\n" + Aboard.log.takeLast(12).reversed().joinToString("\n")
            ui.postDelayed(this, 500)
        }
    }
    override fun onResume() { super.onResume(); ui.post(show) }
    override fun onPause() { super.onPause(); ui.removeCallbacks(show) }
}
