package it.foto.web;

import javax.imageio.IIOImage;
import javax.imageio.ImageIO;
import javax.imageio.ImageReadParam;
import javax.imageio.ImageReader;
import javax.imageio.ImageWriteParam;
import javax.imageio.ImageWriter;
import javax.imageio.stream.ImageInputStream;
import javax.imageio.stream.ImageOutputStream;
import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.AffineTransform;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.Semaphore;

/**
 * Legge le immagini dalla cartella foto/ e ne crea versioni ridotte IN MEMORIA.
 * Non scrive mai nulla su disco: nessuna miniatura finisce in foto-web/ o altrove.
 * Le versioni ridotte restano solo in una piccola cache in RAM (e nella cache del browser).
 */
final class Immagini {

    /** Tipi MIME dei file serviti così come sono (immagini e video). */
    private static final Map<String, String> MIME = Map.ofEntries(
            Map.entry("jpg", "image/jpeg"), Map.entry("jpeg", "image/jpeg"), Map.entry("png", "image/png"),
            Map.entry("gif", "image/gif"), Map.entry("webp", "image/webp"), Map.entry("bmp", "image/bmp"),
            Map.entry("tif", "image/tiff"), Map.entry("tiff", "image/tiff"),
            Map.entry("heic", "image/heic"), Map.entry("heif", "image/heif"),
            // video: i .mov dei telefoni sono H.264 come gli mp4, i browser li riproducono come video/mp4
            Map.entry("mp4", "video/mp4"), Map.entry("m4v", "video/mp4"), Map.entry("mov", "video/mp4"),
            Map.entry("3gp", "video/3gpp"), Map.entry("3gpp", "video/3gpp"), Map.entry("webm", "video/webm"),
            Map.entry("mkv", "video/x-matroska"), Map.entry("avi", "video/x-msvideo"),
            Map.entry("mts", "video/mp2t"), Map.entry("m2ts", "video/mp2t"),
            Map.entry("mpg", "video/mpeg"), Map.entry("mpeg", "video/mpeg"), Map.entry("vob", "video/mpeg"));

    private static final int CACHE_VOCI = 600;           // ~ 600 x 20 KB = 12 MB di RAM al massimo
    private static final Semaphore IN_CORSO = new Semaphore(4); // limita la memoria per le immagini grandi

    private final Path radice;
    private final Map<String, byte[]> cache = new LinkedHashMap<>(256, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, byte[]> e) {
            return size() > CACHE_VOCI;
        }
    };

    Immagini(String cartellaFoto) {
        try {
            this.radice = Path.of(cartellaFoto).toRealPath(); // foto/ è un link simbolico
        } catch (IOException e) {
            throw new IllegalStateException("Cartella delle foto non trovata: " + cartellaFoto, e);
        }
    }

    Path radice() {
        return radice;
    }

    /**
     * Percorso reale del file indicato con dir e file come nel DB ("./2008/09/04", "DSC_1.jpg").
     * Vuoto se esce da foto/ o non esiste. Il chiamante deve aver già verificato che sia nel DB.
     */
    Optional<Path> risolvi(String dir, String file) {
        if (file == null || file.isEmpty() || file.contains("/") || dir == null) {
            return Optional.empty();
        }
        String rel = dir.equals(".") ? "" : dir.startsWith("./") ? dir.substring(2) : dir;
        try {
            Path p = radice.resolve(rel).resolve(file).normalize().toRealPath();
            return p.startsWith(radice) && Files.isRegularFile(p) ? Optional.of(p) : Optional.empty();
        } catch (IOException | RuntimeException e) {
            return Optional.empty();
        }
    }

    static String mime(String file) {
        int i = file.lastIndexOf('.');
        return i < 0 ? "application/octet-stream"
                : MIME.getOrDefault(file.substring(i + 1).toLowerCase(Locale.ROOT), "application/octet-stream");
    }

    /** JPEG con il lato lungo di al massimo {@code lato} pixel, già raddrizzato secondo l'EXIF. */
    Optional<byte[]> ridotta(Path p, int lato) throws InterruptedException {
        String chiave = p + "|" + lato;
        synchronized (cache) {
            byte[] b = cache.get(chiave);
            if (b != null) return Optional.of(b);
        }
        IN_CORSO.acquire();
        try {
            byte[] b = crea(p, lato);
            if (b == null) return Optional.empty();
            synchronized (cache) {
                cache.put(chiave, b);
            }
            return Optional.of(b);
        } catch (IOException | RuntimeException e) {
            return Optional.empty(); // formato non supportato (es. HEIC, JPEG CMYK) o file rovinato
        } finally {
            IN_CORSO.release();
        }
    }

    private static byte[] crea(Path p, int lato) throws IOException {
        BufferedImage letta;
        try (ImageInputStream in = ImageIO.createImageInputStream(p.toFile())) {
            if (in == null) return null;
            Iterator<ImageReader> lettori = ImageIO.getImageReaders(in);
            if (!lettori.hasNext()) return null;
            ImageReader r = lettori.next();
            try {
                r.setInput(in, true, true);
                int w = r.getWidth(0), h = r.getHeight(0);
                // legge un pixel ogni "passo": molto più veloce e leggero per foto da 12+ Mpx
                int passo = Math.max(1, Math.max(w, h) / (lato * 2));
                ImageReadParam prm = r.getDefaultReadParam();
                prm.setSourceSubsampling(passo, passo, 0, 0);
                letta = r.read(0, prm);
            } finally {
                r.dispose();
            }
        }
        double scala = Math.min(1.0, (double) lato / Math.max(letta.getWidth(), letta.getHeight()));
        int w = Math.max(1, (int) Math.round(letta.getWidth() * scala));
        int h = Math.max(1, (int) Math.round(letta.getHeight() * scala));

        int orientamento = orientamentoExif(p);
        boolean ruotata = orientamento >= 5 && orientamento <= 8;
        BufferedImage out = new BufferedImage(ruotata ? h : w, ruotata ? w : h, BufferedImage.TYPE_INT_RGB);
        Graphics2D g = out.createGraphics();
        try {
            g.setColor(Color.WHITE); // PNG trasparenti su bianco
            g.fillRect(0, 0, out.getWidth(), out.getHeight());
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
            g.setRenderingHint(RenderingHints.KEY_RENDERING, RenderingHints.VALUE_RENDER_QUALITY);
            g.transform(trasformazione(orientamento, w, h));
            g.drawImage(letta, 0, 0, w, h, null);
        } finally {
            g.dispose();
        }

        ByteArrayOutputStream buf = new ByteArrayOutputStream(32_768);
        ImageWriter wr = ImageIO.getImageWritersByFormatName("jpeg").next();
        try (ImageOutputStream os = ImageIO.createImageOutputStream(buf)) {
            wr.setOutput(os);
            ImageWriteParam wp = wr.getDefaultWriteParam();
            wp.setCompressionMode(ImageWriteParam.MODE_EXPLICIT);
            wp.setCompressionQuality(0.82f);
            wr.write(null, new IIOImage(out, null, null), wp);
        } finally {
            wr.dispose();
        }
        return buf.toByteArray();
    }

    /** Trasformazione che porta un'immagine w x h nell'orientamento corretto (valori EXIF 1-8). */
    private static AffineTransform trasformazione(int o, int w, int h) {
        AffineTransform t = new AffineTransform();
        switch (o) {
            case 2 -> { t.translate(w, 0); t.scale(-1, 1); }
            case 3 -> { t.translate(w, h); t.rotate(Math.PI); }
            case 4 -> { t.translate(0, h); t.scale(1, -1); }
            case 5 -> { t.rotate(Math.PI / 2); t.scale(1, -1); }
            case 6 -> { t.translate(h, 0); t.rotate(Math.PI / 2); }
            case 7 -> { t.scale(-1, 1); t.translate(-h, 0); t.translate(0, w); t.rotate(3 * Math.PI / 2); }
            case 8 -> { t.translate(0, w); t.rotate(3 * Math.PI / 2); }
            default -> { }
        }
        return t;
    }

    /** Valore EXIF Orientation (0x0112) di un JPEG, 1 se assente o non JPEG. */
    static int orientamentoExif(Path p) {
        byte[] b;
        try (InputStream in = Files.newInputStream(p)) {
            b = in.readNBytes(128 * 1024); // l'EXIF sta all'inizio del file
        } catch (IOException e) {
            return 1;
        }
        if (b.length < 4 || (b[0] & 0xFF) != 0xFF || (b[1] & 0xFF) != 0xD8) return 1;
        int i = 2;
        while (i + 4 <= b.length && (b[i] & 0xFF) == 0xFF) {
            int marker = b[i + 1] & 0xFF;
            int len = ((b[i + 2] & 0xFF) << 8) | (b[i + 3] & 0xFF);
            if (marker == 0xDA || len < 2) break; // inizio dei dati immagine
            if (marker == 0xE1 && i + 10 <= b.length && b[i + 4] == 'E' && b[i + 5] == 'x'
                    && b[i + 6] == 'i' && b[i + 7] == 'f') {
                return orientamentoTiff(b, i + 10, Math.min(b.length, i + 2 + len));
            }
            i += 2 + len;
        }
        return 1;
    }

    private static int orientamentoTiff(byte[] b, int t, int fine) {
        if (t + 8 > fine) return 1;
        boolean le = b[t] == 'I';
        int ifd = t + u32(b, t + 4, le);
        if (ifd + 2 > fine || ifd < t) return 1;
        int n = u16(b, ifd, le);
        for (int k = 0; k < n; k++) {
            int e = ifd + 2 + 12 * k;
            if (e + 12 > fine) break;
            if (u16(b, e, le) == 0x0112) {
                int v = u16(b, e + 8, le);
                return v >= 1 && v <= 8 ? v : 1;
            }
        }
        return 1;
    }

    private static int u16(byte[] b, int i, boolean le) {
        return le ? (b[i] & 0xFF) | (b[i + 1] & 0xFF) << 8 : (b[i] & 0xFF) << 8 | (b[i + 1] & 0xFF);
    }

    private static int u32(byte[] b, int i, boolean le) {
        return le ? u16(b, i, true) | u16(b, i + 2, true) << 16 : u16(b, i, false) << 16 | u16(b, i + 2, false);
    }
}
