package com.mydsoftware.divarwebviewprobe;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.CookieManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebResourceRequest;
import android.widget.LinearLayout;
import android.widget.TextView;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final String ORIGIN = "https://myd-probe.local/";
    private static final String COOKIE = "myd_probe=webview_cookie_v1";
    private static final String API_URL = "http://127.0.0.1:8765/health";
    private WebView webView;
    private TextView status;
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final JSONObject report = new JSONObject();
    private volatile boolean domClickVerified;
    private volatile boolean cookiePersistedFromPreviousRun;
    private volatile boolean localApiReachable;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        webView = new WebView(this);
        status = new TextView(this);
        status.setPadding(20, 16, 20, 16);
        status.setText("در حال اجرای آزمون WebView…\nبرای آزمون Cookie، برنامه را ببندید و دوباره باز کنید.");
        root.addView(webView, new LinearLayout.LayoutParams(-1, 0, 1));
        root.addView(status, new LinearLayout.LayoutParams(-1, -2));
        setContentView(root);
        configureWebView();
        inspectCookie();
        checkLocalApi();
        webView.loadDataWithBaseURL(ORIGIN, html(), "text/html", "UTF-8", null);
    }

    private void configureWebView() {
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        s.setSupportMultipleWindows(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        if (android.os.Build.VERSION.SDK_INT >= 26) s.setSafeBrowsingEnabled(true);
        webView.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String host = r.getUrl().getHost();
                return host == null || !host.equals("myd-probe.local");
            }
            @Override public void onPageFinished(WebView v, String url) {
                if (!url.startsWith(ORIGIN)) return;
                v.evaluateJavascript(
                    "document.getElementById('probe-button').click();"
                    + "document.body.dataset.clicked === 'true' ? 'DOM_CLICK_OK' : 'DOM_CLICK_FAIL';",
                    value -> {
                        domClickVerified = value != null && value.contains("DOM_CLICK_OK");
                        saveReport();
                        updateStatus();
                    });
            }
        });
        // No addJavascriptInterface: page scripts receive no Java bridge.
    }

    private void inspectCookie() {
        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        String old = cm.getCookie(ORIGIN);
        cookiePersistedFromPreviousRun = old != null && old.contains(COOKIE);
        if (!cookiePersistedFromPreviousRun) {
            cm.setCookie(ORIGIN, COOKIE + "; Path=/; Secure; SameSite=Lax", accepted -> {
                cm.flush();
                saveReport();
                updateStatus();
            });
        } else saveReport();
    }

    private void checkLocalApi() {
        io.execute(() -> {
            HttpURLConnection c = null;
            String body = "";
            try {
                c = (HttpURLConnection) new URL(API_URL).openConnection();
                c.setRequestMethod("GET");
                c.setConnectTimeout(2500);
                c.setReadTimeout(2500);
                int code = c.getResponseCode();
                BufferedReader r = new BufferedReader(new InputStreamReader(
                    code >= 200 && code < 400 ? c.getInputStream() : c.getErrorStream(),
                    StandardCharsets.UTF_8));
                StringBuilder b = new StringBuilder();
                String line;
                while ((line = r.readLine()) != null) b.append(line);
                r.close();
                body = b.toString();
                localApiReachable = code == 200 && body.contains("\\"ok\\":true");
            } catch (Exception e) {
                localApiReachable = false;
                body = e.getClass().getSimpleName() + ": " + e.getMessage();
            } finally { if (c != null) c.disconnect(); }
            final String result = body;
            runOnUiThread(() -> {
                try { report.put("local_api_response", result); } catch (Exception ignored) {}
                saveReport();
                updateStatus();
            });
        });
    }

    private String html() {
        return "<!doctype html><html lang='fa' dir='rtl'><meta charset='utf-8'>"
            + "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            + "<title>MYD WebView Probe</title>"
            + "<style>body{font-family:sans-serif;padding:24px;background:#f5f5f5}"
            + "button{padding:14px;font-size:16px}pre{white-space:pre-wrap}</style>"
            + "<h2>آزمون Android WebView</h2>"
            + "<p>صفحه محلی آزمایشی؛ هیچ سایت خارجی باز نمی‌شود.</p>"
            + "<button id='probe-button'>اجرای کلیک DOM</button>"
            + "<pre id='dom-result'>در انتظار کلیک…</pre>"
            + "<script>document.getElementById('probe-button').addEventListener('click',()=>{"
            + "document.body.dataset.clicked='true';"
            + "document.getElementById('dom-result').textContent='DOM_CLICK_OK';});</script>"
            + "</html>";
    }

    private synchronized void saveReport() {
        try {
            report.put("schema_version", 1);
            report.put("platform", "android_webview");
            report.put("dom_click_verified", domClickVerified);
            report.put("cookie_persisted_from_previous_run", cookiePersistedFromPreviousRun);
            report.put("local_api_reachable", localApiReachable);
            report.put("javascript_interface_exposed", false);
            report.put("webview_origin", ORIGIN);
            report.put("local_api_url", API_URL);
            report.put("android_sdk", android.os.Build.VERSION.SDK_INT);
            report.put("device_abi", android.os.Build.SUPPORTED_ABIS.length > 0
                ? android.os.Build.SUPPORTED_ABIS[0] : "unknown");
            try (FileOutputStream out = openFileOutput("android-webview-probe.json", MODE_PRIVATE)) {
                out.write(report.toString(2).getBytes(StandardCharsets.UTF_8));
            }
        } catch (Exception ignored) {}
    }

    private void updateStatus() {
        if (status == null) return;
        status.setText("DOM click: " + (domClickVerified ? "PASS" : "در انتظار")
            + "\nCookie از اجرای قبلی: "
            + (cookiePersistedFromPreviousRun ? "PASS" : "هنوز تأیید نشده؛ برنامه را دوباره اجرا کنید")
            + "\nTermux local API: " + (localApiReachable ? "PASS" : "در دسترس نیست؛ سرور Termux را اجرا کنید")
            + "\nگزارش JSON در حافظه خصوصی برنامه ذخیره شد.");
    }

    @Override protected void onDestroy() {
        if (webView != null) { webView.stopLoading(); webView.destroy(); }
        io.shutdownNow();
        super.onDestroy();
    }
}