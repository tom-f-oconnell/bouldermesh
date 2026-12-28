package sh.boulderme.carrier

import org.opencv.core.CvType
import org.opencv.core.Mat
import org.opencv.objdetect.ArucoDetector
import org.opencv.objdetect.DetectorParameters
import org.opencv.objdetect.Objdetect
import sh.boulderme.core.carrier.Mark
import sh.boulderme.core.carrier.Marks
import sh.boulderme.core.carrier.fromCamera

/** Finds the marks on the tray in a grey picture (OpenCV); Marks.place() in the shared code says where they put the camera. */
class Tags(private val hfov: Double = 66.0) {
    private val detector = ArucoDetector(Objdetect.getPredefinedDictionary(Objdetect.DICT_APRILTAG_36h11), DetectorParameters().apply {
        _cornerRefinementMethod = Objdetect.CORNER_REFINE_SUBPIX; _minMarkerPerimeterRate = 0.01
    })
    private var picture = Mat()

    fun look(grey: ByteArray, w: Int, h: Int, atMs: Long): Mark? {
        if (picture.cols() != w || picture.rows() != h) { picture.release(); picture = Mat(h, w, CvType.CV_8UC1) }
        picture.put(0, 0, grey)
        val quads = ArrayList<Mat>(); val ids = Mat()
        try {
            detector.detectMarkers(picture, quads, ids)
            val got = quads.indices.associate { i ->
                val four = FloatArray(8); quads[i].get(0, 0, four)
                ids.get(i, 0)[0].toInt() to four.map { it.toDouble() }
            }
            val p = Marks.place(got, w, h, hfov) ?: return null
            return fromCamera(atMs, p.ahead, p.right, p.below, p.turnDeg)
        } finally { quads.forEach { it.release() }; ids.release() }
    }
}
