package it.foto.web;

import it.foto.web.FotoRepository.DupFile;
import it.foto.web.FotoRepository.DupGroup;
import it.foto.web.FotoRepository.DupSummary;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.List;

/** Pagina /duplicati: gruppi di immagini con lo stesso contenuto (scripts/trova_simili.py). */
final class DuplicatiPage {

    private DuplicatiPage() {}

    static String render(DupSummary s, List<DupGroup> gruppi, long totGruppi, String cartella,
                         int pagina, int perPagina) {
        StringBuilder h = new StringBuilder(32_768);
        HomePage.apri(h, "Copie di contenuto", "duplicati");
        h.append("<h1>Copie di contenuto</h1>");
        if (!s.disponibile()) {
            h.append("<p class=\"sub\">Il DB non ha ancora le colonne <code>duplicato_contenuto</code> e ")
             .append("<code>duplicato_migliore</code>: esegui <code>scripts/trova_simili.py</code>.</p></main></body></html>");
            return h.toString();
        }
        h.append("<p class=\"sub\">Immagini con lo stesso contenuto visivo in file diversi (altra risoluzione, ")
         .append("ricompresse, TIF/JPG, copie WhatsApp), trovate da <code>scripts/trova_simili.py</code>. ")
         .append("In verde la copia migliore (risoluzione più alta). Le immagini sono lette da <code>foto/</code>; ")
         .append("qui non viene spostato né cancellato nulla.</p>");

        h.append("<div class=\"tiles\">");
        tile(h, "Gruppi", HomePage.num(s.gruppi()), "immagini con più copie");
        tile(h, "Copie oltre alla migliore", HomePage.num(s.copie()), HomePage.bytes(s.bytesCopie()) + " in tutto");
        h.append("</div>");

        h.append("<form method=\"get\" action=\"/duplicati\"><input type=\"search\" name=\"cartella\" ")
         .append("placeholder=\"Filtra per cartella, es. whatsapp oppure 2008/09\" value=\"").append(HomePage.esc(cartella))
         .append("\"><button type=\"submit\">Filtra</button></form>");

        long pagine = Math.max(1, (totGruppi + perPagina - 1) / perPagina);
        if (gruppi.isEmpty()) {
            h.append("<p class=\"muted\">Nessun gruppo").append(cartella.isEmpty() ? "" : " per «" + HomePage.esc(cartella) + "»")
             .append(".</p></main></body></html>");
            return h.toString();
        }
        navigazione(h, cartella, pagina, pagine, totGruppi);

        h.append("<div class=\"gruppi\">");
        int n = (pagina - 1) * perPagina;
        for (DupGroup g : gruppi) {
            n++;
            h.append("<section class=\"gruppo\"><h3>Gruppo ").append(HomePage.num(n)).append(" · ")
             .append(HomePage.num(g.files().size())).append(" immagini</h3><div class=\"copie\">");
            for (DupFile f : g.files()) copia(h, f);
            h.append("</div></section>");
        }
        h.append("</div>");
        navigazione(h, cartella, pagina, pagine, totGruppi);
        h.append("</main></body></html>");
        return h.toString();
    }

    private static void copia(StringBuilder h, DupFile f) {
        String p = urlFile(f.dir(), f.file());
        h.append("<div class=\"copia").append(f.migliore() ? " top" : "").append("\">")
         .append("<a href=\"/img/vedi?").append(p).append("\" target=\"_blank\" rel=\"noopener\">")
         .append("<img loading=\"lazy\" src=\"/img/mini?").append(p).append("\" alt=\"").append(HomePage.esc(f.file()))
         .append("\"></a><div>")
         .append(f.migliore() ? "<span class=\"badge\">migliore</span>" : "<span class=\"badge giu\">copia</span>")
         .append("</div><div class=\"path\">").append(HomePage.esc(percorso(f.dir(), f.file()))).append("</div>")
         .append("<div class=\"meta\">")
         .append(f.larghezza() > 0 ? f.larghezza() + "×" + f.altezza() + " · " : "")
         .append(HomePage.bytes(f.bytes()))
         .append(f.dateStr() == null || f.dateStr().isBlank() ? "" : " · " + HomePage.esc(f.dateStr()))
         .append("</div><div class=\"meta\"><a href=\"/img/originale?").append(p)
         .append("\" target=\"_blank\" rel=\"noopener\">file originale</a></div></div>");
    }

    private static void navigazione(StringBuilder h, String cartella, int pagina, long pagine, long totGruppi) {
        String filtro = cartella.isEmpty() ? "" : "&amp;cartella=" + enc(cartella);
        h.append("<div class=\"pagine\">");
        if (pagina > 1) {
            h.append("<a href=\"/duplicati?pagina=").append(pagina - 1).append(filtro).append("\">← precedente</a>");
        }
        h.append("<span class=\"muted\">pagina ").append(pagina).append(" di ").append(HomePage.num(pagine))
         .append(" · ").append(HomePage.num(totGruppi)).append(" gruppi</span>");
        if (pagina < pagine) {
            h.append("<a href=\"/duplicati?pagina=").append(pagina + 1).append(filtro).append("\">successiva →</a>");
        }
        h.append("</div>");
    }

    private static void tile(StringBuilder h, String k, String v, String n) {
        h.append("<div class=\"tile\"><div class=\"k\">").append(HomePage.esc(k))
         .append("</div><div class=\"v\">").append(HomePage.esc(v))
         .append("</div><div class=\"n\">").append(HomePage.esc(n)).append("</div></div>");
    }

    /** Parametri d=...&amp;f=... già codificati e pronti per un attributo HTML. */
    static String urlFile(String dir, String file) {
        return "d=" + enc(dir) + "&amp;f=" + enc(file);
    }

    private static String enc(String s) {
        return URLEncoder.encode(s == null ? "" : s, StandardCharsets.UTF_8);
    }

    private static String percorso(String dir, String file) {
        if (dir == null || dir.equals(".")) return "foto/" + file;
        return "foto" + (dir.startsWith(".") ? dir.substring(1) : "/" + dir) + "/" + file;
    }
}
