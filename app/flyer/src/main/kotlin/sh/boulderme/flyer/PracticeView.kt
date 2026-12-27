package sh.boulderme.flyer

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.view.View
import sh.boulderme.core.fly.FlightPlan
import sh.boulderme.core.fly.Place
import kotlin.math.max
import kotlin.math.min

/**
 * What the drone would be doing, drawn over the video while DJI's simulator runs (the camera only sees the desk): the
 * plan's places as someone facing the wall sees them, and beside it from the side, with the way flown and the photos
 * taken. With no plan there's only the drone, its height, and where it's gone since it took off.
 */
class PracticeView(context: Context) : View(context) {
    private var plan: FlightPlan? = null
    private var at: Place? = null
    private val way = ArrayList<Place>()
    private val photos = ArrayList<Place>()
    private var shots = 0
    private val px = resources.displayMetrics.density
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)

    fun clear() { way.clear(); photos.clear(); shots = 0; at = null; invalidate() }

    /** Where it is now, and how many photos this flight has taken. */
    fun show(p: FlightPlan?, place: Place?, taken: Int) {
        if (p !== plan || taken < shots) { clear(); plan = p }          // another flight, or this one begun again
        at = place
        if (place != null) {
            val last = way.lastOrNull()
            if (last == null || apart(last, place) > 0.05) way += place
            if (way.size > 6000) way.subList(0, 1000).clear()
            if (taken > shots) photos += place
        }
        shots = taken
        invalidate()
    }

    private fun apart(a: Place, b: Place) = kotlin.math.sqrt((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y) + (a.z - b.z) * (a.z - b.z))

    override fun onDraw(c: Canvas) {
        c.drawColor(Color.rgb(24, 28, 34))
        val top = 88 * px; val bottom = height - 64 * px      // the lines of words are above and below
        val left = 142 * px; val middle = left + (width - left) * 0.66f
        val planned = plan?.waypoints?.map { it.place } ?: emptyList()
        val all = planned + way + listOfNotNull(plan?.start?.place)
        val xs = all.map { it.x } + listOf(-3.0, 3.0).map { it + (plan?.start?.x ?: 0.0) }
        val ys = all.map { it.y } + listOf(0.0, 4.0); val zs = all.map { it.z } + listOf(0.0, 4.0)
        // one scale for both, so that the two pictures' heights line up
        val s = min(min((middle - left - 24 * px) / (xs.max() - xs.min()), (bottom - top) / (zs.max() - zs.min())),
            (width - middle - 52 * px) / (ys.max() - ys.min()))
        val midX = (xs.max() + xs.min()) / 2
        fun front(p: Place) = Pair((left + middle) / 2 + ((p.x - midX) * s).toFloat(), bottom - ((p.z - zs.min()) * s).toFloat())
        fun side(p: Place) = Pair(middle + 24 * px + ((p.y - ys.min()) * s).toFloat(), bottom - ((p.z - zs.min()) * s).toFloat())
        val ground = bottom + (zs.min() * s).toFloat()

        paint.style = Paint.Style.STROKE; paint.strokeWidth = 1.5f * px; paint.color = Color.rgb(110, 116, 124)
        c.drawLine(left, ground, width - 8 * px, ground, paint)
        if (plan != null) { val wall = side(Place(0.0, 0.0, 0.0, 0.0, 0.0)).first; paint.strokeWidth = 4 * px; c.drawLine(wall, top, wall, ground, paint) }
        words(c, if (plan == null) "From behind" else "Facing the wall", left, top - 6 * px)
        words(c, "From the side: forward is left", middle + 24 * px, top - 6 * px)
        val start = plan?.start?.place
        for (to in listOf<(Place) -> Pair<Float, Float>>(::front, ::side)) {
            line(c, planned.map(to), Color.argb(110, 90, 150, 255), 1.5f)
            paint.style = Paint.Style.FILL; paint.color = Color.rgb(90, 150, 255)
            planned.map(to).forEach { (x, y) -> c.drawCircle(x, y, 3 * px, paint) }
            line(c, way.map(to), Color.rgb(255, 170, 40), 2f)
            paint.style = Paint.Style.FILL; paint.color = Color.rgb(80, 210, 120)
            photos.map(to).forEach { (x, y) -> c.drawCircle(x, y, 5 * px, paint) }
            start?.let(to)?.let { (x, y) ->
                paint.style = Paint.Style.STROKE; paint.strokeWidth = 3 * px; paint.color = Color.rgb(255, 215, 60); c.drawCircle(x, y, 13 * px, paint)
                paint.style = Paint.Style.FILL
            }
            at?.let(to)?.let { (x, y) ->
                paint.color = Color.WHITE; c.drawCircle(x, y, 8 * px, paint)
                paint.color = Color.rgb(200, 0, 0); c.drawCircle(x, y, 5 * px, paint)
            }
        }
        val key = if (plan == null) "Practice: no flight chosen, so only where the drone would be."
            else "Practice: ${max(0, photos.size)} of ${plan!!.waypoints.count { !it.via }} photos (green). Yellow ring: the start."
        words(c, key, left, bottom + 20 * px)
    }

    private fun line(c: Canvas, at: List<Pair<Float, Float>>, colour: Int, wide: Float) {
        if (at.size < 2) return
        val path = Path().apply { moveTo(at[0].first, at[0].second); at.drop(1).forEach { lineTo(it.first, it.second) } }
        paint.style = Paint.Style.STROKE; paint.color = colour; paint.strokeWidth = wide * px
        c.drawPath(path, paint)
    }

    private fun words(c: Canvas, text: String, x: Float, y: Float) {
        paint.style = Paint.Style.FILL; paint.color = Color.rgb(200, 205, 212); paint.textSize = 12 * px
        c.drawText(text, x, y, paint)
    }
}
