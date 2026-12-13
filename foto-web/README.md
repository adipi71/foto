# foto-web

Pagina web di consultazione del catalogo `../foto.sqlite`.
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
| `db.url`           | `jdbc:sqlite:/ws/adp/foto/foto.sqlite` | URL JDBC del database |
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

## Struttura

```
src/main/java/it/foto/web/
├── App.java            # avvio Javalin e rotte
├── AppConfig.java      # lettura di application.properties
├── Database.java       # connessioni JDBC (DriverManager)
├── FotoRepository.java # query SQL con PreparedStatement
└── HomePage.java       # HTML della pagina (con escape dell'output)
```
