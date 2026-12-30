package cfvoice.app

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.*
import android.provider.Settings
import android.view.*
import android.view.inputmethod.InputMethodManager
import android.widget.*
import cfvoice.core.*

/** What one tap or line is waiting for: the PC's "done" or "sorry". */
class Ask(val after: (why: String?) -> Unit)

/** One line in the list of what was sent. */
class Said(val channel: String?, val text: String)

@Suppress("UNCHECKED_CAST")
class Main : Activity(), Link.Listener {
    enum class Tab(val label: String, val icon: Int) { TALK("Talk", R.drawable.i_mic), COMMANDS("Commands", R.drawable.i_grid), TYPE("Type", R.drawable.i_type) }

    private val kept by lazy { getSharedPreferences("app", MODE_PRIVATE) }
    lateinit var link: Link; private set
    private val hand = Handler(Looper.getMainLooper())
    private var lock: WifiManager.MulticastLock? = null

    // what is going on
    var online = false; private set
    /** "your PC" in a sentence, or "your Deck" when that is what it talks to. */
    fun w(s: String) = if (online && state["device"] == "deck" || !online && kept.getBoolean("deck", false)) s.replace("your PC", "your Deck").replace("Your PC", "Your Deck") else s
    var pcName = ""; private set
    var state: Map<String, Any?> = emptyMap(); private set
    var tab = Tab.TALK
    private var side = Tab.COMMANDS  // (what is beside the talk button on a wide screen)
    private var adding = false; private var digits: String? = null; private var saidYes = false; private var settings = false; private var help = false
    private var lostAt = 0L; private var asks = 0; private val waiting = HashMap<Int, Ask>(); private var micAsked = false
    val history = ArrayDeque<Said>()

    // settings
    var tapToTalk get() = kept.getBoolean("tap", false); set(v) = kept.edit().putBoolean("tap", v).apply()
    var checkFirst get() = kept.getBoolean("check", true); set(v) = kept.edit().putBoolean("check", v).apply()
    var channel get() = kept.getString("channel", "party")!!; set(v) = kept.edit().putString("channel", v).apply()
    var awake get() = kept.getBoolean("awake", true); set(v) { kept.edit().putBoolean("awake", v).apply(); stayAwake() }
    var buzz get() = kept.getBoolean("buzz", true); set(v) = kept.edit().putBoolean("buzz", v).apply()
    var favourites: List<String> get() = list("favourites", emptyList()); set(v) = keep("favourites", v)
    var lines: List<String> get() = list("lines", listOf("On my way", "Ready", "One minute please", "Thanks for the group!")); set(v) = keep("lines", v)
    private fun list(k: String, d: List<String>) = kept.getString(k, null)?.let { runCatching { Json.read(it) as List<String> }.getOrNull() } ?: d
    private fun keep(k: String, v: List<String>) = kept.edit().putString(k, Json.write(v)).apply()

    // the screen
    private lateinit var root: FrameLayout; private lateinit var stage: FrameLayout; private var toast: View? = null
    private var pill: Pill? = null; private var notice: TextView? = null; var talk: TalkPage? = null; private var commands: CommandsPage? = null; var type: TypePage? = null
    private var shown = ""

    override fun onCreate(old: Bundle?) {
        super.onCreate(old)
        if (Build.VERSION.SDK_INT >= 30) window.setDecorFitsSystemWindows(false)
        else @Suppress("DEPRECATION") { window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LAYOUT_STABLE or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION }
        if (Build.VERSION.SDK_INT >= 29) window.isNavigationBarContrastEnforced = false
        if (Build.VERSION.SDK_INT >= 28) window.attributes = window.attributes.apply { layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES }
        val name = (Settings.Global.getString(contentResolver, Settings.Global.DEVICE_NAME) ?: Build.MODEL ?: "Android phone").take(40)
        link = Link(object : Store {
            override fun get(key: String) = kept.getString("link-$key", null)
            override fun set(key: String, value: String?) { kept.edit().putString("link-$key", value).commit() }
        }, name, this)
        root = FrameLayout(this).apply { background = Night(); isFocusableInTouchMode = true }
        stage = FrameLayout(this)
        root.addView(stage, FrameLayout.LayoutParams(FILL, FILL))
        root.setOnApplyWindowInsetsListener { _, i ->
            if (Build.VERSION.SDK_INT >= 30) {
                val b = i.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime()); stage.setPadding(b.left, b.top, b.right, b.bottom)
                typing(i.isVisible(WindowInsets.Type.ime()))
            } else @Suppress("DEPRECATION") { stage.setPadding(i.systemWindowInsetLeft, i.systemWindowInsetTop, i.systemWindowInsetRight, i.systemWindowInsetBottom); typing(i.systemWindowInsetBottom > dp(120)) }
            i
        }
        setContentView(root)
        pcName = link.pcs().lastOrNull()?.name ?: ""
        stayAwake(); draw()
    }

    private var bottom: View? = null
    /** With the keyboard up the row of pages makes room. */
    private fun typing(on: Boolean) { bottom?.visibility = if (on) View.GONE else View.VISIBLE }

    private fun stayAwake() = if (awake) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

    override fun onStart() {
        super.onStart(); lostAt = SystemClock.uptimeMillis()
        // (many phones drop a PC's call to everyone on the Wi-Fi unless an app says it listens)
        lock = runCatching { (applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager).createMulticastLock("cfvoice").apply { setReferenceCounted(false); acquire() } }.getOrNull()
        link.start(); hand.post(beat)
    }
    override fun onStop() { talk?.drop(); hand.removeCallbacks(beat); link.stop(); runCatching { lock?.release() }; super.onStop() }

    private val beat = object : Runnable {
        override fun run() { if (online) link.send(mapOf("t" to "ping")); refresh(); hand.postDelayed(this, 3000) }
    }

    override fun onConfigurationChanged(c: Configuration) { super.onConfigurationChanged(c); talk?.drop(); shown = ""; draw() }

    @Deprecated("Deprecated in Java") override fun onBackPressed() {
        when {
            settings -> { settings = false; draw() }
            digits != null -> { link.same(false); digits = null; draw() }
            adding && link.pcs().isNotEmpty() -> { adding = false; draw() }
            talk?.back() == true -> {}
            tab != Tab.TALK && !wide() -> go(Tab.TALK)
            else -> @Suppress("DEPRECATION") super.onBackPressed()
        }
    }

    // ---- the PC (these come from the link's own threads)
    override fun connected(pc: Pc) = ui { online = true; pcName = pc.name; val fresh = adding || digits != null; adding = false; digits = null; help = false; if (fresh) { feel(true); say("Connected to ${pc.name}", true) }; draw() }
    override fun lost() = ui { online = false; lostAt = SystemClock.uptimeMillis(); waiting.values.toList().also { waiting.clear() }.forEach { it.after("The connection with your PC was lost") }; talk?.lost(); hand.postDelayed({ refresh() }, 6100); draw() }
    override fun compare(digits: String?, pcName: String) = ui { this.digits = digits; saidYes = false; if (digits != null) { this.pcName = pcName; settings = false; feel(true) }; draw() }
    override fun trouble(why: String) = ui { say(why); draw() }
    override fun message(m: Map<String, Any?>) = ui {
        when (m["t"]) {
            "state" -> { val old = state["buttons"]; state = m; kept.edit().putBoolean("deck", m["device"] == "deck").apply(); pcName = m["pc"] as? String ?: pcName; if (old != state["buttons"]) commands?.fill(); talk?.chips?.fill(); type?.chips?.fill(); refresh() }
            "done", "sorry" -> {
                val n = (m["n"] as? Double)?.toInt()
                if (n != null) waiting.remove(n)?.after?.invoke(if (m["t"] == "done") null else m["why"] as? String ?: "That didn't work")
                else talk?.sorry(m["why"] as? String ?: "That didn't work")
            }
            "listening" -> talk?.listening()
            "heard" -> talk?.heard(m)
        }
    }
    private fun ui(f: () -> Unit) { hand.post { if (!isDestroyed) f() } }

    fun ask(m: Map<String, Any?>, after: (String?) -> Unit) {
        val n = ++asks; if (!link.send(m + ("n" to n))) { after("Your PC isn't connected"); return }
        waiting[n] = Ask(after); hand.postDelayed({ waiting.remove(n)?.after?.invoke("Your PC didn't answer") }, 9000)
    }
    fun sendLine(channel: String?, text: String, after: (String?) -> Unit = {}) = ask(mapOf("t" to "line", "channel" to (channel ?: "default"), "text" to text)) { why ->
        if (why == null) remember(channel, text) else fail(why); after(why)
    }
    fun remember(channel: String?, text: String) { history.addFirst(Said(channel, text)); while (history.size > 20) history.removeLast(); talk?.showHistory(); feel(false) }

    val front get() = state["wow"] == "front"
    val ready get() = state["engine"] == "ready"
    fun channels() = (state["channels"] as? List<Map<String, Any?>>)?.map { val id = it["id"] as String; id to if (id == "default") "Current chat" else it["name"] as String }
        ?: listOf("party" to "Party", "say" to "Say", "raid" to "Raid", "guild" to "Guild")
    fun channelName(id: String?) = channels().firstOrNull { it.first == id }?.second ?: "Chat"
    fun groups() = state["buttons"] as? List<Map<String, Any?>> ?: emptyList()
    /** Just lost, or just opened: it usually is back in a moment, so don't alarm anyone yet. */
    val searching get() = !online && SystemClock.uptimeMillis() - lostAt < 6000

    // ---- small things
    fun feel(strong: Boolean) {
        if (!buzz) return
        val v = getSystemService(Vibrator::class.java) ?: return
        runCatching { v.vibrate(VibrationEffect.createOneShot(if (strong) 28 else 12, if (strong) 160 else 90)) }
    }
    fun fail(why: String) { feel(true); say(why) }

    /** A line near the top (the buttons are at the bottom) that goes away by itself. */
    fun say(s: String, good: Boolean = false) {
        notice?.takeIf { it.isShown && (it.text.startsWith(w(s)) || s.startsWith("WoW isn't") && it.text.startsWith("WoW isn't")) }?.let {  // (it already says so, right there)
            if (moving) it.animate().scaleX(1.04f).scaleY(1.04f).setDuration(110).withEndAction { it.animate().scaleX(1f).scaleY(1f).setDuration(160) }
            return
        }
        toast?.let { root.removeView(it) }
        val v = row(icon(if (good) R.drawable.i_check else R.drawable.i_help, if (good) C.GREEN else C.AMBER, 20), text(w(s), 15f).at(WRAP, WRAP, 0f, 12)) {
            background = shape(0xFF2A3448.toInt(), 18, 0xFF45536D.toInt()); setPadding(dp(16), dp(13), dp(20), dp(13)); elevation = dp(10).toFloat()
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        toast = v
        root.addView(v, FrameLayout.LayoutParams(WRAP, WRAP, Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { setMargins(dp(20), stage.paddingTop + dp(62), dp(20), 0) })
        if (moving) { v.translationY = -dp(24).toFloat(); v.alpha = 0f; v.animate().translationY(0f).alpha(1f).setDuration(180) }
        hand.postDelayed({ if (toast === v) { toast = null; v.animate().alpha(0f).setDuration(200).withEndAction { root.removeView(v) } } }, 1800L + s.length * 45)
    }

    fun hideKeyboard() { getSystemService(InputMethodManager::class.java).hideSoftInputFromWindow(root.windowToken, 0); root.requestFocus() }

    /** The microphone's permission, asked at the first press of the talk button. True: go ahead. */
    fun mayListen(): Boolean {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) return true
        micAsked = true; requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1); return false
    }
    override fun onRequestPermissionsResult(code: Int, p: Array<out String>, got: IntArray) {
        if (got.isEmpty()) return
        if (got[0] == PackageManager.PERMISSION_GRANTED) say(if (tapToTalk) "Ready. Tap the button and speak" else "Ready. Hold the button and speak", true)
        else if (shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO)) say("Without the microphone you can still type and use the buttons")
        else { say("Turn on Microphone under Permissions"); hand.postDelayed({ runCatching { startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null))) } }, 900) }
    }

    // ---- drawing
    private fun wide() = resources.configuration.run { screenWidthDp >= 640 && screenWidthDp > screenHeightDp }
    private val connecting get() = adding || digits != null || link.pcs().isEmpty()

    fun draw() {
        link.pairing = connecting
        val want = when { digits != null -> "digits $digits $saidYes"; settings -> "settings ${link.pcs().size}"; connecting -> "connect $help"; else -> "main" }
        if (want == shown) { refresh(); return }
        val first = shown == ""; val was = shown; shown = want
        if (was == "main") { talk?.drop(); hideKeyboard() }
        pill = null; notice = null; talk = null; commands = null; type = null; bottom = null
        val v = when { digits != null -> digitsPage(digits!!); settings -> settingsPage(this) ; connecting -> connectPage(); else -> mainPage() }
        stage.removeAllViews(); stage.addView(v, FrameLayout.LayoutParams(FILL, FILL))
        if (!first && moving) { v.alpha = 0f; if (settings) v.translationX = dp(40).toFloat() else v.translationY = dp(10).toFloat(); v.animate().alpha(1f).translationX(0f).translationY(0f).setDuration(220) }
        if (Build.VERSION.SDK_INT >= 28) v.accessibilityPaneTitle = want.substringBefore(' ')
        refresh()
    }

    /** What changes without a new page: who we're connected to, and what the game is doing. */
    fun refresh() {
        pill?.show(online, searching, pcName, state["wow"] as? String)
        notice?.run {
            val s = when {
                !online && !searching -> "Can't reach ${pcName.ifEmpty { "your PC" }}. Is CF Buttons and Voice open on it, on the same Wi-Fi?"
                online && state["wow"] == "running" -> "WoW isn't in front on your PC. Click into the game once."
                online && state["wow"] == "off" -> "WoW isn't open on your PC."
                else -> null
            }
            if (s != null) text = w(s)
            visibility = if (s == null) View.GONE else View.VISIBLE
        }
        talk?.refresh(); type?.refresh()
    }

    private fun mainPage(): View {
        pill = Pill(this)
        val head = row(pill!!.at(0, WRAP, 1f), iconButton(R.drawable.i_gear, "Settings") { settings = true; draw() }) { setPadding(dp(16), dp(8), dp(8), dp(4)) }
        notice = text("", 14f, C.TEXT).apply { background = shape(0xFF33291A.toInt(), 14, 0xFF6B5226.toInt()); setPadding(dp(14), dp(10), dp(14), dp(10)); accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
        val short = resources.configuration.screenHeightDp < 480
        if (wide()) {
            if (tab != Tab.TALK) side = tab
            talk = TalkPage(this, short); commands = CommandsPage(this); type = TypePage(this, true)
            val pages = FrameLayout(this); for (p in listOf(commands!!, type!!)) pages.addView(p, FrameLayout.LayoutParams(FILL, FILL))
            val pick = Choice(this, listOf(Tab.COMMANDS.name to "Commands", Tab.TYPE.name to "Type"), side.name) { go(Tab.valueOf(it)) }
            val left = col(head, notice!!.at(FILL, WRAP, 0f, 16, 4, 16), talk!!.at(FILL, 0, 1f))
            val right = col(pick.at(FILL, WRAP, 0f, 16, 10, 16, 4), pages.at(FILL, 0, 1f)).apply { background = android.graphics.drawable.ColorDrawable(0x33000000) }
            go(side)
            return row(left.at(0, FILL, .44f), right.at(0, FILL, .56f)).apply { isBaselineAligned = false }
        }
        talk = TalkPage(this, short); commands = CommandsPage(this); type = TypePage(this, false)
        val pages = FrameLayout(this); for (p in listOf(talk!!, commands!!, type!!)) pages.addView(p, FrameLayout.LayoutParams(FILL, FILL))
        val nav = LinearLayout(this).apply { setPadding(dp(12), dp(8), dp(12), dp(8)); background = android.graphics.drawable.ColorDrawable(0x40000000) }
        for (t in Tab.values()) nav.addView(col(FrameLayout(this).apply { addView(icon(t.icon, C.DIM), FrameLayout.LayoutParams(dp(24), dp(24), Gravity.CENTER)) }.at(64, 32, g = Gravity.CENTER_HORIZONTAL),
            text(t.label, 13f, C.DIM, MEDIUM, true).at(FILL, WRAP, 0f, 0, 3)) {
            tag = t; isFocusable = true; background = pressable(Color.TRANSPARENT, 18); setPadding(0, dp(6), 0, dp(5)); contentDescription = t.label; accessibilityDelegate = AsButton
            setOnClickListener { go(t) }
        }.at(0, WRAP, 1f))
        bottom = nav; go(tab)
        return col(head, notice!!.at(FILL, WRAP, 0f, 16, 4, 16), pages.at(FILL, 0, 1f), nav.at(FILL, WRAP))
    }

    fun go(t: Tab) {
        val changed = t != if (wide()) side else tab; if (wide()) side = t else tab = t
        if (changed && t != Tab.TYPE) hideKeyboard()
        if (changed && !wide()) talk?.drop()
        for ((p, x) in listOf(talk to Tab.TALK, commands to Tab.COMMANDS, type to Tab.TYPE)) p?.let {
            if (it === talk && wide()) return@let
            val on = x == t; if (on && it.visibility != View.VISIBLE && moving) { it.alpha = 0f; it.animate().alpha(1f).setDuration(160) }
            it.visibility = if (on) View.VISIBLE else View.GONE
        }
        (bottom as? ViewGroup)?.let { for (i in 0 until it.childCount) (it.getChildAt(i) as ViewGroup).run {
            val on = tag == t; isSelected = on; val box = getChildAt(0) as ViewGroup
            box.background = if (on) shape(0xFF27405F.toInt(), 16) else null
            (box.getChildAt(0) as ImageView).imageTintList = android.content.res.ColorStateList.valueOf(if (on) C.BLUE else C.DIM); (getChildAt(1) as TextView).setTextColor(if (on) C.TEXT else C.DIM)
        } }
    }

    fun closeSettings() { settings = false; draw() }
    fun addPc() { settings = false; adding = true; help = false; draw() }
    fun forgetPc(id: String) { link.forget(id); shown = ""; if (link.pcs().isEmpty()) { settings = false; state = emptyMap() }; draw() }
    fun redraw() { shown = ""; draw() }

    // ---- connecting
    private fun connectPage(): View {
        val again = link.pcs().isNotEmpty(); val short = resources.configuration.screenHeightDp < 480
        val brand = col(text("CONTROLLER FOREVER", 12f, C.GOLD, MEDIUM, true).apply { letterSpacing = .16f }, text("CF Voice", 32f, C.TEXT, SERIF, true).at(FILL, WRAP, 0f, 0, 2))
        val radar = Radar(this).at(if (short) 170 else 230, if (short) 170 else 230, g = Gravity.CENTER_HORIZONTAL)
        fun step(n: String, t: String, more: String) = row(text(n, 22f, C.GOLD, SERIF).at(30, WRAP, g = Gravity.TOP), col(text(t, 16f, C.TEXT, MEDIUM), text(more, 14f, C.MUT).at(FILL, WRAP, 0f, 0, 2)).at(0, WRAP, 1f)) { gravity = Gravity.TOP }
        val steps = col(step("1", "Open CF Buttons and Voice on your PC", "Version 3.17 or newer"), step("2", "Go to Phone and press Connect a phone", "This phone finds it by itself").at(FILL, WRAP, 0f, 0, 18),
            row(text("", 22f).at(30, WRAP), text("On a Steam Deck: open CF Voice in Decky and press Connect a phone there.", 14f, C.MUT).at(0, WRAP, 1f)).at(FILL, WRAP, 0f, 0, 16)) {
            background = shape(C.PAN, 20, C.LINE); setPadding(dp(18), dp(18), dp(18), dp(18))
        }
        val at = addresses()
        val more = if (!help) button("It doesn't find my PC", Kind.BARE) { help = true; draw() } else col(
            text("Check these", 16f, C.TEXT, MEDIUM),
            text("The phone and the PC are on the same Wi-Fi or home network. Guest Wi-Fi often keeps devices apart.", 14f, C.MUT).at(FILL, WRAP, 0f, 0, 6),
            text(if (at.size > 1) "Still nothing? Type one of these on your PC, next to Doesn't show up. Try the top one first:" else "Still nothing? Type this address on your PC, next to Doesn't show up:", 14f, C.MUT).at(FILL, WRAP, 0f, 0, 12),
            text(at.joinToString("\n").ifEmpty { "No network. Turn on Wi-Fi first." }, 20f, C.GOLD, MEDIUM).apply { setTextIsSelectable(true) }.at(FILL, WRAP, 0f, 0, 6)) {
            background = shape(C.PAN, 20, C.LINE); setPadding(dp(18), dp(16), dp(18), dp(16))
        }
        val title = text("Looking for your PC", 22f, C.TEXT, MEDIUM, true)
        val body = if (wide()) row(col(brand, radar.at(170, 170, 0f, 0, 14, 0, 8, Gravity.CENTER_HORIZONTAL), title).at(0, WRAP, .45f), col(steps, more.at(FILL, WRAP, 0f, 0, 10)).at(0, WRAP, .55f, 24)).apply { setPadding(dp(28), dp(20), dp(28), dp(20)) }
        else col(brand, radar.at(230, 230, 0f, 0, 22, 0, 10, Gravity.CENTER_HORIZONTAL), title, steps.at(FILL, WRAP, 0f, 0, 22), more.at(FILL, WRAP, 0f, 0, 12)).apply { setPadding(dp(24), dp(28), dp(24), dp(24)) }
        val frame = FrameLayout(this)
        frame.addView(middle(body), FrameLayout.LayoutParams(FILL, FILL))
        if (again) frame.addView(iconButton(R.drawable.i_back, "Back", C.TEXT) { adding = false; draw() }, FrameLayout.LayoutParams(dp(48), dp(48)).apply { setMargins(dp(8), dp(8), 0, 0) })
        return frame
    }

    /** In the middle of the screen, and scrolls when it doesn't fit. */
    private fun middle(v: View) = ScrollView(this).apply {
        isFillViewport = true; isVerticalScrollBarEnabled = false
        addView(FrameLayout(context).apply { addView(v, FrameLayout.LayoutParams(minOf(dp(if (wide()) 860 else 480), resources.displayMetrics.widthPixels), WRAP, Gravity.CENTER)) }, FrameLayout.LayoutParams(FILL, WRAP))
    }

    private fun digitsPage(d: String): View {
        val number = text("${d.take(3)} ${d.drop(3)}", 60f, C.GOLD, MEDIUM, true).apply { contentDescription = d.toList().joinToString(" "); maxLines = 1; setAutoSizeTextTypeUniformWithConfiguration(28, 60, 2, android.util.TypedValue.COMPLEX_UNIT_SP) }
        val answer = if (saidYes) col(row(ProgressBar(this).at(26, 26), text("Now press Yes on your PC too", 17f, C.TEXT, MEDIUM).at(l = 14)) { gravity = Gravity.CENTER }, button("Stop", Kind.BARE) { link.same(false); digits = null; draw() }.at(FILL, WRAP, 0f, 0, 14))
        else col(button("Yes, it's the same") { feel(false); link.same(true); saidYes = true; draw() }.at(FILL, WRAP), button("No", Kind.QUIET) { link.same(false); digits = null; draw() }.at(FILL, WRAP, 0f, 0, 12))
        return middle(col(text("Does $pcName show this number?", 22f, C.TEXT, MEDIUM, true), number.at(FILL, 96, 0f, 0, 22, 0, 6),
            text("It makes sure this is your own PC.", 15f, C.MUT, null, true), answer.at(FILL, WRAP, 0f, 0, 34)).apply { setPadding(dp(28), dp(24), dp(28), dp(24)) })
    }

    fun addresses(): List<String> = runCatching {
        Link.reachable(java.net.NetworkInterface.getNetworkInterfaces().toList().filter { it.isUp && !it.isLoopback }
            .flatMap { n -> n.inetAddresses.toList().filterIsInstance<java.net.Inet4Address>().mapNotNull { a -> a.hostAddress?.let { n.name to it } } })
            .map { if (link.listening == 0 || link.listening == 47510) it else "$it:${link.listening}" }
    }.getOrDefault(emptyList())
}

/** Top left: which PC, and whether the game is ready for it. */
class Pill(c: Context) : LinearLayout(c) {
    private val dot = View(c); private val name = c.text("", 16f, C.TEXT, MEDIUM); private val what = c.text("", 13f, C.MUT)
    init {
        gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(4), 0, dp(4))
        for (t in listOf(name, what)) { t.maxLines = 1; t.ellipsize = android.text.TextUtils.TruncateAt.END; t.setLineSpacing(0f, 1f) }
        addView(dot.at(10, 10, 0f, 2, 0, 12)); addView(c.col(name, what).at(0, WRAP, 1f))
    }
    fun show(on: Boolean, searching: Boolean, pc: String, wow: String?) {
        val (color, s) = when {
            on && wow == "front" -> C.GREEN to "WoW is ready"; on && wow == "running" -> C.AMBER to "WoW is in the background"; on && wow == "off" -> C.AMBER to "WoW isn't open"
            on -> C.GREEN to "Connected"; searching -> C.DIM to "Connecting..."; else -> C.RED to "Not connected"
        }
        dot.background = context.shape(color, 5); name.text = pc.ifEmpty { "Your PC" }; what.text = s; contentDescription = "${name.text}. $s"
    }
}
