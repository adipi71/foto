# foto-web

Pagina web di consultazione del catalogo `../db/foto.sqlite`, con le immagini lette
dall'archivio `../foto/`.

## Prerequisiti

- Java 21 o successivo (Maven facoltativo: c'è il wrapper `./mvnw`).
- Il **DB** in `/ws/adp/foto/db/foto.sqlite` (proprietà `db.url`).
- La **cartella delle foto** in `/ws/adp/foto/foto` (proprietà `foto.dir`; può essere un
  link simbolico, come `foto -> ~/Immagini/foto`).

Se il DB o la cartella delle foto mancano, il server non parte e dice quale dei due manca.
La pagina **non scrive mai file**: apre il DB in sola lettura e crea le miniature in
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

### Immagini

| Indirizzo | Cosa restituisce |
|---|---|
| `/img/mini?d=<dir>&f=<file>` | JPEG con lato lungo di 400 px, raddrizzato secondo l'EXIF |
| `/img/vedi?d=<dir>&f=<file>` | JPEG con lato lungo di 1800 px |
| `/img/originale?d=<dir>&f=<file>` | il file originale, invariato |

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
├── DuplicatiPage.java  # HTML della pagina /duplicati
└── Immagini.java       # lettura da foto.dir e miniature in memoria (EXIF, sicurezza percorsi)
```
