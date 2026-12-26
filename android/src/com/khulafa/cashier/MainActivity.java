package com.khulafa.cashier;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.util.Locale;

/**
 * The voice-order cashier screen as an Android app. One source, two apps (see build.sh):
 * "Khulafa Cashier" for Khulafa's branches and "Aisha Cashier" for restaurants that subscribe.
 * First start: choose the branch (Khulafa) or type the restaurant code (Aisha). Then: the cashier screen, full screen, never sleeps,
 * the bell rings without a tap, and the table number is spoken with the tablet's own voice.
 */
public class MainActivity extends Activity {
    // The website this app shows (res/values/strings.xml: each of the two apps has its own address)
    static volatile String SITE = "";
    static String HOST = "";

    static String site(android.content.Context c) {
        if (SITE.isEmpty()) { HOST = c.getString(R.string.site_host); SITE = "https://" + HOST; }
        return SITE;
    }

    WebView web;
    TextToSpeech tts;
    boolean ttsReady = false;
    final Handler main = new Handler(Looper.getMainLooper());
    static volatile boolean inFront = false;          // OrderWatchService stays quiet while the screen is showing

    // Tells the app which shop and PIN the cashier screen is using, so the background watcher can ask for the same orders
    // %s: the shop used when none was chosen (Khulafa's app: its first branch; the app for other restaurants: none)
    static final String CONFIG = "(function(){var f=function(){try{KhulafaApp.config(localStorage.getItem('kb_branch')||'%s',"
        + "localStorage.getItem('kds_pin')||'');}catch(e){}};f();if(!window.__khulafaCfg){window.__khulafaCfg=1;setInterval(f,5000);}})();";
    String config;
    String lastUrl = null;

    // The page's own speech (window.speechSynthesis) is not available inside an app, so it
    // is handed to the tablet's text-to-speech instead.
    static final String SPEECH = "(function(){if(window.__khulafaSpeech)return;window.__khulafaSpeech=1;"
        + "window.SpeechSynthesisUtterance=function(t){this.text=t||'';this.lang='ms-MY';this.volume=1;this.rate=1;};"
        + "var s={speaking:false,pending:false,paused:false,speak:function(u){try{KhulafaApp.speak(String(u.text||''),String(u.lang||'ms-MY'));}catch(e){}},"
        + "cancel:function(){try{KhulafaApp.stop();}catch(e){}},pause:function(){},resume:function(){},"
        + "getVoices:function(){return[];},addEventListener:function(){},onvoiceschanged:null};"
        + "try{Object.defineProperty(window,'speechSynthesis',{value:s,configurable:true});}catch(e){window.speechSynthesis=s;}})();";

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        site(this);
        config = String.format(CONFIG, getString(R.string.default_branch));
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setStatusBarColor(Color.parseColor("#101418"));
        getWindow().setNavigationBarColor(Color.parseColor("#101418"));

        tts = new TextToSpeech(this, status -> {
            if (status == TextToSpeech.SUCCESS) {
                int r = tts.setLanguage(new Locale("ms", "MY"));
                if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) {
                    tts.setLanguage(new Locale("id", "ID"));      // Indonesian voice reads Malay well
                }
                ttsReady = true;
            }
        });

        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#101418"));
        setContentView(web);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);                 // remembers the branch and the PIN
        ws.setMediaPlaybackRequiresUserGesture(false); // the bell rings without a tap
        ws.setUserAgentString(ws.getUserAgentString() + " " + getString(R.string.ua_tag));
        web.addJavascriptInterface(new Bridge(), "KhulafaApp");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (HOST.equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception e) { }
                return true;                           // other sites open in the browser
            }

            @Override
            public void onPageStarted(WebView v, String url, android.graphics.Bitmap icon) {
                v.evaluateJavascript(SPEECH, null);
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                v.evaluateJavascript(SPEECH, null);
                if (url != null && url.startsWith(SITE)) {
                    v.evaluateJavascript(config, null);
                    lastUrl = url;
                    if (url.contains("/cashier")) prefs().edit().putBoolean("chosen", true).apply();
                }
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showOffline();
            }
        });

        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        }
        startWatcher();

        if (saved != null) web.restoreState(saved);
        else web.loadUrl(prefs().getBoolean("chosen", false) ? SITE + "/cashier?app=android" : SITE + getString(R.string.start_path));
    }

    void startWatcher() {
        if (prefs().getString("branch", "").isEmpty()) return;       // no shop chosen yet
        try { startForegroundService(new Intent(this, OrderWatchService.class)); } catch (Exception e) { }
    }

    SharedPreferences prefs() { return getSharedPreferences("khulafa", MODE_PRIVATE); }

    void showOffline() {
        String html = "<html><body style='margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
            + "background:#101418;color:#eef1f5;font-family:sans-serif;text-align:center'><div>"
            + "<b style='font-size:26px;display:block;margin-bottom:10px'>📶 Tiada sambungan internet</b>"
            + "<span style='color:#9aa5b4'>Cuba semula sendiri setiap 5 saat…</span></div></body></html>";
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
        main.postDelayed(() -> web.loadUrl(lastUrl != null ? lastUrl : SITE + "/cashier?app=android"), 5000);
    }

    class Bridge {
        @JavascriptInterface
        public void speak(String text, String lang) {
            if (ttsReady && text != null && !text.isEmpty()) tts.speak(text, TextToSpeech.QUEUE_ADD, null, "k" + System.nanoTime());
        }

        @JavascriptInterface
        public void stop() { if (ttsReady) tts.stop(); }

        @JavascriptInterface
        public void config(String branch, String pin) {
            SharedPreferences p = prefs();
            if (branch == null || branch.isEmpty()) return;
            if (!branch.equals(p.getString("branch", "")) || !String.valueOf(pin).equals(p.getString("pin", ""))) {
                p.edit().putString("branch", branch).putString("pin", pin == null ? "" : pin).apply();
            }
            main.post(() -> { if (inFront) startWatcher(); });
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else moveTaskToBack(true);                     // never closes the cashier screen by accident
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onResume() { super.onResume(); inFront = true; web.onResume(); web.resumeTimers(); startWatcher(); }

    @Override
    protected void onPause() { inFront = false; web.pauseTimers(); web.onPause(); super.onPause(); }   // in the background the watcher rings, not the page

    @Override
    protected void onDestroy() {
        if (tts != null) tts.shutdown();
        web.destroy();
        super.onDestroy();
    }
}
