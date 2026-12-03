package fr.codeur.renault

import org.junit.Assert.*
import org.junit.Test
import java.io.File

class MoteurTest {
    private val db = File("src/test/fixtures/db")
    private val dba = File("src/test/fixtures/dba")
    private fun xml(f: File) = Ecu.fromXml(f.name, f.readBytes())

    @Test fun lectureEcritureBits() {
        val e = xml(File(db, "TEST_FAUX_TDB.xml"))
        assertEquals("743", e.tx); assertEquals("763", e.rx)
        assertEquals(listOf("Option X", "Seuil", "Type ecran"), e.configParams().map { it.name })
        val link = FakeElm { println(it) }
        val d = Diag(link, File("build/tmp/test_bk")) { println(it) }
        link.request("2E21014A01020000000000")
        val v = d.readParams(e, e.configParams())
        assertEquals("7 pouces", v["Type ecran"]); assertEquals("Non", v["Option X"]); assertEquals("129", v["Seuil"])
        assertEquals("7 pouces" to "10 pouces", d.writeParam(e, "Type ecran", "10 pouces"))
        assertEquals("129" to "12.5", d.writeParam(e, "Seuil", "12.5"))
        assertEquals("62" + "2101" + "5A0019" + "0000000000", link.request("222101"))
        val bk = d.backup(e, "test")
        d.writeParam(e, "Option X", "Oui")
        assertEquals("Oui", d.readParams(e, e.configParams())["Option X"])
        d.restore(e, bk)
        assertEquals("Non", d.readParams(e, e.configParams())["Option X"])
        assertEquals(2, d.readDtcs(e).size); d.clearDtcs(e); assertEquals(0, d.readDtcs(e).size)
        assertEquals("B1A01-13", Diag.dtcText("9A0113"))
        assertEquals("Capteur pluie", e.dtcNames["9A01"])
    }

    @Test fun accentsEtProjets() {
        val e = xml(File(dba, "BCM_XJI_V1.xml"))
        assertEquals(listOf("XJI"), e.projects)
        assertTrue(e.configParams().any { it.name == "Fermeture confort lève-vitres télécommande" })
        assertTrue(Txt.matches("Fermeture confort lève-vitres télécommande", "leve-vitre"))
        assertFalse(Txt.matches("Langue", "alarme|sirene"))
    }

    @Test fun trameLongueEtDecodage() {
        assertEquals("6E2101", BtElm.decode(listOf("036E2101")))
        assertEquals("62F18A53494D554C4154494F4E", BtElm.decode(listOf("100D62F18A53494D", "21554C4154494F4E")))
        try { BtElm.decode(listOf("037F2E33")); fail() } catch (x: ElmError) { assertTrue(x.message!!.contains("33")) }
    }

    @Test fun scanEtCorrespondance() {
        val files = db.listFiles()!!.filter { it.name.endsWith(".xml") }
        val idx = files.associate { f -> f.name to Scanner.identEntry(Entry(f.name, f.length()) { f.readBytes() }) }
        val res = Scanner.scan(FakeElm {}, idx, "", { println(it) }) { false }
        val uch = res.first { it.tx == "745" }
        assertEquals("exact", uch.match); assertEquals("TEST_FAUX_UCH.xml", uch.file)
    }

    @Test fun assistant() {
        val (types, cods) = Assistant.load(File("src/main/assets/codages.json").readText())
        assertTrue(cods.any { it.nom.contains("alarme") })
        val files = dba.listFiles()!!.filter { it.name.endsWith(".xml") }
        val idx = files.associate { f -> f.name to Scanner.identEntry(Entry(f.name, f.length()) { f.readBytes() }) }
        val res = Scanner.scan(FakeElm {}, idx, "XJI", { println(it) }) { false }
        val c = cods.first { it.nom.contains("alarme") }
        val (t, missing) = Assistant.targets(c, types, res)
        println(t.map { it.first + " " + it.second.file } + missing)
        assertTrue(t.any { it.second.file == "BCM_XJI_V1.xml" }); assertTrue(t.any { it.second.file == "SIRENE_XJI.xml" })
    }

    @Test fun profils() {
        val dir = File("build/tmp/test_prof").apply { deleteRecursively() }
        val p = Profiles(dir)
        File("src/main/assets/profils/Sandero 3 (2022).json").copyTo(p.file("Sandero 3 (2022)"))
        assertEquals("XJI", p.projet("Sandero 3 (2022)"))
        assertEquals(1, p.addStep("Sandero 3 (2022)", "Activer alarme", "", "BCM.xml", "Presence alarme", "Avec"))
        assertEquals(2, p.addStep("Sandero 3 (2022)", "Activer alarme", "", "SIR.xml", "Sirene", "Avec"))
        assertEquals(2, p.addStep("Sandero 3 (2022)", "Activer alarme", "", "SIR.xml", "Sirene", "Sans"))
        val arr = p.load("Sandero 3 (2022)").getJSONArray("boutons")
        val b = (0 until arr.length()).map { arr.getJSONObject(it) }.first { it.getString("nom") == "Activer alarme" }
        assertTrue(Profiles.ready(b))
    }

    @Test fun reset() {
        val logs = ArrayList<String>()
        assertTrue(Diag(FakeElm { logs.add(it) }, File("build/tmp/test_bk")) { logs.add(it) }.resetAddr("743", "763", "TDB"))
        val muet = object : Link by FakeElm({}) {
            override fun request(payload: String, timeoutMs: Long): String =
                if (payload.startsWith("11")) throw ElmError("Pas de reponse du calculateur (rien)") else FakeElm {}.request(payload, timeoutMs)
        }
        assertTrue(Diag(muet, File("build/tmp/test_bk")) { logs.add(it) }.resetAddr("7B7", "7D7", "A-IVI"))
        val refus = object : Link by FakeElm({}) {
            override fun request(payload: String, timeoutMs: Long): String =
                if (payload.startsWith("11")) throw ElmError("Refus du calculateur : Conditions non correctes (code 22)") else "5003"
        }
        try { Diag(refus, File("build/tmp/test_bk")) { logs.add(it) }.resetAddr("745", "765", "BCM"); fail() } catch (e: ElmError) { assertTrue(e.message!!.contains("refuse le reset")) }
        assertTrue(logs.any { it.startsWith("Reset envoye a TDB (1101)") })
    }

    @Test fun defautsParAdresse() {
        val link = FakeElm { println(it) }
        val d = Diag(link, File("build/tmp/test_bk")) { println(it) }
        val l = d.readDtcsAddr("743", "763")
        assertEquals(listOf("9A0113" to "09", "D10087" to "08"), l)
        assertEquals("PRESENT", DtcInfo.etat("09")); assertEquals("memorise", DtcInfo.etat("08"))
        assertEquals("U1100-87", DtcInfo.codeText("D10087"))
        assertEquals("message absent (calculateur muet sur le reseau)", DtcInfo.typePanne("D10087"))
        assertEquals("Capteur pluie", DtcInfo.designation("9A0113", mapOf("9A01" to "Capteur pluie")))
        assertTrue(DtcInfo.designation("9A0113", null).contains("carrosserie"))
        d.clearDtcAddr("743", "763", "9A0113")
        assertEquals(listOf("D10087" to "09"), d.readDtcsAddr("743", "763"))
        try { d.clearDtcAddr("745", "765", "912455"); fail() } catch (e: ElmError) { assertTrue(e.message!!.contains("Effacer ce calculateur")) }
        d.clearDtcsAddr("745", "765"); assertEquals(0, d.readDtcsAddr("745", "765").size)
        assertEquals(1, d.readDtcsAddr("752", "772").size)
    }
}
