#!/usr/bin/env python3
"""Trova video con lo stesso contenuto ma file diversi: altra risoluzione, ricompressi,
convertiti in un altro formato (MTS -> MP4), copie inviate con WhatsApp, ...

È il corrispondente di trova_simili.py per i video. Il controllo con md5 di aggiorna_db.py
trova solo le copie identiche byte per byte; questo script confronta ciò che si vede.

Come funziona (tutto in locale, sulla CPU, con OpenCV):
  1. impronta: per ogni video legge durata, fps e risoluzione (già ruotata secondo i metadati)
     ed estrae FOTOGRAMMI fotogrammi a posizioni fisse (1/32, 3/32, ... della durata).
     Di ognuno calcola il pHash a 64 bit, come per le foto. Due copie dello stesso video hanno
     fotogrammi quasi uguali nelle stesse posizioni, qualunque sia la risoluzione.
     I fotogrammi quasi uniformi (neri, bianchi) non contano. Le impronte restano nella
     tabella `impronte_video` e vengono calcolate una volta sola.
  2. candidati: coppie di video con durata quasi uguale (differenza <= --tolleranza-durata,
     almeno 0,3 s) e con la mediana delle distanze di Hamming tra i pHash dei fotogrammi corrispondenti
     <= --soglia-hash. Servono almeno metà dei fotogrammi validi in comune.
  3. verifica: per i video candidati si riaprono 8 fotogrammi (uno sì e uno no), ridotti a
     32x32 in scala di grigi, e si confrontano (correlazione) fotogramma per fotogramma.
     Conta la mediana: una copia ricompressa dà più di 0,95, due clip diversi girati nello
     stesso posto di solito meno di 0,9. I contorni usati per le foto non vanno bene qui:
     una copia WhatsApp a 640x352 di un video Full HD è troppo sfocata e scende sotto 0,8.
     Nelle prove sul catalogo le copie vere avevano durate che differivano al massimo di
     0,2 s, mentre clip diversi ma simili (raffiche di Live Photo, spezzoni di drone) 0,4 s o più.
  4. gruppi: le coppie confermate vengono unite in gruppi. In ogni gruppo la copia migliore
     è quella con più pixel; a parità, la più lunga, poi quella con più fotogrammi al secondo,
     poi quella fuori da a/, poi il file più grande. Ogni altra copia viene confrontata di
     nuovo con la migliore, così le catene A~B~C non uniscono video diversi.

Colonne scritte in `files` (ricalcolate a ogni esecuzione sui video considerati):
  duplicato_video          - per tutti i video di un gruppo, compreso il migliore: il percorso
                             (dir/file) della copia migliore. È la chiave del gruppo.
  duplicato_video_migliore - 1 sulla copia migliore, 0 sulle altre del gruppo, NULL fuori dai gruppi.
Sono separate da duplicato_contenuto/duplicato_migliore (le foto), così la pagina /duplicati
di foto-web, che mostra miniature di immagini, non riceve video.

Non riconosce video tagliati (inizio o fine diversi), montaggi o spezzoni di un video più
lungo: cerca gli stessi video, da capo a fondo.

Lo script NON sposta né cancella file: scrive solo il DB e il report
out/video_simili_<data_ora>.tsv, da controllare a mano.

Esempi (dalla cartella del progetto):
  scripts/.venv/bin/python scripts/trova_video_simili.py --campione 300 --dry-run
  scripts/.venv/bin/python scripts/trova_video_simili.py
"""

import argparse
import csv
import multiprocessing as mp
import os
import random
import shutil
import signal
import sqlite3
import sys
import time
from datetime import datetime

os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")  # niente avvisi del decoder sul terminale
os.environ.setdefault("OPENCV_LOG_LEVEL", "OFF")
import cv2
import numpy as np

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUFFISSI_VIDEO = ("mp4", "mov", "mts", "m2ts", "avi", "vob", "mpg", "mpeg", "3gp", "3gpp",
                  "mkv", "wmv", "m4v", "webm", "flv")

FOTOGRAMMI = 16          # fotogrammi per impronta, a (k + 0,5) / FOTOGRAMMI della durata
LATO_VERIFICA = 32       # lato dei fotogrammi confrontati nella verifica
SOGLIA_HASH = 10         # mediana dei bit diversi su 64 tra fotogrammi corrispondenti
SOGLIA_PIXEL = 0.90      # mediana della correlazione dei grigi: copie WhatsApp 0,92-0,99
TOLLERANZA_DURATA = 0.005 # differenza relativa di durata ammessa (minimo DURATA_MINIMA)
DURATA_MINIMA = 0.3      # secondi: le copie vere stanno entro 0,2 s
DEV_MINIMA = 4.0         # deviazione standard dei grigi sotto cui un fotogramma è "uniforme"

SCHEMA = """
CREATE TABLE IF NOT EXISTS impronte_video (
    dir TEXT NOT NULL,
    file TEXT NOT NULL,
    size TEXT,                -- per accorgersi se il file è cambiato
    durata REAL,              -- secondi; NULL = errore
    fps REAL,
    larghezza INTEGER,        -- dimensioni dei fotogrammi, già ruotate secondo i metadati
    altezza INTEGER,
    hash BLOB,                -- FOTOGRAMMI pHash da 64 bit (int64 little endian); 0 = non valido
    validi INTEGER,           -- maschera di bit: fotogramma k valido se il bit k è 1
    errore TEXT,
    PRIMARY KEY (dir, file)
);
"""


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="DB (default: %(default)s)")
    p.add_argument("--foto", default=os.path.join(PROGETTO, "foto"), help="cartella delle foto (default: %(default)s)")
    p.add_argument("--out", default=os.path.join(PROGETTO, "out"), help="cartella del report (default: %(default)s)")
    p.add_argument("--campione", type=int, default=0, help="considera solo N video scelti a caso")
    p.add_argument("--soglia-hash", type=int, default=SOGLIA_HASH,
                   help="mediana massima dei bit diversi tra pHash dei fotogrammi (default: %(default)s)")
    p.add_argument("--soglia-pixel", type=float, default=SOGLIA_PIXEL,
                   help="mediana minima della correlazione dei fotogrammi per confermare (default: %(default)s)")
    p.add_argument("--tolleranza-durata", type=float, default=TOLLERANZA_DURATA,
                   help=f"differenza relativa di durata ammessa, minimo {DURATA_MINIMA} s (default: %(default)s)")
    p.add_argument("--processi", type=int, default=max(1, (os.cpu_count() or 2) - 2),
                   help="processi di lavoro (default: %(default)s)")
    p.add_argument("--dry-run", action="store_true",
                   help="salva le impronte ma non scrive duplicato_video/duplicato_video_migliore "
                        "(il report viene scritto)")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


# ---------------------------------------------------------------- processi di lavoro

def _inizializza():
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C lo gestisce il processo principale
    cv2.setNumThreads(1)


def percorso_file(radice, d, f):
    return os.path.join(radice, d[2:] if d.startswith("./") else "", f)


def _apri(radice, d, f):
    """VideoCapture aperto, durata in secondi e fps."""
    v = cv2.VideoCapture(percorso_file(radice, d, f))
    if not v.isOpened():
        raise OSError("il video non si apre")
    fps = v.get(cv2.CAP_PROP_FPS) or 0.0
    n = v.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
    durata = n / fps if fps > 0 and n > 0 else 0.0
    if durata <= 0:
        v.release()
        raise OSError("durata sconosciuta")
    return v, durata, fps


def _fotogrammi(v, durata, indici):
    """(k, fotogramma in grigi o None) per le posizioni k richieste."""
    for k in indici:
        v.set(cv2.CAP_PROP_POS_MSEC, durata * 1000 * (k + 0.5) / FOTOGRAMMI)
        ok, fr = v.read()
        yield k, cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY) if ok and fr is not None else None


def phash(grigi):
    """pHash classico: DCT del fotogramma 32x32, 8x8 frequenze basse confrontate con la mediana."""
    x = cv2.resize(grigi, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(x)[:8, :8].flatten()
    bit = dct > np.median(dct[1:])  # la componente continua (luminosità media) non conta
    valore = int("".join("1" if b else "0" for b in bit), 2)
    return valore - (1 << 64) if valore >= (1 << 63) else valore


def calcola_impronta(args):
    radice, d, f = args
    try:
        v, durata, fps = _apri(radice, d, f)
        try:
            hash_, validi, forma = [0] * FOTOGRAMMI, 0, None
            for k, g in _fotogrammi(v, durata, range(FOTOGRAMMI)):
                if g is None:
                    continue
                forma = g.shape
                if float(g.std()) >= DEV_MINIMA:
                    hash_[k] = phash(g)
                    validi |= 1 << k
        finally:
            v.release()
        if forma is None:
            raise OSError("nessun fotogramma leggibile")
        blob = np.array(hash_, dtype="<i8").tobytes()
        return d, f, durata, fps, forma[1], forma[0], blob, validi, ""
    except Exception as e:
        return d, f, None, None, None, None, None, None, f"{type(e).__name__}: {e}"[:200]


INDICI_VERIFICA = range(1, FOTOGRAMMI, 2)


def miniature(args):
    """{k: fotogramma LATO_VERIFICA x LATO_VERIFICA in grigi, normalizzato} per INDICI_VERIFICA."""
    radice, d, f = args
    mappe = {}
    try:
        v, durata, _ = _apri(radice, d, f)
        try:
            for k, g in _fotogrammi(v, durata, INDICI_VERIFICA):
                if g is None or float(g.std()) < DEV_MINIMA:
                    continue
                x = cv2.resize(g, (LATO_VERIFICA, LATO_VERIFICA), interpolation=cv2.INTER_AREA).astype(np.float32)
                m = x - x.mean()
                n = np.linalg.norm(m)
                if n:
                    mappe[k] = (m / n).ravel()
        finally:
            v.release()
    except Exception:
        pass
    return d, f, mappe


# ---------------------------------------------------------------- confronto

def coppie_candidate(durate, hash_, validi, soglia, tolleranza):
    """(i, j, mediana dei bit diversi) per le coppie con durata simile e fotogrammi simili.
    durate già ordinate in modo crescente."""
    h = hash_.view(np.uint64)
    minimo_comuni = FOTOGRAMMI // 2
    risultato = []
    fine = 0
    for i in range(len(durate)):
        limite = durate[i] + max(DURATA_MINIMA, tolleranza * durate[i])
        fine = max(fine, i + 1)
        while fine < len(durate) and durate[fine] <= limite:
            fine += 1
        if fine == i + 1:
            continue
        jj = np.arange(i + 1, fine)
        comuni = validi[i] & validi[jj]  # (n, FOTOGRAMMI) booleani
        dist = np.bitwise_count(h[i][None, :] ^ h[jj]).astype(np.float32)
        dist[~comuni] = np.nan
        quanti = comuni.sum(axis=1)
        buoni = quanti >= minimo_comuni
        if not buoni.any():
            continue
        mediane = np.full(len(jj), np.inf, dtype=np.float32)
        mediane[buoni] = np.nanmedian(dist[buoni], axis=1)
        for j, m in zip(jj[mediane <= soglia].tolist(), mediane[mediane <= soglia].tolist()):
            risultato.append((i, j, m))
    return risultato


def chiave_tenere(k, info):
    """Più grande = copia da tenere: più pixel, più lunga, più fps, fuori da a/, file più grande."""
    d, _ = k
    larghezza, altezza, durata, fps, size = info[k]
    fuori_da_a = not (d == "./a" or d.startswith("./a/"))
    return ((larghezza or 0) * (altezza or 0), round(durata or 0, 1), round(fps or 0), fuori_da_a, int(size or 0))


def durata_testo(sec):
    return f"{int(sec // 60)}m{int(sec % 60):02d}s"


def in_parallelo(funzione, lavori, processi, etichetta):
    """Esegue funzione sui lavori con un Pool e mostra l'avanzamento. Ctrl+C: esce."""
    t0, fatte = time.time(), 0
    with mp.Pool(processi, initializer=_inizializza) as pool:
        try:
            for r in pool.imap_unordered(funzione, lavori, chunksize=1):
                fatte += 1
                yield r
                if fatte % 20 == 0 or fatte == len(lavori):
                    v = fatte / max(time.time() - t0, 1e-6)
                    print(f"\r  {fatte}/{len(lavori)} {etichetta}  {v:.2f} video/s  "
                          f"tempo restante ~{durata_testo((len(lavori) - fatte) / v)}   ", end="", flush=True)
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
    for nome, tipo in (("duplicato_video", "TEXT"), ("duplicato_video_migliore", "INTEGER")):
        if nome not in colonne:
            con.execute(f"ALTER TABLE files ADD COLUMN {nome} {tipo}")
            con.commit()
            print(f"Aggiunta la colonna files.{nome}")
    with con:  # impronte di file non più presenti, nel cestino o cambiati
        n = con.execute("""DELETE FROM impronte_video WHERE NOT EXISTS (
            SELECT 1 FROM files f WHERE f.dir = impronte_video.dir AND f.file = impronte_video.file
            AND f.cestino IS NULL AND f.size = impronte_video.size)""").rowcount
    if n:
        print(f"Rimosse {n} impronte di file non più presenti o cambiati.")

    filtro = f"cestino IS NULL AND size <> '0' AND lower(suffix) IN ({','.join('?' * len(SUFFISSI_VIDEO))})"
    video = con.execute(f"SELECT dir, file, size, md5sum, date_str FROM files WHERE {filtro} "
                        f"ORDER BY dir, file", SUFFISSI_VIDEO).fetchall()
    if a.campione:
        video = sorted(random.Random(42).sample(video, min(a.campione, len(video))))
    dati = {(r[0], r[1]): r[2:] for r in video}  # (size, md5, date_str)
    print(f"Video considerati: {len(video)}")

    # 1. impronte mancanti (prima i file piccoli: l'avanzamento si vede subito)
    gia = {(d, f) for d, f in con.execute("SELECT dir, file FROM impronte_video")}
    da_fare = sorted((k for k in dati if k not in gia), key=lambda k: int(dati[k][0]))
    print(f"Impronte da calcolare: {len(da_fare)}")
    if da_fare:
        t1, errori, buffer = time.time(), 0, []

        def salva():
            with con:
                con.executemany("INSERT OR REPLACE INTO impronte_video (dir, file, size, durata, fps, "
                                "larghezza, altezza, hash, validi, errore) VALUES (?,?,?,?,?,?,?,?,?,?)", buffer)
            buffer.clear()
        try:
            for d, f, dur, fps, larg, alt, blob, val, err in in_parallelo(
                    calcola_impronta, [(a.foto, d, f) for d, f in da_fare], a.processi, "impronte"):
                buffer.append((d, f, dati[(d, f)][0], dur, fps, larg, alt, blob, val, err or None))
                errori += bool(err)
                if len(buffer) >= 20:
                    salva()
        except KeyboardInterrupt:
            salva()
            sys.exit("Interrotto: le impronte calcolate sono salvate, rilancia per continuare.")
        salva()
        print(f"Impronte: {len(da_fare)} in {durata_testo(time.time() - t1)}, {errori} video non leggibili")

    # 2. candidati
    righe = sorted((r for r in con.execute(
        "SELECT dir, file, durata, fps, larghezza, altezza, hash, validi FROM impronte_video "
        "WHERE durata IS NOT NULL") if (r[0], r[1]) in dati), key=lambda r: r[2])
    chiavi = [(r[0], r[1]) for r in righe]
    info = {(r[0], r[1]): (r[4], r[5], r[2], r[3], dati[(r[0], r[1])][0]) for r in righe}
    coppie = []
    if righe:
        durate = np.array([r[2] for r in righe], dtype=np.float64)
        hash_ = np.stack([np.frombuffer(r[6], dtype="<i8") for r in righe])
        validi = np.array([[(r[7] >> k) & 1 for k in range(FOTOGRAMMI)] for r in righe], dtype=bool)
        coppie = coppie_candidate(durate, hash_, validi, a.soglia_hash, a.tolleranza_durata)
    print(f"Coppie candidate (durata simile, pHash dei fotogrammi <= {a.soglia_hash} bit su 64): {len(coppie)}")

    # 3. verifica sui fotogrammi
    servono = sorted({i for i, _, _ in coppie} | {j for _, j, _ in coppie})
    mappe = {}
    if servono:
        t2 = time.time()
        indice = {chiavi[i]: i for i in servono}
        try:
            for d, f, m in in_parallelo(miniature, [(a.foto, *chiavi[i]) for i in servono], a.processi, "verifiche"):
                mappe[indice[(d, f)]] = m
        except KeyboardInterrupt:
            sys.exit("Interrotto.")
        print(f"Verifica di {len(servono)} video in {durata_testo(time.time() - t2)}")

    def somiglianza(i, j):
        mi, mj = mappe.get(i, {}), mappe.get(j, {})
        valori = [float(mi[k] @ mj[k]) for k in mi.keys() & mj.keys()]
        return float(np.median(valori)) if len(valori) >= len(INDICI_VERIFICA) // 2 else -1.0

    confermate = [(i, j) for i, j, _ in coppie if somiglianza(i, j) >= a.soglia_pixel]
    print(f"Coppie confermate: {len(confermate)}; scartate: {len(coppie) - len(confermate)} "
          f"con fotogrammi < {a.soglia_pixel}")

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

    mediana_hash = {(i, j): m for i, j, m in coppie}
    risultati = []  # (tieni, [(copia, somiglianza)])
    for membri in gruppi.values():
        tieni = max(membri, key=lambda m: chiave_tenere(chiavi[m], info))
        copie = [(m, somiglianza(tieni, m)) for m in membri if m != tieni]
        copie = [(m, s) for m, s in copie if s >= a.soglia_pixel]  # di nuovo contro la migliore
        if copie:
            risultati.append((tieni, sorted(copie, key=lambda c: -c[1])))
    risultati.sort(key=lambda r: (-len(r[1]), chiavi[r[0]]))

    ora = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(a.out, exist_ok=True)
    report = os.path.join(a.out, f"video_simili_{ora}.tsv")
    aggiornamenti = []
    stat = {"risoluzione diversa": [0, 0], "stessa risoluzione": [0, 0], "file identico": [0, 0]}
    with open(report, "w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["gruppo", "ruolo", "tipo", "percorso", "larghezza", "altezza", "durata", "fps", "size",
                    "mediana_phash", "somiglianza", "date_str"])
        for n, (tieni, copie) in enumerate(risultati, 1):
            kt = chiavi[tieni]
            lt, at, dt, ft, st = info[kt]
            w.writerow([n, "migliore", "", f"{kt[0]}/{kt[1]}", lt, at, f"{dt:.1f}", f"{ft:.2f}", st,
                        "", "", dati[kt][2] or ""])
            aggiornamenti.append((f"{kt[0]}/{kt[1]}", 1, *kt))
            for m, s in copie:
                k = chiavi[m]
                lc, ac, dc, fc, sc = info[k]
                if dati[k][1] and dati[k][1] == dati[kt][1]:
                    tipo = "file identico"
                elif (lc, ac) != (lt, at):
                    tipo = "risoluzione diversa"
                else:
                    tipo = "stessa risoluzione"
                stat[tipo][0] += 1
                stat[tipo][1] += int(sc or 0)
                mh = mediana_hash.get((min(m, tieni), max(m, tieni)))
                w.writerow([n, "copia", tipo, f"{k[0]}/{k[1]}", lc, ac, f"{dc:.1f}", f"{fc:.2f}", sc,
                            "" if mh is None else f"{mh:.1f}", f"{s:.3f}", dati[k][2] or ""])
                aggiornamenti.append((f"{kt[0]}/{kt[1]}", 0, *k))

    if not a.dry_run:
        with con:  # i gruppi si ricalcolano a ogni esecuzione, sui video considerati
            con.executemany("UPDATE files SET duplicato_video = NULL, duplicato_video_migliore = NULL "
                            "WHERE dir = ? AND file = ?", list(dati))
            con.executemany("UPDATE files SET duplicato_video = ?, duplicato_video_migliore = ? "
                            "WHERE dir = ? AND file = ?", aggiornamenti)
    con.close()

    print(f"\nGruppi: {len(risultati)}, copie oltre alla migliore: {len(aggiornamenti) - len(risultati)}")
    for tipo, (n, byte) in stat.items():
        print(f"  {tipo:20} {n:5}  {byte / 2 ** 30:7.2f} GiB")
    totale = sum(b for _, b in stat.values())
    print(f"Spazio occupato dalle copie: {totale / 2 ** 30:.2f} GiB")
    print(f"Report: {report}")
    if a.dry_run:
        print("(dry-run: duplicato_video e duplicato_video_migliore non modificate)")
    print(f"Tempo totale: {durata_testo(time.time() - t0)}")


if __name__ == "__main__":
    main()
