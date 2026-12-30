import cfvoice.core.*

/** The app's own connection code against the real cf_phone.py, driven by interop.py over stdin / stdout. */
fun main(args: Array<String>) {
    val tricky = mapOf("a" to "\"\\\n\u2028 \uD83D\uDE00 \u00e9", "b" to listOf(1, 2.5, true, null, emptyMap<String, Any>()), "c" to emptyList<Any>())
    check(Json.write(Json.read(Json.write(tricky))) == Json.write(tricky))
    for (bad in listOf("", "{", "[1,]", "{\"a\"}", "nul", "\"\\x\"", "1 2", "[".repeat(100))) check(runCatching { Json.read(bad) }.isFailure) { bad }
    check(Link.reachable(listOf("v4-rmnet_data1" to "192.0.0.4", "tun0" to "100.80.1.2", "wlan0" to "192.168.1.20", "rmnet_data0" to "10.4.4.4")) == listOf("192.168.1.20", "100.80.1.2"))
    if (args.isEmpty()) { println("JSON ok"); return }

    val kept = HashMap<String, String?>()
    val link = Link(object : Store { override fun get(key: String) = kept[key]; override fun set(key: String, value: String?) { kept[key] = value } }, "Test phone",
        object : Link.Listener {
            override fun connected(pc: Pc) = say("connected ${pc.name}")
            override fun lost() = say("lost")
            override fun compare(digits: String?, pcName: String) = say("digits ${digits ?: "-"}")
            override fun message(m: Map<String, Any?>) = say("got " + Json.write(m))
            override fun trouble(why: String) = say("trouble $why")
        }, args[0].toInt())
    link.start()
    while (link.listening == 0) Thread.sleep(10)
    say("port ${link.listening}")
    for (line in generateSequence(::readLine)) {
        val (what, rest) = (line + " ").split(" ", limit = 2)
        when (what) {
            "pairing" -> link.pairing = rest.trim() == "1"
            "same" -> link.same(rest.trim() == "1")
            "send" -> link.send(Json.map(rest))
            "sound" -> link.sound(ByteArray(rest.trim().toInt()) { (it % 7).toByte() })
            "stop" -> link.stop()
            "start" -> link.start()
        }
    }
}
@Synchronized fun say(s: String) { println(s); System.out.flush() }
