package sh.boulderme.app

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import sh.boulderme.core.AutoGet
import sh.boulderme.core.KeepProgress
import sh.boulderme.core.MeshFresh

/**
 * Gets a mesh to keep on the phone (blocking: call off the main thread): its plan and guide, for capturing, unless it has
 * one already and `again` is false; and if `viewer` says how (with textures or not), its files for the viewer with no
 * signal, those kept before replaced.
 *
 * Args:
 *     wait: blocks until it may be fetched (Store.awaitDownloads()).
 *     progress: how much of it has come, 0 to 1 (KeepProgress).
 */
fun keepMesh(a: MainActivity, mesh: String, viewer: Boolean?, again: Boolean = false, wait: () -> Unit = {}, progress: (Double) -> Unit = {}) {
    val come = KeepProgress(progress)
    if (again || a.store.plan(mesh) == null) {
        wait()
        val (plan, guide) = a.api.plan(mesh, come::plan)
        a.store.savePlan(mesh, plan, guide); come.planned()
        runCatching { a.store.plan(mesh)?.let { p -> a.api.locatePack(p, come::pack)?.let { a.store.saveLocatePack(mesh, it) } } }     // for lining up with no taps and no signal
        come.packed()
    }
    if (viewer != null) a.store.offline.fetch(a.api, a.store, mesh, viewer, progress = come::files, wait = wait)
}

/**
 * Whether the meshes kept on the phone are as the server has them now (MeshFresh, by mesh), asked each time Home or Get
 * meshes comes up while there's a connection, never on its own; and bringing one up to date: its plan and the viewer's
 * copy got again, or for one rebuilt, the newer mesh got in its place.
 */
object MeshUpdates {
    val state = MutableStateFlow<Map<String, MeshFresh>>(emptyMap())
    val busy = MutableStateFlow<Map<String, String>>(emptyMap())     // those being brought up to date, with how far they've got
    val error = MutableStateFlow<String?>(null)

    suspend fun refresh(a: MainActivity) {
        val have = a.store.downloaded().map { it.mesh }
        if (have.isEmpty() || !a.store.online()) return
        runCatching { withContext(Dispatchers.IO) { a.api.fresh(have) } }.onSuccess { state.value = it }    // with none, what it said last stands
    }

    /** The newer copy of a kept mesh, or the newer mesh in its place (the old one then goes unless a capture to send goes by it). */
    suspend fun update(a: MainActivity, mesh: String) {
        val fresh = state.value[mesh] ?: return
        if (mesh in busy.value) return
        busy.value = busy.value + (mesh to "Starting…")
        error.value = null
        try {
            withContext(Dispatchers.IO) {
                val viewer = a.store.offline.index(mesh)?.textures
                val wait = { a.store.awaitDownloads({ true }) { busy.value = busy.value + (mesh to "Waiting for Wi-Fi") } }
                val target = fresh.newer ?: mesh
                keepMesh(a, target, viewer, again = true, wait = wait) { busy.value = busy.value + (mesh to "Getting… ${(it * 100).toInt()}%") }
                if (fresh.newer != null) {
                    val unsent = a.store.captureIds().mapNotNull { a.store.upload(it) }.filter { !it.done }.map { it.mesh }
                    if (MeshFresh.mayDrop(mesh, unsent)) a.store.removePlan(mesh)
                }
            }
            refresh(a)
        } catch (e: kotlinx.coroutines.CancellationException) { throw e
        } catch (e: Exception) {
            error.value = "Couldn't update it: ${e.message}"
        } finally {
            busy.value = busy.value - mesh
        }
    }
}

/**
 * The meshes of this phone's own captures, got by themselves once the server says they're meshed (AutoGet.due()), with
 * their textures, as Settings allows: looked at after Home asks how the uploads stand, never on a timer. One that fails
 * isn't tried again until the app is next opened.
 */
object AutoGets {
    val progress = MutableStateFlow<Map<String, Double>>(emptyMap())     // those being got, with how much of each has come
    val error = MutableStateFlow<String?>(null)
    private val failed = HashSet<String>()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    fun start(a: MainActivity) {
        val store = a.store
        val onWifi = store.onWifi()
        if (!store.autoGet.allows(store.online(), onWifi) || (store.downloadWifiOnly && !onWifi) || progress.value.isNotEmpty()) return
        val projects = store.captureIds().mapNotNull { store.upload(it)?.project }
        val due = AutoGet.due(projects, Statuses.state.value, store.downloaded().map { it.mesh }.toSet(), store.autoGot + failed)
        if (due.isEmpty()) return
        progress.value = due.associateWith { 0.0 }
        scope.launch {
            for (mesh in due) {
                try {
                    keepMesh(a, mesh, viewer = true) { progress.value = progress.value + (mesh to it) }
                    store.autoGot = store.autoGot + mesh
                    error.value = null
                } catch (e: Exception) {
                    failed += mesh
                    error.value = "Couldn't get a capture's mesh: ${e.message}"
                }
                progress.value = progress.value - mesh
            }
        }
    }
}
