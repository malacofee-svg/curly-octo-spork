#!/bin/bash
# Construit Clio5-Codeur-Windows.zip depuis Linux (sans Windows) :
#  - Python Windows officiel (MSI python.org extraits avec msiextract, tkinter inclus)
#  - pyserial
#  - lanceur "Clio5 Codeur.exe" compile avec mingw-w64
# Besoins : msitools, gcc-mingw-w64-x86-64, python3.12 (pour precompiler), python3-pil, acces www.python.org et PyPI.
set -e
PYV=${PYV:-3.12.8}
ICI=$(cd "$(dirname "$0")" && pwd)
SRC=$(dirname "$ICI")
TMP=${TMP:-$(mktemp -d)}
OUT=$TMP/Clio5-Codeur-Windows
rm -rf "$OUT"; mkdir -p "$OUT/runtime" "$OUT/app" "$TMP/msi"
for m in core exe lib tcltk; do
  [ -f "$TMP/msi/$m.msi" ] || curl -sfL -o "$TMP/msi/$m.msi" "https://www.python.org/ftp/python/$PYV/amd64/$m.msi"
  (cd "$OUT/runtime" && msiextract "$TMP/msi/$m.msi" > /dev/null)
done
# allege : pas utile pour l'appli
rm -rf "$OUT/runtime/libs" "$OUT/runtime/Lib/"{idlelib,turtledemo,ensurepip,lib2to3,pydoc_data} \
       "$OUT/runtime/tcl/"{tix*,dde*,reg*} "$OUT/runtime/NEWS.txt"
pip download -q --no-deps --only-binary=:all: -d "$TMP/whl" pyserial
python3 -m zipfile -e "$TMP"/whl/pyserial-*.whl "$OUT/runtime/Lib/site-packages/"
# appli
cp "$SRC"/*.py "$SRC"/codages.json "$SRC"/LISEZMOI.txt "$OUT/app/"
cp -r "$SRC/profils" "$OUT/app/"
cp "$ICI/demarrer.py" "$OUT/app/"
# precompilation (demarrage plus rapide ; meme version 3.12 que le Python embarque)
python3.12 -m compileall -q -j0 "$OUT/runtime/Lib" "$OUT/app" || true
# lanceur .exe avec icone
python3 "$ICI/icone.py" "$TMP/clio5.ico"
cp "$ICI/lanceur.rc" "$TMP/" && (cd "$TMP" && x86_64-w64-mingw32-windres lanceur.rc -O coff -o lanceur.res)
x86_64-w64-mingw32-gcc -O2 -municode -mwindows -o "$OUT/Clio5 Codeur.exe" "$ICI/lanceur.c" "$TMP/lanceur.res"
cp "$ICI/LISEZ-MOI-WINDOWS.txt" "$OUT/"
(cd "$TMP" && rm -f Clio5-Codeur-Windows.zip && zip -qr9 Clio5-Codeur-Windows.zip Clio5-Codeur-Windows)
echo "$TMP/Clio5-Codeur-Windows.zip"
