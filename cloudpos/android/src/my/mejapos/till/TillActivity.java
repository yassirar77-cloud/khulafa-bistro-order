package my.mejapos.till;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONObject;

/** The till: the MejaPOS web screen, full screen, never sleeps. Printing itself is done by PrintService. */
public class TillActivity extends Activity {
    WebView web;
    String server, host, lastUrl;
    boolean askedBt = false, gone = false;
    final Handler main = new Handler(Looper.getMainLooper());
    final Runnable tick = new Runnable() {
        @Override public void run() {
            if (gone) return;
            if (!App.paired(TillActivity.this)) { goSetup(); return; }       // unpaired by the server
            if (App.needBt && !askedBt && Build.VERSION.SDK_INT >= 31 && !BtPrinter.permitted(TillActivity.this)) {
                askedBt = true;
                requestPermissions(new String[]{BtPrinter.PERMISSION}, 2);
            }
            main.postDelayed(this, 2000);
        }
    };

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (!App.paired(this)) { goSetup(); return; }
        server = App.server(this);
        host = Uri.parse(server).getHost();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        web.setBackgroundColor(Ui.BG);
        root.addView(web, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);
        Ui.fit(this, root);

        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setUserAgentString(ws.getUserAgentString() + " MejaPOSApp/" + BridgeCore.APP_VERSION);
        web.addJavascriptInterface(new Bridge(), "MejaBridge");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (host != null && host.equalsIgnoreCase(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception e) { }
                return true;                           // other sites open in the browser
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (url != null && url.startsWith(server)) lastUrl = url;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showOffline();
            }
        });

        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        }
        App.startService(this);

        if (saved != null && web.restoreState(saved) != null) return;
        web.loadUrl(server + "/till");
    }

    void showOffline() {
        String html = "<html><body style='margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
            + "background:#101418;color:#eef1f5;font-family:sans-serif;text-align:center'><div>"
            + "<b style='font-size:26px;display:block;margin-bottom:10px'>No connection</b>"
            + "<span style='color:#9aa5b4'>Trying again by itself every 5 seconds…</span></div></body></html>";
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
        main.removeCallbacks(retry);                   // one retry timer, however many errors arrive
        main.postDelayed(retry, 5000);
    }

    final Runnable retry = new Runnable() {
        @Override public void run() { if (!gone && web != null) web.loadUrl(lastUrl != null ? lastUrl : server + "/till"); }
    };

    void goSetup() {
        if (gone) return;
        gone = true;
        startActivity(new Intent(this, SetupActivity.class));
        finish();
    }

    /** window.MejaBridge in the till page. Called on a WebView thread: only reads state, no network. */
    class Bridge {
        @JavascriptInterface
        public boolean isApp() { return true; }

        @JavascriptInterface
        public String status() {
            try {
                BridgeCore core = App.core(TillActivity.this);
                return new JSONObject().put("paired", App.paired(TillActivity.this)).put("lastPollOk", core.lastPollOk())
                    .put("lastPollAt", core.lastPollAt()).put("queued", core.queued()).put("lastError", core.lastError()).toString();
            } catch (Exception e) {
                return "{\"paired\":false,\"lastPollOk\":false,\"lastPollAt\":0,\"queued\":0,\"lastError\":\"status not available\"}";
            }
        }

        /** The phone's own voice typing (Google). What was said goes back to window.onHeard in the till page. */
        @JavascriptInterface
        public void listen() {
            main.post(new Runnable() {
                @Override public void run() {
                    if (gone) return;
                    Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                    i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
                    i.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ms-MY");
                    i.putExtra(RecognizerIntent.EXTRA_PROMPT, "Say the order, e.g. teh tarik dua, roti canai satu");
                    i.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 5);
                    try { startActivityForResult(i, HEAR); }
                    catch (Exception e) { Toast.makeText(TillActivity.this, "Voice typing is not on this tablet. Install or turn on the Google app.", Toast.LENGTH_LONG).show(); }
                }
            });
        }

        /** Listens inside the till, with no pop-up: words go to window.onHearing as they are said,
         *  and the finished sentence (with the phone's other guesses) to window.onHeard. */
        @JavascriptInterface
        public void listenLive() {
            main.post(new Runnable() { @Override public void run() { startLive(); } });
        }

        @JavascriptInterface
        public void stopListening() {
            main.post(new Runnable() { @Override public void run() { if (ear != null) ear.stopListening(); } });
        }

        @JavascriptInterface
        public void cancelListening() {
            main.post(new Runnable() { @Override public void run() { endLive(); } });
        }

        @JavascriptInterface
        public void openSettings() {
            main.post(new Runnable() {
                @Override public void run() { if (!gone) startActivity(new Intent(TillActivity.this, StatusActivity.class)); }
            });
        }
    }

    static final int HEAR = 7, MIC = 3;
    SpeechRecognizer ear;

    void tell(String state, String text) {
        if (web == null || gone) return;
        web.evaluateJavascript("window.onHearing && window.onHearing(" + JSONObject.quote(state) + "," + JSONObject.quote(text == null ? "" : text) + ")", null);
    }

    void endLive() {
        if (ear != null) { try { ear.destroy(); } catch (Exception e) { } ear = null; }
    }

    void startLive() {
        if (gone) return;
        if (checkSelfPermission("android.permission.RECORD_AUDIO") != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{"android.permission.RECORD_AUDIO"}, MIC);   // starts again once allowed
            return;
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) { tell("error", "Voice typing is not on this tablet. Install or turn on the Google app."); return; }
        endLive();
        ear = SpeechRecognizer.createSpeechRecognizer(this);
        ear.setRecognitionListener(new RecognitionListener() {
            String first(Bundle b) {
                java.util.ArrayList<String> l = b == null ? null : b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                return l == null || l.isEmpty() ? "" : l.get(0);
            }
            @Override public void onReadyForSpeech(Bundle b) { tell("listening", ""); }
            @Override public void onBeginningOfSpeech() { }
            @Override public void onRmsChanged(float v) { }
            @Override public void onBufferReceived(byte[] b) { }
            @Override public void onEndOfSpeech() { tell("thinking", ""); }
            @Override public void onPartialResults(Bundle b) { String t = first(b); if (t.length() > 0) tell("partial", t); }
            @Override public void onEvent(int i, Bundle b) { }
            @Override public void onError(int code) {
                endLive();
                tell("error", code == SpeechRecognizer.ERROR_NO_MATCH || code == SpeechRecognizer.ERROR_SPEECH_TIMEOUT ? "Did not hear anything. Try again."
                    : code == SpeechRecognizer.ERROR_NETWORK || code == SpeechRecognizer.ERROR_NETWORK_TIMEOUT ? "No internet for voice. Try again."
                    : code == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ? "Allow the microphone for MejaPOS in the tablet's settings."
                    : "Voice did not work (" + code + "). Try again.");
            }
            @Override public void onResults(Bundle b) {
                java.util.ArrayList<String> said = b == null ? null : b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                endLive();
                if (said == null || said.isEmpty()) { tell("error", "Did not hear anything. Try again."); return; }
                tell("done", said.get(0));
                if (web != null) web.evaluateJavascript("window.onHeard && window.onHeard(" + new org.json.JSONArray(said).toString() + ")", null);
            }
        });
        Intent i = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        i.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ms-MY");
        i.putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, getPackageName());
        i.putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true);
        i.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 5);
        // stop soon after the person stops talking
        i.putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 900L);
        i.putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 700L);
        try { ear.startListening(i); } catch (Exception e) { endLive(); tell("error", "Voice did not start. Try again."); }
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] names, int[] results) {
        super.onRequestPermissionsResult(request, names, results);
        if (request != MIC) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) startLive();
        else tell("error", "Allow the microphone for MejaPOS to say the order.");
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != HEAR || result != RESULT_OK || data == null || web == null) return;
        java.util.ArrayList<String> said = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
        if (said == null || said.isEmpty()) return;
        // every guess the phone has, best first: the server uses the one that fits the menu
        web.evaluateJavascript("window.onHeard && window.onHeard(" + new org.json.JSONArray(said).toString() + ")", null);
    }

    @Override
    public void onBackPressed() {
        if (web == null) { moveTaskToBack(true); return; }
        // First the till page itself: close an open window, or go from a bill back to the tables.
        web.evaluateJavascript("(window.tillBack && window.tillBack()) ? 1 : 0", new android.webkit.ValueCallback<String>() {
            @Override public void onReceiveValue(String handled) {
                if ("1".equals(handled) || gone) return;
                if (web.canGoBack()) web.goBack();     // e.g. from the cloud dashboard back to the till
                else moveTaskToBack(true);             // never closes the till by accident
            }
        });
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (web != null) web.saveState(out);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web == null) return;
        web.onResume();
        web.resumeTimers();
        App.startService(this);
        main.removeCallbacks(tick);
        main.post(tick);
    }

    @Override
    protected void onPause() {
        main.removeCallbacks(tick);
        if (ear != null) { endLive(); tell("error", ""); }     // never keeps the microphone in the background
        if (web != null) web.onPause();                // timers are left running: the WebView is shared with nothing else, and the page may show a clock
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        gone = true;
        main.removeCallbacksAndMessages(null);
        endLive();
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
