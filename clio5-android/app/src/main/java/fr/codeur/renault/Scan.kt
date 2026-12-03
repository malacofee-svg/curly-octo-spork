package fr.codeur.renault

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

class Ident(val diag: String, val supplier: String, val soft: String, val version: String)

class Info(val name: String, val tx: String, val rx: String, val ids: List<Ident>, val projects: List<String>, val size: Long) {
    fun toJson(): JSONObject = JSONObject().put("name", name).put("tx", tx).put("rx", rx).put("size", size)
        .put("projects", JSONArray(projects))
        .put("ids", JSONArray(ids.map { JSONObject().put("diag", it.diag).put("supplier", it.supplier).put("soft", it.soft).put("version", it.version) }))

    companion object {
        fun fromJson(o: JSONObject): Info {
            val ids = o.optJSONArray("ids") ?: JSONArray(); val pr = o.optJSONArray("projects") ?: JSONArray()
            return Info(o.optString("name"), o.optString("tx"), o.optString("rx"),
                (0 until ids.length()).map { ids.getJSONObject(it) }.map { Ident(it.optString("diag"), it.optString("supplier"), it.optString("soft"), it.optString("version")) },
                (0 until pr.length()).map { pr.getString(it) }, o.optLong("size"))
        }
    }
}

class ScanResult(val tx: String, val rx: String, val name: String, val ident: Ident, val match: String,
                 val file: String, val files: List<String>) {
    var dtcs = ""
}

/** Scan des calculateurs (methode d'identification reprise de DDT4All). */
object Scanner {
    private val RE_TARGET = Regex("<Target[^>]*\\bName=\"([^\"]*)\"")
    private val RE_SEND = Regex("<SendId>\\s*<CANId[^>]*Value=\"(\\d+)\"")
    private val RE_RECV = Regex("<ReceiveId>\\s*<CANId[^>]*Value=\"(\\d+)\"")
    private val RE_AUTOID = Regex("<AutoIdent\\b([^>]*)/?>")
    private val RE_ATTR = Regex("(\\w+)=\"([^\"]*)\"")
    private val RE_PROJECTS = Regex("<(?:\\w+:)?Projects\\b[^>]*>(.*?)</(?:\\w+:)?Projects>", RegexOption.DOT_MATCHES_ALL)
    private val RE_TAG = Regex("<(?:\\w+:)?([A-Za-z0-9_]+)")

    private fun identXml(head: String, size: Long): Info? {
        val s = RE_SEND.find(head) ?: return null; val r = RE_RECV.find(head) ?: return null
        val ids = RE_AUTOID.findAll(head).map { m ->
            val a = RE_ATTR.findAll(m.groupValues[1]).associate { it.groupValues[1] to it.groupValues[2] }
            Ident(a["DiagVersion"] ?: "", a["Supplier"] ?: "", a["Soft"] ?: "", a["Version"] ?: "")
        }.toList()
        val projects = RE_PROJECTS.find(head)?.let { pm -> RE_TAG.findAll(pm.groupValues[1]).map { it.groupValues[1].uppercase() }.toList() } ?: listOf()
        return Info(RE_TARGET.find(head)?.groupValues?.get(1) ?: "", s.groupValues[1].toLong().toString(16).uppercase(),
            r.groupValues[1].toLong().toString(16).uppercase(), ids, projects, size)
    }

    private fun identJson(js: JSONObject, size: Long): Info? {
        val obd = js.optJSONObject("obd") ?: return null
        if (obd.optString("protocol") != "CAN") return null
        val a = js.optJSONArray("autoidents") ?: JSONArray()
        val pr = js.optJSONArray("projects") ?: JSONArray()
        return Info(js.optString("ecuname"), obd.optString("send_id").uppercase(), obd.optString("recv_id").uppercase(),
            (0 until a.length()).map { a.getJSONObject(it) }.map { Ident(it.optString("diagversion"), it.optString("supplier"), it.optString("soft"), it.optString("version")) },
            (0 until pr.length()).map { pr.getString(it).uppercase() }, size)
    }

    fun identEntry(e: Entry): Info? = try {
        when (val o = e.load()) {
            is JSONObject -> identJson(o, e.size)
            is String -> identXml(o.take(300000), e.size)
            is ByteArray -> if (e.name.lowercase().endsWith(".json")) (org.json.JSONTokener(String(o)).nextValue() as? JSONObject)?.let { identJson(it, e.size) }
                            else identXml(String(o, 0, minOf(o.size, 300000), Charsets.ISO_8859_1), e.size)
            else -> null
        }
    } catch (t: Throwable) { null }

    /** Index {nom de fichier: infos} de la base, mis en cache. */
    fun buildIndex(base: Base, cache: File, log: (String) -> Unit, progress: (Int, Int) -> Unit = { _, _ -> }): Map<String, Info?> {
        val old = HashMap<String, Info>()
        if (cache.exists()) runCatching {
            val js = JSONObject(cache.readText()); for (k in js.keys()) old[k] = Info.fromJson(js.getJSONObject(k))
        }
        val out = LinkedHashMap<String, Info?>()
        val todo = base.entries.filter { e -> old[e.name]?.takeIf { it.size == e.size }?.also { out[e.name] = it } == null }
        if (todo.isNotEmpty()) log("Indexation de ${todo.size} fichiers (une seule fois)...")
        for ((i, e) in todo.withIndex()) {
            out[e.name] = identEntry(e)
            if (i % 200 == 0) progress(i, todo.size)
        }
        if (todo.isNotEmpty()) runCatching {
            val js = JSONObject()
            for ((k, v) in out) js.put(k, (v ?: Info("", "", "", listOf(), listOf(), base.find(k)?.size ?: 0)).toJson())
            cache.writeText(js.toString())
        }
        return out
    }

    fun filterProject(index: Map<String, Info?>, projet: String, log: (String) -> Unit): Map<String, Info?> {
        val p = projet.trim().uppercase()
        if (p.isEmpty()) return index
        val sel = index.filterValues { it != null && p in it.projects }
        if (sel.isEmpty()) { log("Aucun fichier de la base n'indique le projet $p : filtre ignore."); return index }
        return sel
    }

    private fun addresses(index: Map<String, Info?>): List<Triple<String, String, String>> {
        val names = LinkedHashMap<Pair<String, String>, MutableList<String>>()
        for (i in index.values) if (i != null && i.tx.trim('0').isNotEmpty() && i.rx.isNotEmpty()) names.getOrPut(i.tx to i.rx) { mutableListOf() }.add(i.name)
        val out = names.map { (k, v) -> Triple(k.first, k.second, v.groupingBy { it }.eachCount().maxByOrNull { it.value }?.key ?: "") }.toMutableList()
        // calculateurs connus mais souvent absents des fichiers de la base (releve Clio5 / Sandero3 CMF-B)
        for ((t, r, nm) in listOf(Triple("74E", "76E", "Aide au stationnement / parking sonar")))
            if (out.none { it.first == t && it.second == r }) out.add(Triple(t, r, nm))
        return out.sortedWith(compareBy({ it.first.length }, { it.first }))
    }

    private fun ascii(h: String): String = runCatching {
        val b = ByteArray(h.length / 2) { h.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
        String(b, Charsets.UTF_8).trimEnd('\u0000', 'ÿ', ' ', '�').trim()
    }.getOrDefault("")

    fun identify(link: Link, tx: String, rx: String): Ident? {
        link.setEcu(tx, rx)
        val uds = try { link.request("1003"); true } catch (e: ElmError) {
            if (e.message?.contains("Pas de reponse") == true) return null; false
        }
        var id: Ident? = null
        if (uds) id = try {
            val r = link.request("22F1A0")
            Ident(if (r.length >= 8) r.substring(6, 8).toInt(16).toString() else "",
                ascii(link.request("22F18A").drop(6).take(126)), ascii(link.request("22F194").drop(6)), ascii(link.request("22F195").drop(6).take(32)))
        } catch (e: Exception) { null }
        if (id == null) id = try {
            link.request("10C0")
            val h = link.request("2180")
            val b = ByteArray(h.length / 2) { h.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
            fun hx(a: Int, z: Int) = b.copyOfRange(a, z).joinToString("") { "%02X".format(it) }
            when {
                b.size >= 20 -> Ident((b[7].toInt() and 255).toString(), String(b, 8, 4), hx(16, 18), hx(18, 20))
                b.size >= 15 -> Ident((b[2].toInt() and 255).toString(), String(b, 3, 4), hx(7, 11), hx(11, 15))
                else -> null
            }
        } catch (e: Exception) { null }
        runCatching { link.request("1001") }
        return id ?: Ident("", "", "", "")
    }

    private fun hexInt(s: String) = s.toIntOrNull(16)

    fun matchFiles(index: Map<String, Info?>, tx: String, id: Ident): Pair<String, List<String>> {
        val exact = ArrayList<String>(); val approx = ArrayList<String>(); val addr = ArrayList<String>()
        for ((f, info) in index) {
            if (info == null || info.tx != tx) continue
            var level = "adresse"
            for (a in info.ids) {
                val dv = hexInt(a.diag)
                if (a.diag.isNotEmpty() && dv != null && dv == hexInt(id.diag) &&
                    id.supplier.trim().startsWith(a.supplier.trim()) && id.soft.trim().startsWith(a.soft.trim()) &&
                    id.version.trim().startsWith(a.version.trim())) { level = "exact"; break }
                if (a.supplier.trim().isNotEmpty() && a.supplier.trim() == id.supplier.trim() && a.soft.trim() == id.soft.trim()) level = "proche"
            }
            when (level) { "exact" -> exact.add(f); "proche" -> approx.add(f); else -> addr.add(f) }
        }
        return when { exact.isNotEmpty() -> "exact" to exact; approx.isNotEmpty() -> "proche" to approx; else -> "adresse" to addr }
    }

    fun scan(link: Link, index0: Map<String, Info?>, projet: String, log: (String) -> Unit, stop: () -> Boolean): List<ScanResult> {
        val index = if (projet.isNotEmpty()) filterProject(index0, projet, log).also {
            if (it.size != index0.size) log("Projet $projet : ${it.size} fichiers sur ${index0.size}")
        } else index0
        val found = ArrayList<ScanResult>()
        val addrs = addresses(index)
        log("Scan de ${addrs.size} adresses...")
        val t0 = System.currentTimeMillis()
        link.scanMode(true)
        try { for ((tx, rx, name) in addrs) {
            if (stop()) { log("Scan interrompu"); break }
            val id = try { identify(link, tx, rx) } catch (e: ElmError) { log("  $tx/$rx : ${e.message}"); continue } ?: continue
            val (lvl, files) = matchFiles(index, tx, id)
            val best = files.firstOrNull() ?: ""
            found.add(ScanResult(tx, rx, name, id, lvl, best, files.take(30)))
            log("  TROUVE $name ($tx/$rx) ${id.supplier} ${id.soft} ${id.version} -> ${best.ifEmpty { "aucun fichier" }} [$lvl]")
        } } finally { runCatching { link.scanMode(false) } }
        log("Scan termine : ${found.size} calculateur(s) en ${(System.currentTimeMillis() - t0) / 1000} s")
        return found
    }
}

/** Assistant de codage : catalogue codages.json (memes donnees que la version PC). */
class Codage(val nom: String, val calculateurs: List<String>, val parametres: String, val bouton: String, val conseil: String)

object Assistant {
    private var desig: List<Pair<String, String>> = listOf()
    private var desigAddr: Map<String, String> = mapOf()

    /** Nom en clair d'un calculateur (ex : 'Cluster C1A_CMFB...' -> 'Tableau de bord (cockpit)'). */
    fun designation(name: String, file: String, tx: String): String =
        desig.firstOrNull { (mots, _) -> Txt.matches(name, mots) || Txt.matches(file, mots) }?.second
            ?: desigAddr[tx.uppercase()] ?: "?"

    fun load(text: String): Pair<Map<String, String>, List<Codage>> {
        val js = JSONObject(text)
        js.optJSONArray("designations")?.let { a -> desig = (0 until a.length()).map { a.getJSONArray(it) }.map { it.getString(0) to it.getString(1) } }
        js.optJSONObject("designations_adresses")?.let { o -> desigAddr = o.keys().asSequence().associateWith { o.getString(it) } }
        val types = js.optJSONObject("types_calculateurs")?.let { t -> t.keys().asSequence().associateWith { t.getString(it) } } ?: mapOf()
        val arr = js.optJSONArray("codages") ?: JSONArray()
        val cods = (0 until arr.length()).map { arr.getJSONObject(it) }.map { o ->
            val c = o.optJSONArray("calculateurs") ?: JSONArray()
            Codage(o.getString("nom"), (0 until c.length()).map { c.getString(it) }, o.optString("parametres"),
                o.optString("bouton", o.getString("nom")), o.optString("conseil"))
        }
        return types to cods
    }

    fun targets(c: Codage, types: Map<String, String>, scan: List<ScanResult>): Pair<List<Pair<String, ScanResult>>, List<String>> {
        val found = ArrayList<Pair<String, ScanResult>>(); val missing = ArrayList<String>()
        for (t in c.calculateurs) {
            val kw = types[t] ?: t
            val hits = scan.filter { it.file.isNotEmpty() && (Txt.matches(it.name, kw) || Txt.matches(it.file, kw)) }
            if (hits.isEmpty()) missing.add(t)
            for (h in hits) if (found.none { it.second === h }) found.add(t to h)
        }
        return found to missing
    }
}
