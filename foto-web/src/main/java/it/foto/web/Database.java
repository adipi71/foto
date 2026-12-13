package it.foto.web;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.Properties;

/** Apre connessioni JDBC verso il DB SQLite. Nessun pool: SQLite è un file locale. */
public final class Database {

    /** Flag SQLite SQLITE_OPEN_READONLY, passato al driver come "open_mode". */
    private static final String SQLITE_OPEN_READONLY = "1";

    private final String url;
    private final Properties props = new Properties();

    public Database(AppConfig cfg) {
        this.url = cfg.dbUrl();
        if (cfg.dbReadOnly()) {
            props.setProperty("open_mode", SQLITE_OPEN_READONLY);
        }
    }

    public Connection connect() throws SQLException {
        return DriverManager.getConnection(url, props);
    }
}
