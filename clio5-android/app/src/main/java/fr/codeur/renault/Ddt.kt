package fr.codeur.renault

import org.json.JSONArray
import org.json.JSONObject
import org.w3c.dom.Element
import org.w3c.dom.Node
import java.io.ByteArrayInputStream
import java.math.BigInteger
import java.text.Normalizer
import javax.xml.parsers.DocumentBuilderFactory
import kotlin.math.ceil
import kotlin.math.roundToLong

/**
 * Lecture des fichiers calculateurs DDT2000 (.xml) et DDT4All (.json).
 * Decodage / encodage des bits repris du projet libre DDT4All (GPL-3).
 */
object Txt {
    fun norm(s: String): String =
        Normalizer.normalize(s, Normalizer.Form.NFD).replace(Regex("\\p{M}+"), "").lowercase()

    /** Filtre "mot1|mot2" : l'un OU l'autre, sans tenir compte des accents. */
    fun matches(text: String, filt: String): Boolean {
        val t = norm(text)
        val words = norm(filt).split('|').map { it.trim() }.filter { it.isNotEmpty() }
        return words.isEmpty() || words.any { t.contains(it) }
    }
}

private fun ceilDiv(a: Int, b: Int) = ceil(a.toDouble() / b).toInt()
private fun isHex(s: String) = s.isNotEmpty() && s.all { it in "0123456789abcdefABCDEF" }

private fun localName(n: Node): String = (n.localName ?: n.nodeName).substringAfter(':')

private fun Element.childrenNamed(name: String): List<Element> {
    val out = ArrayList<Element>()
    val nl = childNodes
    for (i in 0 until nl.length) {
        val n = nl.item(i)
        if (n is Element && localName(n) == name) out.add(n)
    }
    return out
}

private fun Element.allNamed(name: String): List<Element> {
    val out = ArrayList<Element>()
    val nl = getElementsByTagName("*")
    for (i in 0 until nl.length) {
        val n = nl.item(i)
        if (n is Element && localName(n) == name) out.add(n)
    }
    return out
}

private fun Element.first(name: String): Element? = allNamed(name).firstOrNull()

private fun BigInteger.toFixed(n: Int): ByteArray {
    val raw = toByteArray()
    val out = ByteArray(n)
    val src = if (raw.size > n) raw.copyOfRange(raw.size - n, raw.size) else raw
    System.arraycopy(src, 0, out, n - src.size, src.size)
    return out
}

class Item(val name: String, val firstbyte: Int = 0, val bitoffset: Int = 0, val endian: String = "")

class DData(val name: String) {
    var bitscount = 8
    var bytescount = 1
    var scaled = false
    var signed = false
    var ascii = false
    var step = 1.0
    var offset = 0.0
    var divideby = 1.0
    var format = ""
    var unit = ""
    val lists = sortedMapOf<Long, String>()
    val items = HashMap<String, Long>()

    private fun little(item: Item, ecuEndian: String) =
        (ecuEndian == "Little" || item.endian == "Little") && item.endian != "Big"

    fun getInt(stream: String, item: Item, ecuEndian: String): BigInteger? {
        val resp = stream.replace(" ", "").uppercase()
        if (!isHex(resp)) return null
        val sb = item.firstbyte - 1
        val nreq = ceilDiv(bitscount + item.bitoffset, 8)
        val nbytes = ceilDiv(bitscount, 8)
        if (sb < 0 || (sb + nreq) * 2 > resp.length) return null
        val hexval = resp.substring(sb * 2, (sb + nreq) * 2)
        val mask = BigInteger.ONE.shiftLeft(bitscount).subtract(BigInteger.ONE)
        return if (little(item, ecuEndian)) {
            val v = BigInteger(hexval, 16).shiftRight(item.bitoffset).and(mask)
            BigInteger(1, v.toFixed(nbytes).reversedArray())
        } else {
            val bin = BigInteger(hexval, 16).toString(2).padStart(nreq * 8, '0')
            BigInteger(bin.substring(item.bitoffset, item.bitoffset + bitscount), 2)
        }
    }

    fun display(stream: String, item: Item, ecuEndian: String): String? {
        var v = getInt(stream, item, ecuEndian) ?: return null
        val nbytes = ceilDiv(bitscount, 8)
        if (ascii) return String(v.toFixed(nbytes), Charsets.ISO_8859_1)
        if (signed && v.testBit(nbytes * 8 - 1)) v = v.subtract(BigInteger.ONE.shiftLeft(nbytes * 8))
        if (!scaled) {
            lists[v.toLong()]?.let { if (v.bitLength() < 63) return it }
            val m = v.and(BigInteger.ONE.shiftLeft(nbytes * 8).subtract(BigInteger.ONE))
            return m.toString(16).uppercase().padStart(nbytes * 2, '0')
        }
        if (divideby == 0.0) return null
        val res = (v.toDouble() * step + offset) / divideby
        if (format.contains('.')) return String.format(java.util.Locale.ROOT, "%." + format.substringAfter('.').length + "f", res)
        return if (res == Math.floor(res) && !res.isInfinite()) res.toLong().toString() else res.toString()
    }

    fun toRaw(value: String): BigInteger {
        items[value]?.let { return BigInteger.valueOf(it) }
        if (ascii) {
            val s = value.padEnd(bytescount).substring(0, bytescount)
            return BigInteger(1, s.toByteArray(Charsets.ISO_8859_1))
        }
        if (scaled) {
            val v = value.replace(',', '.').trim().toDouble()
            return BigInteger.valueOf(((v * divideby - offset) / step).roundToLong())
        }
        var s = value.trim().replace(" ", "")
        if (s.lowercase().startsWith("0x")) s = s.substring(2)
        require(isHex(s)) { "Valeur invalide pour $name : $value" }
        return BigInteger(s, 16)
    }

    fun setValue(value: String, bytes: MutableList<String>, item: Item, ecuEndian: String) {
        var raw = toRaw(value)
        val mask = BigInteger.ONE.shiftLeft(bitscount).subtract(BigInteger.ONE)
        if (raw.signum() < 0) raw = raw.and(mask)
        require(raw.bitLength() <= bitscount) { "Valeur trop grande pour $name ($bitscount bits)" }
        val sb = item.firstbyte - 1
        val startBit = item.bitoffset
        val nreq = ceilDiv(bitscount + startBit, 8)
        require(sb >= 0 && sb + nreq <= bytes.size) { "Trame trop courte pour $name" }
        val valbin = raw.toString(2).padStart(bitscount, '0')
        val req = StringBuilder()
        for (b in bytes.subList(sb, sb + nreq)) req.append(Integer.toBinaryString(b.toInt(16)).padStart(8, '0'))
        if (little(item, ecuEndian)) {
            var remaining = bitscount
            val lastbit = 8 - startBit
            val firstbit = maxOf(lastbit - bitscount, 0)
            var count = 0
            for (i in firstbit until lastbit) { req.setCharAt(i, valbin[count]); count++ }
            remaining -= count
            var cur = 1
            while (remaining >= 8) {
                for (i in 0 until 8) { req.setCharAt(cur * 8 + i, valbin[count]); count++ }
                remaining -= 8; cur++
            }
            if (remaining > 0) for (i in 8 - remaining until 8) { req.setCharAt(cur * 8 + i, valbin[count]); count++ }
        } else {
            for (i in 0 until bitscount) req.setCharAt(i + startBit, valbin[i])
        }
        val hexs = BigInteger(req.toString(), 2).toString(16).uppercase().padStart(nreq * 2, '0')
        for (i in 0 until nreq) bytes[sb + i] = hexs.substring(i * 2, i * 2 + 2)
    }

    companion object {
        fun fromXml(el: Element): DData {
            val d = DData(el.getAttribute("Name"))
            for (it in el.allNamed("Item")) {
                val v = it.getAttribute("Value").toLongOrNull() ?: continue
                val t = it.getAttribute("Text").ifEmpty { v.toString() }
                d.lists[v] = t; d.items[t] = v
            }
            el.first("Bytes")?.let { by ->
                val cnt = by.getAttribute("count").ifEmpty { "1" }.replace(',', '.')
                if (cnt.contains('.')) {
                    d.bytescount = ceil(cnt.toDouble()).toInt(); d.bitscount = (cnt.toDouble() * 8).toInt()
                } else {
                    d.bytescount = cnt.toInt(); d.bitscount = d.bytescount * 8
                }
                d.ascii = by.getAttribute("ascii") == "1"
            }
            el.first("Bits")?.let { bi ->
                bi.getAttribute("count").toIntOrNull()?.let { d.bitscount = it; d.bytescount = ceilDiv(it, 8) }
                d.signed = bi.getAttribute("signed").isNotEmpty()
                bi.first("Scaled")?.let { sc ->
                    d.scaled = true
                    d.step = sc.getAttribute("Step").toDoubleOrNull() ?: 1.0
                    d.offset = sc.getAttribute("Offset").toDoubleOrNull() ?: 0.0
                    d.divideby = sc.getAttribute("DivideBy").toDoubleOrNull() ?: 1.0
                    d.format = sc.getAttribute("Format"); d.unit = sc.getAttribute("Unit")
                }
            }
            return d
        }

        fun fromJson(name: String, js: JSONObject): DData {
            val d = DData(name)
            d.bitscount = js.optInt("bitscount", 8)
            d.bytescount = if (js.has("bytescount")) js.getInt("bytescount") else ceilDiv(d.bitscount, 8)
            d.scaled = js.optBoolean("scaled"); d.signed = js.optBoolean("signed")
            d.ascii = js.optBoolean("bytesascii")
            d.step = js.optDouble("step", 1.0); d.offset = js.optDouble("offset", 0.0)
            d.divideby = js.optDouble("divideby", 1.0)
            d.format = js.optString("format", ""); d.unit = js.optString("unit", "")
            js.optJSONObject("lists")?.let { l ->
                for (k in l.keys()) { val v = k.toLong(); val t = l.getString(k); d.lists[v] = t; d.items[t] = v }
            }
            return d
        }
    }
}

class Request(val name: String) {
    var sentbytes = ""
    val sentItems = LinkedHashMap<String, Item>()
    val recvItems = LinkedHashMap<String, Item>()
}

class Param(val name: String, val write: Request, val read: Request)

class Ecu private constructor(val filename: String) {
    var name = ""
    var protocol = ""
    var tx = ""
    var rx = ""
    var baudrate = 500000
    var endian = "Big"
    var projects = listOf<String>()
    val data = HashMap<String, DData>()
    val requests = LinkedHashMap<String, Request>()
    /** numero de defaut (4 hexa) -> nom du composant (liste 'Devices' du fichier) */
    val dtcNames = HashMap<String, String>()

    private fun addDtc(num: String?, nm: String?) {
        if (num == null || nm.isNullOrBlank()) return
        var v = num.trim()
        val isHex = { x: String -> x.isNotEmpty() && x.all { it in "0123456789abcdefABCDEF" } }
        val keys = when {
            v.lowercase().startsWith("0x") -> { v = v.drop(2); if (isHex(v)) listOf("%04X".format(v.toLong(16))) else listOf() }
            v.isNotEmpty() && v.all { it.isDigit() } -> listOf("%04X".format(v.toLong())) + (if (v.length <= 4) listOf("%04X".format(v.toLong(16))) else listOf())
            isHex(v) -> listOf("%04X".format(v.toLong(16)))
            else -> listOf()
        }
        for (k in keys) dtcNames.putIfAbsent(k.takeLast(4), nm.trim())
    }

    private fun loadXml(bytes: ByteArray) {
        val f = DocumentBuilderFactory.newInstance()
        f.isNamespaceAware = true
        val root = f.newDocumentBuilder().parse(ByteArrayInputStream(bytes)).documentElement
        root.first("Target")?.let { t ->
            name = t.getAttribute("Name")
            t.first("Projects")?.let { p ->
                val nl = p.childNodes
                projects = (0 until nl.length).map { nl.item(it) }.filterIsInstance<Element>().map { localName(it).uppercase() }
            }
            val can = t.first("CAN")
            if (can != null) {
                protocol = "CAN"
                baudrate = can.getAttribute("BaudRate").toIntOrNull() ?: 500000
                can.first("SendId")?.first("CANId")?.let { tx = it.getAttribute("Value").toLong().toString(16).uppercase() }
                can.first("ReceiveId")?.first("CANId")?.let { rx = it.getAttribute("Value").toLong().toString(16).uppercase() }
            } else if (t.first("K") != null) protocol = "K-LINE"
            Unit
        }
        for (reqs in root.allNamed("Requests")) {
            reqs.getAttribute("Endian").takeIf { it.isNotEmpty() }?.let { endian = it }
            for (rq in reqs.childrenNamed("Request")) {
                val r = Request(rq.getAttribute("Name"))
                rq.first("Sent")?.let { s ->
                    r.sentbytes = (s.first("SentBytes")?.textContent ?: "").trim().replace(" ", "").uppercase()
                    for (di in s.allNamed("DataItem")) itemOf(di).let { r.sentItems[it.name] = it }
                }
                rq.first("Received")?.let { rc -> for (di in rc.allNamed("DataItem")) itemOf(di).let { r.recvItems[it.name] = it } }
                requests[r.name] = r
            }
        }
        for (d in root.allNamed("Data")) if (d.getAttribute("Name").isNotEmpty()) DData.fromXml(d).let { data[it.name] = it }
        for (dev in root.allNamed("Device")) addDtc(dev.getAttribute("DTC").ifEmpty { null }, dev.getAttribute("Name"))
    }

    private fun itemOf(e: Element) = Item(e.getAttribute("Name"), e.getAttribute("FirstByte").toIntOrNull() ?: 0,
        e.getAttribute("BitOffset").toIntOrNull() ?: 0, e.getAttribute("Endian"))

    private fun loadJson(js: JSONObject) {
        val obd = js.optJSONObject("obd") ?: JSONObject()
        protocol = obd.optString("protocol"); tx = obd.optString("send_id").uppercase(); rx = obd.optString("recv_id").uppercase()
        baudrate = obd.optInt("baudrate", 500000).let { if (it == 0) 500000 else it }
        endian = js.optString("endian", "Big").ifEmpty { "Big" }
        name = js.optString("ecuname")
        projects = js.optJSONArray("projects")?.let { a -> (0 until a.length()).map { a.getString(it).uppercase() } } ?: listOf()
        val reqs = js.optJSONArray("requests") ?: JSONArray()
        for (i in 0 until reqs.length()) {
            val o = reqs.getJSONObject(i)
            val r = Request(o.getString("name"))
            r.sentbytes = o.optString("sentbytes").uppercase()
            o.optJSONObject("sendbyte_dataitems")?.let { m -> for (k in m.keys()) r.sentItems[k] = itemJ(k, m.getJSONObject(k)) }
            o.optJSONObject("receivebyte_dataitems")?.let { m -> for (k in m.keys()) r.recvItems[k] = itemJ(k, m.getJSONObject(k)) }
            requests[r.name] = r
        }
        js.optJSONObject("data")?.let { m -> for (k in m.keys()) data[k] = DData.fromJson(k, m.getJSONObject(k)) }
        js.optJSONArray("devices")?.let { a ->
            for (i in 0 until a.length()) a.optJSONObject(i)?.let { o -> addDtc(if (o.has("dtc")) o.get("dtc").toString() else null, o.optString("name")) }
        }
    }

    private fun itemJ(k: String, o: JSONObject) = Item(k, o.optInt("firstbyte"), o.optInt("bitoffset"), o.optString("endian"))

    /** Parametres modifiables : ecriture 2E/3B avec une lecture 22/21 correspondante. */
    fun configParams(): List<Param> {
        val reads = HashMap<String, Request>()
        for (r in requests.values) if (r.sentbytes.startsWith("22") || r.sentbytes.startsWith("21")) reads.putIfAbsent(r.sentbytes, r)
        val out = ArrayList<Param>()
        for (w in requests.values) {
            val svc = w.sentbytes.take(2)
            val (rd, _, idlen) = WRITE_SERVICES[svc] ?: continue
            val ident = w.sentbytes.drop(2).take(idlen * 2)
            val r = reads[rd + ident] ?: continue
            for (p in w.sentItems.keys) if (data.containsKey(p)) out.add(Param(p, w, r))
        }
        return out.distinctBy { it.name }.sortedBy { it.name.lowercase() }  // 1 ligne par parametre
    }

    fun itemFor(p: Param): Item = p.read.recvItems[p.name] ?: p.write.sentItems[p.name]!!

    /** Trame d'ecriture construite depuis la lecture actuelle : les autres parametres du bloc sont gardes. */
    fun writeFrameFromRead(readResp: String, w: Request): MutableList<String> {
        val svc = w.sentbytes.take(2)
        val (_, rdOk, idlen) = WRITE_SERVICES.getValue(svc)
        val resp = readResp.replace(" ", "").uppercase()
        val ident = w.sentbytes.drop(2).take(idlen * 2)
        require(resp.startsWith(rdOk + ident)) { "Reponse de lecture inattendue : ${resp.take(16)}" }
        val frame = svc + resp.substring(2)
        val bl = (0 until frame.length / 2).map { frame.substring(it * 2, it * 2 + 2) }.toMutableList()
        var need = w.sentbytes.length / 2
        for (it in w.sentItems.values) {
            val d = data[it.name] ?: continue
            need = maxOf(need, it.firstbyte - 1 + ceilDiv(d.bitscount + it.bitoffset, 8))
        }
        require(bl.size >= need) { "La lecture (${bl.size} octets) est plus courte que le bloc a ecrire ($need octets)" }
        return bl
    }

    fun backupReads(): List<Pair<Request, Request>> {
        val seen = LinkedHashMap<String, Pair<Request, Request>>()
        for (p in configParams()) seen[p.read.sentbytes] = p.read to p.write
        return seen.values.toList()
    }

    companion object {
        val WRITE_SERVICES = mapOf("2E" to Triple("22", "62", 2), "3B" to Triple("21", "61", 1))

        fun fromXml(filename: String, bytes: ByteArray) = Ecu(filename).also { it.loadXml(bytes); it.check() }
        fun fromJson(filename: String, js: JSONObject) = Ecu(filename).also { it.loadJson(js); it.check() }
    }

    private fun check() {
        require(requests.isNotEmpty()) {
            "$filename n'est pas un fichier calculateur DDT (aucune requete). Choisis l'archive .zip, le pack .json ou le dossier 'ecus' de la base."
        }
    }
}
