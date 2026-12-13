package it.foto.web;

import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Date inserite a mano dalla pagina /senza-data, salvate nel file TSV {@code date.tsv}
 * (colonne dir, file, data, inserita_il). È l'unico file che la pagina web scrive: il DB resta
 * in sola lettura e le date entrano nel DB con scripts/importa_date.py.
 *
 * <p>Il file viene riscritto per intero a ogni modifica (file temporaneo + rename), così non
 * resta mai a metà; una riga per foto, l'ultima data inserita vince.
 */
final class DateManuali {

    record Voce(String data, String inseritaIl) {}

    private static final String INTESTAZIONE = "dir\tfile\tdata\tinserita_il";
    private static final DateTimeFormatter ORA = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    // Formati accettati. Le parti mancanti restano ignote: 1975 = anno 1975, mese e giorno non noti.
    private static final Pattern ISO = Pattern.compile(
            "(\\d{4})(?:[-/.:](\\d{1,2})(?:[-/.:](\\d{1,2})(?:[ T](\\d{1,2})[:.](\\d{2}))?)?)?");
    private static final Pattern ITALIANA = Pattern.compile(          // 20/05/2016, 05/2016
            "(?:(\\d{1,2})[-/.])?(\\d{1,2})[-/.](\\d{4})(?: (\\d{1,2})[:.](\\d{2}))?");

    private final Path file;
    private final Map<String, Voce> voci = new LinkedHashMap<>();

    DateManuali(String percorso) {
        this.file = Path.of(percorso).toAbsolutePath();
        try {
            Files.createDirectories(file.getParent());
            if (Files.exists(file)) leggi();
        } catch (IOException e) {
            throw new IllegalStateException("Impossibile leggere il file delle date " + file, e);
        }
    }

    Path file() {
        return file;
    }

    private static String chiave(String dir, String f) {
        return dir + "\t" + f;
    }

    private void leggi() throws IOException {
        List<String> righe = Files.readAllLines(file, StandardCharsets.UTF_8);
        for (String r : righe) {
            if (r.isBlank() || r.startsWith("dir\t")) continue;
            String[] c = r.split("\t", -1);
            if (c.length >= 3 && !c[2].isBlank()) {
                voci.put(chiave(c[0], c[1]), new Voce(c[2], c.length > 3 ? c[3] : ""));
            }
        }
    }

    synchronized Optional<String> data(String dir, String f) {
        Voce v = voci.get(chiave(dir, f));
        return v == null ? Optional.empty() : Optional.of(v.data());
    }

    synchronized int quante() {
        return voci.size();
    }

    /** Salva (o con data vuota cancella) le date indicate, poi riscrive il file. */
    synchronized void salva(List<String[]> dirFile, String data) throws IOException {
        String ora = LocalDateTime.now().format(ORA);
        for (String[] df : dirFile) {
            if (data.isEmpty()) voci.remove(chiave(df[0], df[1]));
            else voci.put(chiave(df[0], df[1]), new Voce(data, ora));
        }
        Path tmp = file.resolveSibling(file.getFileName() + ".tmp");
        try (BufferedWriter w = Files.newBufferedWriter(tmp, StandardCharsets.UTF_8)) {
            w.write(INTESTAZIONE);
            w.newLine();
            for (Map.Entry<String, Voce> e : voci.entrySet()) {
                w.write(e.getKey() + "\t" + e.getValue().data() + "\t" + e.getValue().inseritaIl());
                w.newLine();
            }
        }
        Files.move(tmp, file, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
    }

    /**
     * Data scritta dall'utente in forma normalizzata: "1975", "1975-06", "1975-06-21" o
     * "1975-06-21 14:30". Vuota se il testo è vuoto (= cancella). Errore se non è una data valida.
     */
    static String normalizza(String testo) {
        String t = testo == null ? "" : testo.strip();
        if (t.isEmpty()) return "";
        Integer anno, mese = null, giorno = null, h = null, min = null;
        Matcher m = ISO.matcher(t);
        if (m.matches()) {
            anno = Integer.valueOf(m.group(1));
            mese = num(m.group(2));
            giorno = num(m.group(3));
            h = num(m.group(4));
            min = num(m.group(5));
        } else if ((m = ITALIANA.matcher(t)).matches()) {
            giorno = num(m.group(1));
            mese = num(m.group(2));
            anno = Integer.valueOf(m.group(3));
            h = num(m.group(4));
            min = num(m.group(5));
        } else {
            throw new IllegalArgumentException("Formato non riconosciuto: usa 1975, 1975-06, 1975-06-21 o 21/06/1975");
        }
        int annoMax = LocalDate.now().getYear();
        if (anno < 1850 || anno > annoMax) throw new IllegalArgumentException("Anno fuori intervallo (1850-" + annoMax + ")");
        if (mese == null) return "%04d".formatted(anno);
        if (mese < 1 || mese > 12) throw new IllegalArgumentException("Mese non valido");
        if (giorno == null) return "%04d-%02d".formatted(anno, mese);
        try {
            LocalDate.of(anno, mese, giorno);
        } catch (RuntimeException e) {
            throw new IllegalArgumentException("Giorno non valido");
        }
        if (h == null) return "%04d-%02d-%02d".formatted(anno, mese, giorno);
        if (h > 23 || min > 59) throw new IllegalArgumentException("Ora non valida");
        return "%04d-%02d-%02d %02d:%02d".formatted(anno, mese, giorno, h, min);
    }

    private static Integer num(String s) {
        return s == null ? null : Integer.valueOf(s);
    }
}
