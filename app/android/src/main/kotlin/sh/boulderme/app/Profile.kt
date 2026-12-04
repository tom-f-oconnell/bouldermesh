package sh.boulderme.app

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.net.Uri
import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.exifinterface.media.ExifInterface
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import sh.boulderme.core.Profile
import sh.boulderme.core.Profiles
import sh.boulderme.core.Sharing
import sh.boulderme.core.Units
import java.io.ByteArrayOutputStream

/** Accounts' pictures got while the app is open, by their path (versioned: one changed is another path). */
private object Icons {
    val got = mutableStateMapOf<String, ImageBitmap>()
}

/** An account's picture, or its initials on a circle of its own colour (blues to purples: red, green and orange say how things went). */
@Composable
fun Avatar(a: MainActivity, p: Profile, size: Dp, onClick: (() -> Unit)? = null) {
    val path = Profiles.iconPath(p)
    if (path != null && path !in Icons.got) LaunchedEffect(path) {
        withContext(Dispatchers.IO) { runCatching { a.api.icon(p) }.getOrNull() }
            ?.let { BitmapFactory.decodeByteArray(it, 0, it.size) }?.let { Icons.got[path] = it.asImageBitmap() }
    }
    val m = Modifier.size(size).clip(CircleShape).let { if (onClick != null) it.clickable(onClick = onClick) else it }
    val pic = path?.let { Icons.got[it] }
    if (pic != null) Image(pic, contentDescription = p.name, modifier = m, contentScale = ContentScale.Crop)
    else Box(m.background(Color.hsl(Profiles.hue(p.id).toFloat(), 0.30f, 0.45f)), contentAlignment = Alignment.Center) {
        Text(Profiles.initials(p.name), color = Color.White, fontSize = (size.value * 0.42f).sp)
    }
}

/** A picked picture, stood the right way up and at most Profiles.ICON_PX across its shorter side, as JPEG base64. */
private fun pictureOf(a: MainActivity, uri: Uri): String? {
    val bytes = a.contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return null
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
    var sample = 1
    while (minOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= Profiles.ICON_PX) sample *= 2
    var bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample }) ?: return null
    val turn = when (runCatching { ExifInterface(bytes.inputStream()).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1) }.getOrDefault(1)) {
        ExifInterface.ORIENTATION_ROTATE_90 -> 90f; ExifInterface.ORIENTATION_ROTATE_180 -> 180f; ExifInterface.ORIENTATION_ROTATE_270 -> 270f; else -> 0f
    }
    val k = minOf(1f, Profiles.ICON_PX.toFloat() / minOf(bmp.width, bmp.height))
    if (turn != 0f || k < 1f) bmp = Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, Matrix().apply { postRotate(turn); postScale(k, k) }, true)
    val out = ByteArrayOutputStream()
    bmp.compress(Bitmap.CompressFormat.JPEG, 90, out)
    return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
}

/** A person: picture and name (opening their profile), and with `x` a button to take them off, so labelled. */
@Composable
private fun Person(a: MainActivity, p: Profile, open: (Profile) -> Unit, x: String? = null, onX: () -> Unit = {}) =
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Avatar(a, p, 32.dp) { open(p) }
        Text(p.name, modifier = Modifier.weight(1f).clickable { open(p) })
        if (x != null) TextButton(onClick = onX) { Text(x) }
    }

/**
 * The account's profile (picture, height, wingspan) and its sharing: whom it shares everything with, who shares with
 * it, uploads it was shown, and videos it's said to climb in. As the site's account panel has them.
 */
@Composable
fun ProfileScreen(a: MainActivity, go: (Screen) -> Unit) {
    var me by remember { mutableStateOf<Profile?>(null) }
    var sharing by remember { mutableStateOf<Sharing?>(null) }
    var failed by remember { mutableStateOf<String?>(null) }
    var noAccount by remember { mutableStateOf(false) }
    var height by remember { mutableStateOf("") }
    var span by remember { mutableStateOf("") }
    var sizesSaid by remember { mutableStateOf<Pair<String, Boolean>?>(null) }
    var picSaid by remember { mutableStateOf<String?>(null) }
    var query by remember { mutableStateOf("") }
    var found by remember { mutableStateOf<List<Profile>?>(null) }
    var asking by remember { mutableStateOf<Pair<String, () -> Unit>?>(null) }      // a question, and what Yes does
    var shown by remember { mutableStateOf<Profile?>(null) }                          // a profile opened
    val scope = rememberCoroutineScope()
    fun cmText(v: Double?) = Units.heightText(v)
    fun load() = scope.launch {
        failed = null
        try {
            val got = withContext(Dispatchers.IO) { a.api.me() }
            if (got == null) { noAccount = true; return@launch }
            me = got; height = cmText(got.heightCm); span = cmText(got.wingspanCm)
            sharing = withContext(Dispatchers.IO) { a.api.sharing() }
        } catch (e: Exception) { failed = e.message ?: "it couldn't be asked" }
    }
    fun change(what: suspend () -> Sharing) = scope.launch {
        try { sharing = withContext(Dispatchers.IO) { what() }; query = ""; found = null } catch (e: Exception) { failed = e.message }
    }
    LaunchedEffect(Unit) { load() }
    LaunchedEffect(query) {
        if (Profiles.searchPath(query) == null) { found = null; return@LaunchedEffect }
        delay(300)
        found = withContext(Dispatchers.IO) { runCatching { a.api.findUsers(query) }.getOrNull() }
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) scope.launch {
            picSaid = "Sending…"
            picSaid = try {
                val data = withContext(Dispatchers.IO) { pictureOf(a, uri) } ?: throw Exception("that picture couldn't be read")
                me = withContext(Dispatchers.IO) { a.api.setIcon(data) }; null
            } catch (e: Exception) { "Couldn't keep that picture: ${e.message}" }
        }
    }
    Page("Profile and sharing", back = { go(Screen.Settings) }) {
        if (noAccount) { Text(Profiles.NO_ACCOUNT); return@Page }
        failed?.let { Text(it, color = BAD); OutlinedButton(onClick = { load() }) { Text("Try again") } }
        val p = me ?: run { if (failed == null) Text("Loading…"); return@Page }
        Section("Profile")
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Avatar(a, p, 72.dp)
            Column {
                Text(p.name, style = MaterialTheme.typography.titleMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { pick.launch("image/*") }) { Text(if (p.icon != null) "Change picture" else "Add a picture") }
                    if (p.icon != null) TextButton(onClick = {
                        scope.launch { picSaid = try { me = withContext(Dispatchers.IO) { a.api.setIcon(null) }; null } catch (e: Exception) { e.message } }
                    }) { Text("Remove it") }
                }
            }
        }
        picSaid?.let { Text(it, color = if (it == "Sending…") MaterialTheme.colorScheme.onSurfaceVariant else BAD) }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(height, { height = it; sizesSaid = null }, label = { Text(Profiles.label("Height")) }, placeholder = { if (Units.imperial) Text("5'9\"") }, singleLine = true, modifier = Modifier.weight(1f),
                keyboardOptions = KeyboardOptions(keyboardType = if (Units.imperial) KeyboardType.Text else KeyboardType.Decimal))
            OutlinedTextField(span, { span = it; sizesSaid = null }, label = { Text(Profiles.label("Wingspan")) }, placeholder = { if (Units.imperial) Text("5'11\"") }, singleLine = true, modifier = Modifier.weight(1f),
                keyboardOptions = KeyboardOptions(keyboardType = if (Units.imperial) KeyboardType.Text else KeyboardType.Decimal))
        }
        val (h, hWhy) = Profiles.cm(height, p.heightCm, Profiles.HEIGHT_CM, "Height")
        val (s, sWhy) = Profiles.cm(span, p.wingspanCm, Profiles.SPAN_CM, "Wingspan")
        val why = hWhy ?: sWhy
        Button(enabled = why == null && (h != p.heightCm || s != p.wingspanCm), onClick = {
            scope.launch {
                sizesSaid = try { me = withContext(Dispatchers.IO) { a.api.setSizes(h, s) }; "Saved." to true } catch (e: Exception) { (e.message ?: "not saved") to false }
            }
        }) { Text("Save") }
        (why?.let { it to false } ?: sizesSaid)?.let { Text(it.first, color = if (it.second) GOOD else BAD) }
        Text(Profiles.SIZES_SAID, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

        val sh = sharing ?: return@Page
        Section("Sharing")
        Text(Profiles.SHARES_SAID)
        if (sh.shares.isEmpty()) Text(Profiles.NO_ONE, color = MaterialTheme.colorScheme.onSurfaceVariant)
        for (u in sh.shares) Person(a, u, { shown = it }, "Stop") {
            asking = Profiles.stopAsk(u.name) to { change { a.api.share(u.id, false) } }
        }
        OutlinedTextField(query, { query = it }, label = { Text("Share with someone: their name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        found?.let { list ->
            if (list.isEmpty()) Text(Profiles.NOT_FOUND, color = MaterialTheme.colorScheme.onSurfaceVariant)
            for (u in list) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.fillMaxWidth().clickable { asking = Profiles.shareAsk(u.name) to { change { a.api.share(u.id, true) } } }) {
                Avatar(a, u, 32.dp)
                Text(u.name, modifier = Modifier.weight(1f))
                Text("Share", color = MaterialTheme.colorScheme.primary)
            }
        }
        if (sh.sharedWithMe.isNotEmpty()) {
            Section("Sharing everything with me")
            for (u in sh.sharedWithMe) Person(a, u, { shown = it })
        }
        if (sh.shown.isNotEmpty()) {
            Section("Uploads shown to me")
            for (u in sh.shown) Row(verticalAlignment = Alignment.CenterVertically) {
                Text(Profiles.shownSaid(u), modifier = Modifier.weight(1f))
                val mesh = u.mesh
                if (mesh != null) TextButton(onClick = { go(Screen.Viewer(mesh, u.name, back = Screen.Profile)) }) { Text("View") }
                else Text("not meshed yet", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        if (sh.tagged.isNotEmpty()) {
            Section("Videos I'm said to climb in")
            for (t in sh.tagged) Row(verticalAlignment = Alignment.CenterVertically) {
                Text(Profiles.taggedSaid(t), modifier = Modifier.weight(1f))
                t.mesh?.let { m -> TextButton(onClick = { go(Screen.Viewer(m, t.projectName ?: t.name, back = Screen.Profile)) }) { Text("View") } }
                TextButton(onClick = { change { a.api.untag(t) } }) { Text("Not me") }
            }
        }
    }
    asking?.let { (words, yes) ->
        AlertDialog(onDismissRequest = { asking = null }, text = { Text(words) },
            confirmButton = { TextButton(onClick = { asking = null; yes() }) { Text("Yes") } },
            dismissButton = { TextButton(onClick = { asking = null }) { Text("Cancel") } })
    }
    shown?.let { u ->
        AlertDialog(onDismissRequest = { shown = null }, confirmButton = { TextButton(onClick = { shown = null }) { Text("Close") } },
            text = {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    Avatar(a, u, 96.dp)
                    Column {
                        Text(u.name, style = MaterialTheme.typography.titleMedium)
                        Text(Profiles.sizeSaid(u).ifEmpty { "No height or wingspan given." }, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            })
    }
}
