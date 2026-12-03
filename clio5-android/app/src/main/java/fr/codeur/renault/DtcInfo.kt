package fr.codeur.renault

/** Traduction des codes defauts UDS (3 octets : numero du defaut + type de panne). Meme table que la version PC. */
object DtcInfo {
    /** Type de panne (dernier octet, norme SAE J2012 / ISO 15031-6, commun a toutes les marques) */
    val TYPE_PANNE = mapOf(
        "00" to "pas de precision",
        "01" to "defaut electrique general",
        "02" to "defaut de signal general",
        "03" to "defaut signal frequence / PWM",
        "04" to "defaut interne du systeme",
        "05" to "defaut de programmation",
        "06" to "defaut de calcul (algorithme)",
        "07" to "defaut mecanique",
        "08" to "defaut message / reseau",
        "09" to "defaut composant",
        "11" to "court-circuit a la masse",
        "12" to "court-circuit au +12 V (batterie)",
        "13" to "circuit ouvert",
        "14" to "court-circuit a la masse ou circuit ouvert",
        "15" to "court-circuit au +12 V ou circuit ouvert",
        "16" to "tension trop basse",
        "17" to "tension trop haute",
        "18" to "courant trop faible",
        "19" to "courant trop fort",
        "1A" to "resistance trop faible",
        "1B" to "resistance trop forte",
        "1C" to "tension hors plage",
        "1D" to "courant hors plage",
        "1E" to "resistance hors plage",
        "1F" to "circuit intermittent (faux contact)",
        "21" to "signal trop faible",
        "22" to "signal trop fort",
        "23" to "signal bloque bas",
        "24" to "signal bloque haut",
        "25" to "forme du signal incorrecte",
        "26" to "signal varie trop lentement",
        "27" to "signal varie trop vite",
        "28" to "decalage / reglage du zero incorrect",
        "29" to "signal invalide",
        "2F" to "signal erratique",
        "31" to "pas de signal",
        "32" to "temps bas trop court",
        "33" to "temps bas trop long",
        "34" to "temps haut trop court",
        "35" to "temps haut trop long",
        "36" to "frequence trop basse",
        "37" to "frequence trop haute",
        "38" to "frequence incorrecte",
        "39" to "pas assez d'impulsions",
        "3A" to "trop d'impulsions",
        "41" to "erreur de somme de controle",
        "42" to "defaut memoire",
        "43" to "defaut memoire speciale",
        "44" to "defaut memoire de donnees",
        "45" to "defaut memoire programme",
        "46" to "defaut memoire calibration",
        "47" to "defaut chien de garde / securite",
        "48" to "defaut logiciel de surveillance",
        "49" to "defaut electronique interne",
        "4A" to "mauvais composant monte",
        "4B" to "surchauffe",
        "51" to "non programme",
        "52" to "non active",
        "53" to "desactive",
        "54" to "calibration manquante",
        "55" to "non configure (codage)",
        "61" to "erreur de calcul du signal",
        "62" to "signaux incoherents entre eux",
        "63" to "protection / temps depasse",
        "64" to "signal non plausible",
        "65" to "pas assez d'evenements",
        "66" to "trop d'evenements",
        "67" to "signal incorrect apres evenement",
        "68" to "information d'evenement",
        "71" to "actionneur bloque",
        "72" to "actionneur bloque ouvert",
        "73" to "actionneur bloque ferme",
        "74" to "actionneur patine",
        "75" to "position de secours non atteinte",
        "76" to "mauvaise position de montage",
        "77" to "position demandee non atteinte",
        "78" to "alignement / reglage incorrect",
        "79" to "defaut liaison mecanique",
        "7A" to "fuite / joint",
        "7B" to "niveau de liquide bas",
        "81" to "donnees recues invalides",
        "82" to "compteur de message incorrect",
        "83" to "signature / checksum message incorrect",
        "84" to "valeur recue trop basse",
        "85" to "valeur recue trop haute",
        "86" to "valeur recue invalide",
        "87" to "message absent (calculateur muet sur le reseau)",
        "88" to "bus CAN coupe (bus off)",
        "8F" to "message erratique",
        "91" to "defaut parametrique",
        "92" to "fonctionnement incorrect / performance",
        "93" to "ne fonctionne pas",
        "94" to "fonctionnement inattendu",
        "95" to "montage incorrect",
        "96" to "defaut interne du composant",
        "97" to "fonctionnement bloque / obstrue",
        "98" to "surchauffe du composant")

    val FAMILLE = mapOf('P' to "moteur / boite", 'C' to "chassis", 'B' to "carrosserie / habitacle", 'U' to "reseau / communication")

    /** 9A0113 -> B1A01-13 */
    fun codeText(code6: String) = Diag.dtcText(code6)

    fun typePanne(code6: String): String {
        val ftb = code6.drop(4).take(2).uppercase()
        return TYPE_PANNE[ftb] ?: if (ftb.isNotEmpty()) "type $ftb (specifique constructeur)" else ""
    }

    /** Nom du composant d'apres le fichier du calculateur, sinon la famille du code. */
    fun designation(code6: String, names: Map<String, String>?): String {
        val num = code6.take(4).uppercase()
        names?.get(num)?.let { return it }
        return "(non decrit dans la base) - famille " + FAMILLE[codeText(code6)[0]]
    }

    /** Octet d'etat UDS -> present / memorise / en attente. */
    fun etat(status: String): String {
        val st = status.toIntOrNull(16) ?: 0
        return when { st and 1 != 0 -> "PRESENT"; st and 4 != 0 -> "en attente"; else -> "memorise" }
    }
}
