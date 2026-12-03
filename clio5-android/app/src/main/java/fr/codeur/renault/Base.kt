package fr.codeur.renault

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.io.File
import java.util.zip.ZipFile

/** Un fichier calculateur de la base (dans un zip, un pack json ou un dossier). */
class Entry(val name: String, val size: Long, val load: () -> Any)  // load -> ByteArray (xml/json) ou JSONObject ou String (xml)

/**
 * Base des calculateurs : archive .zip, pack .json (plusieurs calculateurs dans un fichier)
 * ou dossier du telephone. Les fichiers choisis sont copies dans le stockage de l'appli.
 */
class Base(private val ctx: Context, private val log: (String) -> Unit) {
    val entries = ArrayList<Entry>()
    var label = ""
    private val zips = ArrayList<ZipFile>()

    fun close() { zips.forEach { runCatching { it.close() } }; zips.clear(); entries.clear() }

    private fun candidate(n: String): Boolean {
        val l = n.substringAfterLast('/').lowercase()
        return (l.endsWith(".xml") || l.endsWith(".json")) && l !in IGNORE && !n.endsWith("/")
    }

    fun loadFile(f: File) {
        val l = f.name.lowercase()
        when {
            l.endsWith(".zip") -> addZip(f)
            l.endsWith(".json") -> addPackOrJson(f)
            l.endsWith(".xml") -> entries.add(Entry(f.name, f.length()) { f.readBytes() })
        }
    }

    private fun addZip(f: File) {
        val z = ZipFile(f)
        zips.add(z)
        var n = 0
        for (e in z.entries()) {
            if (!e.isDirectory && candidate(e.name)) {
                val nm = e.name.substringAfterLast('/')
                entries.add(Entry(nm, e.size) { z.getInputStream(z.getEntry(e.name)).use { it.readBytes() } })
                n++
            }
        }
        log("Archive ${f.name} : $n fichiers")
    }

    private fun addPackOrJson(f: File) {
        if (f.length() < 200_000) { entries.add(Entry(f.name, f.length()) { f.readBytes() }); return }
        val root = JSONTokener(f.readText()).nextValue()
        if (root is JSONObject && isEcu(root)) { entries.add(Entry(f.name, f.length()) { root }); return }
        val found = LinkedHashMap<String, Any>()
        findEcus(root, "", 0, found)
        for ((k, v) in found) entries.add(Entry(k, f.length()) { v })
        log("Pack ${f.name} : ${found.size} calculateurs")
    }

    /** Copie le fichier choisi (zip / json / xml) dans l'appli puis le charge. */
    fun importUri(uri: Uri, displayName: String): File {
        val dir = File(ctx.filesDir, "base").apply { mkdirs() }
        val dst = File(dir, displayName.replace(Regex("[\\\\/:*?\"<>|]"), "_"))
        ctx.contentResolver.openInputStream(uri)!!.use { inp -> dst.outputStream().use { inp.copyTo(it) } }
        return dst
    }

    /** Dossier du telephone : liste recursive (les .zip / gros .json trouves sont copies puis ouverts). */
    fun loadTree(treeUri: Uri) {
        val cr = ctx.contentResolver
        val rootId = DocumentsContract.getTreeDocumentId(treeUri)
        val stack = ArrayDeque<String>().apply { add(rootId) }
        var n = 0
        while (stack.isNotEmpty()) {
            val id = stack.removeLast()
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, id)
            cr.query(children, arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE, DocumentsContract.Document.COLUMN_SIZE), null, null, null)?.use { c ->
                while (c.moveToNext()) {
                    val docId = c.getString(0); val name = c.getString(1) ?: ""; val mime = c.getString(2) ?: ""; val size = c.getLong(3)
                    val docUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, docId)
                    val l = name.lowercase()
                    when {
                        mime == DocumentsContract.Document.MIME_TYPE_DIR -> stack.add(docId)
                        l.endsWith(".zip") || (l.endsWith(".json") && size >= 200_000 && l !in IGNORE) -> {
                            log("Copie de $name...")
                            loadFile(importUri(docUri, name))
                        }
                        candidate(name) -> {
                            entries.add(Entry(name, size) { cr.openInputStream(docUri)!!.use { it.readBytes() } }); n++
                        }
                    }
                }
            }
        }
        log("Dossier : $n fichiers")
    }

    fun sort() = entries.sortBy { it.name.lowercase() }

    fun find(name: String): Entry? = entries.firstOrNull { it.name.equals(name, true) }

    fun loadEcu(e: Entry): Ecu {
        return when (val o = e.load()) {
            is JSONObject -> Ecu.fromJson(e.name, o)
            is String -> Ecu.fromXml(e.name, o.replace(Regex("^\\s*<\\?xml[^>]*\\?>"), "").toByteArray(Charsets.UTF_8))
            is ByteArray -> if (e.name.lowercase().endsWith(".json")) {
                val js = JSONTokener(String(o, Charsets.UTF_8)).nextValue()
                require(js is JSONObject) { "${e.name} : JSON non reconnu" }
                Ecu.fromJson(e.name, js)
            } else Ecu.fromXml(e.name, o)
            else -> throw IllegalArgumentException("${e.name} : format inconnu")
        }
    }

    companion object {
        val IGNORE = setOf("recettes.json", "reglages.json", "index_base.json", "db.json", "eculist.json",
            "projects.json", "vehicles.json", "settings.json", "options.json", "codages.json")

        fun isEcu(o: JSONObject) = o.has("requests") && (o.has("data") || o.has("obd"))

        private fun asObj(v: Any?): Any? {
            if (v is String && (v.startsWith("{") || v.startsWith("["))) return runCatching { JSONTokener(v).nextValue() }.getOrDefault(v)
            return v
        }

        fun findEcus(o0: Any?, prefix: String, depth: Int, out: MutableMap<String, Any>) {
            val o = asObj(o0)
            if (o is String && o.trimStart().startsWith("<") && o.contains("<Request")) {
                var n = prefix.ifEmpty { "ECU" }; while (out.containsKey(n)) n += "_"; out[n] = o; return
            }
            if (o is JSONObject && isEcu(o)) {
                var n = prefix.ifEmpty { o.optString("ecuname", "ECU") }; while (out.containsKey(n)) n += "_"; out[n] = o; return
            }
            if (depth >= 3) return
            if (o is JSONObject) for (k in o.keys()) findEcus(o.opt(k), k, depth + 1, out)
            else if (o is JSONArray) for (i in 0 until o.length()) {
                val v = asObj(o.opt(i))
                val nm = (v as? JSONObject)?.let { it.optString("ecuname").ifEmpty { it.optString("name") }.ifEmpty { it.optString("filename") } }
                findEcus(v, nm?.ifEmpty { null } ?: "${prefix.ifEmpty { "ECU" }}_$i", depth + 1, out)
            }
        }
    }
}
