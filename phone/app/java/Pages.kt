package cfvoice.app

import android.content.Context
import android.graphics.Color
import android.os.SystemClock
import android.text.*
import android.view.Gravity
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.*

/** Which chat it goes to. The same choice on every page. */
class Chips(private val app: Main, private val picked: () -> Unit) : HorizontalScrollView(app) {
    private val line = app.row(); private var filled: List<Pair<String, String>> = emptyList()
    init { isHorizontalScrollBarEnabled = false; clipToPadding = false; setPadding(dp(16), 0, dp(16), 0); addView(line); fill() }
    fun fill() {
        if (filled != app.channels()) {
            filled = app.channels(); line.removeAllViews()
            for ((id, name) in filled) line.addView(app.text(name, 15f, C.MUT, MEDIUM, true).apply {
                tag = id; isFocusable = true; minWidth = dp(60); setPadding(dp(16), 0, dp(16), 0); accessibilityDelegate = AsButton; setOnClickListener { app.channel = id; app.talk?.chips?.fill(); app.type?.chips?.fill(); picked() }
            }.at(WRAP, 44, r = 8))
        }
        for (i in 0 until line.childCount) (line.getChildAt(i) as TextView).run {
            val on = tag == app.channel; val c = C.chat(tag as String); isSelected = on
            setTextColor(if (on) c else C.MUT); background = app.pressable(if (on) C.mix(C.PAN, c, .16f) else C.PAN, 22, if (on) c else C.LINE)
        }
        post { middle(true) }
    }
    /** The picked one stays in view. */
    private fun middle(soft: Boolean) { val v = line.findViewWithTag<View>(app.channel) ?: return; val x = (v.left - (width - v.width) / 2).coerceAtLeast(0); if (soft) smoothScrollTo(x, 0) else scrollTo(x, 0) }
    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) { super.onSizeChanged(w, h, ow, oh); post { middle(false) } }
}

/** Hold, speak, let go. Then look at the words (or not) and send them. */
class TalkPage(private val app: Main, short: Boolean) : LinearLayout(app) {
    val chips = Chips(app) { edited() }
    private val orb = Orb(app, { !app.tapToTalk }, ::down, ::up, ::drop)
    private val hint = app.text("", 20f, C.TEXT, MEDIUM, true); private val small = app.text("", 14f, C.MUT, null, true)
    private val foot = FrameLayout(app); private var card: EditText? = null; private var cardChannel: String? = null
    private var mic: Mic? = null; private var began = 0L; private var asked = 0L; private var turn = 0

    init {
        orientation = VERTICAL; setPadding(0, dp(if (short) 4 else 12), 0, dp(if (short) 8 else 14))
        addView(chips.at(FILL, WRAP)); addView(orb.at(FILL, 0, 1f)); addView(hint.at(FILL, WRAP, 0f, 20, 0, 20)); addView(small.at(FILL, WRAP, 0f, 24, 3, 24, if (short) 6 else 16)); addView(foot.at(FILL, WRAP, 0f, 16, 8, 16))
        hint.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        orb.onLeaving = { words() }; showHistory(); refresh()
    }

    /** With the words waiting, a small screen has no room for everything: they come first. */
    private fun room() {
        val tall = height / resources.displayMetrics.density / resources.configuration.fontScale; val busy = card != null
        orb.visibility = if (busy && tall < 330) GONE else VISIBLE
        hint.visibility = if (busy && tall < 480) GONE else VISIBLE
        small.visibility = if (tall < 330 || busy && tall < 560) GONE else VISIBLE
    }
    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) { super.onSizeChanged(w, h, ow, oh); post { room() } }

    fun refresh() {
        if (orb.mode == Orb.Mode.READY || orb.mode == Orb.Mode.OFF) orb.mode = if (app.online && app.ready) Orb.Mode.READY else Orb.Mode.OFF
        words()
    }

    private fun words() {
        val (a, b) = when (orb.mode) {
            Orb.Mode.LISTENING -> if (orb.leaving) "Let go to throw it away" to "Slide back to keep talking" else "Listening..." to if (app.tapToTalk) "Tap again when you're done" else "Let go when you're done"
            Orb.Mode.WORKING -> "One moment..." to "Your PC is working out the words"
            Orb.Mode.OFF -> when { app.searching -> "Connecting..." to ""; !app.online -> "Not connected" to "It connects by itself when your PC is there"; else -> "Almost ready" to "Your PC is starting its speech engine" }
            Orb.Mode.READY -> (if (app.tapToTalk) "Tap and speak" else "Hold and speak") to "A line for ${app.channelName(app.channel)}, or a command like \u201Cbags\u201D"
        }
        if (hint.text.toString() != app.w(a)) hint.text = app.w(a)
        if (small.text.toString() != app.w(b)) small.text = app.w(b)
    }

    // ---- talking
    private fun down() {
        if (orb.mode == Orb.Mode.WORKING || orb.mode == Orb.Mode.LISTENING) return
        if (!app.online) return app.fail("Your PC isn't connected")
        if (!app.ready) return app.fail("Your PC is still starting its speech engine")
        if (!app.mayListen()) return
        clearCard(); app.hideKeyboard(); app.feel(true); began = SystemClock.uptimeMillis(); val mine = ++turn
        app.link.send(mapOf("t" to "talk", "channel" to app.channel, "check" to app.checkFirst))
        orb.level = 0f; orb.mode = Orb.Mode.LISTENING; words()
        mic = Mic({ app.link.sound(it) }, { orb.level = it }, { good -> post { if (turn == mine) over(good) } }).also { it.start() }
        postDelayed({ if (turn == mine && orb.mode == Orb.Mode.LISTENING) up() }, 110_000)
    }

    private fun up() {
        if (orb.mode != Orb.Mode.LISTENING) return
        if (SystemClock.uptimeMillis() - began < 300) { drop(); app.say(if (app.tapToTalk) "Tap once, speak, and tap again" else "Hold the button while you speak"); return }
        app.feel(false); mic?.stop(); orb.mode = Orb.Mode.WORKING; words()
    }

    /** The microphone is off and every bit of sound is on its way. */
    private fun over(good: Boolean) {
        mic = null
        if (!good) { app.link.send(mapOf("t" to "talk_cancel")); orb.mode = Orb.Mode.READY; refresh(); app.fail("The microphone didn't start. Is another app using it?"); return }
        if (orb.mode == Orb.Mode.LISTENING) { orb.mode = Orb.Mode.WORKING; words() }
        app.link.send(mapOf("t" to "talk_end")); asked = SystemClock.uptimeMillis(); val mine = turn
        postDelayed({ if (turn == mine && orb.mode == Orb.Mode.WORKING) { turn++; orb.mode = Orb.Mode.READY; refresh(); app.fail("Your PC didn't answer. Try again") } }, 30_000)
    }

    /** Thrown away: nothing of it is used. */
    fun drop() {
        if (orb.mode != Orb.Mode.LISTENING && mic == null) return
        turn++; mic?.drop(); mic = null; app.link.send(mapOf("t" to "talk_cancel")); orb.mode = Orb.Mode.READY; refresh()
    }
    fun lost() { turn++; mic?.drop(); mic = null; orb.mode = Orb.Mode.OFF; refresh() }
    fun listening() {}
    fun sorry(why: String) { turn++; mic?.drop(); mic = null; orb.mode = Orb.Mode.READY; refresh(); app.fail(why) }
    fun back(): Boolean { if (orb.mode == Orb.Mode.LISTENING) { drop(); return true }; if (card != null) { clearCard(); return true }; return false }

    fun heard(m: Map<String, Any?>) {
        if (orb.mode != Orb.Mode.WORKING) return
        turn++; orb.mode = Orb.Mode.READY; refresh()
        val text = m["text"] as? String ?: ""; val sent = m["sent"] == true; val why = m["why"] as? String
        when (m["kind"]) {
            "none" -> if (why == "nothing") app.fail("I didn't hear any words") else app.say("Thrown away", true)
            "window" -> if (sent) { app.feel(false); app.say("${m["name"]}", true) } else app.fail(why ?: "That didn't work")
            "command" -> if (sent) app.remember(null, "${m["said"]}") else { showCard(null, text, "${m["said"]}"); if (why != null) app.fail(why) }
            else -> { val ch = m["channel"] as? String; if (sent) app.remember(ch, text) else { showCard(ch, text, null); if (why != null) app.fail(why) } }
        }
    }

    // ---- the words, before they go
    private fun edited() { if (card != null && cardChannel != null) { cardChannel = app.channel; tint() }; words() }
    private var tag_: TextView? = null
    private fun tint() { tag_?.run { text = if (cardChannel == null) "Command" else "To ${app.channelName(cardChannel)}"; setTextColor(if (cardChannel == null) C.GOLD else C.chat(cardChannel)) } }

    private fun showCard(channel: String?, text: String, said: String?) {
        cardChannel = channel
        val e = lineBox(app, 18f).apply { setText(text); setSelection(this.text.length); maxLines = 4; contentDescription = "What you said" }
        val tag = app.text("", 13f, C.TEXT, MEDIUM); tag_ = tag; tint()
        val send = app.button("Send", iconId = R.drawable.i_send) {
            val t = e.text.toString().trim(); if (t.isEmpty()) return@button
            app.hideKeyboard(); e.isEnabled = false
            app.sendLine(cardChannel, t) { why -> if (card === e) if (why == null) clearCard() else e.isEnabled = true }
        }
        e.setOnEditorActionListener { _, _, _ -> send.performClick(); true }
        val v = app.col(app.row(tag.at(0, WRAP, 1f), app.iconButton(R.drawable.i_close, "Throw away") { clearCard() }), if (said != null) app.text("You said \u201C$said\u201D", 14f, C.MUT).at(FILL, WRAP, 0f, 0, 0, 0, 2) else View(app).at(0, 0), e.at(FILL, WRAP), send.at(FILL, WRAP, 0f, 0, 10, 14)) {
            background = app.shape(C.PAN, 22, C.LINE); setPadding(dp(18), dp(4), dp(4), dp(16))
        }
        card = e; put(v)
    }
    private fun clearCard() { if (card == null) return; card = null; app.hideKeyboard(); showHistory() }

    fun showHistory() {
        if (card != null) return
        val last = app.history.firstOrNull()
        val pick = Choice(app, listOf("check" to "Check first", "now" to "Just send"), if (app.checkFirst) "check" else "now") { app.checkFirst = it == "check" }
        put(app.col(if (last == null) View(app).at(0, 0) else sentRow(app, last).at(FILL, WRAP, 0f, 4, 4, 4, 12), pick.at(FILL, WRAP)))
    }
    private fun put(v: View) { room(); foot.removeAllViews(); foot.addView(v, FrameLayout.LayoutParams(FILL, WRAP)); if (moving && isAttachedToWindow) { v.alpha = 0f; v.translationY = dp(14).toFloat(); v.animate().alpha(1f).translationY(0f).setDuration(200) } }
}

fun sentRow(app: Main, s: Said) = app.row(app.icon(R.drawable.i_check, C.GREEN, 18), app.text(SpannableStringBuilder().apply {
    append(if (s.channel == null) "Done: " else app.channelName(s.channel) + ": ", android.text.style.ForegroundColorSpan(if (s.channel == null) C.GOLD else C.chat(s.channel)), 0); append(s.text)
}, 14f, C.MUT).apply { maxLines = 1; ellipsize = TextUtils.TruncateAt.END }.at(0, WRAP, 1f, 10)) { contentDescription = "Sent" }

/** A box for one chat line: as long as WoW's own allows. */
fun lineBox(app: Context, size: Float) = EditText(app).apply {
    textSize = size; setTextColor(C.TEXT); setHintTextColor(C.DIM); background = null; setPadding(0, app.dp(6), app.dp(14), app.dp(6)); gravity = Gravity.TOP
    filters = arrayOf(InputFilter.LengthFilter(255)); inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_AUTO_CORRECT
    imeOptions = EditorInfo.IME_ACTION_SEND or EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_FLAG_NO_FULLSCREEN; setHorizontallyScrolling(false); maxLines = 6
}

/** Everything one tap can do. Hold one to keep it at the top. */
class CommandsPage(private val app: Main) : ScrollView(app) {
    private val list = app.col()
    init { isVerticalScrollBarEnabled = false; clipToPadding = false; setPadding(dp(16), dp(8), dp(16), dp(24)); addView(list); fill() }

    fun fill() {
        list.removeAllViews()
        val all = app.groups(); val every = all.flatMap { g -> items(g).map { g["id"] as String to it } }
        if (all.isEmpty()) { list.addView(app.text("The buttons show up here when your PC is connected.", 16f, C.MUT, null, true).at(FILL, WRAP, 0f, 24, 80, 24)); return }
        val top = app.favourites.mapNotNull { id -> every.firstOrNull { it.second["id"] == id } }
        list.addView(app.heading("Favorites").at(FILL, WRAP, 0f, 4, 4, 4, 10))
        if (top.isEmpty()) list.addView(app.row(app.icon(R.drawable.i_star, C.GOLD, 22), app.text("Hold any button to keep it up here.", 15f, C.MUT).at(0, WRAP, 1f, 14)) { background = app.shape(0x33000000, 16, C.LINE); setPadding(dp(16), dp(14), dp(16), dp(14)) })
        else list.addView(Tiles(app, 96).apply { top.forEach { (g, i) -> addView(tile(g, i)) } })
        for (g in all) {
            val id = g["id"] as String
            list.addView(app.heading(g["name"] as? String ?: "").at(FILL, WRAP, 0f, 4, 26, 4, 10))
            list.addView(Tiles(app, when (id) { "marks" -> 62; "own" -> 150; else -> 96 }, if (id == "marks") 8 else 10).apply { items(g).forEach { addView(tile(id, it)) } })
        }
    }
    @Suppress("UNCHECKED_CAST") private fun items(g: Map<String, Any?>) = g["items"] as? List<Map<String, Any?>> ?: emptyList()

    private fun tile(group: String, i: Map<String, Any?>): View {
        val id = i["id"] as String; val name = i["name"] as? String ?: id; val pic = picture(group, id); val word = group == "emotes" || pic == 0
        val label = app.text(name, if (group == "marks") 12f else 14f, if (group == "marks") C.MUT else C.TEXT, MEDIUM, true).apply { maxLines = 2; ellipsize = TextUtils.TruncateAt.END; setLineSpacing(0f, 1f) }
        val color = when (group) { "marks" -> if (id == "clear mark") C.MUT else null; "own" -> C.GOLD; else -> C.BLUE }
        val inside = if (word) app.col(label.at(FILL, WRAP)) else if (group == "own") app.col(app.row(app.icon(pic, color, 20), label.apply { gravity = Gravity.START; maxLines = 1 }.at(0, WRAP, 1f, 10)), app.text(i["does"] as? String ?: "", 12f, C.DIM).apply { maxLines = 1; ellipsize = TextUtils.TruncateAt.END }.at(FILL, WRAP, 0f, 0, 5))
        else app.col(app.icon(pic, color, if (group == "marks") 30 else 26).apply { (layoutParams as LinearLayout.LayoutParams).gravity = Gravity.CENTER_HORIZONTAL }, label.at(FILL, WRAP, 0f, 0, if (group == "marks") 5 else 8))
        inside.gravity = Gravity.CENTER; inside.setPadding(dp(if (group == "own") 14 else 4), dp(10), dp(if (group == "own") 14 else 4), dp(10))
        val ok = app.icon(R.drawable.i_check, C.GREEN, 30).apply { alpha = 0f }
        return FrameLayout(app).apply {
            minimumHeight = dp(if (group == "emotes") 50 else if (group == "marks") 74 else if (group == "own") 66 else 86); background = app.pressable(C.PAN, 18, C.LINE); isFocusable = true
            contentDescription = if (group == "marks" && id != "clear mark") "Mark $name" else name; accessibilityDelegate = AsButton
            addView(inside, FrameLayout.LayoutParams(FILL, WRAP, Gravity.CENTER)); addView(ok, FrameLayout.LayoutParams(dp(30), dp(30), Gravity.CENTER))
            setOnClickListener {
                app.feel(false); inside.animate().alpha(.35f).setDuration(80)
                app.ask(mapOf("t" to "press", "id" to id)) { why ->
                    inside.animate().cancel()
                    if (why != null) { inside.alpha = 1f; app.fail(why) }
                    else { inside.alpha = .12f; ok.alpha = 1f; ok.animate().alpha(0f).setStartDelay(420).setDuration(200); inside.animate().alpha(1f).setStartDelay(420).setDuration(200).withEndAction { inside.animate().startDelay = 0 } }
                }
            }
            setOnLongClickListener {
                val had = id in app.favourites; app.favourites = if (had) app.favourites - id else app.favourites + id
                app.feel(true); app.say(if (had) "$name is no longer a favorite" else "$name is a favorite now", true)
                val y = scrollY; val tall = list.height; fill(); list.post { scrollTo(0, (y + list.height - tall).coerceAtLeast(0)) }; true
            }
        }
    }

    private fun picture(group: String, id: String) = when {
        group == "own" -> R.drawable.i_own
        else -> when (id) {
            "mark skull" -> R.drawable.m_skull; "mark cross" -> R.drawable.m_cross; "mark square" -> R.drawable.m_square; "mark moon" -> R.drawable.m_moon; "mark triangle" -> R.drawable.m_triangle
            "mark diamond" -> R.drawable.m_diamond; "mark circle" -> R.drawable.m_circle; "mark star" -> R.drawable.m_star; "clear mark" -> R.drawable.m_clear
            "invite" -> R.drawable.i_invite; "trade" -> R.drawable.i_trade; "inspect" -> R.drawable.i_inspect; "follow" -> R.drawable.i_follow; "duel" -> R.drawable.i_duel
            "ready check" -> R.drawable.i_ready; "roll" -> R.drawable.i_roll; "dismount" -> R.drawable.i_dismount; "go afk" -> R.drawable.i_afk; "do not disturb" -> R.drawable.i_dnd; "time played" -> R.drawable.i_time
            "bags" -> R.drawable.i_bags; "map" -> R.drawable.i_map; "character" -> R.drawable.i_character; "spellbook" -> R.drawable.i_spellbook; "talents" -> R.drawable.i_talents; "quest log" -> R.drawable.i_quests
            "friends" -> R.drawable.i_friends; "guild" -> R.drawable.i_guild; "close all" -> R.drawable.i_closeall; "screenshot" -> R.drawable.i_shot
            else -> 0
        }
    }
}

/** The phone's keyboard, with any language and its own dictation, straight into WoW's chat. */
class TypePage(private val app: Main, wide: Boolean) : ScrollView(app) {
    val chips = Chips(app) {}
    private val box = lineBox(app, 18f).apply { hint = "Write a line"; minLines = 2 }
    private val count = app.text("0 / 255", 13f, C.DIM); private val saved = app.col(); private var tidy = false
    private val star = app.iconButton(R.drawable.i_star, "Save this line", C.GOLD) { val t = words(); if (t.isNotEmpty()) { if (t !in app.lines) app.lines = listOf(t) + app.lines; app.say("Saved", true); fill() } }
    private val send = app.button("Send", iconId = R.drawable.i_send) { go() }
    private fun words() = box.text.toString().trim()

    init {
        isVerticalScrollBarEnabled = false; clipToPadding = false; setPadding(0, dp(12), 0, dp(24))
        val card = app.col(box.at(FILL, WRAP), app.row(count.at(0, WRAP, 1f), star, send.at(l = 4))) { background = app.shape(C.PAN, 22, C.LINE); setPadding(dp(18), dp(10), dp(12), dp(12)) }
        addView(app.col(chips.at(FILL, WRAP), card.at(FILL, WRAP, 0f, 16, 14, 16), saved.at(FILL, WRAP, 0f, 16, 26, 16)))
        box.setOnEditorActionListener { _, _, _ -> go(); true }
        box.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun afterTextChanged(s: Editable) { count.text = "${s.length} / 255"; count.setTextColor(if (s.length >= 240) C.AMBER else C.DIM); refresh() }
        })
        if (wide) chips.visibility = GONE  // (the talk side beside it shows them)
        fill(); refresh()
    }
    fun refresh() { val on = words().isNotEmpty(); send.alpha = if (on && app.online) 1f else .45f; star.alpha = if (on) 1f else .35f }

    private fun go() {
        val t = words(); if (t.isEmpty()) return
        app.sendLine(app.channel, t) { why -> if (why == null) { if (words() == t) box.setText(""); app.say("Sent", true) } }  // (stays in the box when it didn't work)
    }

    private fun fill() {
        saved.removeAllViews()
        saved.addView(app.row(app.heading("Saved lines").at(0, WRAP, 1f, 4), app.text(if (tidy) "Done" else "Edit", 15f, C.BLUE, MEDIUM, true).apply {
            isFocusable = true; background = app.pressable(Color.TRANSPARENT, 16); setPadding(dp(14), 0, dp(14), 0); accessibilityDelegate = AsButton; setOnClickListener { tidy = !tidy; fill() }
            if (app.lines.isEmpty()) visibility = INVISIBLE
        }.at(WRAP, 44)))
        if (app.lines.isEmpty()) saved.addView(app.text("Write a line and tap the star to keep it here.", 15f, C.MUT).at(FILL, WRAP, 0f, 4, 4))
        for (l in app.lines) saved.addView(app.row(
            app.text(l, 16f).apply { maxLines = 2; ellipsize = TextUtils.TruncateAt.END; gravity = Gravity.CENTER_VERTICAL; isFocusable = true; background = app.pressable(Color.TRANSPARENT, 16); setPadding(dp(16), dp(8), dp(8), dp(8)); minHeight = dp(52)
                setOnClickListener { box.setText(l); box.setSelection(box.text.length); smoothScrollTo(0, 0) } }.at(0, WRAP, 1f),
            if (tidy) app.iconButton(R.drawable.i_close, "Remove $l", C.RED) { app.lines = app.lines - l; if (app.lines.isEmpty()) tidy = false; fill() }
            else app.iconButton(R.drawable.i_send, "Send $l", C.BLUE) { app.sendLine(app.channel, l) { why -> if (why == null) app.say("Sent", true) } }) { background = app.shape(C.PAN, 16, C.LINE) }.at(FILL, WRAP, 0f, 0, 0, 0, 8))
    }
}

fun settingsPage(app: Main): View {
    fun group(title: String, vararg v: View) = app.col(app.heading(title).at(FILL, WRAP, 0f, 4, 24, 4, 10), app.col(*v) { background = app.shape(C.PAN, 20, C.LINE); setPadding(app.dp(18), app.dp(8), app.dp(18), app.dp(8)) })
    fun switch(name: String, more: String, on: Boolean, set: (Boolean) -> Unit): View {
        val s = Switch(app).apply { isChecked = on; isClickable = false; isFocusable = false; importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            val st = arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf())
            thumbTintList = android.content.res.ColorStateList(st, intArrayOf(C.BLUE, C.MUT)); trackTintList = android.content.res.ColorStateList(st, intArrayOf(C.BLUE, C.DIM)) }
        return app.row(app.col(app.text(name, 16f), app.text(more, 13f, C.MUT)).at(0, WRAP, 1f, 0, 0, 12), s) {
            minimumHeight = app.dp(64); isFocusable = true; background = app.pressable(Color.TRANSPARENT, 12); contentDescription = "$name, ${if (on) "on" else "off"}"
            setOnClickListener { s.isChecked = !s.isChecked; set(s.isChecked); contentDescription = "$name, ${if (s.isChecked) "on" else "off"}" }
        }
    }
    fun choice(name: String, a: Pair<String, String>, b: Pair<String, String>, first: Boolean, set: (Boolean) -> Unit) =
        app.col(app.text(name, 16f), Choice(app, listOf(a, b), if (first) a.first else b.first) { set(it == a.first) }.apply { background = app.shape(C.INK, 24, C.LINE) }.at(FILL, WRAP, 0f, 0, 8)) { setPadding(0, app.dp(10), 0, app.dp(10)) }
    val pcs = app.link.pcs().map { pc ->
        val slot = FrameLayout(app)
        fun put(v: View) { slot.removeAllViews(); slot.addView(v, FrameLayout.LayoutParams(FILL, WRAP)) }
        fun plain() { put(app.row(app.icon(R.drawable.i_pc, C.BLUE), app.text(pc.name, 16f).at(0, WRAP, 1f, 14), app.button("Remove", Kind.BARE) {
            put(app.col(app.text("Remove ${pc.name}? You can connect it again any time.", 15f, C.MUT), app.row(app.button("Remove", Kind.QUIET) { app.forgetPc(pc.id) }.at(0, WRAP, 1f), app.button("Keep", Kind.BARE) { plain() }.at(0, WRAP, 1f, 8)).at(FILL, WRAP, 0f, 0, 10)) { setPadding(0, app.dp(10), 0, app.dp(10)) })
        }) { minimumHeight = app.dp(60) }) }
        plain(); slot as View
    }
    val body = app.col(
        group("Talking", choice("Talk button", "hold" to "Hold to talk", "tap" to "Tap to talk", !app.tapToTalk) { app.tapToTalk = !it }, choice("After you speak", "check" to "Check first", "now" to "Just send", app.checkFirst) { app.checkFirst = it }),
        group("This phone", switch("Keep the screen on", "While this app is open", app.awake) { app.awake = it }, switch("Vibrate", "A small tap when something is sent", app.buzz) { app.buzz = it }),
        group("Your PC", *pcs.toTypedArray(), app.button("Connect another PC", Kind.BARE, R.drawable.i_plus) { app.addPc() }.at(FILL, WRAP)),
        group("About", app.col(app.text("CF Voice ${app.packageManager.getPackageInfo(app.packageName, 0).versionName}", 16f), app.text("Your voice and your lines go straight to your own PC, locked with its key. No account, and nothing is kept online.", 14f, C.MUT).at(FILL, WRAP, 0f, 0, 6),
            app.text("One tap does one thing. Not made by or connected with Blizzard Entertainment.", 14f, C.MUT).at(FILL, WRAP, 0f, 0, 8)) { setPadding(0, app.dp(10), 0, app.dp(12)) })) { setPadding(app.dp(16), 0, app.dp(16), app.dp(28)) }
    val scroll = ScrollView(app).apply { isVerticalScrollBarEnabled = false; addView(FrameLayout(app).apply { addView(body, FrameLayout.LayoutParams(minOf(app.dp(620), app.resources.displayMetrics.widthPixels), WRAP, Gravity.CENTER_HORIZONTAL)) }) }
    return app.col(app.row(app.iconButton(R.drawable.i_back, "Back", C.TEXT) { app.closeSettings() }, app.text("Settings", 22f, C.TEXT, SERIF).at(l = 8)) { setPadding(app.dp(8), app.dp(8), app.dp(16), app.dp(4)) }, scroll.at(FILL, 0, 1f))
}
