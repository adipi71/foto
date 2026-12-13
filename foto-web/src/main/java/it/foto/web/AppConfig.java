package it.foto.web;

import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Properties;

/**
 * Legge application.properties dal classpath oppure, se è impostata la
 * proprietà di sistema {@code app.config}, dal file indicato.
 */
public record AppConfig(
        String dbUrl,
        boolean dbReadOnly,
        String fotoDir,
        String serverHost,
        int serverPort,
        int maxResults,
        int topDirs,
        String dateTsv,
        String eliminabiliTsv) {

    public static AppConfig load() {
        Properties p = new Properties();
        String external = System.getProperty("app.config");
        try (InputStream in = external != null
                ? Files.newInputStream(Path.of(external))
                : AppConfig.class.getResourceAsStream("/application.properties")) {
            if (in == null) {
                throw new IllegalStateException("application.properties non trovato nel classpath");
            }
            p.load(in);
        } catch (IOException e) {
            throw new UncheckedIOException("Impossibile leggere la configurazione", e);
        }
        return new AppConfig(
                required(p, "db.url"),
                Boolean.parseBoolean(p.getProperty("db.readonly", "true")),
                required(p, "foto.dir"),
                p.getProperty("server.host", "localhost"),
                Integer.parseInt(p.getProperty("server.port", "7070")),
                Integer.parseInt(p.getProperty("page.max-results", "100")),
                Integer.parseInt(p.getProperty("page.top-dirs", "15")),
                p.getProperty("date.tsv", "/ws/adp/foto/out/date_inserite.tsv").trim(),
                p.getProperty("eliminabili.tsv", "/ws/adp/foto/out/eliminabili.tsv").trim());
    }

    private static String required(Properties p, String key) {
        String v = p.getProperty(key);
        if (v == null || v.isBlank()) {
            throw new IllegalStateException("Proprietà obbligatoria mancante: " + key);
        }
        return v.trim();
    }
}
