package fr.codeur.renault

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.OpenableColumns
import android.text.Editable
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.*
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())
    private val exec = Executors.newSingleThreadExecutor()
    private val prefs by lazy { getSharedPreferences("reglages", Context.MODE_PRIVATE) }
    private val backupDir by lazy { File(getExternalFilesDir(null) ?: filesDir, "sauvegardes") }
    private val profiles by lazy { Profiles(File(filesDir, "profils")) }

    private var link: Link? = null
    private var diag: Diag? = null
    private lateinit var base: Base
    private var index: Map<String, Info?>? = null
    private var scanRes: List<ScanResult> = listOf()
    private var ecu: Ecu? = null
    private var params: List<Param> = listOf()
    private val values = HashMap<String, String>()
    private var types: Map<String, String> = mapOf()
    private var codages: List<Codage> = listOf()
    private var curCodage: Codage? = null
    private var asTarget: String? = null  // bouton vide en cours de remplissage
    private class Row(val type: String, val ecu: Ecu, val p: Param) { var v = "" }
    private var asRows: List<Row> = listOf()
    @Volatile private var busy = false
    @Volatile private var stopScan = false
    private val logLines = ArrayList<String>()

    private lateinit var status: TextView
    private lateinit var content: FrameLayout
    private lateinit var logMini: TextView
    private val tabs = LinkedHashMap<String, () -> View>()
    private var curTab = ""

    // ======================= couleurs (theme atelier) =======================
    private object C {
        val TEXTE = Color.parseColor("#ECEFF1"); val GRIS = Color.parseColor("#9AA5B1"); val CARTE = Color.parseColor("#262C34")
        val JAUNE = Color.parseColor("#FFC107"); val ROUGE = Color.parseColor("#E53935"); val VERT = Color.parseColor("#2E7D32")
        val TITRE = Color.parseColor("#FFD54F")
        val ONGLETS = mapOf("Connexion" to "#1E88E5", "Scan" to "#00ACC1", "Assistant" to "#8E24AA", "Calculateur" to "#F4511E",
            "Config" to "#3949AB", "Boutons" to "#43A047", "Journal" to "#607D8B").mapValues { Color.parseColor(it.value) }
        val RAPIDES = listOf("#1E88E5", "#8E24AA", "#00897B", "#F4511E", "#3949AB", "#C2185B", "#6D4C41", "#00ACC1").map { Color.parseColor(it) }
    }
    private fun paint(v: View, color: Int, radius: Int = 10, stroke: Int = 0) {
        val g = android.graphics.drawable.GradientDrawable().apply { setColor(color); cornerRadius = dp(radius).toFloat(); if (stroke != 0) setStroke(dp(2), stroke) }
        v.background = android.graphics.drawable.RippleDrawable(android.content.res.ColorStateList.valueOf(0x55FFFFFF), g, null)
    }
    private fun Button.colored(color: Int, textCol: Int = Color.WHITE): Button = apply {
        paint(this, color); setTextColor(textCol); stateListAnimator = null; elevation = dp(2).toFloat()
        (layoutParams as? ViewGroup.MarginLayoutParams)?.setMargins(dp(4), dp(4), dp(4), dp(4))
    }
    private fun card(): LinearLayout = vbox(12).apply { paint(this, C.CARTE, 12) }

    // ======================= outils d'interface =======================
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun vbox(pad: Int = 10) = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(pad), dp(pad), dp(pad), dp(pad)) }
    private fun hbox() = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
    private fun label(t: String, size: Float = 15f, bold: Boolean = false, color: Int = 0) = TextView(this).apply {
        text = t; textSize = size; setTextColor(if (color != 0) color else if (bold) C.TITRE else C.TEXTE)
        if (bold) setTypeface(typeface, Typeface.BOLD); setPadding(0, dp(if (bold) 10 else 4), 0, dp(4))
    }
    private fun btn(t: String, big: Boolean = false, f: () -> Unit) = Button(this).apply {
        text = t; isAllCaps = false; textSize = if (big) 17f else 14f; setOnClickListener { f() }
        if (big) { setTypeface(typeface, Typeface.BOLD); minHeight = dp(58) }
        setPadding(dp(14), dp(8), dp(14), dp(8))
        paint(this, if (big) C.JAUNE else Color.parseColor("#37414D")); setTextColor(if (big) Color.BLACK else C.TEXTE)
        stateListAnimator = null
    }
    private fun edit(hint: String, onChange: (String) -> Unit = {}) = EditText(this).apply {
        this.hint = hint; isSingleLine = true
        addTextChangedListener(object : TextWatcher {
            override fun afterTextChanged(s: Editable?) = onChange(s.toString())
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
        })
    }
    private fun scrollRow(vararg v: View) = HorizontalScrollView(this).apply { addView(hbox().apply { v.forEach { addView(it, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { setMargins(dp(3), dp(4), dp(3), dp(4)) }) } }) }
    private fun LinearLayout.fill(v: View) { addView(v, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)) }

    private class Line(val text: String, val color: Int = 0)
    private fun listView(items: List<Line>, onClick: (Int) -> Unit = {}): ListView = ListView(this).apply {
        adapter = object : BaseAdapter() {
            override fun getCount() = items.size
            override fun getItem(p: Int) = items[p]
            override fun getItemId(p: Int) = p.toLong()
            override fun getView(p: Int, cv: View?, parent: ViewGroup?): View =
                ((cv as? TextView) ?: TextView(this@MainActivity).apply { textSize = 14f; setPadding(dp(8), dp(10), dp(8), dp(10)) })
                    .apply { text = items[p].text; setTextColor(if (items[p].color != 0) items[p].color else C.TEXTE) }
        }
        setOnItemClickListener { _, _, pos, _ -> onClick(pos) }
    }

    private fun msg(title: String, t: String) = AlertDialog.Builder(this).setTitle(title).setMessage(t).setPositiveButton("OK", null).show()
    private fun confirm(title: String, t: String, yes: () -> Unit) =
        AlertDialog.Builder(this).setTitle(title).setMessage(t).setPositiveButton("Oui") { _, _ -> yes() }.setNegativeButton("Non", null).show()

    fun log(m: String) {
        ui.post {
            logLines.add(m); if (logLines.size > 2000) logLines.subList(0, 500).clear()
            logMini.text = logLines.takeLast(2).joinToString("\n")
            if (curTab == "Journal") show("Journal")
        }
        runCatching { backupDir.mkdirs(); File(backupDir, "journal.txt").appendText(m + "\n") }
    }

    private fun <T> run(job: () -> T, done: (T) -> Unit = {}) {
        if (busy) { Toast.makeText(this, "Une operation est deja en cours", Toast.LENGTH_SHORT).show(); return }
        busy = true; refreshStatus()
        exec.execute {
            try {
                val r = job()
                ui.post { busy = false; refreshStatus(); done(r) }
            } catch (t: Throwable) {
                log("ERREUR : ${t.message}")
                ui.post { busy = false; refreshStatus(); msg("Erreur", t.message ?: t.toString()) }
            }
        }
    }

    private fun refreshStatus() {
        val v = curProfile()
        val pj = if (v.isNotEmpty()) profiles.projet(v) else ""
        status.text = buildString {
            append(if (link == null) "Non connecte" else "Connecte : ${link!!.version.lineSequence().firstOrNull() ?: ""}")
            if (v.isNotEmpty()) append("  |  $v${if (pj.isNotEmpty()) " ($pj)" else ""}")
            ecu?.let { append("\n${it.name} (${it.filename}) - ${params.size} parametres") }
            if (busy) append("\n... operation en cours ...")
        }
        status.setBackgroundColor(if (link == null) Color.parseColor("#C62828") else C.VERT)
    }

    private fun needLink(): Boolean { if (diag == null) { msg("Pas connecte", "Connecte d'abord l'OBDLink (onglet Connexion)."); return false }; return true }
    private fun needEcu(): Boolean { if (!needLink()) return false; if (ecu == null) { msg("Calculateur", "Charge d'abord un calculateur (Scan ou onglet Calculateur)."); return false }; return true }

    private fun curProfile(): String = prefs.getString("profil", null)?.takeIf { it in profiles.list() } ?: profiles.list().firstOrNull() ?: ""

    // ======================= demarrage =======================
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        base = Base(this) { log(it) }
        seedAssets()
        assets.open("codages.json").bufferedReader().use { Assistant.load(it.readText()) }.let { types = it.first; codages = it.second }

        val root = vbox(0)
        status = label("", 15f, true, Color.WHITE).apply { setPadding(dp(12), dp(8), dp(12), dp(8)) }
        root.addView(status)
        tabs["Connexion"] = ::tabConnexion; tabs["Scan"] = ::tabScan; tabs["Assistant"] = ::tabAssistant
        tabs["Calculateur"] = ::tabCalculateur; tabs["Config"] = ::tabConfig; tabs["Boutons"] = ::tabBoutons; tabs["Journal"] = ::tabJournal
        // onglets sur 2 lignes (tout visible sur un telephone)
        val names = tabs.keys.toList()
        for (line in listOf(names.take(4), names.drop(4))) {
            val row = hbox()
            for (t in line) row.addView(btn(t) { show(t) }.apply { textSize = 13f; setPadding(0, dp(10), 0, dp(10)); setTextColor(Color.WHITE); tabBtns[t] = this },
                LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) })
            root.addView(row.apply { setPadding(dp(3), dp(2), dp(3), 0) })
        }
        content = FrameLayout(this); root.fill(content)
        logMini = label("", 12f, false, C.GRIS).apply { setPadding(dp(8), dp(2), dp(8), dp(4)); maxLines = 2; setOnClickListener { show("Journal") } }
        root.addView(logMini)
        setContentView(root)
        refreshStatus()
        show("Connexion")
        reloadBase()
    }

    private fun seedAssets() {
        val dir = File(filesDir, "profils").apply { mkdirs() }
        for (n in assets.list("profils") ?: arrayOf()) {
            val f = File(dir, n); if (!f.exists()) assets.open("profils/$n").use { i -> f.outputStream().use { i.copyTo(it) } }
        }
    }

    private val tabBtns = HashMap<String, Button>()
    private fun show(t: String) {
        curTab = t; content.removeAllViews(); content.addView(tabs[t]!!())
        tabBtns.forEach { (k, b) -> b.setTypeface(null, if (k == t) Typeface.BOLD else Typeface.NORMAL)
            val c = C.ONGLETS[k] ?: Color.GRAY
            if (k == t) paint(b, c, 10, Color.WHITE) else paint(b, Color.argb(110, Color.red(c), Color.green(c), Color.blue(c)), 10) }
    }

    // ======================= base =======================
    private fun reloadBase() {
        run({
            base.close()
            File(filesDir, "base").listFiles()?.sortedBy { it.name }?.forEach { runCatching { base.loadFile(it) }.onFailure { e -> log("${it.name} : ${e.message}") } }
            prefs.getString("tree", null)?.let { u -> runCatching { base.loadTree(Uri.parse(u)) }.onFailure { e -> log("Dossier : ${e.message}") } }
            base.sort()
            if (base.entries.isNotEmpty()) {
                log("Base : ${base.entries.size} fichiers calculateurs")
                index = Scanner.buildIndex(base, File(filesDir, "index_base.json"), { log(it) }) { i, n -> log("  index $i / $n") }
            } else index = null
        }) { if (curTab == "Connexion" || curTab == "Calculateur") show(curTab) }
    }

    private val PICK_FILE = 1; private val PICK_TREE = 2; private val PICK_PROFILE = 3; private val PERM_BT = 10

    @Deprecated("API simple sans AndroidX")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val uri = data?.data ?: return
        if (resultCode != RESULT_OK) return
        when (requestCode) {
            PICK_FILE -> {
                val name = displayName(uri)
                if (!name.lowercase().let { it.endsWith(".zip") || it.endsWith(".json") || it.endsWith(".xml") }) { msg("Base", "Choisis un fichier .zip, .json ou .xml"); return }
                run({ log("Copie de $name dans l'appli..."); base.importUri(uri, name) }) { reloadBase() }
            }
            PICK_TREE -> {
                runCatching { contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
                prefs.edit().putString("tree", uri.toString()).apply(); reloadBase()
            }
            PICK_PROFILE -> run({
                val name = displayName(uri).removeSuffix(".json")
                val txt = contentResolver.openInputStream(uri)!!.bufferedReader().readText(); JSONObject(txt)
                profiles.file(name).writeText(txt); name
            }) { n -> log("Profil importe : $n"); prefs.edit().putString("profil", n).apply(); show("Boutons") }
        }
    }

    private fun displayName(uri: Uri): String =
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c -> if (c.moveToFirst()) c.getString(0) else null }
            ?: uri.lastPathSegment?.substringAfterLast('/') ?: "base.zip"

    // ======================= onglet Connexion =======================
    private fun tabConnexion(): View {
        val v = vbox()
        v.addView(label("Interface OBDLink LX (Bluetooth)", 17f, true))
        v.addView(label("1. Appaire d'abord l'OBDLink LX dans les reglages Bluetooth du Samsung (appui sur le bouton du boitier).\n2. Contact mis, chargeur de batterie conseille.", 13f))
        val dev = label("Boitier : " + (prefs.getString("bt_name", null) ?: "aucun choisi"), 15f)
        v.addView(dev)
        val sim = CheckBox(this).apply { text = "Mode simulation (test sans voiture)"; isChecked = prefs.getBoolean("sim", false) }
        v.addView(btn("Choisir le boitier Bluetooth") { pickDevice { show("Connexion") } })
        v.addView(sim)
        v.addView(btn(if (link == null) "CONNECTER" else "RECONNECTER", true) { prefs.edit().putBoolean("sim", sim.isChecked).apply(); connect(sim.isChecked) })
        if (link != null) v.addView(btn("Deconnecter") { link?.close(); link = null; diag = null; refreshStatus(); show("Connexion") })

        v.addView(label("Base des calculateurs", 17f, true))
        v.addView(label(if (base.entries.isEmpty()) "Aucune base chargee." else "${base.entries.size} fichiers calculateurs" +
                (if (index != null) " (index pret)" else " (indexation...)"), 14f))
        v.addView(label("Copie la base sur le telephone (ecu.zip, DDT2000data.zip, pack .json de PyRen3, ou le dossier 'ecus'), puis :", 13f))
        v.addView(btn("Choisir un fichier (.zip / .json)") {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { addCategory(Intent.CATEGORY_OPENABLE); type = "*/*" }, PICK_FILE)
        })
        v.addView(btn("Choisir un dossier") { startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), PICK_TREE) })
        v.addView(btn("Vider la base") {
            confirm("Base", "Retirer la base de l'appli ?") {
                File(filesDir, "base").deleteRecursively(); prefs.edit().remove("tree").apply(); File(filesDir, "index_base.json").delete(); reloadBase()
            }
        })
        v.addView(label("Sauvegardes et journal : Android/data/fr.codeur.renault/files/sauvegardes", 12f, color = C.GRIS))
        return ScrollView(this).apply { addView(v) }
    }

    private var pendingBt: (() -> Unit)? = null

    /** Android 12+ : demande "Appareils a proximite" (CONNECT + SCAN). Retourne true si on attend la reponse. */
    private fun needBtPerm(then: () -> Unit): Boolean {
        if (Build.VERSION.SDK_INT < 31) return false
        val manque = arrayOf(Manifest.permission.BLUETOOTH_CONNECT, Manifest.permission.BLUETOOTH_SCAN)
            .filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (manque.isEmpty()) return false
        pendingBt = then; requestPermissions(manque.toTypedArray(), PERM_BT); return true
    }

    @SuppressLint("MissingPermission")
    private fun pickDevice(done: () -> Unit) {
        if (needBtPerm { pickDevice(done) }) return
        val ad = (getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter
        if (ad == null || !ad.isEnabled) { msg("Bluetooth", "Active le Bluetooth du telephone."); return }
        val devs = ad.bondedDevices.toList().sortedByDescending { (it.name ?: "").uppercase().let { n -> n.contains("OBDLINK") || n.contains("OBD") || n.contains("ELM") } }
        if (devs.isEmpty()) { msg("Bluetooth", "Aucun appareil appaire. Appaire l'OBDLink LX dans les reglages Bluetooth."); return }
        AlertDialog.Builder(this).setTitle("Boitier OBD").setItems(devs.map { "${it.name ?: "?"}\n${it.address}" }.toTypedArray()) { _, i ->
            prefs.edit().putString("bt_addr", devs[i].address).putString("bt_name", devs[i].name ?: devs[i].address).apply(); done()
        }.show()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == PERM_BT) {
            if (grantResults.isNotEmpty() && grantResults.all { it == PackageManager.PERMISSION_GRANTED }) pendingBt?.invoke()
            else msg("Bluetooth", "Sans l'autorisation 'Appareils a proximite', l'appli ne peut pas parler a l'OBDLink.")
            pendingBt = null
        }
    }

    @SuppressLint("MissingPermission")
    private fun connect(sim: Boolean) {
        if (!sim) {
            if (needBtPerm { connect(false) }) return
            if (prefs.getString("bt_addr", null) == null) { pickDevice { connect(false) }; return }
        }
        link?.close(); link = null; diag = null
        run({
            if (sim) FakeElm { log(it) } else {
                val ad = (getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter
                ad.cancelDiscovery()
                BtElm(ad.getRemoteDevice(prefs.getString("bt_addr", null)), { log(it) })
            }
        }) { l -> link = l; diag = Diag(l, backupDir) { log(it) }; refreshStatus(); show("Connexion") }
    }

    // ======================= onglet Scan =======================
    private fun tabScan(): View {
        val v = vbox()
        val only = CheckBox(this).apply { text = "Seulement le projet du vehicule (${profiles.projet(curProfile()).ifEmpty { "aucun code" }})"; isChecked = prefs.getBoolean("only_proj", true)
            setOnCheckedChangeListener { _, b -> prefs.edit().putBoolean("only_proj", b).apply() } }
        v.addView(btn("SCANNER LES CALCULATEURS", true) { doScan() })
        v.addView(scrollRow(btn("Arreter") { stopScan = true }, btn("Lire les defauts") { scanDtcs() },
            btn("RESET calculateurs...") { scanReset() }.apply { paint(this, C.ROUGE); setTextColor(Color.WHITE) }))
        v.addView(only)
        v.addView(label("Vert = version exacte, orange = proche, rouge = meme adresse seulement. Touche une ligne pour charger le calculateur.", 12f))
        val col = mapOf("exact" to Color.parseColor("#66BB6A"), "proche" to Color.parseColor("#FFA726"), "adresse" to Color.parseColor("#EF5350"))
        v.fill(listView(scanRes.map {
            Line("${Assistant.designation(it.name, it.file, it.tx)}\n${it.name}  (${it.tx}/${it.rx})${if (it.dtcs.isNotEmpty()) "  - defauts : ${it.dtcs}" else ""}\n${it.ident.supplier} ${it.ident.soft} ${it.ident.version}\n-> ${it.file.ifEmpty { "(aucun fichier)" }}  [${it.match}]", col[it.match] ?: 0)
        }) { i ->
            val r = scanRes[i]
            if (r.file.isEmpty()) msg("Scan", "Aucun fichier de la base ne correspond.")
            else { if (r.match != "exact" && r.files.size > 1) log("Fichiers possibles pour ${r.name} : ${r.files.joinToString(", ")}"); loadEcu(r.file) { show("Config") } }
        })
        return v
    }

    private fun doScan() {
        if (!needLink()) return
        if (base.entries.isEmpty()) { msg("Base", "Choisis d'abord la base (onglet Connexion)."); return }
        stopScan = false
        val pj = if (prefs.getBoolean("only_proj", true)) profiles.projet(curProfile()) else ""
        run({
            val idx = index ?: Scanner.buildIndex(base, File(filesDir, "index_base.json"), { log(it) }).also { index = it }
            Scanner.scan(link!!, idx, pj, { log(it) }) { stopScan }
        }) { res ->
            scanRes = res
            runCatching {
                backupDir.mkdirs()
                File(backupDir, "scan_${System.currentTimeMillis()}.txt").writeText(res.joinToString("\n") { "${it.name};${it.tx}/${it.rx};${it.ident.supplier};${it.ident.soft};${it.ident.version};${it.file};${it.match}" })
            }
            show("Scan")
        }
    }

    // ======================= fenetre des defauts =======================
    private class DtcRow(val scan: ScanResult, val calc: String, val code6: String?, val code: String,
                         val des: String, val type: String, val etat: String)
    private var dtcRows: List<DtcRow> = listOf()
    private var dtcDialog: AlertDialog? = null
    private val dtcNamesCache = HashMap<String, Map<String, String>>()

    /** Lit les defauts de tous les calculateurs du scan (fil de travail). */
    private fun readAllDtcs(): List<DtcRow> {
        val out = ArrayList<DtcRow>()
        for (r in scanRes) {
            val calc = "${Assistant.designation(r.name, r.file, r.tx)} (${r.tx})"
            try {
                val d = diag!!.readDtcsAddr(r.tx, r.rx)
                r.dtcs = d.size.toString()
                if (d.isEmpty()) { out.add(DtcRow(r, calc, null, "-", "Aucun defaut", "", "OK")); continue }
                val names = dtcNamesCache.getOrPut(r.file) {
                    runCatching { base.find(r.file)?.let { base.loadEcu(it).dtcNames } }.getOrNull() ?: mapOf()
                }
                for ((c6, st) in d) {
                    val row = DtcRow(r, calc, c6, DtcInfo.codeText(c6), DtcInfo.designation(c6, names), DtcInfo.typePanne(c6), DtcInfo.etat(st))
                    out.add(row); log("  ${r.name} : ${row.code} ${row.des} - ${row.type} [${row.etat}]")
                }
            } catch (x: Exception) {
                r.dtcs = "?"; out.add(DtcRow(r, calc, null, "?", "Lecture impossible : ${x.message}", "", "?"))
            }
        }
        return out
    }

    private fun scanDtcs() {
        if (!needLink()) return
        if (scanRes.isEmpty()) { msg("Defauts", "Fais d'abord un scan."); return }
        log("Lecture des defauts de ${scanRes.size} calculateurs...")
        run({ readAllDtcs() }) { rows -> dtcRows = rows; showDtcWindow() }
    }

    private fun showDtcWindow() {
        val sel = HashSet<Int>()
        val nb = dtcRows.count { it.code6 != null }
        val pres = dtcRows.count { it.etat == "PRESENT" }
        val nbCalc = dtcRows.filter { it.code6 != null }.map { it.scan.tx }.toSet().size
        val box = vbox(8)
        box.addView(label("$nb defaut(s) sur $nbCalc calculateur(s) - $pres present(s), ${nb - pres} memorise(s)/en attente", 14f, true))
        box.addView(label("Touche une ligne pour la cocher (plusieurs possibles).", 12f, color = C.GRIS))
        val lv = ListView(this)
        lv.adapter = object : BaseAdapter() {
            override fun getCount() = dtcRows.size
            override fun getItem(p: Int) = dtcRows[p]
            override fun getItemId(p: Int) = p.toLong()
            override fun getView(p: Int, cv: View?, parent: ViewGroup?): View {
                val r = dtcRows[p]
                val tv = (cv as? TextView) ?: TextView(this@MainActivity).apply { textSize = 13f; setPadding(dp(8), dp(8), dp(8), dp(8)) }
                tv.text = if (r.code6 == null) "${r.calc}\n   ${r.des}"
                    else "${if (p in sel) "[X] " else "[  ] "}${r.calc}\n${r.code}  ${r.des}\n   ${r.type}  -  ${r.etat}"
                tv.setTextColor(when (r.etat) { "PRESENT" -> Color.parseColor("#FF6E6E"); "OK" -> Color.parseColor("#81C784"); "?" -> C.GRIS; else -> Color.parseColor("#FFB74D") })
                tv.setBackgroundColor(if (p in sel) Color.parseColor("#37474F") else Color.TRANSPARENT)
                return tv
            }
        }
        lv.setOnItemClickListener { _, _, pos, _ ->
            if (dtcRows[pos].code6 != null) { if (!sel.remove(pos)) sel.add(pos); (lv.adapter as BaseAdapter).notifyDataSetChanged() }
        }
        val reread = { dtcDialog?.dismiss(); scanDtcs() }
        val clearSel = btn("Effacer la selection") {
            val rows = sel.sorted().map { dtcRows[it] }
            if (rows.isEmpty()) { msg("Effacer", "Coche d'abord un ou plusieurs defauts."); return@btn }
            confirm("Effacer", "Effacer ${rows.size} defaut(s) un par un ?\n\nBeaucoup de calculateurs Renault refusent l'effacement d'un seul defaut : dans ce cas utilise 'Effacer ce calculateur'.") {
                run({
                    val err = ArrayList<String>()
                    for (r in rows) try { diag!!.clearDtcAddr(r.scan.tx, r.scan.rx, r.code6!!, r.scan.name) } catch (e: Exception) { err.add("${r.code} : ${e.message}") }
                    err
                }) { err -> if (err.isNotEmpty()) msg("Refuse", err.joinToString("\n\n")); reread() }
            }
        }
        val clearCalc = btn("Effacer ce calculateur") {
            val calcs = (if (sel.isNotEmpty()) sel.map { dtcRows[it].scan } else dtcRows.filter { it.code6 != null }.map { it.scan }).distinctBy { it.tx }
            if (calcs.isEmpty()) { msg("Effacer", "Aucun defaut a effacer."); return@btn }
            val names = calcs.map { "${Assistant.designation(it.name, it.file, it.tx)} (${it.tx})" }.toTypedArray()
            val pick = BooleanArray(names.size) { sel.isNotEmpty() }
            AlertDialog.Builder(this).setTitle("Effacer tous les defauts de :").setMultiChoiceItems(names, pick) { _, i, c -> pick[i] = c }
                .setPositiveButton("Effacer") { _, _ ->
                    val todo = calcs.filterIndexed { i, _ -> pick[i] }
                    if (todo.isNotEmpty()) run({ for (c in todo) try { diag!!.clearDtcsAddr(c.tx, c.rx, c.name) } catch (e: Exception) { log("  ${c.name} : ${e.message}") } }) { reread() }
                }.setNegativeButton("Annuler", null).show()
        }
        val clearAll = btn("EFFACER TOUT") {
            confirm("Effacer tout", "Effacer les defauts de TOUS les calculateurs du scan (${scanRes.size}) ?\nMoteur tournant coupe, contact mis.") {
                run({ for (c in scanRes) try { diag!!.clearDtcsAddr(c.tx, c.rx, c.name) } catch (e: Exception) { log("  ${c.name} : ${e.message}") } }) { reread() }
            }
        }.apply { paint(this, C.ROUGE); setTextColor(Color.WHITE) }
        val report = btn("Rapport") {
            runCatching {
                backupDir.mkdirs()
                val f = File(backupDir, "defauts_${java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.ROOT).format(java.util.Date())}.txt")
                f.writeText(dtcRows.joinToString("\n") { "${it.calc} | ${it.code} | ${it.des} | ${it.type} | ${it.etat}" } + "\n")
                msg("Rapport", "Enregistre :\n${f.absolutePath}")
            }.onFailure { msg("Rapport", "Impossible : ${it.message}") }
        }
        box.addView(scrollRow(btn("Relire") { reread() }, clearSel, clearCalc, clearAll, report))
        box.addView(lv, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(420)))
        dtcDialog?.dismiss()
        dtcDialog = AlertDialog.Builder(this).setTitle("Defauts").setView(box).setPositiveButton("Fermer", null)
            .setOnDismissListener { show("Scan") }.show()
    }

    private fun loadEcu(file: String, after: () -> Unit = {}) {
        val e = base.find(file) ?: run { msg("Base", "$file introuvable dans la base"); return }
        run({ base.loadEcu(e) }) { x ->
            ecu = x; params = x.configParams(); values.clear()
            log("Calculateur charge : ${x.name} - ${params.size} parametres modifiables"); refreshStatus(); after()
        }
    }

    // ======================= onglet Assistant =======================
    /** Bouton vide : ouvre l'Assistant sur le codage correspondant. */
    private fun fillRecipe(nom: String) {
        val mots = Txt.norm(nom).split(" ").toSet()
        curCodage = codages.firstOrNull { it.bouton == nom }
            ?: codages.maxByOrNull { c -> Txt.norm(c.bouton + " " + c.nom).split(" ").count { it in mots } }
        asTarget = nom; asRows = listOf()
        show("Assistant")
        msg("Remplir le bouton", "Le bouton \"$nom\" est vide.\n\n1. Fais un Scan si ce n'est pas deja fait.\n" +
            "2. Chercher, puis Lire valeurs.\n3. Touche le bon parametre, choisis la valeur, puis \"Ajouter au bouton\".\n\n" +
            "Le bouton sera actif des qu'il aura au moins une etape.")
    }

    private fun tabAssistant(): View {
        val v = vbox()
        v.addView(label("Codage a faire :", 15f, true))
        val sp = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, listOf("(choisir)") + codages.map { it.nom })
            setSelection(curCodage?.let { codages.indexOf(it) + 1 } ?: 0)
        }
        v.addView(sp)
        val info = label(curCodage?.let { "${it.conseil}\nCalculateurs : ${it.calculateurs.joinToString(", ")}\nBouton : ${it.bouton}" }
            ?: "1. Scan.  2. Choisis un codage.  3. Chercher.", 13f)
        v.addView(info)
        asTarget?.let { v.addView(label(">>> Remplissage du bouton \"$it\" : choisis un parametre puis \"Ajouter au bouton\".", 14f, true, C.JAUNE)) }
        sp.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, w: View?, pos: Int, id: Long) {
                val c = if (pos == 0) null else codages[pos - 1]
                if (c !== curCodage) { curCodage = c; asTarget = null; asRows = listOf(); show("Assistant") }
            }
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }
        v.addView(scrollRow(btn("Chercher") { asSearch() }, btn("Sauvegarder") { asBackup() }, btn("Lire valeurs") { asRead() }))
        val holder = FrameLayout(this)
        fun fillList(filt: String) {
            holder.removeAllViews()
            val rows = asRows.withIndex().filter { filt.isEmpty() || Txt.matches(it.value.p.name, filt) }
            holder.addView(listView(rows.map { Line("${it.value.p.name}\n   ${it.value.type} (${it.value.ecu.name}) = ${it.value.v.ifEmpty { "non lu" }}") }) { i ->
                valueDialog(rows[i].value.ecu, rows[i].value.p.name, asTarget ?: curCodage?.bouton, curCodage?.conseil ?: "") { nv -> rows[i].value.v = nv; fillList(filt) }
            })
        }
        v.addView(edit("Filtrer (ex : vitesse|langue)") { fillList(it) })
        v.fill(holder); fillList("")
        return v
    }

    private fun asSearch() {
        val c = curCodage ?: run { msg("Assistant", "Choisis un codage."); return }
        if (scanRes.isEmpty()) { msg("Assistant", "Fais d'abord un scan : l'assistant cherche dans les calculateurs presents sur la voiture."); return }
        run({
            val (t, missing) = Assistant.targets(c, types, scanRes)
            val rows = ArrayList<Row>()
            val faits = HashSet<String>()
            for ((typ, r) in t) {
                val e = base.find(r.file) ?: continue
                if (!faits.add(e.name)) continue  // meme fichier trouve deux fois
                val x = base.loadEcu(e)
                val ps = x.configParams().filter { Txt.matches(it.name, c.parametres) }.distinctBy { it.name }
                log("  $typ (${x.filename}) : ${ps.size} parametre(s)")
                ps.forEach { rows.add(Row(typ, x, it)) }
            }
            missing.forEach { log("  $it : aucun calculateur de ce type dans le scan") }
            rows
        }) { rows ->
            asRows = rows; log("Assistant \"${c.nom}\" : ${rows.size} parametre(s)"); show("Assistant")
            if (rows.isEmpty()) msg("Assistant", "Aucun parametre trouve. Option absente sur ce vehicule, ou noms differents : cherche dans l'onglet Config.")
        }
    }

    private fun asRead() {
        if (!needLink() || asRows.isEmpty()) return
        run({ asRows.groupBy { it.ecu }.forEach { (e, rs) -> val vals = diag!!.readParams(e, rs.map { it.p }); rs.forEach { it.v = vals[it.p.name] ?: "" } } }) { show("Assistant") }
    }

    private fun asBackup() {
        if (!needLink() || asRows.isEmpty()) return
        val ecus = asRows.map { it.ecu }.distinct()
        run({ ecus.map { diag!!.backup(it, "assistant").name } }) { msg("Sauvegarde", "${it.size} calculateur(s) sauvegarde(s) :\n${it.joinToString("\n")}") }
    }

    /** Choix d'une valeur pour un parametre, puis Ecrire / Ajouter au bouton. */
    private fun valueDialog(x: Ecu, pname: String, button: String?, desc: String, onWritten: (String) -> Unit) {
        val d = x.data[pname] ?: return
        val choices = d.lists.values.toList()
        fun act(value: String) {
            val opts = arrayOf("ECRIRE maintenant dans ${x.name}", "Ajouter au bouton rapide" + (button?.let { " \"$it\"" } ?: "..."))
            AlertDialog.Builder(this).setTitle("$pname = $value").setItems(opts) { _, w ->
                if (w == 0) {
                    if (!needLink()) return@setItems
                    confirm("Confirmer", "Ecrire dans ${x.name} :\n\n$pname = $value\n\n(le bloc est relu et note avant)") {
                        run({ diag!!.writeParam(x, pname, value) }) { r -> onWritten(r.second); values[pname] = r.second; msg("OK", "$pname\navant : ${r.first}\napres : ${r.second}") }
                    }
                } else chooseButton(button) { b ->
                    val n = profiles.addStep(curProfile(), b, desc, x.filename, pname, value)
                    log("Bouton \"$b\" (${curProfile()}) : $pname = $value [$n etape(s)]")
                    Toast.makeText(this, "Ajoute au bouton \"$b\"", Toast.LENGTH_SHORT).show()
                }
            }.show()
        }
        if (choices.isNotEmpty()) AlertDialog.Builder(this).setTitle(pname).setItems(choices.toTypedArray()) { _, i -> act(choices[i]) }.show()
        else {
            val ed = EditText(this).apply { hint = if (d.scaled) "valeur ${d.unit}" else "valeur hexa" }
            AlertDialog.Builder(this).setTitle(pname).setView(ed).setPositiveButton("OK") { _, _ -> if (ed.text.isNotEmpty()) act(ed.text.toString()) }.setNegativeButton("Annuler", null).show()
        }
    }

    private fun chooseButton(preset: String?, done: (String) -> Unit) {
        if (preset != null) { done(preset); return }
        val arr = profiles.load(curProfile()).getJSONArray("boutons")
        val names = (0 until arr.length()).map { arr.getJSONObject(it).getString("nom") }
        AlertDialog.Builder(this).setTitle("Bouton (${curProfile()})").setItems((names + "+ Nouveau bouton...").toTypedArray()) { _, i ->
            if (i < names.size) done(names[i]) else {
                val ed = EditText(this)
                AlertDialog.Builder(this).setTitle("Nom du bouton").setView(ed).setPositiveButton("OK") { _, _ -> if (ed.text.isNotBlank()) done(ed.text.toString().trim()) }.show()
            }
        }.show()
    }

    // ======================= onglet Calculateur =======================
    private fun tabCalculateur(): View {
        val v = vbox()
        v.addView(scrollRow(btn("Lire defauts") { readDtcs() }, btn("Effacer defauts") { clearDtcs() },
            btn("RESET") { if (needEcu()) confirmReset(listOf(ecu!!.name)) { run({ diag!!.reset(ecu!!) }) { msg("Reset", "Reset envoye a ${ecu!!.name}. Attends 10 a 20 s.") } } }
                .apply { paint(this, C.ROUGE); setTextColor(Color.WHITE) },
            btn("Sauvegarder tout") { if (needEcu()) run({ diag!!.backup(ecu!!).name }) { msg("Sauvegarde", it) } },
            btn("Restaurer...") { restore() }))
        v.addView(label("Ou choisis un fichier de la base (meme fichier que PyRen) :", 13f))
        val holder = FrameLayout(this)
        fun fill(s: String) {
            holder.removeAllViews()
            val pj = if (prefs.getBoolean("only_proj", true)) profiles.projet(curProfile()) else ""
            val keep = if (pj.isNotEmpty() && index != null) Scanner.filterProject(index!!, pj) {}.keys else null
            val files = base.entries.filter { (keep == null || it.name in keep) && Txt.matches(it.name, s) }.take(3000)
            holder.addView(listView(files.map { Line(it.name) }) { i -> loadEcu(files[i].name) { show("Config") } })
        }
        v.addView(edit("Rechercher (ex : UCH|BCM, TDB, IVI, UPA)") { fill(it) })
        v.fill(holder); fill("")
        return v
    }

    private fun readDtcs() {
        if (!needEcu()) return
        run({ diag!!.readDtcs(ecu!!) }) { d ->
            d.forEach { log("   ${it.text} (brut ${it.raw}, statut ${it.status}) ${if (it.present) "PRESENT" else "memorise"}") }
            msg("Defauts ${ecu!!.name}", if (d.isEmpty()) "Aucun defaut" else d.joinToString("\n") { "${it.text}  ${if (it.present) "PRESENT" else "memorise"}" })
        }
    }

    private fun confirmReset(names: List<String>, yes: () -> Unit) = confirm("Reset",
        "Redemarrer :\n  - ${names.joinToString("\n  - ")}\n\nMoteur COUPE, contact mis.\nLes ecrans vont s'eteindre et se rallumer (10 a 20 s). Continuer ?", yes)

    /** Choix des calculateurs du scan a redemarrer (ex : tableau de bord + multimedia). */
    private fun scanReset() {
        if (!needLink()) return
        if (scanRes.isEmpty()) { msg("Reset", "Fais d'abord un scan."); return }
        val names = scanRes.map { "${it.name}  (${it.tx})" }.toTypedArray()
        val pick = BooleanArray(names.size) { i -> Txt.matches(scanRes[i].name + " " + scanRes[i].file, (types["Tableau de bord"] ?: "") + "|" + (types["Multimedia"] ?: "")) }
        AlertDialog.Builder(this).setTitle("Calculateurs a redemarrer").setMultiChoiceItems(names, pick) { _, i, c -> pick[i] = c }
            .setPositiveButton("RESET") { _, _ ->
                val sel = scanRes.filterIndexed { i, _ -> pick[i] }
                if (sel.isEmpty()) return@setPositiveButton
                confirmReset(sel.map { it.name }) {
                    run({ for (r in sel) runCatching { diag!!.resetAddr(r.tx, r.rx, r.name) }.onFailure { log("  ${it.message}") } }) {
                        msg("Reset", "Reset envoye. Attends 10 a 20 s que les ecrans redemarrent.")
                    }
                }
            }.setNegativeButton("Annuler", null).show()
    }

    private fun clearDtcs() { if (needEcu()) confirm("Effacer", "Effacer les defauts de ${ecu!!.name} ?") { run({ diag!!.clearDtcs(ecu!!) }) { readDtcs() } } }

    private fun restore() {
        if (!needEcu()) return
        val files = (backupDir.listFiles() ?: arrayOf()).filter { it.name.endsWith(".json") }.sortedByDescending { it.lastModified() }
        if (files.isEmpty()) { msg("Restaurer", "Aucune sauvegarde."); return }
        AlertDialog.Builder(this).setTitle("Sauvegarde a restaurer").setItems(files.map { it.name }.toTypedArray()) { _, i ->
            confirm("Restaurer", "Reecrire la configuration de ${ecu!!.name} depuis\n${files[i].name} ?") {
                run({ diag!!.restore(ecu!!, files[i]) }) { n -> msg("Restauration", "$n bloc(s) restaure(s).") }
            }
        }.show()
    }

    // ======================= onglet Config =======================
    private var cfgFilter = ""
    private fun tabConfig(): View {
        val v = vbox()
        val holder = FrameLayout(this)
        lateinit var ed: EditText
        fun fill(s: String) {
            cfgFilter = s; holder.removeAllViews()
            val ps = params.filter { Txt.matches(it.name, s) }
            holder.addView(listView(ps.map { Line("${it.name}\n   = ${values[it.name] ?: "non lu"}") }) { i ->
                valueDialog(ecu!!, ps[i].name, null, "") { nv -> values[ps[i].name] = nv; fill(cfgFilter) }
            })
        }
        val quick = linkedMapOf(
            "Parking" to "parking|park assist|park_assist|stationnement|upa|radar|sonar|ultrason|obstacle|pdc|aide parc|aide au parc",
            "Angle mort" to "angle mort|angles morts|blind|bsw|bsd|bsm|sbsa|bswa|dead angle|surveillance angle|alerte angle|lateral|sidesonar|side_sonar|nodeupa_sonar|upa_sonar",
            "CarPlay" to "carplay|car play|android|projection|smartphone|replication|mirror|wifi|wi-fi|wireless|sans fil|apple",
            "Ambiance" to "ambiance|ambiant|ambient|ambiente|mood|multi-sense|multisense|eclairage interieur|led interieur|couleur|colour|color",
            "Ecran" to "ecran|afficheur|display|pouce|inch", "Tout" to "")
        v.addView(scrollRow(*(listOf(btn("Lire valeurs") {
            if (needEcu()) { val sel = params.filter { Txt.matches(it.name, cfgFilter) }; run({ diag!!.readParams(ecu!!, sel) }) { values.putAll(it); fill(cfgFilter) } }
        }) + quick.map { (k, f) -> btn(k) { ed.setText(f) } }).toTypedArray()))
        ed = edit("Filtrer les parametres") { fill(it) }
        v.addView(ed)
        if (ecu == null) v.addView(label("Aucun calculateur charge.", 14f))
        v.fill(holder); ed.setText(cfgFilter); fill(cfgFilter)
        return v
    }

    // ======================= onglet Boutons =======================
    private fun tabBoutons(): View {
        val v = vbox()
        val names = profiles.list()
        val cur = curProfile()
        v.addView(label("Vehicule :", 15f, true))
        v.addView(Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, names)
            setSelection(maxOf(0, names.indexOf(cur)))
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(p: AdapterView<*>?, w: View?, pos: Int, id: Long) {
                    if (names[pos] != curProfile()) { prefs.edit().putString("profil", names[pos]).apply(); refreshStatus(); show("Boutons") }
                }
                override fun onNothingSelected(p: AdapterView<*>?) {}
            }
        })
        val pj = edit("Code projet (ex : XJA, XJI)").apply { setText(profiles.projet(cur)) }
        v.addView(hbox().apply {
            addView(label("Code projet : ")); addView(pj, LinearLayout.LayoutParams(dp(110), ViewGroup.LayoutParams.WRAP_CONTENT))
            addView(btn("OK") { val js = profiles.load(cur); js.put("projet", pj.text.toString().trim().uppercase()); profiles.save(cur, js); refreshStatus(); log("Code projet $cur : ${js.optString("projet")}") })
        })
        v.addView(scrollRow(btn("Nouveau vehicule") { newProfile() }, btn("Importer un profil (PC)") {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { addCategory(Intent.CATEGORY_OPENABLE); type = "*/*" }, PICK_PROFILE)
        }))
        val clear = CheckBox(this).apply { text = "Effacer les defauts apres codage"; isChecked = true }
        v.addView(clear)
        val reset = CheckBox(this).apply { text = "Reset des calculateurs apres codage"; isChecked = prefs.getBoolean("reset_after", true)
            setOnCheckedChangeListener { _, c -> prefs.edit().putBoolean("reset_after", c).apply() } }
        v.addView(reset)
        val arr = profiles.load(cur).getJSONArray("boutons")
        for (i in 0 until arr.length()) {
            val b = arr.getJSONObject(i)
            val ready = Profiles.ready(b)
            val steps = b.optJSONArray("etapes")
            v.addView(btn(b.getString("nom") + if (ready) "" else "  (a remplir)", true) { if (ready) runRecipe(b, clear.isChecked, reset.isChecked) else fillRecipe(b.getString("nom")) }.apply {
                paint(this, if (ready) C.RAPIDES[i % C.RAPIDES.size] else Color.parseColor("#3A3F46"), 14)
                setTextColor(if (ready) Color.WHITE else C.GRIS); minHeight = dp(66)
            }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { setMargins(0, dp(10), 0, 0) })
            v.addView(label(b.optString("description") + "\n" + if (ready) (0 until steps!!.length()).joinToString("\n") {
                val s = steps.getJSONObject(it); "  - ${s.optString("fichier")} : ${s.optString("parametre")} = ${s.optString("valeur")}"
            } else "  (vide : touche-le pour le remplir avec l'Assistant)", 12f))
        }
        return ScrollView(this).apply { addView(v) }
    }

    private fun newProfile() {
        val box = vbox(); val n = EditText(this).apply { hint = "Nom (ex : Captur 2 2021)" }; val p = EditText(this).apply { hint = "Code projet (ex : XJB)" }
        box.addView(n); box.addView(p)
        AlertDialog.Builder(this).setTitle("Nouveau vehicule").setView(box).setPositiveButton("Creer") { _, _ ->
            val nom = n.text.toString().trim().replace(Regex("[\\\\/:*?\"<>|]"), "")
            if (nom.isNotEmpty()) {
                if (!profiles.file(nom).exists()) profiles.save(nom, JSONObject().put("projet", p.text.toString().trim().uppercase()).put("boutons", org.json.JSONArray()))
                prefs.edit().putString("profil", nom).apply(); refreshStatus(); show("Boutons")
            }
        }.setNegativeButton("Annuler", null).show()
    }

    private fun runRecipe(b: JSONObject, clearAfter: Boolean, resetAfter: Boolean = false) {
        if (!needLink()) return
        val st = b.getJSONArray("etapes")
        val detail = (0 until st.length()).joinToString("\n") { "- ${st.getJSONObject(it).optString("parametre")} = ${st.getJSONObject(it).optString("valeur")}" }
        confirm(b.getString("nom"), "$detail\n\nUne sauvegarde complete sera faite avant. Continuer ?") {
            run({
                val ecus = LinkedHashMap<String, Ecu>()
                for (i in 0 until st.length()) {
                    val s = st.getJSONObject(i)
                    val e = base.find(s.getString("fichier")) ?: throw ElmError("Fichier ${s.getString("fichier")} introuvable dans la base")
                    val x = ecus.getOrPut(e.name) { base.loadEcu(e).also { log("Sauvegarde de securite de ${it.name}..."); diag!!.backup(it, "avant_" + b.getString("nom")) } }
                    diag!!.writeParam(x, s.getString("parametre"), s.getString("valeur"))
                }
                if (clearAfter) for (x in ecus.values) runCatching { diag!!.clearDtcs(x) }.onFailure { log("Effacement defauts ${x.name} : ${it.message}") }
                if (resetAfter) for (x in ecus.values) runCatching { diag!!.reset(x) }.onFailure { log("Reset ${x.name} : ${it.message}") }
            }) { msg("Termine", "\"${b.getString("nom")}\" termine.\n" + if (resetAfter)
                "Les calculateurs modifies redemarrent (10 a 20 s). Si ce n'est pas pris en compte : RESET du multimedia (onglet Scan), sinon coupe le contact 3 min."
                else "Coupe le contact 30 s puis remets-le (ou RESET dans l'onglet Scan).") }
        }
    }

    // ======================= onglet Journal =======================
    private fun tabJournal(): View {
        val sv = ScrollView(this)
        sv.addView(TextView(this).apply { text = logLines.joinToString("\n"); textSize = 12f; typeface = Typeface.MONOSPACE; setTextIsSelectable(true); setPadding(dp(8), dp(8), dp(8), dp(8)) })
        sv.post { sv.fullScroll(View.FOCUS_DOWN) }
        return sv
    }

    override fun onDestroy() { link?.close(); base.close(); super.onDestroy() }
}
