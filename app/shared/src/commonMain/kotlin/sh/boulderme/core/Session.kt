package sh.boulderme.core

import kotlin.math.max

/**
 * `stillLens`: holds wanted in detail are taken as full-size stills with it (FrameOut.still).
 *
 * What the phone knows as each camera frame arrives: where it is in the world (with the lens of the photos it takes),
 * how fast it's turning, its shutter time, and how far clockwise its picture is turned to be shown upright (90 for a
 * phone held upright), which is what makes a hint's left and right the screen's.
 */
data class FrameIn(val pose: CameraPose, val gyroRadS: Double, val exposureS: Double, val tracking: Boolean, val t: Double, val uprightDeg: Int = 0,
                   val stillLens: Lens? = null)     // the lens of a full-size still, on a phone whose photos are otherwise its tracking's frames

/** What to show and do for a frame: the hint, whether to take a photo now, and how far along the capture is. */
data class FrameOut(val hint: Hint, val shoot: Boolean, val progress: Progress, val blurPx: Double,
                    val still: Boolean = false,     // a photo taken now should be a full-size still: it's of a hold wanted in detail
                    val status: String = "",        // how that hold stands, in a line
                    val steadyS: Double = 0.0,      // how long the phone has held still enough for a photo, to this frame
                    val steady: Boolean = false,    // and whether that's long enough for one now (Steadiness)
                    val redundant: Boolean = false, // something's still to do, but a photo from just here would add nothing to it
                    val smear: Quality.Smear? = null)   // blurPx in its parts, for the log

/** Something to draw in the world: a hold, an edge or a marked spot, coloured by how done it is (Coverage.LEVEL_*). */
data class Marker(val id: String, val world: Vec3, val radiusM: Double, val level: Int, val kind: String, val current: Boolean,
                  val role: String? = null,     // a hold's: what it's drawn in is the plan's colour for it, as the site draws it
                  val rgb: Int? = null)         // or this colour (0xRRGGBB): a gym climb's hold, its own

/**
 * A photo just taken: where from, as stored (its pose and lens are the stored picture's: CameraPose.turned() of the
 * tracking's, if the picture is turned upright to store it, by `turnedDeg` clockwise), the sensors then, and what its
 * pixels say.
 */
data class ShotIn(
    val pose: CameraPose, val sensors: SensorSample, val stats: ImageStats?, val exposureS: Double?, val iso: Double?, val focusM: Double?,
    val tracking: Boolean, val arSession: String, val t: Double, val unix: Double, val sensorOrientation: Int = 90, val gyroRadS: Double = 0.0,
    val turnedDeg: Int = 0,
    val still: Boolean = false,         // a full-size still (FrameOut.still), its pose the tracking's either side of it (span)
    val span: BlobSpan? = null, val paused: Boolean = false, val lensDerived: Boolean = false,
    val card: Boolean = false,          // a bank card lies beside the hold being photographed: kept for its size, and counted for nothing else
    val features: Features? = null,     // its corners (Features.of()), to match against the photos near it: for a warning only
    val blobs: List<Blob>? = null,      // in a gym capture: its patches of one colour (Blobs.find()), and those a hold-finding model found, if the phone has one
    val modelBlobs: List<Blob>? = null,
    val arPoints: Int? = null,          // the points the tracking was following as it was taken, and those it had found in what it shows
    val arCells: Int? = null,
    val depthM: Double? = null,         // how far off what it shows is: the middle depth of the tracked points in it, where there are some
    val speedMS: Double? = null,        // how fast the phone was moving as it was taken (CaptureSession.speedNow then), where the app can
                                        // say: without it, its speed as it's judged, which is a moment later
)

/** The verdict on it: whether to keep its file, why not if not, what it helped, and the text to put in the file. */
data class ShotOut(val record: ShotRecord, val kept: Boolean, val why: List<String>, val helped: List<String>, val userComment: String,
                   val smear: Quality.Smear? = null,    // the smear it was judged by, in its parts
                   val speedAfterMS: Double? = null)    // how fast the phone was moving by the time it was judged, for the log

/**
 * One capture, from lining the mesh up to the last photo: the phone's apps feed it what their sensors and camera say,
 * and show what it answers. Either guided by a mesh there already is (a plan and its guide), or of a rock with none
 * (`orbit` set by where the rock is).
 *
 * @param id this capture's own name, in its photos' names.
 * @param app the app and its version; device: the phone.
 */
/** The middle a capture of the scenery alone walks round: where it was tapped, in spell `spell` of the tracking, and how far out the walk goes (SceneryWalk's). */
class SplatMiddle(val centre: Vec3, val spell: Int, var rockM: Double, var ringM: Double)

class CaptureSession(val plan: Plan?, val guide: GuideMesh?, val id: String, val app: String, val device: String, private var started: Double) {
    val coverage: Coverage? = plan?.let { Coverage(it, guide) }
    var orbit: Orbit? = null
        private set
    /** A gym climb's holds, found by their colour, in a capture for one (CaptureFlow's gym): each a spot of the orbit. */
    var gym: Gym? = null
    /** A capture of the scenery alone (CaptureFlow's splat, the site owner's: mode "splat"): no photos of a rock, only the turn on the spot and the walk round. */
    var splatOnly = false
    /** And the middle its walk goes round, as tapped (null till then). */
    var splatMiddle: SplatMiddle? = null
    /** And each time its tracking blinked, its world kept (blink()): spell, when it came back, how long lost, moved, turned. */
    private val blinks = ArrayList<Blink>()
    private class Blink(val spell: Int, val t: Double, val lostS: Double, val movedM: Double?, val turnedDeg: Double?)
    var fit: Similarity? = null
        private set
    var refined: Registration.Refined? = null
        private set
    val taps = ArrayList<Pair<Vec3, Vec3>>()
    var auto = true                     // photos take themselves when one's worth taking
    var steadiness = Steadiness.STRICT  // how still the phone has to be for a photo
    /** Which way is down, if a turn on the spot found it (else the tracking's own): for photos of its spell only (levelSpell). */
    var level: Level? = null
        private set
    /** The spell of the phone's tracking (1 the first) the latest turn on the spot was in: its down holds in that world alone. */
    var levelSpell = 0
        private set
    private val levelSpells = HashSet<Int>()        // and those it was carried into, over a blink of the tracking (carryLevel())
    private val levels = ArrayList<Pair<Int, RecordLevel>>()        // this visit's turns, each with its spell
    private val carried = HashMap<Int, Int>()       // spells a turn's down was carried into, each with the one it was found in
    private var earlierLevels: List<RecordLevel> = emptyList()      // and those of the capture carried on, as it recorded them
    var calibration: RecordCalibration? = null
    var place: GpsAverager.Result? = null
    var set: String? = null             // the set of beta the capture is for, if one was chosen: its holds are wanted in detail
    var licence: String? = null         // what its photos are given under, and who to credit: as the app's settings say
    var credit: String? = null
    private val nearest: GuideMesh.Nearest? = guide?.let { g -> val (lo, hi) = g.bounds(); g.Nearest(max(1e-6, (hi - lo).norm / 40)) }
    private val shots = ArrayList<ShotRecord>()
    /** The photos taken so far, kept or not (an earlier visit's first, where this carries one on). */
    val taken: List<ShotRecord> get() = shots
    private val scenery = ArrayList<SceneryShot>()
    private class Marked(val id: String, val world: Vec3, val spell: Int, val mesh: Vec3?)
    private val marked = ArrayList<Marked>()
    val markedCount: Int get() = marked.size
    val sceneryCount: Int get() = scenery.size
    private val fields = ArrayList<Double>()
    private val sharps = ArrayList<Double>()
    private val matched = ArrayDeque<Triple<String, CameraPose, Features>>()      // kept photos' corners, the latest MATCHED_MOST
    private var current: String? = null
    private var lastPose: CameraPose? = null
    private var lastT = 0.0
    private var speed = 0.0
    private var lastShotT = -1e9
    private var steadySince: Double? = null
    private var refused: CameraPose? = null     // where the last photo not kept for its light was taken from: Auto takes no other from there
    private var refusedWhy = ""
    private var kept = 0
    private var earlier: CaptureRecord? = null      // the capture as it was finished, if this carries it on (restore())
    /** Where that capture's visit had the mesh, in its own world: the fit it finished with; null for none. */
    val earlierFit: Similarity? get() = earlier?.fit?.let { Similarity(it.scale, Quat.of(it.rot), Vec3.of(it.shift)) }

    val mode: String get() = if (plan != null) "plan" else if (splatOnly) "splat" else if (gym?.all == true) "holds" else "orbit"
    val shotCount: Int get() = kept
    val currentTarget: String? get() = current

    // ---- lining the mesh up ------------------------------------------------------------------------------------------
    /** A spot tapped on the mesh (its coordinates) and the same spot tapped in the world. Returns the fit once two are in, if they can say. */
    fun tap(mesh: Vec3, world: Vec3): Similarity? {
        taps.add(mesh to world)
        return solveTaps()
    }

    fun clearTaps() { taps.clear(); fit = null; refined = null; held = false }

    /** Whether the fit is left as it is rather than tightened: from placed frames, with a size the plan knows. */
    var held = false
        private set

    /**
     * Lines the mesh up by a fit found with no taps (Locate.fromLocated()): taps so far are dropped. With
     * the size known such a fit isn't tightened: the points tracked, many of them on what isn't the mesh, pull it off.
     */
    fun located(f: Similarity) { taps.clear(); refined = null; held = plan?.frame?.scaleGuessed == false; setFit(f) }

    private fun solveTaps(): Similarity? {
        val f = Registration.fromTaps(taps) ?: return null
        held = false
        setFit(f)
        return f
    }

    private fun setFit(f: Similarity) { fit = f; coverage?.metresPerUnit = f.scale }

    /** How far the taps' size is from the server's, as a ratio (1: the same); null if the server's was a guess. */
    fun scaleAgainstServer(): Double? = plan?.takeIf { !it.frame.scaleGuessed }?.let { p -> fit?.let { it.scale / p.frame.metresPerUnit } }

    /** Tightens the fit against points the phone's tracking has found in the world. Returns how it went, or null if it couldn't. */
    fun refine(worldPoints: List<Vec3>): Registration.Refined? {
        val f = fit ?: return null
        return refineWith(f, tighter(f, worldPoints) ?: return null)
    }

    /**
     * The slow half of refine(): a tighter fit than `start` against these points. It reads nothing of this session that
     * changes, so an app works it out off the thread its frames are drawn on, then hands it to refineWith().
     */
    fun tighter(start: Similarity, worldPoints: List<Vec3>): Registration.Refined? {
        val g = guide ?: return null; val n = nearest ?: return null
        val r = Registration.refine(start, worldPoints, g, n) ?: return null
        return r.copy(on = Registration.countOn(r.fit, worldPoints, g, n), before = Registration.countOn(start, worldPoints, g, n))
    }

    /** Takes a fit tighter() made from `start`, unless the fit has been set afresh since, or this one is more likely wrong than that was. */
    fun refineWith(start: Similarity, r: Registration.Refined): Registration.Refined? {
        if (fit != start) return null
        // a fit that moved the mesh a long way, or that few points agree with, is more likely wrong than the taps were
        if (r.rmsM > 0.15 || r.fit.apply(Vec3.ZERO).distance(start.apply(Vec3.ZERO)) > 1.5) return null
        // one that leaves points off the mesh that were on it is sliding away from it: most points in a gym are on what isn't the mesh
        if (r.on != null && r.before != null && r.on < r.before) return null
        refined = r
        setFit(r.fit)
        return r
    }

    /** Starts capturing a rock with no mesh: its middle, in the world. */
    /** A rock with no mesh, outdoors: a lap of stops round it (Lap), with no middle to tap. */
    fun startLap() { orbit = Orbit(Vec3.ZERO, lap = Lap()) }
    fun startOrbit(centre: Vec3) { orbit = Orbit(centre, spotsOnly = gym?.all == true) }     // holds for a gym's library: only the holds, no walking round

    /** A gym capture with no tapping (Sweep.CLIMB or Sweep.WALL), once its section is framed; null for any other. */
    var sweep: String? = null
        private set

    /**
     * Starts a gym capture with no tapping: the framed section's cells, each wanted from Sweep.VIEWS directions, as
     * finely as a phone can get them from a floor `floorY` (the tracking's height) below.
     */
    fun startSweep(kind: String, section: Sweep.Section, floorY: Double, fx: Double) {
        sweep = kind
        orbit = Orbit(section.centre, sweep = true).also { o ->
            section.cells.forEachIndexed { i, p ->
                o.addSpot(p, "c$i").apply { rM = Sweep.CELL_M * 0.35; wantDirs = Sweep.VIEWS; needGsdM = Sweep.gsdFor(p, floorY, fx); front = section.normal; frontFrom = "wall" }
            }
        }
    }

    /**
     * Makes the orbit's spots the gym climb's holds as now found and kept (Gym.Hold.ok): new ones added, those no longer
     * found or kept taken away, and each where it's now found, asking as finely as a phone can photograph it from the ground.
     */
    fun syncGym() {
        val g = gym ?: return; val orb = orbit ?: return
        val fx = lastPose?.lens?.fx ?: shots.lastOrNull { it.kept }?.blob?.k?.fx ?: DEFAULT_FX
        // found but not checked yet: not asked for until kept; nor, with only new holds wanted, one the gym's library knows
        fun asked(h: Gym.Hold) = h.ok && !(g.newOnly && h.known != null)
        val ids = g.holds.filter(::asked).map { it.id }.toSet()
        for (s in orb.spots.filter { it.gym && it.id !in ids }) orb.removeSpot(s.id)
        val floor = g.floorY
        for (h in g.holds) {
            if (!asked(h)) continue
            val s = orb.spot(h.id) ?: orb.addSpot(h.p, h.id, gym = true)
            s.p = h.p; s.rM = h.rM; s.needGsdM = g.bestGsdM(h.p, fx)
            if (s.had.isEmpty() && s.close.isEmpty()) h.normal?.let { s.front = it; s.frontFrom = "wall" }      // once a side is had, which way it faces stays as those were told by
            // a hold for the library (every hold of a capture to add holds; one new to it, where only those are wanted)
            // is wanted from every side a phone can get to: not from under the floor, nor from higher than it can be
            // held. One with no such side (out of reach) is asked for as any hold is: from below, as finely as can be
            val detail = (g.all || (g.newOnly && g.library != null)) && !g.high(h.p)
            s.sides = if (!detail) emptySet() else (Coverage.SIDE_FRONT..Coverage.SIDE_BELOW).filter { side ->
                val y = s.sideSpot(side, Gym.STANDOFF_M).y
                side !in s.dropped && (floor == null || s.front == null || (y >= floor + SIDE_LOW_M && y <= floor + Gym.REACH_M))
            }.toSet()
        }
    }


    /**
     * A hold tapped on the rock (`world`, in spell `spell` of the phone's tracking): to photograph close up from all round,
     * and to add to the mesh made of the capture as a set of beta of the account's. With a mesh lined up, a target of
     * its own, in the capture's set of beta if it's for one; with none, a spot of the orbit. Returns its id, or null with
     * neither yet.
     */
    fun markHold(world: Vec3, spell: Int): String? {
        val cov = coverage; val f = fit; val orb = orbit
        val id: String; var inMesh: Vec3? = null
        if (cov != null && f != null) {
            val m = f.inverse().apply(world)
            id = "p${marked.size + 1}"
            holdTarget(cov, id, m, lastPose?.let { (f.inverse().apply(it.centre) - m).unit() })
            inMesh = m
        } else if (orb != null) id = orb.addSpot(world).id.let { s -> if (marked.any { it.id == s }) "$s.$spell" else s }     // a spot of a capture carried on
        else return null
        marked.add(Marked(id, world, spell, inMesh))
        return id
    }

    /** Takes back the hold last marked, if it's `id`: as if it never was. Whether it was. */
    fun unmark(id: String): Boolean {
        val m = marked.lastOrNull()?.takeIf { it.id == id } ?: return false
        marked.removeAt(marked.size - 1)
        if (m.mesh != null) coverage?.remove(id) else orbit?.removeSpot(id.substringBefore('.'))
        if (current == id) current = null
        return true
    }

    /** A hold marked on the phone, as a target at `m` in the mesh: facing as the mesh does there, else `away` (towards the phone). */
    private fun holdTarget(cov: Coverage, id: String, m: Vec3, away: Vec3?) {
        val g = guide; val n = nearest
        val face = if (g != null && n != null) n.of(m, MARK_NEAR_M / cov.metresPerUnit)?.first else null
        val normal = if (face != null) g!!.normal(face) else away ?: Vec3(0.0, 0.0, 1.0)
        cov.add(Target(id, "hold", m.toList(), normal.toList(), MARK_REACH_M / cov.metresPerUnit, prio = 3, from = "phone",
            climbs = cov.scope.climbs.sorted(), sets = listOfNotNull(cov.scope.set), detailM = MARK_DETAIL_M))
    }

    /**
     * Takes up a capture finished earlier, to carry it on (CaptureFlow.reopen()): its photos, scenery and marked holds
     * are kept, and named on from. With a mesh, what its photos covered counts again, by the fit they were taken with,
     * and what was skipped stays skipped. Its tracking's world isn't this one: the rock is lined up afresh.
     */
    fun restore(was: CaptureRecord) {
        earlier = was
        started = was.started
        shots.addAll(was.shots); kept = shots.count { it.kept }
        scenery.addAll(was.scenery)
        val cov = coverage
        val fitWas = was.fit?.let { Similarity(it.scale, Quat.of(it.rot), Vec3.of(it.shift)) }
        if (cov != null && fitWas != null) cov.metresPerUnit = fitWas.scale     // until this visit's lining up says
        for (h in was.marked) {
            marked.add(Marked(h.id, Vec3.of(h.p), spellNumber(h.s), h.m?.let { Vec3.of(it) }))
            if (cov != null && h.m != null) holdTarget(cov, h.id, Vec3.of(h.m), null)
        }
        if (cov != null && fitWas != null) {
            for (s in shots) {
                val ar = s.blob.ar; val k = s.blob.k
                if (!s.kept || s.blob.ref != null || ar == null || k == null) continue
                cov.addShot(CameraPose(Vec3.of(ar.p), Quat.of(ar.q), Lens(k.fx, k.fy, k.cx, k.cy, k.w, k.h)).into(fitWas))
            }
        }
        for ((id, why) in was.skipped) cov?.skip(id, why)
        // each earlier turn on the spot holds in its own spell's world: kept as recorded, for the server to level by. A
        // record from before v 6 has one, in the first spell
        earlierLevels = was.levels.ifEmpty { listOfNotNull(was.level?.let { it.copy(s = it.s ?: firstSpellName(was)) }) }
    }

    private fun firstSpellName(was: CaptureRecord): String? = (was.shots.mapNotNull { it.blob.ar?.s } + was.scenery.map { it.ar.s }).firstOrNull()?.substringBefore('.')

    /**
     * Down as a turn on the spot found it, in spell `spell` of the phone's tracking, the directions having been asked
     * to agree within `limitDeg`: photos and frames of that spell take it from now on, those of others the tracking's own.
     */
    fun setLevel(found: Level, spell: Int, limitDeg: Double? = null) {
        level = found; levelSpell = spell; levelSpells.clear(); levelSpells.add(spell)
        levels.add(spell to RecordLevel(found.down.toList(), found.tiltDeg, found.offset.toList(), found.offsetDeg, found.spreadDeg, found.sectors, found.samples,
            null, found.expectedDeg, found.axisTiltDeg, found.gravity, found.forceMean, limitDeg))
    }

    /** The turn on the spot's down, if there was one and spell `spell` is the one it was found in; else null. */
    private fun levelFor(spell: Int): Level? = level?.takeIf { spell in levelSpells }

    /**
     * The tracking blinked (lost its place for under a second) and spell `spell` starts after `from`: its places may have
     * jumped (The Crack V4's moved 47 cm over a 0.07 s loss), but which way is up in its world doesn't, so a turn's down
     * found in `from` holds in it too. Recorded as a level of its own, from_s saying where it came from.
     */
    fun carryLevel(spell: Int, from: Int) {
        if (level == null || from !in levelSpells) return
        levelSpells.add(spell)
        levels.firstOrNull { it.first == levelSpell }?.let { (_, l) -> levels.add(spell to l); carried[spell] = from }
    }

    /** The photos kept since the latest turn on the spot with its down: those the mesh is levelled by (0 with no turn). */
    fun keptWithTurn(): Int = if (level == null) 0 else
        shots.count { it.kept && it.blob.ref == null && it.blob.downSrc == "turn" && spellNumber(it.blob.ar?.s) in levelSpells }

    /** The photos kept in spell `n` of the phone's tracking (1 the first), but for those of a card: what ties that spell's scenery to the mesh. */
    fun keptInSpell(n: Int): Int = shots.count { it.kept && it.blob.ref == null && it.blob.ar != null && spellNumber(it.blob.ar.s) == n }

    /** The frames of the scenery, from spell `from` of the tracking on, in a spell with fewer than TIE_SHOTS photos kept: likely not placed. */
    fun unplacedScenery(from: Int = 1): Int {
        if (scenery.isEmpty()) return 0
        val photos = shots.filter { it.kept && it.blob.ref == null && it.blob.ar != null }.groupingBy { spellNumber(it.blob.ar!!.s) }.eachCount()
        return scenery.count { val n = spellNumber(it.ar.s); n >= from && (photos[n] ?: 0) < TIE_SHOTS }
    }

    /**
     * A blink of a capture of the scenery alone's tracking, in spell `spell`, which it came back from at `t` after lostS:
     * its world is kept, and the frames after it say so (SceneryShot.blink), for its fit to leave out or keep.
     */
    fun blink(spell: Int, t: Double, lostS: Double, movedM: Double?, turnedDeg: Double?) { blinks.add(Blink(spell, t, lostS, movedM, turnedDeg)) }

    /** Whether a frame of the scenery alone is left out of its fit as taken too soon after its tracking blinked. */
    private fun settling(f: SceneryShot) = f.blink?.let { it.afterS < BLINK_SETTLE_S } == true

    /** The spell of tracking a capture of the scenery alone is fitted from: the one with the most frames not settling(); of equals, the first. */
    private fun splatSpell(): Int? = scenery.filter { !settling(it) }.groupingBy { spellNumber(it.ar.s) }.eachCount().entries
        .minWithOrNull(compareBy<Map.Entry<Int, Int>>({ -it.value }, { it.key }))?.key

    /** A capture of the scenery alone's frames in other spells of tracking than splatSpell(): only that one's are fitted, as nothing ties another's to it. */
    fun splatLeftOut(): Int = splatSpell()?.let { s -> scenery.count { spellNumber(it.ar.s) != s } } ?: 0

    /** And those in it taken too soon after it blinked (settling()), which its fit leaves out too. */
    fun splatSettling(): Int = splatSpell()?.let { s -> scenery.count { spellNumber(it.ar.s) == s && settling(it) } } ?: 0

    /** Whether photos now go by a ring round the rock, rather than the mesh's targets: with no mesh, or while a ring asked for is unfinished. */
    private fun ringOn(): Boolean { val o = orbit ?: return false; return coverage == null || o.active?.let { !o.ringDone(it) } == true }
    /** The number of the ring photos go by now; 0 if none. */
    val ringNow: Int get() = if (ringOn()) orbit?.active?.n ?: 0 else 0

    // ---- as it goes --------------------------------------------------------------------------------------------------
    fun frame(f: FrameIn): FrameOut {
        lastPose?.let { was ->      // how fast the phone is moving, smoothed over about a sixth of a second
            if (f.t > lastT) { val k = 1 - kotlin.math.exp(-(f.t - lastT) / SPEED_SMOOTH_S); speed += k * (f.pose.centre.distance(was.centre) / (f.t - lastT) - speed) }
        }
        lastPose = f.pose; lastT = f.t
        val cov = coverage; val orb = orbit; val fitNow = fit
        val none = Progress(0, 0, 0, 0, 0)
        if (!f.tracking) steadySince = null
        if (!f.tracking) return FrameOut(Hint(Hint.Kind.NONE, "Hold on: the phone is finding where it is. Move it slowly over the rock."), false, cov?.progress() ?: orb?.progress() ?: none, 0.0)
        if (cov != null && !ringOn()) {
            if (fitNow == null) return FrameOut(Hint(Hint.Kind.NONE, "Line the mesh up with the rock first"), false, cov.progress(), 0.0)
            val inMesh = f.pose.into(fitNow)
            cov.lens(f.pose.lens); cov.detailLens = f.stillLens
            val progress = cov.progress()
            val target = cov.pick(inMesh, current)
            current = target?.target?.id
            val close = target != null && cov.detail(target)
            val still = close && f.stillLens != null
            val eye = if (still) inMesh.copy(lens = f.stillLens!!) else inMesh      // as the photo taken now would see it
            // how far off what's being photographed is; from a view to stand at, that's the rock, taken as a few metres off
            val far = target?.let { if (it.target.isView) VIEW_FAR_M else inMesh.centre.distance(it.target.point) * cov.metresPerUnit }
            val smear = Quality.smear(f.gyroRadS, speed, f.exposureS, eye.lens.fx, far); val blur = smear.px
            val steadyS = steadyFor(smear, f.t)      // counted when all's done too: Take still takes one
            val steady = steadyNow(smear, steadyS)
            if (target == null) return FrameOut(Hint(Hint.Kind.DONE, if (progress.total == 0) "Nothing to do here: widen what counts" else "Done: every part that counts is covered. Finish, or widen to the rest."), false, progress, blur, steadyS = steadyS, steady = steady, smear = smear)
            val worth = cov.gain(eye, enough = 1) > 0
            val doomed = lightRefused(f.pose)
            val hint = shootHint(cov.hint(eye, target, f.uprightDeg), worth, steady, doomed)
            return FrameOut(hint, auto && steady && worth && !doomed && f.t - lastShotT >= MIN_GAP_S, progress, blur, still, if (close) cov.status(target!!) else "", steadyS, steady, !worth, smear)
        }
        if (orb != null) {
            // how far off what's photographed is: the rock's middle; of a capture of holds, the nearest hold
            val far = (if (orb.spotsOnly || orb.sweep) orb.spots.minOfOrNull { f.pose.centre.distance(it.p) } else null)
                ?: (if (orb.lap != null) LAP_FAR_M else null) ?: f.pose.centre.distance(orb.centre)
            val smear = Quality.smear(f.gyroRadS, speed, f.exposureS, f.pose.lens.fx, far); val blur = smear.px
            val steadyS = steadyFor(smear, f.t)
            val steady = steadyNow(smear, steadyS)
            val useful = orb.useful(f.pose)
            val doomed = lightRefused(f.pose)
            val g = gym
            val raw = orb.hint(f.pose, f.uprightDeg, { s -> if (s.gym && g != null) g.called(g.holds.firstOrNull { it.id == s.id }) else if (orb.sweep) Sweep.called(sweep) else "the spot you marked" },
                { s -> s.gym && g?.high(s.p) == true })
            current = raw.targetId?.takeIf { orb.spot(it) != null }
            val hint = shootHint(raw, useful, steady, doomed)
            return FrameOut(hint, auto && steady && useful && !doomed && f.t - lastShotT >= MIN_GAP_S, orb.progress(), blur, steadyS = steadyS, steady = steady,
                status = current?.let { orb.spot(it) }?.let(::sidesSaid) ?: "",
                redundant = !useful && hint.kind != Hint.Kind.DONE, smear = smear)
        }
        return FrameOut(Hint(Hint.Kind.NONE, "Tap the middle of the rock to start"), false, none, 0.0)
    }

    /**
     * A hint to take a photo, said as what will happen: with Auto on, that it takes itself once the phone holds still;
     * with it off, to press Take. A photo from here that would add nothing (`worth` false) isn't asked for: a step along is.
     * Nor, by itself, is another from where the last was too bright or too dark (`doomed`): a change of view is.
     */
    private fun shootHint(h: Hint, worth: Boolean, steady: Boolean, doomed: Boolean = false): Hint {
        if (h.kind != Hint.Kind.SHOOT) return h
        // what the hint said besides "hold still": a ring's number before it, why this photo after it
        val at = h.text.indexOf("old still").takeIf { it >= 1 } ?: return h
        val lead = h.text.substring(0, at - 1); val why = h.text.substring(at + "old still".length).removePrefix(":").trim()
        val say = when {
            !worth -> return h.copy(kind = Hint.Kind.ANGLE, text = lead + (if (lead.isEmpty()) "G" else "g") + "ot this view: point at another part, or step along")
            doomed -> "$refusedWhy from here: turn or move a little" + (if (refusedWhy == "too bright") " (less sky or sunlit ground in the middle of the picture)" else "") + ", or press Take to try again"
            !auto -> if (!steady) "hold still and press Take" else "press Take"
            !steady -> "hold still"
            else -> "taking it…"
        }
        return h.copy(text = lead + (if (lead.isEmpty()) say.replaceFirstChar { it.uppercase() } else say) + if (why.isEmpty()) "" else " ($why)")
    }

    /** Whether a photo taken now, smeared as `smear` has it, would be still enough for `steadiness`. */
    private fun stillEnough(smear: Quality.Smear): Boolean =
        steadiness.gatePx.let { it == null || smear.px <= it } && steadiness.turnRadS.let { it == null || smear.gyroRadS <= it }

    /** How long the phone has been still enough for a photo, up to this frame at `t`: 0 if it isn't now. */
    private fun steadyFor(smear: Quality.Smear, t: Double): Double {
        if (!stillEnough(smear)) { steadySince = null; return 0.0 }
        return t - (steadySince ?: t.also { steadySince = it })
    }

    /** Whether the phone is still enough for a photo now, and has been for as long as `steadiness` asks. */
    private fun steadyNow(smear: Quality.Smear, steadyS: Double): Boolean = stillEnough(smear) && steadyS >= steadiness.dwellS

    /**
     * Whether a photo from `pose` would be the one just not kept for its light over again: the phone hasn't moved
     * REFUSED_M or turned REFUSED_DEG since. Forgotten once it has.
     */
    private fun lightRefused(pose: CameraPose): Boolean {
        val was = refused ?: return false
        if (was.centre.distance(pose.centre) < REFUSED_M && angleDeg(was.forward, pose.forward) < REFUSED_DEG) return true
        refused = null
        return false
    }

    /** How fast the phone is moving, metres a second, as of the last frame: for ShotIn.speedMS. */
    val speedNow: Double get() = speed

    /**
     * Counts a frame of the scenery (kind "walk" or "pano"), as stored: its pose is the stored picture's (turned by
     * `turnedDeg`). Returns its record, whose name is the file to write it to in the capture's scenery/.
     */
    fun sceneryShot(kind: String, pose: CameraPose, t: Double, arSession: String, turnedDeg: Int, stats: ImageStats?, blurPx: Double?, hand: Boolean = false): SceneryShot {
        val n = scenery.count { it.kind == kind } + 1
        val name = if (kind == "pano") "pano_${id}_${n.toString().padStart(2, '0')}.jpg" else "scn_${id}_${n.toString().padStart(3, '0')}.jpg"
        val found = levelFor(spellNumber(arSession))
        val down = Axes.downInImage(pose, found?.down ?: Vec3(0.0, -1.0, 0.0))
        val before = blinks.filter { it.spell == spellNumber(arSession) && it.t <= t }
        val blink = before.lastOrNull()?.let { SceneryBlink(before.size, kotlin.math.round((t - it.t) * 1000) / 1000) }
        val shot = SceneryShot(name, kind, t, BlobAr(arSession, pose.centre.toList(), pose.rot.toList()), pose.lens.let { BlobLens(it.fx, it.fy, it.cx, it.cy, it.w, it.h) },
            turnedDeg, stats?.sharp, blurPx, down.toList(), if (found != null) "turn" else "ar", found?.expectedDeg, blink, hand)
        scenery.add(shot)
        return shot
    }

    fun nextName(): String = "cap_${id}_${(shots.size + 1).toString().padStart(3, '0')}.jpg"

    /** Counts a photo just taken, named by nextName(). A photo not kept is to be deleted. */
    fun shot(s: ShotIn): ShotOut {
        val name = nextName()
        lastShotT = s.t
        val cov = coverage; val orb = orbit; val fitNow = fit
        val inMesh = if (cov != null && fitNow != null) s.pose.into(fitNow) else null
        val ring = ringOn()
        val far = when {
            orb?.lap != null -> s.depthM ?: LAP_FAR_M
            ring && orb != null -> s.pose.centre.distance(orb.centre)
            inMesh != null && cov != null -> current?.let { cov.state(it) }?.let { if (it.target.isView) VIEW_FAR_M else inMesh.centre.distance(it.target.point) * cov.metresPerUnit }
            orb != null -> s.pose.centre.distance(orb.centre)
            else -> null
        }
        val smear = Quality.smear(s.gyroRadS, s.speedMS ?: speed, s.exposureS ?: 0.01, s.pose.lens.fx, far); val blur = smear.px
        val usual = if (sharps.size >= USUAL_FROM) sharps.sorted()[(sharps.size * 3) / 4] else null
        val verdict = Quality.judge(s.stats, blur, s.tracking, usual, steadiness.rejectPx, smear.gyroRadS, steadiness.rejectTurnRadS)
        // too bright or too dark: Auto takes no other from this view (a card's photo is asked for by hand anyway)
        if (verdict.light != null && !s.card) { refused = s.pose; refusedWhy = verdict.light } else if (verdict.ok) refused = null
        if (verdict.ok) s.stats?.takeIf { it.detail >= Quality.DETAIL_LEAST }?.let { sharps.add(it.sharp) }
        s.sensors.mag?.norm?.let { fields.add(it) }
        val usualField = if (fields.size >= 8) fields.sorted()[fields.size / 2] else null
        val grades = Sensors.grade(s.sensors, usualField, s.t)
        // the hold a card photo is of: the one being asked for, if it's wanted in detail
        val cardOf = if (s.card) current?.let { cov?.state(it) }?.takeIf { cov?.detail(it) == true } else null
        if (verdict.ok) cardOf?.card = true
        // a close photo of a hold that came out soft, with the phone still: nearer than this phone focuses
        if (!verdict.ok && cov != null && inMesh != null && blur <= Quality.BLUR_PX && verdict.reasons.any { "soft" in it })
            current?.let { cov.state(it) }?.takeIf { cov.detail(it) }?.let { t ->
                val close = cov.closeM(t)
                if (close != null && inMesh.centre.distance(t.target.point) * cov.metresPerUnit < close * 1.15) cov.backOff()
            }
        // whether meshing is likely to match it with the photos near it: a warning, never a reason not to keep it
        val lap = orb?.lap?.takeIf { cov == null }
        val joinFrom = if (verdict.ok && !s.card) lap?.joinFrom(s.pose) else null
        val matching = s.features?.let { f -> Matching(f.size, (if (joinFrom != null) lastStop(s.pose, joinFrom) else neighbours(s.pose)).map { (n, p, g) -> n to Features.links(f, s.pose, g, p) }) }
        val warn = ArrayList<String>()
        if (matching != null && matching.features < FEW_CORNERS) warn.add("little texture here for meshing to match (${matching.features} corners)")
        else if (matching?.best != null && matching.best!! < FEW_LINKS) warn.add("few matches with the photos near it (best ${matching.best}): meshing may not join it up")
        if (s.arPoints != null && s.arPoints < FEW_AR_POINTS) warn.add("the phone's tracking sees few points here (${s.arPoints})")
        if (verdict.ok && !s.card && s.features != null) { matched.addLast(Triple(name, s.pose, s.features)); if (matched.size > MATCHED_MOST) matched.removeFirst() }
        val helped = if (!verdict.ok || s.card) emptyList() else
            (if (inMesh != null && cov != null) cov.addShot(inMesh) else emptyList()) + (if (orb != null && (ring || cov == null)) orb.add(s.pose, s.depthM) else emptyList())
        if (joinFrom != null && matching != null && matching.links.isNotEmpty()) lap?.joined((matching.best ?: 0) >= FEW_LINKS)
        // down three ways: the tracking's own; the tracking's with what a turn on the spot found (the one used, if there was
        // a turn in this photo's spell of tracking: another spell's world has a down of its own); and this photo's
        // accelerometer alone, less what the last turn found the phone adds (that's the phone's, whatever the world),
        // kept to check the others by
        val found = levelFor(spellNumber(s.arSession))
        val offset = level?.offset
        val force = s.sensors.accel?.takeIf { grades.gravityOk }?.let { Axes.forceInImage(it, s.sensorOrientation) }
        val downAcc = force?.let { -Axes.turn(if (offset != null) it - offset else it, s.turnedDeg).unit() }     // the offset is in the sensor's axes
        val downTrack = if (s.tracking) Axes.downInImage(s.pose) else null
        val downAr = if (s.tracking && found != null) Axes.downInImage(s.pose, found.down) else downTrack
        val down = downAr ?: downAcc
        // the two should agree: where they don't, with the phone still, the tracking's world has shifted or the phone was knocked
        val apart = if (downAr != null && downAcc != null) angleDeg(downAr, downAcc) else null
        val notes = if (apart != null && apart > (if (found != null) DOWN_DOUBT_DEG else 2 * DOWN_DOUBT_DEG))
            grades.notes + "down: the phone's tracking and its accelerometer are ${kotlin.math.round(apart * 10) / 10}° apart" else grades.notes
        // sunlit and shaded rock in one picture: fine for placing it, poor for a texture
        val light = s.stats?.takeIf { it.clipHigh > HARSH_CLIP && it.clipLow > HARSH_CLIP }?.let { "harsh light: sunlit and shaded rock in one picture. Cloud or full shade textures better" }
        val blob = ShotBlob(
            app = app, device = device, cap = id, i = shots.size + 1, t = s.unix,
            down = down?.toList(), downSrc = if (downAr != null) (if (found != null) "turn" else "ar") else if (downAcc != null) "accel" else null,
            downAcc = downAcc?.toList(), downTrack = downTrack?.takeIf { found != null }?.toList(), downExp = found?.expectedDeg?.takeIf { downAr != null }, turn = s.turnedDeg,
            heading = s.sensors.headingDeg?.takeIf { grades.headingOk }, headingAcc = s.sensors.headingAccDeg,
            gps = s.sensors.gps?.let { BlobGps(it.lat, it.lng, it.alt, it.accM, s.t - it.t) },
            ar = BlobAr(s.arSession, s.pose.centre.toList(), s.pose.rot.toList(), if (s.tracking) "normal" else "limited", s.span, if (s.paused) 1 else null),
            k = s.pose.lens.let { BlobLens(it.fx, it.fy, it.cx, it.cy, it.w, it.h) },
            exp = BlobExposure(s.exposureS, s.iso, s.focusM),
            q = BlobQuality(s.stats?.sharp, blur, s.stats?.clipHigh, s.stats?.clipLow, verdict.ok, s.stats?.clipHighMid),
            ref = if (s.card) CARD else null, refHold = if (s.card) cardOf?.target?.holds?.firstOrNull() ?: cardOf?.target?.id else null,
            feat = if (matching == null && s.arPoints == null) null else BlobFeat(matching?.features ?: 0, matching?.links?.size ?: 0, matching?.best,
                matching?.links?.maxByOrNull { it.second }?.first, s.arPoints, s.arCells),
            still = if (s.still) 1 else null, kSrc = if (s.lensDerived) "derived" else null, lic = licence, by = credit,
        )
        val record = ShotRecord(name, blob, verdict.ok, verdict.reasons, notes + listOfNotNull(light) + warn, helped)
        shots.add(record)
        if (verdict.ok) kept++
        return ShotOut(record, verdict.ok, verdict.reasons, helped, blob.userComment(), smear, speed)
    }

    /**
     * The kept photos to match one taken from `pose` against: looking within NEAR_DEG of the same way, nearest first
     * (a degree counted as a centimetre), the last one kept always among them if it looked that way too.
     */
    /** A lap's last stop's kept photos (those taken within Lap.STOP_M of `at`) to match one from `pose` against: JOIN_WITH, looking most its way. */
    private fun lastStop(pose: CameraPose, at: Vec3): List<Triple<String, CameraPose, Features>> =
        matched.filter { kotlin.math.hypot(it.second.centre.x - at.x, it.second.centre.z - at.z) <= Lap.STOP_M }
            .sortedBy { angleDeg(it.second.forward, pose.forward) }.take(JOIN_WITH)

    private fun neighbours(pose: CameraPose): List<Triple<String, CameraPose, Features>> {
        val near = matched.filter { angleDeg(it.second.forward, pose.forward) < NEAR_DEG }
        val ranked = near.sortedBy { it.second.centre.distance(pose.centre) * 100 + angleDeg(it.second.forward, pose.forward) }.take(NEIGHBOURS)
        val last = matched.lastOrNull()?.takeIf { it in near && it !in ranked }
        return if (last != null) ranked + last else ranked
    }

    /**
     * A side of the hold being asked for can't be had (`side`: Coverage.SIDE_*, as the hint asked: Hint.side): it's no
     * longer wanted. Returns what was dropped, in words, or null if nothing was being asked for from a side.
     */
    fun dropSide(side: Int?): String? {
        val id = current ?: return null
        if (side == null || orbit?.dropSide(id, side) != true) return null
        return Coverage.SIDE_WORDS[side]
    }

    /** How a hold wanted from its sides stands, in a line: the sides it has, and those still wanted. Empty for any other spot. */
    fun sidesSaid(s: Orbit.Spot): String {
        if (s.sides.isEmpty()) return ""
        val got = s.sides.filter { it in s.had }.sorted().map { Coverage.SIDE_WORDS[it] }
        val left = s.sides.filter { it !in s.had }.sorted().map { k ->
            val n = if (orbit?.spotsOnly == true) s.counted(k).size else 0
            Coverage.SIDE_WORDS[k] + (if (n > 0) " ($n of ${s.needs(k)}${if (n >= s.needs(k)) ", further round" else ""})" else "")
        }
        return (if (got.isEmpty()) "No side of it yet" else "Have it from ${got.joinToString(", ")}") +
            (if (left.isEmpty()) ": all that's asked for" else ". Still wanted: ${left.joinToString(", ")}") + " · ${s.views.size} photo${if (s.views.size == 1) "" else "s"} of it"
    }

    /** Leaves the target being asked for (out of reach, or not wanted), and goes on to the next. */
    fun skipCurrent(why: String) { current?.let { if (orbit?.skipSpot(it) != true) coverage?.skip(it, why) }; current = null }

    var anon = false                    // holds of sets kept private count too: from the start if the app's setting says, or once asked at the end
    fun setScope(scope: Scope) { coverage?.scope = scope.copy(set = set, anon = anon); current = null }

    /** The holds, edges and marked spots to draw, in the world. */
    fun markers(): List<Marker> {
        val out = ArrayList<Marker>()
        val cov = coverage; val f = fit
        if (cov != null && f != null) for (s in cov.states) {
            if (s.target.kind == "patch" && s.target.id != current) continue
            if (!cov.inScope(s) && s.target.kind != "hold") continue
            val radius = if (s.target.isView) VIEW_RING_M else max(0.04, s.target.r * f.scale)
            val mine = if (cov.detail(s)) (s.target.detailM ?: radius) else radius      // a hold wanted in detail: the part of the rock that's wanted
            out.add(Marker(s.target.id, f.apply(s.target.point), mine, cov.level(s), s.target.kind, s.target.id == current, s.target.role.takeIf { s.target.isHold }))
        }
        val g = gym
        // a gym hold's ring: the climb's colour; its own, where every colour counts; and where only holds new to the
        // gym's library are wanted, the one colour that says so
        fun ring(h: Gym.Hold?): Int? = if (g == null) null else if (g.all) h?.rgb ?: g.colour?.rgb else g.colour?.rgb
        val news = g != null && g.newOnly && g.library != null
        orbit?.spots?.forEach { s ->
            out.add(Marker(s.id, s.p, if (s.gym || sweep != null) s.rM else 0.08, if (s.skipped) Coverage.LEVEL_SKIPPED else if (s.done()) Coverage.LEVEL_DONE else if (s.dirs.isNotEmpty()) Coverage.LEVEL_PART else Coverage.LEVEL_TODO,
                "hold", s.id == current, rgb = if (!s.gym) null else if (news) Gym.NEW_RGB else ring(g?.holds?.firstOrNull { it.id == s.id })))
        }
        // a gym climb's holds found but not checked yet: grey, as what doesn't count yet
        g?.unchecked?.forEach { h -> out.add(Marker(h.id, h.p, h.rM, Coverage.LEVEL_OUT, "hold", false, rgb = ring(h))) }
        // and those the library knows, left alone: faint too, in their own colour
        if (news) g!!.holds.filter { it.ok && it.known != null }.forEach { h -> out.add(Marker(h.id, h.p, h.rM, Coverage.LEVEL_OUT, "hold", false, rgb = ring(h))) }
        return out
    }

    /** The whole capture, to send with its photos. */
    fun record(ended: Double): CaptureRecord {
        val cov = coverage
        val p = cov?.progress() ?: orbit?.progress()
        return CaptureRecord(
            id = id, app = app, device = device, mesh = plan?.mesh?.takeIf { it.isNotEmpty() }, climbs = cov?.scope?.climbs?.sorted() ?: emptyList(),
            plan = plan?.let { RecordPlan(it.key, it.made, it.guide.sha1) },
            started = started, ended = ended, mode = mode,
            // a capture carried on keeps its first visit's fit, in that visit's world: its photos' own downs are this one's
            fit = earlier?.fit ?: fit?.let { RecordFit(it.scale, it.rot.toList(), it.shift.toList(), it.tiltDeg, taps.size, refined?.matched, refined?.rmsM) },
            place = listOfNotNull(place?.let { RecordPlace(it.lat, it.lng, it.alt, it.accM, it.n, it.seconds) }, earlier?.place).minByOrNull { it.accM },
            calibration = calibration ?: earlier?.calibration,
            levels = earlierLevels + levels.map { (n, l) -> l.copy(s = spellName(n), fromS = carried[n]?.let(::spellName)) },
            downAgreeDeg = shots.filter { it.kept }.mapNotNull { r -> r.blob.down?.let { d -> r.blob.downAcc?.let { a -> angleDeg(Vec3.of(d), Vec3.of(a)) } } }
                .sorted().let { if (it.isEmpty()) null else it[it.size / 2] },
            skipped = cov?.states?.filter { it.skipped != null }?.associate { it.target.id to it.skipped!! } ?: emptyMap(),
            progress = p?.let { RecordProgress(it.total, it.done, it.skipped, it.holds, it.holdsDone) },
            detail = set?.let { id -> cov?.let { c -> plan?.sets?.firstOrNull { it.id == id }.let { s -> RecordDetail(id, c.reached(), s?.of.orEmpty(), s?.left.orEmpty()) } } }, licence = licence, credit = credit,
            shots = shots.toList(), scenery = scenery.toList(),
            marked = marked.map { h -> RecordMarked(h.id, spellName(h.spell), h.world.toList(), h.mesh?.toList()) } +
                (gym?.let { g -> g.sent.map { RecordMarked(it.id, spellName(g.spell), it.p.toList()) } } ?: emptyList()),
            // each hold with what the capture got of it: the sides wanted and had, which way it was taken to face and by what
            gym = if (sweep != null) RecordGym(Gym.ANY, "", 0.0, "none", emptyList(), emptyList(), 0, 0, sweep = sweep,
                cells = orbit?.spots?.let { cs -> RecordCells(cs.size, cs.count { it.done() }, Sweep.CELL_M, cs.firstOrNull()?.front?.toList()) })
            else gym?.record()?.let { g -> g.copy(holds = g.holds.map { h -> orbit?.spot(h.id)?.let { sp ->
                h.copy(sides = sp.had.sorted().map { Coverage.SIDE_NAMES[it] }, sidesOf = sp.sides.sorted().map { Coverage.SIDE_NAMES[it] },
                    sidesOut = sp.dropped.sorted().map { Coverage.SIDE_NAMES[it] }.takeIf { it.isNotEmpty() }, views = sp.views.size.takeIf { orbit?.spotsOnly == true } ?: sp.dirs.size,
                    front = sp.front?.toList(), frontFrom = sp.frontFrom, gsdMm = sp.bestGsdM?.let { it * 1000 }) } ?: h }) },
            checked = (earlier?.checked.orEmpty() + (gym?.holds?.filter { it.ok && !it.picked }?.map { it.id } ?: emptyList())).distinct(),
            splat = splatMiddle?.let { RecordSplat(it.centre.toList(), it.rockM, it.ringM, spellName(it.spell)) },
            blinks = blinks.map { RecordBlink(it.t, spellName(it.spell), it.lostS, it.movedM, it.turnedDeg) },
        )
    }

    /** Spell `n`'s name, as its photos' ar.s have it; null before anything was taken to name it by. */
    private fun spellName(n: Int): String? = arBase()?.let { if (n > 1) "$it.$n" else it }

    /** The phone tracking's own name for the capture's session, without its spell: as its photos have it. */
    private fun arBase(): String? = (shots.firstOrNull { it.blob.ar != null }?.blob?.ar?.s ?: scenery.firstOrNull()?.ar?.s)?.substringBefore('.')

    companion object {
        const val DEFAULT_FX = 1500.0   // a phone's tracking frames' focal length, pixels, until one says
        const val SIDE_LOW_M = 0.1      // a hold's side is one a phone can get to if it's seen from at least this far above the floor
        const val MARK_NEAR_M = 0.3     // a hold marked on the phone faces the way the mesh does within this of it
        const val MARK_REACH_M = 0.15   // as a target: this far round it (the server's captureplan.HOLD_RADIUS_M)
        const val MARK_DETAIL_M = 0.075 // and the hold itself, wanted in detail (beta.HOLD_R_M)
        const val CARD = "id1-card"     // a photo's ref: a bank card (ID-1, 85.60 by 53.98 mm) flat on the rock in it
        // warnings that a photo may not join up with the others when meshed: low, as they're only said, and to be tuned
        // against which photos meshing did place (the capture's log and record have every photo's numbers)
        const val FEW_CORNERS = 40      // of up to Features' 768
        const val FEW_LINKS = 8         // matches agreeing with the tracking, with the best of the photos near it
        const val FEW_AR_POINTS = 10
        const val NEAR_DEG = 75.0
        const val NEIGHBOURS = 5
        const val JOIN_WITH = 3         // a lap's stop's first photos are matched against this many of the last stop's
        const val LAP_FAR_M = 2.0       // how far off the rock is taken to be in a lap, for judging blur, where nothing says
        const val MATCHED_MOST = 300
        const val HARSH_CLIP = 0.01     // this share of a picture blown out and as much black: lit and shaded rock together
        const val REFUSED_M = 0.10      // Auto takes no photo again from where one wasn't kept for its light, until the phone has
        const val REFUSED_DEG = 8.0     // moved or turned this far
        const val MIN_GAP_S = 0.6       // and no sooner than this after the last
        const val SPEED_SMOOTH_S = 0.15
        const val USUAL_FROM = 5        // photos kept before their sharpness says what's usual
        const val VIEW_FAR_M = 3.0      // how far off the rock is taken to be from where an earlier photo was taken, for judging blur
        const val VIEW_RING_M = 0.25    // the ring drawn where an earlier photo was taken
        const val TIE_SHOTS = 8         // photos kept in a spell of tracking for its scenery to be placed: the server ties a spell by 4 of
                                        // them its mesh places (backend/frames.py LEAST), and not every photo is placed
        const val DOWN_DOUBT_DEG = 1.5  // a photo's down by the turn on the spot and by its own accelerometer further apart than this is said
        const val BLINK_SETTLE_S = 2.0  // the scenery alone's frames taken sooner than this after its tracking blinked are left out of its fit
                                        // (backend/splat.py's BLINK_SETTLE_S, which decides it there; this only says how many)
    }
}
