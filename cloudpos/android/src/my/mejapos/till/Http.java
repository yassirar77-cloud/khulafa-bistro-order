package my.mejapos.till;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/** Small JSON-over-HTTP helper (HttpURLConnection only). Plain Java. Never call from the main thread. */
public final class Http {
    static final int CONNECT_MS = 10000, READ_MS = 15000, MAX_BODY = 16 * 1024 * 1024;

    public static final class Response {
        public final int code;
        public final String body;
        Response(int code, String body) { this.code = code; this.body = body; }
    }

    private Http() { }

    public static Response postJson(String url, String bearer, String json) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        try {
            c.setConnectTimeout(CONNECT_MS);
            c.setReadTimeout(READ_MS);
            c.setInstanceFollowRedirects(false);     // a Wi-Fi login page must not look like the server
            c.setUseCaches(false);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            c.setRequestProperty("Accept", "application/json");
            c.setRequestProperty("User-Agent", "MejaPOS-Till/" + BridgeCore.APP_VERSION);
            if (bearer != null && !bearer.isEmpty()) c.setRequestProperty("Authorization", "Bearer " + bearer);
            OutputStream o = c.getOutputStream();
            o.write(json.getBytes("UTF-8"));
            o.close();
            int code = c.getResponseCode();
            InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
            String body = "";
            if (in != null) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                for (int n; (n = in.read(buf)) > 0; ) {
                    out.write(buf, 0, n);
                    if (out.size() > MAX_BODY) throw new IOException("Answer from server is too large");
                }
                body = out.toString("UTF-8");
            }
            return new Response(code, body);
        } finally {
            c.disconnect();
        }
    }
}
