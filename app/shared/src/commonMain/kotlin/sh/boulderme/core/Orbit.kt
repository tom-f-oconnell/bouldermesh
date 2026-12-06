package sh.boulderme.core

import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.tan

/**
 * Capturing a rock there's no mesh of yet: photos from all round as much of it as can be walked, in sectors about its
 * middle, any of which can be marked as out of reach; and spots tapped on it (holds) that need close views.
 * More rings can be asked for, each all round again from another height (crouched, or the phone up on a pole): a ring's
 * height is where its first photo was taken from, and only photos within RING_BAND_M of it count for it, once there's
 * more than one. `others`: heights photos have already been taken from round it (a capture guided by a mesh, whose
 * rings come after), which a new ring has to keep away from as from an earlier ring. All in the world the phone tracks.
 *
 * With a `lap`, photos go by its stops instead of sectors and rings, and only a marked spot within LAP_SPOT_M is asked
 * for by the hint (its ring on the screen says where any other is).
 *
 * With `spotsOnly`, there's no walking round anything: each spot is a hold, wanted from its sides, and a photo is also
 * worth taking whenever it sees one from somewhere new (PASS_*), which is what joins the close ones up when they're
 * meshed.
 */
class Orbit(private val start: Vec3, val sectors: Int = 12, private val others: List<Double> = emptyList(),
            val spotsOnly: Boolean = false,         // only its spots are asked for: no sides to walk round (a capture of holds for a gym's library)
            val sweep: Boolean = false,             // its spots are a framed wall's cells (Sweep), each wanted from a few directions: nothing else
            val lap: Lap? = null) {                 // a rock with no mesh, outdoors: a lap of stops round it (Lap), not rings, and no middle tapped
    /** The rock's middle: as tapped, or with a lap, where its photos look. */
    val centre: Vec3 get() = lap?.centre() ?: start
    class Sector { var shots = 0; var blocked = false }
    /** One time round. `y`: the height it's at, once its first photo is in. */
    class Ring(val n: Int, sectors: Int) {
        var y: Double? = null
        val shots = IntArray(sectors)
    }
    /**
     * A spot to photograph close up from several directions: a marked hold, or a gym climb's hold found by its colour
     * (`gym`: then where it is is refined as more photos find it, and a hold out of reach asks for less, `needGsdM`).
     */
    class Spot(val id: String, var p: Vec3, val gym: Boolean = false) {
        val dirs = ArrayList<Vec3>()
        var bestGsdM: Double? = null
        var skipped = false
        var needGsdM = SPOT_GSD_M
        var rM = 0.08
        /** How many directions it's wanted from, with no sides wanted. */
        var wantDirs = SPOT_VIEWS
        /**
         * The sides it's wanted from close up, for a model of it all round (Coverage.SIDE_*: straight on, and its left,
         * right, above and below, SIDES_DEG round, where a phone can get to); empty: any SPOT_VIEWS directions will do.
         */
        var sides: Set<Int> = emptySet()
        /** Which way it faces: the wall's normal at it, if known; else the way its first close photo saw it from. */
        var front: Vec3? = null
        /** What said so: "wall" or "view". */
        var frontFrom: String? = null
        /** The sides it has a close view from. */
        val had = HashSet<Int>()
        /** The sides of it left out on the phone, as they can't be had: not wanted again, whatever else changes. */
        val dropped = HashSet<Int>()
        /** Where photos that had it in view were taken from, relative to it: one more from somewhere new is worth taking (spotsOnly). */
        val views = ArrayList<Vec3>()
        /** Where its close photos were taken from, as unit vectors from it: what its sides are counted by, in a capture of holds alone. */
        val close = ArrayList<Vec3>()

        /**
         * Which of its close views join up with one from straight on, each no more than LINK_DEG from the next: a photo
         * further round than that from every other shares too little with them for the mesher to use it.
         */
        fun linked(): Set<Int> {
            val n = front ?: return emptySet()
            val got = close.indices.filter { angleDeg(close[it], n) < SIDES_DEG / 2 }.toHashSet()
            if (got.isEmpty() && Coverage.SIDE_FRONT in dropped && close.isNotEmpty()) got.add(0)     // it can't be had from straight on: from wherever it first was
            val todo = ArrayDeque(got.toList())
            while (todo.isNotEmpty()) {
                val v = close[todo.removeFirst()]
                for (k in close.indices) if (k !in got && angleDeg(close[k], v) <= LINK_DEG) { got.add(k); todo.add(k) }
            }
            return got
        }

        /**
         * Whether a close view from `towards` is one worth taking yet: until it has one from straight on (where that's
         * wanted), only such a one is, as every other side's photos count only once they join up with it.
         */
        fun closeWorth(towards: Vec3): Boolean =
            Coverage.SIDE_FRONT !in sides || front == null || linked().isNotEmpty() || sideOf(towards) == Coverage.SIDE_FRONT

        /** Its close views that count for a side: those of it that join up. */
        fun counted(side: Int): List<Vec3> = linked().map { close[it] }.filter { sideOf(it) == side }

        /** How many photos a side takes. */
        fun needs(side: Int) = if (side == Coverage.SIDE_FRONT) 1 else SIDE_PHOTOS

        /** Whether a side has enough close photos that join up, one of them far enough round. */
        fun enough(side: Int): Boolean = counted(side).let { v ->
            v.size >= needs(side) && (side == Coverage.SIDE_FRONT || v.any { angleDeg(it, front!!) >= SIDES_DEG - SIDE_SLACK })
        }

        /**
         * The view to take next for a side: between its close views that join up and one that doesn't; else on round from
         * the furthest, a step that still overlaps with it.
         */
        fun nextView(side: Int): Vec3 {
            val n = front ?: return Vec3.UP
            if (side == Coverage.SIDE_FRONT || linked().isEmpty()) return n
            val have = linked()
            val lone = close.indices.filter { it !in have && sideOf(close[it]) == side }
            lone.flatMap { k -> have.map { it to k } }.minByOrNull { (i, k) -> angleDeg(close[i], close[k]) }?.let { (i, k) ->
                val gap = angleDeg(close[i], close[k])
                return toward(close[i], close[k], minOf(STEP_VIEW_DEG, gap / 2))
            }
            val (a, b) = axes(n)
            val dir = when (side) { Coverage.SIDE_RIGHT -> a; Coverage.SIDE_LEFT -> -a; Coverage.SIDE_ABOVE -> b; else -> -b }
            val out = counted(side).maxOfOrNull { angleDeg(it, n) } ?: (SIDES_DEG / 2 + 2 - STEP_VIEW_DEG)
            val round = out + STEP_VIEW_DEG
            return if (round <= SIDE_MOST) toward(n, dir, round)
            else (SIDE_MOST downTo SIDES_DEG.toInt() / 2 + 5 step 5).map { toward(n, dir, it.toDouble()) }.maxByOrNull { v -> close.minOf { angleDeg(it, v) } }!!
        }

        private fun toward(from: Vec3, to: Vec3, deg: Double): Vec3 {
            val u = from.unit(); val w = (to - u * (u dot to)).let { if (it.norm > 1e-9) it.unit() else return u }
            val r = deg * kotlin.math.PI / 180
            return u * kotlin.math.cos(r) + w * kotlin.math.sin(r)
        }

        fun done() = skipped || if (sides.isEmpty()) dirs.size >= wantDirs && (bestGsdM ?: 1.0) <= needGsdM * NEAR_ENOUGH else had.containsAll(sides)

        /** Which side of it a view from `towards` (a unit vector, from it to the phone) is of; null while which way it faces isn't known. */
        fun sideOf(towards: Vec3): Int? {
            val n = front ?: return null
            if (angleDeg(towards, n) < SIDES_DEG / 2) return Coverage.SIDE_FRONT
            val (a, b) = axes(n)
            val x = towards dot a; val y = towards dot b
            return if (abs(x) >= abs(y)) (if (x > 0) Coverage.SIDE_RIGHT else Coverage.SIDE_LEFT) else (if (y > 0) Coverage.SIDE_ABOVE else Coverage.SIDE_BELOW)
        }

        /** Where a phone would be for a close view of it from one of its sides, `far` metres off. */
        fun sideSpot(side: Int, far: Double): Vec3 {
            val n = front ?: return p
            val (a, b) = axes(n)
            val round = SIDES_DEG * kotlin.math.PI / 180
            val dir = when (side) { Coverage.SIDE_RIGHT -> a; Coverage.SIDE_LEFT -> -a; Coverage.SIDE_ABOVE -> b; Coverage.SIDE_BELOW -> -b; else -> Vec3.ZERO }
            return p + (if (side == Coverage.SIDE_FRONT) n else n * kotlin.math.cos(round) + dir * kotlin.math.sin(round)) * far
        }

        /** Across its face (to the right of someone looking at it) and up along it; on a roof, where gravity says neither, any. */
        private fun axes(n: Vec3): Pair<Vec3, Vec3> {
            var a = Vec3.UP cross n
            if (a.norm < 0.3) a = Vec3(1.0, 0.0, 0.0) cross n
            a = a.unit()
            return a to (n cross a)
        }
    }

    val ring = Array(sectors) { Sector() }      // the first ring's photos, and which sides are out of reach, for every ring
    val rings = ArrayList<Ring>()
    val spots = ArrayList<Spot>()
    private var last: CameraPose? = null
    /** A sweep's part being asked for: kept while it's in the picture and not done, so the hint doesn't hop between parts. */
    private var focus: String? = null

    fun sectorOf(p: Vec3): Int {
        val a = (atan2(p.x - centre.x, p.z - centre.z) + 2 * kotlin.math.PI) % (2 * kotlin.math.PI)
        return floor(a / (2 * kotlin.math.PI / sectors)).toInt().coerceIn(0, sectors - 1)
    }

    init { if (others.isEmpty() && lap == null) rings.add(Ring(1, sectors)) }
    val active: Ring? get() = rings.lastOrNull()
    private fun shotsAt(r: Ring, k: Int) = if (r.n == 1) ring[k].shots else r.shots[k]
    private val heights: Boolean get() = rings.size + others.size > 1        // only then does a photo's height say which ring it's of

    fun ringDone(r: Ring): Boolean = (0 until sectors).all { ring[it].blocked || shotsAt(r, it) >= SECTOR_SHOTS }

    /** How far the phone is above (+) or below the height of ring `r` (0 with no height yet), and whether a photo from there counts for it. */
    private fun off(pose: CameraPose, r: Ring): Double = r.y?.let { pose.centre.y - it } ?: 0.0
    private fun startsAway(pose: CameraPose, r: Ring): Boolean =
        (others + rings.filter { it !== r }.mapNotNull { it.y }).all { abs(pose.centre.y - it) >= RING_APART_M }
    fun inRing(pose: CameraPose, r: Ring): Boolean = !heights || if (r.y == null) startsAway(pose, r) else abs(off(pose, r)) <= RING_BAND_M

    /** A gym's hold no longer asked for (one the library knows, with only new ones wanted) keeps what its photos gave it, for when it's asked for again. */
    private val parked = HashMap<String, Spot>()
    fun addSpot(p: Vec3, id: String? = null, gym: Boolean = false): Spot =
        (id?.let { parked.remove(it) }?.also { it.p = p } ?: Spot(id ?: "s${spots.size}", p, gym)).also { spots.add(it) }
    fun spot(id: String): Spot? = spots.firstOrNull { it.id == id }
    fun removeSpot(id: String) { spots.firstOrNull { it.id == id && it.gym }?.let { parked[id] = it }; spots.removeAll { it.id == id } }
    fun skipSpot(id: String): Boolean = spot(id)?.let { it.skipped = true; true } ?: false
    /** A side of a spot can't be had (something's in the way, or it's against the next wall): no longer wanted. Whether it was. */
    fun dropSide(id: String, side: Int): Boolean = spot(id)?.takeIf { side in it.sides && it.sides.size > 1 }?.let { it.dropped.add(side); it.sides = it.sides - side; true } ?: false

    /**
     * Marks the sides of the rock more than `keepDeg` round from the side `from` is on as out of reach: a wall, seen
     * from in front of it, has no back to walk round to.
     */
    fun blockBehind(from: Vec3, keepDeg: Double = WALL_KEEP_DEG) {
        val facing = atan2(from.x - centre.x, from.z - centre.z)
        for (k in 0 until sectors) {
            val mid = (k + 0.5) * 2 * kotlin.math.PI / sectors
            var d = abs(mid - facing) % (2 * kotlin.math.PI); if (d > kotlin.math.PI) d = 2 * kotlin.math.PI - d
            if (d * 180 / kotlin.math.PI > keepDeg) block(k)
        }
    }
    fun block(sector: Int, blocked: Boolean = true) { ring[sector].blocked = blocked }

    private fun looksAtRock(pose: CameraPose) = angleDeg(pose.forward, centre - pose.centre) < 40.0

    /**
     * How finely a photo from `pose` sees a spot (metres a pixel), or null if it isn't looking at it. A spot wanted from
     * its sides is a hold with a size: it's looked at while any of it is in the picture, as close to a big hold its
     * middle often isn't.
     */
    private fun seesSpot(pose: CameraPose, s: Spot): Double? {
        val at = pose.project(s.p) ?: return null
        val room = if ((spotsOnly || s.sides.isNotEmpty()) && at.depth > 0.05) s.rM / at.depth * pose.lens.fx else 0.0
        if (at.u < -room || at.u > pose.lens.w + room || at.v < -room || at.v > pose.lens.h + room) return null
        return pose.centre.distance(s.p) / pose.lens.fx
    }

    /** Whether a photo from here sees a spot from somewhere new: not within PASS_DEG of a view it has from about as far. */
    private fun passing(pose: CameraPose, s: Spot): Boolean {
        if (s.skipped || s.views.size >= PASS_MOST) return false
        val gsd = seesSpot(pose, s) ?: return false
        if (gsd > s.needGsdM * PASS_FAR) return false
        val from = pose.centre - s.p
        if (s.sides.isNotEmpty() && gsd <= s.needGsdM * Coverage.GOOD_ENOUGH && !s.closeWorth(from.unit())) return false     // close, but from a side before straight on
        return s.views.none { angleDeg(it, from) < PASS_DEG && from.norm / it.norm in 1 / PASS_STEP..PASS_STEP }
    }

    /** The nearest a photo of a hold can be and still have most of it in the picture, unless that's too far to see it finely. */
    private fun nearest(pose: CameraPose, s: Spot): Double =
        (s.rM * pose.lens.fx / (FITS * minOf(pose.lens.w, pose.lens.h) / 2)).coerceAtMost(s.needGsdM * Coverage.GOOD_ENOUGH * pose.lens.fx * 0.8)

    /** Whether a photo from here would be one more close view of a hold wanted from overlapping views: fine enough, with most of it in. */
    private fun closeView(pose: CameraPose, s: Spot): Boolean {
        val gsd = seesSpot(pose, s) ?: return false
        val at = pose.project(s.p) ?: return false
        return gsd <= s.needGsdM * Coverage.GOOD_ENOUGH && pose.centre.distance(s.p) >= nearest(pose, s) * 0.95 &&
            at.u >= 0 && at.v >= 0 && at.u <= pose.lens.w && at.v <= pose.lens.h && (pose.centre - s.p).unit().let { t -> s.close.none { angleDeg(it, t) < APART_DEG } }
    }

    /** Whether a view joins up with a hold's others (or there are none yet to join up with). */
    private fun joins(s: Spot, towards: Vec3): Boolean = s.linked().let { have -> have.isEmpty() || have.any { angleDeg(s.close[it], towards) <= LINK_DEG } }

    /** Whether a view is between a hold's close views that join up and one that doesn't: worth having whichever side it's of. */
    private fun bridges(s: Spot, towards: Vec3): Boolean {
        val have = s.linked()
        return have.any { angleDeg(s.close[it], towards) <= LINK_DEG } && s.close.indices.any { it !in have && angleDeg(s.close[it], towards) <= LINK_DEG }
    }

    private fun spotGain(pose: CameraPose, s: Spot): Boolean {
        if (s.done()) return false
        val gsd = seesSpot(pose, s) ?: return false
        if (gsd > s.needGsdM * Coverage.GOOD_ENOUGH) return false
        val towards = (pose.centre - s.p).unit()
        if (spotsOnly && s.sides.isNotEmpty()) return closeView(pose, s) && s.closeWorth(towards) && s.sideOf(towards).let { it == null || (it in s.sides && it !in s.had && joins(s, towards)) || bridges(s, towards) }
        if (s.sides.isNotEmpty()) return s.sideOf(towards).let { it == null || (it in s.sides && it !in s.had) }
        return s.dirs.none { angleDeg(it, towards) < VIEW_DEG } || (s.bestGsdM ?: 1.0) > s.needGsdM * NEAR_ENOUGH && gsd <= s.needGsdM * NEAR_ENOUGH
    }

    /** Whether a photo from here adds anything: a spot's view, or the rock from somewhere new. */
    fun useful(pose: CameraPose): Boolean {
        if (spots.any { spotGain(pose, it) }) return true
        if (sweep) return false
        if (spotsOnly) return spots.any { passing(pose, it) }
        lap?.let { return it.useful(pose) }
        if (!looksAtRock(pose) || ring[sectorOf(pose.centre)].blocked) return false     // a side marked out of reach: nothing asked of it
        val r = active ?: return false
        if (!inRing(pose, r)) return false
        if (r.y == null) return true
        val was = last ?: return true
        val off = pose.centre.distance(centre)
        return pose.centre.distance(was.centre) >= STEP * off || angleDeg(pose.forward, was.forward) >= TURN_DEG
    }

    private val reach = ArrayList<Pair<Vec3, Double>>()     // each photo's place and how far off what it showed was, where known

    /**
     * About how far the rock's sides are from its middle: where photos were taken, less how far off what they showed
     * was (the median of those with a depth, at least ROCK_FROM of them), for the walk round it for its scenery. Null
     * without enough to go by.
     */
    fun rockM(): Double? {
        if (reach.size < ROCK_FROM) return null
        val c = centre
        val r = reach.map { (p, d) -> hypot(p.x - c.x, p.z - c.z) - d }.sorted()
        return r[r.size / 2].coerceIn(0.5, 15.0)
    }

    /** Counts a photo kept. `depthM`: how far off what it shows is, if known (for a lap's stop). Returns what it helped with. */
    fun add(pose: CameraPose, depthM: Double? = null): List<String> {
        val helped = ArrayList<String>()
        if (depthM != null && !spotsOnly && !sweep) reach.add(pose.centre to depthM)
        val r = active
        if (spotsOnly) for (s in spots) if (passing(pose, s)) { s.views.add(pose.centre - s.p); if (s.id !in helped) helped.add(s.id) }
        lap?.let { it.add(pose, depthM); helped.add("stop${it.stopCount}") }
        if (!spotsOnly && !sweep && lap == null && r != null && looksAtRock(pose) && inRing(pose, r)) {
            val k = sectorOf(pose.centre)
            if (r.y == null) r.y = pose.centre.y
            if (r.n == 1) { ring[k].shots++; helped.add("sector$k") } else { r.shots[k]++; helped.add("ring${r.n}_sector$k") }
        }
        for (s in spots) {
            val gsd = seesSpot(pose, s) ?: continue
            if (s.bestGsdM == null || gsd < s.bestGsdM!!) s.bestGsdM = gsd
            val towards = (pose.centre - s.p).unit()
            val close = gsd <= s.needGsdM * Coverage.GOOD_ENOUGH
            if (close && s.sides.isNotEmpty()) {
                if (s.front == null) { s.front = towards; s.frontFrom = "view" }      // nothing says which way the wall faces there: as it was first seen close
                if (spotsOnly) {
                    if (closeView(pose, s)) { s.close.add(towards); if (s.id !in helped) helped.add(s.id) }
                    s.sides.filterTo(s.had) { s.enough(it) }
                }
                val side = s.sideOf(towards)
                if (!spotsOnly && side != null && s.had.add(side) && s.id !in helped) helped.add(s.id)
            }
            if (close && s.dirs.none { angleDeg(it, towards) < VIEW_DEG }) { s.dirs.add(towards); if (s.id !in helped) helped.add(s.id) }
        }
        last = pose
        return helped
    }

    fun progress(): Progress {
        if (sweep) return Progress(spots.size, spots.count { it.done() && !it.skipped }, spots.count { it.skipped }, 0, 0)
        if (spotsOnly) {        // each hold's sides (one, for a hold asked for from wherever), and those it has
            val wanted = spots.sumOf { if (it.skipped) 0 else maxOf(1, it.sides.size) }
            val got = spots.sumOf { s -> if (s.skipped) 0 else if (s.sides.isEmpty()) (if (s.done()) 1 else 0) else s.had.count { it in s.sides } }
            return Progress(wanted + spots.count { it.skipped }, got, spots.count { it.skipped }, spots.size, spots.count { it.done() && !it.skipped })
        }
        lap?.let { l -> return Progress(Lap.SECTORS + spots.size, l.covered().count { it } + spots.count { it.done() && !it.skipped },
            spots.count { it.skipped }, spots.size, spots.count { it.done() && !it.skipped }) }
        val open = ring.count { !it.blocked } * rings.size
        val sides = rings.sumOf { r -> (0 until sectors).count { !ring[it].blocked && shotsAt(r, it) >= SECTOR_SHOTS } }
        return Progress(open + spots.size, sides + spots.count { it.done() && !it.skipped },
            spots.count { it.skipped }, spots.size, spots.count { it.done() && !it.skipped })
    }

    /**
     * The nearest side still to do from sector `here`, walking round without crossing a side out of reach: which way
     * round it is (to the left the sector number falls) and how many sectors off; `sectors` off if none.
     */
    private fun next(here: Int): Pair<Int, Int> {
        var best = -1; var bestSteps = sectors
        val r = active ?: return best to bestSteps
        for (sign in intArrayOf(-1, 1)) for (k in 1 until sectors) {
            val s = ((here + sign * k) % sectors + sectors) % sectors
            if (ring[s].blocked) break
            if (shotsAt(r, s) < SECTOR_SHOTS) { if (k < bestSteps) { best = sign; bestSteps = k }; break }
        }
        return best to bestSteps
    }

    /**
     * @param uprightDeg how far clockwise the picture is turned to be shown upright (Coverage.hint()): which way to
     *   turn to a spot out of the picture is said as the screen has it.
     * @param what what a spot is called: "the spot you marked", or a gym climb's "yellow hold"; `high` whether one is
     *   out of reach from the ground.
     */
    fun hint(pose: CameraPose, uprightDeg: Int = 0, what: (Spot) -> String = { "the spot you marked" }, high: (Spot) -> Boolean = { false }): Hint {
        val seen = spots.filter { !it.done() && seesSpot(pose, it) != null && (lap == null || pose.centre.distance(it.p) <= LAP_SPOT_M) }
        ((if (sweep) seen.firstOrNull { it.id == focus } else null) ?: seen.minByOrNull { pose.centre.distance(it.p) })?.let { s ->
            if (sweep) focus = s.id
            val dm = pose.centre.distance(s.p)
            val gsd = dm / pose.lens.fx
            // a hold wanted from its sides: nearer only when a photo from here wouldn't count for one (it counts from
            // GOOD_ENOUGH times as far as is finest: asking for the last few centimetres only had people creeping in);
            // anything else, nearer only by more than NEAR_ENOUGH allows
            val near = if (s.sides.isNotEmpty()) s.needGsdM * Coverage.GOOD_ENOUGH else s.needGsdM * NEAR_ENOUGH
            if (gsd > near) {
                val move = dm - near * pose.lens.fx
                if (high(s) && pose.centre.y < s.p.y - 0.5) return Hint(Hint.Kind.CLOSER, "Hold the phone up as high as you can, below ${what(s)}", s.id, turnY = 1.0, moveM = move)
                return Hint(Hint.Kind.CLOSER, "Move ${Coverage.metres(move)} closer to ${what(s)}", s.id, moveM = move)
            }
            val towards = (pose.centre - s.p).unit()
            if (spotsOnly && s.sides.isNotEmpty()) {
                val least = nearest(pose, s)
                if (dm < least * 0.95) return Hint(Hint.Kind.BACK, "Move back ${Coverage.metres(least - dm)}, to have all of ${what(s)} in the picture", s.id)
                return overlapHint(pose, s, dm, uprightDeg, what)
            }
            if (s.sides.isNotEmpty()) {
                val now = s.sideOf(towards) ?: return Hint(Hint.Kind.SHOOT, "Hold still", s.id)        // its first close photo says which way it faces
                if (now in s.sides && now !in s.had) return Hint(Hint.Kind.SHOOT, "Hold still", s.id, side = now)
                // the side still wanted that's nearest where the phone is now
                val left = s.sides.filter { it !in s.had }
                val next = left.maxByOrNull { ((s.sideSpot(it, 1.0) - s.p).unit() dot towards) - 1e-6 * it } ?: return Hint(Hint.Kind.SHOOT, "Hold still", s.id)
                // which way to move the phone, as the screen has it: towards where that side is seen from
                val to = pose.rot.conj().rotate(s.sideSpot(next, dm) - pose.centre)
                val (sx, sy) = Coverage.toScreen(to.x, to.y, uprightDeg)
                val n = hypot(sx, sy).let { if (it > 1e-9) it else 1.0 }
                val far = Coverage.metres(dm * kotlin.math.sin(SIDES_DEG * kotlin.math.PI / 180))
                val how = when (next) {
                    Coverage.SIDE_LEFT -> "from its left: move the phone $far to the left, round it, and point it back at the hold"
                    Coverage.SIDE_RIGHT -> "from its right: move the phone $far to the right, round it, and point it back at the hold"
                    Coverage.SIDE_ABOVE -> "from above: raise the phone $far and tilt it down at the hold"
                    Coverage.SIDE_BELOW -> "from below: lower the phone $far and tilt it up at the hold"
                    else -> "straight on: bring the phone round to square in front of it, the way the arrow points"
                }
                return Hint(Hint.Kind.ANGLE, "Now ${what(s)} $how", s.id, turnX = sx / n, turnY = -sy / n, side = next)
            }
            if (s.dirs.any { angleDeg(it, towards) < VIEW_DEG })
                return Hint(Hint.Kind.ANGLE, "Good. Step ${Coverage.metres(dm * tan(VIEW_DEG * 1.3 * kotlin.math.PI / 180))} to one side for another angle on it", s.id)
            return Hint(Hint.Kind.SHOOT, "Hold still", s.id)
        }
        if (sweep) {
            val next = spots.filter { !it.done() }.let { l -> l.firstOrNull { it.id == focus } ?: l.minByOrNull { pose.centre.distance(it.p) } }
                ?: return Hint(Hint.Kind.DONE, "Done: every part of it photographed from ${spots.firstOrNull()?.wantDirs ?: SPOT_VIEWS} directions. Finish, or carry on for more")
            return pointAt(pose, next, uprightDeg, what, spots.count { !it.done() }, "part")
        }
        if (spotsOnly) {
            val next = spots.filter { !it.done() }.minByOrNull { pose.centre.distance(it.p) }
                ?: return Hint(Hint.Kind.DONE, if (spots.isEmpty()) "Tap a hold" else "Done: every side asked for of ${if (spots.size == 1) "the hold" else "each hold"}. Add a hold, or Finish")
            return pointAt(pose, next, uprightDeg, what, spots.count { !it.done() })
        }
        lap?.let { return it.hint(pose) }
        if (!looksAtRock(pose)) return Hint(Hint.Kind.TURN, "Point the camera at the rock")
        val r = active ?: return Hint(Hint.Kind.DONE, "All round done")
        fun say(t: String) = if (heights) "Ring ${r.n}: $t" else t.replaceFirstChar { it.uppercase() }
        if (heights && !inRing(pose, r)) {
            if (r.y == null) return Hint(Hint.Kind.GO, say("hold the phone at least ${Coverage.metres(RING_APART_M)} higher or lower than the other rings: up on a pole, or crouched"))
            val dy = off(pose, r)
            return Hint(Hint.Kind.GO, say("${if (dy > 0) "lower" else "raise"} the phone ${Coverage.metres(abs(dy))}, to this ring's height"), turnY = if (dy > 0) -1.0 else 1.0)
        }
        val here = sectorOf(pose.centre)
        if (shotsAt(r, here) < SECTOR_SHOTS && !ring[here].blocked) return Hint(Hint.Kind.SHOOT, say("hold still"))
        val (best, bestSteps) = next(here)
        if (bestSteps == sectors) {
            val next = spots.filter { !it.done() }.minByOrNull { pose.centre.distance(it.p) }
            if (next != null) return pointAt(pose, next, uprightDeg, what, spots.count { !it.done() })
            return Hint(Hint.Kind.DONE, if (heights) "Ring ${r.n} done, all round. Finish, or another ring from another height" else "All round done. Finish, or mark holds for close-ups")
        }
        return Hint(Hint.Kind.FACE, say("step round to your ${if (best < 0) "left" else "right"}"), turnX = best.toDouble())
    }

    /** What to do next for a hold wanted from overlapping views, near enough to it: take one here, or which way to move the phone. */
    private fun overlapHint(pose: CameraPose, s: Spot, dm: Double, uprightDeg: Int, what: (Spot) -> String): Hint {
        val towards = (pose.centre - s.p).unit()
        val now = s.sideOf(towards)
        if (now == null || spotGain(pose, s)) {
            val at = pose.project(s.p)
            if (at != null && at.u >= 0 && at.v >= 0 && at.u <= pose.lens.w && at.v <= pose.lens.h) return Hint(Hint.Kind.SHOOT, "Hold still", s.id, side = now)
        }
        // the side still wanted nearest where the phone is; straight on first, until there's a photo from there
        val (side, view) = s.sides.filter { it !in s.had }.let { l -> if (Coverage.SIDE_FRONT in l && !s.closeWorth(towards)) listOf(Coverage.SIDE_FRONT) else l }
            .map { it to s.nextView(it) }.maxByOrNull { (k, v) -> (v dot towards) - 1e-6 * k }
            ?: return Hint(Hint.Kind.SHOOT, "Hold still", s.id)
        val move = angleDeg(view, towards)
        if (move < APART_DEG / 2) {
            // there already, so it isn't in the middle of the picture: which way to point
            val c = pose.rot.conj().rotate(s.p - pose.centre)
            val (sx, sy) = Coverage.toScreen(c.x, c.y, uprightDeg); val n = hypot(sx, sy).let { if (it > 1e-9) it else 1.0 }
            return Hint(Hint.Kind.TURN, "Point the camera at the middle of ${what(s)}", s.id, turnX = sx / n, turnY = -sy / n, side = side)
        }
        val to = pose.rot.conj().rotate(s.p + view * dm - pose.centre)
        val (sx, sy) = Coverage.toScreen(to.x, to.y, uprightDeg)
        val n = hypot(sx, sy).let { if (it > 1e-9) it else 1.0 }
        val k = s.counted(side).size
        val which = if (side == Coverage.SIDE_FRONT) "straight on" else "from ${Coverage.SIDE_WORDS[side]}" + (if (k in 1 until s.needs(side)) " (${k + 1} of ${s.needs(side)})" else "")
        // across and up or down the screen, as the arrow has it: both said where the lesser is worth a step of its own
        val across = "${Coverage.metres(abs(sx))} ${if (sx > 0) "to the right" else "to the left"}"; val upDown = "${Coverage.metres(abs(sy))} ${if (sy > 0) "down" else "up"}"
        val how = when {
            minOf(abs(sx), abs(sy)) >= BOTH_LEAST_M && minOf(abs(sx), abs(sy)) >= BOTH_SHARE * maxOf(abs(sx), abs(sy)) -> if (abs(sx) >= abs(sy)) "$across and $upDown" else "$upDown and $across"
            abs(sx) >= abs(sy) -> across
            else -> upDown
        }
        return Hint(Hint.Kind.ANGLE, "Now ${what(s)} $which: move the phone $how, and keep it pointed at the hold", s.id, turnX = sx / n, turnY = -sy / n, side = side)
    }

    /** Which way to turn the phone to have a spot in its picture. */
    private fun pointAt(pose: CameraPose, next: Spot, uprightDeg: Int, what: (Spot) -> String, left: Int, unit: String = "hold"): Hint {
        val c = pose.rot.conj().rotate(next.p - pose.centre)
        val (sx, sy) = Coverage.toScreen(c.x, c.y, uprightDeg)
        val n = hypot(sx, sy).let { if (it > 1e-9) it else 1.0 }
        val word = if (c.z < 0 && hypot(c.x, c.y) < -c.z) "round" else if (abs(sx) >= abs(sy)) (if (sx > 0) "right" else "left") else (if (sy > 0) "down" else "up")
        val still = if (unit == "hold") "$left still to photograph close up" else "$left part${if (left == 1) "" else "s"} still to photograph"
        return Hint(Hint.Kind.TURN, if (word == "round") "Turn round, to ${what(next)} ($still)"
            else "Point the camera $word, at ${what(next)} ($still)", next.id, turnX = sx / n, turnY = -sy / n)
    }

    companion object {
        const val SECTOR_SHOTS = 2          // photos from a sector for it to count
        const val ROCK_FROM = 5             // photos with a depth before rockM() goes by them
        const val LAP_SPOT_M = 1.5          // a lap's marked spot is asked for in words only from within this (arm's reach, a step)
        const val STEP = 0.10               // of how far off the rock is: moved this far since the last photo, another is worth it
        const val TURN_DEG = 8.0            // or turned this far
        const val SPOT_VIEWS = 4
        const val NEAR_ENOUGH = 1.06        // a spot seen this much coarser than wanted counts: a few centimetres nearer isn't worth asking for
        const val SPOT_GSD_M = 0.0005       // a marked spot is seen finely enough at half a millimetre a pixel
        const val VIEW_DEG = 15.0
        const val RING_BAND_M = 0.5         // a photo this near a ring's height is of that ring
        const val RING_APART_M = 0.9        // and a new ring starts at least this far above or below the others
        const val WALL_KEEP_DEG = 80.0      // a gym's wall: the sides this far round from where it was tapped from are those to walk to
        const val PASS_DEG = 12.0           // spotsOnly: a photo that sees a hold from this far round from any it has (or from PASS_STEP
        const val PASS_STEP = 1.5           // times nearer or further) is worth taking, out to PASS_FAR times as far as is close,
        const val PASS_FAR = 4.0
        const val PASS_MOST = 80            // up to this many of one hold
        // a capture of holds alone, whose mesh comes from these photos and no others: each side takes SIDE_PHOTOS close
        // ones (the mesher believes a surface three photos agree on), at least APART_DEG apart, no more than LINK_DEG
        // from the next all the way back to straight on, and one of them within SIDE_SLACK of SIDES_DEG round. The first
        // real capture's photos from below were 29 to 83 degrees from the others, and the mesher used none of them
        const val SIDE_PHOTOS = 3
        const val APART_DEG = 8.0
        const val BOTH_LEAST_M = 0.1        // a move's lesser part (across the screen, or up or down it) is said too from this far
        const val BOTH_SHARE = 0.3          // and this share of the greater
        const val LINK_DEG = 25.0
        const val STEP_VIEW_DEG = 16.0      // how far round the next is asked for
        const val SIDE_SLACK = 5.0
        const val SIDE_MOST = 65            // degrees round: further and it's along the wall
        const val FITS = 1.2                // a close photo is from where a hold's radius is at most this much of half the picture's narrower side
        const val SIDES_DEG = 40.0          // a spot wanted from every side: its left, right, above and below are views this far round from
                                            // straight on (as Plan's need for a hold in detail), and straight on is within half of it
    }
}
