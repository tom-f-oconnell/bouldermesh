package sh.boulderme.flyer

import android.app.Activity
import android.content.ClipData
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.view.Gravity
import android.view.ViewGroup
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.TextView
import androidx.core.content.FileProvider
import androidx.exifinterface.media.ExifInterface
import java.io.File
import kotlin.concurrent.thread

/** FileProvider under a name of this app's own, so that it can't clash with one of DJI's. */
class PhotoProvider : FileProvider()

/**
 * The planner's page (planner.py, on this phone): flights are made from a photo taken now or already on the phone, drawn
 * on and approved here. It ends with the id of the flight chosen to fly (FLIGHT), if one was. It's in a process of its own
 * (the manifest says why), so what it leaves for flying is in files alone.
 */
class PlannerActivity : Activity() {
    private lateinit var web: WebView
    private var asked: ValueCallback<Array<Uri>>? = null        // the page's, for the photo it asked for
    private val taken by lazy { File(cacheDir, "taken/photo.jpg") }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        val wait = TextView(this).apply { text = "Opening the planner…"; textSize = 18f; gravity = Gravity.CENTER }
        if (Build.VERSION.SDK_INT >= 28 && !named) { WebView.setDataDirectorySuffix("planner"); named = true }      // two processes can't share a web view's data
        if (BuildConfig.DEBUG) WebView.setWebContentsDebuggingEnabled(true)     // ci/flyer-planner.mjs drives the page through it
        web = WebView(this)
        setContentView(FrameLayout(this).apply {
            fitsSystemWindows = true
            addView(web, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            addView(wait, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        })
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val path = request.url.path ?: ""
                val fly = Regex("/fly/([0-9a-f]{12})").matchEntire(path)
                if (fly != null) setResult(RESULT_OK, Intent().putExtra(FLIGHT, fly.groupValues[1]))
                if (fly != null || path == "/close") { finish(); return true }
                return request.url.host != "127.0.0.1"      // the page links nowhere else
            }
            override fun onPageFinished(view: WebView, url: String) { wait.visibility = TextView.GONE }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, back: ValueCallback<Array<Uri>>, what: FileChooserParams): Boolean {
                asked?.onReceiveValue(null)
                asked = back
                askPhoto()
                return true
            }
        }
        thread(name = "planner's start") {
            val opened = runCatching { Flights(this).planner() }
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                opened.onSuccess { web.loadUrl(it) }.onFailure { wait.text = "The planner didn't start: ${it.message}" }
            }
        }
    }

    /** A photo from the phone, or one taken now with its camera app: the choice is Android's own sheet. */
    private fun askPhoto() {
        val choose = Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*")
        taken.parentFile?.mkdirs(); taken.delete()
        val to = FileProvider.getUriForFile(this, "$packageName.photos", taken)
        val both = Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION
        // granted to each camera app by name too: a chooser passes on the flags of the intent it was opened with alone
        val take = packageManager.queryIntentActivities(Intent(MediaStore.ACTION_IMAGE_CAPTURE), 0).map { found ->
            val app = found.activityInfo
            grantUriPermission(app.packageName, to, both)
            Intent(MediaStore.ACTION_IMAGE_CAPTURE).setClassName(app.packageName, app.name).putExtra(MediaStore.EXTRA_OUTPUT, to)
                .addFlags(both).apply { clipData = ClipData.newRawUri("", to) }
        }
        val sheet = Intent.createChooser(choose, "A photo of the wall").putExtra(Intent.EXTRA_INITIAL_INTENTS, take.toTypedArray())
        try { startActivityForResult(sheet, PHOTO) } catch (e: Exception) { asked?.onReceiveValue(null); asked = null }
    }

    @Deprecated("Activity's own way, as this app has no AndroidX activities")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        super.onActivityResult(code, result, data)
        if (code != PHOTO) return
        // a camera app says nothing back of where it put the photo: it's in the file it was given
        val got = if (result != RESULT_OK) null else data?.data ?: taken.takeIf { it.length() > 0 }?.let { FileProvider.getUriForFile(this, "$packageName.photos", it) }
        val back = asked ?: return
        asked = null
        if (got == null) return back.onReceiveValue(null)
        thread(name = "photo") {
            val readable = runCatching { asJpeg(got) }.onFailure { android.util.Log.w("flyer", "the photo couldn't be made a JPEG", it) }.getOrDefault(got)
            runOnUiThread { if (!isDestroyed) back.onReceiveValue(arrayOf(readable)) }
        }
    }

    /**
     * The photo as something the planner reads: a JPEG or PNG as it is, anything else Android can show (HEIC, AVIF, WebP) made
     * into a JPEG, upright, with what it said of its lens, place and direction.
     */
    private fun asJpeg(photo: Uri): Uri {
        val head = ByteArray(4)
        contentResolver.openInputStream(photo)!!.use { it.read(head) }
        if (head[0] == 0xFF.toByte() && head[1] == 0xD8.toByte() || head[0] == 0x89.toByte() && head[1] == 'P'.code.toByte()) return photo
        val bitmap = if (Build.VERSION.SDK_INT >= 28) ImageDecoder.decodeBitmap(ImageDecoder.createSource(contentResolver, photo)) { d, about, _ ->
            d.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            var less = 1
            while (about.size.width.toLong() * about.size.height / (less * less) > 30_000_000) less++       // memory
            d.setTargetSampleSize(less)
        } else contentResolver.openInputStream(photo)!!.use { BitmapFactory.decodeStream(it) } ?: error("not a picture")
        val file = File(cacheDir, "taken/made.jpg").apply { parentFile?.mkdirs() }
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.JPEG, 95, it) }
        bitmap.recycle()
        runCatching {
            val from = contentResolver.openInputStream(photo)!!.use { ExifInterface(it) }
            val to = ExifInterface(file)
            KEPT.forEach { tag -> from.getAttribute(tag)?.let { to.setAttribute(tag, it) } }
            to.saveAttributes()
        }
        return FileProvider.getUriForFile(this, "$packageName.photos", file)
    }

    @Deprecated("as above")
    override fun onBackPressed() {
        // from a flight back to the list, whichever pages were gone through; from the list, back to flying
        if (web.url?.contains("/flight/") == true) web.evaluateJavascript("document.querySelector('#up').click()", null) else finish()
    }

    override fun onDestroy() { asked?.onReceiveValue(null); web.destroy(); super.onDestroy() }

    companion object {
        const val FLIGHT = "flight"
        private const val PHOTO = 1
        private var named = false       // once a process
        private val KEPT = listOf(ExifInterface.TAG_FOCAL_LENGTH_IN_35MM_FILM, ExifInterface.TAG_GPS_LATITUDE, ExifInterface.TAG_GPS_LATITUDE_REF,
            ExifInterface.TAG_GPS_LONGITUDE, ExifInterface.TAG_GPS_LONGITUDE_REF, ExifInterface.TAG_GPS_IMG_DIRECTION,
            ExifInterface.TAG_GPS_IMG_DIRECTION_REF, ExifInterface.TAG_DATETIME_ORIGINAL)
    }
}
