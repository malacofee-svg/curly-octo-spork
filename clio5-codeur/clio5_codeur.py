# -*- coding: utf-8 -*-
"""
CLIO 5 CODEUR - codage simplifie des calculateurs Renault a partir de la base DDT2000 / PyRen.

Licence GPL-3 (reprend la logique de decodage du projet libre DDT4All).
A UTILISER A VOS RISQUES : toujours garder la sauvegarde avant d'ecrire.
"""
import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import diag as dg
import scan as sc
import assistant as asst
import dtc
from ddt import Ecu, index_database, short_name, describe_json
from elm import Elm, FakeElm, ElmError, list_ports

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(HERE, 'reglages.json')
PROFILES_DIR = os.path.join(HERE, 'profils')

# Mots-cles pour retrouver vite les parametres d'aide au stationnement dans la base
PARKING_KEYWORDS = 'parking|park assist|park_assist|stationnement|upa|radar|sonar|ultrason|obstacle|pdc|aide parc|aide au parc'

BLINDSPOT_KEYWORDS = ('angle mort|angles morts|blind|bsw|bsd|bsm|sbsa|bswa|dead angle|'
                     'surveillance angle|alerte angle|lateral|sidesonar|side_sonar|nodeupa_sonar|upa_sonar')
AMBIENT_KEYWORDS = ('ambiance|ambiant|ambient|ambiente|mood|multi-sense|multisense|'
                    'eclairage interieur|eclairage d\'ambiance|led interieur|couleur|colour|color')
CARPLAY_KEYWORDS = ('carplay|car play|android|projection|smartphone|replication|mirror|'
                    'wifi|wi-fi|wireless|sans fil|apple')


matches = asst.matches  # filtre "mot1|mot2", sans tenir compte des accents


def list_profiles():
    os.makedirs(PROFILES_DIR, exist_ok=True)
    return sorted(f[:-5] for f in os.listdir(PROFILES_DIR) if f.lower().endswith('.json'))


def profile_path(name):
    return os.path.join(PROFILES_DIR, name + '.json')


class DtcWindow(tk.Toplevel):
    """Fenetre des defauts : tous les calculateurs du scan, code, designation, type de panne, etat."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Defauts des calculateurs')
        self.geometry('1100x560')
        self.rows = []
        self.info = ttk.Label(self, text='Lecture des defauts...', style='Head.TLabel')
        self.info.pack(anchor='w', padx=8, pady=6)
        tf = ttk.Frame(self)
        tf.pack(fill='both', expand=True, padx=8)
        cols = (('calc', 'Calculateur', 230), ('code', 'Code', 90), ('des', 'Designation', 360),
                ('type', 'Type de panne', 260), ('etat', 'Etat', 90))
        self.tree = ttk.Treeview(tf, columns=[c[0] for c in cols], show='headings', selectmode='extended')
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        sb = ttk.Scrollbar(tf, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.tree.tag_configure('PRESENT', foreground='#c00')
        self.tree.tag_configure('memorise', foreground='#b60')
        self.tree.tag_configure('en attente', foreground='#b60')
        self.tree.tag_configure('OK', foreground='#070')
        self.tree.tag_configure('?', foreground='#777')
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill='x')
        for txt, cmd in (('Relire', self.relire), ('Effacer la selection', self.effacer_selection),
                         ('Effacer ce calculateur', self.effacer_calculateur), ('EFFACER TOUT', self.effacer_tout),
                         ('Enregistrer le rapport', self.rapport), ('Fermer', self.destroy)):
            ttk.Button(bar, text=txt, command=cmd).pack(side='left', padx=4)
        ttk.Label(self, text="Rouge = present (le defaut est la maintenant, il revient apres effacement : chercher la "
                             "cause).  Orange = memorise (s'est produit, n'est plus actif).  Ctrl + clic pour en choisir "
                             "plusieurs.", wraplength=1050).pack(anchor='w', padx=8, pady=(0, 8))
        self.relire()

    def relire(self):
        res = list(self.app.scan_res)
        self.info.configure(text='Lecture des defauts de %d calculateur(s)...' % len(res))
        self.app.run(lambda: self.app.read_all_dtcs(res), self._show)

    def _show(self, rows):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.rows = rows
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(rows):
            self.tree.insert('', 'end', iid=str(i), tags=(r['etat'],),
                             values=(r['calc'], r['code'], r['des'], r['type'], r['etat']))
        n = sum(1 for r in rows if r['code6'])
        pres = sum(1 for r in rows if r['etat'] == 'PRESENT')
        nc = len({r['scan']['tx'] for r in rows if r['code6']})
        self.info.configure(text='%d defaut(s) sur %d calculateur(s)  -  %d present(s), %d memorise(s)'
                                 % (n, nc, pres, n - pres))
        self.app._fill_scan()

    def _sel(self):
        return [self.rows[int(i)] for i in self.tree.selection()]

    def effacer_selection(self):
        sel = [r for r in self._sel() if r['code6']]
        if not sel:
            messagebox.showinfo('Effacer', 'Selectionne un ou plusieurs defauts (Ctrl + clic).', parent=self)
            return
        if not messagebox.askyesno('Effacer', 'Effacer ces %d defaut(s) ?\n\n%s' % (len(sel), '\n'.join(
                '%s  %s' % (r['code'], r['des'][:50]) for r in sel)), parent=self):
            return

        def job():
            refus = []
            for r in sel:
                s = r['scan']
                try:
                    self.app.diag.clear_dtc_addr(s['tx'], s['rx'], r['code6'], r['calc'])
                except ElmError as e:
                    refus.append(str(e))
            return refus

        def done(refus):
            if refus:
                messagebox.showwarning('Effacer', '\n\n'.join(dict.fromkeys(refus)), parent=self)
            self.relire()
        self.app.run(job, done)

    def effacer_calculateur(self):
        sel = self._sel()
        if not sel:
            messagebox.showinfo('Effacer', 'Selectionne une ligne du calculateur a effacer.', parent=self)
            return
        calcs = list({r['scan']['tx']: r for r in sel}.values())
        if not messagebox.askyesno('Effacer', 'Effacer TOUS les defauts de :\n  - %s ?' % '\n  - '.join(
                r['calc'] for r in calcs), parent=self):
            return
        self.app.run(lambda: [self.app.diag.clear_dtcs_addr(r['scan']['tx'], r['scan']['rx'], r['calc'])
                              for r in calcs], lambda x: self.relire())

    def effacer_tout(self):
        calcs = list({r['scan']['tx']: r for r in self.rows if r['code6']}.values())
        if not calcs:
            messagebox.showinfo('Effacer', 'Aucun defaut a effacer.', parent=self)
            return
        if not messagebox.askyesno('Effacer tout', 'Effacer les defauts de %d calculateur(s) ?\n\n'
                                   'Moteur coupe, contact mis.' % len(calcs), parent=self):
            return

        def job():
            for r in calcs:
                try:
                    self.app.diag.clear_dtcs_addr(r['scan']['tx'], r['scan']['rx'], r['calc'])
                except ElmError as e:
                    self.app.log('  %s : %s' % (r['calc'], e))
        self.app.run(job, lambda x: self.relire())

    def rapport(self):
        import datetime
        os.makedirs(dg.BACKUP_DIR, exist_ok=True)
        veh = self.app.vehicle()[0] or 'vehicule'
        p = filedialog.asksaveasfilename(parent=self, initialdir=dg.BACKUP_DIR, defaultextension='.txt',
                                         initialfile='defauts_%s_%s.txt' % (veh.replace(' ', '_'),
                                                                            datetime.datetime.now().strftime('%Y%m%d_%H%M')),
                                         filetypes=[('Texte', '*.txt')])
        if not p:
            return
        with open(p, 'w', encoding='utf-8') as f:
            f.write('Rapport de defauts - %s - %s\n%s\n\n' % (veh, datetime.datetime.now().strftime('%d/%m/%Y %H:%M'),
                                                                self.info.cget('text')))
            for r in self.rows:
                f.write('%-34s %-10s %-9s %s%s\n' % (r['calc'], r['code'], r['etat'], r['des'],
                                                     (' - ' + r['type']) if r['type'] else ''))
        messagebox.showinfo('Rapport', 'Rapport enregistre :\n%s' % p, parent=self)


def confirm_reset(names):
    return messagebox.askyesno('Reset', 'Redemarrer :\n  - %s\n\nMoteur COUPE, contact mis.\n'
                               'Les ecrans vont s\'eteindre et se rallumer (10 a 20 s). Continuer ?'
                               % '\n  - '.join(names))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Clio 5 Codeur')
        self.geometry('1000x700')
        self.minsize(820, 560)
        self.q = queue.Queue()
        self.busy = False
        self.link = None
        self.diag = None
        self.ecu = None
        self.db_files = []
        self.params = []
        self.values = {}
        self.settings = self._load_settings()
        # ancienne version : recettes.json -> profils/Clio 5.json
        old = os.path.join(HERE, 'recettes.json')
        if os.path.exists(old) and not os.path.exists(profile_path('Clio 5')):
            os.makedirs(PROFILES_DIR, exist_ok=True)
            os.replace(old, profile_path('Clio 5'))

        style = ttk.Style(self)
        style.configure('Big.TButton', font=('Segoe UI', 13, 'bold'), padding=12)
        style.configure('Head.TLabel', font=('Segoe UI', 11, 'bold'))

        top = ttk.Frame(self, padding=6)
        top.pack(fill='x')
        self.status = ttk.Label(top, text='Non connecte', style='Head.TLabel', foreground='#b00')
        self.status.pack(side='left')
        self.ecu_lbl = ttk.Label(top, text='  |  Aucun calculateur charge')
        self.ecu_lbl.pack(side='left')
        self.veh_lbl = ttk.Label(top, text='', style='Head.TLabel', foreground='#036')
        self.veh_lbl.pack(side='right')
        self.index = None

        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=6, pady=(0, 4))
        self.nb = nb
        self._tab_connexion(nb)
        self._tab_scan(nb)
        self._tab_assistant(nb)
        self._tab_calculateur(nb)
        self._tab_config(nb)
        self._tab_boutons(nb)
        self._tab_expert(nb)

        logf = ttk.LabelFrame(self, text='Journal', padding=4)
        logf.pack(fill='both', padx=6, pady=(0, 6))
        self.logbox = tk.Text(logf, height=8, font=('Consolas', 9))
        sb = ttk.Scrollbar(logf, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        self.logbox.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')

        self._show_vehicle()
        self.after(100, self._poll)
        if self.settings.get('base'):
            self._index(self.settings['base'])

    # ================= utilitaires =================
    def _load_settings(self):
        try:
            with open(SETTINGS, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_settings(self):
        with open(SETTINGS, 'w', encoding='utf-8') as f:
            json.dump(self.settings, f, indent=1)

    def log(self, msg):
        self.q.put(('log', msg))

    def _poll(self):
        try:
            while True:
                kind, arg = self.q.get_nowait()
                if kind == 'log':
                    self.logbox.insert('end', str(arg) + '\n')
                    self.logbox.see('end')
                    try:
                        with open(os.path.join(HERE, 'journal.txt'), 'a', encoding='utf-8') as f:
                            f.write(str(arg) + '\n')
                    except Exception:
                        pass
                elif kind == 'call':
                    arg()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def ui(self, fn):
        self.q.put(('call', fn))

    def run(self, fn, done=None):
        """Lance une operation sans bloquer la fenetre."""
        if self.busy:
            messagebox.showinfo('Patience', 'Une operation est deja en cours.')
            return
        self.busy = True
        self.config(cursor='watch')

        def worker():
            res, err = None, None
            try:
                res = fn()
            except Exception as e:  # noqa
                err = e
                self.log('ERREUR : %s' % e)

            def fin():
                self.busy = False
                self.config(cursor='')
                if err is not None:
                    messagebox.showerror('Erreur', str(err))
                elif done:
                    done(res)
            self.ui(fin)
        threading.Thread(target=worker, daemon=True).start()

    def need_link(self):
        if self.diag is None:
            messagebox.showwarning('Pas connecte', "Connecte d'abord l'interface (onglet Connexion).")
            return False
        return True

    def need_ecu(self):
        if not self.need_link():
            return False
        if self.ecu is None:
            messagebox.showwarning('Pas de calculateur', "Charge d'abord un calculateur (onglet Calculateur).")
            return False
        return True

    # ================= onglet connexion =================
    def _tab_connexion(self, nb):
        f = ttk.Frame(nb, padding=12)
        nb.add(f, text='1. Connexion')
        ttk.Label(f, text='Interface OBD', style='Head.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Label(f, text='Port COM :').grid(row=1, column=0, sticky='w', pady=4)
        self.port_cb = ttk.Combobox(f, width=45, values=list_ports())
        self.port_cb.grid(row=1, column=1, sticky='w')
        if self.settings.get('port'):
            self.port_cb.set(self.settings['port'])
        ttk.Button(f, text='Actualiser', command=lambda: self.port_cb.configure(values=list_ports())) \
            .grid(row=1, column=2, padx=4)
        ttk.Label(f, text='Vitesse :').grid(row=2, column=0, sticky='w')
        self.baud_cb = ttk.Combobox(f, width=12, values=['Auto', '38400', '115200', '9600', '230400', '500000'])
        self.baud_cb.set(self.settings.get('baud', 'Auto'))
        self.baud_cb.grid(row=2, column=1, sticky='w')
        self.sim = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text='Mode simulation (test sans voiture)', variable=self.sim) \
            .grid(row=3, column=1, sticky='w', pady=4)
        ttk.Button(f, text='Connecter', style='Big.TButton', command=self.connect) \
            .grid(row=4, column=1, sticky='w', pady=8)

        ttk.Separator(f).grid(row=5, column=0, columnspan=3, sticky='ew', pady=12)
        ttk.Label(f, text='Base calculateurs (dossier ecus / ddtecus de PyRen ou DDT2000)',
                  style='Head.TLabel').grid(row=6, column=0, columnspan=3, sticky='w')
        self.base_lbl = ttk.Label(f, text=self.settings.get('base', 'aucun dossier choisi'))
        self.base_lbl.grid(row=7, column=0, columnspan=2, sticky='w', pady=4)
        ttk.Button(f, text='Choisir le dossier...', command=self.choose_base).grid(row=7, column=2)
        ttk.Button(f, text='Analyser un fichier...', command=self.analyse_file).grid(row=7, column=3, padx=4)

        ttk.Label(f, foreground='#555', justify='left', text=(
            "Conseils :\n"
            " - Contact mis, moteur coupe, batterie en charge (chargeur/maintien de charge) pendant le codage.\n"
            " - Une interface OBDLink ou ELM327 de bonne qualite (pas de clone 'v2.1' bas de gamme).\n"
            " - Chaque ecriture est precedee d'une sauvegarde automatique (dossier 'sauvegardes').")) \
            .grid(row=8, column=0, columnspan=3, sticky='w', pady=16)

    def connect(self):
        port, baud, sim = self.port_cb.get(), self.baud_cb.get(), self.sim.get()
        if not sim and not port:
            messagebox.showwarning('Port', 'Choisis le port COM de ton interface.')
            return
        self.settings.update(port=port, baud=baud)
        self._save_settings()
        if self.link:
            self.link.close()

        def job():
            return FakeElm(self.log) if sim else Elm(port, 0 if baud == 'Auto' else baud, self.log, self.settings.get('baud_ok'))

        def done(link):
            self.link = link
            if getattr(link, 'baud', None) and self.settings.get('baud_ok') != link.baud:
                self.settings['baud_ok'] = link.baud  # essayee en premier la prochaine fois
                self._save_settings()
            self.diag = dg.Diag(link, self.log)
            self.status.configure(text='Connecte (%s)' % ('SIMULATION' if sim else port.split(' - ')[0]),
                                  foreground='#070')
        self.run(job, done)

    def choose_base(self):
        d = filedialog.askdirectory(title='Dossier de la base calculateurs')
        if d:
            self.settings['base'] = d
            self._save_settings()
            self._index(d)

    def analyse_file(self):
        p = filedialog.askopenfilename(title='Fichier a analyser (pack .json)',
                                       filetypes=[('JSON', '*.json'), ('Tous', '*.*')])
        if not p:
            return
        self.log('Analyse de %s (%d Ko)...' % (p, os.path.getsize(p) // 1024))
        self.run(lambda: describe_json(p), lambda txt: [self.log(l) for l in txt.split('\n')])

    _index_lock = threading.Lock()

    def get_index(self):
        """Index de la base : construit une seule fois (attend l'indexation en cours au lieu de la refaire)."""
        with self._index_lock:
            files = self.db_files
            if self.index is not None and getattr(self, '_index_files', None) is files:
                return self.index
            t0 = time.time()
            idx = sc.build_index(files, os.path.join(HERE, 'index_base.json'), self.log)
            self.log('Index de la base pret (%d fichiers, %.0f s)' % (len(idx), time.time() - t0))
            self.index, self._index_files = idx, files
            return idx

    def _index(self, d):
        self.base_lbl.configure(text=d)

        def done(files):
            self.db_files = files
            self.index = None

            def bg():  # index (codes projet, identifiants) construit en arriere-plan
                try:
                    self.get_index()
                except Exception as e:  # noqa
                    self.log('Indexation : %s' % e)
                    return
                self.ui(self.filter_files)
            threading.Thread(target=bg, daemon=True).start()
            nz = sum(1 for x in files if '::' in x)
            self.log('Base : %d fichiers calculateurs trouves dans %s%s'
                     % (len(files), d, (' (dont %d dans des .zip)' % nz) if nz else ''))
            if len(files) < 50:
                messagebox.showwarning('Base', (
                    "Seulement %d fichier(s) trouve(s) dans :\n%s\n\n"
                    "Ce n'est sans doute pas le bon dossier. Il faut celui qui contient des centaines "
                    "de fichiers calculateurs .xml (souvent un dossier 'ecus'), ou une archive "
                    "comme ecu.zip / DDT2000data.zip.") % (len(files), d))
            self.filter_files()
        self.run(lambda: index_database(d), done)

    # ================= onglet scan =================
    def _tab_scan(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text='2. Scan')
        row = ttk.Frame(f)
        row.pack(fill='x')
        ttk.Button(row, text='SCANNER LES CALCULATEURS', style='Big.TButton', command=self.do_scan) \
            .pack(side='left')
        ttk.Button(row, text='Arreter', command=lambda: setattr(self, '_stop', True)).pack(side='left', padx=6)
        ttk.Button(row, text='Lire les defauts', command=self.scan_dtcs).pack(side='left', padx=6)
        ttk.Button(row, text='Charger le calculateur selectionne', command=self.scan_load).pack(side='left', padx=6)
        ttk.Button(row, text='RESET calculateur(s) selectionne(s)', command=self.scan_reset).pack(side='left', padx=6)
        self.only_proj = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text='Seulement les calculateurs du projet du vehicule choisi (ex : XJA Clio 5, XJI Sandero 3)',
                        variable=self.only_proj, command=self.filter_files).pack(anchor='w', pady=(6, 0))
        ttk.Label(f, foreground='#555', text=(
            "Interroge toutes les adresses connues de ta base et retrouve le bon fichier pour chaque calculateur. "
            "Duree : 1 a 3 min (+ indexation de la base la premiere fois). Double-clic = charger.\n"
            "Vert = version exacte trouvee, orange = version proche, rouge = seulement la meme adresse "
            "(verifie le fichier avec PyRen)."), wraplength=940, justify='left') \
            .pack(fill='x', pady=4)
        cols = (('des', 'Designation', 190), ('nom', 'Calculateur', 150), ('adr', 'TX/RX', 80), ('four', 'Fournisseur', 120),
                ('log', 'Logiciel / version', 140), ('fic', 'Fichier de la base', 220),
                ('corr', 'Correspond.', 80), ('def', 'Defauts', 60))
        tf = ttk.Frame(f)
        tf.pack(fill='both', expand=True)
        self.scan_tree = ttk.Treeview(tf, columns=[c[0] for c in cols], show='headings')
        for c, t, w in cols:
            self.scan_tree.heading(c, text=t)
            self.scan_tree.column(c, width=w)
        sb = ttk.Scrollbar(tf, command=self.scan_tree.yview)
        self.scan_tree.configure(yscrollcommand=sb.set)
        self.scan_tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.scan_tree.bind('<Double-Button-1>', lambda e: self.scan_load())
        self.scan_tree.tag_configure('exact', foreground='#070')
        self.scan_tree.tag_configure('proche', foreground='#a60')
        self.scan_tree.tag_configure('adresse', foreground='#b00')
        self.scan_res = []
        self._stop = False

    def _fill_scan(self):
        self.scan_tree.delete(*self.scan_tree.get_children())
        for i, r in enumerate(self.scan_res):
            self.scan_tree.insert('', 'end', iid=str(i), tags=(r['correspondance'],), values=(
                r.get('designation') or sc.designation(r['nom'], r['fichier'], r['tx']),
                r['nom'], '%s/%s' % (r['tx'], r['rx']), r['fournisseur'],
                '%s %s' % (r['logiciel'], r['version']), r['fichier'] or '(aucun)',
                r['correspondance'], r.get('defauts', '')))

    def do_scan(self):
        if not self.need_link():
            return
        if not self.db_files:
            messagebox.showwarning('Base', "Choisis d'abord le dossier de la base (onglet Connexion).")
            return
        self._stop = False

        def job():
            idx = self.get_index()
            proj = self.vehicle()[1] if self.only_proj.get() else ''
            return sc.scan(self.link, idx, self.log, lambda: self._stop, proj)

        def done(res):
            self.scan_res = res
            self._fill_scan()
            stamp = __import__('datetime').datetime.now().strftime('%Y%m%d_%H%M%S')
            os.makedirs(dg.BACKUP_DIR, exist_ok=True)
            p = os.path.join(dg.BACKUP_DIR, 'scan_%s.json' % stamp)
            with open(p, 'w', encoding='utf-8') as fh:
                json.dump(res, fh, indent=1, ensure_ascii=False)
            self.log('Resultat du scan enregistre : %s' % p)
        self.run(job, done)

    def scan_load(self):
        sel = self.scan_tree.selection()
        if not sel:
            messagebox.showinfo('Scan', 'Selectionne un calculateur dans la liste.')
            return
        r = self.scan_res[int(sel[0])]
        if not r['fichier']:
            messagebox.showwarning('Scan', "Aucun fichier de la base ne correspond a ce calculateur.")
            return
        if r['correspondance'] != 'exact' and len(r['fichiers']) > 1:
            self.log('Correspondance "%s" : fichiers possibles pour %s : %s'
                     % (r['correspondance'], r['nom'], ', '.join(r['fichiers'])))
        self.search.set(r['fichier'])
        self.load_path(self.find_file(r['fichier']))
        self.nb.select(self.tab_calc)

    def scan_reset(self):
        """Redemarre les calculateurs choisis (ex : tableau de bord + multimedia) sans couper le contact."""
        if not self.need_link():
            return
        sel = self.scan_tree.selection()
        if not sel:
            messagebox.showinfo('Reset', 'Selectionne un ou plusieurs calculateurs dans la liste '
                                '(Ctrl + clic pour en prendre plusieurs, ex : tableau de bord + multimedia).')
            return
        rows = [self.scan_res[int(i)] for i in sel]
        if not confirm_reset([r['nom'] for r in rows]):
            return

        def job():
            for r in rows:
                try:
                    self.diag.reset_addr(r['tx'], r['rx'], r['nom'])
                except ElmError as e:
                    self.log('  %s' % e)
        self.run(job, lambda x: messagebox.showinfo('Reset', 'Reset envoye. Attends 10 a 20 s que les ecrans redemarrent.'))

    def scan_dtcs(self):
        """Lit les defauts de tous les calculateurs du scan et ouvre la fenetre des defauts."""
        if not self.need_link():
            return
        if not self.scan_res:
            messagebox.showinfo('Defauts', "Fais d'abord un scan : la lecture des defauts se fait sur "
                                           "les calculateurs trouves.")
            return
        if getattr(self, 'dtc_win', None) is not None and self.dtc_win.winfo_exists():
            self.dtc_win.lift()
            self.dtc_win.relire()
            return
        self.dtc_win = DtcWindow(self)

    def read_all_dtcs(self, rows_scan):
        """(travail en arriere-plan) -> liste de lignes pour la fenetre des defauts."""
        out = []
        for r in rows_scan:
            des = r.get('designation') or sc.designation(r['nom'], r['fichier'], r['tx'])
            names = {}
            path = self.find_file(r['fichier']) if r['fichier'] else None
            if path:
                try:
                    if path not in self.as_ecus:
                        self.as_ecus[path] = Ecu(path)
                    names = self.as_ecus[path].dtc_names
                except Exception:  # noqa
                    pass
            base = {'scan': r, 'calc': '%s  (%s)' % (des, r['tx'])}
            try:
                lst = self.diag.read_dtcs_addr(r['tx'], r['rx'])
            except ElmError as e:
                r['defauts'] = '?'
                out.append(dict(base, code6='', code='', des='Lecture impossible : %s' % e, type='', etat='?'))
                continue
            r['defauts'] = str(len(lst))
            if not lst:
                out.append(dict(base, code6='', code='', des='Aucun defaut', type='', etat='OK'))
            for code6, st in lst:
                row = dict(base, code6=code6, code=dtc.code_text(code6), des=dtc.designation(code6, names),
                           type=dtc.type_panne(code6), etat=dtc.etat(st))
                out.append(row)
                self.log('  %s : %s %s - %s (%s)' % (des, row['code'], row['des'], row['type'], row['etat']))
        return out

    # ================= onglet assistant de codage =================
    def _tab_assistant(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text='3. Assistant codage')
        self.tab_assist = f
        self.as_target = None
        try:
            self.as_types, self.as_codages = asst.load_catalog()
        except Exception as e:  # noqa
            self.as_types, self.as_codages = {}, []
            self.log('codages.json illisible : %s' % e)
        left = ttk.Frame(f)
        left.pack(side='left', fill='y')
        ttk.Label(left, text='Codage a faire :', style='Head.TLabel').pack(anchor='w')
        self.as_lb = tk.Listbox(left, width=36, height=14, exportselection=False)
        for c in self.as_codages:
            self.as_lb.insert('end', c['nom'])
        self.as_lb.pack(fill='y', expand=True, pady=4)
        self.as_lb.bind('<<ListboxSelect>>', lambda e: self.as_select())

        right = ttk.Frame(f, padding=(10, 0))
        right.pack(side='left', fill='both', expand=True)
        self.as_info = ttk.Label(right, text="1. Fais un scan (onglet 2).  2. Choisis un codage a gauche.  "
                                             "3. 'Chercher les parametres'.", wraplength=540, justify='left')
        self.as_info.pack(fill='x')
        row = ttk.Frame(right)
        row.pack(fill='x', pady=6)
        ttk.Button(row, text='Chercher les parametres', command=self.as_search).pack(side='left')
        ttk.Button(row, text='Lire les valeurs', command=self.as_read).pack(side='left', padx=6)
        ttk.Button(row, text='Sauvegarder', command=self.as_backup).pack(side='left')
        ttk.Label(row, text='  Filtrer :').pack(side='left')
        self.as_filter = tk.StringVar()
        self.as_filter.trace_add('write', lambda *a: self._as_fill())
        ttk.Entry(row, textvariable=self.as_filter, width=16).pack(side='left', padx=2)
        tf = ttk.Frame(right)
        tf.pack(fill='both', expand=True)
        self.as_tree = ttk.Treeview(tf, columns=('calc', 'param', 'val'), show='headings')
        for c, t, w in (('calc', 'Calculateur', 150), ('param', 'Parametre', 260), ('val', 'Valeur actuelle', 110)):
            self.as_tree.heading(c, text=t)
            self.as_tree.column(c, width=w)
        sb = ttk.Scrollbar(tf, command=self.as_tree.yview)
        self.as_tree.configure(yscrollcommand=sb.set)
        self.as_tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.as_tree.bind('<<TreeviewSelect>>', lambda e: self.as_pick())
        ed = ttk.Frame(right)
        ed.pack(fill='x', pady=4)
        ttk.Label(ed, text='Nouvelle valeur :').pack(side='left')
        self.as_val = ttk.Combobox(ed, width=22)
        self.as_val.pack(side='left', padx=4)
        ttk.Button(ed, text='ECRIRE', command=self.as_write).pack(side='left', padx=4)
        ttk.Button(ed, text='Ajouter au bouton', command=self.as_add).pack(side='left', padx=4)
        self.as_rows = []
        self.as_ecus = {}

    def as_codage(self):
        sel = self.as_lb.curselection()
        return self.as_codages[sel[0]] if sel else None

    def as_select(self):
        c = self.as_codage()
        self.as_target = None
        if not c:
            return
        self.as_info.configure(text='%s\nCalculateurs a modifier : %s\nBouton rapide : %s' % (
            c.get('conseil', ''), ', '.join(c.get('calculateurs', [])), c.get('bouton', '')))
        self.as_rows = []
        self.as_tree.delete(*self.as_tree.get_children())

    def _as_fill(self):
        self.as_tree.delete(*self.as_tree.get_children())
        filt = self.as_filter.get() if hasattr(self, 'as_filter') else ''
        for i, r in enumerate(self.as_rows):
            if filt and not matches(r['param'], filt):
                continue
            self.as_tree.insert('', 'end', iid=str(i), values=(
                '%s (%s)' % (r['type'], r['ecu'].name or r['ecu'].filename), r['param'], r.get('val', '')))

    def as_search(self):
        c = self.as_codage()
        if not c:
            messagebox.showinfo('Assistant', 'Choisis un codage dans la liste.')
            return
        if not self.scan_res:
            messagebox.showinfo('Assistant', "Fais d'abord un scan (onglet 2. Scan) : l'assistant cherche "
                                             "dans les calculateurs presents sur la voiture.")
            return

        def job():
            targets, missing = asst.find_targets(c, self.as_types, self.scan_res)
            rows, faits = [], set()
            for typ, r in targets:
                path = self.find_file(r['fichier'])
                if not path or path in faits:
                    continue
                faits.add(path)
                if path not in self.as_ecus:
                    self.as_ecus[path] = Ecu(path)
                ecu = self.as_ecus[path]
                ps = asst.collect_params(c, ecu)
                self.log('  %s (%s) : %d parametre(s)' % (typ, ecu.filename, len(ps)))
                rows += [{'type': typ, 'ecu': ecu, 'param': p[0], 'item': p} for p in ps]
            for m in missing:
                self.log('  %s : aucun calculateur de ce type dans le scan' % m)
            return rows

        def done(rows):
            self.as_rows = rows
            self._as_fill()
            self.log('Assistant "%s" : %d parametre(s) trouve(s)' % (c['nom'], len(rows)))
            if not rows:
                messagebox.showinfo('Assistant', "Aucun parametre trouve. Ce vehicule n'a peut-etre pas "
                                                 "cette option, ou les noms sont differents : cherche a la main "
                                                 "dans l'onglet Configuration.")
        self.run(job, done)

    def as_read(self):
        if not self.need_link() or not self.as_rows:
            return

        def job():
            by_ecu = {}
            for r in self.as_rows:
                by_ecu.setdefault(id(r['ecu']), (r['ecu'], []))[1].append(r)
            for ecu, rows in by_ecu.values():
                vals = self.diag.read_params(ecu, [r['item'] for r in rows])
                for r in rows:
                    r['val'] = vals.get(r['param'], '')
        self.run(job, lambda x: self._as_fill())

    def as_backup(self):
        if not self.need_link() or not self.as_rows:
            return
        ecus = list({id(r['ecu']): r['ecu'] for r in self.as_rows}.values())
        self.run(lambda: [self.diag.backup(e, 'assistant') for e in ecus],
                 lambda p: messagebox.showinfo('Sauvegarde', '%d calculateur(s) sauvegarde(s) :\n%s'
                                               % (len(p), '\n'.join(p))))

    def as_pick(self):
        sel = self.as_tree.selection()
        if not sel:
            return
        r = self.as_rows[int(sel[0])]
        d = r['ecu'].data[r['param']]
        if d.lists:
            self.as_val.configure(values=[d.lists[k] for k in sorted(d.lists)], state='readonly')
        else:
            self.as_val.configure(values=[], state='normal')
        self.as_val.set('')

    def as_write(self):
        sel = self.as_tree.selection()
        if not sel or not self.need_link():
            return
        r, val = self.as_rows[int(sel[0])], self.as_val.get()
        if val == '':
            messagebox.showinfo('Valeur', 'Choisis une valeur.')
            return
        if not messagebox.askyesno('Confirmer', 'Ecrire dans %s :\n\n%s = %s\n\n(sauvegarde automatique avant)'
                                   % (r['ecu'].name, r['param'], val)):
            return

        def done(res):
            r['val'] = res[1]
            self._as_fill()
            messagebox.showinfo('OK', '%s\navant : %s\napres : %s' % (r['param'], res[0], res[1]))
        self.run(lambda: self.diag.write_param(r['ecu'], r['param'], val), done)

    def as_add(self):
        sel, c = self.as_tree.selection(), self.as_codage()
        if not sel or not c or self.as_val.get() == '':
            messagebox.showinfo('Bouton', 'Selectionne un parametre ET une valeur.')
            return
        r = self.as_rows[int(sel[0])]
        prof = self.profile_cb.get() or 'Clio 5'
        recipes = dg.load_recipes(profile_path(prof))
        nom = self.as_target or c.get('bouton') or c['nom']
        b = next((x for x in recipes if x['nom'] == nom), None)
        if b is None:
            b = {'nom': nom, 'description': c.get('conseil', ''), 'etapes': []}
            recipes.append(b)
        b['etapes'] = [st for st in b['etapes'] if st.get('parametre') and not (
            st['fichier'] == r['ecu'].filename and st['parametre'] == r['param'])]
        b['etapes'].append({'fichier': r['ecu'].filename, 'parametre': r['param'], 'valeur': self.as_val.get()})
        dg.save_recipes(profile_path(prof), recipes)
        self.log('Bouton "%s" (%s) : %s = %s  [%d etape(s)]'
                 % (nom, prof, r['param'], self.as_val.get(), len(b['etapes'])))
        self.fill_buttons()

    # ================= onglet calculateur =================
    def _tab_calculateur(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text='4. Calculateur')
        self.tab_calc = f
        left = ttk.Frame(f)
        left.pack(side='left', fill='both', expand=True)
        row = ttk.Frame(left)
        row.pack(fill='x')
        ttk.Label(row, text='Rechercher :').pack(side='left')
        self.search = tk.StringVar()
        self.search.trace_add('write', lambda *a: self.filter_files())
        ttk.Entry(row, textvariable=self.search, width=40).pack(side='left', padx=4)
        ttk.Label(left, foreground='#555',
                  text="Tape une partie du nom du fichier (ex : TDB, UCH, BCM, MULTIMEDIA, UPA...). "
                       "Plusieurs mots possibles avec | (ex : UPA|PARK). "
                       "Prends le meme fichier que celui utilise par PyRen pour ta voiture.") \
            .pack(fill='x', pady=4)
        lf = ttk.Frame(left)
        lf.pack(fill='both', expand=True)
        self.files_lb = tk.Listbox(lf, font=('Consolas', 9))
        sb = ttk.Scrollbar(lf, command=self.files_lb.yview)
        self.files_lb.configure(yscrollcommand=sb.set)
        self.files_lb.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.files_lb.bind('<Double-Button-1>', lambda e: self.load_ecu())

        right = ttk.Frame(f, padding=(12, 0))
        right.pack(side='right', fill='y')
        for txt, cmd in (('Charger ce calculateur', self.load_ecu),
                         ('Lire les defauts', self.read_dtcs),
                         ('Effacer les defauts', self.clear_dtcs),
                         ('RESET (redemarrer ce calculateur)', self.reset_ecu),
                         ('Sauvegarder toute la config', self.backup),
                         ('Restaurer une sauvegarde...', self.restore)):
            ttk.Button(right, text=txt, command=cmd, width=30).pack(pady=4)
        self.dtc_tree = ttk.Treeview(right, columns=('code', 'etat'), show='headings', height=12)
        self.dtc_tree.heading('code', text='Defaut')
        self.dtc_tree.heading('etat', text='Etat')
        self.dtc_tree.column('code', width=130)
        self.dtc_tree.column('etat', width=100)
        self.dtc_tree.pack(pady=8, fill='y', expand=True)

    def filter_files(self):
        s = self.search.get() if hasattr(self, 'search') else ''
        self.files_lb.delete(0, 'end')
        files = self.db_files
        proj = self.vehicle()[1] if hasattr(self, 'profile_cb') and self.only_proj.get() else ''
        if proj and self.index:
            keep = sc.filter_index(self.index, proj, lambda m: None)
            files = [p for p in files if p in keep]
        self._shown = [p for p in files if matches(short_name(p), s)][:3000]
        for p in self._shown:
            self.files_lb.insert('end', short_name(p))

    def load_ecu(self):
        sel = self.files_lb.curselection()
        if not sel:
            messagebox.showinfo('Choix', 'Selectionne un fichier dans la liste.')
            return
        self.load_path(self._shown[sel[0]])

    def load_path(self, path):
        def done(ecu):
            self.ecu = ecu
            self.params = ecu.config_params()
            self.values = {}
            self.ecu_lbl.configure(text='  |  %s  (%s  TX %s / RX %s)  -  %d parametres modifiables'
                                   % (ecu.name, ecu.filename, ecu.tx, ecu.rx, len(self.params)))
            self.log('Calculateur charge : %s - %d parametres modifiables' % (ecu.name, len(self.params)))
            self.fill_params()
        self.run(lambda: Ecu(path), done)

    def find_file(self, name):
        for p in self.db_files:
            if short_name(p).lower() == name.lower():
                return p
        return None

    def read_dtcs(self):
        if not self.need_ecu():
            return

        def done(dtcs):
            self.dtc_tree.delete(*self.dtc_tree.get_children())
            for txt, raw, etat, st in dtcs:
                self.dtc_tree.insert('', 'end', values=(txt, etat))
            self.log('%d defaut(s) sur %s' % (len(dtcs), self.ecu.name))
            for txt, raw, etat, st in dtcs:
                self.log('   %s  (brut %s, statut %s) %s' % (txt, raw, st, etat))
        self.run(lambda: self.diag.read_dtcs(self.ecu), done)

    def clear_dtcs(self):
        if self.need_ecu() and messagebox.askyesno('Effacer', 'Effacer les defauts de %s ?' % self.ecu.name):
            self.run(lambda: self.diag.clear_dtcs(self.ecu), lambda r: self.read_dtcs())

    def reset_ecu(self):
        if self.need_ecu() and confirm_reset([self.ecu.name]):
            self.run(lambda: self.diag.reset(self.ecu),
                     lambda r: messagebox.showinfo('Reset', 'Reset envoye a %s. Attends 10 a 20 s.' % self.ecu.name))

    def backup(self):
        if self.need_ecu():
            self.run(lambda: self.diag.backup(self.ecu),
                     lambda p: messagebox.showinfo('Sauvegarde', 'Sauvegarde enregistree :\n%s' % p))

    def restore(self):
        if not self.need_ecu():
            return
        p = filedialog.askopenfilename(initialdir=dg.BACKUP_DIR, filetypes=[('Sauvegarde', '*.json')])
        if p and messagebox.askyesno('Restaurer', 'Reecrire toute la configuration de %s depuis :\n%s ?'
                                     % (self.ecu.name, os.path.basename(p))):
            self.run(lambda: self.diag.restore(self.ecu, p),
                     lambda n: messagebox.showinfo('Restauration', '%d bloc(s) restaure(s).' % n))

    # ================= onglet configuration =================
    def _tab_config(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text='5. Configuration')
        row = ttk.Frame(f)
        row.pack(fill='x')
        ttk.Label(row, text='Filtre :').pack(side='left')
        self.pfilter = tk.StringVar()
        self.pfilter.trace_add('write', lambda *a: self.fill_params())
        ttk.Entry(row, textvariable=self.pfilter, width=35).pack(side='left', padx=4)
        ttk.Button(row, text='Lire les valeurs actuelles', command=self.read_values).pack(side='left', padx=8)
        ttk.Button(row, text='Aide au stationnement', command=lambda: self.pfilter.set(PARKING_KEYWORDS)) \
            .pack(side='left', padx=2)
        ttk.Button(row, text='Angle mort', command=lambda: self.pfilter.set(BLINDSPOT_KEYWORDS)) \
            .pack(side='left', padx=2)
        ttk.Button(row, text='Eclairage ambiance', command=lambda: self.pfilter.set(AMBIENT_KEYWORDS)) \
            .pack(side='left', padx=2)
        ttk.Button(row, text='CarPlay / Android Auto', command=lambda: self.pfilter.set(CARPLAY_KEYWORDS)) \
            .pack(side='left', padx=2)
        ttk.Button(row, text='Ecran / afficheur', command=lambda: self.pfilter.set('ecran|afficheur|display|pouce|inch')) \
            .pack(side='left', padx=2)
        ttk.Button(row, text='Tout', command=lambda: self.pfilter.set('')).pack(side='left', padx=2)

        tf = ttk.Frame(f)
        tf.pack(fill='both', expand=True, pady=6)
        self.ptree = ttk.Treeview(tf, columns=('param', 'valeur', 'bloc'), show='headings')
        for c, t, w in (('param', 'Parametre', 420), ('valeur', 'Valeur actuelle', 260), ('bloc', 'Bloc', 160)):
            self.ptree.heading(c, text=t)
            self.ptree.column(c, width=w)
        sb = ttk.Scrollbar(tf, command=self.ptree.yview)
        self.ptree.configure(yscrollcommand=sb.set)
        self.ptree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.ptree.bind('<<TreeviewSelect>>', lambda e: self.on_param())

        ed = ttk.Frame(f)
        ed.pack(fill='x')
        self.sel_lbl = ttk.Label(ed, text='Selectionne un parametre', style='Head.TLabel')
        self.sel_lbl.grid(row=0, column=0, columnspan=4, sticky='w')
        ttk.Label(ed, text='Nouvelle valeur :').grid(row=1, column=0, sticky='w', pady=4)
        self.val_cb = ttk.Combobox(ed, width=45)
        self.val_cb.grid(row=1, column=1, sticky='w')
        ttk.Button(ed, text='ECRIRE', command=self.write_value).grid(row=1, column=2, padx=6)
        ttk.Button(ed, text='Ajouter a un bouton rapide...', command=self.add_to_button).grid(row=1, column=3)

    def fill_params(self):
        if not hasattr(self, 'ptree'):
            return
        self.ptree.delete(*self.ptree.get_children())
        s = self.pfilter.get()
        for pname, w, rd in self.params:
            if matches(pname, s):
                self.ptree.insert('', 'end', iid=pname, values=(pname, self.values.get(pname, ''), w.sentbytes))

    def read_values(self):
        if not self.need_ecu():
            return
        s = self.pfilter.get()
        sel = [p for p in self.params if matches(p[0], s)]

        def done(vals):
            self.values.update(vals)
            self.fill_params()
            self.log('%d valeurs lues' % len(vals))
        self.run(lambda: self.diag.read_params(self.ecu, sel), done)

    def on_param(self):
        sel = self.ptree.selection()
        if not sel or self.ecu is None:
            return
        d = self.ecu.data[sel[0]]
        self.sel_lbl.configure(text='%s   (actuel : %s)' % (sel[0], self.values.get(sel[0], 'non lu')))
        if d.lists:
            self.val_cb.configure(values=[d.lists[k] for k in sorted(d.lists)], state='readonly')
        else:
            self.val_cb.configure(values=[], state='normal')
        self.val_cb.set('')

    def write_value(self):
        sel = self.ptree.selection()
        if not sel or not self.need_ecu():
            return
        pname, val = sel[0], self.val_cb.get()
        if val == '':
            messagebox.showinfo('Valeur', 'Choisis une valeur.')
            return
        if not messagebox.askyesno('Confirmer', 'Ecrire dans %s :\n\n%s = %s\n\n(sauvegarde automatique avant)'
                                   % (self.ecu.name, pname, val)):
            return

        def done(r):
            old, new = r
            self.values[pname] = new
            self.fill_params()
            messagebox.showinfo('OK', '%s\navant : %s\napres : %s' % (pname, old, new))
        self.run(lambda: self.diag.write_param(self.ecu, pname, val), done)

    def add_to_button(self):
        sel = self.ptree.selection()
        if not sel or self.ecu is None or self.val_cb.get() == '':
            messagebox.showinfo('Bouton', 'Selectionne un parametre ET une valeur.')
            return
        prof = self.profile_cb.get() or 'Clio 5'
        recipes = dg.load_recipes(profile_path(prof))
        names = [r['nom'] for r in recipes]
        win = tk.Toplevel(self)
        win.title('Ajouter au bouton')
        ttk.Label(win, text='Vehicule : %s  (change-le dans l\'onglet Boutons rapides)' % prof).pack(padx=10, pady=6)
        ttk.Label(win, text='Nom du bouton (existant ou nouveau) :').pack(padx=10, pady=6)
        cb = ttk.Combobox(win, values=names, width=40)
        cb.pack(padx=10)

        def ok():
            nom = cb.get().strip()
            if not nom:
                return
            r = next((x for x in recipes if x['nom'] == nom), None)
            if r is None:
                r = {'nom': nom, 'description': '', 'etapes': []}
                recipes.append(r)
            r['etapes'] = [s for s in r['etapes'] if s.get('parametre')]  # retire les exemples vides
            r['etapes'].append({'fichier': self.ecu.filename, 'parametre': sel[0], 'valeur': self.val_cb.get()})
            dg.save_recipes(profile_path(prof), recipes)
            self.log('Etape ajoutee au bouton "%s"' % nom)
            win.destroy()
            self.fill_buttons()
        ttk.Button(win, text='Ajouter', command=ok).pack(pady=10)

    # ================= onglet boutons rapides =================
    def _tab_boutons(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text='6. Boutons rapides')
        top = ttk.Frame(f)
        top.pack(fill='x')
        ttk.Label(top, text='Vehicule :', style='Head.TLabel').pack(side='left')
        self.profile_cb = ttk.Combobox(top, values=list_profiles(), width=28, state='readonly')
        self.profile_cb.pack(side='left', padx=6)
        prof = self.settings.get('profil')
        self.profile_cb.set(prof if prof in list_profiles() else (list_profiles() or [''])[0])
        self.profile_cb.bind('<<ComboboxSelected>>', lambda e: self._profile_changed())
        ttk.Label(top, text='  Code projet :').pack(side='left')
        self.proj_var = tk.StringVar()
        pe = ttk.Entry(top, textvariable=self.proj_var, width=6)
        pe.pack(side='left')
        pe.bind('<Return>', lambda e: self.save_projet())
        ttk.Button(top, text='OK', width=3, command=self.save_projet).pack(side='left', padx=2)
        ttk.Button(top, text='Nouveau vehicule...', command=self.new_profile).pack(side='left', padx=4)
        self.clear_after = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text='Effacer les defauts apres codage', variable=self.clear_after).pack(side='left')
        self.reset_after = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text='Reset des calculateurs apres codage', variable=self.reset_after).pack(side='left', padx=6)
        ttk.Button(top, text='Recharger', command=self.fill_buttons).pack(side='right')
        self.btn_frame = ttk.Frame(f)
        self.btn_frame.pack(fill='both', expand=True, pady=8)
        self.fill_buttons()

    # ================= onglet expert (UDS brut) =================
    def _tab_expert(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text='7. Expert (UDS)')
        ttk.Label(f, style='Head.TLabel', foreground='#900',
                  text="Commandes UDS directes par adresse - pour les calculateurs absents de la base "
                       "(ex : aide au stationnement 74E/76E).").pack(fill='x')
        ttk.Label(f, foreground='#555', justify='left',
                  text="A reserver a ceux qui savent lire une trame. Les ecritures (service 2E) changent la config du "
                       "calculateur : une lecture du meme DID est faite et journalisee avant chaque ecriture.\n"
                       "Rappel : si tu passes par la prise OBD, le gateway peut bloquer l'ecriture (reponse vide). "
                       "Branche-toi en direct sur le bus du calculateur pour ecrire.").pack(fill='x', pady=(2, 8))

        row = ttk.Frame(f)
        row.pack(fill='x', pady=2)
        ttk.Label(row, text='Adresse   TX :').pack(side='left')
        self.xp_tx = tk.StringVar(value='74E')
        ttk.Entry(row, textvariable=self.xp_tx, width=6).pack(side='left', padx=(2, 8))
        ttk.Label(row, text='RX :').pack(side='left')
        self.xp_rx = tk.StringVar(value='76E')
        ttk.Entry(row, textvariable=self.xp_rx, width=6).pack(side='left', padx=2)
        self.xp_sess = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text='Ouvrir une session etendue (10C0/1003) avant', variable=self.xp_sess).pack(side='left', padx=12)

        row2 = ttk.Frame(f)
        row2.pack(fill='x', pady=4)
        ttk.Label(row2, text='Commande hexa :').pack(side='left')
        self.xp_cmd = tk.StringVar()
        e = ttk.Entry(row2, textvariable=self.xp_cmd, width=42, font=('Consolas', 10))
        e.pack(side='left', padx=4)
        e.bind('<Return>', lambda ev: self.xp_send())
        ttk.Button(row2, text='Envoyer', command=self.xp_send).pack(side='left', padx=4)

        row3 = ttk.Frame(f)
        row3.pack(fill='x', pady=2)
        ttk.Label(row3, text='Raccourcis :').pack(side='left')
        for txt, cmd in (('Identifier (22 F1A0)', '22F1A0'),
                         ('Lire DID 2021', '222021'),
                         ('Session etendue 10 03', '1003'),
                         ('Session Renault 10 C0', '10C0'),
                         ('Reset 11 01', '1101')):
            ttk.Button(row3, text=txt, command=lambda c=cmd: (self.xp_cmd.set(c), self.xp_send())).pack(side='left', padx=2)
        ttk.Button(row3, text='Lire tout le bloc 2020->2030', command=self.xp_scan_dids).pack(side='left', padx=8)

        row4 = ttk.Frame(f)
        row4.pack(fill='x', pady=2)
        ttk.Label(row4, text='Parking Sonar 74E :').pack(side='left')
        ttk.Button(row4, text='Lire les capteurs (22 200F)',
                   command=lambda: (self.xp_cmd.set('22200F'), self.xp_send())).pack(side='left', padx=2)
        ttk.Button(row4, text='Avant OFF + 4 arriere (2E 200F 6C 00)',
                   command=lambda: (self.xp_cmd.set('2E200F6C00'), self.xp_send())).pack(side='left', padx=2)
        ttk.Button(row4, text="Remettre d'origine (6 av + 6 arr : 2E 200F EE EE)",
                   command=lambda: (self.xp_cmd.set('2E200FEEEE'), self.xp_send())).pack(side='left', padx=2)
        ttk.Label(f, foreground='#070', justify='left',
                  text="Capteurs (DID 200F) : octet1 = arriere, octet2 = avant. "
                       "Valeurs : 00 = aucun, 6C = UPA 4 capteurs, 82 = coins seulement, EE = les 6. "
                       "Ta Sandero : 2E 200F 6C 00 (4 arriere + avant coupes).").pack(fill='x', pady=(4, 0))

        ttk.Label(f, foreground='#036', justify='left',
                  text="Pour lire un reglage : 22 + DID (ex 22 2021). Pour l'ecrire : 2E + DID + valeur "
                       "(ex 2E 2021 01, comme DDT4All).").pack(fill='x', pady=(6, 2))

        self.xp_out = tk.Text(f, height=16, font=('Consolas', 9), wrap='word')
        self.xp_out.pack(fill='both', expand=True, pady=6)
        self.xp_out.insert('end', "Pret. Choisis l'adresse, tape une commande, Envoyer.\n")
        self.xp_out.configure(state='disabled')

    def _xp_log(self, line):
        self.xp_out.configure(state='normal')
        self.xp_out.insert('end', line + '\n')
        self.xp_out.see('end')
        self.xp_out.configure(state='disabled')

    def xp_scan_dids(self):
        """Lit en lecture seule une plage de DID (22 20xx) pour reperer les parametres du calculateur."""
        if not self.need_link():
            return
        tx = self.xp_tx.get().strip().upper()
        rx = self.xp_rx.get().strip().upper()

        def job():
            self.link.set_ecu(tx, rx)
            for s in ('10C0', '1003'):
                try:
                    self.link.request(s)
                    break
                except ElmError:
                    pass
            out = []
            for d in range(0x2020, 0x2031):
                did = '%04X' % d
                try:
                    r = self.link.request('22' + did)
                    out.append('22%s -> %s' % (did, r))
                except ElmError as ex:
                    out.append('22%s -> (rien : %s)' % (did, ex))
            return out

        self._xp_log('--- lecture bloc 2020-2030 sur %s/%s ---' % (tx, rx))
        self.run(job, lambda lines: [self._xp_log('  ' + l) for l in lines])

    def xp_send(self):
        if not self.need_link():
            return
        tx = self.xp_tx.get().strip().upper()
        rx = self.xp_rx.get().strip().upper()
        cmd = self.xp_cmd.get().replace(' ', '').upper()
        if not cmd or any(c not in '0123456789ABCDEF' for c in cmd) or len(cmd) % 2:
            messagebox.showinfo('Commande', 'Tape une commande en hexa (nombre pair de caracteres).')
            return
        is_write = cmd.startswith('2E') and len(cmd) >= 6
        if is_write and not messagebox.askyesno(
                'Ecriture', "Tu vas ECRIRE dans le calculateur %s :\n%s\n\nUne lecture de securite du meme DID est "
                            "faite avant. Continuer ?" % (tx, cmd)):
            return

        def job():
            self.link.set_ecu(tx, rx)
            out = []
            if self.xp_sess.get():
                for s in ('10C0', '1003'):
                    try:
                        self.link.request(s)
                        out.append('Session %s ouverte' % s)
                        break
                    except ElmError as ex:
                        out.append('Session %s refusee : %s' % (s, ex))
            if is_write:
                did = cmd[2:6]
                try:
                    before = self.link.request('22' + did)
                    out.append('AVANT  22%s -> %s' % (did, before))
                    os.makedirs(dg.BACKUP_DIR, exist_ok=True)
                    with open(os.path.join(dg.BACKUP_DIR, 'journal_ecritures.txt'), 'a', encoding='utf-8') as jf:
                        jf.write('%s | expert | %s/%s | 22%s AVANT=%s | ecriture=%s\n'
                                 % (time.strftime('%Y-%m-%d %H:%M:%S'), tx, rx, did, before, cmd))
                except ElmError as ex:
                    out.append('Lecture AVANT impossible (22%s) : %s' % (did, ex))
            try:
                resp = self.link.request(cmd)
                out.append('ENVOI  %s' % cmd)
                out.append('REPONSE %s' % resp)
            except ElmError as ex:
                out.append('ENVOI  %s' % cmd)
                out.append('REFUS / PAS DE REPONSE : %s' % ex)
            if is_write:
                try:
                    after = self.link.request('22' + cmd[2:6])
                    out.append('APRES  22%s -> %s' % (cmd[2:6], after))
                except ElmError as ex:
                    out.append('Relecture impossible : %s' % ex)
            return out

        self._xp_log('--- %s/%s ---' % (tx, rx))
        self.run(job, lambda lines: [self._xp_log('  ' + l) for l in lines])

    def fill_buttons(self):
        for w in self.btn_frame.winfo_children():
            w.destroy()
        self.profile_cb.configure(values=list_profiles())
        recipes = dg.load_recipes(profile_path(self.profile_cb.get())) if self.profile_cb.get() else []
        if not recipes:
            ttk.Label(self.btn_frame, text='Aucun bouton. Cree-les depuis l\'onglet Configuration.').pack()
        for r in recipes:
            ready = dg.recipe_ready(r)
            box = ttk.Frame(self.btn_frame)
            box.pack(fill='x', pady=5)
            b = ttk.Button(box, text=r['nom'] if ready else r['nom'] + '  (a remplir)', style='Big.TButton', width=32,
                           command=lambda r=r: self.run_recipe(r) if dg.recipe_ready(r) else self.fill_recipe(r))
            b.pack(side='left')
            info = r.get('description', '')
            if ready:
                info += '\n' + '\n'.join('  - %s : %s = %s' % (s['fichier'], s['parametre'], s['valeur'])
                                         for s in r['etapes'])
            else:
                info += '\n  (vide : clique dessus pour le remplir avec l\'Assistant)'
            ttk.Label(box, text=info, justify='left').pack(side='left', padx=10)

    def fill_recipe(self, r):
        """Bouton vide : ouvre l'Assistant sur le codage correspondant pour le remplir."""
        nom = r['nom']
        idx = next((i for i, c in enumerate(self.as_codages) if (c.get('bouton') or c['nom']) == nom), None)
        if idx is None:  # pas de codage du meme nom : celui qui a le plus de mots en commun
            mots = set(asst.norm(nom).split())
            best = max(enumerate(self.as_codages), default=None,
                       key=lambda ic: len(mots & set(asst.norm(ic[1].get('bouton', '') + ' ' + ic[1]['nom']).split())))
            idx = best[0] if best else None
        self.nb.select(self.tab_assist)
        if idx is not None:
            self.as_lb.selection_clear(0, 'end')
            self.as_lb.selection_set(idx)
            self.as_lb.see(idx)
            self.as_select()
        self.as_target = nom
        self.as_info.configure(text=self.as_info.cget('text') + '\n\n>>> Remplissage du bouton "%s"' % nom)
        messagebox.showinfo('Remplir le bouton', 'Le bouton "%s" est vide.\n\n'
                            '1. Fais un Scan (onglet 2) si ce n\'est pas deja fait.\n'
                            '2. Clique "Chercher les parametres" puis "Lire les valeurs".\n'
                            '3. Choisis le parametre, la nouvelle valeur, puis "Ajouter au bouton".\n\n'
                            'Le bouton sera actif des qu\'il aura au moins une etape.' % nom)

    def vehicle(self):
        """(nom du vehicule, code projet) du profil choisi."""
        nom = self.profile_cb.get() if hasattr(self, 'profile_cb') else ''
        if not nom:
            return '', ''
        return nom, dg.load_profile(profile_path(nom)).get('projet', '').strip().upper()

    def _show_vehicle(self):
        nom, proj = self.vehicle()
        self.veh_lbl.configure(text=('Vehicule : %s%s' % (nom, ' (%s)' % proj if proj else '')) if nom else '')
        if hasattr(self, 'proj_var'):
            self.proj_var.set(proj)

    def save_projet(self):
        nom = self.profile_cb.get()
        if not nom:
            return
        prof = dg.load_profile(profile_path(nom))
        prof['projet'] = self.proj_var.get().strip().upper()
        dg.save_profile(profile_path(nom), prof)
        self.log('Code projet de %s : %s' % (nom, prof['projet'] or '(aucun)'))
        self._show_vehicle()
        self.filter_files()

    def _profile_changed(self):
        self.settings['profil'] = self.profile_cb.get()
        self._save_settings()
        self.fill_buttons()
        self._show_vehicle()
        self.filter_files()

    def new_profile(self):
        win = tk.Toplevel(self)
        win.title('Nouveau vehicule')
        ttk.Label(win, text='Nom du vehicule (ex : Captur 2 2021) :').pack(padx=10, pady=6)
        e = ttk.Entry(win, width=35)
        e.pack(padx=10)
        ttk.Label(win, text='Code projet Renault (ex : XJA Clio 5, XJI Sandero 3) :').pack(padx=10, pady=6)
        pj = ttk.Entry(win, width=8)
        pj.pack(padx=10)

        def ok():
            nom = ''.join(c for c in e.get().strip() if c not in '\\/:*?"<>|')
            if not nom:
                return
            if not os.path.exists(profile_path(nom)):
                dg.save_profile(profile_path(nom), {'projet': pj.get().strip().upper(), 'boutons': []})
            self.profile_cb.set(nom)
            self._profile_changed()
            win.destroy()
        ttk.Button(win, text='Creer', command=ok).pack(pady=10)

    def run_recipe(self, r):
        if not self.need_link():
            return
        detail = '\n'.join('- %s = %s' % (s['parametre'], s['valeur']) for s in r['etapes'])
        if not messagebox.askyesno('Lancer', '%s\n\n%s\n\nUne sauvegarde complete sera faite avant. Continuer ?'
                                   % (r['nom'], detail)):
            return
        reset = self.reset_after.get()
        self.run(lambda: dg.run_recipe(self.diag, r, self.find_file, self.clear_after.get(), reset),
                 lambda x: messagebox.showinfo('Termine', '"%s" termine.\n%s' % (r['nom'],
                     'Les calculateurs modifies redemarrent (10 a 20 s). Si ce n\'est pas pris en compte : '
                     'reset aussi le multimedia (onglet Scan), sinon coupe le contact 3 min.' if reset
                     else 'Coupe le contact 30 s puis remets-le (ou bouton RESET dans l\'onglet Scan).')))


if __name__ == '__main__':
    App().mainloop()
