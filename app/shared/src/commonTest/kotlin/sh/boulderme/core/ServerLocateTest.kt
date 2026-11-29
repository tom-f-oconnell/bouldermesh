package sh.boulderme.core

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ServerLocateTest {
    private val lens = Lens(1000.0, 1000.0, 1280.0, 960.0, 2560, 1920)

    private fun frame(id: Int, w: Int, h: Int) =
        LocateFrame(id, ByteArray(w * h) { ((it % w + it / w) % 256).toByte() }, w, h, CameraPose(Vec3.ZERO, Quat.IDENTITY, lens.scaledTo(w, h)))

    @Test fun framesAreShrunkWithTheirLens() {
        val s = ServerLocate.sized(listOf(frame(1, 2560, 1920), frame(2, 640, 480)) + (3..6).map { frame(it, 64, 48) })
        assertEquals(ServerLocate.MAX_FRAMES, s.size)
        assertEquals(1280 to 960, s[0].w to s[0].h)
        assertEquals(Lens(500.0, 500.0, 640.0, 480.0, 1280, 960), s[0].lens)
        assertEquals(1280 * 960, s[0].grey.size)
        assertEquals(640 to 480, s[1].w to s[1].h, "small enough already")
        // the mean of each 2x2: (x + y) of its top left, plus one
        assertEquals((2 * 10 + 2 * 7 + 1) % 256, s[0].grey[7 * 1280 + 10].toInt() and 0xff)
    }

    @Test fun theRequestIsAsTheServerTakesIt() {
        val s = ServerLocate.sized(listOf(frame(7, 640, 480)))
        val body = Json.parseToJsonElement(ServerLocate.request(s, listOf(byteArrayOf(-1, -40, 1, 2)))).jsonObject
        val f = body["frames"]!!.jsonArray[0].jsonObject
        assertEquals(7, f["id"]!!.jsonPrimitive.int)
        assertEquals("/9gBAg==", f["jpeg_b64"]!!.jsonPrimitive.content)
        assertEquals(640, f["lens"]!!.jsonObject["w"]!!.jsonPrimitive.int)
        assertEquals("250.0", f["lens"]!!.jsonObject["fx"]!!.jsonPrimitive.content)
    }

    /** What the server made of each frame's features, when asked (the owner's view of lining up). */
    @Test fun whatTheServerSaw() {
        val s = ServerLocate.sized(listOf(frame(3, 640, 480)))
        assertTrue("\"seen\"" !in ServerLocate.request(s, listOf(byteArrayOf(1))), "not asked for unless wanted")
        assertEquals("true", Json.parseToJsonElement(ServerLocate.request(s, listOf(byteArrayOf(1)), seen = true)).jsonObject["seen"]!!.jsonPrimitive.content)
        val answer = """{"located": [], "ms": 90, "seen": [
            {"id": 3, "placed": false, "features": 812, "n_matched": 640, "n_agree": 12,
             "matched": [[10.5, 20.0, 0.1, 0.2, 0.3, 1], [30.0, 40.0, 1.0, 2.0, 3.0, 0], [1, 2, 3]],
             "rest": [[5.0, 6.0], [7.0, 8.0]], "points": [[0.5, 0.25, 0.125]]},
            {"id": 9, "placed": true, "features": 5}]}"""
        val got = ServerLocate.seen(answer, s)
        assertEquals(1, got.size, "a frame that wasn't sent is left out")
        val l = got[0]
        assertTrue(l.id == 3 && l.by == "server" && !l.placed && l.features == 812 && l.lens == s[0].lens)
        assertEquals(listOf(10.5f, 20f, 0.1f, 0.2f, 0.3f, 30f, 40f, 1f, 2f, 3f), l.matched.toList(), "a match cut short is left out")
        assertEquals(listOf(true, false), l.agree.toList())
        assertEquals(12, l.agreeing); assertEquals(640, l.matches)
        assertEquals(listOf(5f, 6f, 7f, 8f), l.rest.toList())
        assertEquals(listOf(0.5f, 0.25f, 0.125f), l.model.toList())
        assertEquals(emptyList(), ServerLocate.seen("""{"located": [], "ms": 4}""", s))
        assertEquals(emptyList(), ServerLocate.seen("<html>busy</html>", s))
    }

    @Test fun theAnswerIsTheCameraInTheMesh() {
        // backend/locateapi.pose_answer() of COLMAP's R (130° about (1, 2, 3)) and t for a camera at (1, -2, 3); the
        // point below is at (0.3, -0.2, 5) in that camera: (335, 230) in its picture (fx 250), by COLMAP's x = R X + t
        val s = ServerLocate.sized(listOf(frame(3, 640, 480)))
        val answer = """{"located": [{"id": 3, "c": [1.0, -2.0, 3.0], "q": [0.42261826, -0.24222094, -0.48444189, -0.72666283],
            "inliers": 40, "rms_px": 1.25, "how": "phone"}, {"id": 9, "c": [0, 0, 0], "q": [1, 0, 0, 0], "inliers": 99, "rms_px": 1}],
            "ms": 210}"""
        val got = ServerLocate.located(answer, s)
        assertEquals(1, got.size, "a frame that wasn't sent is left out")
        val l = got[0]
        assertEquals(3, l.id); assertEquals(40, l.inliers); assertEquals("server", l.by)
        val p = l.mesh.project(Vec3(0.3853788158712479, 2.4647576469623935, 5.195035296734652))!!
        assertTrue(kotlin.math.abs(p.u - 335.0) < 1e-4 && kotlin.math.abs(p.v - 230.0) < 1e-4, "$p")
        assertEquals(emptyList(), ServerLocate.located("<html>busy</html>", s))
        assertEquals(emptyList(), ServerLocate.located("""{"error": "the server is placing others' frames", "retry_s": 2}""", s))
    }
}
