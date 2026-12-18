"""Replay actual holding-alert state transitions with synthetic JVM adapters.

No private holdings, network requests or Android/device delivery are used.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_android_risk_gate import method

ROOT = pathlib.Path(__file__).resolve().parents[1]


class AndroidHoldingNotificationTests(unittest.TestCase):
    def test_failed_batch_post_preserves_all_holding_alert_baselines(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('JDK required; provided by Android CI')
        source = (ROOT / 'app/src/main/java/com/jei/stockradar/RiskWorker.java').read_text()
        bodies = '\n'.join(method(source, signature) for signature in (
            'private void checkHoldings(', 'private JSONObject findHolding(',
            'private int findSectorScore(', 'private static double toDouble(',
            'static JSONArray unambiguousTrades(', 'static boolean trustedExecutedTrade(',
            'static JSONObject lastExecution(', 'private static SimpleDateFormat taipeiParser(',
            'private static String taipeiFormat(', 'static boolean taipeiMarketOpen('))
        harness = r'''import java.util.*;
import java.text.*;
public class HoldingNotificationHarness {
  static JSONArray holdingFixture, quoteFixture;
  static class Notification { static final int PRIORITY_HIGH=1; }
  static class JSONObject extends HashMap<String,Object> {
    JSONObject(){}
    JSONObject(String fixture){
      if(!"quotes".equals(fixture))throw new AssertionError("unexpected response fixture");
      put("msgArray",quoteFixture);
    }
    JSONObject set(String key,Object value){put(key,value);return this;}
    JSONObject optJSONObject(String key){Object x=get(key);return x instanceof JSONObject?(JSONObject)x:null;}
    JSONArray optJSONArray(String key){Object x=get(key);return x instanceof JSONArray?(JSONArray)x:null;}
    String optString(String key,String fallback){Object x=get(key);return x==null?fallback:x.toString();}
    String optString(String key){return optString(key,"");}
    int optInt(String key,int fallback){Object x=get(key);return x instanceof Number?((Number)x).intValue():fallback;}
    long optLong(String key,long fallback){Object x=get(key);return x instanceof Number?((Number)x).longValue():fallback;}
    double optDouble(String key,double fallback){Object x=get(key);return x instanceof Number?((Number)x).doubleValue():fallback;}
    double optDouble(String key){return optDouble(key,Double.NaN);}
  }
  static class JSONArray extends ArrayList<Object> {
    JSONArray(){}
    JSONArray(String fixture){
      if(!"synthetic-holdings".equals(fixture))throw new AssertionError("unexpected holding fixture");
      addAll(holdingFixture);
    }
    JSONArray put(Object value){add(value);return this;}
    int length(){return size();}
    JSONObject optJSONObject(int i){Object x=get(i);return x instanceof JSONObject?(JSONObject)x:null;}
  }
  static class MisResponse {
    static JSONArray rows(JSONObject response){return response.optJSONArray("msgArray");}
  }
  static class SharedPreferences {
    final Map<String,Object> values=new HashMap<>();
    int writes;
    int getInt(String key,int fallback){Object x=values.get(key);return x instanceof Number?((Number)x).intValue():fallback;}
    String getString(String key,String fallback){Object x=values.get(key);return x instanceof String?(String)x:fallback;}
    Editor edit(){return new Editor();}
    class Editor {
      final Map<String,Object> pending=new HashMap<>();
      Editor putInt(String key,int value){pending.put(key,value);return this;}
      void apply(){values.putAll(pending);writes++;}
    }
  }
  boolean enabled=true,declineNextPost,throwOnNotify;
  int requests,posted,history;
  boolean canPostNotifications(){return enabled;}
  String get(String url){requests++;return "quotes";}
  boolean notify(String channel,int id,String title,String body,int priority){
    if(throwOnNotify)throw new SecurityException("permission revoked before submission");
    if(declineNextPost){declineNextPost=false;return false;}
    posted++;return true;
  }
  void recordRiskEvent(SharedPreferences p,String type,String title,String body,long now){history++;}
  METHODS
  static JSONObject holding(String code){return new JSONObject().set("code",code)
      .set("name","synthetic").set("cost",100).set("shares",1);}
  static JSONObject quote(String code,String price){return new JSONObject().set("c",code)
      .set("ex","tse").set("ch",code+".tw").set("d","20261110")
      .set("t","10:04:00").set("z",price).set("y","100").set("v","1");}
  static void check(boolean condition,String why){if(!condition)throw new AssertionError(why);}
  public static void main(String[] args)throws Exception{
    long now=taipeiParser("yyyy-MM-dd HH:mm").parse("2026-11-10 10:05").getTime();
    holdingFixture=new JSONArray().put(holding("1234")).put(holding("5678"));
    quoteFixture=new JSONArray().put(quote("1234","94")).put(quote("5678","94"));
    JSONObject sys=new JSONObject().set("risk",new JSONObject().set("score",0));
    HoldingNotificationHarness app=new HoldingNotificationHarness();
    SharedPreferences prefs=new SharedPreferences();
    prefs.values.put("holdings","synthetic-holdings");
    Map<String,Object> original=new HashMap<>(prefs.values);
    app.enabled=false;
    app.checkHoldings(sys,prefs,"20261110",now);
    check(app.requests==0 && prefs.writes==0,"disabled alert fetched or consumed holdings");
    app.enabled=true;app.declineNextPost=true;
    app.checkHoldings(sys,prefs,"20261110",now);
    check(prefs.values.equals(original) && prefs.writes==0,"declined batch consumed holding severity");
    check(app.posted==0 && app.history==0,"declined batch recorded an alert event");
    app.checkHoldings(sys,prefs,"20261110",now);
    check(app.posted==1 && app.history==1,"declined holding batch could not retry");
    check(prefs.getInt("bg_hold_20261110_1234",0)==2 &&
        prefs.getInt("bg_hold_20261110_5678",0)==2,"successful batch did not commit every symbol");
    int writes=prefs.writes;
    app.checkHoldings(sys,prefs,"20261110",now);
    check(app.posted==1 && prefs.writes==writes,"successful batch lost dedup");
    quoteFixture=new JSONArray().put(quote("1234","90")).put(quote("5678","94"));
    Map<String,Object> prior=new HashMap<>(prefs.values);
    app.throwOnNotify=true;
    try{app.checkHoldings(sys,prefs,"20261110",now);throw new AssertionError("post error swallowed");}
    catch(SecurityException expected){}
    check(prefs.values.equals(prior) && prefs.writes==writes,"throwing post consumed escalation");
    check(app.history==1,"failed escalation recorded an event");
    app.throwOnNotify=false;
    app.checkHoldings(sys,prefs,"20261110",now);
    check(app.posted==2 && app.history==2 && prefs.getInt("bg_hold_20261110_1234",0)==3,
        "failed escalation did not retry");
    check(prefs.getInt("bg_hold_20261110_5678",0)==2,"unaffected symbol severity changed");
    app.checkHoldings(sys,prefs,"20261110",now);
    check(app.posted==2,"successful escalation repeated");
    System.out.println("PASS synthetic production holding batch replay; no device/network/delivery invoked");
  }
}'''.replace('METHODS', bodies)
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / 'HoldingNotificationHarness.java'
            target.write_text(harness)
            result = subprocess.run([java, '-m', 'jdk.compiler/com.sun.tools.javac.Main',
                                     '-d', tmp, str(target)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([java, '-cp', tmp, 'HoldingNotificationHarness'],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
