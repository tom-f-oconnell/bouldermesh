package sh.boulderme.core

/**
 * The tips of the site's page in the apps' viewer, which keeps those seen (or not to be shown again) in its own storage
 * (frontend/index.html's TIPS_KEY). Settings' "Show tips again" counts up, and the page forgets them once for each count:
 * it notes the count it last did so for, as the iPhone's copies kept for no signal have a storage of their own.
 */
object ViewerTips {
    const val AGAIN = "Each kind of capture you ticked Don't show again for starts with how it goes again, the compass is asked about again, " +
        "and the viewer's own tips (moving round a mesh, what the holds' colors mean) show again from the next mesh you open."

    const val DONE = "Done: they'll show again."

    /** Run in the page's origin before its own code. */
    fun script(count: Int) = if (count <= 0) "" else
        "try{if(localStorage.getItem('bm_tips_again')!=='$count'){localStorage.removeItem('bm_tips_v1');localStorage.setItem('bm_tips_again','$count')}}catch(e){}"
}
