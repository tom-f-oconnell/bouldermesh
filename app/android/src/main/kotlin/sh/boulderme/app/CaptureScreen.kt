package sh.boulderme.app

import android.annotation.SuppressLint
import android.opengl.GLSurfaceView
import android.view.MotionEvent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import sh.boulderme.core.ReviewHold
import sh.boulderme.core.BetaDrafts
import sh.boulderme.core.Focus
import sh.boulderme.core.CaptureUi
import sh.boulderme.core.GymUi
import sh.boulderme.core.LapMap
import sh.boulderme.core.LevelUi
import sh.boulderme.core.LocateUi
import sh.boulderme.core.Phase
import sh.boulderme.core.CAPTURE_SUFFIX
import sh.boulderme.core.captureName
import sh.boulderme.core.unplacedSaid
import sh.boulderme.core.SceneryWalk
import sh.boulderme.core.Units
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

private val SHADE = Color(0xB0000000)

/**
 * How the turn on the spot is going: a ring of the directions round you, the way you face at the top (read ones green,
 * ones to face again orange); how still the phone is, against what it should stay under; and how well the directions
 * read so far agree.
 */
@Composable
private fun LevelGauges(l: LevelUi) {
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
        Canvas(Modifier.size(64.dp)) {
            val n = l.faced.size
            val step = 360f / n
            val w = size.width * 0.14f
            val inset = w / 2
            for (i in 0 until n) {
                // anticlockwise as seen from above is a turn to the left: on the ring, to the left of the top
                val mid = -90f - (i - l.facing.coerceAtLeast(0)) * step
                val color = when (l.faced[i]) { 2 -> GOOD; 3 -> WARN; 1 -> Color.White.copy(alpha = 0.6f); else -> Color.White.copy(alpha = 0.2f) }
                drawArc(color, mid - step / 2 + 2f, step - 4f, false, topLeft = Offset(inset, inset),
                    size = androidx.compose.ui.geometry.Size(size.width - w, size.height - w), style = Stroke(w))
            }
            // you, facing the top
            val c = Offset(size.width / 2, size.height / 2)
            drawPath(Path().apply { moveTo(c.x, c.y - size.height * 0.22f); lineTo(c.x - size.width * 0.1f, c.y + size.height * 0.08f)
                lineTo(c.x + size.width * 0.1f, c.y + size.height * 0.08f); close() }, Color.White)
        }
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            // how still: the bar runs to three times what's acceptable, with a mark at it
            val top = l.wobbleOk * 3
            Canvas(Modifier.fillMaxWidth().height(8.dp)) {
                drawRect(Color.White.copy(alpha = 0.2f))
                val k = (l.wobbleNow / top).coerceIn(0.0, 1.0).toFloat()
                val color = if (l.tooFast || l.wobbleNow > 2 * l.wobbleOk) BAD else if (l.wobbleNow > l.wobbleOk) WARN else GOOD
                drawRect(color, size = androidx.compose.ui.geometry.Size(size.width * k, size.height))
                val avg = (l.wobbleTurn / top).coerceIn(0.0, 1.0).toFloat() * size.width
                drawLine(Color.White.copy(alpha = 0.7f), Offset(avg, 0f), Offset(avg, size.height), 2f)
                val ok = size.width / 3
                drawLine(Color.White, Offset(ok, -2f), Offset(ok, size.height + 2f), 3f)
            }
            Text(l.steadyText(), color = if (l.tooFast) WARN else Color.White, style = MaterialTheme.typography.bodySmall)
            Text(l.agreeText(), color = l.agreeDeg?.let { if (it <= l.agreeOk) GOOD else WARN } ?: Color.White, style = MaterialTheme.typography.bodySmall)
            Text(l.limitText(), color = if (l.helps) Color.White.copy(alpha = 0.8f) else WARN, style = MaterialTheme.typography.bodySmall)
            l.redoText()?.let { Text(it, color = WARN, style = MaterialTheme.typography.bodySmall) }
        }
    }
}

/**
 * Touches on the camera's view: a tap is a tap (on the small model, or the rock); while the small model shows, one
 * finger dragged turns it and two pinch it bigger or smaller and move it, as the site's viewer does a mesh.
 */
private class ModelTouch(ctx: android.content.Context, private val c: ArController) : android.view.View.OnTouchListener {
    private val slop = android.view.ViewConfiguration.get(ctx).scaledTouchSlop
    private val scale = android.view.ScaleGestureDetector(ctx, object : android.view.ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(d: android.view.ScaleGestureDetector): Boolean { if (c.modelShown()) c.zoom(d.scaleFactor, d.focusX, d.focusY); return true }
    })
    private var downX = 0f; private var downY = 0f
    private var lastX = 0f; private var lastY = 0f
    private var moved = false; private var multi = false

    /** The middle of the fingers down, leaving out one being lifted. */
    private fun middle(e: MotionEvent): Pair<Float, Float> {
        val up = if (e.actionMasked == MotionEvent.ACTION_POINTER_UP) e.actionIndex else -1
        var x = 0f; var y = 0f; var n = 0
        for (i in 0 until e.pointerCount) if (i != up) { x += e.getX(i); y += e.getY(i); n++ }
        return if (n == 0) e.x to e.y else x / n to y / n
    }

    override fun onTouch(v: android.view.View, e: MotionEvent): Boolean {
        scale.onTouchEvent(e)
        val (x, y) = middle(e)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { downX = x; downY = y; moved = false; multi = false }
            MotionEvent.ACTION_POINTER_DOWN, MotionEvent.ACTION_POINTER_UP -> multi = true
            MotionEvent.ACTION_MOVE -> {
                if (!moved && kotlin.math.hypot(x - downX, y - downY) > slop) moved = true
                if ((moved || multi) && c.modelShown()) {
                    if (e.pointerCount == 1) c.orbit(x - lastX, y - lastY) else c.pan(lastX, lastY, x, y)
                }
            }
            MotionEvent.ACTION_UP -> if (!moved && !multi) c.tap(e.x, e.y)
        }
        lastX = x; lastY = y
        return true
    }
}

/**
 * The owner's view of how lining up by itself is going: what the last view came to and all of them so far, and what the
 * dots and rings drawn over the picture are (FeatureRenderer, whose colours these are).
 */
@Composable
private fun LocateLines(l: LocateUi) {
    val small = MaterialTheme.typography.bodySmall
    fun rgb(c: FloatArray) = Color(c[0], c[1], c[2])
    Text(androidx.compose.ui.text.buildAnnotatedString {
        append(l.viewText())
        if (l.view > 0) { append(": "); pushStyle(androidx.compose.ui.text.SpanStyle(color = if (l.placed) GOOD else WARN)); append(if (l.placed) "placed" else "not placed"); pop() }
    }, color = Color.White, style = small)
    Text(l.allText(), color = Color.White, style = small)
    Text(androidx.compose.ui.text.buildAnnotatedString {
        fun word(text: String, c: Color) { pushStyle(androidx.compose.ui.text.SpanStyle(color = c)); append(text); pop() }
        word("● this view's features", rgb(FeatureRenderer.LIVE[1])); append("  "); word("○ the mesh's points", rgb(FeatureRenderer.MODEL[1])); append("  ")
        word("green", rgb(FeatureRenderer.LIVE[2])); append(": matched, and agreeing on where the camera is · small and faint: matched to nothing · lines: a match's feature to its point, while the mesh is near them")
    }, color = Color.White.copy(alpha = 0.85f), style = small)
}

/**
 * A gym climb's colour, as a swatch, with how many of its holds have been found and photographed close up, and how widely
 * its colour is taken (for holds of every colour, the colour new ones are ringed in); and under it the gym's library,
 * if the phone has it.
 */
@Composable
private fun GymLine(g: GymUi) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        // the climb's colour; or, of holds of every colour, the colour new ones are ringed in, while only those are asked for
        if (!g.all || (g.newOnly && g.library >= 0)) Box(Modifier.size(14.dp).background(Color(0xFF000000 or g.rgb.toLong()), RoundedCornerShape(3.dp)))
        Text(g.line(), color = Color.White, style = MaterialTheme.typography.bodySmall)
    }
    g.libraryLine()?.let { Text(it, color = Color.White.copy(alpha = 0.85f), style = MaterialTheme.typography.bodySmall) }
}

/** The camera with the mesh and what's left to photograph drawn over it, the hint, and the few buttons a capture has. */
@OptIn(ExperimentalLayoutApi::class)
@SuppressLint("ClickableViewAccessibility")
@Composable
fun CaptureScreen(a: MainActivity, what: Screen.Capture, go: (Screen) -> Unit) {
    var ui by remember { mutableStateOf(CaptureUi()) }
    var failed by remember { mutableStateOf<String?>(null) }
    var leaving by remember { mutableStateOf(false) }
    var skipping by remember { mutableStateOf<String?>(null) }     // what going without the turn costs, while that's asked
    var checking by remember { mutableStateOf<List<ReviewHold>?>(null) }    // a gym climb's holds found, being checked
    // for chosen holds of sets of beta (FOCUS): those, as one set; carried on, as the capture chose them
    val plan = remember {
        what.mesh?.let { a.store.plan(it) }?.let { p ->
            val focus = what.focus ?: what.reopen?.takeIf { what.set == BetaDrafts.FOCUS }?.let { a.store.contents(it).second?.detail }?.let { Focus(it.sets, it.left) }
            focus?.let { BetaDrafts.focused(p, it) } ?: p
        }
    }
    val guide = remember { what.mesh?.let { a.store.guide(it) } }
    if (what.mesh != null && (plan == null || guide == null)) {
        Column(Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("This mesh's download can't be read. Remove it and get it again.", color = BAD)
            Button(onClick = { go(Screen.Home) }) { Text("Back") }
        }
        return
    }
    val controller = remember { ArController(a, a.store, a.sensors, plan, guide, if (what.reopen != null || what.splat) what.name else what.locateOnly?.let { what.name.removeSuffix(CAPTURE_SUFFIX) + " (line-up test: $it only)" } ?: captureName(what.name), what.set, what.reopen, locators(a, plan).filter { what.locateOnly == null || it.first == what.locateOnly }, what.gym, what.holds, what.sweep, locateTest = what.locateOnly != null, splat = what.splat) { ui = it } }
    val view = remember {
        GLSurfaceView(a).apply {
            preserveEGLContextOnPause = true
            setEGLContextClientVersion(2)
            setEGLConfigChooser(8, 8, 8, 8, 16, 0)
            setRenderer(controller)
            renderMode = GLSurfaceView.RENDERMODE_CONTINUOUSLY
            keepScreenOn = true
            setOnTouchListener(ModelTouch(a, controller))
        }
    }
    DisposableEffect(Unit) {
        val watch = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> { failed = controller.resume(); if (failed == null) view.onResume() }
                Lifecycle.Event.ON_PAUSE -> { view.onPause(); controller.pause() }
                else -> {}
            }
        }
        DebugSender.capturing = true        // the owner's traces wait until it's over (DebugSender)
        a.lifecycle.addObserver(watch)      // which brings it up to the activity's state: resumed, so it starts now
        onDispose { a.lifecycle.removeObserver(watch); view.onPause(); controller.pause(); controller.close(); DebugSender.capturing = false; DebugSender.soon(a.store, a.api) }
    }
    BackHandler { leaving = true }

    Box(Modifier.fillMaxSize()) {
        AndroidView(factory = { view }, modifier = Modifier.fillMaxSize())
        if (ui.flash) Box(Modifier.fillMaxSize().background(Color.White.copy(alpha = 0.45f)))      // a photo being taken
        // which way to turn, when what's wanted is out of the picture
        if ((ui.phase == Phase.CAPTURE || ui.phase == Phase.SCENERY) && hypot(ui.turnX, ui.turnY) > 0.3) Canvas(Modifier.align(Alignment.Center).size(120.dp)) {
            val angle = atan2(-ui.turnY, ui.turnX).toFloat()        // the screen's y runs down
            val c = Offset(size.width / 2, size.height / 2); val r = size.width * 0.45f
            fun at(da: Float, k: Float) = Offset(c.x + r * k * cos(angle + da), c.y + r * k * sin(angle + da))
            drawPath(Path().apply { val tip = at(0f, 1f); val l = at(2.5f, 0.6f); val rr = at(-2.5f, 0.6f); moveTo(tip.x, tip.y); lineTo(l.x, l.y); lineTo(rr.x, rr.y); close() }, Color.White.copy(alpha = 0.9f))
        }
        Column(Modifier.fillMaxSize().safeDrawingPadding().padding(10.dp), verticalArrangement = Arrangement.SpaceBetween) {
            Column(Modifier.fillMaxWidth().background(SHADE, RoundedCornerShape(10.dp)).padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(failed ?: ui.text, color = if (failed != null) BAD else Color.White, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.titleMedium)
                if (ui.target.isNotEmpty()) Text(ui.target, color = Color.White, style = MaterialTheme.typography.bodySmall)
                if (ui.note.isNotEmpty()) Text(ui.note, color = if (ui.note.startsWith("Not kept")) WARN else Color.White, style = MaterialTheme.typography.bodySmall)
                ui.locate?.takeIf { failed == null }?.let { LocateLines(it) }
                if (ui.phase == Phase.LEVEL && failed == null && ui.tracking) {
                    LinearProgressIndicator(progress = { ui.done.toFloat() / ui.total.coerceAtLeast(1) }, modifier = Modifier.fillMaxWidth())
                    Text("${ui.done} of ${ui.total} directions faced", color = Color.White, style = MaterialTheme.typography.bodySmall)
                    ui.level?.let { LevelGauges(it) }
                }
                ui.gym?.let { g -> if (ui.phase == Phase.CAPTURE) GymLine(g) }
                ui.gym?.takeIf { it.unchecked > 0 && ui.phase == Phase.CAPTURE }?.let { g ->
                    Text(g.uncheckedLine(), color = WARN, style = MaterialTheme.typography.bodySmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Button(onClick = { checking = controller.gymToCheck() }) { Text("Check them") }
                        FilledTonalButton(onClick = { controller.gymCheck(null, emptyList()) }) { Text("Keep all") }
                        FilledTonalButton(onClick = { controller.gymCheck(emptyList(), null) }) { Text("Reject all") }
                    }
                }
                if (ui.phase == Phase.CAPTURE && ui.map != null) Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    LapMapView(ui.map!!)
                    Text(listOfNotNull("${ui.stops} stop${if (ui.stops == 1) "" else "s"}", "${ui.kept} photos", if (ui.rejected > 0) "${ui.rejected} not kept" else null).joinToString(" · "),
                        color = Color.White, style = MaterialTheme.typography.bodySmall)
                }
                else if (ui.phase == Phase.CAPTURE && ui.total > 0) {
                    LinearProgressIndicator(progress = { ui.done.toFloat() / ui.total }, modifier = Modifier.fillMaxWidth())
                    Text(listOfNotNull("${ui.done}/${ui.total} ${if (ui.guided || ui.sweep) "parts" else ui.gym?.takeIf { ui.holdsOnly }?.counted() ?: "sides and spots"}", if (ui.holds > 0 && ui.guided) "${ui.holdsDone}/${ui.holds} holds" else null,
                        "${ui.kept} photos", if (ui.rejected > 0) "${ui.rejected} not kept" else null).joinToString(" · "), color = Color.White, style = MaterialTheme.typography.bodySmall)
                }
                if (ui.phase == Phase.SCENERY) {
                    LinearProgressIndicator(progress = { ui.done.toFloat() / ui.total.coerceAtLeast(1) }, modifier = Modifier.fillMaxWidth())
                    Text(if (ui.splat) "${ui.done}/${ui.total} directions round the middle · ${ui.scenery} frames · walking ${Units.metres(ui.ringM)} out"
                        else "${ui.done}/${ui.total} directions round the rock · ${ui.scenery} frames of the scenery (a backdrop: they needn't be perfect)",
                        color = Color.White, style = MaterialTheme.typography.bodySmall)
                }
                // what became of the turn's down when the tracking lost its place
                if (ui.downNote.isNotEmpty()) Text(ui.downNote, color = if (ui.turnAgain) WARN else Color.White, style = MaterialTheme.typography.bodySmall)
                // what the last photo's readings lacked, which it was kept in spite of
                if (ui.phase == Phase.CAPTURE && ui.sensors.isNotEmpty()) Text(ui.sensors, color = WARN, style = MaterialTheme.typography.bodySmall)
            }
            FlowRow(Modifier.fillMaxWidth().background(SHADE, RoundedCornerShape(10.dp)).padding(8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally)) {
                if (ui.downNote.isNotEmpty() && ui.phase != Phase.LEVEL) {
                    if (ui.turnAgain) Button(onClick = { controller.turnAgain() }) { Text("Turn again") }
                    FilledTonalButton(onClick = { controller.dismissDownNote() }) { Text(if (ui.turnAgain) "Not now" else "OK") }
                }
                when (ui.phase) {
                    Phase.LEVEL -> {
                        ui.level?.let { l ->
                            FilledTonalButton(onClick = { controller.looser() }, enabled = l.canLooser) { Text("Looser") }
                            FilledTonalButton(onClick = { controller.stricter() }, enabled = l.canStricter) { Text("Stricter") }
                        }
                        TextButton(onClick = { skipping = controller.skipWarning() }) { Text("Skip: trust the phone's own") }
                        TextButton(onClick = { leaving = true }) { Text("Leave") }
                    }
                    Phase.GHOST, Phase.ROCK -> {
                        FilledTonalButton(onClick = { controller.turnGhost(45.0) }) { Text("Turn it") }
                        FilledTonalButton(onClick = { controller.bringGhost() }) { Text("Bring it here") }
                        if (ui.pairs > 0 || ui.phase == Phase.ROCK) TextButton(onClick = { controller.restartAlign() }) { Text("Start again") }
                    }
                    Phase.CONFIRM -> {
                        Button(onClick = { controller.confirmFit() }) { Text("It fits: start") }
                        FilledTonalButton(onClick = { controller.addSpot() }) { Text("Add a spot") }
                        TextButton(onClick = { controller.restartAlign() }) { Text("Start again") }
                    }
                    Phase.CAPTURE -> {
                        if (ui.askMore > 0) {
                            Button(onClick = { controller.more(true) }) { Text("Photograph ${if (ui.askMore == 1) "it" else "them"} too") }
                            FilledTonalButton(onClick = { controller.more(false) }) { Text("No") }
                        }
                        Button(onClick = { controller.shutter() }) { Text(if (ui.waiting) "Hold still…" else "Take") }
                        FilledTonalButton(onClick = { controller.setAuto(!ui.auto) }) { Text(if (ui.auto) "Auto: on" else "Auto: off") }
                        if (plan != null) {
                            if (ui.canSkip) FilledTonalButton(onClick = { controller.skip() }) { Text("Skip this") }
                            FilledTonalButton(onClick = { controller.toggleWide() }) { Text("Doing: ${ui.reach}") }
                            if (ui.canCard || ui.card) FilledTonalButton(onClick = { controller.toggleCard() }) { Text(if (ui.card) "No card" else "Card photo") }
                        }
                        ui.gym?.let { g ->
                            FilledTonalButton(onClick = { controller.gymTap("add") }) { Text(g.addLabel()) }
                            FilledTonalButton(onClick = { controller.gymTap("drop") }) { Text(g.dropLabel()) }
                            if (ui.canSkip && plan == null) FilledTonalButton(onClick = { controller.skip() }) { Text("Skip this") }
                            // only the holds new to the gym's library, ringed in magenta and asked for from every side
                            if (g.all || g.library >= 0) FilledTonalButton(onClick = { controller.gymNewOnly(!g.newOnly) }) { Text(g.newOnlyLabel()) }
                            if (g.colourMatters) {
                                FilledTonalButton(onClick = { controller.gymNarrower() }, enabled = g.tolerance > 0) { Text("Colour: narrower") }
                                FilledTonalButton(onClick = { controller.gymWider() }, enabled = g.tolerance < g.tolerances - 1) { Text("Colour: wider") }
                            }
                            // holds for the library: only those tapped, unless the others in the photos are asked for too (to check)
                            if (g.all) FilledTonalButton(onClick = { controller.gymOthers(!g.others) }) { Text(g.othersLabel()) }
                            if (g.finders.size > 1 && (!g.all || g.others)) FilledTonalButton(onClick = { controller.gymFinder(g.finders[(g.finders.indexOf(g.finder) + 1) % g.finders.size]) }) {
                                Text("Found by: ${g.finder}") }
                        }
                        if (ui.sweep) {         // a part of the wall, framed: one out of reach can be passed over
                            if (ui.canSkip && plan == null) FilledTonalButton(onClick = { controller.skip() }) { Text("Skip this") }
                        } else if (ui.holdsOnly) {     // nothing to walk round: the side of a hold being asked for can be left out
                            if (ui.side.isNotEmpty()) FilledTonalButton(onClick = { controller.blockSide() }) { Text("Can't get it from ${ui.side}") }
                        }
                        if (controller.sceneryOn) FilledTonalButton(onClick = { controller.startScenery() }) { Text(if (ui.scenery > 0) "Scenery (${ui.scenery})" else "Scenery") }
                        // away from Take, as it was easily pressed by mistake there; and once pressed and tapped, easily undone
                        if (ui.gym?.all != true) FilledTonalButton(onClick = { controller.toggleMarking() }) { Text(if (ui.marking) "Tap the hold…" else "Mark a hold") }      // holds for the library: Add a hold is that
                        if (ui.canUnmark) FilledTonalButton(onClick = { controller.unmark() }) { Text("Undo mark") }
                        Button(onClick = { leaving = true }, colors = ButtonDefaults.buttonColors(containerColor = GOOD)) { Text("Finish") }
                    }
                    Phase.SCENERY -> {
                        Button(onClick = { controller.shutter() }) { Text(if (ui.waiting) "Hold still…" else "Take") }      // a frame by hand, besides those it takes itself
                        if (ui.splat) {     // the scenery alone: nothing to go back to, but the walk can go further out or nearer in
                            FilledTonalButton(onClick = { controller.resizeWalk(true) }, enabled = ui.ringM < SceneryWalk.RING_MOST_M) { Text("Wider") }
                            FilledTonalButton(onClick = { controller.resizeWalk(false) }, enabled = ui.ringM > SceneryWalk.RING_LEAST_M) { Text("Narrower") }
                        } else FilledTonalButton(onClick = { controller.endScenery() }) { Text("Back to the rock") }
                        Button(onClick = { leaving = true }, colors = ButtonDefaults.buttonColors(containerColor = GOOD)) { Text("Finish") }
                    }
                    Phase.CENTRE -> {
                        if (ui.splat) {     // how far out the walk will go, before its middle is tapped
                            FilledTonalButton(onClick = { controller.resizeWalk(true) }, enabled = ui.ringM < SceneryWalk.RING_MOST_M) { Text("Wider") }
                            FilledTonalButton(onClick = { controller.resizeWalk(false) }, enabled = ui.ringM > SceneryWalk.RING_LEAST_M) { Text("Narrower") }
                        }
                        TextButton(onClick = { leaving = true }) { Text(if (ui.splat && ui.scenery > 0) "Finish" else "Leave") }
                    }
                    else -> TextButton(onClick = { leaving = true }) { Text("Leave") }
                }
            }
        }
    }

    checking?.let { holds ->
        CheckHoldsPanel(holds, a.store.captureDir(controller.id)) { keep ->
            checking = null
            if (keep != null) controller.gymCheck(keep, holds.map { it.id }.filter { it !in keep })
        }
    }

    skipping?.let { warning ->
        AlertDialog(onDismissRequest = { skipping = null },
            title = { KeepDialogInTopHalf(); Text("Go on without the turn?") },
            text = { Text(warning) },
            confirmButton = { TextButton(onClick = { skipping = null; controller.skipLevel() }) { Text("Skip it") } },
            dismissButton = { TextButton(onClick = { skipping = null }) { Text("Do the turn") } })
    }

    // what's kept: photos, or for the scenery alone, its frames (the turn's panorama's too)
    val kept = if (ui.splat) ui.scenery > 0 else ui.kept > 0
    if (leaving) AlertDialog(onDismissRequest = { leaving = false },
        title = { KeepDialogInTopHalf(); Text(if (kept) "Finish this capture?" else "Leave?") },
        text = { Text((if (ui.splat) (if (kept) "${ui.scenery} frames of the scenery kept" + (if (ui.done < ui.total) ", with ${ui.total - ui.done} of ${ui.total} directions still to do. What's there is still worth sending." else ".") else "No frames have been kept.")
            else if (ui.kept > 0) "${ui.kept} photos kept" + (if (ui.lapLeft.isNotEmpty()) ". ${ui.lapLeft}: what's there is still worth sending." else if (ui.map == null && ui.total > 0 && ui.done < ui.total) ", with ${ui.total - ui.done} of ${ui.total} still to do. What's there is still worth sending." else ".") else "No photos have been kept.") + ui.unplacedSaid()) },
        confirmButton = { TextButton(onClick = {
            leaving = false
            if (what.locateOnly != null) { controller.finish(); a.store.keepLineupTest(controller.id); go(Screen.Settings) }     // a test of lining up: kept apart, to upload for debugging
            else if (kept) { controller.finish(); go(Screen.Done(controller.id)) } else { controller.left(); a.store.deleteCapture(controller.id); go(Screen.Home) }
        }) { Text(if (kept) "Finish" else "Leave") } },
        dismissButton = { TextButton(onClick = { leaving = false }) { Text("Carry on") } })
}

/** A lap's map (LapMap), from above and turned with the phone: its stops, the phone and which way it faces, and the gaps round the rock in orange. */
@Composable
private fun LapMapView(map: LapMap) = Canvas(Modifier.size(96.dp).background(Color.Black.copy(alpha = 0.35f), RoundedCornerShape(8.dp))) {
    val d = map.drawn(size.width.toDouble(), size.height.toDouble())
    fun o(a: LapMap.At) = Offset(a.x.toFloat(), a.y.toFloat())
    val dp = density
    d.centre?.let { c ->
        if (d.ringR > 0) drawCircle(Color.White.copy(alpha = 0.25f), d.ringR.toFloat(), o(c), style = Stroke(1.5f * dp))
        drawCircle(Color.White.copy(alpha = 0.5f), 3f * dp, o(c))
    }
    for (g in d.gaps) drawPath(Path().apply { moveTo(g[0].x.toFloat(), g[0].y.toFloat()); for (p in g.drop(1)) lineTo(p.x.toFloat(), p.y.toFloat()) }, WARN, style = Stroke(3f * dp))
    for ((at, r) in d.stops) drawCircle(Color(0xFF7FD4FF), (r * dp).toFloat(), o(at))
    drawLine(Color.White, o(d.phone), o(d.tip), 2f * dp)
    drawCircle(Color.White, 4f * dp, o(d.phone))
}
