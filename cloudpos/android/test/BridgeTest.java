import my.mejapos.till.BridgeCore;
import my.mejapos.till.EscPosLan;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

/**
 * JVM test of the print bridge: the real socket code and the real poll logic against a fake
 * server and fake printers on this machine. Run with test/run.sh.
 */
public class BridgeTest {
    static int passed = 0, failed = 0;

    static void check(String what, boolean ok) {
        if (ok) passed++; else failed++;
        System.out.println((ok ? "  ok    " : "  FAIL  ") + what);
    }

    /** A fake printer: remembers every connection's bytes, in the order the connections were made. */
    static class FakePrinter implements AutoCloseable {
        final ServerSocket ss;
        final List<byte[]> got = Collections.synchronizedList(new ArrayList<byte[]>());
        final boolean read;
        final List<Socket> held = new ArrayList<Socket>();

        FakePrinter(boolean read) throws Exception {
            this.read = read;
            ss = new ServerSocket(0, 50, java.net.InetAddress.getByName("127.0.0.1"));
            Thread t = new Thread(() -> {
                while (true) {
                    try {
                        Socket s = ss.accept();
                        if (!this.read) { synchronized (held) { held.add(s); } continue; }   // a printer that takes nothing
                        ByteArrayOutputStream o = new ByteArrayOutputStream();
                        InputStream in = s.getInputStream();
                        byte[] b = new byte[4096];
                        for (int n; (n = in.read(b)) >= 0; ) o.write(b, 0, n);
                        got.add(o.toByteArray());
                        s.close();
                    } catch (Exception e) { return; }
                }
            });
            t.setDaemon(true);
            t.start();
        }
        int port() { return ss.getLocalPort(); }
        @Override public void close() throws Exception { ss.close(); synchronized (held) { for (Socket s : held) s.close(); } }
    }

    static class MemPersist implements BridgeCore.Persist {
        final Map<String, String> m = new HashMap<String, String>();
        @Override public synchronized String get(String key) { return m.get(key); }
        @Override public synchronized void put(String[] keys, String[] values) { for (int i = 0; i < keys.length; i++) m.put(keys[i], values[i]); }
    }

    /** A fake MejaPOS server: answers each poll with the next scripted answer and remembers what it was sent. */
    static class FakeServer implements HttpHandler, AutoCloseable {
        final HttpServer http;
        final List<JSONObject> requests = Collections.synchronizedList(new ArrayList<JSONObject>());
        final List<String> auth = Collections.synchronizedList(new ArrayList<String>());
        final List<Object[]> script = Collections.synchronizedList(new ArrayList<Object[]>());   // {code, body}

        FakeServer() throws Exception {
            http = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            http.createContext("/api/bridge/poll", this);
            http.start();
        }
        String url() { return "http://127.0.0.1:" + http.getAddress().getPort(); }
        void next(int code, String body) { script.add(new Object[]{code, body}); }
        @Override public void handle(HttpExchange x) throws java.io.IOException {
            ByteArrayOutputStream o = new ByteArrayOutputStream();
            InputStream in = x.getRequestBody();
            byte[] b = new byte[4096];
            for (int n; (n = in.read(b)) >= 0; ) o.write(b, 0, n);
            requests.add(new JSONObject(o.toString("UTF-8")));
            auth.add(String.valueOf(x.getRequestHeaders().getFirst("Authorization")));
            Object[] a = script.isEmpty() ? new Object[]{200, "{\"jobs\":[],\"poll_seconds\":2}"} : script.remove(0);
            byte[] out = ((String) a[1]).getBytes("UTF-8");
            x.sendResponseHeaders((Integer) a[0], out.length == 0 ? -1 : out.length);
            if (out.length > 0) x.getResponseBody().write(out);
            x.close();
        }
        JSONArray lastResults() { return requests.get(requests.size() - 1).getJSONArray("results"); }
        @Override public void close() { http.stop(0); }
    }

    static String job(int id, String name, int port, String text) {
        return new JSONObject().put("job_id", id).put("kind", "kot").put("title", "KOT #" + id)
            .put("printer", new JSONObject().put("id", port).put("name", name).put("conn", "lan").put("host", "127.0.0.1").put("port", port).put("bt_mac", ""))
            .put("data_b64", Base64.getEncoder().encodeToString(text.getBytes())).toString();
    }

    static String jobs(int pollSeconds, String... j) {
        return "{\"jobs\":[" + String.join(",", j) + "],\"poll_seconds\":" + pollSeconds + "}";
    }

    static int closedPort() throws Exception { ServerSocket s = new ServerSocket(0); int p = s.getLocalPort(); s.close(); return p; }

    static BridgeCore core(BridgeCore.Persist p, final List<String> failures) {
        return new BridgeCore(p, new BridgeCore.Printer() {
            @Override public void print(JSONObject printer, byte[] data) throws Exception {
                EscPosLan.send(printer.optString("host"), printer.optInt("port", 9100), data, 4000);
            }
        }, new BridgeCore.Listener() {
            @Override public void onPrintFailed(String printer, String title, String error) { failures.add(printer + "|" + title + "|" + error); }
        });
    }

    public static void main(String[] args) throws Exception {
        System.out.println("EscPosLan (socket printing)");
        try (FakePrinter pr = new FakePrinter(true)) {
            byte[] data = new byte[150000];
            new Random(7).nextBytes(data);
            for (int i = 0; i < 256; i++) data[i] = (byte) i;                 // every byte value, incl. 0x00, 0x0a, 0x1b, 0xff
            long t = System.currentTimeMillis();
            EscPosLan.send("127.0.0.1", pr.port(), data, 4000);
            long ms = System.currentTimeMillis() - t;
            Thread.sleep(200);
            check("150 000 bytes arrive byte for byte (" + ms + " ms)", pr.got.size() == 1 && Arrays.equals(pr.got.get(0), data));
            EscPosLan.send("127.0.0.1", pr.port(), new byte[]{0x1b, 0x40, 'A', '\n'}, 4000);
            Thread.sleep(200);
            check("a 4-byte slip arrives byte for byte", pr.got.size() == 2 && Arrays.equals(pr.got.get(1), new byte[]{0x1b, 0x40, 'A', '\n'}));
        }
        {
            long t = System.currentTimeMillis();
            String msg = null;
            try { EscPosLan.send("127.0.0.1", closedPort(), new byte[]{1}, 4000); } catch (Exception e) { msg = e.getMessage(); }
            long ms = System.currentTimeMillis() - t;
            check("refused connection fails fast (" + ms + " ms): " + msg, msg != null && ms < 1000);
        }
        {
            long t = System.currentTimeMillis();
            String msg = null;
            try { EscPosLan.send("10.255.255.1", 9100, new byte[]{1}, 1500); } catch (Exception e) { msg = e.getMessage(); }
            long ms = System.currentTimeMillis() - t;
            check("address that does not answer gives up within the timeout (1500 ms asked, took " + ms + " ms): " + msg, msg != null && ms < 2500);
        }
        try (FakePrinter stuck = new FakePrinter(false)) {
            long t = System.currentTimeMillis();
            String msg = null;
            try { EscPosLan.send("127.0.0.1", stuck.port(), new byte[64 * 1024 * 1024], 4000, 1500); } catch (Exception e) { msg = e.getMessage(); }
            long ms = System.currentTimeMillis() - t;
            check("printer that stops taking data does not hang (1500 ms limit, took " + ms + " ms): " + msg, msg != null && ms < 3500);
        }
        {
            String msg = null;
            try { EscPosLan.send("", 9100, new byte[]{1}, 1000); } catch (Exception e) { msg = e.getMessage(); }
            check("empty address is an error, not a crash: " + msg, msg != null);
        }

        System.out.println("base64");
        {
            Random r = new Random(3);
            boolean same = true;
            for (int i = 0; i < 2000; i++) {
                byte[] b = new byte[r.nextInt(300)];
                r.nextBytes(b);
                same &= Arrays.equals(b, BridgeCore.decodeBase64(Base64.getEncoder().encodeToString(b)));
                same &= Arrays.equals(b, BridgeCore.decodeBase64(Base64.getMimeEncoder().encodeToString(b)));
                same &= Arrays.equals(b, BridgeCore.decodeBase64(Base64.getUrlEncoder().withoutPadding().encodeToString(b)));
            }
            check("own decoder equals java.util.Base64 on 6000 random inputs (standard, line-wrapped, URL-safe)", same);
            boolean threw = false;
            try { BridgeCore.decodeBase64("ab!c"); } catch (Exception e) { threw = true; }
            check("bad base64 is rejected", threw);
        }

        System.out.println("poll loop");
        List<String> failures = Collections.synchronizedList(new ArrayList<String>());
        try (FakeServer srv = new FakeServer(); FakePrinter kitchen = new FakePrinter(true); FakePrinter bar = new FakePrinter(true)) {
            MemPersist disk = new MemPersist();
            BridgeCore c = core(disk, failures);

            // normal: one job, printed, reported in the next poll, forgotten after that poll's 200
            srv.next(200, jobs(2, job(1, "Kitchen", kitchen.port(), "ticket-1")));
            long w = c.pollOnce(srv.url(), "tok");
            Thread.sleep(150);
            check("job 1 printed once", kitchen.got.size() == 1 && new String(kitchen.got.get(0)).equals("ticket-1"));
            check("polls again straight away after a batch (wait " + w + " ms)", w <= 500);
            check("bearer token and app_version sent", srv.auth.get(0).equals("Bearer tok") && srv.requests.get(0).getString("app_version").equals("1.0"));
            check("result waits on the device (queued=1) and is on disk", c.queued() == 1 && disk.get("results").contains("\"job_id\":1"));

            // lost ack: the poll carrying the result fails (500, then server down, then a Wi-Fi login page)
            srv.next(500, "oops");
            long b1 = c.pollOnce(srv.url(), "tok");
            check("result was sent: " + srv.lastResults(), srv.lastResults().length() == 1 && srv.lastResults().getJSONObject(0).getBoolean("ok")
                && srv.lastResults().getJSONObject(0).getInt("job_id") == 1);
            check("HTTP 500: result kept, wait 2 s (" + b1 + ")", c.queued() == 1 && b1 == 2000 && !c.lastPollOk());
            srv.next(200, "<html>Please log in to Wi-Fi</html>");
            long b2 = c.pollOnce(srv.url(), "tok");
            check("200 that is not our JSON: result kept, wait 5 s (" + b2 + ")", c.queued() == 1 && b2 == 5000);
            srv.next(302, "");
            long b3 = c.pollOnce(srv.url(), "tok");
            long b4 = c.pollOnce("http://127.0.0.1:" + closedPort(), "tok");
            check("redirect, then server down: result kept, wait 10 s, 10 s (" + b3 + ", " + b4 + ")", c.queued() == 1 && b3 == 10000 && b4 == 10000);

            // a restart of the app in between: state comes back from disk
            c = core(disk, failures);
            check("after an app restart the result is still waiting", c.queued() == 1);

            // the server never heard, hands job 1 out again together with the resent result
            srv.next(200, jobs(2, job(1, "Kitchen", kitchen.port(), "ticket-1")));
            c.pollOnce(srv.url(), "tok");
            Thread.sleep(150);
            check("result sent again after the failures", srv.lastResults().length() == 1 && srv.lastResults().getJSONObject(0).getInt("job_id") == 1);
            check("job 1 handed out again is NOT printed twice", kitchen.got.size() == 1);
            check("...and is reported ok again", c.queued() == 1);
            srv.next(200, jobs(7, new String[0]));
            long w7 = c.pollOnce(srv.url(), "tok");
            check("ok reported again, then forgotten after 200; poll_seconds 7 used (" + w7 + ")",
                srv.lastResults().length() == 1 && srv.lastResults().getJSONObject(0).getBoolean("ok") && c.queued() == 0 && w7 == 7000 && c.lastPollOk());
            srv.next(200, jobs(0, new String[0]));
            long lo = c.pollOnce(srv.url(), "tok");
            srv.next(200, jobs(999, new String[0]));
            long hi = c.pollOnce(srv.url(), "tok");
            check("poll_seconds clamped to 1..30 (" + lo + ", " + hi + ") and nothing resent", lo == 1000 && hi == 30000 && srv.lastResults().length() == 0);

            // order on one printer, two printers in one batch
            srv.next(200, jobs(2, job(10, "Kitchen", kitchen.port(), "A"), job(11, "Bar", bar.port(), "x"), job(12, "Kitchen", kitchen.port(), "B"),
                job(13, "Kitchen", kitchen.port(), "C"), job(14, "Bar", bar.port(), "y"), job(15, "Kitchen", kitchen.port(), "D")));
            c.pollOnce(srv.url(), "tok");
            Thread.sleep(150);
            StringBuilder k = new StringBuilder(), bb = new StringBuilder();
            for (int i = 1; i < kitchen.got.size(); i++) k.append(new String(kitchen.got.get(i)));
            for (byte[] x : bar.got) bb.append(new String(x));
            check("same printer prints in the server's order (kitchen " + k + ", bar " + bb + ")", k.toString().equals("ABCD") && bb.toString().equals("xy"));
            c.pollOnce(srv.url(), "tok");
            check("all 6 results reported", srv.lastResults().length() == 6 && c.queued() == 0);

            // a dead printer: clear error, later tickets for it are not printed ahead, the other printer still prints
            int dead = closedPort();
            failures.clear();
            srv.next(200, jobs(2, job(20, "Grill", dead, "g1"), job(21, "Grill", dead, "g2"), job(22, "Bar", bar.port(), "z"),
                "{\"job_id\":23,\"title\":\"bad\",\"printer\":{\"name\":\"Bar\",\"conn\":\"lan\",\"host\":\"127.0.0.1\",\"port\":" + bar.port() + "},\"data_b64\":\"!!\"}"));
            long t = System.currentTimeMillis();
            c.pollOnce(srv.url(), "tok");
            long ms = System.currentTimeMillis() - t;
            Thread.sleep(150);
            c.pollOnce(srv.url(), "tok");
            Map<Integer, JSONObject> res = new HashMap<Integer, JSONObject>();
            for (int i = 0; i < srv.lastResults().length(); i++) res.put(srv.lastResults().getJSONObject(i).getInt("job_id"), srv.lastResults().getJSONObject(i));
            check("dead printer reported failed with a reason: " + res.get(20).getString("error"), !res.get(20).getBoolean("ok") && res.get(20).getString("error").contains("refused"));
            check("next ticket for the dead printer also reported failed: " + res.get(21).getString("error"), !res.get(21).getBoolean("ok"));
            check("other printer in the same batch still printed (" + ms + " ms)", res.get(22).getBoolean("ok") && new String(bar.got.get(bar.got.size() - 1)).equals("z"));
            check("job with broken data reported failed: " + res.get(23).getString("error"), !res.get(23).getBoolean("ok"));
            check("failure alerts raised: " + failures.size(), failures.size() == 3);

            // a failed job handed out again IS printed (only OK prints are protected against repeats)
            try (FakePrinter grill = new FakePrinter(true)) {
                srv.next(200, jobs(2, job(20, "Grill", grill.port(), "g1")));
                c.pollOnce(srv.url(), "tok");
                Thread.sleep(150);
                check("failed job handed out again prints", grill.got.size() == 1 && new String(grill.got.get(0)).equals("g1"));
                c.pollOnce(srv.url(), "tok");
                check("...and is now reported ok", srv.lastResults().length() == 1 && srv.lastResults().getJSONObject(0).getBoolean("ok"));
            }

            List<JSONObject> recent = c.recent();
            check("print list keeps the newest 20 at most, newest first (" + recent.size() + ")", recent.size() <= 20 && recent.get(0).getString("title").equals("KOT #20") && recent.get(0).getBoolean("ok"));

            // only the last 200 printed ids are kept
            for (int i = 0; i < 5; i++) {
                String[] many = new String[50];
                for (int j = 0; j < 50; j++) many[j] = job(1000 + i * 50 + j, "Bar", bar.port(), "m");
                srv.next(200, jobs(2, many));
                c.pollOnce(srv.url(), "tok");
            }
            c.pollOnce(srv.url(), "tok");
            check("printed-id memory is capped at 200", new JSONArray(disk.get("printed")).length() == 200 && c.queued() == 0);

            // unpair / pair again forgets ids (they belong to one pairing)
            c.reset();
            check("reset forgets everything", c.queued() == 0 && c.recent().isEmpty() && new JSONArray(disk.get("printed")).length() == 0);

            // 401
            srv.next(401, "{\"detail\":\"revoked\"}");
            check("401 is reported as unpaired", c.pollOnce(srv.url(), "tok") == BridgeCore.UNAUTHORIZED);

            // rubbish never throws
            srv.next(200, "{\"jobs\":[null,5,{\"no_id\":1},{\"job_id\":77}],\"poll_seconds\":\"x\"}");
            long r = c.pollOnce(srv.url(), "tok");
            c.pollOnce(srv.url(), "tok");
            check("odd jobs do not crash; a job without printer is reported failed", r > 0 && srv.lastResults().length() == 1 && !srv.lastResults().getJSONObject(0).getBoolean("ok"));
            check("bad server address does not throw", c.pollOnce("nonsense", "tok") > 0 && c.pollOnce("ftp://x", "tok") > 0);
        }
        System.out.println(passed + " passed, " + failed + " failed");
        System.exit(failed == 0 ? 0 : 1);
    }
}
