package sh.boulderme.core.fly

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals

class EyesMeshTest {
    /** Two places of the rock seen, with the gimbal's tilt known and the picture level, are enough to say where the camera is. */
    @Test fun twoPlacesSayWhereTheCameraIs() {
        val r = Random(3)
        var missed = 0
        repeat(500) {
            val p = Place(r.nextDouble(-5.0, 5.0), r.nextDouble(2.0, 9.0), r.nextDouble(0.0, 9.0), r.nextDouble(-60.0, 60.0), r.nextDouble(-40.0, 35.0))
            val camera = EyesCamera.of(p); val level = EyesCamera.of(Place(0.0, 0.0, 0.0, 0.0, p.tilt))
            val seen = List(2) { r.nextDouble(-.7, .7) to r.nextDouble(-.4, .4) }
            val at = seen.map { (x, y) -> camera.at + (camera.ahead + camera.right * x + camera.down * y) * r.nextDouble(2.0, 9.0) }
            val ray = seen.map { (x, y) -> level.ahead + level.right * x + level.down * y }
            if (EyesMesh.two(ray[0], ray[1], at[0], at[1], p.tilt).none { q -> hypot(hypot(q.x - p.x, q.y - p.y), q.z - p.z) < 1e-3 && abs(q.turn - p.turn) < 0.05 }) missed++
        }
        assertEquals(0, missed)
    }
}
