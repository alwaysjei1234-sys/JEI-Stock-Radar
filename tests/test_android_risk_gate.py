"""Run the native risk gate body on a JVM; JSON adapter covers only used accessors.

This is a gate replay, not an Android notification/device delivery test.
"""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def method(source, signature):
    start = source.index('    ' + signature)
    brace = source.index('{', start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


class AndroidRiskGateTests(unittest.TestCase):
    def test_native_gate_respects_market_suspensions(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('Java compiler runtime required; available in Android CI')
        source = (ROOT / 'app/src/main/java/com/jei/stockradar/RiskWorker.java').read_text()
        signatures = ('private static SimpleDateFormat taipeiParser(',
                      'private static String taipeiFormat(',
                      'static boolean taipeiMarketOpen(',
                      'static boolean trustedLiveFeed(',
                      'static boolean trustedExecutedTrade(',
                      'static JSONObject lastExecution(',
                      'private static double toDouble(')
        bodies = '\n'.join(method(source, s) for s in signatures)
        bodies += '\n' + method(source, 'static JSONArray unambiguousTrades(')
        holdings = method(source, 'private void checkHoldings(')
        self.assertLess(holdings.index('unambiguousTrades(quotes, now)'),
                        holdings.index('prefs.edit().putInt(key, severity)'))
        # Compile the actual production freshness constant into the extracted
        # JVM harness rather than silently testing a separate threshold.
        constants = [line.strip() for line in source.splitlines()
                     if 'MAX_LIVE_LAG_MILLIS =' in line]
        self.assertEqual(len(constants), 1)
        bodies = constants[0] + '\n' + bodies
        harness = '''import java.text.*;
import java.util.*;
public class NativeRiskGateHarness {
  // Minimal adapter, not a replacement for Android org.json or its parser.
  static class JSONObject extends HashMap<String,Object> {
    JSONObject set(String k,Object v){put(k,v);return this;}
    Object opt(String k){return get(k);}
    boolean has(String k){return containsKey(k);}
    JSONObject optJSONObject(String k){Object v=get(k);return v instanceof JSONObject?(JSONObject)v:null;}
    String optString(String k,String d){Object v=get(k);return v==null?d:v.toString();}
    boolean optBoolean(String k,boolean d){Object v=get(k);return v instanceof Boolean?(Boolean)v:
      "true".equalsIgnoreCase(String.valueOf(v))?true:"false".equalsIgnoreCase(String.valueOf(v))?false:d;}
  }
  static class JSONArray extends ArrayList<Object> {
    JSONArray put(Object v){add(v);return this;}
    int length(){return size();}
    JSONObject optJSONObject(int i){Object v=get(i);return v instanceof JSONObject?(JSONObject)v:null;}
  }
  METHODS
  static JSONObject feed(){return new JSONObject().set("data_date","2026-11-10")
    .set("updated_at","2026-11-10 10:00")
    .set("risk",new JSONObject().set("actionable",true).set("as_of","2026-11-10").set("score",68))
    .set("market",new JSONObject().set("mode","盤中即時").set("stale",false)
      .set("live_valid",true).set("live_count",700).set("close_count",2000));}
  static void check(boolean ok,String why){if(!ok)throw new AssertionError(why);}
  public static void main(String[] args)throws Exception{
    long now=taipeiParser("yyyy-MM-dd HH:mm").parse("2026-11-10 10:05").getTime();
    JSONObject valid=feed();check(trustedLiveFeed(valid,now),"valid feed rejected");
    for(Object score:new Object[]{null,true,false,"68","",new JSONObject(),-1,101,
        Double.NaN,Double.POSITIVE_INFINITY,Double.NEGATIVE_INFINITY,4294967364L}) {
      JSONObject malformed=feed();malformed.optJSONObject("risk").set("score",score);
      check(!trustedLiveFeed(malformed,now),"invalid risk score admitted: "+score);
    }
    JSONObject missingScore=feed();missingScore.optJSONObject("risk").remove("score");
    check(!trustedLiveFeed(missingScore,now),"missing risk score admitted");
    for(Number score:new Number[]{0,55,68,100,68.0,68.5}) {
      JSONObject allowed=feed();allowed.optJSONObject("risk").set("score",score);
      check(trustedLiveFeed(allowed,now),"valid numeric risk score rejected: "+score);
    }
    // Explicit safety flags must be JSON booleans, as in the LINE gate.
    // Missing legacy fields remain optional; malformed fields cannot grant permission.
    for(String field:new String[]{"historical_readonly","no_new_picks","actionable","risk.actionable"}) {
      boolean enabling=field.equals("actionable") || field.equals("risk.actionable");
      for(Object flag:new Object[]{null,"true","false",0,1,"",new JSONObject()}) {
        JSONObject malformed=feed();
        JSONObject target=malformed.optJSONObject(field.equals("risk.actionable")?"risk":"market");
        target.set(field.equals("risk.actionable")?"actionable":field,flag);
        check(!trustedLiveFeed(malformed,now),"malformed safety flag admitted: "+field+"="+flag);
      }
      JSONObject allowed=feed();
      JSONObject target=allowed.optJSONObject(field.equals("risk.actionable")?"risk":"market");
      String key=field.equals("risk.actionable")?"actionable":field;
      target.set(key,enabling);
      check(trustedLiveFeed(allowed,now),"valid safety flag rejected: "+field);
      target.set(key,!enabling);
      check(!trustedLiveFeed(allowed,now),"explicit suspension ignored: "+field);
      target.remove(key);
      check(trustedLiveFeed(allowed,now),"missing legacy safety flag rejected: "+field);
    }
    JSONObject conflicting=feed();conflicting.optJSONObject("market").set("market_data_as_of","2026-11-09");
    check(!trustedLiveFeed(conflicting,now),"contradictory quote source date still alerts");
    for(Object sourceDate:new Object[]{"",null,20261110,true,"2026-11-10T10:00:00+08:00"}) {
      conflicting=feed();conflicting.optJSONObject("market").set("market_data_as_of",sourceDate);
      check(!trustedLiveFeed(conflicting,now),"invalid explicit source date still alerts: "+sourceDate);
    }
    valid=feed();valid.optJSONObject("market").set("market_data_as_of","2026-11-10");
    check(trustedLiveFeed(valid,now),"matching source date rejected");
    JSONObject blocked=feed();blocked.optJSONObject("risk").set("actionable",false);
    check(!trustedLiveFeed(blocked,now),"risk.actionable=false still alerts");
    blocked=feed();blocked.optJSONObject("market").set("no_new_picks",true);
    check(!trustedLiveFeed(blocked,now),"market.no_new_picks=true still alerts");
    blocked=feed();blocked.remove("risk");check(!trustedLiveFeed(blocked,now),"missing risk still alerts");
    blocked=feed();blocked.set("risk","invalid");check(!trustedLiveFeed(blocked,now),"malformed risk still alerts");
    // Legacy risk objects remain compatible, as in LINE's explicit-stop policy.
    valid=feed();valid.optJSONObject("risk").remove("actionable");
    check(trustedLiveFeed(valid,now),"legacy risk object rejected");
    blocked=feed();blocked.optJSONObject("market").set("stale",true);
    check(!trustedLiveFeed(blocked,now),"stale snapshot still alerts");
    blocked=feed();blocked.optJSONObject("market").set("live_count",499);
    check(!trustedLiveFeed(blocked,now),"sparse snapshot still alerts");
    blocked=feed();blocked.optJSONObject("market").set("live_count",699).set("live_coverage_pct",100);
    check(!trustedLiveFeed(blocked,now),"reported coverage must not override the trade count");
    blocked=feed();blocked.optJSONObject("market").set("live_count",699.9);
    check(!trustedLiveFeed(blocked,now),"fractional trade count still alerts");
    blocked=feed();blocked.optJSONObject("market").set("live_count",2001);
    check(!trustedLiveFeed(blocked,now),"more live trades than listed symbols still alerts");
    blocked=feed();blocked.optJSONObject("market").remove("close_count");
    check(!trustedLiveFeed(blocked,now),"missing denominator still alerts");
    blocked=feed();blocked.optJSONObject("market").set("historical_readonly",true);
    check(!trustedLiveFeed(blocked,now),"historical feed still alerts");
    blocked=feed();blocked.optJSONObject("market").set("session_status","休市");
    check(!trustedLiveFeed(blocked,now),"closed exchange still alerts");
    blocked=feed();blocked.optJSONObject("market").set("actionable",false);
    check(!trustedLiveFeed(blocked,now),"market.actionable=false still alerts");
    valid=feed();valid.set("updated_at","2026-11-10 09:55");
    check(trustedLiveFeed(valid,now),"exact 10-minute snapshot rejected");
    blocked=feed();blocked.set("updated_at","2026-11-10 09:54");
    check(!trustedLiveFeed(blocked,now),"11-minute snapshot still alerts");
    blocked=feed();blocked.optJSONObject("risk").set("as_of","2026-11-09");
    check(!trustedLiveFeed(blocked,now),"yesterday risk in today's feed still alerts");
    blocked=feed();blocked.optJSONObject("risk").remove("as_of");
    check(!trustedLiveFeed(blocked,now),"undated risk still alerts");
    blocked=feed();blocked.set("updated_at","2026-11-10 09:00");
    check(!trustedLiveFeed(blocked,now),"old snapshot still alerts");
    blocked=feed();blocked.set("data_date","2026-11-09");
    check(!trustedLiveFeed(blocked,now),"yesterday still alerts");
    check(!trustedLiveFeed(feed(),taipeiParser("yyyy-MM-dd HH:mm").parse("2026-11-10 14:00").getTime()),"closed session still alerts");
    // A recent check clock must itself belong to a trading session.
    long openingFeed=taipeiParser("yyyy-MM-dd HH:mm").parse("2026-11-10 09:05").getTime();
    blocked=feed();blocked.set("updated_at","2026-11-10 08:59");
    check(!trustedLiveFeed(blocked,openingFeed),"preopen snapshot still authorizes native alerts");
    valid=feed();valid.set("updated_at","2026-11-10 09:00");
    check(trustedLiveFeed(valid,openingFeed),"opening snapshot rejected");
    for(String stamp:new String[]{"2026-11-10 10:00Z","2026-11-10 10:00 trailing",
        "2026-11-10 10:00:00","2026-11-10 9:59","2026-11-10 010:00"}) {
      blocked=feed();blocked.set("updated_at",stamp);
      check(!trustedLiveFeed(blocked,now),"partially parsed timestamp still alerts: "+stamp);
    }
    long nearClose=taipeiParser("yyyy-MM-dd HH:mm").parse("2026-11-10 13:29").getTime();
    blocked=feed();blocked.set("updated_at","2026-11-10 13:30");
    check(!trustedLiveFeed(blocked,nearClose),"postclose snapshot borrowed future-clock allowance");
    valid=feed();valid.set("updated_at","2026-11-10 13:29");
    check(trustedLiveFeed(valid,nearClose),"last trading minute rejected");
    valid=feed();valid.set("updated_at","2026-11-10 10:07");
    check(trustedLiveFeed(valid,now),"exact two-minute future tolerance rejected");
    blocked=feed();blocked.set("updated_at","2026-11-10 10:08");
    check(!trustedLiveFeed(blocked,now),"three-minute future snapshot accepted");
    JSONObject trade=new JSONObject().set("d","20261110").set("t","10:04:00")
      .set("z","90").set("y","100").set("v","1234")
      .set("c","2330").set("ex","tse").set("ch","2330.tw");
    check(trustedExecutedTrade(trade,now),"valid executed trade rejected");
    JSONObject misbound=new JSONObject();misbound.putAll(trade);misbound.set("ch","2603.tw");
    check(unambiguousTrades(new JSONArray().put(misbound),now).length()==0,
        "standalone mismatched instrument admitted to holding alerts");
    for(String field:new String[]{"c","ex","ch"}) {
      for(String value:new String[]{"", "wrong", field.equals("c")?"2603":
          field.equals("ex")?"TWSE":"2603.tw"}) {
        JSONObject bad=new JSONObject();bad.putAll(trade);bad.set(field,value);
        check(!trustedExecutedTrade(bad,now),"mismatched trade identity accepted: "+field+"="+value);
      }
      JSONObject missing=new JSONObject();missing.putAll(trade);missing.remove(field);
      check(!trustedExecutedTrade(missing,now),"missing identity accepted: "+field);
    }
    for(String[] identity:new String[][]{{"6150","otc"},{"006208","tse"},{"00637L","tse"}}) {
      JSONObject validIdentity=new JSONObject();validIdentity.putAll(trade);
      validIdentity.set("c",identity[0]).set("ch",identity[0]+".tw").set("ex",identity[1]);
      check(trustedExecutedTrade(validIdentity,now),"valid stock/ETF identity rejected");
    }
    for(String volume:new String[]{"0","-1","-","NaN","Infinity","1e309",""}){
      trade.set("v",volume);
      check(!trustedExecutedTrade(trade,now),"unexecuted/nonfinite volume accepted: "+volume);
    }
    trade.remove("v");check(!trustedExecutedTrade(trade,now),"missing volume accepted");
    trade.set("v","1234");
    for(String field:new String[]{"z","y"}){
      String original=trade.optString(field,"");
      for(String price:new String[]{"0","-1","-","NaN","Infinity","1e309",""}){
        trade.set(field,price);
        check(!trustedExecutedTrade(trade,now),"invalid price accepted: "+field+"="+price);
      }
      trade.set(field,original);
    }
    trade.set("t","09:56:00");check(!trustedExecutedTrade(trade,now),"old execution accepted");
    trade.set("t","10:04:00").set("d","20261109");
    check(!trustedExecutedTrade(trade,now),"yesterday execution accepted");
    JSONObject book=new JSONObject().set("d","20261110").set("t","10:04:30")
      .set("z","-").set("y","100").set("v","99999")
      .set("c","2330").set("ex","tse").set("ch","2330.tw")
      .set("trade",new JSONObject().set("t","10:04:00").set("z","90").set("v","1"));
    check(trustedExecutedTrade(book,now),"fresh nested execution skipped");
    check("90".equals(lastExecution(book).optString("z","")),"holding price not nested execution");
    JSONObject nested=book.optJSONObject("trade");
    nested.set("t","09:40:00");
    check(!trustedExecutedTrade(book,now),"old trade borrowed fresh book time");
    nested.set("t","10:04:40");
    check(!trustedExecutedTrade(book,now),"trade after book timestamp accepted");
    nested.set("t","10:04:00").set("d","20261109");
    check(!trustedExecutedTrade(book,now),"nested date mismatch accepted");
    nested.remove("d");nested.set("v","0");
    check(!trustedExecutedTrade(book,now),"nested zero volume borrowed book volume");
    nested.set("v","1").set("z","Infinity");
    check(!trustedExecutedTrade(book,now),"nonfinite nested price accepted");
    nested.set("z","90");book.set("z","NaN");
    check(!trustedExecutedTrade(book,now),"malformed primary price used nested fallback");
    book.set("z","-").set("t","99:00:00");
    check(!trustedExecutedTrade(book,now),"invalid book clock accepted");
    book.set("t","10:04:30");nested.set("t","08:59:00");
    long opening=taipeiParser("yyyy-MM-dd HH:mm").parse("2026-11-10 09:01").getTime();
    check(!trustedExecutedTrade(book,opening),"preopen trade accepted");
    nested.set("t","10:04:00");check(trustedExecutedTrade(book,now),"restored nested trade rejected");

    trade.set("d","20261110").set("t","10:04:00")
      .set("c","2330").set("ex","tse").set("ch","2330.tw");
    JSONObject conflict=new JSONObject();conflict.putAll(trade);conflict.set("z","110");
    for(JSONArray rows:new JSONArray[]{new JSONArray().put(trade).put(conflict),
        new JSONArray().put(conflict).put(trade)}) {
      check(unambiguousTrades(rows,now).length()==0,"conflicting prices admitted by response order");
    }
    check(unambiguousTrades(new JSONArray().put(trade).put(conflict).put(trade),now).length()==0,
        "later matching duplicate revived conflicted symbol");
    for(String field:new String[]{"y","t","ex"}) {
      JSONObject changed=new JSONObject();changed.putAll(trade);
      changed.set(field,field.equals("y")?"99":field.equals("t")?"10:03:00":"otc");
      check(unambiguousTrades(new JSONArray().put(trade).put(changed),now).length()==0,
          "conflicting identity/execution admitted: "+field);
    }
    JSONObject wrongChannel=new JSONObject();wrongChannel.putAll(trade);wrongChannel.set("ch","9999.tw");
    check(unambiguousTrades(new JSONArray().put(wrongChannel),now).length()==0,
        "standalone mismatched channel admitted");
    check(unambiguousTrades(new JSONArray().put(wrongChannel).put(trade),now).length()==1,
        "invalid identity displaced valid trade");
    JSONObject identical=new JSONObject();identical.putAll(trade);identical.set("z","90.0");
    check(unambiguousTrades(new JSONArray().put(trade).put(identical),now).length()==1,
        "equivalent duplicate rejected");
    JSONObject other=new JSONObject();other.putAll(trade);other.set("c","2603").set("ch","2603.tw");
    check(unambiguousTrades(new JSONArray().put(trade).put(conflict).put(other),now).length()==1,
        "one conflict suppressed unrelated symbol");
    JSONObject stale=new JSONObject();stale.putAll(trade);stale.set("t","09:40:00");
    check(unambiguousTrades(new JSONArray().put(stale).put(trade),now).length()==1,
        "invalid stale duplicate erased valid trade");
    book.set("c","2330").set("ex","tse").set("ch","2330.tw");
    check(unambiguousTrades(new JSONArray().put(book).put(trade),now).length()==1,
        "matching nested execution rejected because book time differs");

    System.out.println("PASS native risk gate replays; no notification/network/device invoked");
  }
}'''.replace('METHODS', bodies)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'NativeRiskGateHarness.java'
            path.write_text(harness)
            result = subprocess.run([java, '-m', 'jdk.compiler/com.sun.tools.javac.Main',
                                     '-d', tmp, str(path)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([java, '-cp', tmp, 'NativeRiskGateHarness'],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
