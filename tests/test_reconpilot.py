import csv, io, json, os, tempfile, unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from reconpilot.engine import fee, read_csv, reconcile, Policy, SCHEMA
from reconpilot.demo import combined, fixture, AS_OF, load_demo
from reconpilot.agent import investigate
from reconpilot import server

ROOT=Path(__file__).resolve().parents[1]

def parse(data):
    out={}
    for kind,rows in data.items():
        s=io.StringIO(); w=csv.DictWriter(s,fieldnames=SCHEMA[kind]);w.writeheader();w.writerows(rows)
        out[kind]=read_csv(kind,s.getvalue())
    return out

def report_for(scenario,index=1,policy=None):
    data,expected=fixture(index,scenario)
    return reconcile(parse(data),policy or Policy(),AS_OF),expected

class EngineTest(unittest.TestCase):
    def test_curated_scenarios(self):
        data,truth,scenarios=combined()
        for item in scenarios:
            with self.subTest(case=item["index"],scenario=item["scenario"]):
                report,expected=report_for(item["scenario"],item["index"])
                actual={(x["code"],x["entity"]) for x in report["findings"]}
                self.assertEqual(actual,expected)
        combined_report=reconcile(parse(data),Policy(),AS_OF)
        self.assertEqual({(x["code"],x["entity"]) for x in combined_report["findings"]},truth)
        self.assertEqual(len(combined_report["findings"]),len(truth))

    def test_fixture_matches_zip(self):
        data,truth,_=combined()
        report=reconcile(load_demo(ROOT/"sample"),Policy(),AS_OF)
        self.assertEqual({(x["code"],x["entity"]) for x in report["findings"]},truth)

    def test_fee_rounding(self):
        self.assertEqual(fee(25,200),1)
        self.assertEqual(fee(24,200),0)
        self.assertEqual(fee(105000,200),2100)

    def test_case_evidence_and_amount(self):
        report,_=report_for("duplicate_capture")
        f=report["findings"][0]
        self.assertEqual(f["delta_paise"],105000)
        self.assertEqual(len(f["evidence"]),3)
        self.assertEqual({r["_ref"] for r in f["evidence"]},{"orders:ORD-001","payments:PAY-001","payments:PAY-001-B"})

    def test_missing_not_due_boundary(self):
        report,_=report_for("not_due")
        self.assertEqual(report["summary"]["settlements_not_due"],1)
        d,_=fixture(1,"not_due")
        d["payments"][0]["created_at"]="2026-12-27T12:00:00Z"
        r=reconcile(parse(d),Policy(),AS_OF)
        self.assertEqual(r["findings"][0]["code"],"SETTLEMENT_MISSING")

    def test_refund_policy_override(self):
        r,_=report_for("stale_refund",policy=Policy(refund_hours=240))
        self.assertEqual(r["findings"],[])

    def test_orphan_payment(self):
        d,_=fixture(1,"clean");d["orders"]=[]
        r=reconcile(parse(d),Policy(),AS_OF)
        self.assertEqual([x["code"] for x in r["findings"]],["ORPHAN_PAYMENT"])

    def test_timestamp_mismatch(self):
        d,_=fixture(1,"clean");d["settlements"][0]["settled_at"]="2026-12-23T09:00:00Z"
        r=reconcile(parse(d),Policy(),AS_OF)
        self.assertEqual([x["code"] for x in r["findings"]],["TIMESTAMP_MISMATCH"])

    def test_unexpected_payment_flows(self):
        d,_=fixture(1,"clean"); d["payments"][0]["status"]="FAILED"
        d["refunds"]=[{"refund_id":"R1","payment_id":"PAY-001","amount_paise":1000,"currency":"INR","status":"PROCESSED","requested_at":"2026-12-24T10:00:00Z"}]
        r=reconcile(parse(d),Policy(),AS_OF)
        self.assertEqual({f["code"] for f in r["findings"]},{"ORDER_UNPAID","UNEXPECTED_SETTLEMENT","UNEXPECTED_REFUND"})

    def test_duplicate_id_rejected(self):
        d,_=fixture(1,"clean");d["orders"]*=2
        with self.assertRaisesRegex(ValueError,"duplicate"):parse(d)

    def test_invalid_columns_and_money(self):
        with self.assertRaisesRegex(ValueError,"headers"):read_csv("orders","x,y\na,b\n")
        d,_=fixture(1,"clean");d["orders"][0]["amount_paise"]="10.01"
        with self.assertRaisesRegex(ValueError,"integer"):parse(d)

    def test_invalid_currency_and_time(self):
        d,_=fixture(1,"clean");d["orders"][0]["currency"]="USD"
        with self.assertRaisesRegex(ValueError,"only INR"):parse(d)
        d,_=fixture(1,"clean");d["orders"][0]["created_at"]="2026-12-23"
        with self.assertRaisesRegex(ValueError,"timestamp"):parse(d)

    def test_after_cutoff_rejected(self):
        d,_=fixture(1,"clean");d["payments"][0]["created_at"]="2026-12-30T00:00:00Z"
        with self.assertRaisesRegex(ValueError,"after"):reconcile(parse(d),Policy(),AS_OF)

    def test_deterministic_order_ids(self):
        d,truth,_=combined()
        p=parse(d);rev={k:list(reversed(v)) for k,v in p.items()}
        a=reconcile(p,Policy(),AS_OF);b=reconcile(rev,Policy(),AS_OF)
        self.assertEqual(a,b)

class AgentTest(unittest.TestCase):
    def setUp(self):
        r,_=report_for("duplicate_capture"); self.f=r["findings"][0]; self.policy=r["policy"]
    def test_rules_mode(self):
        out=investigate(self.f,self.policy)
        self.assertEqual(out["mode"],"RULES_ONLY");self.assertEqual(len(out["trace"]),5)
    def test_valid_mock_model_then_allowed(self):
        def model(c,k,m):
            return {"hypothesis":"Possible repeated capture; verify source attempts.","next_action":"COMPARE_GATEWAY_ATTEMPTS",
                    "missing_evidence":"Provider attempt logs", "citations":c["source_refs"][:2]}
        # This tests validation/integration contract only, not live Gemini.
        out=investigate(self.f,self.policy,use_ai=True,synthetic=True,model_call=model)
        self.assertEqual(out["mode"],"GEMINI")
    def test_invalid_model_fallback(self):
        def model(c,k,m):
            return {"hypothesis":"Unsafe","next_action":"EXECUTE_REFUND","missing_evidence":"none","citations":["payments:fake"]}
        out=investigate(self.f,self.policy,use_ai=True,synthetic=True,model_call=model)
        self.assertEqual(out["mode"],"RULES_ONLY")
    def test_false_citation_rejected(self):
        def model(c,k,m):
            return {"hypothesis":"Unknown","next_action":"COMPARE_GATEWAY_ATTEMPTS","missing_evidence":"Logs","citations":["payments:fake"]}
        self.assertEqual(investigate(self.f,self.policy,use_ai=True,synthetic=True,model_call=model)["mode"],"RULES_ONLY")
    def test_upload_not_sent(self):
        def model(*_): raise AssertionError("uploaded data must never leave server")
        out=investigate(self.f,self.policy,use_ai=True,synthetic=False,model_call=model)
        self.assertEqual(out["mode"],"RULES_ONLY")

class APITest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=server.DB;server.DB=Path(self.tmp.name)/"test.sqlite3"
        self.client=TestClient(server.app)
    def tearDown(self):
        server.DB=self.old;self.tmp.cleanup()
    def test_demo_investigate_review_export_delete(self):
        res=self.client.post("/api/demo");self.assertEqual(res.status_code,200,res.text)
        result=res.json();rid=result["run_id"];f=result["findings"][0]
        path=f"/api/runs/{rid}/cases/{f['id']}"
        self.assertEqual(self.client.post(path+"/review",json={"decision":"APPROVED","note":"No proposal","expected_version":0}).status_code,409)
        r=self.client.post(path+"/investigate",json={"expected_version":0,"use_ai":False})
        self.assertEqual(r.status_code,200,r.text); f=next(x for x in r.json()["findings"] if x["id"]==f["id"])
        self.assertEqual(f["status"],"PROPOSED")
        self.assertEqual(self.client.post(path+"/investigate",json={"expected_version":0}).status_code,409)
        approved=self.client.post(path+"/review",json={"decision":"APPROVED","note":"Check gateway evidence","expected_version":1})
        self.assertEqual(approved.status_code,200,approved.text)
        self.assertEqual(self.client.post(path+"/investigate",json={"expected_version":2}).status_code,409)
        exported=self.client.get(f"/api/runs/{rid}/export")
        self.assertEqual(exported.status_code,200);self.assertEqual(exported.json()["audit"][0]["event"],"APPROVED")
        self.assertEqual(self.client.delete(f"/api/runs/{rid}").status_code,200)
        self.assertEqual(self.client.get(f"/api/runs/{rid}").status_code,404)
    def test_upload_and_ai_policy(self):
        files={k:(k+".csv",(ROOT/"sample"/(k+".csv")).read_bytes(),"text/csv") for k in SCHEMA}
        res=self.client.post("/api/reconcile",files=files,data={"as_of":AS_OF})
        self.assertEqual(res.status_code,200,res.text);d=res.json();self.assertFalse(d["synthetic"])
        f=d["findings"][0]
        result=self.client.post(f"/api/runs/{d['run_id']}/cases/{f['id']}/investigate",json={"expected_version":0,"use_ai":True})
        self.assertEqual(result.status_code,200);self.assertEqual(next(x for x in result.json()["findings"] if x["id"]==f["id"])["proposal"]["mode"],"RULES_ONLY")
    def test_invalid_upload(self):
        files={k:(k+".csv",b"x,y\n1,2","text/csv") for k in SCHEMA}
        self.assertEqual(self.client.post("/api/reconcile",files=files,data={"as_of":AS_OF}).status_code,400)
    def test_run_isolation(self):
        a=self.client.post("/api/demo").json();b=self.client.post("/api/demo").json()
        self.assertNotEqual(a["run_id"],b["run_id"])
        fid=a["findings"][0]["id"]
        self.client.post(f"/api/runs/{a['run_id']}/cases/{fid}/investigate",json={"expected_version":0})
        self.assertEqual(self.client.get(f"/api/runs/{b['run_id']}").json()["findings"][0]["status"],"OPEN")
    def test_index(self):
        r=self.client.get("/");self.assertEqual(r.status_code,200);self.assertIn("ReconPilot",r.text)
        self.assertEqual(self.client.get("/static/app.js").status_code,200)

if __name__=="__main__":
    unittest.main()
