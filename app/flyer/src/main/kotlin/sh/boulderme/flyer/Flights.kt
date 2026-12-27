package sh.boulderme.flyer

import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import sh.boulderme.core.fly.FlightPlan
import java.io.File

/**
 * The flights planned on this phone. The planner (planner.py, opened by PlannerActivity) keeps each in a folder of its
 * own, and in it a plan.json only while the flight is approved as it is now: that file and photo.jpg are all that
 * flying needs, so nothing here starts Python but opening the planner does.
 */
class Flights(private val context: Context) {
    private val prefs = context.getSharedPreferences("flyer", Context.MODE_PRIVATE)
    private val root = File(context.filesDir, "flights")
    private fun file(id: String, name: String): File {
        require(ID.matches(id)) { "not a flight's id" }
        return File(File(root, id), name)
    }

    /** The flights approved as they are now, by id, the last approved first. */
    fun approved(): List<String> = (root.list() ?: emptyArray()).filter { ID.matches(it) && file(it, "plan.json").isFile }
        .sortedByDescending { file(it, "plan.json").lastModified() }

    fun plan(id: String): FlightPlan = FlightPlan.parse(file(id, "plan.json").readText())
    fun photo(id: String): ByteArray = file(id, "photo.jpg").readBytes()

    /** The distances set while flying a plan, if any: for the plan as approved then (its key), not a later one. */
    fun distance(p: FlightPlan): Pair<Double, Double>? = prefs.getString("distance-${p.flight}", null)?.split(' ')
        ?.takeIf { it.size == 3 && it[0] == p.key }?.let { (_, c, r) -> (c.toDoubleOrNull() ?: return null) to (r.toDoubleOrNull() ?: return null) }
    fun keepDistance(p: FlightPlan, clear: Double?, relief: Double?) {
        prefs.edit().apply { if (clear == null || relief == null) remove("distance-${p.flight}") else putString("distance-${p.flight}", "${p.key} $clear $relief") }.apply()
    }

    /** The planner's address, starting it the first time (a few seconds: not on the main thread). */
    fun planner(): String = synchronized(Flights) {
        address ?: run {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
            fun asset(name: String) = context.assets.open("planner/$name").use { it.readBytes().decodeToString() }
            Python.getInstance().getModule("planner").callAttr("start", root.path, asset("flight.html"), asset("units.js")).toString()
        }.also { address = it }
    }

    companion object {
        val ID = Regex("[0-9a-f]{12}")
        private var address: String? = null     // while the app lives
    }
}
