package sh.boulderme.core

import kotlin.math.PI
import kotlin.math.atan2
import kotlin.math.round

/**
 * Where a capture is: finding which way is down (a turn on the spot), lining the mesh up (a tap on the small model, then
 * on the rock), checking the fit, taking photos, or walking round for the scenery (SceneryWalk), which can be started
 * from taking photos and goes back to it.
 */
enum class Phase { STARTING, LEVEL, GHOST, ROCK, CONFIRM, CENTRE, CAPTURE, SCENERY, FAILED }

/**
 * What the capture screen shows over the camera. `sensors`: what was wrong with the phone's readings at the last photo
 * (its compass, its GPS, how still it was), which the photo was kept in spite of; empty if nothing was.
 */
data class CaptureUi(
    val phase: Phase = Phase.STARTING, val text: String = "Starting the camera…", val turnX: Double = 0.0, val turnY: Double = 0.0,
    val total: Int = 0, val done: Int = 0, val holds: Int = 0, val holdsDone: Int = 0, val kept: Int = 0, val rejected: Int = 0,
    val note: String = "", val tracking: Boolean = false, val auto: Boolean = true, val canSkip: Boolean = false, val wide: Boolean = false,
    val marking: Boolean = false, val pairs: Int = 0, val guided: Boolean = true, val sensors: String = "",
    val scenery: Int = 0,           // frames kept for the scenery round the rock
    val reach: String = "",         // what counts, in words: "whole rock", "its climbs", or "the holds of <a set of beta>"
    val target: String = "",        // how the hold being photographed in detail stands
    val side: String = "",          // holds for a gym's library: the side of a hold being asked for ("its left"), which Can't get it from… leaves out
    val holdsOnly: Boolean = false, // and that it is one: only holds tapped, nothing to walk round (no rings, no sides of a rock)
    val sweep: Boolean = false,     // a gym capture with no tapping: its parts are what's counted, with nothing to walk round
    val askMore: Int = 0,           // everything asked for is done, and this many holds others marked privately are left: photograph them too?
    val canCard: Boolean = false,   // a photo with a bank card beside that hold can be asked for; card: the next photo is it
    val card: Boolean = false,
    val waiting: Boolean = false,   // Take was pressed: the photo is taken once the phone holds still
    val steadiness: Steadiness = Steadiness.STRICT,     // how still that is
    val level: LevelUi? = null,     // how the turn on the spot is going, while it's going
    val ring: Int = 0,              // the ring round the rock photos go by now (0: none, the mesh's targets)
    val flash: Boolean = false,     // a photo is being taken now: flash the screen, so one taken by itself is seen to be
    val tieLeft: Int = 0,           // a capture carried on: photos of the rock still wanted before its scenery is placed by them
    val unplaced: Int = 0,          // frames of the scenery taken in a spell of tracking with too few photos to place them by
    val settling: Int = 0,          // the scenery alone's frames taken too soon after its tracking blinked, left out of its fit
    val downNote: String = "",      // what became of the turn on the spot's down when the tracking lost its place: shown until dismissed
    val turnAgain: Boolean = false, // and the turn should be done again: offer it (CaptureFlow.turnAgain())
    val gym: GymUi? = null,         // a gym climb's colour, once picked
    val locate: LocateUi? = null,   // the owner's: how lining up by itself is going, while the mesh is being lined up
    val map: LapMap? = null,        // a lap round a rock with no mesh: its stops, drawn from above
    val stops: Int = 0,             // and how many it has
    val lapLeft: String = "",       // what's left of it, for Finish to say ("" if it's round)
    val canUnmark: Boolean = false, // a hold was just marked: Undo mark takes it back
    val splat: Boolean = false,     // a capture of the scenery alone (the owner's Splat only): what's kept is its frames, not photos
    val ringM: Double = 0.0,        // and how far out its walk goes, once its middle is tapped (CaptureFlow.resizeWalk())
)

/**
 * How lining up by itself is going, in numbers, for the owner's view of it (CaptureFlow.seeLocate): the last view a
 * Locator answered about (`view`: which of those tried, from 1; 0 before any answer), and all of them so far.
 *
 * @param features how many features that view had; matched how many of them matched a point of the mesh; agreeing how
 *   many of those agreed on where the camera was (it's placed with Locate.MIN_INLIERS).
 * @param tried views grabbed so far; placedViews how many of them were placed; linedUp they've given a fit; why not,
 *   if not (Locate.Result.why).
 */
data class LocateUi(val view: Int = 0, val by: String = "", val features: Int = 0, val matched: Int = 0, val agreeing: Int = 0, val placed: Boolean = false,
                    val tried: Int = 0, val placedViews: Int = 0, val linedUp: Boolean = false, val why: String = "") {
    val needed: Int get() = Locate.MIN_INLIERS

    fun viewText(): String = if (view == 0) "No view answered about yet" else
        "View $view, by the $by: $features features, $matched matched to the mesh, $agreeing agreeing on one place ($needed needed)"

    fun allText(): String = "$placedViews of $tried view${if (tried == 1) "" else "s"} placed" + if (linedUp) ": lined up" else if (why.isNotEmpty()) ": $why" else ""
}

/**
 * The features of the last view a Locator answered about, for the owner's view of lining up to draw: the frame's own
 * over the camera's picture, and the mesh's points wherever the mesh is drawn (FlowOut.guide). Each is one of
 * CaptureFlow.SEEN_REST (matched to nothing), SEEN_MATCHED (to a point of the mesh, or by a feature of the frame) and
 * SEEN_AGREE (and agreeing with other matches on where the camera was), in that order.
 *
 * @property live x, y, z in the world of each of the frame's features: along the ray it was seen on, about as far as
 *   the rock is (for a match, once the mesh is lined up, as far as its point of the mesh: so that a feature and its
 *   point are apart by how far out the fit is there, from wherever they're looked at).
 * @property model x, y, z in the mesh's coordinates of the mesh's points.
 * @property pairs how many matches there are: the last that many of `live` and of `model` are one another's, in order.
 * @property version another whenever any of it changes.
 */
class SeenDraw(val live: FloatArray, val liveKind: ByteArray, val model: FloatArray, val modelKind: ByteArray, val pairs: Int, val version: Int)

/**
 * Lines to draw from each matched feature of the view to its point of the mesh, where the mesh is drawn now, while the
 * two are near one another in the picture (CaptureFlow.seenLinesWithin).
 *
 * @property ends x, y, z in the world of each line's two ends, the feature's then its point's: six numbers a line.
 * @property kind each line's CaptureFlow.SEEN_MATCHED or SEEN_AGREE.
 */
class SeenLines(val ends: FloatArray, val kind: ByteArray)

/**
 * How a gym climb's capture stands: its colour's name and what its holds are drawn in, how many have been found and
 * photographed close up, how widely the colour is taken (`tolerance` of `tolerances` steps, the middle the default),
 * what a tap on the picture does now (`tap`: "add" a hold of the colour, "drop" one found that isn't of the climb; null
 * neither), which finder's patches count (`finder`, of `finders`: "colour", and "model" where the phone has one), and
 * how many holds were found that haven't been checked (`unchecked`: not asked for, nor counted in `holds`, until kept).
 */
data class GymUi(val name: String, val rgb: Int, val holds: Int, val done: Int, val tolerance: Int, val tolerances: Int, val tap: String?,
                 val finder: String, val finders: List<String>, val unchecked: Int = 0,
                 val all: Boolean = false,      // holds of every colour, for the gym's library (a capture to add holds), not one climb's
                 val library: Int = -1,         // the holds in the gym's library as the phone has it; -1: it has none (no gym here yet, or no signal)
                 val libraryFull: Int = 0,      // and those of them it knows all round
                 val gymName: String = "",      // the gym, as the server calls it
                 val known: Int = 0,            // of the holds found here, those the library looks to know
                 val newOnly: Boolean = false,  // only holds new to the library are asked for
                 val others: Boolean = false,   // of every colour: holds in the photos are found by themselves too, not only those tapped
                 val sides: Int = 0, val sidesDone: Int = 0)    // and their sides asked for in all, and had
{
    private fun holds(n: Int) = "$n ${if (all) "" else "$name "}hold${if (n == 1) "" else "s"}"

    /** How it stands, in a line under the hint. */
    fun line(): String = (if (all) "$holds hold${if (holds == 1) "" else "s"} tapped: $sidesDone of the $sides sides asked for photographed, $done done"
        else "$done/$holds $name holds photographed close up · colour ${tolerance + 1} of $tolerances wide") +
        (if (finders.size > 1 && (!all || others)) " · found by $finder" else "") + (if (newOnly && library >= 0) " · $known the library knows, left" else "")

    fun othersLabel(): String = "Find others: ${if (others) "on" else "off"}"

    /** What the capture's progress counts, after "3/5 ". */
    fun counted(): String = if (all) "sides of the hold${if (holds == 1) "" else "s"} tapped" else "sides and spots"

    fun uncheckedLine(): String = "${holds(unchecked)} found to check (grey rings): not asked for close up until kept"

    /** The gym's library as the phone has it, in a line; null if it has none. */
    fun libraryLine(): String? = if (library < 0) null else "${gymName.ifEmpty { "This gym" }}'s library: $library hold${if (library == 1) "" else "s"}, $libraryFull known all round" +
        if (known > 0 && !newOnly) " · $known found here look known" else ""

    fun addLabel(): String = if (tap == "add") (if (all) "Tap a hold…" else "Tap a hold of it…") else if (all) "Add a hold" else "Add a $name hold"
    fun dropLabel(): String = if (tap == "drop") "Tap its ring…" else if (all) "Not a hold" else "Not part of it"
    fun newOnlyLabel(): String = "New holds only: ${if (newOnly) "on" else "off"}"
    /** Whether how widely the colour is taken matters: not where only tapped holds count, nor where the model's every patch does. */
    val colourMatters: Boolean get() = !all || (others && finder == Gym.FINDER_COLOUR)
}

/**
 * How the turn on the spot is going, for the screen to show beside its progress.
 *
 * @param faced each direction round the circle (LevelTurn.states()): 0 to face, 1 being read, 2 read, 3 to face again.
 * @param facing which of them the phone faces now.
 * @param wobbleNow how much the phone is moving now, as degrees of tilt it puts in the accelerometer; wobbleTurn the
 *   same over the turn so far; wobbleOk what it should stay under.
 * @param agreeDeg how well the directions read so far agree (null before there are enough to say); agreeOk the most
 *   it may come to for the turn to be believed.
 * @param tooFast the phone is turning too quickly for its readings to be used.
 */
data class LevelUi(val faced: List<Int>, val facing: Int, val wobbleNow: Double, val wobbleTurn: Double, val wobbleOk: Double,
                   val agreeDeg: Double?, val agreeOk: Double, val tooFast: Boolean,
                   val ownDeg: Double = CaptureFlow.OWN_GUESS_DEG,     // how far off the phone's own down likely is, and what says so
                   val ownFrom: String = "",
                   val canLooser: Boolean = false, val canStricter: Boolean = false,
                   val helps: Boolean = true) {    // the agreement asked for likely gives a better down than the phone's own: else warn
    /** How far off down likely comes out (9 times in 10) with the directions agreeing just within agreeOk, the phone turned about upright. */
    val expectedDeg: Double get() = LevelTurn.ERROR_PER_SPREAD * agreeOk

    /** What the agreement asked for comes to, against the phone's own down: said each time it's changed, and under the gauges. */
    fun limitText(): String = CaptureFlow.limitText(agreeOk, ownDeg, ownFrom, canStricter)

    /** How far to turn to face the nearest direction to be faced again: degrees, to the left if positive; null if none is. */
    fun redoTurnDeg(): Int? {
        val n = faced.size
        if (facing < 0) return null
        // the directions are numbered anticlockwise as seen from above: the way a turn to the left goes
        val k = (0 until n).filter { faced[it] == 3 }.map { val d = ((it - facing) % n + n) % n; if (d <= n / 2) d else d - n }
            .minByOrNull { kotlin.math.abs(it) } ?: return null
        return k * 360 / n
    }

    fun steadyText(): String = if (tooFast) "Turning too fast to read: slower" else
        "Steadiness ${tenths(wobbleNow)}° now, ${tenths(wobbleTurn)}° over the turn (keep under ${tenths(wobbleOk)}°)"

    fun agreeText(): String = agreeDeg?.let { "The directions so far agree to ${hundredths(it)}° (needs under ${hundredths(agreeOk)}°)" }
        ?: "How well the directions agree shows from ${LevelTurn.CHECK_LEAST} of them"

    fun redoText(): String? = redoTurnDeg()?.let { if (it == 0) "Face this way again, steadily"
        else "Turn ${kotlin.math.abs(it)}° to your ${if (it > 0) "left" else "right"}, to face a direction again" }

    private fun tenths(x: Double) = round(x * 10) / 10
    private fun hundredths(x: Double) = round(x * 100) / 100
}

/**
 * What to draw for a camera frame, and whether to take a photo now.
 *
 * @param guide where to draw the guide mesh (its mesh-to-world fit), or null for not at all; solid: as a thing of its
 *   own (the small model) rather than a wash over the rock; alpha: how much of each face's see-throughness to keep.
 * @param levels how done each of the guide's patches is (Coverage.LEVEL_*), when that's changed since the last frame.
 * `set`: the set of beta the capture is for, if any (an id of the plan's sets): its holds are photographed in detail,
 * as a replica of them needs, and the other holds are left.
 *
 * @param shoot take a photo now, and hand it to shot() (or say noShot() if it couldn't be taken).
 */
class FlowOut(var ui: CaptureUi, val guide: Similarity?, val solid: Boolean, val alpha: Float, val levels: IntArray?, val markers: List<Marker>, val shoot: Boolean,
              val still: Boolean = false,      // the photo to take is a full-size still, where the phone can: of a hold wanted in detail
              val card: Boolean = false,       // and it's the one with a card in it: say so in shot() (ShotIn.card)
              val grab: String? = null,        // keep this frame, as the tracking has it, for the scenery ("walk" or "pano"): hand it to scenery();
                                               // or "locate": its grey picture to place against the mesh, to locateFrame()
              val tick: Boolean = false,       // sound a tick now, if the app's set to: a photo from here would add nothing (TICK_S apart)
              val seen: SeenDraw? = null,      // the owner's: the features lining up went by, to draw (the mesh's with `guide`)
              val lines: SeenLines? = null) {  // and a line from each matched one to its point of the mesh, while they're near
    /** Where the kept photos were taken from, to draw while photos are being taken (CaptureFlow.showCameras); null to draw none. */
    var cameras: ShotCameras.Drawn? = null
}

/**
 * A capture as its screen goes through it, for both phones' apps: they tell it each camera frame, each tap and each
 * button, and draw and do what it answers. Not safe to call from two threads at once: an app that judges its photos
 * off its drawing thread keeps a lock round every call.
 *
 * With a mesh to add to: a small model of it is put in front of the phone; a spot tapped on it, then the same spot
 * tapped on the real rock, twice, line the mesh up (GHOST, ROCK); the fit is shown over the rock to check (CONFIRM), and
 * tightens against the points the phone tracks; then photos (CAPTURE). With none: the rock's middle is tapped (CENTRE).
 */
/**
 * @param levelLimit degrees the turn on the spot's directions are asked to agree within (one of LEVEL_LIMITS: the app
 *   keeps the last chosen); ownTilts how far off the phone's own down was in its earlier turns (degrees, Level.tiltDeg),
 *   to say what skipping the turn costs. onSettings is told both whenever either changes, for the app to keep.
 */
/**
 * @param gym a gym climb, with no mesh: the first tap is on one of its holds, whose colour picks out the rest of them
 *   in the photos (Gym), each then asked for close up as a marked hold is; the wall is walked along, not round.
 * @param panorama frames are kept during the turn on the spot, for a panorama of what's far off; scenery the walk
 *   round for the scenery can be started (startScenery(), sceneryOn). The apps turn both off for a gym climb, unless Settings has them.
 * @param holds holds for a gym's library, with no mesh: every hold found (whatever its colour) is photographed from every
 *   side, which is all a model of it needs. There's no turn on the spot, as which way is down says nothing of a hold
 *   that's bolted on at any turn; no panorama or scenery; and the compass isn't asked about.
 * @param sweep a gym capture with no tapping (Sweep.CLIMB, Sweep.WALL), with no mesh: after the turn on the spot, the
 *   climb or section of wall framed in the picture, held still, is what's photographed (Sweep), each part of it from a
 *   few directions; nothing is found on the phone.
 * @param splat the scenery alone, with no mesh (the site owner's Splat only, to fit as a splat by itself): the turn on
 *   the spot, with its panorama's frames, then the middle of what's walked round is tapped (CENTRE) and the walk round
 *   for the scenery starts at once (SCENERY), as far out as resizeWalk() makes it. No photos are taken, and the walk
 *   is never left for them; a blink of the tracking starts no new spell, as nothing could tie one spell's frames to another's.
 */
class CaptureFlow(val session: CaptureSession, val set: String? = null, anonFromStart: Boolean = false,
                  levelLimit: Double = LEVEL_SPREAD_MOST, ownTilts: List<Double> = emptyList(), gym: Boolean = false,
                  panorama: Boolean = true, sceneryOn: Boolean = true, holds: Boolean = false, sweep: String? = null, splat: Boolean = false) {
    /** A capture of the scenery alone (`splat`): only with no mesh, outdoors. */
    val splat: Boolean = splat && session.plan == null && !gym && !holds && sweep == null
    init { session.splatOnly = this.splat }
    private val panorama = panorama || this.splat
    /** A gym capture with no tapping: what of the wall it's of (Sweep.CLIMB, Sweep.WALL); null for any other. */
    val sweep: String? = sweep?.takeIf { session.plan == null }
    private var framed: Sweep.Section? = null      // the section the picture frames now, while it's being framed
    private var framedT = -1e9
    private var stillSince: Double? = null
    /** Whether the walk round for the scenery can be started. */
    val sceneryOn: Boolean = (sceneryOn || this.splat) && !(holds && session.plan == null)
    /** Degrees the turn on the spot's directions must agree within, for it to be believed (looser(), stricter()). */
    var levelLimit = LEVEL_LIMITS.minByOrNull { kotlin.math.abs(it - levelLimit) }!!
        private set
    /** How far off the phone's own down was in its turns so far, the latest last (at most OWN_KEPT). */
    val ownTilts: List<Double> get() = tilts.toList()
    private val tilts = ArrayList(ownTilts.takeLast(OWN_KEPT))
    var onSettings: ((Double, List<Double>) -> Unit)? = null
    private var returnTo: Phase? = null     // a turn done again (turnAgain()): where it goes back to after
    private var downNote = ""
    private var turnAgainAsked = false
    private val plan = session.plan
    private val guide = session.guide
    /** A rock with no mesh, outdoors: a lap of stops round it (Lap), started as soon as down is found, with nothing to tap. */
    val lapped: Boolean = session.plan == null && !gym && !holds && sweep == null && !this.splat
    private val afterLevel = if (plan != null && guide != null) Phase.GHOST else if (lapped) Phase.CAPTURE else Phase.CENTRE
    init { if (lapped) session.startLap() }
    var phase = if (holds && session.plan == null) afterLevel else Phase.LEVEL      // holds for the library: no turn on the spot
        private set
    private var turn = LevelTurn()
    private var turnSpell = 1               // the spell of tracking the turn being read is in: a new one starts it afresh
    // a limit kept from before that's no better than the phone's own (as its earlier turns, or the guess, have it) is
    // tightened to the loosest that is, if any is
    init { if (!helps(this.levelLimit)) this.levelLimit = LEVEL_LIMITS.lastOrNull { helps(it) } ?: LEVEL_LIMITS.first() }
    private var levelChecked = -1           // how many directions were read when the turn was last checked, and when
    private var levelCheckT = -1.0
    private var agree: Double? = null
    private var levelNote = false
    var marking = false
        private set
    /** What a tap on the picture does to a gym climb's holds now: "add" one of its colour, "drop" one found; null neither. */
    var gymTap: String? = null
        private set
    private val gym: Gym? = if ((gym || holds) && session.plan == null) Gym().also { it.all = holds; session.gym = it } else null
    /** Whether this is a capture of holds for the gym's library (every colour, every side), not of a climb. */
    val isHolds: Boolean get() = gym?.all == true
    private var gymName = ""
    /** What counts: 1 the whole rock (what a texture of the capture's own needs), 2 its climbs, 3 only the holds of the capture's set of beta. */
    var reach = 1
        private set
    val wide: Boolean get() = reach == 1
    private val setName = set?.let { id -> plan?.sets?.firstOrNull { it.id == id }?.let { it.name ?: "this beta" } }
    private var askedMore = anonFromStart
    private var cardNext = false
    private val pano = PanoTurn()           // frames of what's far off, from the turn on the spot
    private var walk: SceneryWalk? = null   // the walk round for the scenery, once started
    private var grabbing = false
    private var handT = -1e9                // when one was last taken by hand: the screen flashes for it
    private var grabHand = false            // the frame being taken for the scenery was asked for by hand (shutter())
    private var sceneryT = -1e9             // when the walk's last frame was taken, or a gap since it last noted in the log
    private var cardShot = false
    private var ghost: Similarity? = null
    private var ghostTurn = 0.0
    private var ghostScale = 1.0           // the small model's scale as first placed: zooming is kept within ZOOM_LEAST..ZOOM_MOST of it
    private var meshTap: Vec3? = null
    /** Whether the app can place frames against the mesh (Locator: on the phone with its pack, or on the server). */
    var canLocate = false
    /** Whether to draw where the kept photos were taken from (FlowOut.cameras): Settings' "Where photos were taken". */
    var showCameras = true
    /**
     * Whether to say where to go next while photos are taken (Settings' "Hints on where to go next"): the arrow and the
     * words for turning, moving nearer or further and walking round. Off, those words are a plain line instead; the
     * rest (hold still, done, what a photo lacked) is said either way.
     */
    var showHints = true
    private val cameras = ShotCameras()
    /** The owner's test of lining up by itself (Settings' debug tools): it keeps trying, and asks for no taps. */
    var locateTest = false
    /**
     * The owner's view of lining up (Settings' debug tools): what each Locator made of the last view, feature by feature
     * (locateSeen()), is drawn (FlowOut.seen) and counted (CaptureUi.locate), until photos start.
     */
    var seeLocate = false
    /**
     * A line joins each matched feature to its point of the mesh while the mesh, as drawn, is this near the view's
     * features in the picture: the middle one of the matches that agree (of them all, with fewer than SEEN_LINES_LEAST
     * agreeing) no further from its point than this share of the picture's shorter side. 0: never.
     */
    var seenLinesWithin = SEEN_LINES_WITHIN
    private var locSeen: LocateSeen? = null             // what was made of the last view answered about
    private val locDepth = HashMap<Int, Double>()       // how far off the rock was in each frame grabbed, by what the tracking had found
    private var locResult: Locate.Result? = null        // what the views placed so far came to
    private var locDraw: SeenDraw? = null               // locSeen as drawn, for the fit it was made for
    private var locDrawFit: Similarity? = null
    private var locDrawn = 0
    private val locFrames = ArrayList<LocateFrame>()    // frames grabbed to place against the mesh, and those placed
    private val locFound = ArrayList<Located>()
    private var lastLocGrab = -1e9
    private var locTried = 0                            // answers had from the locators, placed or not
    private var locNext = 0                             // the next frame's id: never reused, so answers about frames from before Start again match none
    private val tapMarks = ArrayList<Marker>()      // spots tapped on the rock, in the world
    private val modelMarks = ArrayList<Vec3>()      // and on the small model, in the mesh's coordinates: they move with it
    private var wantShot = false
    private var wantAt: Double? = null    // the first frame after Take was pressed
    private var inFlight = false
    private var autoShot = false            // the photo in flight was taken by itself, not by Take
    private var shotAt = -1e9
    private var shootAt = -1.0              // the trace's clock, as the photo in flight was asked for
    private var lastTick = -1e9
    private var lastShotT = -1e9
    private var rejected = 0
    private var note = ""
    private var sensorNote = ""
    private var levelsDirty = true
    private var markers: List<Marker> = emptyList()
    private val cloud = HashMap<Long, Vec3>()       // what the tracking has found of the world, since it last lost its place
    private val past = ArrayList<Pair<Vec3, Int>>() // and before that, each with which spell of tracking found it
    private var block = 1                           // spells of tracking so far: a new one each time it was lost and came back
    private var firstSpell = 1                      // this visit's first: after a capture finished earlier's, if this carries it on
    private var earlierLog = ""
    /** The phone tracking's name for a capture carried on (reopen()), which the app goes on giving its photos; null for a new one. */
    var arBase: String? = null
        private set
    private var lostAt: Double? = null
    private var tracked = false
    private var lastRefine = 0.0
    private var refining = false
    private var lastPose: CameraPose? = null
    private var lastTracked: CameraPose? = null     // where the phone last was while tracking: what a blink is measured from
    private var lastTarget: String? = null
    private var ui = CaptureUi(phase = phase, guided = plan != null)
    /** How the capture went, as it went (EventLog): sent with it. */
    val log = EventLog()
    /** The owner's timing trace (Trace), when Settings has it on: null otherwise, and for everyone else. */
    var trace: Trace? = null
    private var phaseAt = 0.0               // the trace's clock: when the phase, and the target asked for, began
    private var target: String? = null      // the target asked for (Hint.targetId), as the trace has it
    private var targetAt = 0.0
    private var targetShots = 0; private var targetKept = 0
    private var alignFrom = -1.0            // when lining up began (GHOST first), on the trace's clock
    private var aligned = false
    private var now = 0.0                   // the last frame's time: what the screen's own actions are logged at
    private var said: Phase? = null         // what the log last had of the phase, the tracking, the hint and the words on the screen
    private var saidTracking: Boolean? = null
    private var saidHint: Pair<Hint.Kind, String?>? = null
    private var saidText = ""
    private var lastHint: Hint? = null
    private var spanFrom = -1.0             // frames since then: how many, the longest gap between two, and how many untracked
    private var spanFrames = 0
    private var spanGap = 0.0
    private var spanLost = 0
    private var lastFrameT = -1.0

    init { session.set = set.takeIf { setName != null }; session.anon = anonFromStart; session.setScope(Scope(minPrio = reach)) }
    // a capture of holds starts no stricter than relaxed: a phone held close to a hold, at arm's length round its sides,
    // isn't held as still as one pointed at a rock from a few metres (on the first real one, Take gave up 5 times in 9)
    init { if (isHolds && session.steadiness == Steadiness.STRICT) session.steadiness = Steadiness.RELAXED }
    private var askedSide: Int? = null      // the side of a hold the hint asks for now, if it asks for one
    private var placedT = -1e9              // when the tapped holds were last put by the tracked points
    private val saidHolds = HashMap<String, String>()   // each hold as the log last had it

    /** Something the app itself wants in the log (how its camera was set up, an error it caught): what, and what else of it. */
    fun event(e: String, vararg fields: Pair<String, Any?>) = log.add(now, e, *fields)

    /** A line of the owner's trace, if it's on (Trace). */
    fun trace(e: String, vararg fields: Pair<String, Any?>) { trace?.add(e, *fields) }

    /** How the mesh came to be lined up, once: by taps, or by the locator that placed frames first, and how long it took from the first look. */
    private fun traceAligned(how: String, vararg more: Pair<String, Any?>) {
        val tr = trace ?: return
        if (aligned) return
        aligned = true
        tr.add("aligned", "how" to how, "after_s" to if (alignFrom >= 0) tr.now() - alignFrom else null, "frames_grabbed" to locFrames.size,
            "frames_answered" to locTried, "taps" to session.taps.size, *more)
    }

    /** The log as it stands, a JSON line each. */
    fun logText(): String = earlierLog + log.text()

    /**
     * Carries on a capture finished earlier (Reopen), from what was saved of it: its record, tracked points and log.
     * Down is found and the rock lined up afresh, as this visit's tracking is a world of its own: its photos and
     * frames are the next spell's, under the earlier name (arBase), and its scenery is placed by the photos of the rock
     * taken in it, so CaptureSession.TIE_SHOTS are asked for before the walk round.
     */
    fun reopen(earlier: CaptureRecord, points: ByteArray?, log: String) {
        session.restore(earlier)
        val pts = points?.let { readPoints(it) } ?: emptyList()
        past += pts
        val spells = earlier.shots.mapNotNull { it.blob.ar?.s } + earlier.scenery.map { it.ar.s } + earlier.marked.mapNotNull { it.s }
        block = ((spells.map { spellNumber(it) } + pts.map { it.second }).maxOrNull() ?: 0) + 1
        firstSpell = block
        turnSpell = block
        arBase = spells.firstOrNull()?.substringBefore('.')
        earlierLog = log.let { if (it.isEmpty() || it.endsWith("\n")) it else it + "\n" }
        event("reopen", "photos" to session.shotCount, "scenery" to session.sceneryCount, "spell" to block)
    }

    /** Photos of the rock still wanted in this visit before its scenery can be placed (0 but for a capture carried on). */
    val tieLeft: Int get() = if (firstSpell == 1) 0 else kotlin.math.max(0, CaptureSession.TIE_SHOTS - session.keptInSpell(block))

    /** The answer to "photograph the holds others marked privately too?" (CaptureUi.askMore): asked once. */
    fun more(yes: Boolean) { event("more", "yes" to yes); askedMore = true; if (yes) { session.anon = true; session.setScope(Scope(minPrio = reach)); levelsDirty = true } }

    // ---- from the screen ---------------------------------------------------------------------------------------------
    /**
     * Starts the walk round for the scenery, from taking photos: round the rock's middle (the mesh lined up, or the one
     * tapped). Returns why it can't, or null.
     */
    fun startScenery(): String? {
        if (!sceneryOn) return if (isHolds) "A capture of holds has no scenery." else "Scenery is off for gym captures: Settings can turn it on."
        if (phase != Phase.CAPTURE) return "Start taking photos first."
        tieLeft.takeIf { it > 0 }?.let { return "$it more photo${if (it == 1) "" else "s"} of the rock first: they place this visit's scenery" }
        val w = walk ?: run {
            val fit = session.fit; val g = guide; val orb = session.orbit
            when {
                fit != null && g != null -> {
                    val (lo, hi) = g.bounds()
                    SceneryWalk(fit.apply((lo + hi) / 2.0), kotlin.math.hypot(hi.x - lo.x, hi.z - lo.z) / 2 * fit.scale)
                }
                orb != null -> SceneryWalk(orb.centre, orb.rockM() ?: ORBIT_ROCK_M)
                else -> return "Line the mesh up with the rock first."
            }
        }
        w.dropAsked(); sceneryT = -1e9
        walk = w; phase = Phase.SCENERY; note = ""
        event("scenery_start", "ring_m" to w.ringM, "rock_m" to w.rockM, "frames" to w.frames)
        return null
    }

    /** Back to taking photos of the rock (never for the scenery alone, which has none to take). */
    fun endScenery() { if (phase == Phase.SCENERY && !splat) { event("scenery_end", "frames" to walk?.frames, "done" to walk?.done); phase = Phase.CAPTURE; levelsDirty = true } }

    /**
     * The scenery alone's walk taken further out (wider) or nearer in, by WALK_RESIZE, before its middle is tapped or
     * while it's walked: its frames so far stay counted, as its sectors go by bearing from the middle. Whether it changed
     * (not nearer than SceneryWalk.RING_LEAST_M, nor further than RING_MOST_M).
     */
    fun resizeWalk(wider: Boolean): Boolean {
        if (!splat || (phase != Phase.CENTRE && phase != Phase.SCENERY)) return false
        val next = (splatRockM * if (wider) WALK_RESIZE else 1 / WALK_RESIZE)
            .coerceIn(SceneryWalk.RING_LEAST_M / 2.5, SceneryWalk.RING_MOST_M / 2.5)
        if (kotlin.math.abs(next - splatRockM) < 1e-9) return false
        splatRockM = next
        walk?.let { w -> w.resize(next); session.splatMiddle?.let { it.rockM = w.rockM; it.ringM = w.ringM } }
        event("walk_resize", "wider" to wider, "rock_m" to next, "ring_m" to SceneryWalk.ringFor(next))
        return true
    }
    private var splatRockM = ORBIT_ROCK_M       // how far the scenery alone's middle is taken to reach: its walk goes a few times that out

    /**
     * The frame FlowOut.grab asked for, as stored (`pose` turned by `turnedDeg`, as a photo's is). Returns its record,
     * whose name is the file to write it to in the capture's scenery/; noGrab() if it couldn't be had.
     */
    fun scenery(kind: String, pose: CameraPose, t: Double, arSession: String, turnedDeg: Int, stats: ImageStats?, gyroRadS: Double, exposureS: Double): SceneryShot {
        grabbing = false
        val blur = sceneryBlurPx(gyroRadS, exposureS, pose.lens.fx)
        val hand = kind == "walk" && grabHand
        if (kind == "pano") pano.add(pose) else walk?.add(pose, t, blur, hand)
        if (kind == "walk") sceneryT = t
        val shot = session.sceneryShot(kind, pose, t, spell(arSession), turnedDeg, stats, blur, hand)
        event("scenery", "kind" to kind, "name" to shot.name, "sharp" to stats?.sharp, "blur_px" to shot.blurPx, "out" to walk?.outward(pose),
            "why" to walk?.why?.takeIf { kind == "walk" })
        return shot
    }

    fun noGrab(why: String? = null) { grabbing = false; if (why != null) event("no_grab", "why" to why) }

    /** Goes on without the turn on the spot: down is then as the phone's tracking has it. Ask first (skipWarning()). */
    fun skipLevel() {
        if (phase != Phase.LEVEL) return
        val (own, from) = ownDown()
        event("level_skipped", "filled" to turn.filled, "own_deg" to own, "own_from" to from, "limit_deg" to levelLimit, *turn.diagnose(LevelTurn.CHECK_LEAST).fields())
        phase = returnTo ?: afterLevel; returnTo = null; note = ""
    }

    /** What going on without the turn costs, for a prompt to confirm it before skipLevel(). */
    fun skipWarning(): String {
        val (own, from) = ownDown()
        return "Without the turn, down is the phone's own, likely about ${hundredths(own)}° off ($from). " +
            "With the turn, at the agreement asked for now, it's likely within ${hundredths(LevelTurn.ERROR_PER_SPREAD * levelLimit)}°. " +
            "A wall's steepness in the mesh is off by as much. Go on without it?"
    }

    /**
     * How far off the phone's own down likely is, and what says so: this turn's directions read so far, if enough
     * agree; else this phone's earlier turns; else a guess.
     */
    fun ownDown(): Pair<Double, String> {
        val d = turn.diagnose(LevelTurn.CHECK_LEAST)
        if (d.why == null && d.tiltDeg != null && (d.spreadDeg ?: 99.0) <= levelLimit) return d.tiltDeg to "by this turn's ${d.sectors} directions so far"
        if (tilts.isNotEmpty()) return tilts.sorted()[tilts.size / 2] to "this phone's last ${if (tilts.size == 1) "turn" else "${tilts.size} turns"}"
        return OWN_GUESS_DEG to "a guess: three Pixel 6 captures' photos put it at 0.3 to 0.4°, other phones untried"
    }

    /** Whether asking the directions to agree within `limitDeg` likely gives a better down than the phone's own. */
    fun helps(limitDeg: Double): Boolean = LevelTurn.ERROR_PER_SPREAD * limitDeg < ownDown().first

    /**
     * Asks the turn's directions to agree less closely: easier to finish, down less sure. Not so loosely that the turn
     * would likely be no better than the phone's own down: that's refused, saying why. Returns the limit then.
     */
    fun looser(): Double {
        val next = LEVEL_LIMITS.firstOrNull { it > levelLimit } ?: return levelLimit
        if (!helps(next)) {
            val (own, from) = ownDown()
            event("level_limit_refused", "deg" to next, "expected_deg" to LevelTurn.ERROR_PER_SPREAD * next, "own_deg" to own)
            note = "Not looser: at ${hundredths(next)}° down would likely be within ${hundredths(LevelTurn.ERROR_PER_SPREAD * next)}°, " +
                "no better than the phone's own (about ${hundredths(own)}° off, $from). Skip the turn instead, if it can't be held steadier."
            return levelLimit
        }
        return setLimit(next)
    }

    /** Asks them to agree more closely. Returns the new limit. */
    fun stricter(): Double = setLimit(LEVEL_LIMITS.lastOrNull { it < levelLimit } ?: levelLimit)

    private fun setLimit(deg: Double): Double {
        if (deg != levelLimit) {
            levelLimit = deg; levelChecked = -1
            event("level_limit", "deg" to deg, "expected_deg" to LevelTurn.ERROR_PER_SPREAD * deg)
            val (own, from) = ownDown()
            note = limitText(deg, own, from)
            onSettings?.invoke(levelLimit, ownTilts)
        }
        return levelLimit
    }

    /**
     * Does the turn on the spot again, in the tracking's world as it is now (after it lost its place, the earlier
     * turn's down doesn't hold here), then goes back to what was being done.
     */
    fun turnAgain() {
        event("turn_again", "phase" to phase.name, "spell" to block)
        if (phase == Phase.LEVEL) return
        returnTo = phase; phase = Phase.LEVEL
        turn = LevelTurn(); turnSpell = block; levelChecked = -1; agree = null; levelNote = false
        downNote = ""; turnAgainAsked = false; note = ""
    }

    /** Leaves the note of what became of down (CaptureUi.downNote) and the offer of a turn again. */
    fun dismissDownNote() { event("down_note_dismissed", "turn_again" to turnAgainAsked); downNote = ""; turnAgainAsked = false }
    /** Takes a photo once the phone holds still enough for it: at once if it already is, else within the next WAIT_S. */
    /** Takes a photo now, once the phone's still enough; on the walk round for the scenery, a frame of that (SceneryWalk.askNow()). */
    fun shutter() {
        val w = walk
        if (phase == Phase.SCENERY && w != null) { event("shutter", "waiting" to w.asked, "scenery" to true); note = ""; w.askNow(nowT); return }
        event("shutter", "waiting" to wantShot); if (!wantShot) { wantShot = true; wantAt = null }
    }
    fun setAuto(on: Boolean) { event("auto", "on" to on); session.auto = on }

    /** How still the phone has to be for a photo, from now on: Strict as it starts, unless the app was left on another. */
    fun setSteadiness(to: Steadiness) { event("steadiness", "to" to to.key); session.steadiness = to }

    /** How fast the phone is moving as of the last frame: for a photo's ShotIn.speedMS, read as the picture is taken. */
    fun speedNow(): Double = session.speedNow
    fun skip() { event("skip", "target" to session.currentTarget); session.skipCurrent("skipped on the phone"); levelsDirty = true }
    fun toggleMarking() { marking = !marking; gymTap = null; event("marking", "on" to marking) }
    private var lastMark: String? = null        // the hold last marked, and when: Undo mark takes it back for UNDO_MARK_S
    private var lastMarkT = 0.0
    private var nowT = 0.0
    /** Takes back the hold just marked (one tapped by mistake is easily marked: the button is beside Take). */
    fun unmark() {
        val id = lastMark ?: return
        lastMark = null
        val done = session.unmark(id)
        event("unmark", "id" to id, "done" to done)
        if (done) { levelsDirty = true; note = "Mark taken back" }
    }

    /** The next tap adds a hold of the gym climb's colour ("add"), or leaves out a hold found that isn't of it ("drop"); pressed again, neither. */
    fun gymTap(mode: String) { gymTap = if (gymTap == mode) null else mode; marking = false; event("gym_tap", "mode" to gymTap) }
    /** Takes the climb's colour more widely (more holds count as it) or more narrowly. */
    fun gymWider() = gymChanged("gym_wider", gym?.widen())
    fun gymNarrower() = gymChanged("gym_narrower", gym?.narrow())
    /** Which finder's patches count: "colour" or "model" (Gym.FINDER_*). */
    fun gymFinder(f: String) { val g = gym ?: return; g.useFinder(f); gymChanged("gym_finder", true, "finder" to f) }

    /** The gym climb's holds found and not yet checked, each with where it came from and where it's seen best. */
    fun gymToCheck(): List<ReviewHold> = gym?.let { g -> g.unchecked.sortedByDescending { it.photos }.map { ReviewHold(it.id, true, g.how(it), g.view(it)) } } ?: emptyList()

    /** Says the holds found `ids` (null: all those unchecked) are the climb's, to be asked for close up; `reject` those not (kept: null, all the others). */
    fun gymCheck(keep: Collection<String>?, reject: Collection<String>?) {
        val g = gym ?: return
        val was = g.unchecked.size
        if (keep == null || keep.isNotEmpty()) g.keep(keep)
        val out = if (reject == null || reject.isNotEmpty()) g.reject(reject) else 0
        session.syncGym(); levelsDirty = true
        event("gym_check", "unchecked" to was, "kept" to (keep?.size ?: (was - out)), "rejected" to out, "holds" to g.holds.count { it.ok })
        note = "${holdsSaid(g.holds.count { it.ok })} kept" + if (out > 0) ", $out left out" else ""
    }

    /** "3 yellow holds", or "3 holds" where every colour counts. */
    private fun holdsSaid(n: Int): String = "$n ${gym?.takeIf { !it.all }?.colour?.name?.plus(" ") ?: ""}hold${if (n == 1) "" else "s"}"

    /**
     * The gym's library, as the app got it for where the phone is (or kept from before, with no signal): each hold found
     * is looked up in it from then on. `name`: the gym's. Null: there's none.
     */
    fun gymLibrary(lib: HoldLibrary?, name: String = "") {
        val g = gym ?: return
        g.library = lib; gymName = name
        session.syncGym(); levelsDirty = true
        event("gym_library", "gym" to lib?.pack?.gym, "holds" to lib?.size, "full" to lib?.full, "known_here" to g.holds.count { it.known != null })
        if (lib != null && phase == Phase.CAPTURE) note = "${name.ifEmpty { "This gym" }}'s library has ${lib.size} hold${if (lib.size == 1) "" else "s"}, ${lib.full} known all round"
    }

    /**
     * In a capture of holds: the holds in the photos are found by themselves too (grey rings, to check and keep), or
     * only those tapped count. Off as it comes, as close to one hold the finders make many of it.
     */
    fun gymOthers(on: Boolean) {
        val g = gym ?: return
        g.others = on
        session.syncGym(); levelsDirty = true
        event("gym_others", "on" to on, "holds" to g.holds.size, "unchecked" to g.unchecked.size)
        note = if (on) "Other holds in the photos are found too (grey rings): Check them keeps those to photograph. From close, one hold's parts can each be found as a hold"
            else "Only the holds you tap are photographed"
        logHolds()
    }

    /** Only holds new to the gym's library are asked for (from every side), the rest left; or every hold, as without a library. `quiet`: without saying so. */
    fun gymNewOnly(on: Boolean, quiet: Boolean = false) {
        val g = gym ?: return
        g.newOnly = on
        session.syncGym(); levelsDirty = true
        val known = g.holds.count { it.ok && it.known != null }
        event("gym_new_only", "on" to on, "library" to g.library?.size, "known" to known, "holds" to g.holds.count { it.ok })
        if (quiet) return       // as the app had it from the capture before: nothing was pressed
        note = if (!on) "Every hold found is asked for again" else if (g.library == null) "The phone has no library of this gym's holds (none yet, or no signal when the capture began): every hold counts as new"
            else "Holds the library knows are left ($known so far, drawn faint); new ones are ringed in magenta and asked for from every side. " +
                "The phone goes by colour and size alone: the server tells them apart by shape once this is meshed"
    }

    private fun gymChanged(e: String, changed: Boolean?, vararg more: Pair<String, Any?>) {
        val g = gym ?: return
        if (changed != true) { note = "It can't go any ${if (e == "gym_wider") "wider" else "narrower"}"; return }
        session.syncGym(); levelsDirty = true
        event(e, "tolerance" to g.colour?.tolerance, "holds" to g.holds.size, *more)
        note = "${holdsSaid(g.holds.size)} found so far"
    }

    /** Where a ray from the phone lands in a picture seen by `pose`: (u, v), or null if behind it. */
    private fun pixel(pose: CameraPose, from: Vec3, along: Vec3): Pair<Double, Double>? = pose.project(from + along * 2.0)?.let { it.u to it.v }
    /** What counts, round to the next: the whole rock, its climbs, and (for a set of beta) only its holds. */
    fun toggleWide() { event("reach", "from" to reach); reach = if (reach >= (if (setName != null) 3 else 2)) 1 else reach + 1; session.setScope(Scope(minPrio = reach)); levelsDirty = true }
    /** The next photo taken is one with a bank card flat on the rock beside the hold: its size, to a fraction of a millimetre. */
    fun toggleCard() { cardNext = !cardNext; event("card", "on" to cardNext) }
    fun turnGhost(degrees: Double) { event("ghost_turn", "deg" to degrees); ghostTurn += degrees * PI / 180; orbitGhost(degrees, 0.0) }
    fun bringGhost() { event("ghost_bring"); ghost = null }

    /** Whether the small model is on the screen, for drags and pinches to move it (orbitGhost(), zoomGhost(), panGhost()). */
    val modelShown: Boolean get() = ghost != null && (phase == Phase.GHOST || phase == Phase.ROCK)
    private val shownGhost: Similarity? get() = if (modelShown) ghost else null

    /** The small model's middle, in the world. */
    private fun ghostMiddle(g: Similarity): Vec3 = guide!!.bounds().let { (lo, hi) -> g.apply((lo + hi) / 2.0) }

    /** Where a ray meets the plane through the small model's middle that faces the camera (null: it doesn't, ahead). */
    private fun onGhostPlane(g: Similarity, from: Vec3, along: Vec3): Vec3? {
        val n = lastPose?.forward ?: along
        val d = along dot n
        if (d < 1e-6) return null
        val t = ((ghostMiddle(g) - from) dot n) / d
        return if (t > 0) from + along * t else null
    }

    /**
     * Turns the small model about its middle as a finger dragged across it would, as the site's viewer turns a mesh:
     * yawDeg about up (a drag sideways), pitchDeg about the camera's sideways axis (a drag up or down).
     */
    fun orbitGhost(yawDeg: Double, pitchDeg: Double) {
        val g = shownGhost ?: return
        val c = ghostMiddle(g)
        var q = Quat.yaw(yawDeg * PI / 180)
        val side = lastPose?.rot?.rotate(Vec3(1.0, 0.0, 0.0))
        if (side != null && pitchDeg != 0.0) q = Quat.axisAngle(side, pitchDeg * PI / 180) * q
        ghost = Similarity(g.scale, (q * g.rot).unit(), q.rotate(g.shift - c) + c)
    }

    /**
     * Makes the small model bigger (factor > 1) or smaller about the spot of it under a pinch (the ray from, along: the
     * middle of the fingers), or where that ray meets its middle's depth if it misses, as the site's viewer zooms to the
     * pointer.
     */
    fun zoomGhost(factor: Double, from: Vec3, along: Vec3) {
        val g = shownGhost ?: return; val mesh = guide ?: return
        val k = (g.scale * factor).coerceIn(ghostScale * ZOOM_LEAST, ghostScale * ZOOM_MOST) / g.scale
        if (k == 1.0) return
        val inv = g.inverse()
        val hit = mesh.raycast(inv.apply(from), inv.dir(along).unit())?.let { g.apply(inv.apply(from) + inv.dir(along).unit() * it) }
        val pivot = hit ?: onGhostPlane(g, from, along) ?: ghostMiddle(g)
        ghost = Similarity(g.scale * k, g.rot, pivot + (g.shift - pivot) * k)
    }

    /** Moves the small model as two fingers drag it: what was under the ray from, was, is under from, now, at its middle's depth. */
    fun panGhost(from: Vec3, was: Vec3, now: Vec3) {
        val g = shownGhost ?: return
        val a = onGhostPlane(g, from, was) ?: return; val b = onGhostPlane(g, from, now) ?: return
        ghost = g.copy(shift = g.shift + (b - a))
    }
    fun confirmFit() { if (phase == Phase.CONFIRM) { trace("fit_confirmed", "taps" to session.taps.size); event("fit_confirmed", "taps" to session.taps.size, "refined_rms_m" to session.refined?.rmsM); phase = Phase.CAPTURE; levelsDirty = true; note = "" } }
    fun restartAlign() {
        if (plan == null) return
        event("align_restart", "phase" to phase.name); session.clearTaps(); tapMarks.clear(); modelMarks.clear(); meshTap = null; ghost = null; phase = Phase.GHOST; note = ""
        locFrames.clear(); locFound.clear(); locTried = 0; lastLocGrab = -1e9
        locSeen = null; locDraw = null; locResult = null; locDepth.clear()
        trace("align_restart"); aligned = false; alignFrom = trace?.now() ?: -1.0
    }

    /**
     * The frame FlowOut.grab "locate" asked for: its grey picture (as the tracking has it, not turned upright) and its
     * camera then. Returns it, for the app to hand to its Locators (off this thread), and their answers to located().
     */
    fun locateFrame(grey: ByteArray, w: Int, h: Int, pose: CameraPose): LocateFrame {
        grabbing = false
        val f = LocateFrame(locNext++, grey, w, h, CameraPose(pose.centre, pose.rot, pose.lens.scaledTo(w, h)))
        locFrames.add(f)
        event("locate_frame", "id" to f.id, "size" to "${w}x$h")
        if (seeLocate) {
            val far = cloud.values.mapNotNull { p -> f.world.project(p)?.takeIf { it.u >= 0 && it.u < w && it.v >= 0 && it.v < h && it.depth in 0.2..30.0 }?.depth }.sorted()
            if (far.size >= SEEN_DEPTH_LEAST) locDepth[f.id] = far[far.size / 2]
        }
        return f
    }

    /** What a Locator made of a frame from locateFrame(), feature by feature (the owner's view of lining up): the last is shown. */
    fun locateSeen(seen: LocateSeen) {
        if (!seeLocate || locFrames.none { it.id == seen.id }) return
        locSeen = seen; locDraw = null
    }

    private fun locateUi(): LocateUi? {
        if (!seeLocate || !canLocate || (phase != Phase.GHOST && phase != Phase.ROCK && phase != Phase.CONFIRM)) return null
        val s = locSeen
        val r = locResult
        val all = LocateUi(tried = locFrames.size, placedViews = locFound.map { it.id }.toSet().size, linedUp = r?.fit != null, why = r?.why ?: "")
        return if (s == null) all else all.copy(view = locFrames.indexOfFirst { it.id == s.id } + 1, by = s.by, features = s.features, matched = s.matches,
            agreeing = s.agreeing, placed = s.placed)
    }

    /**
     * The last view's features, to draw. fit: the mesh's fit, once it's lined up (the small model's points matched to
     * nothing are left out then, as those on the rock's far side would show through it).
     */
    private fun seenDraw(fit: Similarity?): SeenDraw? {
        val s = locSeen?.takeIf { seeLocate } ?: return null
        locDraw?.let { if (locDrawFit === fit) return it }
        val f = locFrames.firstOrNull { it.id == s.id } ?: return null
        val cam = f.world; val l = s.lens
        val far = locDepth[s.id] ?: SEEN_DEPTH_M
        val live = ArrayList<Float>(); val liveKind = ArrayList<Byte>(); val model = ArrayList<Float>(); val modelKind = ArrayList<Byte>()
        fun live(u: Float, v: Float, depth: Double, kind: Int) {
            val p = cam.centre + cam.rot.rotate(Vec3((u - l.cx) / l.fx, (v - l.cy) / l.fy, 1.0)) * depth
            live.add(p.x.toFloat()); live.add(p.y.toFloat()); live.add(p.z.toFloat()); liveKind.add(kind.toByte())
        }
        for (i in 0 until s.rest.size / 2) live(s.rest[2 * i], s.rest[2 * i + 1], far, SEEN_REST)
        if (fit == null) for (i in 0 until s.model.size / 3) { model.add(s.model[3 * i]); model.add(s.model[3 * i + 1]); model.add(s.model[3 * i + 2]); modelKind.add(SEEN_REST.toByte()) }
        for (kind in listOf(SEEN_MATCHED, SEEN_AGREE)) for (i in s.agree.indices) {
            if (s.agree[i] != (kind == SEEN_AGREE)) continue
            val x = s.matched[5 * i + 2]; val y = s.matched[5 * i + 3]; val z = s.matched[5 * i + 4]
            val depth = fit?.let { cam.project(it.apply(Vec3(x.toDouble(), y.toDouble(), z.toDouble())))?.depth?.takeIf { d -> d in 0.2..30.0 } } ?: far
            live(s.matched[5 * i], s.matched[5 * i + 1], depth, kind)
            model.add(x); model.add(y); model.add(z); modelKind.add(kind.toByte())
        }
        return SeenDraw(live.toFloatArray(), liveKind.toByteArray(), model.toFloatArray(), modelKind.toByteArray(), s.agree.size, ++locDrawn)
            .also { locDraw = it; locDrawFit = fit }
    }

    /** The lines between a view's matched features and their points of the mesh, drawn by `guide`, if they're near enough now (seenLinesWithin). */
    private fun seenLines(d: SeenDraw?, guide: Similarity?, pose: CameraPose): SeenLines? {
        if (d == null || guide == null || d.pairs == 0 || seenLinesWithin <= 0) return null
        val n = d.pairs; val l0 = d.liveKind.size - n; val m0 = d.modelKind.size - n
        val ends = FloatArray(6 * n)
        val apart = DoubleArray(n)
        val side = minOf(pose.lens.w, pose.lens.h).toDouble()
        var agreeing = 0
        for (i in 0 until n) {
            val a = Vec3(d.live[3 * (l0 + i)].toDouble(), d.live[3 * (l0 + i) + 1].toDouble(), d.live[3 * (l0 + i) + 2].toDouble())
            val b = guide.apply(Vec3(d.model[3 * (m0 + i)].toDouble(), d.model[3 * (m0 + i) + 1].toDouble(), d.model[3 * (m0 + i) + 2].toDouble()))
            ends[6 * i] = a.x.toFloat(); ends[6 * i + 1] = a.y.toFloat(); ends[6 * i + 2] = a.z.toFloat()
            ends[6 * i + 3] = b.x.toFloat(); ends[6 * i + 4] = b.y.toFloat(); ends[6 * i + 5] = b.z.toFloat()
            val pa = pose.project(a); val pb = pose.project(b)
            apart[i] = if (pa == null || pb == null) Double.POSITIVE_INFINITY else kotlin.math.hypot(pa.u - pb.u, pa.v - pb.v) / side
            if (d.liveKind[l0 + i].toInt() == SEEN_AGREE) agreeing++
        }
        val by = (if (agreeing >= SEEN_LINES_LEAST) apart.filterIndexed { i, _ -> d.liveKind[l0 + i].toInt() == SEEN_AGREE } else apart.toList()).sorted()
        if (by[by.size / 2] > seenLinesWithin) return null
        return SeenLines(ends, d.liveKind.copyOfRange(l0, l0 + n))
    }

    /**
     * What a Locator made of frames from locateFrame(): those it placed (none, if it placed none). Lines the mesh up
     * once Locate.fromLocated() trusts what's been placed so far, unless it was lined up by hand meanwhile.
     */
    fun located(found: List<Located>, by: String, frames: Int = 1) {
        locTried += frames
        locFound.addAll(found)
        for (l in found) trace("placed", "by" to by, "id" to l.id, "mesh" to said(l.mesh), "world" to locFrames.firstOrNull { it.id == l.id }?.world?.let(::said))
        val known = plan?.frame?.takeIf { !it.scaleGuessed }
        val r = Locate.fromLocated(locFound, locFrames, known?.metresPerUnit, known?.scaleSd)
        locResult = r
        event("located", "by" to by, "placed" to found.size, "inliers" to found.map { it.inliers }, "rms_px" to found.map { kotlin.math.round(it.rmsPx * 10) / 10 },
            "fit" to (r.fit != null), "frames" to r.frames, "turn_spread_deg" to r.turnSpreadDeg, "centre_off_m" to r.centreOffM, "scale_from" to r.scaleFrom, "why" to r.why)
        trace("located", "by" to by, "placed" to found.size, "fit" to (r.fit != null), "frames" to r.frames, "why" to r.why.ifEmpty { null },
            "phase" to phase.name, "in_use" to (r.fit != null && (phase == Phase.GHOST || phase == Phase.ROCK)))
        val fit = r.fit ?: return
        if (phase != Phase.GHOST && phase != Phase.ROCK) return
        traceAligned("located", "by" to by, "frames" to r.frames, "scale_from" to r.scaleFrom)
        session.located(fit)
        trace("located_fit", "fit" to said(fit), "turn_spread_deg" to r.turnSpreadDeg, "centre_off_m" to r.centreOffM)
        tapMarks.clear(); modelMarks.clear(); meshTap = null
        phase = Phase.CONFIRM; levelsDirty = true
        note = "Lined up by itself, from ${r.frames} view${if (r.frames == 1) "" else "s"} matched to the mesh's photos" + if (by == "server") " (on the server)." else "."
    }

    /** Whether to grab a frame to place against the mesh now: every LOCATE_EVERY_S while steady, from a new view, up to LOCATE_MOST. */
    private fun wantsLocate(pose: CameraPose, tracking: Boolean, t: Double, steady: Boolean): Boolean {
        if (!canLocate || grabbing || !tracking || !steady || t - lastLocGrab < LOCATE_EVERY_S || locFrames.size >= (if (locateTest) LOCATE_TEST_MOST else LOCATE_MOST)) return false
        val f = locFrames.lastOrNull()?.world
        if (f != null && f.centre.distance(pose.centre) < LOCATE_MOVED_M && angleDeg(f.forward, pose.forward) < LOCATE_TURNED_DEG) return false
        lastLocGrab = t
        return true
    }
    fun addSpot() { if (phase == Phase.CONFIRM) { event("align_add_spot"); phase = Phase.GHOST; ghost = null; note = "" } }

    /** Holds for the library: the side of the hold now asked for can't be had. */
    fun blockSide() {
        if (session.orbit?.spotsOnly != true) return
        val side = askedSide
        val dropped = session.dropSide(side)
        event("drop_side", "target" to session.currentTarget, "side" to side?.let { Coverage.SIDE_NAMES[it] }, "dropped" to (dropped != null))
        note = if (dropped != null) "Left out: this hold from $dropped" else "Nothing to leave out: no side of a hold is being asked for now (or it's the only one left: Skip this leaves the hold)"
        levelsDirty = true; logHolds()
    }

    /** Something went wrong the person should know of (a photo that couldn't be saved). */
    fun say(what: String) { event("error", "what" to what); note = what }

    /**
     * A tap on the screen.
     *
     * @param from, along the ray the tapped point looks along, in the world (along a unit vector).
     * @param hit where the phone's tracking says that ray meets the real world, or null if it can't say; asked only
     *   when the tap is one on the rock.
     * @param picture the camera's picture as the tap saw it (Picture, upright as a photo is stored, with the camera as
     *   that picture has it), or null if it can't be had; asked only for a tap on a gym climb's hold.
     */
    fun tap(from: Vec3, along: Vec3, picture: (() -> Pair<Picture, CameraPose>?)? = null, hit: () -> Vec3?) {
        when (phase) {
            Phase.GHOST -> {
                val g = ghost ?: return; val mesh = guide ?: return
                val inv = g.inverse()
                val o = inv.apply(from); val d = inv.dir(along).unit()
                val t = mesh.raycast(o, d)
                if (t == null) { event("tap_model", "hit" to false); trace("tap_model", "hit" to false); note = "That tap missed the model."; return }
                trace("tap_model", "hit" to true)
                event("tap_model", "hit" to true)
                val spot = o + d * t
                meshTap = spot
                modelMarks.add(spot)
                phase = Phase.ROCK; note = ""
            }
            Phase.ROCK -> {
                val spot = meshTap ?: return
                val world = hit()
                if (world == null) { event("tap_rock", "hit" to false); note = "The phone hasn't made out the rock there yet: move a little and tap again."; return }
                tapMarks.add(Marker("w${tapMarks.size}", world, 0.05, Coverage.LEVEL_DONE, ALIGN, false))
                val fit = session.tap(spot, world)
                event("tap_rock", "hit" to true, "pairs" to session.taps.size, "fit" to (fit != null), "scale" to fit?.scale, "tilt_deg" to fit?.tiltDeg,
                    "scale_vs_server" to session.scaleAgainstServer())
                note = ""
                trace("tap_rock", "pairs" to session.taps.size, "fit" to (fit != null))
                if (fit != null) traceAligned("taps")
                phase = if (fit != null) { tapMarks.clear(); modelMarks.clear(); levelsDirty = true; Phase.CONFIRM } else {
                    if (session.taps.size >= 2) note = "Those are too nearly one above the other to tell which way it's turned."
                    Phase.GHOST
                }
            }
            Phase.CENTRE -> {
                if (sweep != null) return       // framed, not tapped
                val world = hit()
                if (world == null) note = "The phone hasn't made out the rock there yet: move a little and tap again."
                else if (gym != null) {
                    val t0 = kotlin.time.TimeSource.Monotonic.markNow()
                    val pic = picture?.invoke()
                    val pictureMs = Trace.ms(t0); val t1 = kotlin.time.TimeSource.Monotonic.markNow()
                    val got = pic?.let { (p, pose) -> pixel(pose, from, along)?.let { (u, v) -> gym.pick(p, pose, u, v, world, block, add = false) } }
                    trace("gym_pick", "found" to (got != null), "picture" to (pic != null), "picture_ms" to pictureMs, "pick_ms" to Trace.ms(t1), "holds" to gym.holds.size)
                    event("gym_pick", "found" to (got != null), "picture" to (pic != null), "name" to gym.colour?.name, "lab" to got?.let { listOf(it.l, it.a, it.b) }, "holds" to gym.holds.size)
                    if (got == null) { note = if (pic == null) "The camera's picture couldn't be read: tap again." else if (gym.all) "No hold made out there: tap right on one." else "No colour to go by there: tap right on a hold of the climb."; return }
                    session.startOrbit(if (gym.all) gym.holds.firstOrNull()?.p ?: world else world)
                    if (!gym.all) session.orbit!!.blockBehind(from)
                    session.syncGym()
                    phase = Phase.CAPTURE; levelsDirty = true; logHolds()
                    note = if (gym.all) "That hold is asked for close up, from each side in turn; photos take themselves on the way in and round it. " +
                        "Add a hold, then a tap, adds another. Can't get that side leaves out a side that's blocked."
                        else "The climb's holds are ${gym.colour!!.name}: those of its colour are found in each photo, then asked for close up. " +
                        "Other climbs' holds of this colour nearby are found too: Not part of it, then tap one, leaves it out."
                }
                else if (splat) {      // the scenery alone: its walk round, at once, as far out as it was if this is a tap again
                    val w = SceneryWalk(world, splatRockM, SPLAT_MIDDLE)
                    walk = w; sceneryT = -1e9; session.splatMiddle = SplatMiddle(world, block, w.rockM, w.ringM)
                    phase = Phase.SCENERY; note = ""; levelsDirty = true
                    event("scenery_start", "ring_m" to w.ringM, "rock_m" to w.rockM, "frames" to w.frames, "splat" to true, "spell" to block)
                }
                else { session.startOrbit(world); phase = Phase.CAPTURE; note = ""; levelsDirty = true }
            }
            Phase.CAPTURE -> if (gym != null && gymTap == "add") {
                val t0 = kotlin.time.TimeSource.Monotonic.markNow()
                val pic = picture?.invoke()
                val world = hit()
                val pictureMs = Trace.ms(t0); val t1 = kotlin.time.TimeSource.Monotonic.markNow()
                val got = pic?.let { (p, pose) -> pixel(pose, from, along)?.let { (u, v) -> gym.pick(p, pose, u, v, world, block, add = true) } }
                trace("gym_add", "found" to (got != null), "hit" to (world != null), "picture_hit_ms" to pictureMs, "pick_ms" to Trace.ms(t1), "holds" to gym.holds.size)
                event("gym_add", "found" to (got != null), "hit" to (world != null), "lab" to got?.let { listOf(it.l, it.a, it.b) }, "holds" to gym.holds.size)
                if (got == null) { note = if (pic == null) "The camera's picture couldn't be read: tap again." else "No colour to go by there: tap right on a hold."; return }
                gymTap = null; session.syncGym(); levelsDirty = true
                note = "Added. ${holdsSaid(gym.holds.size)} found so far"
            } else if (gym != null && gymTap == "drop") {
                val id = gym.drop(from, along)
                event("gym_drop", "id" to id, "holds" to gym.holds.size); trace("gym_drop", "id" to id, "holds" to gym.holds.size)
                if (id == null) { note = "No hold found near there: tap on one of the rings."; return }
                gymTap = null; session.syncGym(); levelsDirty = true
                note = if (gym.all) "Left out: it isn't asked for, nor sent" else "Left out: it isn't asked for, nor sent as one of the climb's"
            } else if (marking) {
                val world = hit()
                if (world == null) note = "The phone hasn't made out the rock there yet: move a little and tap again."
                else {
                    val id = session.markHold(world, block)
                    event("mark", "id" to id)
                    marking = false; levelsDirty = true
                    if (id != null) { lastMark = id; lastMarkT = nowT }
                    note = if (id == null) "" else "Marked a hold: once meshed, it's in a set of beta of yours. Undo mark takes it back"
                }
            }
            else -> {}
        }
    }

    /**
     * A gym capture with no tapping, before it starts: what the picture frames now is drawn, cell by cell, and once
     * the phone has held still on it for Sweep.STEADY_S, it's what's photographed.
     */
    private fun framing(pose: CameraPose, gyroRadS: Double, t: Double, base: CaptureUi): FlowOut {
        val what = if (sweep == Sweep.CLIMB) "the whole climb" else "the section of wall"
        if (t - framedT >= FRAME_EVERY_S) { framedT = t; framed = Sweep.section(pose, cloud.values) }
        val f = framed
        val still = gyroRadS <= Sweep.STEADY_RAD_S
        stillSince = if (!still) null else stillSince ?: t
        val text = when {
            f == null -> "Step back until $what fills the picture, and move the phone slowly from side to side: the phone is finding the wall"
            f.tooBig -> "That's more wall than one capture takes (${metres(f.widthM)} by ${metres(f.heightM)}): step closer, so that less of it fills the picture"
            else -> "${what.replaceFirstChar { it.uppercase() }}, ${metres(f.widthM)} across and ${metres(f.heightM)} up, as ringed: hold still to start. " +
                "To take another part, point the phone there and move it slowly till the rings are on it"
        }
        if (f != null && !f.tooBig && stillSince?.let { t - it >= Sweep.STEADY_S } == true) {
            session.startSweep(sweep!!, f, pose.centre.y - Sweep.PHONE_Y_M, pose.lens.fx)
            event("sweep", "kind" to sweep, "cells" to f.cells.size, "width_m" to f.widthM, "height_m" to f.heightM, "on_plane" to f.onPlane, "normal" to f.normal.toList())
            trace("sweep", "kind" to sweep, "cells" to f.cells.size)
            phase = Phase.CAPTURE; levelsDirty = true; framed = null
            note = "Each part of it is asked for from ${Sweep.VIEWS} directions, about ${Units.aMetre()} off: walk along it, and photos take themselves. " +
                "Parts too high to reach are asked for from below, as close as a phone held up can get."
            ui = base.copy(text = text, turnX = 0.0, turnY = 0.0)
            return FlowOut(ui, null, false, 0f, null, emptyList(), false)
        }
        ui = base.copy(text = text, turnX = 0.0, turnY = 0.0)
        val rings = if (f == null) emptyList() else f.cells.mapIndexed { i, p -> Marker("f$i", p, Sweep.CELL_M * 0.35, if (f.tooBig) Coverage.LEVEL_OUT else Coverage.LEVEL_TODO, "hold", false) }
        return FlowOut(ui, null, false, 0f, null, rings, false)
    }

    private fun metres(m: Double): String = Units.metres(m)

    // ---- tightening the fit ------------------------------------------------------------------------------------------
    /** A point the phone's tracking has found in the world: kept, one to each 5 cm, for tightening the fit against. */
    /** How many points the tracking is following in this frame: said with each batch of them the app gives addPoint(). */
    fun tracked(n: Int) { trackedNow = n }
    private var trackedNow: Int? = null

    fun addPoint(x: Double, y: Double, z: Double) {
        if (cloud.size >= CLOUD_MOST) return
        // only what's near the phone: The Crack V4's filled up in its first 70 s, during the turn on the spot, with
        // scenery up to 100 m off, and had nothing of the rock its photos were of
        lastPose?.let { at -> if (kotlin.math.hypot(x - at.centre.x, z - at.centre.z) > CLOUD_FAR_M) return }
        val key = ((round(x / CELL_M).toLong() and 0x1fffff) shl 42) or ((round(y / CELL_M).toLong() and 0x1fffff) shl 21) or (round(z / CELL_M).toLong() and 0x1fffff)
        if (!cloud.containsKey(key)) cloud[key] = Vec3(x, y, z)
    }

    val pointCount: Int get() = cloud.size + past.size

    /**
     * Those points as a file to send with the capture's record (app/FORMAT.md): "BMP1", how many, then for each its
     * place in the tracking's world (metres, +Y up: three float32) and which spell of tracking found it (uint16: 1 the
     * first, as the photos' `ar.s` counts them), all little-endian.
     */
    fun points(): ByteArray {
        val all = past + cloud.values.map { it to block }
        val out = ByteArray(8 + all.size * 14)
        "BMP1".forEachIndexed { i, c -> out[i] = c.code.toByte() }
        var at = 4
        fun put(v: Int, bytes: Int = 4) { for (b in 0 until bytes) out[at++] = (v shr (8 * b)).toByte() }
        put(all.size)
        for ((p, spell) in all) { put(p.x.toFloat().toRawBits()); put(p.y.toFloat().toRawBits()); put(p.z.toFloat().toRawBits()); put(spell, 2) }
        return out
    }

    /**
     * The tracking came back after losing its place, perhaps in a world of its own: a turn being read starts afresh, and
     * a turn's down holds only for the photos of its spell. The mesh's down comes from those, so too few of them is
     * warned of, with a turn again offered.
     */
    private fun newSpell(lostS: Double) {
        val lvl = session.level
        val inTurn = session.keptWithTurn()
        event("spell", "n" to block, "lost_s" to lostS, "level_spell" to session.levelSpell.takeIf { lvl != null }, "kept_in_level_spell" to inTurn)
        if (phase == Phase.LEVEL) {
            turn = LevelTurn(); turnSpell = block; levelChecked = -1; agree = null
            note = "The phone lost its place, so the turn starts again: its world may have moved."
            return
        }
        if (splat) {    // no photos for a down to hold for; and the middle tapped is somewhere else in the new world: tapped again
            if (phase == Phase.SCENERY) {
                phase = Phase.CENTRE
                note = "The phone lost its place, so its world may have moved: tap the middle again, and walk round afresh. " +
                    "Only the stretch of tracking with the most frames is fitted."
            }
            return
        }
        if (lvl == null) return
        val tie = CaptureSession.TIE_SHOTS
        if (inTurn >= tie) {
            downNote = "The phone lost its place. The turn's down holds for the $inTurn photos taken since it, not those from now on: " +
                "the mesh is levelled by those photos, and the rest follow through the mesh."
            turnAgainAsked = false
        } else {
            downNote = "The phone lost its place, with only $inTurn photo${if (inTurn == 1) "" else "s"} taken since the turn on the spot " +
                "(at least $tie are needed to level the mesh by it reliably). Its down doesn't hold for photos from now on. " +
                "Turn on the spot again?" + (if (tieLeft > 0) " The $tieLeft photos of the rock asked for after it count for both." else "")
            turnAgainAsked = true
        }
        event("down_note", "turn_again" to turnAgainAsked, "kept_in_level_spell" to inTurn)
    }

    /** The name of the spell of tracking a photo was taken in: the app's own for the capture, with which spell after the first. */
    private fun spell(base: String) = if (block > 1) "$base.$block" else base

    /** Tightening the fit, as a piece of work: the fit as it was and the points to tighten it against. */
    class Tighten(val start: Similarity, val points: List<Vec3>)

    /**
     * The fit to tighten and the points to tighten it against, if it's time to (every few seconds once there's a fit).
     * tighter() does the work, which takes a while and may be done on another thread with no lock held; tightened()
     * takes its answer, back on this one.
     */
    fun refineDue(now: Double): Tighten? {
        val fit = session.fit
        if (plan == null || fit == null || session.held || refining || (phase != Phase.CONFIRM && phase != Phase.CAPTURE)) return null
        if (now - lastRefine < (if (phase == Phase.CAPTURE) REFINE_EVERY_S * 2 else REFINE_EVERY_S) || cloud.size < REFINE_LEAST) return null
        lastRefine = now
        refining = true
        val every = cloud.size / REFINE_POINTS + 1      // enough of them to fit to, few enough to be quick
        return Tighten(fit, cloud.values.filterIndexed { i, _ -> i % every == 0 })
    }

    fun tighter(work: Tighten): Registration.Refined? = session.tighter(work.start, work.points)

    fun tightened(work: Tighten, found: Registration.Refined?) {
        refining = false
        val r = found?.let { session.refineWith(work.start, it) }
        trace("refined", "taken" to (r != null), "on" to found?.on, "before" to found?.before, "start" to said(work.start), "fit" to found?.fit?.let(::said),
            "cloud" to cloud.size, "pose" to lastPose?.let(::said))
        event("refine", "points" to work.points.size, "found" to (found != null), "taken" to (r != null), "matched" to found?.matched, "rms_m" to found?.rmsM,
            "moved_m" to found?.fit?.apply(Vec3.ZERO)?.distance(work.start.apply(Vec3.ZERO)))
        r ?: return
        if (phase == Phase.CONFIRM) note = "Fitted to ${r.matched} points the phone tracks, ${Units.small(r.rmsM)} off."
        levelsDirty = true
    }

    private fun rounded(v: List<Double>) = v.map { round(it * 1e5) / 1e5 }
    /** A fit and a pose, as the trace has them (its numbers keep three places, too few for a turn: these are text, with five). */
    private fun said(f: Similarity) = (rounded(listOf(f.scale, f.rot.w, f.rot.x, f.rot.y, f.rot.z) + f.shift.toList())).joinToString(" ")
    private fun said(p: CameraPose) = (rounded(p.centre.toList() + p.rot.toList())).joinToString(" ")

    // ---- each frame --------------------------------------------------------------------------------------------------
    /**
     * @param pose the camera, in the world, with the lens of the photos it takes.
     * @param uprightDeg how far clockwise its picture is turned to be shown upright (90 for a phone held upright).
     * @param accel what the accelerometer reads now (the phone's axes, m/s2, upwards at rest), for the turn on the spot.
     * @param sensorOrientation how the camera's sensor is mounted (Axes.forceInImage()).
     */
    fun frame(pose: CameraPose, tracking: Boolean, gyroRadS: Double, exposureS: Double, t: Double, uprightDeg: Int,
              accel: Vec3? = null, sensorOrientation: Int = 90, stillLens: Lens? = null): FlowOut {
        now = t
        // a capture of holds: each second, the tapped holds are put where the points tracked since have them
        if (isHolds && phase == Phase.CAPTURE && tracking && t - placedT >= PLACE_EVERY_S) {
            placedT = t
            if (gym?.seen(cloud.values) == true) { session.syncGym(); levelsDirty = true; logHolds() }
        }
        if (said == null) event("start", "guided" to (plan != null), "mode" to session.mode, "mesh" to plan?.mesh, "plan" to plan?.key, "set" to set, "reach" to reach,
            "lens" to "${pose.lens.w}x${pose.lens.h} fx ${pose.lens.fx.toInt()}", "still" to stillLens?.let { "${it.w}x${it.h} fx ${it.fx.toInt()}" })
        // how frames are coming: every SPAN_S, how many, the longest wait between two, and how many untracked
        if (lastFrameT >= 0) spanGap = kotlin.math.max(spanGap, t - lastFrameT)
        lastFrameT = t; spanFrames++; if (!tracking) spanLost++
        if (spanFrom < 0) spanFrom = t
        if (t - spanFrom >= SPAN_S) {
            event("frames", "fps" to spanFrames / (t - spanFrom), "gap_max_s" to spanGap, "untracked" to spanLost, "exposure_s" to exposureS, "gyro" to gyroRadS,
                "ar_pts" to trackedNow, "cloud" to cloud.size)
            trace("frames", "fps" to spanFrames / (t - spanFrom), "gap_max_s" to spanGap, "untracked" to spanLost, "phase" to phase.name)
            spanFrom = t; spanFrames = 0; spanGap = 0.0; spanLost = 0
        }
        val out = frameAt(pose, tracking, gyroRadS, exposureS, t, uprightDeg, accel, sensorOrientation, stillLens)
        val moving = lastHint?.takeIf { it.kind in MOVING && (phase == Phase.CAPTURE || phase == Phase.SCENERY) }
        if (!showHints && moving != null) out.ui = out.ui.copy(turnX = 0.0, turnY = 0.0, text = if (out.ui.text != moving.text) out.ui.text
            else if (phase == Phase.SCENERY) QUIET_SCENERY else if (out.ui.auto) QUIET_AUTO else QUIET_TAKE)
        if (showCameras && phase == Phase.CAPTURE) out.cameras = cameras.of(session.taken, block, firstSpell, if (tracking) pose else null, plan?.cameras.orEmpty(), session.fit, guide,
            session.fit?.let { now -> session.earlierFit?.let { ShotCameras.tie(it, now) } })
        if (tracking != saidTracking) { event("tracking", "on" to tracking); trace("tracking", "on" to tracking, "phase" to phase.name); saidTracking = tracking }
        val h = lastHint
        if (phase != said) {
            event("phase", "to" to phase.name)
            trace?.let { tr -> val at = tr.now(); tr.add("phase", "to" to phase.name, "from" to said?.name, "from_s" to if (said != null) at - phaseAt else null); phaseAt = at
                if ((phase == Phase.GHOST || phase == Phase.ROCK) && alignFrom < 0) alignFrom = at }
            said = phase
        }
        trace?.let { tr ->      // each thing asked for in turn (a hold close up, a side of the rock), and how long it took
            val key = if (phase == Phase.CAPTURE || phase == Phase.SCENERY) h?.let { it.targetId } ?: target else null
            if (key != target) {
                val at = tr.now()
                target?.let { id -> tr.add("target_end", "target" to id, "s" to at - targetAt, "shots" to targetShots, "kept" to targetKept) }
                key?.let { id -> tr.add("target", "target" to id, "kind" to h?.kind?.name, "done" to out.ui.done, "total" to out.ui.total, "holds" to out.ui.holds, "holds_done" to out.ui.holdsDone) }
                target = key; targetAt = at; targetShots = 0; targetKept = 0
            }
        }
        if ((phase == Phase.CAPTURE || phase == Phase.SCENERY) && h != null) {
            val key = h.kind to h.targetId
            if (key != saidHint) { event("hint", "kind" to h.kind.name, "target" to h.targetId, "text" to h.text, "move_m" to h.moveM.takeIf { it != 0.0 },
                "side" to h.side?.let { Coverage.SIDE_NAMES[it] }, "from_m" to h.targetId?.let { id -> session.orbit?.spot(id)?.p?.distance(lastPose?.centre ?: Vec3.ZERO) },
                "done" to out.ui.done, "total" to out.ui.total); saidHint = key }
            lastHint = null
        } else if (phase != Phase.CAPTURE && phase != Phase.SCENERY && out.ui.text != saidText && tracking) { event("says", "text" to out.ui.text); saidText = out.ui.text }
        if (out.ui.askMore > 0 && "askMore" != saidText) { event("ask_more", "left" to out.ui.askMore); saidText = "askMore" }
        return out
    }

    private fun frameAt(pose: CameraPose, tracking: Boolean, gyroRadS: Double, exposureS: Double, t: Double, uprightDeg: Int,
                        accel: Vec3?, sensorOrientation: Int, stillLens: Lens?): FlowOut {
        lastPose = pose; nowT = t
        // tracking that was lost for more than a moment may have come back with its world somewhere else: photos and points
        // from then on are another spell's, tied to the earlier ones by what they show rather than by where the phone says it was
        if (!tracking) { if (tracked && lostAt == null) lostAt = t } else {
            if (lostAt?.let { t - it >= LOST_S } == true) {
                past += cloud.values.map { it to block }; cloud.clear(); block++
                session.orbit?.lap?.newSpell()
                newSpell(t - lostAt!!)
            } else if (lostAt != null && (phase == Phase.CAPTURE || phase == Phase.SCENERY) && gym == null && sweep == null && !splat) {
                // a blink: its world kept, but places in it may have jumped (The Crack V4's by 47 cm, over 0.07 s), so a new
                // spell for them, whose down is the last one's: which way is up doesn't jump. Not in a gym, whose holds
                // are found in one spell's world, nor during the turn on the spot, which a new spell would start again
                past += cloud.values.map { it to block }; cloud.clear(); block++
                session.carryLevel(block, block - 1)
                session.orbit?.lap?.newSpell()
                event("spell", "n" to block, "lost_s" to t - lostAt!!, "blink" to true)
                trace("spell", "n" to block, "blink" to true)
            } else if (lostAt != null && splat) {
                // the scenery alone's blink: its world kept, as nothing would tie another spell's to it, but the frames after it
                // say so (SceneryShot.blink), with how far the phone seemed to jump, for its fit to leave out or keep
                val was = lastTracked
                val moved = was?.centre?.distance(pose.centre); val turned = was?.let { angleDeg(it.forward, pose.forward) }
                session.blink(block, t, t - lostAt!!, moved, turned)
                event("blink", "spell" to block, "lost_s" to t - lostAt!!, "moved_m" to moved, "turned_deg" to turned, "phase" to phase.name)
            }
            lostAt = null; tracked = true; lastTracked = pose
        }
        val base = ui.copy(phase = phase, kept = session.shotCount, scenery = session.sceneryCount, rejected = rejected, note = note, sensors = sensorNote, auto = session.auto, steadiness = session.steadiness, wide = wide, marking = marking,
            reach = when (reach) { 1 -> "whole rock"; 2 -> "its climbs"; else -> "only the holds of $setName" }, card = cardNext, target = "", canCard = false, askMore = 0,
            pairs = session.taps.size, tracking = tracking, level = null, tieLeft = tieLeft,
            unplaced = if (splat) session.splatLeftOut() else session.unplacedScenery(firstSpell), splat = splat,
            settling = if (splat) session.splatSettling() else 0,
            ringM = if (splat) SceneryWalk.ringFor(splatRockM) else 0.0, waiting = wantShot, flash = false,
            downNote = downNote, turnAgain = turnAgainAsked, gym = gymUi(), locate = locateUi(), sweep = sweep != null,
            canUnmark = lastMark != null && t - lastMarkT < UNDO_MARK_S,
            map = session.orbit?.lap?.map(pose), stops = session.orbit?.lap?.stopCount ?: 0, lapLeft = session.orbit?.lap?.unfinished() ?: "")
        if (!tracking) {
            if (phase == Phase.SCENERY && walk?.dropAsked() == true) { event("shutter_lapsed", "scenery" to true); note = "Not taken: the phone was finding where it is. Press Take again once it has." }
            ui = base.copy(text = "Hold on: the phone is finding where it is. Move it slowly, looking at the rock.", turnX = 0.0, turnY = 0.0, note = note)
            return FlowOut(ui, null, false, 0f, null, emptyList(), false)
        }
        var levels: IntArray? = null
        fun fresh() {
            if (!levelsDirty) return
            levelsDirty = false
            levels = session.coverage?.patchLevels()
            markers = session.markers()
        }
        when (phase) {
            Phase.LEVEL -> {
                if (accel != null) turn.add(pose, accel, sensorOrientation, gyroRadS, t)
                // checked as each direction is read, and now and then as more comes in: a direction that spoils the
                // rest is cleared to be faced again as soon as it shows, and the rest kept
                if (turn.filled != levelChecked || t - levelCheckT >= LEVEL_CHECK_S) {
                    levelChecked = turn.filled; levelCheckT = t
                    val c = turn.check()
                    agree = c?.agreeDeg
                    if (levelNote && 3 !in turn.states()) { note = ""; levelNote = false }      // what was cleared has been faced again
                    if (c != null && c.agreeDeg > levelLimit && (c.withoutDeg <= levelLimit || c.sectors >= LEVEL_CLEAR_FROM)) {
                        event("level_redo", "sector" to c.worst, "of" to c.sectors, "agree_deg" to c.agreeDeg, "without_deg" to c.withoutDeg,
                            "wobble_deg" to turn.sectorWobbles()[c.worst], "wobble_turn_deg" to turn.wobbleTurn, "limit_deg" to levelLimit,
                            *turn.diagnose(LevelTurn.CHECK_LEAST).fields())
                        turn.clear(c.worst)
                        levelNote = true
                        levelChecked = turn.filled
                        note = if (c.withoutDeg <= levelLimit) "One direction was read unsteadily: it is to be faced again, and the rest are kept."
                            else "Too unsteady so far: the directions agree to ${hundredths(c.agreeDeg)}°, and need ${hundredths(levelLimit)}°. " +
                                "The worst is cleared to face again: turn more slowly, elbows in, and pause facing each way. Or ask less of it (Looser)."
                    } else if (turn.filled == turn.sectors) {
                        val d = turn.diagnose()
                        val found = turn.solve()
                        val taken = found != null && found.spreadDeg <= levelLimit
                        event("level", "found" to (found != null), "taken" to taken, "limit_deg" to levelLimit, "wobble_turn_deg" to turn.wobbleTurn,
                            "sector_wobbles" to turn.sectorWobbles(), "spell" to turnSpell, *d.fields())
                        if (found != null && taken) {
                            session.setLevel(found, turnSpell, levelLimit)
                            tilts.add(found.tiltDeg); while (tilts.size > OWN_KEPT) tilts.removeAt(0)
                            onSettings?.invoke(levelLimit, ownTilts)
                            note = "Down found: likely within ${hundredths(found.expectedDeg)}° (the ${found.sectors} directions agree to ${hundredths(found.spreadDeg)}°). " +
                                "The phone's own had it ${hundredths(found.tiltDeg)}° off, and one reading of its accelerometer would have been ${hundredths(found.offsetDeg)}° off. " +
                                "It holds while the phone keeps its place: should it lose it, you're told."
                            phase = returnTo ?: afterLevel; returnTo = null
                        } else if (found == null) {        // readings that aren't gravity's at all: nothing in them to keep
                            turn = LevelTurn(); levelChecked = 0
                            note = "The readings of that turn didn't add up (${d.why}): once more, more slowly."
                        }
                    }
                }
                val lvl = if (phase == Phase.LEVEL) ownDown().let { (own, from) ->
                    LevelUi(turn.states().toList(), turn.facing, turn.wobbleNow, turn.wobbleTurn, LevelTurn.WOBBLE_OK, agree, levelLimit, gyroRadS > LevelTurn.MAX_TURNING,
                        own, from, LEVEL_LIMITS.firstOrNull { it > levelLimit }?.let { helps(it) } ?: false, levelLimit > LEVEL_LIMITS.first(), helps(levelLimit)) } else null
                ui = base.copy(phase = phase, note = note, turnX = 0.0, turnY = 0.0, total = turn.sectors, done = if (phase == Phase.LEVEL) turn.filled else turn.sectors,
                    level = lvl, text = "Turn slowly all the way round on the spot, the phone steady and held as for a photo")
                // and a frame for each step of the turn, for a panorama of what's far off
                val grab = if (panorama && !grabbing && pano.wanted(pose, sceneryBlurPx(gyroRadS, exposureS, pose.lens.fx) <= STEADY_SCENERY_PX)) "pano" else null
                if (grab != null) grabbing = true
                return FlowOut(ui, null, false, 0f, null, emptyList(), false, grab = grab)
            }
            Phase.GHOST, Phase.ROCK -> {
                val g = ghost ?: placeGhost(pose).also { ghost = it; ghostScale = it.scale }
                fresh()
                val n = session.taps.size
                val auto = if (!canLocate) "" else if (locFrames.size >= LOCATE_MOST && locTried >= locFrames.size) "\n\nIt couldn't line itself up from what it saw: tap to line it up."
                    else "\n\nOr hold the phone still pointing at the rock, from a step or two away: it's trying to line itself up (${locFrames.size} view${if (locFrames.size == 1) "" else "s"} so far)."
                ui = if (locateTest) base.copy(turnX = 0.0, turnY = 0.0, text = "Line-up test: point the phone at the rock from a step or two away and hold " +
                    "still, then from other places. It keeps trying by itself: no taps needed (${locFrames.size} view${if (locFrames.size == 1) "" else "s"} " +
                    "tried, ${locFound.size} placed).") else base.copy(turnX = 0.0, turnY = 0.0, text = (if (phase == Phase.ROCK) "Now tap the same spot on the real rock"
                    else if (n >= 2) "Tap another spot on the small model that you can find on the rock, well to one side of the others"
                    else "Tap a spot on the small model that you can find on the rock (${n + 1} of 2). Pick two far apart, and not one above the other. " +
                        "Drag to turn it, pinch to zoom, two fingers to move it.") + auto)
                val onModel = modelMarks.mapIndexed { i, p -> Marker("m$i", g.apply(p), 0.03 * g.scale / ghostScale, Coverage.LEVEL_PART, ALIGN, false) }
                val grab = if (wantsLocate(pose, tracking, t, sceneryBlurPx(gyroRadS, exposureS, pose.lens.fx) <= STEADY_SCENERY_PX)) { grabbing = true; "locate" } else null
                val seen = seenDraw(null)
                return FlowOut(ui, g, true, 1.25f, levels, modelHolds(g, pose) + onModel + tapMarks, false, grab = grab, seen = seen, lines = seenLines(seen, g, pose))
            }
            Phase.CONFIRM -> {
                fresh()
                ui = base.copy(turnX = 0.0, turnY = 0.0, text = "Is the coloured mesh sitting on the rock?" + if (session.held) "" else " It tightens by itself as you look it over.")
                val seen = session.fit?.let { seenDraw(it) }
                return FlowOut(ui, session.fit, false, 0.8f, levels, markers, false, seen = seen, lines = seenLines(seen, session.fit, pose))
            }
            Phase.SCENERY -> {
                val w = walk!!
                val h = w.hint(pose, uprightDeg)
                lastHint = h
                val blur = sceneryBlurPx(gyroRadS, exposureS, pose.lens.fx)
                val grab = if (!grabbing && w.wanted(pose, t, blur, session.steadiness)) "walk" else null
                if (grab != null) { grabbing = true; grabHand = w.why == "hand"; if (grabHand) handT = t }
                else if (t - sceneryT >= SCENERY_GAP_S) {       // why a while went by with none, for reading the log afterwards
                    if (sceneryT > 0) event("scenery_gap", "held" to w.holding, "taking" to grabbing, "full" to w.full, "blur_px" to blur, "exposure_s" to exposureS)
                    sceneryT = t
                }
                ui = base.copy(text = h.text, turnX = h.turnX, turnY = h.turnY, total = w.total, done = w.done, canSkip = false, target = "", canCard = false,
                    waiting = w.asked, flash = t - handT < FLASH_S)
                return FlowOut(ui, session.fit, false, 0.3f, null, emptyList(), false, grab = grab)
            }
            Phase.CENTRE -> if (sweep != null) {
                return framing(pose, gyroRadS, t, base)
            } else {
                ui = base.copy(text = if (gym?.all == true) "Tap a hold to add to the gym's library, from wherever you see it whole. Then walk up to it: it's asked for from each side in turn"
                    else if (gym != null) "Tap a hold of the climb you're capturing: its colour picks out the rest of its holds"
                    else if (splat) "Tap the ground in the middle of what you'll walk round: the walk keeps ${Units.metres(kotlin.math.round(SceneryWalk.ringFor(splatRockM) * 2) / 2)} or so out from it (Wider and Narrower change that)"
                    else "Tap the middle of the rock")     // a capture of a mesh with no guide
                return FlowOut(ui, null, false, 0f, null, emptyList(), false)
            }
            Phase.CAPTURE -> {
                val out = session.frame(FrameIn(pose, gyroRadS, exposureS, true, t, uprightDeg, stillLens))
                lastHint = out.hint
                if (out.hint.targetId != lastTarget) { lastTarget = out.hint.targetId; levelsDirty = true }      // the ring round what's asked for moves
                fresh()
                val p = out.progress
                ui = base.copy(text = out.hint.text, turnX = out.hint.turnX, turnY = out.hint.turnY, total = p.total, done = p.done + p.skipped, holds = p.holds,
                    holdsDone = p.holdsDone, canSkip = out.hint.targetId != null && (plan != null || session.orbit?.spot(out.hint.targetId) != null),
                    target = out.status, canCard = out.status.isNotEmpty() && plan != null, holdsOnly = session.orbit?.spotsOnly == true,
                    // a side can be left out while it's asked for and isn't the hold's last
                    side = out.hint.side?.takeIf { sd -> session.orbit?.spotsOnly == true && out.hint.targetId?.let { session.orbit?.spot(it) }?.let { sd in it.sides && it.sides.size > 1 } == true }
                        ?.let { Coverage.SIDE_WORDS[it] } ?: "")
                askedSide = out.hint.side
                val left = if (out.hint.kind == Hint.Kind.DONE && !askedMore) session.coverage?.anonLeft() ?: 0 else 0
                if (left > 0) ui = ui.copy(askMore = left, text = "Done. $left more hold${if (left == 1) " has" else "s have"} been marked here by others, privately. Photograph ${if (left == 1) "it" else "them"} too?")
                val tie = tieLeft
                if (tie > 0 && (out.hint.kind == Hint.Kind.DONE || out.redundant)) ui = ui.copy(text = "Take $tie more photo${if (tie == 1) "" else "s"} of the rock " +
                    "from round it (press Take): they place this visit's scenery and panorama on the mesh")
                if (cardNext) ui = ui.copy(text = "Hold a bank card flat on the rock beside the hold, all of it in the picture and out of any glare, and press the shutter")
                // the button's photo waits for the phone to hold still, as one taken by itself does; a card photo is taken only by the button
                val steady = out.steady
                if (wantShot && wantAt == null) wantAt = t
                if (wantShot && !steady && t - wantAt!! > WAIT_S) { wantShot = false; event("shutter_lapsed", "blur_px" to out.blurPx, *(out.smear?.fields() ?: emptyArray())); note = "Not taken: the phone didn't hold still. Brace it, or move more slowly, and press Take again." }
                val pressed = wantShot && steady
                val shoot = (if (cardNext) pressed else out.shoot || pressed) && !inFlight
                if (shoot) { inFlight = true; autoShot = !pressed; shotAt = t; wantShot = false; cardShot = cardNext; shootAt = trace?.now() ?: -1.0
                    trace("shoot", "auto" to out.shoot, "pressed" to pressed, "card" to cardNext, "blur_px" to out.blurPx, "steady_s" to out.steadyS, "target" to target); event("shoot", "auto" to out.shoot, "still" to out.still, "card" to cardNext, "blur_px" to out.blurPx, "steady_s" to out.steadyS, "steadiness" to session.steadiness.key, *(out.smear?.fields() ?: emptyArray())) }
                else if (wantShot && !steady) ui = ui.copy(text = "Hold still")
                ui = ui.copy(waiting = wantShot, note = note, ring = session.ringNow, flash = t - shotAt < FLASH_S)
                // ticks while a photo from here would add nothing, quiet for a moment round each photo, so its ding is heard alone
                val tick = out.redundant && !shoot && !inFlight && t - lastTick >= TICK_S && t - lastShotT >= TICK_S
                if (tick) lastTick = t
                return FlowOut(ui, session.fit, false, 0.75f, levels, markers, shoot, out.still, shoot && cardNext, tick = tick)
            }
            else -> { ui = base; return FlowOut(ui, null, false, 0f, null, emptyList(), false) }
        }
    }

    /** The photo frame() asked for, taken. A photo not kept is to be deleted. */
    fun shot(s: ShotIn): ShotOut {
        inFlight = false
        lastShotT = s.t
        // the points found of what it shows, all told, one to each 5 cm: how much of it the tracking could make out
        val depths = cloud.values.mapNotNull { p -> s.pose.project(p)?.takeIf { it.depth in 0.1..12.0 && it.u in 0.0..s.pose.lens.w.toDouble() && it.v in 0.0..s.pose.lens.h.toDouble() }?.depth }
        val cells = depths.size
        val depthM = if (depths.size >= DEPTH_FROM) depths.sorted()[depths.size / 2] else null
        val judged = kotlin.time.TimeSource.Monotonic.markNow()
        val out = session.shot(s.copy(arSession = spell(s.arSession), card = s.card || cardShot, arPoints = s.arPoints ?: trackedNow, arCells = cells, depthM = depthM))
        event("shot", "name" to out.record.name, "kept" to out.kept, "why" to out.why.joinToString("; ").ifEmpty { null }, "helped" to out.helped.size,
            "notes" to out.record.notes.joinToString("; ").ifEmpty { null }, "sharp" to s.stats?.sharp, "exposure_s" to s.exposureS, "iso" to s.iso, "focus_m" to s.focusM,
            "corners" to out.record.blob.feat?.n, "tried" to out.record.blob.feat?.tried, "best_links" to out.record.blob.feat?.best, "ar_pts" to out.record.blob.feat?.arPts,
            "ar_cells" to out.record.blob.feat?.arCells, "blur_px" to out.smear?.px, *(out.smear?.fields() ?: emptyArray()), "speed_after_m_s" to out.speedAfterMS,
            "helped_ids" to out.helped.takeIf { it.isNotEmpty() }?.joinToString(","))
        targetShots++; if (out.kept) targetKept++
        trace("shot", "name" to out.record.name, "kept" to out.kept, "why" to out.why.joinToString("; ").ifEmpty { null }, "target" to target,
            "judge_ms" to Trace.ms(judged), "since_asked_s" to if (shootAt >= 0) (trace?.now() ?: 0.0) - shootAt else null)
        if (cardShot && out.kept) { cardNext = false; levelsDirty = true }
        var newHolds = 0
        if (gym != null && out.kept && !s.card && !cardShot && s.blobs != null) {
            val was = gym.holds.size
            val uncheckedWas = gym.unchecked.size
            val t0 = kotlin.time.TimeSource.Monotonic.markNow()
            gym.addPhoto(out.record.name, s.pose, block, s.blobs, s.modelBlobs, cloud.values)
            session.syncGym(); levelsDirty = true
            trace("gym_photo", "name" to out.record.name, "add_ms" to Trace.ms(t0), "colour_blobs" to s.blobs.size, "model_blobs" to s.modelBlobs?.size,
                "matched" to gym.colour?.let { c -> s.blobs.count { c.matches(it) } }, "model_matched" to gym.colour?.let { c -> s.modelBlobs?.count { c.matches(it) } },
                "finder" to gym.finder, "holds" to gym.holds.size, "new" to gym.holds.size - was, "unchecked" to gym.unchecked.size)
            event("gym_photo", "name" to out.record.name, "colour_blobs" to s.blobs.size, "model_blobs" to s.modelBlobs?.size,
                "matched" to gym.colour?.let { c -> s.blobs.count { c.matches(it) } }, "model_matched" to gym.colour?.let { c -> s.modelBlobs?.count { c.matches(it) } },
                "holds" to gym.holds.size, "new" to gym.holds.size - was, "unchecked" to gym.unchecked.size)
            newHolds = gym.unchecked.size - uncheckedWas
        }
        cardShot = false
        logHolds(s.pose)
        // a gym capture doesn't ask for the compass to be calibrated: its facing hardly matters indoors (Calibrate still can)
        // only what can be done something about there: calibrating the compass, outdoors. The rest (gravity, the compass
        // otherwise, down's agreement, GPS, light, matching, tracked points) is in the record and the log, for the server
        sensorNote = out.record.notes.filter { gym == null && it == Sensors.CALIBRATE_NOTE }.joinToString(" · ")
        // the flash and the count say a photo was kept; one not kept says why in a word (the log has it all)
        if (out.kept) {
            note = ""; levelsDirty = true
            if (newHolds > 0 && gym != null) note = "${holdsSaid(gym.unchecked.size)} found to check (grey rings): " +
                "only those you keep are asked for close up"
        }
        else { rejected++; note = "Not kept: " + (out.why.firstOrNull()?.let { w -> when {
            "moving" in w || "turning" in w || "soft" in w -> "blurred"
            "bright" in w -> "too bright"
            "dark" in w -> "too dark"
            "lost track" in w -> "the phone lost track"
            else -> w.substringBefore(":")
        } } ?: "") }
        return out
    }

    /**
     * Each hold being photographed, as it now stands, into the log (and the owner's trace) whenever it's changed: where
     * it's taken to be and how big, which way it's taken to face and what says so (the wall round it, or the first close
     * photo of it), the sides wanted of it and those it has, and how many photos have it. `from`: where the photo that
     * changed it was taken, to say which side of it that was and from how far.
     */
    private fun logHolds(from: CameraPose? = null) {
        val orb = session.orbit ?: return; val g = gym ?: return
        for (sp in orb.spots.filter { it.gym }) {
            val hold = g.holds.firstOrNull { it.id == sp.id }
            fun r3(v: Vec3) = listOf(v.x, v.y, v.z).joinToString(" ") { (kotlin.math.round(it * 1000) / 1000).toString() }
            val state = "${r3(sp.p)}|${sp.front?.let(::r3)}|${sp.sides.sorted()}|${sp.had.sorted()}|${sp.close.size}|${sp.views.size}|${sp.skipped}"
            if (saidHolds[sp.id] == state) continue
            saidHolds[sp.id] = state
            val towards = from?.let { (it.centre - sp.p).unit() }
            val fields = arrayOf<Pair<String, Any?>>("id" to sp.id, "p" to r3(sp.p), "r_m" to sp.rM, "front" to sp.front?.let(::r3), "front_from" to sp.frontFrom,
                "wanted" to sp.sides.sorted().joinToString(",") { Coverage.SIDE_NAMES[it] }, "had" to sp.had.sorted().joinToString(",") { Coverage.SIDE_NAMES[it] },
                "close" to sp.close.size, "linked" to sp.linked().size, "views" to sp.views.size, "done" to sp.done(), "skipped" to sp.skipped.takeIf { it }, "known" to hold?.known, "need_mm" to sp.needGsdM * 1000,
                "photo_from_m" to from?.centre?.distance(sp.p), "photo_side" to towards?.let { sp.sideOf(it) }?.let { Coverage.SIDE_NAMES[it] },
                "photo_off_front_deg" to towards?.let { t -> sp.front?.let { angleDeg(t, it) } })
            event("hold", *fields); trace("hold", *fields)
        }
    }

    private fun gymUi(): GymUi? {
        val g = gym ?: return null; val c = g.colour
        if (c == null && !g.all) return null
        val spots = session.orbit?.spots?.filter { it.gym } ?: emptyList()
        val lib = g.library
        return GymUi(c?.name ?: "", if (g.all) Gym.NEW_RGB else c!!.rgb, spots.size, spots.count { it.done() },
            c?.let { HoldColour.TOLERANCES.indexOfFirst { t -> t >= it.tolerance - 1e-9 } } ?: 2, HoldColour.TOLERANCES.size,
            gymTap, g.finder, if (g.hasModel || gymModel) listOf(Gym.FINDER_COLOUR, Gym.FINDER_MODEL) else listOf(Gym.FINDER_COLOUR), g.unchecked.size,
            all = g.all, library = lib?.size ?: -1, libraryFull = lib?.full ?: 0, gymName = gymName, known = g.holds.count { it.ok && it.known != null }, newOnly = g.newOnly,
            others = g.others, sides = spots.sumOf { maxOf(1, it.sides.size) }, sidesDone = spots.sumOf { sp -> if (sp.sides.isEmpty()) (if (sp.done()) 1 else 0) else sp.had.count { it in sp.sides } })
    }

    /**
     * The app has a hold-finding model and gives its patches (ShotIn.modelBlobs): it can be chosen as the finder from the
     * start; and for holds of every colour it is the finder, as colour alone can't tell a hold from a painted panel.
     */
    var gymModel = false
        set(v) { field = v; if (v && gym?.all == true) gym.useFinder(Gym.FINDER_MODEL) }

    /** Whether this is a gym climb's capture: its photos' patches are wanted (ShotIn.blobs). */
    val isGym: Boolean get() = gym != null

    /** The photo frame() asked for couldn't be taken. */
    fun noShot(why: String? = null) { event("no_shot", "why" to why); inFlight = false; if (why != null) note = why }

    /**
     * The beta's holds on the small model, in their roles' colours as the site draws them (MODEL_HOLD), those on its
     * side towards the phone: what to line it up by. A hold with no role (one kept private) isn't shown.
     */
    private fun modelHolds(g: Similarity, pose: CameraPose): List<Marker> = plan?.targets.orEmpty().mapNotNull { h ->
        if (!h.isHold || h.role == null) return@mapNotNull null
        val at = g.apply(h.point)
        if (h.normal.norm > 0.5 && (g.dir(h.normal) dot (pose.centre - at)) < 0) return@mapNotNull null
        Marker("h:${h.id}", at, h.r * g.scale, Coverage.LEVEL_OUT, MODEL_HOLD, false, h.role)
    }

    /** The small model, a metre in front and a little below the eye, the side its photos were taken from towards the phone. */
    private fun placeGhost(pose: CameraPose): Similarity {
        val g = guide!!; val pl = plan!!
        val (lo, hi) = g.bounds()
        val middle = (lo + hi) / 2.0
        val k = GHOST_ACROSS_M / pl.frame.size.coerceAtLeast(1e-9)
        val flat = Vec3(pose.forward.x, 0.0, pose.forward.z)
        val ahead = if (flat.norm > 0.2) flat.unit() else Vec3(0.0, 0.0, -1.0)       // looking straight down or up: any way will do
        val at = pose.centre + ahead * GHOST_AHEAD_M + Vec3(0.0, -0.25, 0.0)
        var from = Vec3.ZERO
        for (c in pl.cameras) from += Vec3.of(c.c) - middle
        val turn = if (Vec3(from.x, 0.0, from.z).norm > 1e-6) atan2(-ahead.x, -ahead.z) - atan2(from.x, from.z) else 0.0
        val rot = Quat.yaw(turn + ghostTurn)
        return Similarity(k, rot, at - rot.rotate(middle * k))
    }

    companion object {
        /** Hints that say where to go: what showHints off leaves out. */
        val MOVING = setOf(Hint.Kind.TURN, Hint.Kind.CLOSER, Hint.Kind.BACK, Hint.Kind.FACE, Hint.Kind.ANGLE, Hint.Kind.EDGE, Hint.Kind.GO)
        const val QUIET_AUTO = "Photos are taken by themselves as you hold still somewhere new"
        const val QUIET_TAKE = "Press Take for a photo"
        const val QUIET_SCENERY = "Walk slowly round the rock for the scenery"
        const val GHOST_ACROSS_M = 0.6      // how big the small model is drawn
        const val ALIGN = "align"           // a Marker's kind: a spot tapped to line the mesh up (a white cross, unlike any hold)
        const val MODEL_HOLD = "model_hold" // and a hold on the small model: its role's colour alone
        const val GHOST_AHEAD_M = 1.1
        const val ZOOM_LEAST = 0.3          // how much smaller and bigger than it's first placed the small model can be made
        const val ZOOM_MOST = 25.0
        const val CELL_M = 0.05             // tracked points are kept one to each of these
        const val PLACE_EVERY_S = 1.0       // how often a capture of holds puts its tapped holds by the tracked points
        const val CLOUD_MOST = 40000
        const val CLOUD_FAR_M = 8.0         // tracked points further than this from the phone (across the ground) aren't kept
        const val FRAME_EVERY_S = 0.4       // how often what the picture frames is worked out again, in a gym capture with no tapping
        const val REFINE_POINTS = 2000
        const val REFINE_LEAST = 150
        const val REFINE_EVERY_S = 3.0
        const val UNDO_MARK_S = 30.0        // Undo mark is offered this long after marking a hold
        const val DEPTH_FROM = 20           // tracked points in a photo for their middle depth to say how far off what it shows is
        const val LOST_S = 1.0              // tracking lost for longer than this starts a new spell; shorter is a blink, also a new
                                            // spell while photos are taken outdoors, with the down found carried over (carryLevel())
        const val FLASH_S = 0.25            // how long the screen flashes as a photo is taken
        const val TICK_S = 0.8              // how often the tick sounds, while a photo from where the phone is would add nothing
        const val WAIT_S = 8.0              // how long a press of Take waits for the phone to hold still
        const val SCENERY_GAP_S = 4.0       // this long with no frame on the walk round for the scenery is noted in the log, with why
        const val STEADY_SCENERY_PX = 1.5   // a scenery frame is kept only with the phone turning less than smears it this much
        const val LOCATE_EVERY_S = 1.5      // frames to place against the mesh are grabbed at most this often,
        const val LOCATE_MOST = 8           // this many at most before it's left to taps,
        const val LOCATE_TEST_MOST = 200    // (the owner's line-up test: far more, as it's left to nothing else)
        const val LOCATE_MOVED_M = 0.15     // each from at least this far from the last, or turned this far from it
        const val LOCATE_TURNED_DEG = 8.0
        const val SEEN_REST = 0             // a feature drawn for the owner's view of lining up (SeenDraw): matched to nothing,
        const val SEEN_MATCHED = 1          // matched, but not agreeing with the others on where the camera was,
        const val SEEN_AGREE = 2            // and agreeing
        const val SEEN_DEPTH_M = 2.0        // how far off a frame's features are drawn where the tracking had found too little to say
        const val SEEN_DEPTH_LEAST = 8      // (fewer than this many of its points in the frame)
        const val SEEN_LINES_WITHIN = 0.1   // seenLinesWithin, unless the app says: a tenth of the picture's shorter side
        const val SEEN_LINES_LEAST = 4      // with fewer matches agreeing than this, how near the mesh is goes by all the matches
        const val WALK_RESIZE = 1.4         // how much further out (or nearer in) each Wider (or Narrower) takes the scenery alone's walk
        const val SPLAT_MIDDLE = "the middle"   // what the scenery alone's walk hints call what it goes round
        const val ORBIT_ROCK_M = 2.0        // how far a rock with no mesh is taken to reach from its middle, for the walk round it,
                                            // when its photos don't say (Orbit.rockM())
        const val SPAN_S = 5.0              // how often how frames are coming is logged
        const val LEVEL_SPREAD_MOST = 0.4   // degrees the directions of a turn on the spot may disagree by, for it to be believed, at first
        /** What that can be set to (looser(), stricter()): down then likely within LevelTurn.ERROR_PER_SPREAD times as much. */
        val LEVEL_LIMITS = listOf(0.4, 0.7, 1.0, 1.5, 2.5)
        const val OWN_KEPT = 10             // the phone's own down's error in its last this many turns is kept, to say what skipping costs
        /**
         * How far off a phone's own down is taken to be, before any turn of its own says: three Pixel 6 captures' photos,
         * each fitted for gravity and the phone's accelerometer offset as a turn is, put the tracking's down 0.28, 0.28 and
         * 0.43 degrees off, each give or take about 0.3.
         */
        const val OWN_GUESS_DEG = 0.5
        const val LEVEL_CLEAR_FROM = 8      // directions read from which the worst is cleared even when clearing it alone won't do
        const val LEVEL_CHECK_S = 0.5

        private fun hundredths(x: Double) = kotlin.math.round(x * 100) / 100

        /** What asking a turn's directions to agree within `limitDeg` comes to, against the phone's own down (`ownDeg` off, as `ownFrom` says). */
        fun limitText(limitDeg: Double, ownDeg: Double, ownFrom: String, canStricter: Boolean = true): String {
            val expected = LevelTurn.ERROR_PER_SPREAD * limitDeg
            return "Asks the directions to agree within ${hundredths(limitDeg)}°: down then likely within ${hundredths(expected)}°, " +
                "against about ${hundredths(ownDeg)}° off for the phone's own ($ownFrom)." +
                (if (expected < ownDeg) "" else if (canStricter) " Warning: at this, the turn is likely no better than the phone's own. Press Stricter."
                 else " Warning: the phone's own down looks about as good as a turn can do here: skipping it costs little.")
        }
    }
}
