package it.foto.web;

import java.io.IOException;
import java.nio.file.Path;
import java.time.LocalDate;
import java.util.List;
import java.util.Optional;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Date inserite a mano dalla pagina /senza-data, salvate nel file TSV {@code date.tsv}
 * (colonne dir, file, data, inserita_il). È l'unico file che la pagina web scrive: il DB resta
 * in sola lettura e le date entrano nel DB con scripts/importa_date.py.
 *
 * <p>Il file è gestito da {@link RegistroTsv}: una riga per foto, l'ultima data inserita vince.
 */
final class DateManuali {

    // Formati accettati. Le parti mancanti restano ignote: 1975 = anno 1975, mese e giorno non noti.
    private static final Pattern ISO = Pattern.compile(
            "(\\d{4})(?:[-/.:](\\d{1,2})(?:[-/.:](\\d{1,2})(?:[ T](\\d{1,2})[:.](\\d{2}))?)?)?");
    private static final Pattern ITALIANA = Pattern.compile(          // 20/05/2016, 05/2016
            "(?:(\\d{1,2})[-/.])?(\\d{1,2})[-/.](\\d{4})(?: (\\d{1,2})[:.](\\d{2}))?");

    private final RegistroTsv registro;

    DateManuali(String percorso) {
        this.registro = new RegistroTsv(percorso, "data", "inserita_il");
    }

    Path file() {
        return registro.file();
    }

    Optional<String> data(String dir, String f) {
        return registro.valore(dir, f);
    }

    long quante() {
        return registro.quante(null);
    }

    /** Salva (o con data vuota cancella) le date indicate, poi riscrive il file. */
    void salva(List<String[]> dirFile, String data) throws IOException {
        registro.salva(dirFile, data);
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
