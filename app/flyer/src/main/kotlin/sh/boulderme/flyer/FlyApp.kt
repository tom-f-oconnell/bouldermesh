package sh.boulderme.flyer

import android.app.Application
import android.content.Context
import android.os.Build
import java.io.File

/** DJI's SDK ships packed: its Helper unpacks its classes, and must run before anything else of DJI's is touched. */
class FlyApp : Application() {
    override fun attachBaseContext(base: Context?) {
        super.attachBaseContext(base)
        if (process() != packageName) return        // the planner's (see the manifest): nothing of DJI's is for it, nor is its crash the flying's
        Crash.watch(this)
        // without a key, or after a crash, nothing of DJI's is loaded at all: the app then says so
        if (BuildConfig.DJI_KEY_SET && !Crash.off) com.cySdkyc.clx.Helper.install(this)
    }

    private fun process(): String = if (Build.VERSION.SDK_INT >= 28) getProcessName() else File("/proc/self/cmdline").readText().trim('\u0000')
}
