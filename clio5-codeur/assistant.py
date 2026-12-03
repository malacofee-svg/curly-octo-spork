# -*- coding: utf-8 -*-
"""
Assistant de codage : pour un codage donne (ex : alarme), sait quels calculateurs modifier,
les retrouve dans le resultat du scan et liste tous les parametres concernes.
"""
import json
import os
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG = os.path.join(HERE, 'codages.json')


def norm(text):
    """Minuscules sans accents (pour que 'lève-vitre' trouve 'leve-vitre')."""
    t = unicodedata.normalize('NFKD', str(text)).encode('ascii', 'ignore').decode('ascii')
    return t.lower()


def matches(text, filt):
    """Filtre simple : plusieurs mots separes par | = l'un OU l'autre (sans tenir compte des accents)."""
    text = norm(text)
    words = [w.strip() for w in norm(filt).split('|') if w.strip()]
    return not words or any(w in text for w in words)


def load_catalog_raw(path=CATALOG):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_catalog(path=CATALOG):
    with open(path, 'r', encoding='utf-8') as f:
        js = json.load(f)
    return js.get('types_calculateurs', {}), js.get('codages', [])


def find_targets(codage, types, scan_res):
    """
    Calculateurs du scan a modifier pour ce codage.
    Retourne [(type, resultat_scan)] et la liste des types non trouves.
    """
    found, missing = [], []
    for t in codage.get('calculateurs', []):
        kw = types.get(t, t)
        hits = [r for r in scan_res if r.get('fichier') and
                (matches(r.get('nom', ''), kw) or matches(r.get('fichier', ''), kw))]
        if hits:
            for r in hits:
                if all(r is not x[1] for x in found):
                    found.append((t, r))
        else:
            missing.append(t)
    return found, missing


def collect_params(codage, ecu):
    """Parametres modifiables de ce calculateur qui correspondent au codage."""
    kw = codage.get('parametres', '')
    out, vus = [], set()
    for p in ecu.config_params():  # un meme parametre peut avoir 2 requetes d'ecriture : on ne le montre qu'une fois
        if p[0] not in vus and matches(p[0], kw):
            vus.add(p[0])
            out.append(p)
    return out
