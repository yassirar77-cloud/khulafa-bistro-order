package my.mejapos.till;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.WebStorage;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** Printing status: connection, the last 20 prints, a printer connection test, and unpairing. */
public class StatusActivity extends Activity {
    TextView info, log, testResult;
    EditText ip, port;
    Button test, bt;
    boolean gone = false;
    final Handler main = new Handler(Looper.getMainLooper());
    final SimpleDateFormat time = new SimpleDateFormat("d MMM HH:mm:ss", Locale.US);
    final Runnable tick = new Runnable() {
        @Override public void run() {
            if (gone) return;
            if (!App.paired(StatusActivity.this)) { leave(); return; }
            refresh();
            main.postDelayed(this, 2000);
        }
    };

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (!App.paired(this)) { leave(); return; }
        ScrollView scroll = new ScrollView(this);
        LinearLayout col = Ui.column(this);
        scroll.addView(col);
        col.addView(Ui.text(this, "Printing status", 26, Ui.TEXT, true));
        info = Ui.text(this, "", 16, Ui.TEXT, false);
        info.setTextIsSelectable(true);
        col.addView(info);

        bt = Ui.button(this, "Allow Bluetooth printers", Ui.TEAL);
        bt.setOnClickListener(v -> { if (Build.VERSION.SDK_INT >= 31) requestPermissions(new String[]{BtPrinter.PERMISSION}, 2); });
        col.addView(bt);

        col.addView(Ui.text(this, "Test connection to printer", 20, Ui.TEXT, true));
        col.addView(Ui.text(this, "Type the printer's IP address (printed on its self-test slip). A short test slip prints when it works.", 14, Ui.DIM, false));
        ip = Ui.field(this, "Printer IP, e.g. 192.168.1.50", InputType.TYPE_CLASS_PHONE);
        ip.setText(App.prefs(this).getString("test_ip", ""));
        col.addView(ip);
        port = Ui.field(this, "Port (usually 9100)", InputType.TYPE_CLASS_NUMBER);
        port.setText(String.valueOf(App.prefs(this).getInt("test_port", 9100)));
        col.addView(port);
        test = Ui.button(this, "Print test slip", Ui.TEAL);
        test.setOnClickListener(v -> runTest());
        col.addView(test);
        testResult = Ui.text(this, "", 16, Ui.TEXT, false);
        col.addView(testResult);

        col.addView(Ui.text(this, "Last 20 prints", 20, Ui.TEXT, true));
        log = Ui.text(this, "", 15, Ui.TEXT, false);
        log.setTextIsSelectable(true);
        col.addView(log);

        Button back = Ui.button(this, "Back to the till", Ui.TEAL);
        back.setOnClickListener(v -> finish());
        col.addView(back);
        Button unpair = Ui.button(this, "Unpair this device", 0xFF7F1D1D);
        unpair.setOnClickListener(v -> confirmUnpair());
        col.addView(unpair);

        setContentView(scroll);
        Ui.fit(this, scroll);
    }

    void refresh() {
        BridgeCore core = App.core(this);
        String outlet = App.outlet(this);
        long at = core.lastPollAt();
        StringBuilder sb = new StringBuilder();
        sb.append("Server: ").append(App.server(this)).append('\n');
        if (!outlet.isEmpty()) sb.append("Outlet: ").append(outlet).append('\n');
        sb.append("This device: ").append(Build.MODEL).append('\n');
        sb.append("Connection: ").append(at == 0 ? "connecting…" : core.lastPollOk() ? "connected" : "NOT CONNECTED").append('\n');
        sb.append("Last contact attempt: ").append(at == 0 ? "-" : time.format(new Date(at))).append('\n');
        sb.append("Waiting to print / to confirm: ").append(core.queued());
        if (!core.lastError().isEmpty()) sb.append("\nProblem: ").append(core.lastError());
        info.setText(sb.toString());
        info.setTextColor(at != 0 && !core.lastPollOk() ? Ui.RED : Ui.TEXT);
        bt.setVisibility(BtPrinter.permitted(this) ? View.GONE : View.VISIBLE);

        List<JSONObject> rows = core.recent();
        StringBuilder l = new StringBuilder();
        for (JSONObject r : rows) {
            boolean ok = r.optBoolean("ok");
            l.append(time.format(new Date(r.optLong("t")))).append("  ").append(ok ? "OK" : "FAILED").append("  ")
                .append(r.optString("printer")).append(" — ").append(r.optString("title"));
            if (!ok) l.append("\n      ").append(r.optString("error"));
            l.append("\n\n");
        }
        log.setText(rows.isEmpty() ? "Nothing printed yet." : l.toString().trim());
    }

    void runTest() {
        final String host = ip.getText().toString().trim();
        int p;
        try { p = Integer.parseInt(port.getText().toString().trim()); } catch (Exception e) { p = 0; }
        final int prt = p;
        if (host.isEmpty() || prt <= 0 || prt > 65535) {
            testResult.setTextColor(Ui.RED);
            testResult.setText("Type the printer's IP address and port (usually 9100).");
            return;
        }
        App.prefs(this).edit().putString("test_ip", host).putInt("test_port", prt).apply();
        test.setEnabled(false);
        testResult.setTextColor(Ui.DIM);
        testResult.setText("Connecting to " + host + ":" + prt + "…");
        final byte[] slip = testSlip();
        new Thread(new Runnable() {
            @Override public void run() {
                String problem = null;
                try { EscPosLan.send(host, prt, slip, 4000); } catch (Exception e) { problem = String.valueOf(e.getMessage()); }
                App.core(StatusActivity.this).logLocal(host + ":" + prt, "Test slip", problem == null, problem);
                final String f = problem;
                main.post(new Runnable() {
                    @Override public void run() {
                        if (gone) return;
                        test.setEnabled(true);
                        testResult.setTextColor(f == null ? Ui.GREEN : Ui.RED);
                        testResult.setText(f == null ? "Sent to " + host + ":" + prt + ". A test slip should have printed." : f);
                        refresh();
                    }
                });
            }
        }, "printer-test").start();
    }

    byte[] testSlip() {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        try {
            o.write(new byte[]{0x1b, 0x40});                                     // reset
            String s = "MejaPOS test print\n" + ascii(Build.MODEL) + "\n" + new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(new Date())
                + "\nIf you can read this,\nthe printer is connected.\n\n\n\n";
            o.write(s.getBytes("US-ASCII"));
            o.write(new byte[]{0x1d, 0x56, 0x42, 0x00});                        // feed and cut (ignored by printers without a cutter)
        } catch (Exception e) { }
        return o.toByteArray();
    }

    static String ascii(String s) { return s == null ? "" : s.replaceAll("[^\\x20-\\x7e]", "?"); }

    void confirmUnpair() {
        new AlertDialog.Builder(this)
            .setTitle("Unpair this device?")
            .setMessage("Tickets will stop printing from this device until it is paired again with a new pairing code.")
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Unpair", new DialogInterface.OnClickListener() {
                @Override public void onClick(DialogInterface d, int which) {
                    App.unpair(StatusActivity.this);
                    try { CookieManager.getInstance().removeAllCookies(null); WebStorage.getInstance().deleteAllData(); } catch (Exception e) { }
                    leave();
                }
            })
            .show();
    }

    /** Back to the start screen, which shows setup when the device is not paired. */
    void leave() {
        if (gone) return;
        gone = true;
        startActivity(new Intent(this, TillActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP));
        finish();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (gone) return;
        App.startService(this);
        main.removeCallbacks(tick);
        main.post(tick);
    }

    @Override
    protected void onPause() { main.removeCallbacks(tick); super.onPause(); }

    @Override
    protected void onDestroy() { gone = true; main.removeCallbacksAndMessages(null); super.onDestroy(); }
}
