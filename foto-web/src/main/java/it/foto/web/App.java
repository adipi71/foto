package it.foto.web;

import io.javalin.Javalin;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.sql.SQLException;
import java.util.List;

public final class App {

    private static final Logger LOG = LoggerFactory.getLogger(App.class);
    private static final int MAX_QUERY_LENGTH = 200;

    private App() {}

    public static void main(String[] args) {
        AppConfig cfg = AppConfig.load();
        FotoRepository repo = new FotoRepository(new Database(cfg));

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
                        q, results, cfg.maxResults()));
            });

            config.routes.exception(SQLException.class, (e, ctx) -> {
                LOG.error("Errore DB", e);
                ctx.status(500).html("<!DOCTYPE html><meta charset=\"utf-8\"><title>Errore</title>"
                        + "<p>Errore nel leggere il database: " + HomePage.esc(e.getMessage()) + "</p>");
            });
        }).start();

        LOG.info("Pagina disponibile su http://{}:{}/", cfg.serverHost(), cfg.serverPort());
    }
}
