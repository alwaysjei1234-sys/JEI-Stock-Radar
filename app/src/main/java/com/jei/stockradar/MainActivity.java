package com.jei.stockradar;

import android.Manifest;
import android.app.Activity;
import android.app.Notification;
import android.app.PendingIntent;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.content.pm.PackageManager;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebResourceRequest;
import android.widget.Toast;

import androidx.work.Constraints;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.NetworkType;
import androidx.work.PeriodicWorkRequest;
import androidx.work.WorkManager;

import java.util.concurrent.TimeUnit;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.ArrayList;
import java.util.List;
import java.text.SimpleDateFormat;
import java.util.Locale;
import java.util.Date;
import java.util.TimeZone;
import java.util.concurrent.atomic.AtomicBoolean;

public class MainActivity extends Activity {
    private static final String REMOTE_UI = "https://jei-stock-radar.vercel.app/remote/index.html";
    private static final String SYSTEM_JSON = "https://jei-stock-radar.vercel.app/remote/system.json";
    private static final String UPDATE_JSON = "https://jei-stock-radar.vercel.app/remote/update.json";
    private static final String DAILY_JSON = "https://jei-stock-radar.vercel.app/remote/daily_prices.json";
    private static final String PERFORMANCE_JSON = "https://jei-stock-radar.vercel.app/remote/strategy_performance.json";
    private static final String CASH_UI = "https://jei-stock-radar.vercel.app/remote/cash.html";
    private static final String PAPER_UI = "https://jei-stock-radar.vercel.app/remote/paper.html";
    private static final String PREFS = "jei_private";

    private WebView webView;
    private final ExecutorService io = Executors.newFixedThreadPool(3);
    private final RequestGate staticRequests = new RequestGate();
    private final AtomicBoolean marketScanRunning = new AtomicBoolean(false);
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        setupNotifications();
        scheduleRiskWorker();
        handleImportIntent(getIntent(), false);
        webView = new WebView(this);
        setContentView(webView);

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowFileAccessFromFileURLs(false);
        s.setAllowUniversalAccessFromFileURLs(false);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) s.setSafeBrowsingEnabled(true);
        s.setAllowContentAccess(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setUserAgentString(s.getUserAgentString() + " JEI-Stock-Radar/" + BuildConfig.VERSION_NAME);

        webView.setWebChromeClient(new WebChromeClient());
        webView.setWebViewClient(new WebViewClient() {
            private boolean bootstrapped = false;
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (!request.isForMainFrame()) return false;
                Uri uri = request.getUrl();
                String scheme = uri.getScheme();
                String host = uri.getHost();
                boolean localAsset = "file".equalsIgnoreCase(scheme) && "android_asset".equals(uri.getPathSegments().isEmpty() ? "" : uri.getPathSegments().get(0));
                boolean trustedRemote = "https".equalsIgnoreCase(scheme) && "jei-stock-radar.vercel.app".equalsIgnoreCase(host);
                if (trustedRemote) {
                    String path = uri.getPath();
                    if ("/remote/cash.html".equals(path)) { loadRemotePage(CASH_UI, true); return true; }
                    if ("/remote/paper.html".equals(path)) { loadRemotePage(PAPER_UI, true); return true; }
                    if ("/remote/index.html".equals(path)) { refreshRemoteUI(true); return true; }
                }
                if (localAsset || trustedRemote) return false;
                try {
                    if ("https".equalsIgnoreCase(scheme) || "http".equalsIgnoreCase(scheme)) {
                        startActivity(new Intent(Intent.ACTION_VIEW, uri));
                    }
                } catch (Exception ignored) { }
                return true;
            }
            @Override public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                if (!bootstrapped && url != null && url.startsWith("file:///android_asset/")) {
                    bootstrapped = true;
                    if (isOnline()) refreshRemoteUI(false);
                }
            }
        });
        webView.addJavascriptInterface(new NativeBridge(), "JEINative");

        webView.loadUrl("file:///android_asset/index.html");
    }

    private boolean handleImportIntent(Intent intent, boolean notifyUi) {
        try {
            if (intent == null) return false;
            Uri data = intent.getData();
            if (data == null || !"jeistock".equalsIgnoreCase(data.getScheme())
                    || !"import".equalsIgnoreCase(data.getHost())) return false;
            String encoded = data.getQueryParameter("data");
            if (encoded == null || encoded.length() < 8) return false;
            byte[] raw = Base64.decode(encoded, Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING);
            JSONArray src = new JSONArray(new String(raw, StandardCharsets.UTF_8));
            JSONArray clean = new JSONArray();
            for (int i = 0; i < src.length(); i++) {
                JSONObject x = src.optJSONObject(i);
                if (x == null) continue;
                String code = x.optString("code", "").trim();
                String name = x.optString("name", code).trim();
                double cost = x.optDouble("cost", 0);
                long shares = x.optLong("shares", 0);
                if (!code.matches("[0-9A-Za-z]{2,8}") || cost <= 0 || shares <= 0) continue;
                JSONObject y = new JSONObject();
                y.put("code", code);
                y.put("name", name.isEmpty() ? code : name);
                y.put("cost", cost);
                y.put("shares", shares);
                clean.put(y);
            }
            if (clean.length() == 0) return false;
            prefs.edit().putString("holdings", clean.toString()).apply();
            if (notifyUi && webView != null) {
                runOnUiThread(() -> webView.evaluateJavascript(
                        "loadHoldings();refreshMarket();go('hold');toast('持股已匯入');", null));
            }
            runOnUiThread(() -> Toast.makeText(this,
                    "已匯入 " + clean.length() + " 檔持股", Toast.LENGTH_SHORT).show());
            return true;
        } catch (Exception e) {
            runOnUiThread(() -> Toast.makeText(this,
                    "持股匯入失敗", Toast.LENGTH_SHORT).show());
            return false;
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleImportIntent(intent, true);
    }

    private void setupNotifications() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationManager nm = (NotificationManager)getSystemService(Context.NOTIFICATION_SERVICE);
            NotificationChannel risk = new NotificationChannel(
                    "jei_risk", "JEI 大逃殺與持股風險", NotificationManager.IMPORTANCE_HIGH);
            risk.setDescription("市場風險、急跌與重要持股警示");
            nm.createNotificationChannel(risk);
            NotificationChannel sys = new NotificationChannel(
                    "jei_system", "JEI 系統更新", NotificationManager.IMPORTANCE_DEFAULT);
            sys.setDescription("APP 新版本與系統更新通知");
            nm.createNotificationChannel(sys);
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 9103);
        }
    }

    private String testRiskNotification() {
        // Explicit manual diagnostic: never invent a market alert or send any LINE message.
        try {
            if (Build.VERSION.SDK_INT >= 33 &&
                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                return "尚未允許 Android 通知；請到手機設定開啟 JEI 通知權限";
            NotificationManager nm = (NotificationManager)getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null || !nm.areNotificationsEnabled())
                return "Android 系統通知已關閉；請到手機設定允許 JEI 通知";
            if (Build.VERSION.SDK_INT >= 26) {
                NotificationChannel channel = nm.getNotificationChannel("jei_risk");
                if (channel == null || channel.getImportance() == NotificationManager.IMPORTANCE_NONE)
                    return "JEI 風險通知頻道未開啟；請到手機設定開啟";
            }
            Intent launch = new Intent(this, MainActivity.class);
            launch.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            PendingIntent pi = PendingIntent.getActivity(this, 7399, launch,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            String title = "🔔 JEI Android 通知測試";
            String detail = "這是你手動觸發的測試，不是行情異動，也不會發送 LINE 或下單。";
            Notification notification = new Notification.Builder(this, "jei_risk")
                    .setSmallIcon(R.drawable.ic_launcher)
                    .setContentTitle(title)
                    .setContentText(detail)
                    .setStyle(new Notification.BigTextStyle().bigText(detail))
                    .setContentIntent(pi)
                    .setAutoCancel(true)
                    .build();
            nm.notify(7399, notification);
            // Keep a clearly labelled local record, independent from live market alerts.
            JSONArray prior = new JSONArray(prefs.getString("bg_alert_events", "[]"));
            JSONArray history = new JSONArray();
            for (int i = Math.max(0, prior.length() - 39); i < prior.length(); i++)
                history.put(prior.opt(i));
            SimpleDateFormat clock = new SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US);
            clock.setTimeZone(TimeZone.getTimeZone("Asia/Taipei"));
            JSONObject entry = new JSONObject();
            entry.put("at", clock.format(new Date()));
            entry.put("type", "test");
            entry.put("title", title);
            entry.put("detail", detail);
            history.put(entry);
            prefs.edit().putString("bg_alert_events", history.toString()).apply();
            return "已要求 Android 顯示測試通知，請查看手機通知欄";
        } catch (Exception e) {
            return "Android 通知測試失敗，請確認 APP 通知權限與系統設定";
        }
    }

    private void scheduleRiskWorker() {
        Constraints c = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();
        PeriodicWorkRequest req = new PeriodicWorkRequest.Builder(
                RiskWorker.class, 15, TimeUnit.MINUTES)
                .setConstraints(c)
                .build();
        WorkManager.getInstance(this).enqueueUniquePeriodicWork(
                "JEI_RISK_WATCH",
                ExistingPeriodicWorkPolicy.KEEP,
                req);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }

    private boolean isOnline() {
        try {
            ConnectivityManager cm = (ConnectivityManager)getSystemService(Context.CONNECTIVITY_SERVICE);
            Network n = cm.getActiveNetwork();
            if (n == null) return false;
            NetworkCapabilities c = cm.getNetworkCapabilities(n);
            return c != null && (c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    || c.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)
                    || c.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET));
        } catch (Exception e) {
            return false;
        }
    }

    private String httpGet(String url) throws Exception {
        HttpURLConnection c = (HttpURLConnection)new URL(url).openConnection();
        try {
            c.setConnectTimeout(9000);
            c.setReadTimeout(12000);
            c.setRequestMethod("GET");
            c.setRequestProperty("User-Agent", "Mozilla/5.0 JEIStockRadar/3.5");
            c.setRequestProperty("Accept", "application/json,text/html,*/*");
            c.setRequestProperty("Cache-Control", "no-cache");
            int status = c.getResponseCode();
            if (status < 200 || status >= 300) throw new java.io.IOException("HTTP " + status);
            try (InputStream in = c.getInputStream()) {
                return readStaticBody(c, in, 12000, 16 * 1024 * 1024);
            }
        } finally {
            c.disconnect();
        }
    }

    private String readStaticBody(HttpURLConnection connection, InputStream input,
                                  int budgetMillis, int maxBytes) throws java.io.IOException {
        // Socket readTimeout alone is an idle timeout. A continuously trickling
        // body (especially without a newline) must still release the worker
        // and allow getRemoteStatic to try its repository fallback.
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(budgetMillis);
        java.io.ByteArrayOutputStream body = new java.io.ByteArrayOutputStream();
        byte[] chunk = new byte[8192];
        while (true) {
            long remaining = deadline - System.nanoTime();
            if (remaining <= 0) throw new java.net.SocketTimeoutException("Static body read budget exceeded");
            connection.setReadTimeout((int)Math.max(1, (remaining + 999999L) / 1000000L));
            int count = input.read(chunk);
            if (System.nanoTime() >= deadline)
                throw new java.net.SocketTimeoutException("Static body read budget exceeded");
            if (count < 0) break;
            if (count > maxBytes - body.size()) throw new java.io.IOException("Static body size limit exceeded");
            body.write(chunk, 0, count);
        }
        return new String(body.toByteArray(), StandardCharsets.UTF_8);
    }

    // The repository fallback carries only public UI, market data and version metadata.
    private boolean validStatic(String sourceUrl, String content) {
        if (content == null || content.length() < 10) return false;
        try {
            if (REMOTE_UI.equals(sourceUrl))
                return content.contains("JEI_REMOTE_UI_V2") || content.contains("JEI_REMOTE_UI_V3");
            if (CASH_UI.equals(sourceUrl))
                return content.contains("<title>JEI 現股模擬交易</title>");
            if (PAPER_UI.equals(sourceUrl))
                return content.contains("<title>JEI 當沖模擬交易</title>");
            JSONObject j = new JSONObject(content);
            if (SYSTEM_JSON.equals(sourceUrl)) {
                // Reject bad clocks before source selection, so a WebView rejection
                // cannot strand a valid repository backup behind an HTTP200 primary.
                Object day = j.opt("data_date");
                Object updatedAt = j.opt("updated_at");
                JSONObject market = j.optJSONObject("market");
                Object mode = market == null ? null : market.opt("mode");
                if (!(mode instanceof String && !((String) mode).trim().isEmpty()
                        && day instanceof String && ((String) day).matches("[0-9]{4}-[0-9]{2}-[0-9]{2}")
                        && (!market.has("market_data_as_of") || day.equals(market.opt("market_data_as_of")))
                        && updatedAt instanceof String
                        && ((String) updatedAt).matches("[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
                        && ((String) updatedAt).substring(0, 10).equals(day))) return false;
                SimpleDateFormat clock = new SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US);
                clock.setTimeZone(TimeZone.getTimeZone("Asia/Taipei"));
                clock.setLenient(false);
                Date checked = clock.parse((String) updatedAt);
                return checked != null && clock.format(checked).equals(updatedAt)
                        && checked.getTime() <= System.currentTimeMillis() + 120000L;
            }
            if (UPDATE_JSON.equals(sourceUrl)) {
                Object version = j.opt("versionCode");
                Object url = j.opt("url");
                return (version instanceof Integer || version instanceof Long)
                        && ((Number) version).longValue() > 0
                        && ((Number) version).longValue() <= Integer.MAX_VALUE
                        && "https://github.com/alwaysjei1234-sys/JEI-Stock-Radar/releases/download/jei-latest/JEI_Stock_Radar_V3.apk".equals(url);
            }
            if (DAILY_JSON.equals(sourceUrl))
                return j.optInt("schema", 0) == 1
                        && "official_daily_close".equals(j.optString("kind", ""))
                        && j.optJSONObject("days") != null;
            if (PERFORMANCE_JSON.equals(sourceUrl))
                return j.optInt("schema", 0) == 1
                        && "official_daily_close_paper_observation".equals(j.optString("mode", ""))
                        && j.optJSONObject("strategies") != null;
        } catch (Exception ignored) { }
        return false;
    }

    private long publicationMillis(String content, boolean closeOnly) {
        try {
            JSONObject feed = new JSONObject(content);
            JSONObject market = feed.optJSONObject("market");
            Object mode = market == null ? null : market.opt("mode");
            if (closeOnly && !"今日收盤".equals(mode) && !"最近收盤".equals(mode)) return -1;
            Object value = feed.opt("updated_at");
            if (!(value instanceof String)) return -1;
            SimpleDateFormat clock = new SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US);
            clock.setTimeZone(TimeZone.getTimeZone("Asia/Taipei"));
            clock.setLenient(false);
            Date stamp = clock.parse((String)value);
            return stamp != null && clock.format(stamp).equals(value) ? stamp.getTime() : -1;
        } catch (Exception ignored) { return -1; }
    }

    private String getRemoteStatic(String primaryUrl) throws Exception {
        if (!primaryUrl.equals(REMOTE_UI) && !primaryUrl.equals(SYSTEM_JSON)
                && !primaryUrl.equals(UPDATE_JSON) && !primaryUrl.equals(DAILY_JSON)
                && !primaryUrl.equals(PERFORMANCE_JSON) && !primaryUrl.equals(CASH_UI) && !primaryUrl.equals(PAPER_UI))
            throw new IllegalArgumentException("not a static JEI resource");
        String query = "?ts=" + System.currentTimeMillis();
        try {
            String result = httpGet(primaryUrl + query);
            if (!validStatic(primaryUrl, result)) throw new Exception("Vercel returned non-JEI content");
            // A cold WebView has no displayed clock to expose a stale deployment.
            // Probe old close publications, without expiring valid close prices.
            if (SYSTEM_JSON.equals(primaryUrl)) {
                long primaryClock = publicationMillis(result, true);
                if (primaryClock >= 0 && System.currentTimeMillis() - primaryClock > 3600000L) {
                    try {
                        String backup = httpGet("https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/system.json" + query);
                        if (validStatic(primaryUrl, backup) && publicationMillis(backup, false) > primaryClock)
                            return backup;
                    } catch (Exception unavailable) { /* Retain the validated primary close. */ }
                }
            }
            return result;
        } catch (Exception primaryFailure) {
            String fileName = primaryUrl.substring(primaryUrl.lastIndexOf('/') + 1);
            String result = httpGet("https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/"
                    + fileName + query);
            if (!validStatic(primaryUrl, result)) throw new Exception("GitHub fallback returned non-JEI content");
            return result;
        }
    }

    private String httpPostJson(String url, String body, String token) throws Exception {
        Uri u = Uri.parse(url);
        if (!"https".equalsIgnoreCase(u.getScheme())) throw new Exception("AI endpoint 必須使用 HTTPS");
        HttpURLConnection c = (HttpURLConnection)new URL(url).openConnection();
        c.setConnectTimeout(12000);
        c.setReadTimeout(65000);
        c.setRequestMethod("POST");
        c.setDoOutput(true);
        c.setRequestProperty("User-Agent", "Mozilla/5.0 JEIStockRadar/3.7.1");
        c.setRequestProperty("Accept", "application/json");
        c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
        if (token != null && !token.trim().isEmpty()) c.setRequestProperty("X-JEI-Token", token.trim());
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        try (java.io.OutputStream os = c.getOutputStream()) { os.write(bytes); }
        int status = c.getResponseCode();
        InputStream in = status >= 200 && status < 300 ? c.getInputStream() : c.getErrorStream();
        if (in == null) throw new Exception("HTTP " + status);
        BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = r.readLine()) != null) sb.append(line).append('\n');
        r.close();
        if (status < 200 || status >= 300) throw new Exception("HTTP " + status + ": " + sb);
        return sb.toString();
    }

    private void consultAI(String url, String payload, String token) {
        io.execute(() -> {
            try {
                if (url == null || url.trim().isEmpty()) throw new Exception("尚未設定 AI 雲端網址");
                if (payload == null || payload.length() > 180000) throw new Exception("AI 請求內容過大");
                jsCall("onAIConsultResult", httpPostJson(url.trim(), payload, token));
            } catch (Exception e) {
                jsCall("onAIConsultError", e.getMessage() == null ? "AI 會診連線失敗" : e.getMessage());
            }
        });
    }

    private void loadRemotePage(String pageUrl, boolean userTriggered) {
        io.execute(() -> {
            try {
                String html = getRemoteStatic(pageUrl);
                if (REMOTE_UI.equals(pageUrl)) {
                    File f = new File(getFilesDir(), "jei_remote_index.html");
                    try (FileOutputStream o = new FileOutputStream(f)) {
                        o.write(html.getBytes(StandardCharsets.UTF_8));
                    }
                }
                runOnUiThread(() -> webView.loadDataWithBaseURL(
                        "https://jei-stock-radar.vercel.app/remote/",
                        html, "text/html", "UTF-8", null));
            } catch (Exception e) {
                if (userTriggered) runOnUiThread(() ->
                        Toast.makeText(this, "頁面連線失敗，保留目前畫面", Toast.LENGTH_SHORT).show());
            }
        });
    }

    private void refreshRemoteUI(boolean userTriggered) {
        loadRemotePage(REMOTE_UI, userTriggered);
    }

    private void fetchStaticJson(String kind) {
        final String sourceUrl;
        if ("system".equals(kind)) sourceUrl = SYSTEM_JSON;
        else if ("daily".equals(kind)) sourceUrl = DAILY_JSON;
        else if ("performance".equals(kind)) sourceUrl = PERFORMANCE_JSON;
        else return;
        staticRequests.execute(io, "static:" + kind, () -> {
            try {
                jsStatic("onData", kind, getRemoteStatic(sourceUrl));
            } catch (Exception e) {
                jsStatic("onError", kind, e.getMessage() == null ? "連線失敗" : e.getMessage());
            }
        });
    }

    private void jsStatic(String callback, String kind, String payload) {
        String script = "window.JEI_STATIC && window.JEI_STATIC." + callback
                + "(" + JSONObject.quote(kind) + "," + JSONObject.quote(payload) + ");";
        runOnUiThread(() -> webView.evaluateJavascript(script, null));
    }

    private void jsCall(String function, String payload) {
        final String script = "window.JEI_NATIVE && window.JEI_NATIVE." + function + "(" + JSONObject.quote(payload) + ");";
        runOnUiThread(() -> webView.evaluateJavascript(script, null));
    }

    private void fetchSystem() {
        staticRequests.execute(io, "system", () -> {
            try {
                jsCall("onSystemData", getRemoteStatic(SYSTEM_JSON));
            } catch (Exception e) {
                jsCall("onSystemError", e.getMessage() == null ? "系統資料更新失敗" : e.getMessage());
            }
        });
    }

    private void checkUpdate() {
        staticRequests.execute(io, "update", () -> {
            try {
                jsCall("onUpdateManifest", getRemoteStatic(UPDATE_JSON));
            } catch (Exception e) {
                jsCall("onUpdateError", e.getMessage() == null ? "版本檢查失敗" : e.getMessage());
            }
        });
    }

    private void fetchMarket(String jsonCodes) {
        if (!marketScanRunning.compareAndSet(false, true)) return;
        io.execute(() -> {
            try {
                JSONArray a = new JSONArray(jsonCodes);
                List<String> codes = new ArrayList<>();
                for (int i = 0; i < a.length(); i++) {
                    String code = a.optString(i, "").trim();
                    if (code.matches("[0-9A-Za-z]{2,8}") && !codes.contains(code)) codes.add(code);
                }
                JSONArray merged = new JSONArray();
                int okBatches = 0;
                // Keep MIS URLs short and gentle. Each stock is queried on both TWSE/TPEX
                // because the UI's candidate universe may mix markets.
                for (int start = 0; start < codes.size(); start += 18) {
                    StringBuilder q = new StringBuilder();
                    int end = Math.min(codes.size(), start + 18);
                    for (int i = start; i < end; i++) {
                        String code = codes.get(i);
                        if (q.length() > 0) q.append('|');
                        q.append("tse_").append(code).append(".tw|otc_").append(code).append(".tw");
                    }
                    try {
                        String url = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch="
                                + q + "&json=1&delay=0&_=" + System.currentTimeMillis();
                        JSONObject part = new JSONObject(httpGet(url));
                        JSONArray rows = MisResponse.rows(part);
                        if (rows != null) {
                            JSONArray batchClean = new JSONArray();
                            for (int k = 0; k < rows.length(); k++) {
                                JSONObject row = rows.optJSONObject(k);
                                if (row != null && row.optString("c", "").length() > 0) {
                                    merged.put(row);
                                    batchClean.put(row);
                                }
                            }
                            okBatches++;
                            if (batchClean.length() > 0) {
                                JSONObject progress = new JSONObject();
                                progress.put("msgArray", batchClean);
                                progress.put("jeiRequested", codes.size());
                                progress.put("jeiReceivedTotal", merged.length());
                                progress.put("jeiDone", end >= codes.size());
                                progress.put("jeiAt", System.currentTimeMillis());
                                jsCall("onMarketBatch", progress.toString());
                            }
                        }
                        if (end < codes.size()) Thread.sleep(90);
                    } catch (Exception ignored) { }
                }
                if (okBatches == 0 || merged.length() == 0) throw new Exception("MIS batches returned no quotes");
                JSONObject out = new JSONObject();
                out.put("msgArray", merged);
                out.put("jeiRequested", codes.size());
                out.put("jeiReceived", merged.length());
                out.put("jeiBatches", okBatches);
                out.put("jeiAt", System.currentTimeMillis());
                jsCall("onMarketData", out.toString());
            } catch (Exception e) {
                jsCall("onMarketError", e.getMessage() == null ? "行情連線失敗" : e.getMessage());
            } finally {
                marketScanRunning.set(false);
            }
        });
    }

    public class NativeBridge {
        // Shared by the packaged file UI and the downloaded HTTPS UI.
        @JavascriptInterface public String loadCloseSnapshot() {
            return prefs.getString("public_close_snapshot_v1", "");
        }
        @JavascriptInterface public void saveCloseSnapshot(String raw) {
            if (raw == null || raw.length() > 2000000 || !validStatic(SYSTEM_JSON, raw)) return;
            try {
                JSONObject snapshot = new JSONObject(raw);
                snapshot.remove("holdings");
                prefs.edit().putString("public_close_snapshot_v1", snapshot.toString()).apply();
            } catch (Exception ignored) { }
        }
        @JavascriptInterface public String getAppVersion() { return BuildConfig.VERSION_NAME; }
        @JavascriptInterface public int getAppVersionCode() { return BuildConfig.VERSION_CODE; }
        @JavascriptInterface public boolean isOnline() { return MainActivity.this.isOnline(); }
        @JavascriptInterface public void refreshRemoteUI() { MainActivity.this.refreshRemoteUI(true); }
        @JavascriptInterface public void refreshSystem() { MainActivity.this.fetchSystem(); }
        @JavascriptInterface public void fetchStaticJson(String kind) { MainActivity.this.fetchStaticJson(kind); }
        @JavascriptInterface public void checkForUpdates() { MainActivity.this.checkUpdate(); }
        @JavascriptInterface public void refreshMarketData(String codesJson) { MainActivity.this.fetchMarket(codesJson); }
        @JavascriptInterface public void consultAI(String url, String payload, String token) {
            MainActivity.this.consultAI(url, payload, token);
        }
        @JavascriptInterface public void saveHoldings(String json) {
            prefs.edit().putString("holdings", json).apply();
        }
        @JavascriptInterface public String loadHoldings() {
            return prefs.getString("holdings", "");
        }
        @JavascriptInterface public String testRiskNotification() { return MainActivity.this.testRiskNotification(); }
        @JavascriptInterface public String loadRiskEvents() {
            return prefs.getString("bg_alert_events", "[]");
        }
        @JavascriptInterface public boolean getRiskNotificationEnabled() {
            return prefs.getBoolean("bg_risk_enabled", true);
        }
        @JavascriptInterface public void setRiskNotificationEnabled(boolean enabled) {
            prefs.edit().putBoolean("bg_risk_enabled", enabled).apply();
        }
        @JavascriptInterface public void saveSetting(String key, String value) {
            if (key != null && key.matches("[a-zA-Z0-9_]{1,32}"))
                prefs.edit().putString("s_" + key, value).apply();
        }
        @JavascriptInterface public String loadSetting(String key) {
            return prefs.getString("s_" + key, "");
        }
        @JavascriptInterface public void openUrl(String url) {
            try {
                Uri u = Uri.parse(url);
                if (!"https".equalsIgnoreCase(u.getScheme())) return;
                startActivity(new Intent(Intent.ACTION_VIEW, u));
            } catch (Exception ignored) { }
        }
    }
}
