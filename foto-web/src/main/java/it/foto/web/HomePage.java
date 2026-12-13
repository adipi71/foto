package it.foto.web;

import it.foto.web.FotoRepository.FileRow;
import it.foto.web.FotoRepository.Group;
import it.foto.web.FotoRepository.Summary;

import java.util.List;
import java.util.Locale;
import java.util.Map;

/** Genera l'HTML della pagina principale. Tutto il testo dal DB passa da esc(). */
final class HomePage {

    private static final Locale IT = Locale.ITALY;

    private HomePage() {}

    /** Etichette leggibili per i valori di files.contenuto. */
    private static final Map<String, String> ETICHETTE_CONTENUTO = Map.of(
            "una_persona", "Una persona",
            "piu_persone", "Più persone",
            "documento", "Documento",
            "panorama", "Panorama",
            "altro", "Altro",
            "errore", "Non leggibile",
            FotoRepository.DA_ANALIZZARE, "Da analizzare");

    static String render(Summary s, List<Group> types, List<Group> years, List<Group> dirs,
                         List<Group> contenuti, String contenutoScelto, List<FileRow> contenutoFiles,
                         String query, List<FileRow> results, int maxResults, FotoRepository.DupSummary dup,
                         FotoRepository.DupSummary dupVideo) {
        StringBuilder h = new StringBuilder(16_384);
        apri(h, "Catalogo foto", "home");
        h.append("<h1>Catalogo foto</h1><p class=\"sub\">Dati letti da <code>foto.sqlite</code>. ")
         .append("Le statistiche per tipo, anno e cartella contano solo i file ancora presenti in <code>foto/</code>.</p>");

        // --- Riquadri riassuntivi ---
        h.append("<div class=\"tiles\">");
        tile(h, "File in foto/", num(s.activeFiles()), bytes(s.activeBytes()));
        long dupLeft = s.activeFiles() - s.activeDistinct();
        tile(h, "Duplicati ancora in foto/", num(dupLeft),
                dupLeft == 0 ? "ogni contenuto è presente una sola volta" : "copie con lo stesso md5");
        tile(h, "Duplicati nel cestino", num(s.duplicateFiles()), bytes(s.duplicateBytes()) + " recuperabili");
        tile(h, "File vuoti nel cestino", num(s.emptyFiles()), "0 byte");
        h.append("<a class=\"tile\" href=\"/senza-data\"><div class=\"k\">Senza data</div><div class=\"v\">")
         .append(num(s.noDateFiles())).append("</div><div class=\"n\">tra i file presenti · inserisci le date</div></a>");
        tile(h, "Record nel DB", num(s.totalFiles()), bytes(s.totalBytes()) + " in totale");
        tileCopie(h, dup, "foto", "Copie di foto", "vedi le immagini");
        tileCopie(h, dupVideo, "video", "Copie di video", "vedi i video");
        h.append("</div>");

        // --- Ricerca ---
        h.append("<h2>Cerca un file</h2>")
         .append("<form method=\"get\" action=\"/\"><input type=\"search\" name=\"q\" placeholder=\"Nome file o cartella, es. 20220417 oppure comunione\" value=\"")
         .append(esc(query)).append("\"><button type=\"submit\">Cerca</button></form>");
        if (!query.isEmpty()) {
            if (results.isEmpty()) {
                h.append("<p class=\"muted\">Nessun file trovato per «").append(esc(query)).append("».</p>");
            } else {
                h.append("<p class=\"muted\">").append(num(results.size()))
                 .append(results.size() >= maxResults ? " risultati (mostrati i primi " + maxResults + ")" : " risultati")
                 .append("</p>");
                fileTable(h, results);
            }
        }

        // --- Contenuto delle immagini ---
        h.append("<h2 id=\"contenuto\">Contenuto delle immagini</h2>")
         .append("<p class=\"muted\">Classificazione automatica di <code>scripts/analizza_immagini.py</code>, ")
         .append("solo immagini presenti in <code>foto/</code>. Clicca una tipologia per vedere i file.</p>");
        long totImmagini = contenuti.stream().mapToLong(Group::files).sum();
        h.append("<div class=\"wrap\"><table><thead><tr><th>Contenuto</th><th class=\"num\">Immagini</th>")
         .append("<th class=\"num\">%</th><th class=\"num\">Dimensione</th><th></th></tr></thead><tbody>");
        long maxFiles = contenuti.stream().mapToLong(Group::files).max().orElse(1);
        for (Group g : contenuti) {
            boolean scelto = g.label().equals(contenutoScelto);
            h.append("<tr").append(scelto ? " class=\"sel\"" : "").append("><td><a href=\"/?contenuto=")
             .append(esc(g.label())).append("#contenuto\">").append(esc(etichettaContenuto(g.label())))
             .append("</a></td><td class=\"num\">").append(num(g.files()))
             .append("</td><td class=\"num\">")
             .append(String.format(IT, "%.1f", totImmagini == 0 ? 0 : 100.0 * g.files() / totImmagini))
             .append("</td><td class=\"num\">").append(bytes(g.bytes()))
             .append("</td><td class=\"bar\"><span style=\"width:")
             .append(String.format(Locale.ROOT, "%.1f", maxFiles == 0 ? 0 : 100.0 * g.files() / maxFiles))
             .append("%\"></span></td></tr>");
        }
        h.append("</tbody></table></div>");
        if (contenutoScelto != null) {
            h.append("<h2>").append(esc(etichettaContenuto(contenutoScelto))).append("</h2><p class=\"muted\">");
            if (contenutoFiles.isEmpty()) {
                h.append("Nessuna immagine.</p>");
            } else {
                h.append(contenutoFiles.size() >= maxResults
                        ? "Mostrate le prime " + maxResults + " in ordine di cartella."
                        : num(contenutoFiles.size()) + " immagini.")
                 .append(" <a href=\"/#contenuto\">Chiudi elenco</a></p>");
                fileTable(h, contenutoFiles);
            }
        }

        // --- Per tipo e per anno ---
        h.append("<div class=\"cols\"><section><h2>Per tipo</h2>");
        groupTable(h, "Tipo", types);
        h.append("</section><section><h2>Per anno</h2>");
        groupTable(h, "Anno", years);
        h.append("</section></div>");

        // --- Cartelle più grandi ---
        h.append("<h2>Cartelle più grandi</h2>");
        groupTable(h, "Cartella", dirs);

        h.append("</main></body></html>");
        return h.toString();
    }

    private static final String STILE = """
                  :root { --bg:#fafaf9; --fg:#1c1917; --muted:#78716c; --line:#e7e5e4; --card:#fff; --accent:#2563eb; --bar:#93c5fd; --ok:#15803d; }
                  @media (prefers-color-scheme: dark) {
                    :root { --bg:#1c1917; --fg:#f5f5f4; --muted:#a8a29e; --line:#44403c; --card:#292524; --accent:#60a5fa; --bar:#1d4ed8; --ok:#22c55e; }
                  }
                  * { box-sizing: border-box; }
                  body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; }
                  main { max-width:1100px; margin:0 auto; padding:24px 16px 48px; }
                  h1 { margin:0 0 4px; font-size:1.6rem; }
                  h2 { font-size:1.1rem; margin:32px 0 8px; }
                  .sub { color:var(--muted); margin:0 0 20px; }
                  .tiles { display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:12px; }
                  .tile { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px 14px; }
                  .tile .k { color:var(--muted); font-size:.85rem; }
                  .tile .v { font-size:1.4rem; font-weight:600; font-variant-numeric:tabular-nums; }
                  .tile .n { color:var(--muted); font-size:.85rem; }
                  .cols { display:grid; grid-template-columns:1fr 1fr; gap:24px; }
                  @media (max-width: 760px) { .cols { grid-template-columns:1fr; } }
                  .wrap { overflow-x:auto; }
                  table { width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line); }
                  th, td { padding:6px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }
                  th { font-size:.8rem; color:var(--muted); font-weight:600; }
                  td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
                  td.bar { width:30%; }
                  .bar span { display:block; height:10px; background:var(--bar); border-radius:2px; }
                  .path { word-break:break-all; }
                  .tag { font-size:.75rem; padding:1px 6px; border-radius:4px; border:1px solid var(--line); color:var(--muted); white-space:nowrap; }
                  form { display:flex; gap:8px; margin:8px 0 12px; }
                  input[type=search] { flex:1; padding:8px 10px; font:inherit; border:1px solid var(--line); border-radius:6px; background:var(--card); color:var(--fg); }
                  button { padding:8px 14px; font:inherit; border:0; border-radius:6px; background:var(--accent); color:#fff; cursor:pointer; }
                  .muted { color:var(--muted); }
                  a { color:var(--accent); }
                  tr.sel td { background:color-mix(in srgb, var(--accent) 12%, transparent); font-weight:600; }
                  nav { display:flex; gap:16px; margin:0 0 16px; font-size:.95rem; }
                  nav a { text-decoration:none; }
                  nav a.att { font-weight:600; color:var(--fg); }
                  a.tile { display:block; text-decoration:none; color:inherit; }
                  a.tile:hover { border-color:var(--accent); }
                  .gruppi { display:grid; gap:16px; }
                  .gruppo { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px; }
                  .gruppo h3 { margin:0 0 8px; font-size:.9rem; font-weight:600; color:var(--muted); }
                  .copie { display:grid; grid-template-columns:repeat(auto-fill, minmax(190px, 1fr)); gap:12px; }
                  .copia { border:1px solid var(--line); border-radius:6px; padding:6px; font-size:.8rem; }
                  .copia.top { border:2px solid var(--ok); }
                  .copia video { display:block; width:100%; height:170px; object-fit:contain; background:#000; border-radius:4px; }
                  .copia .nonvisibile { display:flex; align-items:center; justify-content:center; height:170px; background:var(--line); border-radius:4px; color:var(--muted); }
                  .schede { display:flex; gap:8px; margin:0 0 16px; }
                  .schede a { padding:4px 12px; border:1px solid var(--line); border-radius:6px; text-decoration:none; }
                  .schede a.att { background:var(--fg); color:var(--bg); border-color:var(--fg); }
                  .copia img { display:block; width:100%; height:170px; object-fit:contain; background:var(--line); border-radius:4px; }
                  .copia .path { margin-top:4px; }
                  .copia .meta { color:var(--muted); }
                  .badge { display:inline-block; font-size:.72rem; font-weight:600; padding:1px 6px; border-radius:4px; background:var(--ok); color:#fff; }
                  .badge.giu { background:transparent; color:var(--muted); border:1px solid var(--line); }
                  .copia.fatta { border-color:var(--ok); }
                  .copia input.data { width:100%; box-sizing:border-box; margin-top:4px; padding:4px 6px; font:inherit; border:1px solid var(--line); border-radius:4px; background:var(--card); color:var(--fg); }
                  .stato.errore { color:#dc2626; }
                  .copia label.elimina { display:block; margin-top:4px; color:var(--muted); cursor:pointer; }
                  .copia.eliminabile { border:2px solid #dc2626; }
                  .copia.eliminabile img { opacity:.35; }
                  .copia.eliminabile label.elimina { color:#dc2626; font-weight:600; }
                  .scelta { display:flex; flex-wrap:wrap; gap:12px; align-items:center; }
                  .scelta select { max-width:100%; padding:6px 8px; font:inherit; background:var(--card); color:var(--fg); border:1px solid var(--line); border-radius:6px; }
                  .tutta { margin:0 0 16px; padding:10px 12px; background:var(--card); border:1px solid var(--line); border-radius:8px; }
                  .tutta input { padding:4px 6px; font:inherit; border:1px solid var(--line); border-radius:4px; background:var(--bg); color:var(--fg); }
                  .pagine { display:flex; gap:12px; align-items:center; margin:16px 0; }
                """;

    private static void tileCopie(StringBuilder h, FotoRepository.DupSummary d, String tipo, String k, String vedi) {
        if (!d.disponibile()) return;
        h.append("<a class=\"tile\" href=\"/duplicati?tipo=").append(tipo).append("\"><div class=\"k\">").append(esc(k))
         .append("</div><div class=\"v\">").append(num(d.copie())).append("</div><div class=\"n\">")
         .append(esc(num(d.gruppi()) + " gruppi, " + bytes(d.bytesCopie()) + " · " + vedi)).append("</div></a>");
    }

    /** Apre il documento HTML con stile condiviso e menu; {@code attiva} = "home", "duplicati" o "senza-data". */
    static void apri(StringBuilder h, String titolo, String attiva) {
        h.append("<!DOCTYPE html><html lang=\"it\"><head><meta charset=\"utf-8\">")
         .append("<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">")
         .append("<title>").append(esc(titolo)).append("</title><style>").append(STILE).append("</style></head><body><main>")
         .append("<nav><a href=\"/\"").append("home".equals(attiva) ? " class=\"att\"" : "").append(">Catalogo</a>")
         .append("<a href=\"/duplicati\"").append("duplicati".equals(attiva) ? " class=\"att\"" : "")
         .append(">Copie di contenuto</a>")
         .append("<a href=\"/senza-data\"").append("senza-data".equals(attiva) ? " class=\"att\"" : "")
         .append(">Foto senza data</a></nav>");
    }

    private static void tile(StringBuilder h, String k, String v, String n) {
        h.append("<div class=\"tile\"><div class=\"k\">").append(esc(k))
         .append("</div><div class=\"v\">").append(esc(v))
         .append("</div><div class=\"n\">").append(esc(n)).append("</div></div>");
    }

    private static void groupTable(StringBuilder h, String label, List<Group> rows) {
        long max = rows.stream().mapToLong(Group::bytes).max().orElse(1);
        h.append("<div class=\"wrap\"><table><thead><tr><th>").append(esc(label))
         .append("</th><th class=\"num\">File</th><th class=\"num\">Dimensione</th><th></th></tr></thead><tbody>");
        for (Group g : rows) {
            double pct = max == 0 ? 0 : 100.0 * g.bytes() / max;
            h.append("<tr><td class=\"path\">").append(esc(g.label()))
             .append("</td><td class=\"num\">").append(num(g.files()))
             .append("</td><td class=\"num\">").append(bytes(g.bytes()))
             .append("</td><td class=\"bar\"><span style=\"width:")
             .append(String.format(Locale.ROOT, "%.1f", pct)).append("%\"></span></td></tr>");
        }
        h.append("</tbody></table></div>");
    }

    private static void fileTable(StringBuilder h, List<FileRow> rows) {
        h.append("<div class=\"wrap\"><table><thead><tr><th>File</th><th>Tipo</th><th>Contenuto</th>")
         .append("<th class=\"num\">Dimensione</th><th>Data</th><th>Stato</th></tr></thead><tbody>");
        for (FileRow r : rows) {
            h.append("<tr><td class=\"path\">").append(esc(path(r.dir(), r.file())))
             .append("</td><td>").append(esc(r.type()))
             .append("</td><td>").append(r.contenuto() == null ? "" : esc(etichettaContenuto(r.contenuto())))
             .append("</td><td class=\"num\">").append(bytes(r.bytes()))
             .append("</td><td>").append(esc(nz(r.dateStr())))
             .append("</td><td>").append(status(r)).append("</td></tr>");
        }
        h.append("</tbody></table></div>");
    }

    static String etichettaContenuto(String valore) {
        return ETICHETTE_CONTENUTO.getOrDefault(valore, valore);
    }

    private static String status(FileRow r) {
        if (r.duplicatoDi() != null) {
            return "<span class=\"tag\" title=\"" + esc("Copia di " + r.duplicatoDi()) + "\">duplicato, nel cestino</span>";
        }
        if (r.cestino() != null) {
            return "<span class=\"tag\">vuoto, nel cestino</span>";
        }
        return "<span class=\"tag\">presente</span>";
    }

    private static String path(String dir, String file) {
        String d = nz(dir);
        if (d.equals(".")) return "foto/" + nz(file);
        return "foto" + (d.startsWith(".") ? d.substring(1) : "/" + d) + "/" + nz(file);
    }

    static String num(long n) {
        return String.format(IT, "%,d", n);
    }

    static String bytes(long b) {
        String[] u = {"B", "KiB", "MiB", "GiB", "TiB"};
        double v = b;
        int i = 0;
        while (v >= 1024 && i < u.length - 1) {
            v /= 1024;
            i++;
        }
        return i == 0 ? b + " B" : String.format(IT, "%.1f %s", v, u[i]);
    }

    private static String nz(String s) {
        return s == null ? "" : s;
    }

    static String esc(String s) {
        if (s == null) return "";
        StringBuilder o = new StringBuilder(s.length() + 16);
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '&' -> o.append("&amp;");
                case '<' -> o.append("&lt;");
                case '>' -> o.append("&gt;");
                case '"' -> o.append("&quot;");
                case '\'' -> o.append("&#39;");
                default -> o.append(c);
            }
        }
        return o.toString();
    }
}
