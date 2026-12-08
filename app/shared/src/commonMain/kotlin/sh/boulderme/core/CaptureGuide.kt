package sh.boulderme.core

/**
 * How a capture goes, step by step, for each kind of capture (Kind): shown as each capture starts, until "Don't show
 * again" for its kind, and from Settings. Each step is its heading and what to do in it, naming the capture screen's
 * own buttons.
 */
object CaptureGuide {
    const val TITLE = "How a capture goes"
    /** What Settings' Steady says, in both apps: how still the phone has to be for a photo, in every kind of capture. */
    const val STEADY = "How still the phone has to be for a photo, in every kind of capture: relaxed to begin with, strict for " +
        "the sharpest photos where holding still is easy, off for at once."
    /** What Settings says of hints and of where photos were taken, in both apps, with each one's words on and off. */
    fun hintsLabel(on: Boolean) = if (on) "Hints on where to go next: on" else "Hints on where to go next: off"
    fun camerasLabel(on: Boolean) = if (on) "Where photos were taken: shown" else "Where photos were taken: hidden"
    const val SHOWN = "Hints: the arrow pointing the way to turn, and the words at the top saying where to go (turn, nearer, " +
        "further back, round the side). Off, you go where you like; Hold still, Done and what a photo lacked are still said. Where photos were taken: a small camera outline in the air at each kept photo's place, opening " +
        "the way it looked, fainter where the phone lost its place since; and in grey, once it's lined up, the mesh's own photos of the rock " +
        "in view. Those right by the phone are left out."

    /**
     * A kind of capture, each with its own steps and its own "Don't show again" (`key`). A gym climb's holds are always
     * asked for close up; a mesh got from the server is added to as an outdoor one, gym or not, as the app can't tell.
     */
    enum class Kind(val key: String, val title: String) {
        OUTDOOR_NEW("outdoor_new2", "An outdoor capture"),       // 2: a lap of stops, not rings and sides (Dec 3), so it's shown again
        OUTDOOR_ADD("outdoor_add", "Adding to a mesh"),
        CLOSEUPS("closeups", "Hold closeups"),
        GYM_NEW("gym_new", "A gym capture"),
        GYM_HOLDS("gym_holds2", "Adding gym holds"),
        GYM_SWEEP("gym_sweep", "A gym capture with no tapping");       // 2: how it goes changed (only tapped holds, sides by name), so it's shown again

        val adding: Boolean get() = this == OUTDOOR_ADD || this == CLOSEUPS
    }

    /**
     * The kind of a capture: of a gym climb (with no mesh), of holds for the gym's library (`holds`), adding to a mesh,
     * or for one of its sets of beta (`set`); `sweep`, a gym capture with no tapping (Sweep).
     */
    fun kind(mesh: String?, set: String?, gym: Boolean, holds: Boolean = false, sweep: String? = null): Kind = when {
        mesh == null && holds -> Kind.GYM_HOLDS
        mesh == null && sweep != null -> Kind.GYM_SWEEP
        mesh == null && gym -> Kind.GYM_NEW
        mesh == null -> Kind.OUTDOOR_NEW
        set != null -> Kind.CLOSEUPS
        else -> Kind.OUTDOOR_ADD
    }

    private val TURN = "1. Turn on the spot" to
        "First the app finds which way is down: hold the phone as for a photo and turn slowly all the way round where " +
        "you stand, pausing as you face each way (elbows in helps). If it won't finish, Looser asks less of it; Skip " +
        "trusts the phone's own down, less exactly."

    private val LINE_UP = "2. Line up the mesh" to
        "A small model of the mesh appears. Tap a spot on it that you can find on the real rock, then tap that " +
        "spot on the rock. Do it twice, with spots far apart and not one above the other. As in the site's viewer, " +
        "drag one finger to turn the model, pinch to zoom in on a spot, and drag two fingers to move it; Turn it and " +
        "Bring it here (back as it first was) help too.\n" +
        "Then check that the coloured mesh sits on the rock, and press It fits: start (or Add a spot)."

    private val LAP get() = "2. One lap of stops" to
        "If there's room, start a few steps back with two or three photos of the whole rock. Then stop about ${if (Units.imperial) "6-10 ft" else "2-3 m"} " +
        "from it, feet planted, and fan the phone across the rock and up and down, some held high and some low: about " +
        "ten photos. Take closeups of what you can reach from the same stop, with one on the way in.\n" +
        "Then a step along, about ${Units.aMetre()}, and the same again: all the way round, and two stops past where you began. " +
        "Take smaller steps at corners and in tight spots. The map shows your stops, and its gaps what's left.\n" +
        "With Auto on, photos take themselves whenever the phone points somewhere new; Take takes one yourself. " +
        "Mark a hold, then a tap on it, adds a hold of yours to the mesh's beta (Undo mark takes it back)."

    private val HOLD = "2. Tap one of the climb's holds" to
        "Tap right on a hold of the climb you're capturing. Its colour picks out the climb's other holds in each photo " +
        "from then on."

    private val PHOTOS = "3. Take photos" to
        "The words and arrows at the top say where to stand and where to point. With Auto on, each photo is " +
        "taken by itself once the phone is steady and the view adds something; Take takes one yourself (how steady " +
        "is in Settings).\n" +
        "Skip this passes over a part you can't get to. Doing: switches what counts: the whole rock, or only its " +
        "climbs. Mark a hold asks for close photos of a hold you tap (Undo mark takes it back)."

    private val CLOSE = "3. Photograph the holds close up" to
        "The words and arrows at the top lead you to each of the set's holds in turn, asking for it from close, all " +
        "round: on the way in, a photo at each halving of the distance ties the close ones to the rest. Card photo " +
        "asks for one with a bank card flat beside the hold, for its size. Skip this passes over a hold you can't get to."

    private val GYM_PHOTOS = "3. Walk along the wall" to
        "The words at the top say where to stand. Walk along the wall, not round it: each hold of the climb's colour " +
        "is found in the photos, then asked for close up. Other climbs' holds of the same colour nearby are found too: " +
        "Not part of it, then tap the hold, leaves one out. Add a hold, then tap it, adds one that was missed. " +
        "Colour: narrower or wider changes how alike a hold's colour must be.\n" +
        "New holds only: (where the gym has a library) leaves the holds it already knows all round, and asks for the " +
        "rest, ringed in magenta, from every side."

    private val FRAME = "2. Frame it, and hold still" to
        "Step back until the whole climb, or the section of wall you want, fills the picture. Rings appear on the wall " +
        "where the phone has found it, one for each part to be photographed. Hold still for a moment and that's what's " +
        "captured. Nothing is tapped: the holds are found on the server, in the mesh."

    private val SWEEP_PHOTOS get() = "3. Walk along it" to
        "Each part is asked for from three directions, about ${Units.aMetre()} off: the words and arrows at the top say where to " +
        "point, and photos take themselves. Parts too high to reach are asked for from below, with the phone held up. " +
        "A ring turns green once its part is done; Skip this passes over a part you can't get to."

    private val SWEEP_FINISH get() = "4. Finish and upload" to
        "Finish keeps the photos on the phone, to upload then or later. Once meshed on the server, the holds it finds " +
        "join the gym's library: the gym is the one within ${if (Units.imperial) "a quarter of a mile" else "400 m"} of where you are, or a new one."

    private val HOLDS_TAP = "1. Tap a hold" to
        "There's no turn on the spot: a hold's model is the same whichever way it's bolted on, so which way is down " +
        "doesn't matter here. Point the phone at a hold and tap right on it, from where you see all of it: a step or " +
        "two back is best. The holds may be on a wall, or laid out on a floor or a table, a hand's width apart at least.\n" +
        "Only the holds you tap are photographed. Add a hold, then a tap, adds another: as many as you like in one capture."

    private val HOLDS_PHOTOS = "2. Photograph each hold from its sides" to
        "Walk up to the hold. Photos take themselves on the way in and as you move round it: those are what join the " +
        "close ones together when it's meshed, so there's no need to hurry past them.\n" +
        "Within arm's length it's asked for from each side in turn: straight on first, then its left, its right, above " +
        "and below (about 40 degrees round each way), whichever is nearest where the phone is. The line under the hint says " +
        "which sides it has and which are still wanted, and the arrow which way to move the phone.\n" +
        "Can't get it from… leaves out the side being asked for, where another hold or a wall is in the way. Skip this " +
        "leaves the hold as it is. With several holds, the nearest unfinished one in the picture is the one asked for.\n" +
        "Find others has the app find the other holds in the photos too, grey until you keep them (Check them). Close " +
        "to a hold it can take its parts for several holds, so it's off unless you turn it on.\n" +
        "New holds only leaves the holds the gym's library already knows all round, and rings the rest in magenta. The " +
        "phone only goes by colour and size, so it leans towards calling a hold new."

    private val HOLDS_FINISH get() = "3. Finish and upload" to
        "Finish keeps the photos on the phone, to upload then or later. Once meshed on the server, each hold joins the " +
        "gym's library: the gym is the one within ${if (Units.imperial) "a quarter of a mile" else "400 m"} of where you are, or a new one."

    private val SCENERY = "Scenery (if you like)" to
        "Scenery has you walk round the rock filming its surroundings. Back to the rock returns to the photos."

    private val FINISH = finish(4)
    private fun finish(n: Int) = "$n. Finish and upload" to
        "Finish keeps the photos on the phone, to upload then or later from the home screen (Settings can " +
        "keep uploads to Wi-Fi). The mesh is made on the server: Check if meshed says when it's ready, and " +
        "Get meshes… gets it to view."

    /** The steps of a kind of capture. */
    fun steps(kind: Kind): List<Pair<String, String>> = when (kind) {
        Kind.OUTDOOR_NEW -> listOf(TURN, LAP, SCENERY, finish(3))
        Kind.OUTDOOR_ADD -> listOf(TURN, LINE_UP, PHOTOS, SCENERY, FINISH)
        Kind.CLOSEUPS -> listOf(TURN, LINE_UP, CLOSE, FINISH)
        Kind.GYM_NEW -> listOf(TURN, HOLD, GYM_PHOTOS, FINISH)
        Kind.GYM_HOLDS -> listOf(HOLDS_TAP, HOLDS_PHOTOS, HOLDS_FINISH)
        Kind.GYM_SWEEP -> listOf(TURN, FRAME, SWEEP_PHOTOS, SWEEP_FINISH)
    }

    /** A dialog's title for a kind of capture. */
    fun title(kind: Kind): String = "${kind.title}: how it goes"

    /** All of a kind's steps as plain text, for a dialog that takes only a string. */
    fun text(kind: Kind): String = steps(kind).joinToString("\n\n") { (head, body) -> "$head\n$body" }

    /** What a phone's store keeps of the kinds not to show again: their keys, comma-separated. */
    fun hidden(kept: String): Set<String> = kept.split(",").filter { it.isNotBlank() }.toSet()

    fun hide(kept: String, kind: Kind): String = (hidden(kept) + kind.key).sorted().joinToString(",")

    /**
     * Asked before the phone's first outdoor capture, while its compass hasn't been calibrated: whether to do that first.
     * A capture's mesh is turned to face the way its photos' compass readings say, where they agree.
     */
    const val COMPASS_TITLE = "Calibrate the compass first?"
    const val COMPASS_TEXT =
        "Each photo records which way the phone faced, which sets which way the mesh faces on the map. An " +
        "uncalibrated phone compass is often 20-30° off, and further near metal. After half a minute of calibrating " +
        "(turning the phone every which way, away from cars and bolts) it's typically within about 5-10°.\n" +
        "You can also do it any time from Calibrate on the home screen."
}
