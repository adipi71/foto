package it.foto.web;

import io.javalin.Javalin;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import io.javalin.http.Context;

import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.List;
import java.util.Optional;

public final class App {

    private static final Logger LOG = LoggerFactory.getLogger(App.class);
    private static final int MAX_QUERY_LENGTH = 200;
    private static final int GRUPPI_PER_PAGINA = 30;
    private static final int LATO_MINIATURA = 400;   // px: nitida anche su schermi ad alta densità
    private static final int LATO_VISTA = 1800;      // px: per vedere l'immagine a tutto schermo
    private static final int FOTO_PER_PAGINA = 60;   // pagina /senza-data

    private App() {}

    public static void main(String[] args) {
        AppConfig cfg = AppConfig.load();
        FotoRepository repo = new FotoRepository(new Database(cfg));
        Immagini immagini = new Immagini(cfg.fotoDir());
        LOG.info("Immagini lette da {}", immagini.radice());
        DateManuali date = new DateManuali(cfg.dateTsv());
        LOG.info("Date inserite a mano salvate in {} ({} finora)", date.file(), date.quante());
        RegistroTsv eliminabili = new RegistroTsv(cfg.eliminabiliTsv(), "eliminabile", "segnata_il");
        LOG.info("Foto eliminabili salvate in {} ({} finora)", eliminabili.file(), eliminabili.quante("1"));

        // Verifica subito che il DB sia raggiungibile, invece di scoprirlo alla prima richiesta
        try {
            LOG.info("DB {} ok: {} record", cfg.dbUrl(), repo.summary().totalFiles());
        } catch (SQLException e) {
            throw new IllegalStateException("Impossibile aprire il DB " + cfg.dbUrl(), e);
        }

        Javalin.create(config -> {
            config.jetty.host = cfg.serverHost();
            config.jetty.port = cfg.serverPort();

            config.routes.get("/", ctx -> {
                String q = ctx.queryParam("q");
                q = q == null ? "" : q.strip();
                if (q.length() > MAX_QUERY_LENGTH) q = q.substring(0, MAX_QUERY_LENGTH);
                List<FotoRepository.FileRow> results = q.isEmpty() ? List.of() : repo.search(q, cfg.maxResults());

                // ?contenuto=una_persona ecc.: accetta solo i valori previsti
                String contenuto = ctx.queryParam("contenuto");
                if (contenuto != null && !FotoRepository.CONTENUTI.contains(contenuto)
                        && !FotoRepository.DA_ANALIZZARE.equals(contenuto)) {
                    contenuto = null;
                }
                List<FotoRepository.FileRow> contenutoFiles =
                        contenuto == null ? List.of() : repo.byContenutoFiles(contenuto, cfg.maxResults());

                ctx.html(HomePage.render(repo.summary(), repo.byType(), repo.byYear(),
                        repo.topDirs(cfg.topDirs()), repo.byContenuto(), contenuto, contenutoFiles,
                        q, results, cfg.maxResults(), repo.dupSummary(FotoRepository.Tipo.FOTO),
                        repo.dupSummary(FotoRepository.Tipo.VIDEO)));
            });

            config.routes.get("/duplicati", ctx -> {
                FotoRepository.Tipo tipo = FotoRepository.Tipo.da(ctx.queryParam("tipo"));
                String cartella = ctx.queryParam("cartella");
                cartella = cartella == null ? "" : cartella.strip();
                if (cartella.length() > MAX_QUERY_LENGTH) cartella = cartella.substring(0, MAX_QUERY_LENGTH);
                int pagina = 1;
                try {
                    pagina = Math.max(1, Integer.parseInt(ctx.queryParamAsClass("pagina", String.class).getOrDefault("1")));
                } catch (NumberFormatException ignored) {
                    // pagina non valida: si mostra la prima
                }
                FotoRepository.DupSummary dup = repo.dupSummary(tipo);
                long tot = dup.disponibile() ? repo.dupGroupCount(tipo, cartella) : 0;
                long ultima = Math.max(1, (tot + GRUPPI_PER_PAGINA - 1) / GRUPPI_PER_PAGINA);
                pagina = (int) Math.min(pagina, ultima);
                List<FotoRepository.DupGroup> gruppi = dup.disponibile()
                        ? repo.dupGroups(tipo, cartella, GRUPPI_PER_PAGINA, (pagina - 1) * GRUPPI_PER_PAGINA) : List.of();
                ctx.html(DuplicatiPage.render(tipo, dup, gruppi, tot, cartella, pagina, GRUPPI_PER_PAGINA));
            });

            // Immagini: solo file presenti nel catalogo e dentro foto/. Le versioni ridotte sono
            // create in memoria a ogni richiesta (con una piccola cache in RAM): mai scritte su disco.
            config.routes.get("/img/mini", ctx -> immagineRidotta(ctx, repo, immagini, LATO_MINIATURA));
            config.routes.get("/img/vedi", ctx -> immagineRidotta(ctx, repo, immagini, LATO_VISTA));
            config.routes.get("/img/originale", ctx -> {
                Optional<Path> p = trova(ctx, repo, immagini);
                if (p.isEmpty()) return;
                ctx.header("Cache-Control", "private, max-age=3600");
                ctx.contentType(Immagini.mime(p.get().getFileName().toString()));
                ctx.result(Files.newInputStream(p.get()));
            });

            // Foto senza data: una cartella alla volta, le date vanno nel TSV (mai nel DB)
            config.routes.get("/senza-data", ctx -> {
                String cartella = ctx.queryParam("cartella");
                cartella = cartella == null ? "" : cartella;
                List<FotoRepository.Group> cartelle = repo.senzaDataCartelle();
                final String scelta = cartella;
                long tot = cartelle.stream().filter(g -> g.label().equals(scelta))
                        .mapToLong(FotoRepository.Group::files).findFirst().orElse(0);
                long ultima = Math.max(1, (tot + FOTO_PER_PAGINA - 1) / FOTO_PER_PAGINA);
                int pagina = (int) Math.min(numeroPagina(ctx), ultima);
                List<FotoRepository.FileRow> files = tot == 0 ? List.of()
                        : repo.senzaDataFiles(cartella, FOTO_PER_PAGINA, (pagina - 1) * FOTO_PER_PAGINA);
                ctx.html(SenzaDataPage.render(cartelle, cartella, files, tot, pagina, FOTO_PER_PAGINA, date, eliminabili));
            });

            // Una foto: d, f, data (vuota = cancella). Risponde con la data normalizzata.
            config.routes.post("/senza-data/salva", ctx -> {
                if (!stessaOrigine(ctx)) return;
                String d = ctx.formParam("d"), f = ctx.formParam("f");
                if (d == null || f == null || !repo.senzaData(d, f)) {
                    ctx.status(404).result("Foto non trovata o con una data già nel DB");
                    return;
                }
                String data;
                try {
                    data = DateManuali.normalizza(ctx.formParam("data"));
                } catch (IllegalArgumentException e) {
                    ctx.status(400).result(e.getMessage());
                    return;
                }
                date.salva(List.<String[]>of(new String[] {d, f}), data);
                ctx.result(data);
            });

            // Tutta una cartella: d, data, tutte=1 per sostituire anche le date già inserite.
            // Risponde "<numero di foto aggiornate>\t<data normalizzata>".
            config.routes.post("/senza-data/cartella", ctx -> {
                if (!stessaOrigine(ctx)) return;
                String d = ctx.formParam("d");
                boolean tutte = "1".equals(ctx.formParam("tutte"));
                String data;
                try {
                    data = DateManuali.normalizza(ctx.formParam("data"));
                } catch (IllegalArgumentException e) {
                    ctx.status(400).result(e.getMessage());
                    return;
                }
                if (d == null || data.isEmpty()) {
                    ctx.status(400).result("Serve una data");
                    return;
                }
                List<String[]> scelte = new java.util.ArrayList<>();
                for (FotoRepository.FileRow r : repo.senzaDataFiles(d, Integer.MAX_VALUE, 0)) {
                    if (tutte || date.data(r.dir(), r.file()).isEmpty()) scelte.add(new String[] {r.dir(), r.file()});
                }
                if (!scelte.isEmpty()) date.salva(scelte, data);
                ctx.result(scelte.size() + "\t" + data);
            });

            // Foto eliminabili: d, f, eliminabile=1 per segnarla, 0 per togliere il segno.
            // Come le date vanno solo nel TSV; nel DB con scripts/importa_eliminabili.py.
            config.routes.post("/senza-data/eliminabile", ctx -> {
                if (!stessaOrigine(ctx)) return;
                String d = ctx.formParam("d"), f = ctx.formParam("f");
                if (d == null || f == null || !repo.senzaData(d, f)) {
                    ctx.status(404).result("Foto non trovata o con una data già nel DB");
                    return;
                }
                String valore = "1".equals(ctx.formParam("eliminabile")) ? "1" : "";
                eliminabili.salva(List.<String[]>of(new String[] {d, f}), valore);
                ctx.result(valore.isEmpty() ? "0" : "1");
            });

            // Tutta una cartella eliminabile: d. Risponde con il numero di foto segnate.
            config.routes.post("/senza-data/eliminabile-cartella", ctx -> {
                if (!stessaOrigine(ctx)) return;
                String d = ctx.formParam("d");
                if (d == null) {
                    ctx.status(400).result("Manca la cartella");
                    return;
                }
                List<String[]> scelte = new java.util.ArrayList<>();
                for (FotoRepository.FileRow r : repo.senzaDataFiles(d, Integer.MAX_VALUE, 0)) {
                    scelte.add(new String[] {r.dir(), r.file()});
                }
                if (!scelte.isEmpty()) eliminabili.salva(scelte, "1");
                ctx.result(String.valueOf(scelte.size()));
            });

            // Video: il file così com'è, con le richieste Range (il browser legge solo l'inizio per
            // l'anteprima e salta avanti durante la riproduzione). Stessi controlli delle immagini.
            config.routes.get("/video", ctx -> {
                Optional<Path> p = trova(ctx, repo, immagini);
                if (p.isEmpty()) return;
                ctx.header("Cache-Control", "private, max-age=3600");
                ctx.writeSeekableStream(Files.newInputStream(p.get()),
                        Immagini.mime(p.get().getFileName().toString()), Files.size(p.get()));
            });

            config.routes.exception(SQLException.class, (e, ctx) -> {
                LOG.error("Errore DB", e);
                ctx.status(500).html("<!DOCTYPE html><meta charset=\"utf-8\"><title>Errore</title>"
                        + "<p>Errore nel leggere il database: " + HomePage.esc(e.getMessage()) + "</p>");
            });
        }).start();

        LOG.info("Pagina disponibile su http://{}:{}/", cfg.serverHost(), cfg.serverPort());
    }

    private static int numeroPagina(Context ctx) {
        try {
            return Math.max(1, Integer.parseInt(ctx.queryParamAsClass("pagina", String.class).getOrDefault("1")));
        } catch (NumberFormatException e) {
            return 1;
        }
    }

    /**
     * Le richieste che scrivono accettano solo chiamate dalla pagina stessa: un altro sito aperto
     * nel browser non può inserire date (il browser manda sempre Origin con le POST da fetch/form).
     */
    private static boolean stessaOrigine(Context ctx) {
        String origine = ctx.header("Origin");
        String host = ctx.header("Host");
        if (origine == null || host == null || !(origine.equals("http://" + host) || origine.equals("https://" + host))) {
            ctx.status(403).result("Richiesta non ammessa");
            return false;
        }
        return true;
    }

    /** File richiesto con ?d=dir&f=file, se è nel catalogo, presente e dentro foto/; altrimenti 404. */
    private static Optional<Path> trova(Context ctx, FotoRepository repo, Immagini immagini) throws SQLException {
        String d = ctx.queryParam("d"), f = ctx.queryParam("f");
        Optional<Path> p = d == null || f == null || !repo.presente(d, f) ? Optional.empty() : immagini.risolvi(d, f);
        if (p.isEmpty()) ctx.status(404).result("File non trovato");
        return p;
    }

    private static void immagineRidotta(Context ctx, FotoRepository repo, Immagini immagini, int lato)
            throws SQLException, InterruptedException {
        Optional<Path> p = trova(ctx, repo, immagini);
        if (p.isEmpty()) return;
        Optional<byte[]> jpeg = immagini.ridotta(p.get(), lato);
        if (jpeg.isEmpty()) {
            // formato che Java non sa leggere (es. HEIC): si manda l'originale, il browser fa da sé
            ctx.redirect("/img/originale?" + ctx.queryString());
            return;
        }
        ctx.header("Cache-Control", "private, max-age=86400");
        ctx.contentType("image/jpeg");
        ctx.result(jpeg.get());
    }
}
