package com.jei.stockradar;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;

import androidx.work.Worker;
import androidx.work.WorkerParameters;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Calendar;
import java.util.TimeZone;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.Locale;

public class RiskWorker extends Worker {
    private static final String SYSTEM_JSON =
            "https://jei-stock-radar.vercel.app/remote/system.json";
    private static final String UPDATE_JSON =
            "https://jei-stock-radar.vercel.app/remote/update.json";
    // Same source freshness limit as LINE; five-minute market refreshes
    // get one cycle of jitter, not a 35-minute alert window.
    private static final long MAX_LIVE_LAG_MILLIS = 10L * 60L * 1000L;

    public RiskWorker(Context context, WorkerParameters params) {
        super(context, params);
    }

    @Override
    public Result doWork() {
        ensureChannels();
        try {
            JSONObject root = new JSONObject(getStaticFeed(SYSTEM_JSON));
            long now = System.currentTimeMillis();
            SharedPreferences prefs = getApplicationContext().getSharedPreferences("jei_private", Context.MODE_PRIVATE);
            if (prefs.getBoolean("bg_risk_enabled", true) && trustedLiveFeed(root, now)) {
                String day = taipeiFormat("yyyyMMdd", now);
                checkRisk(root, prefs, day, now);
                checkHoldings(root, prefs, day, now);
            }
        } catch (Exception ignored) {
            // An unavailable/unverified feed must fail closed, never emit stale market warnings.
        }
        try { checkAppUpdate(); } catch (Exception ignored) {
            // Update notification checks must not reuse an invalid risk feed.
        }
        return Result.success();
    }

    private static SimpleDateFormat taipeiParser(String pattern) {
        SimpleDateFormat date = new SimpleDateFormat(pattern, Locale.US);
        date.setTimeZone(TimeZone.getTimeZone("Asia/Taipei"));
        date.setLenient(false);
        return date;
    }

    private static String taipeiFormat(String pattern, long millis) {
        return taipeiParser(pattern).format(new Date(millis));
    }

    static boolean taipeiMarketOpen(long millis) {
        Calendar clock = Calendar.getInstance(TimeZone.getTimeZone("Asia/Taipei"), Locale.US);
        clock.setTimeInMillis(millis);
        int day = clock.get(Calendar.DAY_OF_WEEK);
        int minute = clock.get(Calendar.HOUR_OF_DAY) * 60 + clock.get(Calendar.MINUTE);
        return day != Calendar.SATURDAY && day != Calendar.SUNDAY && minute >= 540 && minute < 810;
    }

    static boolean trustedLiveFeed(JSONObject root, long now) {
        if (!taipeiMarketOpen(now) || root == null) return false;
        JSONObject market = root.optJSONObject("market");
        if (market == null || !Boolean.FALSE.equals(market.opt("stale"))
                || !Boolean.TRUE.equals(market.opt("live_valid"))
                || market.has("historical_readonly") && !Boolean.FALSE.equals(market.opt("historical_readonly"))
                || "休市".equals(market.optString("session_status", ""))
                || !"盤中即時".equals(market.optString("mode", ""))) return false;
        // Match LINE's exact JSON-boolean safety switches. Legacy omissions
        // stay optional; present null/string/numeric flags cannot authorize alerts.
        JSONObject risk = root.optJSONObject("risk");
        if (risk == null || risk.has("actionable") && !Boolean.TRUE.equals(risk.opt("actionable"))
                || market.has("no_new_picks") && !Boolean.FALSE.equals(market.opt("no_new_picks"))
                || market.has("actionable") && !Boolean.TRUE.equals(market.opt("actionable"))) return false;
        // Validate before optInt can coerce strings, default missing values to
        // zero, or wrap an out-of-range long into a plausible alert baseline.
        Object rawScore = risk.opt("score");
        if (!(rawScore instanceof Number)) return false;
        double score = ((Number) rawScore).doubleValue();
        if (!Double.isFinite(score) || score < 0 || score > 100) return false;
        // Match the web and LINE coverage gate; sparse snapshots must not trigger background alerts.
        Object liveCount = market.opt("live_count");
        Object closeCount = market.opt("close_count");
        if (!(liveCount instanceof Number) || !(closeCount instanceof Number)) return false;
        double count = ((Number) liveCount).doubleValue();
        double total = ((Number) closeCount).doubleValue();
        if (!(count >= 500 && count <= total && total <= 9007199254740991L
                && count == Math.floor(count) && total == Math.floor(total)
                && count * 100 >= total * 35)) return false;
        String today = taipeiFormat("yyyy-MM-dd", now);
        // An explicit quote-source date must agree with today's risk data.
        // Match the web feed validator; missing legacy provenance stays optional.
        if (market.has("market_data_as_of")
                && !today.equals(market.opt("market_data_as_of"))) return false;
        if (!today.equals(root.optString("data_date", ""))
                || !today.equals(risk.optString("as_of", ""))) return false;
        String updated = root.optString("updated_at", "");
        // SimpleDateFormat.parse accepts a valid prefix and variable-width fields.
        // Require the published minute clock and a snapshot taken in-session.
        if (!updated.matches("[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")) return false;
        try {
            Date stamp = taipeiParser("yyyy-MM-dd HH:mm").parse(updated);
            if (stamp == null || !taipeiMarketOpen(stamp.getTime())) return false;
            long lag = now - stamp.getTime();
            return lag >= -120000L && lag <= MAX_LIVE_LAG_MILLIS;
        } catch (Exception e) {
            return false;
        }
    }

    static JSONObject lastExecution(JSONObject row) {
        if (row == null) return null;
        String price = row.optString("z", "");
        if (!price.isEmpty() && !"-".equals(price)) return row;
        JSONObject trade = row.optJSONObject("trade");
        if (trade == null || !row.optString("d", "").equals(
                trade.optString("d", row.optString("d", "")))) return null;
        // The nested price belongs to its execution clock, not the newer book.
        String executed = trade.optString("t", "");
        String reported = row.optString("t", "");
        if (!executed.matches("[0-9]{2}:[0-9]{2}:[0-9]{2}")
                || !reported.matches("[0-9]{2}:[0-9]{2}:[0-9]{2}")
                || executed.compareTo(reported) > 0) return null;
        try {
            taipeiParser("HH:mm:ss").parse(reported);
        } catch (Exception invalidBookClock) { return null; }
        return trade;
    }

    static boolean trustedExecutedTrade(JSONObject row, long now) {
        if (row == null || !taipeiMarketOpen(now)) return false;
        // Bind the execution to the stock/ETF channel before using its price
        // for a holding. A fresh date alone does not identify the instrument.
        String code = row.optString("c", "").trim();
        String exchange = row.optString("ex", "");
        if (!code.matches("[0-9]{4,6}[A-Za-z]?")
                || !("tse".equals(exchange) || "otc".equals(exchange))
                || !(code + ".tw").equals(row.optString("ch", ""))) return false;
        if (!taipeiFormat("yyyyMMdd", now).equals(row.optString("d", ""))) return false;
        // A quoted price without positive executed volume is not a trade.
        // Keep all alert arithmetic finite; parseDouble also accepts Infinity.
        JSONObject execution = lastExecution(row);
        if (execution == null) return false;
        double price = toDouble(execution.optString("z", ""));
        double previous = toDouble(row.optString("y", ""));
        double volume = toDouble(execution.optString("v", ""));
        if (!Double.isFinite(price) || price <= 0
                || !Double.isFinite(previous) || previous <= 0
                || !Double.isFinite(volume) || volume <= 0) return false;
        String clock = execution.optString("t", "");
        if (!clock.matches("\\d{1,2}:\\d{2}(?::\\d{2})?")) return false;
        try {
            String fullTime = clock.length() == 5 ? clock + ":00" : clock;
            Date executed = taipeiParser("yyyyMMdd HH:mm:ss")
                    .parse(taipeiFormat("yyyyMMdd", now) + " " + fullTime);
            if (executed == null || !taipeiMarketOpen(executed.getTime())) return false;
            long lag = now - executed.getTime();
            return lag >= -120000L && lag <= 8L * 60L * 1000L;
        } catch (Exception e) {
            return false;
        }
    }

    static JSONArray unambiguousTrades(JSONArray quotes, long now) {
        LinkedHashMap<String, JSONObject> accepted = new LinkedHashMap<>();
        HashSet<String> conflicts = new HashSet<>();
        for (int i = 0; i < quotes.length(); i++) {
            JSONObject quote = quotes.optJSONObject(i);
            if (!trustedExecutedTrade(quote, now)) continue;
            String code = quote.optString("c", "").trim();
            if (!code.matches("[0-9]{4,6}[A-Za-z]?")) continue;
            JSONObject prior = accepted.get(code);
            if (prior == null) {
                accepted.put(code, quote);
                continue;
            }
            JSONObject a = lastExecution(prior), b = lastExecution(quote);
            if (!prior.optString("d", "").equals(quote.optString("d", ""))
                    || !prior.optString("ex", "").equals(quote.optString("ex", ""))
                    || !prior.optString("ch", "").equals(quote.optString("ch", ""))
                    || !a.optString("t", "").equals(b.optString("t", ""))
                    || Double.compare(toDouble(a.optString("z", "")), toDouble(b.optString("z", ""))) != 0
                    || Double.compare(toDouble(prior.optString("y", "")), toDouble(quote.optString("y", ""))) != 0) {
                conflicts.add(code);
            }
        }
        // Finish validation before alerts mutate their daily deduplication state.
        // A later duplicate cannot undo ambiguity found earlier in the response.
        JSONArray result = new JSONArray();
        for (String code : accepted.keySet()) {
            if (!conflicts.contains(code)) result.put(accepted.get(code));
        }
        return result;
    }

    private boolean canPostNotifications() {
        Context ctx = getApplicationContext();
        if (Build.VERSION.SDK_INT >= 33
                && ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) return false;
        NotificationManager manager = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        return manager != null && manager.areNotificationsEnabled();
    }

    private void recordRiskEvent(SharedPreferences prefs, String type, String headline, String detail, long now) {
        try {
            JSONArray existing = new JSONArray(prefs.getString("bg_alert_events", "[]"));
            JSONObject event = new JSONObject();
            event.put("at", taipeiFormat("yyyy-MM-dd HH:mm", now));
            event.put("type", type);
            event.put("title", headline);
            event.put("detail", detail);
            JSONArray history = new JSONArray();
            for (int i = Math.max(0, existing.length() - 39); i < existing.length(); i++)
                history.put(existing.opt(i));
            history.put(event);
            prefs.edit().putString("bg_alert_events", history.toString()).apply();
        } catch (Exception ignored) {
            // The alert must still work even if local history cannot be written.
        }
    }

    private String get(String url) throws Exception {
        String sep = url.contains("?") ? "&" : "?";
        HttpURLConnection c = (HttpURLConnection)new URL(url + sep + "bg=" + System.currentTimeMillis()).openConnection();
        try {
            c.setConnectTimeout(9000);
            c.setReadTimeout(12000);
            c.setRequestProperty("User-Agent", "JEIStockRadar-Background/3.7.1");
            int status = c.getResponseCode();
            if (status < 200 || status >= 300) throw new java.io.IOException("HTTP " + status);
            try (InputStream in = c.getInputStream()) {
                return readBody(c, in, 12000, 16 * 1024 * 1024);
            }
        } finally {
            c.disconnect();
        }
    }

    private String readBody(HttpURLConnection connection, InputStream input,
                            int budgetMillis, int maxBytes) throws java.io.IOException {
        // A socket idle timeout does not bound a continuously trickling body.
        // Release background risk/update work so static feeds can try backup.
        long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.MILLISECONDS.toNanos(budgetMillis);
        java.io.ByteArrayOutputStream body = new java.io.ByteArrayOutputStream();
        byte[] chunk = new byte[8192];
        while (true) {
            long remaining = deadline - System.nanoTime();
            if (remaining <= 0) throw new java.net.SocketTimeoutException("Background body read budget exceeded");
            connection.setReadTimeout((int)Math.max(1, (remaining + 999999L) / 1000000L));
            int count = input.read(chunk);
            if (System.nanoTime() >= deadline)
                throw new java.net.SocketTimeoutException("Background body read budget exceeded");
            if (count < 0) break;
            if (count > maxBytes - body.size()) throw new java.io.IOException("Background body size limit exceeded");
            body.write(chunk, 0, count);
        }
        return new String(body.toByteArray(), StandardCharsets.UTF_8);
    }

    private boolean validSystemClock(JSONObject data, long now) {
        String updated = data.optString("updated_at", "");
        if (!updated.matches("[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
                || !updated.substring(0, 10).equals(data.optString("data_date", ""))) return false;
        JSONObject market = data.optJSONObject("market");
        // Reject malformed session metadata before selecting this source,
        // so it cannot hide a valid repository backup behind the alert gate.
        Object mode = market == null ? null : market.opt("mode");
        if (!(mode instanceof String) || ((String) mode).trim().isEmpty()) return false;
        if (market != null && market.has("market_data_as_of")
                && !data.optString("data_date", "").equals(market.optString("market_data_as_of", "")))
            return false;
        try {
            SimpleDateFormat clock = taipeiParser("yyyy-MM-dd HH:mm");
            Date stamp = clock.parse(updated);
            return stamp != null && clock.format(stamp).equals(updated)
                    && stamp.getTime() <= now + 120000L;
        } catch (Exception invalidClock) { return false; }
    }

    private boolean validUpdateManifest(JSONObject data) {
        Object version = data.opt("versionCode");
        Object url = data.opt("url");
        return (version instanceof Integer || version instanceof Long)
                && ((Number) version).longValue() > 0
                && ((Number) version).longValue() <= Integer.MAX_VALUE
                && "https://github.com/alwaysjei1234-sys/JEI-Stock-Radar/releases/download/jei-latest/JEI_Stock_Radar_V3.apk".equals(url);
    }

    // Only static public JEI files may use GitHub Raw as a read-only failover.
    private String getStaticFeed(String primaryUrl) throws Exception {
        if (!primaryUrl.equals(SYSTEM_JSON) && !primaryUrl.equals(UPDATE_JSON))
            throw new IllegalArgumentException("not a static JEI feed");
        try {
            String result = get(primaryUrl);
            JSONObject data = new JSONObject(result);
            if (primaryUrl.equals(SYSTEM_JSON) && (data.optJSONObject("market") == null
                    || !validSystemClock(data, System.currentTimeMillis())))
                throw new Exception("market feed unavailable");
            if (primaryUrl.equals(UPDATE_JSON) && !validUpdateManifest(data))
                throw new Exception("update feed unavailable");
            return result;
        } catch (Exception primaryFailure) {
            String fileName = primaryUrl.substring(primaryUrl.lastIndexOf('/') + 1);
            String result = get("https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/"
                    + fileName);
            if (primaryUrl.equals(SYSTEM_JSON)) {
                JSONObject data = new JSONObject(result);
                if (data.optJSONObject("market") == null
                        || !validSystemClock(data, System.currentTimeMillis()))
                    throw new Exception("GitHub fallback market feed unavailable");
            }
            if (primaryUrl.equals(UPDATE_JSON) && !validUpdateManifest(new JSONObject(result)))
                throw new Exception("GitHub fallback update feed unavailable");
            return result;
        }
    }

    private void checkRisk(JSONObject root, SharedPreferences prefs, String day, long now) throws Exception {
        // A disabled notification is not an observed alert. Preserve the last
        // usable baseline so unchanged risk can retry after permission returns.
        if (!canPostNotifications()) return;
        JSONObject risk = root.optJSONObject("risk");
        if (risk == null) return;
        String level = risk.optString("level", "green");
        int score = risk.optInt("score", 0);
        if (score < 0 || score > 100) return;
        int severity = severity(level);
        int oldScore = prefs.getInt("bg_risk_score", 0);
        int oldSeverity = severity(prefs.getString("bg_risk_level", "green"));
        boolean firstCriticalToday = severity >= 3 && !day.equals(prefs.getString("bg_risk_day", ""));
        boolean worsened = severity > oldSeverity || score >= oldScore + 10 || firstCriticalToday;
        if ((severity >= 2 || score >= 55) && worsened) {
            JSONArray reasons = risk.optJSONArray("reasons");
            String body = "今日有效盤中資料｜市場風險 " + score + "/100";
            if (reasons != null && reasons.length() > 0) {
                body += "｜" + reasons.optString(0, "");
                if (reasons.length() > 1) body += "｜" + reasons.optString(1, "");
            }
            String title = severity >= 3 ? "🔴 JEI 市場風險紅燈"
                    : severity == 2 ? "🟠 JEI 市場風險升高" : "🟡 JEI 市場轉弱";
            // Preserve both the retry baseline and event history if the
            // permission check at submission declines this alert.
            if (!notify("jei_risk", 7301, title, body, Notification.PRIORITY_HIGH)) return;
            recordRiskEvent(prefs, "market", title, body, now);
        }
        // Never update alert baselines from stale or out-of-session feeds.
        prefs.edit().putInt("bg_risk_score", score)
                .putString("bg_risk_level", level)
                .putString("bg_risk_day", day)
                .putString("bg_risk_stamp", root.optString("updated_at", ""))
                .apply();
    }

    private void checkHoldings(JSONObject sys, SharedPreferences prefs, String day, long now) throws Exception {
        if (!canPostNotifications()) return;
        String raw = prefs.getString("holdings", "");
        if (raw == null || raw.trim().isEmpty()) return;
        JSONArray hs = new JSONArray(raw);
        if (hs.length() == 0) return;

        StringBuilder query = new StringBuilder();
        for (int i = 0; i < hs.length(); i++) {
            JSONObject holding = hs.optJSONObject(i);
            if (holding == null) continue;
            String code = holding.optString("code", "").trim();
            if (!code.matches("[0-9]{4,6}[A-Za-z]?")) continue;
            if (query.length() > 0) query.append("|");
            query.append("tse_").append(code).append(".tw|otc_").append(code).append(".tw");
        }
        if (query.length() == 0) return;

        String url = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch="
                + query + "&json=1&delay=0&_=" + System.currentTimeMillis();
        JSONArray quotes = MisResponse.rows(new JSONObject(get(url)));
        if (quotes == null || quotes.length() == 0) return;
        quotes = unambiguousTrades(quotes, now);

        JSONObject stockSectors = sys.optJSONObject("stock_sectors");
        JSONArray sectorRows = sys.optJSONArray("sectors");
        JSONObject risk = sys.optJSONObject("risk");
        int riskScore = risk == null ? 0 : risk.optInt("score", 0);
        JSONArray alerts = new JSONArray();

        for (int i = 0; i < quotes.length(); i++) {
            JSONObject quote = quotes.optJSONObject(i);
            String code = quote.optString("c", "").trim();
            JSONObject holding = findHolding(hs, code);
            if (holding == null) continue;
            double cost = holding.optDouble("cost", 0);
            long shares = holding.optLong("shares", 0);
            if (!(cost > 0) || shares <= 0) continue;

            // A valid last execution (z) is required. Never substitute bid/ask or yesterday's close.
            double price = toDouble(lastExecution(quote).optString("z", ""));
            double prev = toDouble(quote.optString("y", ""));
            double ch = (price - prev) / prev * 100.0;
            double ret = (price - cost) / cost * 100.0;
            String sector = stockSectors == null ? "其他" : stockSectors.optString(code, "其他");
            int sectorScore = findSectorScore(sectorRows, sector);
            int severity = 0;
            String reason = "";
            if ((riskScore >= 80 && ch < 0) || ch <= -7 || ret <= -15) {
                severity = 3;
                reason = riskScore >= 80 && ch < 0 ? "大盤高風險共振" : "個股跌幅／成本風險";
            } else if (ret >= 25 && (ch <= -3 || sectorScore < 45)) {
                severity = 2;
                reason = "獲利保護觀察";
            } else if (ch <= -5 || ret <= -12 || (riskScore >= 65 && ch <= -3)) {
                severity = 2;
                reason = "個股弱勢防守";
            } else if ((ret >= 12 && ch <= -3) || (sectorScore < 40 && ch <= -2)) {
                severity = 1;
                reason = ret >= 12 ? "獲利回吐觀察" : "族群弱勢觀察";
            }
            if (severity == 0) continue;
            String key = "bg_hold_" + day + "_" + code;
            int old = prefs.getInt(key, 0);
            if (severity <= old) continue;
            JSONObject alert = new JSONObject();
            alert.put("code", code);
            alert.put("name", holding.optString("name", code));
            alert.put("change", ch);
            alert.put("return", ret);
            alert.put("reason", reason);
            alert.put("severity", severity);
            alerts.put(alert);
        }

        if (alerts.length() == 0) return;
        StringBuilder body = new StringBuilder();
        for (int i = 0; i < Math.min(3, alerts.length()); i++) {
            JSONObject a = alerts.optJSONObject(i);
            if (a == null) continue;
            if (i > 0) body.append("｜");
            body.append(a.optString("code")).append(" ")
                    .append(a.optString("name")).append(" 較昨收 ")
                    .append(String.format(Locale.US, "%+.1f%%", a.optDouble("change")))
                    .append("／成本 ")
                    .append(String.format(Locale.US, "%+.1f%%", a.optDouble("return")))
                    .append("｜").append(a.optString("reason"));
        }
        if (alerts.length() > 3) body.append("｜另 ").append(alerts.length() - 3).append(" 檔");
        String title = "⚠ JEI 持股盤中風險（" + alerts.length() + " 檔）";
        if (!notify("jei_risk", 7303, title, body.toString(), Notification.PRIORITY_HIGH)) return;
        // One notification represents this batch. Do not consume any symbol's
        // retry state until submission succeeds; a decline or exception retries.
        for (int i = 0; i < alerts.length(); i++) {
            JSONObject alert = alerts.optJSONObject(i);
            String key = "bg_hold_" + day + "_" + alert.optString("code");
            int severity = alert.optInt("severity", 0);
            prefs.edit().putInt(key, severity).apply();
        }
        recordRiskEvent(prefs, "holding", title, body.toString(), now);
    }

    private int findSectorScore(JSONArray sectors, String name) {
        if (sectors == null || name == null) return 50;
        for (int i = 0; i < sectors.length(); i++) {
            JSONObject x = sectors.optJSONObject(i);
            if (x != null && name.equals(x.optString("name", ""))) return x.optInt("score", 50);
        }
        return 50;
    }

    private JSONObject findHolding(JSONArray hs, String code) {
        for (int i = 0; i < hs.length(); i++) {
            JSONObject h = hs.optJSONObject(i);
            if (h != null && code.equalsIgnoreCase(h.optString("code", ""))) return h;
        }
        return null;
    }

    private static double toDouble(String s) {
        try { return Double.parseDouble(s); }
        catch (Exception e) { return Double.NaN; }
    }

    private void checkAppUpdate() throws Exception {
        JSONObject j = new JSONObject(getStaticFeed(UPDATE_JSON));
        // Validate before optInt truncates fractional versions or wraps longs.
        // Rejected manifests must not consume the reminder for a later valid release.
        Object rawVersion = j.opt("versionCode");
        if (!(rawVersion instanceof Number)) return;
        double version = ((Number) rawVersion).doubleValue();
        if (!Double.isFinite(version) || version <= BuildConfig.VERSION_CODE
                || version > Integer.MAX_VALUE || version != Math.floor(version)) return;
        int remote = (int) version;
        // A denied notification permission or disabled app notifications is
        // NOT a successful update reminder. Retry when the user enables them;
        // otherwise bg_update_notified would permanently suppress this version.
        if (!canPostNotifications()) return;

        SharedPreferences p = getApplicationContext().getSharedPreferences("jei_private", Context.MODE_PRIVATE);
        int notified = p.getInt("bg_update_notified", 0);
        if (remote == notified) return;

        if (!notify("jei_system", 7302, "JEI 選股雷達有新版",
                "版本 " + j.optString("versionName", "") + " 已可下載更新",
                Notification.PRIORITY_DEFAULT)) return;
        p.edit().putInt("bg_update_notified", remote).apply();
    }

    private int severity(String level) {
        if ("red".equalsIgnoreCase(level)) return 3;
        if ("orange".equalsIgnoreCase(level)) return 2;
        if ("yellow".equalsIgnoreCase(level)) return 1;
        return 0;
    }

    private void ensureChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager nm = (NotificationManager)getApplicationContext().getSystemService(Context.NOTIFICATION_SERVICE);
        NotificationChannel risk = new NotificationChannel("jei_risk",
                "JEI 大逃殺與持股風險", NotificationManager.IMPORTANCE_HIGH);
        risk.setDescription("市場風險、急跌與重要持股警示");
        nm.createNotificationChannel(risk);
        NotificationChannel sys = new NotificationChannel("jei_system",
                "JEI 系統更新", NotificationManager.IMPORTANCE_DEFAULT);
        nm.createNotificationChannel(sys);
    }

    private boolean notify(String channel, int id, String title, String body, int priority) {
        Context c = getApplicationContext();
        if (Build.VERSION.SDK_INT >= 33
                && c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return false;
        }
        Intent i = new Intent(c, MainActivity.class);
        i.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(c, 0, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Notification.Builder b = new Notification.Builder(c, channel)
                .setSmallIcon(com.jei.stockradar.R.drawable.ic_launcher)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(new Notification.BigTextStyle().bigText(body))
                .setContentIntent(pi)
                .setAutoCancel(true)
                .setPriority(priority);

        NotificationManager nm = (NotificationManager)c.getSystemService(Context.NOTIFICATION_SERVICE);
        nm.notify(id, b.build());
        // Submission to Android is not evidence of display or device delivery.
        return true;
    }
}
