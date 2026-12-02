package sh.boulderme.core

/**
 * A link on the site that opens the app to capture more of a mesh: bouldermesh://capture?mesh=<id>&name=<its
 * name>&server=<the site>, of one hold of one of its sets of beta alone if it says (&set=<the set's id>&hold=<the hold's
 * id in it>), as the hold library's "Capture more" does (frontend/gym.html) for a hold the library wants close up. The
 * app gets the mesh first if it hasn't it, or hasn't that hold in its copy. A link for a server other than the app's is
 * refused, as bouldermesh://pair is (SignInHelp).
 */
data class CaptureLink(val mesh: String, val name: String, val set: String? = null, val hold: String? = null, val server: String? = null) {
    /** Whether it's for another site than the one the app sends to. */
    fun elsewhere(appServer: String): Boolean = server != null && server.trimEnd('/') != appServer.trimEnd('/')

    /** Whether it's for one hold alone, rather than the whole mesh. */
    val oneHold: Boolean get() = set != null && hold != null

    /**
     * What the capture is for in a plan of the mesh: its hold alone, as the set (FOCUS) less the set's other holds; null
     * if it's of the whole mesh, or the plan has no such hold in that set (an older copy of it).
     */
    fun focus(plan: Plan): Focus? {
        if (set == null || hold == null) return null
        val of = plan.sets.firstOrNull { it.id == set } ?: return null
        val byId = plan.targets.associateBy { it.id }
        val mine = of.targets.filter { hold in byId[it]?.holds.orEmpty() }.toSet()
        if (mine.isEmpty()) return null
        return Focus(listOf(set), left = of.targets.filter { it !in mine })
    }

    companion object {
        const val SCHEME = "bouldermesh"
        const val HOST = "capture"
        private val ID = Regex("[0-9a-f]{6,32}")

        /** From a link's host and query; null if it isn't a link to capture, or names no mesh. */
        fun of(scheme: String?, host: String?, query: Map<String, String?>): CaptureLink? {
            if (scheme != SCHEME || host != HOST) return null
            val mesh = query["mesh"]?.takeIf { ID.matches(it) } ?: return null
            val set = query["set"]?.takeIf { ID.matches(it) }
            val hold = query["hold"]?.takeIf { ID.matches(it) }
            val name = query["name"]?.trim()?.take(120)?.ifEmpty { null } ?: "A mesh"
            return CaptureLink(mesh, name, set?.takeIf { hold != null }, hold?.takeIf { set != null }, query["server"]?.takeIf { it.isNotBlank() })
        }
    }
}
