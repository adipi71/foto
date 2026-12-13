#!/usr/bin/env python3
"""Importa nel DB le foto segnate come eliminabili nella pagina /senza-data di foto-web.

Legge il file TSV scritto dalla pagina (default out/eliminabili.tsv; colonne dir, file,
eliminabile, segnata_il) e scrive files.eliminabile = 1 (colonna creata se manca). Una riga con
eliminabile = 0, scritta a mano nel TSV, toglie il segno (eliminabile = NULL).

Lo script non sposta né cancella file: segna soltanto. Le foto segnate spariscono dalla pagina
/senza-data; per vederle:

  SELECT dir, file FROM files WHERE eliminabile = 1 AND cestino IS NULL;

Prima di scrivere copia il DB; il dettaglio va in out/importazione_eliminabili_<data_ora>.tsv.
Si può rilanciare quante volte si vuole: le righe già importate non cambiano.

Esempi (dalla cartella del progetto):
  scripts/importa_eliminabili.py --dry-run
  scripts/importa_eliminabili.py
  scripts/importa_eliminabili.py --tsv /percorso/eliminabili.tsv
"""

import argparse
import csv
import os
import shutil
import sqlite3
import sys
from datetime import datetime

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="DB (default: %(default)s)")
    p.add_argument("--tsv", default=os.path.join(PROGETTO, "out", "eliminabili.tsv"),
                   help="file delle foto eliminabili (default: %(default)s)")
    p.add_argument("--out", default=os.path.join(PROGETTO, "out"), help="cartella del report (default: %(default)s)")
    p.add_argument("--dry-run", action="store_true", help="mostra cosa cambierebbe senza scrivere nel DB")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


def main():
    a = parse_args()
    if not os.path.isfile(a.db):
        sys.exit(f"DB non trovato: {a.db} (il DB sta in db/foto.sqlite, vedi README)")
    if not os.path.isfile(a.tsv):
        sys.exit(f"File delle foto eliminabili non trovato: {a.tsv}")

    with open(a.tsv, newline="", encoding="utf-8") as fh:
        righe = list(csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE))
    mancanti = {"dir", "file", "eliminabile"} - set(righe[0].keys() if righe else {"dir", "file", "eliminabile"})
    if mancanti:
        sys.exit(f"Colonne mancanti nel TSV: {', '.join(sorted(mancanti))}")
    print(f"Righe nel file: {len(righe)}")

    con = sqlite3.connect(a.db, timeout=120)
    colonne = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    esito = []  # (dir, file, eliminabile, esito)
    aggiornamenti = []
    for r in righe:
        d, f, valore = r["dir"], r["file"], (r["eliminabile"] or "").strip()
        if valore not in ("0", "1"):
            esito.append((d, f, valore, "valore non valido (serve 1 o 0)"))
            continue
        nuovo = 1 if valore == "1" else None
        riga = con.execute("SELECT " + ("eliminabile" if "eliminabile" in colonne else "NULL")
                           + " FROM files WHERE dir = ? AND file = ? AND cestino IS NULL", (d, f)).fetchone()
        if riga is None:
            esito.append((d, f, valore, "file non nel catalogo o nel cestino"))
        elif riga[0] == nuovo:
            esito.append((d, f, valore, "già importata"))
        else:
            esito.append((d, f, valore, "segnata eliminabile" if nuovo else "segno tolto"))
            aggiornamenti.append((nuovo, d, f))

    conteggi = {}
    for e in esito:
        conteggi[e[3]] = conteggi.get(e[3], 0) + 1
    for k, n in sorted(conteggi.items(), key=lambda x: -x[1]):
        print(f"  {k:40} {n}")

    ora = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(a.out, exist_ok=True)
    report = os.path.join(a.out, f"importazione_eliminabili_{ora}{'_dry-run' if a.dry_run else ''}.tsv")
    with open(report, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["dir", "file", "eliminabile", "esito"])
        w.writerows(esito)
    print(f"Report: {report}")

    if a.dry_run:
        print("--dry-run: nessuna modifica al DB.")
        return
    if not aggiornamenti:
        print("Niente da aggiornare.")
        return
    if not a.no_backup:
        backup = f"{a.db}.bak-{ora}"
        shutil.copy2(a.db, backup)
        print(f"Backup: {backup}")
    with con:
        if "eliminabile" not in colonne:
            con.execute("ALTER TABLE files ADD COLUMN eliminabile INTEGER")
            print("Aggiunta la colonna files.eliminabile")
        con.executemany("UPDATE files SET eliminabile = ? WHERE dir = ? AND file = ? AND cestino IS NULL",
                        aggiornamenti)
    con.close()
    print(f"Aggiornate {len(aggiornamenti)} foto.")


if __name__ == "__main__":
    main()
