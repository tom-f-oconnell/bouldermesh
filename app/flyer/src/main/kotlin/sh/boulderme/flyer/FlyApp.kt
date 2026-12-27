package sh.boulderme.flyer

import android.app.Application
import android.content.Context

/** DJI's SDK ships packed: its Helper unpacks its classes, and must run before anything else of DJI's is touched. */
class FlyApp : Application() {
    override fun attachBaseContext(base: Context?) {
        super.attachBaseContext(base)
        Crash.watch(this)
        // without a key, or after a crash, nothing of DJI's is loaded at all: the app then says so
        if (BuildConfig.DJI_KEY_SET && !Crash.off) com.cySdkyc.clx.Helper.install(this)
    }
}
