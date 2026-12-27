package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.atan
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sqrt
import kotlin.math.tan
import kotlin.random.Random
import sh.boulderme.core.PhoneLocate
import sh.boulderme.core.Sift
import sh.boulderme.core.Vec3

/*
 * Vision for the flying app: PhotoEyes looks at one video frame and says what it shows (Fly.kt's Seen).
 *
 *   Pose     the frame's SIFT features matched to the plan's photo, whose every point is taken to lie on the plan's
 *            wall (EyesPlane.kt). Too close for the photo to match, to earlier frames that were placed: sdM adds up
 *            along such a chain.
 *   Range    EyesRange.kt: parallax between frames, from the drone's own speeds.
 *   Rock     EyesRock.kt: colours, or a RockFinder (a model) if the app gives one.
 *   Climber  EyesClimber.kt: a PersonDetector the app gives (an ONNX model on Android), followed by ClimberTrack.
 *
 * A person detector that suits: YOLOX-Nano (Megvii, github.com/Megvii-BaseDetection/YOLOX: the repository is under
 * Apache-2.0, as its LICENSE file says; it says nothing separate about the weights it releases, which were
 * trained on COCO). 0.91 M parameters, 416x416 input, 25.8 mAP, with an ONNX export and an ONNX Runtime demo in the
 * repository; keep COCO's class 0 (person) and merge overlapping boxes before handing them over. Not Ultralytics'
 * YOLOv5/8/11, which are AGPL-3.0.
 */

/** What PhotoEyes goes by; the defaults are what the tests in EyesTest.kt were run with. */
data class EyesConfig(
    /** The live picture is halved until it's about this wide before features are found. */
    val side: Int = 640,
    val features: Int = 700,
    val photoSide: Int = 1280,
    val photoFeatures: Int = 3000,
    /** The live camera's horizontal field of view, degrees; null: the plan's camera's (f35 and its width), which a 16:9 video keeps. */
    val liveHfovDeg: Double? = null,
    /** Fewest agreeing matches for a pose from the photo, and from an earlier frame. */
    val least: Int = 20,
    val leastChain: Int = 30,
    /** A pose likely further off than this isn't given. */
    val mostSdM: Double = 0.6,
    /** A gimbal keeps the picture level and says its tilt: a pose that has it otherwise is wrong. */
    val mostRollDeg: Double = 6.0,
    val mostTiltOffDeg: Double = 8.0,
    /** A pose further than this from where the pilot thinks the drone is isn't given. */
    val mostFromAboutM: Double = 6.0,
    /** The share of the distance to the wall a pose is taken as off by whatever the matches say (lens, rock that isn't flat). */
    val sdShare: Double = 0.02,
    /** The matches' own sd is multiplied by this: neighbouring features err together. */
    val sdFactor: Double = 2.5,
    val keyframes: Int = 8,
    /** The person detector runs on every this-many-th frame. */
    val detectEvery: Int = 1,
    val seed: Int = 1,
)

/**
 * @param plan the approved plan: its wall, its photo's camera, its drone's camera.
 * @param photoGrey the plan's photo (GET /api/flights/<id>/photo), decoded to grey, pw*ph bytes, upright as shown;
 *   null (or a plan with no wall): no pose is ever given.
 * @param detector finds people; null: no climber is ever told of.
 */
class PhotoEyes(
    private val plan: FlightPlan, photoGrey: ByteArray?, pw: Int, ph: Int,
    private val detector: PersonDetector? = null, private val rockFinder: RockFinder? = null, private val config: EyesConfig = EyesConfig(),
) : Eyes {
    private val random = Random(config.seed)
    private val plane: EyesPlane?
    private val photo: EyesRef?
    private val keys = ArrayList<EyesRef>()
    private val range = EyesRange()
    private val track = ClimberTrack()
    private var frames = 0
    private var lastAt: Vec3? = null

    /** What the last look() made of the pose, in a few words: for the app's log and the tests. */
    var said: String = ""
        private set
    /** How many earlier frames are kept to place later ones by. */
    val kept: Int get() = keys.size

    init {
        val wall = plan.wall; val p = plan.photo
        if (wall != null && wall.along.size == 3 && wall.up.size == 3 && wall.origin.size == 3 && wall.normal.size == 3) {
            // the flight frame's axes as the photo's camera has them: along, level out from the wall, straight up
            val along = Vec3.of(wall.along); val z = Vec3(0.0, 1.0, 0.0); val out = z cross along
            fun flight(v: Vec3) = Vec3(v dot along, v dot out, v dot z)
            plane = EyesPlane(flight(along), flight(Vec3.of(wall.up)))
            photo = if (photoGrey != null && p != null && pw > 0 && ph > 0) photoRef(photoGrey, pw, ph, p, Vec3.of(wall.origin), ::flight) else null
        } else { plane = null; photo = null }
    }

    /** The photo's features and where on the wall each is: the ray through it, as flightgeom.Camera.ray(), met with the plane. */
    private fun photoRef(grey: ByteArray, pw: Int, ph: Int, p: FlightPlan.Photo, origin: Vec3, flight: (Vec3) -> Vec3): EyesRef {
        val (g, w, h) = PhoneLocate.shrink(grey, pw, ph, side = config.photoSide)
        val all = Sift.of(g, w, h, max = config.photoFeatures)
        val tx = tan(p.hfov / 2 / EyesCamera.DEG); val ty = tx * ph / pw
        val pitch = p.pitch / EyesCamera.DEG; val roll = p.roll / EyesCamera.DEG
        val cr = kotlin.math.cos(roll); val sr = kotlin.math.sin(roll); val cp = kotlin.math.cos(pitch); val sp = kotlin.math.sin(pitch)
        val right = Vec3(cr, -sr * cp, sr * sp); val up = Vec3(sr, cr * cp, -cr * sp); val ahead = Vec3(0.0, sp, cp)
        val from = flight(origin * -1.0)        // the camera is the camera frame's origin; the flight frame's is the wall's
        val s = DoubleArray(all.size); val hh = DoubleArray(all.size); val ok = BooleanArray(all.size)
        for (i in 0 until all.size) {
            val x = (2 * (all.xs[i] + 0.5) / w - 1) * tx; val y = (1 - 2 * (all.ys[i] + 0.5) / h) * ty
            val at = plane!!.hit(from, flight(ahead + right * x + up * y)) ?: continue
            s[i] = at.first; hh[i] = at.second; ok[i] = true
        }
        val ix = (0 until all.size).filter { ok[it] }
        return EyesRef(EyesPose.only(all) { ok[it] }, DoubleArray(ix.size) { s[ix[it]] }, DoubleArray(ix.size) { hh[ix[it]] }, 0.0, from, "photo")
    }

    /** Telemetry between frames (ten a second): parallax adds the drone's movement up from all of it. */
    fun moved(t: Telemetry) = range.moved(t)

    /**
     * @param grey the frame, w*h bytes. rgb: the same frame as 3 bytes a pixel (red, green, blue), if at hand: rock is
     *   told better with it, and people are looked for only with it.
     */
    override fun look(grey: ByteArray, rgb: ByteArray?, w: Int, h: Int, t: Telemetry, about: Place?): List<Seen> {
        val seen = ArrayList<Seen>()
        frames++
        val (g, gw, gh) = PhoneLocate.shrink(grey, w, h, side = config.side)
        val sift = Sift.of(g, gw, gh, max = config.features)
        val lens = EyesLens(gw, gh, config.liveHfovDeg ?: videoHfov())
        pose(sift, lens, t, about)?.let { seen.add(it) }
        range.look(sift, lens, t)?.let { seen.add(it) }
        val share = rgb?.let { rockFinder?.share(it, w, h) } ?: EyesRock.share(grey, rgb, w, h)
        seen.add(Seen.Rock(t.atMs, share.coerceIn(0.0, 1.0)))
        if (detector != null && rgb != null && (frames - 1) % max(1, config.detectEvery) == 0)
            track.update(detector.find(rgb, w, h), t.atMs)?.let { seen.add(it) }
        return seen
    }

    /** A 16:9 video from a 4:3 sensor keeps the still's width: the plan's camera's horizontal field of view. */
    private fun videoHfov(): Double {
        val c = plan.camera
        return 2 * atan(43.2666 / 2 / c.f35 * c.width / hypot(c.width.toDouble(), c.height.toDouble())) * EyesCamera.DEG
    }

    private fun pose(sift: Sift, lens: EyesLens, t: Telemetry, about: Place?): Seen.Pose? {
        val plane = plane ?: return null.also { said = "the plan has no wall" }
        var told = ""
        var found: EyesPlaced? = null; var sd = 0.0; var why: String
        fun tryRef(ref: EyesRef, least: Int): Boolean {
            val p = EyesPose.place(sift, lens, ref, plane, least, random) { told += "${ref.name}: $it; " } ?: return false
            val away = -(p.camera.at dot plane.into)
            // an earlier frame's own error is carried whole (it's shared by all its features), the photo's is none
            val own = sqrt((config.sdFactor * p.sdM).let { it * it } + (config.sdShare * away).let { it * it })
            val total = ref.sdM + own
            why = doubt(p, total, away, t, about)
            if (why.isNotEmpty()) { told += "${ref.name}: $why; "; return false }
            if (found == null || total < sd) { found = p; sd = total }
            return true
        }
        if (photo == null || !tryRef(photo, config.least) || found!!.inliers < 2 * config.least) {
            // no match to the photo, or a thin one: earlier frames too, the surest and the nearest to where the drone is
            // thought to be first, and whichever way is surest is told
            val near = about?.let { Vec3(it.x, it.y, it.z) } ?: lastAt
            val order = keys.sortedBy { k -> k.sdM + if (near != null && k.from != null) 0.1 * k.from.distance(near) else 0.0 }
            for (k in order.take(2)) if (tryRef(k, config.leastChain)) break
        }
        val p = found ?: return null.also { said = told.ifEmpty { "nothing to match to" } }
        said = "${p.by}: ${p.inliers} of ${p.matches} agree, ${(p.rmsPx * 10).toInt() / 10.0} px"
        lastAt = p.camera.at
        keep(sift, lens, p, sd, plane)
        return Seen.Pose(t.atMs, p.camera.place, sd, p.inliers)
    }

    /** Why a place found isn't to be believed; "" if it is. */
    private fun doubt(p: EyesPlaced, sd: Double, away: Double, t: Telemetry, about: Place?): String = when {
        sd > config.mostSdM -> "too unsure (${(sd * 100).toInt()} cm)"
        away < 0.3 -> "on the wall"
        abs(p.camera.roll) > config.mostRollDeg -> "the picture would be turned ${p.camera.roll.toInt()}°"
        abs(p.camera.tilt - t.tiltDeg) > config.mostTiltOffDeg -> "the gimbal says ${t.tiltDeg.toInt()}°, this ${p.camera.tilt.toInt()}°"
        about != null && p.camera.at.distance(Vec3(about.x, about.y, about.z)) > config.mostFromAboutM -> "far from where the drone is thought to be"
        else -> ""
    }

    /**
     * Keeps a placed frame to place later ones by, unless one as good is already kept from nearby: its features are
     * put on the wall by its own pose, so whatever that pose is off by, theirs are too.
     */
    private fun keep(sift: Sift, lens: EyesLens, p: EyesPlaced, sd: Double, plane: EyesPlane) {
        if (p.inliers < config.leastChain || sd > config.mostSdM / 2) return
        val c = p.camera
        val away = -(c.at dot plane.into)
        if (keys.any { k -> k.from != null && k.from.distance(c.at) < 0.2 * away && k.sdM <= sd * 1.2 }) return
        val s = DoubleArray(sift.size); val h = DoubleArray(sift.size); val ok = BooleanArray(sift.size)
        for (i in 0 until sift.size) {
            val x = (sift.xs[i] - lens.cx) / lens.f; val y = (sift.ys[i] - lens.cy) / lens.f
            val at = plane.hit(c.at, c.ahead + c.right * x + c.down * y) ?: continue
            s[i] = at.first; h[i] = at.second; ok[i] = true
        }
        val ix = (0 until sift.size).filter { ok[it] }
        if (ix.size < 3 * config.leastChain) return
        if (keys.size >= config.keyframes) keys.removeAt(0)
        keys.add(EyesRef(EyesPose.only(sift) { ok[it] }, DoubleArray(ix.size) { s[ix[it]] }, DoubleArray(ix.size) { h[ix[it]] }, sd, c.at, "frame ${frames}"))
    }
}
