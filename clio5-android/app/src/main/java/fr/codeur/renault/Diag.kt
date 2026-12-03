package fr.codeur.renault

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class Dtc(val text: String, val raw: String, val present: Boolean, val status: String)

/** Operations de diagnostic : defauts, lecture/ecriture de configuration, sauvegardes. */
class Diag(val link: Link, val backupDir: File, val log: (String) -> Unit) {

    private fun stamp() = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.ROOT).format(Date())

    fun select(ecu: Ecu) {
        if (ecu.protocol != "CAN" || ecu.tx.isEmpty() || ecu.rx.isEmpty())
            throw ElmError("Calculateur ${ecu.name} non CAN : non gere")
        link.setEcu(ecu.tx, ecu.rx, ecu.baudrate)
    }

    /** Session etendue : Renault apres-vente (10C0), sinon UDS standard (1003). */
    fun openSession(ecu: Ecu): String {
        select(ecu)
        for (s in listOf("10C0", "1003")) {
            try { link.request(s); log("Session $s ouverte"); return s } catch (e: ElmError) { log("Session $s refusee : ${e.message}") }
        }
        throw ElmError("Impossible d'ouvrir une session de diagnostic etendue")
    }

    fun readDtcs(ecu: Ecu): List<Dtc> {
        select(ecu)
        var resp: String? = null
        var last: ElmError? = null
        for (cmd in listOf("1902FF", "190209", "19020F")) {
            try { resp = link.request(cmd); break } catch (e: ElmError) { last = e }
        }
        val r = resp ?: throw last!!
        val body = r.drop(6)
        val out = ArrayList<Dtc>()
        var i = 0
        while (i + 8 <= body.length) {
            val code = body.substring(i, i + 6); val st = body.substring(i + 6, i + 8).toInt(16)
            out.add(Dtc(dtcText(code), code, st and 1 == 1, "%02X".format(st))); i += 8
        }
        return out
    }

    /** Defauts d'un calculateur par son adresse : liste (code 3 octets hexa, octet d'etat hexa). */
    fun readDtcsAddr(tx: String, rx: String): List<Pair<String, String>> {
        link.setEcu(tx, rx)
        var resp: String? = null
        var last: ElmError? = null
        for (cmd in listOf("1902FF", "190209", "19020F")) {
            try { resp = link.request(cmd); break } catch (e: ElmError) { last = e }
        }
        val body = (resp ?: throw last!!).drop(6)
        val out = ArrayList<Pair<String, String>>()
        var i = 0
        while (i + 8 <= body.length) { out.add(body.substring(i, i + 6) to body.substring(i + 6, i + 8)); i += 8 }
        return out
    }

    private fun sessionAddr(tx: String, rx: String) {
        link.setEcu(tx, rx)
        for (s in listOf("10C0", "1003")) { try { link.request(s); return } catch (e: ElmError) {} }
    }

    /** Efface tous les defauts d'un calculateur. */
    fun clearDtcsAddr(tx: String, rx: String, name: String = "$tx/$rx") {
        sessionAddr(tx, rx)
        try { link.request("14FFFFFF") } catch (e: ElmError) { link.setEcu(tx, rx); link.request("14FFFFFF") }
        log("Defauts effaces sur $name")
    }

    /** Efface UN defaut (beaucoup de calculateurs Renault refusent : ils n'acceptent que 'tout'). */
    fun clearDtcAddr(tx: String, rx: String, code6: String, name: String = tx) {
        sessionAddr(tx, rx)
        try { link.request("14$code6") }
        catch (e: ElmError) { throw ElmError("$name refuse l'effacement d'un seul defaut (${e.message}). Utilise 'Effacer ce calculateur'.") }
        log("Defaut $code6 efface sur $name")
    }

    fun clearDtcs(ecu: Ecu) {
        openSession(ecu)
        try { link.request("14FFFFFF") } catch (e: ElmError) { select(ecu); link.request("14FFFFFF") }
        log("Defauts effaces sur ${ecu.name}")
    }

    /** Redemarre un calculateur (UDS 11 01 = reset complet, sinon 11 03) sans couper le contact. */
    fun resetAddr(tx: String, rx: String, name: String = "$tx/$rx"): Boolean {
        link.setEcu(tx, rx)
        for (s in listOf("10C0", "1003")) { try { link.request(s); break } catch (e: ElmError) {} }
        for (cmd in listOf("1101", "1103")) {
            try { link.request(cmd); log("Reset envoye a $name ($cmd) : il redemarre (environ 10 s)"); return true }
            catch (e: ElmError) {
                if (e.message?.contains("Pas de reponse") == true) { log("Reset envoye a $name ($cmd) : pas de reponse, il redemarre surement"); return true }
                log("Reset $cmd refuse par $name : ${e.message}")
            }
        }
        throw ElmError("$name refuse le reset (coupe le contact 3 min si besoin)")
    }

    fun reset(ecu: Ecu): Boolean { select(ecu); return resetAddr(ecu.tx, ecu.rx, ecu.name) }

    fun readBlock(ecu: Ecu, rd: Request): String { select(ecu); return link.request(rd.sentbytes) }

    fun readParams(ecu: Ecu, params: List<Param>): Map<String, String> {
        val cache = HashMap<String, String>(); val values = HashMap<String, String>()
        for (p in params) {
            try {
                val blk = cache.getOrPut(p.read.sentbytes) { readBlock(ecu, p.read) }
                values[p.name] = ecu.data[p.name]!!.display(blk, ecu.itemFor(p), ecu.endian) ?: "?"
            } catch (e: ElmError) {
                values[p.name] = "? (${e.message})"; cache.putIfAbsent(p.read.sentbytes, "")
            }
        }
        return values
    }

    private fun safe(s: String) = s.map { if (it.isLetterOrDigit()) it else '_' }.joinToString("")

    fun backup(ecu: Ecu, label: String = "complete"): File {
        backupDir.mkdirs()
        val blocks = JSONObject()
        for ((rd, w) in ecu.backupReads()) {
            try {
                blocks.put(rd.sentbytes, JSONObject().put("lecture", rd.name).put("ecriture", w.name).put("reponse", readBlock(ecu, rd)))
            } catch (e: ElmError) { log("  bloc ${rd.sentbytes} non lu : ${e.message}") }
        }
        val st = stamp()
        val f = File(backupDir, "${safe(ecu.name.ifEmpty { ecu.filename })}_${safe(label)}_$st.json")
        f.writeText(JSONObject().put("calculateur", ecu.name).put("fichier", ecu.filename).put("date", st).put("blocs", blocks).toString(1))
        log("Sauvegarde : ${f.name} (${blocks.length()} blocs)")
        return f
    }

    fun restore(ecu: Ecu, f: File): Int {
        val js = JSONObject(f.readText())
        if (js.optString("fichier") != ecu.filename) throw ElmError("Cette sauvegarde est pour ${js.optString("fichier")}, pas pour ${ecu.filename}")
        openSession(ecu)
        val blocs = js.getJSONObject("blocs"); var ok = 0
        for (k in blocs.keys()) {
            val b = blocs.getJSONObject(k)
            val w = ecu.requests[b.getString("ecriture")] ?: continue
            try { link.request(ecu.writeFrameFromRead(b.getString("reponse"), w).joinToString("")); ok++ }
            catch (e: Exception) { log("  bloc $k non restaure : ${e.message}") }
        }
        log("Restauration terminee : $ok/${blocs.length()} blocs")
        return ok
    }

    /** Ecrit un parametre en gardant les autres du meme bloc. Le bloc est note avant. Retourne (avant, apres). */
    fun writeParam(ecu: Ecu, pname: String, value: String): Pair<String, String> {
        val p = ecu.configParams().firstOrNull { it.name == pname }
            ?: throw ElmError("Parametre '$pname' introuvable ou non modifiable dans ${ecu.filename}")
        val d = ecu.data[pname]!!
        openSession(ecu)
        val before = readBlock(ecu, p.read)
        backupDir.mkdirs()
        File(backupDir, "journal_ecritures.txt").appendText("${stamp()} | ${ecu.filename} | ${p.write.name} | $pname | AVANT=$before\n")
        val frame = ecu.writeFrameFromRead(before, p.write)
        d.setValue(value, frame, p.write.sentItems[pname]!!, ecu.endian)
        val hex = frame.joinToString("")
        val old = d.display(before, ecu.itemFor(p), ecu.endian) ?: "?"
        log("Ecriture $pname : $old -> $value  [$hex]")
        link.request(hex)
        val after = readBlock(ecu, p.read)
        val nv = d.display(after, ecu.itemFor(p), ecu.endian) ?: "?"
        log("Relecture $pname = $nv")
        return old to nv
    }

    companion object {
        fun dtcText(code6: String): String {
            val b = code6.take(4).toInt(16)
            return "%s%04X-%s".format("PCBU"[(b shr 14) and 3], b and 0x3FFF, code6.substring(4, 6))
        }
    }
}

/** Profils vehicule (meme format que la version PC) : {"projet": "XJA", "boutons": [...]} */
class Profiles(private val dir: File) {
    init { dir.mkdirs() }
    fun list(): List<String> = (dir.listFiles() ?: arrayOf()).filter { it.name.endsWith(".json") }.map { it.name.removeSuffix(".json") }.sorted()
    fun file(name: String) = File(dir, "$name.json")
    fun load(name: String): JSONObject {
        val f = file(name)
        val js = if (f.exists()) JSONObject(f.readText()) else JSONObject()
        if (!js.has("projet")) js.put("projet", "")
        if (!js.has("boutons")) js.put("boutons", JSONArray())
        return js
    }
    fun save(name: String, js: JSONObject) = file(name).writeText(js.toString(2))
    fun projet(name: String) = load(name).optString("projet").trim().uppercase()

    fun addStep(profile: String, button: String, description: String, fichier: String, param: String, value: String): Int {
        val js = load(profile); val arr = js.getJSONArray("boutons")
        var found: JSONObject? = null
        for (i in 0 until arr.length()) if (arr.getJSONObject(i).optString("nom") == button) found = arr.getJSONObject(i)
        val b: JSONObject = found ?: JSONObject().put("nom", button).put("description", description).put("etapes", JSONArray()).also { arr.put(it) }
        val old = b.optJSONArray("etapes") ?: JSONArray(); val steps = JSONArray()
        for (i in 0 until old.length()) {
            val s = old.getJSONObject(i)
            if (s.optString("parametre").isNotEmpty() && !(s.optString("fichier") == fichier && s.optString("parametre") == param)) steps.put(s)
        }
        steps.put(JSONObject().put("fichier", fichier).put("parametre", param).put("valeur", value))
        b.put("etapes", steps); save(profile, js)
        return steps.length()
    }

    companion object {
        fun ready(b: JSONObject): Boolean {
            val st = b.optJSONArray("etapes") ?: return false
            if (st.length() == 0) return false
            for (i in 0 until st.length()) {
                val s = st.getJSONObject(i)
                if (s.optString("fichier").isEmpty() || s.optString("parametre").isEmpty() || s.optString("valeur").isEmpty()) return false
            }
            return true
        }
    }
}
