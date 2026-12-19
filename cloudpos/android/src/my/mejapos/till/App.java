package my.mejapos.till;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONObject;

/** Shared state: the pairing (server + device token) and the one print bridge of this app. */
final class App {
    static final String PREFS = "mejapos";
    /** Prefilled in the "Server address" field on the setup screen. */
    static final String DEFAULT_SERVER = "mejapos.onrender.com";
    /** Set when a Bluetooth job could not print because the permission is missing; the till screen then asks for it. */
    static volatile boolean needBt = false;

    private static BridgeCore core;

    private App() { }

    static SharedPreferences prefs(Context c) { return c.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE); }
    static String server(Context c) { return prefs(c).getString("server", ""); }
    static String token(Context c) { return prefs(c).getString("token", ""); }
    static String outlet(Context c) { return prefs(c).getString("outlet", ""); }
    static boolean paired(Context c) { return !token(c).isEmpty() && !server(c).isEmpty(); }

    static synchronized BridgeCore core(Context ctx) {
        if (core == null) {
            final Context app = ctx.getApplicationContext();
            final SharedPreferences p = prefs(app);
            core = new BridgeCore(new BridgeCore.Persist() {
                @Override public String get(String key) { return p.getString("core_" + key, ""); }
                @Override public void put(String[] keys, String[] values) {
                    SharedPreferences.Editor e = p.edit();
                    for (int i = 0; i < keys.length; i++) e.putString("core_" + keys[i], values[i]);
                    e.commit();                        // on disk before the result counts as stored
                }
            }, new BridgeCore.Printer() {
                @Override public void print(JSONObject printer, byte[] data) throws Exception {
                    String conn = printer.optString("conn", "");
                    if ("lan".equals(conn)) {
                        EscPosLan.send(printer.optString("host", ""), printer.optInt("port", 9100), data, 4000);
                    } else if ("bluetooth".equals(conn)) {
                        BtPrinter.send(app, printer.optString("bt_mac", ""), data);
                    } else {
                        throw new java.io.IOException("Unknown printer connection type \"" + conn + "\" (update the MejaPOS app?)");
                    }
                }
            }, new BridgeCore.Listener() {
                @Override public void onPrintFailed(String printer, String title, String error) {
                    PrintService.notifyFailed(app, printer, title, error);
                }
            });
        }
        return core;
    }

    static void pair(Context c, String server, String token, int deviceId, String outlet) {
        core(c).reset();                               // job ids belong to one pairing
        prefs(c).edit().putString("server", server).putString("token", token)
            .putInt("device_id", deviceId).putString("outlet", outlet).commit();
        startService(c);
    }

    static void unpair(Context c) {
        prefs(c).edit().remove("token").remove("device_id").remove("outlet").commit();   // the server address stays, for pairing again
        core(c).reset();
        try { c.getApplicationContext().stopService(new Intent(c.getApplicationContext(), PrintService.class)); } catch (Exception e) { }
    }

    static void startService(Context c) {
        if (!paired(c)) return;
        Intent i = new Intent(c.getApplicationContext(), PrintService.class);
        try {
            if (Build.VERSION.SDK_INT >= 26) c.getApplicationContext().startForegroundService(i);
            else c.getApplicationContext().startService(i);
        } catch (Exception e) {
            // not allowed right now (app in the background): the next time a screen opens it starts
        }
    }

    /** "pos.example.com/" -> "https://pos.example.com"; "" when it cannot be a server address. */
    static String cleanServer(String in) {
        String s = in == null ? "" : in.trim();
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        if (s.isEmpty()) return "";
        String bare = s.toLowerCase(java.util.Locale.US).replaceFirst("^https?://", "");
        // a shop name ("khulafa bistro") or anything without a dot is not an address: use the MejaPOS server
        if (!bare.contains(".") && !bare.startsWith("localhost")) s = DEFAULT_SERVER;
        if (s.contains(" ")) return "";
        String low = s.toLowerCase(java.util.Locale.US);
        if (low.startsWith("http://")) s = "http://" + s.substring(7);
        else if (low.startsWith("https://")) s = "https://" + s.substring(8);
        else if (s.contains("://")) return "";
        else s = "https://" + s;
        return s.length() > s.indexOf("://") + 3 ? s : "";
    }
}
