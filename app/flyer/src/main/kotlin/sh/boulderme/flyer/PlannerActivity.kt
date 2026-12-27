package sh.boulderme.flyer

import android.app.Activity
import android.content.ClipData
import android.content.Intent
import android.net.Uri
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
import java.io.File
import kotlin.concurrent.thread

/** FileProvider under a name of this app's own, so that it can't clash with one of DJI's. */
class PhotoProvider : FileProvider()

/**
 * The planner's page (planner.py, on this phone): flights are made from a photo taken now or already on the phone, drawn
 * on and approved here. It ends with the id of the flight chosen to fly (FLIGHT), if one was.
 */
class PlannerActivity : Activity() {
    private lateinit var web: WebView
    private var asked: ValueCallback<Array<Uri>>? = null        // the page's, for the photo it asked for
    private val taken by lazy { File(cacheDir, "taken/photo.jpg") }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        val wait = TextView(this).apply { text = "Opening the planner…"; textSize = 18f; gravity = Gravity.CENTER }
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
        asked?.onReceiveValue(got?.let { arrayOf(it) })
        asked = null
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
    }
}
