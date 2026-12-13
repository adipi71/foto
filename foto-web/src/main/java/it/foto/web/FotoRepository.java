package it.foto.web;

import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;

/**
 * Query sulla tabella {@code files}, solo JDBC con PreparedStatement.
 * "Attivo" = file ancora presente in foto/ (colonna cestino NULL).
 */
public final class FotoRepository {

    public record Summary(long totalFiles, long totalBytes,
                          long activeFiles, long activeBytes, long activeDistinct,
                          long duplicateFiles, long duplicateBytes,
                          long emptyFiles, long noDateFiles) {}

    public record Group(String label, long files, long bytes) {}

    public record FileRow(String dir, String file, String type, long bytes,
                          String dateStr, String md5, String duplicatoDi, String cestino,
                          String contenuto) {}

    /** Valori di files.contenuto scritti da scripts/analizza_immagini.py, nell'ordine di visualizzazione. */
    public static final List<String> CONTENUTI =
            List.of("una_persona", "piu_persone", "documento", "panorama", "altro", "errore");
    /** Valore fittizio per le immagini non ancora analizzate (contenuto NULL). */
    public static final String DA_ANALIZZARE = "da_analizzare";

    // Stesse estensioni di scripts/analizza_immagini.py
    private static final String FILTRO_IMMAGINI =
            "lower(suffix) IN ('jpg','jpeg','png','tif','tiff','heic','heif','webp','bmp','gif') AND size <> '0'";

    private static final String SQL_BY_CONTENUTO = """
            SELECT COALESCE(contenuto, ?) AS c,
                   COUNT(*), COALESCE(SUM(CAST(size AS INTEGER)), 0)
            FROM files
            WHERE cestino IS NULL AND (contenuto IS NOT NULL OR %s)
            GROUP BY c
            """.formatted(FILTRO_IMMAGINI);

    private static final String COLONNE_FILE =
            "dir, file, type, CAST(size AS INTEGER), date_str, md5sum, duplicato_di, cestino, contenuto";

    private static final String SQL_BY_CONTENUTO_FILES = """
            SELECT %s FROM files
            WHERE cestino IS NULL AND contenuto = ?
            ORDER BY dir, file
            LIMIT ?
            """.formatted(COLONNE_FILE);

    private static final String SQL_DA_ANALIZZARE_FILES = """
            SELECT %s FROM files
            WHERE cestino IS NULL AND contenuto IS NULL AND %s
            ORDER BY dir, file
            LIMIT ?
            """.formatted(COLONNE_FILE, FILTRO_IMMAGINI);

    private static final String SQL_SUMMARY = """
            SELECT COUNT(*),
                   COALESCE(SUM(CAST(size AS INTEGER)), 0),
                   SUM(cestino IS NULL),
                   COALESCE(SUM(CASE WHEN cestino IS NULL THEN CAST(size AS INTEGER) END), 0),
                   COUNT(DISTINCT CASE WHEN cestino IS NULL THEN md5sum END),
                   SUM(duplicato_di IS NOT NULL),
                   COALESCE(SUM(CASE WHEN duplicato_di IS NOT NULL THEN CAST(size AS INTEGER) END), 0),
                   SUM(size = ?),
                   SUM(cestino IS NULL AND COALESCE(date_str, '') = '')
            FROM files
            """;

    private static final String SQL_BY_TYPE = """
            SELECT CASE WHEN type = '' THEN ? ELSE type END AS t,
                   COUNT(*), COALESCE(SUM(CAST(size AS INTEGER)), 0)
            FROM files
            WHERE cestino IS NULL
            GROUP BY t
            ORDER BY 3 DESC
            """;

    // Date valide: "2016:05:20 12:26:36" (EXIF), "20160520_122636" o "20160520" (dal nome file),
    // con anno plausibile. Nel DB ci sono anche valori come "2094", "2043073" o "0000:00:00".
    private static final String SQL_BY_YEAR = """
            SELECT CASE
                     WHEN COALESCE(date_str, '') = '' THEN ?
                     WHEN (date_str GLOB '[12][0-9][0-9][0-9]:[01][0-9]:[0-3][0-9]*'
                           OR date_str GLOB '[12][0-9][0-9][0-9][01][0-9][0-3][0-9]'
                           OR date_str GLOB '[12][0-9][0-9][0-9][01][0-9][0-3][0-9]_*')
                          AND CAST(substr(date_str, 1, 4) AS INTEGER) BETWEEN ? AND ?
                     THEN substr(date_str, 1, 4)
                     ELSE ?
                   END AS y,
                   COUNT(*), COALESCE(SUM(CAST(size AS INTEGER)), 0)
            FROM files
            WHERE cestino IS NULL
            GROUP BY y
            ORDER BY y
            """;

    private static final int MIN_YEAR = 1900;

    private static final String SQL_TOP_DIRS = """
            SELECT dir, COUNT(*), COALESCE(SUM(CAST(size AS INTEGER)), 0) AS b
            FROM files
            WHERE cestino IS NULL
            GROUP BY dir
            ORDER BY b DESC
            LIMIT ?
            """;

    private static final String SQL_SEARCH = """
            SELECT dir, file, type, CAST(size AS INTEGER), date_str, md5sum, duplicato_di, cestino, contenuto
            FROM files
            WHERE file LIKE ? ESCAPE '\\' OR dir LIKE ? ESCAPE '\\'
            ORDER BY dir, file
            LIMIT ?
            """;

    private final Database db;

    public FotoRepository(Database db) {
        this.db = db;
    }

    public Summary summary() throws SQLException {
        try (Connection c = db.connect(); PreparedStatement ps = c.prepareStatement(SQL_SUMMARY)) {
            ps.setString(1, "0");
            try (ResultSet rs = ps.executeQuery()) {
                rs.next();
                return new Summary(rs.getLong(1), rs.getLong(2), rs.getLong(3), rs.getLong(4),
                        rs.getLong(5), rs.getLong(6), rs.getLong(7), rs.getLong(8), rs.getLong(9));
            }
        }
    }

    public List<Group> byType() throws SQLException {
        return groups(SQL_BY_TYPE, ps -> ps.setString(1, "(senza tipo)"));
    }

    public List<Group> byYear() throws SQLException {
        return groups(SQL_BY_YEAR, ps -> {
            ps.setString(1, "senza data");
            ps.setInt(2, MIN_YEAR);
            ps.setInt(3, java.time.Year.now().getValue());
            ps.setString(4, "data non valida");
        });
    }

    public List<Group> topDirs(int limit) throws SQLException {
        return groups(SQL_TOP_DIRS, ps -> ps.setInt(1, limit));
    }

    /** Cerca per nome file o cartella (sottostringa, senza distinzione maiuscole per ASCII). */
    public List<FileRow> search(String text, int limit) throws SQLException {
        String pattern = "%" + escapeLike(text) + "%";
        List<FileRow> out = new ArrayList<>();
        try (Connection c = db.connect(); PreparedStatement ps = c.prepareStatement(SQL_SEARCH)) {
            ps.setString(1, pattern);
            ps.setString(2, pattern);
            ps.setInt(3, limit);
            readFiles(ps, out);
        }
        return out;
    }

    /** Immagini presenti per tipologia di contenuto, nell'ordine di CONTENUTI; ultime quelle da analizzare. */
    public List<Group> byContenuto() throws SQLException {
        List<Group> raw = groups(SQL_BY_CONTENUTO, ps -> ps.setString(1, DA_ANALIZZARE));
        List<Group> out = new ArrayList<>();
        for (String c : CONTENUTI) {
            raw.stream().filter(g -> g.label().equals(c)).findFirst().ifPresent(out::add);
        }
        // valori non previsti (es. il vecchio "persone") e, per ultime, le immagini da analizzare
        raw.stream().filter(g -> !CONTENUTI.contains(g.label()) && !g.label().equals(DA_ANALIZZARE)).forEach(out::add);
        raw.stream().filter(g -> g.label().equals(DA_ANALIZZARE)).findFirst().ifPresent(out::add);
        return out;
    }

    /** File presenti con una data tipologia di contenuto (DA_ANALIZZARE = immagini non ancora analizzate). */
    public List<FileRow> byContenutoFiles(String contenuto, int limit) throws SQLException {
        List<FileRow> out = new ArrayList<>();
        boolean daAnalizzare = DA_ANALIZZARE.equals(contenuto);
        try (Connection c = db.connect();
             PreparedStatement ps = c.prepareStatement(daAnalizzare ? SQL_DA_ANALIZZARE_FILES : SQL_BY_CONTENUTO_FILES)) {
            int i = 1;
            if (!daAnalizzare) {
                ps.setString(i++, contenuto);
            }
            ps.setInt(i, limit);
            readFiles(ps, out);
        }
        return out;
    }

    private static void readFiles(PreparedStatement ps, List<FileRow> out) throws SQLException {
        try (ResultSet rs = ps.executeQuery()) {
            while (rs.next()) {
                out.add(new FileRow(rs.getString(1), rs.getString(2), rs.getString(3), rs.getLong(4),
                        rs.getString(5), rs.getString(6), rs.getString(7), rs.getString(8), rs.getString(9)));
            }
        }
    }

    @FunctionalInterface
    private interface Binder {
        void bind(PreparedStatement ps) throws SQLException;
    }

    private List<Group> groups(String sql, Binder binder) throws SQLException {
        List<Group> out = new ArrayList<>();
        try (Connection c = db.connect(); PreparedStatement ps = c.prepareStatement(sql)) {
            binder.bind(ps);
            try (ResultSet rs = ps.executeQuery()) {
                while (rs.next()) {
                    out.add(new Group(rs.getString(1), rs.getLong(2), rs.getLong(3)));
                }
            }
        }
        return out;
    }

    private static String escapeLike(String s) {
        return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_");
    }
}
