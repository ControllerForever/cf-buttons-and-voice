package cfvoice.core

import java.io.DataInputStream
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.X509Certificate
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager
import kotlin.concurrent.thread

/** What is kept on the phone. */
interface Store { fun get(key: String): String?; fun set(key: String, value: String?) }

/** A PC this phone was connected to: print = the fingerprint of its key, secret = what it gave us. */
data class Pc(val id: String, val name: String, val print: String, val secret: String)

/**
 * The phone's half of cf_phone.py (read its first lines for how it works). The phone listens, the PC calls.
 * Everything in Listener is called from this class's own threads.
 */
class Link(private val store: Store, private val phoneName: String, private val says: Listener, private val port: Int = 47510) {
    interface Listener {
        fun connected(pc: Pc)
        fun lost()
        /** Six digits to compare with the PC's screen; null = that's over. */
        fun compare(digits: String?, pcName: String)
        fun message(m: Map<String, Any?>)
        fun trouble(why: String) {}
    }

    private val random = SecureRandom()
    private val phoneId = store.get("phone") ?: hex(ByteArray(8).also(random::nextBytes)).also { store.set("phone", it) }
    @Volatile var pairing = false
    @Volatile private var running = false
    @Volatile private var udp: DatagramSocket? = null
    @Volatile private var tcp: ServerSocket? = null
    @Volatile private var session: Session? = null
    @Volatile private var asking: Session? = null

    /** The port the phone really listens on (the usual one, unless something else has it). */
    @Volatile var listening = 0; private set

    @Suppress("UNCHECKED_CAST")
    fun pcs(): List<Pc> = try {
        (Json.read(store.get("pcs") ?: "[]") as List<Map<String, Any?>>).map { Pc(it["id"] as String, it["name"] as String, it["print"] as String, it["secret"] as String) }
    } catch (_: Exception) { emptyList() }

    private fun keep(list: List<Pc>) =
        store.set("pcs", Json.write(list.map { mapOf("id" to it.id, "name" to it.name, "print" to it.print, "secret" to it.secret) }))

    @Synchronized private fun add(pc: Pc) = keep(pcs().filter { it.id != pc.id } + pc)
    @Synchronized fun forget(id: String) { keep(pcs().filter { it.id != id }); session?.takeIf { it.pc?.id == id }?.close() }

    val isConnected get() = session != null

    fun start() {
        if (running) return
        running = true
        thread(name = "cf-listen", isDaemon = true) { listen() }
        thread(name = "cf-answer", isDaemon = true) { answer() }
    }

    fun stop() {
        running = false
        runCatching { udp?.close() }; runCatching { tcp?.close() }
        session?.close(); asking?.close()
    }

    /** The player says both screens show the same number, or not. */
    fun same(yes: Boolean) { asking?.let { it.send(mapOf("t" to if (yes) "match" else "refuse")); if (!yes) it.close(300) } }

    fun send(m: Map<String, Any?>): Boolean { val s = session ?: return false; s.send(m); return true }
    fun sound(pcm: ByteArray) { session?.put('A', pcm) }

    // ---- "is anyone there"
    private fun answer() {
        while (running) {
            try {
                DatagramSocket(null).use { s ->
                    udp = s; s.reuseAddress = true; s.broadcast = true; s.bind(InetSocketAddress(port))
                    val buf = ByteArray(2048)
                    while (running) {
                        val p = DatagramPacket(buf, buf.size); s.receive(p)
                        val m = try { Json.map(String(p.data, 0, p.length)) } catch (_: IllegalArgumentException) { continue }
                        val pc = m["pc"] as? String ?: continue
                        // (only a PC we know, or any PC that is being connected while our "looking for your PC" page is open)
                        if (listening == 0 || !(pcs().any { it.id == pc } || pairing && (m["pair"] as? Double ?: 0.0) > 0)) continue
                        val said = Json.write(mapOf("cfv" to 1, "phone" to phoneId, "port" to listening)).toByteArray()
                        runCatching { s.send(DatagramPacket(said, said.size, p.socketAddress)) }
                    }
                }
            } catch (_: IOException) { pause() }
        }
    }

    // ---- the PC's call
    private fun listen() {
        var use = port
        while (running) {
            try {
                ServerSocket().use { s ->
                    tcp = s; s.reuseAddress = true; s.bind(InetSocketAddress(use)); listening = s.localPort
                    while (running) { val c = s.accept(); thread(name = "cf-pc", isDaemon = true) { Session(c).run() } }
                }
            } catch (_: IOException) { if (running && listening == 0) use = 0; pause() }
        }
        listening = 0
    }

    /** One PC connection at a time gets to show its digits. */
    @Synchronized private fun claim(s: Session): Boolean { if (asking != null) return false; asking = s; return true }

    private fun pause() { if (running) Thread.sleep(500) }

    private inner class Session(private val raw: Socket) {
        var pc: Pc? = null
        private val out = LinkedBlockingQueue<ByteArray>()
        @Volatile private var open = true
        private lateinit var tls: SSLSocket
        private lateinit var input: DataInputStream

        fun send(m: Map<String, Any?>) = put('J', Json.write(m).toByteArray())
        fun put(kind: Char, body: ByteArray) {
            if (open) out.add(ByteBuffer.allocate(5 + body.size).put(kind.code.toByte()).putInt(body.size).put(body).array())
        }

        fun close(after: Long = 0) {
            if (after > 0) thread(isDaemon = true) { Thread.sleep(after); close() }
            else { open = false; out.add(ByteArray(0)); thread(isDaemon = true) { runCatching { raw.close() } } }  // (never on the screen's thread)
        }

        private fun hear(): Map<String, Any?>? {
            val kind = input.readByte().toInt(); val size = input.readInt()
            if (size < 0 || size > 1 shl 20) throw IOException("not ours")
            val body = ByteArray(size); input.readFully(body)
            return if (kind == 'J'.code) try { Json.map(String(body)) } catch (e: IllegalArgumentException) { throw IOException(e) } else null
        }

        private fun want(t: String): Map<String, Any?> { while (true) { val m = hear() ?: continue; if (m["t"] == "ping") continue; if (m["t"] == t) return m; throw IOException("expected $t") } }

        fun run() {
            var told = false
            try {
                raw.tcpNoDelay = true; raw.soTimeout = 8000
                val seen = Seen()
                tls = SSLContext.getInstance("TLS").apply { init(null, arrayOf(seen), random) }.socketFactory.createSocket(raw, "cfvoice", raw.port, true) as SSLSocket
                tls.useClientMode = true; tls.startHandshake()
                val print = sha(seen.key ?: throw IOException("no key"))
                input = DataInputStream(tls.inputStream.buffered())
                thread(name = "cf-send", isDaemon = true) { sending() }

                val hi = want("hi"); val id = hi["pc"] as String; val name = hi["name"] as? String ?: "PC"
                val known = pcs().firstOrNull { it.id == id && it.print == hex(print) }
                val me = mapOf("phone" to phoneId, "name" to phoneName)
                if (known != null) {
                    send(me + mapOf("t" to "auth", "secret" to known.secret)); pc = known.copy(name = name)
                } else {
                    if (!pairing || hi["pair"] != true || !claim(this)) return
                    told = true
                    pc = pair(me, print, id, name) ?: return
                    asking = null; told = false; says.compare(null, name)
                }
                while (open) {
                    val m = hear() ?: continue
                    when (m["t"]) {
                        "ping" -> send(mapOf("t" to "ping"))
                        "forgotten" -> { forget(id); says.trouble("$name doesn't know this phone any more. Connect it again."); return }
                        else -> {
                            if (session !== this) { session?.close(); if (known == null || known.name != name) add(pc!!); session = this; says.connected(pc!!) }
                            says.message(m)
                        }
                    }
                }
            } catch (_: Exception) {
            } finally {
                close()
                if (asking === this) asking = null
                if (told) says.compare(null, "")
                if (session === this) { session = null; says.lost() }
            }
        }

        /** The six digits, then both have to say yes. */
        private fun pair(me: Map<String, Any?>, print: ByteArray, id: String, name: String): Pc? {
            send(me + mapOf("t" to "pair"))
            val promised = want("commit")["commit"] as String
            val mine = ByteArray(16).also(random::nextBytes)
            send(mapOf("t" to "number", "number" to hex(mine)))
            val theirs = unhex(want("number")["number"] as String)
            if (hex(sha("cfv-commit".toByteArray(), theirs, print)) != promised) throw IOException("changed its number")
            says.compare(digits(print, theirs, mine), name)
            raw.soTimeout = 15000
            while (true) {
                val m = hear() ?: continue
                when (m["t"]) {
                    "ping" -> send(mapOf("t" to "ping"))
                    "paired" -> { raw.soTimeout = 15000; return Pc(id, name, hex(print), m["secret"] as String).also(::add) }
                    "refused" -> { says.trouble("Your PC said no. Try again when you're ready."); return null }
                }
            }
        }

        private fun sending() {
            try {
                val o = tls.outputStream
                while (open) { val b = out.poll(1, TimeUnit.SECONDS) ?: continue; if (b.isNotEmpty()) { o.write(b); if (out.isEmpty()) o.flush() } }
            } catch (_: IOException) { close() }
        }
    }

    /** Takes any key and writes it down: run() compares it with the one we know, or both screens' digits do. */
    private class Seen : X509TrustManager {
        var key: ByteArray? = null
        override fun checkClientTrusted(c: Array<X509Certificate>, a: String) = throw java.security.cert.CertificateException("we're no server")
        override fun checkServerTrusted(c: Array<X509Certificate>, a: String) { key = c[0].encoded }
        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }

    companion object {
        private val HOME = listOf("wlan", "swlan", "ap", "eth", "usb", "rndis")
        private val MOBILE = listOf("rmnet", "ccmni", "clat", "wwan", "pdp")
        /** Of (network's name, address): the ones a PC can reach, Wi-Fi first. Mobile data also hides behind names like
         *  v4-rmnet_data1, with 192.0.0.x as its address. */
        fun reachable(all: List<Pair<String, String>>): List<String> = all
            .filter { (name, ip) -> MOBILE.none { it in name } && listOf("127.", "169.254.", "192.0.0.").none { ip.startsWith(it) } }
            .sortedBy { (name, _) -> if (HOME.any { name.startsWith(it) }) 0 else 1 }.map { it.second }.distinct()

        fun sha(vararg parts: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").run { parts.forEach(::update); digest() }
        fun hex(b: ByteArray) = b.joinToString("") { "%02x".format(it) }
        fun unhex(s: String) = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
        fun digits(print: ByteArray, pcNumber: ByteArray, phoneNumber: ByteArray): String {
            val n = java.math.BigInteger(1, sha("cfv-digits".toByteArray(), print, pcNumber, phoneNumber).copyOf(8))
            return n.mod(java.math.BigInteger.valueOf(1000000)).toString().padStart(6, '0')
        }
    }
}
