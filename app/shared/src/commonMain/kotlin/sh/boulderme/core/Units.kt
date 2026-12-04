package sh.boulderme.core

import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * The units lengths are shown in: the phone's own (Local), or chosen in the settings, as the site's own setting. Every
 * length the apps say goes through here, in the system the app set at its start (`imperial`), and the pages they open
 * are told it by their address (`param`).
 */
object Units {
    enum class Choice(val key: String, val label: String) {
        LOCAL("local", "Local"), IMPERIAL("imperial", "Imperial"), METRIC("metric", "Metric");
        companion object { fun of(key: String?): Choice = entries.firstOrNull { it.key == key } ?: LOCAL }
    }

    /** Whether lengths are in feet and inches (else metres and centimetres), as the app last set it from the choice. */
    var imperial: Boolean = false

    /** The choice made, with what Local is on this phone: whether lengths go in feet and inches. */
    fun resolve(choice: Choice, phoneImperial: Boolean): Boolean = when (choice) {
        Choice.LOCAL -> phoneImperial
        Choice.IMPERIAL -> true
        Choice.METRIC -> false
    }

    /** What a page of the site is told: "&units=imperial" or "&units=metric", for after its ?app=. */
    fun param(): String = "&units=" + if (imperial) "imperial" else "metric"

    /** Countries whose people go by feet and inches, for a phone that can't say (by its region's code). */
    fun countryImperial(country: String?): Boolean = country?.uppercase() in setOf("US", "LR", "MM")

    private const val FT = 0.3048
    private const val MI = 1609.344

    private fun tenths(x: Double): String { val r = (x * 10).roundToInt(); return if (r % 10 == 0) "${r / 10}" else "${r / 10}.${abs(r % 10)}" }

    /** A step to move, as capture hints say it: "35 cm", "1.4 m"; "14 in", "4.5 ft". */
    fun step(m: Double, imp: Boolean = imperial): String = if (!imp) {
        if (m < 0.95) "${max(5, ((m * 100).roundToInt() / 5) * 5)} cm" else "${tenths(m)} m"
    } else {
        val inch = m / 0.0254
        if (inch < 23.5) "${max(2, inch.roundToInt())} in" else "${tenths((m / FT * 2).roundToInt() / 2.0)} ft"
    }

    /** A length of a few metres, as a wall's or a walk's: "2.4 m", "12 m"; "8 ft", "39 ft". */
    fun metres(m: Double, imp: Boolean = imperial): String = if (!imp) {
        if (m < 10) "${tenths(m)} m" else "${m.roundToInt()} m"
    } else {
        val ft = m / FT
        if (ft < 10) "${tenths(ft)} ft" else "${ft.roundToInt()} ft"
    }

    /** How far off something is: "40 m", "1.3 km"; "130 ft", "0.8 mi" (in feet under about a fifth of a mile). */
    fun distance(m: Double, imp: Boolean = imperial): String = if (!imp) {
        if (m < 950) "${max(0, (m / 10).roundToInt() * 10)} m" else "${tenths(m / 1000)} km"
    } else {
        val ft = m / FT
        if (ft < 1000) "${max(0, (ft / 10).roundToInt() * 10)} ft" else "${tenths(m / MI)} mi"
    }

    /** A small length: "3.2 mm", "4 cm"; "0.13 in", "1.6 in". */
    fun small(m: Double, imp: Boolean = imperial): String = if (!imp) {
        if (m < 0.01) "${tenths(m * 1000)} mm" else if (m < 0.1) "${tenths(m * 100)} cm" else "${(m * 100).roundToInt()} cm"
    } else {
        val inch = m / 0.0254
        if (inch < 1) "${(inch * 100).roundToInt() / 100.0} in" else if (inch < 10) "${tenths(inch)} in" else "${inch.roundToInt()} in"
    }

    /** "a metre", or "3 ft": how far a step along is, or a photo off. */
    fun aMetre(imp: Boolean = imperial): String = if (imp) "3 ft" else "a metre"

    /** A person's height or wingspan: "178 cm"; 5'10". */
    fun height(cm: Double, imp: Boolean = imperial): String = if (!imp) "${cm.roundToInt()} cm" else {
        val i = (cm / 2.54).roundToInt()
        "${i / 12}'${i % 12}\""
    }

    /** The difference between two of them (an ape index): "+6 cm", "−2 cm"; "+2 in". */
    fun diff(cm: Double, imp: Boolean = imperial): String {
        val v = if (imp) (cm / 2.54).roundToInt() else cm.roundToInt()
        return "${if (v >= 0) "+" else "−"}${abs(v)} ${if (imp) "in" else "cm"}"
    }

    /** What a height or wingspan is typed as, for a field's label: "cm" or "ft and in, as 5'9\"". */
    fun heightUnit(imp: Boolean = imperial): String = if (imp) "ft and in, as 5'9\"" else "cm"

    /** A height or wingspan as typed into its field, from height(): the field's text for one in cm, or "" for none. */
    fun heightText(cm: Double?, imp: Boolean = imperial): String =
        cm?.let { if (imp) height(it, true) else (if (it % 1.0 == 0.0) "${it.toInt()}" else "$it") } ?: ""

    /**
     * A height or wingspan as typed, in cm: in cm where metric; where imperial, 5'9", 5' 9, 5 9, 5ft 9in, 69 in or 69
     * (a number under 9 taken as feet, over as inches). Null where it isn't one.
     */
    fun parseHeight(text: String, imp: Boolean = imperial): Double? {
        val t = text.trim().lowercase().replace(',', '.').replace('’', '\'').replace('′', '\'').replace('″', '"').replace("''", "\"")
        if (t.isEmpty()) return null
        if (!imp) return t.removeSuffix("cm").trim().toDoubleOrNull()
        val cm = { inches: Double -> floor(inches * 2.54 * 10 + 0.5) / 10 }
        Regex("""^(\d+(?:\.\d+)?)\s*(?:"|in|inch|inches)$""").find(t)?.let { return cm(it.groupValues[1].toDouble()) }
        val m = Regex("""^(\d+(?:\.\d+)?)\s*('|ft|feet|foot)?\s*(?:(\d+(?:\.\d+)?)\s*(?:"|in|inch|inches)?)?$""").find(t) ?: return null
        val a = m.groupValues[1].toDouble(); val b = m.groupValues[3].toDoubleOrNull()
        return cm(if (b == null && m.groupValues[2].isEmpty() && a > 9) a else a * 12 + (b ?: 0.0))
    }
}
