package fr.codeur.renault

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothSocket
import java.io.InputStream
import java.io.OutputStream
import java.util.UUID
import kotlin.random.Random

class ElmError(msg: String) : Exception(msg)

val NRC = mapOf(
    "10" to "Refus general", "11" to "Service non supporte", "12" to "Sous-fonction non supportee",
    "13" to "Longueur de trame incorrecte", "21" to "Occupe, reessayer", "22" to "Conditions non correctes",
    "24" to "Sequence incorrecte", "31" to "Valeur hors limites", "33" to "Acces securise refuse (verrouille)",
    "35" to "Cle invalide", "36" to "Trop de tentatives", "37" to "Delai non ecoule",
    "72" to "Erreur de programmation", "78" to "Reponse en attente",
    "7E" to "Sous-fonction non supportee dans cette session", "7F" to "Service non supporte dans cette session"
)

interface Link {
    val version: String
    fun setEcu(tx: String, rx: String, baudrate: Int = 500000)
    fun request(payload: String, timeoutMs: Long = 4000): String
    fun close()
    /** Pendant le scan : attente courte pour les adresses ou personne ne repond. */
    fun scanMode(on: Boolean) {}
}

/**
 * OBDLink LX (puce STN, compatible ELM327) ou ELM327 en Bluetooth classique (SPP).
 * Le decoupage ISO-TP est fait ici (AT CAF0) pour pouvoir ecrire des blocs > 7 octets.
 */
@SuppressLint("MissingPermission")
class BtElm(device: BluetoothDevice, private val log: (String) -> Unit) : Link {
    private val sock: BluetoothSocket
    private val inp: InputStream
    private val out: OutputStream
    private var cur: Pair<String, String>? = null
    private var curProto = ""

    override fun scanMode(on: Boolean) { raw(if (on) "ATST32" else "ATSTFF") }
    override var version = ""
        private set
    var isStn = false
        private set

    init {
        val spp = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
        var s = device.createRfcommSocketToServiceRecord(spp)
        try {
            s.connect()
        } catch (e: Exception) {
            runCatching { s.close() }
            // certains boitiers demandent la connexion "non securisee"
            s = device.createInsecureRfcommSocketToServiceRecord(spp)
            try { s.connect() } catch (e2: Exception) {
                runCatching { s.close() }
                throw ElmError("Connexion Bluetooth impossible a ${device.name} : ${e2.message}. " +
                        "Verifie que le boitier est appaire et branche, contact mis.")
            }
        }
        sock = s; inp = s.inputStream; out = s.outputStream
        init()
    }

    override fun close() { runCatching { sock.close() } }

    @Synchronized
    private fun raw(cmd: String, timeoutMs: Long = 3000): String {
        while (inp.available() > 0) inp.read(ByteArray(inp.available()))
        out.write((cmd + "\r").toByteArray(Charsets.US_ASCII)); out.flush()
        val sb = StringBuilder()
        val t0 = System.currentTimeMillis()
        val buf = ByteArray(512)
        while (System.currentTimeMillis() - t0 < timeoutMs) {
            val n = inp.available()
            if (n > 0) {
                val r = inp.read(buf, 0, minOf(n, buf.size))
                sb.append(String(buf, 0, r, Charsets.US_ASCII))
                if (sb.contains('>')) break
            } else Thread.sleep(5)
        }
        return sb.toString().replace(">", "").replace('\r', '\n').split('\n')
            .map { it.trim() }.filter { it.isNotEmpty() && it != cmd }.joinToString("\n")
    }

    private fun init() {
        raw("ATZ", 5000); Thread.sleep(300)
        version = raw("ATI")
        val sti = raw("STI")
        if (sti.uppercase().contains("STN")) { isStn = true; version = "$sti ($version)" }
        // reglages communs envoyes une seule fois : setEcu n'envoie ensuite que l'adresse (scan plus rapide)
        for (c in listOf("ATE0", "ATL0", "ATH0", "ATS0", "ATSP6", "ATAL", "ATCAF0", "ATFCSH 7E0", "ATFCSD 300000", "ATFCSM1", "ATSTFF", "ATAT1")) raw(c)
        curProto = "ATSP6"
        val v = version.uppercase()
        if (!v.contains("ELM") && !v.contains("STN") && !v.contains("OBDLINK"))
            throw ElmError("Pas de reponse ELM327 / OBDLink (recu : $version)")
        log("Interface : $version")
    }

    override fun setEcu(tx: String, rx: String, baudrate: Int) {
        if (cur == tx to rx) return
        val proto: String
        val hdr = if (tx.length > 3) {
            proto = if (baudrate != 250000) "ATSP7" else "ATSP9"; listOf("ATCP " + tx.take(2), "ATSH " + tx.drop(2))
        } else {
            proto = if (baudrate != 250000) "ATSP6" else "ATSP8"; listOf("ATSH $tx")
        }
        for (c in (if (proto != curProto) listOf(proto) else listOf()) + hdr + listOf("ATCRA $rx", "ATFCSH $tx")) raw(c)
        curProto = proto
        cur = tx to rx
    }

    override fun request(payload: String, timeoutMs: Long): String {
        val cmd = payload.replace(" ", "").uppercase()
        val n = cmd.length / 2
        val frames = ArrayList<String>()
        if (n < 8) frames.add("%02X".format(n) + cmd)
        else {
            frames.add("1" + "%03X".format(n) + cmd.take(12))
            var rest = cmd.drop(12); var sn = 1
            while (rest.isNotEmpty()) { frames.add("2" + "%X".format(sn % 16) + rest.take(14)); rest = rest.drop(14); sn++ }
        }
        val lines = ArrayList<String>()
        for ((i, f) in frames.withIndex()) {
            val r = raw(f, timeoutMs)
            val ls = r.split('\n').map { it.replace(" ", "") }
            if (frames.size > 1 && i == 0 && ls.none { it.startsWith("30") })
                throw ElmError("Le calculateur n'a pas accepte la trame longue ($r)")
            for (l in ls) {
                if (l.isEmpty() || l == f) continue
                if (l.startsWith("3") && i < frames.size - 1) continue
                lines.add(l)
            }
        }
        return decode(lines)
    }

    companion object {
        fun decode(lines: List<String>): String {
            var data = lines.filter { l -> l.isNotEmpty() && l.all { it in "0123456789ABCDEF" } }
            if (data.isEmpty()) throw ElmError("Pas de reponse du calculateur (${lines.joinToString(" ").ifEmpty { "rien" }})")
            data = data.filterNot { it.length >= 8 && it.substring(2, 4) == "7F" && it.substring(6, 8) == "78" }.ifEmpty { data }
            val first = data[0]
            val resp: String = when (first[0]) {
                '0' -> { val n = first[1].digitToInt(16); first.drop(2).take(n * 2) }
                '1' -> {
                    val n = first.substring(1, 4).toInt(16)
                    val sb = StringBuilder(first.drop(4))
                    for (d in data.drop(1)) if (d[0] == '2') sb.append(d.drop(2))
                    val r = sb.toString().take(n * 2)
                    if (r.length < n * 2) throw ElmError("Reponse incomplete (${r.length / 2}/$n octets)")
                    r
                }
                else -> throw ElmError("Trame inattendue : $first")
            }
            if (resp.startsWith("7F")) {
                val code = resp.substring(4, 6)
                throw ElmError("Refus du calculateur : ${NRC[code] ?: "inconnu"} (code $code)")
            }
            return resp
        }
    }
}

/** Simulation pour tester l'appli sans voiture. */
class FakeElm(private val log: (String) -> Unit) : Link {
    override val version = "SIMULATION"
    private val mem = HashMap<String, String>()
    private val dtcsBy = hashMapOf(
        "743" to mutableListOf("9A0113", "D10087"), "752" to mutableListOf("5C1612"), "745" to mutableListOf("912455"))
    private var cur = ""
    private val dtcs get() = dtcsBy.getOrPut(cur) { mutableListOf() }
    private val ident = mapOf(
        "22F1A0" to "04", "22F18A" to hex("SIMULATION"), "22F194" to hex("SOFT0001"), "22F195" to hex("V001"))

    init { log("Mode SIMULATION : aucune trame n'est envoyee a la voiture.") }

    private fun hex(s: String) = s.toByteArray().joinToString("") { "%02X".format(it) }
    override fun close() {}
    override fun setEcu(tx: String, rx: String, baudrate: Int) { cur = tx.uppercase(); log("[SIM] calculateur $tx/$rx") }

    override fun request(payload: String, timeoutMs: Long): String {
        val c = payload.replace(" ", "").uppercase()
        Thread.sleep(30)
        ident[c]?.let { return "62" + c.substring(2, 6) + it }
        return when {
            c.startsWith("10") -> "50" + c.substring(2, 4) + "003201F4"
            c.startsWith("3E") -> "7E00"
            c.startsWith("11") -> "51" + c.substring(2, 4)
            c.startsWith("22") -> {
                val did = c.substring(2, 6)
                val v = mem.getOrPut(did) { val r = Random(did.hashCode()); (0 until 8).joinToString("") { "%02X".format(r.nextInt(256)) } }
                "62$did$v"
            }
            c.startsWith("2E") -> { mem[c.substring(2, 6)] = c.substring(6); "6E" + c.substring(2, 6) }
            c.startsWith("21") -> { val l = c.substring(2, 4); "61$l" + mem.getOrPut("K$l") { "0011223344556677" } }
            c.startsWith("3B") -> { mem["K" + c.substring(2, 4)] = c.substring(4); "7B" + c.substring(2, 4) }
            c.startsWith("19") -> "5902FF" + dtcs.mapIndexed { i, d -> d + if (i == 0) "09" else "08" }.joinToString("")
            c == "14FFFFFF" -> { dtcs.clear(); "54" }
            c.startsWith("14") -> {
                if (cur == "745") throw ElmError("Refus du calculateur : Requete hors plage (code 31)")
                dtcs.remove(c.substring(2)); "54"
            }
            else -> throw ElmError("Refus du calculateur : Service non supporte (code 11)")
        }
    }
}
