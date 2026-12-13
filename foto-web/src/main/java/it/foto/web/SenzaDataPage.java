package it.foto.web;

import it.foto.web.FotoRepository.FileRow;
import it.foto.web.FotoRepository.Group;

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pagina /senza-data: le immagini senza data, una cartella alla volta, con un campo per
 * inserire la data e una casella per segnarle eliminabili. Date e foto eliminabili vengono salvate
 * subito nei file TSV (vedi DateManuali e RegistroTsv), non nel DB.
 */
final class SenzaDataPage {

    private SenzaDataPage() {}

    // Data nel nome della cartella: 2011.04.11, 2019-08-19, 20190819, 1961_...
    private static final Pattern DATA_COMPLETA = Pattern.compile("(?<!\\d)((?:18|19|20)\\d{2})[._-]?([01]\\d)[._-]?([0-3]\\d)(?!\\d)");
    private static final Pattern ANNO = Pattern.compile("(?<!\\d)((?:18|19|20)\\d{2})(?!\\d)");

    static String render(List<Group> cartelle, String cartella, List<FileRow> files, long totCartella,
                         int pagina, int perPagina, DateManuali date, RegistroTsv eliminabili) {
        StringBuilder h = new StringBuilder(32_768);
        HomePage.apri(h, "Foto senza data", "senza-data");
        long tot = cartelle.stream().mapToLong(Group::files).sum();
        h.append("<h1>Foto senza data</h1><p class=\"sub\">")
         .append(HomePage.num(tot)).append(" immagini senza data in ").append(HomePage.num(cartelle.size()))
         .append(" cartelle. Scrivi la data sotto ogni foto (si salva da sola quando esci dal campo o premi Invio): ")
         .append("<code>1975</code>, <code>1975-06</code>, <code>1975-06-21</code>, <code>21/06/1975</code> o ")
         .append("<code>1975-06-21 14:30</code>. Campo vuoto = cancella. Le date vanno nel file <code>")
         .append(HomePage.esc(date.file().toString())).append("</code> (").append(HomePage.num(date.quante()))
         .append(" inserite finora) e nel DB con <code>scripts/importa_date.py</code>. ")
         .append("Con la casella <b>eliminabile</b> segni le foto da buttare: vanno nel file <code>")
         .append(HomePage.esc(eliminabili.file().toString())).append("</code> (")
         .append(HomePage.num(eliminabili.quante("1")))
         .append(" finora) e nel DB con <code>scripts/importa_eliminabili.py</code>.</p>");

        if (cartelle.isEmpty()) {
            h.append("<p class=\"muted\">Tutte le immagini hanno una data.</p></main></body></html>");
            return h.toString();
        }

        // --- Scelta della cartella ---
        int i = 0, attuale = -1;
        for (Group g : cartelle) {
            if (g.label().equals(cartella)) attuale = i;
            i++;
        }
        h.append("<form method=\"get\" action=\"/senza-data\" class=\"scelta\"><select name=\"cartella\" ")
         .append("onchange=\"this.form.submit()\">");
        if (attuale < 0) h.append("<option value=\"\">Scegli una cartella…</option>");
        for (Group g : cartelle) {
            h.append("<option value=\"").append(HomePage.esc(g.label())).append("\"")
             .append(g.label().equals(cartella) ? " selected" : "").append(">").append(HomePage.esc(g.label()))
             .append(" (").append(HomePage.num(g.files())).append(")</option>");
        }
        h.append("</select><noscript><button type=\"submit\">Apri</button></noscript>");
        if (attuale > 0) linkCartella(h, cartelle.get(attuale - 1).label(), "← precedente");
        if (attuale >= 0 && attuale < cartelle.size() - 1) linkCartella(h, cartelle.get(attuale + 1).label(), "successiva →");
        h.append("</form>");

        if (attuale < 0) {
            h.append("<p class=\"muted\">Scegli una cartella per vedere le sue foto.</p></main></body></html>");
            return h.toString();
        }

        // --- Data per tutta la cartella ---
        String dc = HomePage.esc(cartella);
        h.append("<div class=\"tutta\" data-dir=\"").append(dc).append("\"><label>Data per tutta la cartella ")
         .append("<input type=\"text\" class=\"data\" value=\"").append(HomePage.esc(suggerimento(cartella)))
         .append("\" placeholder=\"es. 1975-06\"></label> <button type=\"button\" data-tutte=\"0\">")
         .append("Applica alle foto ancora senza data</button> <button type=\"button\" data-tutte=\"1\">")
         .append("Applica a tutte le ").append(HomePage.num(totCartella)).append(" foto</button> ")
         .append("<button type=\"button\" class=\"elimina-tutta\">Segna tutta la cartella eliminabile</button> ")
         .append("<span class=\"stato\"></span></div>");

        // --- Foto ---
        long pagine = Math.max(1, (totCartella + perPagina - 1) / perPagina);
        navigazione(h, cartella, pagina, pagine, totCartella);
        h.append("<div class=\"copie\">");
        for (FileRow f : files) {
            String p = DuplicatiPage.urlFile(f.dir(), f.file());
            String data = date.data(f.dir(), f.file()).orElse("");
            boolean elimina = eliminabili.valore(f.dir(), f.file()).filter("1"::equals).isPresent();
            h.append("<div class=\"copia").append(data.isEmpty() ? "" : " fatta").append(elimina ? " eliminabile" : "")
             .append("\" data-dir=\"")
             .append(HomePage.esc(f.dir())).append("\" data-file=\"").append(HomePage.esc(f.file())).append("\">")
             .append("<a href=\"/img/vedi?").append(p).append("\" target=\"_blank\" rel=\"noopener\">")
             .append("<img loading=\"lazy\" src=\"/img/mini?").append(p).append("\" alt=\"").append(HomePage.esc(f.file()))
             .append("\"></a><div class=\"path\">").append(HomePage.esc(f.file())).append("</div>")
             .append("<input type=\"text\" class=\"data\" value=\"").append(HomePage.esc(data))
             .append("\" data-salvata=\"").append(HomePage.esc(data)).append("\" placeholder=\"data\">")
             .append("<label class=\"elimina\"><input type=\"checkbox\"").append(elimina ? " checked" : "")
             .append("> eliminabile</label>")
             .append("<div class=\"meta stato\">").append(data.isEmpty() ? "" : "salvata").append("</div></div>");
        }
        h.append("</div>");
        navigazione(h, cartella, pagina, pagine, totCartella);
        h.append(SCRIPT).append("</main></body></html>");
        return h.toString();
    }

    /** Data suggerita dal nome della cartella (2011.04.11 -> 2011-04-11, 1961_... -> 1961), o vuota. */
    static String suggerimento(String dir) {
        String nome = dir.substring(dir.lastIndexOf('/') + 1);
        Matcher m = DATA_COMPLETA.matcher(nome);
        if (m.find()) {
            String d = m.group(1) + "-" + m.group(2) + "-" + m.group(3);
            try {
                return DateManuali.normalizza(d);
            } catch (IllegalArgumentException e) {
                // non è una data vera (es. 20191399): si prova con il solo anno
            }
        }
        m = ANNO.matcher(nome);
        return m.find() ? m.group(1) : "";
    }

    private static void linkCartella(StringBuilder h, String dir, String testo) {
        h.append(" <a href=\"/senza-data?cartella=").append(enc(dir)).append("\">").append(testo).append("</a>");
    }

    private static void navigazione(StringBuilder h, String cartella, int pagina, long pagine, long tot) {
        if (pagine <= 1) return;
        String base = "/senza-data?cartella=" + enc(cartella) + "&amp;pagina=";
        h.append("<div class=\"pagine\">");
        if (pagina > 1) h.append("<a href=\"").append(base).append(pagina - 1).append("\">← precedente</a>");
        h.append("<span class=\"muted\">pagina ").append(pagina).append(" di ").append(HomePage.num(pagine))
         .append(" · ").append(HomePage.num(tot)).append(" foto</span>");
        if (pagina < pagine) h.append("<a href=\"").append(base).append(pagina + 1).append("\">successiva →</a>");
        h.append("</div>");
    }

    private static String enc(String s) {
        return java.net.URLEncoder.encode(s, java.nio.charset.StandardCharsets.UTF_8);
    }

    /** Salvataggio automatico dei campi e "applica a tutta la cartella". */
    private static final String SCRIPT = """
            <script>
            (() => {
              const invia = async (url, dati) => {
                const r = await fetch(url, { method: "POST", body: new URLSearchParams(dati) });
                const t = await r.text();
                if (!r.ok) throw new Error(t);
                return t;
              };
              const salva = async inp => {
                const c = inp.closest(".copia"), st = c.querySelector(".stato");
                if (inp.value.trim() === inp.dataset.salvata) return;
                st.textContent = "salvataggio…"; st.className = "meta stato";
                try {
                  const d = await invia("/senza-data/salva", { d: c.dataset.dir, f: c.dataset.file, data: inp.value });
                  inp.value = d; inp.dataset.salvata = d;
                  c.classList.toggle("fatta", d !== "");
                  st.textContent = d ? "salvata" : "cancellata";
                } catch (e) { st.textContent = e.message; st.className = "meta stato errore"; }
              };
              document.querySelectorAll(".copia input.data").forEach(inp => {
                inp.addEventListener("change", () => salva(inp));
                inp.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); inp.blur(); } });
              });
              document.querySelectorAll(".copia label.elimina input").forEach(cb => cb.addEventListener("change", async () => {
                const c = cb.closest(".copia"), st = c.querySelector(".stato");
                st.textContent = "salvataggio…"; st.className = "meta stato";
                try {
                  const v = await invia("/senza-data/eliminabile", { d: c.dataset.dir, f: c.dataset.file, eliminabile: cb.checked ? "1" : "0" });
                  cb.checked = v === "1";
                  c.classList.toggle("eliminabile", cb.checked);
                  st.textContent = cb.checked ? "segnata eliminabile" : "non più eliminabile";
                } catch (e) { cb.checked = !cb.checked; st.textContent = e.message; st.className = "meta stato errore"; }
              }));
              const tutta = document.querySelector(".tutta");
              const eliminaTutta = tutta && tutta.querySelector("button.elimina-tutta");
              if (eliminaTutta) eliminaTutta.addEventListener("click", async () => {
                const st = tutta.querySelector(".stato");
                if (!confirm("Segnare eliminabili tutte le foto senza data di questa cartella?")) return;
                st.textContent = "salvataggio…";
                try {
                  const n = await invia("/senza-data/eliminabile-cartella", { d: tutta.dataset.dir });
                  st.textContent = n + " foto segnate eliminabili";
                  document.querySelectorAll(".copia").forEach(c => {
                    c.classList.add("eliminabile");
                    c.querySelector("label.elimina input").checked = true;
                  });
                } catch (e) { st.textContent = e.message; }
              });
              if (tutta) tutta.querySelectorAll("button[data-tutte]").forEach(b => b.addEventListener("click", async () => {
                const inp = tutta.querySelector("input"), st = tutta.querySelector(".stato");
                if (!inp.value.trim()) { st.textContent = "scrivi prima una data"; return; }
                if (b.dataset.tutte === "1" && !confirm("Sostituire anche le date già inserite in questa cartella?")) return;
                st.textContent = "salvataggio…";
                try {
                  const t = await invia("/senza-data/cartella", { d: tutta.dataset.dir, data: inp.value, tutte: b.dataset.tutte });
                  const [n, d] = t.split("\\t");
                  inp.value = d;
                  st.textContent = n + " foto aggiornate";
                  document.querySelectorAll(".copia").forEach(c => {
                    const i = c.querySelector("input.data");
                    if (b.dataset.tutte === "1" || !i.dataset.salvata) {
                      i.value = d; i.dataset.salvata = d; c.classList.add("fatta");
                      c.querySelector(".stato").textContent = "salvata";
                    }
                  });
                } catch (e) { st.textContent = e.message; }
              }));
            })();
            </script>""";
}
