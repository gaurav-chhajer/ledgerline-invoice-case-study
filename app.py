from contextlib import contextmanager
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pymupdf
from flask import Flask, Response, g, jsonify, request, send_from_directory, stream_with_context
from invoice_ml import candidates

ROOT = Path(__file__).parent
DB = Path(os.environ.get("INVOICE_DB", ROOT / "data" / "runs.sqlite3"))
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024

@app.before_request
def select_workspace():
    cookie = request.cookies.get("ledgerline_workspace", "")
    g.workspace = cookie if re.fullmatch(r"[a-f0-9]{32}", cookie) else uuid.uuid4().hex

@app.after_request
def workspace_cookie(response):
    if request.cookies.get("ledgerline_workspace") != g.workspace:
        response.set_cookie("ledgerline_workspace", g.workspace, httponly=True, samesite="Lax",
                            secure=request.is_secure, max_age=60*60*24*30)
    return response

@app.post("/api/workspace/reset")
def reset_workspace():
    g.workspace = uuid.uuid4().hex
    return jsonify(ok=True)

STAGES = ["Receive PDF", "Extract text", "Validate fields", "Match purchase order", "Apply controls", "Record decision"]
SAMPLES = {
    "happy.pdf": ["Clean invoice", "Exact match · PO-1042"],
    "partial.pdf": ["Partial billing", "Reserves $1,200 on PO-1078"],
    "overrun.pdf": ["Cumulative overrun", "Run after partial billing"],
    "missing.pdf": ["Missing invoice number", "Critical field missing"],
    "variance.pdf": ["Amount discrepancy", "Above PO tolerance"],
    "unfamiliar.pdf": ["Unfamiliar labels", "ML extraction and human verification"],
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@contextmanager
def connect():
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        import psycopg
        conn = psycopg.connect(database_url, connect_timeout=15)
    else:
        DB.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB, timeout=30)
        conn.row_factory = sqlite3.Row
    try:
        with conn:
            if database_url:
                # Protect concurrent first requests while initializing the table.
                conn.execute("SELECT pg_advisory_xact_lock(7391042)")
            conn.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, created TEXT, status TEXT, vendor TEXT, invoice TEXT, po TEXT, cents BIGINT, fingerprint TEXT, payload TEXT)")
            if database_url:
                conn.execute("ALTER TABLE runs ADD COLUMN IF NOT EXISTS workspace TEXT NOT NULL DEFAULT 'legacy'")
            elif "workspace" not in [row[1] for row in conn.execute("PRAGMA table_info(runs)")]:
                conn.execute("ALTER TABLE runs ADD COLUMN workspace TEXT NOT NULL DEFAULT 'legacy'")
            conn.commit()
            yield conn
    finally:
        conn.close()


def execute(conn, sql, params=()):
    if os.environ.get("DATABASE_URL"):
        sql = sql.replace("?", "%s")
    return conn.execute(sql, params)


def lock_reservations(conn):
    if os.environ.get("DATABASE_URL"):
        conn.execute("LOCK TABLE runs IN SHARE ROW EXCLUSIVE MODE")
    else:
        conn.execute("BEGIN IMMEDIATE")


def orders():
    with (ROOT / "data" / "purchase_orders.csv").open(encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def normalize(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def cents(value):
    return int((Decimal(str(value).replace(",", "").replace("$", "")) * 100).quantize(Decimal("1")))


def money(value):
    return f"${value / 100:,.2f}"


def parse(text):
    def field(labels):
        match = re.search(r"(?im)^[ \t]*(?:" + labels + r")[ \t]*[:#][ \t]*([^\r\n]+)", text)
        return match.group(1).strip() if match else None

    def amount(labels):
        raw = field(labels)
        if raw and re.fullmatch(r"\$?\s*[\d,]+(?:\.\d{1,2})?", raw):
            try:
                return cents(raw)
            except InvalidOperation:
                pass
        return None

    return {
        "vendor": field("vendor|supplier|vendor name|supplier name"),
        "invoice": field(r"invoice\s*(?:no\.?|number|#|id)"),
        "date": field("invoice date|date"),
        "po": field(r"purchase order(?:\s*(?:no\.?|number))?|po(?:\s*(?:no\.?|number|#))?"),
        "currency": field("currency"),
        "billing": field("billing|billing type") or "Full",
        "subtotal": amount("subtotal|sub total|net amount"),
        "tax": amount("tax|sales tax|vat|gst"),
        "total": amount("grand total|invoice total|total due|amount due|total"),
    }


def assisted_parse(text):
    fields = parse(text)
    evidence = []
    for key, value, confidence, source in candidates(text):
        if fields.get(key) is not None:
            continue
        if key in ("subtotal", "tax", "total"):
            if not re.fullmatch(r"\$?\s*[\d,]+(?:\.\d{1,2})?", value):
                continue
            value = cents(value)
        fields[key] = value
        evidence.append({"field": key, "value": value, "confidence": confidence, "source": source})
    return fields, evidence


def validation(fields):
    issues = []
    for key in ("vendor", "invoice", "date", "currency", "total"):
        if fields[key] is None or not str(fields[key]).strip():
            issues.append(f"Missing {key}.")
    if fields["date"]:
        valid = False
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d %b %Y", "%B %d, %Y"):
            try:
                datetime.strptime(fields["date"], fmt)
                valid = True
                break
            except ValueError:
                continue
        if not valid:
            issues.append("Invoice date could not be validated.")
    if fields["total"] is not None and fields["total"] <= 0:
        issues.append("Invoice total must be positive.")
    if fields["subtotal"] is not None and fields["tax"] is not None and fields["total"] is not None:
        if fields["subtotal"] + fields["tax"] != fields["total"]:
            issues.append("Subtotal plus tax does not equal the invoice total.")
    if fields["billing"].casefold() not in ("full", "partial"):
        issues.append("Billing type is not recognized.")
    return issues


def extract(data):
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.is_encrypted or len(doc) == 0 or len(doc) > 40:
            raise ValueError("PDF must be unlocked and contain 1–40 pages.")
        content = []
        methods = []
        for page in doc:
            text = page.get_text()
            if len(text.strip()) < 30:
                try:
                    text = page.get_text(textpage=page.get_textpage_ocr(language="eng", dpi=200, full=True))
                    methods.append("OCR")
                except Exception:
                    methods.append("OCR unavailable")
            else:
                methods.append("Text layer")
            content.append(text)
        return "\n".join(content), ", ".join(dict.fromkeys(methods)), len(doc)


def encode(event):
    return json.dumps(event, ensure_ascii=False) + "\n"


@app.get("/")
def index():
    return send_from_directory(ROOT / "static", "index.html")


@app.get("/api/samples")
def samples():
    return jsonify([{"file": name, "title": values[0], "description": values[1]} for name, values in SAMPLES.items()])


@app.get("/samples/<name>")
def sample_file(name):
    if name not in SAMPLES:
        return jsonify(error="Unknown sample"), 404
    return send_from_directory(ROOT / "samples", name)


@app.get("/api/orders")
def get_orders():
    with connect() as conn:
        result = []
        for order in orders():
            used = int(execute(conn, "SELECT COALESCE(SUM(cents),0) FROM runs WHERE po=? AND status='Approved' AND workspace=?", (order["po_id"], g.workspace)).fetchone()[0])
            result.append({**order, "amount": cents(order["amount"]), "used": used})
    return jsonify(result)


@app.get("/api/runs")
def get_runs():
    with connect() as conn:
        rows = execute(conn, "SELECT payload FROM runs WHERE workspace=? ORDER BY created DESC", (g.workspace,)).fetchall()
    return jsonify([json.loads(row[0]) for row in rows])


@app.post("/api/runs/<run_id>/review")
def review_run(run_id):
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    note = str(data.get("note") or "").strip()
    if action not in ("reject", "correction", "verify") or not 1 <= len(note) <= 1000:
        return jsonify(error="Select an action and enter a note (1–1000 characters)."), 400
    with connect() as conn:
        lock_reservations(conn)
        row = execute(conn, "SELECT payload FROM runs WHERE id=? AND workspace=? AND status='Review'",
                      (run_id, g.workspace)).fetchone()
        if not row:
            return jsonify(error="Review is no longer pending."), 409
        result = json.loads(row[0])
        if action == "verify":
            if not result.get("comparison") or not result.get("extraction_evidence") or any(not check["passed"] for check in result["checks"]) or result["reason"] != "ML-assisted fields require human verification before approval.":
                return jsonify(error="Verification cannot override failed procurement controls."), 409
            comparison = result["comparison"]
            used = int(execute(conn, "SELECT COALESCE(SUM(cents),0) FROM runs WHERE workspace=? AND po=? AND status='Approved'", (g.workspace, comparison["po"])).fetchone()[0])
            fields = result["fields"]
            duplicate = execute(conn, "SELECT id FROM runs WHERE workspace=? AND status='Approved' AND vendor=? AND invoice=?", (g.workspace, normalize(fields["vendor"]), normalize(fields["invoice"]))).fetchone()
            remaining = comparison["budget"] - used
            total = fields["total"]
            fits = remaining > 0 and (0 < total <= remaining if comparison["partial"] else abs(total-remaining) <= comparison["tolerance"])
            if duplicate or not fits:
                return jsonify(error="Duplicate or changed PO balance. Reprocess the invoice."), 409
            result["status"] = "Approved"
            result["reason"] = "Reviewer verified extracted fields; procurement controls passed."
        elif action == "reject":
            result["status"] = "Rejected"
            result["reason"] = "Rejected by reviewer: " + note
        result.setdefault("reviews", []).append({"action": action, "note": note, "at": now()})
        execute(conn, "UPDATE runs SET status=?, payload=? WHERE id=? AND workspace=?",
                (result["status"], json.dumps(result), run_id, g.workspace))
    return jsonify(result)


@app.post("/api/run")
def run():
    upload = request.files.get("file")
    sample = request.form.get("sample")
    if upload:
        filename = upload.filename or "invoice.pdf"
        data = upload.read()
    elif sample in SAMPLES:
        filename = sample
        data = (ROOT / "samples" / sample).read_bytes()
    else:
        return jsonify(error="Select a PDF or demo invoice."), 400
    return Response(stream_with_context(process(data, filename)), mimetype="application/x-ndjson",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def process(data, filename):
    started = time.perf_counter()
    run_id = uuid.uuid4().hex[:12]
    created = now()
    fingerprint = hashlib.sha256(data).hexdigest()
    events = []
    fields = {}
    extraction_evidence = []
    match = None
    raw = ""
    checks = []
    method = ""
    status = "Review"
    reason = ""

    def stage(index, state, detail):
        event = {"index": index, "stage": STAGES[index], "state": state, "detail": detail, "at": now()}
        events.append(event)
        return encode({"type": "stage", **event})

    yield encode({"type": "start", "id": run_id, "filename": filename})
    yield stage(0, "running", "Reading uploaded document")
    yield stage(0, "done", f"{filename} · {len(data):,} bytes")
    yield stage(1, "running", "Reading PDF text and checking for scanned pages")
    try:
        raw, method, pages = extract(data)
        fields, extraction_evidence = assisted_parse(raw)
        if extraction_evidence:
            method += " + ML label matching"
        yield stage(1, "done", f"{pages} page(s) · {method} · {len(raw.strip())} characters")
    except Exception as exc:
        reason = "Document could not be read. Please provide an unlocked, valid PDF."
        yield stage(1, "attention", reason)
    yield stage(2, "running", "Checking identity, dates and invoice totals")
    if fields:
        issues = validation(fields)
        checks = [{"rule": "Required fields and arithmetic", "passed": not issues,
                   "detail": "All available fields validated." if not issues else " ".join(issues)}]
        if issues:
            reason = " ".join(issues)
    elif not reason:
        reason = "No invoice fields could be extracted."
    if extraction_evidence and not reason:
        reason = "ML-assisted fields require human verification before approval."
    if "OCR unavailable" in method:
        reason = "Scanned page requires OCR or a readable text PDF."
    yield stage(2, "attention" if reason else "done", reason or "Required fields and arithmetic checked")
    yield stage(3, "running", "Looking up the procurement ledger")
    catalog = orders()
    match = next((o for o in catalog if fields.get("po") and o["po_id"].casefold() == fields["po"].casefold()), None)
    if not match and fields.get("vendor"):
        candidates = [o["po_id"] for o in catalog if normalize(o["vendor"]) == normalize(fields["vendor"])]
        lookup_note = "Candidate purchase orders: " + ", ".join(candidates) if candidates else "No vendor purchase orders found."
    else:
        lookup_note = "Matched " + match["po_id"] if match else "No purchase order identified."
    yield stage(3, "done" if match else "attention", lookup_note)
    yield stage(4, "running", "Checking duplicates, vendor approval and PO balance")

    # Serialize approval and reservation to prevent concurrent over-allocation.
    with connect() as conn:
        lock_reservations(conn)
        duplicate = execute(conn,
            "SELECT id FROM runs WHERE status='Approved' AND workspace=? AND (fingerprint=? OR (vendor=? AND invoice=?)) LIMIT 1",
            (g.workspace, fingerprint, normalize(fields.get("vendor")), normalize(fields.get("invoice")))).fetchone()
        checks.append({"rule": "Duplicate detection", "passed": not duplicate,
                       "detail": f"Already approved in run {duplicate[0]}." if duplicate else "No approved duplicate found."})
        comparison = None
        if duplicate:
            status, reason = "Rejected", f"Duplicate of approved run {duplicate[0]}."
        if match:
            approved_vendor = match["approved"].lower() == "true" and normalize(match["vendor"]) == normalize(fields.get("vendor"))
            currency_ok = fields.get("currency", "").upper() == match["currency"] if fields.get("currency") else False
            checks.extend([
                {"rule": "Approved vendor", "passed": approved_vendor, "detail": match["vendor"]},
                {"rule": "Currency match", "passed": currency_ok, "detail": match["currency"]},
            ])
            budget = cents(match["amount"])
            used = int(execute(conn, "SELECT COALESCE(SUM(cents),0) FROM runs WHERE po=? AND status='Approved' AND workspace=?", (match["po_id"], g.workspace)).fetchone()[0])
            remaining = budget - used
            tolerance = min(budget // 100, 2500)
            total = fields.get("total")
            partial = fields.get("billing", "").casefold() == "partial"
            amount_ok = total is not None and remaining > 0 and (
                0 < total <= remaining if partial else abs(total - remaining) <= tolerance and total > 0)
            comparison = {"po": match["po_id"], "budget": budget, "used": used, "remaining": remaining,
                          "invoice": total, "tolerance": tolerance, "partial": partial}
            detail = f"Invoice {money(total) if total is not None else 'unknown'} · remaining {money(remaining)} · tolerance {money(tolerance)}"
            checks.append({"rule": "Cumulative PO allowance", "passed": amount_ok, "detail": detail})
            if not duplicate and not reason:
                if not approved_vendor:
                    status, reason = "Rejected", "Invoice vendor does not match an approved vendor on this PO."
                elif not currency_ok:
                    reason = "Invoice currency differs from the purchase order."
                elif not amount_ok:
                    reason = "Invoice does not fit the remaining PO allowance. AP must review the variance."
                else:
                    status = "Approved"
                    reason = "Partial invoice reserved against available PO balance." if partial else "Invoice matches the outstanding PO within tolerance."
        elif not reason:
            reason = "Purchase order could not be confirmed. " + lookup_note
        event = {"index": 4, "stage": STAGES[4], "state": "done" if status == "Approved" else "attention", "detail": reason, "at": now()}
        events.append(event)
        events.append({"index": 5, "stage": STAGES[5], "state": "done", "detail": "Decision and audit evidence persisted", "at": now()})
        result = {"id": run_id, "created": created, "filename": filename, "status": status, "reason": reason,
                  "fields": fields, "comparison": comparison, "checks": checks, "events": events, "text": raw[:40000],
                  "method": method, "extraction_evidence": extraction_evidence, "duration": round(time.perf_counter() - started, 3)}
        execute(conn, "INSERT INTO runs (id,created,status,vendor,invoice,po,cents,fingerprint,payload,workspace) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (run_id, created, status, normalize(fields.get("vendor")), normalize(fields.get("invoice")),
                      match["po_id"] if match else None, fields.get("total"), fingerprint, json.dumps(result), g.workspace))
        conn.commit()
    yield encode({"type": "stage", **event})
    yield encode({"type": "stage", **events[-1]})
    yield encode({"type": "result", "run": result})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5050)), threaded=True)




