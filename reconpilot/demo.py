"""Reproducible synthetic datasets and independent scenario-label oracle."""
from pathlib import Path
import csv, json
from .engine import SCHEMA, read_csv

AS_OF = "2026-12-29T12:00:00+00:00"
OLD = "2026-12-23T10:00:00+00:00"
PAID = "2026-12-23T11:00:00+00:00"
SETTLED = "2026-12-24T10:00:00+00:00"
RECENT = "2026-12-29T08:00:00+00:00"
SCENARIOS = ("clean", "missing_settlement", "duplicate_capture", "fee_mismatch", "net_mismatch",
             "over_refund", "stale_refund", "not_due", "partial_payment", "orphan_settlement",
             "duplicate_settlement", "gross_mismatch", "unpaid", "failed_refund", "orphan_refund", "clean_split")

def row(**fields): return fields

def fixture(index, scenario):
    n = f"{index:03d}"
    oid, pid = f"ORD-{n}",f"PAY-{n}"
    amount = 100000 + index*5000
    fee = amount*2//100
    o = row(order_id=oid,amount_paise=amount,currency="INR",created_at=OLD)
    p = row(payment_id=pid,order_id=oid,amount_paise=amount,currency="INR",status="CAPTURED",created_at=PAID)
    s = row(settlement_id=f"SET-{n}",payment_id=pid,gross_paise=amount,fee_paise=fee,net_paise=amount-fee,currency="INR",settled_at=SETTLED)
    r = row(refund_id=f"REF-{n}",payment_id=pid,amount_paise=amount//4,currency="INR",status="PROCESSED",requested_at=SETTLED)
    data = {"orders":[o],"payments":[p],"refunds":[],"settlements":[s]}
    expected = set()
    if scenario == "missing_settlement":
        data["settlements"] = []
        expected.add(("SETTLEMENT_MISSING",pid))
    elif scenario == "duplicate_capture":
        p2 = {**p,"payment_id":pid+"-B"}
        s2 = {**s,"settlement_id":s["settlement_id"]+"-B","payment_id":p2["payment_id"]}
        data["payments"].append(p2); data["settlements"].append(s2)
        expected.add(("DUPLICATE_CAPTURE",oid))
    elif scenario == "fee_mismatch":
        s["fee_paise"] += 500; s["net_paise"] -= 500
        expected.add(("SETTLEMENT_FEE_MISMATCH",pid))
    elif scenario == "net_mismatch":
        s["net_paise"] -= 700
        expected.add(("SETTLEMENT_NET_MISMATCH",pid))
    elif scenario == "over_refund":
        data["refunds"] = [{**r,"amount_paise":amount},{**r,"refund_id":r["refund_id"]+"-B","amount_paise":1000}]
        expected.add(("REFUND_OVERPAYMENT",pid))
    elif scenario == "stale_refund":
        r["status"]="PENDING"; data["refunds"]=[r]
        expected.add(("REFUND_OVERDUE",r["refund_id"]))
    elif scenario == "not_due":
        p["created_at"]=RECENT; data["settlements"]=[]
    elif scenario == "partial_payment":
        p["amount_paise"]-=10000; s["gross_paise"]-=10000; s["fee_paise"]-=200; s["net_paise"]-=9800
        expected.add(("ORDER_AMOUNT_MISMATCH",oid))
    elif scenario == "orphan_settlement":
        unlinked = {**s,"settlement_id":s["settlement_id"]+"-X","payment_id":pid+"-X"}
        data["settlements"].append(unlinked)
        expected.add(("ORPHAN_SETTLEMENT",unlinked["settlement_id"]))
    elif scenario == "duplicate_settlement":
        data["settlements"].append({**s,"settlement_id":s["settlement_id"]+"-B"})
        expected.add(("SETTLEMENT_DUPLICATE",pid))
    elif scenario == "gross_mismatch":
        s["gross_paise"]-=900; s["net_paise"]-=900
        expected.add(("SETTLEMENT_GROSS_MISMATCH",pid))
    elif scenario == "unpaid":
        p["status"]="FAILED"; data["settlements"]=[]
        expected.add(("ORDER_UNPAID",oid))
    elif scenario == "failed_refund":
        r["status"]="FAILED"; data["refunds"]=[r]
        expected.add(("REFUND_FAILED",r["refund_id"]))
    elif scenario == "orphan_refund":
        r["payment_id"]=pid+"-X"; data["refunds"]=[r]
        expected.add(("ORPHAN_REFUND",r["refund_id"]))
    elif scenario == "clean_split":
        half=amount//2; f=half*2//100
        p["amount_paise"]=half
        p2={**p,"payment_id":pid+"-B","amount_paise":amount-half}
        s.update(gross_paise=half,fee_paise=f,net_paise=half-f)
        g=p2["amount_paise"]; f2=(g*200+5000)//10000
        data["payments"].append(p2)
        data["settlements"].append({**s,"settlement_id":s["settlement_id"]+"-B","payment_id":p2["payment_id"],"gross_paise":g,"fee_paise":f2,"net_paise":g-f2})
    elif scenario != "clean": raise ValueError(scenario)
    return data, expected

def combined(n=48):
    data={k:[] for k in SCHEMA}; expected=set(); scenarios=[]
    for index in range(1,n+1):
        scenario=SCENARIOS[(index-1)%len(SCENARIOS)]
        subset,truth=fixture(index,scenario)
        for k,rows in subset.items(): data[k].extend(rows)
        expected.update(truth)
        scenarios.append({"index":index,"scenario":scenario,"expected":[list(x) for x in sorted(truth)]})
    return data,expected,scenarios

def write_demo(target):
    target=Path(target); target.mkdir(parents=True,exist_ok=True)
    data,truth,scenarios=combined()
    for kind in SCHEMA:
        with (target/(kind+".csv")).open("w",newline="",encoding="utf-8") as f:
            writer=csv.DictWriter(f,fieldnames=SCHEMA[kind]); writer.writeheader();writer.writerows(data[kind])
    (target/"labels.json").write_text(json.dumps({"as_of":AS_OF,"scenarios":scenarios},indent=2)+"\n")

def load_demo(target):
    return {k:read_csv(k,(Path(target)/(k+".csv")).read_bytes()) for k in SCHEMA}

if __name__=="__main__":
    write_demo(Path(__file__).resolve().parents[1]/"sample")
