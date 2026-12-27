package sh.boulderme.core.fly

import kotlin.math.max
import kotlin.math.sqrt

/**
 * Something better at telling rock from the rest than colours are (the site uses a segmentation model for a photo's
 * outline, backend/topoline.py's face()): the share of the middle of an RGB picture that's rock, 0..1, or null if it
 * can't say for this frame.
 */
fun interface RockFinder {
    fun share(rgb: ByteArray, w: Int, h: Int): Double?
}

/**
 * How much of the middle of a picture is rock, by colour and smoothness alone: sky is bright and blue or bright,
 * pale and smooth; plants are greener than they're red or blue; the rest is taken as rock. Crude: dry grass, bare
 * earth, a grey building and a person all count as rock, and blue-grey rock in shade that's smooth at this size as
 * sky. Good for "the rock has ended and there's sky here", not for an outline.
 */
object EyesRock {
    /** The middle: this share of the width and of the height, centred. */
    const val MIDDLE = 0.5

    /**
     * @param rgb 3 bytes a pixel (red, green, blue), rows w pixels apart, or null: then only bright smooth sky is
     *   told from rock, from `grey`.
     */
    fun share(grey: ByteArray, rgb: ByteArray?, w: Int, h: Int): Double {
        val cell = max(4, w / 160)
        val x0 = (w * (1 - MIDDLE) / 2).toInt(); val x1 = (w * (1 + MIDDLE) / 2).toInt()
        val y0 = (h * (1 - MIDDLE) / 2).toInt(); val y1 = (h * (1 + MIDDLE) / 2).toInt()
        var cells = 0; var rock = 0
        var cy = y0
        while (cy + cell <= y1) {
            var cx = x0
            while (cx + cell <= x1) {
                var r = 0.0; var g = 0.0; var b = 0.0; var l = 0.0; var l2 = 0.0
                for (y in cy until cy + cell) for (x in cx until cx + cell) {
                    val i = y * w + x
                    val v = grey[i].toInt() and 0xff
                    l += v; l2 += v * v
                    if (rgb != null) { r += rgb[3 * i].toInt() and 0xff; g += rgb[3 * i + 1].toInt() and 0xff; b += rgb[3 * i + 2].toInt() and 0xff }
                }
                val n = cell * cell
                l /= n; r /= n; g /= n; b /= n
                val rough = sqrt(max(l2 / n - l * l, 0.0))
                val sky: Boolean; val plant: Boolean
                if (rgb != null) {
                    val top = max(r, max(g, b)); val low = minOf(r, g, b)
                    sky = (b > r + 12 && b >= g - 2 && top > 100 && rough < 9) || (top > 205 && top - low < 28 && rough < 4)
                    plant = g > r + 6 && g > b + 10
                } else {
                    sky = l > 205 && rough < 4; plant = false
                }
                cells++
                if (!sky && !plant) rock++
                cx += cell
            }
            cy += cell
        }
        return if (cells == 0) 0.0 else rock.toDouble() / cells
    }
}
