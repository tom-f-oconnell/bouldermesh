package sh.boulderme.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** A mesh as the server lists it for capturing more of (its /api/capture/meshes). */
@Serializable
data class MeshRow(val id: String, val name: String = "", val lat: Double? = null, val lng: Double? = null,
                   val climbs: List<String> = emptyList(), val holds: Int = 0,
                   val bytes: OfflineSizes? = null,     // what keeping it for the viewer takes, without its textures and with
                   val created: Double = 0.0)           // when it was made (seconds since 1970); 0 from a server before it said

/**
 * The order meshes are listed in once searched for, and on Home: the newest first (`made`: when each was made, 0 if not
 * known), then by name.
 */
fun <T> newestFirst(list: List<T>, made: (T) -> Double, name: (T) -> String): List<T> =
    list.sortedWith(compareByDescending<T> { made(it) }.thenBy { name(it).lowercase() })

/**
 * When something is got onto the phone by itself (Settings): always, only on Wi-Fi, or never. There's one of these for
 * captures' meshes once they're meshed, and one for the meshes kept here that changed on the server.
 */
enum class AutoGet(val key: String, val said: String) {
    ALWAYS("always", "always"), WIFI("wifi", "on Wi-Fi"), NEVER("never", "never");

    /** Whether it may get one now: never with no connection, nor off Wi-Fi when that's all it may use. */
    fun allows(online: Boolean, onWifi: Boolean): Boolean = online && when (this) { ALWAYS -> true; WIFI -> onWifi; NEVER -> false }

    /** The setting after this one, as pressing it goes round them. */
    val next: AutoGet get() = entries[(ordinal + 1) % entries.size]

    companion object {
        val DEFAULT = WIFI
        /** What Settings says under when kept meshes are brought up to date. */
        const val UPDATE_SAID = "When Home finds out that a mesh's holds, beta, mesh or size changed, or that it was rebuilt, with or without textures as " +
            "it was got. Not one with a capture still to be sent: that has Update on Home, as does any not updated by itself."
        fun of(key: String?): AutoGet = entries.firstOrNull { it.key == key } ?: DEFAULT

        /**
         * The meshes to get by themselves: those of this phone's own captures (`projects`, their uploads) the server says
         * are meshed (`statuses`), that the phone hasn't got (`have`), and that weren't got by themselves before (`got`),
         * so that one removed from the phone stays removed. Not a splat alone's (UploadStatus.splat): there's no mesh to get.
         */
        fun due(projects: List<String?>, statuses: Map<String, UploadStatus>, have: Set<String>, got: Set<String>): List<String> =
            projects.filterNotNull().mapNotNull { statuses[it]?.takeUnless { s -> s.splat }?.meshed }.filter { it !in have && it !in got }.distinct()

        /**
         * The kept meshes to bring up to date by themselves: those (`have`, with their plans' keys) changed or rebuilt on
         * the server (`fresh`), but for any a capture still to be sent was taken to add to (`unsent`), which couldn't be
         * carried on once its plan changed (Reopen), any being got already (`getting`), and any tried before at the
         * version it would come to (`tried`: MeshFresh.version).
         */
        fun updates(have: Map<String, String>, fresh: Map<String, MeshFresh>, unsent: Collection<String?>, getting: Set<String>, tried: Set<String>): List<String> =
            have.filter { (mesh, key) ->
                val f = fresh[mesh]
                f != null && f.stale(key) && mesh !in unsent && mesh !in getting && (f.newer ?: mesh) !in getting && f.version(mesh) !in tried
            }.keys.toList()
    }
}

/**
 * What the server says of a mesh kept on the phone (its /api/capture/fresh): its plan's key now, the newer mesh a rebuild
 * made of it, or that it's gone.
 */
@Serializable
data class MeshFresh(val key: String? = null, val newer: String? = null, @SerialName("newer_name") val newerName: String? = null,
                     val gone: Boolean = false) {
    /** Whether there's a newer copy to get than the one here, whose plan went by `have` (Plan.key). */
    fun stale(have: String): Boolean = newer != null || (key != null && key != have)

    /** How the copy here stands, in words; null if it's as the server has it. */
    fun said(have: String): String? = when {
        newer != null -> "Rebuilt on the server: a newer mesh replaces this"
        key != null && key != have -> "Changed on the server since it was got: its holds, beta, mesh or size"
        gone -> "No longer on the server: the copy here still works"
        else -> null
    }

    /** What bringing `mesh` up to date would come to: the mesh that takes its place, or it with its plan of now. */
    fun version(mesh: String): String = "$mesh ${newer ?: key}"

    /** What its button says. */
    val action: String get() = if (newer != null) "Get the newer mesh" else "Update"

    companion object {
        /**
         * Whether a mesh a newer one replaced may go from the phone once the newer is got: not while a capture still to be
         * sent was taken to add to it (`unsent`: those captures' meshes), as carrying it on goes by its plan.
         */
        fun mayDrop(old: String, unsent: Collection<String?>): Boolean = old !in unsent
    }
}

/** How far a capture's upload has got, kept beside its photos so that one cut off carries on from there. */
@Serializable
data class UploadState(val name: String, val mesh: String? = null, val project: String? = null, val sent: List<String> = emptyList(),
                       val recordSent: Boolean = false, val pointsSent: Boolean = false, val logSent: Boolean = false,
                       val scenerySent: List<String> = emptyList(), val sceneryDone: Boolean = false, val meshAsked: Boolean = false, val done: Boolean = false, val photos: Int = 0, val note: String = "",
                       val splat: Boolean = false)      // the owner's capture of the scenery alone: sent with no photos, fitted as a splat, never meshed
