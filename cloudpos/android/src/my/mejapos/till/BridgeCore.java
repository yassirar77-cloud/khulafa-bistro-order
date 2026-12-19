package my.mejapos.till;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;

/**
 * The print bridge logic: ask the server for print jobs, print them, report the results.
 * Plain Java + org.json only, so it runs in a JVM test as well as on Android.
 *
 * Promises:
 *  - a result (ok / error) is stored on the device BEFORE it is sent and is only forgotten after the
 *    server answered 200 to the poll that carried it (a lost answer means it is sent again);
 *  - a job id that already printed OK is never printed again, only reported OK again;
 *  - jobs for one printer are printed one at a time, in the order the server gave them.
 */
public final class BridgeCore {
    public interface Persist {
        String get(String key);
        /** Must store all keys together and durably before returning. */
        void put(String[] keys, String[] values);
    }

    public interface Printer {
        /** Sends the bytes to the printer described by the job's "printer" object; throws with a readable message on failure. */
        void print(JSONObject printer, byte[] data) throws Exception;
    }

    public interface Listener {
        void onPrintFailed(String printer, String title, String error);
    }

    public static final String APP_VERSION = "1.1";
    public static final long UNAUTHORIZED = -1;
    static final int MAX_PRINTED = 200, MAX_LOG = 20;
    static final long MIN_GAP_MS = 250;                         // never poll faster than this
    static final long[] BACKOFF_MS = {2000, 5000, 10000};
    static final String K_RESULTS = "results", K_PRINTED = "printed", K_LOG = "log";

    private final Persist persist;
    private final Printer printer;
    private final Listener listener;
    private final LinkedHashMap<Long, JSONObject> results = new LinkedHashMap<Long, JSONObject>();   // waiting to be confirmed by the server
    private final LinkedHashSet<Long> printed = new LinkedHashSet<Long>();                           // last job ids that printed OK
    private final ArrayList<JSONObject> log = new ArrayList<JSONObject>();                           // newest last
    private int epoch = 0, failures = 0, inFlight = 0;
    private volatile boolean lastPollOk = false;
    private volatile long lastPollAt = 0;
    private volatile String lastError = "";

    public BridgeCore(Persist persist, Printer printer, Listener listener) {
        this.persist = persist;
        this.printer = printer;
        this.listener = listener;
        try {
            JSONArray a = new JSONArray(orEmpty(persist.get(K_RESULTS), "[]"));
            for (int i = 0; i < a.length(); i++) { JSONObject r = a.getJSONObject(i); results.put(r.getLong("job_id"), r); }
        } catch (Exception e) { }
        try {
            JSONArray a = new JSONArray(orEmpty(persist.get(K_PRINTED), "[]"));
            for (int i = 0; i < a.length(); i++) printed.add(a.getLong(i));
        } catch (Exception e) { }
        try {
            JSONArray a = new JSONArray(orEmpty(persist.get(K_LOG), "[]"));
            for (int i = 0; i < a.length(); i++) log.add(a.getJSONObject(i));
        } catch (Exception e) { }
    }

    private static String orEmpty(String s, String d) { return s == null || s.isEmpty() ? d : s; }

    // ---- state for the screens -------------------------------------------------------------

    public boolean lastPollOk() { return lastPollOk; }
    public long lastPollAt() { return lastPollAt; }
    public String lastError() { return lastError; }
    /** Jobs being printed right now + results the server has not confirmed yet. */
    public synchronized int queued() { return inFlight + results.size(); }

    /** Newest first. Each: {t, printer, title, ok, error}. */
    public synchronized List<JSONObject> recent() {
        ArrayList<JSONObject> l = new ArrayList<JSONObject>();
        for (int i = log.size() - 1; i >= 0; i--) l.add(log.get(i));
        return l;
    }

    /** Forget everything (device unpaired or paired again: job ids belong to one pairing). */
    public synchronized void reset() {
        epoch++;
        results.clear();
        printed.clear();
        log.clear();
        failures = 0;
        inFlight = 0;
        lastPollOk = false;
        lastPollAt = 0;
        lastError = "";
        save();
    }

    /** For the "test print" button: shows in the list, is not reported to the server. */
    public synchronized void logLocal(String printerName, String title, boolean ok, String error) {
        addLog(printerName, title, ok, error);
        save();
    }

    // ---- one round --------------------------------------------------------------------------

    /**
     * One poll: send waiting results, receive jobs, print them.
     * Returns how long to wait before the next round (ms), or UNAUTHORIZED when the server answered 401.
     * Never throws.
     */
    public long pollOnce(String server, String token) {
        final int myEpoch;
        final LinkedHashMap<Long, JSONObject> sent;
        String body;
        try {
            synchronized (this) {
                myEpoch = epoch;
                sent = new LinkedHashMap<Long, JSONObject>(results);
                JSONArray arr = new JSONArray();
                for (JSONObject r : sent.values()) arr.put(r);
                body = new JSONObject().put("app_version", APP_VERSION).put("results", arr).toString();
            }
            Http.Response r;
            try {
                r = Http.postJson(server + "/api/bridge/poll", token, body);
            } catch (Exception e) {
                return failed("Cannot reach the server (" + brief(e) + ")");
            }
            if (r.code == 401) {
                lastPollOk = false;
                lastPollAt = System.currentTimeMillis();
                lastError = "This device was unpaired on the server";
                return UNAUTHORIZED;
            }
            if (r.code != 200) return failed("Server answered HTTP " + r.code);
            JSONArray jobs;
            long wait;
            try {
                JSONObject o = new JSONObject(r.body);
                jobs = o.optJSONArray("jobs");
                if (jobs == null) return failed("Unexpected answer from the server (is the address right?)");
                int ps = o.optInt("poll_seconds", 2);
                wait = Math.max(1, Math.min(30, ps)) * 1000L;
            } catch (Exception e) {
                return failed("Unexpected answer from the server (is the address right?)");
            }
            synchronized (this) {
                if (epoch != myEpoch) return MIN_GAP_MS;
                // The server has these results now. Only forget exactly what was sent.
                boolean changed = false;
                for (Map.Entry<Long, JSONObject> e : sent.entrySet()) {
                    if (results.get(e.getKey()) == e.getValue()) { results.remove(e.getKey()); changed = true; }
                }
                if (changed) save();
                failures = 0;
            }
            lastPollOk = true;
            lastPollAt = System.currentTimeMillis();
            lastError = "";
            if (jobs.length() == 0) return wait;
            runBatch(jobs, myEpoch);
            return MIN_GAP_MS;                         // report the results straight away
        } catch (Throwable t) {
            return failed("Unexpected problem: " + t);
        }
    }

    private long failed(String why) {
        int n;
        synchronized (this) { n = failures; if (failures < BACKOFF_MS.length - 1) failures++; }
        lastPollOk = false;
        lastPollAt = System.currentTimeMillis();
        lastError = why;
        return BACKOFF_MS[Math.min(n, BACKOFF_MS.length - 1)];
    }

    private static String brief(Throwable e) {
        String m = e.getMessage();
        String n = e.getClass().getSimpleName();
        return m == null || m.isEmpty() ? n : (m.length() > 120 ? m.substring(0, 120) : m);
    }

    // ---- printing ---------------------------------------------------------------------------

    private void runBatch(JSONArray jobs, final int myEpoch) {
        // One queue per printer, in the order the server gave; different printers do not wait for each other.
        final LinkedHashMap<String, List<JSONObject>> queues = new LinkedHashMap<String, List<JSONObject>>();
        int count = 0;
        for (int i = 0; i < jobs.length(); i++) {
            JSONObject j = jobs.optJSONObject(i);
            if (j == null || !j.has("job_id")) continue;
            String key = printerKey(j.optJSONObject("printer"));
            List<JSONObject> q = queues.get(key);
            if (q == null) { q = new ArrayList<JSONObject>(); queues.put(key, q); }
            q.add(j);
            count++;
        }
        synchronized (this) { if (epoch == myEpoch) inFlight = count; }
        try {
            if (queues.size() == 1) {
                runQueue(queues.values().iterator().next(), myEpoch);
            } else {
                List<Thread> threads = new ArrayList<Thread>();
                for (final List<JSONObject> q : queues.values()) {
                    Thread t = new Thread(new Runnable() {
                        @Override public void run() { runQueue(q, myEpoch); }
                    }, "print-queue");
                    threads.add(t);
                    t.start();
                }
                boolean interrupted = false;
                for (Thread t : threads) {
                    while (true) {
                        try { t.join(); break; }
                        catch (InterruptedException e) { interrupted = true; for (Thread x : threads) x.interrupt(); }
                    }
                }
                if (interrupted) Thread.currentThread().interrupt();
            }
        } finally {
            synchronized (this) { if (epoch == myEpoch) inFlight = 0; }
        }
    }

    static String printerKey(JSONObject p) {
        if (p == null) return "none";
        String conn = p.optString("conn", "");
        if ("bluetooth".equals(conn)) return "bt:" + p.optString("bt_mac", "").toUpperCase();
        return conn + ":" + p.optString("host", "").trim() + ":" + p.optInt("port", 9100);
    }

    private void runQueue(List<JSONObject> queue, int myEpoch) {
        String dead = null;                           // the printer failed: do not print later tickets ahead of earlier ones
        for (JSONObject job : queue) {
            long id;
            try { id = job.getLong("job_id"); } catch (Exception e) { continue; }
            JSONObject p = job.optJSONObject("printer");
            String name = p == null ? "" : p.optString("name", "");
            String title = job.optString("title", "");
            boolean ok = false, already = false;
            String error = "";
            synchronized (this) { already = printed.contains(id); }
            if (already) {
                ok = true;                            // printed before, the server just did not hear: do not print twice
            } else if (dead != null) {
                error = "Not printed: " + dead;
            } else if (p == null) {
                error = "The job has no printer";
            } else {
                byte[] data = null;
                try { data = decodeBase64(job.optString("data_b64", "")); } catch (Exception e) { }
                if (data == null || data.length == 0) {
                    error = "The job has no valid print data";
                } else {
                    try {
                        printer.print(p, data);
                        ok = true;
                    } catch (Throwable e) {
                        error = brief(e);
                        dead = error;
                    }
                }
            }
            record(myEpoch, id, name, title, ok, error, already);
        }
    }

    private void record(int myEpoch, long id, String name, String title, boolean ok, String error, boolean repeat) {
        synchronized (this) {
            if (epoch != myEpoch) return;             // unpaired meanwhile: this belongs to the old pairing
            try {
                results.put(id, new JSONObject().put("job_id", id).put("ok", ok).put("error", ok ? "" : error));
            } catch (Exception e) { }
            if (ok) {
                printed.remove(id);
                printed.add(id);
                while (printed.size() > MAX_PRINTED) { Iterator<Long> it = printed.iterator(); it.next(); it.remove(); }
            }
            if (!repeat) addLog(name, title, ok, error);
            if (inFlight > 0) inFlight--;
            save();
        }
        if (!ok && listener != null) {
            try { listener.onPrintFailed(name, title, error); } catch (Throwable t) { }
        }
    }

    private void addLog(String name, String title, boolean ok, String error) {
        try {
            log.add(new JSONObject().put("t", System.currentTimeMillis()).put("printer", name == null ? "" : name)
                .put("title", title == null ? "" : title).put("ok", ok).put("error", ok || error == null ? "" : error));
        } catch (Exception e) { }
        while (log.size() > MAX_LOG) log.remove(0);
    }

    private void save() {
        try {
            JSONArray r = new JSONArray();
            for (JSONObject o : results.values()) r.put(o);
            JSONArray p = new JSONArray();
            for (Long id : printed) p.put(id.longValue());
            JSONArray l = new JSONArray();
            for (JSONObject o : log) l.put(o);
            persist.put(new String[]{K_RESULTS, K_PRINTED, K_LOG}, new String[]{r.toString(), p.toString(), l.toString()});
        } catch (Throwable t) {
            // storage trouble: the state is still right in memory for as long as the app runs
        }
    }

    /** Standard or URL-safe base64, white space ignored. Own code: java.util.Base64 needs Android 8. */
    public static byte[] decodeBase64(String s) {
        if (s == null) throw new IllegalArgumentException("no data");
        byte[] out = new byte[s.length() * 3 / 4 + 3];
        int n = 0, acc = 0, bits = 0;
        boolean ended = false;
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            int v;
            if (ch >= 'A' && ch <= 'Z') v = ch - 'A';
            else if (ch >= 'a' && ch <= 'z') v = ch - 'a' + 26;
            else if (ch >= '0' && ch <= '9') v = ch - '0' + 52;
            else if (ch == '+' || ch == '-') v = 62;
            else if (ch == '/' || ch == '_') v = 63;
            else if (ch == '=') { ended = true; continue; }
            else if (ch == '\n' || ch == '\r' || ch == ' ' || ch == '\t') continue;
            else throw new IllegalArgumentException("bad base64");
            if (ended) throw new IllegalArgumentException("bad base64");
            acc = (acc << 6) | v;
            bits += 6;
            if (bits >= 8) { bits -= 8; out[n++] = (byte) ((acc >> bits) & 0xff); }
        }
        if (bits >= 6) throw new IllegalArgumentException("bad base64");      // a lone leftover character
        byte[] r = new byte[n];
        System.arraycopy(out, 0, r, 0, n);
        return r;
    }
}
