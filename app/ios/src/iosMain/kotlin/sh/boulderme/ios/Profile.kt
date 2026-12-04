package sh.boulderme.ios

import kotlinx.cinterop.ExperimentalForeignApi
import kotlinx.cinterop.useContents
import platform.CoreGraphics.CGRectMake
import platform.CoreGraphics.CGSizeMake
import platform.UIKit.NSTextAlignmentCenter
import platform.Foundation.base64EncodedStringWithOptions
import platform.UIKit.NSLayoutConstraint
import platform.UIKit.UIColor
import platform.UIKit.UIFont
import platform.UIKit.UIGraphicsImageRenderer
import platform.UIKit.UIImage
import platform.UIKit.UIImageJPEGRepresentation
import platform.UIKit.UIImagePickerController
import platform.UIKit.UIImagePickerControllerDelegateProtocol
import platform.UIKit.UIImagePickerControllerOriginalImage
import platform.UIKit.UIImagePickerControllerSourceType
import platform.UIKit.UIImageView
import platform.UIKit.UIKeyboardTypeDecimalPad
import platform.UIKit.UIKeyboardTypeNumbersAndPunctuation
import platform.UIKit.UILabel
import platform.UIKit.UINavigationControllerDelegateProtocol
import platform.UIKit.UIView
import platform.UIKit.UIViewContentMode
import platform.UIKit.secondaryLabelColor
import platform.darwin.NSObject
import sh.boulderme.core.Profile
import sh.boulderme.core.Profiles
import sh.boulderme.core.Sharing
import sh.boulderme.core.Units

/** Accounts' pictures got while the app is open, by their path (versioned: one changed is another path). */
private val icons = mutableMapOf<String, UIImage>()

/**
 * An account's picture, `side` points across, or its initials on a circle of its own colour (blues to purples: red,
 * green and orange say how things went); the picture comes into it once got.
 */
@OptIn(ExperimentalForeignApi::class)
fun avatarView(app: App, p: Profile, side: Double): UIView {
    val box = UIView()
    box.clipsToBounds = true
    box.layer.cornerRadius = side / 2
    val (r, g, b) = Profiles.rgb(p.id)
    box.backgroundColor = UIColor.colorWithRed(r, g, b, 1.0)
    val letters = UILabel()
    letters.text = Profiles.initials(p.name)
    letters.textColor = UIColor.whiteColor
    letters.font = UIFont.boldSystemFontOfSize(side * 0.42)
    letters.textAlignment = NSTextAlignmentCenter
    letters.setFrame(CGRectMake(0.0, 0.0, side, side))
    box.addSubview(letters)
    val pic = UIImageView()
    pic.contentMode = UIViewContentMode.UIViewContentModeScaleAspectFill
    pic.setFrame(CGRectMake(0.0, 0.0, side, side))
    box.addSubview(pic)
    box.translatesAutoresizingMaskIntoConstraints = false
    NSLayoutConstraint.activateConstraints(listOf(box.widthAnchor.constraintEqualToConstant(side), box.heightAnchor.constraintEqualToConstant(side)))
    val path = Profiles.iconPath(p) ?: return box
    icons[path]?.let { pic.image = it; return box }
    app.api.icon(p) { bytes -> bytes?.let { UIImage.imageWithData(it.toData()) }?.let { icons[path] = it; pic.image = it } }
    return box
}

/** A picked picture, drawn the right way up at most Profiles.ICON_PX across its shorter side, as JPEG base64. */
@OptIn(ExperimentalForeignApi::class)
private fun pictureOf(image: UIImage): String? {
    val (w, h) = image.size.useContents { width to height }
    if (w <= 0 || h <= 0) return null
    val k = minOf(1.0, Profiles.ICON_PX / minOf(w, h))
    val small = UIGraphicsImageRenderer(size = CGSizeMake(w * k, h * k)).imageWithActions { _ -> image.drawInRect(CGRectMake(0.0, 0.0, w * k, h * k)) }
    return UIImageJPEGRepresentation(small, 0.9)?.base64EncodedStringWithOptions(0u)
}

/** The photo library's picker's answer: a picture, or none. Held by its form, as the picker holds it weakly. */
class PicturePicked(private val then: (UIImage?) -> Unit) : NSObject(), UIImagePickerControllerDelegateProtocol, UINavigationControllerDelegateProtocol {
    override fun imagePickerController(picker: UIImagePickerController, didFinishPickingMediaWithInfo: Map<Any?, *>) {
        picker.dismissViewControllerAnimated(true, completion = null)
        then(didFinishPickingMediaWithInfo[UIImagePickerControllerOriginalImage] as? UIImage)
    }

    override fun imagePickerControllerDidCancel(picker: UIImagePickerController) {
        picker.dismissViewControllerAnimated(true, completion = null)
        then(null)
    }
}

/**
 * The account's profile (picture, height, wingspan) and its sharing: whom it shares everything with, who shares with
 * it, uploads it was shown, and videos it's said to climb in. As the site's account panel has them.
 */
class ProfileForm(private val app: App) : Form("Profile and sharing") {
    private var me: Profile? = null
    private var sharing: Sharing? = null
    private var failed: String? = null
    private var noAccount = false
    private var asked = false
    private var height = ""
    private var span = ""
    private var said: Pair<String, Boolean>? = null
    private var picker: PicturePicked? = null

    private fun cmText(v: Double?) = Units.heightText(v)

    override fun appear() {
        if (asked) return
        asked = true
        load()
    }

    private fun load() {
        failed = null
        app.api.me { got, why ->
            when {
                got != null -> {
                    me = got; height = cmText(got.heightCm); span = cmText(got.wingspanCm)
                    app.api.sharing { s, whyNot -> sharing = s; failed = whyNot; rebuild() }
                }
                why == null -> noAccount = true
                else -> failed = why
            }
            rebuild()
        }
    }

    private fun changed(s: Sharing?, why: String?) {
        if (s != null) sharing = s
        failed = why
        rebuild()
    }

    private fun person(p: Profile, vararg after: UIView) =
        row(avatarView(app, p, 32.0), makeButton(p.name, Look.PLAIN) { open(p) }, *after)

    private fun open(p: Profile) = screen.tell(p.name, Profiles.sizeSaid(p).ifEmpty { "No height or wingspan given." })

    private fun pickPicture() {
        val picked = PicturePicked { image ->
            picker = null
            val data = image?.let { pictureOf(it) } ?: return@PicturePicked
            said = "Sending the picture…" to true; rebuild()
            app.api.setIcon(data) { p, why -> if (p != null) me = p; said = if (why != null) "Couldn't keep that picture: $why" to false else null; rebuild() }
        }
        picker = picked
        val pick = UIImagePickerController()
        pick.sourceType = UIImagePickerControllerSourceType.UIImagePickerControllerSourceTypePhotoLibrary
        pick.delegate = picked
        screen.presentViewController(pick, animated = true, completion = null)
    }

    private fun shareWithSomeone() = screen.ask("Share with someone", "Their name", "Find") { text ->
        app.api.findUsers(text) { users, why ->
            when {
                users == null -> { failed = why; rebuild() }
                users.isEmpty() -> screen.tell("No one found", if (text.trim().length < Profiles.SEARCH_MIN) "Type two letters or more of their name." else Profiles.NOT_FOUND)
                else -> screen.choose("Share with", null, users.map { it.name }) { i ->
                    val u = users[i]
                    screen.confirm("Share with ${u.name}?", Profiles.shareAsk(u.name), "Share", "Cancel") { app.api.share(u.id, true, ::changed) }
                }
            }
        }
    }

    override fun build() {
        if (noAccount) { text(Profiles.NO_ACCOUNT); return }
        failed?.let { text(it, BAD); button("Try again") { load() } }
        val p = me ?: run { if (failed == null) text("Loading…", UIColor.secondaryLabelColor); return }
        section("Profile")
        row(avatarView(app, p, 72.0), makeLabel(p.name, bold = true))
        row(makeButton(if (p.icon != null) "Change picture" else "Add a picture") { pickPicture() },
            *(if (p.icon != null) arrayOf(makeButton("Remove it", Look.PLAIN) {
                app.api.setIcon(null) { got, why -> if (got != null) me = got; said = why?.let { it to false }; rebuild() }
            }) else emptyArray()))
        val pad = if (Units.imperial) UIKeyboardTypeNumbersAndPunctuation else UIKeyboardTypeDecimalPad
        text(Profiles.label("Height"), small = true)
        field(if (Units.imperial) "Height, as 5'9\"" else "Height in cm", height) { height = it }.keyboardType = pad
        text(Profiles.label("Wingspan"), small = true)
        field(if (Units.imperial) "Wingspan, as 5'11\"" else "Wingspan in cm", span) { span = it }.keyboardType = pad
        button("Save", Look.FILLED) {
            val (h, hWhy) = Profiles.cm(height, p.heightCm, Profiles.HEIGHT_CM, "Height")
            val (s, sWhy) = Profiles.cm(span, p.wingspanCm, Profiles.SPAN_CM, "Wingspan")
            val why = hWhy ?: sWhy
            if (why != null) { said = why to false; rebuild(); return@button }
            app.api.setSizes(h, s) { got, whyNot -> if (got != null) me = got; said = if (whyNot != null) whyNot to false else "Saved." to true; rebuild() }
        }
        said?.let { text(it.first, if (it.second) GOOD else BAD) }
        text(Profiles.SIZES_SAID, UIColor.secondaryLabelColor, small = true)

        val sh = sharing ?: return
        section("Sharing")
        text(Profiles.SHARES_SAID)
        if (sh.shares.isEmpty()) text(Profiles.NO_ONE, UIColor.secondaryLabelColor)
        for (u in sh.shares) person(u, makeButton("Stop", Look.PLAIN, color = BAD) {
            screen.confirm("Stop sharing?", Profiles.stopAsk(u.name), "Stop", "Cancel", danger = true) { app.api.share(u.id, false, ::changed) }
        })
        button("Share with someone…") { shareWithSomeone() }
        if (sh.sharedWithMe.isNotEmpty()) {
            section("Sharing everything with me")
            for (u in sh.sharedWithMe) person(u)
        }
        if (sh.shown.isNotEmpty()) {
            section("Uploads shown to me")
            for (u in sh.shown) {
                text(Profiles.shownSaid(u))
                val mesh = u.mesh
                if (mesh != null) button("View") { push(ViewerController(app, mesh, u.name)) } else text("Not meshed yet.", UIColor.secondaryLabelColor, small = true)
            }
        }
        if (sh.tagged.isNotEmpty()) {
            section("Videos I'm said to climb in")
            for (t in sh.tagged) {
                text(Profiles.taggedSaid(t))
                val view = t.mesh?.let { m -> makeButton("View") { push(ViewerController(app, m, t.projectName ?: t.name)) } }
                row(*listOfNotNull(view, makeButton("Not me", Look.PLAIN) { app.api.untag(t, ::changed) }).toTypedArray())
            }
        }
    }
}
