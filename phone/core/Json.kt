package cfvoice.core

/** Just enough JSON for the messages. Objects are Map<String, Any?>, lists are List<Any?>, numbers are Double. */
object Json {
    fun write(v: Any?): String = StringBuilder().also { put(it, v) }.toString()

    private fun put(b: StringBuilder, v: Any?) {
        when (v) {
            null -> b.append("null")
            is Boolean, is Int, is Long -> b.append(v)
            is Number -> b.append(if (v.toDouble() == v.toLong().toDouble()) v.toLong().toString() else v.toString())
            is Map<*, *> -> { b.append('{'); var first = true
                for ((k, x) in v) { if (!first) b.append(','); first = false; text(b, k.toString()); b.append(':'); put(b, x) }
                b.append('}') }
            is Iterable<*> -> { b.append('['); var first = true
                for (x in v) { if (!first) b.append(','); first = false; put(b, x) }
                b.append(']') }
            else -> text(b, v.toString())
        }
    }

    private fun text(b: StringBuilder, s: String) {
        b.append('"')
        for (c in s) when {
            c == '"' || c == '\\' -> b.append('\\').append(c)
            c < ' ' || c.isSurrogate() || c == '\u2028' || c == '\u2029' -> b.append("\\u").append(c.code.toString(16).padStart(4, '0'))
            else -> b.append(c)
        }
        b.append('"')
    }

    /** Throws IllegalArgumentException for anything that isn't JSON. */
    fun read(s: String): Any? = Reader(s).run { val v = value(0); space(); require(at == s.length) { "more after the end" }; v }

    @Suppress("UNCHECKED_CAST")
    fun map(s: String): Map<String, Any?> = read(s) as? Map<String, Any?> ?: throw IllegalArgumentException("not an object")

    private class Reader(val s: String) {
        var at = 0
        fun space() { while (at < s.length && s[at] in " \t\r\n") at++ }
        fun next(): Char { require(at < s.length) { "cut off" }; return s[at++] }
        fun want(c: Char) = require(next() == c) { "expected $c at $at" }
        fun word(w: String, v: Any?): Any? { require(s.startsWith(w, at)) { "what is this at $at" }; at += w.length; return v }

        fun value(deep: Int): Any? {
            require(deep < 40) { "too deep" }
            space(); require(at < s.length) { "cut off" }
            return when (s[at]) {
                '{' -> { at++; val m = LinkedHashMap<String, Any?>(); space()
                    if (s.getOrNull(at) == '}') at++ else while (true) {
                        space(); val k = string(); space(); want(':'); m[k] = value(deep + 1); space()
                        val c = next(); if (c == '}') break; require(c == ',') { "expected , at $at" }
                    }
                    m }
                '[' -> { at++; val l = ArrayList<Any?>(); space()
                    if (s.getOrNull(at) == ']') at++ else while (true) {
                        l.add(value(deep + 1)); space()
                        val c = next(); if (c == ']') break; require(c == ',') { "expected , at $at" }
                    }
                    l }
                '"' -> string()
                't' -> word("true", true); 'f' -> word("false", false); 'n' -> word("null", null)
                else -> { val from = at; while (at < s.length && s[at] in "+-0123456789.eE") at++
                    s.substring(from, at).toDoubleOrNull() ?: throw IllegalArgumentException("what is this at $from") }
            }
        }

        fun string(): String {
            want('"'); val b = StringBuilder()
            while (true) {
                val c = next()
                if (c == '"') return b.toString()
                if (c != '\\') { b.append(c); continue }
                when (val e = next()) {
                    'n' -> b.append('\n'); 't' -> b.append('\t'); 'r' -> b.append('\r'); 'b' -> b.append('\b'); 'f' -> b.append('\u000c')
                    'u' -> { require(at + 4 <= s.length) { "cut off" }; b.append((s.substring(at, at + 4).toIntOrNull(16) ?: throw IllegalArgumentException("bad \\u")).toChar()); at += 4 }
                    '"', '\\', '/' -> b.append(e)
                    else -> throw IllegalArgumentException("bad \\$e")
                }
            }
        }
    }
}
