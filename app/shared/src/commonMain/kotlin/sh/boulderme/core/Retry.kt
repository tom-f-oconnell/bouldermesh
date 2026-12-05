package sh.boulderme.core

/**
 * When something sent to or got from the server is tried again, rather than stopped: when it was cut off (no answer at
 * all, status 0: a connection reset or aborted, no signal for a moment) or the server, or Cloudflare in front of it,
 * couldn't answer just then (408, 429, 5xx: a deploy's restart, say). Each thing gets TRIES tries, waiting longer between
 * each (wait()), about 4 minutes in all, before it's given up.
 */
object Retry {
    const val TRIES = 10
    private val WAITS = intArrayOf(2, 4, 8, 15, 30, 60)

    fun transient(status: Int) = status == 0 || status == 408 || status == 429 || status >= 500

    /** Seconds to wait after `k` tries (1 or more) have failed in a row. */
    fun wait(k: Int): Int = WAITS[(k - 1).coerceIn(0, WAITS.size - 1)]

    /** What one waiting to try again says, after `k` tries have failed (`why`). */
    fun said(why: String, k: Int, wait: Int) = "Cut off ($why): trying again in $wait s (try ${k + 1} of $TRIES)"
}
