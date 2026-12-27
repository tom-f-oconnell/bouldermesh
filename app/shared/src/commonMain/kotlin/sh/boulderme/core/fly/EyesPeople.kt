package sh.boulderme.core.fly

import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min

/**
 * What goes into YOLOX-Nano (Megvii, Apache-2.0; COCO's classes) and what its answer means, apart from running it, which
 * the app does with ONNX Runtime. Its input is 1 x 3 x SIDE x SIDE: the picture shrunk to fit the top left, blue, green
 * and red planes of 0..255, the rest 114. Its output is a row for each cell of three grids: the box's middle and size
 * (in cells, size as a log), how sure it is that something's there, then how sure of each class.
 */
class EyesPeople(private val least: Double = 0.2, private val run: (FloatArray) -> FloatArray?) : PersonDetector {

    override fun find(rgb: ByteArray, w: Int, h: Int): List<PersonBox> {
        val r = min(SIDE.toDouble() / w, SIDE.toDouble() / h)
        val out = run(input(rgb, w, h, r)) ?: return emptyList()
        return people(out, w * r, h * r)
    }

    private fun input(rgb: ByteArray, w: Int, h: Int, r: Double): FloatArray {
        val x = FloatArray(3 * SIDE * SIDE) { 114f }
        val tw = (w * r).toInt(); val th = (h * r).toInt()
        for (j in 0 until th) {
            val sy = ((j + 0.5) / r - 0.5).coerceIn(0.0, h - 1.0); val y0 = sy.toInt(); val y1 = min(y0 + 1, h - 1); val fy = sy - y0
            for (i in 0 until tw) {
                val sx = ((i + 0.5) / r - 0.5).coerceIn(0.0, w - 1.0); val x0 = sx.toInt(); val x1 = min(x0 + 1, w - 1); val fx = sx - x0
                for (c in 0 until 3) {
                    fun at(px: Int, py: Int) = (rgb[3 * (py * w + px) + 2 - c].toInt() and 255).toDouble()
                    val v = (at(x0, y0) * (1 - fx) + at(x1, y0) * fx) * (1 - fy) + (at(x0, y1) * (1 - fx) + at(x1, y1) * fx) * fy
                    x[(c * SIDE + j) * SIDE + i] = v.toFloat()
                }
            }
        }
        return x
    }

    /** The people in the model's answer, the surest first, one box each; w, h: how much of its input is picture. */
    fun people(out: FloatArray, w: Double, h: Double): List<PersonBox> {
        if (out.size != CELLS * ROW) return emptyList()
        val found = ArrayList<PersonBox>()
        var at = 0
        for (stride in STRIDES) for (gy in 0 until SIDE / stride) for (gx in 0 until SIDE / stride) {
            val score = out[at + 4].toDouble() * out[at + 5]        // class 0 is a person
            if (score >= least) {
                val cx = (out[at] + gx) * stride; val cy = (out[at + 1] + gy) * stride
                val bw = exp(out[at + 2].toDouble()) * stride; val bh = exp(out[at + 3].toDouble()) * stride
                found += PersonBox(((cx - bw / 2) / w).coerceIn(0.0, 1.0), ((cy - bh / 2) / h).coerceIn(0.0, 1.0),
                    ((cx + bw / 2) / w).coerceIn(0.0, 1.0), ((cy + bh / 2) / h).coerceIn(0.0, 1.0), score)
            }
            at += ROW
        }
        val kept = ArrayList<PersonBox>()
        for (b in found.sortedByDescending { it.score }) if (kept.none { shared(it, b) > SAME }) kept += b
        return kept
    }

    private fun shared(a: PersonBox, b: PersonBox): Double {
        val both = max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0)) * max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))
        val all = a.w * a.h + b.w * b.h - both
        return if (all > 0) both / all else 0.0
    }

    companion object {
        const val FILE = "yolox_nano.onnx"
        const val SIDE = 416
        const val ROW = 85
        const val CELLS = 3549                      // 52 x 52 + 26 x 26 + 13 x 13
        private val STRIDES = intArrayOf(8, 16, 32)
        private const val SAME = 0.45               // boxes sharing more than this are of one person
    }
}
