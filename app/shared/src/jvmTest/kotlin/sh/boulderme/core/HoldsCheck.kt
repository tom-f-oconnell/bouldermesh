package sh.boulderme.core

import java.awt.BasicStroke
import java.awt.Color
import java.awt.image.BufferedImage
import java.io.File
import javax.imageio.ImageIO
import kotlin.test.Test

/**
 * A check by hand of a capture of holds for a gym's library (Add gym holds…), on a real one: its kept photos replayed
 * through CaptureFlow as the apps would give them (each with its patches, and the model's if BM_GYM_MODEL names
 * holds.onnx), from a tap on its first hold, saying after each photo where that hold is taken to be, which way it's
 * taken to face, which of its sides it has and what would be asked for next. Skipped unless BM_HOLDS_CHECK is set:
 * "<project folder>|<out folder>" (the project as the server keeps it: capture.json, capture-points.bin, photos/), with
 * "|x,y,z" after it for where the hold really is in the phone's world, if known (the server's cut of it), and "|x,y,z"
 * again for which way the wall there really faces. Writes each photo with the model's holds washed over it and the
 * hold ringed where it's taken to be.
 */
class HoldsCheck {
    @Test fun realCapture() {
        val parts = System.getenv("BM_HOLDS_CHECK")?.split('|') ?: return
        val dir = File(parts[0]); val out = File(parts[1]).apply { mkdirs() }
        fun vec(s: String?) = s?.split(',')?.map { it.toDouble() }?.let { Vec3(it[0], it[1], it[2]) }
        val truth = vec(parts.getOrNull(2)); val wall = vec(parts.getOrNull(3))
        val rec = Reopen.record(File(dir, "capture.json").readText())!!
        val points = readPoints(File(dir, "capture-points.bin").readBytes())
        val seg = System.getenv("BM_GYM_MODEL")?.let { OnnxSegmenter(File(it).readBytes()) }
        fun picture(name: String): Pair<Picture, BufferedImage>? {
            val f = File(dir, "photos/$name").takeIf { it.exists() } ?: return null
            val img = ImageIO.read(f)
            val k = maxOf(1, (maxOf(img.width, img.height) + Picture.SIDE - 1) / Picture.SIDE)
            val w = img.width / k; val h = img.height / k
            val small = BufferedImage(w, h, BufferedImage.TYPE_INT_RGB).also { it.createGraphics().apply {
                setRenderingHint(java.awt.RenderingHints.KEY_INTERPOLATION, java.awt.RenderingHints.VALUE_INTERPOLATION_BILINEAR); drawImage(img, 0, 0, w, h, null); dispose() } }
            return Picture.ofRgb(small.getRGB(0, 0, w, h, null, 0, w).map { it and 0xffffff }.toIntArray(), w, h, step = k.toDouble()) to img
        }
        val shots = rec.shots.filter { it.kept && it.blob.ar != null && it.blob.k != null && it.blob.ref == null }
        fun pose(s: ShotRecord): CameraPose { val ar = s.blob.ar!!; val k = s.blob.k!!; return CameraPose(Vec3.of(ar.p), Quat.of(ar.q), Lens(k.fx, k.fy, k.cx, k.cy, k.w, k.h)) }
        val tapped = rec.gym?.holds?.firstOrNull { it.picked == 1 } ?: error("the capture has no tapped hold")
        val flow = CaptureFlow(CaptureSession(null, null, "check", "check", rec.device, rec.started), holds = rec.mode == "holds", gym = true)
        flow.gymModel = seg != null
        if (flow.phase == Phase.LEVEL) flow.skipLevel()
        val first = shots.first()
        var t = 0.0
        flow.frame(pose(first), true, 0.0, 0.004, t, 0)
        for ((p, spell) in points) if (spell == spellNumber(first.blob.ar!!.s)) flow.addPoint(p.x, p.y, p.z)
        // the tap: from where the first photo was taken (it was taken a moment after), at where the record has the hold
        val at = Vec3.of(tapped.p)
        flow.tap(pose(first).centre, (at - pose(first).centre).unit(), { picture(first.name)?.first?.let { it to pose(first) } }) { at }
        println("tapped ${tapped.id} at ${at.said()} from ${"%.2f".format(pose(first).centre.distance(at))} m: phase ${flow.phase}, ${flow.session.gym?.holds?.size} hold(s)" +
            (truth?.let { ", really at ${it.said()}: ${"%.2f".format(it.distance(at))} m from the tap" } ?: ""))
        val sharp = ImageStats(1.0, 8.0, 0.0, 0.0, 120.0)
        for (s in shots) {
            val pz = pose(s)
            val (pic, img) = picture(s.name) ?: continue
            val was = flow.frame(pz, true, 0.0, 0.004, t + 0.1, 0)
            val asked = was.ui.text
            var shot = was.shoot
            if (!shot) flow.shutter()
            repeat(12) { if (!shot) { t += 0.5; shot = flow.frame(pz, true, 0.0, 0.004, t, 0).shoot } }
            if (!shot) { println("${s.name}: no photo taken there (${flow.frame(pz, true, 0.0, 0.004, t, 0).ui.text})"); continue }
            val logits = seg?.logits(HoldModel.input(pic), pic.w, pic.h)
            val mask = logits?.let { HoldModel.mask(it, pic.w, pic.h) }
            val model = mask?.let { Blobs.find(pic, it) }
            val res = flow.shot(ShotIn(pz, SensorSample(Vec3(0.0, 9.81, 0.0), Vec3.ZERO, magAccuracy = 0, t = t), sharp, 0.004, 80.0, 1.0, true, first.blob.ar!!.s.substringBefore('.'), t, rec.started + t,
                blobs = Blobs.find(pic), modelBlobs = model))
            val gym = flow.session.gym!!
            val spot = flow.session.orbit?.spots?.firstOrNull { it.id == tapped.id }
            val hold = gym.holds.firstOrNull { it.id == tapped.id }
            println("${s.name}: asked \"${asked.take(90)}\"; helped ${res.helped}; ${gym.holds.size} holds (${gym.unchecked.size} to check); " +
                "${model?.size ?: 0} model patches, ${mask?.count { it }?.let { it * 100 / mask.size } ?: 0}% of it holds")
            if (hold != null && spot != null) println("    ${hold.id} at ${hold.p.said()}" + (truth?.let { " (${"%.2f".format(it.distance(hold.p))} m off)" } ?: "") +
                ", r ${"%.2f".format(hold.rM)}, in ${hold.photos} photos; from the phone ${"%.2f".format(pz.centre.distance(hold.p))} m; faces ${spot.front?.said()}" +
                (wall?.let { w -> spot.front?.let { " (${"%.0f".format(angleDeg(it, w))}° off the wall's)" } } ?: "") + " by ${if (hold.normal != null) "the wall" else "its first close photo"}" +
                "; sides ${spot.had.sorted().map { Coverage.SIDE_NAMES[it] }} of ${spot.sides.sorted().map { Coverage.SIDE_NAMES[it] }}; done ${spot.done()}; ${spot.close.size} close, ${spot.linked().size} joined up")
            // the photo, with what the model calls a hold washed white and the hold ringed where it's taken to be
            val g = img.createGraphics()
            if (mask != null) { g.color = Color(255, 255, 255, 110); val k = pic.step.toInt()
                for (y in 0 until pic.h) for (x in 0 until pic.w) if (mask[y * pic.w + x]) g.fillRect(x * k, y * k, k, k) }
            g.stroke = BasicStroke(6f)
            for ((p, c) in listOfNotNull(hold?.p?.let { it to Color.MAGENTA }, truth?.let { it to Color.CYAN })) pz.project(p)?.takeIf { it.depth > 0.05 }?.let { a ->
                g.color = c; val r = ((hold?.rM ?: 0.1) / a.depth * pz.lens.fx).toInt().coerceAtLeast(15)
                g.drawOval(a.u.toInt() - r, a.v.toInt() - r, 2 * r, 2 * r) }
            g.dispose()
            ImageIO.write(img, "jpg", File(out, s.name))
        }
        println("then: \"${flow.frame(pose(shots.last()), true, 0.0, 0.004, t + 1, 0).ui.text}\"")
        val record = flow.session.record(rec.ended)
        println("record: mode ${record.mode}, ${record.marked.size} marked, gym holds ${record.gym?.holds?.size}, to check before sending ${HoldReview.unchecked(record).size}")
    }

    private fun Vec3.said() = "(%.2f, %.2f, %.2f)".format(x, y, z)
}
