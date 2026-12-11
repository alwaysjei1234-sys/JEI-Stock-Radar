"""Execute the actual Android bridge method bodies on a JVM with fake I/O.

No Android SDK, network, credentials or live WebView is needed. This verifies
admission before enqueueing, callback completion, and retry after failures.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JAVA_DIR = ROOT / 'app/src/main/java/com/jei/stockradar'


def method(source, name, return_type='void'):
    start = source.index('    private ' + return_type + ' ' + name + '(')
    brace = source.index('{', start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


class NativeRefreshQueueTests(unittest.TestCase):
    def _run_background_market_shape(self, scenario):
        java = shutil.which('java')
        if not java:
            self.skipTest('Java runtime required; provided by Android CI')
        source = (JAVA_DIR / 'RiskWorker.java').read_text()
        from test_android_risk_gate import method as static_method
        bodies = '\n'.join((method(source, 'getStaticFeed', 'String'), method(source, 'validUpdateManifest', 'boolean'),
            method(source, 'validSystemClock', 'boolean'),
            static_method(source, 'private static SimpleDateFormat taipeiParser(')))
        bodies = bodies.replace('System.currentTimeMillis()', 'NOW')
        harness = '''import java.util.*;
import java.text.SimpleDateFormat;
public class BackgroundShapeHarness {
  static final long NOW=java.time.Instant.parse("2026-12-10T02:00:00Z").toEpochMilli();
  static final String SYSTEM_JSON="https://jei-stock-radar.vercel.app/remote/system.json",
      UPDATE_JSON="https://jei-stock-radar.vercel.app/remote/update.json";
  // Typed accessor adapter isolates production source-selection control flow.
  // Markers model missing/null/array/scalar fields; not an Android JSON parser.
  static class JSONObject {
    final String shape;
    JSONObject(String raw){shape=raw;}
    Object opt(String key){
      if(!key.equals("mode"))return null;
      switch(shape){
        case "missing-mode":case "null-mode":return null;
        case "empty-mode":return "";
        case "blank-mode":return "   ";
        case "number-mode":return 123;
        case "boolean-mode":return true;
        default:return "盤中即時";
      }
    }
    boolean has(String key){
      return key.equals("market_data_as_of")?shape.endsWith("source-day"):!shape.equals("missing");
    }
    JSONObject optJSONObject(String key){return shape.equals("object")||shape.endsWith("source-day")||shape.endsWith("-mode")?this:null;}
    String optString(String key,String fallback){
      if(key.equals("market_data_as_of"))
        return shape.equals("matching-source-day")?"2026-12-10":shape.equals("null-source-day")?fallback:shape.equals("empty-source-day")?"":"2026-12-09";
      return key.equals("updated_at")?"2026-12-10 10:00":key.equals("data_date")?"2026-12-10":fallback;
    }
  }
  String primary,backup;int calls;
  String get(String url){calls++;return url.startsWith("https://raw.")?backup:primary;}
  METHODS
  public static void main(String[] args)throws Exception{
    BackgroundShapeHarness h=new BackgroundShapeHarness();
    for(String bad:new String[]{"missing","null","array","text","number","boolean",
        "wrong-source-day","null-source-day","empty-source-day",
        "missing-mode","null-mode","empty-mode","blank-mode","number-mode","boolean-mode"}){
      h.calls=0;
      if(args[0].equals("primary")){
        h.primary=bad;h.backup="object";
        if(!h.getStaticFeed(SYSTEM_JSON).equals("object")||h.calls!=2)
          throw new AssertionError("Invalid primary market shape blocked backup: "+bad);
      }else{
        h.primary="missing";h.backup=bad;
        try{h.getStaticFeed(SYSTEM_JSON);throw new AssertionError("Invalid backup market shape accepted: "+bad);}
        catch(Exception expected){if(h.calls!=2)throw expected;}
      }
    }
    h.primary="object";h.backup="null";h.calls=0;
    if(!h.getStaticFeed(SYSTEM_JSON).equals("object")||h.calls!=1)
      throw new AssertionError("Valid primary unexpectedly used backup");
    h.primary="matching-source-day";h.calls=0;
    if(!h.getStaticFeed(SYSTEM_JSON).equals(h.primary)||h.calls!=1)
      throw new AssertionError("Matching explicit source day rejected");
    System.out.println("PASS background market object/source-day "+args[0]+" rejection and valid primary");
  }
}'''.replace('METHODS', bodies)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'BackgroundShapeHarness.java'
            path.write_text(harness)
            result = subprocess.run([java, str(path), scenario], capture_output=True,
                                    text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            print(result.stdout.strip())

    def test_background_update_manifest_validation_and_fallback(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('Java runtime required')
        source = (JAVA_DIR / 'RiskWorker.java').read_text()
        bodies = method(source, 'getStaticFeed', 'String')
        if 'private boolean validUpdateManifest(' in source:
            bodies += '\n' + method(source, 'validUpdateManifest', 'boolean')
        harness = r'''import java.util.*;
public class BackgroundUpdateHarness {
  static final String SYSTEM_JSON="system", UPDATE_JSON="update";
  static class JSONObject extends HashMap<String,Object> {
    JSONObject(String raw){
      put("versionCode",43);put("url","https://github.com/alwaysjei1234-sys/JEI-Stock-Radar/releases/download/jei-latest/JEI_Stock_Radar_V3.apk");
      switch(raw){
        case "missing":remove("versionCode");break;
        case "null":put("versionCode",null);break;
        case "string":put("versionCode","43");break;
        case "boolean":put("versionCode",true);break;
        case "fraction":put("versionCode",43.5);break;
        case "zero":put("versionCode",0);break;
        case "negative":put("versionCode",-1);break;
        case "overflow":put("versionCode",2147483648L);break;
        case "url":put("url","https://example.com/other.apk");break;
        case "null-url":put("url",null);break;
        case "long":put("versionCode",43L);break;
      }
    }
    boolean has(String k){return containsKey(k);}
    Object opt(String k){return get(k);}
    JSONObject optJSONObject(String k){return this;}
  }
  String primary,backup;int calls;
  String get(String url){calls++;return url.startsWith("https://raw.")?backup:primary;}
  boolean validSystemClock(JSONObject j,long now){return true;}
  METHODS
  public static void main(String[] args)throws Exception{
    BackgroundUpdateHarness h=new BackgroundUpdateHarness();
    for(String bad:new String[]{"missing","null","string","boolean","fraction","zero","negative","overflow","url","null-url"}){
      h.primary=bad;h.backup="valid";h.calls=0;
      if(!"valid".equals(h.getStaticFeed(UPDATE_JSON))||h.calls!=2)
        throw new AssertionError("Invalid primary suppressed backup: "+bad);
      h.primary="missing";h.backup=bad;h.calls=0;
      try{h.getStaticFeed(UPDATE_JSON);throw new AssertionError("Invalid backup accepted: "+bad);}
      catch(Exception expected){if(h.calls!=2)throw expected;}
    }
    for(String valid:new String[]{"valid","long"}){
      h.primary=valid;h.backup="null";h.calls=0;
      if(!valid.equals(h.getStaticFeed(UPDATE_JSON))||h.calls!=1)
        throw new AssertionError("Valid primary not retained");
    }
    System.out.println("PASS background update: invalid primary fallback, invalid backup rejection, valid int/long retained");
  }
}'''.replace('METHODS', bodies)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'BackgroundUpdateHarness.java'
            path.write_text(harness)
            result = subprocess.run([java, str(path)], capture_output=True,
                                    text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            print(result.stdout.strip())

    def test_background_invalid_primary_market_object_uses_backup(self):
        self._run_background_market_shape('primary')

    def test_background_invalid_backup_market_object_is_rejected(self):
        self._run_background_market_shape('backup')

    def test_background_invalid_source_clock_uses_backup_before_alert_gate(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('Java compiler runtime required; provided by Android CI')
        source = (JAVA_DIR / 'RiskWorker.java').read_text()
        bodies = method(source, 'getStaticFeed', 'String') + '\n' + method(source, 'validUpdateManifest', 'boolean')
        if 'private boolean validSystemClock(' in source:
            bodies += '\n' + method(source, 'validSystemClock', 'boolean')
            from test_android_risk_gate import method as static_method
            bodies += '\n' + static_method(source, 'private static SimpleDateFormat taipeiParser(')
        bodies = bodies.replace('System.currentTimeMillis()', 'NOW')
        harness = '''import java.util.*;
import java.text.SimpleDateFormat;
public class BackgroundClockHarness {
  static final long NOW=java.time.Instant.parse("2026-12-04T11:00:00Z").toEpochMilli();
  static final String SYSTEM_JSON="https://jei-stock-radar.vercel.app/remote/system.json",
      UPDATE_JSON="https://jei-stock-radar.vercel.app/remote/update.json";
  static class JSONObject {
    final String clock;
    JSONObject(String raw){clock=raw;}
    Object opt(String key){return key.equals("mode")?"今日收盤":key.equals("versionCode")?Integer.valueOf(43):"https://github.com/alwaysjei1234-sys/JEI-Stock-Radar/releases/download/jei-latest/JEI_Stock_Radar_V3.apk";}
    boolean has(String key){return !key.equals("market_data_as_of");}
    JSONObject optJSONObject(String key){return this;}
    String optString(String key,String fallback){
      if(key.equals("updated_at")) return clock;
      if(key.equals("data_date")) return clock.startsWith("2026-02-30")?"2026-02-30":"2026-12-04";
      return fallback;
    }
  }
  String primary,backup;int calls;
  String get(String url){calls++;return url.startsWith("https://raw.")?backup:primary;}
  METHODS
  public static void main(String[] args)throws Exception{
    BackgroundClockHarness h=new BackgroundClockHarness();
    String valid="2026-12-04 18:10";
    for(String bad:new String[]{"2026-12-04 19:03","2026-12-04 99:99",
        "2026-12-03 18:10","2026-02-30 18:10","2026-12-04 24:00","2026-12-04 18:10junk"}){
      h.primary=bad;h.backup=valid;h.calls=0;
      if(!valid.equals(h.getStaticFeed(SYSTEM_JSON))||h.calls!=2)
        throw new AssertionError("Background invalid primary blocked backup: "+bad);
      h.primary=bad;h.backup=bad;h.calls=0;
      try{h.getStaticFeed(SYSTEM_JSON);throw new AssertionError("Both invalid source clocks accepted");}
      catch(Exception expected){if(h.calls!=2)throw expected;}
    }
    h.primary="2026-12-04 19:02";h.backup=valid;h.calls=0;
    if(!h.primary.equals(h.getStaticFeed(SYSTEM_JSON))||h.calls!=1)
      throw new AssertionError("Two-minute tolerance or next refresh changed");
    h.primary="update-clock-not-applicable";h.calls=0;
    if(!h.primary.equals(h.getStaticFeed(UPDATE_JSON))||h.calls!=1)
      throw new AssertionError("Market clock rule leaked into update checks");
    System.out.println("PASS background source clock fallback, invalid backup, tolerance and independent update check");
  }
}'''.replace('METHODS', bodies)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'BackgroundClockHarness.java'
            path.write_text(harness)
            result = subprocess.run([java, str(path)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            print(result.stdout.strip())

    def test_real_bridge_bursts_errors_and_retries(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('Java compiler runtime is required (provided by Android CI)')
        source = (JAVA_DIR / 'MainActivity.java').read_text()
        bodies = '\n'.join(method(source, name) for name in
                           ('fetchSystem', 'fetchStaticJson', 'checkUpdate'))
        gate = ('private final RequestGate staticRequests = new RequestGate();'
                if 'RequestGate staticRequests' in source else '')
        harness = '''package com.jei.stockradar;
import java.util.*;
import java.util.concurrent.*;
public class BridgeQueueHarness {
  static class Queue implements Executor {
    final List<Runnable> pending = new ArrayList<>();
    boolean reject;
    public void execute(Runnable r) {
      if (reject) throw new RejectedExecutionException();
      pending.add(r);
    }
    void drain() { while (!pending.isEmpty()) pending.remove(0).run(); }
  }
  final Queue io = new Queue();
  static final String SYSTEM_JSON="system", DAILY_JSON="daily",
      PERFORMANCE_JSON="performance", UPDATE_JSON="update";
  int callbacks=0, calls=0;
  boolean fail;
  String getRemoteStatic(String url) throws Exception {
    calls++; if(fail)throw new Exception("synthetic offline"); return "{}";
  }
  void jsCall(String name,String value){ callbacks++; }
  void jsStatic(String name,String kind,String value){ callbacks++; }
  static void check(boolean ok,String why){if(!ok)throw new AssertionError(why);}
  GATE
  METHODS
  public static void main(String[] args) {
    BridgeQueueHarness b = new BridgeQueueHarness();
    for(int i=0;i<100;i++){
      b.fetchSystem(); b.checkUpdate(); b.fetchStaticJson("daily");
      b.fetchStaticJson("performance"); b.fetchStaticJson("invalid");
    }
    check(b.io.pending.size()==4,"burst queued "+b.io.pending.size()+" tasks instead of 4");
    check(b.calls==0,"network work ran on submitting thread");
    b.io.drain(); check(b.calls==4 && b.callbacks==4,"completion callbacks missing");
    b.fail=true;
    b.fetchSystem();b.checkUpdate();b.fetchStaticJson("daily");b.fetchStaticJson("performance");
    b.io.drain();check(b.callbacks==8,"failure callbacks missing");
    b.fail=false;
    b.fetchSystem();b.checkUpdate();b.fetchStaticJson("daily");b.fetchStaticJson("performance");
    check(b.io.pending.size()==4,"failed request blocked retry");b.io.drain();
    b.io.reject=true;
    try{b.fetchSystem();throw new AssertionError("rejection expected");}
    catch(RejectedExecutionException expected){}
    b.io.reject=false;b.fetchSystem();
    check(b.io.pending.size()==1,"rejected request blocked retry");b.io.drain();
    List<Thread> callers = new ArrayList<>();
    for(int i=0;i<32;i++) callers.add(new Thread(b::fetchSystem));
    for(Thread t:callers)t.start();
    for(Thread t:callers)try{t.join();}catch(InterruptedException e){throw new AssertionError(e);}
    check(b.io.pending.size()==1,"concurrent duplicate requests queued");b.io.drain();
    System.out.println("PASS actual bridge: 400 calls -> 4 queued; errors/retries/rejection/races");
  }
}'''.replace('GATE', gate).replace('METHODS', bodies)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'BridgeQueueHarness.java'
            path.write_text(harness)
            files = [str(path)]
            if (JAVA_DIR / 'RequestGate.java').exists():
                files.append(str(JAVA_DIR / 'RequestGate.java'))
            compiled = subprocess.run([java, '-m', 'jdk.compiler/com.sun.tools.javac.Main',
                                       '-d', tmp, *files], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            result = subprocess.run([java, '-cp', tmp, 'com.jei.stockradar.BridgeQueueHarness'],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_incomplete_primary_feed_uses_repository_backup(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('Java compiler runtime is required (provided by Android CI)')
        source = (JAVA_DIR / 'MainActivity.java').read_text()
        bodies = '\n'.join(method(source, name, kind) for name, kind in
                           [('validStatic', 'boolean'), ('publicationMillis', 'long'), ('getRemoteStatic', 'String')])
        # Fix only the wall clock; execute the actual source validation/fallback.
        bodies = bodies.replace('System.currentTimeMillis()', 'FIXED_NOW')
        harness = """
import java.util.*;
import java.text.SimpleDateFormat;
public class NativeFeedFallbackHarness {
  static final long FIXED_NOW=java.time.Instant.parse("2026-12-04T11:00:00Z").toEpochMilli();
  static final String SYSTEM_JSON="https://jei-stock-radar.vercel.app/remote/system.json",
      REMOTE_UI="ui", CASH_UI="cash", PAPER_UI="paper", UPDATE_JSON="update",
      DAILY_JSON="daily", PERFORMANCE_JSON="performance";
  static final String WRONG_SOURCE_DAY="contradictory source day";
  static final String GOOD="valid market feed", MISSING="missing update timestamp",
      WRONG_MARKET="non-object market", WRONG_DATE="invalid date", WRONG_STAMP="non-string timestamp", EMPTY_MARKET="empty market object";
  String primary, backup;
  boolean offline;
  int calls;

  // Adapter for exactly the JSON shapes under test. No network or WebView.
  static class JSONObject extends HashMap<String,Object> {
    JSONObject(){}
    JSONObject(String content){
      if(content.startsWith("update:")) {
        put("versionCode", 43);
        put("url", "https://github.com/alwaysjei1234-sys/JEI-Stock-Radar/releases/download/jei-latest/JEI_Stock_Radar_V3.apk");
        if(content.equals("update:null")) put("versionCode", null);
        if(content.equals("update:string")) put("versionCode", "43");
        if(content.equals("update:boolean")) put("versionCode", true);
        if(content.equals("update:fraction")) put("versionCode", 43.5);
        if(content.equals("update:zero")) put("versionCode", 0);
        if(content.equals("update:overflow")) put("versionCode", 2147483648L);
        if(content.equals("update:wrong-url")) put("url", "https://example.com/other.apk");
        if(content.equals("update:null-url")) put("url", null);
        return;
      }
      put("market", content.equals(WRONG_MARKET) ? new ArrayList<>() : new JSONObject());
      if (!content.equals(EMPTY_MARKET) && optJSONObject("market") != null) optJSONObject("market").put("mode", "最近收盤");
      put("data_date", content.equals(WRONG_DATE) ? "20261111" : "2026-11-11");
      if (content.equals(WRONG_SOURCE_DAY)) optJSONObject("market").put("market_data_as_of", "2026-11-10");
      if (!content.equals(MISSING)) put("updated_at", content.equals(WRONG_STAMP) ? 1 : "2026-11-11 23:31");
      if(content.startsWith("live:")) {
        optJSONObject("market").put("mode", "盤中即時");
        put("data_date", "2026-12-04");
        put("updated_at", content.substring(5));
      }
      if(content.startsWith("clock:")) {
        put("data_date", "2026-12-04");
        put("updated_at", content.substring(6));
        if(content.equals("clock:2026-02-30 18:10")) put("data_date", "2026-02-30");
      }
    }
    boolean has(String k){return containsKey(k);}
    Object opt(String k){return get(k);}
    int optInt(String k,int d){return d;}
    String optString(String k,String d){return d;}
    JSONObject optJSONObject(String k){Object v=get(k);return v instanceof JSONObject?(JSONObject)v:null;}
  }

  String httpGet(String url) {
    calls++;
    if(offline && url.startsWith("https://raw.githubusercontent.com/")) throw new IllegalStateException("synthetic offline");
    if(url.startsWith(UPDATE_JSON+"?ts=")) return primary;
    if(url.startsWith("https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/update?ts=")) return backup;
    if(url.startsWith(SYSTEM_JSON+"?ts=")) return primary;
    if(url.startsWith("https://raw.githubusercontent.com/alwaysjei1234-sys/JEI-Stock-Radar/main/remote/system.json?ts=")) return backup;
    throw new AssertionError("Unexpected source");
  }

  METHODS

  public static void main(String[] args) throws Exception {
    NativeFeedFallbackHarness h = new NativeFeedFallbackHarness();
    for (String invalid : new String[]{MISSING, WRONG_MARKET, WRONG_DATE, WRONG_STAMP, EMPTY_MARKET, WRONG_SOURCE_DAY}) {
      h.primary=invalid; h.backup=GOOD; h.calls=0;
      if (!GOOD.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=2)
        throw new AssertionError("Incomplete primary must use the repository backup: "+invalid);
    }
    // Cold-start has no previously displayed feed clock. An HTTP200 old close
    // must still discover a newer repository publication without private I/O.
    h.primary="clock:2026-12-04 16:59"; h.backup="clock:2026-12-04 18:50"; h.calls=0;
    if(!h.backup.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=2)
      throw new AssertionError("Cold start retained old primary instead of newer backup; calls="+h.calls);
    h.backup="live:2026-12-04 18:50"; h.calls=0;
    if(!h.backup.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=2)
      throw new AssertionError("Newer non-close source must still reach WebView freshness guards");
    String oldClose=h.primary;
    h.primary="live:2026-12-04 16:00"; h.calls=0;
    if(!h.primary.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=1)
      throw new AssertionError("Close discovery must not alter intraday source policy");
    h.primary=oldClose;
    for(String retained : new String[]{"clock:2026-12-04 16:30", h.primary, MISSING,
        "clock:2026-12-04 19:03", "clock:2026-12-04 99:99"}) {
      h.backup=retained; h.calls=0;
      if(!h.primary.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=2)
        throw new AssertionError("Invalid/equal/older backup replaced validated close: "+retained);
    }
    h.offline=true; h.calls=0;
    if(!h.primary.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=2)
      throw new AssertionError("Offline backup discarded a valid close or retried");
    h.offline=false;
    for(String recent : new String[]{"clock:2026-12-04 18:00", "clock:2026-12-04 18:01"}) {
      h.primary=recent; h.backup="clock:2026-12-04 18:50"; h.calls=0;
      if(!recent.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=1)
        throw new AssertionError("Close at or below one hour must avoid redundant probe");
    }
    String validClose="clock:2026-12-04 18:10";
    for(String invalid : new String[]{"clock:2026-12-04 19:03", "clock:2026-12-04 99:99",
        "clock:2026-12-03 18:10", "clock:2026-02-30 18:10", "clock:2026-12-04 24:00",
        "clock:2026-12-04 18:10junk"}) {
      h.primary=invalid; h.backup=validClose; h.calls=0;
      if(!validClose.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=2)
        throw new AssertionError("Invalid source clock must use backup before WebView callback: "+invalid);
      h.primary=MISSING; h.backup=invalid; h.calls=0;
      try {h.getRemoteStatic(SYSTEM_JSON); throw new AssertionError("Invalid backup clock accepted: "+invalid);}
      catch(Exception e) {if(h.calls!=2 || !e.getMessage().contains("GitHub fallback")) throw e;}
    }
    // A failed refresh must not poison the next request or widen clock tolerance.
    h.primary="clock:2026-12-04 19:02"; h.backup=MISSING; h.calls=0;
    if(!h.primary.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=1)
      throw new AssertionError("Exactly two minutes of clock skew must remain allowed");
    for(String bad : new String[]{"update:null", "update:string", "update:boolean", "update:fraction", "update:zero", "update:overflow", "update:wrong-url", "update:null-url"}) {
      h.primary=bad; h.backup="update:valid"; h.calls=0;
      if(!"update:valid".equals(h.getRemoteStatic(UPDATE_JSON)) || h.calls!=2)
        throw new AssertionError("Invalid update manifest must use backup: "+bad);
    }
    h.primary="update:valid"; h.backup="update:wrong-url"; h.calls=0;
    if(!"update:valid".equals(h.getRemoteStatic(UPDATE_JSON)) || h.calls!=1)
      throw new AssertionError("Valid manifest should skip backup");
    h.primary="update:null"; h.backup="update:wrong-url"; h.calls=0;
    try { h.getRemoteStatic(UPDATE_JSON); throw new AssertionError("Both invalid manifests must fail"); }
    catch(Exception e) { if(h.calls!=2 || !e.getMessage().contains("GitHub fallback")) throw e; }
    h.primary=GOOD; h.backup=MISSING; h.calls=0;
    if (!GOOD.equals(h.getRemoteStatic(SYSTEM_JSON)) || h.calls!=2)
      throw new AssertionError("Old valid primary must survive an invalid backup");
    h.primary=WRONG_MARKET; h.backup=MISSING; h.calls=0;
    try { h.getRemoteStatic(SYSTEM_JSON); throw new AssertionError("Both invalid feeds must fail"); }
    catch (Exception e) { if (h.calls!=2 || !e.getMessage().contains("GitHub fallback")) throw e; }
  }
}
""".replace("METHODS", bodies)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'NativeFeedFallbackHarness.java'
            path.write_text(harness)
            result = subprocess.run([java, str(path)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
