"""Replay the production market-risk notification state machine on the JVM.

Adapters exercise permission and persistence decisions, not Android delivery.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_android_risk_gate import method

ROOT = pathlib.Path(__file__).resolve().parents[1]


class AndroidRiskNotificationTests(unittest.TestCase):
    def test_permission_denial_does_not_consume_risk_alert_baseline(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('JDK required; provided by Android CI')
        source = (ROOT / 'app/src/main/java/com/jei/stockradar/RiskWorker.java').read_text()
        bodies = '\n'.join(method(source, signature) for signature in (
            'private void checkRisk(', 'private int severity('))
        harness = r'''import java.util.*;
public class RiskNotificationHarness {
  static class Notification { static final int PRIORITY_HIGH=1; }
  static class JSONObject extends HashMap<String,Object> {
    JSONObject set(String key,Object value){put(key,value);return this;}
    JSONObject optJSONObject(String key){Object x=get(key);return x instanceof JSONObject?(JSONObject)x:null;}
    String optString(String key,String fallback){Object x=get(key);return x==null?fallback:x.toString();}
    int optInt(String key,int fallback){Object x=get(key);return x instanceof Number?((Number)x).intValue():fallback;}
    JSONArray optJSONArray(String key){Object x=get(key);return x instanceof JSONArray?(JSONArray)x:null;}
  }
  static class JSONArray extends ArrayList<String> {
    int length(){return size();}
    String optString(int index,String fallback){return index<size()?get(index):fallback;}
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
      Editor putString(String key,String value){pending.put(key,value);return this;}
      void apply(){values.putAll(pending);writes++;}
    }
  }
  boolean enabled;
  boolean throwOnNotify;
  boolean declineNextPost;
  int posted,history;
  boolean canPostNotifications(){return enabled;}
  boolean notify(String channel,int id,String title,String body,int priority){
    if(!enabled)throw new AssertionError("notification attempted while disabled");
    if(throwOnNotify)throw new SecurityException("permission revoked before post");
    if(declineNextPost){declineNextPost=false;return false;}
    posted++;
    return true;
  }
  void recordRiskEvent(SharedPreferences prefs,String type,String title,String body,long now){history++;}
  METHODS
  static JSONObject feed(String level,int score){return new JSONObject()
    .set("updated_at","2026-11-10 10:00")
    .set("risk",new JSONObject().set("level",level).set("score",score));}
  static void check(boolean condition,String message){if(!condition)throw new AssertionError(message);}
  public static void main(String[] args)throws Exception{
    RiskNotificationHarness app=new RiskNotificationHarness();
    SharedPreferences prefs=new SharedPreferences();
    JSONObject orange=feed("orange",68),red=feed("red",90);
    app.enabled=false;
    app.checkRisk(orange,prefs,"20261110",1L);
    app.checkRisk(orange,prefs,"20261110",2L);
    check(app.posted==0 && app.history==0,"disabled notification recorded as posted");
    check(prefs.writes==0 && prefs.values.isEmpty(),"permission denial consumed risk baseline");
    app.enabled=true;
    app.checkRisk(orange,prefs,"20261110",3L);
    check(app.posted==1 && app.history==1,"grant did not retry unchanged orange risk");
    check(prefs.getInt("bg_risk_score",-1)==68,"posted risk baseline missing");
    app.checkRisk(orange,prefs,"20261110",4L);
    check(app.posted==1,"unchanged risk repeated after successful post");
    Map<String,Object> prior=new HashMap<>(prefs.values);int writes=prefs.writes;
    app.enabled=false;
    app.checkRisk(red,prefs,"20261110",5L);
    check(prefs.values.equals(prior) && prefs.writes==writes,"disabled escalation consumed baseline");
    app.enabled=true;
    app.checkRisk(red,prefs,"20261110",6L);
    check(app.posted==2,"red escalation not retried after enablement");
    app.checkRisk(red,prefs,"20261110",7L);
    check(app.posted==2,"red escalation dedup lost");
    app.enabled=false;
    app.checkRisk(red,prefs,"20261111",8L);
    check("20261110".equals(prefs.getString("bg_risk_day","")),"denied daily critical consumed day");
    app.enabled=true;
    app.checkRisk(red,prefs,"20261111",9L);
    check(app.posted==3 && app.history==3,"daily critical not retried after permission grant");
    SharedPreferences fresh=new SharedPreferences();
    app.throwOnNotify=true;
    try {app.checkRisk(red,fresh,"20261112",10L);throw new AssertionError("post failure swallowed");}
    catch(SecurityException expected){}
    check(fresh.values.isEmpty() && fresh.writes==0,"failed post consumed baseline");
    app.throwOnNotify=false;
    app.checkRisk(red,fresh,"20261112",11L);
    check(app.posted==4 && app.history==4,"failed post could not retry");
    SharedPreferences declined=new SharedPreferences();
    app.declineNextPost=true;
    app.checkRisk(red,declined,"20261113",12L);
    check(declined.values.isEmpty() && declined.writes==0,
        "declined risk post consumed alert baseline");
    check(app.posted==4 && app.history==4,"declined risk post recorded as an event");
    app.checkRisk(red,declined,"20261113",13L);
    check(app.posted==5 && app.history==5,"declined risk post could not retry");
    app.checkRisk(red,declined,"20261113",14L);
    check(app.posted==5 && app.history==5,"successful retry lost dedup");
    System.out.println("PASS production risk permission/baseline replay; no device or delivery invoked");
  }
}'''.replace('METHODS', bodies)
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / 'RiskNotificationHarness.java'
            target.write_text(harness)
            result = subprocess.run([java, '-m', 'jdk.compiler/com.sun.tools.javac.Main',
                                     '-d', tmp, str(target)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([java, '-cp', tmp, 'RiskNotificationHarness'],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
