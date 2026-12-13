#!/usr/bin/env python3
"""Estrae i visi dalle foto con persone e li raggruppa per somiglianza.

Analizza le immagini con `files.contenuto` = 'una_persona' o 'piu_persone'
(classificate da scripts/analizza_immagini.py) e per ogni viso trovato scrive una
riga nella tabella `visi`, con:
  - il riferimento alla foto (dir, file) e la posizione del viso (x, y, w, h);
  - la miniatura del viso, salvata in visi/<id>.jpg (colonna `miniatura`);
  - una descrizione automatica: fascia d'età, espressione, occhiali, foto e data;
  - l'impronta del viso (embedding) usata per il confronto;
  - il gruppo: visi simili, quindi probabilmente della stessa persona, hanno lo
    stesso numero; NULL se il viso non somiglia abbastanza a nessun altro.
In `files.n_visi` scrive quanti visi sono stati trovati (NULL = foto non ancora analizzata).

Come funziona (tutto in locale, sulla CPU: le immagini non escono dal PC):
  1. YuNet (OpenCV) trova i visi;
  2. SFace (OpenCV) calcola per ogni viso un'impronta di 128 numeri;
  3. CLIP (già usato da analizza_immagini.py) produce la descrizione;
  4. un raggruppamento gerarchico "average" (scikit-learn) unisce le impronte simili.
I modelli YuNet e SFace sono in scripts/modelli/.

L'estrazione è incrementale e riprendibile (Ctrl+C e rilancio): elabora solo le
foto con n_visi NULL. Il raggruppamento invece viene rifatto ogni volta su tutti i
visi, quindi i numeri dei gruppi possono cambiare tra un'esecuzione e l'altra.

Esempi (dalla cartella del progetto):
  scripts/.venv/bin/python scripts/analizza_visi.py --limite 200
  scripts/.venv/bin/python scripts/analizza_visi.py
  scripts/.venv/bin/python scripts/analizza_visi.py --solo-raggruppa --soglia 0.5
"""

import argparse
import io
import multiprocessing as mp
import os
import random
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
    pass

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelli")
MODELLO_RILEVATORE = os.path.join(MODELLI, "face_detection_yunet_2023mar.onnx")
MODELLO_IMPRONTA = os.path.join(MODELLI, "face_recognition_sface_2021dec.onnx")

Image.MAX_IMAGE_PIXELS = None
ImageFile.LOAD_TRUNCATED_IMAGES = True

CONTENUTI_CON_PERSONE = ("una_persona", "piu_persone")
LATO_MAX = 1280           # lato massimo dell'immagine su cui cercare i visi
SOGLIA_VISO = 0.90        # confidenza minima di YuNet
LATO_MIN_VISO = 40        # visi più piccoli (in pixel, a LATO_MAX) danno impronte inaffidabili
LATO_MINIATURA = 160      # miniatura quadrata, in pixel
MARGINE_MINIATURA = 0.35  # margine attorno al viso nella miniatura (35% del lato)

# Raggruppamento: due gruppi di visi si uniscono se la somiglianza coseno media delle
# loro impronte è >= SOGLIA_GRUPPO (OpenCV indica 0.363 come soglia "stessa persona"
# tra due singoli visi SFace). Più alta = gruppi più piccoli ma più puliti.
# I gruppi con meno di MIN_VISI_GRUPPO visi non vengono numerati (gruppo NULL).
SOGLIA_GRUPPO = 0.45
MIN_VISI_GRUPPO = 3
MAX_VISI_RAGGRUPPAMENTO = 50_000  # oltre, la memoria necessaria supera ~20 GB

# Descrizione: CLIP sceglie, per ogni attributo, la frase più probabile
ATTRIBUTI = {
    "eta": {
        "neonato o bambino piccolo": "a close-up photo of the face of a baby or toddler",
        "bambino": "a close-up photo of the face of a child",
        "ragazzo": "a close-up photo of the face of a teenager",
        "adulto": "a close-up photo of the face of an adult",
        "anziano": "a close-up photo of the face of an elderly person",
    },
    "espressione": {
        "sorridente": "a close-up photo of a smiling face",
        "serio": "a close-up photo of a face with a neutral expression",
    },
    "occhiali": {
        "con occhiali": "a close-up photo of a face wearing eyeglasses",
        "con occhiali da sole": "a close-up photo of a face wearing sunglasses",
        "": "a close-up photo of a face without glasses",
    },
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS visi (
    id          INTEGER PRIMARY KEY,
    dir         TEXT NOT NULL,      -- foto di provenienza: files(dir, file)
    file        TEXT NOT NULL,
    x           INTEGER,            -- riquadro del viso, in pixel dell'immagine originale
    y           INTEGER,            -- (già ruotata secondo l'orientamento EXIF)
    w           INTEGER,
    h           INTEGER,
    confidenza  REAL,               -- confidenza del rilevatore (0-1)
    gruppo      INTEGER,            -- visi simili = stesso numero; NULL = non raggruppato
    miniatura   TEXT,               -- percorso della miniatura, relativo al progetto
    descrizione TEXT,               -- descrizione automatica
    embedding   BLOB                -- impronta SFace: 128 float32
);
CREATE INDEX IF NOT EXISTS visi_file ON visi(dir, file);
CREATE INDEX IF NOT EXISTS visi_gruppo ON visi(gruppo);
"""


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="DB (default: %(default)s)")
    p.add_argument("--foto", default=os.path.join(PROGETTO, "foto"), help="cartella delle foto (default: %(default)s)")
    p.add_argument("--miniature", default=os.path.join(PROGETTO, "visi"),
                   help="cartella delle miniature (default: %(default)s)")
    p.add_argument("--limite", type=int, default=0, help="analizza al massimo N foto (0 = tutte)")
    p.add_argument("--campione", type=int, default=0, help="analizza N foto scelte a caso")
    p.add_argument("--solo-raggruppa", action="store_true", help="non cerca visi nuovi, rifà solo i gruppi")
    p.add_argument("--rianalizza", action="store_true",
                   help="cancella tutti i visi e le miniature e rianalizza tutte le foto")
    p.add_argument("--soglia", type=float, default=SOGLIA_GRUPPO,
                   help="somiglianza minima tra visi dello stesso gruppo (default: %(default)s)")
    p.add_argument("--min-visi", type=int, default=MIN_VISI_GRUPPO,
                   help="visi minimi per formare un gruppo (default: %(default)s)")
    p.add_argument("--processi", type=int, default=max(1, (os.cpu_count() or 2) - 2),
                   help="processi che analizzano le foto in parallelo (default: %(default)s)")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


# ---------------------------------------------------------------- processi di lavoro

_rilevatore = None
_impronta = None


def _inizializza():
    global _rilevatore, _impronta
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C lo gestisce il processo principale
    cv2.setNumThreads(1)
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)  # nasconde gli avvisi "setPreferableTarget" di OpenCV 5
    _rilevatore = cv2.FaceDetectorYN.create(MODELLO_RILEVATORE, "", (320, 320), SOGLIA_VISO, 0.3, 5000)
    _impronta = cv2.FaceRecognizerSF.create(MODELLO_IMPRONTA, "")


def _apri(percorso):
    """Immagine RGB orientata, ridotta a LATO_MAX, e fattore per tornare alle dimensioni originali."""
    with Image.open(percorso) as img:
        larghezza_orig, altezza_orig = img.size
        orientamento = img.getexif().get(0x0112, 1)
        if orientamento in (5, 6, 7, 8):  # ruotata di 90°: larghezza e altezza si scambiano
            larghezza_orig, altezza_orig = altezza_orig, larghezza_orig
        img.draft("RGB", (LATO_MAX, LATO_MAX))
        img = ImageOps.exif_transpose(img)
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail((LATO_MAX, LATO_MAX))
        return img, larghezza_orig / img.width


def _miniatura(img, x, y, w, h):
    lato = max(w, h) * (1 + 2 * MARGINE_MINIATURA)
    cx, cy = x + w / 2, y + h / 2
    box = (int(cx - lato / 2), int(cy - lato / 2), int(cx + lato / 2), int(cy + lato / 2))
    ritaglio = img.crop(box).resize((LATO_MINIATURA, LATO_MINIATURA), Image.LANCZOS)
    buf = io.BytesIO()
    ritaglio.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def analizza_foto(args):
    """Eseguita nei processi di lavoro. Restituisce (dir, file, errore, [viso, ...])."""
    radice, d, f = args
    percorso = os.path.join(radice, d[2:] if d.startswith("./") else "", f)
    try:
        img, scala = _apri(percorso)
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        _rilevatore.setInputSize((bgr.shape[1], bgr.shape[0]))
        _, trovati = _rilevatore.detect(bgr)
        visi = []
        for riga in (trovati if trovati is not None else []):
            x, y, w, h = (float(v) for v in riga[:4])
            if min(w, h) < LATO_MIN_VISO:
                continue
            allineato = _impronta.alignCrop(bgr, riga)
            emb = _impronta.feature(allineato).flatten().astype(np.float32)
            emb /= np.linalg.norm(emb) or 1.0
            visi.append({
                "box": tuple(int(round(v * scala)) for v in (x, y, w, h)),
                "confidenza": float(riga[14]),
                "embedding": emb.tobytes(),
                "miniatura": _miniatura(img, x, y, w, h),
            })
        visi.sort(key=lambda v: v["box"][0])  # da sinistra a destra
        return d, f, "", visi
    except Exception as e:
        return d, f, f"{type(e).__name__}: {e}"[:200], []


# ---------------------------------------------------------------- descrizione (CLIP)

class Descrittore:
    def __init__(self):
        import open_clip
        import torch
        self.torch = torch
        torch.set_num_threads(2)
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(
            "ViT-B-32", pretrained="laion2b_s34b_b79k")
        self.model.eval()
        tok = open_clip.get_tokenizer("ViT-B-32")
        self.attributi = []
        with torch.no_grad():
            for nome, scelte in ATTRIBUTI.items():
                etichette = list(scelte)
                emb = self.model.encode_text(tok(list(scelte.values())))
                self.attributi.append((etichette, emb / emb.norm(dim=-1, keepdim=True)))

    def __call__(self, miniature):
        """Lista di JPEG -> lista di frasi tipo 'adulto, sorridente, con occhiali'."""
        if not miniature:
            return []
        torch = self.torch
        x = torch.stack([self.preprocess(Image.open(io.BytesIO(m)).convert("RGB")) for m in miniature])
        with torch.no_grad():
            emb = self.model.encode_image(x)
            emb /= emb.norm(dim=-1, keepdim=True)
            scelte = [(etichette, (100.0 * emb @ testo.T).argmax(dim=-1).tolist())
                      for etichette, testo in self.attributi]
        return [", ".join(e for e in (etichette[idx[i]] for etichette, idx in scelte) if e)
                for i in range(len(miniature))]


def data_leggibile(date_str):
    s = (date_str or "").strip()
    if len(s) >= 10 and s[4] == ":" and s[7] == ":" and s[:4] != "0000":
        return f"{s[8:10]}/{s[5:7]}/{s[:4]}"
    if len(s) >= 8 and s[:8].isdigit() and 1900 <= int(s[:4]) <= datetime.now().year:
        return f"{s[6:8]}/{s[4:6]}/{s[:4]}"
    return ""


def percorso_foto(d, f):
    return "foto/" + f if d == "." else "foto" + d[1:] + "/" + f


# ---------------------------------------------------------------- raggruppamento

def raggruppa(con, soglia, min_visi):
    # Raggruppamento gerarchico "average": due gruppi si uniscono solo se la somiglianza
    # MEDIA tra tutti i loro visi supera la soglia. Evita l'effetto catena di metodi come
    # DBSCAN (A simile a B, B simile a C... e bambini diversi finiscono insieme).
    # Calcola tutte le distanze a coppie: ~5 GB di RAM per 25.000 visi, ~13 GB per 40.000.
    from sklearn.cluster import AgglomerativeClustering

    righe = con.execute("SELECT id, embedding FROM visi").fetchall()
    if len(righe) < 2:
        return 0, 0
    if len(righe) > MAX_VISI_RAGGRUPPAMENTO:
        print(f"Troppi visi per il raggruppamento ({len(righe)} > {MAX_VISI_RAGGRUPPAMENTO}): "
              "servirebbe troppa memoria. Gruppi non aggiornati.")
        return 0, 0
    ids = [r[0] for r in righe]
    X = np.frombuffer(b"".join(r[1] for r in righe), dtype=np.float32).reshape(len(righe), -1)
    print(f"Raggruppamento di {len(ids)} visi (soglia {soglia}, minimo {min_visi} visi) ...", flush=True)
    etichette = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                        distance_threshold=1 - soglia).fit_predict(X)

    # Numera i gruppi dal più grande (1) al più piccolo; quelli con meno di min_visi -> NULL
    dimensioni = {}
    for e in etichette:
        dimensioni[e] = dimensioni.get(e, 0) + 1
    dimensioni = {e: n for e, n in dimensioni.items() if n >= min_visi}
    ordine = {e: i + 1 for i, e in enumerate(sorted(dimensioni, key=lambda e: -dimensioni[e]))}
    with con:
        con.executemany("UPDATE visi SET gruppo = ? WHERE id = ?",
                        [(ordine.get(e), i) for i, e in zip(ids, etichette)])
    raggruppati = sum(dimensioni.values())
    return len(dimensioni), raggruppati


# ---------------------------------------------------------------- principale

def durata(sec):
    sec = int(sec)
    return f"{sec // 3600}h{sec % 3600 // 60:02d}m" if sec >= 3600 else f"{sec // 60}m{sec % 60:02d}s"


def main():
    a = parse_args()
    for m in (MODELLO_RILEVATORE, MODELLO_IMPRONTA):
        if not os.path.isfile(m):
            sys.exit(f"Modello mancante: {m} (vedi README, sezione visi)")
    if not os.path.isdir(a.foto):
        sys.exit(f"Cartella non trovata: {a.foto}")
    if not os.path.isfile(a.db):
        sys.exit(f"DB non trovato: {a.db} (il DB sta in db/foto.sqlite, vedi README)")

    if not a.no_backup:
        backup = f"{a.db}.bak-{datetime.now():%Y%m%d_%H%M%S}"
        shutil.copy2(a.db, backup)
        print(f"Backup: {backup}")

    con = sqlite3.connect(a.db, timeout=120)  # attende se un altro script sta scrivendo
    con.executescript(SCHEMA)
    colonne = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    if "contenuto" not in colonne:
        sys.exit("Manca files.contenuto: esegui prima scripts/analizza_immagini.py")
    if "n_visi" not in colonne:
        con.execute("ALTER TABLE files ADD COLUMN n_visi INTEGER")
        con.commit()
        print("Aggiunta la colonna files.n_visi")
    os.makedirs(a.miniature, exist_ok=True)
    cartella_rel = os.path.relpath(a.miniature, PROGETTO)

    def cancella_visi(where, params=()):
        """Cancella righe di visi e le relative miniature."""
        for (m,) in con.execute(f"SELECT miniatura FROM visi WHERE {where}", params):
            if m:
                try:
                    os.remove(os.path.join(PROGETTO, m))
                except FileNotFoundError:
                    pass
        con.execute(f"DELETE FROM visi WHERE {where}", params)

    with con:
        if a.rianalizza:
            cancella_visi("1 = 1")
            con.execute("UPDATE files SET n_visi = NULL")
            print("Cancellati tutti i visi: rianalisi completa.")
        # Visi di foto non più presenti, spostate nel cestino o non più classificate con persone
        segn = ",".join("?" * len(CONTENUTI_CON_PERSONE))
        orfani = f"""NOT EXISTS (SELECT 1 FROM files f WHERE f.dir = visi.dir AND f.file = visi.file
                     AND f.cestino IS NULL AND f.contenuto IN ({segn}))"""
        n_orfani = con.execute(f"SELECT COUNT(*) FROM visi WHERE {orfani}", CONTENUTI_CON_PERSONE).fetchone()[0]
        if n_orfani:
            cancella_visi(orfani, CONTENUTI_CON_PERSONE)
            print(f"Rimossi {n_orfani} visi di foto non più presenti o non più con persone.")
        con.execute(f"UPDATE files SET n_visi = NULL WHERE n_visi IS NOT NULL "
                    f"AND (cestino IS NOT NULL OR contenuto IS NULL OR contenuto NOT IN ({segn}))",
                    CONTENUTI_CON_PERSONE)

    if not a.solo_raggruppa:
        segn = ",".join("?" * len(CONTENUTI_CON_PERSONE))
        foto = con.execute(
            f"SELECT dir, file, date_str FROM files WHERE cestino IS NULL AND n_visi IS NULL "
            f"AND contenuto IN ({segn}) ORDER BY dir, file", CONTENUTI_CON_PERSONE).fetchall()
        if a.campione:
            foto = random.Random(42).sample(foto, min(a.campione, len(foto)))
        if a.limite:
            foto = foto[:a.limite]
        print(f"Foto da analizzare: {len(foto)}")
        if foto:
            estrai(con, a, foto, cartella_rel)

    n_gruppi, n_raggruppati = raggruppa(con, a.soglia, a.min_visi)
    tot = con.execute("SELECT COUNT(*) FROM visi").fetchone()[0]
    foto_analizzate = con.execute("SELECT COUNT(*) FROM files WHERE n_visi IS NOT NULL").fetchone()[0]
    print(f"\nVisi nel DB: {tot} da {foto_analizzate} foto analizzate")
    print(f"Gruppi: {n_gruppi} (con {n_raggruppati} visi); visi non raggruppati: {tot - n_raggruppati}")
    for g, n in con.execute("SELECT gruppo, COUNT(*) FROM visi WHERE gruppo IS NOT NULL "
                            "GROUP BY gruppo ORDER BY gruppo LIMIT 10"):
        print(f"  gruppo {g:4d}: {n} visi")
    con.close()


def estrai(con, a, foto, cartella_rel):
    descrittore = Descrittore()
    radice = os.path.realpath(a.foto)
    date = {(d, f): ds for d, f, ds in foto}
    interrotto = False

    def ferma(*_):
        nonlocal interrotto
        interrotto = True
        print("\nInterruzione richiesta: salvo e passo al raggruppamento ...", flush=True)

    signal.signal(signal.SIGINT, ferma)
    inizio, fatte, n_visi, n_errori = time.time(), 0, 0, 0
    pendenti = []

    def salva(blocco):
        nonlocal n_visi
        descrizioni = descrittore([v["miniatura"] for _, _, _, visi in blocco for v in visi])
        k = 0
        with con:
            for d, f, err, visi in blocco:
                quando = data_leggibile(date[(d, f)])
                for i, v in enumerate(visi, 1):
                    x, y, w, h = v["box"]
                    testo = (f"{descrizioni[k].capitalize() or 'Viso'}. "
                             f"Viso {i} di {len(visi)} in {percorso_foto(d, f)}"
                             f"{', ' + quando if quando else ''}.")
                    k += 1
                    cur = con.execute(
                        "INSERT INTO visi (dir, file, x, y, w, h, confidenza, descrizione, embedding) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (d, f, x, y, w, h, v["confidenza"], testo, v["embedding"]))
                    nome = os.path.join(cartella_rel, f"{cur.lastrowid:06d}.jpg")
                    with open(os.path.join(PROGETTO, nome), "wb") as fh:
                        fh.write(v["miniatura"])
                    con.execute("UPDATE visi SET miniatura = ? WHERE id = ?", (nome, cur.lastrowid))
                    n_visi += 1
                # una foto illeggibile resta NULL: verrà ritentata alla prossima esecuzione
                if not err:
                    con.execute("UPDATE files SET n_visi = ? WHERE dir = ? AND file = ?", (len(visi), d, f))

    with mp.Pool(a.processi, initializer=_inizializza) as pool:
        for risultato in pool.imap(analizza_foto, [(radice, d, f) for d, f, _ in foto], chunksize=4):
            pendenti.append(risultato)
            n_errori += bool(risultato[2])
            fatte += 1
            if len(pendenti) >= 32 or fatte == len(foto) or interrotto:
                salva(pendenti)
                pendenti = []
                trascorso = time.time() - inizio
                print(f"\r  {fatte}/{len(foto)} foto  {n_visi} visi  {fatte / trascorso:.1f} foto/s  "
                      f"tempo restante ~{durata((len(foto) - fatte) * trascorso / fatte)}   ",
                      end="", flush=True)
            if interrotto:
                pool.terminate()
                break
    print(f"\nEstrazione: {fatte} foto, {n_visi} visi nuovi, {n_errori} foto non leggibili, "
          f"in {durata(time.time() - inizio)}")


if __name__ == "__main__":
    main()
