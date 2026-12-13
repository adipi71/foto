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

    private App() {}

    public static void main(String[] args) {
        AppConfig cfg = AppConfig.load();
        FotoRepository repo = new FotoRepository(new Database(cfg));
        Immagini immagini = new Immagini(cfg.fotoDir());
        LOG.info("Immagini lette da {}", immagini.radice());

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
                        q, results, cfg.maxResults(), repo.dupSummary()));
            });

            config.routes.get("/duplicati", ctx -> {
                String cartella = ctx.queryParam("cartella");
                cartella = cartella == null ? "" : cartella.strip();
                if (cartella.length() > MAX_QUERY_LENGTH) cartella = cartella.substring(0, MAX_QUERY_LENGTH);
                int pagina = 1;
                try {
                    pagina = Math.max(1, Integer.parseInt(ctx.queryParamAsClass("pagina", String.class).getOrDefault("1")));
                } catch (NumberFormatException ignored) {
                    // pagina non valida: si mostra la prima
                }
                FotoRepository.DupSummary dup = repo.dupSummary();
                long tot = dup.disponibile() ? repo.dupGroupCount(cartella) : 0;
                long ultima = Math.max(1, (tot + GRUPPI_PER_PAGINA - 1) / GRUPPI_PER_PAGINA);
                pagina = (int) Math.min(pagina, ultima);
                List<FotoRepository.DupGroup> gruppi = dup.disponibile()
                        ? repo.dupGroups(cartella, GRUPPI_PER_PAGINA, (pagina - 1) * GRUPPI_PER_PAGINA) : List.of();
                ctx.html(DuplicatiPage.render(dup, gruppi, tot, cartella, pagina, GRUPPI_PER_PAGINA));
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

            config.routes.exception(SQLException.class, (e, ctx) -> {
                LOG.error("Errore DB", e);
                ctx.status(500).html("<!DOCTYPE html><meta charset=\"utf-8\"><title>Errore</title>"
                        + "<p>Errore nel leggere il database: " + HomePage.esc(e.getMessage()) + "</p>");
            });
        }).start();

        LOG.info("Pagina disponibile su http://{}:{}/", cfg.serverHost(), cfg.serverPort());
    }

    /** File richiesto con ?d=dir&f=file, se è nel catalogo, presente e dentro foto/; altrimenti 404. */
    private static Optional<Path> trova(Context ctx, FotoRepository repo, Immagini immagini) throws SQLException {
        String d = ctx.queryParam("d"), f = ctx.queryParam("f");
        Optional<Path> p = d == null || f == null || !repo.presente(d, f) ? Optional.empty() : immagini.risolvi(d, f);
        if (p.isEmpty()) ctx.status(404).result("Immagine non trovata");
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
