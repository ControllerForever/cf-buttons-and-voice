package cfvoice.app

import android.animation.ValueAnimator
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.*
import android.graphics.drawable.*
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.*

/** Colours, sizes and the small parts every page is made of. */
object C {
    const val INK = 0xFF0F1320.toInt(); const val PAN = 0xFF181E2C.toInt(); const val PAN2 = 0xFF222A3B.toInt(); const val LINE = 0xFF2C3649.toInt()
    const val TEXT = 0xFFF0F3F8.toInt(); const val MUT = 0xFFA9B4C6.toInt(); const val DIM = 0xFF8391A7.toInt()
    const val GOLD = 0xFFE3BE72.toInt(); const val BLUE = 0xFF5CB2FF.toInt(); const val DEEP = 0xFF1E6FC2.toInt()
    const val GREEN = 0xFF62DB95.toInt(); const val RED = 0xFFFF7A6B.toInt(); const val AMBER = 0xFFFFB454.toInt()
    fun alpha(c: Int, a: Float) = (c and 0xFFFFFF) or ((a.coerceIn(0f, 1f) * 255).toInt() shl 24)
    fun mix(a: Int, b: Int, t: Float) = Color.rgb((Color.red(a) + (Color.red(b) - Color.red(a)) * t).toInt(), (Color.green(a) + (Color.green(b) - Color.green(a)) * t).toInt(), (Color.blue(a) + (Color.blue(b) - Color.blue(a)) * t).toInt())
    /** WoW's own chat colours. */
    fun chat(id: String?) = when (id) {
        "party" -> 0xFFB4B5FF.toInt(); "raid" -> 0xFFFF9A3D.toInt(); "guild" -> 0xFF5BE87A.toInt(); "yell" -> 0xFFFF6B63.toInt()
        "instance" -> 0xFFFF9A3D.toInt(); "whisper", "target", "reply" -> 0xFFFF93FF.toInt(); "group" -> 0xFFB4B5FF.toInt(); else -> TEXT
    }
}

fun Context.dp(v: Float) = (v * resources.displayMetrics.density + .5f).toInt()
fun Context.dp(v: Int) = dp(v.toFloat())
fun View.dp(v: Int) = context.dp(v)

val SERIF: Typeface = Typeface.create(Typeface.SERIF, Typeface.BOLD)
val MEDIUM: Typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
val moving get() = ValueAnimator.areAnimatorsEnabled()

fun Context.text(s: CharSequence, size: Float = 15f, color: Int = C.TEXT, face: Typeface? = null, center: Boolean = false) = TextView(this).apply {
    text = s; textSize = size; setTextColor(color); if (face != null) typeface = face
    if (center) gravity = Gravity.CENTER
    setLineSpacing(0f, 1.12f)
}

fun Context.shape(fill: Int, radius: Int = 16, line: Int = 0) = GradientDrawable().apply { setColor(fill); cornerRadius = dp(radius).toFloat(); if (line != 0) setStroke(dp(1), line) }

/** A filled shape that answers a touch, and shows a ring while a controller or keyboard is on it. */
fun Context.pressable(fill: Int, radius: Int = 16, line: Int = 0): Drawable {
    val states = StateListDrawable().apply {
        addState(intArrayOf(android.R.attr.state_focused), GradientDrawable().apply { setColor(fill); cornerRadius = dp(radius).toFloat(); setStroke(dp(2), C.BLUE) })
        addState(intArrayOf(), shape(fill, radius, line))
    }
    return RippleDrawable(ColorStateList.valueOf(C.alpha(Color.WHITE, .16f)), states, shape(Color.WHITE, radius))
}

fun Context.icon(id: Int, color: Int? = C.TEXT, size: Int = 24) = ImageView(this).apply {
    setImageResource(id); if (color != null) imageTintList = ColorStateList.valueOf(color)
    layoutParams = LinearLayout.LayoutParams(dp(size), dp(size)); importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
}

fun Context.iconButton(id: Int, says: String, color: Int = C.MUT, does: () -> Unit) = ImageButton(this).apply {
    setImageResource(id); imageTintList = ColorStateList.valueOf(color); contentDescription = says
    background = pressable(Color.TRANSPARENT, 24); scaleType = ImageView.ScaleType.CENTER_INSIDE; setPadding(dp(12), dp(12), dp(12), dp(12))
    layoutParams = LinearLayout.LayoutParams(dp(48), dp(48)); setOnClickListener { does() }
}

enum class Kind { MAIN, QUIET, BARE }
fun Context.button(s: String, kind: Kind = Kind.MAIN, iconId: Int = 0, does: () -> Unit) = LinearLayout(this).apply {
    gravity = Gravity.CENTER; minimumHeight = dp(52); setPadding(dp(20), dp(8), dp(20), dp(8))
    background = pressable(when (kind) { Kind.MAIN -> C.BLUE; Kind.QUIET -> C.PAN2; Kind.BARE -> Color.TRANSPARENT }, 26)
    val ink = when (kind) { Kind.MAIN -> 0xFF06182B.toInt(); Kind.QUIET -> C.TEXT; Kind.BARE -> C.BLUE }
    if (iconId != 0) addView(icon(iconId, ink, 20).apply { (layoutParams as LinearLayout.LayoutParams).marginEnd = dp(10) })
    addView(text(s, 16f, ink, MEDIUM).apply { maxLines = 1; ellipsize = TextUtils.TruncateAt.END })
    isFocusable = true; contentDescription = s; accessibilityDelegate = AsButton; setOnClickListener { does() }
}

object AsButton : View.AccessibilityDelegate() {
    override fun onInitializeAccessibilityNodeInfo(host: View, info: android.view.accessibility.AccessibilityNodeInfo) {
        super.onInitializeAccessibilityNodeInfo(host, info); info.className = "android.widget.Button"
    }
}

fun Context.col(vararg v: View, build: LinearLayout.() -> Unit = {}) = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; v.forEach { addView(it) }; build() }
fun Context.row(vararg v: View, build: LinearLayout.() -> Unit = {}) = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; v.forEach { addView(it) }; build() }

const val FILL = ViewGroup.LayoutParams.MATCH_PARENT
const val WRAP = ViewGroup.LayoutParams.WRAP_CONTENT

/** Size and margins (dp) in a row or column. */
fun <T : View> T.at(w: Int = WRAP, h: Int = WRAP, weight: Float = 0f, l: Int = 0, t: Int = 0, r: Int = 0, b: Int = 0, g: Int = -1): T {
    layoutParams = LinearLayout.LayoutParams(if (w > 0) dp(w) else w, if (h > 0) dp(h) else h, weight).apply {
        setMargins(dp(l), dp(t), dp(r), dp(b)); if (g != -1) gravity = g
    }
    return this
}

fun Context.heading(s: String) = text(s, 13f, C.GOLD, MEDIUM).apply { letterSpacing = .04f; if (android.os.Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true }

/** Two or more words side by side, one of them picked. */
class Choice(c: Context, private val items: List<Pair<String, String>>, picked: String, private val does: (String) -> Unit) : LinearLayout(c) {
    var picked = picked; private set
    init {
        background = c.shape(C.PAN, 24, C.LINE); setPadding(dp(4), dp(4), dp(4), dp(4))
        for ((id, name) in items) addView(c.text(name, 14f, C.MUT, MEDIUM, true).apply {
            tag = id; isFocusable = true; maxLines = 1; ellipsize = TextUtils.TruncateAt.END; setPadding(dp(8), 0, dp(8), 0); accessibilityDelegate = AsButton
            setOnClickListener { if (this@Choice.picked != id) { pick(id); does(id) } }
        }.at(0, 44, 1f))
        pick(picked)
    }
    fun pick(id: String) {
        picked = id
        for (i in 0 until childCount) (getChildAt(i) as TextView).run {
            val on = tag == id; isSelected = on; setTextColor(if (on) C.TEXT else C.DIM); background = context.pressable(if (on) 0xFF2D3950.toInt() else Color.TRANSPARENT, 20)
        }
    }
}

/** Puts its children in equal columns, as many as fit. */
class Tiles(c: Context, private val least: Int, private val gap: Int = 10) : ViewGroup(c) {
    private var cols = 1
    override fun onMeasure(ws: Int, hs: Int) {
        val w = MeasureSpec.getSize(ws); val g = dp(gap)
        cols = ((w + g) / (dp(least) + g)).coerceAtLeast(1)
        val each = (w - g * (cols - 1)) / cols; var h = 0
        for (from in 0 until childCount step cols) {
            val line = (from until minOf(from + cols, childCount)).map(::getChildAt)
            line.forEach { it.measure(MeasureSpec.makeMeasureSpec(each, MeasureSpec.EXACTLY), MeasureSpec.makeMeasureSpec(0, MeasureSpec.UNSPECIFIED)) }
            val tall = line.maxOf { it.measuredHeight }
            line.forEach { if (it.measuredHeight != tall) it.measure(MeasureSpec.makeMeasureSpec(each, MeasureSpec.EXACTLY), MeasureSpec.makeMeasureSpec(tall, MeasureSpec.EXACTLY)) }
            h += tall + if (from > 0) g else 0
        }
        setMeasuredDimension(w, h)
    }
    override fun onLayout(ch: Boolean, l: Int, t: Int, r: Int, b: Int) {
        val g = dp(gap); var y = 0
        for (from in 0 until childCount step cols) {
            var x = 0
            for (i in from until minOf(from + cols, childCount)) getChildAt(i).run { layout(x, y, x + measuredWidth, y + measuredHeight); x += measuredWidth + g }
            y += getChildAt(from).measuredHeight + g
        }
    }
}

/** The night sky behind everything: ink with a soft blue light at the top. */
class Night : Drawable() {
    private val p = Paint(Paint.ANTI_ALIAS_FLAG or Paint.DITHER_FLAG)
    override fun onBoundsChange(b: Rect) {
        p.shader = RadialGradient(b.width() * .5f, -b.width() * .15f, maxOf(b.width(), b.height()) * .75f, intArrayOf(0xFF20345A.toInt(), 0xFF141B2D.toInt(), C.INK), floatArrayOf(0f, .5f, 1f), Shader.TileMode.CLAMP)
    }
    override fun draw(c: Canvas) = c.drawRect(bounds, p)
    override fun setAlpha(a: Int) {}
    override fun setColorFilter(f: ColorFilter?) {}
    @Deprecated("") override fun getOpacity() = PixelFormat.OPAQUE
}
