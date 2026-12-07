package sh.boulderme.ios

import platform.Foundation.NSData
import platform.Foundation.timeIntervalSince1970
import platform.Foundation.NSError
import platform.Foundation.NSHTTPURLResponse
import platform.Foundation.NSMutableData
import platform.Foundation.NSMutableURLRequest
import platform.Foundation.NSOperationQueue
import platform.Foundation.NSURL
import platform.Foundation.NSURLErrorCancelled
import platform.Foundation.NSURLErrorDomain
import platform.Foundation.NSURLSession
import platform.Foundation.NSURLSessionConfiguration
import platform.Foundation.NSURLSessionDataDelegateProtocol
import platform.Foundation.NSURLSessionDataTask
import platform.Foundation.NSURLSessionTask
import platform.Foundation.appendData
import platform.Foundation.uploadTaskWithRequest
import platform.darwin.NSObject
import platform.darwin.dispatch_async
import platform.darwin.dispatch_get_main_queue

/**
 * iOS's own sending of the app's files (a background URL session): what's handed to it goes on with the app suspended,
 * or ended by iOS, and the app is woken (AppDelegate.swift, backgroundEvents()) to hear how each went. The Uploader
 * hands it a capture's photos and scenery frames, each a request of its own from a file holding its form
 * (IosApi.form()), written for it and deleted once it's gone. All on the main thread.
 */
object Sending {
    const val SESSION = "sh.boulderme.app.uploads"

    /** One handed over, and how it went: its HTTP status (0: none came) and the server's answer, or why it failed. */
    class Sent(val id: String, val kind: String, val name: String, val code: Int, val answer: ByteArray, val error: String?, val cancelled: Boolean)

    /** Told of each that's gone, or failed. */
    var onSent: ((Sent) -> Unit)? = null

    private val bodies = Files.docs + "/sending"
    private val flying = HashSet<String>()     // keys (key()) of those handed over and not yet heard of
    private var made = 0L
    private val answers = HashMap<ULong, NSMutableData>()
    private var known = false       // whether `flying` holds those handed over before the app was last started
    private val waiting = ArrayList<() -> Unit>()
    private var woke: (() -> Unit)? = null

    private val session: NSURLSession by lazy {
        val config = NSURLSessionConfiguration.backgroundSessionConfigurationWithIdentifier(SESSION)
        config.sessionSendsLaunchEvents = true
        config.discretionary = false
        NSURLSession.sessionWithConfiguration(config, SendingDelegate(), NSOperationQueue.mainQueue)
    }

    private fun key(id: String, kind: String, name: String) = "$id\t$kind\t$name"

    /** Calls `then` once those handed over before the app last started are known (flying()), at once after the first. */
    fun ready(then: () -> Unit) {
        if (known) return then()
        waiting.add(then)
        if (waiting.size > 1) return
        session.getAllTasksWithCompletionHandler { tasks ->
            dispatch_async(dispatch_get_main_queue()) {
                val said = tasks.orEmpty().mapNotNull { (it as? NSURLSessionTask)?.taskDescription }
                said.forEach { flying.add(it.substringBeforeLast('\t')) }
                // bodies of those iOS dropped (the app swiped away ends its requests too)
                val kept = said.map { it.substringAfterLast('\t') }.toSet()
                for (id in Files.list(bodies)) for (f in Files.list("$bodies/$id")) if ("$id/$f" !in kept) Files.delete("$bodies/$id/$f")
                known = true
                waiting.toList().also { waiting.clear() }.forEach { it() }
            }
        }
    }

    /** The names of a capture's `kind` (photos or scenery) handed over and not yet heard of. */
    fun flying(id: String, kind: String): Set<String> =
        flying.mapNotNull { k -> k.split('\t').takeIf { it.size == 3 && it[0] == id && it[1] == kind }?.get(2) }.toSet()

    /**
     * Hands over a request with its body (IosApi.form()): sent over mobile data too if `cellular`, else once on Wi-Fi.
     * Answers why it couldn't be, or null.
     */
    fun send(id: String, kind: String, name: String, form: Pair<NSMutableURLRequest, NSData>, cellular: Boolean): String? {
        val (req, body) = form
        Files.mkdirs("$bodies/$id")
        // its own, should one taken back still be heard of after it's handed over again; said within `bodies`, as the
        // app's folder's path can change between its starts
        val file = "$id/$kind-${(platform.Foundation.NSDate().timeIntervalSince1970 * 1000).toLong()}-${++made}-$name"
        val path = "$bodies/$file"
        if (!Files.write(path, body)) return "there's no room on the phone to send it from"
        req.setAllowsCellularAccess(cellular)
        val task = session.uploadTaskWithRequest(req, fromFile = NSURL.fileURLWithPath(path))
        task.taskDescription = key(id, kind, name) + "\t" + file
        flying.add(key(id, kind, name))
        task.resume()
        return null
    }

    /** Takes back all a capture's not yet gone, then `then`. */
    fun cancel(id: String, then: () -> Unit = {}) {
        flying.removeAll { it.startsWith("$id\t") }
        session.getAllTasksWithCompletionHandler { tasks ->
            dispatch_async(dispatch_get_main_queue()) {
                tasks?.forEach { t -> (t as? NSURLSessionTask)?.takeIf { it.taskDescription?.startsWith("$id\t") == true }?.cancel() }
                then()
            }
        }
    }

    /** The app woken to hear of what was sent: `done` once all of it's been heard (iOS may suspend it then). */
    fun woken(done: () -> Unit) { woke = done; ready {} }

    internal fun got(task: NSURLSessionDataTask, data: NSData) {
        answers.getOrPut(task.taskIdentifier) { NSMutableData() }.appendData(data)
    }

    internal fun ended(task: NSURLSessionTask, error: NSError?) {
        val said = task.taskDescription ?: return
        val answer = answers.remove(task.taskIdentifier)?.toBytes() ?: ByteArray(0)
        val parts = said.split('\t')
        if (parts.size != 4) return
        val (id, kind, name, file) = parts
        Files.delete("$bodies/$file")
        val cancelled = error != null && error.domain == NSURLErrorDomain && error.code == NSURLErrorCancelled
        if (!cancelled) flying.remove(key(id, kind, name))      // (one taken back is out of it already: cancel())
        val code = if (error != null) 0 else (task.response as? NSHTTPURLResponse)?.statusCode?.toInt() ?: 0
        onSent?.invoke(Sent(id, kind, name, code, answer, error?.localizedDescription, cancelled))
    }

    internal fun allHeard() { woke?.invoke(); woke = null }
}

/** What iOS tells of the session's requests (Sending), on the main queue. */
class SendingDelegate : NSObject(), NSURLSessionDataDelegateProtocol {
    override fun URLSession(session: NSURLSession, dataTask: NSURLSessionDataTask, didReceiveData: NSData) = Sending.got(dataTask, didReceiveData)
    override fun URLSession(session: NSURLSession, task: NSURLSessionTask, didCompleteWithError: NSError?) = Sending.ended(task, didCompleteWithError)
    override fun URLSessionDidFinishEventsForBackgroundURLSession(session: NSURLSession) = Sending.allHeard()
}
