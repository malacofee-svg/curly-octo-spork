# -*- coding: utf-8 -*-
"""
Scan des calculateurs : interroge chaque adresse CAN connue de la base, lit l'identification
(version diag, fournisseur, logiciel, version) et retrouve le fichier calculateur correspondant.
La methode d'identification reprend celle de DDT4All (GPL-3).
"""
import json
import time
import os
import re

from ddt import read_bytes, file_size, read_json_obj, short_name, ZIPSEP
from elm import ElmError

RE_TARGET = re.compile(r'<Target[^>]*\bName="([^"]*)"')
RE_SEND = re.compile(r'<SendId>\s*<CANId[^>]*Value="(\d+)"')
RE_RECV = re.compile(r'<ReceiveId>\s*<CANId[^>]*Value="(\d+)"')
RE_PROJECTS = re.compile(r'<(?:\w+:)?Projects\b[^>]*>(.*?)</(?:\w+:)?Projects>', re.S)
RE_TAG = re.compile(r'<(?:\w+:)?([A-Za-z0-9_]+)')
RE_AUTOID = re.compile(r'<AutoIdent\b([^>]*)/?>')
RE_ATTR = re.compile(r'(\w+)="([^"]*)"')


def _ident_file(path):
    """Lit rapidement le debut d'un fichier calculateur (nom, adresses CAN, identifiants)."""
    try:
        if path.lower().endswith('.json') or (ZIPSEP in path and path.split(ZIPSEP)[0].lower().endswith('.json')):
            js = read_json_obj(path)
            if isinstance(js, str):  # XML range dans un pack JSON
                return _ident_xml(js[:300000])
            obd = js.get('obd', {})
            if obd.get('protocol') != 'CAN':
                return None
            ids = [{'diag': a.get('diagversion', ''), 'supplier': a.get('supplier', ''),
                    'soft': a.get('soft', ''), 'version': a.get('version', '')}
                   for a in js.get('autoidents', [])]
            return {'name': js.get('ecuname', ''), 'tx': str(obd.get('send_id', '')).upper(),
                    'rx': str(obd.get('recv_id', '')).upper(), 'ids': ids,
                    'projects': [str(x).upper() for x in js.get('projects', [])]}
        return _ident_xml(read_bytes(path, 300000).decode('latin-1', 'ignore'))
    except Exception:
        return None


def _ident_xml(head):
    try:
        s, r = RE_SEND.search(head), RE_RECV.search(head)
        if not s or not r:
            return None
        t = RE_TARGET.search(head)
        ids = []
        for m in RE_AUTOID.finditer(head):
            a = dict(RE_ATTR.findall(m.group(1)))
            ids.append({'diag': a.get('DiagVersion', ''), 'supplier': a.get('Supplier', ''),
                        'soft': a.get('Soft', ''), 'version': a.get('Version', '')})
        pm = RE_PROJECTS.search(head)
        projects = [x.upper() for x in RE_TAG.findall(pm.group(1))] if pm else []
        return {'name': t.group(1) if t else '', 'tx': '%X' % int(s.group(1)),
                'rx': '%X' % int(r.group(1)), 'ids': ids, 'projects': projects}
    except Exception:
        return None


def build_index(files, cache_path, log=print):
    """Index {fichier: infos} de toute la base, mis en cache (le 1er passage peut prendre 1-2 min)."""
    cache = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                cache = json.load(f)
        except Exception:
            cache = {}
    out, todo = {}, []
    for p in files:
        key = short_name(p)
        c = cache.get(key)
        if c and 'projects' in c and c.get('size') == file_size(p):
            out[p] = c
        else:
            todo.append(p)
    if todo:
        log("Indexation de %d fichiers de la base (une seule fois)..." % len(todo))
    for i, p in enumerate(todo):
        # fichier non CAN / illisible : on le note quand meme (projects vide) pour ne pas le relire a chaque lancement
        info = _ident_file(p) or {'projects': []}
        info.setdefault('projects', [])
        info['size'] = file_size(p)
        out[p] = info
        if i and i % 500 == 0:
            log("  %d / %d" % (i, len(todo)))
    if todo:
        try:
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump({short_name(k): v for k, v in out.items()}, f)
        except Exception:
            pass
    return out


def filter_index(index, projet, log=print):
    """Ne garde que les fichiers du projet vehicule (ex : XJA = Clio 5, XJI = Sandero 3)."""
    projet = (projet or '').strip().upper()
    if not projet:
        return index
    sel = {p: i for p, i in index.items() if projet in i.get('projects', [])}
    if not sel:
        log("Aucun fichier de la base n'indique le projet %s : filtre ignore, toute la base est utilisee."
            % projet)
        return index
    return sel


_DESIG = None


def designation(name, fichier='', tx=''):
    """Nom en clair d'un calculateur (ex : 'Cluster C1A_CMFB...' -> 'Tableau de bord (cockpit)')."""
    global _DESIG
    if _DESIG is None:
        try:
            from assistant import load_catalog_raw
            js = load_catalog_raw()
            _DESIG = (js.get('designations', []), js.get('designations_adresses', {}))
        except Exception:
            _DESIG = ([], {})
    from assistant import matches
    for mots, nom in _DESIG[0]:
        if matches(name or '', mots) or matches(fichier or '', mots):
            return nom
    return _DESIG[1].get((tx or '').upper(), '?')


# Adresses de calculateurs connus mais souvent absents des fichiers de la base.
# Elles sont quand meme interrogees au scan (sinon le calculateur n'apparait jamais).
# Releve sur Clio5 / Sandero3 (plateforme CMF-B).
ADRESSES_CONNUES = [
    ("74E", "76E", "Aide au stationnement / parking sonar"),
]


def addresses(index):
    """Adresses CAN distinctes de la base -> nom de calculateur le plus frequent."""
    names = {}
    for info in index.values():
        if info.get('tx') and info.get('rx') and info['tx'].strip('0'):  # 00/00 = fichier generique, pas un calculateur
            names.setdefault((info['tx'], info['rx']), []).append(info.get('name', ''))
    out = []
    for k, v in names.items():
        best = max(set(v), key=v.count) if v else ''
        out.append((k[0], k[1], best))
    connues = {(t, r) for t, r, _ in out}
    for t, r, nm in ADRESSES_CONNUES:
        if (t, r) not in connues:
            out.append((t, r, nm))
    out.sort(key=lambda x: (len(x[0]), x[0]))
    return out


def _ascii(hexs):
    try:
        return bytes.fromhex(hexs).rstrip(b'\x00\xff ').decode('utf-8', 'ignore').strip()
    except ValueError:
        return ''


def _int16(s):
    try:
        return int(s, 16)
    except (TypeError, ValueError):
        return None


def identify(link, tx, rx):
    """Retourne (diag, fournisseur, logiciel, version) ou None si le calculateur ne repond pas."""
    link.set_ecu(tx, rx)
    try:
        link.request('1003')
        uds = True
    except ElmError as e:
        if 'Pas de reponse' in str(e):
            return None
        uds = False
    ident = None
    if uds:
        try:
            r = link.request('22F1A0')
            diag = str(int(r[6:8], 16)) if r[6:8] else ''
            sup = _ascii(link.request('22F18A')[6:132])
            soft = _ascii(link.request('22F194')[6:])
            ver = _ascii(link.request('22F195')[6:38])
            ident = (diag, sup, soft, ver)
        except (ElmError, ValueError):
            ident = None
    if ident is None:  # ancienne methode Renault
        try:
            link.request('10C0')
            b = bytes.fromhex(link.request('2180'))
            if len(b) >= 20:
                ident = (str(b[7]), b[8:12].decode('utf-8', 'ignore'), b[16:18].hex().upper(),
                         b[18:20].hex().upper())
            elif len(b) >= 15:
                ident = (str(b[2]), b[3:7].decode('utf-8', 'ignore'), b[7:11].hex().upper(),
                         b[11:15].hex().upper())
        except (ElmError, ValueError):
            pass
    try:
        link.request('1001')
    except ElmError:
        pass
    return ident or ('', '', '', '')


def match_files(index, tx, ident):
    """
    Fichiers de la base pour ce calculateur, du plus probable au moins probable :
    'exact' (meme diag/fournisseur/logiciel/version), 'proche' (meme fournisseur/logiciel), 'adresse'.
    """
    diag, sup, soft, ver = ident
    exact, approx, addr = [], [], []
    for p, info in index.items():
        if info.get('tx') != tx:
            continue
        level = 'adresse'
        for a in info.get('ids', []):
            dv = _int16(a['diag'])
            if a['diag'] and dv is not None and dv == _int16(diag) \
                    and a['supplier'].strip() == sup.strip()[:len(a['supplier'].strip())] \
                    and a['soft'].strip() == soft.strip()[:len(a['soft'].strip())] \
                    and a['version'].strip() == ver.strip()[:len(a['version'].strip())]:
                level = 'exact'
                break
            if a['supplier'].strip() and a['supplier'].strip() == sup.strip() \
                    and a['soft'].strip() == soft.strip():
                level = 'proche'
        {'exact': exact, 'proche': approx, 'adresse': addr}[level].append(p)
    if exact:
        return 'exact', exact
    if approx:
        return 'proche', approx
    return 'adresse', addr


def scan(link, index, log=print, stop=lambda: False, projet=''):
    """Scanne toutes les adresses. Retourne une liste de dicts (un par calculateur qui repond)."""
    t0 = time.time()
    if projet:
        before = len(index)
        index = filter_index(index, projet, log)
        if len(index) != before:
            log("Projet %s : %d fichiers sur %d gardes" % (projet.upper(), len(index), before))
    found = []
    addrs = addresses(index)
    log("Scan de %d adresses..." % len(addrs))
    if hasattr(link, 'scan_mode'):
        link.scan_mode(True)
    try:
        found = _scan_loop(link, index, addrs, log, stop, found)
    finally:
        if hasattr(link, 'scan_mode'):
            link.scan_mode(False)
    log("Scan termine : %d calculateur(s) trouve(s) en %.0f s" % (len(found), time.time() - t0))
    return found


def _scan_loop(link, index, addrs, log, stop, found):
    for i, (tx, rx, name) in enumerate(addrs):
        if stop():
            log("Scan interrompu")
            break
        try:
            ident = identify(link, tx, rx)
        except ElmError as e:
            log("  %s/%s : erreur %s" % (tx, rx, e))
            continue
        if ident is None:
            continue
        level, files = match_files(index, tx, ident)
        best = short_name(files[0]) if files else ''
        found.append({'tx': tx, 'rx': rx, 'nom': name, 'designation': designation(name, best, tx), 'diag': ident[0], 'fournisseur': ident[1],
                      'logiciel': ident[2], 'version': ident[3], 'correspondance': level,
                      'fichier': best, 'fichiers': [short_name(f) for f in files[:30]]})
        log("  TROUVE %s = %s (%s/%s) %s %s %s -> %s [%s]"
            % (found[-1]['designation'], name, tx, rx, ident[1], ident[2], ident[3], best or 'aucun fichier', level))
    return found
