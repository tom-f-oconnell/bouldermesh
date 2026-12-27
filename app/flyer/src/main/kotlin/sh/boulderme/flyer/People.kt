package sh.boulderme.flyer

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import sh.boulderme.core.fly.EyesPeople
import sh.boulderme.core.fly.PersonDetector
import java.nio.FloatBuffer

/** Finds people in the live picture (EyesPeople's model, from the APK's assets, run by ONNX Runtime); null if it won't load. */
object People {
    fun load(ctx: Context): PersonDetector? = runCatching {
        val bytes = ctx.assets.open(EyesPeople.FILE).use { it.readBytes() }
        val env = OrtEnvironment.getEnvironment()
        val session = env.createSession(bytes, OrtSession.SessionOptions().apply { setIntraOpNumThreads(2) })
        val side = EyesPeople.SIDE.toLong()
        EyesPeople { input ->
            OnnxTensor.createTensor(env, FloatBuffer.wrap(input), longArrayOf(1, 3, side, side)).use { t ->
                session.run(mapOf(session.inputNames.first() to t)).use { r -> (r[0] as OnnxTensor).floatBuffer.let { b -> FloatArray(b.remaining()).also { b.get(it) } } }
            }
        }
    }.getOrNull()
}
