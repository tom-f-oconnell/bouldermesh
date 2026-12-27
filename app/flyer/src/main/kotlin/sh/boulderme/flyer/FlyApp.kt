package sh.boulderme.flyer

import android.app.Application
import android.content.Context

/** DJI's SDK ships packed: its Helper unpacks its classes, and must run before anything else of DJI's is touched. */
class FlyApp : Application() {
    override fun attachBaseContext(base: Context?) {
        super.attachBaseContext(base)
        // without a key nothing of DJI's is loaded at all: the app then only says how to get one
        if (BuildConfig.DJI_KEY_SET) com.cySdkyc.clx.Helper.install(this)
    }
}
