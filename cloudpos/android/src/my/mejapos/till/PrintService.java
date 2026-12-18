package my.mejapos.till;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

/**
 * Runs for as long as the device is paired: fetches print jobs from the server and sends them to
 * the printers, also with the screen off or another app in front. All network work is on its own thread.
 */
public class PrintService extends Service {
    static final String CH_STATE = "printing", CH_ALERT = "print_problem";
    static final int N_STATE = 1, N_FAILED = 2, N_UNPAIRED = 3;

    volatile boolean running = false;
    Thread worker;
    PowerManager.WakeLock wake;
    WifiManager.WifiLock wifi;
    final Handler main = new Handler(Looper.getMainLooper());

    @Override
    public IBinder onBind(Intent intent) { return null; }

    @Override
    public void onCreate() {
        super.onCreate();
        channels(this);
        Notification n = stateNote(false, true);
        try {
            if (Build.VERSION.SDK_INT >= 34) startForeground(N_STATE, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            else startForeground(N_STATE, n);
        } catch (Exception e) {
            // Android refused foreground right now (restarted in the background): keep printing anyway
        }
        try {
            PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
            wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mejapos:print");
            wake.setReferenceCounted(false);
            wake.acquire();
        } catch (Exception e) { }
        try {
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
            wifi = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "mejapos:print");
            wifi.setReferenceCounted(false);
            wifi.acquire();
        } catch (Exception e) { }
        running = true;
        ensureWorker();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        ensureWorker();
        return START_STICKY;
    }

    synchronized void ensureWorker() {
        if (!running || (worker != null && worker.isAlive())) return;
        if (!App.paired(this)) { stopSelf(); return; }
        worker = new Thread(new Runnable() {
            @Override public void run() { loop(); }
        }, "print-bridge");
        worker.start();
    }

    void loop() {
        final Thread me = Thread.currentThread();
        BridgeCore core = App.core(this);
        Boolean shown = null;
        while (running) {
            long wait = 5000;
            try {
                String server = App.server(this), token = App.token(this);
                if (server.isEmpty() || token.isEmpty()) break;
                wait = core.pollOnce(server, token);
                if (!running) break;
                if (wait == BridgeCore.UNAUTHORIZED) {
                    if (token.equals(App.token(this))) {         // not paired again meanwhile
                        App.unpair(this);
                        notifyUnpaired();
                    }
                    break;
                }
                boolean ok = core.lastPollOk();
                if (shown == null || shown != ok) {
                    shown = ok;
                    try { ((NotificationManager) getSystemService(NOTIFICATION_SERVICE)).notify(N_STATE, stateNote(ok, false)); } catch (Exception e) { }
                }
            } catch (Throwable t) {
                wait = 5000;                                     // never crash, never spin
            }
            try { Thread.sleep(Math.max(BridgeCore.MIN_GAP_MS, wait)); } catch (InterruptedException e) { break; }
        }
        main.post(new Runnable() {
            @Override public void run() {
                if (worker == me && !App.paired(PrintService.this)) {
                    try { stopForeground(true); } catch (Exception e) { }
                    stopSelf();
                }
            }
        });
    }

    static void channels(Context c) {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = (NotificationManager) c.getSystemService(NOTIFICATION_SERVICE);
        nm.createNotificationChannel(new NotificationChannel(CH_STATE, "Printing connection", NotificationManager.IMPORTANCE_LOW));
        nm.createNotificationChannel(new NotificationChannel(CH_ALERT, "Printing problems", NotificationManager.IMPORTANCE_HIGH));
    }

    static Notification.Builder builder(Context c, String channel) {
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(c, channel) : new Notification.Builder(c);
        return b.setSmallIcon(R.drawable.ic_stat_print);
    }

    static PendingIntent open(Context c, Class<?> screen, int code) {
        Intent i = new Intent(c, screen).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(c, code, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    Notification stateNote(boolean ok, boolean starting) {
        return builder(this, CH_STATE)
            .setContentTitle(starting ? "MejaPOS printing: connecting…" : ok ? "MejaPOS printing: connected" : "MejaPOS printing: NOT CONNECTED")
            .setContentText(starting || ok ? "Tickets print by themselves. Tap for status." : "No contact with the server. Tickets will print when it is back. Tap for status.")
            .setContentIntent(open(this, StatusActivity.class, 1))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .build();
    }

    static void notifyFailed(Context c, String printer, String title, String error) {
        try {
            channels(c);
            Notification n = builder(c, CH_ALERT)
                .setContentTitle("PRINT FAILED: " + (printer == null || printer.isEmpty() ? "printer" : printer))
                .setContentText((title == null ? "" : title + " — ") + error)
                .setStyle(new Notification.BigTextStyle().bigText((title == null ? "" : title + "\n") + error))
                .setContentIntent(open(c, StatusActivity.class, 2))
                .setAutoCancel(true)
                .build();
            ((NotificationManager) c.getSystemService(NOTIFICATION_SERVICE)).notify(N_FAILED, n);
        } catch (Exception e) { }
    }

    void notifyUnpaired() {
        try {
            Notification n = builder(this, CH_ALERT)
                .setContentTitle("MejaPOS printing stopped")
                .setContentText("This device was unpaired on the server. Tap to pair it again.")
                .setContentIntent(open(this, TillActivity.class, 3))
                .setAutoCancel(true)
                .build();
            ((NotificationManager) getSystemService(NOTIFICATION_SERVICE)).notify(N_UNPAIRED, n);
        } catch (Exception e) { }
    }

    @Override
    public void onDestroy() {
        running = false;
        if (worker != null) worker.interrupt();
        try { if (wake != null && wake.isHeld()) wake.release(); } catch (Exception e) { }
        try { if (wifi != null && wifi.isHeld()) wifi.release(); } catch (Exception e) { }
        super.onDestroy();
    }
}
