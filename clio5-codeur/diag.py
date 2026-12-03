# -*- coding: utf-8 -*-
"""Operations de diagnostic : defauts, lecture/ecriture de configuration, sauvegardes, boutons."""
import datetime
import json
import os

from ddt import Ecu
from elm import ElmError

HERE = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(HERE, 'sauvegardes')


def dtc_text(code6):
    """Convertit 3 octets de defaut UDS en code lisible (ex : 9A0113 -> B1A01-13)."""
    b = int(code6[:4], 16)
    letter = 'PCBU'[(b >> 14) & 3]
    return '%s%04X-%s' % (letter, b & 0x3FFF, code6[4:6])


class Diag:
    def __init__(self, link, log=print):
        self.link = link
        self.log = log

    # ---------- base ----------
    def select(self, ecu):
        if ecu.protocol != 'CAN' or not ecu.tx or not ecu.rx:
            raise ElmError("Calculateur %s non CAN : non gere par ce logiciel" % ecu.name)
        self.link.set_ecu(ecu.tx, ecu.rx, ecu.baudrate)

    def open_session(self, ecu):
        """Session etendue : Renault apres-vente (10C0), sinon UDS standard (1003)."""
        self.select(ecu)
        for s in ('10C0', '1003'):
            try:
                self.link.request(s)
                self.log("Session %s ouverte" % s)
                return s
            except ElmError as e:
                self.log("Session %s refusee : %s" % (s, e))
        raise ElmError("Impossible d'ouvrir une session de diagnostic etendue")

    # ---------- defauts ----------
    def read_dtcs_addr(self, tx, rx):
        """Defauts d'un calculateur par son adresse : [(code 3 octets hexa, octet d'etat hexa)]."""
        self.link.set_ecu(tx, rx)
        resp, last = None, None
        for cmd in ('1902FF', '190209', '19020F'):
            try:
                resp = self.link.request(cmd)
                break
            except ElmError as e:
                last = e
        if resp is None:
            raise last
        body = resp[6:]
        return [(body[i:i + 6], body[i + 6:i + 8]) for i in range(0, len(body) - 7, 8)]

    def _session_addr(self, tx, rx):
        self.link.set_ecu(tx, rx)
        for s in ('10C0', '1003'):
            try:
                self.link.request(s)
                return
            except ElmError:
                pass

    def clear_dtcs_addr(self, tx, rx, name=''):
        """Efface tous les defauts d'un calculateur."""
        self._session_addr(tx, rx)
        try:
            self.link.request('14FFFFFF')
        except ElmError:
            self.link.set_ecu(tx, rx)
            self.link.request('14FFFFFF')
        self.log("Defauts effaces sur %s" % (name or '%s/%s' % (tx, rx)))

    def clear_dtc_addr(self, tx, rx, code6, name=''):
        """Efface UN defaut (beaucoup de calculateurs Renault refusent : ils n'acceptent que 'tout')."""
        self._session_addr(tx, rx)
        try:
            self.link.request('14' + code6)
        except ElmError as e:
            raise ElmError("%s refuse l'effacement d'un seul defaut (%s). Utilise 'Effacer ce calculateur'."
                           % (name or tx, e))
        self.log("Defaut %s efface sur %s" % (code6, name or tx))

    def read_dtcs(self, ecu):
        self.select(ecu)
        resp = None
        for cmd in ('1902FF', '190209', '19020F'):
            try:
                resp = self.link.request(cmd)
                break
            except ElmError as e:
                last = e  # noqa
        if resp is None:
            raise last
        body = resp[6:]
        out = []
        for i in range(0, len(body) - 7, 8):
            code, st = body[i:i + 6], int(body[i + 6:i + 8], 16)
            etat = 'PRESENT' if st & 0x01 else 'memorise'
            out.append((dtc_text(code), code, etat, '%02X' % st))
        return out

    def clear_dtcs(self, ecu):
        self.open_session(ecu)
        try:
            self.link.request('14FFFFFF')
        except ElmError:
            self.select(ecu)
            self.link.request('14FFFFFF')
        self.log("Defauts effaces sur %s" % ecu.name)

    def reset_addr(self, tx, rx, name=''):
        """Redemarre un calculateur (UDS 11 01 = hard reset), sans couper le contact."""
        name = name or '%s/%s' % (tx, rx)
        self.link.set_ecu(tx, rx)
        for s in ('10C0', '1003'):
            try:
                self.link.request(s)
                break
            except ElmError:
                pass
        for cmd in ('1101', '1103'):  # reset complet, sinon reset logiciel
            try:
                self.link.request(cmd)
                self.log("Reset envoye a %s (%s) : il redemarre (environ 10 s)" % (name, cmd))
                return True
            except ElmError as e:
                if 'Pas de reponse' in str(e):  # il a redemarre avant de repondre
                    self.log("Reset envoye a %s (%s) : pas de reponse, il redemarre surement" % (name, cmd))
                    return True
                self.log("Reset %s refuse par %s : %s" % (cmd, name, e))
        raise ElmError("%s refuse le reset (coupe le contact 3 min si besoin)" % name)

    def reset(self, ecu):
        self.select(ecu)
        return self.reset_addr(ecu.tx, ecu.rx, ecu.name)

    # ---------- configuration ----------
    def read_block(self, ecu, read_req):
        self.select(ecu)
        return self.link.request(read_req.sentbytes)

    def read_params(self, ecu, params=None):
        """Lit la valeur actuelle de chaque parametre. Retourne {nom: valeur}."""
        params = params if params is not None else ecu.config_params()
        cache, values = {}, {}
        for pname, w, rd in params:
            try:
                if rd.sentbytes not in cache:
                    cache[rd.sentbytes] = self.read_block(ecu, rd)
                it = rd.recv_items.get(pname) or w.sent_items[pname]
                values[pname] = ecu.data[pname].display(cache[rd.sentbytes], it, ecu.endian)
            except ElmError as e:
                values[pname] = '? (%s)' % e
                cache.setdefault(rd.sentbytes, '')
        return values

    def backup(self, ecu, label='complete'):
        """Sauvegarde brute de tous les blocs de configuration lisibles."""
        os.makedirs(BACKUP_DIR, exist_ok=True)
        blocks = {}
        for rd, w in ecu.read_requests_for_backup():
            try:
                blocks[rd.sentbytes] = {'lecture': rd.name, 'ecriture': w.name,
                                        'reponse': self.read_block(ecu, rd)}
            except ElmError as e:
                self.log("  bloc %s non lu : %s" % (rd.sentbytes, e))
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        safe = ''.join(c if c.isalnum() else '_' for c in (ecu.name or ecu.filename))
        path = os.path.join(BACKUP_DIR, '%s_%s_%s.json' % (safe, label, stamp))
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'calculateur': ecu.name, 'fichier': ecu.filename, 'date': stamp,
                       'blocs': blocks}, f, indent=1, ensure_ascii=False)
        self.log("Sauvegarde : %s (%d blocs)" % (path, len(blocks)))
        return path

    def restore(self, ecu, path):
        with open(path, 'r', encoding='utf-8') as f:
            js = json.load(f)
        if js.get('fichier') != ecu.filename:
            raise ElmError("Cette sauvegarde est pour %s, pas pour %s" % (js.get('fichier'), ecu.filename))
        self.open_session(ecu)
        ok = 0
        for rdbytes, b in js['blocs'].items():
            w = ecu.requests.get(b['ecriture'])
            if w is None:
                continue
            frame = ''.join(ecu.write_frame_from_read(b['reponse'], w))
            try:
                self.link.request(frame)
                ok += 1
            except ElmError as e:
                self.log("  bloc %s non restaure : %s" % (rdbytes, e))
        self.log("Restauration terminee : %d/%d blocs" % (ok, len(js['blocs'])))
        return ok

    def write_param(self, ecu, pname, value):
        """Ecrit un parametre en gardant tous les autres du meme bloc. Sauvegarde le bloc avant."""
        found = [p for p in ecu.config_params() if p[0] == pname]
        if not found:
            raise ElmError("Parametre '%s' introuvable ou non modifiable dans %s" % (pname, ecu.filename))
        _, w, rd = found[0]
        data = ecu.data[pname]
        self.open_session(ecu)
        before = self.read_block(ecu, rd)
        # sauvegarde du bloc avant modification
        os.makedirs(BACKUP_DIR, exist_ok=True)
        with open(os.path.join(BACKUP_DIR, 'journal_ecritures.txt'), 'a', encoding='utf-8') as f:
            f.write('%s | %s | %s | %s | AVANT=%s\n' % (
                datetime.datetime.now().isoformat(timespec='seconds'), ecu.filename, w.name, pname, before))
        frame = ecu.write_frame_from_read(before, w)
        data.set_value(value, frame, w.sent_items[pname], ecu.endian)
        frame_hex = ''.join(frame)
        old = data.display(before, rd.recv_items.get(pname) or w.sent_items[pname], ecu.endian)
        self.log("Ecriture %s : %s -> %s  [%s]" % (pname, old, value, frame_hex))
        self.link.request(frame_hex)
        after = self.read_block(ecu, rd)
        newv = data.display(after, rd.recv_items.get(pname) or w.sent_items[pname], ecu.endian)
        self.log("Relecture %s = %s" % (pname, newv))
        return old, newv


# ---------- boutons rapides ----------
def load_profile(path):
    """Profil vehicule : {'projet': 'XJA', 'boutons': [...]}"""
    if not os.path.exists(path):
        return {'projet': '', 'boutons': []}
    with open(path, 'r', encoding='utf-8') as f:
        js = json.load(f)
    js.setdefault('projet', '')
    js.setdefault('boutons', [])
    return js


def save_profile(path, prof):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(prof, f, indent=2, ensure_ascii=False)


def load_recipes(path):
    return load_profile(path)['boutons']


def save_recipes(path, recipes):
    prof = load_profile(path)
    prof['boutons'] = recipes
    save_profile(path, prof)


def recipe_ready(recipe):
    steps = recipe.get('etapes', [])
    return bool(steps) and all(s.get('fichier') and s.get('parametre') and s.get('valeur') not in (None, '')
                               for s in steps)


def run_recipe(diag, recipe, find_file, clear_after=True, reset_after=False):
    """Execute toutes les etapes d'un bouton. find_file(nom) -> chemin du fichier calculateur."""
    ecus = {}
    for s in recipe['etapes']:
        path = find_file(s['fichier'])
        if path is None:
            raise ElmError("Fichier %s introuvable dans la base" % s['fichier'])
        if path not in ecus:
            ecus[path] = Ecu(path)
            diag.log("Sauvegarde de securite de %s..." % ecus[path].name)
            diag.backup(ecus[path], 'avant_' + recipe['nom'].replace(' ', '_'))
        diag.write_param(ecus[path], s['parametre'], s['valeur'])
    if clear_after:
        for e in ecus.values():
            try:
                diag.clear_dtcs(e)
            except ElmError as ex:
                diag.log("Effacement defauts %s : %s" % (e.name, ex))
    if reset_after:
        for e in ecus.values():
            try:
                diag.reset(e)
            except ElmError as ex:
                diag.log("Reset %s : %s" % (e.name, ex))
