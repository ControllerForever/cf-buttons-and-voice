package cfvoice.app

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlin.concurrent.thread
import kotlin.math.log10
import kotlin.math.sqrt

/** The phone's microphone, on only while the talk button is used: 16 kHz, one channel, straight to the PC. */
class Mic(private val sound: (ByteArray) -> Unit, private val level: (Float) -> Unit, private val ended: (good: Boolean) -> Unit) {
    @Volatile private var until = Long.MAX_VALUE
    @Volatile private var dropped = false

    /** The last word often ends after the finger is up, so it hears a moment more. */
    fun stop() { until = System.currentTimeMillis() + 300 }
    fun drop() { dropped = true }

    @SuppressLint("MissingPermission")
    fun start() = thread(name = "cf-mic") {
        var good = false
        var r: AudioRecord? = null
        try {
            val least = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            r = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(least, RATE))
            check(r.state == AudioRecord.STATE_INITIALIZED); r.startRecording(); check(r.recordingState == AudioRecord.RECORDSTATE_RECORDING)
            val buf = ShortArray(RATE / 25)
            while (!dropped && System.currentTimeMillis() < until) {
                val n = r.read(buf, 0, buf.size); if (n <= 0) break
                var sum = 0.0; val out = ByteArray(n * 2)
                for (i in 0 until n) { val v = buf[i].toInt(); sum += v * v; out[i * 2] = v.toByte(); out[i * 2 + 1] = (v shr 8).toByte() }
                if (dropped) break
                sound(out); level(((20 * log10(sqrt(sum / n) / 32768 + 1e-6) + 55) / 40).toFloat().coerceIn(0f, 1f)); good = true
            }
        } catch (_: Exception) { good = false } finally { runCatching { r?.stop() }; r?.release(); if (!dropped) ended(good) }
    }
    companion object { const val RATE = 16000 }
}
