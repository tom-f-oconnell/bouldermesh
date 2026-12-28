package sh.boulderme.carrier

import android.app.Application
import android.content.Context

/** DJI's SDK ships packed: its Helper unpacks it, before anything else of DJI's is touched. With no key none of it is loaded. */
class CarrierApp : Application() {
    override fun attachBaseContext(base: Context?) {
        super.attachBaseContext(base)
        if (BuildConfig.DJI_KEY_SET) com.cySdkyc.clx.Helper.install(this)
    }
}
