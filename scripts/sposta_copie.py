#!/usr/bin/env python3
"""Sposta in foto/duplicati/ le copie di contenuto trovate da trova_simili.py (foto) e
trova_video_simili.py (video), lasciando al suo posto la copia migliore di ogni gruppo.

Sposta i file con duplicato_migliore = 0 o duplicato_video_migliore = 0 ancora presenti
(cestino NULL), solo se la copia migliore del gruppo esiste su disco. Ogni file finisce in
foto/duplicati/<stessa cartella>/<stesso nome>: nessun file viene sovrascritto.

Per ogni file spostato scrive in files.cestino il nuovo percorso, come per i duplicati
esatti: il file esce dal catalogo "attivo" (pagina web, script di analisi).
aggiorna_db.py non scansiona foto/duplicati/, così i file spostati non rientrano come nuovi.

Scrive:
  out/copie_spostate_<data_ora>.tsv        - copia, copia migliore, tipo, size, nuovo percorso
  out/ripristina_copie_<data_ora>.sh       - riporta i file al loro posto (poi rimettere
                                             cestino = NULL nel DB o usare il backup)

Esempi (dalla cartella del progetto):
  scripts/sposta_copie.py --dry-run
  scripts/sposta_copie.py
"""

import argparse
import csv
import os
import shlex
import shutil
import sqlite3
import sys
from datetime import datetime

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARTELLA_COPIE = "duplicati"  # dentro foto/

TIPI = (  # (etichetta, colonna chiave, colonna migliore)
    ("foto", "duplicato_contenuto", "duplicato_migliore"),
    ("video", "duplicato_video", "duplicato_video_migliore"),
)


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="DB (default: %(default)s)")
    p.add_argument("--foto", default=os.path.join(PROGETTO, "foto"), help="cartella delle foto (default: %(default)s)")
    p.add_argument("--out", default=os.path.join(PROGETTO, "out"), help="cartella dei report (default: %(default)s)")
    p.add_argument("--dry-run", action="store_true", help="mostra cosa verrebbe spostato, senza toccare nulla")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


def relativa(d):
    return "" if d == "." else d[2:] if d.startswith("./") else d


def main():
    a = parse_args()
    radice = os.path.realpath(a.foto)
    if not os.path.isdir(radice):
        sys.exit(f"Cartella non trovata: {a.foto}")
    if not os.path.isfile(a.db):
        sys.exit(f"DB non trovato: {a.db} (il DB sta in db/foto.sqlite, vedi README)")
    destinazione = os.path.join(radice, CARTELLA_COPIE)

    con = sqlite3.connect(a.db, timeout=120)
    colonne = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    copie = []  # (tipo, dir, file, size, migliore)
    for tipo, chiave, migliore in TIPI:
        if chiave not in colonne or migliore not in colonne:
            print(f"Colonne {chiave}/{migliore} assenti: nessuna copia di {tipo}.")
            continue
        copie += [(tipo, *r) for r in con.execute(
            f"SELECT dir, file, CAST(size AS INTEGER), {chiave} FROM files "
            f"WHERE {migliore} = 0 AND cestino IS NULL AND {chiave} IS NOT NULL ORDER BY dir, file")]
    print(f"Copie da spostare: {len(copie)}")

    da_spostare, saltate = [], []
    for tipo, d, f, size, migliore in copie:
        sorgente = os.path.join(radice, relativa(d), f)
        bd, _, bf = migliore.rpartition("/")
        file_migliore = os.path.join(radice, relativa(bd), bf)
        bersaglio = os.path.join(destinazione, relativa(d), f)
        if os.path.commonpath([os.path.realpath(sorgente), destinazione]) == destinazione:
            saltate.append((tipo, d, f, "già in duplicati/"))
        elif not os.path.isfile(sorgente):
            saltate.append((tipo, d, f, "file non trovato"))
        elif not os.path.isfile(file_migliore):
            saltate.append((tipo, d, f, f"copia migliore non trovata: {migliore}"))
        elif os.path.realpath(sorgente) == os.path.realpath(file_migliore):
            saltate.append((tipo, d, f, "è la copia migliore"))
        elif os.path.lexists(bersaglio):
            saltate.append((tipo, d, f, f"esiste già {bersaglio}"))
        else:
            da_spostare.append((tipo, d, f, size, migliore, sorgente, bersaglio))

    for tipo in ("foto", "video"):
        sel = [c for c in da_spostare if c[0] == tipo]
        print(f"  {tipo:5} {len(sel):5} file  {sum(c[3] for c in sel) / 2 ** 30:6.2f} GiB")
    for tipo, d, f, motivo in saltate:
        print(f"  saltata ({tipo}) {d}/{f}: {motivo}")
    if a.dry_run or not da_spostare:
        print("(dry-run: nessun file spostato)" if a.dry_run else "Niente da spostare.")
        return

    if not a.no_backup:
        backup = f"{a.db}.bak-{datetime.now():%Y%m%d_%H%M%S}"
        shutil.copy2(a.db, backup)
        print(f"Backup: {backup}")
    ora = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(a.out, exist_ok=True)
    report = os.path.join(a.out, f"copie_spostate_{ora}.tsv")
    ripristino = os.path.join(a.out, f"ripristina_copie_{ora}.sh")

    spostate = 0
    with open(report, "w", newline="") as fr, open(ripristino, "w") as fs:
        w = csv.writer(fr, delimiter="\t", lineterminator="\n")
        w.writerow(["tipo", "copia", "migliore", "size", "spostata_in"])
        fs.write(f"#!/bin/sh\n# Riporta in foto/ le copie di contenuto spostate in {destinazione} il {ora}\n"
                 f"# Poi nel DB: UPDATE files SET cestino = NULL WHERE cestino LIKE '{destinazione}/%';\n"
                 "set -e\n")
        try:
            for tipo, d, f, size, migliore, sorgente, bersaglio in da_spostare:
                os.makedirs(os.path.dirname(bersaglio), exist_ok=True)
                if os.path.lexists(bersaglio):  # comparso nel frattempo: non sovrascrivere
                    print(f"  saltata {d}/{f}: esiste già {bersaglio}")
                    continue
                os.rename(sorgente, bersaglio)  # stesso disco: spostamento immediato
                with con:
                    con.execute("UPDATE files SET cestino = ? WHERE dir = ? AND file = ? AND cestino IS NULL",
                                (bersaglio, d, f))
                w.writerow([tipo, f"{d}/{f}", migliore, size, bersaglio])
                fs.write(f"mkdir -p {shlex.quote(os.path.dirname(sorgente))} && "
                         f"mv -n {shlex.quote(bersaglio)} {shlex.quote(sorgente)}\n")
                spostate += 1
        except KeyboardInterrupt:
            print("\nInterrotto: i file già spostati sono nel report e nello script di ripristino.")
    os.chmod(ripristino, 0o755)
    con.close()
    print(f"Spostati {spostate} file in {destinazione}")
    print(f"Report: {report}")
    print(f"Ripristino: {ripristino}")


if __name__ == "__main__":
    main()
