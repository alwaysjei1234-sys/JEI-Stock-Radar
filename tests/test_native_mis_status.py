"""Execute the native MIS envelope check; no Android/network/device invoked."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JAVA = ROOT / 'app/src/main/java/com/jei/stockradar'


class NativeMisStatusTests(unittest.TestCase):
    def test_service_errors_never_yield_quote_rows(self):
        java = shutil.which('java')
        if not java:
            self.skipTest('JDK required; provided by Android CI')
        activity = (JAVA / 'MainActivity.java').read_text()
        worker = (JAVA / 'RiskWorker.java').read_text()
        source = (JAVA / 'MisResponse.java').read_text()
        self.assertIn('MisResponse.rows(part)', activity)
        self.assertIn('MisResponse.rows(new JSONObject(get(url)))', worker)
        adapter = '''package org.json;
import java.util.HashMap;
public class JSONObject extends HashMap<String,Object> {
  public JSONObject set(String k,Object v){put(k,v);return this;}
  public Object opt(String k){return get(k);}
  public JSONArray optJSONArray(String k){Object v=get(k);return v instanceof JSONArray?(JSONArray)v:null;}
}'''
        harness = '''package com.jei.stockradar;
import org.json.*;
class MisHarness {
  static void check(boolean ok,String message){if(!ok)throw new AssertionError(message);}
  static boolean rejected(JSONObject value){
    try {return MisResponse.rows(value)==null;} catch(IllegalArgumentException e){return true;}
  }
  public static void main(String[] args){
    JSONArray quotes=new JSONArray().put(new JSONObject().set("c","2330").set("ch","2330.tw"));
    check(rejected(new JSONObject().set("rtcode","5000").set("msgArray",quotes)),
        "MIS rejected status still yielded quotes");
    for(Object status:new Object[]{null,"",0,true,"0"," 0000","0000 "})
      check(rejected(new JSONObject().set("rtcode",status).set("msgArray",quotes)),
          "malformed status yielded quotes: "+status);
    check(rejected(new JSONObject().set("msgArray",quotes)),"missing status accepted");
    check(rejected(null),"null response accepted");
    for(Object rows:new Object[]{null,"[]",new JSONObject(),true})
      check(rejected(new JSONObject().set("rtcode","0000").set("msgArray",rows)),
          "malformed quote array accepted");
    check(MisResponse.rows(new JSONObject().set("rtcode","0000").set("msgArray",quotes))==quotes,
        "valid response changed quote rows");
    JSONArray empty=new JSONArray();
    check(MisResponse.rows(new JSONObject().set("rtcode","0000").set("msgArray",empty))==empty,
        "successful empty response was rejected");
    System.out.println("PASS real native MIS envelope gate");
  }
}'''
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            files = {'MisResponse.java': source, 'JSONObject.java': adapter,
                     'JSONArray.java': ('package org.json; public class JSONArray extends java.util.ArrayList<Object> {'
                                        'public JSONArray put(Object v){add(v);return this;}}'),
                     'MisHarness.java': harness}
            for name, text in files.items():
                (root / name).write_text(text)
            result = subprocess.run([java, '-m', 'jdk.compiler/com.sun.tools.javac.Main',
                                     '-d', directory, *[str(root / n) for n in files]],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([java, '-cp', directory, 'com.jei.stockradar.MisHarness'],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
