#!/usr/bin/env python3
"""Classifica il contenuto delle immagini di foto/ e lo salva nella colonna `contenuto`.

Valori di `contenuto`:
  una_persona - nella foto c'è una sola persona ben visibile (ritratto, selfie, ...)
  piu_persone - nella foto ci sono due o più persone ben visibili (gruppi, feste, ...)
  documento  - scansione o foto di un documento, foglio, ricevuta, tessera, mappa
  panorama   - paesaggio, mare, montagna, vista di città, senza persone in evidenza
  altro      - tutto il resto (oggetti, animali, cibo, interni, edifici, screenshot, ...)
  errore     - immagine non leggibile
  NULL       - non ancora analizzata

Come funziona (tutto in locale, sulla CPU: le immagini non escono dal PC):
  1. un rilevatore di oggetti (Faster R-CNN MobileNetV3, addestrato su COCO) cerca
     persone nell'immagine e conta quelle abbastanza sicure e grandi:
     una -> una_persona, due o più -> piu_persone
  2. altrimenti CLIP (OpenCLIP ViT-B-32) confronta l'immagine con descrizioni testuali
     e sceglie tra documento, panorama e altro
I modelli vengono scaricati una sola volta, al primo avvio (~400 MB in ~/.cache).

L'analisi è riprendibile: elabora solo le immagini con `contenuto` NULL (o con un
valore non più previsto, es. il vecchio "persone") e salva nel DB a ogni blocco,
quindi si può interrompere con Ctrl+C e rilanciare.

Esempi (dalla cartella del progetto):
  scripts/.venv/bin/python scripts/analizza_immagini.py --campione 300 --dry-run
  scripts/.venv/bin/python scripts/analizza_immagini.py
  scripts/.venv/bin/python scripts/analizza_immagini.py --rianalizza
"""

import argparse
import csv
import os
import random
import shutil
import signal
import sqlite3
import sys
import time
from datetime import datetime

import open_clip
import torch
from PIL import Image, ImageFile, ImageOps
from torchvision.models import detection
from torchvision.transforms.functional import to_tensor

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pillow_heif = None

PROGETTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUFFISSI_IMMAGINE = ("jpg", "jpeg", "png", "tif", "tiff", "heic", "heif", "webp", "bmp", "gif")

Image.MAX_IMAGE_PIXELS = None          # le scansioni TIF sono molto grandi, ma sono file nostri
ImageFile.LOAD_TRUNCATED_IMAGES = True  # foto copiate male: meglio analizzarne una parte che fallire
LATO_MAX = 640                          # le immagini vengono ridotte a questo lato prima dell'analisi
DET_LATO_MIN, DET_LATO_MAX = 480, 640   # risoluzione del rilevatore (320/480 è più veloce ma perde persone)

# --- Persone: rilevatore di oggetti ---
ETICHETTA_PERSONA = 1      # classe "person" nel dataset COCO
SOGLIA_PERSONA = 0.80      # confidenza minima di un rilevamento
AREA_MIN_PERSONA = 0.02    # il riquadro deve coprire almeno il 2% dell'immagine (no figure minuscole)
# Per contare le persone si ignorano quelle molto più piccole della principale
# (passanti sullo sfondo): devono essere almeno il 15% dell'area della più grande.
RAPPORTO_MIN_PERSONA = 0.15
# Un documento tenuto in mano: la mano viene rilevata come persona. Se CLIP è quasi certo
# che sia un documento e le persone occupano poco spazio, vince il documento.
SOGLIA_DOCUMENTO_CERTO = 0.90
AREA_MAX_MANO = 0.10

# --- Documento / panorama / altro: CLIP ---
MODELLO_CLIP = "ViT-B-32"
PESI_CLIP = "laion2b_s34b_b79k"
# CLIP confronta l'immagine con ogni descrizione; la probabilità di una classe è
# la somma delle probabilità delle sue descrizioni. "screenshot" e "oggetti"
# servono a non confondere documento e panorama con altre cose: nel DB sono "altro".
DESCRIZIONI = {
    "documento": [
        "a scanned document",
        "a scan of a printed page with text",
        "a photo of a paper document",
        "a handwritten letter",
        "a receipt",
        "an invoice",
        "an identity card",
        "a form filled in by hand",
        "a page of a book",
        "a medical report",
        "a map",
    ],
    "panorama": [
        "a landscape photo",
        "a panoramic view",
        "a photo of mountains",
        "a photo of the sea and the beach",
        "a photo of a lake",
        "a view of a city from above",
        "a countryside landscape with fields",
        "a sunset over the horizon",
        "a photo of a forest",
        "a snowy landscape",
    ],
    "screenshot": [
        "a screenshot of a phone screen",
        "a screenshot of a computer screen",
        "a screenshot of a chat conversation",
        "a meme with text",
        "a sticker",
        "a cartoon drawing",
    ],
    "oggetti": [
        "a photo of food",
        "a photo of an animal",
        "a photo of a dog",
        "a photo of a cat",
        "a photo of an object",
        "a photo of a room interior",
        "a photo of a car",
        "a photo of flowers",
        "a photo of a building",
        "a photo of a monument",
        "a photo of a church",
        "a photo of a museum",
        "a theatre or concert hall",
        "a blurry dark photo",
        "a photo of a toy",
        "a sculpture made of sand",
    ],
}
VALORI = ("una_persona", "piu_persone", "documento", "panorama", "altro", "errore")
CLASSE_DB = {"documento": "documento", "panorama": "panorama", "screenshot": "altro", "oggetti": "altro"}


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.path.join(PROGETTO, "db", "foto.sqlite"), help="DB (default: %(default)s)")
    p.add_argument("--foto", default=os.path.join(PROGETTO, "foto"), help="cartella delle foto (default: %(default)s)")
    p.add_argument("--out", default=os.path.join(PROGETTO, "out"), help="cartella del report (default: %(default)s)")
    p.add_argument("--limite", type=int, default=0, help="analizza al massimo N immagini (0 = tutte)")
    p.add_argument("--campione", type=int, default=0,
                   help="analizza N immagini scelte a caso (utile con --dry-run per una prova)")
    p.add_argument("--rianalizza", action="store_true", help="rianalizza anche le immagini già classificate")
    p.add_argument("--dry-run", action="store_true", help="scrive solo il report, non modifica il DB")
    p.add_argument("--batch", type=int, default=16, help="immagini per blocco (default: %(default)s)")
    p.add_argument("--processi", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                   help="processi che leggono le immagini in parallelo (default: %(default)s)")
    p.add_argument("--no-backup", action="store_true", help="non copia il DB prima di modificarlo")
    return p.parse_args()


class Immagini(torch.utils.data.Dataset):
    """Legge ogni immagine una volta sola e prepara l'input per i due modelli."""

    def __init__(self, righe, radice, preprocess_clip):
        self.righe, self.radice, self.preprocess_clip = righe, radice, preprocess_clip

    def __len__(self):
        return len(self.righe)

    def __getitem__(self, i):
        rowid, d, f = self.righe[i]
        percorso = os.path.join(self.radice, d[2:] if d.startswith("./") else "", f)
        try:
            with Image.open(percorso) as img:
                img.draft("RGB", (LATO_MAX, LATO_MAX))  # JPEG: decodifica già ridotta, molto più veloce
                img = ImageOps.exif_transpose(img)
                if img.mode != "RGB":
                    img = img.convert("RGB")
                img.thumbnail((LATO_MAX, LATO_MAX))
                return rowid, self.preprocess_clip(img), to_tensor(img), ""
        except Exception as e:  # file rovinato o formato non supportato
            return rowid, torch.zeros(3, 224, 224), torch.zeros(3, 32, 32), f"{type(e).__name__}: {e}"[:200]


def unisci(batch):
    rowid, clip, det, errori = zip(*batch)
    return list(rowid), torch.stack(clip), list(det), list(errori)


class Classificatore:
    def __init__(self):
        torch.set_num_threads(os.cpu_count() or 4)
        print(f"Caricamento CLIP {MODELLO_CLIP} ({PESI_CLIP}) ...", flush=True)
        self.clip, _, self.preprocess = open_clip.create_model_and_transforms(MODELLO_CLIP, pretrained=PESI_CLIP)
        self.clip.eval()
        print("Caricamento rilevatore di persone (Faster R-CNN MobileNetV3) ...", flush=True)
        self.det = detection.fasterrcnn_mobilenet_v3_large_fpn(
            weights=detection.FasterRCNN_MobileNet_V3_Large_FPN_Weights.DEFAULT,
            min_size=DET_LATO_MIN, max_size=DET_LATO_MAX, box_score_thresh=0.5)
        self.det.eval()

        self.classi = list(DESCRIZIONI)
        testi, indici = [], []
        for i, c in enumerate(self.classi):
            testi += DESCRIZIONI[c]
            indici += [i] * len(DESCRIZIONI[c])
        self.indici = torch.tensor(indici)
        with torch.no_grad():
            emb = self.clip.encode_text(open_clip.get_tokenizer(MODELLO_CLIP)(testi))
            self.emb_testo = emb / emb.norm(dim=-1, keepdim=True)

    @torch.no_grad()
    def __call__(self, clip_in, det_in):
        """Per ogni immagine: (valore, n_persone, area_max_persona, {classe: p})."""
        emb = self.clip.encode_image(clip_in)
        emb /= emb.norm(dim=-1, keepdim=True)
        p = (100.0 * emb @ self.emb_testo.T).softmax(dim=-1)
        p_classi = torch.zeros(len(emb), len(self.classi)).index_add_(1, self.indici, p)

        rilevamenti = self.det(det_in)
        out = []
        for img, r, pc in zip(det_in, rilevamenti, p_classi.tolist()):
            area_img = img.shape[1] * img.shape[2]
            persone = (r["labels"] == ETICHETTA_PERSONA) & (r["scores"] >= SOGLIA_PERSONA)
            box = r["boxes"][persone]
            aree = ((box[:, 2] - box[:, 0]) * (box[:, 3] - box[:, 1]) / area_img).tolist()
            grandi = [a for a in aree if a >= AREA_MIN_PERSONA]
            if grandi:
                grandi = [a for a in grandi if a >= RAPPORTO_MIN_PERSONA * max(grandi)]
            prob = dict(zip(self.classi, pc))
            if grandi and not (prob["documento"] >= SOGLIA_DOCUMENTO_CERTO and max(grandi) < AREA_MAX_MANO):
                valore = "una_persona" if len(grandi) == 1 else "piu_persone"
            else:
                valore = CLASSE_DB[max(prob, key=prob.get)]
            out.append((valore, len(grandi), max(aree, default=0.0), prob))
        return out


def durata(sec):
    sec = int(sec)
    return f"{sec // 3600}h{sec % 3600 // 60:02d}m" if sec >= 3600 else f"{sec // 60}m{sec % 60:02d}s"


def main():
    a = parse_args()
    if not os.path.isdir(a.foto):
        sys.exit(f"Cartella non trovata: {a.foto}")
    if not os.path.isfile(a.db):
        sys.exit(f"DB non trovato: {a.db} (il DB sta in db/foto.sqlite, vedi README)")

    con = sqlite3.connect(a.db)
    colonne = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    ha_colonna = "contenuto" in colonne
    # NULL = mai analizzata; un valore non previsto (es. il vecchio "persone") va rifatto
    valori_validi = ",".join(f"'{v}'" for v in VALORI)
    filtro_nuovi = (f"AND (contenuto IS NULL OR contenuto NOT IN ({valori_validi}))"
                    if ha_colonna and not a.rianalizza else "")

    segnaposti = ",".join("?" * len(SUFFISSI_IMMAGINE))
    filtro_cestino = "AND cestino IS NULL" if "cestino" in colonne else ""
    sql = (f"SELECT rowid, dir, file FROM files WHERE lower(suffix) IN ({segnaposti}) "
           f"AND size <> '0' {filtro_cestino} {filtro_nuovi} ORDER BY dir, file")
    righe = con.execute(sql, SUFFISSI_IMMAGINE).fetchall()
    if a.campione:
        righe = random.Random(42).sample(righe, min(a.campione, len(righe)))
    if a.limite:
        righe = righe[:a.limite]
    if not righe:
        print("Nessuna immagine da analizzare.")
        return
    print(f"Immagini da analizzare: {len(righe)}")

    if not a.dry_run:
        if not a.no_backup:
            con.close()
            backup = f"{a.db}.bak-{datetime.now():%Y%m%d_%H%M%S}"
            shutil.copy2(a.db, backup)
            print(f"Backup: {backup}")
            con = sqlite3.connect(a.db)
        if not ha_colonna:
            con.execute("ALTER TABLE files ADD COLUMN contenuto TEXT")
            con.commit()
            print("Aggiunta la colonna files.contenuto")

    cl = Classificatore()
    loader = torch.utils.data.DataLoader(
        Immagini(righe, os.path.realpath(a.foto), cl.preprocess),
        batch_size=a.batch, num_workers=a.processi, collate_fn=unisci)

    os.makedirs(a.out, exist_ok=True)
    nome_report = os.path.join(a.out, f"analisi_immagini_{datetime.now():%Y%m%d_%H%M%S}"
                                      f"{'_dry-run' if a.dry_run else ''}.tsv")
    fh = open(nome_report, "w", newline="", encoding="utf-8")
    report = csv.writer(fh, delimiter="\t", lineterminator="\n")
    report.writerow(["dir", "file", "contenuto", "n_persone", "area_max_persona"]
                    + [f"p_{c}" for c in cl.classi] + ["errore"])
    percorso_di = {r[0]: (r[1], r[2]) for r in righe}

    interrotto = False

    def ferma(*_):
        nonlocal interrotto
        interrotto = True
        print("\nInterruzione richiesta: salvo il blocco in corso ed esco ...", flush=True)

    signal.signal(signal.SIGINT, ferma)

    conteggi, fatte, inizio = {}, 0, time.time()
    for rowids, clip_in, det_in, errori in loader:
        aggiornamenti = []
        for rowid, (valore, n, area, prob), err in zip(rowids, cl(clip_in, det_in), errori):
            if err:
                valore = "errore"
            conteggi[valore] = conteggi.get(valore, 0) + 1
            aggiornamenti.append((valore, rowid))
            d, f = percorso_di[rowid]
            report.writerow([d, f, valore, n, f"{area:.3f}"] + [f"{prob[c]:.3f}" for c in cl.classi] + [err])
        if not a.dry_run:
            con.executemany("UPDATE files SET contenuto = ? WHERE rowid = ?", aggiornamenti)
            con.commit()

        fatte += len(rowids)
        trascorso = time.time() - inizio
        mancanti = (len(righe) - fatte) * trascorso / fatte
        print(f"\r  {fatte}/{len(righe)}  {fatte / trascorso:.1f} img/s  "
              f"tempo restante ~{durata(mancanti)}   ", end="", flush=True)
        if interrotto:
            break

    fh.close()
    con.close()
    print(f"\n\nAnalizzate {fatte} immagini in {durata(time.time() - inizio)}")
    for k in VALORI:
        if k in conteggi:
            print(f"  {k:10s} {conteggi[k]}")
    print(f"Report: {nome_report}")
    if a.dry_run:
        print("--dry-run: nessuna modifica al DB.")
    elif interrotto:
        print("Interrotto: rilancia lo stesso comando per continuare da dove si è fermato.")


if __name__ == "__main__":
    main()
