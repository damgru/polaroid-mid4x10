package org.mid4x10.webprobe;

import java.io.BufferedInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

// One immutable WebM asset, one request per connection. Never serve a directory.
final class Loopback implements AutoCloseable {
    private static final Pattern RANGE = Pattern.compile("bytes=([0-9]+)-([0-9]*)");
    private final ServerSocket listener;
    private final byte[] fixture;
    private final String authority;
    private volatile Socket current;
    private volatile boolean delivered;

    Loopback(byte[] fixture) throws IOException {
        if (fixture.length == 0) throw new IllegalArgumentException("Empty WebM");
        this.fixture = fixture.clone();
        listener = new ServerSocket(0, 4, InetAddress.getByName("127.0.0.1"));
        authority = "127.0.0.1:" + listener.getLocalPort();
        new Thread(this::serve, "WebM-loopback").start();
    }

    static String opusPage(String page, String program) {
        return opusPage(page, program, false);
    }

    static String opusPage(String page, String program, boolean peer) {
        // Only the in-package source is allowed here. Never interpolate a URL or media bytes.
        if (!page.endsWith("<body></body>") || program.isEmpty()
                || program.toLowerCase(java.util.Locale.ROOT).contains("</script")
                || program.contains("<!--")) {
            throw new IllegalArgumentException("Invalid player asset");
        }
        return page.substring(0, page.length() - "</body>".length()) + "<script>" + program
                // A network response can reach loadeddata with only the poster visible.
                // Keep the loopback control unchanged. For the peer wait for playing.
                + "(null,true,true,false," + peer + ",false,true)</script></body>";
    }

    String origin() { return "http://" + authority + "/"; }
    boolean delivered() { return delivered; }

    @Override public void close() {
        try { listener.close(); } catch (IOException ignored) {}
        Socket client = current;
        if (client != null) {
            try { client.close(); } catch (IOException ignored) {}
        }
    }

    private void serve() {
        try {
            for (int i = 0; i < 32 && !listener.isClosed(); i++) {
                try (Socket client = listener.accept()) {
                    current = client;
                    if (listener.isClosed()) return;
                    client.setSoTimeout(5000);
                    handle(client);
                } catch (IOException ignored) {
                    // A cancelled media load can be retried on a new connection.
                } finally {
                    current = null;
                }
            }
        } finally {
            close();
        }
    }

    private void handle(Socket client) throws IOException {
        BufferedInputStream in = new BufferedInputStream(client.getInputStream());
        StringBuilder head = new StringBuilder();
        while (head.length() < 8192) {
            int b = in.read();
            if (b < 0) return;
            head.append((char) b);
            int n = head.length();
            if (b == '\n' && n >= 4 && head.substring(n - 4).equals("\r\n\r\n")) {
                respond(head.toString().split("\r\n"), client.getOutputStream());
                return;
            }
        }
    }

    private void respond(String[] lines, OutputStream out) throws IOException {
        if (lines.length == 0 || !lines[0].equals("GET /fixture.webm HTTP/1.1")) {
            reject(out, "404 Not Found", "");
            return;
        }
        String host = null, range = null;
        for (int i = 1; i < lines.length; i++) {
            int colon = lines[i].indexOf(':');
            if (colon < 1) return;
            String name = lines[i].substring(0, colon);
            String value = lines[i].substring(colon + 1).trim();
            if ("Host".equalsIgnoreCase(name)) {
                if (host != null) return;
                host = value;
            } else if ("Range".equalsIgnoreCase(name)) {
                if (range != null) return;
                range = value;
            }
        }
        if (!authority.equals(host)) {
            reject(out, "400 Bad Request", "");
            return;
        }
        int first = 0, last = fixture.length - 1;
        String status = "200 OK\r\n";
        if (range != null) {
            Matcher m = RANGE.matcher(range);
            try {
                if (!m.matches()) throw new NumberFormatException();
                first = Integer.parseInt(m.group(1));
                if (!m.group(2).isEmpty()) last = Math.min(last, Integer.parseInt(m.group(2)));
                if (first > last) throw new NumberFormatException();
            } catch (NumberFormatException invalid) {
                reject(out, "416 Range Not Satisfiable", "Content-Range: bytes */" + fixture.length + "\r\n");
                return;
            }
            status = "206 Partial Content\r\nContent-Range: bytes " + first + "-" + last + "/" + fixture.length + "\r\n";
        }
        int count = last - first + 1;
        out.write(("HTTP/1.1 " + status + "Content-Type: video/webm\r\nAccept-Ranges: bytes\r\n"
                + "Cache-Control: no-store\r\nConnection: close\r\nContent-Length: " + count + "\r\n\r\n")
                .getBytes(StandardCharsets.US_ASCII));
        out.write(fixture, first, count);
        out.flush();
        if ("bytes=0-".equals(range)) delivered = true;
    }

    private static void reject(OutputStream out, String status, String extra) throws IOException {
        out.write(("HTTP/1.1 " + status + "\r\n" + extra + "Connection: close\r\nContent-Length: 0\r\n\r\n")
                .getBytes(StandardCharsets.US_ASCII));
    }
}
