# -*- coding: utf-8 -*-
"""
Communication ELM327 / OBDLink en CAN (ISO 15765 / ISO-TP) avec les calculateurs Renault.
Le decoupage des trames est fait ici (AT CAF0) pour pouvoir envoyer des blocs de
configuration de plus de 7 octets.
"""
import random
import time

try:
    import serial
    import serial.tools.list_ports
except ImportError:  # pyserial absent : seul le mode simulation fonctionne
    serial = None

NRC = {
    '10': 'Refus general', '11': 'Service non supporte', '12': 'Sous-fonction non supportee',
    '13': 'Longueur de trame incorrecte', '21': 'Occupe, reessayer', '22': 'Conditions non correctes',
    '24': 'Sequence incorrecte', '31': 'Valeur hors limites', '33': 'Acces securise refuse (verrouille)',
    '35': 'Cle invalide', '36': 'Trop de tentatives', '37': 'Delai non ecoule',
    '72': 'Erreur de programmation', '78': 'Reponse en attente',
    '7E': 'Sous-fonction non supportee dans cette session',
    '7F': 'Service non supporte dans cette session',
}


class ElmError(Exception):
    pass


def list_ports():
    if serial is None:
        return []
    return [p.device + ' - ' + (p.description or '') for p in serial.tools.list_ports.comports()]


class Elm:
    BAUDS = (115200, 38400, 230400, 500000, 9600, 57600, 1000000, 2000000)

    def __init__(self, port, baud=0, log=print, prefer=None):
        """baud = 0 (ou 'Auto') : essaie les vitesses courantes, en commencant par 'prefer'
        (la derniere vitesse qui a marche, memorisee par l'appli)."""
        if serial is None:
            raise ElmError("Module 'pyserial' manquant : lance  py -m pip install pyserial")
        self.log = log
        self.port = port.split(' - ')[0].strip()
        self.cur_tx = None
        self.version = ''
        try:
            baud = int(baud)
        except (TypeError, ValueError):
            baud = 0
        try:
            prefer = int(prefer or 0)
        except (TypeError, ValueError):
            prefer = 0
        first = [b for b in (baud, prefer) if b]
        essais = list(dict.fromkeys(first + [b for b in self.BAUDS if not baud]))
        try:
            self.ser = serial.Serial(self.port, essais[0], timeout=0.05)
        except Exception as e:
            raise ElmError("Impossible d'ouvrir %s : %s\n(port deja utilise par un autre logiciel : ferme PyRen, "
                           "DDT4All, CanClip... ou debranche/rebranche le cable USB)" % (self.port, e))
        t0 = time.time()
        recus = []
        # 1er passage rapide (ATI seul), 2e passage avec redemarrage du boitier (ATZ) si rien n'a repondu
        for reset in (False, True):
            for b in essais:
                try:
                    self.ser.baudrate = b
                except Exception:
                    continue
                if self._probe(reset):
                    self.baud = b
                    self.log("Interface trouvee a %d bauds (%.1f s)" % (b, time.time() - t0))
                    self._init()
                    return
                if reset:
                    recus.append('%d: %r' % (b, self.version[:20]))
        self.close()
        raise ElmError("Pas de reponse ELM327 / OBDLink sur %s.\nVitesses essayees : %s\n"
                       "Verifie que c'est le bon port COM (Gestionnaire de peripheriques), que le boitier est "
                       "branche sur la prise OBD, contact mis, et qu'aucun autre logiciel (PyRen, DDT4All...) n'utilise le port."
                       % (self.port, ', '.join(recus)))

    @staticmethod
    def _ok(txt):
        t = txt.upper()
        return 'ELM' in t or 'STN' in t or 'OBDLINK' in t

    def _probe(self, reset=False):
        """Verifie que l'interface repond a la vitesse actuelle du port."""
        try:
            self.ser.write(b'\r')
            time.sleep(0.05)
            self.ser.reset_input_buffer()
            if reset:
                r = self._raw('ATZ', timeout=2.5)
                if self._ok(r):
                    self.version = r.splitlines()[-1]
                    return True
            self.version = self._raw('ATI', timeout=0.6)
            return self._ok(self.version)
        except Exception:
            return False

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass

    def _raw(self, cmd, timeout=3.0):
        """Envoie une commande et rend la reponse des que le boitier affiche '>' (pas d'attente fixe)."""
        self.ser.reset_input_buffer()
        self.ser.write((cmd + '\r').encode('ascii'))
        buf = b''
        t0 = time.time()
        while time.time() - t0 < timeout:
            n = self.ser.in_waiting
            chunk = self.ser.read(n if n else 1)
            if chunk:
                buf += chunk
                if b'>' in buf:
                    break
        txt = buf.decode('ascii', 'ignore').replace('>', '').replace('\r', '\n')
        return '\n'.join(l.strip() for l in txt.split('\n') if l.strip() and l.strip() != cmd)

    def at(self, cmd):
        r = self._raw(cmd)
        return r

    def _init(self):
        # reglages communs envoyes UNE fois (set_ecu n'envoie ensuite que l'adresse : scan bien plus rapide)
        for c in ('ATD', 'ATE0', 'ATL0', 'ATH0', 'ATS0', 'ATSP6', 'ATAL', 'ATCAF0',
                  'ATFCSH 7E0', 'ATFCSD 300000', 'ATFCSM1', 'ATSTFF', 'ATAT1'):
            self.at(c)
        self.cur_proto = 'ATSP6'
        try:
            sti = self._raw('STI', timeout=1)
            if 'STN' in sti.upper() or 'OBDLINK' in sti.upper():
                self.version = '%s (%s)' % (sti.splitlines()[0], self.version)
        except Exception:
            pass
        self.log("Interface : %s" % self.version)

    def set_ecu(self, tx, rx, baudrate=500000):
        """Selectionne le calculateur (identifiants CAN emission/reception)."""
        if self.cur_tx == (tx, rx):
            return
        if len(tx) > 3:  # identifiant CAN 29 bits (ex : 18DA..F1)
            proto = 'ATSP7' if baudrate != 250000 else 'ATSP9'
            hdr = ['ATCP ' + tx[:2], 'ATSH ' + tx[2:]]
        else:
            proto = 'ATSP6' if baudrate != 250000 else 'ATSP8'
            hdr = ['ATSH ' + tx]
        cmds = ([proto] if proto != getattr(self, 'cur_proto', '') else []) + hdr + ['ATCRA ' + rx, 'ATFCSH ' + tx]
        for c in cmds:
            self.at(c)
        self.cur_proto = proto
        self.cur_tx = (tx, rx)

    def scan_mode(self, on):
        """Pendant le scan : attente courte (200 ms) pour les adresses ou personne ne repond."""
        self.at('ATST32' if on else 'ATSTFF')

    def request(self, payload_hex, timeout=4.0):
        """Envoie une requete diagnostic et renvoie la reponse en hexa (sans espaces)."""
        cmd = payload_hex.replace(' ', '').upper()
        n = len(cmd) // 2
        frames = []
        if n < 8:
            frames.append('%02X' % n + cmd)
        else:
            frames.append('1' + ('%03X' % n) + cmd[:12])
            rest = cmd[12:]
            sn = 1
            while rest:
                frames.append('2' + ('%X' % (sn % 16)) + rest[:14])
                rest = rest[14:]
                sn += 1
        lines = []
        for i, f in enumerate(frames):
            r = self._raw(f, timeout=timeout)
            for l in r.split('\n'):
                l = l.replace(' ', '')
                if not l or l == f:
                    continue
                if l.startswith('3') and i < len(frames) - 1:
                    continue  # controle de flux du calculateur, on enchaine
                lines.append(l)
            if len(frames) > 1 and i == 0 and not any(l.startswith('30') for l in r.replace(' ', '').split('\n')):
                raise ElmError("Le calculateur n'a pas accepte la trame longue (%s)" % r)
        return self._decode(lines, cmd)

    def _decode(self, lines, cmd):
        data = [l for l in lines if all(c in '0123456789ABCDEF' for c in l)]
        if not data:
            err = ' '.join(lines) or 'pas de reponse'
            raise ElmError("Pas de reponse du calculateur (%s)" % err)
        # on ignore les "reponse en attente" (7F xx 78)
        data = [d for d in data if not (d[2:4] == '7F' and d[6:8] == '78')] or data
        first = data[0]
        if first[0] == '0':
            n = int(first[1], 16)
            resp = first[2:2 + n * 2]
        elif first[0] == '1':
            n = int(first[1:4], 16)
            resp = first[4:]
            for d in data[1:]:
                if d[0] == '2':
                    resp += d[2:]
            resp = resp[:n * 2]
            if len(resp) < n * 2:
                raise ElmError("Reponse incomplete (%d/%d octets)" % (len(resp) // 2, n))
        else:
            raise ElmError("Trame inattendue : %s" % first)
        if resp.startswith('7F'):
            code = resp[4:6]
            raise ElmError("Refus du calculateur : %s (code %s)" % (NRC.get(code, 'inconnu'), code))
        return resp


class FakeElm:
    """Simulation pour tester le logiciel sans voiture (memoire de config fictive)."""
    IDENT = {'22F1A0': '04', '22F18A': b'SIMULATION'.hex().upper(),
             '22F194': b'SOFT0001'.hex().upper(), '22F195': b'V001'.hex().upper()}

    def __init__(self, log=print):
        self.log = log
        self.mem = {}
        self.version = 'SIMULATION'
        # defauts simules par adresse (le BCM 745 refuse l'effacement d'un seul defaut, comme beaucoup de Renault)
        self.dtcs_par_adr = {'743': ['9A0113', 'D10087'], '752': ['5C1612'], '745': ['912455']}
        self.cur = ''
        log("Mode SIMULATION : aucune trame n'est envoyee a la voiture.")

    def close(self):
        pass

    def set_ecu(self, tx, rx, baudrate=500000):
        self.cur = tx
        self.log("[SIM] calculateur %s/%s" % (tx, rx))

    def scan_mode(self, on):
        pass

    def request(self, payload_hex, timeout=4.0):
        c = payload_hex.replace(' ', '').upper()
        time.sleep(0.05)
        if c.startswith('10'):
            return '50' + c[2:4] + '003201F4'
        if c.startswith('3E'):
            return '7E00'
        if c.startswith('11'):
            return '51' + c[2:4]
        if c in self.IDENT:
            return '62' + c[2:6] + self.IDENT[c]
        if c.startswith('22'):
            did = c[2:6]
            if did not in self.mem:
                rnd = random.Random(did)
                self.mem[did] = ''.join('%02X' % rnd.randint(0, 255) for _ in range(8))
            return '62' + did + self.mem[did]
        if c.startswith('2E'):
            self.mem[c[2:6]] = c[6:]
            return '6E' + c[2:6]
        if c.startswith('21'):
            lid = c[2:4]
            self.mem.setdefault('K' + lid, '0011223344556677')
            return '61' + lid + self.mem['K' + lid]
        if c.startswith('3B'):
            self.mem['K' + c[2:4]] = c[4:]
            return '7B' + c[2:4]
        if c.startswith('19'):
            return '5902FF' + ''.join(d + ('09' if i == 0 else '08') for i, d in enumerate(self.dtcs_par_adr.get(self.cur, [])))
        if c.startswith('14'):
            lst = self.dtcs_par_adr.get(self.cur, [])
            if c[2:] == 'FFFFFF':
                lst.clear()
            elif self.cur == '745':
                raise ElmError('Refus du calculateur : Valeur hors limites (code 31)')
            elif c[2:] in lst:
                lst.remove(c[2:])
            return '54'
        raise ElmError("Refus du calculateur : Service non supporte (code 11)")
