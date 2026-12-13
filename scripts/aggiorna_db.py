#!/usr/bin/env python3
"""Allinea la tabella `files` di foto.sqlite al contenuto attuale di foto/.

Scansiona foto/ (come `find foto/ -type f`) e confronta con i record del DB
ancora "attivi" (colonna `cestino` NULL):

  - file nuovi          -> inserisce il record (size, md5, suffix, type, date_str)
  - file con size cambiata -> ricalcola md5 e date_str e aggiorna il record
  - record senza file   -> elimina il record dal DB

I record con `cestino` valorizzato (duplicati e file vuoti spostati) non vengono
toccati. Prima di scrivere fa una copia del DB; con --dry-run non scrive nulla.
Il dettaglio delle operazioni va in out/aggiornamento_<data-ora>.tsv.

Esempi:
  scripts/aggiorna_db.py --dry-run      # mostra cosa cambierebbe
  scripts/aggiorna_db.py                # aggiorna il DB
  scripts/aggiorna_db.py --verifica-md5 # ricalcola l'md5 di tutti i file (lento)
"""

import argparse
import csv
import hashlib
import os
import re
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime

try:
    from PIL import Image  # opzionale: serve solo per la data EXIF delle immagini
except ImportError:
    Image = None

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARTELLA_COPIE = "duplicati"  # dentro foto/, vedi scripts/sposta_copie.py

# Tipi per estensioni che non compaiono ancora nel DB
TIPI_EXTRA = {
    "png": "image", "gif": "image", "bmp": "image", "jpeg": "image", "jpg": "image", "tif": "image",
    "mp4": "video", "mov": "video", "avi": "video", "mkv": "video", "mts": "video",
    "mp3": "audio", "m4a": "audio", "wav": "audio", "opus": "audio", "amr": "audio",
}
DATA_DA_NOME = re.compile(r"(\d{8})[_-](\d{6})")
# Se manca più di questa frazione dei file, si ferma: probabilmente foto/ non è montata
SOGLIA_ELIMINAZIONI = 0.10


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="percorso del DB (default: %(default)s)")
    p.add_argument("--foto", default=os.path.join(PROGETTO, "foto"), help="cartella da scansionare (default: %(default)s)")
    p.add_argument("--out", default=os.path.join(PROGETTO, "out"), help="cartella del report (default: %(default)s)")
    p.add_argument("--dry-run", action="store_true", help="mostra le differenze senza modificare il DB")
    p.add_argument("--verifica-md5", action="store_true",
                   help="ricalcola l'md5 anche dei file con size invariata (legge tutti i file)")
    p.add_argument("--forza", action="store_true",
                   help=f"elimina i record anche se mancano più del {SOGLIA_ELIMINAZIONI * 100:.0f}%% dei file")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


def scansiona(radice):
    """Restituisce {(dir, file): size} con dir nel formato del DB ('.' o './a/b')."""
    trovati = {}
    radice = os.path.realpath(radice)
    for cartella, sottodir, files in os.walk(radice):
        rel = os.path.relpath(cartella, radice)
        if rel == ".":  # foto/duplicati: copie spostate da sposta_copie.py, fuori dal catalogo
            sottodir[:] = [s for s in sottodir if s != CARTELLA_COPIE]
        sottodir.sort()
        d = "." if rel == "." else "./" + rel
        for f in files:
            percorso = os.path.join(cartella, f)
            if os.path.islink(percorso) or not os.path.isfile(percorso):
                continue  # come find -type f: niente link simbolici
            trovati[(d, f)] = os.path.getsize(percorso)
    return trovati


def percorso_disco(radice, d, f):
    return os.path.join(radice, d[2:] if d.startswith("./") else "", f)


def md5(percorso):
    h = hashlib.md5()
    with open(percorso, "rb") as fh:
        for blocco in iter(lambda: fh.read(1 << 20), b""):
            h.update(blocco)
    return h.hexdigest()


def suffisso(nome):
    # ".nomedia" -> "nomedia", "foto.JPG" -> "jpg", "FILES" -> ""
    if nome.startswith(".") and nome.count(".") == 1:
        return nome[1:].lower()
    return os.path.splitext(nome)[1][1:].lower()


def mappa_tipi(con):
    """Estensione -> tipo più usato nel DB, così i nuovi record restano coerenti."""
    conteggi = defaultdict(Counter)
    for s, t in con.execute("SELECT suffix, type FROM files WHERE type <> '' AND suffix <> ''"):
        conteggi[s][t] += 1
    mappa = dict(TIPI_EXTRA)
    mappa.update({s: c.most_common(1)[0][0] for s, c in conteggi.items()})
    return mappa


def data_file(percorso, nome, tipo):
    """Data EXIF per le immagini (es. '2016:05:20 12:26:36.56'), altrimenti dal nome ('20160520_122636')."""
    if tipo == "image" and Image is not None:
        try:
            with Image.open(percorso) as img:
                exif = img.getexif()
                sub = exif.get_ifd(0x8769)
                dt = sub.get(36867) or exif.get(306)  # DateTimeOriginal, poi DateTime
                if dt and not str(dt).startswith("0000"):
                    frazione = sub.get(37521)  # SubSecTimeOriginal
                    return f"{str(dt).strip()}.{str(frazione).strip()}" if frazione else str(dt).strip()
        except Exception:
            pass
    m = DATA_DA_NOME.search(nome)
    return f"{m.group(1)}_{m.group(2)}" if m else ""


def main():
    a = parse_args()
    if not os.path.isdir(a.foto):
        sys.exit(f"Cartella non trovata: {a.foto}")
    if not os.path.isfile(a.db):
        sys.exit(f"DB non trovato: {a.db} (il DB sta in db/foto.sqlite, vedi README)")

    print(f"Scansione di {os.path.realpath(a.foto)} ...", flush=True)
    disco = scansiona(a.foto)
    print(f"  {len(disco):,} file trovati".replace(",", "."))

    con = sqlite3.connect(a.db)
    colonne = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    filtro_attivi = "WHERE cestino IS NULL" if "cestino" in colonne else ""
    db = {}
    for d, f, size, m in con.execute(f"SELECT dir, file, size, md5sum FROM files {filtro_attivi}"):
        db[(d, f)] = (size, m)

    nuovi = sorted(set(disco) - set(db))
    mancanti = sorted(set(db) - set(disco))
    comuni = sorted(set(disco) & set(db))
    da_controllare = comuni if a.verifica_md5 else [k for k in comuni if str(disco[k]) != db[k][0]]

    print(f"  nuovi: {len(nuovi)}  da ricontrollare: {len(da_controllare)}  non più presenti: {len(mancanti)}")

    if db and len(mancanti) / len(db) > SOGLIA_ELIMINAZIONI and not a.forza:
        con.close()
        sys.exit(f"Mancano {len(mancanti)} file su {len(db)} ({len(mancanti) / len(db):.0%}): "
                 f"controlla che {a.foto} sia la cartella giusta e sia montata. "
                 "Usa --forza per procedere comunque.")

    tipi = mappa_tipi(con)
    radice = os.path.realpath(a.foto)
    inserimenti, aggiornamenti, report, errori = [], [], [], []

    for i, (d, f) in enumerate(nuovi, 1):
        p = percorso_disco(radice, d, f)
        suf = suffisso(f)
        tipo = tipi.get(suf, "doc")
        try:
            riga = (str(disco[(d, f)]), md5(p), d, f, suf, tipo, "", "", data_file(p, f, tipo))
        except OSError as e:
            errori.append((d, f, str(e)))
            continue
        inserimenti.append(riga)
        report.append(("nuovo", d, f, riga[0], riga[1]))
        if i % 500 == 0:
            print(f"  md5 nuovi file: {i}/{len(nuovi)}", flush=True)

    for i, (d, f) in enumerate(da_controllare, 1):
        p = percorso_disco(radice, d, f)
        try:
            nuovo_md5 = md5(p)
        except OSError as e:
            errori.append((d, f, str(e)))
            continue
        vecchia_size, vecchio_md5 = db[(d, f)]
        if nuovo_md5 != vecchio_md5 or str(disco[(d, f)]) != vecchia_size:
            tipo = tipi.get(suffisso(f), "doc")
            aggiornamenti.append((str(disco[(d, f)]), nuovo_md5, data_file(p, f, tipo), d, f))
            report.append(("modificato", d, f, str(disco[(d, f)]), nuovo_md5))
        if i % 1000 == 0:
            print(f"  verifica md5: {i}/{len(da_controllare)}", flush=True)

    for d, f in mancanti:
        report.append(("eliminato", d, f, db[(d, f)][0], db[(d, f)][1]))

    # Duplicati introdotti dai nuovi file (solo segnalati, non spostati)
    md5_esistenti = {m for (m,) in con.execute(f"SELECT md5sum FROM files {filtro_attivi}")}
    dup = sum(1 for r in inserimenti if r[1] in md5_esistenti and r[0] != "0")

    os.makedirs(a.out, exist_ok=True)
    nome_report = os.path.join(a.out, f"aggiornamento_{datetime.now():%Y%m%d_%H%M%S}"
                                      f"{'_dry-run' if a.dry_run else ''}.tsv")
    with open(nome_report, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["azione", "dir", "file", "size", "md5sum"])
        w.writerows(report)
        w.writerows(("errore", d, f, "", msg) for d, f, msg in errori)

    print()
    print(f"Da inserire:   {len(inserimenti)}")
    print(f"Da aggiornare: {len(aggiornamenti)}")
    print(f"Da eliminare:  {len(mancanti)}")
    if dup:
        print(f"Attenzione: {dup} nuovi file hanno lo stesso md5 di file già presenti (duplicati)")
    if errori:
        print(f"Errori di lettura: {len(errori)} (vedi report)")
    print(f"Report: {nome_report}")

    if a.dry_run:
        print("\n--dry-run: nessuna modifica al DB.")
        con.close()
        return
    if not (inserimenti or aggiornamenti or mancanti):
        print("\nIl DB è già allineato.")
        con.close()
        return

    if not a.no_backup:
        backup = f"{a.db}.bak-{datetime.now():%Y%m%d_%H%M%S}"
        con.close()
        shutil.copy2(a.db, backup)
        con = sqlite3.connect(a.db)
        print(f"Backup: {backup}")

    with con:  # una sola transazione: o tutto o niente
        n_col = len(colonne)
        segnaposto = ",".join("?" * n_col)
        extra = (None,) * (n_col - 9)  # eventuali colonne aggiunte dopo (duplicato_di, cestino)
        con.executemany(f"INSERT INTO files VALUES ({segnaposto})", [r + extra for r in inserimenti])
        con.executemany(
            f"UPDATE files SET size = ?, md5sum = ?, date_str = ? WHERE dir = ? AND file = ? "
            f"{'AND cestino IS NULL' if 'cestino' in colonne else ''}",
            aggiornamenti)
        con.executemany(
            f"DELETE FROM files WHERE dir = ? AND file = ? {'AND cestino IS NULL' if 'cestino' in colonne else ''}",
            mancanti)
    totale = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    con.close()
    print(f"\nDB aggiornato. Record totali: {totale}")


if __name__ == "__main__":
    main()
