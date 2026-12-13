# foto-web

Pagina web di consultazione del catalogo `../db/foto.sqlite`, con le immagini lette
dall'archivio `../foto/`.

## Prerequisiti

- Java 21 o successivo (Maven facoltativo: c'è il wrapper `./mvnw`).
- Il **DB** in `/ws/adp/foto/db/foto.sqlite` (proprietà `db.url`).
- La **cartella delle foto** in `/ws/adp/foto/foto` (proprietà `foto.dir`; può essere un
  link simbolico, come `foto -> ~/Immagini/foto`).

Se il DB o la cartella delle foto mancano, il server non parte e dice quale dei due manca.
La pagina **non scrive file**, con una sola eccezione: le date e le foto eliminabili
inserite in `/senza-data` vanno nei file TSV `date.tsv` ed `eliminabili.tsv` (vedi sotto). Apre il DB in sola lettura e crea le miniature in
memoria, leggendo le immagini da `foto.dir`. In `foto-web/` non finisce nessuna immagine.
Usa Java 21+, Javalin 7 e JDBC puro (solo `PreparedStatement`, nessun ORM).

## Avvio

```bash
cd /ws/adp/foto/foto-web
mvn compile exec:java      # con Maven installato
./mvnw compile exec:java   # senza Maven: il wrapper lo scarica al primo avvio
```

Poi apri <http://localhost:7070/>. Per fermare: `Ctrl+C`.

## Configurazione

`src/main/resources/application.properties`:

| Proprietà          | Default                               | Significato |
|--------------------|---------------------------------------|-------------|
| `db.url`           | `jdbc:sqlite:/ws/adp/foto/db/foto.sqlite` | URL JDBC del database |
| `foto.dir`         | `/ws/adp/foto/foto`                   | Cartella dell'archivio delle foto (obbligatoria) |
| `db.readonly`      | `true`                                | Apre SQLite in sola lettura |
| `server.host`      | `localhost`                           | `0.0.0.0` per renderla visibile in rete |
| `server.port`      | `7070`                                | Porta HTTP |
| `page.max-results` | `100`                                 | Righe massime nei risultati di ricerca |
| `page.top-dirs`    | `15`                                  | Righe nella tabella "Cartelle più grandi" |
| `date.tsv`         | `/ws/adp/foto/out/date_inserite.tsv`  | File in cui `/senza-data` salva le date inserite a mano |
| `eliminabili.tsv`  | `/ws/adp/foto/out/eliminabili.tsv`    | File in cui `/senza-data` salva le foto segnate eliminabili |

Per usare un file esterno senza ricompilare:

```bash
mvn exec:java -Dapp.config=/percorso/application.properties
```

## Cosa mostra la pagina

- Riquadri: file presenti in `foto/`, duplicati e file vuoti spostati nel cestino,
  file senza data, totale record.
- Ricerca per nome file o cartella, con contenuto e stato di ogni file
  (presente, duplicato nel cestino, vuoto nel cestino).
- Contenuto delle immagini (colonna `files.contenuto`, scritta da
  `scripts/analizza_immagini.py`): una persona, più persone, documento, panorama,
  altro, non leggibile, da analizzare. Cliccando una tipologia si vede l'elenco
  dei file (`/?contenuto=una_persona`, al massimo `page.max-results` righe).
- Ripartizione per tipo, per anno e cartelle più grandi (solo file presenti).
- **Copie di contenuto** (`/duplicati`): i gruppi di immagini con lo stesso contenuto
  visivo trovati da `scripts/trova_simili.py` (colonne `duplicato_contenuto` e
  `duplicato_migliore`), con le miniature. La copia migliore (risoluzione più alta) è
  bordata di verde. 30 gruppi per pagina, filtro per cartella (`/duplicati?cartella=whatsapp`).
  Cliccando una miniatura si apre l'immagine a 1800 px; "file originale" apre il file così com'è.
  Due schede: **Foto** e **Video** (`/duplicati?tipo=video`, gruppi di
  `scripts/trova_video_simili.py`, colonne `duplicato_video` e `duplicato_video_migliore`).
  I video si vedono e si riproducono nella pagina; l'anteprima si carica quando il video
  entra nello schermo. Si contano solo i gruppi con almeno una copia ancora presente:
  dopo `scripts/sposta_copie.py` la pagina è vuota.
- **Foto senza data** (`/senza-data`): le immagini presenti con `date_str` vuota, una
  cartella alla volta (60 per pagina), con un campo data sotto ogni miniatura. La data si
  salva da sola quando si esce dal campo o si preme Invio; formati: `1975`, `1975-06`,
  `1975-06-21`, `21/06/1975`, `1975-06-21 14:30`; campo vuoto = cancella. In cima c'è
  "Data per tutta la cartella", già compilata se il nome della cartella contiene una data
  (`2011.04.11-Compleanno` → `2011-04-11`), da applicare alle foto ancora senza data o a
  tutte. Le date vanno solo nel file `date.tsv` (colonne `dir`, `file`, `data`,
  `inserita_il`), mai nel DB: per portarle nel DB si usa `scripts/importa_date.py`, dopo
  il quale le foto escono dalla pagina.
  Sotto ogni foto c'è anche la casella **eliminabile**, e in cima il pulsante "Segna tutta la
  cartella eliminabile": le foto segnate sono bordate di rosso e vanno nel file
  `eliminabili.tsv` (colonne `dir`, `file`, `eliminabile`, `segnata_il`; togliendo il segno
  la riga sparisce). Nel DB entrano con `scripts/importa_eliminabili.py`
  (`files.eliminabile = 1`), dopo il quale escono dalla pagina.

### Immagini

| Indirizzo | Cosa restituisce |
|---|---|
| `/img/mini?d=<dir>&f=<file>` | JPEG con lato lungo di 400 px, raddrizzato secondo l'EXIF |
| `/img/vedi?d=<dir>&f=<file>` | JPEG con lato lungo di 1800 px |
| `/img/originale?d=<dir>&f=<file>` | il file originale, invariato |
| `/video?d=<dir>&f=<file>` | un video, invariato, con le richieste Range (per anteprima e riproduzione) |
| `POST /senza-data/salva` | `d`, `f`, `data`: salva la data di una foto nel TSV; risponde con la data normalizzata |
| `POST /senza-data/cartella` | `d`, `data`, `tutte`: la stessa data a tutte le foto senza data della cartella |
| `POST /senza-data/eliminabile` | `d`, `f`, `eliminabile` (1/0): segna o toglie il segno di una foto; risponde 1 o 0 |
| `POST /senza-data/eliminabile-cartella` | `d`: segna eliminabili tutte le foto senza data della cartella; risponde quante |

Le `POST` accettano solo richieste dalla pagina stessa (intestazione `Origin` uguale
all'indirizzo del server) e solo per immagini presenti senza data nel DB.

`d` e `f` sono le colonne `dir` e `file` del DB. Vengono servite solo immagini presenti
nel catalogo (non nel cestino) e il cui percorso reale sta dentro `foto.dir`: tutto il
resto risponde 404. Le versioni ridotte sono generate a ogni richiesta (circa 0,2 s per
una foto da 12 Mpx) e tenute in una cache in RAM di 600 immagini; il browser le tiene
in cache per un giorno. I formati che Java non legge (HEIC, WebP) vengono passati al
browser come originale.

## Struttura

```
src/main/java/it/foto/web/
├── App.java            # avvio Javalin e rotte
├── AppConfig.java      # lettura di application.properties
├── Database.java       # connessioni JDBC (DriverManager)
├── FotoRepository.java # query SQL con PreparedStatement
├── HomePage.java       # HTML della pagina principale e stile comune (con escape dell'output)
├── DuplicatiPage.java  # HTML della pagina /duplicati (foto e video)
├── SenzaDataPage.java  # HTML della pagina /senza-data
├── DateManuali.java    # date inserite a mano: controllo del formato, salvate con RegistroTsv
├── RegistroTsv.java    # file TSV dir/file/valore scritti da /senza-data (date, eliminabili)
└── Immagini.java       # lettura da foto.dir e miniature in memoria (EXIF, sicurezza percorsi)
```
