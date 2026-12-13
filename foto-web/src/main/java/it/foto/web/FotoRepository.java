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

    /** Riepilogo delle copie di contenuto (colonne duplicato_contenuto/duplicato_migliore). */
    public record DupSummary(boolean disponibile, long gruppi, long copie, long bytesCopie) {}

    /** Un'immagine di un gruppo di copie. larghezza/altezza 0 se non note (tabella impronte assente). */
    public record DupFile(String dir, String file, long bytes, String dateStr, String contenuto,
                          int larghezza, int altezza, boolean migliore) {}

    public record DupGroup(String chiave, List<DupFile> files) {}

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

    // Copie di contenuto: scritte da scripts/trova_simili.py. Solo file ancora presenti.
    // Il filtro (?2) vale per i gruppi con almeno un'immagine in una cartella che contiene il testo.
    private static final String SQL_DUP_SUMMARY = """
            SELECT COUNT(DISTINCT duplicato_contenuto),
                   SUM(duplicato_migliore = 0),
                   COALESCE(SUM(CASE WHEN duplicato_migliore = 0 THEN CAST(size AS INTEGER) END), 0)
            FROM files
            WHERE cestino IS NULL AND duplicato_contenuto IS NOT NULL
            """;

    private static final String SQL_DUP_GRUPPI = """
            SELECT duplicato_contenuto
            FROM files
            WHERE cestino IS NULL AND duplicato_contenuto IS NOT NULL
            GROUP BY duplicato_contenuto
            HAVING SUM(dir LIKE ? ESCAPE '\\') > 0
            ORDER BY COUNT(*) DESC,
                     SUM(CASE WHEN duplicato_migliore = 0 THEN CAST(size AS INTEGER) ELSE 0 END) DESC,
                     duplicato_contenuto
            LIMIT ? OFFSET ?
            """;

    private static final String SQL_DUP_CONTA = """
            SELECT COUNT(*) FROM (
                SELECT 1 FROM files
                WHERE cestino IS NULL AND duplicato_contenuto IS NOT NULL
                GROUP BY duplicato_contenuto
                HAVING SUM(dir LIKE ? ESCAPE '\\') > 0)
            """;

    private static final String SQL_DUP_FILES = """
            SELECT f.duplicato_contenuto, f.dir, f.file, CAST(f.size AS INTEGER), f.date_str, f.contenuto,
                   %s, f.duplicato_migliore
            FROM files f %s
            WHERE f.cestino IS NULL AND f.duplicato_contenuto IN (%s)
            ORDER BY f.duplicato_migliore DESC, f.dir, f.file
            """;

    private static final String SQL_PRESENTE =
            "SELECT 1 FROM files WHERE dir = ? AND file = ? AND cestino IS NULL AND size <> '0' LIMIT 1";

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

    /** True se il file è nel catalogo e ancora presente in foto/: solo questi possono essere mostrati. */
    public boolean presente(String dir, String file) throws SQLException {
        try (Connection c = db.connect(); PreparedStatement ps = c.prepareStatement(SQL_PRESENTE)) {
            ps.setString(1, dir);
            ps.setString(2, file);
            try (ResultSet rs = ps.executeQuery()) {
                return rs.next();
            }
        }
    }

    public DupSummary dupSummary() throws SQLException {
        try (Connection c = db.connect()) {
            if (!haColonna(c, "files", "duplicato_contenuto") || !haColonna(c, "files", "duplicato_migliore")) {
                return new DupSummary(false, 0, 0, 0);
            }
            try (PreparedStatement ps = c.prepareStatement(SQL_DUP_SUMMARY); ResultSet rs = ps.executeQuery()) {
                rs.next();
                return new DupSummary(true, rs.getLong(1), rs.getLong(2), rs.getLong(3));
            }
        }
    }

    /** Numero di gruppi con almeno un'immagine in una cartella che contiene {@code cartella}. */
    public long dupGroupCount(String cartella) throws SQLException {
        try (Connection c = db.connect(); PreparedStatement ps = c.prepareStatement(SQL_DUP_CONTA)) {
            ps.setString(1, "%" + escapeLike(cartella) + "%");
            try (ResultSet rs = ps.executeQuery()) {
                rs.next();
                return rs.getLong(1);
            }
        }
    }

    /** Gruppi di copie, dai più numerosi; in ogni gruppo prima la copia migliore. */
    public List<DupGroup> dupGroups(String cartella, int limit, int offset) throws SQLException {
        List<String> chiavi = new ArrayList<>();
        try (Connection c = db.connect()) {
            try (PreparedStatement ps = c.prepareStatement(SQL_DUP_GRUPPI)) {
                ps.setString(1, "%" + escapeLike(cartella) + "%");
                ps.setInt(2, limit);
                ps.setInt(3, offset);
                try (ResultSet rs = ps.executeQuery()) {
                    while (rs.next()) chiavi.add(rs.getString(1));
                }
            }
            if (chiavi.isEmpty()) return List.of();

            boolean impronte = haTabella(c, "impronte");
            String sql = SQL_DUP_FILES.formatted(
                    impronte ? "COALESCE(i.larghezza, 0), COALESCE(i.altezza, 0)" : "0, 0",
                    impronte ? "LEFT JOIN impronte i ON i.dir = f.dir AND i.file = f.file" : "",
                    String.join(",", java.util.Collections.nCopies(chiavi.size(), "?")));
            java.util.Map<String, List<DupFile>> perGruppo = new java.util.HashMap<>();
            try (PreparedStatement ps = c.prepareStatement(sql)) {
                for (int i = 0; i < chiavi.size(); i++) ps.setString(i + 1, chiavi.get(i));
                try (ResultSet rs = ps.executeQuery()) {
                    while (rs.next()) {
                        perGruppo.computeIfAbsent(rs.getString(1), k -> new ArrayList<>()).add(new DupFile(
                                rs.getString(2), rs.getString(3), rs.getLong(4), rs.getString(5), rs.getString(6),
                                rs.getInt(7), rs.getInt(8), rs.getInt(9) == 1));
                    }
                }
            }
            List<DupGroup> out = new ArrayList<>();
            for (String k : chiavi) out.add(new DupGroup(k, perGruppo.getOrDefault(k, List.of())));
            return out;
        }
    }

    private static boolean haTabella(Connection c, String nome) throws SQLException {
        try (PreparedStatement ps = c.prepareStatement(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?")) {
            ps.setString(1, nome);
            try (ResultSet rs = ps.executeQuery()) {
                return rs.next();
            }
        }
    }

    private static boolean haColonna(Connection c, String tabella, String colonna) throws SQLException {
        // pragma_table_info accetta il nome della tabella come parametro
        try (PreparedStatement ps = c.prepareStatement("SELECT 1 FROM pragma_table_info(?) WHERE name = ?")) {
            ps.setString(1, tabella);
            ps.setString(2, colonna);
            try (ResultSet rs = ps.executeQuery()) {
                return rs.next();
            }
        }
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
