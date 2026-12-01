package sh.boulderme.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ViewerTipsTest {
    @Test
    fun nothingIsForgottenUntilAsked() = assertEquals("", ViewerTips.script(0))

    @Test
    fun forgottenOncePerCount() {
        assertTrue("!=='2'" in ViewerTips.script(2) && "removeItem('bm_tips_v1')" in ViewerTips.script(2))
        assertTrue("setItem('bm_tips_again','2')" in ViewerTips.script(2))
    }
}
