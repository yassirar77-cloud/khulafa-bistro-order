package com.khulafa.cashier;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.os.Build;
import android.os.Bundle;
import android.os.IBinder;
import android.os.PowerManager;
import android.speech.tts.TextToSpeech;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Keeps watching for new voice orders while the cashier is in another app (a bank app to
 * check a QR payment, the POS, ...): a loud bell on the alarm volume, the table number
 * spoken, and a notification that opens the cashier screen. While the cashier screen
 * itself is in front, the screen does its own bell and this stays quiet.
 */
public class OrderWatchService extends Service {
    static final String CH_WATCH = "watch", CH_ORDER = "orders";
    static final int POLL_MS = 4000, REMIND_MS = 30000, MAX_REMINDS = 20;   // then quiet until the next order
    static final int REFUSED_BEFORE_ALERT = 3, PIN_REMIND_MS = 600000, MAX_PIN_ALERTS = 3;   // then only the notification stays

    volatile boolean running = false;
    int refused = 0, pinAlerts = 0;      // PIN refused in a row / alerts already rung for it (worker thread only)
    long lastPinAlert = 0;
    Thread worker;
    TextToSpeech tts;
    volatile boolean ttsReady = false;
    PowerManager.WakeLock wake;

    @Override
    public IBinder onBind(Intent intent) { return null; }

    @Override
    public void onCreate() {
        super.onCreate();
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        NotificationChannel quiet = new NotificationChannel(CH_WATCH, "Menunggu order", NotificationManager.IMPORTANCE_LOW);
        NotificationChannel loud = new NotificationChannel(CH_ORDER, "Order baru", NotificationManager.IMPORTANCE_HIGH);
        loud.setSound(null, null);                       // the bell is played here, on the alarm volume
        loud.enableVibration(true);
        nm.createNotificationChannel(quiet);
        nm.createNotificationChannel(loud);

        Notification n = watchNote("Menunggu order baru…");
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(1, n);

        tts = new TextToSpeech(this, status -> {
            if (status != TextToSpeech.SUCCESS) return;
            int r = tts.setLanguage(new Locale("ms", "MY"));
            if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) tts.setLanguage(new Locale("id", "ID"));
            tts.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
            ttsReady = true;
        });

        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "khulafa:orders");
        wake.setReferenceCounted(false);
        wake.acquire();

        running = true;
        worker = new Thread(this::loop, "order-watch");
        worker.start();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) { return START_STICKY; }

    Notification watchNote(String text) {
        return new Notification.Builder(this, CH_WATCH)
            .setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(text)
            .setContentIntent(openApp())
            .setOngoing(true)
            .build();
    }

    PendingIntent openApp() {
        Intent i = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(this, 0, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    void loop() {
        Set<Integer> seen = new HashSet<>();
        boolean first = true;
        long lastRing = 0;
        int reminds = 0;
        String watching = null;
        while (running) {
            try {
                SharedPreferences p = getSharedPreferences("khulafa", MODE_PRIVATE);
                String branch = p.getString("branch", "");
                String pin = p.getString("pin", "");
                if (!branch.isEmpty()) {
                    if (!branch.equals(watching)) { watching = branch; seen.clear(); first = true; }   // shop changed
                    JSONArray orders = fetch(branch, pin);
                    if (orders != null) {
                        List<String> fresh = new ArrayList<>();
                        Set<Integer> now = new HashSet<>();
                        for (int i = 0; i < orders.length(); i++) {
                            JSONObject o = orders.getJSONObject(i);
                            int id = o.getInt("id");
                            now.add(id);
                            if (!seen.contains(id) && !first) fresh.add(tableNo(o.optString("table_number", "")));
                        }
                        seen = now;
                        first = false;
                        boolean inFront = MainActivity.inFront;        // the screen rings by itself
                        long t = System.currentTimeMillis();
                        if (!fresh.isEmpty()) {
                            if (!inFront) { ring("Order baru. Meja " + join(fresh) + ".", 3); notifyOrder("Order baru — Meja " + join(fresh), now.size()); }
                            lastRing = t;
                            reminds = 0;
                        } else if (!now.isEmpty() && !inFront && reminds < MAX_REMINDS && t - lastRing > REMIND_MS) {
                            reminds++;
                            ring(now.size() + " order belum key in.", 1);
                            notifyOrder(now.size() + " order belum key in", now.size());
                            lastRing = t;
                        } else if (now.isEmpty() || inFront) {
                            ((NotificationManager) getSystemService(NOTIFICATION_SERVICE)).cancel(2);
                            if (inFront) { lastRing = t; reminds = 0; }
                        }
                    }
                }
            } catch (Exception e) {
                // no internet, server restarting: try again on the next round
            }
            try { Thread.sleep(POLL_MS); } catch (InterruptedException e) { return; }
        }
    }

    static String tableNo(String t) {                    // "T07" -> "7"
        String d = t.replaceAll("[^0-9]", "").replaceFirst("^0+", "");
        return d.isEmpty() ? t : d;
    }

    static String join(List<String> l) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < l.size(); i++) sb.append(i == 0 ? "" : ", ").append(l.get(i));
        return sb.toString();
    }

    JSONArray fetch(String branch, String pin) throws Exception {
        URL u = new URL(MainActivity.site(this) + "/api/kds/orders?view=active&limit=300&branch=" + URLEncoder.encode(branch, "UTF-8"));
        HttpURLConnection c = (HttpURLConnection) u.openConnection();
        try {
            c.setConnectTimeout(8000);
            c.setReadTimeout(8000);
            if (!pin.isEmpty()) c.setRequestProperty("X-KDS-PIN", pin);
            int code = c.getResponseCode();
            if (code == 401) { pinRefused(); return null; }
            if (code != 200) return null;                 // server busy: no false alarm
            pinAccepted();
            InputStream in = c.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
            return new JSONObject(out.toString("UTF-8")).getJSONArray("orders");
        } finally {
            c.disconnect();
        }
    }

    /** Wrong or missing PIN: no order can reach this phone, so say it instead of looking as if all is well. */
    void pinRefused() {
        if (++refused < REFUSED_BEFORE_ALERT) return;
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (refused == REFUSED_BEFORE_ALERT) nm.notify(1, watchNote("PIN salah. Order TIDAK masuk."));
        if (MainActivity.inFront) { nm.cancel(3); return; }          // the screen itself is asking for the PIN
        long t = System.currentTimeMillis();
        if (pinAlerts >= MAX_PIN_ALERTS || (pinAlerts > 0 && t - lastPinAlert < PIN_REMIND_MS)) return;
        pinAlerts++;
        lastPinAlert = t;
        nm.notify(3, new Notification.Builder(this, CH_ORDER)
            .setSmallIcon(android.R.drawable.ic_dialog_alert)
            .setContentTitle("PIN salah. Order TIDAK masuk")
            .setContentText("Tekan untuk buka dan masukkan PIN kedai")
            .setContentIntent(openApp())
            .setOngoing(true)
            .setCategory(Notification.CATEGORY_ERROR)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .build());
        ring("PIN salah. Order tidak masuk. Sila buka app dan masukkan PIN.", 1);
    }

    void pinAccepted() {
        if (refused >= REFUSED_BEFORE_ALERT) {
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            nm.cancel(3);
            nm.notify(1, watchNote("Menunggu order baru…"));
        }
        refused = 0;
        pinAlerts = 0;
    }

    /** Loud: the alarm volume is turned up, so it is heard even with media volume low. */
    void ring(String say, int bells) {
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            try { am.setStreamVolume(AudioManager.STREAM_ALARM, am.getStreamMaxVolume(AudioManager.STREAM_ALARM), 0); } catch (Exception e) { }
            ToneGenerator tg = new ToneGenerator(AudioManager.STREAM_ALARM, 100);
            for (int i = 0; i < bells; i++) {
                tg.startTone(ToneGenerator.TONE_CDMA_ALERT_CALL_GUARD, 600);
                Thread.sleep(800);
            }
            tg.release();
            if (ttsReady) {
                Bundle b = new Bundle();
                b.putInt(TextToSpeech.Engine.KEY_PARAM_STREAM, AudioManager.STREAM_ALARM);
                b.putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, 1f);
                tts.speak(say, TextToSpeech.QUEUE_FLUSH, b, "o" + System.nanoTime());
            }
        } catch (Exception e) { }
    }

    void notifyOrder(String title, int waiting) {
        Notification n = new Notification.Builder(this, CH_ORDER)
            .setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle(title)
            .setContentText("Tekan untuk buka dan key in ke POS (" + waiting + " menunggu)")
            .setContentIntent(openApp())
            .setAutoCancel(true)
            .setCategory(Notification.CATEGORY_ALARM)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .build();
        ((NotificationManager) getSystemService(NOTIFICATION_SERVICE)).notify(2, n);
    }

    @Override
    public void onDestroy() {
        running = false;
        if (worker != null) worker.interrupt();
        if (tts != null) tts.shutdown();
        if (wake != null && wake.isHeld()) wake.release();
        super.onDestroy();
    }
}
