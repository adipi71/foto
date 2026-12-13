package it.foto.web;

import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * File TSV con un valore per file del catalogo: colonne {@code dir, file, <valore>, <ora>}.
 * È il meccanismo con cui la pagina /senza-data salva quello che si inserisce a mano (date,
 * foto eliminabili) senza toccare il DB, che resta in sola lettura: i valori entrano nel DB con
 * gli script di importazione.
 *
 * <p>Il file viene riscritto per intero a ogni modifica (file temporaneo + rename), così non
 * resta mai a metà; una riga per file, l'ultimo valore inserito vince. Valore vuoto = riga tolta.
 */
final class RegistroTsv {

    record Voce(String valore, String ora) {}

    private static final DateTimeFormatter ORA = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    private final Path file;
    private final String intestazione;
    private final Map<String, Voce> voci = new LinkedHashMap<>();

    RegistroTsv(String percorso, String colonnaValore, String colonnaOra) {
        this.file = Path.of(percorso).toAbsolutePath();
        this.intestazione = "dir\tfile\t" + colonnaValore + "\t" + colonnaOra;
        try {
            Files.createDirectories(file.getParent());
            if (Files.exists(file)) leggi();
        } catch (IOException e) {
            throw new IllegalStateException("Impossibile leggere il file " + file, e);
        }
    }

    Path file() {
        return file;
    }

    private static String chiave(String dir, String f) {
        return dir + "\t" + f;
    }

    private void leggi() throws IOException {
        for (String r : Files.readAllLines(file, StandardCharsets.UTF_8)) {
            if (r.isBlank() || r.startsWith("dir\t")) continue;
            String[] c = r.split("\t", -1);
            if (c.length >= 3 && !c[2].isBlank()) {
                voci.put(chiave(c[0], c[1]), new Voce(c[2], c.length > 3 ? c[3] : ""));
            }
        }
    }

    synchronized Optional<String> valore(String dir, String f) {
        Voce v = voci.get(chiave(dir, f));
        return v == null ? Optional.empty() : Optional.of(v.valore());
    }

    /** Numero di righe con il valore indicato (null = tutte). */
    synchronized long quante(String valore) {
        return valore == null ? voci.size() : voci.values().stream().filter(v -> v.valore().equals(valore)).count();
    }

    /** Salva (o con valore vuoto toglie) il valore per i file indicati, poi riscrive il file. */
    synchronized void salva(List<String[]> dirFile, String valore) throws IOException {
        String ora = LocalDateTime.now().format(ORA);
        for (String[] df : dirFile) {
            if (valore.isEmpty()) voci.remove(chiave(df[0], df[1]));
            else voci.put(chiave(df[0], df[1]), new Voce(valore, ora));
        }
        Path tmp = file.resolveSibling(file.getFileName() + ".tmp");
        try (BufferedWriter w = Files.newBufferedWriter(tmp, StandardCharsets.UTF_8)) {
            w.write(intestazione);
            w.newLine();
            for (Map.Entry<String, Voce> e : voci.entrySet()) {
                w.write(e.getKey() + "\t" + e.getValue().valore() + "\t" + e.getValue().ora());
                w.newLine();
            }
        }
        Files.move(tmp, file, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
    }
}
