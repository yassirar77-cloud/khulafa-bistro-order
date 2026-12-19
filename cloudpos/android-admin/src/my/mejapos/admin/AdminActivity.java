package my.mejapos.admin;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.print.PrintAttributes;
import android.print.PrintManager;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

/** The owner's cloud dashboard as an app: sales, menu, staff, printers, tables. Sign-in is remembered. */
public class AdminActivity extends Activity {
    static final String SERVER = "https://mejapos.onrender.com";
    static final String APP_VERSION = "1.0";
    static final int FILE = 5, BG = Color.parseColor("#f3f5f4");

    WebView web;
    String host, lastUrl;
    boolean gone = false;
    ValueCallback<Uri[]> picking;
    final Handler main = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        host = Uri.parse(SERVER).getHost();
        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        web.setBackgroundColor(BG);
        root.addView(web, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);
        fit(root);

        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);                  // keeps the owner signed in
        ws.setUserAgentString(ws.getUserAgentString() + " MejaPOSAdmin/" + APP_VERSION);
        web.addJavascriptInterface(new Bridge(), "MejaAdmin");
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (picking != null) picking.onReceiveValue(null);
                picking = cb;
                try { startActivityForResult(params.createIntent(), FILE); }
                catch (Exception e) { picking = null; cb.onReceiveValue(null); }
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                Uri u = req.getUrl();
                String path = u.getPath() == null ? "" : u.getPath();
                boolean file = path.startsWith("/download/");                 // the app files open in the browser, which can save them
                if (host.equalsIgnoreCase(u.getHost()) && !file) return false;
                outside(u);
                return true;
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (url != null && url.startsWith(SERVER)) lastUrl = url;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showOffline();
            }
        });
        web.setDownloadListener(new DownloadListener() {
            @Override public void onDownloadStart(String url, String agent, String disposition, String mime, long length) {
                if (url != null && url.startsWith("http")) outside(Uri.parse(url));
            }
        });

        if (saved != null && web.restoreState(saved) != null) return;
        web.loadUrl(SERVER + "/");
    }

    void outside(Uri u) {
        try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (Exception e) { }
    }

    /** Keeps the page clear of the status bar, navigation bar, camera cut-out and keyboard. */
    void fit(View root) {
        root.setBackgroundColor(BG);
        if (Build.VERSION.SDK_INT < 35) {
            getWindow().setStatusBarColor(Color.parseColor("#0c2b28"));
            getWindow().setNavigationBarColor(BG);
        }
        root.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
            @Override public WindowInsets onApplyWindowInsets(View v, WindowInsets in) {
                if (Build.VERSION.SDK_INT >= 30) {
                    android.graphics.Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                    v.setPadding(i.left, i.top, i.right, i.bottom);
                } else {
                    v.setPadding(in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(), in.getSystemWindowInsetBottom());
                }
                return in;
            }
        });
    }

    void showOffline() {
        String html = "<html><body style='margin:0;height:100vh;display:flex;align-items:center;justify-content:center;"
            + "background:#f3f5f4;color:#12201e;font-family:sans-serif;text-align:center'><div>"
            + "<b style='font-size:26px;display:block;margin-bottom:10px'>No connection</b>"
            + "<span style='color:#5b6b68'>Trying again by itself every 5 seconds…</span></div></body></html>";
        web.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
        main.removeCallbacks(retry);
        main.postDelayed(retry, 5000);
    }

    final Runnable retry = new Runnable() {
        @Override public void run() { if (!gone && web != null) web.loadUrl(lastUrl != null ? lastUrl : SERVER + "/"); }
    };

    /** window.MejaAdmin in the dashboard page. */
    class Bridge {
        @JavascriptInterface
        public boolean isApp() { return true; }

        /** Prints what is on the screen (a report, a table's QR code) with the phone's own print service. */
        @JavascriptInterface
        public void print() {
            main.post(new Runnable() {
                @Override public void run() {
                    if (gone || web == null) return;
                    PrintManager pm = (PrintManager) getSystemService(Context.PRINT_SERVICE);
                    if (pm != null) pm.print("MejaPOS", web.createPrintDocumentAdapter("MejaPOS"), new PrintAttributes.Builder().build());
                }
            });
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != FILE || picking == null) return;
        picking.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
        picking = null;
    }

    @Override
    public void onBackPressed() {
        if (web == null) { moveTaskToBack(true); return; }
        // First the page itself: close an open window, or go back to the dashboard's first page.
        web.evaluateJavascript("(window.dashBack && window.dashBack()) ? 1 : 0", new ValueCallback<String>() {
            @Override public void onReceiveValue(String handled) {
                if ("1".equals(handled) || gone) return;
                if (web.canGoBack()) web.goBack();
                else moveTaskToBack(true);
            }
        });
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (web != null) web.saveState(out);
    }

    @Override
    protected void onResume() { super.onResume(); if (web != null) web.onResume(); }

    @Override
    protected void onPause() { if (web != null) web.onPause(); super.onPause(); }

    @Override
    protected void onDestroy() {
        gone = true;
        main.removeCallbacksAndMessages(null);
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
