#!/usr/bin/env python3
"""Trova immagini con lo stesso contenuto visivo ma file diversi: altra risoluzione,
ricompressione, EXIF tolti, TIF/JPG dello stesso scatto, copie inviate con WhatsApp, ...

Il controllo con md5 di aggiorna_db.py trova solo le copie identiche byte per byte;
questo script confronta invece ciò che si vede nell'immagine.

Come funziona (tutto in locale, sulla CPU, senza modelli da scaricare):
  1. impronta: per ogni immagine calcola un hash percettivo (pHash, 64 bit) sull'immagine
     ridotta a 32x32 in scala di grigi, già raddrizzata secondo l'EXIF. Copie della stessa
     foto a risoluzioni diverse hanno hash quasi uguali (pochi bit di differenza).
     Le impronte restano nella tabella `impronte` e vengono calcolate una volta sola.
  2. candidati: tutte le coppie con distanza di Hamming <= --soglia-hash. Qui finiscono
     anche le foto a raffica (scatti diversi a pochi secondi di distanza).
  3. verifica: le due immagini vengono ridotte a 128x128 e si confrontano i loro contorni
     (correlazione del gradiente). Una copia ridimensionata o ricompressa dà quasi 1; in uno
     scatto diverso il soggetto si muove e il valore scende (raffiche: di solito < 0,95).
     La soglia 0,995 è prudente: segna solo le copie sicure e lascia fuori qualche copia
     TIF/JPG ritoccata (0,98-0,99).
     Raffiche quasi identiche (col cavalletto, a un secondo di distanza) superano anche 0,995.
     Le riconosce dal nome: se le due immagini hanno la stessa risoluzione ed entrambe hanno
     il nome originale della fotocamera (IMG_0818, DSC_3354, 20210813_162207, ...) ma diverso,
     sono due scatti e non vengono segnate. Una copia rinominata (pola.jpg, File_012.jpg,
     DSC_3596_1.jpg) resta invece una copia.
  4. gruppi: le coppie confermate vengono unite in gruppi. In ogni gruppo la copia migliore
     è quella con più pixel; a parità, quella fuori da a/, poi il file più grande. Ogni altra
     copia viene confrontata di nuovo con la migliore, così le catene A~B~C non uniscono
     foto diverse.

Colonne scritte in `files` (ricalcolate a ogni esecuzione sulle immagini considerate):
  duplicato_contenuto - per tutte le immagini di un gruppo, compresa la migliore: il percorso
                        (dir/file) della copia migliore. È la chiave del gruppo.
  duplicato_migliore  - 1 sulla copia migliore, 0 sulle altre del gruppo, NULL fuori dai gruppi.

Non riconosce ritagli, rotazioni o foto ritoccate pesantemente: cerca le stesse immagini.
Con --soglia-pixel 0.98 trova più copie TIF/JPG, ma con qualche rischio in più.

Lo script NON sposta né cancella file: scrive solo il DB e il report
out/simili_<data_ora>.tsv, da controllare a mano.

Esempi (dalla cartella del progetto):
  scripts/.venv/bin/python scripts/trova_simili.py --contenuto una_persona,piu_persone --campione 3000 --dry-run
  scripts/.venv/bin/python scripts/trova_simili.py
"""

import argparse
import csv
import multiprocessing as mp
import os
import random
import re
import shutil
import signal
import sqlite3
import sys
import time
from datetime import datetime

import cv2
import numpy as np
from PIL import Image, ImageFile, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pillow_heif = None

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUFFISSI_IMMAGINE = ("jpg", "jpeg", "png", "tif", "tiff", "heic", "heif", "webp", "bmp", "gif")
Image.MAX_IMAGE_PIXELS = None
ImageFile.LOAD_TRUNCATED_IMAGES = True

LATO_DECODIFICA = 512    # i JPEG vengono decodificati già ridotti (draft): molto più veloce
LATO_VERIFICA = 128      # lato delle immagini confrontate nella verifica
SOGLIA_HASH = 10         # bit diversi su 64 per i candidati: le copie stanno di solito tra 0 e 4
SOGLIA_PIXEL = 0.995     # correlazione dei contorni: copie 0,984-1 nel test, raffiche fino a 0,990
BLOCCO = 500             # righe per blocco nel confronto degli hash (memoria ~ BLOCCO x immagini x 9 byte)

SCHEMA = """
CREATE TABLE IF NOT EXISTS impronte (
    dir TEXT NOT NULL,
    file TEXT NOT NULL,
    size TEXT,                -- per accorgersi se il file è cambiato
    phash INTEGER,            -- pHash 64 bit (con segno, come lo vuole SQLite); NULL = errore
    larghezza INTEGER,        -- dimensioni originali, già ruotate secondo l'EXIF
    altezza INTEGER,
    errore TEXT,
    PRIMARY KEY (dir, file)
);
"""


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="DB (default: %(default)s)")
    p.add_argument("--foto", default=os.path.join(PROGETTO, "foto"), help="cartella delle foto (default: %(default)s)")
    p.add_argument("--out", default=os.path.join(PROGETTO, "out"), help="cartella del report (default: %(default)s)")
    p.add_argument("--contenuto", default="",
                   help="solo immagini con questi valori di files.contenuto, separati da virgola "
                        "(es. una_persona,piu_persone; default: tutte)")
    p.add_argument("--campione", type=int, default=0, help="considera solo N immagini scelte a caso")
    p.add_argument("--soglia-hash", type=int, default=SOGLIA_HASH,
                   help="distanza di Hamming massima tra pHash per i candidati (default: %(default)s)")
    p.add_argument("--soglia-pixel", type=float, default=SOGLIA_PIXEL,
                   help="correlazione minima dei contorni per confermare (default: %(default)s)")
    p.add_argument("--processi", type=int, default=max(1, (os.cpu_count() or 2) - 2),
                   help="processi di lavoro (default: %(default)s)")
    p.add_argument("--dry-run", action="store_true",
                   help="salva le impronte ma non scrive duplicato_contenuto/duplicato_migliore "
                        "(il report viene scritto)")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


# ---------------------------------------------------------------- processi di lavoro

def _inizializza():
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C lo gestisce il processo principale
    cv2.setNumThreads(1)


def percorso_file(radice, d, f):
    return os.path.join(radice, d[2:] if d.startswith("./") else "", f)


def _apri(radice, d, f, lato):
    with Image.open(percorso_file(radice, d, f)) as img:
        larghezza, altezza = img.size
        if img.getexif().get(0x0112, 1) in (5, 6, 7, 8):  # ruotata di 90°
            larghezza, altezza = altezza, larghezza
        img.draft("RGB", (lato, lato))
        return ImageOps.exif_transpose(img).convert("L"), larghezza, altezza


def phash(grigi):
    """pHash classico: DCT dell'immagine 32x32, 8x8 frequenze basse confrontate con la mediana."""
    x = np.asarray(grigi.resize((32, 32), Image.LANCZOS), dtype=np.float32)
    dct = cv2.dct(x)[:8, :8].flatten()
    bit = dct > np.median(dct[1:])  # la componente continua (luminosità media) non conta
    valore = int("".join("1" if b else "0" for b in bit), 2)
    return valore - (1 << 64) if valore >= (1 << 63) else valore  # in INTEGER di SQLite


def calcola_impronta(args):
    radice, d, f = args
    try:
        grigi, larghezza, altezza = _apri(radice, d, f, LATO_DECODIFICA // 2)
        return d, f, phash(grigi), larghezza, altezza, ""
    except Exception as e:
        return d, f, None, None, None, f"{type(e).__name__}: {e}"[:200]


def contorni(args):
    """Mappa dei contorni a LATO_VERIFICA x LATO_VERIFICA, normalizzata (media 0, norma 1)."""
    radice, d, f = args
    try:
        grigi, _, _ = _apri(radice, d, f, LATO_DECODIFICA)
        x = np.asarray(grigi.resize((LATO_VERIFICA, LATO_VERIFICA), Image.BILINEAR), dtype=np.float32)
        g = np.abs(cv2.Sobel(x, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(x, cv2.CV_32F, 0, 1))
        g -= g.mean()
        n = np.linalg.norm(g)
        return d, f, (g / n).ravel() if n else None
    except Exception:
        return d, f, None


# ---------------------------------------------------------------- confronto

def coppie_candidate(hash_, soglia):
    """(i, j, distanza) con i < j e distanza di Hamming <= soglia. Confronto esatto a blocchi."""
    h = hash_.view(np.uint64)
    risultato = []
    for inizio in range(0, len(h), BLOCCO):
        dist = np.bitwise_count(h[inizio:inizio + BLOCCO, None] ^ h[None, :])
        ii, jj = np.nonzero(dist <= soglia)
        tieni = ii + inizio < jj
        ii, jj = ii[tieni], jj[tieni]
        risultato.extend(zip((ii + inizio).tolist(), jj.tolist(), dist[ii, jj].tolist()))
    return risultato


# Nome originale della fotocamera o del telefono (senza estensione né suffissi di copia)
NOME_FOTOCAMERA = re.compile(
    r"(img|dsc|dscf|dscn|pict|imag|p|gopr|dji|mvimg|pxl|cimg|sam)[_-]?\d{3,}"
    r"|(img_|pxl_|mvimg_|vid_)?\d{8}[_.-]\d{6}(\d{3})?", re.IGNORECASE)
SUFFISSO_COPIA = re.compile(r"([ _-]?\(\d+\)|_\d|[ _-](copy|copia)( \d+)?)+$", re.IGNORECASE)


def nome_base(f):
    return SUFFISSO_COPIA.sub("", os.path.splitext(f)[0]).lower()


def scatti_diversi(k1, k2, info):
    """True se le due immagini sembrano due scatti distinti della stessa fotocamera:
    stessa risoluzione, entrambi i nomi originali della fotocamera, ma diversi."""
    if info[k1][:2] != info[k2][:2]:
        return False
    n1, n2 = nome_base(k1[1]), nome_base(k2[1])
    return n1 != n2 and bool(NOME_FOTOCAMERA.fullmatch(n1)) and bool(NOME_FOTOCAMERA.fullmatch(n2))


def chiave_tenere(k, info):
    """Più grande = copia da tenere: più pixel, poi fuori da a/, poi file più grande."""
    d, _ = k
    larghezza, altezza, size = info[k]
    fuori_da_a = not (d == "./a" or d.startswith("./a/"))
    return ((larghezza or 0) * (altezza or 0), fuori_da_a, int(size or 0))


def durata(sec):
    return f"{int(sec // 60)}m{int(sec % 60):02d}s"


def in_parallelo(funzione, lavori, processi, etichetta, ogni=None):
    """Esegue funzione sui lavori con un Pool e mostra l'avanzamento. Ctrl+C: esce."""
    t0, fatte = time.time(), 0
    with mp.Pool(processi, initializer=_inizializza) as pool:
        try:
            for r in pool.imap_unordered(funzione, lavori, chunksize=16):
                fatte += 1
                yield r
                if fatte % 200 == 0 or fatte == len(lavori):
                    v = fatte / max(time.time() - t0, 1e-6)
                    print(f"\r  {fatte}/{len(lavori)} {etichetta}  {v:.1f} img/s  "
                          f"tempo restante ~{durata((len(lavori) - fatte) / v)}   ", end="", flush=True)
        except KeyboardInterrupt:
            pool.terminate()
            print()
            raise
    print()


# ---------------------------------------------------------------- main

def main():
    a = parse_args()
    if not os.path.isdir(a.foto):
        sys.exit(f"Cartella non trovata: {a.foto}")
    if not os.path.isfile(a.db):
        sys.exit(f"DB non trovato: {a.db} (il DB sta in db/foto.sqlite, vedi README)")
    if not a.no_backup:
        backup = f"{a.db}.bak-{datetime.now():%Y%m%d_%H%M%S}"
        shutil.copy2(a.db, backup)
        print(f"Backup: {backup}")
    t0 = time.time()

    con = sqlite3.connect(a.db, timeout=120)  # attende se un altro script sta scrivendo
    con.executescript(SCHEMA)
    colonne = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    for nome, tipo in (("duplicato_contenuto", "TEXT"), ("duplicato_migliore", "INTEGER")):
        if nome not in colonne:
            con.execute(f"ALTER TABLE files ADD COLUMN {nome} {tipo}")
            con.commit()
            print(f"Aggiunta la colonna files.{nome}")
    with con:  # impronte di file non più presenti, nel cestino o cambiati
        n = con.execute("""DELETE FROM impronte WHERE NOT EXISTS (
            SELECT 1 FROM files f WHERE f.dir = impronte.dir AND f.file = impronte.file
            AND f.cestino IS NULL AND f.size = impronte.size)""").rowcount
    if n:
        print(f"Rimosse {n} impronte di file non più presenti o cambiati.")

    filtro = f"cestino IS NULL AND size <> '0' AND lower(suffix) IN ({','.join('?' * len(SUFFISSI_IMMAGINE))})"
    parametri = list(SUFFISSI_IMMAGINE)
    if a.contenuto:
        valori = [v.strip() for v in a.contenuto.split(",") if v.strip()]
        filtro += f" AND contenuto IN ({','.join('?' * len(valori))})"
        parametri += valori
    immagini = con.execute(f"SELECT dir, file, size, md5sum, date_str, contenuto FROM files "
                           f"WHERE {filtro} ORDER BY dir, file", parametri).fetchall()
    if a.campione:
        immagini = sorted(random.Random(42).sample(immagini, min(a.campione, len(immagini))))
    dati = {(r[0], r[1]): r[2:] for r in immagini}  # (size, md5, date_str, contenuto)
    print(f"Immagini considerate: {len(immagini)}")

    # 1. impronte mancanti
    gia = {(d, f) for d, f in con.execute("SELECT dir, file FROM impronte")}
    da_fare = [k for k in dati if k not in gia]
    print(f"Impronte da calcolare: {len(da_fare)}")
    if da_fare:
        t1, errori, buffer = time.time(), 0, []

        def salva():
            with con:
                con.executemany("INSERT OR REPLACE INTO impronte (dir, file, size, phash, larghezza, "
                                "altezza, errore) VALUES (?,?,?,?,?,?,?)", buffer)
            buffer.clear()
        try:
            for d, f, h, larg, alt, err in in_parallelo(calcola_impronta, [(a.foto, d, f) for d, f in da_fare],
                                                        a.processi, "impronte"):
                buffer.append((d, f, dati[(d, f)][0], h, larg, alt, err or None))
                errori += bool(err)
                if len(buffer) >= 500:
                    salva()
        except KeyboardInterrupt:
            salva()
            sys.exit("Interrotto: le impronte calcolate sono salvate, rilancia per continuare.")
        salva()
        print(f"Impronte: {len(da_fare)} in {durata(time.time() - t1)}, {errori} immagini non leggibili")

    # 2. candidati
    righe = [r for r in con.execute("SELECT dir, file, phash, larghezza, altezza FROM impronte "
                                    "WHERE phash IS NOT NULL") if (r[0], r[1]) in dati]
    chiavi = [(r[0], r[1]) for r in righe]
    info = {(r[0], r[1]): (r[3], r[4], dati[(r[0], r[1])][0]) for r in righe}
    coppie = coppie_candidate(np.array([r[2] for r in righe], dtype=np.int64), a.soglia_hash) if righe else []
    print(f"Coppie candidate (pHash <= {a.soglia_hash} bit su 64): {len(coppie)}")

    # 3. verifica sui pixel
    servono = sorted({i for i, _, _ in coppie} | {j for _, j, _ in coppie})
    mappa = {}
    if servono:
        t2 = time.time()
        indice = {chiavi[i]: i for i in servono}
        try:
            for d, f, g in in_parallelo(contorni, [(a.foto, *chiavi[i]) for i in servono], a.processi, "verifiche"):
                if g is not None:
                    mappa[indice[(d, f)]] = g
        except KeyboardInterrupt:
            sys.exit("Interrotto.")
        print(f"Verifica di {len(servono)} immagini in {durata(time.time() - t2)}")

    def somiglianza(i, j):
        return float(mappa[i] @ mappa[j]) if i in mappa and j in mappa else -1.0

    simili = [(i, j) for i, j, _ in coppie if somiglianza(i, j) >= a.soglia_pixel]
    confermate = [(i, j) for i, j in simili if not scatti_diversi(chiavi[i], chiavi[j], info)]
    print(f"Coppie confermate: {len(confermate)}; scartate: {len(coppie) - len(simili)} con contorni "
          f"< {a.soglia_pixel}, {len(simili) - len(confermate)} raffiche (nomi da fotocamera diversi)")

    # 4. gruppi (union-find) e copia da tenere
    padre = {}

    def radice(x):
        while padre.setdefault(x, x) != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    for i, j in confermate:
        padre[radice(j)] = radice(i)
    gruppi = {}
    for x in list(padre):
        gruppi.setdefault(radice(x), []).append(x)

    hash_di = {(r[0], r[1]): r[2] for r in righe}
    risultati = []  # (tieni, [(copia, somiglianza)])
    for membri in gruppi.values():
        tieni = max(membri, key=lambda m: chiave_tenere(chiavi[m], info))
        copie = [(m, somiglianza(tieni, m)) for m in membri if m != tieni]
        copie = [(m, s) for m, s in copie  # di nuovo contro la migliore: niente catene A~B~C
                 if s >= a.soglia_pixel and not scatti_diversi(chiavi[tieni], chiavi[m], info)]
        if copie:
            risultati.append((tieni, sorted(copie, key=lambda c: -c[1])))
    risultati.sort(key=lambda r: (-len(r[1]), chiavi[r[0]]))

    ora = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(a.out, exist_ok=True)
    report = os.path.join(a.out, f"simili_{ora}.tsv")
    aggiornamenti = []
    stat = {"risoluzione diversa": 0, "stessa risoluzione": 0, "file identico": 0}
    with open(report, "w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["gruppo", "ruolo", "tipo", "percorso", "larghezza", "altezza", "size",
                    "dist_phash", "somiglianza", "date_str", "contenuto"])
        for n, (tieni, copie) in enumerate(risultati, 1):
            kt = chiavi[tieni]
            w.writerow([n, "migliore", "", f"{kt[0]}/{kt[1]}", *info[kt], "", "", dati[kt][2] or "", dati[kt][3] or ""])
            aggiornamenti.append((f"{kt[0]}/{kt[1]}", 1, *kt))
            for m, s in copie:
                k = chiavi[m]
                if dati[k][1] and dati[k][1] == dati[kt][1]:
                    tipo = "file identico"
                elif info[k][:2] != info[kt][:2]:
                    tipo = "risoluzione diversa"
                else:
                    tipo = "stessa risoluzione"
                stat[tipo] += 1
                dist = bin((hash_di[k] ^ hash_di[kt]) & (2 ** 64 - 1)).count("1")
                w.writerow([n, "copia", tipo, f"{k[0]}/{k[1]}", *info[k], dist, f"{s:.3f}",
                            dati[k][2] or "", dati[k][3] or ""])
                aggiornamenti.append((f"{kt[0]}/{kt[1]}", 0, *k))

    if not a.dry_run:
        with con:  # i gruppi si ricalcolano a ogni esecuzione, sulle immagini considerate
            con.executemany("UPDATE files SET duplicato_contenuto = NULL, duplicato_migliore = NULL "
                            "WHERE dir = ? AND file = ?", list(dati))
            con.executemany("UPDATE files SET duplicato_contenuto = ?, duplicato_migliore = ? "
                            "WHERE dir = ? AND file = ?", aggiornamenti)
    con.close()

    print(f"\nGruppi: {len(risultati)}, copie oltre alla migliore: {len(aggiornamenti) - len(risultati)}")
    for tipo, n in stat.items():
        print(f"  {tipo:20} {n}")
    print(f"Report: {report}")
    if a.dry_run:
        print("(dry-run: duplicato_contenuto e duplicato_migliore non modificate)")
    print(f"Tempo totale: {durata(time.time() - t0)}")


if __name__ == "__main__":
    main()
