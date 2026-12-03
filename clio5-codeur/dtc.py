"""Traduction des codes defauts UDS (3 octets : numero du defaut + type de panne)."""

# Type de panne (dernier octet, norme SAE J2012 / ISO 15031-6, commun a toutes les marques)
TYPE_PANNE = {
    '00': 'pas de precision', '01': 'defaut electrique general', '02': 'defaut de signal general',
    '03': 'defaut signal frequence / PWM', '04': 'defaut interne du systeme', '05': 'defaut de programmation',
    '06': 'defaut de calcul (algorithme)', '07': 'defaut mecanique', '08': 'defaut message / reseau',
    '09': 'defaut composant',
    '11': 'court-circuit a la masse', '12': 'court-circuit au +12 V (batterie)', '13': 'circuit ouvert',
    '14': 'court-circuit a la masse ou circuit ouvert', '15': 'court-circuit au +12 V ou circuit ouvert',
    '16': 'tension trop basse', '17': 'tension trop haute', '18': 'courant trop faible',
    '19': 'courant trop fort', '1A': 'resistance trop faible', '1B': 'resistance trop forte',
    '1C': 'tension hors plage', '1D': 'courant hors plage', '1E': 'resistance hors plage',
    '1F': 'circuit intermittent (faux contact)',
    '21': 'signal trop faible', '22': 'signal trop fort', '23': 'signal bloque bas', '24': 'signal bloque haut',
    '25': 'forme du signal incorrecte', '26': 'signal varie trop lentement', '27': 'signal varie trop vite',
    '28': 'decalage / reglage du zero incorrect', '29': 'signal invalide', '2F': 'signal erratique',
    '31': 'pas de signal', '32': 'temps bas trop court', '33': 'temps bas trop long',
    '34': 'temps haut trop court', '35': 'temps haut trop long', '36': 'frequence trop basse',
    '37': 'frequence trop haute', '38': 'frequence incorrecte', '39': 'pas assez d\'impulsions',
    '3A': 'trop d\'impulsions',
    '41': 'erreur de somme de controle', '42': 'defaut memoire', '43': 'defaut memoire speciale',
    '44': 'defaut memoire de donnees', '45': 'defaut memoire programme', '46': 'defaut memoire calibration',
    '47': 'defaut chien de garde / securite', '48': 'defaut logiciel de surveillance',
    '49': 'defaut electronique interne', '4A': 'mauvais composant monte', '4B': 'surchauffe',
    '51': 'non programme', '52': 'non active', '53': 'desactive', '54': 'calibration manquante',
    '55': 'non configure (codage)',
    '61': 'erreur de calcul du signal', '62': 'signaux incoherents entre eux', '63': 'protection / temps depasse',
    '64': 'signal non plausible', '65': 'pas assez d\'evenements', '66': 'trop d\'evenements',
    '67': 'signal incorrect apres evenement', '68': 'information d\'evenement',
    '71': 'actionneur bloque', '72': 'actionneur bloque ouvert', '73': 'actionneur bloque ferme',
    '74': 'actionneur patine', '75': 'position de secours non atteinte', '76': 'mauvaise position de montage',
    '77': 'position demandee non atteinte', '78': 'alignement / reglage incorrect', '79': 'defaut liaison mecanique',
    '7A': 'fuite / joint', '7B': 'niveau de liquide bas',
    '81': 'donnees recues invalides', '82': 'compteur de message incorrect', '83': 'signature / checksum message incorrect',
    '84': 'valeur recue trop basse', '85': 'valeur recue trop haute', '86': 'valeur recue invalide',
    '87': 'message absent (calculateur muet sur le reseau)', '88': 'bus CAN coupe (bus off)', '8F': 'message erratique',
    '91': 'defaut parametrique', '92': 'fonctionnement incorrect / performance', '93': 'ne fonctionne pas',
    '94': 'fonctionnement inattendu', '95': 'montage incorrect', '96': 'defaut interne du composant',
    '97': 'fonctionnement bloque / obstrue', '98': 'surchauffe du composant',
}

FAMILLE = {'P': 'moteur / boite', 'C': 'chassis', 'B': 'carrosserie / habitacle', 'U': 'reseau / communication'}


def code_text(code6):
    """9A0113 -> B1A01-13"""
    b = int(code6[:4], 16)
    return '%s%04X-%s' % ('PCBU'[(b >> 14) & 3], b & 0x3FFF, code6[4:6].upper())


def type_panne(code6):
    ftb = code6[4:6].upper()
    return TYPE_PANNE.get(ftb, 'type %s (specifique constructeur)' % ftb if ftb else '')


def designation(code6, dtc_names=None):
    """Nom du composant d'apres le fichier du calculateur, sinon la famille du code."""
    num = code6[:4].upper()
    if dtc_names and num in dtc_names:
        return dtc_names[num]
    return '(non decrit dans la base) - famille %s' % FAMILLE[code_text(code6)[0]]


def etat(status):
    """Octet d'etat UDS -> present / memorise / en attente."""
    st = int(status, 16) if isinstance(status, str) else status
    if st & 0x01:
        return 'PRESENT'
    if st & 0x04:
        return 'en attente'
    return 'memorise'
