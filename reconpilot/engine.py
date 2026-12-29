"""Pure deterministic reconciliation: integer paise, explicit policy, attributable evidence."""
from collections import defaultdict, Counter
from datetime import datetime, timezone
import csv
import io
import re
import hashlib
from dataclasses import dataclass, asdict

SCHEMA = {
    "orders": ("order_id", "amount_paise", "currency", "created_at"),
    "payments": ("payment_id", "order_id", "amount_paise", "currency", "status", "created_at"),
    "refunds": ("refund_id", "payment_id", "amount_paise", "currency", "status", "requested_at"),
    "settlements": ("settlement_id", "payment_id", "gross_paise", "fee_paise", "net_paise", "currency", "settled_at"),
}
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
STATUSES = {"payments": {"CAPTURED", "FAILED", "PENDING"}, "refunds": {"PROCESSED", "PENDING", "FAILED"}}
DATE_FIELDS = {"created_at", "requested_at", "settled_at"}
LIMIT_ROWS = 5000
MAX_MONEY = 10**11

@dataclass(frozen=True)
class Policy:
    fee_bps: int = 200
    settlement_hours: int = 48
    refund_hours: int = 72
    tolerance_paise: int = 1

    def __post_init__(self):
        if not (0 <= self.fee_bps <= 10000 and 1 <= self.settlement_hours <= 720
                and 1 <= self.refund_hours <= 720 and 0 <= self.tolerance_paise <= 1000):
            raise ValueError("Invalid reconciliation policy")

def parse_time(value):
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if d.tzinfo is None:
            raise ValueError("Timezone required")
        return d.astimezone(timezone.utc)
    except (AttributeError, ValueError):
        raise ValueError(f"Invalid timezone-aware ISO timestamp: {value!r}") from None

def read_csv(kind, content):
    if kind not in SCHEMA:
        raise ValueError("Unknown dataset")
    if isinstance(content, bytes):
        try:
            content = content.decode("utf-8-sig")
        except UnicodeError:
            raise ValueError(f"{kind}: CSV must be UTF-8") from None
    if len(content.encode("utf-8")) > 2_000_000:
        raise ValueError(f"{kind}: CSV exceeds 2 MB")
    reader = csv.DictReader(io.StringIO(content, newline=""), strict=True)
    cols = SCHEMA[kind]
    seen, rows = set(), []
    try:
        if reader.fieldnames is None or len(set(reader.fieldnames)) != len(reader.fieldnames) or set(reader.fieldnames) != set(cols):
            raise ValueError(f"{kind}: expected headers: {', '.join(cols)}")
        for i, raw in enumerate(reader, 2):
            if len(rows) >= LIMIT_ROWS:
                raise ValueError(f"{kind}: max {LIMIT_ROWS} rows")
            if None in raw or any(v is None for v in raw.values()):
                raise ValueError(f"{kind} row {i}: malformed row")
            row = {}
            for col in cols:
                val = raw[col].strip()
                if col.endswith("_id"):
                    if not IDENT.fullmatch(val):
                        raise ValueError(f"{kind} row {i}: invalid {col}")
                elif col.endswith("_paise"):
                    if not val.isascii() or not val.isdigit() or len(val) > 12:
                        raise ValueError(f"{kind} row {i}: {col} must be nonnegative integer paise")
                    val = int(val)
                    if val > MAX_MONEY or (col == "amount_paise" and val == 0):
                        raise ValueError(f"{kind} row {i}: invalid monetary amount")
                elif col in DATE_FIELDS:
                    val = parse_time(val).isoformat()
                elif col == "currency":
                    if val != "INR":
                        raise ValueError(f"{kind} row {i}: only INR is supported in this prototype")
                elif col == "status" and val not in STATUSES[kind]:
                    raise ValueError(f"{kind} row {i}: unsupported status {val}")
                row[col] = val
            key = row[cols[0]]
            if key in seen:
                raise ValueError(f"{kind} row {i}: duplicate primary record ID {key}")
            seen.add(key)
            row["_ref"] = f"{kind}:{key}"
            rows.append(row)
    except csv.Error as e:
        raise ValueError(f"{kind}: invalid CSV format") from e
    return rows

def fee(amount, bps):
    """Round half-up directly in integer minor units."""
    return (amount * bps + 5000) // 10000

RULES = {
    "DUPLICATE_CAPTURE": ("high", "Excess captured funds; compare payment attempts with order intent."),
    "ORDER_AMOUNT_MISMATCH": ("high", "Captured amount differs from order amount."),
    "ORDER_UNPAID": ("medium", "No captured payment yet; confirm customer intent and payment status."),
    "ORPHAN_PAYMENT": ("high", "Payment references an order that was not supplied."),
    "ORPHAN_REFUND": ("high", "Refund references a payment that was not supplied."),
    "ORPHAN_SETTLEMENT": ("high", "Settlement references a payment that was not supplied."),
    "SETTLEMENT_MISSING": ("high", "Captured funds passed the settlement window without a settlement."),
    "SETTLEMENT_DUPLICATE": ("high", "Multiple settlement records for the same payment in a single-settlement model."),
    "SETTLEMENT_GROSS_MISMATCH": ("high", "Settlement gross differs from captured amount."),
    "SETTLEMENT_FEE_MISMATCH": ("medium", "Fee differs from the configured merchant contract."),
    "SETTLEMENT_NET_MISMATCH": ("high", "Reported net disagrees with gross less fee."),
    "UNEXPECTED_SETTLEMENT": ("high", "Settlement exists for a payment not marked captured."),
    "REFUND_OVERPAYMENT": ("high", "Cumulative processed refunds exceed captured payment."),
    "REFUND_OVERDUE": ("medium", "Pending refund exceeded the refund service-level window."),
    "UNEXPECTED_REFUND": ("high", "Processed refund exists for a payment not marked captured."),
    "REFUND_FAILED": ("medium", "Refund is marked failed and needs manual review."),
    "TIMESTAMP_MISMATCH": ("medium", "Related event predates its source event."),
}

def reconcile(data, policy, as_of):
    now = parse_time(as_of)
    tables = {}
    for kind in SCHEMA:
        rows = data[kind]
        date_col = next(c for c in SCHEMA[kind] if c in DATE_FIELDS)
        if any(parse_time(r[date_col]) > now for r in rows):
            raise ValueError(f"{kind}: export contains entries after the as-of timestamp")
        tables[kind] = {r[SCHEMA[kind][0]]: r for r in rows}

    order, pay, ref, sett = (tables[k] for k in SCHEMA)
    pay_by_order, ref_by_pay, sett_by_pay = defaultdict(list), defaultdict(list), defaultdict(list)
    for p in pay.values(): pay_by_order[p["order_id"]].append(p)
    for r in ref.values(): ref_by_pay[r["payment_id"]].append(r)
    for s in sett.values(): sett_by_pay[s["payment_id"]].append(s)
    findings = []
    matched, not_due, unpaid = 0, 0, 0

    def add(code, entity, rows, expected, observed, metric, delta=None):
        key = hashlib.sha256(f"{code}|{entity}".encode()).hexdigest()[:16]
        sev, detail = RULES[code]
        findings.append({"id": key, "code": code, "severity": sev, "entity": entity,
                         "detail": detail, "metric": metric, "expected_paise": expected,
                         "observed_paise": observed,
                         "delta_paise": observed - expected if delta is None and expected is not None and observed is not None else delta,
                         "evidence": sorted(rows, key=lambda r: r["_ref"])})

    def difference(a, b): return abs(a-b) > policy.tolerance_paise
    for oid, o in sorted(order.items()):
        ps = pay_by_order[oid]
        captured = [p for p in ps if p["status"] == "CAPTURED"]
        total = sum(p["amount_paise"] for p in captured)
        if not captured:
            unpaid += 1
            add("ORDER_UNPAID", oid, [o, *ps], o["amount_paise"], 0, "captured amount")
        elif len(captured) > 1 and total > o["amount_paise"] + policy.tolerance_paise:
            add("DUPLICATE_CAPTURE", oid, [o, *captured], o["amount_paise"], total, "captured amount")
        elif difference(total, o["amount_paise"]):
            add("ORDER_AMOUNT_MISMATCH", oid, [o, *captured], o["amount_paise"], total, "captured amount")
        else:
            matched += 1
        for p in ps:
            if parse_time(p["created_at"]) < parse_time(o["created_at"]):
                add("TIMESTAMP_MISMATCH", p["payment_id"]+"/order", [o,p], None, None, "event ordering")

    for pid, p in sorted(pay.items()):
        ss, rs = sett_by_pay[pid], ref_by_pay[pid]
        amount = p["amount_paise"]
        captured = p["status"] == "CAPTURED"
        ptime = parse_time(p["created_at"])
        if p["order_id"] not in order:
            add("ORPHAN_PAYMENT", pid, [p], None, amount, "unlinked captured or attempted payment")
        if captured:
            expected_fee = fee(amount, policy.fee_bps)
            if not ss:
                age = (now - ptime).total_seconds()/3600
                if age >= policy.settlement_hours:
                    add("SETTLEMENT_MISSING", pid, [p], amount-expected_fee, 0, "expected net settlement")
                else:
                    not_due += 1
            elif len(ss) > 1:
                add("SETTLEMENT_DUPLICATE", pid, [p,*ss], amount-expected_fee, sum(s["net_paise"] for s in ss), "net settlement")
            else:
                s = ss[0]
                if difference(s["gross_paise"], amount):
                    add("SETTLEMENT_GROSS_MISMATCH", pid, [p,s], amount, s["gross_paise"], "settlement gross")
                if difference(s["fee_paise"], expected_fee):
                    add("SETTLEMENT_FEE_MISMATCH", pid, [p,s], expected_fee, s["fee_paise"], "contract fee")
                expected_net = s["gross_paise"] - s["fee_paise"]
                if difference(s["net_paise"], expected_net):
                    add("SETTLEMENT_NET_MISMATCH", pid, [p,s], expected_net, s["net_paise"], "reported net arithmetic")
        elif ss:
            add("UNEXPECTED_SETTLEMENT", pid, [p,*ss], 0, sum(s["net_paise"] for s in ss), "net settlement")
        for s in ss:
            if parse_time(s["settled_at"]) < ptime:
                add("TIMESTAMP_MISMATCH", s["settlement_id"]+"/payment", [p,s], None, None, "event ordering")
        processed = [r for r in rs if r["status"] == "PROCESSED"]
        processed_sum = sum(r["amount_paise"] for r in processed)
        if processed and not captured:
            add("UNEXPECTED_REFUND", pid, [p,*processed], 0, processed_sum, "processed refund")
        elif captured and processed_sum > amount + policy.tolerance_paise:
            add("REFUND_OVERPAYMENT", pid, [p,*processed], amount, processed_sum, "processed refund")
        for r in rs:
            rid = r["refund_id"]
            if parse_time(r["requested_at"]) < ptime:
                add("TIMESTAMP_MISMATCH", rid+"/payment", [p,r], None, None, "event ordering")
            if r["status"] == "PENDING" and (now-parse_time(r["requested_at"])).total_seconds()/3600 >= policy.refund_hours:
                add("REFUND_OVERDUE", rid, [p,r], r["amount_paise"], 0, "pending refund")
            elif r["status"] == "FAILED":
                add("REFUND_FAILED", rid, [p,r], r["amount_paise"], 0, "failed refund")

    for rid,r in sorted(ref.items()):
        if r["payment_id"] not in pay:
            add("ORPHAN_REFUND", rid, [r], None, r["amount_paise"], "unlinked refund")
    for sid,s in sorted(sett.items()):
        if s["payment_id"] not in pay:
            add("ORPHAN_SETTLEMENT", sid, [s], None, s["net_paise"], "unlinked settlement")
    findings.sort(key=lambda f:(0 if f["severity"] == "high" else 1,f["code"],f["entity"]))
    return {"policy": asdict(policy), "as_of": now.isoformat(), "findings": findings,
        "summary": {"orders":len(order), "payments":len(pay), "refunds":len(ref), "settlements":len(sett),
                    "order_amount_matched":matched, "order_unpaid":unpaid, "settlements_not_due":not_due,
                    "captured_paise":sum(p["amount_paise"] for p in pay.values() if p["status"]=="CAPTURED"),
                    "exception_count":len(findings), "high_count":sum(f["severity"]=="high" for f in findings),
                    "by_code":dict(Counter(f["code"] for f in findings))}}
