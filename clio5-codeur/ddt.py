# -*- coding: utf-8 -*-
"""
Lecture des fichiers calculateurs DDT2000 (.xml) et DDT4All (.json).

La logique de decodage/encodage des bits reprend celle du projet libre
DDT4All (GPL-3, https://github.com/cedricp/ddt4all).
"""
import json
import math
import os
import re
import string
import xml.etree.ElementTree as ET
import zipfile

# Un fichier dans une archive est note  C:/.../base.zip::ecus/NOM.xml
ZIPSEP = '::'
_zips = {}


def _zip(zpath):
    z = _zips.get(zpath)
    if z is None:
        z = _zips[zpath] = zipfile.ZipFile(zpath)
    return z


_packs = {}


def short_name(path):
    """Nom court d'un calculateur (sans le dossier, ni l'archive / le pack qui le contient)."""
    if ZIPSEP in path:
        path = path.split(ZIPSEP, 1)[1]
    return path.replace('\\', '/').rsplit('/', 1)[-1]


def _is_ecu_dict(o):
    return isinstance(o, dict) and 'requests' in o and ('data' in o or 'obd' in o)


def _as_obj(v):
    if isinstance(v, str) and v[:1] in '{[':
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _find_ecus(obj, prefix='', depth=0, out=None):
    """Cherche les calculateurs dans un pack JSON (dictionnaire ou liste, jusqu'a 3 niveaux)."""
    out = {} if out is None else out
    obj = _as_obj(obj)
    if isinstance(obj, str) and obj.lstrip()[:1] == '<' and '<Request' in obj:  # XML DDT range dans le pack
        name = prefix or 'ECU'
        while name in out:
            name += '_'
        out[name] = obj
        return out
    if _is_ecu_dict(obj):
        name = prefix or obj.get('ecuname') or 'ECU'
        while name in out:
            name += '_'
        out[name] = obj
        return out
    if depth >= 3:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            _find_ecus(v, str(k), depth + 1, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            v = _as_obj(v)
            nm = (v.get('ecuname') or v.get('name') or v.get('filename')) if isinstance(v, dict) else None
            _find_ecus(v, str(nm or '%s_%d' % (prefix or 'ECU', i)), depth + 1, out)
    return out


def load_pack(path):
    """Ouvre un pack JSON contenant plusieurs calculateurs. Retourne {nom: dict calculateur}."""
    if path not in _packs:
        with open(path, 'rb') as f:
            js = json.loads(f.read().decode('utf-8', 'ignore'))
        _packs[path] = {} if _is_ecu_dict(js) else _find_ecus(js)
    return _packs[path]


def read_json_obj(path):
    """Contenu JSON d'un calculateur : fichier seul, fichier dans un zip, ou entree d'un pack."""
    if ZIPSEP in path:
        base, member = path.split(ZIPSEP, 1)
        if base.lower().endswith('.json'):
            return load_pack(base)[member]
    return json.loads(read_bytes(path).decode('utf-8', 'ignore'))


def describe_json(path, maxlines=40):
    """Resume la structure d'un fichier JSON (pour diagnostiquer un format inconnu)."""
    with open(path, 'rb') as f:
        js = json.loads(f.read().decode('utf-8', 'ignore'))
    lines = []

    def walk(o, ind, depth):
        if len(lines) >= maxlines:
            return
        o2 = _as_obj(o)
        if isinstance(o2, dict):
            keys = list(o2.keys())
            lines.append('%sdict (%d cles) : %s' % (ind, len(keys), ', '.join(map(str, keys[:12]))
                                                   + (' ...' if len(keys) > 12 else '')))
            if depth < 3:
                for k in keys[:3]:
                    lines.append('%s[%s] :' % (ind, k))
                    walk(o2[k], ind + '   ', depth + 1)
        elif isinstance(o2, list):
            lines.append('%sliste (%d elements)' % (ind, len(o2)))
            if o2 and depth < 3:
                walk(o2[0], ind + '   ', depth + 1)
        else:
            lines.append('%s%s : %s' % (ind, type(o2).__name__, str(o2)[:60]))
    walk(js, '', 0)
    found = {} if _is_ecu_dict(js) else _find_ecus(js)
    lines.append('-> %s' % ('UN calculateur' if _is_ecu_dict(js) else '%d calculateur(s) reconnu(s) dans ce pack' % len(found)))
    return '\n'.join(lines)


def read_bytes(path, limit=None):
    """Lit un fichier normal ou un fichier dans un .zip."""
    if ZIPSEP in path:
        zp, member = path.split(ZIPSEP, 1)
        with _zip(zp).open(member) as f:
            return f.read(limit) if limit else f.read()
    with open(path, 'rb') as f:
        return f.read(limit) if limit else f.read()


def file_size(path):
    if ZIPSEP in path:
        zp, member = path.split(ZIPSEP, 1)
        if zp.lower().endswith('.json'):
            return os.path.getsize(zp)
        return _zip(zp).getinfo(member).file_size
    return os.path.getsize(path)


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _children(el, name):
    return [c for c in el if _local(c.tag) == name]


def _find_all(el, name):
    return [c for c in el.iter() if _local(c.tag) == name]


def _first(el, name):
    r = _find_all(el, name)
    return r[0] if r else None


def _to_signed(val, nbytes):
    bits = nbytes * 8
    if val & (1 << (bits - 1)):
        return val - (1 << bits)
    return val


class Data:
    """Definition d'un parametre (nom, taille en bits, liste de valeurs...)."""

    def __init__(self, name=''):
        self.name = name
        self.bitscount = 8
        self.bytescount = 1
        self.scaled = False
        self.signed = False
        self.bytesascii = False
        self.step = 1.0
        self.offset = 0.0
        self.divideby = 1.0
        self.format = ''
        self.unit = ''
        self.lists = {}   # valeur -> texte
        self.items = {}   # texte -> valeur
        self.comment = ''

    @classmethod
    def from_xml(cls, el):
        d = cls(el.get('Name', ''))
        com = _first(el, 'Comment')
        if com is not None and com.text:
            d.comment = com.text.strip()
        for item in _find_all(el, 'Item'):
            try:
                v = int(item.get('Value'))
            except (TypeError, ValueError):
                continue
            t = item.get('Text', str(v))
            d.lists[v] = t
            d.items[t] = v
        by = _first(el, 'Bytes')
        if by is not None:
            cnt = (by.get('count') or '1').replace(',', '.')
            if '.' in cnt:
                d.bytescount = int(math.ceil(float(cnt)))
                d.bitscount = int(float(cnt) * 8)
            else:
                d.bytescount = int(cnt)
                d.bitscount = d.bytescount * 8
            d.bytesascii = by.get('ascii') == '1'
        bi = _first(el, 'Bits')
        if bi is not None:
            if bi.get('count'):
                d.bitscount = int(bi.get('count'))
                d.bytescount = int(math.ceil(d.bitscount / 8.0))
            d.signed = bool(bi.get('signed'))
            sc = _first(bi, 'Scaled')
            if sc is not None:
                d.scaled = True
                d.step = float(sc.get('Step') or 1)
                d.offset = float(sc.get('Offset') or 0)
                d.divideby = float(sc.get('DivideBy') or 1)
                d.format = sc.get('Format') or ''
                d.unit = sc.get('Unit') or ''
        return d

    @classmethod
    def from_dict(cls, name, js):
        d = cls(name)
        d.bitscount = js.get('bitscount', 8)
        d.bytescount = js.get('bytescount', 1)
        if 'bitscount' in js and 'bytescount' not in js:
            d.bytescount = int(math.ceil(d.bitscount / 8.0))
        d.scaled = js.get('scaled', False)
        d.signed = js.get('signed', False)
        d.bytesascii = js.get('bytesascii', False)
        d.step = js.get('step', 1.0)
        d.offset = js.get('offset', 0.0)
        d.divideby = js.get('divideby', 1.0)
        d.format = js.get('format', '')
        d.unit = js.get('unit', '')
        d.comment = js.get('comment', '')
        for k, v in js.get('lists', {}).items():
            d.lists[int(k)] = v
            d.items[v] = int(k)
        return d

    # ---------- decodage ----------
    def get_int(self, stream_hex, item, ecu_endian):
        little = (ecu_endian == 'Little' or item.endian == 'Little') and item.endian != 'Big'
        resp = stream_hex.replace(' ', '')
        if not resp or not all(c in string.hexdigits for c in resp):
            return None
        sb = item.firstbyte - 1
        nreq = int(math.ceil((self.bitscount + item.bitoffset) / 8.0))
        nbytes = int(math.ceil(self.bitscount / 8.0))
        if sb < 0 or (sb + nreq) * 2 > len(resp):
            return None
        hexval = resp[sb * 2:(sb + nreq) * 2]
        if little:
            value = (int(hexval, 16) >> item.bitoffset) & ((1 << self.bitscount) - 1)
            return int.from_bytes(value.to_bytes(nbytes, 'big')[::-1], 'big')
        binstr = bin(int(hexval, 16))[2:].zfill(nreq * 8)
        return int(binstr[item.bitoffset:item.bitoffset + self.bitscount], 2)

    def display(self, stream_hex, item, ecu_endian):
        val = self.get_int(stream_hex, item, ecu_endian)
        if val is None:
            return None
        nbytes = int(math.ceil(self.bitscount / 8.0))
        if self.bytesascii:
            return bytes.fromhex(('%X' % val).zfill(nbytes * 2)).decode('latin-1', 'ignore')
        if self.signed:
            val = _to_signed(val, nbytes)
        if not self.scaled:
            if val in self.lists:
                return self.lists[val]
            return ('%X' % (val & ((1 << (nbytes * 8)) - 1))).zfill(nbytes * 2)
        if self.divideby == 0:
            return None
        res = (float(val) * self.step + self.offset) / self.divideby
        if '.' in self.format:
            return ('%.' + str(len(self.format.split('.')[1])) + 'f') % res
        return str(int(res)) if int(res) == res else str(res)

    # ---------- encodage ----------
    def to_raw(self, value):
        """Convertit une valeur saisie (texte de liste, nombre ou hexa) en entier brut."""
        if value in self.items:
            return self.items[value]
        if self.bytesascii:
            s = str(value).ljust(self.bytescount)[:self.bytescount]
            return int(s.encode('latin-1').hex() or '0', 16)
        if self.scaled:
            v = float(str(value).replace(',', '.'))
            return int(round((v * self.divideby - self.offset) / self.step))
        s = str(value).strip().replace(' ', '')
        if s.lower().startswith('0x'):
            s = s[2:]
        if not s or not all(c in string.hexdigits for c in s):
            raise ValueError("Valeur invalide pour %s : %r" % (self.name, value))
        return int(s, 16)

    def set_value(self, value, bytes_list, item, ecu_endian):
        """Ecrit la valeur dans bytes_list (liste de 'HH') aux bons bits. Retourne bytes_list."""
        raw = self.to_raw(value)
        if raw < 0:
            raw &= (1 << self.bitscount) - 1
        if raw >= (1 << self.bitscount):
            raise ValueError("Valeur trop grande pour %s (%d bits)" % (self.name, self.bitscount))
        little = (ecu_endian == 'Little' or item.endian == 'Little') and item.endian != 'Big'
        sb = item.firstbyte - 1
        start_bit = item.bitoffset
        nreq = int(math.ceil((self.bitscount + start_bit) / 8.0))
        if sb < 0 or sb + nreq > len(bytes_list):
            raise ValueError("Trame trop courte pour %s" % self.name)
        valbin = bin(raw)[2:].zfill(self.bitscount)
        reqbin = list(''.join(bin(int(b, 16))[2:].zfill(8) for b in bytes_list[sb:sb + nreq]))
        if little:
            remaining = self.bitscount
            lastbit = 7 - start_bit + 1
            firstbit = max(lastbit - self.bitscount, 0)
            count = 0
            for i in range(firstbit, lastbit):
                reqbin[i] = valbin[count]
                count += 1
            remaining -= count
            cur = 1
            while remaining >= 8:
                for i in range(8):
                    reqbin[cur * 8 + i] = valbin[count]
                    count += 1
                remaining -= 8
                cur += 1
            if remaining > 0:
                for i in range(8 - remaining, 8):
                    reqbin[cur * 8 + i] = valbin[count]
                    count += 1
        else:
            for i in range(self.bitscount):
                reqbin[i + start_bit] = valbin[i]
        hexs = ('%X' % int(''.join(reqbin), 2)).zfill(nreq * 2)
        for i in range(nreq):
            bytes_list[sb + i] = hexs[i * 2:i * 2 + 2]
        return bytes_list


class Item:
    def __init__(self, name, firstbyte=0, bitoffset=0, endian=''):
        self.name = name
        self.firstbyte = firstbyte
        self.bitoffset = bitoffset
        self.endian = endian

    @classmethod
    def from_xml(cls, el):
        return cls(el.get('Name', ''), int(el.get('FirstByte') or 0),
                   int(el.get('BitOffset') or 0), el.get('Endian') or '')

    @classmethod
    def from_dict(cls, name, js):
        return cls(name, js.get('firstbyte', 0), js.get('bitoffset', 0), js.get('endian', ''))


class Request:
    def __init__(self, name):
        self.name = name
        self.sentbytes = ''
        self.minbytes = 0
        self.sent_items = {}
        self.recv_items = {}

    @classmethod
    def from_xml(cls, el):
        r = cls(el.get('Name', ''))
        sent = _first(el, 'Sent')
        if sent is not None:
            sb = _first(sent, 'SentBytes')
            if sb is not None and sb.text:
                r.sentbytes = sb.text.strip().replace(' ', '').upper()
            for di in _find_all(sent, 'DataItem'):
                it = Item.from_xml(di)
                r.sent_items[it.name] = it
        rec = _first(el, 'Received')
        if rec is not None:
            r.minbytes = int(rec.get('MinBytes') or 0)
            for di in _find_all(rec, 'DataItem'):
                it = Item.from_xml(di)
                r.recv_items[it.name] = it
        return r

    @classmethod
    def from_dict(cls, js):
        r = cls(js['name'])
        r.sentbytes = js.get('sentbytes', '').upper()
        r.minbytes = js.get('minbytes', 0)
        for k, v in js.get('sendbyte_dataitems', {}).items():
            r.sent_items[k] = Item.from_dict(k, v)
        for k, v in js.get('receivebyte_dataitems', {}).items():
            r.recv_items[k] = Item.from_dict(k, v)
        return r


# Services de lecture/ecriture : ecriture -> (lecture correspondante, reponse lecture, longueur identifiant)
WRITE_SERVICES = {
    '2E': ('22', '62', 2),   # UDS WriteDataByIdentifier / ReadDataByIdentifier
    '3B': ('21', '61', 1),   # KWP WriteDataByLocalIdentifier / ReadDataByLocalIdentifier
}


class Ecu:
    """Un fichier calculateur charge depuis la base."""

    def __init__(self, path):
        self.path = path
        self.filename = short_name(path)
        self.name = ''
        self.protocol = ''
        self.tx = ''
        self.rx = ''
        self.baudrate = 500000
        self.endian = 'Big'
        self.data = {}
        self.requests = {}
        self.projects = []
        self.dtc_names = {}  # numero de defaut (4 hexa) -> nom du composant (liste 'Devices' du fichier)
        try:
            if ZIPSEP in path and path.split(ZIPSEP)[0].lower().endswith('.json') \
                    and isinstance(read_json_obj(path), str):
                self._load_xml(path)
            elif path.lower().endswith('.json') or (ZIPSEP in path and path.split(ZIPSEP)[0].lower().endswith('.json')):
                self._load_json(path)
            else:
                self._load_xml(path)
        except (ET.ParseError, ValueError, UnicodeDecodeError) as e:
            raise ValueError("%s n'est pas un fichier calculateur lisible (%s)" % (self.filename, e))
        if not self.requests:
            raise ValueError("%s n'est pas un fichier calculateur DDT (aucune requete dedans). "
                             "Choisis le dossier qui contient les fichiers des calculateurs "
                             "(souvent 'ecus') ou l'archive .zip de la base." % self.filename)

    def _load_xml(self, path):
        if ZIPSEP in path and path.split(ZIPSEP)[0].lower().endswith('.json'):
            root = ET.fromstring(re.sub(r'^\s*<\?xml[^>]*\?>', '', read_json_obj(path)))
        else:
            root = ET.fromstring(read_bytes(path))
        target = _first(root, 'Target')
        if target is not None:
            self.name = target.get('Name', '')
            pr = _first(target, 'Projects')
            if pr is not None:
                self.projects = [_local(c.tag).upper() for c in pr]
            can = _first(target, 'CAN')
            if can is not None:
                self.protocol = 'CAN'
                self.baudrate = int(can.get('BaudRate') or 500000)
                sid = _first(can, 'SendId')
                rid = _first(can, 'ReceiveId')
                if sid is not None and _first(sid, 'CANId') is not None:
                    self.tx = '%X' % int(_first(sid, 'CANId').get('Value'))
                if rid is not None and _first(rid, 'CANId') is not None:
                    self.rx = '%X' % int(_first(rid, 'CANId').get('Value'))
            elif _first(target, 'K') is not None:
                self.protocol = 'K-LINE'
        for reqs in _find_all(root, 'Requests'):
            if reqs.get('Endian'):
                self.endian = reqs.get('Endian')
            for rq in _children(reqs, 'Request'):
                r = Request.from_xml(rq)
                self.requests[r.name] = r
        for d in _find_all(root, 'Data'):
            if d.get('Name'):
                dd = Data.from_xml(d)
                self.data[dd.name] = dd
        for dev in _find_all(root, 'Device'):
            self._add_dtc(dev.get('DTC'), dev.get('Name'))

    def _load_json(self, path):
        js = read_json_obj(path)
        if not isinstance(js, dict):
            raise ValueError('JSON non reconnu')
        obd = js.get('obd', {})
        self.protocol = obd.get('protocol', '')
        self.tx = obd.get('send_id', '')
        self.rx = obd.get('recv_id', '')
        self.baudrate = int(obd.get('baudrate') or 500000)
        self.endian = js.get('endian', 'Big') or 'Big'
        self.name = js.get('ecuname', '')
        self.projects = [str(x).upper() for x in js.get('projects', [])]
        for rq in js.get('requests', []):
            r = Request.from_dict(rq)
            self.requests[r.name] = r
        for k, v in js.get('data', {}).items():
            self.data[k] = Data.from_dict(k, v)
        for dev in js.get('devices', []) or []:
            if isinstance(dev, dict):
                self._add_dtc(dev.get('dtc'), dev.get('name'))

    def _add_dtc(self, num, name):
        """Le numero est en decimal (DDT2000) ou en hexa : on garde les deux lectures possibles."""
        if num is None or not name:
            return
        v = str(num).strip()
        if v.lower().startswith('0x'):
            v = v[2:]
            keys = ['%04X' % int(v, 16)] if all(c in '0123456789abcdefABCDEF' for c in v) and v else []
        elif v.isdigit():
            keys = ['%04X' % int(v)] + (['%04X' % int(v, 16)] if len(v) <= 4 else [])
        elif v and all(c in '0123456789abcdefABCDEF' for c in v):
            keys = ['%04X' % int(v, 16)]
        else:
            keys = []
        for k in keys:
            self.dtc_names.setdefault(k[-4:], name.strip())

    # ---------- parametres de configuration ----------
    def config_params(self):
        """
        Liste des parametres modifiables : (nom_parametre, requete_ecriture, requete_lecture).
        On ne garde que les ecritures 2E/3B qui ont une lecture 22/21 correspondante,
        pour pouvoir toujours relire la valeur actuelle et la sauvegarder avant d'ecrire.
        """
        reads = {}
        for r in self.requests.values():
            if r.sentbytes[:2] in ('22', '21'):
                reads.setdefault(r.sentbytes, r)
        out, vus = [], set()
        for w in self.requests.values():
            svc = w.sentbytes[:2]
            if svc not in WRITE_SERVICES:
                continue
            rd_svc, _, idlen = WRITE_SERVICES[svc]
            ident = w.sentbytes[2:2 + idlen * 2]
            rd = reads.get(rd_svc + ident)
            if rd is None:
                continue
            for pname in w.sent_items:
                if pname in self.data and pname not in vus:  # 1 seule ligne par parametre (le meme peut avoir 2 ecritures)
                    vus.add(pname)
                    out.append((pname, w, rd))
        out.sort(key=lambda x: x[0].lower())
        return out

    def read_requests_for_backup(self):
        """Toutes les lectures dont l'identifiant peut etre reecrit (pour sauvegarde/restauration)."""
        seen = {}
        for _, w, rd in self.config_params():
            seen[rd.sentbytes] = (rd, w)
        return list(seen.values())

    def write_frame_from_read(self, read_resp_hex, write_req):
        """
        Construit la trame d'ecriture a partir de la reponse de lecture actuelle.
        Ex : lecture '62 2101 AA BB' -> ecriture '2E 2101 AA BB'.
        Ainsi tous les autres parametres du meme bloc gardent leur valeur actuelle.
        """
        svc = write_req.sentbytes[:2]
        _, rd_ok, idlen = WRITE_SERVICES[svc]
        resp = read_resp_hex.replace(' ', '').upper()
        ident = write_req.sentbytes[2:2 + idlen * 2]
        if not resp.startswith(rd_ok + ident):
            raise ValueError("Reponse de lecture inattendue : %s" % resp[:16])
        frame = svc + resp[2:]
        bl = [frame[i:i + 2] for i in range(0, len(frame), 2)]
        need = len(write_req.sentbytes) // 2
        for it in write_req.sent_items.values():
            d = self.data.get(it.name)
            if d is not None:
                last = it.firstbyte - 1 + int(math.ceil((d.bitscount + it.bitoffset) / 8.0))
                need = max(need, last)
        if len(bl) < need:
            raise ValueError("La lecture (%d octets) est plus courte que le bloc a ecrire (%d octets)"
                             % (len(bl), need))
        return bl


IGNORE = ('recettes.json', 'reglages.json', 'index_base.json', 'db.json', 'eculist.json',
          'projects.json', 'vehicles.json', 'settings.json', 'options.json')


def _is_candidate(name):
    n = os.path.basename(name).lower()
    return (n.endswith('.xml') or n.endswith('.json')) and n not in IGNORE


def index_database(folder):
    """
    Liste les fichiers calculateurs (.xml / .json) d'un dossier, sous-dossiers compris,
    y compris ceux ranges dans des archives .zip (ex : ecu.zip, DDT2000data.zip).
    """
    out = []
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in ('sauvegardes', 'profils', '__pycache__')]
        for f in files:
            full = os.path.join(dirpath, f)
            if f.lower().endswith('.zip'):
                try:
                    for m in _zip(full).namelist():
                        if _is_candidate(m) and not m.endswith('/'):
                            out.append(full + ZIPSEP + m)
                except (zipfile.BadZipFile, OSError):
                    pass
            elif _is_candidate(f):
                if f.lower().endswith('.json') and os.path.getsize(full) > 200000:
                    # gros JSON : peut-etre un pack de plusieurs calculateurs
                    try:
                        pack = load_pack(full)
                    except (ValueError, OSError, MemoryError):
                        pack = {}
                    if pack:
                        out.extend(full + ZIPSEP + k for k in pack)
                        continue
                out.append(full)
    out.sort(key=lambda p: short_name(p).lower())
    return out
