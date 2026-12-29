package cfvoice.app

import android.content.Context
import android.graphics.*
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import kotlin.math.*

/** The big talk button: a glass ball with the microphone, and a ring that moves with your voice. */
class Orb(c: Context, private val holds: () -> Boolean, private val down: () -> Unit, private val up: () -> Unit, private val cancel: () -> Unit) : View(c) {
    enum class Mode { READY, LISTENING, WORKING, OFF }
    var mode = Mode.READY; set(v) { if (field != v) { field = v; since = now(); if (v != Mode.LISTENING) leaving = false; contentDescription = says(v); invalidate() } }
    var level = 0f
    var leaving = false; private set
    var onLeaving: (Boolean) -> Unit = {}
    private var since = 0L; private var smooth = 0f; private var press = 0f; private var hue = C.BLUE
    private val bars = FloatArray(72)
    private val p = Paint(Paint.ANTI_ALIAS_FLAG or Paint.DITHER_FLAG); private val oval = RectF()
    private val mic = c.getDrawable(R.drawable.i_mic)!!.mutate()
    private fun now() = android.os.SystemClock.uptimeMillis()
    private fun says(m: Mode) = when (m) { Mode.READY -> "Talk"; Mode.LISTENING -> "Listening. Stop"; Mode.WORKING -> "Working out the words"; Mode.OFF -> "Talk, not connected" }

    init { isFocusable = true; contentDescription = says(mode); accessibilityDelegate = AsButton; defaultFocusHighlightEnabled = false }

    override fun onMeasure(ws: Int, hs: Int) {
        val most = dp(300); val w = if (MeasureSpec.getMode(ws) == MeasureSpec.UNSPECIFIED) most else MeasureSpec.getSize(ws)
        val h = if (MeasureSpec.getMode(hs) == MeasureSpec.UNSPECIFIED) most else MeasureSpec.getSize(hs)
        setMeasuredDimension(w, if (MeasureSpec.getMode(hs) == MeasureSpec.EXACTLY) h else min(h, min(w, most)))
    }

    private val radius get() = min(min(width, height).toFloat(), dp(300).toFloat()) * .30f

    override fun onDraw(g: Canvas) {
        if (radius < 4f) return
        val x = width / 2f; val y = height / 2f; val t = (now() - since) / 1000f; val r0 = radius; val wave = now() / 1000f
        smooth += ((if (mode == Mode.LISTENING) level else 0f) - smooth) * .3f
        press += ((if (isPressed && mode != Mode.OFF || mode == Mode.LISTENING) 1f else 0f) - press) * .25f
        val want = when { leaving -> C.RED; mode == Mode.LISTENING -> C.GOLD; mode == Mode.OFF -> 0xFF4A5874.toInt(); else -> C.BLUE }
        hue = if (moving) C.mix(hue, want, .18f) else want
        val r = r0 * (1f - .035f * press + .05f * smooth)
        p.color = Color.WHITE
        // light around it
        val glow = r * (1.55f + .25f * smooth + if (mode == Mode.READY && moving) .04f * sin(wave * 1.6f) else 0f)
        p.style = Paint.Style.FILL; p.shader = RadialGradient(x, y, glow, intArrayOf(C.alpha(hue, .42f), C.alpha(hue, .12f), C.alpha(hue, 0f)), floatArrayOf(.55f, .78f, 1f), Shader.TileMode.CLAMP)
        g.drawCircle(x, y, glow, p)
        // the ring: quiet dots, or the voice
        p.shader = null; p.style = Paint.Style.STROKE; p.strokeCap = Paint.Cap.ROUND; p.strokeWidth = r * .032f
        val ring = r * 1.24f; val n = bars.size
        for (i in 0 until n) {
            val a = (i * 2 * PI / n - PI / 2).toFloat()
            val aim = when (mode) {
                Mode.LISTENING -> smooth * (.35f + .65f * abs(sin(i * .55f + wave * 5f) * sin(i * .21f - wave * 3.1f))) + .03f
                else -> 0f
            }
            bars[i] += (aim - bars[i]) * .4f
            val turn = if (mode == Mode.WORKING) ((i / n.toFloat() - wave * .8f) % 1f + 1f) % 1f else 0f
            p.color = C.alpha(hue, when (mode) { Mode.WORKING -> .12f + .88f * turn * turn; Mode.LISTENING -> .55f + .45f * smooth; Mode.OFF -> .25f; else -> .38f })
            val out = ring + r * .42f * bars[i]
            g.drawLine(x + cos(a) * ring, y + sin(a) * ring, x + cos(a) * (out + .5f), y + sin(a) * (out + .5f), p)
        }
        p.color = Color.WHITE
        // the ball
        p.style = Paint.Style.FILL
        p.shader = LinearGradient(x, y - r, x, y + r, C.mix(hue, Color.WHITE, .22f), C.mix(hue, 0xFF071022.toInt(), .58f), Shader.TileMode.CLAMP); g.drawCircle(x, y, r, p)
        p.shader = RadialGradient(x, y - r * .55f, r * .95f, C.alpha(Color.WHITE, .30f), C.alpha(Color.WHITE, 0f), Shader.TileMode.CLAMP); g.drawCircle(x, y, r * .97f, p)
        p.shader = null; p.style = Paint.Style.STROKE; p.strokeWidth = r * .018f; p.color = C.alpha(Color.WHITE, .35f); g.drawCircle(x, y, r * .985f, p)
        if (isFocused && !isInTouchMode) { p.strokeWidth = dp(3).toFloat(); p.color = Color.WHITE; g.drawCircle(x, y, r * 1.1f, p) }
        val s = (r * .42f).toInt(); mic.setBounds((x - s).toInt(), (y - s).toInt(), (x + s).toInt(), (y + s).toInt())
        mic.setTint(C.alpha(Color.WHITE, if (mode == Mode.OFF) .55f else 1f)); mic.draw(g)
        if (isAttachedToWindow && (moving || mode != Mode.READY && mode != Mode.OFF)) if (mode == Mode.OFF && t > 1.5f) postInvalidateDelayed(400) else postInvalidateOnAnimation()
    }

    private val KEYS = setOf(KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_SPACE, KeyEvent.KEYCODE_NUMPAD_ENTER, KeyEvent.KEYCODE_BUTTON_A)
    private fun hit(e: MotionEvent, more: Float) = hypot(e.x - width / 2f, e.y - height / 2f) <= radius * more

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { if (!hit(e, 1.3f)) return false; parent.requestDisallowInterceptTouchEvent(true); isPressed = true; if (holds()) down() }
            MotionEvent.ACTION_MOVE -> if (holds() && mode == Mode.LISTENING) { val out = !hit(e, 2.1f); if (out != leaving) { leaving = out; onLeaving(out) } }
            MotionEvent.ACTION_UP -> { isPressed = false; val left = leaving; leaving = false; if (!holds()) { if (hit(e, 1.5f)) performClick() } else if (left) cancel() else up() }
            MotionEvent.ACTION_CANCEL -> { isPressed = false; leaving = false; if (holds()) cancel() }
        }
        invalidate(); return true
    }

    /** One tap (a screen reader's, or the "tap" way of talking): start, and again to stop. */
    override fun performClick(): Boolean { super.performClick(); if (mode == Mode.LISTENING) up() else down(); return true }

    override fun onKeyDown(k: Int, e: KeyEvent): Boolean {
        if (k !in KEYS) return super.onKeyDown(k, e)
        if (e.repeatCount == 0) if (holds()) down() else performClick()
        return true
    }
    override fun onKeyUp(k: Int, e: KeyEvent): Boolean {
        if (k !in KEYS) return super.onKeyUp(k, e)
        if (holds()) up(); return true
    }
}

/** "Looking for your PC": circles going out from a small screen. */
class Radar(c: Context) : View(c) {
    private val p = Paint(Paint.ANTI_ALIAS_FLAG or Paint.DITHER_FLAG); private val pc = c.getDrawable(R.drawable.i_pc)!!.mutate().apply { setTint(C.TEXT) }
    override fun onDraw(g: Canvas) {
        if (min(width, height) < 12) return
        val x = width / 2f; val y = height / 2f; val most = min(width, height) / 2f; val t = if (moving) android.os.SystemClock.uptimeMillis() / 3600f else .3f
        for (i in 0..2) {
            val a = (t + i / 3f) % 1f; val r = most * (.34f + .64f * a)
            p.style = Paint.Style.FILL; p.color = C.alpha(C.BLUE, .07f * (1 - a)); g.drawCircle(x, y, r, p)
            p.style = Paint.Style.STROKE; p.strokeWidth = dp(1) * 1.5f; p.color = C.alpha(C.BLUE, .6f * (1 - a) * min(1f, a * 6)); g.drawCircle(x, y, r, p)
        }
        val r = most * .34f; p.style = Paint.Style.FILL; p.color = Color.WHITE
        p.shader = LinearGradient(x, y - r, x, y + r, 0xFF2F4C7C.toInt(), 0xFF17233C.toInt(), Shader.TileMode.CLAMP); g.drawCircle(x, y, r, p); p.shader = null
        p.style = Paint.Style.STROKE; p.color = C.alpha(C.BLUE, .7f); g.drawCircle(x, y, r, p)
        val s = (r * .5f).toInt(); pc.setBounds((x - s).toInt(), (y - s).toInt(), (x + s).toInt(), (y + s).toInt()); pc.draw(g)
        if (moving && isAttachedToWindow) postInvalidateOnAnimation()
    }
}
