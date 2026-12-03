"""Demarrage de l'appli Windows : si une erreur bloque le lancement, elle est notee
dans erreur.txt et affichee (pythonw n'a pas de console)."""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)
try:
    import clio5_codeur
    clio5_codeur.App().mainloop()
except Exception:
    txt = traceback.format_exc()
    with open(os.path.join(HERE, 'erreur.txt'), 'w', encoding='utf-8') as f:
        f.write(txt)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, "Erreur au demarrage (detail dans app\\erreur.txt) :\n\n" + txt[-900:],
                                         "Clio5 Codeur", 0x10)
    except Exception:
        pass
