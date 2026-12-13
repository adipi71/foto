# foto

Catalogo dei file multimediali (foto, video, documenti, audio) presenti in `foto/`,
memorizzato nel database SQLite `db/foto.sqlite`.

## Prerequisiti

Script e pagina web lavorano su due cartelle, che **non sono nel repository git**
(sono in `.gitignore`) e vanno preparate a mano:

| Cosa | Percorso | Usato da | Per cambiarlo |
|---|---|---|---|
| **Database** | `db/foto.sqlite` (nel progetto: `/ws/adp/foto/db/foto.sqlite`) | tutti gli script, `foto-web` | script: `--db PERCORSO`; web: `db.url` in `foto-web/src/main/resources/application.properties` |
| **Archivio delle foto** | `foto/` (nel progetto: link simbolico a `~/Immagini/foto`) | tutti gli script, `foto-web` (immagini e miniature) | script: `--foto PERCORSO`; web: `foto.dir` nello stesso file |

- La cartella `db/` contiene il DB e i suoi backup (`foto.sqlite.bak-<data_ora>`),
  che ogni script crea accanto al DB prima di modificarlo.
- `foto/` può essere un link simbolico. Se manca o il disco non è montato, gli script
  si fermano con un messaggio; se manca il DB, gli script si fermano con
  "DB non trovato" invece di crearne uno vuoto.
- Su un'altra macchina:
  ```bash
  mkdir -p db && cp /percorso/foto.sqlite db/
  ln -s /percorso/archivio/foto foto
  ```
- **Script:** Python 3. `aggiorna_db.py` non richiede altro (Pillow facoltativo). Gli
  script di analisi usano l'ambiente `scripts/.venv` (vedi "Installazione" più sotto).
- **Pagina web:** Java 21 o successivo. Maven non serve, perché c'è il wrapper `./mvnw`.
  La pagina apre il DB in sola lettura e legge le immagini da `foto.dir` senza mai
  scrivere file: le miniature sono create in memoria.

## Struttura del progetto

```
.
├── README.md      # questo file (con diagramma E-R)
├── schema.sql     # DDL estratto da db/foto.sqlite
├── db/            # database: foto.sqlite e i suoi backup foto.sqlite.bak-* (non in git)
├── foto -> ~/Immagini/foto   # archivio sorgente (link simbolico, non in git)
├── foto-web/      # pagina web di consultazione (Java, Javalin, JDBC) — vedi foto-web/README.md
├── scripts/
│   ├── aggiorna_db.py           # allinea db/foto.sqlite al contenuto di foto/
│   ├── analizza_immagini.py     # classifica le immagini: una/più persone, documento, panorama, altro
│   ├── analizza_visi.py         # estrae i visi dalle foto con persone e li raggruppa
│   ├── trova_simili.py          # trova la stessa immagine in file diversi (altra risoluzione, ricompressa)
│   ├── trova_video_simili.py    # lo stesso per i video (altra risoluzione, inoltri WhatsApp, MTS->MP4)
│   ├── sposta_copie.py          # sposta in foto/duplicati/ le copie di foto e video, tiene la migliore
│   ├── importa_date.py          # importa nel DB le date inserite nella pagina /senza-data
│   ├── importa_eliminabili.py   # importa nel DB le foto segnate eliminabili in /senza-data
│   ├── requirements-analisi.txt # dipendenze Python dei due script di analisi
│   ├── modelli/                 # modelli OpenCV per i visi (YuNet, SFace), ~40 MB
│   └── .venv/                   # ambiente Python con PyTorch, CLIP, OpenCV (ricreabile)
├── visi/          # miniature dei visi: visi/<id>.jpg (create da analizza_visi.py)
└── out/
    ├── find.files               # elenco `ls -l` dei file in foto/
    ├── aggiunti_in_db.tsv       # record inseriti nel DB il 2026-12-12
    ├── non_presenti_in_find.tsv # record del DB assenti da find.files
    ├── duplicati_da_eliminare.tsv # copie eliminabili (si tiene la copia fuori da a/)
    ├── file_vuoti.tsv           # file di 0 byte
    ├── ripristina_duplicati.sh  # riporta in foto/ i duplicati spostati nel cestino
    ├── ripristina_vuoti.sh      # riporta in foto/ i file vuoti spostati nel cestino
    ├── aggiornamento_*.tsv      # report di ogni esecuzione di scripts/aggiorna_db.py
    ├── analisi_immagini_*.tsv   # report di ogni esecuzione di scripts/analizza_immagini.py
    ├── simili_*.tsv             # report di ogni esecuzione di scripts/trova_simili.py
    ├── video_simili_*.tsv       # report di ogni esecuzione di scripts/trova_video_simili.py
    ├── copie_spostate_*.tsv     # file spostati da scripts/sposta_copie.py
    ├── ripristina_copie_*.sh    # riporta al loro posto i file spostati da sposta_copie.py
    ├── date_inserite.tsv        # date scritte a mano nella pagina /senza-data
    ├── importazione_date_*.tsv  # report di ogni esecuzione di scripts/importa_date.py
    ├── eliminabili.tsv          # foto segnate eliminabili nella pagina /senza-data
    └── importazione_eliminabili_*.tsv # report di ogni esecuzione di scripts/importa_eliminabili.py
```

## Server web

La pagina di consultazione del catalogo è nel progetto Maven `foto-web/`
(Java 21+, Javalin, JDBC). Apre `db/foto.sqlite` in sola lettura e mostra le immagini
leggendole da `foto/`, con le miniature create in memoria.

### Avvio

```bash
cd /ws/adp/foto/foto-web
mvn compile exec:java
```

Se Maven non è installato, usa il wrapper incluso, che lo scarica al primo avvio:

```bash
cd /ws/adp/foto/foto-web
./mvnw compile exec:java
```

Quando nel terminale compare `Pagina disponibile su http://localhost:7070/`,
apri <http://localhost:7070/> nel browser. Per fermare il server: `Ctrl+C`.

### Configurazione

Porta, host e percorso del DB sono in
`foto-web/src/main/resources/application.properties`.
Per usare un file esterno senza ricompilare:

```bash
mvn compile exec:java -Dapp.config=/percorso/application.properties
```

Se la porta 7070 è già occupata, l'avvio fallisce: cambia `server.port`
oppure ferma l'altra istanza. Dettagli in `foto-web/README.md`.

## Arrivano nuove foto: procedura completa

Quando in `foto/` arriva una nuova cartella, per esempio `foto/2026/vacanze/`, i tre
script vanno lanciati **in questo ordine**. Ognuno lavora sui risultati del precedente:

| Passo | Script | Cosa fa con i file nuovi | Dipende da |
|---|---|---|---|
| 1 | `aggiorna_db.py` | Inserisce i nuovi file in `files` (size, md5, tipo, data) | — |
| 2 | `analizza_immagini.py` | Classifica le nuove immagini: una/più persone, documento, panorama, altro | record in `files` (passo 1) |
| 3 | `analizza_visi.py` | Estrae i visi dalle nuove foto con persone e rifà i gruppi | `contenuto` (passo 2) |

Tutti e tre sono **incrementali**: elaborano solo ciò che manca. Non serve indicare la
cartella nuova, la trovano da soli.

### Comandi

```bash
cd /ws/adp/foto

# 0. copia la nuova cartella dentro l'archivio (foto/ è un link a ~/Immagini/foto)
cp -r /percorso/della/nuova/cartella foto/2026/

# 1. catalogo: prima guarda cosa cambierebbe, poi applica
scripts/aggiorna_db.py --dry-run
scripts/aggiorna_db.py

# 2. contenuto delle nuove immagini (~4 immagini/s)
scripts/.venv/bin/python scripts/analizza_immagini.py

# 3. visi delle nuove foto con persone (~8 foto/s) e nuovi gruppi
scripts/.venv/bin/python scripts/analizza_visi.py
```

Per lanciarli tutti di seguito, fermandosi al primo errore:

```bash
cd /ws/adp/foto && scripts/aggiorna_db.py \
  && scripts/.venv/bin/python scripts/analizza_immagini.py \
  && scripts/.venv/bin/python scripts/analizza_visi.py
```

### Cosa controllare dopo ogni passo

1. **`aggiorna_db.py`**
   - Il riepilogo deve mostrare il numero di file nuovi atteso e, di solito,
     `Da eliminare: 0`. Se compaiono eliminazioni inattese, probabilmente qualche file
     è stato spostato o rinominato.
   - Se segnala **duplicati** ("nuovi file hanno lo stesso md5 di file già presenti"),
     la nuova cartella contiene copie di foto già in archivio. Lo script non le sposta;
     per individuarle:
     ```sql
     SELECT n.dir, n.file, v.dir AS gia_in, v.file AS come
     FROM files n JOIN files v ON v.md5sum = n.md5sum AND v.rowid <> n.rowid
     WHERE n.dir LIKE './2026/vacanze%' AND v.dir NOT LIKE './2026/vacanze%'
       AND n.cestino IS NULL AND v.cestino IS NULL AND n.size <> '0';
     ```
     Conviene toglierle prima dei passi 2 e 3, per non analizzarle due volte.
   - Il dettaglio è in `out/aggiornamento_<data_ora>.tsv`.
2. **`analizza_immagini.py`**
   - Il riepilogo mostra quante immagini sono finite in ciascuna categoria.
   - Il dettaglio, con le probabilità, è in `out/analisi_immagini_<data_ora>.tsv`.
3. **`analizza_visi.py`**
   - Il riepilogo mostra i visi nuovi e i gruppi.
   - I gruppi vengono **ricalcolati su tutti i visi**, quindi i loro numeri possono
     cambiare rispetto all'esecuzione precedente.

La pagina web (`foto-web`) legge il DB a ogni caricamento: non va riavviata.
Basta ricaricare la pagina per vedere i nuovi conteggi.

### Casi particolari

| Situazione | Cosa succede |
|---|---|
| File **spostati o rinominati** dentro `foto/` | `aggiorna_db.py` li vede come eliminati più nuovi. I passi 2 e 3 li rianalizzano e i visi del vecchio percorso vengono rimossi |
| File **cancellati** da `foto/` | `aggiorna_db.py` elimina il record. Al passo 3 vengono rimossi i relativi visi e miniature |
| Solo foto **non immagine** (video, documenti) | I passi 2 e 3 rispondono "nessuna immagine/foto da analizzare" |
| Uno script **interrotto** (`Ctrl+C`, PC spento) | Basta rilanciare lo stesso comando: riparte da dove si era fermato |
| `foto/` **non raggiungibile** (disco non montato) | `aggiorna_db.py` si ferma senza cancellare nulla, perché risulterebbe mancare tutto |

### Backup

Ogni script che modifica il DB ne salva prima una copia, `db/foto.sqlite.bak-<data_ora>`.
Una procedura completa crea quindi tre copie: oggi il DB occupa circa 6 MB, e dopo
l'estrazione dei visi arriverà a qualche decina di MB. Quando i risultati sono
controllati, le copie più vecchie si possono cancellare:

```bash
ls -lt db/foto.sqlite.bak-*   # dalla più recente
```

## Aggiornare il DB: `scripts/aggiorna_db.py`

Scansiona `foto/` (come `find foto/ -type f`) e allinea la tabella `files`.
Richiede solo Python 3. Se è installato Pillow, legge anche la data EXIF delle immagini.

| Situazione | Cosa fa sul DB |
|---|---|
| File in `foto/` che non è nel DB | Inserisce il record: `size`, `md5sum`, `suffix`, `type`, `date_str` |
| File con dimensione diversa da quella nel DB | Ricalcola `md5sum` e `date_str` e aggiorna il record |
| Record nel DB il cui file non esiste più | Elimina il record |

I record con `cestino` valorizzato (duplicati e file vuoti già spostati) non vengono mai toccati.
Le regole per i campi sono le stesse usate finora:
- `suffix`: l'estensione in minuscolo;
- `type`: il tipo già associato a quell'estensione nel DB;
- `date_str`: la data EXIF (`2016:05:20 12:26:36.56`) oppure la data nel nome del file (`20160520_122636`).

### Uso

```bash
cd /ws/adp/foto
scripts/aggiorna_db.py --dry-run   # 1. mostra cosa cambierebbe, senza modificare nulla
scripts/aggiorna_db.py             # 2. aggiorna il DB
```

Esempio di output:

```
Scansione di /home/.../Immagini/foto ...
  41.504 file trovati
  nuovi: 5  da ricontrollare: 3  non più presenti: 2

Da inserire:   5
Da aggiornare: 3
Da eliminare:  2
Report: /ws/adp/foto/out/aggiornamento_20261212_231510.tsv
Backup: /ws/adp/foto/db/foto.sqlite.bak-20261212_231510

DB aggiornato. Record totali: 44004
```

### Opzioni

| Opzione | Significato |
|---|---|
| `--dry-run` | Calcola le differenze e scrive il report, ma non modifica il DB |
| `--verifica-md5` | Ricalcola l'md5 di **tutti** i file, non solo di quelli con dimensione cambiata. Legge ~540 GiB: molto lento |
| `--forza` | Procede anche se manca più del 10% dei file (vedi sotto) |
| `--no-backup` | Non fa la copia del DB prima di modificarlo |
| `--db PERCORSO` | DB da aggiornare (default `db/foto.sqlite` del progetto) |
| `--foto PERCORSO` | Cartella da scansionare (default `foto/` del progetto) |
| `--out PERCORSO` | Cartella del report (default `out/`) |

`scripts/aggiorna_db.py --help` mostra lo stesso elenco.

### Protezioni

- **Backup:** prima di ogni modifica copia il DB in `db/foto.sqlite.bak-<data_ora>`.
- **Transazione unica:** inserimenti, aggiornamenti ed eliminazioni vengono applicati
  tutti insieme; se qualcosa va storto il DB resta com'era.
- **Cartella non montata:** se risulta mancare più del 10% dei file, lo script si ferma
  senza eliminare nulla. Di solito significa che `foto/` non è raggiungibile.
  Usa `--forza` solo se la cancellazione è voluta.
- **Report:** ogni esecuzione scrive `out/aggiornamento_<data_ora>.tsv`
  (`_dry-run.tsv` in prova), con una riga per file: `nuovo`, `modificato`, `eliminato` o `errore`.
- **Duplicati:** se un file nuovo ha lo stesso md5 di uno già presente, lo script lo
  segnala ma non lo sposta.

### Limiti

- Un file modificato che mantiene esattamente la stessa dimensione non viene notato,
  a meno di usare `--verifica-md5`.
- Un file spostato o rinominato risulta come un record eliminato più uno nuovo.

## Analisi del contenuto delle immagini: `scripts/analizza_immagini.py`

Classifica ogni immagine ancora presente in `foto/` (jpg, jpeg, png, tif, heic, webp, …)
e scrive il risultato nella colonna `files.contenuto`:

| Valore | Significato |
|---|---|
| `una_persona` | Una sola persona ben visibile: ritratti, selfie, una persona in un paesaggio |
| `piu_persone` | Due o più persone ben visibili: gruppi, famiglie, feste, matrimoni |
| `documento` | Scansione o foto di un documento: fogli, ricevute, tessere, quaderni, mappe |
| `panorama` | Paesaggio, mare, montagna, vista di città, senza persone in evidenza |
| `altro` | Tutto il resto: oggetti, cibo, animali, interni, edifici, screenshot, disegni |
| `errore` | Immagine non leggibile |
| NULL | File che non è un'immagine, oppure immagine non ancora analizzata |

Un'immagine con un valore non più previsto viene rianalizzata alla prossima esecuzione.
Per esempio `persone`, usato da una versione precedente che non distingueva tra
una e più persone.

### Come funziona

Tutto gira in locale, sulla CPU: **nessuna immagine viene inviata all'esterno**.
I due modelli vengono scaricati una volta sola, al primo avvio, in `~/.cache`.

1. **Persone:** un rilevatore di oggetti (Faster R-CNN MobileNetV3, addestrato su COCO)
   cerca persone nell'immagine e conta quelle che hanno un peso nella foto:
   - confidenza ≥ 80%;
   - riquadro di almeno il 2% dell'immagine, così le figure minuscole in lontananza
     non trasformano un panorama in una foto di persone;
   - area di almeno il 15% della persona più grande, così un passante sullo sfondo
     di un ritratto non lo trasforma in una foto di gruppo.

   Una persona → `una_persona`; due o più → `piu_persone`.
2. **Documento, panorama o altro:** se non ci sono persone, CLIP (OpenCLIP ViT-B-32)
   confronta l'immagine con descrizioni testuali ("a scanned document",
   "a landscape photo", "a photo of food", …) e sceglie la classe più probabile.
3. **Documento tenuto in mano:** se CLIP è quasi certo che sia un documento (≥ 90%)
   e le persone trovate occupano meno del 10% (di solito la mano), vince `documento`.

Il report in `out/` riporta, per ogni immagine, il numero di persone contate (`n_persone`).

Soglie e descrizioni sono costanti all'inizio dello script e si possono modificare.
Dopo una modifica, rilanciare con `--rianalizza`.

### Installazione (una volta)

Lo script usa un ambiente Python separato, in `scripts/.venv` (~1,2 GB), per non
toccare il Python di sistema. Se la cartella esiste già, non serve fare nulla.

```bash
cd /ws/adp/foto
python3 -m venv --without-pip scripts/.venv
pip3 --python scripts/.venv/bin/python install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip3 --python scripts/.venv/bin/python install -r scripts/requirements-analisi.txt
```

### Uso

```bash
cd /ws/adp/foto
# prova su 300 immagini a caso, senza toccare il DB: risultato nel report in out/
scripts/.venv/bin/python scripts/analizza_immagini.py --campione 300 --dry-run

# analisi completa (circa 2 ore e mezza per ~35.600 immagini, ~4 immagini/s)
scripts/.venv/bin/python scripts/analizza_immagini.py
```

L'analisi si può **interrompere con `Ctrl+C`** e riprendere rilanciando lo stesso
comando: salva nel DB a ogni blocco ed elabora solo le immagini con `contenuto` NULL.
Dopo `scripts/aggiorna_db.py`, rilanciarla analizza solo le immagini nuove.

| Opzione | Significato |
|---|---|
| `--dry-run` | Scrive solo il report, non modifica il DB |
| `--campione N` | Analizza N immagini scelte a caso (sempre le stesse) |
| `--limite N` | Analizza al massimo N immagini |
| `--rianalizza` | Rianalizza anche le immagini già classificate |
| `--batch N` | Immagini per blocco (default 16) |
| `--processi N` | Processi che leggono le immagini in parallelo (default: metà dei core) |
| `--no-backup` | Non copia il DB prima di modificarlo |
| `--db`, `--foto`, `--out` | Percorsi di DB, cartella foto e cartella report |

Ogni esecuzione scrive `out/analisi_immagini_<data_ora>.tsv`. Per ogni immagine riporta:
- la classe assegnata;
- il numero di persone trovate e l'area del riquadro più grande;
- le probabilità CLIP per documento, panorama, screenshot e oggetti.

Serve a capire perché un'immagine è stata classificata in un certo modo.

### Esempi di query

```sql
-- quante immagini per categoria
SELECT contenuto, COUNT(*) FROM files WHERE contenuto IS NOT NULL GROUP BY contenuto;

-- tutte le scansioni di documenti
SELECT dir, file FROM files WHERE contenuto = 'documento' ORDER BY dir, file;

-- tutte le foto con persone, singole o in gruppo
SELECT dir, file, contenuto FROM files WHERE contenuto IN ('una_persona', 'piu_persone');
```

### Limiti noti

La classificazione è automatica e non perfetta. Dalle verifiche a campione:

- **Persone mancate:** foto ruotate di 90° (senza orientamento EXIF), persone molto
  scure o sfocate, neonati coperti.
- **Mani e braccia:** una mano o un braccio in primo piano può contare come persona.
- **Bambole e statue:** a volte vengono scambiate per persone.
- **Persone piccole:** chi è in lontananza (meno del 2% dell'immagine) non conta,
  quindi una spiaggia con bagnanti lontani risulta `panorama`.
- **Una o più persone:** un pubblico sullo sfondo, molto più piccolo della persona
  principale, non conta, quindi una cerimonia con il celebrante in primo piano può
  risultare `una_persona`. Riflessi e foto dentro la foto (occhiali, specchi, quadri)
  possono aggiungere una persona in più.
- **Confine panorama/altro:** è sfumato per edifici, piazze e monumenti.

## Visi: `scripts/analizza_visi.py`

Analizza le foto classificate come `una_persona` o `piu_persone` da
`scripts/analizza_immagini.py`. Per ogni foto:
- trova i visi;
- salva ogni viso nella tabella `visi`, con una miniatura in `visi/<id>.jpg` e una descrizione;
- raggruppa i visi simili, cioè probabilmente della stessa persona.

In `files.n_visi` scrive quanti visi ha trovato nella foto.

### Come funziona

Tutto gira in locale, sulla CPU: **nessuna immagine viene inviata all'esterno**.

1. **Trovare i visi:** YuNet (OpenCV) cerca i visi nella foto, ridotta a 1280 pixel di lato.
   Scarta i visi con confidenza sotto il 90% e quelli più piccoli di 40 pixel,
   che darebbero confronti inaffidabili.
2. **Impronta:** SFace (OpenCV) raddrizza ogni viso e calcola un'impronta di 128 numeri.
   Visi della stessa persona hanno impronte simili.
3. **Descrizione:** CLIP (lo stesso di `analizza_immagini.py`) indica fascia d'età,
   espressione e occhiali. Si aggiungono il percorso della foto e la data, per esempio:
   `Adulto, sorridente, con occhiali. Viso 1 di 2 in foto/2022/adri/IMG_0001.jpg, 17/04/2022.`
4. **Gruppi:** un raggruppamento gerarchico "average" unisce i visi la cui somiglianza
   **media** supera la soglia (default 0,45). Rispetto a metodi più semplici come DBSCAN
   evita l'"effetto catena", che nelle prove metteva bambini diversi nello stesso gruppo.
   I gruppi sono numerati dal più grande (1). Quelli con meno di 3 visi restano `NULL`.

### Installazione (una volta)

Usa lo stesso ambiente `scripts/.venv` di `analizza_immagini.py` (vedi sopra), più
OpenCV e scikit-learn, e i due modelli OpenCV in `scripts/modelli/`:

```bash
cd /ws/adp/foto
pip3 --python scripts/.venv/bin/python install -r scripts/requirements-analisi.txt
mkdir -p scripts/modelli && cd scripts/modelli
curl -LO https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
curl -LO https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx
```

Se `scripts/modelli/` contiene già i due file `.onnx`, non serve scaricarli.

### Uso

**Prima** deve essere terminata `scripts/analizza_immagini.py`: lo script dei visi
analizza solo le foto già classificate con persone.

```bash
cd /ws/adp/foto
# prova su 200 foto
scripts/.venv/bin/python scripts/analizza_visi.py --limite 200

# tutte le foto con persone (circa 8 foto al secondo: ~40 minuti per 19.000 foto)
scripts/.venv/bin/python scripts/analizza_visi.py

# rifare solo i gruppi con una soglia diversa, senza rianalizzare le foto (pochi secondi)
scripts/.venv/bin/python scripts/analizza_visi.py --solo-raggruppa --soglia 0.5
```

- **Incrementale:** analizza solo le foto con `n_visi` NULL. Si può interrompere con
  `Ctrl+C` e rilanciare; dopo `aggiorna_db.py` e `analizza_immagini.py` elabora solo le
  foto nuove.
- **Pulizia:** a ogni avvio cancella visi e miniature delle foto non più presenti,
  spostate nel cestino o non più classificate con persone.
- **Gruppi:** vengono rifatti ogni volta su tutti i visi, quindi **i numeri dei gruppi
  possono cambiare** tra un'esecuzione e l'altra.
- **Backup:** prima di modificare il DB lo copia in `db/foto.sqlite.bak-<data_ora>`.

| Opzione | Significato |
|---|---|
| `--limite N` / `--campione N` | Analizza al massimo N foto, le prime o scelte a caso |
| `--solo-raggruppa` | Non cerca visi nuovi, rifà solo i gruppi |
| `--soglia S` | Somiglianza media minima per stare nello stesso gruppo (default 0.45). Più alta = gruppi più piccoli e più puliti |
| `--min-visi N` | Visi minimi per formare un gruppo (default 3) |
| `--rianalizza` | Cancella tutti i visi e le miniature e rianalizza tutte le foto |
| `--processi N` | Processi che analizzano le foto in parallelo (default: core − 2) |
| `--no-backup` | Non copia il DB prima di modificarlo |
| `--db`, `--foto`, `--miniature` | Percorsi di DB, cartella foto e cartella miniature |

### Esempi di query

```sql
-- i gruppi più numerosi, con una miniatura di esempio
SELECT gruppo, COUNT(*) AS visi, MIN(miniatura) AS esempio
FROM visi WHERE gruppo IS NOT NULL
GROUP BY gruppo ORDER BY visi DESC LIMIT 20;

-- tutte le foto in cui compare il gruppo 3
SELECT DISTINCT v.dir, v.file, f.date_str
FROM visi v JOIN files f ON f.dir = v.dir AND f.file = v.file
WHERE v.gruppo = 3 ORDER BY f.date_str;

-- foto in cui compaiono insieme i gruppi 1 e 2
SELECT dir, file FROM visi WHERE gruppo IN (1, 2)
GROUP BY dir, file HAVING COUNT(DISTINCT gruppo) = 2;
```

### Limiti noti

- **Gruppi e persone:** un gruppo non è una persona con un nome. È solo un insieme
  di visi simili, e i numeri cambiano a ogni esecuzione.
- **Bambini:** i visi cambiano molto con gli anni, quindi lo stesso bambino può finire
  in più gruppi. Fratelli piccoli molto somiglianti possono finire insieme.
- **Visi difficili:** visi di profilo, piccoli, sfocati o coperti (occhiali da sole,
  mani) vengono scartati o restano senza gruppo.
- **Descrizione:** età, espressione e occhiali sono una stima automatica e possono sbagliare.
- **Memoria:** il raggruppamento usa circa 5 GB di RAM per 25.000 visi e 13 GB per 40.000.
  Oltre 50.000 visi lo script non aggiorna i gruppi e lo segnala.

## Immagini simili: `scripts/trova_simili.py`

Trova la stessa immagine salvata in file diversi: a risoluzioni diverse, ricompressa,
senza EXIF, TIF e JPG dello stesso scatto, copie rinominate, inoltri WhatsApp. Il
controllo con md5 di `aggiorna_db.py` trova solo le copie identiche byte per byte.

Non serve nessun modello: usa solo Pillow, NumPy e OpenCV del `.venv`.

### Come funziona

1. **Impronta:** per ogni immagine calcola un hash percettivo (pHash, 64 bit) e lo salva
   nella tabella `impronte` insieme alle dimensioni originali. È incrementale: le
   impronte già calcolate non vengono rifatte.
2. **Candidati:** coppie con pHash che differiscono al massimo di 10 bit su 64. Qui
   finiscono anche le foto a raffica.
3. **Verifica sui pixel:** confronta i contorni delle due immagini ridotte a 128×128.
   Serve almeno 0,995: una copia dà quasi 1, uno scatto diverso di solito meno di 0,95.
4. **Raffiche:** due scatti fatti col cavalletto o a un secondo di distanza possono
   superare anche 0,995. Se le due immagini hanno la stessa risoluzione e **entrambe** il
   nome originale della fotocamera, ma diverso (`IMG_0818`/`IMG_0820`,
   `20210813_162207`/`20210813_162208`), sono due scatti e non vengono segnate.
   Una copia rinominata (`pola.jpg`, `File_012.jpg`, `DSC_3596_1.jpg`) resta una copia.
5. **Gruppi:** in ogni gruppo la copia migliore è quella con più pixel (a parità: quella
   fuori da `a/`, poi il file più grande). Ogni copia viene confrontata di nuovo con la
   migliore, così le catene A~B~C non uniscono foto diverse.

Scrive in `files` le colonne `duplicato_contenuto` e `duplicato_migliore` (vedi il
dizionario dati) e il report `out/simili_<data_ora>.tsv`. Non sposta né cancella file.

I gruppi si vedono con le miniature nella pagina web, alla voce **Copie di contenuto**
(<http://localhost:7070/duplicati>), con filtro per cartella.

### Uso

```bash
cd /ws/adp/foto
# prova su 3000 foto con persone, senza scrivere nel DB le colonne dei duplicati
scripts/.venv/bin/python scripts/trova_simili.py --contenuto una_persona,piu_persone --campione 3000 --dry-run
# tutte le immagini: ~3 minuti per le impronte la prima volta, ~1,5 minuti per la verifica
scripts/.venv/bin/python scripts/trova_simili.py
```

Opzioni utili: `--soglia-hash` (default 10), `--soglia-pixel` (default 0.995; 0.98 trova
qualche copia TIF/JPG ritoccata in più, con più rischio), `--processi`, `--no-backup`.

Risultato del 13/12/2026 su 35.603 immagini: 1.206 gruppi, 1.380 copie oltre alla
migliore (805 a risoluzione diversa, 575 alla stessa risoluzione), circa 2,1 GB.
Le cartelle con più copie sono `2022/2022whatsapp/Media/WhatsApp Images/Sent` e `2008/09/04`.

### Esempi di query

```sql
-- copie da valutare, ciascuna con la copia migliore del suo gruppo
SELECT dir || '/' || file AS copia, duplicato_contenuto AS migliore
FROM files WHERE duplicato_migliore = 0 ORDER BY duplicato_contenuto;

-- spazio occupato dalle copie, per cartella
SELECT dir, COUNT(*) AS copie, ROUND(SUM(size) / 1e6) AS mb
FROM files WHERE duplicato_migliore = 0 GROUP BY dir ORDER BY mb DESC;
```

### Limiti noti

- **Ritagli, rotazioni, ritocchi pesanti:** non vengono riconosciuti come la stessa immagine.
- **Ritocchi leggeri:** una versione in bianco e nero della stessa foto può risultare
  una copia (i contorni sono gli stessi). La migliore è scelta per risoluzione, non
  per colore.
- **Raffiche con nomi cambiati:** se due scatti diversi sono stati entrambi rinominati,
  la regola dei nomi non li riconosce.

## Video simili: `scripts/trova_video_simili.py`

Come `trova_simili.py`, ma per i video (mp4, mov, mts, avi, vob, mpg, 3gp, ...): trova lo
stesso video salvato a risoluzioni diverse, ricompresso, convertito in un altro formato o
inoltrato con WhatsApp. Usa solo OpenCV e NumPy del `.venv` (OpenCV legge i video con FFmpeg
incluso, non serve installare `ffmpeg`).

### Come funziona

1. **Impronta:** per ogni video legge durata, fps e risoluzione (già ruotata) ed estrae 16
   fotogrammi a posizioni fisse della durata; di ognuno calcola il pHash a 64 bit. I
   fotogrammi quasi uniformi (neri) non contano. Tutto finisce nella tabella
   `impronte_video` ed è incrementale. La prima volta: circa 70 minuti per 4.900 video
   (380 GB); i file MTS grandi sono i più lenti, fino a 30 secondi l'uno.
2. **Candidati:** coppie con durata quasi uguale (al massimo 0,3 s di differenza, o lo
   0,5% per i video lunghi) e con mediana dei bit diversi tra i pHash dei fotogrammi
   corrispondenti al massimo 10 su 64.
3. **Verifica:** riapre 8 fotogrammi per video, ridotti a 32×32 in grigi, e calcola la
   correlazione fotogramma per fotogramma. Serve una mediana di almeno 0,90: le copie
   WhatsApp danno 0,92-0,99, le copie alla stessa risoluzione 1. I contorni usati per le
   foto qui non funzionano: una copia a 640×352 di un video Full HD è troppo sfocata.
4. **Gruppi:** la copia migliore ha più pixel; a parità la durata maggiore, più fps,
   fuori da `a/`, poi il file più grande. Ogni copia viene confrontata di nuovo con la
   migliore.

Scrive in `files` le colonne `duplicato_video` e `duplicato_video_migliore` (separate da
quelle delle foto, così la pagina `/duplicati` non riceve video) e il report
`out/video_simili_<data_ora>.tsv`. Non sposta né cancella file.

### Uso

```bash
cd /ws/adp/foto
# prova su 300 video, senza scrivere nel DB le colonne dei duplicati
scripts/.venv/bin/python scripts/trova_video_simili.py --campione 300 --dry-run
# tutti i video: ~70 minuti la prima volta, poi ~2 minuti
scripts/.venv/bin/python scripts/trova_video_simili.py
```

Opzioni utili: `--soglia-hash` (default 10), `--soglia-pixel` (default 0.90),
`--tolleranza-durata` (default 0.005, minimo 0,3 s), `--processi`, `--no-backup`.

Risultato del 13/12/2026 su 4.881 video (25 non leggibili): 172 gruppi, 179 copie oltre
alla migliore (158 a risoluzione diversa, 21 alla stessa risoluzione), 2,34 GiB.
Quasi tutte sono inoltri WhatsApp (640×352) degli originali del telefono.

```sql
-- copie da valutare, ciascuna con la copia migliore del suo gruppo
SELECT dir || '/' || file AS copia, duplicato_video AS migliore
FROM files WHERE duplicato_video_migliore = 0 ORDER BY duplicato_video;
```

### Limiti noti

- **Video tagliati, montaggi, spezzoni:** se inizio o fine sono diversi i fotogrammi non
  corrispondono e la copia non viene trovata (es. un video accorciato prima dell'invio).
- **Video con scritte o filtri aggiunti:** spesso scendono sotto 0,90 e restano fuori.
- **Esportazioni ripetute** dello stesso montaggio (CapCut `lv_0_...`) risultano copie.

## Spostare le copie: `scripts/sposta_copie.py`

Sposta in `foto/duplicati/` le copie trovate da `trova_simili.py` e `trova_video_simili.py`
(`duplicato_migliore = 0` o `duplicato_video_migliore = 0`) e lascia al suo posto la copia
migliore di ogni gruppo. Ogni file mantiene il suo percorso sotto `foto/duplicati/`
(`foto/2016/05/x.mp4` → `foto/duplicati/2016/05/x.mp4`); nessun file viene sovrascritto e
un file viene spostato solo se la copia migliore esiste. Nel DB la colonna `cestino`
prende il nuovo percorso, come per i duplicati esatti. `aggiorna_db.py` non scansiona
`foto/duplicati/`.

```bash
scripts/sposta_copie.py --dry-run   # cosa verrebbe spostato
scripts/sposta_copie.py             # sposta, con backup del DB, report e script di ripristino
```

Eseguito il 13/12/2026: 1.380 foto (1,86 GiB) e 179 video (2,34 GiB) spostati;
ripristino con `out/ripristina_copie_20261213_185347.sh` (poi rimettere `cestino = NULL`).

## Date inserite a mano: `scripts/importa_date.py`

La pagina web `/senza-data` (vedi `foto-web/README.md`) salva le date in
`out/date_inserite.tsv`. Lo script le porta in `files.date_str` nel formato EXIF, con
le parti non note a zero (`1975` → `1975:00:00 00:00:00`, `1975-06-21` →
`1975:06:21 00:00:00`), e scrive la data come inserita in `files.data_manuale`.
Aggiorna solo le immagini senza data o con una data già manuale (con `--sovrascrivi`
anche quelle con una data letta dal file). Si può rilanciare: le date già importate non
cambiano.

```bash
scripts/importa_date.py --dry-run
scripts/importa_date.py
```

## Foto eliminabili: `scripts/importa_eliminabili.py`

Nella stessa pagina `/senza-data` si possono segnare le foto da buttare (casella
"eliminabile" sotto ogni foto, o tutta la cartella). Come per le date, la pagina scrive solo
il file `out/eliminabili.tsv` (colonne `dir`, `file`, `eliminabile`, `segnata_il`); lo script
porta il segno nel DB in `files.eliminabile = 1` (colonna creata se manca). Una riga con
`eliminabile` = `0`, scritta a mano nel TSV, toglie il segno. Lo script non sposta né cancella
file. Dopo l'importazione le foto segnate escono dalla pagina. Si può rilanciare.

```bash
scripts/importa_eliminabili.py --dry-run
scripts/importa_eliminabili.py
```

Per vederle: `SELECT dir, file FROM files WHERE eliminabile = 1 AND cestino IS NULL;`

## Diagramma E-R

Le tabelle `files` e `test` non hanno chiavi primarie né chiavi esterne.
La tabella `visi`, creata da `scripts/analizza_visi.py`, si collega a `files`
tramite la coppia (`dir`, `file`). Non è una chiave esterna dichiarata: il legame
lo mantiene lo script. Una foto può avere zero o più visi.

```mermaid
erDiagram
    files {
        TEXT size      "dimensione in byte"
        TEXT md5sum    "hash MD5 del contenuto"
        TEXT dir       "cartella relativa (es. ./FOTO_VIDEO_TMP/...)"
        TEXT file      "nome del file"
        TEXT suffix    "estensione (jpg, mp4, ...)"
        TEXT type      "image | video | doc | audio | vuoto"
        TEXT date      "sempre vuoto"
        TEXT date_int  "sempre vuoto"
        TEXT date_str  "data EXIF/metadati, formato YYYY:MM:DD HH:MM:SS"
        TEXT duplicato_di "percorso della copia tenuta (NULL se non duplicato)"
        TEXT cestino   "percorso attuale nel cestino (NULL se non spostato)"
        TEXT contenuto "una_persona | piu_persone | documento | panorama | altro | errore"
        INTEGER n_visi "visi trovati (NULL = foto non analizzata per i visi)"
    }
    visi {
        INTEGER id PK
        TEXT dir "foto: files.dir"
        TEXT file "foto: files.file"
        INTEGER x "riquadro del viso in pixel"
        INTEGER y
        INTEGER w
        INTEGER h
        REAL confidenza "0-1"
        INTEGER gruppo "visi simili = stesso numero, NULL = non raggruppato"
        TEXT miniatura "visi/000123.jpg"
        TEXT descrizione "età, espressione, occhiali, foto, data"
        BLOB embedding "impronta SFace, 128 float32"
    }
    files ||--o{ visi : "dir, file"
    test {
        TEXT id
    }
```

## Dizionario dati

### `files` — 44.004 righe

| Colonna    | Tipo | Note |
|------------|------|------|
| `size`     | TEXT | Dimensione in byte (numero memorizzato come testo) |
| `md5sum`   | TEXT | Hash MD5; 41.506 valori distinti, 1.942 gruppi di duplicati |
| `dir`      | TEXT | Percorso della cartella; 906 cartelle distinte |
| `file`     | TEXT | Nome del file |
| `suffix`   | TEXT | Estensione |
| `type`     | TEXT | `image` (36.335), `video` (5.292), `doc` (2.211), `audio` (128), vuoto (38) |
| `date`     | TEXT | Non valorizzata |
| `date_int` | TEXT | Non valorizzata |
| `date_str` | TEXT | Data di scatto/creazione; vuota in 10.695 righe |
| `duplicato_di` | TEXT | Se valorizzato, il file è una copia di questo percorso (relativo al progetto) |
| `cestino` | TEXT | Dove è stato spostato il file (`~/Immagini/foto_cestino_duplicati/...` o `~/Immagini/foto_cestino_vuoti/...`) |
| `contenuto` | TEXT | Contenuto dell'immagine: `una_persona`, `piu_persone`, `documento`, `panorama`, `altro`, `errore`. NULL per i file non immagine o non ancora analizzati. Vedi "Analisi del contenuto delle immagini" |
| `n_visi` | INTEGER | Numero di visi trovati da `scripts/analizza_visi.py`. NULL = foto non ancora analizzata per i visi (o senza persone) |
| `duplicato_contenuto` | TEXT | Immagine con lo stesso contenuto visivo di altre (vedi `scripts/trova_simili.py`): percorso `dir/file` della copia migliore del gruppo, uguale per tutte le immagini del gruppo, migliore compresa. NULL = nessuna copia trovata |
| `duplicato_migliore` | INTEGER | 1 = copia migliore del gruppo (risoluzione più alta), 0 = copia peggiore, NULL = fuori dai gruppi |
| `duplicato_video` | TEXT | Come `duplicato_contenuto`, per i video (vedi `scripts/trova_video_simili.py`): percorso `dir/file` della copia migliore del gruppo. NULL = nessuna copia trovata |
| `data_manuale` | TEXT | Data inserita a mano nella pagina `/senza-data` e importata con `scripts/importa_date.py` (`1975`, `1975-06`, `1975-06-21`, `1975-06-21 14:30`). NULL = data letta dal file o assente |
| `eliminabile` | INTEGER | 1 = foto segnata da buttare nella pagina `/senza-data` e importata con `scripts/importa_eliminabili.py`. NULL = non segnata |
| `duplicato_video_migliore` | INTEGER | 1 = copia migliore del gruppo di video, 0 = copia peggiore, NULL = fuori dai gruppi |

Chiave naturale: (`dir`, `file`). `md5sum` identifica il contenuto e permette di
trovare i duplicati:

```sql
SELECT md5sum, COUNT(*) AS n
FROM files
GROUP BY md5sum
HAVING n > 1;
```

### `visi`

Creata da `scripts/analizza_visi.py` al primo avvio: una riga per ogni viso trovato.

| Colonna | Tipo | Note |
|---------|------|------|
| `id` | INTEGER | Chiave primaria; è anche il nome della miniatura (`visi/000123.jpg`) |
| `dir`, `file` | TEXT | Foto da cui viene il viso: corrispondono a `files.dir`, `files.file` |
| `x`, `y`, `w`, `h` | INTEGER | Riquadro del viso in pixel, nell'immagine originale già ruotata secondo l'EXIF |
| `confidenza` | REAL | Confidenza del rilevatore di visi (da 0,9 a 1) |
| `gruppo` | INTEGER | Visi simili, probabilmente della stessa persona, hanno lo stesso numero. 1 = gruppo più grande. NULL = viso non raggruppato |
| `miniatura` | TEXT | Percorso della miniatura 160×160, relativo alla cartella del progetto |
| `descrizione` | TEXT | Descrizione automatica, es. `Bambino, sorridente. Viso 2 di 3 in foto/2016/12/IMG_1234.jpg, 09/12/2016.` |
| `embedding` | BLOB | Impronta del viso (128 numeri float32) usata per il confronto |

### `impronte_video`

Creata da `scripts/trova_video_simili.py`: una riga per ogni video analizzato.

| Colonna | Tipo | Note |
|---------|------|------|
| `dir`, `file` | TEXT | Chiave primaria; corrispondono a `files.dir`, `files.file` |
| `size` | TEXT | Dimensione al momento dell'analisi: se cambia, l'impronta viene rifatta |
| `durata`, `fps` | REAL | Secondi e fotogrammi al secondo. NULL = video non leggibile (vedi `errore`) |
| `larghezza`, `altezza` | INTEGER | Dimensioni dei fotogrammi, già ruotate |
| `hash` | BLOB | 16 pHash da 64 bit (int64 little endian), uno per fotogramma |
| `validi` | INTEGER | Maschera di bit: il fotogramma k è valido (leggibile e non uniforme) se il bit k è 1 |
| `errore` | TEXT | Messaggio di errore, NULL se tutto bene |

### `test` — 3 righe

| Colonna | Tipo | Note |
|---------|------|------|
| `id`    | TEXT | Tabella di prova, non collegata a `files` |

## Duplicati

Il 2026-12-12 le 2.068 copie duplicate (22,2 GiB) sono state spostate in
`~/Immagini/foto_cestino_duplicati/`, mantenendo la struttura delle cartelle.
I record restano in `files`, con `duplicato_di` e `cestino` valorizzati.
I percorsi in `dir`/`file` sono quelli originali.

Lo stesso giorno i 432 file vuoti (0 byte) sono stati spostati in
`~/Immagini/foto_cestino_vuoti/`: hanno `cestino` valorizzato e `duplicato_di` NULL.

```sql
-- file ancora presenti in foto/
SELECT * FROM files WHERE cestino IS NULL;
```
