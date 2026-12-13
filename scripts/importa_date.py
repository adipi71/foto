#!/usr/bin/env python3
"""Importa nel DB le date inserite a mano nella pagina /senza-data di foto-web.

Legge il file TSV scritto dalla pagina (default out/date_inserite.tsv; colonne dir, file,
data, inserita_il) e scrive la data in files.date_str nel formato EXIF usato dal resto del
catalogo, "AAAA:MM:GG HH:MM:SS". Le parti non note restano a zero:

  1975              -> 1975:00:00 00:00:00
  1975-06           -> 1975:06:00 00:00:00
  1975-06-21        -> 1975:06:21 00:00:00
  1975-06-21 14:30  -> 1975:06:21 14:30:00

La data com'è stata scritta va anche nella colonna files.data_manuale (creata se manca),
così si distinguono le date messe a mano da quelle lette dai file.

Per sicurezza aggiorna solo le righe che non hanno ancora una data (date_str vuota) o che
hanno già una data manuale; con --sovrascrivi aggiorna anche le date lette dai file (EXIF,
nome). Prima di scrivere copia il DB; il dettaglio va in out/importazione_date_<data_ora>.tsv.
Si può rilanciare quante volte si vuole: le righe già importate con la stessa data non cambiano.

Esempi (dalla cartella del progetto):
  scripts/importa_date.py --dry-run
  scripts/importa_date.py
  scripts/importa_date.py --tsv /percorso/date.tsv
"""

import argparse
import csv
import os
import re
import shutil
import sqlite3
import sys
from datetime import date, datetime

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2})(?: (\d{2}):(\d{2}))?)?)?")


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="DB (default: %(default)s)")
    p.add_argument("--tsv", default=os.path.join(PROGETTO, "out", "date_inserite.tsv"),
                   help="file delle date (default: %(default)s)")
    p.add_argument("--out", default=os.path.join(PROGETTO, "out"), help="cartella del report (default: %(default)s)")
    p.add_argument("--sovrascrivi", action="store_true",
                   help="aggiorna anche le immagini che hanno già una data letta dal file")
    p.add_argument("--dry-run", action="store_true", help="mostra cosa cambierebbe senza scrivere nel DB")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


def in_formato_exif(testo):
    """'1975-06' -> '1975:06:00 00:00:00'. ValueError se non è una data valida."""
    m = DATA.fullmatch(testo.strip())
    if not m:
        raise ValueError("formato non riconosciuto")
    anno, mese, giorno, ore, minuti = (int(g) if g else 0 for g in m.groups())
    if not 1850 <= anno <= date.today().year:
        raise ValueError("anno fuori intervallo")
    if m.group(2) and not 1 <= mese <= 12:
        raise ValueError("mese non valido")
    if m.group(3):
        date(anno, mese, giorno)  # ValueError se il giorno non esiste
    if m.group(4) and (ore > 23 or minuti > 59):
        raise ValueError("ora non valida")
    return f"{anno:04d}:{mese:02d}:{giorno:02d} {ore:02d}:{minuti:02d}:00"


def main():
    a = parse_args()
    if not os.path.isfile(a.db):
        sys.exit(f"DB non trovato: {a.db} (il DB sta in db/foto.sqlite, vedi README)")
    if not os.path.isfile(a.tsv):
        sys.exit(f"File delle date non trovato: {a.tsv}")

    with open(a.tsv, newline="", encoding="utf-8") as fh:
        righe = list(csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE))
    mancanti = {"dir", "file", "data"} - set(righe[0].keys() if righe else {"dir", "file", "data"})
    if mancanti:
        sys.exit(f"Colonne mancanti nel TSV: {', '.join(sorted(mancanti))}")
    print(f"Date nel file: {len(righe)}")

    con = sqlite3.connect(a.db, timeout=120)
    colonne = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    esito = []  # (dir, file, data, date_str nuova, date_str vecchia, esito)
    aggiornamenti = []
    for r in righe:
        d, f, testo = r["dir"], r["file"], (r["data"] or "").strip()
        try:
            nuova = in_formato_exif(testo)
        except ValueError as e:
            esito.append((d, f, testo, "", "", f"data non valida: {e}"))
            continue
        riga = con.execute("SELECT date_str, " + ("data_manuale" if "data_manuale" in colonne else "NULL")
                           + " FROM files WHERE dir = ? AND file = ? AND cestino IS NULL", (d, f)).fetchone()
        if riga is None:
            esito.append((d, f, testo, nuova, "", "file non nel catalogo o nel cestino"))
            continue
        vecchia, manuale = riga[0] or "", riga[1]
        if vecchia == nuova and manuale == testo:
            esito.append((d, f, testo, nuova, vecchia, "già importata"))
        elif vecchia and not manuale and not a.sovrascrivi:
            esito.append((d, f, testo, nuova, vecchia, "ha già una data dal file (usa --sovrascrivi)"))
        else:
            esito.append((d, f, testo, nuova, vecchia, "aggiornata"))
            aggiornamenti.append((nuova, testo, d, f))

    conteggi = {}
    for e in esito:
        chiave = e[5].split(":")[0] if e[5].startswith("data non valida") else e[5]
        conteggi[chiave] = conteggi.get(chiave, 0) + 1
    for k, n in sorted(conteggi.items(), key=lambda x: -x[1]):
        print(f"  {k:45} {n}")

    ora = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(a.out, exist_ok=True)
    report = os.path.join(a.out, f"importazione_date_{ora}{'_dry-run' if a.dry_run else ''}.tsv")
    with open(report, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["dir", "file", "data", "date_str_nuova", "date_str_vecchia", "esito"])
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
        if "data_manuale" not in colonne:
            con.execute("ALTER TABLE files ADD COLUMN data_manuale TEXT")
            print("Aggiunta la colonna files.data_manuale")
        con.executemany("UPDATE files SET date_str = ?, data_manuale = ? WHERE dir = ? AND file = ? "
                        "AND cestino IS NULL", aggiornamenti)
    con.close()
    print(f"Aggiornate {len(aggiornamenti)} immagini.")


if __name__ == "__main__":
    main()
