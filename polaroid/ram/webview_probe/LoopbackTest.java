package org.mid4x10.webprobe;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.Socket;
import java.net.URI;
import java.nio.charset.StandardCharsets;

public class LoopbackTest {
    private static String request(URI uri, String path, String headers) throws IOException {
        try (Socket client = new Socket(uri.getHost(), uri.getPort())) {
            client.setSoTimeout(5000);
            String get = "GET /" + path + " HTTP/1.1\r\nHost: " + uri.getAuthority() + "\r\n" + headers + "\r\n";
            client.getOutputStream().write(get.getBytes(StandardCharsets.US_ASCII));
            InputStream in = client.getInputStream();
            ByteArrayOutputStream reply = new ByteArrayOutputStream();
            for (int b; (b = in.read()) != -1;) reply.write(b);
            return reply.toString("US-ASCII");
        }
    }

    public static void main(String[] args) throws IOException {
        String page = "<!doctype html><body></body>";
        assert Loopback.opusPage(page, "play").equals("<!doctype html><body><script>"
                + "play(null,true,true,false,false,false,true)</script></body>");
        assert Loopback.opusPage(page, "play", true).equals("<!doctype html><body><script>"
                + "play(null,true,true,false,true,false,true)</script></body>");
        if (args.length == 1) {
            String program = new String(java.nio.file.Files.readAllBytes(java.nio.file.Paths.get(args[0])),
                                        StandardCharsets.UTF_8);
            System.out.print(Loopback.opusPage(page, program));
            return;
        }
        for (String invalid : new String[]{"", "test</ScRiPt >", "<!--"}) {
            try {
                Loopback.opusPage(page, invalid);
                throw new AssertionError("Invalid script accepted");
            } catch (IllegalArgumentException expected) {}
        }
        byte[] fixture = "abcdef".getBytes(StandardCharsets.US_ASCII);
        URI uri;
        try (Loopback server = new Loopback(fixture)) {
            fixture[0] = 0;
            uri = URI.create(server.origin());
            assert "127.0.0.1".equals(uri.getHost()) && "/".equals(uri.getPath());
            String path = "fixture.webm";
            assert request(uri, "../" + path, "Range: bytes=0-\r\n").startsWith("HTTP/1.1 404");
            String full = request(uri, path, "");
            assert full.startsWith("HTTP/1.1 200 OK") && full.endsWith("\r\n\r\nabcdef");
            String part = request(uri, path, "range: bytes=2-4\r\n");
            assert part.contains("Content-Range: bytes 2-4/6\r\n") && part.endsWith("\r\n\r\ncde");
            assert request(uri, path, "Range: bytes=4-99\r\n").endsWith("\r\n\r\nef");
            for (String invalid : new String[]{"6-", "3-1", "0-1,2-3", "99999999999999-", "-"}) {
                String error = request(uri, path, "Range: bytes=" + invalid + "\r\n");
                assert error.startsWith("HTTP/1.1 416") && error.contains("Content-Range: bytes */6\r\n");
            }
            assert !server.delivered();
            String reply = request(uri, path, "Range: bytes=0-\r\n");
            assert reply.startsWith("HTTP/1.1 206 Partial Content\r\n");
            assert reply.contains("Content-Range: bytes 0-5/6\r\n");
            assert reply.contains("Content-Type: video/webm\r\n");
            assert reply.endsWith("Content-Length: 6\r\n\r\nabcdef");
            assert server.delivered();
        }
        try {
            request(uri, "fixture.webm", "");
            throw new AssertionError("Listener still open");
        } catch (java.net.ConnectException expected) {}
    }
}
