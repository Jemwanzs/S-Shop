#!/usr/bin/env python3
"""End-to-end smoke test for a running S'Shop server (standard library only).

Usage:
    python scripts/smoke_test.py http://localhost:8080 admin@example.com 1234

Creates test data in the target business — run it against a scratch database,
never production.
"""
import datetime
import hashlib
import hmac
import base64
import json
import re
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE, EMAIL, PIN = (sys.argv[1:4] + [None] * 3)[:3]
if not (BASE and EMAIL and PIN):
    sys.exit(__doc__)

TOKEN = None
BRANCH = None
FAILURES = []


def call(method, path, body=None, expect=200, token=None, branch=None, location=None, repeat=False, activity=True):
    req = urllib.request.Request(BASE + "/api" + path.replace(" ", "%20"), method=method)
    req.add_header("Content-Type", "application/json")
    # The suite acts as a person at the keyboard (roadmap 87): requests count as activity unless a test says otherwise.
    if activity:
        req.add_header("X-User-Activity", "1")
    # Each call is its own request (repeating one tests the business rules, not the duplicate guard), unless
    # `repeat` asks for an identical request — what a double click or a client retry sends.
    if not repeat:
        req.add_header("Idempotency-Key", str(uuid.uuid4()))
    if token or TOKEN:
        req.add_header("Authorization", "Bearer " + (token or TOKEN))
    if branch or BRANCH:
        req.add_header("X-Branch-Id", branch or BRANCH)
    if location:
        req.add_header("X-Location", location)
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    payload = json.loads(raw) if raw and raw[:1] in (b"{", b"[") else raw
    if status != expect:
        raise AssertionError(f"{method} {path} → {status} (expected {expect}): {payload}")
    return payload


# ── Paystack stand-in (roadmap 38) ──
# When SMOKE_PAYSTACK_PORT is set, the server under test is started with PAYSTACK_BASE_URL pointing here and
# PAYSTACK_SECRET_KEY = SMOKE_PAYSTACK_SECRET, so the whole payment path runs without the real Paystack.
PS_PORT = os.environ.get("SMOKE_PAYSTACK_PORT")
PS_SECRET = os.environ.get("SMOKE_PAYSTACK_SECRET", "")
PS = {}
# Resend stand-in (roadmap 58–61): the server is started with RESEND_BASE_URL pointing here, so every email it sends is
# captured and the suite can follow the links inside.
RS_KEY = os.environ.get("SMOKE_RESEND_KEY", "")
RS_WEBHOOK = os.environ.get("SMOKE_RESEND_WEBHOOK_SECRET", "")
EMAILS = []
AI_REQUESTS = []
AI_REPLY = {}
# Daraja stand-in (roadmap 91): the server is started with MPESA_SANDBOX_URL pointing here. Only the consumer key and
# secret below get a token; a prompt is accepted only with a password built from the right passkey. Every accepted
# prompt is kept (with its callback URL) so the suite can answer as Safaricom would.
DARAJA = {"key": "ck_smoke_key_1234", "secret": "cs_smoke_secret_9f8e7d", "passkey": "pk_smoke_passkey_a1b2c3"}
STK = {}


class _Paystack(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorised(self):
        if self.headers.get("Authorization") != "Bearer " + PS_SECRET:
            self._send(401, {"status": False, "message": "Invalid key"})
            return False
        return True

    def _daraja(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if not self.headers.get("Authorization", "").startswith("Bearer tok_"):
            return self._send(401, {"errorCode": "404.001.03", "errorMessage": "Invalid Access Token"})
        if self.path == "/mpesa/stkpush/v1/processrequest":
            pwd = base64.b64decode(body["Password"]).decode()
            if pwd != body["BusinessShortCode"] + DARAJA["passkey"] + body["Timestamp"]:
                return self._send(400, {"errorCode": "400.002.02", "errorMessage": "Bad Request - Invalid Password"})
            cid = "ws_CO_" + uuid.uuid4().hex[:20]
            STK[cid] = {"req": body, "query": None}
            return self._send(200, {"MerchantRequestID": "m-" + cid, "CheckoutRequestID": cid, "ResponseCode": "0",
                                    "ResponseDescription": "Success. Request accepted for processing", "CustomerMessage": "Success. Request accepted for processing"})
        if self.path == "/mpesa/stkpushquery/v1/query":
            q = STK.get(body.get("CheckoutRequestID"), {}).get("query")
            if q is None:
                return self._send(500, {"errorCode": "500.001.1001", "errorMessage": "The transaction is being processed"})
            return self._send(200, {"ResponseCode": "0", "ResultCode": str(q[0]), "ResultDesc": q[1]})
        self._send(404, {"errorMessage": "Not found"})

    def do_POST(self):
        if self.path.startswith("/mpesa/"):
            return self._daraja()
        if self.path == "/v1/messages":
            # Roadmap 159: stands in for Claude. Records each request so the suite can check what a business's prompt holds.
            if self.headers.get("x-api-key") != "test-ai-stand-in" or not self.headers.get("anthropic-version"):
                return self._send(401, {"error": {"message": "invalid x-api-key"}})
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            AI_REQUESTS.append(req)
            mode = AI_REPLY.get("mode")
            if mode == "busy":
                return self._send(529, {"error": {"message": "overloaded"}})
            if mode == "refusal":
                return self._send(200, {"model": req["model"], "stop_reason": "refusal", "content": [], "usage": {"input_tokens": 10, "output_tokens": 0}})
            AI_REPLY["n"] = AI_REPLY.get("n", 0) + 1
            n = "repeat" if mode == "repeat" else AI_REPLY["n"]
            words = " ".join(f"point{n}x{i}" for i in range(120))
            draft = {"title": f"A helpful guide {n}", "seo_title": f"A helpful guide {n}", "description": f"What to know, part {n}.", "slug": f"helpful-guide-{n}", "category": "Guides",
                     "body": f"## First things\n\n{words}\n\nSee [this page]({AI_REPLY.get('link', '/products')}) and [elsewhere](https://rival.example/page).", "product_paths": AI_REPLY.get("paths", [])}
            return self._send(200, {"model": req["model"], "stop_reason": "end_turn", "usage": {"input_tokens": 1000, "output_tokens": 500},
                                    "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": json.dumps(draft)}]})
        if self.path == "/emails":
            if not RS_KEY or self.headers.get("Authorization") != "Bearer " + RS_KEY:
                return self._send(401, {"message": "API key is invalid"})
            mail = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            mail["id"] = "em_" + uuid.uuid4().hex
            EMAILS.append(mail)
            return self._send(200, {"id": mail["id"]})
        if not self._authorised():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/transaction/initialize":
            PS[body["reference"]] = {"amount": body["amount"], "currency": body["currency"], "email": body["email"],
                                     "metadata": body.get("metadata"), "status": "ongoing"}
            return self._send(200, {"status": True, "message": "Authorization URL created", "data": {
                "authorization_url": "https://checkout.paystack.test/" + body["reference"], "access_code": "ac_" + body["reference"],
                "reference": body["reference"]}})
        self._send(404, {"status": False, "message": "Not found"})

    def do_GET(self):
        # Roadmap 127: exchange-rate stand-in (FX_URL) — the suite never depends on an outside service.
        if self.path.startswith("/v6/latest/KES"):
            return self._send(200, {"result": "success", "base_code": "KES", "time_last_update_utc": "Thu, 15 Oct 2026 00:00:01 +0000",
                                    "rates": {"KES": 1, "USD": 0.0077, "EUR": 0.0071}})
        if self.path.startswith("/oauth/v1/generate"):
            ok = self.headers.get("Authorization") == "Basic " + base64.b64encode(f"{DARAJA['key']}:{DARAJA['secret']}".encode()).decode()
            if not ok:
                return self._send(400, {"errorCode": "400.008.01", "errorMessage": "Invalid Authentication passed"})
            return self._send(200, {"access_token": "tok_" + uuid.uuid4().hex, "expires_in": "3599"})
        if not self._authorised():
            return
        if self.path.startswith("/transaction/verify/"):
            ref = self.path.rsplit("/", 1)[1]
            t = PS.get(ref)
            if not t:
                return self._send(400, {"status": False, "message": "Transaction reference not found"})
            paid = t["status"] == "success"
            return self._send(200, {"status": True, "message": "Verification successful", "data": {
                "id": 1, "status": t["status"], "reference": ref, "amount": t.get("paid_amount", t["amount"]), "currency": t["currency"],
                "channel": "card", "gateway_response": "Approved" if paid else "",
                "paid_at": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z") if paid else None}})
        self._send(404, {"status": False, "message": "Not found"})


if PS_PORT:
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", int(PS_PORT)), _Paystack).serve_forever, daemon=True).start()


def make_xlsx(headers, rows, sheet="Data"):
    """A minimal .xlsx workbook (first sheet: headers on row 1, then rows; strings inline, numbers as numbers)."""
    import zipfile
    from xml.sax.saxutils import escape

    def col(i):
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    def cell(ref, v):
        if v is None or v == "":
            return ""
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'<c r="{ref}"><v>{v}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'

    xml_rows = []
    for r, values in enumerate([headers] + rows, start=1):
        xml_rows.append(f'<row r="{r}">' + "".join(cell(f"{col(c)}{r}", v) for c, v in enumerate(values)) + "</row>")
    sheet_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                 "<sheetData>" + "".join(xml_rows) + "</sheetData></worksheet>")
    buf = io_bytes()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def io_bytes():
    import io as _io
    return _io.BytesIO()



def import_now(batch_id, body=None, token=None):
    """Roadmap 103: posting runs in the background — submit, then follow the real progress until it settles."""
    r = call("POST", f"/onboarding/batches/{batch_id}/post", body or {}, token=token)
    if r["status"] != "posting":
        return r
    seen = []
    for _ in range(600):
        pr = call("GET", f"/onboarding/batches/{batch_id}/progress", token=token)
        seen.append((pr["stage"], pr["done"]))
        if pr["status"] != "posting":
            return {"status": pr["status"], "summary": pr["summary"], "progress": pr, "seen": seen}
        time.sleep(0.1)
    raise AssertionError(f"import {batch_id} still running: {seen[-3:]}")


def has_price_value(obj, *prices):
    """True when any value in the JSON equals one of the prices (number or numeric text) — exact values only, so
    digits that happen to appear inside an id or a slug are not mistaken for a leaked price."""
    want = {float(x) for x in prices}
    if isinstance(obj, dict):
        return any(has_price_value(v, *prices) for v in obj.values())
    if isinstance(obj, list):
        return any(has_price_value(v, *prices) for v in obj)
    if isinstance(obj, bool) or obj is None:
        return False
    if isinstance(obj, (int, float)):
        return float(obj) in want
    if isinstance(obj, str):
        try:
            return float(obj.replace(",", "")) in want
        except ValueError:
            return False
    return False

def mentions_word(obj, word):
    """`word` appears as a whole value or word (not as a run of characters inside an id, token or slug)."""
    return re.search(rf"(?<![0-9A-Za-z]){re.escape(str(word))}(?![0-9A-Za-z])", json.dumps(obj)) is not None



def upload_file(path, data, filename, content_type, expect=200, token=None):
    """Multipart upload of one file (field `file`)."""
    boundary = "----sshop" + uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode()
            + data + f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(BASE + "/api" + path, data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    req.add_header("Authorization", "Bearer " + (token or TOKEN))
    req.add_header("X-Branch-Id", BRANCH)
    req.add_header("X-User-Activity", "1")
    req.add_header("Idempotency-Key", str(uuid.uuid4()))
    try:
        with urllib.request.urlopen(req) as r:
            status, payload = r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        status, payload = e.code, json.loads(e.read() or b"{}")
    assert status == expect, f"POST {path} → {status} (expected {expect}): {payload}"
    return payload


def sized_png(w, h, rgb=(40, 120, 200)):
    """A valid w×h PNG (roadmap 185: profile photos are checked for their real size)."""
    import struct, zlib
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def tiny_png(rgb=(255, 102, 0)):
    """A valid 1×1 PNG (no imaging library needed)."""
    import struct, zlib
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"\x00" + bytes(rgb) + b"\xff"
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

def upload_xlsx(dataset, data, mode="create", expect=200, token=None, name="import.xlsx"):
    """Multipart upload of a workbook to the onboarding centre."""
    boundary = "----sshop" + uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="mode"\r\n\r\n{mode}\r\n'.encode(),
             f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n'.encode()
             + data + b"\r\n", f"--{boundary}--\r\n".encode()]
    req = urllib.request.Request(BASE + f"/api/onboarding/{dataset}/upload", data=b"".join(parts), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    req.add_header("Authorization", "Bearer " + (token or TOKEN))
    req.add_header("X-Branch-Id", BRANCH)
    req.add_header("X-User-Activity", "1")
    try:
        with urllib.request.urlopen(req) as res:
            status, body = res.status, json.loads(res.read() or b"null")
    except urllib.error.HTTPError as e:
        status, body = e.code, json.loads(e.read() or b"null")
    if expect is not None and status != expect:
        raise AssertionError(f"upload {dataset} → {status} (expected {expect}): {body}")
    return body


def mails_to(address, subject_part=""):
    """Emails the server sent to this address (newest last), waiting briefly for background sends."""
    for _ in range(40):
        got = [m for m in EMAILS if address in m.get("to", []) and subject_part in m.get("subject", "")]
        if got:
            return got
        time.sleep(0.25)
    return []


def link_token(mail):
    m = re.search(r"#t=([A-Za-z0-9_-]+)", mail.get("text", ""))
    return m.group(1) if m else None


def support_open(tid, scope="full"):
    """Roadmap 71: the platform owner enters another business through a support session (PIN, reason, time limit)."""
    return call("POST", f"/platform/tenants/{tid}/support", {"pin": PIN, "reason": "Smoke test: platform support check", "scope": scope, "minutes": 60})


def db_exec(sql, expect_error=False):
    """Runs SQL on the scratch database (SMOKE_DATABASE_URL, or the local docker database). Returns the error text."""
    import subprocess
    url = os.environ.get("SMOKE_DATABASE_URL")
    cmd = ["psql", url, "-v", "ON_ERROR_STOP=1", "-qc", sql] if url else ["docker", "exec", "sshop-pg", "psql", "-U", "postgres", "-d", os.environ.get("SMOKE_DB", "sshop_ci"), "-v", "ON_ERROR_STOP=1", "-qc", sql]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if not expect_error and p.returncode != 0:
        raise AssertionError(p.stderr)
    return p.stderr


def first_login(email, temp_pin, new_pin):
    """Sign in with a one-time PIN, replace it (required before anything else) and sign in with the new PIN."""
    t = call("POST", "/auth/login", {"email": email, "pin": temp_pin})
    call("POST", "/auth/change-pin", {"current_pin": temp_pin, "new_pin": new_pin}, token=t["token"], branch="none")
    return call("POST", "/auth/login", {"email": email, "pin": new_pin})


def resend_webhook(event, sign=True):
    raw = json.dumps(event).encode()
    sid, ts = "msg_" + uuid.uuid4().hex, str(int(time.time()))
    key = base64.b64decode(RS_WEBHOOK.removeprefix("whsec_"))
    sig = base64.b64encode(hmac.new(key, f"{sid}.{ts}.".encode() + raw, hashlib.sha256).digest()).decode() if sign else "AAAA"
    req = urllib.request.Request(BASE + "/api/webhooks/resend", data=raw, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("svix-id", sid)
    req.add_header("svix-timestamp", ts)
    req.add_header("svix-signature", "v1," + sig)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def paystack_webhook(event, sign=True):
    raw = json.dumps(event).encode()
    req = urllib.request.Request(BASE + "/api/webhooks/paystack", data=raw, method="POST")
    req.add_header("Content-Type", "application/json")
    sig = hmac.new(PS_SECRET.encode(), raw, hashlib.sha512).hexdigest() if sign else "00" * 64
    req.add_header("x-paystack-signature", sig)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def mask(code):
    """Roadmap 136: an item barcode as the server shows it outside label printing."""
    return "***" if len(code) <= 3 else "****" + code[-3:]


def check(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


def step(title):
    print(f"\n▸ {title}")


step("Sign in")
login = call("POST", "/auth/login", {"email": EMAIL, "pin": PIN})
TOKEN = login["token"]
BRANCH = login["profile"]["branches"][0]["id"]
check("signed-in profile carries the inactivity limits", login["profile"]["session"]["idle_seconds"] >= 60 and login["profile"]["session"]["warning_seconds"] >= 10)
# Sessions of businesses created during the run sit unused while other sections run: give them room (roadmap 87 is
# tested on its own, with short limits).
_sec = call("GET", "/platform/security")
# Test sessions get the platform's longest idle time and session (8 h / 24 h), so a slow machine never ends a run
# half-way with "session expired" (roadmap 127).
call("PUT", "/platform/security", {**_sec, "idle_default_minutes": 480, "idle_max_minutes": 480, "max_session_hours": 24})
# An open session takes a longer limit at its next heartbeat (the app sends one after real input).
check("heartbeat applies the new limit to this session", call("POST", "/auth/activity", {})["idle_seconds"] == 480 * 60)
# A run that crashed part-way may have left trading-hour or location rules on: start from the defaults.
_cfg = call("GET", "/settings")["settings"]
if _cfg["workspace"]["location"]["mode"] != "anywhere" or _cfg["workspace"]["outside_hours"] != "allow" or _cfg["workspace"]["hours"]["open"] != _cfg["workspace"]["hours"]["close"]:
    _cfg["workspace"] = {"hours": {"days": [True] * 7, "open": "00:00", "close": "00:00"}, "outside_hours": "allow", "location": {**_cfg["workspace"]["location"], "mode": "anywhere"}}
    call("PUT", "/settings", _cfg)
check("admin has full access", "*" in login["profile"]["permissions"])
call("POST", "/auth/login", {"email": EMAIL, "pin": "0000"}, expect=400)
check("wrong PIN rejected", True)

step("Second branch + product catalogue")
suffix = uuid.uuid4().hex[:4].upper()
# Roadmap 179: new credit sales hold one item by default; the older sections below sell several on credit on purpose,
# so the rule is switched off for them and tested on its own in "Roadmap 179".
_s0 = call("GET", "/settings")["settings"]
check("one item per credit sale is on by default", _s0["sales"]["credit_single_item"] is True)
call("PUT", "/settings", {**_s0, "sales": {**_s0["sales"], "credit_single_item": False}})
b2 = call("POST", "/branches", {"name": f"Westlands {suffix}", "code": f"WL{suffix}"})["id"]
cat = call("POST", "/categories", {"name": f"Vegetables {suffix}"})["id"]
nduma = call("POST", "/products", {"name": f"Nduma {suffix}", "marked_price": 400, "max_discount": 50, "cost_price": 250,
                                   "category_id": cat})["result"]["id"]
watch = call("POST", "/products", {"name": f"Classic Watch {suffix}", "marked_price": 5000, "cost_price": 3000, "track_items": True,
                                   "loyalty_threshold": 1000, "loyalty_points_per": 2})["result"]["id"]
check("products created", bool(nduma and watch))

step("Receive stock (ledger)")
r = call("POST", "/stock/receive", {"product_id": nduma, "quantity": 20, "cost_price": 250})
check("quantity stock received", r["result"]["on_hand"] == 20, r)
codes = [f"W{suffix}{i}" for i in range(3)]
r = call("POST", "/stock/receive", {"product_id": watch, "quantity": 3, "barcodes": codes})
check("tracked items received", r["result"]["on_hand"] == 3, r)
call("POST", "/stock/receive", {"product_id": watch, "quantity": 1, "barcodes": [codes[0]]}, expect=422)
check("duplicate active barcode rejected", True)

step("Counter sale: cash, new customer, barcode-cleared item")
mobile = "07" + str(int(time.time()))[-8:]
sale = call("POST", "/sales", {
    "customer": {"mobile": mobile, "first_name": "Libbie"},
    "items": [{"product_id": nduma, "quantity": 2, "unit_price": 380},
              {"product_id": watch, "quantity": 1, "unit_price": 5000, "barcode": codes[0]}],
    "payment": {"method": "cash"},
    "client_ref": str(uuid.uuid4()),
})
s = sale["sale"]
check("total = 2×380 + 5000", float(s["total"]) == 5760, s["total"])
check("discount = 2×20", float(s["discount_total"]) == 40, s["discount_total"])
check("points: 760/500→1 + 5000/1000×2→10", s["points_earned"] == 11, s["points_earned"])
cust_id = s["customer"]["id"]
call("POST", "/sales", {"items": [{"product_id": watch, "quantity": 1, "unit_price": 5000, "barcode": codes[0]}],
                        "payment": {"method": "cash"}}, expect=422)
check("sold barcode cannot be sold again", True)
levels = call("GET", f"/stock?q=Nduma {suffix}")["items"][0]
check("stock deducted 20→18", levels["on_hand"] == 18, levels)

step("Idempotent retry")
ref = str(uuid.uuid4())
a = call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": ref})
b = call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": ref})
check("same client_ref returns the same sale", a["sale"]["id"] == b["sale"]["id"])

step("Credit sale + partial repayment")
cs = call("POST", "/sales", {"customer_id": cust_id, "items": [{"product_id": nduma, "quantity": 2, "unit_price": 400}],
                             "payment": {"method": "credit"}})
credit_id = cs["credit"]["id"]
check("credit record created", float(cs["credit"]["balance"]) == 800, cs["credit"])
r = call("POST", f"/credit/{credit_id}/payments", {"amount": 300, "method": "cash"})
check("balance after repayment", float(r["balance"]) == 500 and r["status"] == "partially_paid", r)
call("POST", f"/credit/{credit_id}/payments", {"amount": 900, "method": "cash"}, expect=422)
check("over-payment rejected", True)

step("Return with stock restoration + points reversal")
item_id = next(i for i in sale["items"] if i["product_id"] == nduma)["id"]
r = call("POST", f"/sales/{s['id']}/return", {"items": [{"sale_item_id": item_id, "quantity": 1}], "reason": "Damaged", "restock": True})
check("partial return processed", r["result"]["status"] == "partially_returned", r)
levels = call("GET", f"/stock?q=Nduma {suffix}")["items"][0]
check("returned unit back in stock (20−2−1−2+1)", levels["on_hand"] == 16, levels["on_hand"])

step("Customer ordering portal")
slug = login["profile"]["tenant"]["slug"]
call("GET", f"/portal/{slug}", token="none")
pmobile = "07" + str(int(time.time() * 7))[-8:]
ident = call("POST", f"/portal/{slug}/identify", {"mobile": pmobile})
check("new portal customer detected", ident["exists"] is False)
sess = call("POST", f"/portal/{slug}/session", {"mobile": pmobile, "first_name": "Evans"})
ptoken = sess["token"]
cat_items = call("GET", f"/portal/{slug}/catalogue", token=ptoken)["products"]
check("catalogue lists in-stock product", any(p["id"] == nduma for p in cat_items))
order = call("POST", f"/portal/{slug}/orders", {"items": [{"product_id": nduma, "quantity": 3}], "delivery_location": "GreenSpan Area"}, token=ptoken)
check("order number format", order["order_no"].startswith("ORD-"), order)
mine = call("GET", f"/portal/{slug}/orders", token=ptoken)
check("My Orders shows the order", mine["total_orders"] == 1)

step("Order fulfilment: reservation → sale")
before = call("GET", f"/stock?q=Nduma {suffix}")["items"][0]
call("POST", f"/orders/{order['id']}/status", {"status": "confirmed"})
after = call("GET", f"/stock?q=Nduma {suffix}")["items"][0]
check("confirmed order reserves 3", after["reserved"] == before["reserved"] + 3 and after["available"] == before["available"] - 3, after)
call("POST", f"/orders/{order['id']}/status", {"status": "delivered"}, expect=422)
check("delivery requires payment details", True)
done = call("POST", f"/orders/{order['id']}/status", {"status": "delivered", "payment": {"method": "cash"}})
check("delivered order became a sale", done["sale_id"] is not None)
final = call("GET", f"/stock?q=Nduma {suffix}")["items"][0]
check("reservation released and stock cleared", final["reserved"] == before["reserved"] and final["on_hand"] == before["on_hand"] - 3, final)
track = call("GET", f"/portal/track/{order['track_token']}", token="none")
check("public tracking shows delivered", track["order"]["status"] == "delivered")

step("Transfer: dispatch → in transit → receive")
t = call("POST", "/transfers", {"to_branch_id": b2, "items": [{"product_id": nduma, "quantity": 2}], "submit": True})
check("transfer approved (no workflow)", t["status"] == "approved", t)
call("POST", f"/transfers/{t['id']}/dispatch")
dest = call("GET", f"/stock?q=Nduma {suffix}", branch=b2)["items"][0]
check("in transit: not yet sellable at destination", dest["on_hand"] == 0, dest)
call("POST", f"/transfers/{t['id']}/receive", branch=b2)
dest = call("GET", f"/stock?q=Nduma {suffix}", branch=b2)["items"][0]
check("received at destination", dest["on_hand"] == 2, dest)

step("Maker-checker (roadmap 2): two-level chain")
roles = call("GET", "/roles")
mgr_role = next(r["id"] for r in roles if r["name"] == "Manager")
call("PUT", "/settings/workflows/stock.write_off",
     {"enabled": True, "levels": [{"approver_type": "role", "approver_role_id": mgr_role}, {"approver_type": "admin"}], "min_amount": None})
users = {}
for who in ("clerk", "mgr2"):
    mail = f"{who}{suffix.lower()}@sshop.test"
    call("POST", "/users", {"name": who.title(), "email": mail, "pin": "4321", "role_id": mgr_role, "all_branches": False, "branch_ids": [BRANCH]})
    users[who] = call("POST", "/auth/login", {"email": mail, "pin": "4321"})["token"]
clerk, mgr2 = users["clerk"], users["mgr2"]
w = call("POST", "/stock/adjustments", {"product_id": nduma, "kind": "write_off", "quantity": 1, "reason": "Rotten"}, token=clerk)
check("write-off parked for approval", w["pending_approval"] is True, w)
call("POST", f"/approvals/{w['approval_id']}/approve", {"comments": "self"}, token=clerk, expect=403)
check("requester cannot approve own request", True)
lvl = call("POST", f"/approvals/{w['approval_id']}/approve", {"comments": "level 1 ok"}, token=mgr2)
check("level 1 approval passes to level 2", lvl.get("status") == "pending" and lvl.get("level") == 2, lvl)
pending = next(a for a in call("GET", "/approvals?status=pending")["items"] if a["id"] == w["approval_id"])
check("request shows level 2 of 2 with decision trail", pending["level"] == 2 and pending["levels"] == 2 and len(pending["decisions"]) == 1, pending)
call("POST", f"/approvals/{w['approval_id']}/approve", {"comments": "again"}, token=mgr2, expect=403)
check("same person cannot approve two levels", True)
def adj_status(): return next(a["status"] for a in call("GET", "/stock/adjustments?period=today")["items"] if a["id"] == pending["entity_id"])
check("not applied before the last level", adj_status() == "pending", adj_status())
call("POST", f"/approvals/{w['approval_id']}/approve", {"comments": "final"})
check("applied after the last level", adj_status() == "applied", adj_status())
call("PUT", "/settings/workflows/stock.write_off", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})

step("Roadmap 49: workflow changes reach pending approvals")
sales_role = next(r["id"] for r in roles if r["name"] == "Salesperson")
for who in ("ops", "fin"):
    mail = f"{who}{suffix.lower()}@sshop.test"
    call("POST", "/users", {"name": f"{who.title()} {suffix}", "email": mail, "pin": "4321", "role_id": sales_role, "all_branches": False, "branch_ids": [BRANCH]})
    users[who] = call("POST", "/auth/login", {"email": mail, "pin": "4321"})["token"]
ops, fin = users["ops"], users["fin"]
ops_id = call("GET", "/auth/me", token=ops)["user"]["id"]
fin_id = call("GET", "/auth/me", token=fin)["user"]["id"]
wf_prod = call("POST", "/products", {"name": f"Workflow {suffix}", "marked_price": 100, "cost_price": 60})["result"]["id"]
call("POST", "/stock/receive", {"product_id": wf_prod, "quantity": 10})
def write_off(reason):
    return call("POST", "/stock/adjustments", {"product_id": wf_prod, "kind": "write_off", "quantity": 1, "reason": reason}, token=clerk)["approval_id"]
def item(aid, token=None):
    # None when the request is not in that user's view (not theirs to decide, not raised by them).
    return next((a for a in call("GET", "/approvals?status=all&limit=200", token=token)["items"] if a["id"] == aid), None)
# Initiator → Manager → Finance
saved = call("PUT", "/settings/workflows/stock.write_off", {"enabled": True, "min_amount": None,
              "levels": [{"approver_type": "role", "approver_role_id": mgr_role}, {"approver_type": "user", "approver_user_id": fin_id}]})
M, F = saved["levels"]
check("workflow steps get stable ids", M.get("id") and F.get("id") and M["id"] != F["id"], saved["levels"])
w1 = write_off("Expired A")
call("POST", f"/approvals/{w1}/approve", {"comments": "manager ok"}, token=mgr2)
w2 = write_off("Expired B")
check("before the change: w1 waits for Finance", item(w1)["level"] == 2 and item(w1)["next_approvers"] == [f"Fin {suffix}"], item(w1)["next_approvers"])
same = call("PUT", "/settings/workflows/stock.write_off", {"enabled": True, "min_amount": None,
             "levels": [{"approver_type": "role", "approver_role_id": mgr_role}, {"approver_type": "user", "approver_user_id": fin_id}]})
check("saving the same workflow without step ids changes nothing", [l["id"] for l in same["levels"]] == [M["id"], F["id"]]
      and not same["affected_pending"] and item(w1)["level"] == 2, same["affected_pending"])
# Initiator → Manager → Operations → Finance
O = {"approver_type": "user", "approver_user_id": ops_id}
saved = call("PUT", "/settings/workflows/stock.write_off", {"enabled": True, "min_amount": None, "levels": [M, O, F]})
aff = {a["id"]: a for a in saved["affected_pending"]}
check("save reports the affected pending requests", w1 in aff, saved["affected_pending"])
check("w1: Manager kept, now waits for the new Operations step", aff[w1]["previous_level"] == 2 and aff[w1]["level"] == 2 and aff[w1]["levels"] == 3
      and aff[w1]["previous_next_approvers"] == [f"Fin {suffix}"] and aff[w1]["next_approvers"] == [f"Ops {suffix}"], aff[w1])
check("w2: nothing approved yet — stays at the start of the new chain", item(w2)["level"] == 1 and item(w2)["levels"] == 3, item(w2)["level"])
check("old approver no longer has it to decide (gone from their queue)", (item(w1, token=fin) or {}).get("can_decide") is not True)
check("new approver has it to decide", item(w1, token=ops)["can_decide"] is True)
check("newly responsible approver notified", any("workflow updated" in n["title"] for n in call("GET", "/notifications", token=ops)["items"]))
call("POST", f"/approvals/{w1}/approve", {"comments": "ops ok"}, token=ops)
call("POST", f"/approvals/{w1}/approve", {"comments": "finance ok"}, token=fin)
done = item(w1)
check("w1 completes once through the new chain, no approval repeated", done["status"] == "approved"
      and [d["level"] for d in done["decisions"]] == [1, 2, 3], done["decisions"])
# A new step placed before the Manager approval already given
w3 = write_off("Expired C")
call("POST", f"/approvals/{w3}/approve", {"comments": "manager ok"}, token=mgr2)
A = {"approver_type": "user", "approver_user_id": ops_id}
saved = call("PUT", "/settings/workflows/stock.write_off", {"enabled": True, "min_amount": None, "levels": [A, M, F]})
a3 = next(a for a in saved["affected_pending"] if a["id"] == w3)
check("step inserted before an approval already given: flagged, not rewritten", a3["level"] == 1 and "already given" in a3["note"], a3)
call("POST", f"/approvals/{w3}/approve", {"comments": "audit ok"}, token=ops)
check("the Manager approval already given is not asked again", item(w3)["level"] == 3 and item(w3)["next_approvers"] == [f"Fin {suffix}"], item(w3))
call("POST", f"/approvals/{w3}/approve", {"comments": "finance ok"}, token=fin)
check("w3 completes", item(w3)["status"] == "approved" and sum(1 for d in item(w3)["decisions"] if d["decision"] == "approved") == 3)
# Remaining steps removed: never approved automatically
w4 = write_off("Expired D")
first = item(w4)["steps"][0]
call("POST", f"/approvals/{w4}/approve", {"comments": "audit ok"}, token=ops)
saved = call("PUT", "/settings/workflows/stock.write_off", {"enabled": True, "min_amount": None, "levels": [first]})
a4 = next(a for a in saved["affected_pending"] if a["id"] == w4)
check("all steps already approved: waits for an administrator, nothing automatic", item(w4)["status"] == "pending" and a4["level"] == 2
      and "administrator" in a4["note"], a4)
call("POST", f"/approvals/{w4}/approve", {"comments": "admin confirms"})
check("administrator gives the final decision", item(w4)["status"] == "approved")
sync_audit = [x for x in call("GET", "/audit?period=today&module=approvals&limit=200")["items"] if x["action"] == "workflow_sync"]
check("each sync audited with previous and new next approver", any(x["before"]["next_approvers"] == [f"Fin {suffix}"] and x["after"]["next_approvers"] == [f"Ops {suffix}"] for x in sync_audit), len(sync_audit))
wf_audit = next(x for x in call("GET", "/audit?period=today&module=settings&limit=200")["items"] if x["action"] == "workflow")
check("workflow change audited with previous and new workflow and affected requests", wf_audit["before"] is not None and "affected_pending" in wf_audit["after"])
call("POST", f"/approvals/{w2}/withdraw", token=clerk)
call("PUT", "/settings/workflows/stock.write_off", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})

step("Maker-checker (roadmap 2): conditional expense rule")
cats = call("GET", "/expense-categories")
rent, transport = next(c["id"] for c in cats if c["name"] == "Rent"), next(c["id"] for c in cats if c["name"] == "Transport")
call("PUT", "/settings/workflows/expense",
     {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": 1000, "conditions": {"category_ids": [rent]}})
e1 = call("POST", "/expenses", {"category_id": transport, "amount": 5000, "description": "Fuel"}, token=clerk)
check("other category is not gated", e1["pending_approval"] is False, e1)
e2 = call("POST", "/expenses", {"category_id": rent, "amount": 500, "description": "Deposit"}, token=clerk)
check("below threshold is not gated", e2["pending_approval"] is False, e2)
e3 = call("POST", "/expenses", {"category_id": rent, "amount": 5000, "description": "Monthly rent"}, token=clerk)
check("matching category + amount needs approval", e3["pending_approval"] is True, e3)
call("PUT", "/settings/workflows/expense",
     {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {"category_ids": [rent]}}, expect=200)
call("PUT", "/settings/workflows/stock.add",
     {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {"category_ids": [rent]}}, expect=400)
check("category conditions only allowed for expenses", True)
call("PUT", "/settings/workflows/expense", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}})

step("Ledger integrity: on_hand = Σ movements")
pos = call("GET", f"/stock/position?period=all&product_id={nduma}&branch_id={BRANCH}")["rows"][0]
lvl = call("GET", f"/stock?q=Nduma {suffix}")["items"][0]
check("position closing matches level", pos["closing"] == lvl["on_hand"], (pos["closing"], lvl["on_hand"]))

step("Roadmap 1a: custom product fields")
fid = call("POST", "/product-fields", {"label": f"Size {suffix}", "field_type": "dropdown", "options": ["S", "M", "L"], "required": True})["id"]
key = next(f["key"] for f in call("GET", "/product-fields") if f["id"] == fid)
call("POST", "/products", {"name": f"Shirt {suffix}", "marked_price": 900}, expect=400)
check("required product field enforced", True)
call("POST", "/products", {"name": f"Shirt {suffix}", "marked_price": 900, "custom_fields": {key: "XL"}}, expect=400)
check("dropdown value validated", True)
shirt = call("POST", "/products", {"name": f"Shirt {suffix}", "marked_price": 900, "custom_fields": {key: "M"}})["result"]["id"]
check("custom field value saved", call("GET", f"/products/{shirt}")["product"]["custom_fields"].get(key) == "M")
call("PUT", f"/product-fields/{fid}", {"label": f"Size {suffix}", "field_type": "dropdown", "options": ["S", "M", "L"], "required": False, "is_active": False})

step("Roadmap 1b: configurable order statuses")
settings = call("GET", "/settings")["settings"]
original = json.loads(json.dumps(settings))
for st in settings["orders"]["statuses"]:
    if st["key"] == "preparing":
        st["label"] = "In the kitchen"
    if st["key"] == "on_delivery":
        st["enabled"] = False
call("PUT", "/settings", settings)
o2 = call("POST", f"/portal/{slug}/orders", {"items": [{"product_id": nduma, "quantity": 1}], "delivery_location": "Shop"}, token=ptoken)
call("POST", f"/orders/{o2['id']}/status", {"status": "on_delivery"}, expect=422)
check("disabled step cannot be used", True)
call("POST", f"/orders/{o2['id']}/status", {"status": "preparing"})
tr = call("GET", f"/portal/track/{o2['track_token']}", token="none")
labels = [s["label"] for s in tr["steps"]]
check("renamed step shown to customers", tr["order"]["status_label"] == "In the kitchen" and "In the kitchen" in labels, labels)
check("disabled step hidden from tracker", all(s["status"] != "on_delivery" for s in tr["steps"]), labels)
bad = json.loads(json.dumps(settings))
bad["orders"]["statuses"].append({"key": "teleported", "label": "Teleported", "enabled": True})
call("PUT", "/settings", bad, expect=400)
check("unknown status rejected", True)
call("POST", f"/orders/{o2['id']}/status", {"status": "cancelled"})
call("PUT", "/settings", original)

step("Roadmap 3: threshold-based medals")
d = call("GET", "/dashboard?period=today")
check("rank mode: top seller is Gold", d["top_products_revenue"][0]["medal"] == "Gold", d["top_products_revenue"][:1])
settings = call("GET", "/settings")["settings"]
original = json.loads(json.dumps(settings))
top = float(d["top_products_revenue"][0]["revenue"])
settings["reports"]["medals"] = {"mode": "targets",
    "products": {"basis": "revenue", "gold": top * 10, "silver": top, "bronze": 0},
    "staff": {"basis": "units", "gold": 1, "silver": 0, "bronze": 0}}
call("PUT", "/settings", settings)
d = call("GET", "/dashboard?period=today")
p0 = d["top_products_revenue"][0]
check("targets mode: reaching the silver target earns Silver", p0["medal"] == "Silver", p0)
check("targets mode: below every target earns nothing",
      all(p["medal"] is None for p in d["top_products_revenue"] if float(p["revenue"]) < top), d["top_products_revenue"])
check("staff target by units", all(u["medal"] == "Gold" for u in d["by_user"] if u["units"] >= 1), d["by_user"])
w = call("GET", "/dashboard?period=week")
days = (__import__("datetime").date.fromisoformat(w["to"]) - __import__("datetime").date.fromisoformat(w["from"])).days + 1
if days > 1 and float(w["top_products_revenue"][0]["revenue"]) < top * days:
    check("targets scale with the period length", w["top_products_revenue"][0]["medal"] is None, w["top_products_revenue"][0])
bad = json.loads(json.dumps(settings))
bad["reports"]["medals"]["products"] = {"basis": "revenue", "gold": 100, "silver": 200, "bronze": 0}
call("PUT", "/settings", bad, expect=400)
check("targets must go down Gold > Silver > Bronze", True)
call("PUT", "/settings", original)

step("Roadmap 4a: deposit on a credit sale")
line = [{"product_id": nduma, "quantity": 1, "unit_price": 400}]
call("POST", "/sales", {"customer_id": cust_id, "items": line, "payment": {"method": "credit"},
                        "deposit": {"amount": 400, "method": "cash"}}, expect=422)
check("deposit equal to the total is refused", True)
call("POST", "/sales", {"customer_id": cust_id, "items": line, "payment": {"method": "credit"},
                        "deposit": {"amount": 100, "method": "mpesa", "reference": "BAD"}}, expect=422)
check("M-Pesa deposit needs a valid code", True)
ds = call("POST", "/sales", {"customer_id": cust_id, "items": line, "payment": {"method": "credit"},
                             "deposit": {"amount": 150, "method": "cash"}})
check("credit opens partially paid at the balance", ds["credit"]["status"] == "partially_paid" and float(ds["credit"]["balance"]) == 250, ds["credit"])
check("sale records the deposit as paid", float(ds["sale"]["amount_paid"]) == 150, ds["sale"]["amount_paid"])
check("deposit shown on the receipt payments", [float(x["amount"]) for x in ds["payments"]] == [150], ds["payments"])
cd = call("GET", f"/credit/{ds['credit']['id']}")
check("deposit in the credit payment history", [float(x["amount"]) for x in cd["payments"]] == [150], cd["payments"])
r = call("POST", f"/credit/{ds['credit']['id']}/payments", {"amount": 250, "method": "cash"})
check("remaining balance can be settled", r["status"] == "paid" and float(r["balance"]) == 0, r)
nd = call("POST", "/sales", {"customer_id": cust_id, "items": line, "payment": {"method": "credit"}})
check("credit without deposit unchanged", nd["credit"]["status"] == "outstanding" and float(nd["credit"]["balance"]) == 400, nd["credit"])

step("Roadmap 7: request access (no open signup)")
req = {"business_name": f"Duka {suffix}", "contact_name": "Achieng", "email": f"duka{suffix.lower()}@sshop.test", "phone": "0711 222 333",
       "location": "Kisumu", "business_type": "Retail shop", "branches": 2, "message": "Please onboard us"}
call("POST", "/access-requests", {**req, "email": "not-an-email"}, token="none", expect=400)
check("invalid email refused", True)
call("POST", "/access-requests", {**req, "email": EMAIL}, token="none", expect=422)
check("existing user email refused", True)
r = call("POST", "/access-requests", req, token="none")
check("request accepted with support numbers", r["ok"] and "0798 993 404" in r["support_phones"], r)
call("POST", "/access-requests", req, token="none")
call("POST", "/access-requests", {**req, "email": f"bot{suffix.lower()}@sshop.test", "website": "spam.example"}, token="none")
pending = call("GET", "/platform/access-requests?status=pending")["items"]
mine = [x for x in pending if x["business_name"] == req["business_name"]]
check("stored once for review (duplicate ignored)", len(mine) == 1, len(mine))
check("honeypot submission dropped", not any(x["email"].startswith("bot") for x in pending))
call("GET", "/platform/access-requests", token=clerk, expect=403)
check("non platform admin cannot review", True)
ap = call("POST", f"/platform/access-requests/{mine[0]['id']}/approve")
check("approval returns a one-time PIN", len(ap["temporary_pin"]) == 8 and ap["slug"].startswith("duka-"), ap)
t2 = first_login(req["email"], ap["temporary_pin"], "dk2468")
DK_PIN = "dk2468"
me2 = t2["profile"]
check("new business admin can sign in", me2["tenant"]["name"] == req["business_name"] and me2["user"]["role"] == "Tenant Administrator", me2["tenant"])
check("new admin is not a platform admin", me2["user"]["platform_admin"] is False)
call("POST", f"/platform/access-requests/{mine[0]['id']}/approve", expect=422)
check("cannot approve twice", True)
rq2 = call("POST", "/access-requests", {**req, "email": f"later{suffix.lower()}@sshop.test"}, token="none")
other = next(x for x in call("GET", "/platform/access-requests?status=pending")["items"] if x["email"].startswith("later"))
call("POST", f"/platform/access-requests/{other['id']}/reject", {"note": "Not a fit yet"})
check("rejected request leaves pending list", all(x["id"] != other["id"] for x in call("GET", "/platform/access-requests?status=pending")["items"]))

step("Roadmap 8: user preferences & exchange rates")
call("PUT", "/auth/preferences", {"language": "en", "font": "Comic Sans", "currency": "KES"}, expect=400)
check("unknown font refused", True)
call("PUT", "/auth/preferences", {"language": "en", "font": "Poppins", "currency": "XYZ"}, expect=400)
check("unknown currency refused", True)
call("PUT", "/auth/preferences", {"language": "en", "font": "Poppins", "currency": "USD"})
me = call("GET", "/auth/me")
check("preferences saved on the profile", me["user"]["preferences"] == {"language": "en", "font": "Poppins", "currency": "USD", "quick_sale_draggable": False,
                                                                "notify_new_orders": True, "in_app_alerts": True, "sound_alerts": False, "landing": ""}, me["user"]["preferences"])
call("PUT", "/auth/preferences", {"language": "en", "font": "Poppins", "currency": "USD", "quick_sale_draggable": True})
check("quick action preference saved (roadmap 48)", call("GET", "/auth/me")["user"]["preferences"]["quick_sale_draggable"] is True)
fx = call("GET", "/fx")
check("exchange rates for KES/USD/EUR", fx["base"] == "KES" and fx["rates"]["KES"] == 1 and 0 < fx["rates"]["USD"] < 1, fx)
call("PUT", "/auth/preferences", {"language": "de", "font": "Outfit", "currency": "KES"}, expect=400)
check("unsupported language refused", True)
for lang in ("sw", "fr", "ar"):
    call("PUT", "/auth/preferences", {"language": lang, "font": "Outfit", "currency": "KES"})
check("Swahili, French and Arabic accepted", call("GET", "/auth/me")["user"]["preferences"]["language"] == "ar")
call("PUT", "/auth/preferences", {"language": "en", "font": "Outfit", "currency": "KES"})

step("Barcode scanning: costs, branch availability, tracked orders")
store_role = next(r["id"] for r in call("GET", "/roles") if r["name"] == "Storekeeper")
skmail = f"store{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Store", "email": skmail, "pin": "4321", "role_id": store_role, "all_branches": True, "branch_ids": []})
store = call("POST", "/auth/login", {"email": skmail, "pin": "4321"})["token"]
look = call("GET", f"/products/lookup?code={codes[1]}", token=store)
check("item barcode resolves to its product", look["product"]["id"] == watch and look["stock_item"]["status"] == "in_stock", look["stock_item"])
check("cost price hidden on lookup without financial access", look["product"]["cost_price"] is None, look["product"]["cost_price"])
plist = call("GET", f"/products?q=Nduma {suffix}", token=store)["items"]
check("cost price hidden on product list", plist and plist[0]["cost_price"] is None, plist[:1])
check("cost price hidden on product detail", call("GET", f"/products/{nduma}", token=store)["product"]["cost_price"] is None)
lv = call("GET", f"/stock?q=Nduma {suffix}", token=store)["items"][0]
check("cost and cost-based value hidden on stock levels", lv["cost_price"] is None and lv["value"] is None, lv)
mv = call("GET", "/stock/movements?period=today&limit=50", token=store)["items"]
check("unit cost hidden on movements", all(m["unit_cost"] is None for m in mv))
check("admin still sees the cost", float(call("GET", f"/products/{nduma}")["product"]["cost_price"]) == 250)
call("PUT", f"/products/{nduma}", {"name": f"Nduma {suffix}", "marked_price": 400, "max_discount": 50, "category_id": cat, "cost_price": None}, token=store)
check("saving without cost access keeps the cost", float(call("GET", f"/products/{nduma}")["product"]["cost_price"]) == 250)
call("GET", f"/products/lookup?code=NO-SUCH-{suffix}", expect=404)
check("unknown barcode returns not found", True)
other = call("GET", f"/products/lookup?code={codes[1]}", branch=b2)
check("lookup lists other branches with stock", any(o["branch_id"] != b2 and o["available"] >= 1 for o in other["other_branches"]), other["other_branches"])
check("item seen from another branch is not local", other["stock_item"]["in_current_branch"] is False)
# A customer order for a tracked product needs the unit barcodes when it becomes a sale.
worder = call("POST", f"/portal/{slug}/orders", {"items": [{"product_id": watch, "quantity": 1}], "delivery_location": "Shop"}, token=ptoken)
wdetail = call("GET", f"/orders/{worder['id']}")
check("order detail flags tracked items", wdetail["items"][0]["track_items"] is True)
call("POST", f"/orders/{worder['id']}/status", {"status": "delivered", "payment": {"method": "cash"}}, expect=422)
check("tracked order cannot complete without unit barcodes", True)
call("POST", f"/orders/{worder['id']}/status", {"status": "delivered", "payment": {"method": "cash"}, "barcodes": [{"product_id": watch, "barcodes": [codes[1], codes[2]]}]}, expect=422)
check("barcode count must match the quantity", True)
wdone = call("POST", f"/orders/{worder['id']}/status", {"status": "delivered", "payment": {"method": "cash"}, "barcodes": [{"product_id": watch, "barcodes": [codes[1]]}]})
check("tracked order completes with its unit barcode", wdone["sale_id"] is not None, wdone)
check("that unit is now sold", call("GET", f"/products/lookup?code={codes[1]}")["stock_item"]["status"] == "sold")

step("Platform: open another business (audited)")
plist = call("GET", "/platform/tenants")
other_t = next(x for x in plist["items"] if x["id"] == ap["tenant_id"])
check("platform lists businesses", bool(other_t) and plist["home_tenant_id"] == login["profile"]["tenant"]["id"])
call("GET", "/platform/tenants", token=clerk, expect=403)
check("staff cannot list businesses", True)
call("POST", f"/platform/tenants/{other_t['id']}/open", token=clerk, expect=403)
check("staff cannot open another business", True)
r = call("POST", f"/platform/tenants/{other_t['id']}/open", expect=422)
check("another business never opens directly", r["error"]["title"] == "Support access needed", r)
op = support_open(other_t["id"])
check("opened business profile shows acting", op["profile"]["tenant"]["id"] == other_t["id"] and op["profile"]["acting"]["home_tenant_id"] == login["profile"]["tenant"]["id"], op["profile"].get("acting"))
acting = op["token"]
other_branch = op["profile"]["branches"][0]["id"]
me_act = call("GET", "/auth/me", token=acting, branch=other_branch)
check("full access inside the opened business", "*" in me_act["permissions"] and me_act["tenant"]["id"] == other_t["id"])
check("acting session sees only that business's data", all(x["id"] != nduma for x in call("GET", "/products?status=all", token=acting, branch=other_branch)["items"]))
audit_o = call("GET", "/audit?period=today&limit=200", token=acting, branch=other_branch)["items"]
sec_o = call("GET", f"/platform/security-audit?session_id={op['id']}")
check("support access is in the Platform Security Audit Trail (not the business's own audit feed)",
      any(x["event"] == "session_started" and x["tenant_id"] == other_t["id"] for x in sec_o["items"])
      and not any(x.get("action") == "support_started" and x.get("created_at", "") >= sec_o["items"][-1]["at"][:19] for x in audit_o), sec_o["items"][:2])
back = call("POST", f"/platform/tenants/{login['profile']['tenant']['id']}/open", token=acting, branch=other_branch)
check("return gives a normal session", back["profile"]["acting"] is None and back["profile"]["tenant"]["id"] == login["profile"]["tenant"]["id"])

step("Roadmap 14: own-data scoping, My Dashboard, activity, safe role management")
roles14 = {r["name"]: r for r in call("GET", "/roles")}
def make_user(tag, role_id):
    mail = f"{tag}{suffix.lower()}@sshop.test"
    call("POST", "/users", {"name": tag.title(), "email": mail, "pin": "4321", "role_id": role_id, "all_branches": True, "branch_ids": []})
    return call("POST", "/auth/login", {"email": mail, "pin": "4321"})["token"]
seller = make_user("seller", roles14["Salesperson"]["id"])
mine_sale = call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, token=seller)
seller_list = call("GET", "/sales?period=all&limit=200", token=seller)["items"]
check("salesperson sees only own sales", seller_list and all(x["id"] == mine_sale["sale"]["id"] for x in seller_list), len(seller_list))
call("GET", f"/sales/{s['id']}", token=seller, expect=403)
check("salesperson cannot open a colleague's sale", True)
call("GET", f"/sales/{mine_sale['sale']['id']}", token=seller)
check("salesperson opens own sale", True)
admin_id = login["profile"]["user"]["id"]
md = call("GET", f"/dashboard?period=today&mine=true&user_id={admin_id}", token=seller)
check("My Dashboard ignores another user id", float(md["kpis"]["sales"]) == 400 and md["mine"] is True, md["kpis"]["sales"])
check("My Dashboard shows own rank only", md["my_rank"] is not None and md["by_user"] == [], md.get("my_rank"))
mgr_dash = call("GET", f"/dashboard?period=today&user_id={admin_id}")
check("manager can filter by another employee", mgr_dash["kpis"]["sales"] is not None)
act = call("GET", "/dashboard/activity?mine=true", token=seller)
check("activity feed shows own actions", act and all(x["user"] in ("Seller", None) for x in act), [x["title"] for x in act][:3])
check("business activity feed for managers", len(call("GET", "/dashboard/activity")) > 0)

repo_role = call("POST", "/roles", {"name": f"Reporter {suffix}", "permissions": ["reports.view", "sales.view"]})["id"]
reporter = make_user("reporter", repo_role)
cat_keys = [r["key"] for r in call("GET", "/reports", token=reporter)["reports"]]
check("per-employee reports hidden without permission", "user_performance" not in cat_keys and "sales" in cat_keys, cat_keys)
call("GET", "/reports/user_performance?period=today", token=reporter, expect=403)
check("per-employee report refused without permission", True)

lead_role = call("POST", "/roles", {"name": f"People lead {suffix}", "permissions": ["roles.manage", "users.manage", "sales.view"]})["id"]
lead = make_user("lead", lead_role)
call("POST", "/roles", {"name": f"Sneaky {suffix}", "permissions": ["settings.manage"]}, token=lead, expect=403)
check("cannot create a role with permissions you lack", True)
call("POST", "/users", {"name": "Promoted", "email": f"promo{suffix.lower()}@sshop.test", "pin": "4321", "role_id": roles14["Manager"]["id"], "all_branches": True, "branch_ids": []}, token=lead, expect=403)
check("cannot assign a role more powerful than yours", True)
call("PUT", f"/roles/{lead_role}", {"name": f"People lead {suffix}", "permissions": ["roles.manage", "users.manage", "sales.view", "approvals.approve"]}, token=lead, expect=403)
check("cannot add permissions to a role beyond your own", True)

stock_role = call("POST", "/roles", {"name": f"Stock settings {suffix}", "permissions": ["settings.stock"]})["id"]
stocker = make_user("stocker", stock_role)
cfg = call("GET", "/settings")["settings"]
c2 = json.loads(json.dumps(cfg)); c2["stock"]["low_stock_threshold"] = cfg["stock"]["low_stock_threshold"] + 1
call("PUT", "/settings", c2, token=stocker)
check("area permission allows its own settings", True)
c3 = json.loads(json.dumps(c2)); c3["loyalty"]["points_per"] = cfg["loyalty"]["points_per"] + 1
call("PUT", "/settings", c3, token=stocker, expect=403)
check("area permission cannot change other areas", True)
call("PUT", "/settings", cfg)

call("PUT", f"/roles/{repo_role}", {"name": f"Reporter {suffix}", "permissions": ["reports.view", "sales.view"], "is_active": False}, expect=422)
check("role with users cannot be retired", True)
spare = call("POST", "/roles", {"name": f"Spare {suffix}", "permissions": ["sales.view"]})["id"]
call("PUT", f"/roles/{spare}", {"name": f"Spare {suffix}", "permissions": ["sales.view"], "is_active": False})
call("POST", "/users", {"name": "Late", "email": f"late{suffix.lower()}@sshop.test", "pin": "4321", "role_id": spare, "all_branches": True, "branch_ids": []}, expect=400)
check("retired role cannot be assigned", True)

step("Roadmap 15: leaderboards")
for m in ["revenue", "units", "sales", "orders", "profit", "margin"]:
    lb = call("GET", f"/leaderboards/products?period=today&metric={m}")
    vals = [float(x[m]) for x in lb["items"] if x[m] is not None]
    check(f"products ranked by {m}", vals == sorted(vals, reverse=True), vals[:5])
call("GET", "/leaderboards/products?metric=nonsense", expect=400)
check("unknown metric refused", True)
top = call("GET", "/leaderboards/products?period=today&metric=revenue&limit=100")["items"]
dash_today = call("GET", "/dashboard?period=today")
check("leaderboard totals match the dashboard", abs(sum(float(x["revenue"]) for x in top) - float(dash_today["kpis"]["sales"])) < 0.01 or len(top) == 100, (len(top), dash_today["kpis"]["sales"]))
check("top product carries a medal", top and top[0]["medal"] == "Gold", top[:1])
for m in ["revenue", "transactions", "avg_sale", "orders", "customers", "new_customers", "discounts", "credit"]:
    st = call("GET", f"/leaderboards/staff?period=today&metric={m}")["items"]
    vals = [float(x[m]) for x in st if x[m] is not None]
    check(f"staff ranked by {m}", vals == sorted(vals, reverse=True), vals[:5])
rep_staff = call("GET", "/leaderboards/staff?period=today", token=reporter)["items"]
check("without “view other employees” the staff board shows only the user's own row (roadmap 64)", len(rep_staff) <= 1, [x["name"] for x in rep_staff])
call("GET", "/leaderboards/products?period=today&metric=profit", token=reporter, expect=403)
rep_metrics = call("GET", "/leaderboards/products?period=today", token=reporter)["metrics"]
check("profit metrics hidden without financial access", "profit" not in rep_metrics and "margin" not in rep_metrics, rep_metrics)

step("Roadmap 16: working days, trading hours, business date")
import datetime as _dt
call("POST", "/stock/receive", {"product_id": nduma, "quantity": 10, "cost_price": 250})
base_cfg = call("GET", "/settings")["settings"]
check("workspace defaults: every day, calendar day", base_cfg["workspace"]["hours"] == {"days": [True] * 7, "open": "00:00", "close": "00:00"} and base_cfg["workspace"]["outside_hours"] == "allow", base_cfg.get("workspace"))
def put_ws(hours, outside="allow", expect=200, token=None):
    c = json.loads(json.dumps(base_cfg)); c["workspace"] = {"hours": hours, "outside_hours": outside}
    return call("PUT", "/settings", c, expect=expect, token=token)
put_ws({"days": [True] * 7, "open": "25:00", "close": "02:00"}, expect=400)
put_ws({"days": [False] * 7, "open": "08:00", "close": "20:00"}, expect=400)
check("invalid hours refused", True)
put_ws({"days": [True] * 7, "open": "08:00", "close": "20:00"}, token=stocker, expect=403)
check("hours need the workspace permission", True)
cal_today = call("GET", "/dashboard?period=today")["today"]
# Day starts at 23:59 (open 24 h): right now still belongs to yesterday's business day.
put_ws({"days": [True] * 7, "open": "23:59", "close": "23:59"})
late = call("GET", "/dashboard?period=today")
yesterday = str(_dt.date.fromisoformat(cal_today) - _dt.timedelta(days=1))
check("business today follows the day start", late["today"] == yesterday, (cal_today, late["today"]))
ls = call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
row = next(x for x in call("GET", "/sales?period=today&limit=200")["items"] if x["id"] == ls["sale"]["id"])
check("late sale stored with the business date", row["business_date"] == yesterday, row["business_date"])
check("late sale counted on its business day", any(x["id"] == ls["sale"]["id"] for x in call("GET", f"/sales?from={yesterday}&to={yesterday}&limit=200")["items"]))
mv_bd = [m for m in call("GET", f"/stock/movements?from={yesterday}&to={yesterday}&limit=200")["items"] if m["ref_id"] == ls["sale"]["id"]]
check("stock movement carries the same business date", mv_bd and all(m["business_date"] == yesterday for m in mv_bd), [m["business_date"] for m in mv_bd])
rep = call("GET", f"/reports/sales?from={yesterday}&to={yesterday}")
check("sales report includes the late sale", any(r["receipt_no"] == ls["sale"]["receipt_no"] for r in rep["rows"]))
put_ws({"days": [True] * 7, "open": "00:00", "close": "00:00"})
check("business dates already recorded never move", next(x for x in call("GET", f"/sales?from={yesterday}&to={yesterday}&limit=200")["items"] if x["id"] == ls["sale"]["id"])["business_date"] == yesterday)

# Branch override: needs the workspace permission; omitting hours keeps them.
br = next(b for b in call("GET", "/branches") if b["id"] == login["profile"]["branches"][0]["id"])
br_body = {k: br[k] for k in ("name", "code", "location", "phone", "manager_id", "is_active")}
call("PUT", f"/branches/{br['id']}", {**br_body, "hours": {"days": [True] * 6 + [False], "open": "06:00", "close": "02:00"}})
me_br = next(b for b in call("GET", "/auth/me")["branches"] if b["id"] == br["id"])
check("branch keeps its own hours", me_br["own_hours"] and me_br["hours"]["close"] == "02:00", me_br)
bm_role = call("POST", "/roles", {"name": f"Branch admin {suffix}", "permissions": ["branches.manage"]})["id"]
bm = make_user("brancher", bm_role)
call("PUT", f"/branches/{br['id']}", {**br_body, "hours": None}, token=bm, expect=403)
check("branch hours need the workspace permission", True)
call("PUT", f"/branches/{br['id']}", {**br_body, "phone": "0700000000"}, token=bm)
check("editing a branch without hours keeps them", next(b for b in call("GET", "/branches") if b["id"] == br["id"])["hours"]["close"] == "02:00")
call("PUT", f"/branches/{br['id']}", {**br_body, "hours": None})
check("branch back to the business hours", not next(b for b in call("GET", "/auth/me")["branches"] if b["id"] == br["id"])["own_hours"])

# Blocking: today is a day off; a salesperson cannot sell, a manager with the bypass can.
off = [True] * 7; off[_dt.date.fromisoformat(cal_today).weekday()] = False
put_ws({"days": off, "open": "00:00", "close": "00:00"}, outside="block")
call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, token=seller, expect=422)
check("sale blocked outside trading hours", True)
call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("bypass permission sells outside hours", True)
check("supervising template can sell after hours", "sales.outside_hours" in roles14["Manager"]["permissions"] or "sales.outside_hours" in next(r for r in call("GET", "/roles") if r["name"] == "Manager")["permissions"])
put_ws({"days": [True] * 7, "open": "00:00", "close": "00:00"}, outside="allow")
call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, token=seller)
check("allowed again after reopening", True)

step("Roadmap 17: geofencing")
call("POST", "/stock/receive", {"product_id": nduma, "quantity": 10, "cost_price": 250})
HERE, FAR = "-1.284100,36.823300,15", "-1.264900,36.802800,15"   # at the branch / ~3 km away (Westlands)
NEAR = "-1.282300,36.823300,60"                                     # ~200 m away, ±60 m (radius 150)
def sell(token=None, location=None, expect=200):
    return call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"},
                                   "client_ref": str(uuid.uuid4())}, token=token, location=location, expect=expect)
gbr = next(b for b in call("GET", "/branches") if b["id"] == BRANCH)
g_body = {k: gbr[k] for k in ("name", "code", "location", "phone", "manager_id", "is_active")}
call("PUT", f"/branches/{BRANCH}", {**g_body, "geofence": {"latitude": None, "longitude": None, "radius_m": 150, "enabled": True}}, expect=400)
call("PUT", f"/branches/{BRANCH}", {**g_body, "geofence": {"latitude": -1.2841, "longitude": 36.8233, "radius_m": 5, "enabled": True}}, expect=400)
call("PUT", f"/branches/{BRANCH}", {**g_body, "geofence": {"latitude": 95, "longitude": 36.8233, "radius_m": 150, "enabled": False}}, expect=400)
check("invalid branch location refused", True)
call("PUT", f"/branches/{BRANCH}", {**g_body, "geofence": {"latitude": -1.2841, "longitude": 36.8233, "radius_m": 175, "enabled": True}}, token=bm, expect=403)
check("branch location needs the workspace permission", True)
call("PUT", f"/branches/{BRANCH}", {**g_body, "geofence": {"latitude": -1.2841, "longitude": 36.8233, "radius_m": 150, "enabled": True}})
check("profile shows the branch fence", next(b for b in call("GET", "/auth/me")["branches"] if b["id"] == BRANCH)["geofence"]["radius_m"] == 150)
sell(token=seller)
check("anywhere rule: fence alone restricts nothing", True)
g_cfg = call("GET", "/settings")["settings"]
def put_loc(mode, areas=None, expect=200):
    c = json.loads(json.dumps(g_cfg)); c["workspace"]["location"] = {"mode": mode, "areas": areas if areas is not None else g_cfg["workspace"]["location"]["areas"]}
    return call("PUT", "/settings", c, expect=expect)
check("default rule is anywhere for every area", g_cfg["workspace"]["location"] == {"mode": "anywhere", "areas": ["sales", "returns", "stock", "transfers", "expenses", "orders", "credit"]}, g_cfg["workspace"]["location"])
put_loc("branch", ["sales", "teleport"], expect=400)
check("unknown area refused", True)
put_loc("branch")
sell(token=seller, expect=422)
check("no location: refused at a geofenced branch", True)
sell(token=seller, location=FAR, expect=422)
check("far from the branch: refused", True)
sell(token=seller, location="-1.284100,36.823300,900", expect=422)
check("imprecise reading: refused", True)
sell(token=seller, location="here,there,1", expect=422)
check("garbled location treated as none", True)
near_sale = sell(token=seller, location=NEAR)
check("within radius (with accuracy allowance): accepted", True)
sell(token=seller, location=HERE)
spender = make_user("spender", call("POST", "/roles", {"name": f"Petty cash {suffix}", "permissions": ["expenses.create", "expenses.view"]})["id"])
call("POST", "/expenses", {"category_id": transport, "amount": 100, "description": "Bus fare"}, token=spender, location=FAR, expect=422)
call("POST", "/expenses", {"category_id": transport, "amount": 100, "description": "Bus fare"}, token=clerk, location=FAR)
check("other areas restricted too (expenses); managers may work away", True)
sell(location=FAR)
check("bypass permission works anywhere", True)
check("manager template can work away", "location.bypass" in next(r for r in call("GET", "/roles") if r["name"] == "Manager")["permissions"])
put_loc("branch", ["stock"])
sell(token=seller)
check("only chosen areas are restricted", True)
aud = call("GET", "/audit?period=today&module=sales&limit=200")["items"]
loc_entry = next((x for x in aud if x["entity_id"] == near_sale["sale"]["id"] and x["location"]), None)
check("location saved in the audit trail", loc_entry is not None and abs(loc_entry["location"]["lat"] + 1.2823) < 1e-6 and loc_entry["location"]["accuracy_m"] == 60, loc_entry and loc_entry["location"])
put_loc("anywhere")
call("PUT", f"/branches/{BRANCH}", {**g_body, "geofence": {"latitude": -1.2841, "longitude": 36.8233, "radius_m": 150, "enabled": False}})
sell(token=seller)
check("back to anywhere", True)

step("Record Sale: strict barcode validation")
import threading as _th
ring = call("POST", "/products", {"name": f"Ring {suffix}", "marked_price": 900, "cost_price": 500, "track_items": True})["result"]["id"]
chain = call("POST", "/products", {"name": f"Chain {suffix}", "marked_price": 700, "cost_price": 400, "track_items": True})["result"]["id"]
R = [f"RG{suffix}{i}" for i in range(5)]
call("POST", "/stock/receive", {"product_id": ring, "quantity": 4, "barcodes": R[:4]})
call("POST", "/stock/receive", {"product_id": chain, "quantity": 1, "barcodes": [f"CH{suffix}"]})
call("POST", "/stock/receive", {"product_id": ring, "quantity": 1, "barcodes": [R[4]], "branch_id": b2}, branch=b2)
def cb(code, product=ring, expect=200):
    return call("POST", "/sales/check-barcode", {"product_id": product, "barcode": code}, token=seller, expect=expect)
def title(code, product=ring):
    return cb(code, product, 422)["error"]["title"]
check("valid item accepted at scan time", cb(R[0])["ok"] is True)
check("another product's barcode: mismatch", title(f"CH{suffix}") == "Barcode mismatch")
check("unknown barcode", title(f"NOPE{suffix}") == "Unknown barcode")
check("item held at another branch", title(R[4]) == "Wrong branch")
def sell_items(codes, token=None, expect=200):
    return call("POST", "/sales", {"items": [{"product_id": ring, "quantity": 1, "unit_price": 900, "barcode": c} for c in codes],
                                   "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, token=token or seller, expect=expect)
check("same item twice in one sale refused", sell_items([R[1], R[1]], expect=422)["error"]["title"] == "Already in this sale")
check("checkout refuses another product's barcode", sell_items([f"CH{suffix}"], expect=422)["error"]["title"] == "Barcode mismatch")
sell_items([R[0]])
check("sold item refused at scan", title(R[0]) == "Item already sold")
check("sold item refused at checkout", sell_items([R[0]], expect=422)["error"]["title"] == "Item already sold")
tr = call("POST", "/transfers", {"to_branch_id": b2, "items": [{"product_id": ring, "quantity": 1, "barcodes": [R[3]]}], "submit": True})
call("POST", f"/transfers/{tr['id']}/dispatch")
check("item in transit refused", title(R[3]) == "Item in transit")
# Two tills sell the same unit at the same moment: exactly one succeeds.
results = []
def race():
    try:
        sell_items([R[2]]); results.append(200)
    except AssertionError as e:
        results.append(422 if "422" in str(e) else str(e))
threads = [_th.Thread(target=race) for _ in range(2)]
[t_.start() for t_ in threads]; [t_.join() for t_ in threads]
check("simultaneous sale of one unit: one wins", sorted(results) == [200, 422], results)
mv = [m for m in call("GET", f"/stock/movements?period=today&product_id={ring}&limit=50")["items"] if m["kind"] == "sale"]
check("exact units cleared with a movement each (barcodes masked)", sorted(m["barcode"] for m in mv) == sorted([mask(R[0]), mask(R[2])]), [m["barcode"] for m in mv])
check("units cleared only by completed sales", next(x for x in call("GET", f"/stock?q=Ring {suffix}")["items"])["on_hand"] == 1)

step("Roadmap 18: transfer receipt with discrepancies")
call("POST", "/stock/receive", {"product_id": nduma, "quantity": 10, "cost_price": 250})
call("POST", "/stock/receive", {"product_id": chain, "quantity": 2, "barcodes": [f"CH{suffix}b", f"CH{suffix}c"]})
def level(pid, br):
    return call("GET", f"/stock?q=Nduma {suffix}", branch=br)["items"][0]["on_hand"]
src0, dst0 = level(nduma, BRANCH), level(nduma, b2)
dt = call("POST", "/transfers", {"to_branch_id": b2, "items": [{"product_id": nduma, "quantity": 6},
                                  {"product_id": chain, "quantity": 2, "barcodes": [f"CH{suffix}b", f"CH{suffix}c"]}], "submit": True})
call("POST", f"/transfers/{dt['id']}/dispatch")
lines = {(i["product_id"], i["barcode"]): i["id"] for i in call("GET", f"/transfers/{dt['id']}")["items"]}
nd_line, ch_damaged = lines[(nduma, None)], lines[(chain, mask(f"CH{suffix}c"))]
call("POST", f"/transfers/{dt['id']}/receive", {"lines": [{"id": nd_line, "short": 2, "damaged": 1}], "reason": ""}, branch=b2, expect=400)
check("discrepancy needs a reason", True)
call("POST", f"/transfers/{dt['id']}/receive", {"lines": [{"id": nd_line, "short": 5, "damaged": 2}], "reason": "Box crushed"}, branch=b2, expect=400)
check("cannot report more than was sent", True)
call("POST", f"/transfers/{dt['id']}/receive", {"lines": [{"id": str(uuid.uuid4()), "short": 1}], "reason": "Box crushed"}, branch=b2, expect=400)
check("lines must belong to the transfer", True)
rc = call("POST", f"/transfers/{dt['id']}/receive", {"lines": [{"id": nd_line, "short": 2, "damaged": 1}, {"id": ch_damaged, "damaged": 1}],
                                                     "reason": "2 missing from the carton, 1 crushed; chain clasp broken"}, branch=b2)
check("received with discrepancies", rc["status"] == "received" and rc["short"] == 2 and rc["damaged"] == 2, rc)
check("only good units become stock at the destination", level(nduma, b2) - dst0 == 3, (dst0, level(nduma, b2)))
check("source was reduced by everything sent", src0 - level(nduma, BRANCH) == 6, (src0, level(nduma, BRANCH)))
dd = call("GET", f"/transfers/{dt['id']}")
nl = next(i for i in dd["items"] if i["id"] == nd_line)
check("line shows received / short / damaged", (nl["received_qty"], nl["short_qty"], nl["damaged_qty"]) == (3, 2, 1), nl)
check("transfer keeps the reason", dd["transfer"]["short_units"] == 2 and dd["transfer"]["damaged_units"] == 2 and "carton" in dd["transfer"]["discrepancy_reason"])
mv_t = [m for m in call("GET", f"/stock/movements?period=today&limit=200&branch_id={b2}", branch=b2)["items"] if m["ref_id"] == dt["id"]]
kinds = sorted((m["kind"], m["quantity"]) for m in mv_t if m["product_id"] == nduma)
check("ledger: in 6, loss 2, damage 1", kinds == [("damage", -1), ("loss", -2), ("transfer_in", 6)], kinds)
check("damaged tracked unit written off, good one in stock",
      title(f"CH{suffix}b", chain) == "Wrong branch" and title(f"CH{suffix}c", chain) == "Item written off")
aud_t = [x for x in call("GET", f"/audit?period=today&entity_id={dt['id']}&limit=20")["items"] if x["action"] == "receive"]
check("receipt audited with the discrepancy", aud_t and "carton" in aud_t[0]["comments"], aud_t[:1])
ok_t = call("POST", "/transfers", {"to_branch_id": b2, "items": [{"product_id": nduma, "quantity": 1}], "submit": True})
call("POST", f"/transfers/{ok_t['id']}/dispatch")
check("receipt with no body still receives everything", call("POST", f"/transfers/{ok_t['id']}/receive", branch=b2)["status"] == "received")

step("Product photos: validation, limit, retry-safe uploads")
def upload(pid, data, ref=None, expect=200, thumb=None):
    boundary = "sshop" + uuid.uuid4().hex
    parts = []
    if ref:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="upload_ref"\r\n\r\n{ref}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="p.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + data + b"\r\n")
    if thumb:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="thumb"; filename="t.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + thumb + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(BASE + f"/api/products/{pid}/photos", data=b"".join(parts), method="POST")
    req.add_header("Authorization", "Bearer " + TOKEN)
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    try:
        with urllib.request.urlopen(req) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    payload = json.loads(raw) if raw[:1] == b"{" else raw
    if status != expect:
        raise AssertionError(f"photo upload → {status} (expected {expect}): {payload}")
    return payload
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000
ph_prod = call("POST", "/products", {"name": f"Photo Test {suffix}", "marked_price": 100})["result"]["id"]
ref = str(uuid.uuid4())
first = upload(ph_prod, PNG, ref)
# Roadmap 75: a small copy for grids; photos without one serve the original.
THUMB = b"\x89PNG\r\n\x1a\n" + b"\x01" * 300
tp_prod = call("POST", "/products", {"name": f"Thumb Test {suffix}", "marked_price": 100})["result"]["id"]
tp = upload(tp_prod, PNG, str(uuid.uuid4()), thumb=THUMB)
check("photo thumbnail stored and served with ?size=thumb", call("GET", f"/photos/{tp['id']}?size=thumb") == THUMB and call("GET", f"/photos/{tp['id']}") == PNG)
check("older photos without a thumbnail serve the original", call("GET", f"/photos/{first['id']}?size=thumb") == PNG)
again = upload(ph_prod, PNG, ref)
check("same pending photo sent twice is stored once", again["id"] == first["id"] and again.get("duplicate") is True)
check("not-an-image refused", upload(ph_prod, b"%PDF-1.4 hello", str(uuid.uuid4()), expect=422)["error"]["title"] == "Not a photo")
check("2.5 MB photo accepted (body limit fits the 3 MB rule)", "id" in upload(ph_prod, PNG + b"\x00" * (2_500_000), str(uuid.uuid4())))
check("over 3 MB refused", upload(ph_prod, PNG + b"\x00" * (3_200_000), str(uuid.uuid4()), expect=422)["error"]["title"] == "Photo too large")
limit = call("GET", "/settings")["settings"]["product"]["max_photos"]
# Roadmap 190: the same image twice on one product is refused; distinct photos below differ by a few bytes.
check("the same image twice on one product is refused", upload(ph_prod, PNG, str(uuid.uuid4()), expect=422)["error"]["title"] == "Already a photo of this product")
for _ in range(limit - 2):
    upload(ph_prod, PNG + uuid.uuid4().bytes, str(uuid.uuid4()))
check("limit enforced", upload(ph_prod, PNG + uuid.uuid4().bytes, str(uuid.uuid4()), expect=422)["error"]["title"] == "Photo limit reached")
check("photo count matches what was stored", len(call("GET", f"/products/{ph_prod}")["photos"]) == limit)

step("Credit Sales: recall to stock")
call("POST", "/stock/receive", {"product_id": nduma, "quantity": 5, "cost_price": 250})
RC = [f"RC{suffix}a", f"RC{suffix}b"]
call("POST", "/stock/receive", {"product_id": ring, "quantity": 2, "barcodes": RC})
rcs = call("POST", "/sales", {"customer_id": cust_id, "items": [{"product_id": nduma, "quantity": 3, "unit_price": 400},
        {"product_id": ring, "quantity": 1, "unit_price": 900, "barcode": RC[0]}], "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
rc_id = rcs["credit"]["id"]
rc = call("GET", f"/credit/{rc_id}")
nd_item = next(i for i in rc["items"] if not i["tracked"])
rg_item = next(i for i in rc["items"] if i["tracked"])
check("credit detail lists what was sold (item barcode masked)", rc["can_recall"] and rg_item["barcode"] == mask(RC[0]) and nd_item["quantity"] == 3)
def recall(items, reason="Customer could not pay", settle="", expect=200, token=None, **kw):
    return call("POST", f"/credit/{rc_id}/recall", {"items": items, "reason": reason, "settle": settle, **kw}, token=token, expect=expect)
call("POST", f"/credit/{rc_id}/recall", {"items": [{"sale_item_id": nd_item["id"], "quantity": 1}], "reason": "x"}, token=reporter, expect=403)
check("recall needs permission", True)
check("reason required", recall([{"sale_item_id": nd_item["id"], "quantity": 1}], reason="", expect=400) is not None)
check("tracked unit must be scanned", recall([{"sale_item_id": rg_item["id"], "quantity": 1}], expect=422)["error"]["title"] == "Scan required")
check("wrong barcode refused", recall([{"sale_item_id": rg_item["id"], "quantity": 1, "barcodes": [RC[1]]}], expect=422)["error"]["title"] == "Barcode mismatch")
check("cannot recall more than sold", recall([{"sale_item_id": nd_item["id"], "quantity": 4}], expect=422)["error"]["title"] == "Too many")
nd_before = call("GET", f"/stock?q=Nduma {suffix}")["items"][0]["on_hand"]
r1 = recall([{"sale_item_id": nd_item["id"], "quantity": 1}], reason="One bag returned unopened")
rc = call("GET", f"/credit/{rc_id}")
check("partial recall reduces the balance", float(rc["credit"]["balance"]) == 1200 + 900 - 400 - 0 and rc["credit"]["recall_state"] == "partially_recalled", rc["credit"])
check("collection continues on what is still owed", rc["credit"]["status"] in ("outstanding", "overdue"))
check("stock back at the original branch", call("GET", f"/stock?q=Nduma {suffix}")["items"][0]["on_hand"] == nd_before + 1)
mvr = [m for m in call("GET", "/stock/movements?period=today&limit=100")["items"] if "Credit sale recall" in (m["notes"] or "")]
check("ledger shows the recall", any(m["kind"] == "customer_return" and m["quantity"] == 1 for m in mvr))
call("POST", f"/credit/{rc_id}/payments", {"amount": 1500, "method": "cash"})
over = recall([{"sale_item_id": nd_item["id"], "quantity": 2}, {"sale_item_id": rg_item["id"], "quantity": 1, "barcodes": [RC[0]]}], expect=422)
check("overpayment must be settled explicitly", over["error"]["title"] == "Customer has overpaid", over)
r2 = recall([{"sale_item_id": nd_item["id"], "quantity": 2}, {"sale_item_id": rg_item["id"], "quantity": 1, "barcodes": [RC[0]]}],
            reason="Goods collected back", settle="credit")
rc = call("GET", f"/credit/{rc_id}")
last = rc["recalls"][-1]
check("full recall closes the credit as Recalled", rc["credit"]["status"] == "recalled" and rc["credit"]["recall_state"] == "recalled", rc["credit"])
check("overpayment kept as customer credit (no payout)", float(last["customer_credit"]) == 1500 and float(last["balance_after"]) == 0, last)
check("payment history untouched", [float(x["amount"]) for x in rc["payments"]] == [1500.0], rc["payments"])
check("exact unit back in stock", call("POST", "/sales/check-barcode", {"product_id": ring, "barcode": RC[0]})["ok"] is True)
check("nothing left to recall", recall([{"sale_item_id": nd_item["id"], "quantity": 1}], expect=422)["error"]["title"] == "Cannot recall")
aud_r = call("GET", f"/audit?period=today&entity_id={rc_id}&limit=20")["items"]
check("recall audited with balances", any(x["action"] == "recall" and x["after"]["balance_before"] is not None for x in aud_r))

step("Hardening: another business cannot reach this one")
# The administrator of a second business (all permissions there) attacks this business's records by id.
_r = urllib.request.Request(BASE + "/api/auth/me"); _r.add_header("Authorization", "Bearer " + t2["token"])
x_branch = json.load(urllib.request.urlopen(_r))["branches"][0]["id"]
x_appr = call("GET", "/approvals?status=all&limit=1")["items"][0]["id"]
x_exp = call("POST", "/expenses", {"category_id": rent, "amount": 50, "description": "Water"})["result"]["id"]
def attack(method, path, body=None):
    req = urllib.request.Request(BASE + "/api" + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + t2["token"])
    req.add_header("X-Branch-Id", x_branch)
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            body_ = json.loads(raw) if raw[:1] in (b"{", b"[") else raw
            # A list scoped to the caller's own business may answer 200 — but it must be empty.
            empty = body_ == [] or (isinstance(body_, dict) and body_.get("items") == [])
            return 404 if empty else r.status
    except urllib.error.HTTPError as e:
        return e.code
targets = [
    ("GET", f"/products/{nduma}"), ("PUT", f"/products/{nduma}", {"name": "HACKED", "marked_price": 1}),
    ("POST", f"/products/{nduma}/status", {"is_active": False}), ("DELETE", f"/products/{ph_prod}/photos/{first['id']}"),
    ("GET", f"/sales/{mine_sale['sale']['id']}"), ("POST", f"/sales/{mine_sale['sale']['id']}/cancel", {"reason": "x"}),
    ("POST", f"/sales/{mine_sale['sale']['id']}/return", {"items": [], "reason": "x"}),
    ("GET", f"/customers/{cust_id}"), ("PUT", f"/customers/{cust_id}", {"first_name": "HACKED"}),
    ("GET", f"/credit/{credit_id}"), ("POST", f"/credit/{credit_id}/payments", {"amount": 1, "method": "cash"}),
    ("POST", f"/credit/{credit_id}/write-off", {"reason": "x"}), ("POST", f"/credit/{rc_id}/recall", {"items": [], "reason": "xxxx"}),
    ("GET", f"/orders/{o2['id']}"), ("POST", f"/orders/{o2['id']}/status", {"status": "cancelled"}),
    ("GET", f"/transfers/{dt['id']}"), ("POST", f"/transfers/{ok_t['id']}/receive"), ("POST", f"/transfers/{dt['id']}/cancel", {"reason": "x"}),
    ("POST", f"/expenses/{x_exp}/void"),
    ("POST", f"/approvals/{x_appr}/approve", {"comments": "x"}), ("POST", f"/approvals/{x_appr}/reject", {"comments": "x"}),
    ("PUT", f"/branches/{BRANCH}", {"name": "HACKED", "code": "HX"}), ("PUT", f"/roles/{repo_role}", {"name": "HACKED", "permissions": ["*"]}),
    ("PUT", f"/users/{admin_id}", {"name": "HACKED", "email": "x@x.test", "phone": "", "role_id": repo_role, "all_branches": True, "branch_ids": []}),
    ("POST", f"/users/{admin_id}/reset-pin", {"pin": "9999"}),
    ("POST", "/sales/check-barcode", {"product_id": ring, "barcode": RC[1]}),
    ("POST", "/stock/receive", {"product_id": nduma, "quantity": 5, "branch_id": BRANCH}),
    ("GET", f"/stock/availability/{nduma}"), ("GET", f"/audit?entity_id={nduma}"),
    ("GET", f"/dashboard?branch_id={BRANCH}"), ("GET", f"/reports/sales?branch_id={BRANCH}"),
    ("GET", f"/leaderboards/products?branch_id={BRANCH}"),
]
leaks = []
for t_ in targets:
    st = attack(*t_)
    if st < 400 or st >= 500:
        leaks.append(f"{t_[0]} {t_[1]} → {st}")
check(f"{len(targets)} cross-business attempts all refused", not leaks, leaks)
check("nothing changed by the attempts", call("GET", f"/products/{nduma}")["product"]["name"] == f"Nduma {suffix}"
      and next(b_ for b_ in call("GET", "/branches") if b_["id"] == BRANCH)["name"] != "HACKED")
check("lists never show another business's records",
      all(x["id"] != nduma for x in call("GET", "/products?status=all&limit=200", token=t2["token"], branch=x_branch)["items"]))

step("Hardening: rate limits and health")
codes = []
def _attempt(i):
    req = urllib.request.Request(BASE + "/api/auth/login", method="POST", data=json.dumps({"email": f"nobody{i}@sshop.test", "pin": "0000"}).encode())
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Forwarded-For", f"203.0.113.{int(suffix, 36) % 250 if suffix.isalnum() else 7}")
    try:
        urllib.request.urlopen(req)
        return 200
    except urllib.error.HTTPError as e:
        return e.code
# Sent together, so the 30-per-5-minutes limit is reached however slow the machine is (each wrong PIN costs a hash).
import concurrent.futures as _cf
with _cf.ThreadPoolExecutor(max_workers=8) as _pool:
    codes = list(_pool.map(_attempt, range(34)))
check("sign-in rate limited per client", codes.count(429) >= 1 and codes.count(400) >= 1 and set(codes) <= {400, 429}, sorted(set(codes)))
check("health check pings the database", urllib.request.urlopen(BASE + "/healthz").read() == b"ok")
# Roadmap 88: the Product User Manual downloads from the sign-in screen without signing in (a PDF, not the app page).
_man = urllib.request.urlopen(BASE + "/SShop_Product_User_Manual.pdf")
_body = _man.read()
check("user manual is public and a PDF", _man.status == 200 and _body[:5] == b"%PDF-" and "pdf" in _man.headers.get("Content-Type", ""), _man.headers.get("Content-Type"))

step("Offline POS: queued sales sync with their real time")
import datetime as _dt2
call("POST", "/stock/receive", {"product_id": nduma, "quantity": 5, "cost_price": 250})
def iso(dt): return dt.astimezone(_dt2.timezone.utc).isoformat().replace("+00:00", "Z")
now_ = _dt2.datetime.now(_dt2.timezone.utc)
off_ref = str(uuid.uuid4())
off_body = {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"},
            "client_ref": off_ref, "offline_at": iso(now_ - _dt2.timedelta(hours=2))}
o1 = call("POST", "/sales", off_body, token=seller)
o2_ = call("POST", "/sales", off_body, token=seller)
check("synced twice, recorded once", o1["sale"]["id"] == o2_["sale"]["id"])
row = next(x for x in call("GET", "/sales?period=all&limit=200")["items"] if x["id"] == o1["sale"]["id"])
sold = _dt2.datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
check("sale keeps the moment it was made", abs((sold - (now_ - _dt2.timedelta(hours=2))).total_seconds()) < 5 and row["synced_at"], row)
mv_o = [m for m in call("GET", "/stock/movements?period=all&limit=200")["items"] if m["ref_id"] == o1["sale"]["id"]]
check("stock movement carries the same time", mv_o and abs((_dt2.datetime.fromisoformat(mv_o[0]["created_at"].replace("Z", "+00:00")) - sold).total_seconds()) < 5)
old = dict(off_body, client_ref=str(uuid.uuid4()), offline_at=iso(now_ - _dt2.timedelta(hours=80)))
check("too old to sync is refused", call("POST", "/sales", old, token=seller, expect=422)["error"]["title"] == "Offline sale too old")
fut = dict(off_body, client_ref=str(uuid.uuid4()), offline_at=iso(now_ + _dt2.timedelta(hours=2)))
check("future time refused", call("POST", "/sales", fut, token=seller, expect=422)["error"]["title"] == "Offline sale too old")
live = dict(off_body, client_ref=str(uuid.uuid4()), customer_id=cust_id, payment={"method": "credit"})
check("credit cannot be recorded offline", call("POST", "/sales", live, token=seller, expect=422)["error"]["title"] == "Needs a connection")
call("POST", "/sales", {k: v for k, v in off_body.items() if k != "client_ref"}, token=seller, expect=400)
check("offline sales need a client reference", True)
check("sync is audited", any(x["action"] == "offline_sync" for x in call("GET", f"/audit?period=all&entity_id={o1['sale']['id']}&limit=20")["items"]))

step("Record Sale: manual M-Pesa (code optional) and STK separation")
call("POST", "/stock/receive", {"product_id": nduma, "quantity": 6, "cost_price": 250})
def mp(ref="", expect=200):
    return call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}],
                                   "payment": {"method": "mpesa", "reference": ref, "phone": ""}, "client_ref": str(uuid.uuid4())}, expect=expect)
check("M-Pesa sale without number or code", mp()["sale"]["payment_method"] == "mpesa")
check("malformed code refused", mp("BAD", 422)["error"]["title"] == "Check the M-Pesa code")
code = ("QF" + uuid.uuid4().hex[:8]).upper()
mp(code)
check("valid code accepted once", True)
check("same code cannot be used twice", mp(code.lower(), 422)["error"]["title"] == "M-Pesa code already used")
off_mp = {"items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "mpesa", "reference": ""},
          "client_ref": str(uuid.uuid4()), "offline_at": iso(_dt2.datetime.now(_dt2.timezone.utc) - _dt2.timedelta(minutes=10))}
check("manual M-Pesa can be recorded offline", call("POST", "/sales", off_mp)["sale"]["payment_method"] == "mpesa")

step("Ordering link: show product prices")
pcfg = call("GET", "/settings")["settings"]
check("prices shown by default", pcfg["orders"]["show_prices"] is True and call("GET", f"/portal/{slug}", token="none")["show_prices"] is True)
def has_price(v):
    if isinstance(v, dict):
        return any(k in ("price", "unit_price", "line_total", "total", "marked_price") for k in v) or any(has_price(x) for x in v.values())
    if isinstance(v, list):
        return any(has_price(x) for x in v)
    return False
pc = json.loads(json.dumps(pcfg)); pc["orders"]["show_prices"] = False
call("PUT", "/settings", pc)
cat_np = call("GET", f"/portal/{slug}/catalogue", token=ptoken)
check("catalogue sends no prices", not has_price(cat_np) and len(cat_np["products"]) > 0)
check("product detail sends no prices", not has_price(call("GET", f"/portal/{slug}/products/{nduma}", token=ptoken)))
tr_np = call("GET", f"/portal/track/{o2['track_token']}", token="none")
# Roadmap 130: a submitted order's own tracking page shows what it was recorded at (the link is that order's secret).
check("tracking shows the order's own recorded prices", has_price(tr_np) and tr_np["business"]["show_prices"] is True)
check("staff screens keep prices", call("GET", f"/products/{nduma}")["product"]["marked_price"] is not None)
pc["orders"]["show_prices"] = True
call("PUT", "/settings", pc)
check("prices back when switched on", has_price(call("GET", f"/portal/{slug}/catalogue", token=ptoken)))

step("Exchange: return and sell in one step, difference only")
mug = call("POST", "/products", {"name": f"Mug {suffix}", "marked_price": 600, "cost_price": 300})["result"]["id"]
pen = call("POST", "/products", {"name": f"Pen {suffix}", "marked_price": 100, "cost_price": 40})["result"]["id"]
call("POST", "/stock/receive", {"product_id": mug, "quantity": 5, "cost_price": 300})
call("POST", "/stock/receive", {"product_id": pen, "quantity": 5, "cost_price": 40})
call("POST", "/stock/receive", {"product_id": nduma, "quantity": 4, "cost_price": 250})
def on_hand(name):
    return call("GET", f"/stock?q={name} {suffix}")["items"][0]["on_hand"]
xs = call("POST", "/sales", {"items": [{"product_id": nduma, "quantity": 2, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
xs_id = xs["sale"]["id"]
nd_line_x = xs["items"][0]["id"]
nd0, mug0, pen0 = on_hand("Nduma"), on_hand("Mug"), on_hand("Pen")
def ex(body, expect=200):
    base_ = {"return_items": [{"sale_item_id": nd_line_x, "quantity": 1}], "payment": {"method": "cash"}, "reason": "Wrong item", "client_ref": str(uuid.uuid4())}
    return call("POST", f"/sales/{xs_id}/exchange", {**base_, **body}, expect=expect)
call("POST", f"/sales/{xs_id}/exchange", {"return_items": [{"sale_item_id": nd_line_x, "quantity": 1}], "items": [{"product_id": mug, "quantity": 1, "unit_price": 600}],
     "payment": {"method": "cash"}, "reason": ""}, expect=400)
check("exchange needs a reason", True)
ref_a = str(uuid.uuid4())
xa = ex({"items": [{"product_id": mug, "quantity": 1, "unit_price": 600}], "client_ref": ref_a})
pays_a = sorted((p_["method"], float(p_["amount"])) for p_ in xa["payments"])
check("customer pays only the difference", float(xa["sale"]["total"]) == 600 and pays_a == [("cash", 200.0), ("exchange", 400.0)], pays_a)
check("retry returns the same exchange", ex({"items": [{"product_id": mug, "quantity": 1, "unit_price": 600}], "client_ref": ref_a})["sale"]["id"] == xa["sale"]["id"])
check("stock moved both ways", on_hand("Nduma") == nd0 + 1 and on_hand("Mug") == mug0 - 1, (on_hand("Nduma"), on_hand("Mug")))
check("surplus needs a refund method", ex({"items": [{"product_id": pen, "quantity": 1, "unit_price": 100}], "refund_method": ""}, 422)["error"]["title"] == "Choose the refund method")
xb = ex({"items": [{"product_id": pen, "quantity": 1, "unit_price": 100}], "refund_method": "cash"})
pays_b = sorted((p_["method"], float(p_["amount"])) for p_ in xb["payments"])
check("surplus refunded; payments equal the new total", pays_b == [("cash", -300.0), ("exchange", 400.0)] and sum(a_ for _, a_ in pays_b) == 100.0, pays_b)
orig = call("GET", f"/sales/{xs_id}")
exch_total = sum(float(p_["amount"]) for d in (orig, xa, xb) for p_ in d["payments"] if p_["method"] == "exchange")
check("exchange payments net to zero", abs(exch_total) < 0.01, exch_total)
check("original sale fully returned", orig["sale"]["status"] == "returned" and on_hand("Pen") == pen0 - 1)
cr_sale = call("POST", "/sales", {"customer_id": cust_id, "items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
check("credit sales use recall instead", call("POST", f"/sales/{cr_sale['sale']['id']}/exchange", {"return_items": [{"sale_item_id": cr_sale["items"][0]["id"], "quantity": 1}],
      "items": [{"product_id": pen, "quantity": 1, "unit_price": 100}], "payment": {"method": "cash"}, "reason": "swap"}, expect=422)["error"]["title"] == "Credit sale")
check("exchange audited", any(x["action"] == "exchange" for x in call("GET", f"/audit?period=today&entity_id={xa['sale']['id']}&limit=10")["items"]))

step("Query strings: paging & flags on every list")
for path in ["/sales?period=all&limit=5&offset=0", "/products?limit=5&offset=5&status=all", "/stock?limit=5", "/stock/movements?period=all&limit=5",
             "/stock/items?limit=5", "/stock/adjustments?period=all&limit=5", "/transfers?limit=5", "/customers?limit=5&with_credit=true",
             "/credit?status=all&limit=5", "/orders?status=all&limit=5", "/expenses?period=all&limit=5", "/approvals?status=all&mine=true&limit=5",
             "/audit?period=week&limit=5", f"/customers/{cust_id}/loyalty?limit=5", "/pos/products?all=true", "/notifications?unread=true&limit=5"]:
    try:
        call("GET", path)
        check(f"GET {path}", True)
    except AssertionError as e:
        check(f"GET {path}", False, str(e))

step("Roadmap 34–36: platform owner — directory, activity, PIN reset, activation")
dk = me2["tenant"]["id"]
dk_admin = me2["user"]["id"]
dk_slug = me2["tenant"]["slug"]
dk_email = me2["user"]["email"]
dk_name = me2["tenant"]["name"]
home_id = login["profile"]["tenant"]["id"]
dk_row = next(x for x in call("GET", "/platform/tenants")["items"] if x["id"] == dk)
check("directory: admin contact, status, activation, billing", dk_row["admin_email"] == dk_email and dk_row["status"] == "active"
      and dk_row["activated_at"] and dk_row["billing"]["status"] == "not_set", dk_row)
dd = call("GET", f"/platform/tenants/{dk}")
check("detail: onboarding details from the access request", dd["onboarding"]["business_type"] == "Retail shop" and dd["onboarding"]["branches"] == 2, dd["onboarding"])
check("detail: users, admins and branches", any(u["id"] == dk_admin and u["is_admin"] for u in dd["users"]) and len(dd["branches"]) >= 1)
denied = []
for m_, p_, b_ in [("GET", "/platform/tenants", None), ("GET", f"/platform/tenants/{home_id}", None), ("GET", "/platform/activity", None),
                   ("GET", "/platform/billing", None), ("GET", "/platform/billing/vendor", None),
                   ("POST", f"/platform/tenants/{home_id}/status", {"status": "deactivated", "reason": "takeover"}),
                   ("POST", f"/platform/tenants/{home_id}/users/{dk_admin}/reset-pin", None),
                   ("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "amount": 1, "start_date": "2026-01-01"}),
                   ("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "other", "amount": 1, "description": "self"})]:
    try:
        call(m_, p_, b_, token=t2["token"], branch="none", expect=403)
    except AssertionError as e:
        denied.append(str(e))
check("a business administrator never reaches platform-owner endpoints", not denied, denied)
call("POST", "/auth/login", {"email": dk_email, "pin": "wrong-pin"}, expect=400)
fails = call("GET", f"/platform/activity?activity=login_failed&tenant_id={dk}&period=today")
check("failed sign-in recorded and visible to the platform owner", fails["total"] >= 1 and fails["items"][0]["business"] == dk_name, fails)
logins = call("GET", f"/platform/activity?activity=login&tenant_id={dk}&user_id={dk_admin}&period=week")
check("sign-ins filtered by business and user", logins["total"] >= 1 and all(i["user_id"] == dk_admin for i in logins["items"]), logins["total"])
sales_act = call("GET", f"/platform/activity?activity=sale&tenant_id={home_id}&period=today")
check("sales activity across businesses", sales_act["totals"]["sale"] >= 1 and sales_act["totals"]["login"] == 0, sales_act["totals"])
call("GET", "/platform/activity?activity=nonsense", expect=400)
rp = call("POST", f"/platform/tenants/{dk}/users/{dk_admin}/reset-pin")
call("POST", "/auth/login", {"email": dk_email, "pin": DK_PIN}, expect=400)
t2 = first_login(dk_email, rp["temporary_pin"], "dk1357")
DK_PIN = "dk1357"
check("platform PIN reset: old PIN refused, one-time PIN works once and is replaced", t2["profile"]["tenant"]["id"] == dk
      and t2["profile"]["user"]["must_change_pin"] is False)
check("PIN reset in the business's own audit trail", any(a["action"] == "reset_pin" and a["module"] == "platform"
      for a in call("GET", "/audit?period=today&module=platform", token=t2["token"], branch="none")["items"]))

step("Roadmap 37–39: billing plans, invoices, Paystack, receipts")
today_ = datetime.date.today().isoformat()
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "amount": 0, "start_date": today_}, expect=400)
check("subscription without an amount refused", True)
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "amount": 2500, "frequency": "weekly", "start_date": today_}, expect=400)
check("unknown frequency refused", True)
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "amount": 2500, "frequency": "monthly", "start_date": today_,
                                                     "next_due_date": today_, "grace_days": 5, "auto_renew": True, "notes": "internal note"})
T2 = {"token": t2["token"], "branch": "none"}
mb = call("GET", "/billing", **T2)
check("business sees its plan and status", mb["plan"]["model"] == "subscription" and float(mb["plan"]["amount"]) == 2500 and mb["summary"]["status"] == "payment_due", mb["summary"])
check("internal plan notes are not shown to the business", "notes" not in mb["plan"])
check("vendor bank details masked", mb["vendor"]["bank_name"] == "I&M Bank" and mb["vendor"]["account_masked"] == "•••450" and "account_number" not in mb["vendor"], mb["vendor"])
inv = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "next_period"})
check("invoice for the next period", inv["number"].startswith("INV-"), inv)
call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "next_period"}, expect=422)
check("the same period cannot be invoiced twice", True)
mb = call("GET", "/billing", **T2)
inv_doc = next(d for d in mb["documents"] if d["id"] == inv["id"])
check("invoice: number, period, due date, status", inv_doc["status"] == "open" and inv_doc["period_start"] == today_ and inv_doc["due_date"] == today_
      and float(mb["summary"]["outstanding"]) == 2500, inv_doc)
call("GET", f"/billing/documents/{inv['id']}", expect=404)
check("another business cannot open this invoice", True)
call("POST", f"/billing/invoices/{inv['id']}/pay", expect=404)
check("another business cannot pay this invoice", True)
clerk_bill = call("GET", "/billing", token=clerk, expect=403)
check("billing needs the settings.billing permission", True)
next_due_before = mb["plan"]["next_due_date"]
if PS_PORT:
    st_ = call("POST", f"/billing/invoices/{inv['id']}/pay", **T2)
    ref = st_["reference"]
    check("Pay now opens Paystack for this invoice only", st_["authorization_url"].endswith(ref) and PS[ref]["amount"] == 250000
          and PS[ref]["currency"] == "KES" and PS[ref]["metadata"]["invoice_id"] == inv["id"], PS.get(ref))
    v = call("POST", "/billing/paystack/verify", {"reference": ref}, **T2)
    check("not paid yet → still pending (the return page is not proof)", v["status"] == "pending", v)
    PS[ref]["status"] = "success"
    v = call("POST", "/billing/paystack/verify", {"reference": ref}, **T2)
    check("verified with Paystack → success with a receipt", v["status"] == "success" and v["receipt_no"].startswith("RCT-"), v)
    v2 = call("POST", "/billing/paystack/verify", {"reference": ref}, **T2)
    check("verifying again changes nothing", v2["receipt_no"] == v["receipt_no"], v2)
    mb = call("GET", "/billing", **T2)
    check("invoice paid → payment → period → next due", next(d for d in mb["documents"] if d["id"] == inv["id"])["status"] == "paid"
          and mb["plan"]["next_due_date"] > next_due_before and mb["summary"]["period_start"] == today_ and float(mb["summary"]["outstanding"]) == 0,
          (mb["plan"], mb["summary"]))
    call("POST", f"/billing/invoices/{inv['id']}/pay", **T2, expect=422)
    check("a paid invoice cannot be paid again", True)
    inv2 = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "next_period"})
    ref2 = call("POST", f"/billing/invoices/{inv2['id']}/pay", **T2)["reference"]
    PS[ref2]["status"] = "success"
    check("webhook with a bad signature refused", paystack_webhook({"event": "charge.success", "data": {"reference": ref2}}, sign=False) == 401)
    check("signed webhook accepted", paystack_webhook({"event": "charge.success", "data": {"reference": ref2, "amount": 1}}) == 200)
    mb = call("GET", "/billing", **T2)
    check("webhook settles after re-verifying with Paystack", next(d for d in mb["documents"] if d["id"] == inv2["id"])["status"] == "paid")
    inv3 = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "other", "amount": 100, "description": "Extra training"})
    ref3 = call("POST", f"/billing/invoices/{inv3['id']}/pay", **T2)["reference"]
    PS[ref3].update(status="success", paid_amount=1000)
    v = call("POST", "/billing/paystack/verify", {"reference": ref3}, **T2)
    mb = call("GET", "/billing", **T2)
    check("an amount that does not match the invoice is not accepted", v["status"] == "failed"
          and next(d for d in mb["documents"] if d["id"] == inv3["id"])["status"] == "open", v)
    call("POST", f"/platform/billing/documents/{inv3['id']}/void", {"reason": "Raised in error"})
else:
    call("POST", f"/billing/invoices/{inv['id']}/pay", **T2, expect=422)
    check("Pay now refused clearly when Paystack is not configured", True)
    call("POST", f"/platform/billing/documents/{inv['id']}/payments", {"method": "bank", "reference": f"BNK0{suffix}"})
manual = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "other", "amount": 300, "description": "Data migration"})
call("POST", f"/platform/billing/documents/{manual['id']}/payments", {"method": "bank", "reference": ""}, expect=400)
check("manual payment needs a reference", True)
mp_ = call("POST", f"/platform/billing/documents/{manual['id']}/payments", {"method": "bank", "reference": f"BNK{suffix}", "note": "I&M transfer"})
check("bank payment recorded by the platform owner → receipt", mp_["receipt_no"].startswith("RCT-"), mp_)
call("POST", f"/platform/billing/documents/{manual['id']}/payments", {"method": "bank", "reference": f"BNK{suffix}X"}, expect=422)
check("a paid invoice cannot take another payment", True)
doc = call("GET", f"/billing/documents/{manual['id']}", **T2)
check("receipt details for download", doc["document"]["status"] == "paid" and doc["payments"][0]["receipt_no"] == mp_["receipt_no"]
      and doc["business"]["name"] == dk_name and doc["vendor"]["account_masked"] == "•••450", doc["payments"])
quo = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "quotation", "category": "other", "amount": 1000, "description": "Extra branch setup"})
check("quotation numbered separately", quo["number"].startswith("QUO-"), quo)
acc = call("POST", f"/billing/quotations/{quo['id']}/accept", **T2)
call("POST", f"/billing/quotations/{quo['id']}/accept", **T2, expect=422)
check("quotation → invoice once", acc["number"].startswith("INV-"), acc)
call("POST", f"/platform/billing/documents/{acc['invoice_id']}/void", {"reason": ""}, expect=422)
call("POST", f"/platform/billing/documents/{acc['invoice_id']}/void", {"reason": "Customer changed plan"})
mb = call("GET", "/billing", **T2)
check("voided invoice kept with its reason", next(d for d in mb["documents"] if d["id"] == acc["invoice_id"])["status"] == "void")
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "one_off", "one_off_amount": 0}, expect=400)
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "one_off", "one_off_amount": 50000, "maintenance": True, "amount": 5000,
                                                     "frequency": "annual", "start_date": today_})
mb = call("GET", "/billing", **T2)
check("one-off model: one-off pending, maintenance fee and next due", mb["summary"]["one_off_status"] == "pending" and mb["summary"]["maintenance"]
      and float(mb["summary"]["amount"]) == 5000 and mb["summary"]["next_due"] == today_, mb["summary"])
oo = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "one_off"})
call("POST", f"/platform/billing/documents/{oo['id']}/payments", {"method": "mpesa", "reference": f"MP{suffix}OO"})
mb = call("GET", "/billing", **T2)
check("one-off paid", mb["summary"]["one_off_status"] == "paid" and float(mb["summary"]["one_off_amount"]) == 50000, mb["summary"])
dash = call("GET", "/platform/billing")
check("billing dashboard: statuses, revenue, maintenance due", all(k in dash["counts"] for k in ("active", "deactivated"))
      and all(k in dash["by_status"] for k in ("active", "one_off_paid", "trial", "free", "payment_due", "maintenance_due", "grace", "overdue", "suspended"))
      and float(dash["revenue"]["one_off"]["all"]) >= 50000 and dash["maintenance_due"]["count"] >= 1
      and any(r["id"] == dk for r in dash["items"]), (dash["counts"], dash["revenue"], dash["maintenance_due"]))
check("billing activity in the platform activity view", call("GET", f"/platform/activity?activity=billing&tenant_id={dk}&period=today")["total"] >= 3)

step("Roadmap 36: deactivate / reactivate a business")
call("POST", f"/platform/tenants/{dk}/status", {"status": "deactivated", "reason": ""}, expect=422)
check("deactivation needs a reason", True)
call("POST", f"/platform/tenants/{home_id}/status", {"status": "deactivated", "reason": "Testing self lock-out"}, expect=422)
check("the platform owner's own business cannot be deactivated", True)
old_t2 = t2["token"]
time.sleep(1.1)
call("POST", f"/platform/tenants/{dk}/status", {"status": "deactivated", "reason": "Invoices unpaid"})
call("GET", "/auth/me", token=old_t2, branch="none", expect=401)
check("deactivation ends the business's sessions", True)
r = call("POST", "/auth/login", {"email": dk_email, "pin": DK_PIN}, expect=422)
check("sign-in blocked with a clear title", r["error"]["title"] == "Business deactivated", r)
r = call("GET", f"/portal/{dk_slug}", token="none", expect=422)
check("ordering link disabled", r["error"]["title"] == "Ordering unavailable", r)
acting = support_open(dk)
call("GET", "/dashboard?period=today", token=acting["token"], branch="none")
r = call("POST", "/categories", {"name": "Blocked"}, token=acting["token"], branch="none", expect=422)
check("platform owner can look inside but not transact", r["error"]["title"] == "Business deactivated", r)
dk_row = next(x for x in call("GET", "/platform/tenants")["items"] if x["id"] == dk)
check("status and reason in the directory", dk_row["status"] == "deactivated" and dk_row["status_reason"] == "Invoices unpaid", dk_row["status"])
check("data kept while deactivated", len(call("GET", f"/platform/tenants/{dk}")["billing"]["documents"]) >= 4)
call("POST", f"/platform/tenants/{dk}/status", {"status": "active", "reason": "Paid up"})
t2 = call("POST", "/auth/login", {"email": dk_email, "pin": DK_PIN})
call("GET", "/auth/me", token=old_t2, branch="none", expect=401)
check("reactivated: sign-in works, sessions from before stay ended", bool(t2["token"]))
hist = call("GET", f"/platform/tenants/{dk}")["status_history"]
check("status history audited", [h["action"] for h in hist][:2] == ["reactivate_business", "deactivate_business"], hist)
check("platform audit trail at home", sum(1 for a in call("GET", "/audit?period=today&module=platform")["items"]
                                         if a["action"] in ("deactivate_business", "reactivate_business")) >= 2)

step("Roadmap 41–46: packages, tenant pricing, trial / free / grace, platform-owned business")
T2 = {"token": t2["token"], "branch": "none"}  # the session from after reactivation
home_row = next(x for x in call("GET", "/platform/tenants")["items"] if x["id"] == home_id)
check("the platform owner's business is platform owned", home_row["ownership"] == "platform" and home_row["billing"]["status"] == "platform_owned", home_row["billing"]["status"])
r = call("PUT", f"/platform/tenants/{home_id}/billing-plan", {"model": "subscription", "amount": 1000, "start_date": today_}, expect=422)
check("no billing plan for the platform owner's business", r["error"]["title"] == "Not billable", r)
call("POST", f"/platform/tenants/{home_id}/billing-documents", {"kind": "invoice", "category": "other", "amount": 100, "description": "Should not exist"}, expect=422)
check("no invoices for the platform owner's business", True)
check("platform owner keeps every module", call("GET", "/auth/me")["billing"]["modules"] is None)
later = (datetime.date.today() + datetime.timedelta(days=60)).isoformat()
plan_ = {"model": "subscription", "package": "modules", "modules": ["sales", "stock", "reports"],
         "module_prices": {"sales": 1000, "stock": 800, "reports": 700, "credit": 999}, "frequency": "monthly",
         "start_date": later, "next_due_date": later, "discount_type": "percent", "discount_value": 10, "tax_enabled": True, "tax_rate": 16}
call("PUT", f"/platform/tenants/{dk}/billing-plan", {**plan_, "modules": []}, expect=400)
check("a module package needs modules", True)
call("PUT", f"/platform/tenants/{dk}/billing-plan", {**plan_, "modules": ["sales", "teleport"]}, expect=400)
check("unknown module refused", True)
call("PUT", f"/platform/tenants/{dk}/billing-plan", {**plan_, "discount_value": 150}, expect=400)
check("percentage discount over 100% refused", True)
sp = call("PUT", f"/platform/tenants/{dk}/billing-plan", plan_)
rp_ = sp["summary"]["recurring_price"]
check("per-module price: base = included modules only", float(sp["plan"]["amount"]) == 2500 and "credit" not in sp["plan"]["module_prices"], sp["plan"])
check("base → discount → tax → payable", [float(rp_[k]) for k in ("subtotal", "discount", "tax", "total")] == [2500, 250, 360, 2610], rp_)
pinv = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "next_period"})
pdoc = call("GET", f"/billing/documents/{pinv['id']}", **T2)["document"]
check("invoice carries the breakdown", [float(pdoc[k]) for k in ("subtotal", "discount", "tax", "amount")] == [2500, 250, 360, 2610], pdoc)
changes = next(a for a in call("GET", f"/platform/activity?activity=billing&tenant_id={dk}&period=today")["items"] if a["action"] == "plan_updated")["after"]["changes"]
check("plan change audited with previous and new values", changes["tax_rate"]["to"] in ("16", "16.00", 16) and "modules" in changes and "from" in changes["package"], list(changes))
me_dk = call("GET", "/auth/me", **T2)
check("profile lists the package's modules", me_dk["billing"]["modules"] == ["sales", "stock", "reports"], me_dk["billing"])
blocked = []
for path_, want in [("/credit", 422), ("/expenses", 422), ("/customers", 422), ("/loyalty/overview", 422), ("/orders", 422),
                    ("/sales?period=today", 200), ("/stock", 200), ("/products", 200), ("/reports", 200), ("/billing", 200)]:
    try:
        r = call("GET", path_, **T2, expect=want)
        if want == 422 and r["error"]["title"] != "Not in your package":
            blocked.append(f"{path_}: {r['error']}")
    except AssertionError as e:
        blocked.append(str(e))
check("modules outside the package refused by the server, included ones work", not blocked, blocked)
r = call("GET", f"/portal/{dk_slug}", token="none", expect=422)
check("ordering link off without the Orders module", r["error"]["title"] == "Ordering unavailable", r)
act_ = support_open(dk)
call("GET", "/credit", token=act_["token"], branch="none")
check("platform owner inside the business is not restricted", True)
call("POST", f"/platform/billing/documents/{pinv['id']}/void", {"reason": "Package changed"})
trial_end = (datetime.date.today() + datetime.timedelta(days=14)).isoformat()
day_after = (datetime.date.today() + datetime.timedelta(days=15)).isoformat()
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "amount": 3000, "frequency": "monthly", "start_date": today_,
                                                     "access_mode": "trial", "trial_start": today_}, expect=400)
check("a trial needs its dates", True)
tr = call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "amount": 3000, "frequency": "monthly", "start_date": later,
                                                          "access_mode": "trial", "trial_start": today_, "trial_end": trial_end,
                                                          "trial_modules": ["sales", "credit", "expenses"]})
check("trial: status, end date, billing starts the day after", tr["summary"]["status"] == "trial" and tr["summary"]["trial_end"] == trial_end
      and tr["plan"]["next_due_date"] == day_after, (tr["summary"]["status"], tr["plan"]["next_due_date"]))
call("GET", "/credit", **T2)
call("GET", "/reports", **T2, expect=422)
check("trial modules apply during the trial", call("GET", "/auth/me", **T2)["billing"]["modules"] == ["sales", "credit", "expenses"])
fr = call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "access_mode": "free"})
check("free access without a price, business stays active", fr["summary"]["status"] == "free" and call("GET", "/billing", **T2)["summary"]["status"] == "free", fr["summary"]["status"])
call("GET", "/credit", **T2)
check("free full package: every module", call("GET", "/auth/me", **T2)["billing"]["modules"] is None)
gr = call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "amount": 1000, "frequency": "monthly", "start_date": later,
                                                          "grace_days": 3, "grace_until": later, "auto_suspend": True})
check("grace extension and automatic suspension saved", gr["plan"]["grace_until"] == later and gr["plan"]["auto_suspend"] is True
      and gr["summary"]["suspended"] is False, gr["plan"])
# Recurring invoices left open by the earlier plans are voided first (as an owner would when changing the model).
for d_ in call("GET", f"/platform/tenants/{dk}")["billing"]["documents"]:
    if d_["status"] == "open":
        call("POST", f"/platform/billing/documents/{d_['id']}/void", {"reason": "Model changed"})
oo2 = call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "one_off", "one_off_amount": 80000, "one_off_paid_on": today_,
                                                           "tax_enabled": True, "tax_rate": 16})
call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "next_period"}, expect=422)
check("one-off without maintenance never produces a recurring invoice", oo2["summary"]["status"] == "one_off_paid", oo2["summary"]["status"])
mt = call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "one_off", "one_off_amount": 80000, "one_off_paid_on": today_,
                                                          "maintenance": True, "amount": 120000, "frequency": "annual", "start_date": later,
                                                          "tax_enabled": True, "tax_rate": 16})
sub_inv = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "next_period"})
stale = call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "one_off", "one_off_amount": 80000, "one_off_paid_on": today_})
check("maintenance switched off: open maintenance invoice reported, not deleted", stale["stale_invoices"] == 1
      and next(d for d in call("GET", f"/platform/tenants/{dk}")["billing"]["documents"] if d["id"] == sub_inv["id"])["status"] == "open", stale.get("stale_invoices"))
call("POST", f"/platform/billing/documents/{sub_inv['id']}/void", {"reason": "Maintenance dropped"})
check("annual maintenance 120,000 + 16% tax", float(mt["summary"]["recurring_price"]["total"]) == 139200 and mt["summary"]["one_off_status"] == "paid", mt["summary"]["recurring_price"])
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "access_mode": "free"})

step("Roadmap 51–52: website service, management centre, draft → publish")
T2 = {"token": t2["token"], "branch": "none"}
call("PUT", f"/platform/tenants/{dk}/billing-plan", {"model": "subscription", "access_mode": "free"})
ov = call("GET", "/website", **T2)
check("website service starts locked", ov["status"] == "none", ov.get("status"))
call("PUT", "/website/draft", {"config": {}}, **T2, expect=422)
check("nothing to edit before activation", True)
call("POST", "/website/request", {"message": "We want a shop website"}, **T2)
call("POST", "/website/request", {"message": "again"}, **T2, expect=422)
check("request sent once", call("GET", "/website", **T2)["status"] == "requested")
owner_notes = call("GET", "/notifications")["items"]
check("platform owner notified of the request", any(n["title"].startswith("Website request:") for n in owner_notes))
row = next(x for x in call("GET", "/platform/tenants")["items"] if x["id"] == dk)
check("request visible in the platform directory", row["website_status"] == "requested" and "shop website" in (row["website_request_message"] or ""), row["website_status"])
call("POST", f"/platform/tenants/{dk}/website", {"action": "activate"}, token=t2["token"], branch="none", expect=403)
check("a business cannot activate its own website", True)
call("POST", f"/platform/tenants/{dk}/website", {"action": "activate"})
ov = call("GET", "/website", **T2)
d = ov["draft"]
check("activated with a ready-made draft from the business's details", ov["status"] == "active" and d["brand"]["name"] == dk_name
      and len(d["testimonials"]["items"]) == 5 and all(x["sample"] and not x["published"] for x in d["testimonials"]["items"])
      and d["products"]["max_photos"] == 5 and d["products"]["grid"]["mobile"] == 2, d["brand"])
check("not live until published", ov["live"] is False and ov["has_unpublished"] is True)
bad_theme = {**d, "theme": {**d["theme"], "light": {**d["theme"]["light"], "text": "#FBFBFB"}}}
r = call("PUT", "/website/draft", {"config": bad_theme}, **T2, expect=400)
check("unreadable colours refused", "hard to read" in r["error"]["message"], r)
bad_link = {**d, "hero": {**d["hero"], "primary": {"label": "Go", "target": "javascript:alert(1)"}}}
call("PUT", "/website/draft", {"config": bad_link}, **T2, expect=400)
check("unsafe links refused", True)
check("animations default to subtle", d["theme"].get("motion") == "subtle", d["theme"].get("motion"))
check("Products is the default landing page; portrait whole-product photos; 10 per page", d.get("landing") == "products"
      and d["products"]["grid"]["ratio"] == "portrait" and d["products"]["grid"]["fit"] == "contain"
      and d["products"].get("pagination") is True and d["products"].get("per_page") == 10, (d.get("landing"), d["products"].get("per_page")))
call("PUT", "/website/draft", {"config": {**d, "products": {**d["products"], "per_page": 0}}}, **T2, expect=400)
call("PUT", "/website/draft", {"config": {**d, "landing": "checkout"}}, **T2, expect=400)
check("products per page and landing page validated", True)
call("PUT", "/website/draft", {"config": {**d, "theme": {**d["theme"], "motion": "wild"}}}, **T2, expect=400)
check("unknown animation intensity refused", True)
d2 = {**d, "hero": {**d["hero"], "headline": "Shop the Difference."}, "theme": {**d["theme"], "style": "elegant"}}
saved = call("PUT", "/website/draft", {"config": d2, "base_updated_at": ov["draft_updated_at"]}, **T2)
check("draft saved with the parts that changed", sorted(saved["changed"]) == ["hero", "theme"], saved)
call("PUT", "/website/draft", {"config": d, "base_updated_at": ov["draft_updated_at"]}, **T2, expect=422)
check("a stale editor cannot overwrite someone else's newer draft", True)
# Roadmap 90: a sample's demonstration text can never be shown as a genuine review.
d3 = {**d2, "testimonials": {**d2["testimonials"], "items": [{**x, "published": True, "sample": False} for x in d2["testimonials"]["items"]]}}
r = call("PUT", "/website/draft", {"config": d3}, **T2, expect=400)
check("sample text can never be published as a genuine review", "own words" in r["error"]["message"], r)
# Samples switched on for the preview are allowed (they never reach the public site — checked after publishing).
d4 = {**d2, "testimonials": {**d2["testimonials"], "items": [{**x, "published": True} for x in d2["testimonials"]["items"]]}}
call("PUT", "/website/draft", {"config": d4}, **T2)
pub = call("POST", "/website/publish", {"note": "First version"}, **T2)
ov = call("GET", "/website", **T2)
check("published: live, version 1, nothing pending", pub["version"] == 1 and ov["live"] and not ov["has_unpublished"] and ov["published_by"], ov.get("version"))
call("POST", "/website/publish", {}, **T2, expect=422)
check("nothing new to publish", True)
d5 = {**d4, "hero": {**d4["hero"], "headline": "Draft only"}}
call("PUT", "/website/draft", {"config": d5}, **T2)
check("unpublished changes are flagged", call("GET", "/website", **T2)["has_unpublished"] is True)
call("POST", "/website/discard", **T2)
ov = call("GET", "/website", **T2)
check("discard returns the draft to the published version", ov["draft"]["hero"]["headline"] == "Shop the Difference." and not ov["has_unpublished"])
d6 = {**ov["draft"], "hero": {**ov["draft"]["hero"], "headline": "Version two"}}
call("PUT", "/website/draft", {"config": d6}, **T2)
call("POST", "/website/publish", {}, **T2)
call("POST", "/website/versions/1/restore", **T2)
ov = call("GET", "/website", **T2)
vers = call("GET", "/website/versions", **T2)["items"]
check("rollback restores version 1 as a new publication", ov["version"] == 3 and ov["draft"]["hero"]["headline"] == "Shop the Difference."
      and vers[0]["note"] == "Restored version 1", [v["note"] for v in vers])
# One price setting shared with the ordering link
call("PUT", "/website/prices", {"show_prices": False}, **T2)
check("website price visibility is the ordering-link setting", call("GET", "/settings", **T2)["settings"]["orders"]["show_prices"] is False)
call("PUT", "/website/prices", {"show_prices": True}, **T2)
# Users & Access: website permissions only, never operational access
roles_dk = call("GET", "/roles", **T2)
sales_dk = next(r["id"] for r in roles_dk if r["name"] == "Salesperson")
web_mail = f"web{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Web Editor", "email": web_mail, "pin": "4321", "role_id": sales_dk, "all_branches": True, "branch_ids": []}, **T2)
web_user = next(u for u in call("GET", "/website/access", **T2)["users"] if u["email"] == web_mail)
call("PUT", f"/website/access/{web_user['id']}", {"permissions": ["website.content", "stock.adjust"]}, **T2, expect=400)
check("only website permissions can be given individually", True)
call("PUT", f"/website/access/{web_user['id']}", {"permissions": ["website.view", "website.content"]}, **T2)
web_tok = call("POST", "/auth/login", {"email": web_mail, "pin": "4321"})["token"]
W = {"token": web_tok, "branch": "none"}
wd = call("GET", "/website", **W)["draft"]
call("PUT", "/website/draft", {"config": {**wd, "about": {**wd["about"], "intro": "Edited by the web editor"}}}, **W)
r = call("PUT", "/website/draft", {"config": {**wd, "theme": {**wd["theme"], "style": "bold"}}}, **W, expect=403)
check("content editor can edit content but not the design", True)
call("POST", "/website/publish", {}, **W, expect=403)
check("editing without permission to publish", True)
call("GET", "/expenses", **W, expect=403)
call("POST", "/stock/receive", {"product_id": str(uuid.uuid4()), "quantity": 1}, **W, expect=403)
check("website access gives no operational access", True)
# Website billing is its own service in the same engine
wplan = call("PUT", f"/platform/tenants/{dk}/billing-plan", {"service": "website", "model": "one_off", "one_off_amount": 30000, "maintenance": True,
                                                            "amount": 1500, "frequency": "monthly", "start_date": later, "discount_type": "fixed", "discount_value": 500})
check("website billed separately: one-off + maintenance with its own discount", wplan["plan"]["service"] == "website"
      and float(wplan["summary"]["recurring_price"]["total"]) == 1000, wplan["summary"].get("recurring_price"))
winv = call("POST", f"/platform/tenants/{dk}/billing-documents", {"kind": "invoice", "category": "one_off", "service": "website", "amount": 30000})
mb = call("GET", "/billing", **T2)
check("website invoice shown with its service; platform plan untouched", mb["plan"]["model"] == "subscription" and float(mb["website"]["summary"]["outstanding"]) == 29500
      and any(x["id"] == winv["id"] and x["service"] == "website" for x in mb["documents"]), mb["website"]["summary"])
call("POST", f"/platform/billing/documents/{winv['id']}/void", {"reason": "Test"})
call("POST", f"/platform/tenants/{dk}/website", {"action": "disable", "reason": ""}, expect=422)
call("POST", f"/platform/tenants/{dk}/website", {"action": "disable", "reason": "Subscription ended"})
ov = call("GET", "/website", **T2)
check("disabled: not live, configuration kept", ov["status"] == "disabled" and not ov["live"] and ov["version"] == 3)
call("PUT", "/website/draft", {"config": wd}, **T2, expect=422)
call("POST", f"/platform/tenants/{dk}/website", {"action": "activate"})
check("re-activated with everything intact", call("GET", "/website", **T2)["live"] is True)
# Another business cannot see or change this website
call("GET", "/website/versions")
mine = call("GET", "/website")
check("each business sees only its own website", mine["status"] != "active" or mine.get("slug") != dk_slug, mine.get("status"))

step("Roadmap 53–57: public website, prices, ordering, media, domain, analytics")
PUB = {"token": "none", "branch": "none"}
dk_branch = call("GET", "/branches", **T2)[0]["id"]
T2B = {"token": t2["token"], "branch": dk_branch}
wcat = call("POST", "/categories", {"name": f"Bags {suffix}"}, **T2B)["id"]
bag = call("POST", "/products", {"name": f"Leather Bag {suffix}", "marked_price": 4321, "cost_price": 2000, "category_id": wcat}, **T2B)["result"]["id"]
hat = call("POST", "/products", {"name": f"Straw Hat {suffix}", "marked_price": 777, "cost_price": 300, "category_id": wcat}, **T2B)["result"]["id"]
call("POST", "/stock/receive", {"product_id": bag, "quantity": 5, "cost_price": 2000}, **T2B)
call("POST", "/stock/receive", {"product_id": hat, "quantity": 5, "cost_price": 300}, **T2B)
site = call("GET", f"/site?slug={dk_slug}", **PUB)
check("public website served by slug with business, categories and ordering", site["available"] and site["business"]["name"] == dk_name
      and any(c["id"] == wcat for c in site["categories"]) and site["ordering"]["enabled"], site.get("ordering"))
check("sample testimonials never reach the public (even switched on for the preview)", site["config"]["testimonials"]["items"] == [], site["config"]["testimonials"]["items"][:1])
check("internal product settings not exposed", not site["config"]["products"].get("items"))
plist = call("GET", f"/site/products?slug={dk_slug}", **PUB)["items"]
pbag = next(p for p in plist if p["id"] == bag)
check("new products appear automatically with price and slug", float(pbag["price"]) == 4321 and pbag["action"] == "add_to_cart"
      and pbag["slug"].startswith("leather-bag-"), pbag)
detail = call("GET", f"/site/products/{pbag['slug']}?slug={dk_slug}", **PUB)
check("product page by slug with related products", detail["product"]["id"] == bag and any(r["id"] == hat for r in detail["related"]))
sug = call("GET", f"/site/products?slug={dk_slug}&q=leath&suggest=true", **PUB)["items"]
check("search suggestions", [p["id"] for p in sug] == [bag], [p["name"] for p in sug])

# Roadmap 156: what a crawler reads, with no JavaScript. Never follows redirects, so each address answers for itself.
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None
_crawler = urllib.request.build_opener(_NoRedirect)
def crawl(path):
    try:
        r = _crawler.open(urllib.request.Request(BASE + path, headers={"User-Agent": "smoke-crawler"}))
        return r.status, dict((k.lower(), v) for k, v in r.headers.items()), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, dict((k.lower(), v) for k, v in e.headers.items()), e.read().decode()
def ld(html):
    return [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]
def seed(html):
    return html.split('<div id="site-root">', 1)[1].split('<script', 1)[0] if '<div id="site-root">' in html else ""
sroot = f"/s/{dk_slug}"
st_, h_, home = crawl(sroot)
check("roadmap 156: the root answers 200 with the catalogue in the first HTML", st_ == 200 and f"Leather Bag {suffix}" in seed(home) and f'{sroot}/products/{pbag["slug"]}"' in seed(home), st_)
check("…its own title, canonical and description", f"<title>" in home and re.search(rf'rel="canonical" href="[^"]*{sroot}"', home) and 'name="description"' in home and 'name="robots"' not in home)
check("…and the business as structured data", any(x["@type"] == "Organization" and x["name"] for x in ld(home)) and any(x["@type"] == "WebSite" for x in ld(home)))
check("…nothing of another business", f"Nduma {suffix}" not in home and f"Classic Watch {suffix}" not in home)
st_, h_, ph = crawl(f'{sroot}/products/{pbag["slug"]}')
prod_ld = next(x for x in ld(ph) if x["@type"] == "Product")
check("a product page answers 200 with its name, picture alt and price readable", st_ == 200 and f"<h1>Leather Bag {suffix}</h1>" in seed(ph) and "4321" in seed(ph) and 'og:type" content="product"' in ph, st_)
check("…structured data with an Offer for the shown price, nothing invented", float(prod_ld["offers"]["price"]) == 4321 and prod_ld["name"] == f"Leather Bag {suffix}" and not any(k in prod_ld for k in ("aggregateRating", "review", "sku", "gtin", "brand")), prod_ld)
check("…the currency is an ISO code", re.fullmatch(r"[A-Z]{3}", prod_ld["offers"]["priceCurrency"]) and prod_ld["offers"]["priceCurrency"] != "KSH", prod_ld["offers"])
check("…breadcrumbs through its category", any(x["@type"] == "BreadcrumbList" and len(x["itemListElement"]) == 4 for x in ld(ph)))
call("PUT", "/website/prices", {"show_prices": False}, **T2)
_, _, hidden = crawl(f'{sroot}/products/{pbag["slug"]}')
check("a hidden price is in neither the page nor its structured data", "4321" not in seed(hidden) and "offers" not in next(x for x in ld(hidden) if x["@type"] == "Product") and "4321" not in "".join(json.dumps(x) for x in ld(hidden)))
call("PUT", "/website/prices", {"show_prices": True}, **T2)
for path_, what_ in ((f"{sroot}/products/no-such-product", "an unknown product"), (f"{sroot}/no-such-page", "an unknown page"), (f"{sroot}/categories/{uuid.uuid4()}", "an unknown category"), (f"{sroot}/categories/{uuid.uuid4().hex}", "a malformed category"), (f"{sroot}/products?page=999", "a page past the end")):
    st_, h_, body_ = crawl(path_)
    check(f"{what_} answers 404, not indexable", st_ == 404 and "noindex" in h_.get("x-robots-tag", "") and 'name="robots" content="noindex"' in body_, st_)
st_, h_, cat_ = crawl(f"{sroot}/categories/{wcat}")
check("a category page: its own title and products", st_ == 200 and f"Bags {suffix}" in cat_.split("</title>")[0] and f"Straw Hat {suffix}" in seed(cat_) and any(x["@type"] == "BreadcrumbList" for x in ld(cat_)), st_)
st_, h_, _ = crawl(f"{sroot}/about/")
check("a trailing slash forwards to the one address", st_ in (301, 308) and h_.get("location", "").endswith(f"{sroot}/about"), (st_, h_.get("location")))
short_ = pbag["slug"].rsplit("-", 1)[1]
st_, h_, _ = crawl(f"{sroot}/products/old-name-{short_}")
check("a renamed product's old address forwards to the current one", st_ in (301, 308) and h_.get("location", "").endswith(f'/products/{pbag["slug"]}'), (st_, h_.get("location")))
titles = {crawl(f"{sroot}{x}")[2].split("</title>")[0] for x in ("", "/about", "/contact", f"/categories/{wcat}", f'/products/{pbag["slug"]}')}
check("indexable pages have different titles", len(titles) == 5, titles)
st_, h_, body_ = crawl(f"{sroot}/cart")
check("the cart answers 200 and is kept out of search", st_ == 200 and "noindex" in h_.get("x-robots-tag", ""))
st_, h_, sm = crawl(f"{sroot}/sitemap.xml")
check("the sitemap lists the root, categories and products", st_ == 200 and re.search(rf"<loc>[^<]*{sroot}</loc>", sm) and f"/categories/{wcat}<" in sm and f'/products/{pbag["slug"]}<' in sm and "<lastmod>" in sm, sm[:300])
check("…never checkout, tracking or another business", "/cart" not in sm and "/order" not in sm and "/track" not in sm and f"/s/{slug}/" not in sm)
check("…no page twice (the landing page is the root)", sm.count("<loc>") == len(set(re.findall(r"<loc>(.*?)</loc>", sm))) and not re.search(rf"<loc>[^<]*{sroot}/products</loc>", sm))
_, _, rb = crawl("/robots.txt")
check("the S'Shop host's robots.txt: APIs out, what pages need in, its sitemap named", "Disallow: /api/" in rb and "Allow: /api/site/" in rb and "Allow: /api/photos/" in rb and re.search(r"Sitemap: \S+/sitemap\.xml", rb), rb)
_, _, ix = crawl("/sitemap.xml")
check("the S'Shop host's sitemap indexes the websites on it", "<sitemapindex" in ix and f"{sroot}/sitemap.xml" in ix, ix[:300])
_, h_, _ = crawl("/settings")
check("the private app is kept out of search", "noindex" in h_.get("x-robots-tag", ""))
_, h_, _ = crawl(f"/{slug}/products")
check("…workspace pages too", "noindex" in h_.get("x-robots-tag", ""))
_seo_cfg = call("GET", "/website", **T2)["draft"]
call("PUT", "/website/draft", {"config": {**_seo_cfg, "seo": {**_seo_cfg["seo"], "noindex": True, "language": "sw"}}}, **T2)
call("POST", "/website/publish", {}, **T2)
_, h_, off = crawl(sroot)
check("indexing switched off: every page says noindex", "noindex" in h_.get("x-robots-tag", "") and 'name="robots" content="noindex"' in off)
check("…the website's language is set", '<html lang="sw">' in off)
check("…the sitemap is empty and the index leaves it out", "<loc>" not in crawl(f"{sroot}/sitemap.xml")[2] and f"{sroot}/sitemap.xml" not in crawl("/sitemap.xml")[2])
call("PUT", "/website/draft", {"config": {**_seo_cfg, "seo": {**_seo_cfg["seo"], "language": "not a language!"}}}, **T2, expect=400)
call("PUT", "/website/draft", {"config": _seo_cfg}, **T2)
call("POST", "/website/publish", {}, **T2)
check("indexing back on", 'name="robots"' not in crawl(sroot)[2])

# Roadmap 157: SEO settings and Local SEO, per business.
sg = call("GET", "/website/seo/suggestions", **T2)
sb_ = next(x for x in sg["products"] if x["id"] == bag)
check("roadmap 157: suggestions come from this business's own product and name", f"Leather Bag {suffix}" in sb_["suggested_title"] and dk_name in sb_["suggested_title"] and f"Bags {suffix}" in sb_["suggested_description"], sb_)
check("…only its own products", not any(x["id"] in (nduma, watch) for x in sg["products"]))
call("GET", "/website/seo/suggestions", token="none", branch="none", expect=401)
sc_ = call("GET", "/website", **T2)["draft"]
dk_b = call("GET", "/website", **T2)["branches"]
check("the settings list this business's own branches", [x["id"] for x in dk_b] == [dk_branch] or dk_branch in [x["id"] for x in dk_b], dk_b)
def with_seo(**kw):
    return {**sc_, "seo": {**sc_["seo"], **kw}}
r = call("PUT", "/website/draft", {"config": with_seo(local={**sc_["seo"]["local"], "enabled": True})}, **T2, expect=400)
check("customers can visit needs a real address and city", "address and city" in r["error"]["message"], r)
call("PUT", "/website/draft", {"config": with_seo(local={**sc_["seo"]["local"], "maps_url": "http://insecure"})}, **T2, expect=400)
call("PUT", "/website/draft", {"config": with_seo(topics=["x" * 81])}, **T2, expect=400)
check("links and topics are validated", True)
local_ = {**sc_["seo"]["local"], "enabled": True, "street_address": "1 Test Street", "city": "Testville", "country": "Testland", "service_areas": ["Testville"], "profile_url": "https://g.page/test",
          "branches": [{"branch_id": dk_branch, "show": True, "name": "Our test shop", "street_address": "2 Branch Road", "city": "Testville", "region": "", "country": "", "phone": "0700 000 111", "maps_url": ""},
                       {"branch_id": BRANCH, "show": True, "name": "Someone else's branch", "street_address": "9 Other Road", "city": "", "region": "", "country": "", "phone": "", "maps_url": ""}]}
cats_ = {**sc_["categories"], "items": [{"category_id": wcat, "visible": True, "sort": 0, "image": None, "seo_title": f"Fine bags {suffix}", "seo_description": "Bags made to last."}]}
call("PUT", "/website/draft", {"config": {**with_seo(local=local_, primary_category="Anything", topics=["a private topic"], service_area="Testville", wizard_done=True), "categories": cats_}}, **T2)
call("POST", "/website/publish", {}, **T2)
_, _, home = crawl(sroot)
org_ = next(x for x in ld(home) if x["@type"] in ("LocalBusiness", "Organization"))
check("the address the business states becomes LocalBusiness", org_["@type"] == "LocalBusiness" and org_["address"]["streetAddress"] == "1 Test Street" and org_["address"]["addressLocality"] == "Testville" and org_["areaServed"] == ["Testville"] and "https://g.page/test" in org_["sameAs"], org_)
check("no rating or review is added", "aggregateRating" not in org_ and "review" not in org_)
_, _, con = crawl(f"{sroot}/contact")
loc_ = [x for x in ld(con) if x["@type"] == "LocalBusiness"]
check("a shown branch is on the Contact page and in its structured data", "2 Branch Road" in seed(con) and [x["name"] for x in loc_] == ["Our test shop"] and loc_[0]["telephone"] == "0700 000 111", loc_)
check("another business's branch can never be listed", "Someone else" not in con and "9 Other Road" not in con)
pub_ = call("GET", f"/site?slug={dk_slug}", **PUB)
check("the app gets the same locations", [x["name"] for x in pub_["locations"]] == ["Our test shop"] and "hours" not in pub_["locations"][0], pub_["locations"])
check("search plans stay on the server", "a private topic" not in json.dumps(pub_) and pub_["config"]["seo"]["local"]["street_address"] == "" and pub_["config"]["seo"]["topics"] == [])
check("…and out of the page", "a private topic" not in home)
_, _, ct_ = crawl(f"{sroot}/categories/{wcat}")
check("a category's own search title and description", f"<title>Fine bags {suffix}</title>" in ct_ and 'content="Bags made to last."' in ct_)
call("PUT", "/website/draft", {"config": sc_}, **T2)
call("POST", "/website/publish", {}, **T2)
_, _, home = crawl(sroot)
check("not stating an address: no LocalBusiness, no locations", not any(x["@type"] == "LocalBusiness" for x in ld(home)) and call("GET", f"/site?slug={dk_slug}", **PUB)["locations"] == [])

# Roadmap 158: articles.
AB = "## Why it matters\n\nA useful first paragraph about choosing well, written for people who want to understand the choice before they buy anything from anyone.\n\n- One clear point\n- Another **clear** point\n\nRead more in [our products](/products) or <script>alert(1)</script> here, then decide with confidence what suits you."
art = call("POST", "/website/articles", {"title": f"How to choose well {suffix}", "description": "A short guide to choosing well.", "body": AB, "category": "Guides", "author_name": "A Writer", "product_ids": [bag, nduma]}, **T2)
check("roadmap 158: an article starts as a draft, with a clean address", art["status"] == "draft" and art["slug"] == f"how-to-choose-well-{suffix.lower()}", art["slug"])
check("…another business's product cannot be attached", art["product_ids"] == [bag], art["product_ids"])
aroot = f"{sroot}/articles/{art['slug']}"
check("a draft is not public", crawl(aroot)[0] == 404 and call("GET", f"/site/articles/{art['slug']}?slug={dk_slug}", **PUB, expect=404) is not None and crawl(f"{sroot}/articles")[0] == 404)
call("POST", "/website/articles", {"title": "No session"}, **PUB, expect=401)
call("GET", f"/website/articles/{art['id']}", expect=404)
call("PUT", f"/website/articles/{art['id']}", {"title": "Taken over"}, expect=404)
call("POST", f"/website/articles/{art['id']}/status", {"action": "publish"}, expect=404)
call("GET", f"/site/articles/{art['id']}?slug={slug}", **PUB, expect=404)
check("another business can neither read, change nor publish it", call("GET", f"/website/articles/{art['id']}", **T2)["title"].startswith("How to choose"))
shortA = call("POST", "/website/articles", {"title": f"Too short {suffix}", "body": "Short.", "description": "x"}, **T2)
r = call("POST", f"/website/articles/{shortA['id']}/status", {"action": "publish"}, **T2, expect=422)
check("a thin article cannot be published", r["error"]["title"] == "Not ready to publish", r)
call("DELETE", f"/website/articles/{shortA['id']}", **T2)
seo_role = call("POST", "/roles", {"name": f"Writer {suffix}", "permissions": ["website.seo", "website.view"]}, **T2B)["id"]
wr_mail = f"writer{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"Writer {suffix}", "email": wr_mail, "pin": "4321", "role_id": seo_role, "all_branches": True, "branch_ids": []}, **T2B)
WR = {"token": call("POST", "/auth/login", {"email": wr_mail, "pin": "4321"})["token"], "branch": dk_branch}
r = call("POST", f"/website/articles/{art['id']}/status", {"action": "submit"}, **WR)
check("a writer can ask for review", r["status"] == "pending_review")
call("POST", f"/website/articles/{art['id']}/status", {"action": "publish"}, **WR, expect=403)
check("…but not publish", crawl(aroot)[0] == 404)
r = call("POST", f"/website/articles/{art['id']}/status", {"action": "publish"}, **T2)
check("published by someone allowed, who is recorded as reviewer", r["status"] == "published" and r["published_at"] and r["reviewed_by"], r["reviewed_by"])
st_, h_, ah = crawl(aroot)
check("the article answers 200 with its text in the first HTML", st_ == 200 and f"<h1>How to choose well {suffix}</h1>" in seed(ah) and "<h2>Why it matters</h2>" in seed(ah) and "<strong>clear</strong>" in seed(ah), st_)
check("a script in the text stays text", "<script>alert" not in ah and "&lt;script&gt;alert" in ah)
check("its internal link points inside this website", f'{sroot}/products">our products</a>' in ah)
art_ld = next(x for x in ld(ah) if x["@type"] == "Article")
check("Article structured data with what the page shows", art_ld["headline"].startswith("How to choose") and art_ld["author"]["name"] == "A Writer" and art_ld["datePublished"] and "og:type\" content=\"article" in ah, art_ld)
sm = crawl(f"{sroot}/sitemap.xml")[2]
check("it joins the sitemap, with the list", f"/articles/{art['slug']}<" in sm and f"{sroot}/articles<" in sm)
check("the home page links to Articles", f'{sroot}/articles"' in seed(crawl(sroot)[2]) and call("GET", f"/site?slug={dk_slug}", **PUB)["articles"] == 1)
pa = call("GET", f"/site/articles/{art['slug']}?slug={dk_slug}", **PUB)
check("the app reads the same article, with its real product", pa["article"]["title"].startswith("How to choose") and [x["id"] for x in pa["products"]] == [bag] and "views" not in pa["article"] and "status" not in pa["article"], list(pa["article"].keys()))
call("POST", f"/site/articles/{art['slug']}/view?slug={dk_slug}", **PUB)
check("views are counted", call("GET", f"/website/articles/{art['id']}", **T2)["views"] == 1)
r = call("PUT", f"/website/articles/{art['id']}", {"title": "Writer changes a live article"}, **WR, expect=403)
check("a live article is changed only by someone who may publish", True)
r = call("PUT", f"/website/articles/{art['id']}", {**{k: art[k] for k in ("title", "description", "body", "category", "author_name")}, "slug": f"choosing-well-{suffix.lower()}"}, **T2)
st_, h_, _ = crawl(aroot)
check("a new address: the old one forwards to it", st_ in (301, 308) and h_.get("location", "").endswith(f"/articles/choosing-well-{suffix.lower()}"), (st_, h_.get("location")))
stale_ = call("PUT", f"/website/articles/{art['id']}", {"title": "Old edit", "slug": r["slug"], "base_updated_at": art["updated_at"]}, **T2, expect=422)
check("a stale editor cannot overwrite newer work", stale_["error"]["title"] == "Changed by someone else", stale_)
r2 = call("POST", "/website/articles", {"title": f"Same again {suffix}", "description": "Same again.", "body": AB}, **T2)
r = call("POST", f"/website/articles/{r2['id']}/status", {"action": "publish"}, **T2, expect=422)
check("a near-copy is stopped before publishing", r["error"]["title"] == "Very similar article" and "How to choose" in r["error"]["message"], r)
call("POST", f"/website/articles/{r2['id']}/status", {"action": "schedule", "scheduled_at": "2020-01-01T00:00:00Z", "confirm_similar": True}, **T2, expect=400)
soon = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=15)).isoformat()
r = call("POST", f"/website/articles/{r2['id']}/status", {"action": "schedule", "scheduled_at": soon, "confirm_similar": True}, **T2)
check("scheduled: not public yet", r["status"] == "scheduled" and crawl(f"{sroot}/articles/{r2['slug']}")[0] == 404)
time.sleep(16)
check("…public when its time comes", crawl(f"{sroot}/articles/{r2['slug']}")[0] == 200)
call("DELETE", f"/website/articles/{r2['id']}", **T2, expect=422)
call("POST", f"/website/articles/{r2['id']}/status", {"action": "archive"}, **T2)
check("archived: gone from the website and sitemap, kept for the business", crawl(f"{sroot}/articles/{r2['slug']}")[0] == 404 and r2["slug"] not in crawl(f"{sroot}/sitemap.xml")[2] and call("GET", "/website/articles?status=archived", **T2)["items"][0]["id"] == r2["id"])
check("the list says how many in each state", call("GET", "/website/articles", **T2)["counts"].get("published") == 1)
r = call("POST", "/website/articles", {"title": "No website"}, expect=422)
check("articles need the website service", r["error"]["title"] == "Website not active", r)
call("POST", f"/website/articles/{art['id']}/status", {"action": "archive"}, **T2)

# Roadmap 159: AI-assisted drafts, off until the platform owner and the business both say so.
r = call("POST", "/website/articles/ai-draft", {"topic": "anything"}, **T2, expect=422)
check("roadmap 159: off by default, and nothing is sent to the AI service", "not switched on" in r["error"]["message"] and AI_REQUESTS == [], r)
auto = call("GET", "/website/seo/automation", **T2)
check("a business starts with automation off and approval on", auto["settings"]["enabled"] is False and auto["settings"]["require_approval"] is True and auto["settings"]["frequency"] == "weekly" and auto["gate"]["available"] is False, auto)
r = call("PUT", "/website/seo/automation", {**auto["settings"], "enabled": True}, **T2, expect=422)
check("it cannot be switched on before the platform allows it", r["error"]["title"] == "Not available", r)
call("GET", "/platform/seo-ai", **T2, expect=403)
call("PUT", "/platform/seo-ai", {"enabled": True, "monthly_quota": 100, "monthly_budget_usd": 1000}, **T2, expect=403)
check("only the platform owner controls it", True)
call("PUT", "/platform/seo-ai", {"enabled": True, "monthly_quota": 4, "monthly_budget_usd": 50})
pf = call("GET", "/platform/seo-ai")
check("the platform owner sees the key is set (never the key) and the model", pf["key_configured"] is True and pf["model"] == "claude-opus-5-5" and "test-ai-stand-in" not in json.dumps(pf), pf["model"])
AI_REQUESTS.clear()
AI_REPLY.update({"paths": [f'/products/{pbag["slug"]}'], "link": f'/products/{pbag["slug"]}'})
d1 = call("POST", "/website/articles/ai-draft", {"topic": "How to look after it"}, **T2)
req_ = AI_REQUESTS[-1]
prompt_ = json.dumps(req_)
check("a draft is a draft: marked, not public", d1["status"] == "draft" and d1["ai_assisted"] is True and crawl(f"{sroot}/articles/{d1['slug']}")[0] == 404, d1["status"])
check("the request is the current API shape", req_["model"] == "claude-opus-5-5" and req_["fallbacks"] == "default" and req_["output_config"]["format"]["type"] == "json_schema" and "temperature" not in req_ and "thinking" not in req_, list(req_.keys()))
check("the prompt holds this business's catalogue and the topic", f"Leather Bag {suffix}" in prompt_ and "How to look after it" in prompt_ and dk_name in prompt_)
check("…never another business's, nor costs or stock", f"Nduma {suffix}" not in prompt_ and f"Classic Watch {suffix}" not in prompt_ and "cost_price" not in prompt_ and "on_hand" not in prompt_)
check("only links inside the website survive", f'(/products/{pbag["slug"]})' in d1["body"] and "rival.example" not in d1["body"], d1["body"][-120:])
check("the product it mentions is attached", d1["product_ids"] == [bag], d1["product_ids"])
call("POST", "/website/articles/ai-draft", {"topic": "x"}, **WR)
pf = call("GET", "/platform/seo-ai")
row_ = next(x for x in pf["tenants"] if x["id"] == dk)
check("usage is counted per business, with cost", row_["drafts"] == 2 and float(row_["cost_usd"]) > 0 and row_["tokens"] == 3000, row_)
check("the platform view has totals, never content", "helpful guide" not in json.dumps(pf).lower() and "How to look after" not in json.dumps(pf))
check("the business sees its own count against its limit", call("GET", "/website/seo/automation", **T2)["gate"]["used"] == 2)
AI_REPLY["mode"] = "repeat"
call("POST", "/website/articles/ai-draft", {"topic": "first of two the same"}, **T2)
r = call("POST", "/website/articles/ai-draft", {"topic": "again"}, **T2, expect=422)
check("a draft too close to an existing article is not saved", r["error"]["title"] == "Very similar article", r)
AI_REPLY.pop("mode")
r = call("POST", "/website/articles/ai-draft", {"topic": "over"}, **T2, expect=422)
check("the monthly limit stops further drafts", "limit has been reached" in r["error"]["message"], r)
call("PUT", f"/platform/tenants/{dk}/seo-ai", {"ai_enabled": None, "monthly_quota": 50})
AI_REPLY["mode"] = "refusal"
r = call("POST", "/website/articles/ai-draft", {"topic": "declined"}, **T2, expect=422)
check("a declined request saves nothing and says so", "declined" in r["error"]["message"], r)
AI_REPLY.pop("mode")
call("PUT", f"/platform/tenants/{dk}/seo-ai", {"ai_enabled": False, "monthly_quota": 50})
r = call("POST", "/website/articles/ai-draft", {"topic": "off"}, **T2, expect=422)
check("the platform owner can switch one business off", "not switched on" in r["error"]["message"], r)
call("PUT", f"/platform/tenants/{dk}/seo-ai", {"ai_enabled": None, "monthly_quota": None})
call("PUT", f"/platform/tenants/{dk}/seo-ai", {"ai_enabled": None, "monthly_quota": 50})
s_ = call("GET", "/website/seo/automation", **T2)["settings"]
r = call("PUT", "/website/seo/automation", {**s_, "enabled": True, "frequency": "biweekly", "weekday": 2, "at_time": "10:30", "industry": "Bags and hats", "audience": "Commuters", "language": "French", "tone": "warm"}, **T2)
check("a business opts in and gets its next slot", r["next_run_at"] is not None, r)
check("its choices are kept", call("GET", "/website/seo/automation", **T2)["settings"]["frequency"] == "biweekly")
call("PUT", "/website/seo/automation", {**s_, "enabled": True, "at_time": "25:00"}, **T2, expect=400)
call("PUT", "/website/seo/automation", {**s_, "require_approval": False}, **WR, expect=403)
check("automatic publishing needs someone who may publish", True)
AI_REQUESTS.clear()
call("POST", "/website/articles/ai-draft", {"topic": "with settings"}, **T2)
check("its language and tone reach the prompt", "French" in AI_REQUESTS[-1]["messages"][0]["content"] and "warm" in AI_REQUESTS[-1]["messages"][0]["content"] and "Bags and hats" in AI_REQUESTS[-1]["messages"][0]["content"])
call("PUT", "/website/seo/automation", {**s_, "enabled": False}, **T2)
check("switched off: no next slot", call("GET", "/website/seo/automation", **T2)["next_run_at"] is None)
call("PUT", "/platform/seo-ai", {"enabled": False, "monthly_quota": 4, "monthly_budget_usd": 50})

# Roadmap 160: SEO health and search-engine set-up.
hl = call("GET", "/website/seo/health", **T2)
codes_ = {i["code"]: i for i in hl["issues"]}
check("roadmap 160: health counts this business's live website", hl["live"] is True and hl["products"] == len(plist) and hl["pages"] >= hl["products"] and hl["indexing"] is True, {k: hl[k] for k in ("pages", "products")})
check("…products without a photo are named, with no other business's", f"Leather Bag {suffix}" in codes_["products_no_photo"]["items"] and f"Nduma {suffix}" not in json.dumps(hl), codes_.get("products_no_photo"))
check("…nothing invented: no score, rank or search traffic", not any(k in json.dumps(hl).lower() for k in ("ranking", "\"score\"", "impressions", "organic")))
call("GET", "/website/seo/health", **PUB, expect=401)
call("GET", "/website/seo/health", token=WR["token"], branch=dk_branch)
broken_ = call("POST", "/website/articles", {"title": f"Broken link {suffix}", "description": "Has a dead link.", "body": "A long enough article body for publishing, " * 8 + "\n\nSee [gone](/products/no-such-thing) and [fine](/products)."}, **T2)
call("POST", f"/website/articles/{broken_['id']}/status", {"action": "publish", "confirm_similar": True}, **T2)
hl = call("GET", "/website/seo/health", **T2)
bl_ = next(i for i in hl["issues"] if i["code"] == "broken_links")
check("a dead link in an article is reported, a good one is not", bl_["count"] == 1 and "/products/no-such-thing" in bl_["items"][0], bl_)
call("POST", f"/website/articles/{broken_['id']}/status", {"action": "archive"}, **T2)
_vc = call("GET", "/website", **T2)["draft"]
call("PUT", "/website/draft", {"config": {**_vc, "seo": {**_vc["seo"], "google_verification": '"><script>'}}}, **T2, expect=400)
r = call("PUT", "/website/draft", {"config": {**_vc, "seo": {**_vc["seo"], "ga4_id": "G-ABC123"}}}, **T2, expect=400)
check("a verification code cannot carry markup, and Analytics needs the cookie choice", "consent" in r["error"]["message"], r)
call("PUT", "/website/draft", {"config": {**_vc, "cookies": {**_vc["cookies"], "analytics": True}, "seo": {**_vc["seo"], "google_verification": "abcDEF123_-x", "bing_verification": "ABC123", "ga4_id": "G-ABC123"}}}, **T2)
call("POST", "/website/publish", {}, **T2)
_, h_, vh = crawl(sroot)
check("the codes appear as meta tags on the home page", '<meta name="google-site-verification" content="abcDEF123_-x"' in vh and '<meta name="msvalidate.01" content="ABC123"' in vh)
check("…the security policy allows Google's script only for this website", "googletagmanager" in h_.get("content-security-policy", "") and 'google-site-verification' not in crawl(f"{sroot}/about")[2])
check("…verification codes are not in the app's data", "abcDEF123" not in json.dumps(call("GET", f"/site?slug={dk_slug}", **PUB)))
call("PUT", "/website/draft", {"config": _vc}, **T2)
call("POST", "/website/publish", {}, **T2)
# Roadmap 161: each website's own favicon.
def fav_png(size, marker=0):
    import struct, zlib
    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
    raw = b"".join(b"\x00" + bytes([marker, 100, 200, 255]) * size for _ in range(size))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
def fav_upload(fields, token, expect=200):
    boundary = "----sshop" + uuid.uuid4().hex
    body = b""
    for name, data in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(BASE + "/api/website/favicon", data=body, method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-User-Activity", "1")
    req.add_header("Idempotency-Key", str(uuid.uuid4()))
    try:
        with urllib.request.urlopen(req) as r:
            status, payload = r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        status, payload = e.code, json.loads(e.read() or b"{}")
    assert status == expect, f"favicon upload {status}: {payload}"
    return payload
FAV_SIZES = (16, 32, 48, 180, 192, 512)
good_set = lambda marker=0: {f"s{n}": fav_png(n, marker) for n in FAV_SIZES}
_, _, before_fav = crawl(sroot)
check("roadmap 161: before a favicon: the business's own letter or logo, never S'Shop's icon", "/favicon" not in before_fav.split("<title>")[0] and "favicon-32" not in before_fav and ('image/svg+xml' in before_fav or "/logo" in before_fav))
fav_upload(good_set(), None, expect=401)
r = fav_upload({**good_set(), "s32": b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'}, t2["token"], expect=422)
check("an SVG or anything else that is not a PNG is refused", "not a valid PNG" in r["error"]["message"], r)
r = fav_upload({**good_set(), "s32": fav_png(64)}, t2["token"], expect=422)
check("an image of the wrong size is refused", "32 × 32" in r["error"]["message"], r)
wr_mail2 = f"nodesign{suffix.lower()}@sshop.test"
nd_role = call("POST", "/roles", {"name": f"No design {suffix}", "permissions": ["website.seo", "website.view"]}, **T2B)["id"]
call("POST", "/users", {"name": f"No design {suffix}", "email": wr_mail2, "pin": "4321", "role_id": nd_role, "all_branches": True, "branch_ids": []}, **T2B)
fav_upload(good_set(), call("POST", "/auth/login", {"email": wr_mail2, "pin": "4321"})["token"], expect=403)
check("only someone who may change the design can upload", True)
fav_upload(good_set(), TOKEN, expect=422)
check("a business without a website cannot store one", True)
f1 = fav_upload(good_set(1), t2["token"])["id"]
_fc = call("GET", "/website", **T2)["draft"]
call("PUT", "/website/draft", {"config": {**_fc, "brand": {**_fc["brand"], "favicon": str(uuid.uuid4())}}}, **T2, expect=400)
check("a website can use only its own favicon", True)
call("PUT", "/website/draft", {"config": {**_fc, "brand": {**_fc["brand"], "favicon": f1}}}, **T2)
check("saved as a draft: not live yet", f1 not in crawl(sroot)[2].split("site-data")[0])
call("POST", "/website/publish", {}, **T2)
_, _, fh = crawl(sroot)
head_ = fh.split('id="site-data"')[0]
check("published: every size, on the website's own address", all(f'sizes="{n}x{n}" href="/api/site/favicon/{f1}/{n}.png"' in head_ for n in (16, 32, 48, 180, 192)), head_[-600:])
for path_ in (f"{sroot}/products/{pbag['slug']}", f"{sroot}/categories/{wcat}", f"{sroot}/about", f"{sroot}/no-such-page"):
    assert f"/api/site/favicon/{f1}/32.png" in crawl(path_)[2], path_
check("on product, category, other and not-found pages too", True)
_r = urllib.request.urlopen(BASE + f"/api/site/favicon/{f1}/180.png")
_b = _r.read()
check("the image is served as a PNG, cached for good, with no script risk", _b == fav_png(180, 1) and _r.headers["Content-Type"] == "image/png" and "immutable" in _r.headers["Cache-Control"] and _r.headers["X-Content-Type-Options"] == "nosniff")
_m = urllib.request.urlopen(BASE + f"{sroot}/site.webmanifest")
_mj = json.loads(_m.read())
check("installable as this business's own app, with its icons and name", _mj["name"] and _mj["start_url"] == f"{sroot}/" and _mj["scope"] == f"{sroot}/" and [i["sizes"] for i in _mj["icons"]] == ["192x192", "512x512"] and f1 in _mj["icons"][0]["src"] and "application/manifest+json" in _m.headers["Content-Type"], _mj)
_cv = urllib.request.urlopen(BASE + f"{sroot}/favicon.ico")
check("the conventional address gives this business's icon", _cv.read() == fav_png(48, 1) and _cv.headers["Content-Type"] == "image/png")
main_ico = urllib.request.urlopen(BASE + "/favicon.ico").read()
main_html = urllib.request.urlopen(BASE + "/").read().decode()
check("the S'Shop app keeps its own icons", main_ico[:4] != b"\x89PNG" and f1 not in main_html and "/favicon-32.png" in main_html, main_ico[:8])
f2 = fav_upload(good_set(2), t2["token"])["id"]
call("PUT", "/website/draft", {"config": {**_fc, "brand": {**_fc["brand"], "favicon": f2}}}, **T2)
call("POST", "/website/publish", {}, **T2)
_, _, fh2 = crawl(sroot)
check("replacing it gives a new address, so caches refresh", f2 in fh2.split('id="site-data"')[0] and f1 not in fh2.split('id="site-data"')[0] and urllib.request.urlopen(BASE + f"/api/site/favicon/{f1}/32.png").status == 200)
call("PUT", "/website/draft", {"config": _fc}, **T2)
call("POST", "/website/publish", {}, **T2)
_, _, fh3 = crawl(sroot)
check("removing it goes back to the default", "/api/site/favicon/" not in fh3.split('id="site-data"')[0])
check("without Analytics the policy stays closed", "googletagmanager" not in crawl(sroot)[1].get("content-security-policy", ""))
# Roadmap 80: sorting by real data, paging counted in products, in-stock filter
ids = lambda q_: [p["id"] for p in call("GET", f"/site/products?slug={dk_slug}{q_}", **PUB)["items"]]
by_name = ids("&sort=name_desc")
by_price = ids("&sort=price_asc")
check("sort by name and by price", by_name.index(hat) < by_name.index(bag) and by_price.index(hat) < by_price.index(bag))
full = call("GET", f"/site/products?slug={dk_slug}&sort=name_asc", **PUB)
pg2 = call("GET", f"/site/products?slug={dk_slug}&sort=name_asc&limit=1&offset=1", **PUB)
check("pages: total stays the full count, one page of products", pg2["total"] == full["total"] and len(pg2["items"]) == 1
      and pg2["items"][0]["id"] == full["items"][1]["id"], (pg2["total"], full["total"]))
nostock = call("POST", "/products", {"name": f"Empty Shelf {suffix}", "marked_price": 50, "cost_price": 10, "category_id": wcat}, **T2B)["result"]["id"]
check("in-stock filter uses real stock", nostock not in ids("&stock=in") and bag in ids("&stock=in"))
# Hidden prices never leak — list, suggestions, detail, site data
call("PUT", "/website/prices", {"show_prices": False}, **T2)
site_all = [call("GET", f"/site/products?slug={dk_slug}", **PUB), call("GET", f"/site/products?slug={dk_slug}&q=leath&suggest=true", **PUB),
            call("GET", f"/site/products/{pbag['slug']}?slug={dk_slug}", **PUB), call("GET", f"/site?slug={dk_slug}", **PUB)]
check("hidden prices never leak anywhere", not has_price_value(site_all, 4321, 777))
hid = next(p for p in call("GET", f"/site/products?slug={dk_slug}", **PUB)["items"] if p["id"] == bag)
check("hidden price: no price, business's chosen action", hid["price"] is None and hid["action"] in ("enquire", "contact", "whatsapp", "add_to_cart"), hid)
# Per-product overrides (draft → publish)
ov = call("GET", "/website", **T2)
dd = ov["draft"]
base = {"published": True, "featured": False, "sort": 0, "marketing_name": "", "marketing_description": "", "badge": "", "price": "inherit",
        "hidden_action": "", "use_product_photos": True, "photos": [], "hidden_photos": [], "seo_title": "", "seo_description": "",
        "category_id": None, "cta_label": ""}
dd = {**dd, "products": {**dd["products"], "items": [
    {**base, "product_id": hat, "price": "show", "featured": True, "badge": "offer", "marketing_name": "Summer Straw Hat", "compare_at": "999"},
    {**base, "product_id": bag, "hidden_action": "order", "compare_at": "5000"}]}}
call("PUT", "/website/draft", {"config": dd}, **T2)
pre = next(p for p in call("GET", f"/site/products?slug={dk_slug}", **PUB)["items"] if p["id"] == hat)
check("draft changes are not public before publishing", pre["name"] != "Summer Straw Hat")
call("POST", "/website/publish", {}, **T2)
items = {p["id"]: p for p in call("GET", f"/site/products?slug={dk_slug}", **PUB)["items"]}
check("per-product: price shown on one product while hidden website-wide", float(items[hat]["price"]) == 777 and items[hat]["name"] == "Summer Straw Hat")
check("per-product: hidden price can still be ordered when allowed", items[bag]["price"] is None and items[bag]["action"] == "add_to_cart", items[bag])
# Roadmap 129: the same per-product rule on the ordering link (Show price wins over prices off website-wide).
pc129 = {p["id"]: p for p in call("GET", f"/portal/{dk_slug}/catalogue", **PUB)["products"]}
check("roadmap 129: ordering link follows the product's Show price while prices are off", float(pc129[hat]["price"]) == 777
      and "price" not in pc129[bag] and pc129[bag]["price_hidden"] is True and pc129[hat]["price_hidden"] is False, (pc129.get(hat), pc129.get(bag)))
check("roadmap 130: a hidden price that can be ordered says it is revealed after the order", items[bag]["price_note"] == "Price revealed after order submission", items[bag])
check("was price shown only with a visible, lower price", float(items[hat]["compare_at"]) == 999 and items[bag]["compare_at"] is None
      and not has_price_value(items[bag], 5000), (items[hat].get("compare_at"), items[bag].get("compare_at")))
feat = call("GET", f"/site/products?slug={dk_slug}&section=featured", **PUB)["items"]
check("featured section", [p["id"] for p in feat] == [hat])
# Ordering through the website → existing orders engine
wmobile = "07" + str(uuid.uuid4().int)[:8]
call("POST", "/site/identify", {"slug": dk_slug, "mobile": wmobile}, **PUB)
wsess = call("POST", "/site/session", {"slug": dk_slug, "mobile": wmobile, "first_name": "Wanjiru"}, **PUB)
WC = {"token": wsess["token"], "branch": "none"}
vis = "v" + uuid.uuid4().hex[:12]
for kind, pid in [("visit", None), ("product_view", bag), ("product_view", bag), ("add_to_cart", bag), ("order_start", None)]:
    call("POST", "/site/events", {"slug": dk_slug, "kind": kind, "visitor": vis, "product_id": pid}, **PUB)
call("POST", "/site/events", {"slug": dk_slug, "kind": "order_complete", "visitor": vis}, **PUB, expect=400)
check("visitors cannot fake completed orders", True)
call("POST", "/site/orders", {"slug": dk_slug, "items": [{"product_id": bag, "quantity": 1}], "delivery_location": "Ngong Rd"}, **PUB, expect=401)
check("ordering needs a customer session", True)
bad130 = call("POST", "/site/orders", {"slug": dk_slug, "items": [{"product_id": bag, "quantity": 1}], "delivery_location": "", "visitor": vis}, **WC, expect=400)
check("roadmap 130: a failed submission reveals no hidden price", not has_price_value(bad130, 4321), bad130)
wo = call("POST", "/site/orders", {"slug": dk_slug, "items": [{"product_id": bag, "quantity": 1}], "delivery_location": "Ngong Rd", "visitor": vis}, **WC)
check("roadmap 130: once submitted, the order's own prices are shown (snapshot), and it is not a payment",
      wo["order_no"].startswith("ORD-") and float(wo["total"]) == 4321 and float(wo["items"][0]["unit_price"]) == 4321
      and "not" not in wo["status_note"] and "confirmed by the shop" in wo["status_note"], wo)
dk_items = call("GET", "/orders", **T2B)["items"]
check("order lands in Orders with source website", any(o["id"] == wo["id"] and o.get("source") == "website" for o in dk_items),
      [o.get("source") for o in dk_items[:3]])
call("POST", "/site/orders", {"slug": dk_slug, "items": [{"product_id": str(uuid.uuid4()), "quantity": 1}], "delivery_location": "X"}, **WC, expect=400)
check("unknown or unpublished products cannot be ordered", True)
home_slug = call("GET", "/auth/me")["tenant"]["slug"]
try:
    call("POST", "/site/orders", {"slug": home_slug, "items": [{"product_id": bag, "quantity": 1}], "delivery_location": "X"}, **WC)
    cross = False
except AssertionError as e:
    cross = any(f"→ {c}" in str(e) for c in (401, 404, 422))
check("a customer session cannot order from another business's website", cross)
# Analytics reconcile with orders
an = call("GET", "/website/analytics?period=today", **T2)
check("analytics: visitors, views, carts, starts, orders", an["visitors"] >= 1 and an["product_views"] >= 2 and an["add_to_carts"] >= 1
      and an["order_starts"] >= 1 and an["orders"] >= 1 and an["conversion"] > 0, {k: an[k] for k in ("visitors", "product_views", "orders")})
check("most viewed products", an["top_products"] and an["top_products"][0]["id"] == bag, an["top_products"][:1])
# Roadmap 84–86: holiday & promotional campaigns
import datetime as _cdt
def cl(days, hours=0):
    return (_cdt.datetime.now() + _cdt.timedelta(days=days, hours=hours)).strftime("%Y-%m-%dT%H:%M")
cg0 = call("GET", "/website/campaigns", **T2)
check("campaigns off by default, none yet", cg0["enabled"] is False and cg0["items"] == [] and cg0["platform"]["enabled"])
camp = {"name": "Christmas", "occasion": "christmas", "starts_local": cl(-1), "ends_local": cl(10), "priority": 0,
        "design": {"template": "christmas", "headline": "Merry Christmas!", "message": "Festive favourites", "cta_label": "Shop now", "cta_target": "products"},
        "products": {"mode": "manual", "product_ids": [hat], "limit": 5, "period_days": 90}, "placement": {"pages": ["products", "home"], "display": "hero", "dismissible": True}}
call("POST", "/website/campaigns", {**camp, "occasion": "birthday-party"}, **T2, expect=400)
call("POST", "/website/campaigns", {**camp, "ends_local": cl(-2)}, **T2, expect=400)
call("POST", "/website/campaigns", {**camp, "products": {**camp["products"], "product_ids": []}}, **T2, expect=400)
call("POST", "/website/campaigns", {**camp, "products": {**camp["products"], "product_ids": [nduma]}}, **T2, expect=400)
call("POST", "/website/campaigns", {**camp, "design": {**camp["design"], "cta_target": "javascript:alert(1)"}}, **T2, expect=400)
call("POST", "/website/campaigns", {**camp, "design": {**camp["design"], "text_color": "red"}}, **T2, expect=400)
check("campaigns validated: occasion, dates, products of this business only, safe links, colours", True)
c1 = call("POST", "/website/campaigns", camp, **T2)["id"]
check("saved as a draft: not on the website", call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"] is None)
call("POST", f"/website/campaigns/{c1}/publish", {}, **W, expect=403)
call("POST", f"/website/campaigns/{c1}/publish", {}, **T2)
check("published but the website's switch is off: still hidden", call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"] is None)
call("PUT", "/website/campaigns/settings", {"enabled": True}, **T2)
live = call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"]
check("live campaign on the website with its featured product (website prices)", live and live["id"] == c1 and [x["id"] for x in live["products"]] == [hat]
      and float(live["products"][0]["price"]) == 777 and live["design"]["headline"] == "Merry Christmas!", live and live.get("id"))
# Priority, schedule, expiry
c2 = call("POST", "/website/campaigns", {**camp, "name": "Flash sale", "occasion": "black_friday", "priority": 5, "design": {**camp["design"], "template": "sale", "headline": "Flash sale"},
                                         "products": {"mode": "none", "product_ids": [], "limit": 3, "period_days": 90}}, **T2)["id"]
call("POST", f"/website/campaigns/{c2}/publish", {}, **T2)
check("overlapping campaigns: the higher priority shows, one at a time", call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"]["id"] == c2)
c2v = next(x for x in call("GET", "/website/campaigns", **T2)["items"] if x["id"] == c2)["version"]
call("PUT", f"/website/campaigns/{c2}", {**camp, "name": "Flash sale", "occasion": "black_friday", "priority": 5, "starts_local": cl(3), "ends_local": cl(5),
                                          "design": {**camp["design"], "template": "sale", "headline": "Flash sale"}, "products": {"mode": "none", "product_ids": [], "limit": 3, "period_days": 90}, "version": c2v}, **T2)
items = {x["id"]: x for x in call("GET", "/website/campaigns", **T2)["items"]}
check("scheduled for later: not shown until it starts", items[c2]["status"] == "scheduled" and call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"]["id"] == c1)
call("PUT", f"/website/campaigns/{c2}", {**camp, "version": c2v}, **T2, expect=422)
check("stale editors cannot overwrite a newer save", True)
# Insights and attribution
cvis = "v" + uuid.uuid4().hex[:12]
call("POST", "/site/events", {"slug": dk_slug, "kind": "campaign_view", "visitor": cvis, "campaign_id": c1}, **PUB)
call("POST", "/site/events", {"slug": dk_slug, "kind": "campaign_product", "visitor": cvis, "campaign_id": c1, "product_id": hat}, **PUB)
call("POST", "/site/events", {"slug": dk_slug, "kind": "campaign_cta", "visitor": cvis, "campaign_id": str(uuid.uuid4())}, **PUB, expect=400)
check("campaign events only for this business's campaigns", True)
call("POST", "/site/orders", {"slug": dk_slug, "items": [{"product_id": hat, "quantity": 1}], "delivery_location": "Ngong Rd", "visitor": cvis}, **WC)
ins = next(x for x in call("GET", "/website/campaigns", **T2)["items"] if x["id"] == c1)["insights"]
check("insights: views, product clicks, attributed order and sales", ins["views"] >= 1 and ins["product_clicks"] >= 1 and ins["orders"] == 1 and float(ins["sales"]) == 777, ins)
# Lifecycle
call("DELETE", f"/website/campaigns/{c1}", **T2, expect=422)
check("a published campaign is archived, not deleted", True)
dup = call("POST", f"/website/campaigns/{c1}/duplicate", {}, **T2)["id"]
call("DELETE", f"/website/campaigns/{dup}", **T2)
call("POST", f"/website/campaigns/{c1}/archive", {}, **T2)
call("POST", f"/website/campaigns/{c1}/publish", {}, **T2, expect=422)
check("duplicate, delete a draft, archive; archived cannot be published", call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"] is None)
# Best sellers from real sales only
c3 = call("POST", "/website/campaigns", {**camp, "name": "Best sellers", "products": {"mode": "auto", "product_ids": [], "limit": 3, "period_days": 30}}, **T2)["id"]
call("POST", f"/website/campaigns/{c3}/publish", {}, **T2)
best = call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"]
pub_ids = {x["id"] for x in call("GET", f"/site/products?slug={dk_slug}", **PUB)["items"]}
check("best sellers: published products only, never invented, within the limit", best["id"] == c3 and len(best["products"]) <= 3 and all(x["id"] in pub_ids for x in best["products"]))
# Platform switch wins
ps_c = call("GET", "/platform/campaigns")
call("PUT", "/platform/campaigns", {**ps_c, "enabled": False})
check("platform switch hides every campaign", call("GET", f"/site?slug={dk_slug}", **PUB)["campaign"] is None)
call("PUT", "/website/campaigns/settings", {"enabled": True}, **T2, expect=422)
call("PUT", "/platform/campaigns", ps_c)
call("PUT", "/platform/campaigns", {**ps_c, "max_products": 99}, expect=400)
call("GET", "/platform/campaigns", **T2, expect=403)
check("platform rules: only the platform owner, bounded limits", True)
call("GET", "/website/analytics?period=custom&from=2026-01-01&to=2025-01-01", **T2, expect=400)
call("GET", "/website/analytics", **W, expect=403)
check("analytics need their own permission", True)
# Media library: quality checks, tenant isolation
def wupload(kind, w, h, tok, expect=200, ref=None):
    png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") + b"\x08\x06\x00\x00\x00" + b"\x00" * 4000
    boundary = "sshop" + uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\n{kind}\r\n'.encode()]
    if ref:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="upload_ref"\r\n\r\n{ref}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="m.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + png + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(BASE + "/api/website/media", data=b"".join(parts), method="POST")
    req.add_header("Authorization", "Bearer " + tok)
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    try:
        with urllib.request.urlopen(req) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    if status != expect:
        raise AssertionError(f"media upload → {status} (expected {expect}): {raw[:200]}")
    return json.loads(raw)
good = wupload("product", 1000, 1000, t2["token"])
check("✓ good image accepted", good["quality"] == "good", good)
mref = str(uuid.uuid4())
warn = wupload("banner", 600, 600, t2["token"], ref=mref)
check("⚠ low-resolution / square banner accepted with warnings", warn["quality"] == "warning" and len(warn["warnings"]) >= 2, warn)
check("retried upload stored once", wupload("banner", 600, 600, t2["token"], ref=mref)["id"] == warn["id"])
check("✕ tiny image refused", "too small" in wupload("product", 120, 120, t2["token"], expect=422)["error"]["message"])
dm = call("GET", "/website/media", **T2)["items"]
check("media library lists the business's images", {good["id"], warn["id"]} <= {m["id"] for m in dm})
call("PATCH", f"/website/media/{good['id']}", {"name": "Hacked"}, expect=404)
check("another business cannot touch this media", True)
dd = call("GET", "/website", **T2)["draft"]
dd = {**dd, "hero": {**dd["hero"], "image": good["id"]}}
call("PUT", "/website/draft", {"config": dd}, **T2)
call("DELETE", f"/website/media/{good['id']}", **T2, expect=422)
check("media in use cannot be deleted", True)
foreign = {**dd, "hero": {**dd["hero"], "image": str(uuid.uuid4())}}
call("PUT", "/website/draft", {"config": foreign}, **T2, expect=400)
check("only the business's own media can be used", True)
# Custom domain: guarded, unique, verification records
dom = f"shop{suffix.lower()}.example.com"
call("PUT", "/website/domain", {"domain": "x.up.railway.app"}, **T2, expect=400)
call("PUT", "/website/domain", {"domain": "localhost"}, **T2, expect=400)
check("platform and hosting domains refused", True)
dv = call("PUT", "/website/domain", {"domain": f"https://{dom.upper()}/about"}, **T2)["domain"]
check("domain saved, normalised, awaiting DNS with an ownership TXT record", dv["domain"] == dom and dv["status"] == "dns_required"
      and dv["records"][0]["fqdn"] == f"_sshop-verify.{dom}" and dv["records"][0]["name"] == f"_sshop-verify.shop{suffix.lower()}" and dv["records"][0]["value"].startswith("sshop-verify="), dv)
check("same domain again keeps its token", call("PUT", "/website/domain", {"domain": dom}, **T2)["domain"]["records"][0]["value"] == dv["records"][0]["value"])
check("the own domain is the main address by default; not shown as awaiting the platform before ownership", dv["is_primary"] is True and dv["awaiting_platform"] is False)
check("main address can be switched back to the S'Shop address", call("PUT", "/website/domain/primary", {"primary": False}, **T2)["domain"]["is_primary"] is False)
call("PUT", "/website/domain/primary", {"primary": True}, **W, expect=403)
call("PUT", "/website/domain/primary", {"primary": True}, **T2)
call("PUT", "/website/domain", {"domain": dom}, **W, expect=403)
check("connecting a domain needs website.domain", True)
home_t = call("GET", "/auth/me")["tenant"]["id"]
if call("GET", "/website")["status"] != "active":
    call("POST", f"/platform/tenants/{home_t}/website", {"action": "activate"})
r = call("PUT", "/website/domain", {"domain": dom}, expect=422)
check("a domain belongs to one business only", "another business" in r["error"]["message"], r)
req_h = urllib.request.Request(BASE + f"/api/site", method="GET")
req_h.add_header("Host", dom)
try:
    urllib.request.urlopen(req_h)
    unverified = False
except urllib.error.HTTPError as e:
    unverified = e.code in (400, 404)
check("an unverified domain serves nothing", unverified)
call("DELETE", "/website/domain", **T2)
check("domain removed; website stays on its S'Shop address", call("GET", "/website/domain", **T2)["domain"] is None
      and call("GET", "/website", **T2)["public_url"].endswith(f"/s/{dk_slug}"))
# A product's hidden price stays hidden everywhere: website, ordering link, order history, tracking
call("PUT", "/website/prices", {"show_prices": True}, **T2)
hd = call("GET", "/website", **T2)["draft"]
hd = {**hd, "products": {**hd["products"], "items": [{**x, "price": "hide"} if x["product_id"] == bag else x for x in hd["products"]["items"]]}}
call("PUT", "/website/draft", {"config": hd}, **T2)
call("POST", "/website/publish", {}, **T2)
wi = {p["id"]: p for p in call("GET", f"/site/products?slug={dk_slug}", **PUB)["items"]}
check("website: hidden product has no price while others show theirs", wi[bag]["price"] is None and float(wi[hat]["price"]) == 777)
pc = {p["id"]: p for p in call("GET", f"/portal/{dk_slug}/catalogue", **PUB)["products"]}
check("ordering link: the same product shows no price", bag in pc and "price" not in pc[bag] and float(pc[hat]["price"]) == 777, pc.get(bag))
check("ordering link product page: no price", "price" not in call("GET", f"/portal/{dk_slug}/products/{bag}", **PUB)["product"])
tr = call("GET", f"/portal/track/{wo['track_token']}", **PUB)
check("roadmap 130: tracking that submitted order shows its own prices", has_price_value(tr, 4321) and tr["business"]["show_prices"] is True)
mo = call("GET", f"/portal/{dk_slug}/orders", **WC)["orders"]
check("roadmap 130: the customer's own order history shows what they were charged", has_price_value(mo, 4321), mo[:1])
po = call("POST", f"/portal/{dk_slug}/orders", {"items": [{"product_id": bag, "quantity": 1}], "delivery_location": "Shop"}, **WC)
check("roadmap 130: ordering link confirmation shows the order's lines and total", float(po["total"]) == 4321 and po["items"][0]["quantity"] == 1, po)
other130 = call("GET", f"/portal/track/{uuid.uuid4()}", **PUB, expect=404)
check("roadmap 130: no other order can be read without its own link", not has_price_value(other130, 4321))

step("Roadmap 58–61: onboarding emails, one-time PINs, self-service reset, applicant status")
ob_mail = f"ob{suffix.lower()}@sshop.test"
ob = {"business_name": f"Onboard {suffix}", "contact_name": "Libbie Bright", "email": ob_mail, "phone": "0722 333 444", "location": "Nairobi",
      "business_type": "Restaurant / café", "branches": 2, "estimated_users": 12, "message": ""}
call("POST", "/access-requests", {**ob, "estimated_users": 0}, token="none", expect=400)
check("estimated users validated", True)
call("POST", "/access-requests", ob, token="none")
owner = [m for m in mails_to(EMAIL, ob["business_name"]) if "access request" in m["subject"].lower()]
check("owner emailed with every detail incl. estimated users", owner and "Estimated users: 12" in owner[-1]["text"] and "0722 333 444" in owner[-1]["text"]
      and "<table" in owner[-1].get("html", ""), [m["subject"] for m in owner])
ack = mails_to(ob_mail, "We received")
check("applicant acknowledgement sent", len(ack) == 1, len(ack))
call("POST", "/access-requests", ob, token="none")
time.sleep(1)
check("a repeated request sends nothing again", len(mails_to(ob_mail, "We received")) == 1)
obr = next(x for x in call("GET", "/platform/access-requests?status=pending")["items"] if x["email"] == ob_mail)
check("request lists its email statuses", obr["emails"].get("access_request_ack", {}).get("status") == "sent" and obr["estimated_users"] == 12, obr.get("emails"))
# Approval: welcome email with a set-up link; the PIN is shown once and never emailed or put in the WhatsApp text
oap = call("POST", f"/platform/access-requests/{obr['id']}/approve")
welcome = mails_to(ob_mail, "Welcome to S'Shop")
check("approval: welcome email sent, status reported", oap["email_status"]["status"] == "sent" and len(welcome) == 1, oap["email_status"])
check("PIN never in the email or the WhatsApp message", oap["temporary_pin"] not in welcome[0]["text"] and oap["temporary_pin"] not in welcome[0]["html"]
      and oap["temporary_pin"] not in oap["message"] and "Welcome to S'Shop" in oap["message"])
check("WhatsApp recipient in international format", oap["wa_phone"] == "254722333444", oap["wa_phone"])
setup_tok = link_token(welcome[0])
info = call("POST", "/auth/link", {"token": setup_tok}, token="none")
check("set-up link: purpose and masked email only", info["kind"] == "setup" and "•••" in info["email"] and info["business"] == ob["business_name"], info)
tmp = call("POST", "/auth/login", {"email": ob_mail, "pin": oap["temporary_pin"]})
check("one-time PIN signs in but must be replaced", tmp["profile"]["user"]["must_change_pin"] is True)
r = call("GET", "/dashboard?period=today", token=tmp["token"], branch="none", expect=422)
check("nothing else works until the PIN is replaced", r["error"]["title"] == "Set your own PIN", r)
d = call("GET", f"/platform/access-requests/{obr['id']}")
check("login details: awaiting set-up, no PIN stored or shown", d["activation"]["status"] == "awaiting_setup" and oap["temporary_pin"] not in json.dumps(d)
      and any(e["kind"] == "welcome" and e["status"] == "sent" for e in d["emails"]), d["activation"])
time.sleep(1.1)
call("POST", "/auth/set-pin", {"token": setup_tok, "pin": "12"}, token="none", expect=400)
check("PIN policy applies", True)
done = call("POST", "/auth/set-pin", {"token": setup_tok, "pin": "ob5678"}, token="none")
check("set-up link sets the first PIN", done["email"] == ob_mail)
r = call("POST", "/auth/set-pin", {"token": setup_tok, "pin": "ob9999"}, token="none", expect=422)
check("a link works only once", r["error"]["title"] == "Link expired", r)
call("GET", "/auth/me", token=tmp["token"], branch="none", expect=401)
call("POST", "/auth/login", {"email": ob_mail, "pin": oap["temporary_pin"]}, expect=400)
check("old one-time PIN and its session stop working", True)
check("confirmation email after the change", len(mails_to(ob_mail, "PIN was changed")) == 1)
obt = call("POST", "/auth/login", {"email": ob_mail, "pin": "ob5678"})
check("signs in normally afterwards", obt["profile"]["user"]["must_change_pin"] is False)
check("activation: active", call("GET", f"/platform/access-requests/{obr['id']}")["activation"]["status"] == "active")
# Lost credentials: a fresh one-time PIN from the approved request card
call("POST", f"/platform/access-requests/{obr['id']}/issue-pin", token=obt["token"], branch="none", expect=403)
check("only the platform owner can issue PINs", True)
np_ = call("POST", f"/platform/access-requests/{obr['id']}/issue-pin")
call("POST", "/auth/login", {"email": ob_mail, "pin": "ob5678"}, expect=400)
obt = first_login(ob_mail, np_["temporary_pin"], "ob2468")
check("new one-time PIN replaces the old credentials and is replaced at first sign-in", obt["profile"]["user"]["must_change_pin"] is False)
audit_ob = call("GET", "/audit?period=today&module=platform", token=obt["token"], branch="none")["items"]
check("PIN issue audited without the PIN", any(a["action"] == "reset_pin" for a in audit_ob) and np_["temporary_pin"] not in json.dumps(audit_ob))
# Resend welcome / retry / delivery tracking
rw = call("POST", f"/platform/access-requests/{obr['id']}/resend-welcome")
check("welcome email resent with a fresh link", rw["email_status"]["status"] == "sent" and len(mails_to(ob_mail, "Welcome to S'Shop")) == 2)
ack_row = next(e for e in call("GET", f"/platform/access-requests/{obr['id']}")["emails"] if e["kind"] == "access_request_ack")
rt = call("POST", f"/platform/emails/{ack_row['id']}/retry")
check("failed or missing emails can be retried", rt["email_status"]["status"] == "sent" and len(mails_to(ob_mail, "We received")) == 2)
wid = mails_to(ob_mail, "Welcome to S'Shop")[-1]["id"]
check("unsigned delivery events refused", resend_webhook({"type": "email.delivered", "data": {"email_id": wid}}, sign=False) == 401)
check("signed delivery event accepted", resend_webhook({"type": "email.delivered", "data": {"email_id": wid}}) == 200)
hist = call("GET", f"/platform/access-requests/{obr['id']}")["emails"]
check("delivery status tracked", any(e["kind"] == "welcome" and e["status"] == "delivered" for e in hist), [(e["kind"], e["status"]) for e in hist])
check("tenant page shows the email history", any(e["kind"] == "welcome" for e in call("GET", f"/platform/tenants/{oap['tenant_id']}")["emails"]))
# Forgot PIN: same answer for everyone; a reset link for users
nobody = call("POST", "/auth/forgot", {"email": f"nobody{suffix.lower()}@sshop.test"}, token="none")
known = call("POST", "/auth/forgot", {"email": ob_mail}, token="none")
check("forgot PIN never reveals whether an email exists", nobody["message"] == known["message"])
reset = mails_to(ob_mail, "Reset your S'Shop PIN")
check("reset link emailed", len(reset) == 1 and "30 minutes" in reset[0]["text"])
time.sleep(1.1)
call("POST", "/auth/set-pin", {"token": link_token(reset[0]), "pin": "ob1111"}, token="none")
call("GET", "/auth/me", token=obt["token"], branch="none", expect=401)
check("reset completes; older sessions end", call("POST", "/auth/login", {"email": ob_mail, "pin": "ob1111"})["profile"]["user"]["must_change_pin"] is False)
for _ in range(4):
    call("POST", "/auth/forgot", {"email": ob_mail}, token="none")
time.sleep(1.5)
check("reset emails are rate-limited per address", len(mails_to(ob_mail, "Reset your S'Shop PIN")) <= 4)
call("POST", "/auth/link", {"token": "not-a-real-token"}, token="none", expect=422)
check("unknown links refused", True)
# Applicants: status only through an emailed link
pend_mail = f"pend{suffix.lower()}@sshop.test"
call("POST", "/access-requests", {**ob, "email": pend_mail, "business_name": f"Pending {suffix}"}, token="none")
mails_to(pend_mail, "We received")
call("POST", "/auth/forgot", {"email": pend_mail}, token="none")
st_mail = mails_to(pend_mail, "request status")
check("applicant gets a status link, not a reset link", len(st_mail) == 1 and not mails_to(pend_mail, "Reset"))
st_tok = link_token(st_mail[0])
st = call("POST", "/auth/request-status", {"token": st_tok}, token="none")
check("pending status with support contacts", st["status"] == "pending" and "0798 993 404" in st["support_phones"], st)
pend = next(x for x in call("GET", "/platform/access-requests?status=pending")["items"] if x["email"] == pend_mail)
call("POST", f"/platform/access-requests/{pend['id']}/approve")
st = call("POST", "/auth/request-status", {"token": st_tok}, token="none")
check("approved, set-up not done yet", st["status"] == "approved_setup", st)
before = len(mails_to(pend_mail, "Welcome to S'Shop"))
rs = call("POST", "/auth/request-status/resend-setup", {"token": st_tok}, token="none")
check("set-up instructions resent from the status page", rs["sent"] is True and len(mails_to(pend_mail, "Welcome to S'Shop")) == before + 1)
rej_mail = f"rej{suffix.lower()}@sshop.test"
call("POST", "/access-requests", {**ob, "email": rej_mail, "business_name": f"Rejected {suffix}"}, token="none")
rej = next(x for x in call("GET", "/platform/access-requests?status=pending")["items"] if x["email"] == rej_mail)
rr = call("POST", f"/platform/access-requests/{rej['id']}/reject", {"note": "internal: duplicate of another shop", "reason": "We are onboarding retail shops first."})
rmail = mails_to(rej_mail, "Your S'Shop access request")
check("courteous rejection email with the reason, never the internal note", rr["email_status"]["status"] == "sent" and rmail
      and "onboarding retail shops first" in rmail[-1]["text"] and "internal" not in rmail[-1]["text"])
call("POST", "/auth/forgot", {"email": rej_mail}, token="none")
rst = call("POST", "/auth/request-status", {"token": link_token(mails_to(rej_mail, "request status")[-1])}, token="none")
check("rejected status without internal notes", rst["status"] == "rejected" and "internal" not in json.dumps(rst), rst)

step("Roadmap 62–64: sale ownership, ownership changes, data-visibility scopes")
own_prod = call("POST", "/products", {"name": f"Owner Test {suffix}", "marked_price": 1000, "cost_price": 400})["result"]["id"]
call("POST", "/stock/receive", {"product_id": own_prod, "quantity": 60, "cost_price": 400})
call("POST", "/stock/receive", {"product_id": own_prod, "quantity": 20, "cost_price": 400}, branch=b2)
roles_ = {r["name"]: r["id"] for r in call("GET", "/roles")}


def staff_user(tag, role, branches):
    mail = f"{tag}{suffix.lower()}@sshop.test"
    u = call("POST", "/users", {"name": f"{tag.title()} {suffix}", "email": mail, "pin": "4321", "role_id": roles_[role], "all_branches": False, "branch_ids": branches})
    tok = call("POST", "/auth/login", {"email": mail, "pin": "4321"})["token"]
    return u["id"], tok


sp1, sp1_tok = staff_user("ownera", "Salesperson", [BRANCH])
sp2, sp2_tok = staff_user("ownerb", "Salesperson", [BRANCH])
sk, _sk_tok = staff_user("ownersk", "Storekeeper", [BRANCH])
SP1 = {"token": sp1_tok, "branch": BRANCH}
SP2 = {"token": sp2_tok, "branch": BRANCH}
owners_ = call("GET", f"/sales/owners?branch_id={BRANCH}")["items"]
check("eligible owners: active salespeople of the branch, not storekeepers", any(o["id"] == sp1 for o in owners_) and not any(o["id"] == sk for o in owners_))
line = {"items": [{"product_id": own_prod, "quantity": 1, "unit_price": 1000}], "payment": {"method": "cash"}}
s1 = call("POST", "/sales", {**line, "owner_id": sp1})["sale"]
check("recorded by one person, credited to another", s1["user_name"] == f"Ownera {suffix}" and s1["recorded_by_name"] and s1["recorded_by_name"] != s1["user_name"], s1)
call("POST", "/sales", {**line, "owner_id": sk}, expect=422)
check("only eligible owners can be credited", True)
call("POST", "/sales", {**line, "owner_id": sp2}, **SP1, expect=403)
check("assigning another owner needs “Assign sale owner”", True)
s_own = call("POST", "/sales", line, **SP1)["sale"]
check("default owner: the signed-in user", s_own["user_name"] == f"Ownera {suffix}")
# Own scope: a salesperson sees only sales credited to them
mine1 = call("GET", "/sales?period=today&limit=200", **SP1)
check("own scope: only own sales (incl. those recorded by someone else for them)", mine1["scope"] == "own"
      and {s1["id"], s_own["id"]} <= {x["id"] for x in mine1["items"]} and all(x["owner_id"] == sp1 for x in mine1["items"]))
call("GET", f"/sales/{s1['id']}", **SP2, expect=403)
call("GET", f"/sales?period=today&user_id={sp2}", **SP1, expect=403)
check("others' sales stay hidden, also through filters", True)
md_before = call("GET", "/dashboard?period=today&mine=true", **SP2)
biz_before = call("GET", "/dashboard?period=today")
# Ownership change → approval → recalculated attribution
call("POST", f"/sales/{s1['id']}/owner-change", {"new_owner_id": sp2, "reason": ""}, **SP1, expect=400)
oc = call("POST", f"/sales/{s1['id']}/owner-change", {"new_owner_id": sp2, "reason": "Ownerb served the customer"}, **SP1)
check("ownership change goes for approval; owner unchanged meanwhile", oc["pending_approval"] is True
      and call("GET", f"/sales/{s1['id']}")["sale"]["user_name"] == f"Ownera {suffix}", oc)
call("POST", f"/sales/{s1['id']}/owner-change", {"new_owner_id": sp2, "reason": "again please"}, **SP1, expect=422)
check("one pending change per sale", True)
call("POST", f"/approvals/{oc['approval_id']}/approve", {}, **SP1, expect=403)
check("requester cannot approve their own change", True)
call("POST", f"/approvals/{oc['approval_id']}/approve", {})
after = call("GET", f"/sales/{s1['id']}")
check("approved: new owner, same total, payments untouched, history kept", after["sale"]["user_name"] == f"Ownerb {suffix}"
      and float(after["sale"]["total"]) == float(s1["total"]) and len(after["payments"]) == 1
      and after["owner_changes"][0]["status"] == "approved" and after["owner_changes"][0]["from_owner"] == f"Ownera {suffix}", after["owner_changes"])
md_after = call("GET", "/dashboard?period=today&mine=true", **SP2)
biz_after = call("GET", "/dashboard?period=today")
check("performance moves to the new owner; business totals unchanged",
      round(float(md_after["kpis"]["sales"]) - float(md_before["kpis"]["sales"]), 2) == 1000.0
      and float(biz_after["kpis"]["sales"]) == float(biz_before["kpis"]["sales"]),
      (md_before["kpis"]["sales"], md_after["kpis"]["sales"]))
check("old owner no longer sees it; new owner does", s1["id"] not in {x["id"] for x in call("GET", "/sales?period=today&limit=200", **SP1)["items"]}
      and s1["id"] in {x["id"] for x in call("GET", "/sales?period=today&limit=200", **SP2)["items"]})
oc2 = call("POST", f"/sales/{s1['id']}/owner-change", {"new_owner_id": sp1, "reason": "Back to Ownera"}, **SP2)
call("POST", f"/approvals/{oc2['approval_id']}/reject", {"comments": "No"})
check("rejected: original owner kept", call("GET", f"/sales/{s1['id']}")["sale"]["user_name"] == f"Ownerb {suffix}"
      and call("GET", f"/sales/{s1['id']}")["owner_changes"][0]["status"] == "rejected")
aud_oc = call("GET", f"/audit?period=today&entity_id={s1['id']}&limit=20")["items"]
check("ownership change audited with reason", any(a["action"] == "owner_change" and "served the customer" in (a.get("comments") or "") for a in aud_oc), [a["action"] for a in aud_oc])
# Leaderboards and reports follow the scope
call("POST", "/roles", {"name": f"Own analyst {suffix}", "description": "", "permissions": ["dashboard.view", "sales.create", "sales.view", "scope.leaderboards.own"]})
roles_ = {r["name"]: r["id"] for r in call("GET", "/roles")}
an_id, an_tok = staff_user("ownan", f"Own analyst {suffix}", [BRANCH])
call("POST", "/sales", {**line, "owner_id": an_id})
lb = call("GET", "/leaderboards/staff?period=today", token=an_tok, branch=BRANCH)
check("own-scope leaderboard: only the user's own row", [x["id"] for x in lb["items"]] == [an_id], [x["name"] for x in lb["items"]][:3])
lb_all = call("GET", "/leaderboards/staff?period=today")
check("full leaderboard credits Sale Owners", any(x["id"] == sp2 for x in lb_all["items"]))
# Scopes on roles: assigned branches vs all branches
vw = call("POST", "/roles", {"name": f"Branch viewer {suffix}", "description": "", "permissions": ["sales.view", "scope.sales.branches"]})["id"]
call("POST", "/roles", {"name": f"Bad scope {suffix}", "description": "", "permissions": ["sales.view", "scope.sales.own", "scope.sales.all"]}, expect=400)
check("one scope per area", True)
aw = call("POST", "/roles", {"name": f"All viewer {suffix}", "description": "", "permissions": ["sales.view", "scope.sales.all"]})["id"]
roles_ = {r["name"]: r["id"] for r in call("GET", "/roles")}
b2_sale = call("POST", "/sales", line, branch=b2)["sale"]
_v1, v1_tok = staff_user("viewa", f"Branch viewer {suffix}", [BRANCH])
_v2, v2_tok = staff_user("viewb", f"All viewer {suffix}", [BRANCH])
seen_b = {x["id"] for x in call("GET", "/sales?period=today&limit=500", token=v1_tok, branch=BRANCH)["items"]}
check("assigned branches: other employees' sales at their branch, not other branches", s_own["id"] in seen_b and b2_sale["id"] not in seen_b)
call("GET", f"/sales?period=today&branch_id={b2}", token=v1_tok, branch=BRANCH, expect=403)
check("cannot ask for an unassigned branch", True)
seen_a = {x["id"] for x in call("GET", f"/sales?period=today&limit=500&branch_id={b2}", token=v2_tok, branch=BRANCH)["items"]}
check("all branches: sees other branches' sales without being assigned there", b2_sale["id"] in seen_a)
call("GET", f"/sales/{b2_sale['id']}", token=v2_tok, branch=BRANCH)
call("POST", "/sales", line, token=v2_tok, branch=BRANCH, expect=403)
check("visibility does not grant operations (cannot record sales)", True)
# User-specific exceptions
acc = call("GET", f"/users/{sp1}/access")
check("effective access shown per area", next(x for x in acc["scopes"] if x["area"] == "sales")["effective"] == "own", acc["scopes"][:1])
call("PUT", f"/users/{sp1}/access", {"overrides": ["scope.sales.branches"], "default_branch_id": BRANCH})
check("default branch saved and on the profile", call("POST", "/auth/login", {"email": f"ownera{suffix.lower()}@sshop.test", "pin": "4321"})["profile"]["user"]["default_branch_id"] == BRANCH)
check("user exception widens one area", s_own["id"] in {x["id"] for x in call("GET", "/sales?period=today&limit=500", **SP1)["items"]}
      and call("GET", "/sales?period=today&limit=500", **SP1)["scope"] == "branches")
call("PUT", f"/users/{sp1}/access", {"overrides": ["-sales.request_owner_change"]})
call("POST", f"/sales/{s_own['id']}/owner-change", {"new_owner_id": sp2, "reason": "Should be refused"}, **SP1, expect=403)
check("explicit restriction removes a role permission", True)
call("PUT", f"/users/{sp1}/access", {"overrides": ["reports.export", "-reports.export"]}, expect=400)
call("PUT", f"/users/{sp1}/access", {"overrides": ["sales.cancel"]}, expect=400)
call("PUT", f"/users/{sp1}/access", {"overrides": []})
check("contradictory or unknown exceptions refused", True)
mgr_id, mgr_tok = staff_user("ownmgr", "Manager", [BRANCH])
call("PUT", f"/users/{sp1}/access", {"overrides": ["scope.sales.all"]}, token=mgr_tok, branch=BRANCH, expect=403)
check("nobody grants a wider scope than their own", True)

step("Roadmap 65–67: digital receipts, sharing, adjustment receipts, approved exchanges")
rc_cust = "07" + str(uuid.uuid4().int)[:8]
rc_full = call("POST", "/sales", {**line, "owner_id": sp1, "customer": {"mobile": rc_cust, "first_name": "Ruth"},
                                  "items": [{"product_id": own_prod, "quantity": 3, "unit_price": 1000}], "payment": {"method": "cash"}})
rc_sale = rc_full["sale"]
rcs = call("GET", f"/sales/{rc_sale['id']}/receipts")["items"]
snap = rcs[0]["snapshot"]
check("receipt issued with the sale: number, items, total, owner, signature", len(rcs) == 1 and rcs[0]["kind"] == "original"
      and snap["number"] == rc_sale["receipt_no"] and snap["title"] == "SALES RECEIPT" and snap["items"][0]["qty"] == 3
      and float(snap["totals"]["total"]) == 3000 and snap["served_by"] == f"Ownera {suffix}" and snap["customer"] == "Ruth"
      and snap["signed_by"], snap.get("served_by"))
# Immutable: later changes never alter an issued receipt
oc3 = call("POST", f"/sales/{rc_sale['id']}/owner-change", {"new_owner_id": sp2, "reason": "Receipt immutability check"}, **SP1)
call("POST", f"/approvals/{oc3['approval_id']}/approve", {})
again = call("GET", f"/sales/{rc_sale['id']}/receipts")["items"]
check("an issued receipt never changes (owner changed later)", again[0]["snapshot"]["served_by"] == f"Ownera {suffix}"
      and call("GET", f"/sales/{rc_sale['id']}")["sale"]["user_name"] == f"Ownerb {suffix}")
# Secure link and public receipt
lnk = call("POST", f"/receipts/{rcs[0]['id']}/link")["url"]
tok = lnk.rsplit("/r/", 1)[1]
pub = call("GET", f"/r/{tok}", token="none", branch="none")
check("secure link opens the same receipt without signing in", pub["snapshot"]["number"] == rc_sale["receipt_no"] and "/r/" in lnk)
call("GET", f"/r/{uuid.uuid4()}", token="none", branch="none", expect=404)
check("unknown receipt links refused", True)
# WhatsApp: a short message with the link, not a long text receipt
sh = call("POST", f"/sales/{rc_sale['id']}/share")
check("WhatsApp message is short and links to the receipt", "/r/" in sh["text"] and "Ruth" in sh["text"] and "•" not in sh["text"] and sh["link"].startswith("https://wa.me/"), sh["text"])
# Email with the PDF attached, from the business's name
fake_pdf = base64.b64encode(b"%PDF-1.4\n% receipt\n").decode()
call("POST", f"/receipts/{rcs[0]['id']}/email", {"to": "ruth@sshop.test", "pdf": base64.b64encode(b"not a pdf").decode()}, expect=400)
em = call("POST", f"/receipts/{rcs[0]['id']}/email", {"to": "ruth@sshop.test", "pdf": fake_pdf})
rmail = mails_to("ruth@sshop.test", rc_sale["receipt_no"])
check("receipt emailed with the PDF attached, from the business", em["email_status"]["status"] == "sent" and rmail
      and rmail[-1]["attachments"][0]["filename"].endswith(".pdf") and rmail[-1]["from"].split("<")[0].strip() == snap["business"]["name"], rmail[-1].get("from") if rmail else None)
# Receipt configuration applies to receipts issued from now on
cfg = call("GET", "/settings")["settings"]
cfg["sales"]["receipt"]["show_customer"] = False
cfg["sales"]["receipt"]["font"] = "thermal"
call("PUT", "/settings", cfg)
rc2 = call("POST", "/sales", {**line, "customer": {"mobile": rc_cust, "first_name": "Ruth"}})["sale"]
s2 = call("GET", f"/sales/{rc2['id']}/receipts")["items"][0]["snapshot"]
check("receipt settings shape new receipts only", s2["customer"] is None and s2["font"] == "thermal"
      and call("GET", f"/sales/{rc_sale['id']}/receipts")["items"][0]["snapshot"]["customer"] == "Ruth")
cfg["sales"]["receipt"]["font"] = "fancy"
call("PUT", "/settings", cfg, expect=400)
cfg["sales"]["receipt"]["font"] = "sans"
cfg["sales"]["receipt"]["show_customer"] = True
call("PUT", "/settings", cfg)
# Return → adjustment receipt linked to the original; original preserved
rline = rc_full["items"][0]["id"]
call("POST", f"/sales/{rc_sale['id']}/return", {"items": [{"sale_item_id": rline, "quantity": 1}], "reason": "Customer changed mind", "restock": True})
rcs = call("GET", f"/sales/{rc_sale['id']}/receipts")["items"]
adj = next(r for r in rcs if r["kind"] == "adjustment")["snapshot"]["adjustment"]
check("adjustment receipt: reference, status, refund, net value; original unchanged", len(rcs) == 2
      and adj["original_receipt"] == rc_sale["receipt_no"] and adj["reference"].startswith("RTN-")
      and next(r for r in rcs if r["kind"] == "adjustment")["snapshot"]["status"] == "Partially Returned"
      and float(adj["refund"]) == 1000 and float(adj["net_sale_value"]) == 2000 and adj["refund_method"] == "Cash"
      and rcs[0]["snapshot"]["items"][0]["qty"] == 3, adj)
lp = adj["loyalty"]
check("loyalty reconciled on the adjustment: earned, reversed, unrecovered, net", lp["original"] == rc_sale["points_earned"]
      and lp["net"] == lp["original"] - lp["reversed"] and lp["unrecovered"] >= 0
      and (lp["original"] == 0 or lp["reversed"] > 0), lp)
# Exchange above the approval limit: nothing changes until approved
swap = call("POST", "/products", {"name": f"Swap Item {suffix}", "marked_price": 1500, "cost_price": 600})["result"]["id"]
call("POST", "/stock/receive", {"product_id": swap, "quantity": 10, "cost_price": 600})
call("PUT", "/settings/workflows/sale.return", {"enabled": True, "min_amount": None, "levels": [{"approver_type": "role", "approver_role_id": roles_["Manager"]}]})
xs2 = call("POST", "/sales", {**line, "owner_id": sp1, "items": [{"product_id": own_prod, "quantity": 2, "unit_price": 1000}]})["sale"]
xs2_line = call("GET", f"/sales/{xs2['id']}")["items"][0]["id"]
def swap_on_hand():
    return call("GET", f"/stock?q=Swap Item {suffix}")["items"][0]["on_hand"]
swap_before = swap_on_hand()
px = call("POST", f"/sales/{xs2['id']}/exchange", {"return_items": [{"sale_item_id": xs2_line, "quantity": 1}],
                                                   "items": [{"product_id": swap, "quantity": 1, "unit_price": 1500}],
                                                   "payment": {"method": "cash"}, "reason": "Different size", "client_ref": str(uuid.uuid4())})
pend_x = call("GET", f"/sales/{xs2['id']}")
check("exchange waits for approval: stock, sale and receipts untouched", px.get("pending_approval") is True
      and swap_on_hand() == swap_before
      and pend_x["items"][0]["returned_qty"] == 0 and len(call("GET", f"/sales/{xs2['id']}/receipts")["items"]) == 1)
call("POST", f"/approvals/{px['approval_id']}/approve", {}, token=mgr_tok, branch=BRANCH)
done_x = call("GET", f"/sales/{xs2['id']}")
xr = call("GET", f"/sales/{xs2['id']}/receipts")["items"]
xadj = next(r for r in xr if r["kind"] == "adjustment")["snapshot"]
check("approved exchange executed once: items back, replacement sold, exchange receipt", done_x["items"][0]["returned_qty"] == 1
      and swap_on_hand() == swap_before - 1
      and xadj["status"] == "Exchanged" and xadj["adjustment"]["exchange"] is not None and xadj["title"] == "EXCHANGE RECEIPT", xadj.get("status"))
repl = call("GET", f"/sales?period=today&q={xadj['adjustment']['exchange']['receipt_no']}")["items"]
check("replacement credited to the original owner (no new attribution)", repl and repl[0]["owner_id"] == sp1, repl[:1])
call("POST", f"/approvals/{px['approval_id']}/approve", {}, token=mgr_tok, branch=BRANCH, expect=422)
check("an approval cannot run twice", True)
call("PUT", "/settings/workflows/sale.return", {"enabled": False, "min_amount": None, "levels": [{"approver_type": "admin"}]})

step("Roadmap 69: new-order notifications and the Orders badge")
call("POST", "/stock/receive", {"product_id": own_prod, "quantity": 10, "cost_price": 400})
n_slug = call("GET", "/auth/me")["tenant"]["slug"]
n_mobile = "07" + str(uuid.uuid4().int)[:8]
n_tok = call("POST", f"/portal/{n_slug}/session", {"mobile": n_mobile, "first_name": "Wanjiru"}, token="none")["token"]
def badge(**kw):
    return call("GET", "/notifications?limit=50", **kw)
b0 = badge()["new_orders"]
call("PUT", "/auth/preferences", {"language": "en", "font": "Outfit", "currency": "KES", "notify_new_orders": False}, token=mgr_tok, branch=BRANCH)
no1 = call("POST", f"/portal/{n_slug}/orders", {"items": [{"product_id": own_prod, "quantity": 2}], "delivery_location": "Shop"}, token=n_tok)
feed = badge()
note = next((n for n in feed["items"] if n["link"] == f"/orders/{no1['id']}"), None)
check("customer order notifies order staff: customer, branch, items, total, link", note is not None
      and note["title"] == f"New customer order {no1['order_no']}" and "Customer: Wanjiru" in note["body"] and "2 items" in note["body"]
      and note["read_at"] is None, note)
check("Orders badge counts new orders", feed["new_orders"] == b0 + 1, (b0, feed["new_orders"]))
mgr_feed = badge(token=mgr_tok, branch=BRANCH)
check("alerts switched off: no notification, badge still counts", not any(n["link"] == f"/orders/{no1['id']}" for n in mgr_feed["items"])
      and mgr_feed["new_orders"] >= 1)
check("own-records orders scope: not notified about customers' orders", not any(n["link"] == f"/orders/{no1['id']}" for n in badge(**SP1)["items"]))
call("POST", "/notifications/read-all")
check("reading notifications leaves the Orders badge unchanged", badge()["new_orders"] == b0 + 1)
call("POST", f"/orders/{no1['id']}/status", {"status": "confirmed"})
check("confirming the order lowers the badge", badge()["new_orders"] == b0)
call("PUT", "/auth/preferences", {"language": "en", "font": "Outfit", "currency": "KES", "notify_new_orders": True}, token=mgr_tok, branch=BRANCH)
no2 = call("POST", f"/portal/{n_slug}/orders", {"items": [{"product_id": own_prod, "quantity": 1}], "delivery_location": "Shop"}, token=n_tok)
check("alerts back on: notified again, once", sum(1 for n in badge(token=mgr_tok, branch=BRANCH)["items"] if n["link"] == f"/orders/{no2['id']}") == 1)

step("Roadmap 70–73: tenants, secure business access, several businesses per tenant")
home_t = login["profile"]["tenant"]["id"]
tq = {"business_name": f"Tenant Co {suffix}", "contact_name": "Mwangi", "email": f"tenantco{suffix.lower()}@sshop.test", "phone": "0722 333 444",
      "location": "Nakuru", "business_type": "Retail shop", "branches": 1, "message": "Please onboard us"}
call("POST", "/access-requests", tq, token="none")
tq_id = next(x for x in call("GET", "/platform/access-requests?status=pending")["items"] if x["business_name"] == tq["business_name"])["id"]
tap = call("POST", f"/platform/access-requests/{tq_id}/approve")
ta = first_login(tq["email"], tap["temporary_pin"], "tc2468")
TA = {"token": ta["token"], "branch": "none"}
tb1 = tap["tenant_id"]
accs = call("GET", "/platform/accounts")["items"]
tacc = next(a for a in accs if tq["business_name"] in a["business_names"])
check("approved request: one tenant, its first business, primary administrator", tacc["businesses"] == 1 and tacc["admin_email"] == tq["email"]
      and tacc["status"] in ("active", "trial") and sum(1 for a in accs if tq["business_name"] in a["business_names"]) == 1, tacc)
call("GET", "/platform/accounts", **TA, expect=403)
check("tenant administrators never reach Platform → Tenants", True)
# 71 — secure business access
call("POST", f"/platform/tenants/{tb1}/support", {"pin": "wrong-pin", "reason": "Checking stock levels", "scope": "view", "minutes": 30}, expect=400)
call("POST", f"/platform/tenants/{tb1}/support", {"pin": PIN, "reason": "short", "scope": "view", "minutes": 30}, expect=400)
call("POST", f"/platform/tenants/{tb1}/support", {"pin": PIN, "reason": "Checking stock levels", "scope": "view", "minutes": 999}, expect=400)
check("support access needs a fresh PIN, a reason and a time limit", True)
sv = call("POST", f"/platform/tenants/{tb1}/support", {"pin": PIN, "reason": "Checking stock levels for the owner", "scope": "view", "minutes": 30})
SV = {"token": sv["token"], "branch": "none"}
check("view-only session: banner details on the profile", sv["status"] == "active" and sv["profile"]["acting"]["support"]["scope"] == "view"
      and sv["profile"]["tenant"]["id"] == tb1 and sv["profile"]["businesses"] == [], sv["profile"].get("acting"))
call("GET", "/products?status=all", **SV)
r = call("POST", "/categories", {"name": "Support write"}, **SV, expect=422)
check("view-only: nothing can be changed", r["error"]["title"] == "View-only support access", r)
check("administrators are told when support enters", any(n["kind"] == "support_started" for n in call("GET", "/notifications?limit=20", **TA)["items"]))
sa = call("GET", "/support-access", **TA)
check("the business sees the session and its reason", sa["policy"] == "notify" and sa["items"][0]["status"] == "active"
      and sa["items"][0]["reason"].startswith("Checking"), sa["items"][:1])
call("POST", f"/support-access/{sv['id']}/revoke", **TA)
r = call("GET", "/auth/me", **SV, expect=422)
check("revoked by the business: the session stops at once", r["error"]["title"] == "Support session ended", r)
call("PUT", "/support-access/policy", {"policy": "approval"}, **TA)
rq = call("POST", f"/platform/tenants/{tb1}/support", {"pin": PIN, "reason": "Fix a pricing problem for the owner", "scope": "full", "minutes": 60})
check("approval policy: the request waits for the business", rq["status"] == "requested" and "token" not in rq, rq)
call("POST", f"/platform/support/{rq['id']}/start", {"pin": PIN}, expect=422)
check("cannot start before approval", True)
call("POST", f"/support-access/{rq['id']}/approve", **TA)
st = call("POST", f"/platform/support/{rq['id']}/start", {"pin": PIN})
SF = {"token": st["token"], "branch": "none"}
call("POST", "/categories", {"name": f"Support cat {suffix}"}, **SF)
sec_f = call("GET", f"/platform/security-audit?session_id={st['id']}")
check("approved full session works and is in the Platform Security Audit Trail (request, approval, start, the change)",
      {"session_requested", "request_approved", "session_started", "change"} <= {x["event"] for x in sec_f["items"]}, [x["event"] for x in sec_f["items"]])
r = call("PUT", "/support-access/policy", {"policy": "notify"}, **SF, expect=422)
check("support never changes the consent policy (refused before anything runs)", r["error"]["title"] == "Not from a support session", r)
cfg_t = call("GET", "/settings", **SF)["settings"]
cfg_t["security"]["support_access"] = "notify"
call("PUT", "/settings", cfg_t, **SF)
check("support can never change the business's consent policy", call("GET", "/support-access", **TA)["policy"] == "approval")
call("POST", f"/support-access/{rq['id']}/approve", **SF, expect=422)
call("POST", "/auth/switch-business", {"tenant_id": home_t}, **SF, expect=422)
check("no approving or switching from inside a support session", True)
endr = call("POST", f"/platform/support/{st['id']}/end", **SF)
check("ending returns the platform owner to their own business", endr["profile"]["acting"] is None and endr["profile"]["tenant"]["id"] == home_t)
r = call("GET", "/auth/me", **SF, expect=401)
check("the ended support token is closed (sign in again, not an inactivity message)", r["error"]["code"] == "unauthorized", r)
call("PUT", "/support-access/policy", {"policy": "notify"}, **TA)

step("Roadmap 182: platform support access — full access limits, the Platform Security Audit Trail")
s182 = call("POST", f"/platform/tenants/{tb1}/support", {"pin": PIN, "reason": "Investigating a stock question", "scope": "full", "minutes": 30})
S182 = {"token": s182["token"], "branch": "none"}
check("support opens the business directly with the tenant's workspace (its slug, branches) — no tenant password needed",
      s182["status"] == "active" and s182["profile"]["tenant"]["id"] == tb1 and s182["profile"]["tenant"]["slug"] and s182["profile"]["branches"]
      and s182["profile"]["permissions"] == ["*"] and s182["profile"]["acting"]["support"]["scope"] == "full", s182["profile"].get("acting"))
for m_, p_, b_ in [("GET", "/products?status=all", None), ("GET", "/sales?period=all", None), ("GET", "/customers", None), ("GET", "/reports", None),
                   ("GET", "/settings", None), ("GET", "/users", None), ("GET", "/roles", None), ("GET", "/audit?period=today", None), ("GET", "/stock", None)]:
    call(m_, p_, b_, **S182)
check("full access: the business's modules, settings, people and audit trail can be read", True)
cat182 = call("POST", "/categories", {"name": f"Support fix {suffix}"}, **S182)
check("full access: an ordinary operational change works", cat182.get("id"), cat182)
roles_t = call("GET", "/roles", **TA)
for m_, p_, b_ in [("POST", "/users", {"name": "Backdoor", "email": f"bd{suffix.lower()}@sshop.test", "pin": "4321", "role_id": roles_t[0]["id"], "all_branches": True, "branch_ids": []}),
                   ("POST", "/roles", {"name": "Support role", "description": "", "permissions": ["sales.view"]}),
                   ("PUT", "/security/sessions", {"idle_minutes": 30}),
                   ("PUT", "/settings/workflows/sale.return", {"enabled": False}),
                   ("POST", "/billing/invoices/00000000-0000-0000-0000-000000000000/pay", {}),
                   ("POST", "/auth/passkeys/register/start", {})]:
    r = call(m_, p_, b_, **S182, expect=422)
    check(f"full access never changes people, roles, security, approval rules or billing: {m_} {p_}", r["error"]["title"] == "Not from a support session", r)
check("…and no account was created", not any(u["email"] == f"bd{suffix.lower()}@sshop.test" for u in call("GET", "/users", **TA)))
audit_t = call("GET", "/audit?period=today&limit=200", **TA)["items"]
mine_t = [a for a in audit_t if a["module"] == "products" or a["entity_type"] == "category"]
check("the business's audit trail shows the change as S'Shop Support (the real platform administrator), never as one of its people",
      any(a["by_support"] and a["user_name"].startswith("S'Shop Support · ") for a in audit_t), [(a["user_name"], a["action"]) for a in audit_t[:5]])
check("…and its own people's records are unchanged (not marked as support)", any(not a["by_support"] for a in audit_t))
check("…and support sessions themselves are not in its ordinary audit feed", not any(a["action"] == "support_started" and a["by_support"] for a in audit_t))
sec182 = call("GET", f"/platform/security-audit?session_id={s182['id']}")
ev182 = [x["event"] for x in sec182["items"]]
check("Platform Security Audit Trail: start with reason, mode and authentication; the change; every refused attempt",
      "session_started" in ev182 and ev182.count("change_refused") >= 6 and "change" in ev182
      and any(x["event"] == "session_started" and x["reason"] == "Investigating a stock question" and x["scope"] == "full" and x["detail"].get("authentication") == "PIN re-entered"
              and x["platform_email"] == "admin@sshop.test" for x in sec182["items"]), ev182)
ss182 = sec182["sessions"][0]
check("the session counts changes, refused attempts and pages read", ss182["changes"] >= 1 and ss182["refused"] >= 6 and ss182["reads"] >= 9, ss182)
r = call("GET", "/platform/security-audit", **S182, expect=403)
check("the trail cannot be opened from inside a support session", True)
call("GET", "/platform/security-audit", **TA, expect=403)
check("tenant administrators never see the Platform Security Audit Trail", True)
check("the business still sees the session (disclosure) in Settings → Security", any(x["id"] == s182["id"] for x in call("GET", "/support-access", **TA)["items"]))
# Approval rules limited to some of the business's roles still apply to support (it holds none of its roles).
sales_role_t = next(r_["id"] for r_ in roles_t if r_["name"] == "Salesperson")
call("PUT", "/settings/workflows/stock.write_off", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {"role_ids": [sales_role_t]}}, **TA)
p182 = call("POST", "/products", {"name": f"Support item {suffix}", "marked_price": 900}, **TA)["result"]["id"]
call("POST", "/stock/receive", {"product_id": p182, "quantity": 3}, **TA)
w182 = call("POST", "/stock/adjustments", {"product_id": p182, "kind": "write_off", "quantity": 1, "reason": "Damaged in store"}, **S182)
check("a write-off by full-access support waits for the business's approval (maker-checker preserved)", w182["pending_approval"] is True, w182)
r = call("POST", f"/approvals/{w182['approval_id']}/approve", {"comments": "self"}, **S182, expect=422)
check("…and support can never approve it itself", r["error"]["title"] == "Not from a support session", r)
call("PUT", "/settings/workflows/stock.write_off", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}}, **TA)
# A sign-out inside the support session ends it — no orphaned access.
call("POST", "/auth/logout", {"reason": "logout"}, **S182)
check("signing out ends the support session too", next(x for x in call("GET", "/support-access", **TA)["items"] if x["id"] == s182["id"])["status"] == "ended")
check("…recorded in the Platform Security Audit Trail only", "session_signed_out" in [x["event"] for x in call("GET", f"/platform/security-audit?session_id={s182['id']}")["items"]]
      and not any(a["action"] == "logout" and a["user_name"] and "Admin" in (a["user_name"] or "") and a["by_support"] for a in call("GET", "/audit?period=today&limit=50", **TA)["items"]))
# View only: nothing changes, refused attempts are recorded.
v182 = call("POST", f"/platform/tenants/{tb1}/support", {"pin": PIN, "reason": "Read-only look at the reports", "scope": "view", "minutes": 15})
V182 = {"token": v182["token"], "branch": "none"}
call("GET", "/reports", **V182)
r = call("POST", "/categories", {"name": "Never"}, **V182, expect=422)
check("view only: refused at the server", r["error"]["title"] == "View-only support access")
# The business revokes it: access stops at once; the token can only take the platform owner home.
call("POST", f"/support-access/{v182['id']}/revoke", **TA)
r = call("GET", "/products", **V182, expect=422)
check("revoked: access stops immediately", r["error"]["title"] == "Support session ended", r)
home182 = call("POST", f"/platform/support/{v182['id']}/end", None, **V182)
check("…and the platform owner returns to their own console without signing in again", home182["profile"]["tenant"]["id"] == home_t and home182["profile"]["acting"] is None)
call("GET", "/products", **V182, expect=401)
check("the old support token is closed after returning", True)
ev_v = [x["event"] for x in call("GET", f"/platform/security-audit?session_id={v182['id']}")["items"]]
check("view session in the trail: started, refused change, revoked by the business", {"session_started", "change_refused", "session_revoked"} <= set(ev_v), ev_v)
# The time limit: expired sessions stop and are recorded once.
e182 = call("POST", f"/platform/tenants/{tb1}/support", {"pin": PIN, "reason": "Short check on the stock count", "scope": "view", "minutes": 15})
E182 = {"token": e182["token"], "branch": "none"}
db_exec(f"UPDATE support_sessions SET expires_at = now() - interval '1 second' WHERE id = '{e182['id']}'")
r = call("GET", "/products", **E182, expect=422)
check("time limit reached: access stops", r["error"]["title"] == "Support session ended", r)
call("GET", "/products", **E182, expect=422)
back182 = call("POST", f"/platform/support/{e182['id']}/end", None, **E182)
ev_e = [x["event"] for x in call("GET", f"/platform/security-audit?session_id={e182['id']}")["items"]]
check("expiry recorded once; the platform owner gets back home", ev_e.count("session_expired") == 1 and back182["profile"]["acting"] is None, ev_e)
r = db_exec("DELETE FROM platform_audit_log", expect_error=True)
check("the Platform Security Audit Trail cannot be deleted or changed (enforced by the database)", "cannot be changed or deleted" in r, r)
r = db_exec("UPDATE platform_audit_log SET reason = 'x'", expect_error=True)
check("…nor edited", "cannot be changed or deleted" in r, r)
sec_all = call("GET", "/platform/security-audit?period=today&kind=sessions")
check("trail filters: sessions only; never another platform's records", sec_all["items"] and all(x["event"].startswith(("session_", "request_", "approval_")) for x in sec_all["items"]))
# 72 — several businesses per tenant, one sign-in
nb = call("POST", f"/platform/accounts/{tacc['id']}/businesses", {"name": f"Tenant Co Two {suffix}"})
tb2 = nb["tenant_id"]
me_ta = call("GET", "/auth/me", **TA)
check("second business: the primary administrator can switch to it", sorted(b["id"] for b in me_ta["businesses"]) == sorted([tb1, tb2]), me_ta["businesses"])
# Switching from a second sign-in (another device): TA stays signed in to the first business.
ta_dev2 = call("POST", "/auth/login", {"email": tq["email"], "pin": "tc2468"})
sw = call("POST", "/auth/switch-business", {"tenant_id": tb2}, token=ta_dev2["token"], branch="none")
TB2 = {"token": sw["token"], "branch": "none"}
r = call("GET", "/auth/me", token=ta_dev2["token"], branch="none", expect=401)
check("switching replaces that sign-in's session (the old token is closed)", r["error"]["code"] == "unauthorized", r)
_exp = lambda tok: json.loads(base64.urlsafe_b64decode(tok.split(".")[1] + "==="))["exp"]
check("switching never extends a session's end", _exp(sw["token"]) <= _exp(ta_dev2["token"]), (_exp(sw["token"]), _exp(ta_dev2["token"])))
check("switched without signing in again; separate data", sw["profile"]["tenant"]["id"] == tb2 and "*" in sw["profile"]["permissions"]
      and call("GET", "/products?status=all", **TB2)["items"] == [] and not any(c["name"] == f"Support cat {suffix}" for c in call("GET", "/categories", **TB2)))
call("POST", "/auth/switch-business", {"tenant_id": home_t}, **TB2, expect=403)
check("never into another tenant", True)
roles_b2 = {r["name"]: r["id"] for r in call("GET", "/roles", **TB2)}
roles_b1 = {r["name"]: r["id"] for r in call("GET", "/roles", **TA)}
b2_branch = sw["profile"]["branches"][0]["id"]
ca_mail = f"clerka{suffix.lower()}@sshop.test"
ca = call("POST", "/users", {"name": "Clerk A", "email": ca_mail, "pin": "5678", "role_id": roles_b1["Salesperson"], "all_branches": True, "branch_ids": []}, **TA)
lk = call("GET", "/users/linkable", **TB2)["items"]
check("people of the tenant's other businesses can be added (never the platform owner)", any(x["id"] == ca["id"] for x in lk) and not any(x["email"] == EMAIL for x in lk))
call("POST", "/users/link", {"user_id": login["profile"]["user"]["id"], "role_id": roles_b2["Salesperson"], "all_branches": True}, **TB2, expect=400)
call("POST", "/users/link", {"user_id": ca["id"], "role_id": roles_b2["Salesperson"], "all_branches": False, "branch_ids": [b2_branch]}, **TB2)
ca_login = call("POST", "/auth/login", {"email": ca_mail, "pin": "5678"})
check("one sign-in lists both businesses", len(ca_login["profile"]["businesses"]) == 2)
ca2 = call("POST", "/auth/switch-business", {"tenant_id": tb2}, token=ca_login["token"], branch="none")
check("the other business's role and branches apply", ca2["profile"]["user"]["role"] == "Salesperson" and [b["id"] for b in ca2["profile"]["branches"]] == [b2_branch]
      and ca2["profile"]["linked_from"] == tq["business_name"], ca2["profile"]["user"])
check("listed as linked in that business", any(u.get("linked_from") == tq["business_name"] for u in call("GET", "/users", **TB2)))
call("POST", "/auth/change-pin", {"current_pin": "5678", "new_pin": "8765"}, token=ca2["token"], branch=b2_branch)
check("one PIN for every business", bool(call("POST", "/auth/login", {"email": ca_mail, "pin": "8765"})["token"]))
call("PUT", f"/users/{ca['id']}", {"name": "Clerk A", "email": ca_mail, "role_id": roles_b1["Salesperson"], "all_branches": True, "branch_ids": [], "is_active": False}, **TA)
call("GET", "/auth/me", token=ca2["token"], branch=b2_branch, expect=401)
check("deactivating the person ends their access in every business", True)
# 70 — tenant-wide status
call("POST", f"/platform/accounts/{tacc['id']}/status", {"status": "deactivated", "reason": "Contract ended"})
tdet = call("GET", f"/platform/accounts/{tacc['id']}")
check("deactivating a tenant deactivates every business", tdet["account"]["status"] == "deactivated" and all(b["status"] == "deactivated" for b in tdet["businesses"]))
call("GET", "/auth/me", **TA, expect=401)
call("POST", f"/platform/accounts/{tacc['id']}/status", {"status": "active", "reason": "Renewed"})
home_acc = call("GET", "/platform/accounts")["home_account_id"]
call("POST", f"/platform/accounts/{home_acc}/status", {"status": "deactivated", "reason": "Should be refused"}, expect=422)
check("platform-owned tenant protected", True)
# 73 — tenant activity
act_t = call("GET", f"/platform/activity?account_id={tacc['id']}&activity=support&period=today")
check("tenant activity: support sessions, only this tenant", act_t["totals"]["support"] >= 4
      and all(x["business"] in (tq["business_name"], f"Tenant Co Two {suffix}") for x in act_t["items"]), act_t["totals"])

step("Roadmap 83: Quick Login PIN on trusted devices")
qp_roles = {r["name"]: r["id"] for r in call("GET", "/roles")}
qp_mail = f"quick{suffix.lower()}@sshop.test"
qp_user = call("POST", "/users", {"name": f"Quick {suffix}", "email": qp_mail, "pin": "4321", "role_id": qp_roles["Manager"], "all_branches": True, "branch_ids": []})["id"]
QF = {"token": call("POST", "/auth/login", {"email": qp_mail, "pin": "4321"})["token"], "branch": BRANCH}
st = call("GET", "/auth/quick-pin", **QF)
check("available, not set yet, 4–6 digits", st["available"] and not st["enabled"] and st["min_length"] == 4 and st["devices"] == [], st)
call("PUT", "/auth/quick-pin", {"current_pin": "wrong", "quick_pin": "2580"}, **QF, expect=400)
call("PUT", "/auth/quick-pin", {"current_pin": "4321", "quick_pin": "1234"}, **QF, expect=400)
call("PUT", "/auth/quick-pin", {"current_pin": "4321", "quick_pin": "25801"[:3]}, **QF, expect=400)
check("needs the full PIN; weak, short or non-digit Quick PINs refused", True)
dev = call("PUT", "/auth/quick-pin", {"current_pin": "4321", "quick_pin": "2580", "device_name": "Till phone"}, **QF)
check("Quick PIN saved; this device trusted with a secret shown once", len(dev["device_token"]) >= 40 and not has_price_value(dev, 2580) and not mentions_word(dev, 2580))
r = call("POST", "/auth/quick-login", {"device_token": dev["device_token"], "pin": "2581"}, token="none", branch="none", expect=400)
check("wrong Quick PIN refused", r["error"]["message"] == "Wrong Quick PIN", r)
ql = call("POST", "/auth/quick-login", {"device_token": dev["device_token"], "pin": "2580"}, token="none", branch="none")
QQ = {"token": ql["token"], "branch": BRANCH}
check("Quick sign-in on the trusted device; the session is marked", ql["profile"]["quick"] is True and call("GET", "/auth/me", **QQ)["quick"] is True
      and call("GET", "/auth/me", **QF)["quick"] is False)
call("GET", "/sales?period=today", **QQ)
for m_, p_, b_ in [("POST", "/auth/change-pin", {"current_pin": "4321", "new_pin": "5678"}), ("PUT", "/auth/quick-pin", {"current_pin": "4321", "quick_pin": "3690"}),
                   ("POST", "/roles", {"name": "Sneaky", "permissions": ["sales.view"]}), ("PUT", "/security/quick-pin", {"enabled": False, "role_ids": []})]:
    r = call(m_, p_, b_, **QQ, expect=422)
    check(f"Quick session cannot {p_}", r["error"]["title"] == "Full sign-in needed", r)
r = call("POST", "/auth/quick-login", {"device_token": "not-a-device", "pin": "2580"}, token="none", branch="none", expect=422)
check("an untrusted device always needs the full sign-in", r["error"]["title"] == "Full sign-in needed")
audit_q = call("GET", "/audit?period=today&limit=300&module=auth")["items"]
check("Quick PIN events audited, never the PIN", any(a["action"] == "quick_pin_enabled" for a in audit_q) and not mentions_word(audit_q, 2580))
# Administrators reset (never see) it; a full PIN reset ends trusted devices too
call("POST", f"/users/{qp_user}/quick-pin/reset", {}, **QQ, expect=422)
call("POST", f"/users/{qp_user}/quick-pin/reset", {})
call("POST", "/auth/quick-login", {"device_token": dev["device_token"], "pin": "2580"}, token="none", branch="none", expect=422)
check("administrator reset: the device needs the full sign-in", True)
QF = {"token": call("POST", "/auth/login", {"email": qp_mail, "pin": "4321"})["token"], "branch": BRANCH}
dev2 = call("PUT", "/auth/quick-pin", {"current_pin": "4321", "quick_pin": "2580"}, **QF)
time.sleep(1.1)  # sessions are compared by the second
call("POST", f"/users/{qp_user}/reset-pin", {"pin": "8642"})
call("POST", "/auth/quick-login", {"device_token": dev2["device_token"], "pin": "2580"}, token="none", branch="none", expect=422)
call("GET", "/auth/me", **QF, expect=401)
check("full PIN reset ends trusted devices and older sessions", True)
# Lock after repeated wrong PINs
QF = {"token": call("POST", "/auth/login", {"email": qp_mail, "pin": "8642"})["token"], "branch": BRANCH}
dev3 = call("PUT", "/auth/quick-pin", {"current_pin": "8642", "quick_pin": "3691"}, **QF)
for _ in range(5):
    call("POST", "/auth/quick-login", {"device_token": dev3["device_token"], "pin": "0000"}, token="none", branch="none", expect=400)
call("POST", "/auth/quick-login", {"device_token": dev3["device_token"], "pin": "3691"}, token="none", branch="none", expect=403)
check("five wrong Quick PINs lock it (even the right one) for a while", True)
# Business rule: off revokes every trusted device of the business
call("PUT", "/security/quick-pin", {"enabled": False, "role_ids": []})
r = call("PUT", "/auth/quick-pin", {"current_pin": "8642", "quick_pin": "4826"}, **QF, expect=422)
check("business switched Quick PIN off: cannot be set", r["error"]["title"] == "Quick PIN unavailable", r)
check("…and trusted devices were revoked", call("GET", "/auth/quick-pin", **QF)["devices"] == [])
call("PUT", "/security/quick-pin", {"enabled": True, "role_ids": [str(uuid.uuid4())]}, expect=400)
call("PUT", "/security/quick-pin", {"enabled": True, "role_ids": []})
call("PUT", "/security/quick-pin", {"enabled": True, "role_ids": []}, **QF, expect=403)
check("only administrators set the business rule", True)
# Platform rules
ps = call("GET", "/platform/security")
check("platform rules readable by the platform owner", ps["quick_pin_enabled"] and ps["quick_pin_min_length"] == 4)
call("PUT", "/platform/security", {**ps, "quick_pin_min_length": 7}, expect=400)
call("GET", "/platform/security", **QF, expect=403)
call("PUT", "/platform/security", {**ps, "quick_pin_min_length": 5})
r = call("PUT", "/auth/quick-pin", {"current_pin": "8642", "quick_pin": "4826"}, **QF, expect=400)
check("platform minimum length applies", "5–6" in r["error"]["message"], r)
call("PUT", "/platform/security", ps)

step("Roadmap 132: Face ID & biometric sign-in (passkeys)")
# A software authenticator (P-256 / ES256, "none" attestation) stands in for Face ID, a fingerprint or Windows Hello: it
# answers the server's challenges exactly as a phone would, so every check below runs the real WebAuthn verification.
_P = 2**256 - 2**224 + 2**192 + 2**96 - 1
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296, 0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)
def _ec_add(a, b):
    if a is None: return b
    if b is None: return a
    if a[0] == b[0] and (a[1] + b[1]) % _P == 0: return None
    lam = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, _P) if a == b else (b[1] - a[1]) * pow(b[0] - a[0], -1, _P)
    x = (lam * lam - a[0] - b[0]) % _P
    return (x, (lam * (a[0] - x) - a[1]) % _P)
def _ec_mul(k, pt):
    out = None
    while k:
        if k & 1: out = _ec_add(out, pt)
        pt, k = _ec_add(pt, pt), k >> 1
    return out
def _der_int(v):
    b = v.to_bytes(32, "big").lstrip(b"\0") or b"\0"
    if b[0] & 0x80: b = b"\0" + b
    return b"\x02" + bytes([len(b)]) + b
def _es256(d, msg):
    z = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    while True:
        k = int.from_bytes(os.urandom(32), "big") % _N
        if not k: continue
        r = _ec_mul(k, _G)[0] % _N
        s = pow(k, -1, _N) * (z + r * d) % _N
        if r and s:
            body = _der_int(r) + _der_int(s)
            return b"\x30" + bytes([len(body)]) + body
def _cbor(v):
    def head(major, n):
        if n < 24: return bytes([major << 5 | n])
        if n < 256: return bytes([major << 5 | 24, n])
        return bytes([major << 5 | 25]) + n.to_bytes(2, "big")
    if isinstance(v, int): return head(0, v) if v >= 0 else head(1, -1 - v)
    if isinstance(v, bytes): return head(2, len(v)) + v
    if isinstance(v, str): return head(3, len(v.encode())) + v.encode()
    if isinstance(v, dict): return head(5, len(v)) + b"".join(_cbor(k) + _cbor(x) for k, x in v.items())
    raise TypeError(v)
def _b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def _unb64u(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
class Authenticator:
    def __init__(self):
        self.d = int.from_bytes(os.urandom(32), "big") % (_N - 1) + 1
        self.q = _ec_mul(self.d, _G)
        self.cred = os.urandom(16)
        self.count = 0
    def _client(self, kind, challenge, origin=None):
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin or BASE, "crossOrigin": False}, separators=(",", ":")).encode()
    def create(self, options, origin=None, rp="localhost"):
        pk = options["publicKey"]
        cose = {1: 2, 3: -7, -1: 1, -2: self.q[0].to_bytes(32, "big"), -3: self.q[1].to_bytes(32, "big")}
        auth = hashlib.sha256(rp.encode()).digest() + bytes([0x45]) + self.count.to_bytes(4, "big") + b"\0" * 16 + len(self.cred).to_bytes(2, "big") + self.cred + _cbor(cose)
        cd = self._client("webauthn.create", pk["challenge"], origin)
        return {"id": _b64u(self.cred), "rawId": _b64u(self.cred), "type": "public-key", "extensions": {},
                "response": {"attestationObject": _b64u(_cbor({"fmt": "none", "attStmt": {}, "authData": auth})), "clientDataJSON": _b64u(cd)}}
    def get(self, options, uv=True, counter=None, key=None, origin=None, handle=None):
        pk = options["publicKey"]
        self.count = self.count + 1 if counter is None else counter
        auth = hashlib.sha256(b"localhost").digest() + bytes([0x05 if uv else 0x01]) + self.count.to_bytes(4, "big")
        cd = self._client("webauthn.get", pk["challenge"], origin)
        sig = _es256(key or self.d, auth + hashlib.sha256(cd).digest())
        return {"id": _b64u(self.cred), "rawId": _b64u(self.cred), "type": "public-key", "extensions": {},
                "response": {"authenticatorData": _b64u(auth), "clientDataJSON": _b64u(cd), "signature": _b64u(sig), "userHandle": handle}}

pk_mail = f"bio{suffix.lower()}@sshop.test"
pk_user = call("POST", "/users", {"name": f"Bio {suffix}", "email": pk_mail, "pin": "4321", "role_id": qp_roles["Manager"], "all_branches": True, "branch_ids": []})["id"]
PF = {"token": call("POST", "/auth/login", {"email": pk_mail, "pin": "4321"})["token"], "branch": BRANCH}
st = call("GET", "/auth/passkeys", **PF)
check("roadmap 132: available, off until the person sets it up, on S'Shop's own domain", st["available"] and not st["enabled"] and st["passkeys"] == [] and st["rp_id"] == "localhost", st)
call("POST", "/auth/passkeys/register/start", {"current_pin": "wrong"}, **PF, expect=400)
check("setting up needs the full PIN re-entered", True)
rs = call("POST", "/auth/passkeys/register/start", {"current_pin": "4321"}, **PF)
opt = rs["options"]["publicKey"]
check("the device is asked for user verification (Face ID / fingerprint / screen lock) on S'Shop's domain",
      opt["rp"]["id"] == "localhost" and opt["authenticatorSelection"]["userVerification"] == "required" and len(_unb64u(opt["challenge"])) >= 16, opt)
phone = Authenticator()
r = call("POST", "/auth/passkeys/register/finish", {"challenge_id": rs["challenge_id"], "credential": phone.create(rs["options"], origin="https://evil.example")}, **PF, expect=400)
check("an answer from another website is refused", "could not be set up" in r["error"]["message"], r)
r = call("POST", "/auth/passkeys/register/finish", {"challenge_id": rs["challenge_id"], "credential": phone.create(rs["options"])}, **PF, expect=422)
check("challenges are single use (even after a refused answer)", r["error"]["title"] == "Request expired", r)
rs = call("POST", "/auth/passkeys/register/start", {"current_pin": "4321"}, **PF)
r = call("POST", "/auth/passkeys/register/finish", {"challenge_id": rs["challenge_id"], "credential": phone.create(rs["options"], rp="evil.example")}, **PF, expect=400)
check("a passkey made for another domain (RP ID) is refused", True)
rs = call("POST", "/auth/passkeys/register/start", {"current_pin": "4321"}, **PF)
reg = call("POST", "/auth/passkeys/register/finish", {"challenge_id": rs["challenge_id"], "credential": phone.create(rs["options"]), "device_name": "Bio phone"}, **PF)
check("this device is set up (only a public key is kept)", reg["credential_id"] == _b64u(phone.cred), reg)
st = call("GET", "/auth/passkeys", **PF)
check("Face ID & biometric login on, the device listed", st["enabled"] and [x["name"] for x in st["passkeys"]] == ["Bio phone"], st)
rs = call("POST", "/auth/passkeys/register/start", {"current_pin": "4321"}, **PF)
check("a device already set up is not added twice", any(c["id"] == _b64u(phone.cred) for c in rs["options"]["publicKey"].get("excludeCredentials") or []), rs["options"]["publicKey"].get("excludeCredentials"))
# Sign-in
r = call("POST", "/auth/passkey/login/start", {"credential_id": _b64u(os.urandom(16))}, token="none", branch="none", expect=422)
check("an unknown device always needs the full sign-in (nobody's email is asked or revealed)", r["error"]["title"] == "Full sign-in needed" and "@" not in json.dumps(r), r)
ls = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none")
check("sign-in challenge asks for user verification and only this device's passkey",
      ls["options"]["publicKey"]["userVerification"] == "required" and [c["id"] for c in ls["options"]["publicKey"]["allowCredentials"]] == [reg["credential_id"]], ls["options"])
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ls["challenge_id"], "credential": phone.get(ls["options"], uv=False)}, token="none", branch="none", expect=400)
check("no Face ID / fingerprint check (presence only): refused", "biometric check failed" in r["error"]["message"], r)
ls = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none")
other = int.from_bytes(os.urandom(32), "big") % (_N - 1) + 1
call("POST", "/auth/passkey/login/finish", {"challenge_id": ls["challenge_id"], "credential": phone.get(ls["options"], key=other)}, token="none", branch="none", expect=400)
check("a signature from any other key is refused", True)
ls = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none")
call("POST", "/auth/passkey/login/finish", {"challenge_id": ls["challenge_id"], "credential": phone.get(ls["options"], origin="https://evil.example")}, token="none", branch="none", expect=400)
check("a sign-in answered for another website is refused", True)
ls = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none")
answer = phone.get(ls["options"], counter=10)
pl = call("POST", "/auth/passkey/login/finish", {"challenge_id": ls["challenge_id"], "credential": answer}, token="none", branch="none")
PQ = {"token": pl["token"], "branch": BRANCH}
check("signed in with Face ID / biometrics; the session is a limited (quick) one", pl["profile"]["quick"] is True and call("GET", "/auth/me", **PQ)["quick"] is True)
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ls["challenge_id"], "credential": answer}, token="none", branch="none", expect=422)
check("a recorded answer cannot be replayed", r["error"]["title"] == "Request expired", r)
ls = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none")
call("POST", "/auth/passkey/login/finish", {"challenge_id": ls["challenge_id"], "credential": phone.get(ls["options"], counter=3)}, token="none", branch="none", expect=400)
check("a cloned passkey (signature counter going back) is refused", True)
for m_, p_, b_ in [("POST", "/auth/change-pin", {"current_pin": "4321", "new_pin": "5678"}), ("POST", "/auth/passkeys/register/start", {"current_pin": "4321"}),
                   ("POST", "/roles", {"name": "Sneaky", "permissions": ["sales.view"]})]:
    r = call(m_, p_, b_, **PQ, expect=422)
    check(f"biometric session cannot {p_} without the full PIN", r["error"]["title"] == "Full sign-in needed", r)
PQ = {"token": call("POST", "/auth/step-up", {"pin": "4321"}, **PQ)["token"], "branch": BRANCH}
check("re-entering the full PIN makes it a full session", call("GET", "/auth/me", **PQ)["quick"] is False)
audit_p = call("GET", "/audit?period=today&limit=300&module=auth")["items"]
check("set-up and sign-ins audited (method passkey), failures too",
      any(a["action"] == "passkey_added" for a in audit_p) and any(a["action"] == "login" and (a.get("after") or {}).get("method") == "passkey" for a in audit_p)
      and any(a["action"] == "passkey_login_failed" for a in audit_p), [a["action"] for a in audit_p[:20]])
# Roadmap 155: the device offers its own passkey (nothing remembered in the browser: Safari and the iPhone home-screen
# app do not share storage). The person comes from the signed answer, which must match the stored key.
sup = call("GET", "/auth/passkey/support", token="none", branch="none")
check("roadmap 155: the sign-in page learns whether passkeys are on and where, nothing about anyone", sup == {"enabled": True, "rp_id": "localhost"}, sup)
handle = call("GET", "/auth/passkeys", **PQ)["user_handle"]
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
check("sign-in with no remembered device: no passkey named, user verification required", ds["discoverable"] is True and not ds["options"]["publicKey"].get("allowCredentials") and ds["options"]["publicKey"]["userVerification"] == "required", ds["options"])
dl = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": phone.get(ds["options"], counter=20, handle=handle)}, token="none", branch="none")
check("signed in by the passkey the device offered, as its owner, in a limited session", dl["profile"]["user"]["email"] == pk_mail and dl["profile"]["quick"] is True and dl["credential_id"] == reg["credential_id"], dl.get("credential_id"))
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": phone.get(ds["options"], counter=21, uv=False, handle=handle)}, token="none", branch="none", expect=400)
check("device-offered sign-in: no user verification, refused", "biometric check failed" in r["error"]["message"], r)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
answer = phone.get(ds["options"], counter=22, handle=handle)
call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": answer}, token="none", branch="none")
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": answer}, token="none", branch="none", expect=422)
check("device-offered sign-in: a recorded answer cannot be replayed", r["error"]["title"] == "Request expired", r)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": phone.get(ds["options"], origin="https://evil.example", counter=23, handle=handle)}, token="none", branch="none", expect=400)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": phone.get(ds["options"], key=other, counter=24, handle=handle)}, token="none", branch="none", expect=400)
check("device-offered sign-in: another website or another key, refused", True)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
other_person = call("GET", "/auth/passkeys", **QF)["user_handle"]
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": phone.get(ds["options"], counter=25, handle=other_person)}, token="none", branch="none", expect=422)
check("a passkey claiming another person is refused: the passkey and its owner must match", r["error"]["title"] == "Passkey not recognised" and "@" not in json.dumps(r), r)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
stranger = Authenticator()
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": stranger.get(ds["options"], handle=handle)}, token="none", branch="none", expect=422)
check("a passkey S'Shop does not know is reported as such", r["error"]["title"] == "Passkey not recognised", r)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": {**phone.get(ds["options"], counter=26), "response": {**phone.get(ds["options"], counter=26)["response"], "userHandle": None}}}, token="none", branch="none", expect=422)
check("an answer naming nobody is refused", r["error"]["title"] == "Passkey not recognised", r)
for tok_, what_ in ((dl["token"], "a biometric session"),):
    r = call("DELETE", f"/auth/passkeys/{reg['id']}", token=tok_, branch=BRANCH, expect=422)
    check(f"{what_} cannot remove a device", r["error"]["title"] == "Full sign-in needed", r)
    r = call("POST", "/auth/passkeys/disable", token=tok_, branch=BRANCH, expect=422)
    check(f"{what_} cannot switch biometric sign-in off", r["error"]["title"] == "Full sign-in needed" and call("GET", "/auth/passkeys", **PQ)["enabled"] is True, r)
second = Authenticator()
rs = call("POST", "/auth/passkeys/register/start", {"current_pin": "4321"}, **PQ)
reg_two = call("POST", "/auth/passkeys/register/finish", {"challenge_id": rs["challenge_id"], "credential": second.create(rs["options"]), "device_name": "Bio tablet"}, **PQ)
check("several passkeys for one person", len(call("GET", "/auth/passkeys", **PQ)["passkeys"]) == 2)
call("DELETE", f"/auth/passkeys/{reg_two['id']}", **PQ)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": second.get(ds["options"], handle=handle)}, token="none", branch="none", expect=422)
check("a removed passkey is refused, even offered by the device", r["error"]["title"] == "Passkey not recognised", r)
ls = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none")
call("POST", "/auth/passkey/login/finish", {"challenge_id": ls["challenge_id"], "credential": phone.get(ls["options"], counter=30)}, token="none", branch="none")
check("removing one device leaves the others working", True)
# Tenant isolation: nobody else can remove (or see) this person's devices
r = call("DELETE", f"/auth/passkeys/{reg['id']}", **QF, expect=404)
check("another person cannot remove someone's device", True)
check("…or see it", call("GET", "/auth/passkeys", **QF)["passkeys"] == [])
# Business and platform rules
call("PUT", "/security/quick-pin", {"enabled": True, "role_ids": [], "passkeys": False})
r = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none", expect=422)
check("business switched biometric sign-in off: refused at sign-in", r["error"]["title"] == "Face ID & biometrics unavailable", r)
ds = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none")
r = call("POST", "/auth/passkey/login/finish", {"challenge_id": ds["challenge_id"], "credential": phone.get(ds["options"], counter=31, handle=handle)}, token="none", branch="none", expect=422)
check("…also when the device offers the passkey itself", r["error"]["title"] == "Face ID & biometrics unavailable", r)
check("…and in the person's preferences", call("GET", "/auth/passkeys", **PQ)["available"] is False)
call("PUT", "/security/quick-pin", {"enabled": True, "role_ids": []})
check("business rule defaults to on", call("GET", "/security/quick-pin")["policy"]["passkeys"] is True)
ps = call("GET", "/platform/security")
call("PUT", "/platform/security", {**ps, "passkeys_enabled": False})
r = call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none", expect=422)
check("platform switched it off: refused", "switched off on S'Shop" in r["error"]["message"], r)
r = call("POST", "/auth/passkey/login/start", {}, token="none", branch="none", expect=422)
check("…and no device-offered sign-in either, and the page knows", "switched off on S'Shop" in r["error"]["message"] and call("GET", "/auth/passkey/support", token="none", branch="none")["enabled"] is False, r)
call("PUT", "/platform/security", ps)
# Removing the device ends it; a full PIN change ends every device
call("DELETE", f"/auth/passkeys/{reg['id']}", **PQ)
call("POST", "/auth/passkey/login/start", {"credential_id": reg["credential_id"]}, token="none", branch="none", expect=422)
check("a removed device needs the full sign-in", call("GET", "/auth/passkeys", **PQ)["enabled"] is False)
laptop = Authenticator()
rs = call("POST", "/auth/passkeys/register/start", {"current_pin": "4321"}, **PQ)
reg2 = call("POST", "/auth/passkeys/register/finish", {"challenge_id": rs["challenge_id"], "credential": laptop.create(rs["options"])}, **PQ)
call("POST", "/auth/change-pin", {"current_pin": "4321", "new_pin": "9753"}, **PQ)
r = call("POST", "/auth/passkey/login/start", {"credential_id": reg2["credential_id"]}, token="none", branch="none", expect=422)
check("changing the full PIN ends every biometric device", r["error"]["title"] == "Full sign-in needed", r)
check("the Quick PIN is independent (still available to set up)", call("GET", "/auth/quick-pin", token=call("POST", "/auth/login", {"email": pk_mail, "pin": "9753"})["token"], branch=BRANCH)["available"])

step("Roadmap 133–137: seven-digit item barcodes, labels, concealment and scan-to-clear")
bc_roles = {r["name"]: r["id"] for r in call("GET", "/roles")}
heritage = call("POST", "/products", {"name": f"Heritage Automatic {suffix}", "marked_price": 5000, "cost_price": 3000, "track_items": True})["result"]["id"]
plain = call("POST", "/products", {"name": f"Plain Tee {suffix}", "marked_price": 300, "cost_price": 100})["result"]["id"]
g = call("POST", "/barcodes/generate", {"product_id": heritage, "quantity": 3})
H = g["codes"]
check("roadmap 133: one seven-digit code per unit (1000000–9999999), all different", len(H) == 3 and len(set(H)) == 3
      and all(len(c) == 7 and c.isdigit() and c[0] != "0" for c in H), H)
check("label carries the business name (never the branch) and the product", g["label"]["product"] == f"Heritage Automatic {suffix}" and g["label"]["business"] == call("GET", "/auth/me")["tenant"]["name"], g["label"])
r = call("POST", "/barcodes/generate", {"product_id": plain, "quantity": 2}, expect=422)
check("a shared-barcode product gets no item barcodes", "shared barcode" in r["error"]["message"], r)
call("POST", "/barcodes/generate", {"product_id": heritage, "quantity": 0}, expect=400)
call("POST", "/barcodes/generate", {"product_id": heritage, "quantity": 501}, expect=400)
check("1–500 codes at a time", True)
batch = call("POST", "/barcodes/generate", {"product_id": heritage, "quantity": 40})["codes"]
nums = sorted(int(c) for c in batch)
check("codes are random, not sequential", sum(1 for a_, b_ in zip(nums, nums[1:]) if b_ - a_ == 1) <= 1 and nums[-1] - nums[0] > 100000, nums[:5])
# Receiving: printing a label is not attaching it
r = call("POST", "/stock/receive", {"product_id": heritage, "quantity": 3, "barcodes": H}, expect=422)
check("roadmap 135: generated labels must be confirmed attached before receiving", "attached" in r["error"]["message"], r)
s_ = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**s_, "stock": {**s_["stock"], "require_label_verification": True}})
r = call("POST", "/stock/receive", {"product_id": heritage, "quantity": 3, "barcodes": H, "labels_attached": True}, expect=422)
check("…and verified by scanning when the business requires it", "verify" in r["error"]["message"], r)
rh = call("POST", "/stock/receive", {"product_id": heritage, "quantity": 3, "barcodes": H, "labels_attached": True, "labels_verified": True})
call("PUT", "/settings", s_)
check("received: three units, each with its own barcode", rh["result"]["on_hand"] == 3, rh)
# Never reused, never another business's or product's
other_p = call("POST", "/products", {"name": f"Pilot Chrono {suffix}", "marked_price": 8000, "track_items": True})["result"]["id"]
r = call("POST", "/stock/receive", {"product_id": other_p, "quantity": 1, "barcodes": [H[0]]}, expect=422)
check("roadmap 133: a code already on an item is never given to another", "already" in r["error"]["message"].lower() or "used" in r["error"]["message"], r)
r = call("POST", "/stock/receive", {"product_id": other_p, "quantity": 1, "barcodes": [batch[0]], "labels_attached": True}, expect=422)
check("a code generated for another product is refused", "another product" in r["error"]["message"], r)
call("PUT", "/settings", {**s_, "stock": {**s_["stock"], "manual_barcode_entry": False}})
r = call("POST", "/stock/receive", {"product_id": other_p, "quantity": 1, "barcodes": [f"PC{suffix}01"], "barcode_sources": ["manual"]}, expect=422)
check("roadmap 137: with typing off for receiving, a typed barcode is refused", r["error"]["title"] == "Scan required", r)
call("POST", "/stock/receive", {"product_id": other_p, "quantity": 1, "barcodes": [f"PC{suffix}01"], "barcode_sources": ["scanner"]})
check("…a scanned one is accepted", call("GET", f"/stock/items?product_id={other_p}&status=in_stock")["total"] == 1)
call("PUT", "/settings", s_)
# Concealment
items_h = call("GET", f"/stock/items?product_id={heritage}&status=in_stock")["items"]
check("roadmap 136: item barcodes are masked in stock lists (****047)", sorted(i["barcode"] for i in items_h) == sorted(mask(c) for c in H) and all(i["barcode"].startswith("****") for i in items_h), [i["barcode"] for i in items_h])
look_h = call("GET", f"/products/lookup?code={H[0]}")
check("a scan resolves the item, shown masked", look_h["stock_item"]["barcode"] == mask(H[0]) and look_h["product"]["id"] == heritage, look_h["stock_item"])
mv_h = [m for m in call("GET", f"/stock/movements?period=today&product_id={heritage}&limit=20")["items"]]
check("movements show masked barcodes", mv_h and all((m["barcode"] or "").startswith("****") for m in mv_h), [m["barcode"] for m in mv_h])
inv = call("GET", "/reports/barcode_inventory?period=today")
check("reports and exports show masked barcodes", not any(c in json.dumps(inv) for c in H), "full code in report")
aud_r = [a for a in call("GET", "/audit?period=today&limit=50&module=stock")["items"] if a["action"] == "receive" and a["entity_id"] == heritage]
check("the receipt's audit entry holds masked barcodes", aud_r and not any(c in json.dumps(aud_r) for c in H), "full code in audit")
# Reveal / print need their permissions
sp_mail = f"tillbc{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"Till BC {suffix}", "email": sp_mail, "pin": "4321", "role_id": bc_roles["Salesperson"], "all_branches": True, "branch_ids": []})
SP = {"token": call("POST", "/auth/login", {"email": sp_mail, "pin": "4321"})["token"], "branch": BRANCH}
item0 = next(i for i in items_h if i["barcode"] == mask(H[0]))["id"]
call("POST", "/barcodes/reveal", {"stock_item_id": item0}, **SP, expect=403)
call("POST", "/barcodes/labels", {"stock_item_ids": [item0]}, **SP, expect=403)
call("POST", "/barcodes/generate", {"product_id": heritage, "quantity": 1}, **SP, expect=403)
check("sales agents cannot reveal, print or generate item barcodes", True)
check("an authorised reveal returns the full code", call("POST", "/barcodes/reveal", {"stock_item_id": item0})["code"] == H[0])
lab = call("POST", "/barcodes/labels", {"product_id": heritage, "branch_id": BRANCH})
check("reprinting returns the full codes for the printer only", sorted(l_["code"] for l_ in lab["labels"]) == sorted(H) and lab["business"], lab)
acts = [a["action"] for a in call("GET", "/audit?period=today&limit=100&module=barcodes")["items"]]
check("generation, printing and reveals are audited", {"generated", "labels_reprinted", "revealed"} <= set(acts), acts)
# Scan-to-clear at the till
def sell_h(code, source, expect=200, token=None, branch=None):
    return call("POST", "/sales", {"items": [{"product_id": heritage, "quantity": 1, "unit_price": 5000, "barcode": code, "scan_source": source}],
                                   "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=expect, token=token, branch=branch)
check("roadmap 137: typing barcodes at the till is off by default", call("GET", "/settings")["settings"]["sales"]["manual_barcode_entry"] is False)
r = sell_h(H[0], "manual", expect=422)
check("a typed barcode cannot clear an item", r["error"]["title"] == "Scan required", r)
r = call("POST", "/sales", {"items": [{"product_id": heritage, "quantity": 1, "unit_price": 5000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("nor can choosing the product and a quantity", r["error"]["title"] == "Scan required", r)
sale_h = sell_h(H[0], "scanner")["sale"]
det_h = call("GET", f"/sales/{sale_h['id']}")
line_h = det_h["items"][0]
check("a scanned item is cleared; the sale shows it masked", line_h["barcode"] == mask(H[0]) and line_h["tracked"] is True, line_h)
r = sell_h(H[0], "scanner", expect=422)
check("a sold item can never be sold again", r["error"]["title"] == "Item already sold", r)
r = call("POST", "/sales", {"items": [{"product_id": heritage, "quantity": 1, "unit_price": 5000, "barcode": H[1], "scan_source": "camera"},
                                      {"product_id": heritage, "quantity": 1, "unit_price": 5000, "barcode": H[1], "scan_source": "camera"}],
                            "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("the same item twice in one sale is refused (masked in the message)", r["error"]["title"] == "Already in this sale" and H[1] not in r["error"]["message"], r)
r = sell_h(H[1], "scanner", expect=422, branch=b2)
check("an item from another branch is refused", r["error"]["title"] in ("Wrong branch", "Unknown barcode"), r)
call("PUT", "/settings", {**s_, "sales": {**s_["sales"], "manual_barcode_entry": True}})
r = sell_h(H[1], "manual", expect=422, token=SP["token"])
check("allowed typing still needs the till permission", r["error"]["title"] == "Scan required", r)
sell_h(H[1], "manual")
call("PUT", "/settings", s_)
check("an authorised person may type when the business allows it", True)
# Replace a damaged label: new code, old one retired forever
item2 = next(i for i in call("GET", f"/stock/items?product_id={heritage}&status=in_stock")["items"])["id"]
call("POST", "/barcodes/replace", {"stock_item_id": item2, "reason": ""}, expect=400)
rep_ = call("POST", "/barcodes/replace", {"stock_item_id": item2, "reason": "Label torn"})
check("roadmap 135: a replaced label gets a new seven-digit code", len(rep_["code"]) == 7 and rep_["code"] != H[2] and rep_["masked"] == mask(rep_["code"]))
r = sell_h(H[2], "scanner", expect=422)
check("the old label no longer sells the item", r["error"]["title"] in ("Unknown barcode", "Barcode mismatch"), r)
r = call("POST", "/stock/receive", {"product_id": heritage, "quantity": 1, "barcodes": [H[2]]}, expect=422)
check("…and the old code is never reused", "never reused" in r["error"]["message"], r)
tr_ = call("GET", f"/stock/barcode/{H[2]}")
check("tracing the old code still finds the item", len(tr_["items"]) == 1 and tr_["barcode"] == mask(H[2]), tr_)
check("the item's history opens from the list too", call("GET", f"/stock/items/{item2}/history")["items"][0]["id"] == item2)
# Roadmap 162: replacing is prepared, shown and saved as separate steps; printing never changes anything
unit162 = call("POST", "/barcodes/generate", {"product_id": heritage, "quantity": 1})["codes"][0]
call("POST", "/stock/receive", {"product_id": heritage, "quantity": 1, "barcodes": [unit162], "labels_attached": True})
item162 = call("GET", f"/stock/barcode/{unit162}")["items"][0]["id"]
def item_code(i):
    return call("POST", "/barcodes/reveal", {"stock_item_id": i})["code"]
def on_hand_162():
    return next(l for l in call("GET", f"/products/{heritage}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
code0 = item_code(item162)
stock0 = on_hand_162()
prep = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162})
check("roadmap 162: prepare shows the current barcode and a proposed one, unchanged on the item",
      prep["current"] == mask(code0) and prep["code"] != code0 and len(prep["code"]) == 7 and item_code(item162) == code0 and prep["approval_required"] is False, prep)
r = sell_h(prep["code"], "scanner", expect=422)
check("…the proposed code sells nothing yet", r["error"]["title"] in ("Unknown barcode", "Barcode mismatch"), r)
lab = call("POST", "/barcodes/labels", {"stock_item_ids": [item162]})
check("…reprinting gives the current code and changes nothing", [l_["code"] for l_ in lab["labels"]] == [code0] and item_code(item162) == code0, lab)
call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": " ", "code": prep["code"], "base_masked": prep["current"]}, expect=400)
check("…a replacement needs a reason", item_code(item162) == code0)
r = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Torn", "code": prep["code"], "base_masked": "****000"}, expect=422)
check("…refused if the barcode changed since it was opened", r["error"]["title"] == "Changed by someone else" and item_code(item162) == code0, r)
r = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Torn", "code": rep_["code"]}, expect=422)
check("…another item's barcode is refused (no duplicates)", r["error"]["title"] == "Barcode not available" and item_code(item162) == code0, r)
r = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Torn", "code": "1234567"}, expect=422)
check("…a code nobody issued is refused", r["error"]["title"] == "Barcode not available", r)
saved = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Torn", "code": prep["code"], "base_masked": prep["current"]})
check("…saving puts the code that was shown on the item", saved["status"] == "saved" and saved["code"] == prep["code"] and item_code(item162) == prep["code"], saved)
again = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Torn", "code": prep["code"], "base_masked": prep["current"]})
check("…saving twice changes nothing more", again.get("already_saved") is True and item_code(item162) == prep["code"], again)
check("…quantity unchanged", on_hand_162() == stock0)
tr_ = call("GET", f"/stock/barcode/{code0}")
check("…the old code still traces to the item", len(tr_["items"]) == 1 and tr_["items"][0]["id"] == item162, tr_)
r = sell_h(code0, "scanner", expect=422)
check("…and no longer sells it", r["error"]["title"] in ("Unknown barcode", "Barcode mismatch"), r)
check("…the new code scans to the item", call("GET", f"/stock/barcode/{prep['code']}")["items"][0]["id"] == item162)
# Cancelling leaves everything as it was and burns the proposed code
prep2 = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162})
call("POST", "/barcodes/replace/cancel", {"code": prep2["code"]})
check("roadmap 162: cancelling changes nothing on the item", item_code(item162) == prep["code"] and on_hand_162() == stock0)
r = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Torn", "code": prep2["code"]}, expect=422)
check("…and the cancelled code cannot be saved later", r["error"]["title"] == "Barcode not available", r)
r = call("POST", "/stock/receive", {"product_id": heritage, "quantity": 1, "barcodes": [prep2["code"]], "labels_attached": True, "labels_verified": True}, expect=422)
check("…or used on a new unit", "never reused" in r["error"]["message"], r)
first_ = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162}, repeat=True)
call("POST", "/barcodes/replace/cancel", {"code": first_["code"]})
prep3 = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162}, repeat=True)
check("…pressing Replace again at once gives a new code, not the cancelled one", prep3["code"] != first_["code"], prep3)
call("POST", "/barcodes/replace/cancel", {"code": prep3["code"]}, **SP, expect=403)
call("POST", "/barcodes/replace/cancel", {"code": prep3["code"]})
check("…someone without the permission cannot cancel it", True)
prep3b = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162})
call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162}, token=t2["token"], branch="none", expect=404)
call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Torn", "code": prep3b["code"]}, token=t2["token"], branch="none", expect=404)
r = call("POST", "/barcodes/replace/cancel", {"code": prep3b["code"]}, token=t2["token"], branch="none")
check("…another business cannot see, replace or cancel it", r["retired"] is False and item_code(item162) == prep["code"], r)
call("POST", "/barcodes/replace/cancel", {"code": prep3b["code"]})
# Approval required: nothing changes until the final approval
call("PUT", "/settings/workflows/barcode.replace", {"enabled": True, "levels": [{"approver_type": "admin"}]})
prep4 = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162})
check("roadmap 162: prepare says approval is needed", prep4["approval_required"] is True, prep4)
sent = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Unreadable", "code": prep4["code"], "base_masked": prep4["current"]})
check("…saving sends it for approval and the item keeps its barcode", sent["status"] == "pending" and "code" not in sent and item_code(item162) == prep["code"], sent)
same = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Unreadable", "code": prep4["code"], "base_masked": prep4["current"]})
check("…sending twice is one request", same["approval_id"] == sent["approval_id"], same)
r = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162}, expect=422)
check("…a second replacement waits for the first", r["error"]["title"] == "Waiting for approval", r)
r = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Other"}, expect=422)
check("…also without a prepared code", r["error"]["title"] == "Waiting for approval", r)
call("POST", "/barcodes/replace/cancel", {"code": prep4["code"]})
pending_req = next(a_ for a_ in call("GET", "/approvals?status=pending")["items"] if a_["id"] == sent["approval_id"])
check("…the request shows masked codes only", prep4["code"] not in str(pending_req) and prep4["masked"] in pending_req["summary"], pending_req)
check("…the old label still works while it waits", call("GET", f"/stock/barcode/{prep['code']}")["items"][0]["id"] == item162)
r = sell_h(prep4["code"], "scanner", expect=422)
check("…the proposed label does not", r["error"]["title"] in ("Unknown barcode", "Barcode mismatch"), r)
call("POST", f"/approvals/{sent['approval_id']}/reject", {"comments": "Label is fine"})
check("…rejected: the item keeps its barcode", item_code(item162) == prep["code"])
r = call("POST", "/stock/receive", {"product_id": heritage, "quantity": 1, "barcodes": [prep4["code"]], "labels_attached": True, "labels_verified": True}, expect=422)
check("…and the proposed code is retired", "never reused" in r["error"]["message"], r)
prep4b = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162})
sent = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Unreadable", "code": prep4b["code"], "base_masked": prep4b["current"]})
call("POST", f"/approvals/{sent['approval_id']}/withdraw", {"comments": ""})
r = call("POST", "/stock/receive", {"product_id": heritage, "quantity": 1, "barcodes": [prep4b["code"]], "labels_attached": True, "labels_verified": True}, expect=422)
check("…withdrawn: the same, and the item keeps its barcode", "never reused" in r["error"]["message"] and item_code(item162) == prep["code"], r)
prep5 = call("POST", "/barcodes/replace/prepare", {"stock_item_id": item162})
sent = call("POST", "/barcodes/replace", {"stock_item_id": item162, "reason": "Unreadable", "code": prep5["code"], "base_masked": prep5["current"]})
call("POST", f"/approvals/{sent['approval_id']}/approve", {"comments": ""})
check("…approved: the item gets the proposed code", item_code(item162) == prep5["code"] and on_hand_162() == stock0)
r = sell_h(prep["code"], "scanner", expect=422)
check("…and the barcode it had before stops working", r["error"]["title"] in ("Unknown barcode", "Barcode mismatch"), r)
check("…the earlier codes stay traceable", call("GET", f"/stock/barcode/{code0}")["items"][0]["id"] == item162 and call("GET", f"/stock/barcode/{prep['code']}")["items"][0]["id"] == item162)
call("PUT", "/settings/workflows/barcode.replace", {"enabled": False, "levels": [{"approver_type": "admin"}]})
# Stock from before individual tracking
shirt = call("POST", "/products", {"name": f"Silk Shirt {suffix}", "marked_price": 1200, "cost_price": 600})["result"]["id"]
call("POST", "/stock/receive", {"product_id": shirt, "quantity": 2})
call("PUT", f"/products/{shirt}", {"name": f"Silk Shirt {suffix}", "marked_price": 1200, "cost_price": 600, "track_items": True})
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": shirt, "barcodes": []}]}, expect=422)
check("roadmap 135: a stock take waits until stock from before tracking is labelled", r["error"]["title"] == "Label existing stock first", r)
le = call("POST", "/barcodes/label-existing", {"product_id": shirt, "branch_id": BRANCH})
check("existing stock gets one barcode per unit on hand (stock unchanged)", len(le["codes"]) == 2 and call("GET", f"/stock/items?product_id={shirt}&status=in_stock")["total"] == 2)
call("POST", "/barcodes/label-existing", {"product_id": shirt, "branch_id": BRANCH}, expect=422)
check("…only once", True)
call("PUT", f"/products/{shirt}", {"name": f"Silk Shirt {suffix}", "marked_price": 1200, "cost_price": 600, "track_items": False})
check("roadmap 170: switching back to one shared barcode keeps the stock; the units' labels stay on record as converted",
      call("GET", f"/stock/items?product_id={shirt}&status=in_stock")["total"] == 0 and call("GET", f"/stock/barcode/{le['codes'][0]}")["items"][0]["status"] == "converted")
# Platform capacity
cap = call("GET", "/platform/barcodes/capacity")
check("roadmap 133: platform capacity of the seven-digit namespace", cap["capacity"] == 9000000 and cap["used"] >= 46 and cap["remaining"] == cap["capacity"] - cap["used"], cap)
call("GET", "/platform/barcodes/capacity", **SP, expect=403)

step("Roadmap 87: automatic logout after inactivity")
sp_roles = {r["name"]: r["id"] for r in call("GET", "/roles")}
pol = call("GET", "/security/sessions")
check("session policy with the platform's limits", pol["platform"]["min_minutes"] == 1 and pol["mine"]["warning_seconds"] >= 10, pol)
call("PUT", "/security/sessions", {**pol["policy"], "idle_minutes": 0}, expect=400)
call("PUT", "/security/sessions", {**pol["policy"], "idle_minutes": pol["platform"]["max_minutes"] + 1}, expect=400)
call("PUT", "/security/sessions", {**pol["policy"], "role_minutes": [{"role_id": sp_roles["Salesperson"], "minutes": pol["policy"]["idle_minutes"] + 5}]}, expect=400)
call("PUT", "/security/sessions", {**pol["policy"], "warning_seconds": 5}, expect=400)
check("timeouts within S'Shop's limits; role timeouts only stricter", True)
call("PUT", "/security/sessions", {**pol["policy"], "role_minutes": [{"role_id": sp_roles["Salesperson"], "minutes": 1}]})
it_mail = f"idle{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"Idle {suffix}", "email": it_mail, "pin": "4321", "role_id": sp_roles["Salesperson"], "all_branches": True, "branch_ids": []})
il = call("POST", "/auth/login", {"email": it_mail, "pin": "4321"})
IT = {"token": il["token"], "branch": BRANCH}
check("a stricter role timeout applies (1 minute, 30-second warning)", il["profile"]["session"] == {"idle_seconds": 60, "warning_seconds": 30}, il["profile"]["session"])
check("the heartbeat extends the session and returns the limits", call("POST", "/auth/activity", {}, **IT)["idle_seconds"] == 60)
time.sleep(95)
r = call("GET", "/auth/me", **IT, activity=False, expect=401)
check("idle past the limit: the server ends the session", r["error"]["code"] == "session_expired" and "inactivity" in r["error"]["message"], r)
call("POST", "/auth/activity", {}, **IT, expect=401)
check("…and it cannot be revived by a late heartbeat", True)
check("expiry audited", any(a["action"] == "session_expired" for a in call("GET", "/audit?period=today&limit=300&module=auth")["items"]))
il2 = call("POST", "/auth/login", {"email": it_mail, "pin": "4321"})
IT2 = {"token": il2["token"], "branch": BRANCH}
time.sleep(40)
call("GET", "/notifications?limit=5", **IT2, activity=False)
call("GET", "/auth/me", **IT2, activity=False)
time.sleep(58)
r = call("GET", "/auth/me", **IT2, activity=False, expect=401)
check("background requests do not keep a session alive", r["error"]["code"] == "session_expired")
il3 = call("POST", "/auth/login", {"email": it_mail, "pin": "4321"})
IT3 = {"token": il3["token"], "branch": BRANCH}
call("POST", "/auth/logout", {}, **IT3)
r = call("GET", "/auth/me", **IT3, expect=401)
check("log out ends the session on the server (not reported as inactivity)", r["error"]["code"] == "unauthorized", r)
call("PUT", "/security/sessions", pol["policy"])

step("Roadmap 91: M-Pesa per business — accounts, verification, STK Push sales")
def mpesa_callback(cid, code, desc, amount=None, receipt=None):
    """Answers a prompt as Safaricom would: POST to the callback URL the server gave with the request."""
    meta = [] if code != 0 else [{"Name": "Amount", "Value": amount}, {"Name": "MpesaReceiptNumber", "Value": receipt},
                                 {"Name": "TransactionDate", "Value": 20261011101010}, {"Name": "PhoneNumber", "Value": 254712345678}]
    cb = {"Body": {"stkCallback": {"MerchantRequestID": "m-" + cid, "CheckoutRequestID": cid, "ResultCode": code, "ResultDesc": desc,
                                   **({"CallbackMetadata": {"Item": meta}} if meta else {})}}}
    url = STK[cid]["req"]["CallBackURL"]
    req = urllib.request.Request(BASE + url[url.index("/api/"):], data=json.dumps(cb).encode(), method="POST", headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req).status

if PS_PORT:
    pm = call("GET", "/mpesa/platform")
    check("platform M-Pesa (Railway variables): status without secrets", pm["configured"] is False and "public_url" in pm, pm)
    r = call("POST", "/mpesa/platform/test", {}, expect=422)
    check("platform test refused clearly when not configured", r["error"]["title"] == "Platform M-Pesa not in use", r)
    call("GET", "/mpesa/platform", **T2, expect=403)
    check("only the platform owner sees the platform's M-Pesa", True)
    acc0 = call("GET", "/mpesa/accounts")
    check("no account yet: STK Push not available", acc0["items"] == [] and not acc0["stk"]["available"], acc0["stk"])
    base_acc = {"name": "Main Till", "kind": "till", "shortcode": "174379", "till_number": "5123456", "environment": "sandbox",
                "consumer_key": DARAJA["key"], "consumer_secret": DARAJA["secret"], "passkey": "wrong-passkey", "all_branches": True}
    call("POST", "/mpesa/accounts", {**base_acc, "shortcode": "12ab"}, expect=400)
    call("POST", "/mpesa/accounts", {**base_acc, "kind": "till", "till_number": ""}, expect=400)
    call("POST", "/mpesa/accounts", {**base_acc, "passkey": ""}, expect=400)
    check("account details validated (digits, till number, credentials)", True)
    acc_id = call("POST", "/mpesa/accounts", base_acc)["id"]
    raw = json.dumps(call("GET", "/mpesa/accounts"), ensure_ascii=False)
    check("secrets never leave the server (key shown as its last 4 only)", DARAJA["secret"] not in raw and DARAJA["key"] not in raw
          and "wrong-passkey" not in raw and "••••1234" in raw)
    tc = call("POST", f"/mpesa/accounts/{acc_id}/test", {})
    check("test connection: Safaricom accepts the key and secret", tc["ok"], tc)
    tp = call("POST", f"/mpesa/accounts/{acc_id}/test-prompt", {"phone": "0712345678"})
    check("wrong passkey: refused, explained, and the error kept", not tp["ok"] and "Password" in tp["message"] and "passkey does not match" in tp["message"]
          and "Password" in (call("GET", "/mpesa/accounts")["items"][0]["last_error"] or ""), tp)
    r = call("PUT", f"/mpesa/accounts/{acc_id}/stk", {"enabled": True}, expect=422)
    check("STK Push stays off until verified", r["error"]["title"] == "Verify the account first", r)
    upd = call("PUT", f"/mpesa/accounts/{acc_id}", {**base_acc, "consumer_key": "", "consumer_secret": "", "passkey": DARAJA["passkey"]})
    check("a new passkey needs verification again", upd["needs_verification"])
    tp = call("POST", f"/mpesa/accounts/{acc_id}/test-prompt", {"phone": "254712345678"})
    check("test prompt accepted: account verified", tp["ok"] and call("GET", "/mpesa/accounts")["items"][0]["verified_at"], tp)
    call("PUT", f"/mpesa/accounts/{acc_id}/stk", {"enabled": True})
    me_now = call("GET", "/auth/me")
    check("STK Push on: the till offers it", me_now["integrations"]["mpesa_stk"] and me_now["integrations"]["mpesa_stk_branches"] is None)
    till_req = [v["req"] for v in STK.values()][-1]
    check("sandbox: Safaricom's test shortcode as a Paybill, never the business's own till; callback per account",
          till_req["TransactionType"] == "CustomerPayBillOnline" and till_req["BusinessShortCode"] == "174379" and till_req["PartyB"] == "174379"
          and f"/mpesa/a/{acc_id}/" in till_req["CallBackURL"], till_req)
    accs = call("GET", "/mpesa/accounts")["items"]
    check("checks shown apart: OAuth, request accepted, test payment", accs[0]["oauth_ok_at"] and accs[0]["verified_at"] and accs[0]["last_test_status"] == "pending", accs[0])
    # Production: the business's own Store number + Till number, as Buy Goods (a separate account, never auto-enabled).
    prod_acc = call("POST", "/mpesa/accounts", {**base_acc, "name": "Live Till", "shortcode": "7928587", "till_number": "4489262",
                                                 "environment": "production", "passkey": DARAJA["passkey"]})["id"]
    call("POST", f"/mpesa/accounts/{prod_acc}/test-prompt", {"phone": "0712345678"})
    live_req = [v["req"] for v in STK.values()][-1]
    check("production Buy Goods: Store number as shortcode, Till number as PartyB", live_req["TransactionType"] == "CustomerBuyGoodsOnline"
          and live_req["BusinessShortCode"] == "7928587" and live_req["PartyB"] == "4489262", live_req)
    call("POST", f"/mpesa/accounts/{prod_acc}/test-prompt", {"phone": "0712345678", "amount": 500}, expect=400)
    check("a test payment is limited to KSh 1–100", True)
    cs = call("POST", f"/mpesa/accounts/{prod_acc}/check-status", {})
    check("check payment status: still waiting while Safaricom is processing", cs["status"] == "pending" and not cs["ok"], cs)
    STK[list(STK)[-1]]["query"] = (0, "The service request is processed successfully.")
    cs = call("POST", f"/mpesa/accounts/{prod_acc}/check-status", {})
    check("check payment status: confirmed by Safaricom on demand", cs["ok"] and cs["status"] == "success", cs)
    check("…and shown as a confirmed test payment", next(x for x in call("GET", "/mpesa/accounts")["items"] if x["id"] == prod_acc)["last_test_status"] == "success")
    call("POST", "/mpesa/platform/check-status", {}, expect=422)
    # A forged callback (wrong token) changes nothing.
    bad_cb = urllib.request.Request(BASE + f"/api/webhooks/mpesa/a/{acc_id}/not-the-token", data=b"{}", method="POST", headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(bad_cb)
        forged = 200
    except urllib.error.HTTPError as e:
        forged = e.code
    check("callbacks need the account's secret token", forged == 404, forged)

    # A product with 3 in stock.
    stk_p = call("POST", "/products", {"name": f"STK Kettle {suffix}", "marked_price": 1500, "cost_price": 900})["result"]["id"]
    call("POST", "/stock/receive", {"product_id": stk_p, "quantity": 3, "cost_price": 900})
    lvl = lambda: call("GET", f"/stock?q=STK Kettle {suffix}")["items"][0]
    def stk_sale(qty, ref=None, phone="0712345678", expect=200):
        return call("POST", "/sales/stk", {"phone": phone, "sale": {"items": [{"product_id": stk_p, "quantity": qty, "unit_price": 1500}],
                                                                    "payment": {"method": "mpesa"}, "client_ref": ref or str(uuid.uuid4())}}, expect=expect)
    ref1 = str(uuid.uuid4())
    ps = stk_sale(2, ref1)
    check("STK sale waits for payment: pending, amount from the sale", ps["status"] == "awaiting" and float(ps["amount"]) == 3000
          and ps["request"]["status"] == "pending" and ps["sale"] is None, ps)
    l1 = lvl()
    check("its stock is held (2 reserved, 1 available)", l1["reserved"] == 2 and l1["available"] == 1 and l1["on_hand"] == 3, l1)
    stk_sale(2, expect=422)
    check("another cashier cannot sell the held units", True)
    pushes = len(STK)
    again = stk_sale(2, ref1)
    check("a second tap returns the waiting sale, no second prompt", again["id"] == ps["id"] and len(STK) == pushes)
    cid1 = [k for k, v in STK.items() if v["req"]["Amount"] == 3000][-1]
    check("never paid on initiation", call("GET", f"/sales/stk/{ps['id']}")["status"] == "awaiting")
    mpesa_callback(cid1, 0, "The service request is processed successfully.", 3000, "SSK1A2B3C4")
    done = call("GET", f"/sales/stk/{ps['id']}")
    sale1 = (done.get("sale") or {}).get("sale") or {}
    check("confirmed by Safaricom: the sale completes once, with the M-Pesa receipt", done["status"] == "completed" and sale1.get("receipt_no")
          and any(p["reference"] == "SSK1A2B3C4" for p in (done.get("sale") or {}).get("payments", [])), done)
    l2 = lvl()
    check("stock sold once: on hand 1, nothing reserved", l2["on_hand"] == 1 and l2["reserved"] == 0, l2)
    mpesa_callback(cid1, 0, "duplicate", 3000, "SSK1A2B3C4")
    same = [x for x in call("GET", "/sales?period=today&limit=200")["items"] if x["receipt_no"] == sale1.get("receipt_no")]
    check("a repeated callback sells nothing twice", lvl()["on_hand"] == 1 and len(same) == 1 and len(call("GET", "/sales?period=today&limit=200&payment_method=mpesa")["items"]) >= 1, len(same))

    call("POST", "/stock/receive", {"product_id": stk_p, "quantity": 4, "cost_price": 900})
    ps2 = stk_sale(1)
    cid2 = list(STK)[-1]
    mpesa_callback(cid2, 1032, "Request cancelled by user")
    c2 = call("GET", f"/sales/stk/{ps2['id']}")
    check("customer cancels: kept as cancelled, stock released", c2["status"] == "cancelled" and lvl()["reserved"] == 0, c2)

    ps3 = stk_sale(1)
    cid3 = list(STK)[-1]
    STK[cid3]["query"] = (0, "The service request is processed successfully.")
    time.sleep(21)
    c3 = call("GET", f"/sales/stk/{ps3['id']}")
    check("lost callback: the status query confirms it and the sale completes", c3["status"] == "completed", c3)
    mpesa_callback(cid3, 0, "late", 1500, "SSK9Z8Y7X6")
    s3 = call("GET", f"/sales/{c3['sale']['sale']['id']}")
    check("the late callback adds the M-Pesa receipt to the payment", any(p["reference"] == "SSK9Z8Y7X6" for p in s3["payments"]), s3["payments"])

    ps4 = stk_sale(1)
    cid4 = list(STK)[-1]
    mpesa_callback(cid4, 0, "ok", 100, "SSK5555555")
    c4 = call("GET", f"/sales/stk/{ps4['id']}")
    check("less paid than due: no sale, flagged for attention", c4["status"] == "attention" and "due" in (c4["error"] or ""), c4)
    call("POST", f"/sales/stk/{ps4['id']}/complete", {}, expect=422)
    check("…and it cannot be forced through", True)

    ps5 = stk_sale(1)
    cid5 = list(STK)[-1]
    call("POST", f"/sales/stk/{ps5['id']}/cancel", {})
    check("cancelled at the till: stock released", lvl()["reserved"] == 0)
    mpesa_callback(cid5, 0, "ok", 1500, "SSK6666666")
    c5 = call("GET", f"/sales/stk/{ps5['id']}")
    check("paid after cancelling: flagged for attention, never lost", c5["status"] == "attention", c5)
    c5b = call("POST", f"/sales/stk/{ps5['id']}/complete", {})
    check("an authorised person completes it from the record", c5b["status"] == "completed" and c5b["sale"], c5b)

    act = call("GET", "/mpesa/activity")
    check("activity: requests with outcome, phones masked", any(i["purpose"] == "test" for i in act["items"]) and all("12345678" not in (i["phone"] or "") for i in act["items"])
          and act["attention"] >= 1, act["items"][:2])
    test_req = next(i["id"] for i in act["items"] if i["purpose"] == "test")
    r = call("POST", "/sales", {"items": [{"product_id": stk_p, "quantity": 1, "unit_price": 1500}], "payment": {"method": "mpesa", "mpesa_request_id": test_req}}, expect=422)
    check("a test prompt can never pay for a sale", True)
    sp_role = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
    sp_mail = f"mpesasp{suffix.lower()}@sshop.test"
    call("POST", "/users", {"name": "M-Pesa Clerk", "email": sp_mail, "pin": "4321", "role_id": sp_role, "all_branches": True, "branch_ids": []})
    sp_tok = call("POST", "/auth/login", {"email": sp_mail, "pin": "4321"})["token"]
    call("POST", "/mpesa/accounts", base_acc, token=sp_tok, expect=403)
    call("GET", "/mpesa/accounts", token=sp_tok, expect=403)
    check("only those allowed configure or see M-Pesa accounts", True)
    call("GET", f"/sales/stk/{ps['id']}", **T2, expect=404)
    check("another business never sees these sales or accounts", call("GET", "/mpesa/accounts", **T2)["items"] == [])
    d = call("DELETE", f"/mpesa/accounts/{acc_id}")
    check("an account with payments is switched off, not deleted", d["deactivated"] and not call("GET", "/mpesa/accounts")["items"][0]["is_active"])
    check("…and STK Push stops", not call("GET", "/auth/me")["integrations"]["mpesa_stk"])

step("Roadmap 98: barcodes — entry, uniqueness, generation, stocktaking by barcode")
call("POST", "/products", {"name": f"Bad Code {suffix}", "marked_price": 100, "barcode": "12 34"}, expect=400)
check("barcodes are checked for shape (3–64 letters, digits, - . _ / +)", True)
z = call("POST", "/products", {"name": f"Zero Lead {suffix}", "marked_price": 120, "barcode": f"00{suffix}9876"})["result"]["id"]
check("leading zeros kept (stored as text)", call("GET", f"/products/{z}")["product"]["barcode"] == f"00{suffix}9876")
r = call("POST", "/products", {"name": f"Clash {suffix}", "marked_price": 120, "barcode": f"00{suffix}9876"}, expect=422)
check("a barcode already used names the product that has it", f"Zero Lead {suffix}" in r["error"]["message"], r)
g1, g2 = call("POST", "/products/generate-barcode", {})["barcode"], call("POST", "/products/generate-barcode", {})["barcode"]
def ean_ok(c):
    s = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(c[:12]))
    return len(c) == 13 and c.isdigit() and c[0] == "2" and (10 - s % 10) % 10 == int(c[12])
check("generated barcodes: in-store EAN-13 with a valid check digit, unique", ean_ok(g1) and ean_ok(g2) and g1 != g2, (g1, g2))
check("no products share a barcode", call("GET", "/products/barcode-conflicts")["items"] == [])
# Stock take, unit by unit: 3 units received, 2 found → the third is recorded as lost (an adjustment, approvals apply).
tp = call("POST", "/products", {"name": f"Tracked Lamp {suffix}", "marked_price": 900, "track_items": True})["result"]["id"]
units = [f"LMP{suffix}{i}" for i in range(3)]
call("POST", "/stock/receive", {"product_id": tp, "quantity": 3, "barcodes": units})
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": tp, "barcodes": [units[0], units[0]]}]}, expect=422)
check("a unit counted twice is refused", r["error"]["title"] == "Scanned twice", r)
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": tp, "barcodes": [units[0], "NOT-HERE-1"]}]}, expect=422)
check("a unit that is not in stock here is refused, named", r["error"]["title"] == "Check these items" and "NOT-HERE-1" in r["error"]["message"], r)
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": tp, "counted": 0}]}, expect=422)
check("a tracked product is counted by its units, never by a number", r["error"]["title"] == "Scan each item", r)
c = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": tp, "barcodes": units[:2]}]})
lvl = call("GET", f"/stock?q=Tracked Lamp {suffix}")["items"][0]
check("the unit not found is recorded as lost (2 left), the others untouched", c["applied"] + c["pending_approval"] == 1 and (lvl["on_hand"] == 2 or c["pending_approval"] == 1), (c, lvl))
# Counting barcoded products by barcode, when the business requires it.
st = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**st, "stock": {**st["stock"], "require_barcode_stocktake": True}})
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": z, "counted": 0}]}, expect=422)
check("barcodes required at stock takes: a barcoded product typed in is refused", r["error"]["title"] == "Scan to count", r)
call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": z, "counted": 0, "scanned": True}]})
check("…and accepted once counted by its barcode", True)
call("PUT", "/settings", st)

step("Roadmap 99: onboarding — Excel templates, validation, approval and posting")
ov = call("GET", "/onboarding")
check("onboarding centre: its datasets, cutover, totals", [d["key"] for d in ov["datasets"]] == ["products", "customers", "opening_stock", "expenses", "sales", "credit", "loyalty", "orders", "transfers", "stock_balances"] and "totals" in ov, [d["key"] for d in ov["datasets"]])
req = urllib.request.Request(BASE + "/api/onboarding/products/template", headers={"Authorization": "Bearer " + TOKEN})
tpl = urllib.request.urlopen(req).read()
check("templates download as Excel workbooks", tpl[:2] == b"PK" and len(tpl) > 3000, len(tpl))
main_code = next(b["code"] for b in call("GET", "/branches") if b["id"] == BRANCH)
ob = suffix.lower()
prod_rows = [
    [f"Imported Mug {suffix}", "", "Kitchen", 450, 200, f"77{suffix}001", "YES"],      # auto-numbered
    [f"Imported Jar {suffix}", f"OBJ{suffix}", "Kitchen", 600, 250, f"77{suffix}002", "YES"],
    [f"Duplicate Jar {suffix}", f"OBJ{suffix}", "Kitchen", 600, 250, f"77{suffix}003", "YES"],  # code twice in the file
    [f"Bad Price {suffix}", "", "Kitchen", "abc", 1, f"77{suffix}004", "YES"],              # not an amount
    [f"No Barcode {suffix}", "", "Kitchen", 300, 100, "", "YES"],                           # barcode required
]
prod_book = make_xlsx(["Product Name", "SKU", "Category", "Price", "Cost", "Barcode", "Barcode Required During Sale"], prod_rows)
up = upload_xlsx("products", prod_book, name=f"products-{ob}.xlsx")
b = up["batch"]
check("columns mapped by their usual names (SKU, Price, Cost, Barcode)", b["mapping"].get("SKU") == "code" and b["mapping"].get("Price") == "selling_price", b["mapping"])
check("preview: 2 valid, 3 invalid (duplicate code, bad amount, missing barcode)", b["total_rows"] == 5 and b["invalid_rows"] == 3, (b["valid_rows"], b["warning_rows"], b["invalid_rows"]))
msgs = " | ".join(m["message"] for r in up["rows"] for m in r["messages"])
check("errors explained per row", "already on row" in msgs and "not an amount" in msgs and "Barcode Number is required" in msgs, msgs[:300])
r = call("POST", f"/onboarding/batches/{b['id']}/post", {}, expect=422)
check("not posted while rows are invalid, unless explicitly asked", r["error"]["title"] == "Fix the invalid rows", r)
er = urllib.request.urlopen(urllib.request.Request(BASE + f"/api/onboarding/batches/{b['id']}/errors", headers={"Authorization": "Bearer " + TOKEN})).read()
check("error report downloads (the rows to fix)", er[:2] == b"PK")
done = import_now(b['id'], {"skip_invalid": True})
check("products: valid rows posted, invalid ones left out on request", done["status"] == "posted" and done["summary"]["created"] == 2, done)
mug = [p for p in call("GET", f"/products?q=Imported Mug {suffix}&status=all")["items"]]
check("S'Shop numbered the product without a code; barcode kept", mug and mug[0]["code"].startswith("PRD") and mug[0].get("barcode", f"77{suffix}001") == f"77{suffix}001", mug[:1])
r = upload_xlsx("products", prod_book, name=f"products-{ob}.xlsx", expect=422)
check("the same workbook cannot be imported twice", r["error"]["title"] == "Already imported", r)
upd = upload_xlsx("products", make_xlsx(["Product Code", "Product Name", "Category", "Selling Price"], [[f"OBJ{suffix}", f"Imported Jar {suffix}", "Kitchen", 650]]), mode="update")
import_now(upd['batch']['id'], {})
check("update mode changes an existing product by code", float(call("GET", f"/products?q=OBJ{suffix}&status=all")["items"][0]["marked_price"]) == 650)
# Roadmap 131: Selling Price is optional — a blank price stays "not set" (never 0) and a real 0 stays 0.
np_book = make_xlsx(["Product Name", "Category", "Selling Price", "Cost Price", "Barcode Required During Sale"],
                    [[f"Unpriced Lamp {suffix}", "Kitchen", "", 120, "NO"], [f"Free Sample {suffix}", "Kitchen", 0, 0, "NO"]])
np131 = upload_xlsx("products", np_book, name=f"np-{ob}.xlsx")
check("roadmap 131: products import without a selling price (no error)", np131["batch"]["invalid_rows"] == 0, np131["batch"])
import_now(np131["batch"]["id"], {})
lamp = call("GET", f"/products?q=Unpriced Lamp {suffix}&status=all")["items"][0]
free = call("GET", f"/products?q=Free Sample {suffix}&status=all")["items"][0]
check("roadmap 131: a blank price is stored as not set; a real 0 stays 0", lamp["marked_price"] is None and float(free["marked_price"]) == 0, (lamp["marked_price"], free["marked_price"]))
keep = upload_xlsx("products", make_xlsx(["Product Code", "Product Name", "Category", "Selling Price"], [[f"OBJ{suffix}", f"Imported Jar {suffix}", "Kitchen", ""]]), mode="update", name=f"keep-{ob}.xlsx")
import_now(keep["batch"]["id"], {})
check("roadmap 131: updating with a blank price keeps the existing price (never wipes it)",
      float(call("GET", f"/products?q=OBJ{suffix}&status=all")["items"][0]["marked_price"]) == 650)
call("POST", "/stock/receive", {"product_id": lamp["id"], "quantity": 4})
check("receiving stock without a price leaves it not set (never 0)", call("GET", f"/products/{lamp['id']}")["product"]["marked_price"] is None)
r = call("POST", "/sales", {"items": [{"product_id": lamp["id"], "quantity": 1, "unit_price": 0}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("roadmap 131: no accidental free sale — the POS needs the price it is sold for", r["error"]["title"] == "Price needed", r)
s131 = call("POST", "/sales", {"items": [{"product_id": lamp["id"], "quantity": 1, "unit_price": 350}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]
check("sold at the typed price, with no invented discount", float(s131["total"]) == 350 and float(s131["discount_total"]) == 0, (s131["total"], s131["discount_total"]))
r = call("POST", "/orders", {"customer": {"mobile": "07" + str(uuid.uuid4().int)[:8], "first_name": "Quote"}, "items": [{"product_id": lamp["id"], "quantity": 1}], "delivery_location": "Shop"}, expect=422)
check("roadmap 131: no order total is invented for a product without a price", r["error"]["title"] == "Price on request", r)
pc131 = {x["id"]: x for x in call("GET", f"/portal/{slug}/catalogue", token=ptoken)["products"]}
check("ordering link: Price on request, no price", lamp["id"] in pc131 and pc131[lamp["id"]]["price_on_request"] is True and pc131[lamp["id"]].get("price") is None, pc131.get(lamp["id"]))
r = call("POST", f"/portal/{slug}/orders", {"items": [{"product_id": lamp["id"], "quantity": 1}], "delivery_location": "Shop"}, token=ptoken, expect=422)
check("ordering link: it cannot be checked out at a price", r["error"]["title"] == "Price on request", r)
# Roadmap 140: Products → Price status filter (a real 0 is a set price), combined with search and status
def ids_for(**qs):
    qs = "&".join(f"{k}={v}" for k, v in qs.items())
    return {x["id"] for x in call("GET", f"/products?{qs}&status=all&limit=200")["items"]}
miss = ids_for(price="missing", q=f"{suffix}")
pset = ids_for(price="set", q=f"{suffix}")
check("roadmap 140: Missing price lists products without a selling price, not the free one", lamp["id"] in miss and free["id"] not in miss, len(miss))
check("Price set includes a genuine zero price and excludes unpriced products", free["id"] in pset and lamp["id"] not in pset)
check("All prices = set + missing (counts follow the filter)", call("GET", f"/products?q={suffix}&status=all&limit=1")["total"] == call("GET", f"/products?q={suffix}&status=all&price=set&limit=1")["total"] + call("GET", f"/products?q={suffix}&status=all&price=missing&limit=1")["total"])
check("combines with search", ids_for(price="missing", q=f"Unpriced Lamp {suffix}") == {lamp["id"]})
check("combines with the active / inactive status", lamp["id"] not in {x["id"] for x in call("GET", f"/products?q={suffix}&status=inactive&price=missing&limit=200")["items"]})
call("GET", "/products?price=cheap", expect=400)
check("unknown price status refused", True)
call("POST", "/stock/receive", {"product_id": lamp["id"], "quantity": 1, "marked_price": 400})
check("roadmap 131: the price can be set later (here while receiving stock)", float(call("GET", f"/products/{lamp['id']}")["product"]["marked_price"]) == 400)

known = "0744" + str(int(time.time()))[-6:]
call("POST", "/customers", {"mobile": known, "first_name": "Known"})
cust = upload_xlsx("customers", make_xlsx(["Phone Number", "First Name", "Email"], [["0733" + str(int(time.time()))[-6:], "Imported", "imp@example.com"], [known, "Known", ""], ["12345", "Bad", ""]]))
check("customers: an existing mobile is matched, an invalid one refused", cust["batch"]["warning_rows"] == 1 and cust["batch"]["invalid_rows"] == 1, cust["batch"])
cdone = import_now(cust['batch']['id'], {"skip_invalid": True})
check("customers posted: 1 created, 1 matched (not duplicated)", cdone["summary"]["created"] == 1 and cdone["summary"]["matched"] == 1, cdone)

today_s = datetime.date.today().isoformat()
osb = upload_xlsx("opening_stock", make_xlsx(["Product Code", "Branch Code", "Opening Quantity", "Unit Cost", "As-of Date"],
                                             [[f"OBJ{suffix}", main_code, 12, 250, today_s], ["NO-SUCH-CODE", main_code, 3, 1, today_s]]))
r = call("POST", f"/onboarding/batches/{osb['batch']['id']}/post", {"skip_invalid": True}, expect=422)
check("opening stock never posts with invalid rows (stock must be complete)", "stock and money" in r["error"]["message"], r)
call("POST", f"/onboarding/batches/{osb['batch']['id']}/cancel", {})
osb = upload_xlsx("opening_stock", make_xlsx(["Product Code", "Branch Code", "Opening Quantity", "Unit Cost", "As-of Date"], [[f"OBJ{suffix}", main_code, 12, 250, today_s]]))
odone = import_now(osb['batch']['id'], {})
jar = call("GET", f"/stock?q=Imported Jar {suffix}")["items"][0]
check("opening stock posted through the stock ledger (12 on hand)", odone["summary"]["quantity"] == 12 and jar["on_hand"] == 12, (odone, jar["on_hand"]))
again = upload_xlsx("opening_stock", make_xlsx(["Product Code", "Branch Code", "Opening Quantity", "As-of Date"], [[f"OBJ{suffix}", main_code, 5, today_s]]))
check("opening stock is never added on top of recorded stock", again["batch"]["invalid_rows"] == 1 and "already has stock" in again["rows"][0]["messages"][0]["message"], again["rows"][0]["messages"])

# Roadmap 133: tracked opening stock may leave Item Barcodes blank — S'Shop issues one seven-digit code per unit.
ob_watch = call("POST", "/products", {"name": f"Import Watch {suffix}", "marked_price": 900, "track_items": True})["result"]["id"]
ob_code = call("GET", f"/products/{ob_watch}")["product"]["code"]
osg = upload_xlsx("opening_stock", make_xlsx(["Product Code", "Branch Code", "Opening Quantity", "As-of Date"], [[ob_code, main_code, 2, today_s]]))
check("roadmap 133: tracked opening stock without item barcodes is accepted", osg["batch"]["invalid_rows"] == 0, osg["rows"][0]["messages"])
import_now(osg["batch"]["id"], {})
ob_units = call("GET", f"/stock/items?product_id={ob_watch}&status=in_stock")["items"]
check("…S'Shop issued one barcode per unit (shown masked; labels printed from the product)", len(ob_units) == 2 and all(u["barcode"].startswith("****") for u in ob_units), ob_units)

exp = upload_xlsx("expenses", make_xlsx(["Voucher No", "Date", "Branch", "Category", "Amount", "Payment Method", "Paid To"],
                                        [[f"V{suffix}1", "14/09/2026", main_code, f"Imported rent {suffix}", 45000, "Cash", "Landlord"]]))
check("expenses: day-first dates and a new category understood", exp["batch"]["invalid_rows"] == 0 and exp["rows"][0]["data"]["date"] == "2026-09-14", exp["rows"][0])
# Approval: a second administrator approves imports when the workflow is on.
call("PUT", "/settings/workflows/data.import", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
pend = import_now(exp['batch']['id'], {})
check("with the Data import workflow on, the batch waits for approval", pend["status"] == "pending_approval", pend)
# Roadmap 150: with Tenant Administrator self-approval switched off, a second administrator is needed.
call("PUT", "/settings/approval-policy", {"admin_self_approval": False})
call("POST", f"/approvals/{pend['approval_id']}/approve", {"comments": "self"}, expect=403)
call("PUT", "/settings/approval-policy", {"admin_self_approval": True})
admin_role = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Tenant Administrator")
a2 = f"importapprover{ob}@sshop.test"
call("POST", "/users", {"name": "Import Approver", "email": a2, "pin": "4321", "role_id": admin_role, "all_branches": True, "branch_ids": []})
a2t = call("POST", "/auth/login", {"email": a2, "pin": "4321"})["token"]
call("POST", f"/approvals/{pend['approval_id']}/approve", {"comments": "Checked against the vouchers"}, token=a2t)
eb = call("GET", f"/onboarding/batches/{exp['batch']['id']}")["batch"]
check("approved by someone else: posted, with who approved", eb["status"] == "posted" and eb["decided_by"] == "Import Approver", eb)
call("PUT", "/settings/workflows/data.import", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
dup = upload_xlsx("expenses", make_xlsx(["Expense Reference", "Expense Date", "Branch Code", "Category", "Amount"], [[f"V{suffix}1", today_s, main_code, "Rent", 10]]))
check("an expense reference imported before is refused", dup["batch"]["invalid_rows"] == 1, dup["rows"][0]["messages"])
call("POST", f"/onboarding/batches/{dup['batch']['id']}/cancel", {})
tot = call("GET", "/onboarding")["totals"]
check("onboarding totals: products, customers, opening stock and expenses", tot["products"] >= 2 and tot["customers"] >= 1 and tot["opening_quantity"] >= 12 and float(tot["expenses_amount"]) >= 45000, tot)
# ── Roadmap 100: sales history, credit balances, loyalty opening points ──
call("PUT", "/onboarding/cutover", {"date": today_s})
known_id = next(c["id"] for c in call("GET", f"/customers?q={known}")["items"])
jar_before = call("GET", f"/stock?q=Imported Jar {suffix}")["items"][0]["on_hand"]
sh = [["H" + suffix + "1", "2026-03-04", main_code, f"OBJ{suffix}", 2, 600, 100, "Cash", "", known, "", ""],
      ["H" + suffix + "1", "2026-03-04", main_code, f"OBJ{suffix}", 1, 650, 0, "Cash", "", known, "", ""],
      ["H" + suffix + "2", "2026-03-05", main_code, f"OBJ{suffix}", 1, 650, 0, "M-Pesa", "QXX1", "", "", ""],
      ["H" + suffix + "3", today_s, main_code, f"OBJ{suffix}", 1, 650, 0, "Cash", "", "", "", ""],              # on the cutover
      ["H" + suffix + "4", "2026-03-06", main_code, f"OBJ{suffix}", 1, 650, 0, "Credit", "", known, "", ""],    # credit belongs elsewhere
      ["H" + suffix + "5", "2026-03-07", main_code, f"OBJ{suffix}", 1, 650, 0, "Cash", "", "", "", ""],
      ["H" + suffix + "5", "2026-03-08", main_code, f"OBJ{suffix}", 1, 650, 0, "Cash", "", "", "", ""]]         # same receipt, other date
heads = ["Receipt Reference", "Sale Date", "Branch Code", "Product Code", "Quantity", "Unit Selling Price", "Discount", "Payment Method", "Payment Reference", "Customer Mobile", "Salesperson Email", "Notes"]
hs = upload_xlsx("sales", make_xlsx(heads, sh))
bad = {r_["row_no"]: " ".join(m["message"] for m in r_["messages"]) for r_ in hs["rows"] if r_["status"] == "invalid"}
check("sales history: after the cutover, credit and mismatched receipt lines refused", "cutover" in bad.get(5, "") and "Credit sales template" in bad.get(6, "") and "must match its first line" in bad.get(8, ""), bad)
call("POST", f"/onboarding/batches/{hs['batch']['id']}/post", {"skip_invalid": True}, expect=422)
check("sales history never imports with invalid rows (money must be complete)", True)
call("POST", f"/onboarding/batches/{hs['batch']['id']}/cancel", {})
hs = upload_xlsx("sales", make_xlsx(heads, sh[:3]))
check("valid history: 3 lines, 2 receipts", hs["batch"]["invalid_rows"] == 0 and hs["batch"]["total_rows"] == 3, hs["batch"])
hd = import_now(hs['batch']['id'], {})
check("posted as 2 historical sales worth 1,950 + 650", hd["summary"]["created"] == 2 and float(hd["summary"]["amount"]) == 2500, hd)
h1 = next(x for x in call("GET", "/sales?period=all&limit=200")["items"] if x["receipt_no"] == "H" + suffix + "1")
h1d = call("GET", f"/sales/{h1['id']}")
check("original receipt number and date kept; marked historical", h1d["sale"]["business_date"] == "2026-03-04" and h1d["sale"]["is_legacy"] and float(h1d["sale"]["total"]) == 1850, h1d["sale"])
check("its lines and payment recorded (discount kept)", len(h1d["items"]) == 2 and float(h1d["sale"]["discount_total"]) == 100 and any(p_["method"] == "cash" and float(p_["amount"]) == 1850 for p_ in h1d["payments"]), h1d["payments"])
check("no stock deducted and no points awarded", call("GET", f"/stock?q=Imported Jar {suffix}")["items"][0]["on_hand"] == jar_before and h1d["sale"]["points_earned"] == 0)
kc = call("GET", f"/customers/{known_id}")
kcust = kc.get("customer", kc)
check("customer totals include the history; last purchase is the sale date, not today", float(kcust["total_spend"]) >= 1850 and str(kcust["last_purchase_at"])[:10] == "2026-03-04", (kcust["total_spend"], kcust["last_purchase_at"]))
again = upload_xlsx("sales", make_xlsx(heads, [sh[2]]))
check("a receipt already imported is refused", again["batch"]["invalid_rows"] == 1 and "already a receipt" in again["rows"][0]["messages"][0]["message"])
call("POST", f"/onboarding/batches/{again['batch']['id']}/cancel", {})

ch = ["Credit Reference", "Customer Mobile", "Branch Code", "Original Sale Date", "Due Date", "Original Amount", "Amount Paid", "Product Code", "Quantity"]
cr = upload_xlsx("credit", make_xlsx(ch, [["CR" + suffix + "1", known, main_code, "2026-02-01", "2026-03-01", 12000, 5000, f"OBJ{suffix}", 2],
                                          ["CR" + suffix + "2", known, main_code, "2026-01-10", "2026-02-10", 3000, 0, "", ""],
                                          ["CR" + suffix + "3", known, main_code, "2026-02-01", "2026-01-01", 100, 0, "", ""],      # due before sale
                                          ["CR" + suffix + "4", known, main_code, "2026-02-01", "2026-03-01", 100, 150, "", ""]]))  # paid > original
cbad = {r_["row_no"]: " ".join(m["message"] for m in r_["messages"]) for r_ in cr["rows"]}
check("credit: due date before the sale and over-payment refused; no product = opening balance", "before the Original Sale Date" in cbad[4] and "between 0 and the Original Amount" in cbad[5] and "Opening Credit Balance" in cbad[3], cbad)
call("POST", f"/onboarding/batches/{cr['batch']['id']}/cancel", {})
cr = upload_xlsx("credit", make_xlsx(ch, [["CR" + suffix + "1", known, main_code, "2026-02-01", "2026-03-01", 12000, 5000, f"OBJ{suffix}", 2],
                                          ["CR" + suffix + "2", known, main_code, "2026-01-10", "2026-02-10", 3000, 0, "", ""]]))
cd_ = import_now(cr['batch']['id'], {})
c1 = call("GET", f"/credit?q=CR{suffix}1")["items"][0]
c2 = call("GET", f"/credit?q=CR{suffix}2")["items"][0]
check("credit imported with balances and original due dates (both past due: shown overdue, aging from the due date)", float(c1["balance"]) == 7000 and float(c1["amount_paid"]) == 5000
      and c1["due_date"] == "2026-03-01" and float(c2["balance"]) == 3000 and c1["status"] == "overdue" and c2["status"] == "overdue", (c1, c2))
check("credit never moves stock", call("GET", f"/stock?q=Imported Jar {suffix}")["items"][0]["on_hand"] == jar_before)
check("onboarding totals: historical sales and outstanding credit", float(call("GET", "/onboarding")["totals"]["credit_outstanding"]) >= 10000)

lh = ["Customer Mobile", "Points Balance", "Points Earned", "Points Redeemed", "Effective Date"]
ly = upload_xlsx("loyalty", make_xlsx(lh, [[known, 300, 500, 100, today_s]]))
check("loyalty: earned − redeemed must equal the balance", ly["batch"]["invalid_rows"] == 1 and "must equal" in ly["rows"][0]["messages"][0]["message"], ly["rows"][0]["messages"])
call("POST", f"/onboarding/batches/{ly['batch']['id']}/cancel", {})
pts_before = int((kc.get("customer", kc))["points_available"])
ly = upload_xlsx("loyalty", make_xlsx(lh, [[known, 400, 500, 100, today_s]]))
import_now(ly['batch']['id'], {})
kc2 = call("GET", f"/customers/{known_id}")
check("opening points added once (+400 available, history kept as earned and redeemed)", int((kc2.get("customer", kc2))["points_available"]) == pts_before + 400)
ly2 = upload_xlsx("loyalty", make_xlsx(lh, [[known, 50, "", "", today_s]]))
check("opening points are never allocated twice", ly2["batch"]["invalid_rows"] == 1 and "already imported" in ly2["rows"][0]["messages"][0]["message"])
call("POST", f"/onboarding/batches/{ly2['batch']['id']}/cancel", {})
# ── Roadmap 101: orders, transfers, reconciliation, completion ──
wl_code = f"WL{suffix}"
oh = ["Order Reference", "Order Date", "Customer Mobile", "Branch Code", "Product Code", "Quantity", "Unit Price", "Order Status", "Delivery Location", "Notes"]
orows = [["O" + suffix + "1", "2026-03-10", known, main_code, f"OBJ{suffix}", 2, 650, "Completed", "Kilimani", ""],     # history
         ["O" + suffix + "2", "2026-03-20", known, main_code, f"OBJ{suffix}", 2, 650, "Confirmed", "Kilimani", ""],     # open, holds stock
         ["O" + suffix + "3", "2026-03-21", known, main_code, f"OBJ{suffix}", 1, 650, "New", "", ""],                   # open, nothing held
         ["O" + suffix + "4", "2026-03-21", known, main_code, f"OBJ{suffix}", 1, 650, "Lost", "", ""],                  # unknown status
         ["O" + suffix + "5", "2026-03-22", known, main_code, f"OBJ{suffix}", 50, 650, "Preparing", "", ""],            # more than the stock
         ["O" + suffix + "6", today_s, known, main_code, f"OBJ{suffix}", 1, 650, "Delivered", "", ""],                  # closed on the cutover
         ["O" + suffix + "7", "2026-03-23", known, main_code, f"OBJ{suffix}", 1, 650, "New", "", ""],
         ["O" + suffix + "7", "2026-03-24", known, main_code, f"OBJ{suffix}", 1, 650, "New", "", ""]]                  # same order, other date
ob_o = upload_xlsx("orders", make_xlsx(oh, orows))
obad = {r_["row_no"]: " ".join(m["message"] for m in r_["messages"]) for r_ in ob_o["rows"] if r_["status"] == "invalid"}
check("orders: unknown status, stock not available, closed on the cutover and mismatched lines refused",
      "Order Status" in obad.get(5, "") and "only" in obad.get(6, "") and "cutover" in obad.get(7, "") and "same date" in obad.get(9, "") and len(obad) == 4, obad)
call("POST", f"/onboarding/batches/{ob_o['batch']['id']}/post", {"skip_invalid": True}, expect=422)
call("POST", f"/onboarding/batches/{ob_o['batch']['id']}/cancel", {})
jar_main = call("GET", f"/stock?q=Imported Jar {suffix}&branch_id={BRANCH}")["items"][0]
ob_o = upload_xlsx("orders", make_xlsx(oh, orows[:3]))
od = import_now(ob_o['batch']['id'], {})
check("orders posted: 3 orders, 2 units held for the confirmed one", od["summary"]["created"] == 3 and od["summary"]["quantity"] == 2, od["summary"])
olist = call("GET", f"/orders?q=O{suffix}&status=all&limit=50")["items"]
o1 = call("GET", f"/orders/{next(x['id'] for x in olist if x['order_no'] == 'O' + suffix + '1')}")
o2 = call("GET", f"/orders/{next(x['id'] for x in olist if x['order_no'] == 'O' + suffix + '2')}")
check("closed order is history: no sale, nothing held, never moves again", o1["order"]["is_legacy"] and o1["order"]["sale_id"] is None and not o1["order"]["reserved"] and o1["next_statuses"] == [], o1["order"])
call("POST", f"/orders/{o1['order']['id']}/status", {"status": "cancelled"}, expect=422)
check("open order keeps its date and holds its stock; it carries on in S'Shop", str(o2["order"]["created_at"])[:10] == "2026-03-20" and o2["order"]["reserved"] and "preparing" in o2["next_statuses"], o2["order"])
jar_after = call("GET", f"/stock?q=Imported Jar {suffix}&branch_id={BRANCH}")["items"][0]
check("the open order's units are reserved, on hand unchanged", jar_after["on_hand"] == jar_main["on_hand"] and jar_after.get("reserved", 0) == jar_main.get("reserved", 0) + 2, (jar_main, jar_after))
again = upload_xlsx("orders", make_xlsx(oh, [orows[0]]))
check("an order already in S'Shop is refused", again["batch"]["invalid_rows"] == 1 and "already in S'Shop" in again["rows"][0]["messages"][0]["message"])
call("POST", f"/onboarding/batches/{again['batch']['id']}/cancel", {})

th = ["Transfer Reference", "Origin Branch Code", "Destination Branch Code", "Product Code", "Quantity Dispatched", "Quantity Received", "Transfer Date", "Receipt Date", "Transfer Status", "Notes"]
trows = [["T" + suffix + "1", main_code, wl_code, f"OBJ{suffix}", 5, 4, "2026-03-01", "2026-03-02", "Received", ""],
         ["T" + suffix + "2", main_code, wl_code, f"OBJ{suffix}", 3, "", "2026-03-30", "", "In transit", ""],
         ["T" + suffix + "3", main_code, wl_code, f"OBJ{suffix}", 1, "", "2026-03-30", "", "Pending", ""],
         ["T" + suffix + "4", main_code, main_code, f"OBJ{suffix}", 1, "", "2026-03-30", "", "Pending", ""],      # same branch
         ["T" + suffix + "5", main_code, wl_code, f"OBJ{suffix}", 2, 2, "2026-03-05", "2026-03-04", "Received", ""],  # received before sent
         ["T" + suffix + "6", main_code, wl_code, f"OBJ{suffix}", 2, 2, "2026-03-05", "", "In transit", ""]]      # in transit yet received
tb = upload_xlsx("transfers", make_xlsx(th, trows))
tbad = {r_["row_no"]: " ".join(m["message"] for m in r_["messages"]) for r_ in tb["rows"] if r_["status"] == "invalid"}
check("transfers: same branch, receipt before dispatch and received-while-in-transit refused",
      "must differ" in tbad.get(5, "") and "before the Transfer Date" in tbad.get(6, "") and "leave Quantity Received empty" in tbad.get(7, "") and len(tbad) == 3, tbad)
call("POST", f"/onboarding/batches/{tb['batch']['id']}/cancel", {})
wl_jar = lambda: next((x["on_hand"] for x in call("GET", f"/stock?q=Imported Jar {suffix}&branch_id={b2}", branch=b2)["items"]), 0)
wl_before = wl_jar()
tb = upload_xlsx("transfers", make_xlsx(th, trows[:3]))
td = import_now(tb['batch']['id'], {})
check("transfers posted: 3 transfers, 9 units", td["summary"]["created"] == 3 and td["summary"]["quantity"] == 9, td["summary"])
tl = call("GET", "/transfers?limit=200")["items"]
tmap = {x["transfer_no"]: x for x in tl if x["transfer_no"].startswith("T" + suffix)}
check("received as history, in transit as dispatched, pending as a draft", tmap["T" + suffix + "1"]["status"] == "received" and tmap["T" + suffix + "2"]["status"] == "dispatched" and tmap["T" + suffix + "3"]["status"] == "draft", {k: v["status"] for k, v in tmap.items()})
t1 = call("GET", f"/transfers/{tmap['T' + suffix + '1']['id']}")
check("received history keeps the short quantity", any(i_["short"] == 1 for i_ in t1["items"]) if "short" in t1["items"][0] else any(i_.get("short_qty") == 1 for i_ in t1["items"]), t1["items"])
check("importing transfers never moves stock", call("GET", f"/stock?q=Imported Jar {suffix}&branch_id={BRANCH}")["items"][0]["on_hand"] == jar_main["on_hand"] and wl_jar() == wl_before)
call("POST", f"/transfers/{tmap['T' + suffix + '2']['id']}/receive", branch=b2)
check("receiving the in-transit transfer in S'Shop books it in at the destination only",
      wl_jar() == wl_before + 3 and call("GET", f"/stock?q=Imported Jar {suffix}&branch_id={BRANCH}")["items"][0]["on_hand"] == jar_main["on_hand"])

rec = call("GET", "/onboarding/reconciliation")
rl = {(l_["dataset"]): l_ for l_ in rec["lines"] if l_["batch_id"] in (ob_o["batch"]["id"], tb["batch"]["id"])}
check("reconciliation: orders 3,250 and transfers 9 units, no difference", float(rl["orders"]["source"]) == 3250 and float(rl["orders"]["difference"]) == 0
      and float(rl["transfers"]["source"]) == 9 and float(rl["transfers"]["difference"]) == 0, rl)
check("every imported batch reconciles", rec["differences"] == 0, [l_ for l_ in rec["lines"] if float(l_["difference"]) != 0])
only = call("GET", "/onboarding/reconciliation?dataset=orders")
check("reconciliation filters by dataset", only["lines"] and all(l_["dataset"] == "orders" for l_ in only["lines"]))
req = urllib.request.Request(BASE + "/api/onboarding/reconciliation/export", headers={"Authorization": "Bearer " + TOKEN, "X-Branch-Id": BRANCH})
check("reconciliation report downloads as Excel", urllib.request.urlopen(req).read()[:2] == b"PK")
waiting = upload_xlsx("orders", make_xlsx(oh, [["O" + suffix + "9", "2026-03-21", known, main_code, f"OBJ{suffix}", 1, 650, "New", "", ""]]))
check("an unfinished import is listed", any(u["id"] == waiting["batch"]["id"] for u in call("GET", "/onboarding/reconciliation")["unfinished"]))
call("POST", "/onboarding/complete", {}, expect=422)
check("onboarding cannot be completed while an import is unfinished", True)
call("POST", f"/onboarding/batches/{waiting['batch']['id']}/cancel", {})
leftover = [u for u in call("GET", "/onboarding/reconciliation")["unfinished"]]
for u in leftover:
    call("POST", f"/onboarding/batches/{u['id']}/cancel", {})
call("POST", "/onboarding/complete", {})
check("reconciled: onboarding completed", call("GET", "/onboarding")["completed_at"] is not None)
# ── Roadmap 103: imports run in the background with real progress, a summary and a report ──
check("import progress: completed, every row counted, with an import reference", done["progress"]["stage"] == "completed" and done["progress"]["done"] == done["progress"]["total"] == 2
      and str(done["progress"]["reference"]).startswith("IMP"), done["progress"])
check("import summary: processed, imported, created, updated, left out, failed", {k: done["summary"][k] for k in ("total", "posted", "created", "updated", "skipped", "failed")}
      == {"total": 5, "posted": 2, "created": 2, "updated": 0, "skipped": 3, "failed": 0}, done["summary"])
call("POST", f"/onboarding/batches/{b['id']}/post", {"skip_invalid": True}, expect=422)
check("an import cannot be submitted again", True)
rep = urllib.request.urlopen(urllib.request.Request(BASE + f"/api/onboarding/batches/{b['id']}/report", headers={"Authorization": "Bearer " + TOKEN})).read()
check("import report downloads (summary and every row)", rep[:2] == b"PK" and b"xl/worksheets/sheet2.xml" in rep)
mug_code = mug[0]["code"]
osh = ["Product Code", "Branch Code", "Opening Quantity", "As-of Date"]
first = upload_xlsx("opening_stock", make_xlsx(osh, [[mug_code, main_code, 5, today_s]]), name=f"mug-a-{ob}.xlsx")
second = upload_xlsx("opening_stock", make_xlsx(osh, [[mug_code, main_code, 7, today_s]]), name=f"mug-b-{ob}.xlsx")
check("two opening stock files for the same product, both valid on upload", first["batch"]["invalid_rows"] == 0 and second["batch"]["invalid_rows"] == 0)
import_now(first["batch"]["id"])
fail = import_now(second["batch"]["id"])
check("data changed before posting: the import fails clearly, it never hangs", fail["status"] == "failed" and "no longer valid" in (fail["progress"]["error"] or "") and fail["progress"]["stage"] == "failed", fail["progress"])
mug_stock = call("GET", f"/stock?q=Imported Mug {suffix}&branch_id={BRANCH}")["items"][0]["on_hand"]
check("a failed import saves nothing (the first file's 5 only)", mug_stock == 5, mug_stock)
again = call("POST", f"/onboarding/batches/{second['batch']['id']}/revalidate", {})
check("a failed import can be checked again: the row shows why", again["batch"]["status"] == "validated" and again["batch"]["invalid_rows"] == 1, again["batch"])
call("POST", f"/onboarding/batches/{second['batch']['id']}/cancel", {})
spr = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
s_mail = f"importclerk{ob}@sshop.test"
call("POST", "/users", {"name": "Import Clerk", "email": s_mail, "pin": "4321", "role_id": spr, "all_branches": True, "branch_ids": []})
call("GET", "/onboarding", token=call("POST", "/auth/login", {"email": s_mail, "pin": "4321"})["token"], expect=403)
check("only people allowed to onboard data see the centre", True)

step("Roadmap 142: stock balances — prefilled template, upload as target balances, reconciliation")
import zipfile as _zf
sb_tee = call("POST", "/products", {"name": f"Balance Tee {suffix}", "marked_price": 500, "cost_price": 100})["result"]["id"]
sb_cap = call("POST", "/products", {"name": f"Balance Cap {suffix}", "marked_price": 300, "cost_price": 80})["result"]["id"]
sb_mug = call("POST", "/products", {"name": f"Balance Mug {suffix}", "marked_price": 200, "cost_price": 50})["result"]["id"]
sb_watch = call("POST", "/products", {"name": f"Balance Watch {suffix}", "marked_price": 9000, "track_items": True})["result"]["id"]
call("POST", "/stock/receive", {"product_id": sb_tee, "quantity": 12, "cost_price": 100})
call("POST", "/stock/receive", {"product_id": sb_cap, "quantity": 20, "cost_price": 80})
call("POST", "/stock/receive", {"product_id": sb_mug, "quantity": 8, "cost_price": 50})
call("POST", "/stock/receive", {"product_id": sb_watch, "quantity": 2, "barcodes": [f"BW{suffix}1", f"BW{suffix}2"]})
codes = {pid: call("GET", f"/products/{pid}")["product"]["code"] for pid in (sb_tee, sb_cap, sb_mug, sb_watch)}
main_code_sb = next(b["code"] for b in call("GET", "/branches") if b["id"] == BRANCH)
req = urllib.request.Request(BASE + f"/api/onboarding/stock_balances/template?branch_id={BRANCH}", headers={"Authorization": "Bearer " + TOKEN, "X-Branch-Id": BRANCH})
tpl = urllib.request.urlopen(req).read()
import io as _io
zf = _zf.ZipFile(_io.BytesIO(tpl))
shared = zf.read("xl/sharedStrings.xml").decode()
wbx = zf.read("xl/workbook.xml").decode()
check("roadmap 142: the template is prefilled with the business's own products and branch", tpl[:2] == b"PK" and codes[sb_tee] in shared and codes[sb_watch] in shared and main_code_sb in shared)
check("…with an Item Barcode Details sheet for individually tracked units (full codes for those who may reveal them)", "Item Barcode Details" in wbx and "****" in shared and f"BW{suffix}1" in shared)
check("…and hidden technical references (product and branch ids)", sb_tee in shared and BRANCH in shared)
SBH = ["Product Code", "Branch", "Available Stock / QTY", "Unit Cost", "Date As Of", "Notes", "System QTY"]
# Date As Of left blank = the business's own today (its time zone — not the test machine's UTC date).
today_sb = ""
future = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
bad_book = make_xlsx(SBH, [
    [codes[sb_tee], main_code_sb, 15, 100, today_sb, "", 12],
    [codes[sb_tee], main_code_sb, 16, 100, today_sb, "", 12],
    ["NOPE" + suffix, main_code_sb, 3, "", today_sb, "", ""],
    [codes[sb_cap], main_code_sb, 18, "", future, "", 20],
    [codes[sb_watch], main_code_sb, 3, "", today_sb, "", 2],
    [codes[sb_mug], main_code_sb, -1, "", today_sb, "", 8],
])
up = upload_xlsx("stock_balances", bad_book, name=f"bal-bad-{suffix}.xlsx")
msgs = " | ".join(m["message"] for r in up["rows"] for m in r["messages"])
check("roadmap 142: duplicate product × branch, unknown codes, future dates, negative quantities refused",
      up["batch"]["invalid_rows"] >= 5 and "already on row" in msgs and "No product with code" in msgs and "future" in msgs and "negative" in msgs, msgs[:400])
check("individually tracked stock is reconciled item by item, never by quantity", "tracked per item" in msgs and "item by item" in msgs)
r = call("POST", f"/onboarding/batches/{up['batch']['id']}/post", {"skip_invalid": True}, expect=422)
check("stock balances apply completely or not at all (invalid rows cannot be left out)", r["error"]["title"] == "Fix the invalid rows", r)
call("POST", f"/onboarding/batches/{up['batch']['id']}/cancel")
good = make_xlsx(SBH, [
    [codes[sb_tee], main_code_sb, 15, 110, today_sb, "Shelf recount", 12],
    [codes[sb_cap], main_code_sb, 18, "", today_sb, "", 20],
    [codes[sb_mug], main_code_sb, 8, "", today_sb, "", 8],
    [codes[sb_watch], main_code_sb, 2, "", today_sb, "", 2],
])
up = upload_xlsx("stock_balances", good, name=f"bal-good-{suffix}.xlsx")
rows = {r["data"]["product_id"]: r for r in up["rows"]}
check("preview: current, uploaded and difference for every row", rows[sb_tee]["data"]["current_qty"] == 12 and rows[sb_tee]["data"]["difference"] == 3
      and rows[sb_cap]["data"]["difference"] == -2 and rows[sb_mug]["data"]["change"] == "unchanged" and up["batch"]["invalid_rows"] == 0, [(r["data"].get("current_qty"), r["data"].get("difference")) for r in up["rows"]])
check("a different unit cost is flagged, never a silent revaluation", any(m["field"] == "unit_cost" and "not changed" in m["message"] for m in rows[sb_tee]["messages"]))
done = import_now(up["batch"]["id"], {})
lv = lambda pid: next(x for x in call("GET", f"/stock?q={codes[pid]}&branch_id={BRANCH}")["items"] if x["product_id"] == pid)["on_hand"]
check("roadmap 142: uploaded quantities are target balances (12 → 15, 20 → 18, 8 stays 8) — never added", lv(sb_tee) == 15 and lv(sb_cap) == 18 and lv(sb_mug) == 8, (lv(sb_tee), lv(sb_cap), lv(sb_mug)))
check("results: updated, unchanged and units added / removed", done["summary"]["updated"] == 2 and done["summary"]["unchanged"] == 2
      and done["summary"]["units_added"] == 3 and done["summary"]["units_removed"] == 2, done["summary"])
adjs = [a for a in call("GET", "/stock/adjustments?period=today&limit=100")["items"] if a.get("product_name") in (f"Balance Tee {suffix}", f"Balance Cap {suffix}")]
check("each change is an auditable count adjustment with the upload in its reason", len(adjs) >= 2 and all("Stock balance upload" in (a.get("reason") or "") for a in adjs), [a.get("reason") for a in adjs][:3])
aud = [a for a in call("GET", "/audit?period=today&limit=100&module=stock")["items"] if a["action"] == "balance_upload"]
check("audit: old balance, new balance, difference, effective date and the upload", any((a.get("before") or {}).get("quantity") == 12 and (a.get("after") or {}).get("quantity") == 15
      and (a.get("after") or {}).get("delta") == 3 and (a.get("after") or {}).get("effective_date") == rows[sb_tee]["data"]["as_of"] and (a.get("after") or {}).get("import_batch_id") == up["batch"]["id"] for a in aud), aud[:1])
r = upload_xlsx("stock_balances", good, name=f"bal-good-{suffix}.xlsx", expect=422)
check("the same workbook is never applied twice", r["error"]["title"] == "Already imported", r)
# An old sheet never overwrites newer movements
call("POST", "/sales", {"items": [{"product_id": sb_tee, "quantity": 1, "unit_price": 500}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
stale = upload_xlsx("stock_balances", make_xlsx(SBH, [[codes[sb_tee], main_code_sb, 20, "", today_sb, "late sheet", 15]]), name=f"bal-stale-{suffix}.xlsx")
check("a sheet downloaded before a sale is refused for that row (download a fresh sheet)", stale["batch"]["invalid_rows"] == 1 and "Stock changed since" in stale["rows"][0]["messages"][0]["message"], stale["rows"][0]["messages"])
call("POST", f"/onboarding/batches/{stale['batch']['id']}/cancel")
# Without the hidden snapshot, the balance seen at upload is pinned until it is applied
pinned = upload_xlsx("stock_balances", make_xlsx(["Product Code", "Branch", "Available Stock / QTY"], [[codes[sb_tee], main_code_sb, 30]]), name=f"bal-pin-{suffix}.xlsx")
call("POST", "/sales", {"items": [{"product_id": sb_tee, "quantity": 1, "unit_price": 500}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
r = call("POST", f"/onboarding/batches/{pinned['batch']['id']}/post", {})
pr = r
for _ in range(100):
    pr = call("GET", f"/onboarding/batches/{pinned['batch']['id']}/progress")
    if pr["status"] != "posting":
        break
    time.sleep(0.1)
check("a sale between upload and apply stops the stale upload (nothing overwritten)", pr["status"] == "failed" and lv(sb_tee) == 13, (pr["status"], pr.get("error"), lv(sb_tee)))
# A past balance cannot be applied over later movements
past = (datetime.date.today() - datetime.timedelta(days=2)).isoformat()
r = upload_xlsx("stock_balances", make_xlsx(SBH, [[codes[sb_cap], main_code_sb, 17, "", past, "", 18]]), name=f"bal-past-{suffix}.xlsx")
check("a historical Date As Of before later stock movements is refused (controlled adjustment instead)", "after" in r["rows"][0]["messages"][0]["message"], r["rows"][0]["messages"])
call("POST", f"/onboarding/batches/{r['batch']['id']}/cancel")
# Branch access and permissions
sb_roles = {x["name"]: x["id"] for x in call("GET", "/roles")}
sk_mail = f"stk{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"Store {suffix}", "email": sk_mail, "pin": "4321", "role_id": sb_roles["Storekeeper"], "all_branches": False, "branch_ids": [BRANCH]})
SK = call("POST", "/auth/login", {"email": sk_mail, "pin": "4321"})["token"]
sk_tpl = urllib.request.urlopen(urllib.request.Request(BASE + "/api/onboarding/stock_balances/template", headers={"Authorization": "Bearer " + SK, "X-Branch-Id": BRANCH})).read()
sk_shared = _zf.ZipFile(_io.BytesIO(sk_tpl)).read("xl/sharedStrings.xml").decode()
check("without permission to reveal, item barcodes are masked everywhere in the sheet", f"BW{suffix}1" not in sk_shared and "****" in sk_shared and b2 not in sk_shared)
b2_code = next(b["code"] for b in call("GET", "/branches") if b["id"] == b2)
r = upload_xlsx("stock_balances", make_xlsx(SBH, [[codes[sb_mug], b2_code, 4, "", today_sb, "", 0]]), name=f"bal-b2-{suffix}.xlsx", token=SK)
check("a branch the person does not work at is refused", "do not work at" in r["rows"][0]["messages"][0]["message"], r["rows"][0]["messages"])
sp_mail = f"tillsb{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"Till SB {suffix}", "email": sp_mail, "pin": "4321", "role_id": sb_roles["Salesperson"], "all_branches": True, "branch_ids": []})
SPT = call("POST", "/auth/login", {"email": sp_mail, "pin": "4321"})["token"]
call("GET", "/onboarding/stock_balances/template", token=SPT, expect=403)
upload_xlsx("stock_balances", good, name="x.xlsx", token=SPT, expect=403)
check("people who may not adjust stock cannot download or upload balances", True)
lst = call("GET", "/onboarding/stock_balances/batches")
check("Stock → Stock balances lists the uploads with their results", any(b["status"] == "posted" and (b.get("summary") or {}).get("updated") == 2 for b in lst["batches"]), [b["status"] for b in lst["batches"]][:5])
# Maker-checker: where stock adjustments need approval, so does a balance upload
call("PUT", "/settings/workflows/stock.adjust", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
ap = upload_xlsx("stock_balances", make_xlsx(SBH, [[codes[sb_mug], main_code_sb, 9, "", today_sb, "", 8]]), name=f"bal-ap-{suffix}.xlsx")
r = call("POST", f"/onboarding/batches/{ap['batch']['id']}/post", {})
check("roadmap 142: an approval workflow on stock adjustments holds the upload for approval", r["status"] == "pending_approval" and lv(sb_mug) == 8, r)
call("PUT", "/settings/workflows/stock.adjust", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})

step("Roadmap 106: loyalty earned on the payable amount; redemption window, minimum and the 50% cap")
cfg106 = call("GET", "/settings")["settings"]
orig106 = json.loads(json.dumps(cfg106))
cfg106["loyalty"].update({"enabled": True, "threshold": 1000, "points_per": 1, "min_spend": 0, "point_value": 1, "redemption_enabled": True,
                          "min_redemption_points": 10, "redemption_window_open": True, "redemption_opens_at": None, "redemption_closes_at": None,
                          "max_redemption_percent": 50, "earn_base": "net", "earn_on_redeemed": False, "rounding": "down", "redemption_needs_approval": False})
call("PUT", "/settings", cfg106)
for bad_, why in [({"max_redemption_percent": 60}, "above 50%"), ({"earn_base": "list"}, "unknown base"),
                  ({"redemption_opens_at": "2026-12-02T00:00:00Z", "redemption_closes_at": "2026-12-01T00:00:00Z"}, "closes before it opens")]:
    call("PUT", "/settings", {**cfg106, "loyalty": {**cfg106["loyalty"], **bad_}}, expect=400)
    check(f"loyalty settings refused: {why}", True)
lp106 = call("POST", "/products", {"name": f"Loyalty Sofa {suffix}", "marked_price": 100000, "max_discount": 10000, "cost_price": 60000})["result"]["id"]
call("POST", "/stock/receive", {"product_id": lp106, "quantity": 10, "cost_price": 60000})
m106 = "07" + str(int(time.time() * 7))[-8:]
sale106 = lambda extra=None, price=100000, token=None: call("POST", "/sales", {"customer": {"mobile": m106, "first_name": "Wanjiru"},
    "items": [{"product_id": lp106, "quantity": 1, "unit_price": price}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4()), **(extra or {})}, token=token)
s1 = sale106(price=95000)["sale"]
check("brief example: 100,000 − 5,000 discount = 95,000 payable → 95 points", s1["points_earned"] == 95 and float(s1["discount_total"]) == 5000, (s1["points_earned"], s1["discount_total"]))
call("PUT", "/settings", {**cfg106, "loyalty": {**cfg106["loyalty"], "earn_base": "gross"}})
s2 = sale106(price=95000)["sale"]
check("gross base (when chosen): 100 points before the discount", s2["points_earned"] == 100, s2["points_earned"])
call("PUT", "/settings", {**cfg106, "loyalty": {**cfg106["loyalty"], "point_value": 1000}})
c106 = s1["customer"]["id"]
r = call("POST", "/sales", {"customer_id": c106, "items": [{"product_id": lp106, "quantity": 1, "unit_price": 100000}],
                            "payment": {"method": "cash"}, "redeem_points": 51, "client_ref": str(uuid.uuid4())}, expect=422)
check("points can never pay more than 50% (51 × 1,000 on 100,000)", "at most 50%" in r["error"]["message"], r)
s3 = call("POST", "/sales", {"customer_id": c106, "items": [{"product_id": lp106, "quantity": 1, "unit_price": 100000}],
                             "payment": {"method": "cash"}, "redeem_points": 50, "client_ref": str(uuid.uuid4())})["sale"]
check("exactly 50% redeemed: 50,000 by points, 50,000 by cash", float(s3["redeemed_value"]) == 50000 and float(s3["total"]) == 50000, (s3["redeemed_value"], s3["total"]))
check("no points earned on the part paid with points (50 on the 50,000 paid)", s3["points_earned"] == 50, s3["points_earned"])
call("PUT", "/settings", {**cfg106, "loyalty": {**cfg106["loyalty"], "point_value": 1000, "redemption_window_open": False}})
redeem106 = lambda pts=5, expect=200: call("POST", "/sales", {"customer_id": c106, "items": [{"product_id": lp106, "quantity": 1, "unit_price": 100000}],
                                                               "payment": {"method": "cash"}, "redeem_points": pts, "client_ref": str(uuid.uuid4())}, expect=expect)
r = redeem106(expect=422)
check("window closed: points cannot be redeemed", "window is closed" in r["error"]["message"], r)
r = call("POST", f"/customers/{c106}/redeem", {"points": 5, "notes": "gift"}, expect=422)
check("window closed: no redemption outside a sale either", "window is closed" in r["error"]["message"], r)
cv106 = call("GET", f"/customers/{c106}")
check("window closed: points still visible", cv106.get("customer", cv106)["points_available"] > 0, cv106.get("customer", cv106)["points_available"])
future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
call("PUT", "/settings", {**cfg106, "loyalty": {**cfg106["loyalty"], "point_value": 1000, "redemption_opens_at": future}})
r = redeem106(expect=422)
check("scheduled window not open yet: refused", "not opened yet" in r["error"]["message"], r)
call("PUT", "/settings", {**cfg106, "loyalty": {**cfg106["loyalty"], "point_value": 1000, "min_redemption_points": 100000}})
r = redeem106(expect=422)
check("below the minimum balance: refused", "minimum balance" in r["error"]["message"], r)
call("PUT", "/settings", {**cfg106, "loyalty": {**cfg106["loyalty"], "point_value": 1000, "redemption_needs_approval": True}})
sp106 = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
sp_mail = f"cashier106{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Cashier 106", "email": sp_mail, "pin": "4321", "role_id": sp106, "all_branches": True, "branch_ids": []})
SP106 = call("POST", "/auth/login", {"email": sp_mail, "pin": "4321"})["token"]
body106 = {"customer_id": c106, "items": [{"product_id": lp106, "quantity": 1, "unit_price": 100000}], "payment": {"method": "cash"}, "redeem_points": 5}
r = call("POST", "/sales", {**body106, "client_ref": str(uuid.uuid4())}, token=SP106, expect=422)
check("approval required: a cashier's redemption asks for a supervisor", "supervisor" in r["error"]["message"], r)
ok106 = call("POST", "/sales", {**body106, "client_ref": str(uuid.uuid4()), "supervisor": {"email": EMAIL, "pin": PIN}}, token=SP106)["sale"]
check("approved by a supervisor: redeemed", int(ok106["redeemed_points"]) == 5, ok106["redeemed_points"])
call("PUT", "/settings", orig106)

step("Roadmap 107: split payments (cash + M-Pesa + points) and partial payment left on credit")
cfg107 = call("GET", "/settings")["settings"]
orig107 = json.loads(json.dumps(cfg107))
cfg107["loyalty"].update({"enabled": True, "threshold": 1000, "points_per": 1, "min_spend": 0, "point_value": 1000, "redemption_enabled": True,
                          "min_redemption_points": 1, "redemption_window_open": True, "redemption_opens_at": None, "redemption_closes_at": None,
                          "max_redemption_percent": 50, "earn_base": "net", "earn_on_redeemed": False, "rounding": "down", "redemption_needs_approval": False})
cfg107["sales"]["mpesa_manual_confirmation"] = True
call("PUT", "/settings", cfg107)
tv107 = call("POST", "/products", {"name": f"Split TV {suffix}", "marked_price": 100000, "cost_price": 70000})["result"]["id"]
call("POST", "/stock/receive", {"product_id": tv107, "quantity": 10, "cost_price": 70000})
on_hand107 = lambda: call("GET", f"/stock?q=Split TV {suffix}")["items"][0]["on_hand"]
m107 = "07" + str(int(time.time() * 11))[-8:]
# Give the customer points to redeem: a first sale earns 100.
first107 = call("POST", "/sales", {"customer": {"mobile": m107, "first_name": "Achieng"}, "items": [{"product_id": tv107, "quantity": 1, "unit_price": 100000}],
                                   "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]
c107 = first107["customer"]["id"]
code107 = "QS" + uuid.uuid4().hex[:8].upper()
split = lambda parts, extra=None, expect=200, **kw: call("POST", "/sales", {"customer_id": c107, "items": [{"product_id": tv107, "quantity": 1, "unit_price": 100000}],
                                                             "payment": {"method": "split"}, "payments": parts, "client_ref": str(uuid.uuid4()), **(extra or {})}, expect=expect, **kw)
r = split([{"method": "cash", "amount": 70000}, {"method": "mpesa", "amount": 40000, "reference": code107}], expect=422)
check("split: more than the payable is refused", "more than" in r["error"]["message"], r)
r = split([{"method": "cash", "amount": 20000}], expect=422)
check("split: an unpaid remainder needs to be allocated or put on credit", "still to be paid" in r["error"]["message"], r)
r = split([{"method": "cash", "amount": 50000}, {"method": "cash", "amount": 50000}], expect=422)
check("split: each method once per sale", "once" in r["error"]["message"], r)
before107 = on_hand107()
s107 = split([{"method": "cash", "amount": 20000}, {"method": "mpesa", "amount": 40000, "reference": code107}], {"redeem_points": 40})
sd107 = s107["sale"]
check("brief example: 40,000 points + 20,000 cash + 40,000 M-Pesa = 100,000; paid in full",
      float(sd107["redeemed_value"]) == 40000 and float(sd107["total"]) == 60000 and sd107["payment_method"] == "split" and sd107["payment_status"] == "paid", sd107)
check("each part recorded separately", sorted((p_["method"], float(p_["amount"])) for p_ in s107["payments"]) == [("cash", 20000.0), ("mpesa", 40000.0)], s107["payments"])
check("points earned only on the 60,000 not paid with points", sd107["points_earned"] == 60, sd107["points_earned"])
check("stock leaves once for the sale", on_hand107() == before107 - 1)
rcp107 = call("GET", f"/sales/{sd107['id']}/receipts")
snap107 = json.dumps(rcp107)
check("receipt lists both payments and the points", "Split payment" in snap107 and "M-Pesa" in snap107 and "Cash" in snap107, snap107[:300])
r = split([{"method": "mpesa", "amount": 100000, "reference": code107}], expect=422)
check("an M-Pesa code already used is refused", "already used" in r["error"].get("title", "") + r["error"]["message"], r)
# Partial payment, the rest on credit
before107 = on_hand107()
r = call("POST", "/sales", {"items": [{"product_id": tv107, "quantity": 1, "unit_price": 100000}], "payment": {"method": "split"},
                            "payments": [{"method": "cash", "amount": 30000}], "on_credit": True, "client_ref": str(uuid.uuid4())}, expect=422)
check("leaving a balance on credit needs a customer", "customer" in r["error"]["message"], r)
code107b = "QT" + uuid.uuid4().hex[:8].upper()
pc107 = split([{"method": "cash", "amount": 30000}, {"method": "mpesa", "amount": 20000, "reference": code107b}], {"on_credit": True, "due_date": (datetime.date.today() + datetime.timedelta(days=14)).isoformat()})
ps107 = pc107["sale"]
check("30,000 cash + 20,000 M-Pesa + 50,000 on credit: recorded as credit, partially paid",
      ps107["payment_method"] == "credit" and ps107["payment_status"] == "partially_paid" and float(ps107["amount_paid"]) == 50000, ps107)
check("the credit is linked to the sale with its 50,000 balance and both payments", pc107["credit"] and float(pc107["credit"]["balance"]) == 50000, pc107.get("credit"))
check("stock leaves once", on_hand107() == before107 - 1)
cr107 = pc107["credit"]["id"]
call("POST", f"/credit/{cr107}/payments", {"amount": 50000, "method": "cash"})
check("repaying the credit moves no stock", on_hand107() == before107 - 1)
check("repaid in full: the sale shows paid", call("GET", f"/sales/{ps107['id']}")["sale"]["payment_status"] == "paid")
pcoll = call("GET", "/reports/payments_collected?period=today")["rows"]
cash_row = next((x for x in pcoll if x["method"] == "cash"), {})
check("Payments Collected separates credit repayments from money taken at the sale", float(cash_row.get("repayments", 0)) >= 50000 and float(cash_row.get("at_sale", 0)) >= 50000, cash_row)
srep = call("GET", "/reports/sales?period=today")["rows"]
row107 = next(x for x in srep if x["receipt_no"] == sd107["receipt_no"])
check("Sales report: points value, paid and payment status", float(row107["points_value"]) == 40000 and row107["payment_status"] == "paid", row107)
# Offline: split payments need a connection
r = call("POST", "/sales", {"items": [{"product_id": tv107, "quantity": 1, "unit_price": 100000}], "payment": {"method": "split"},
                            "payments": [{"method": "cash", "amount": 100000}], "client_ref": str(uuid.uuid4()),
                            "offline_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, expect=422)
check("split payments are refused offline", r["error"].get("title") == "Needs a connection" and "split payments" in r["error"]["message"], r)
# Return: refunded the way most of it was paid (M-Pesa 40,000 over cash 20,000)
it107 = s107["items"][0]["id"]
call("POST", f"/sales/{sd107['id']}/return", {"items": [{"sale_item_id": it107, "quantity": 1}], "reason": "Faulty", "restock": True})
refund107 = [p_ for p_ in call("GET", f"/sales/{sd107['id']}")["payments"] if float(p_["amount"]) < 0]
check("a returned split sale is refunded by its main method by default", refund107 and refund107[0]["method"] == "mpesa", refund107)
call("PUT", "/settings", orig107)

step("Roadmap 108: the page people land on after signing in")
cfg108 = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**cfg108, "experience": {"landing": "/hack"}}, expect=400)
check("only known pages can be the landing page", True)
call("PUT", "/settings", {**cfg108, "experience": {"landing": "/pos"}})
check("business default saved: Record Sale", call("GET", "/auth/me")["settings"]["experience"]["landing"] == "/pos")
me108 = call("GET", "/auth/me")["user"]["preferences"]
call("PUT", "/auth/preferences", {**me108, "landing": "/nowhere"}, expect=400)
call("PUT", "/auth/preferences", {**me108, "landing": "/sales"})
check("personal choice saved (overrides the business default in the app)", call("GET", "/auth/me")["user"]["preferences"]["landing"] == "/sales")
call("PUT", "/auth/preferences", {**me108, "landing": ""})
call("PUT", "/settings", cfg108)

step("Roadmap 109: POS display and product list preferences")
cfg109 = call("GET", "/settings")["settings"]
check("defaults keep today's counter: compact cards, no images, prices shown, 2 / 4 columns",
      cfg109["sales"]["pos"] == {"style": "compact", "show_images": False, "tablet_columns": 2, "desktop_columns": 4, "show_prices": True, "show_stock": True, "images_first": True}
      and cfg109["product"]["list_show_images"] is False and cfg109["product"]["list_show_prices"] is True, (cfg109["sales"]["pos"], cfg109["product"]))
for bad_, why in [({"style": "carousel"}, "unknown style"), ({"tablet_columns": 5}, "too many tablet columns"), ({"desktop_columns": 0}, "no desktop columns")]:
    call("PUT", "/settings", {**cfg109, "sales": {**cfg109["sales"], "pos": {**cfg109["sales"]["pos"], **bad_}}}, expect=400)
    check(f"POS display refused: {why}", True)
call("PUT", "/settings", {**cfg109, "sales": {**cfg109["sales"], "pos": {"style": "image", "show_images": True, "tablet_columns": 3, "desktop_columns": 5, "show_prices": False}},
                          "product": {**cfg109["product"], "list_show_images": True, "list_show_prices": False}})
me109 = call("GET", "/auth/me")["settings"]
check("saved and served to the app", me109["sales"]["pos"]["style"] == "image" and me109["sales"]["pos"]["show_prices"] is False and me109["product"]["list_show_images"] is True)
pp109 = call("GET", "/pos/products?all=true")
check("prices stay in the data for the cart and checkout (hiding is display only)", bool(pp109) and all(float(x["marked_price"]) >= 0 for x in pp109) and any(float(x["marked_price"]) > 0 for x in pp109))
call("PUT", "/settings", cfg109)

step("Roadmap 110: top-selling products first, by quantity, value or number of sales")
cfg110 = call("GET", "/settings")["settings"]
check("ranking on by default: quantity sold, this week", cfg110["sales"]["top_selling"] == {"enabled": True, "metric": "quantity", "period": "week"}, cfg110["sales"]["top_selling"])
call("PUT", "/settings", {**cfg110, "sales": {**cfg110["sales"], "top_selling": {"enabled": True, "metric": "units", "period": "week"}}}, expect=400)
check("unknown ranking metric refused", True)
rb110 = call("POST", "/branches", {"name": f"Ranking {suffix}", "code": f"RK{suffix}"})["id"]
mk110 = lambda n, price: call("POST", "/products", {"name": f"Rank {n} {suffix}", "marked_price": price, "cost_price": 1})["result"]["id"]
pa, pb, pc, pd = mk110("A", 100), mk110("B", 100), mk110("C", 10000), mk110("D", 100)
for pid in (pa, pb, pc, pd):
    call("POST", "/stock/receive", {"product_id": pid, "branch_id": rb110, "quantity": 50, "cost_price": 1}, branch=rb110)
sell110 = lambda pid, qty, price: call("POST", "/sales", {"items": [{"product_id": pid, "quantity": qty, "unit_price": price}], "payment": {"method": "cash"},
                                                            "client_ref": str(uuid.uuid4())}, branch=rb110)
sa = sell110(pa, 5, 100)                                   # A: 5 units, 1 sale, 500
for _ in range(3):
    sell110(pb, 1, 100)                                    # B: 3 units, 3 sales, 300
sell110(pc, 2, 10000)                                      # C: 2 units, 1 sale, 20,000
sd = sell110(pd, 10, 100)                                  # D: cancelled below — never counts
call("POST", f"/sales/{sd['sale']['id']}/cancel", {"reason": "Rung up by mistake"}, branch=rb110)
def ranks110(metric):
    call("PUT", "/settings", {**cfg110, "sales": {**cfg110["sales"], "top_selling": {"enabled": True, "metric": metric, "period": "week"}}})
    rows = call("GET", f"/pos/products?branch_id={rb110}&all=true", branch=rb110)
    return {x["id"]: x.get("rank") for x in rows if x["id"] in (pa, pb, pc, pd)}, [x["id"] for x in rows]
r, order = ranks110("quantity")
check("quantity sold: A (5) gold, B (3) silver, C (2) bronze; the cancelled sale never counts", (r[pa], r[pb], r[pc], r[pd]) == (1, 2, 3, None), r)
check("ranked products come first", order[:3] == [pa, pb, pc], order[:4])
r, _ = ranks110("sales")
check("number of completed sales: B (3 receipts) first", r[pb] == 1 and r[pd] is None, r)
r, _ = ranks110("value")
check("sales value: C (20,000) first, then A (500), then B (300)", (r[pc], r[pa], r[pb]) == (1, 2, 3), r)
it_a = sa["items"][0]["id"]
call("POST", f"/sales/{sa['sale']['id']}/return", {"items": [{"sale_item_id": it_a, "quantity": 4}], "reason": "Returned", "restock": True}, branch=rb110)
r, _ = ranks110("quantity")
check("returns count against a product (A now 1 unit: last)", (r[pb], r[pc], r[pa]) == (1, 2, 3), r)
srch = call("GET", f"/pos/products?branch_id={rb110}&all=true&q=Rank", branch=rb110)
check("searching keeps the search order (no ranking applied)", all(x.get("rank") is None for x in srch), [x.get("rank") for x in srch][:5])
call("PUT", "/settings", {**cfg110, "sales": {**cfg110["sales"], "top_selling": {"enabled": False, "metric": "quantity", "period": "week"}}})
off = call("GET", f"/pos/products?branch_id={rb110}&all=true", branch=rb110)
check("ranking off: the usual order, no stars", all(x.get("rank") is None for x in off))
call("PUT", "/settings", cfg110)

step("Roadmap 112: branding settings and the business logo")
cfg112 = call("GET", "/settings")["settings"]
check("business branding off by default; logo places default as briefed",
      cfg112["branding"] == {"enabled": False, "login": True, "login_marketing": False, "sidebar": True, "dashboard": True, "pos": True,
                             "documents": True, "customer": True, "website": True, "favicon": False}, cfg112["branding"])
r = upload_file("/settings/logo", b"<svg onload=alert(1)>", "logo.png", "image/png", expect=400)
check("a logo is checked by its bytes: a script-carrying file claiming to be PNG is refused", "PNG, JPEG or WebP" in r["error"]["message"], r)
up112 = upload_file("/settings/logo", tiny_png(), "logo.png", "image/png")
slug112 = call("GET", "/settings")["profile"]["slug"]
lr = urllib.request.urlopen(urllib.request.Request(BASE + f"/api/public/{slug112}/logo"))
etag112 = lr.headers.get("ETag")
check("the logo is served as an image with a fingerprint, re-checked rather than cached blindly",
      lr.headers.get("Content-Type") == "image/png" and etag112 and "no-cache" in lr.headers.get("Cache-Control", "") and lr.headers.get("X-Content-Type-Options") == "nosniff",
      dict(lr.headers))
try:
    urllib.request.urlopen(urllib.request.Request(BASE + f"/api/public/{slug112}/logo", headers={"If-None-Match": etag112}))
    not_modified = False
except urllib.error.HTTPError as e:
    not_modified = e.code == 304
check("an unchanged logo is not downloaded again (304)", not_modified)
upload_file("/settings/logo", tiny_png((0, 128, 255)), "logo2.png", "image/png")
etag_new = urllib.request.urlopen(urllib.request.Request(BASE + f"/api/public/{slug112}/logo")).headers.get("ETag")
check("a new logo gets a new fingerprint (shown at once, never a stale copy)", etag_new and etag_new != etag112)
call("PUT", "/settings", {**cfg112, "branding": {**cfg112["branding"], "enabled": True, "favicon": True}})
check("branding saved", call("GET", "/auth/me")["settings"]["branding"]["enabled"] is True)
au112 = call("GET", "/audit?period=today&limit=300&module=settings")["items"]
check("logo changes are audited (previous and new)", any(a["action"] == "logo_updated" for a in au112))
call("DELETE", "/settings/logo")
try:
    urllib.request.urlopen(urllib.request.Request(BASE + f"/api/public/{slug112}/logo"))
    gone = False
except urllib.error.HTTPError as e:
    gone = e.code == 404
check("removing the logo: S'Shop branding is used (no logo served), audited", gone and any(a["action"] == "logo_removed" for a in call("GET", "/audit?period=today&limit=300&module=settings")["items"]))
sp112 = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
s112 = f"brand{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Brand Clerk", "email": s112, "pin": "4321", "role_id": sp112, "all_branches": True, "branch_ids": []})
S112 = call("POST", "/auth/login", {"email": s112, "pin": "4321"})["token"]
upload_file("/settings/logo", tiny_png(), "logo.png", "image/png", expect=403, token=S112)
check("only people who manage the business can change the logo", True)
call("PUT", "/settings", cfg112)

step("Roadmap 113: the business logo where the business chose it")
cfg113 = call("GET", "/settings")["settings"]
upload_file("/settings/logo", tiny_png((10, 120, 60)), "logo.png", "image/png")
slug113 = call("GET", "/settings")["profile"]["slug"]
logo113 = call("GET", "/auth/me")["tenant"]["logo_url"] or ""
check("the app's logo address carries its fingerprint (a new logo never shows from an old copy)", f"/api/public/{slug113}/logo?v=" in logo113, logo113)
check("branding off: customer pages keep the logo exactly as before", call("GET", f"/portal/{slug113}", token="none")["logo_url"])
pb113 = call("GET", f"/public/{slug113}/branding", token="none", branch="none")
check("branding off: the sign-in screens stay S'Shop", pb113["logo_url"] is None and pb113["marketing"] is False, pb113)
def manifest113():
    try:
        with urllib.request.urlopen(BASE + f"/api/public/{slug113}/manifest.webmanifest") as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None
check("branding off: no business app icon (S'Shop's stays)", manifest113()[0] == 404)
call("POST", "/stock/receive", {"product_id": lp106, "quantity": 2, "cost_price": 60000})
def receipt113():
    s = call("POST", "/sales", {"items": [{"product_id": lp106, "quantity": 1, "unit_price": 100000}], "payment": {"method": "cash"},
                                "client_ref": str(uuid.uuid4())})["sale"]
    return call("GET", f"/sales/{s['id']}/receipts")["items"][0]
check("branding off: receipts keep the logo as before", receipt113()["snapshot"]["business"]["logo"])
call("PUT", "/settings", {**cfg113, "branding": {**cfg113["branding"], "enabled": True, "login_marketing": True, "favicon": True,
                                                   "customer": False, "documents": False}})
pb113 = call("GET", f"/public/{slug113}/branding", token="none", branch="none")
check("branding on: the sign-in icon (and the large logo on the business's own address) is the business logo",
      (pb113["logo_url"] or "").startswith(f"/api/public/{slug113}/logo?v=") and pb113["marketing"] is True, pb113)
st113, mf113 = manifest113()
check("favicon switched on: the installed-app manifest uses the business logo and name",
      st113 == 200 and mf113["icons"][0]["src"].startswith(f"/api/public/{slug113}/logo") and mf113["name"], mf113)
check("customer pages switched off: S'Shop branding there", call("GET", f"/portal/{slug113}", token="none")["logo_url"] is None)
check("receipts switched off: new receipts carry no business logo", receipt113()["snapshot"]["business"]["logo"] is None)
call("PUT", "/settings", {**cfg113, "branding": {**cfg113["branding"], "enabled": True, "login": False, "customer": True, "documents": True}})
check("sign-in switched off: S'Shop there", call("GET", f"/public/{slug113}/branding", token="none", branch="none")["logo_url"] is None)
rc113 = receipt113()
check("receipts switched on: the business logo on new receipts", rc113["snapshot"]["business"]["logo"])
em113 = f"brand{suffix.lower()}@sshop.test"
call("POST", f"/receipts/{rc113['id']}/email", {"to": em113, "pdf": base64.b64encode(b"%PDF-1.4\n% receipt\n").decode()})
m113 = mails_to(em113)
check("customer emails switched on: the receipt email is headed by the business logo, Powered by S'Shop kept",
      m113 and "/api/receipt-assets/" in m113[-1].get("html", "") and "Powered by S'Shop" in m113[-1].get("html", ""), m113[-1].get("html", "")[:300] if m113 else None)
call("GET", f"/public/nosuch{suffix.lower()}/branding", token="none", branch="none", expect=404)
check("an unknown business address shows S'Shop (nothing revealed)", True)
call("PUT", "/settings", cfg113)
call("DELETE", "/settings/logo")

step("Roadmap 114: POS stock count and products with images first")
cfg114 = call("GET", "/settings")["settings"]
check("stock count shown and images first by default", cfg114["sales"]["pos"]["show_stock"] is True and cfg114["sales"]["pos"]["images_first"] is True, cfg114["sales"]["pos"])
tag114 = f"Pic{suffix}"
plain114 = call("POST", "/products", {"name": f"{tag114} Alpha", "marked_price": 100})["result"]["id"]
photo114 = call("POST", "/products", {"name": f"{tag114} Beta", "marked_price": 100})["result"]["id"]
empty114 = call("POST", "/products", {"name": f"{tag114} Aaron", "marked_price": 100})["result"]["id"]
for pid in (plain114, photo114):
    call("POST", "/stock/receive", {"product_id": pid, "quantity": 5, "cost_price": 50})
upload_file(f"/products/{photo114}/photos", tiny_png(), "p.png", "image/png")
upload_file(f"/products/{empty114}/photos", tiny_png((0, 0, 255)), "p.png", "image/png")
order114 = lambda: [x["id"] for x in call("GET", f"/pos/products?q={tag114}&all=true")]
check("images first: in-stock products with a photo before those without; out of stock stays last",
      order114() == [photo114, plain114, empty114], order114())
call("PUT", "/settings", {**cfg114, "sales": {**cfg114["sales"], "pos": {**cfg114["sales"]["pos"], "images_first": False, "show_stock": False}}})
check("images first off: the previous order (sellable first, then by name)", order114() == [plain114, photo114, empty114], order114())
check("stock count off is saved for the app (the number is hidden; stock rules unchanged)",
      call("GET", "/auth/me")["settings"]["sales"]["pos"]["show_stock"] is False)
call("PUT", "/settings", cfg114)

step("Roadmap 115: editable sale date and product-level dates")
import datetime as _dt
today115 = _dt.date.fromisoformat(call("GET", "/dashboard?period=today")["today"])
d5, d2, d30 = (today115 - _dt.timedelta(days=n) for n in (5, 2, 30))
bd115 = call("POST", "/products", {"name": f"Backdate Lamp {suffix}", "marked_price": 500})["result"]["id"]
call("POST", "/stock/receive", {"product_id": bd115, "quantity": 5, "cost_price": 300})
sale115 = lambda body, **kw: call("POST", "/sales", {"items": [{"product_id": bd115, "quantity": 1, "unit_price": 500}],
                                                     "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4()), **body}, **kw)
r = sale115({"sale_date": str(today115 + _dt.timedelta(days=1))}, expect=422)
check("a future sale date is refused", "future" in r["error"]["message"], r)
r = sale115({"items": [{"product_id": bd115, "quantity": 1, "unit_price": 500, "sale_date": str(today115 + _dt.timedelta(days=3))}]}, expect=422)
check("a future product date is refused", "future" in r["error"]["message"], r)
r = sale115({"sale_date": str(d5)}, expect=422)
check("a backdated sale never makes past stock negative (stock received today)", r["error"]["title"] == "Not enough stock on that date", r)
call("POST", "/stock/receive", {"product_id": bd115, "quantity": 5, "cost_price": 300, "date_received": str(d30)})
s115 = sale115({"sale_date": str(d5)})["sale"]
det115 = call("GET", f"/sales/{s115['id']}")
check("backdated sale: effective date saved, real entry time kept",
      det115["sale"]["business_date"] == str(d5) and det115["sale"]["backdated"] is True and det115["sale"]["created_at"][:10] >= str(today115 - _dt.timedelta(days=1)), det115["sale"])
mv115 = [m for m in call("GET", f"/stock/movements?from={d5}&to={d5}&product_id={bd115}&limit=50")["items"] if m["ref_id"] == s115["id"]]
check("its stock movement is dated the sale date, recorded once", len(mv115) == 1 and mv115[0]["occurred_on"] == str(d5), mv115)
rc115 = call("GET", f"/sales/{s115['id']}/receipts")["items"][0]["snapshot"]
check("the receipt shows the sale date (and keeps when it was recorded)", rc115["sale_date"] == str(d5) and rc115["at"], rc115.get("sale_date"))
au115 = [a for a in call("GET", "/audit?period=today&limit=300&module=sales")["items"] if a["entity_id"] == s115["id"]]
check("backdating is in the audit trail", au115 and (au115[0].get("after") or {}).get("sale_date") == str(d5), au115[:1])
# One cart, three dates: the sale on d5, one line on d2, one line today.
mix = call("POST", "/sales", {"sale_date": str(d5), "client_ref": str(uuid.uuid4()), "payment": {"method": "cash"},
                              "items": [{"product_id": bd115, "quantity": 1, "unit_price": 500},
                                        {"product_id": bd115, "quantity": 1, "unit_price": 450, "sale_date": str(d2)},
                                        {"product_id": bd115, "quantity": 1, "unit_price": 400, "sale_date": str(today115)}]})["sale"]
items115 = {float(i["unit_price"]): i.get("sale_date") for i in call("GET", f"/sales/{mix['id']}")["items"]}
check("each product keeps its own date in one sale", items115 == {500.0: None, 450.0: str(d2), 400.0: str(today115)}, items115)
lb2 = call("GET", f"/leaderboards/products?from={d2}&to={d2}&metric=revenue&limit=100")["items"]
check("product reports count a line on its own date", any(x["id"] == bd115 and float(x["revenue"]) == 450 for x in lb2), [x for x in lb2 if x["id"] == bd115])
pay115 = call("GET", f"/sales?from={d5}&to={d5}&limit=200")["items"]
check("the sale (receipt and payment) stays on the main sale date", any(x["id"] == mix["id"] for x in pay115))
mvd2 = [m for m in call("GET", f"/stock/movements?from={d2}&to={d2}&product_id={bd115}&limit=50")["items"] if m["ref_id"] == mix["id"]]
check("stock moves on each line's date", len(mvd2) == 1, mvd2)
sp115 = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
e115 = f"dates{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Date Clerk", "email": e115, "pin": "4321", "role_id": sp115, "all_branches": True, "branch_ids": []})
S115 = call("POST", "/auth/login", {"email": e115, "pin": "4321"})["token"]
sale115({"sale_date": str(d2)}, token=S115, expect=403)
check("only people allowed to backdate may choose an earlier date", True)
check("a sale on today's date needs no special right", sale115({"sale_date": str(today115)}, token=S115)["sale"]["id"])
check("catalogue: the backdating permission exists", any(p_[0] == "sales.backdate" for g in call("GET", "/permissions") for p_ in g["permissions"]))

step("Roadmap 118: the Current Branch is checked by the server for every request")
b118 = call("POST", "/branches", {"name": f"Pop-up {suffix}", "code": f"PU{suffix}"})["id"]
sp118 = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
e118 = f"branch{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Branch Clerk", "email": e118, "pin": "4321", "role_id": sp118, "all_branches": False, "branch_ids": [BRANCH, b118]})
S118 = call("POST", "/auth/login", {"email": e118, "pin": "4321"})["token"]
check("signing in returns the branches the person may use (to choose from)",
      sorted(x["id"] for x in call("GET", "/auth/me", token=S118)["branches"]) == sorted([BRANCH, b118]))
other118 = me2["branches"][0]["id"]
r = call("GET", "/sales?period=today", token=S118, branch=other118, expect=403)
check("another business's branch is refused", "not assigned" in r["error"]["message"], r)
br118 = next(x for x in call("GET", "/branches") if x["id"] == b118)
call("PUT", f"/branches/{b118}", {**{k: br118[k] for k in ("name", "code", "location", "phone", "manager_id")}, "is_active": False})
check("a deactivated branch is no longer offered", [x["id"] for x in call("GET", "/auth/me", token=S118)["branches"]] == [BRANCH])
call("GET", "/sales?period=today", token=S118, branch=b118, expect=403)
check("a deactivated branch remembered on a device is refused by the server", True)

step("Roadmap 119: unknown API addresses answer 404")
for m119, path119 in (("GET", "/no-such-endpoint"), ("POST", "/no-such/action/here")):
    r = call(m119, path119, {} if m119 == "POST" else None, expect=404)
    check(f"{m119} {path119}: a JSON 404, never the app page", r["error"]["code"] == "not_found", r)
check("the app page still opens for screen addresses", urllib.request.urlopen(BASE + "/sales/history").status == 200)

step("Roadmap 121: closing the books")
import datetime as _dt
cfg121 = call("GET", "/settings")["settings"]
t121 = _dt.date.fromisoformat(call("GET", "/dashboard?period=today")["today"])
d121 = lambda n: str(t121 - _dt.timedelta(days=n))
bk121 = call("POST", "/products", {"name": f"Ledger Mug {suffix}", "marked_price": 300})["result"]["id"]
call("POST", "/stock/receive", {"product_id": bk121, "quantity": 10, "cost_price": 100, "date_received": d121(40)})
sell121 = lambda day, expect=200: call("POST", "/sales", {"items": [{"product_id": bk121, "quantity": 1, "unit_price": 300}], "payment": {"method": "cash"},
                                                          "client_ref": str(uuid.uuid4()), "sale_date": day}, expect=expect)
old121 = sell121(d121(12))["sale"]
r = call("PUT", "/settings", {**cfg121, "books": {"closed_until": str(t121)}}, expect=400)
check("only days that have ended can be closed (today's trading never blocked)", "yesterday" in r["error"]["message"], r)
call("PUT", "/settings", {**cfg121, "books": {"closed_until": d121(10)}})
check("books closed up to a date, saved", call("GET", "/settings")["settings"]["books"]["closed_until"] == d121(10))
r = sell121(d121(12), expect=422)
check("a sale cannot be backdated into the closed period", r["error"]["title"] == "Books closed", r)
check("a sale after the closing date is still possible", sell121(d121(5))["sale"]["id"])
check("today's sales are never blocked", call("POST", "/sales", {"items": [{"product_id": bk121, "quantity": 1, "unit_price": 300}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]["id"])
r = call("POST", f"/sales/{old121['id']}/cancel", {"reason": "Closed period check"}, expect=422)
check("a sale in the closed period cannot be cancelled", r["error"]["title"] == "Books closed", r)
r = call("POST", "/stock/receive", {"product_id": bk121, "quantity": 1, "cost_price": 100, "date_received": d121(15)}, expect=422)
check("stock cannot be received into the closed period", r["error"]["title"] == "Books closed", r)
cat121 = call("GET", "/expense-categories")[0]["id"]
r = call("POST", "/expenses", {"category_id": cat121, "amount": 100, "description": "Old fuel", "expense_date": d121(20)}, expect=422)
check("an expense cannot be recorded in the closed period", r["error"]["title"] == "Books closed", r)
sp121 = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
e121 = f"books{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Books Clerk", "email": e121, "pin": "4321", "role_id": sp121, "all_branches": True, "branch_ids": []})
S121 = call("POST", "/auth/login", {"email": e121, "pin": "4321"})["token"]
call("PUT", "/settings", {**cfg121, "books": {"closed_until": None}}, token=S121, expect=403)
check("only people who manage the business can open or close the books", True)
au121 = call("GET", "/audit?period=today&limit=300&module=settings")["items"]
check("closing the books is in the audit trail", any("books" in json.dumps(a.get("after") or {}) for a in au121))
call("PUT", "/settings", cfg121)
check("opening the books again allows the earlier date", sell121(d121(12))["sale"]["id"])

step("Roadmap 124: customer credit statement")
import datetime as _dt
t124 = _dt.date.fromisoformat(call("GET", "/dashboard?period=today")["today"])
st124 = call("POST", "/products", {"name": f"Statement Chair {suffix}", "marked_price": 1000})["result"]["id"]
call("POST", "/stock/receive", {"product_id": st124, "quantity": 10, "cost_price": 500, "date_received": str(t124 - _dt.timedelta(days=60))})
m124 = "07" + str(uuid.uuid4().int)[:8]
first124 = call("POST", "/sales", {"customer": {"mobile": m124, "first_name": "Wambui"}, "items": [{"product_id": st124, "quantity": 2, "unit_price": 1000}],
                                   "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4()), "sale_date": str(t124 - _dt.timedelta(days=30))})
c124 = first124["sale"]["customer"]["id"]
call("POST", f"/credit/{first124['credit']['id']}/payments", {"amount": 500, "method": "cash"})
second124 = call("POST", "/sales", {"customer_id": c124, "items": [{"product_id": st124, "quantity": 1, "unit_price": 1000}],
                                    "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
full124 = call("GET", f"/customers/{c124}/credit-statement")
kinds124 = [l["kind"] for l in full124["lines"]]
owed124 = sum(float(x["balance"]) for x in call("GET", f"/customers/{c124}")["credit"])
check("statement: every charge and payment with a running balance", kinds124 == ["charge", "payment", "charge"]
      and [float(l["balance"]) for l in full124["lines"]] == [2000.0, 1500.0, 2500.0], full124["lines"])
check("roadmap 126: each line carries its parts for the reader's language (payment method)",
      full124["lines"][1]["detail"] == "cash" and full124["lines"][0]["detail"] == "", full124["lines"][:2])
check("its closing balance equals what the customer owes", float(full124["closing_balance"]) == owed124 == 2500.0, (full124["closing_balance"], owed124))
check("what is still open, with due dates", len(full124["open"]) == 2 and all(o["due_date"] for o in full124["open"]), full124["open"])
recent124 = call("GET", f"/customers/{c124}/credit-statement?from={t124 - _dt.timedelta(days=10)}&to={t124}")
check("a period starts from its opening balance (the earlier sale), then today's payment and new sale",
      float(recent124["opening_balance"]) == 2000.0 and [l["kind"] for l in recent124["lines"]] == ["payment", "charge"]
      and float(recent124["closing_balance"]) == 2500.0, recent124)
call("GET", f"/customers/{c124}/credit-statement?from={t124}&to={t124 - _dt.timedelta(days=1)}", expect=400)
check("a period that ends before it starts is refused", True)
sp124 = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson")
e124 = f"stmt{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Statement Clerk", "email": e124, "pin": "4321", "role_id": sp124, "all_branches": True, "branch_ids": []})
S124 = call("POST", "/auth/login", {"email": e124, "pin": "4321"})["token"]
call("GET", f"/customers/{c124}/credit-statement", token=S124, expect=403)
check("only people who may see credit get statements", True)
call("GET", f"/customers/{uuid.uuid4()}/credit-statement", expect=404)
check("an unknown customer has no statement", True)

step("Roadmap 128: iPhone home screen (app and ordering link)")
slug128 = call("GET", "/settings")["profile"]["slug"]
def get128(path):
    with urllib.request.urlopen(urllib.request.Request(BASE + path)) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()
st, ct, body = get128("/manifest.webmanifest")
app128 = json.loads(body)
check("the app installs standalone from its own start page", app128["display"] == "standalone" and app128["start_url"] == "/" and app128["scope"] == "/", app128)
st, ct, body = get128("/")
check("older iPhones open the home-screen icon full screen", b'apple-mobile-web-app-capable" content="yes"' in body and b"apple-touch-icon" in body)
st, ct, body = get128(f"/api/public/{slug128}/order.webmanifest")
om128 = json.loads(body)
check("the ordering link installs as the business, opening on its ordering page",
      om128["start_url"] == f"/order/{slug128}" and om128["scope"] == f"/order/{slug128}" and om128["display"] == "standalone"
      and om128["name"] == call("GET", "/settings")["profile"]["name"] and "manifest" in ct, om128)
st, ct, body = get128(f"/api/public/{slug128}/touch-icon")
check("without a PNG / JPEG logo, the home-screen icon is S'Shop's (an iPhone-ready PNG)", st == 200 and body[:8] == b"\x89PNG\r\n\x1a\n", (st, ct))
upload_file("/settings/logo", tiny_png((200, 40, 40)), "logo.png", "image/png")
st, ct, body = get128(f"/api/public/{slug128}/touch-icon")
check("with a PNG logo, the home-screen icon is the business's logo", ct == "image/png" and body == tiny_png((200, 40, 40)), ct)
om128 = json.loads(get128(f"/api/public/{slug128}/order.webmanifest")[2])
check("its manifest uses the business logo too", om128["icons"][0]["src"].startswith(f"/api/public/{slug128}/logo"), om128["icons"])
call("DELETE", "/settings/logo")
try:
    urllib.request.urlopen(BASE + "/api/public/no-such-business/order.webmanifest")
    nb128 = 200
except urllib.error.HTTPError as e:
    nb128 = e.code
check("an unknown business has no ordering-link manifest", nb128 == 404)

step("Roadmap 105: users are invited; they set their own PIN; step-up for Quick PIN sessions")
iv_roles = {r_["name"]: r_["id"] for r_ in call("GET", "/roles")}
iv_mail = f"invitee{suffix.lower()}@sshop.test"
iv = call("POST", "/users", {"name": f"Invitee {suffix}", "email": iv_mail, "phone": "0712 345 678", "role_id": iv_roles["Salesperson"], "all_branches": True, "branch_ids": []})
check("a user is created without any PIN and invited by email", iv["status"] == "invitation" and iv["email_status"] == "sent", iv)
row = lambda: next(u for u in call("GET", "/users") if u["id"] == iv["id"])
check("listed as Invitation sent, with when the link expires", row()["status"] == "invitation_sent" and row()["invite_expires_at"], row())
exp111 = datetime.datetime.fromisoformat(row()["invite_expires_at"].replace("Z", "+00:00")) - datetime.datetime.now(datetime.timezone.utc)
check("roadmap 111: the invitation link expires in 10 minutes", datetime.timedelta(minutes=8) < exp111 <= datetime.timedelta(minutes=10, seconds=30), exp111)
call("POST", "/users", {"name": "Again", "email": iv_mail.upper(), "role_id": iv_roles["Salesperson"], "all_branches": True, "branch_ids": []}, expect=400)
check("the same email cannot be invited twice (no duplicate account)", True)
call("POST", "/auth/login", {"email": iv_mail, "pin": "1234"}, token="none", branch="none", expect=400)
check("nobody can sign in before the person sets their PIN", True)
first_link = call("POST", f"/users/{iv['id']}/invite", {"send_email": False})["link"]
second_link = call("POST", f"/users/{iv['id']}/invite", {"send_email": False})["link"]
tok = lambda l: l.split("#t=")[1]
bad_ = urllib.request.Request(BASE + "/api/auth/link", data=json.dumps({"token": tok(first_link)}).encode(), method="POST", headers={"Content-Type": "application/json"})
try:
    urllib.request.urlopen(bad_)
    first_ok = True
except urllib.error.HTTPError:
    first_ok = False
check("a new activation link ends the earlier one (single use, one at a time)", not first_ok)
old111 = call("POST", "/auth/link", {"token": tok(first_link)}, token="none", branch="none", expect=422)
check("a replaced invitation says it has expired and to ask for a new one", old111["error"]["title"] == "Invitation expired" and "administrator" in old111["error"]["message"], old111)
info = call("POST", "/auth/link", {"token": tok(second_link)}, token="none", branch="none")
check("the link opens the set-up page (email masked) and the user shows Activation pending", info["kind"] == "invite" and iv_mail not in json.dumps(info) and row()["status"] == "activation_pending", (info, row()["status"]))
call("POST", "/auth/set-pin", {"token": tok(second_link), "pin": "8642"}, token="none", branch="none")
reuse = urllib.request.Request(BASE + "/api/auth/set-pin", data=json.dumps({"token": tok(second_link), "pin": "9999"}).encode(), method="POST", headers={"Content-Type": "application/json"})
try:
    urllib.request.urlopen(reuse)
    reused = True
except urllib.error.HTTPError:
    reused = False
check("the set-up link works once", not reused)
used111 = call("POST", "/auth/link", {"token": tok(second_link)}, token="none", branch="none", expect=422)
check("a used invitation says so", used111["error"]["title"] == "Invitation already used", used111)
ivl = call("POST", "/auth/login", {"email": iv_mail, "pin": "8642"}, token="none", branch="none")
check("signs in with their own PIN; account Active; Quick PIN offered once", row()["status"] == "active" and ivl["profile"]["user"]["quick_pin_offer"] is True and not ivl["profile"]["user"]["must_change_pin"], ivl["profile"]["user"])
IV = {"token": ivl["token"], "branch": BRANCH}
call("POST", "/auth/quick-pin/offer/dismiss", {}, **IV)
check("Maybe later: not offered again", call("GET", "/auth/me", **IV)["user"]["quick_pin_offer"] is False)
r = call("POST", f"/users/{iv['id']}/invite", {"send_email": True}, expect=422)
check("an account already set up is not invited again", "already set up" in r["error"]["message"], r)
iv_audit = call("GET", "/audit?period=today&limit=300&module=users")["items"]
check("invitations audited, never a link or PIN", any(a["action"] == "invite_link_created" for a in iv_audit) and tok(second_link) not in json.dumps(iv_audit) and not mentions_word(iv_audit, 8642))
# Step-up: a Quick PIN session asked for a full sign-in continues after the full PIN is confirmed.
su_mail = f"stepup{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"Step Up {suffix}", "email": su_mail, "pin": "4321", "role_id": iv_roles["Tenant Administrator"], "all_branches": True, "branch_ids": []})
SF = {"token": call("POST", "/auth/login", {"email": su_mail, "pin": "4321"})["token"], "branch": BRANCH}
su_dev = call("PUT", "/auth/quick-pin", {"current_pin": "4321", "quick_pin": "2580", "device_name": "Office PC"}, **SF)
SQ = {"token": call("POST", "/auth/quick-login", {"device_token": su_dev["device_token"], "pin": "2580"}, token="none", branch="none")["token"], "branch": BRANCH}
body_ = {"name": f"Via Step Up {suffix}", "email": f"viastepup{suffix.lower()}@sshop.test", "role_id": iv_roles["Salesperson"], "all_branches": True, "branch_ids": []}
r = call("POST", "/users", body_, **SQ, expect=422)
check("creating a user from a Quick PIN session asks for a full sign-in (nothing created)", r["error"]["title"] == "Full sign-in needed" and not any(u["email"] == body_["email"] for u in call("GET", "/users")), r)
r = call("POST", "/auth/step-up", {"pin": "2580"}, **SQ, expect=400)
check("the Quick PIN is not accepted as the full sign-in", True)
up = call("POST", "/auth/step-up", {"pin": "4321"}, **SQ)
SU = {"token": up["token"], "branch": BRANCH}
check("full PIN confirmed: a full session; the Quick one ends", call("GET", "/auth/me", **SU)["quick"] is False)
call("GET", "/auth/me", **SQ, expect=401)
made = call("POST", "/users", body_, **SU)
check("the same request then succeeds once (no duplicate)", made["status"] == "invitation" and sum(1 for u in call("GET", "/users") if u["email"] == body_["email"]) == 1)

step("Roadmap 145: business workspace addresses (slug) — permanent, controlled change, old addresses kept")
prof145 = call("GET", "/settings")["profile"]
s145 = prof145["slug"]
body145 = {k: prof145[k] for k in ("name", "slug", "tagline", "phone", "email", "address", "currency", "timezone")}
me145 = call("GET", "/auth/me")
check("profile names the workspace slug and its previous addresses", me145["tenant"]["slug"] == s145 and me145["tenant"]["previous_slugs"] == [], me145["tenant"])
check("businesses listed with their slugs", all(b.get("slug") for b in me145.get("businesses") or [{"slug": s145}]), me145.get("businesses"))
call("PUT", "/settings/profile", {**body145, "name": f"{prof145['name']} Renamed"})
check("renaming the business keeps its address", call("GET", "/settings")["profile"]["slug"] == s145)
for bad_ in ["products", "login", "api", "settings", "s", "order", "ab"]:
    r = call("PUT", "/settings/profile", {**body145, "slug": bad_}, expect=400)
    check(f"reserved or invalid address refused: {bad_}", "can't be used" in r["error"]["message"] or "required" in r["error"]["message"], r)
r = call("PUT", "/settings/profile", {**body145, "slug": dk_slug}, expect=400)
check("another business's address refused", "already taken" in r["error"]["message"], r)
new145 = f"moved-{suffix.lower()}"
call("PUT", "/settings/profile", {**body145, "slug": new145})
me145 = call("GET", "/auth/me")
check("address changed; the old one kept for redirects", me145["tenant"]["slug"] == new145 and s145 in me145["tenant"]["previous_slugs"], me145["tenant"])
check("old ordering link still reaches the business", call("GET", f"/portal/{s145}", token="none")["name"] == call("GET", f"/portal/{new145}", token="none")["name"])
check("old sign-in page branding still resolves", "name" in call("GET", f"/public/{s145}/branding", token="none", branch="none"))
dk145 = call("POST", "/auth/login", {"email": dk_email, "pin": DK_PIN})
dkp145 = call("GET", "/settings", token=dk145["token"], branch="none")["profile"]
r = call("PUT", "/settings/profile", {**{k: dkp145[k] for k in body145}, "slug": s145}, token=dk145["token"], branch="none", expect=400)
check("an old address is never given to another business", "already taken" in r["error"]["message"], r)
aud145 = call("GET", "/audit?period=today&limit=300&module=settings")["items"]
check("address change audited with before and after", any(a["action"] == "change_address" for a in aud145))
call("PUT", "/settings/profile", body145)
me145 = call("GET", "/auth/me")
check("a business can take back its own old address", me145["tenant"]["slug"] == s145 and new145 in me145["tenant"]["previous_slugs"] and s145 not in me145["tenant"]["previous_slugs"], me145["tenant"])
check("the workspace screen address is served by the app (refresh / direct link)", urllib.request.urlopen(f"{BASE}/{s145}/products?status=active").status == 200)

step("Roadmap 147: error alerting for the platform owner")
time.sleep(1.5)  # reports are stored by a background writer
open147 = call("GET", "/platform/errors?status=open")["open"]
call("POST", "/categories", {"name": ""}, expect=400)
call("GET", f"/sales/{uuid.uuid4()}", expect=404)
time.sleep(1.5)
check("business answers (4xx) never create an error", call("GET", "/platform/errors?status=open")["open"] == open147)
ta = call("POST", "/platform/errors/test", {})
check("test alert: emailed to the platform admins through Resend", (ta.get("email") or {}).get("status") == "sent", ta)
check("test alert: bell notification for the platform admin", any("Test alert" in n["title"] for n in call("GET", "/notifications?limit=20")["items"]))
tb = call("POST", "/platform/errors/test", {})
ev147 = next(e for e in call("GET", "/platform/errors?status=open")["items"] if e["id"] == ta["id"])
check("the same error twice is one entry, counted", tb["id"] == ta["id"] and ev147["count"] >= 2 and ev147["source"] == "test", ev147)
call("POST", f"/platform/errors/{ta['id']}/resolve", {})
check("Resolve moves it to the resolved list", any(e["id"] == ta["id"] for e in call("GET", "/platform/errors?status=resolved")["items"]))
call("POST", f"/platform/errors/{ta['id']}/resolve", {}, expect=404)
tc = call("POST", "/platform/errors/test", {})
check("back after Resolve: reopened and alerted again", tc["id"] == ta["id"] and (tc.get("email") or {}).get("status") == "sent"
      and any(e["id"] == ta["id"] for e in call("GET", "/platform/errors?status=open")["items"]))
call("POST", f"/platform/errors/{ta['id']}/resolve", {})
dk147 = call("POST", "/auth/login", {"email": dk_email, "pin": DK_PIN})
call("GET", "/platform/errors", token=dk147["token"], branch="none", expect=403)
call("POST", "/platform/errors/test", {}, token=clerk, expect=403)
check("business administrators and staff never see platform errors", True)

step("Roadmap 148: approval eligibility explained; requests nobody can approve")
# The reported case: a business whose only full-access person (its administrator) asks to deactivate a product while
# Product deactivation needs an Administrator. Nobody else qualifies, so it must say so — never approve automatically.
D148 = call("POST", "/auth/login", {"email": dk_email, "pin": DK_PIN})
d_branch = call("GET", "/branches", token=D148["token"], branch="none")[0]["id"]
DA = {"token": D148["token"], "branch": d_branch}
call("PUT", "/settings/approval-policy", {"admin_self_approval": False}, **DA)  # strict maker-checker for 148 (150 covers the policy)
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)
check("settings say only one person has full access", call("GET", "/settings", **DA)["full_access_people"] == 1)
p148 = call("POST", "/products", {"name": f"Amouage {suffix}", "marked_price": 900, "cost_price": 500}, **DA)["result"]["id"]
r = call("POST", f"/products/{p148}/status", {"is_active": False}, **DA)
a148 = r["approval_id"]
check("deactivation waits for approval; the product is still active", r["pending_approval"] is True
      and call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is True, r)
r = call("POST", f"/products/{p148}/status", {"is_active": False}, **DA, expect=422)
check("a second request for the same product is refused", r["error"]["title"] == "Already waiting for approval", r)
it = next(x for x in call("GET", "/approvals?status=pending", **DA)["items"] if x["id"] == a148)
check("the requester sees why: own request", it["can_decide"] is False and it["why"] == "own_request" and "someone else" in it["why_message"], it)
check("the request says nobody can approve it, and who the step is for", it["stuck"] == "only_requester"
      and it["assigned_to"] == "Administrator" and it["next_approvers"] == [], it)
r = call("POST", f"/approvals/{a148}/approve", {"comments": "self"}, **DA, expect=403)
check("approving one's own request is refused with the reason", "made this request" in r["error"]["message"], r)
check("the requester and workflow managers are told at once", any("Nobody can approve" in n["title"] for n in call("GET", "/notifications?limit=30", **DA)["items"]))
# Controlled way forward: assign the step to a role (the pending request follows the change, audited).
sup148 = call("POST", "/roles", {"name": f"Supervisor {suffix}", "permissions": ["approvals.approve", "products.view", "notify.approvals"]}, **DA)["id"]
mail_s1, mail_s2, mail_c = (f"{w}{suffix.lower()}@sshop.test" for w in ("sup148a", "sup148b", "clerk148"))
for nm, mail, rid in [("Sup One", mail_s1, sup148), ("Sup Two", mail_s2, sup148)]:
    call("POST", "/users", {"name": f"{nm} {suffix}", "email": mail, "pin": "4321", "role_id": rid, "all_branches": True, "branch_ids": []}, **DA)
sales148 = next(x["id"] for x in call("GET", "/roles", **DA) if x["name"] == "Salesperson")
c148 = call("POST", "/users", {"name": f"Clerk148 {suffix}", "email": mail_c, "pin": "4321", "role_id": sales148, "all_branches": True, "branch_ids": []}, **DA)["id"]
S1 = {"token": call("POST", "/auth/login", {"email": mail_s1, "pin": "4321"})["token"], "branch": d_branch}
S2 = {"token": call("POST", "/auth/login", {"email": mail_s2, "pin": "4321"})["token"], "branch": d_branch}
C1 = {"token": call("POST", "/auth/login", {"email": mail_c, "pin": "4321"})["token"], "branch": d_branch}
saved = call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "levels": [{"approver_type": "role", "approver_role_id": sup148}], "min_amount": None}, **DA)
it = next(x for x in call("GET", "/approvals?status=pending", **S1)["items"] if x["id"] == a148)
check("after the workflow change the waiting request is assigned to the role and can be approved",
      it["can_decide"] is True and it["stuck"] is None and it["assigned_to"].startswith("Role:") and len(it["next_approvers"]) == 2, it)
r = call("POST", f"/approvals/{a148}/approve", {"comments": "-"}, token=C1["token"], branch=d_branch, expect=403)
check("a salesperson cannot approve, with the reason", "assigned to another approver" in r["error"]["message"] or "permission" in r["error"]["message"], r)
call("POST", f"/approvals/{a148}/approve", {"comments": "ok"}, **S1)
check("approved: the product is deactivated once, after approval", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is False)
r = call("POST", f"/approvals/{a148}/approve", {"comments": "again"}, **S2, expect=422)
check("a second approval of the same request is refused", "already" in r["error"]["message"], r)
aud148 = call("GET", "/audit?period=today&limit=100&module=products", **DA)["items"]
check("deactivation audited with its approval", any(a["action"] == "deactivate" and a.get("entity_id") == p148 for a in aud148))
# Rejection leaves the product unchanged.
call("POST", f"/products/{p148}/status", {"is_active": True}, **DA)
r = call("POST", f"/products/{p148}/status", {"is_active": False}, **DA)
call("POST", f"/approvals/{r['approval_id']}/reject", {"comments": "keep selling"}, **S1)
check("rejected: the product stays active", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is True)
# Two levels: nobody decides both.
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [
    {"approver_type": "role", "approver_role_id": sup148}, {"approver_type": "role", "approver_role_id": sup148}]}, **DA)
r = call("POST", f"/products/{p148}/status", {"is_active": False}, **DA)
call("POST", f"/approvals/{r['approval_id']}/approve", {"comments": "level 1"}, **S1)
it = next(x for x in call("GET", "/approvals?status=pending", **S1)["items"] if x["id"] == r["approval_id"])
check("the level-1 approver sees why they cannot decide level 2", it["why"] == "decided_earlier_level" and it["can_decide"] is False, it)
call("POST", f"/approvals/{r['approval_id']}/approve", {"comments": "level 2"}, **S1, expect=403)
call("POST", f"/approvals/{r['approval_id']}/approve", {"comments": "level 2"}, **S2)
check("another eligible person approves level 2; the product is deactivated", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is False)
# Personal access exceptions cannot grant approval rights (only reports, dashboard, sale ownership, staff view).
r = call("PUT", f"/users/{c148}/access", {"overrides": ["approvals.approve"]}, **DA, expect=400)
check("approval rights cannot be given as a personal exception", "Not an access exception" in r["error"]["message"], r)
call("PUT", "/settings/workflows/product.deactivate", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)

step("Roadmap 150: several approvers per level, first decision wins, Tenant Administrator self-approval")
# Policy: only a verified Tenant Administrator changes it; it is audited.
call("PUT", "/settings/approval-policy", {"admin_self_approval": True}, **S1, expect=403)  # no workflow permission
wfm150 = call("POST", "/roles", {"name": f"Workflow manager {suffix}", "permissions": ["settings.workflows"]}, **DA)["id"]
mail_w = f"wfm150{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"WFM150 {suffix}", "email": mail_w, "pin": "4321", "role_id": wfm150, "all_branches": True, "branch_ids": []}, **DA)
WM = {"token": call("POST", "/auth/login", {"email": mail_w, "pin": "4321"})["token"], "branch": d_branch}
r = call("PUT", "/settings/approval-policy", {"admin_self_approval": True}, **WM, expect=403)
check("only a Tenant Administrator changes the self-approval policy (workflow managers cannot)", "Tenant Administrator" in r["error"]["message"], r)
r = call("POST", "/roles", {"name": f"Tenant Administrator {suffix}", "permissions": ["*"]}, **DA, expect=400)
check("full access cannot be given to another role (the exception cannot be copied by a name)", "reserved" in r["error"]["message"], r)
call("PUT", "/settings/approval-policy", {"admin_self_approval": True}, **DA)
check("self-approval policy on, audited", any(a["action"] == "approval_policy" for a in call("GET", "/audit?period=today&limit=50&module=settings", **DA)["items"]))
# A maker who may deactivate products (not an administrator).
maker150 = call("POST", "/roles", {"name": f"Maker {suffix}", "permissions": ["products.view", "products.deactivate", "approvals.approve"]}, **DA)["id"]
mail_m = f"maker150{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": f"Maker150 {suffix}", "email": mail_m, "pin": "4321", "role_id": maker150, "all_branches": True, "branch_ids": []}, **DA)
M = {"token": call("POST", "/auth/login", {"email": mail_m, "pin": "4321"})["token"], "branch": d_branch}
S1 = {"token": call("POST", "/auth/login", {"email": mail_s1, "pin": "4321"})["token"], "branch": d_branch}
S2 = {"token": call("POST", "/auth/login", {"email": mail_s2, "pin": "4321"})["token"], "branch": d_branch}
# Several approvers in one level; validation.
main_role = call("GET", "/roles")[0]["id"]  # a role of another business
r = call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [{"approver_type": "role", "approver_role_id": main_role}]}, **DA, expect=400)
check("an approver from another business is refused", "not part of this business" in r["error"]["message"], r)
dup = {"approver_type": "role", "approver_role_id": sup148}
r = call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [{**dup, "approvers": [dup, dup]}]}, **DA, expect=400)
check("the same approver twice in a level is refused", "twice" in r["error"]["message"], r)
L1 = {"approver_type": "role", "approver_role_id": sup148, "approvers": [{"approver_type": "role", "approver_role_id": sup148}, {"approver_type": "role", "approver_role_id": maker150}]}
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [L1]}, **DA)
wf = next(w for w in call("GET", "/settings", **DA)["workflows"] if w["action"] == "product.deactivate")
check("one level with two approvers saved", len(wf["levels"]) == 1 and len(wf["levels"][0]["approvers"]) == 2, wf["levels"])
call("POST", f"/products/{p148}/status", {"is_active": True}, **DA)
r = call("POST", f"/products/{p148}/status", {"is_active": False}, **M)
x150 = r["approval_id"]
it = next(x for x in call("GET", "/approvals?status=pending", **M)["items"] if x["id"] == x150)
check("an ordinary maker never approves their own request (even when their role is an approver)", it["why"] == "own_request" and it["can_decide"] is False, it)
check("the level is assigned to both roles", " · " in it["assigned_to"], it["assigned_to"])
both = [next(x for x in call("GET", "/approvals?status=pending", **who)["items"] if x["id"] == x150)["can_decide"] for who in (S1, S2)]
check("any eligible approver of the level may act", both == [True, True], both)
call("POST", f"/approvals/{x150}/approve", {"comments": "first", "level": 1}, **S1)
r = call("POST", f"/approvals/{x150}/approve", {"comments": "second", "level": 1}, **S2, expect=422)
check("the second approver gets Already handled, with who decided", r["error"]["title"] == "Already handled" and "Sup One" in r["error"]["message"], r)
r = call("POST", f"/approvals/{x150}/reject", {"comments": "late", "level": 1}, **S2, expect=422)
check("a late rejection is refused too", r["error"]["title"] == "Already handled", r)
check("the product was deactivated once", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is False)
check("the other approver is told who handled it", any("no action needed" in n["title"] and "Sup One" in n["body"] for n in call("GET", "/notifications?limit=30", **S2)["items"]))
aud = next(a for a in call("GET", "/audit?period=today&limit=100&module=approvals", **DA)["items"] if a.get("approval_id") == x150 or (a.get("after") or {}).get("request", "").startswith("Deactivate"))
check("audit keeps approver, role, level, other approvers and outcome", all(k in (aud.get("after") or {}) for k in ("approver", "approver_role", "level", "other_approvers", "self_approved", "session_branch", "outcome")), aud.get("after"))
# Two levels: a late decision for level 1 is never applied to level 2.
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [L1, {"approver_type": "admin"}]}, **DA)
call("POST", f"/products/{p148}/status", {"is_active": True}, **DA)
y150 = call("POST", f"/products/{p148}/status", {"is_active": False}, **M)["approval_id"]
call("POST", f"/approvals/{y150}/approve", {"comments": "level 1", "level": 1}, **S1)
r = call("POST", f"/approvals/{y150}/approve", {"comments": "stale", "level": 1}, **S2, expect=422)
it = next(x for x in call("GET", "/approvals?status=pending", **DA)["items"] if x["id"] == y150)
check("a stale level-1 click is refused and never decides level 2", r["error"]["title"] == "Already handled" and it["level"] == 2 and len(it["decisions"]) == 1, it)
call("POST", f"/approvals/{y150}/approve", {"comments": "level 2", "level": 2}, **DA)
check("level 2 by the administrator completes it", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is False)
# Roadmap 152: the requester is never told "no action needed" about their own request; a decision carries the step the
# approver saw, so a workflow edit meanwhile is refused as "Request changed" (never "Already handled", never applied).
check("the requester gets no 'no action needed' notice about their own request",
      not any("no action needed" in n["title"] for n in call("GET", "/notifications?limit=50", **M)["items"]))
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [L1]}, **DA)
call("POST", f"/products/{p148}/status", {"is_active": True}, **DA)
w152 = call("POST", f"/products/{p148}/status", {"is_active": False}, **M)["approval_id"]
seen = next(x for x in call("GET", "/approvals?status=pending", **S1)["items"] if x["id"] == w152)
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [{"approver_type": "admin"}]}, **DA)
r = call("POST", f"/approvals/{w152}/approve", {"comments": "stale step", "level": 1, "step_id": seen["steps"][0]["id"]}, **S1, expect=422)
it = next(x for x in call("GET", "/approvals?status=pending", **DA)["items"] if x["id"] == w152)
check("a decision on a step the workflow replaced is refused as Request changed", r["error"]["title"] == "Request changed" and not it["decisions"], r)
call("POST", f"/approvals/{w152}/approve", {"comments": "current step", "level": 1, "step_id": it["steps"][0]["id"]}, **DA)
check("the current step is decided normally", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is False)
# Tenant Administrator self-approval (on): explicit, recorded.
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [{"approver_type": "admin"}]}, **DA)
call("POST", f"/products/{p148}/status", {"is_active": True}, **DA)
z150 = call("POST", f"/products/{p148}/status", {"is_active": False}, **DA)["approval_id"]
check("submitting is not approving: still active", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is True)
it = next(x for x in call("GET", "/approvals?status=pending", **DA)["items"] if x["id"] == z150)
check("the Tenant Administrator may approve their own request", it["can_decide"] is True and it["stuck"] is None, it)
call("POST", f"/approvals/{z150}/approve", {"comments": "self", "level": 1}, **DA)
done = next(x for x in call("GET", "/approvals?status=approved", **DA)["items"] if x["id"] == z150)
check("recorded as self-approved", done["decisions"][-1].get("self_approved") is True, done["decisions"])
check("the product is deactivated", call("GET", f"/products/{p148}", **DA)["product"]["is_active"] is False)
# Off: maker-checker again.
call("PUT", "/settings/approval-policy", {"admin_self_approval": False}, **DA)
call("POST", f"/products/{p148}/status", {"is_active": True}, **DA)
w150 = call("POST", f"/products/{p148}/status", {"is_active": False}, **DA)["approval_id"]
r = call("POST", f"/approvals/{w150}/approve", {"comments": "self", "level": 1}, **DA, expect=403)
check("policy off: the Tenant Administrator cannot approve their own request", "made this request" in r["error"]["message"], r)
call("POST", f"/approvals/{w150}/withdraw", {}, **DA)
# Roadmap 205: money actions too (the roadmap 150 exception was removed at the owner's request).
call("PUT", "/settings/approval-policy", {"admin_self_approval": True}, **DA)
call("PUT", "/settings/workflows/expense", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}}, **DA)
cat150 = call("GET", "/expense-categories", **DA)[0]["id"]
e150 = call("POST", "/expenses", {"category_id": cat150, "amount": 1500, "description": "Self-approval check"}, **DA)
eid = e150.get("approval_id")
call("POST", f"/approvals/{eid}/approve", {"comments": "Paid by the owner", "level": 1}, **DA)
check("roadmap 205: an expense is self-approved by the Tenant Administrator with the policy on",
      next(x for x in call("GET", "/approvals?status=approved", **DA)["items"] if x["id"] == eid)["decisions"][-1].get("self_approved") is True)
call("PUT", "/settings/workflows/expense", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}}, **DA)
call("PUT", "/settings/workflows/product.deactivate", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)

step("Roadmap 151: price filters, bulk product deactivation and bulk approvals")
pf = f"PF{suffix}"
p0 = call("POST", "/products", {"name": f"{pf} zero", "marked_price": 0, "cost_price": 0}, **DA)["result"]["id"]
pn = call("POST", "/products", {"name": f"{pf} unpriced", "cost_price": 10}, **DA)["result"]["id"]
pp = call("POST", "/products", {"name": f"{pf} priced", "marked_price": 250, "cost_price": 100}, **DA)["result"]["id"]
def ids_for(price, status="all"):
    return sorted(x["id"] for x in call("GET", f"/products?q={pf}&status={status}&price={price}&limit=50", **DA)["items"])
check("zero price is not a missing price", ids_for("zero") == [p0] and ids_for("missing") == [pn], (ids_for("zero"), ids_for("missing")))
check("zero or missing; above zero; set includes zero", ids_for("zero_or_missing") == sorted([p0, pn]) and ids_for("above_zero") == [pp] and ids_for("set") == sorted([p0, pp]))
call("GET", f"/products?price=cheap", **DA, expect=400)
m = call("GET", f"/products/matching-ids?q={pf}&status=all&price=zero_or_missing", **DA)
check("select all matching returns every match, not only the page", sorted(m["ids"]) == sorted([p0, pn]) and m["total"] == 2 and not m["capped"], m)
# Bulk deactivation without approval; a retry is safe.
call("PUT", "/settings/workflows/product.deactivate", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)
r = call("POST", "/products/bulk-deactivate", {"ids": [p0, pn], "reason": "Catalogue review"}, **DA)
check("no approval: both deactivated", r["summary"]["deactivated"] == 2 and ids_for("zero_or_missing", "inactive") == sorted([p0, pn]), r["summary"])
r = call("POST", "/products/bulk-deactivate", {"ids": [p0, pn]}, **DA)
check("retry: reported as already inactive, nothing doubled", r["summary"]["already_inactive"] == 2 and r["summary"]["deactivated"] == 0, r["summary"])
check("bulk deactivation audited with its reference", any(a["action"] == "bulk_deactivate" for a in call("GET", "/audit?period=today&limit=50&module=products", **DA)["items"]))
for x in (p0, pn):
    call("POST", f"/products/{x}/status", {"is_active": True}, **DA)
# With approval: products stay active, one request each, shared reference, reason kept, no duplicates.
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [L1]}, **DA)
call("POST", f"/products/{pp}/status", {"is_active": False}, **DA)  # pending single request on pp
prev = call("POST", "/products/bulk-preview", {"ids": [p0, pn, pp]}, **DA)
check("preview: eligible, already waiting, needs approval", prev["needs_approval"] and sorted(i["status"] for i in prev["items"]) == ["already_waiting", "eligible", "eligible"], prev)
r = call("POST", "/products/bulk-deactivate", {"ids": [p0, pn, pp], "reason": "Zero and missing prices"}, **DA)
check("with approval: two submitted, the one already waiting is reported", r["summary"]["pending_approval"] == 2 and r["summary"]["already_waiting"] == 1, r["summary"])
check("products stay active while waiting", ids_for("zero_or_missing", "active") == sorted([p0, pn]))
waiting = [x for x in call("GET", "/approvals?status=pending&limit=100", **S1)["items"] if x["entity_id"] in (p0, pn)]
check("one request per product, one bulk reference, the reason kept", len(waiting) == 2 and len({x["bulk_ref"] for x in waiting}) == 1 and all(x["note"] == "Zero and missing prices" for x in waiting), waiting)
r = call("POST", "/products/bulk-deactivate", {"ids": [p0, pn]}, **DA)
check("submitting again creates no duplicates", r["summary"]["already_waiting"] == 2 and r["summary"]["pending_approval"] == 0, r["summary"])
check("approvers told once for the whole submission", sum(1 for n in call("GET", "/notifications?limit=50", **S1)["items"] if "2 requests waiting" in n["title"]) == 1)
# Bulk approve with one comment; first decision wins per request.
wa, wb = waiting[0], waiting[1]
call("POST", f"/approvals/{wb['id']}/approve", {"comments": "single", "level": 1}, **S2)
r = call("POST", "/approvals/bulk", {"ids": [wa["id"], wb["id"]], "decision": "approve", "comment": "Confirmed after the catalogue review",
                                     "levels": {wa["id"]: wa["level"], wb["id"]: wb["level"]}}, **S1)
check("bulk approve: one approved, the one already handled reported", r["summary"]["approved"] == 1 and r["summary"]["already_handled"] == 1, r)
done = next(x for x in call("GET", "/approvals?status=approved&limit=100", **S1)["items"] if x["id"] == wa["id"])
check("the shared comment is saved on the request's own decision, with the bulk reference",
      done["decisions"][-1]["comments"] == "Confirmed after the catalogue review" and done["decisions"][-1].get("bulk_ref") == r["bulk_ref"], done["decisions"])
check("approved products deactivated, once", ids_for("zero_or_missing", "inactive") == sorted([p0, pn]))
check("bulk decision audited", any(a["action"] == "bulk_approve" for a in call("GET", "/audit?period=today&limit=50&module=approvals", **DA)["items"]))
# Two levels: bulk approval at level 1 only moves requests to level 2; a mixed batch decides what it may.
for x in (p0, pn):
    call("POST", f"/products/{x}/status", {"is_active": True}, **DA)
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [L1, {"approver_type": "admin"}]}, **DA)
r = call("POST", "/products/bulk-deactivate", {"ids": [p0, pn]}, **DA)
two = [x for x in call("GET", "/approvals?status=pending&limit=100", **S1)["items"] if x["entity_id"] in (p0, pn)]
r = call("POST", "/approvals/bulk", {"ids": [x["id"] for x in two], "decision": "approve", "comment": "Level one ok", "levels": {x["id"]: x["level"] for x in two}}, **S1)
check("bulk approval at level 1 only completes level 1", r["summary"]["advanced"] == 2 and r["summary"]["approved"] == 0, r["summary"])
check("still active until the last level", ids_for("zero_or_missing", "active") == sorted([p0, pn]))
r = call("POST", "/approvals/bulk", {"ids": [x["id"] for x in two], "decision": "approve", "comment": "Level two", "levels": {x["id"]: 2 for x in two}}, **S2)
check("a level-1 approver cannot decide level 2 in bulk either", r["summary"]["not_allowed"] == 2, r["summary"])
r = call("POST", "/approvals/bulk", {"ids": [x["id"] for x in two], "decision": "approve", "comment": "Final", "levels": {x["id"]: 2 for x in two}}, **DA)
check("the administrator completes level 2 in bulk (self-approval policy)", r["summary"]["approved"] == 2 and ids_for("zero_or_missing", "inactive") == sorted([p0, pn]), r["summary"])
# Bulk reject keeps products active and the comment on each.
for x in (p0, pn):
    call("POST", f"/products/{x}/status", {"is_active": True}, **DA)
call("PUT", "/settings/workflows/product.deactivate", {"enabled": True, "min_amount": None, "levels": [L1]}, **DA)
call("POST", "/products/bulk-deactivate", {"ids": [p0, pn]}, **DA)
two = [x for x in call("GET", "/approvals?status=pending&limit=100", **S1)["items"] if x["entity_id"] in (p0, pn)]
r = call("POST", "/approvals/bulk", {"ids": [x["id"] for x in two], "decision": "reject", "comment": "Keep selling", "levels": {x["id"]: x["level"] for x in two}}, **S1)
rej = [x for x in call("GET", "/approvals?status=rejected&limit=100", **S1)["items"] if x["id"] in [y["id"] for y in two]]
check("bulk reject: both rejected, products still active, comment on each", r["summary"]["rejected"] == 2 and ids_for("zero_or_missing", "active") == sorted([p0, pn])
      and all(x["comments"] == "Keep selling" for x in rej), r["summary"])
# Unauthorised and invalid.
r = call("POST", "/approvals/bulk", {"ids": [two[0]["id"]], "decision": "approve"}, token=C1["token"], branch=d_branch)
check("a salesperson's bulk approval decides nothing", r["summary"]["approved"] == 0 and r["summary"]["advanced"] == 0, r["summary"])
call("POST", "/approvals/bulk", {"ids": [], "decision": "approve"}, **S1, expect=400)
call("POST", "/approvals/bulk", {"ids": [two[0]["id"]], "decision": "maybe"}, **S1, expect=400)
call("POST", "/products/bulk-deactivate", {"ids": [p0]}, **S1, expect=403)
check("bulk actions refuse empty, unknown and unauthorised requests", True)
call("PUT", "/settings/workflows/product.deactivate", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)

step("Roadmap 153: repeated scanning — delivery batch, stock take comparison, tracking model changes")
call("PUT", "/settings/workflows/stock.add", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)
sc = f"SC{suffix}"
def on_hand153(pid, branch=None):
    d = call("GET", f"/products/{pid}", **DA)
    return next((b["on_hand"] for b in d["stock_by_branch"] if b["branch_id"] == (branch or d_branch)), 0)
s1 = call("POST", "/products", {"name": f"{sc} Heroes", "marked_price": 100, "cost_price": 50, "barcode": f"8{suffix}01"}, **DA)["result"]["id"]
s2 = call("POST", "/products", {"name": f"{sc} Oud", "marked_price": 200, "cost_price": 90, "barcode": f"8{suffix}02"}, **DA)["result"]["id"]
u1 = call("POST", "/products", {"name": f"{sc} Watch", "marked_price": 900, "cost_price": 400, "track_items": True}, **DA)["result"]["id"]
batch = lambda lines, **kw: call("POST", "/stock/receive/batch", {"lines": lines, "reference": "DN-153"}, **DA, **kw)
r = batch([{"product_id": s1, "quantity": 8, "barcode": f"8{suffix}01"}, {"product_id": s2, "quantity": 3, "barcode": f"8{suffix}02"}])
check("a delivery keeps separate counts per shared barcode", r["received"] == 2 and r["units_received"] == 11 and on_hand153(s1) == 8 and on_hand153(s2) == 3, r)
r = batch([{"product_id": s1, "quantity": 1, "barcode": f"8{suffix}01"}, {"product_id": s2, "quantity": 2, "barcode": "WRONG-CODE"}], expect=422)
check("one refused line receives nothing (no partial delivery), and names the product", on_hand153(s1) == 8 and on_hand153(s2) == 3 and sc in r["error"]["message"], r)
r = batch([{"product_id": s1, "quantity": 0}], expect=422)
check("a zero quantity is refused", "at least 1" in r["error"]["message"], r)
call("POST", "/stock/receive/batch", {"lines": []}, **DA, expect=400)
call("POST", "/stock/receive/batch", {"lines": [{"product_id": s1, "quantity": 1}, {"product_id": s1, "quantity": 1}]}, **DA, expect=400)
batch([{"product_id": nduma, "quantity": 1}], expect=404)
check("another business's product cannot be received", True)
# Approval: nothing moves until final approval; rejection never adds stock.
call("PUT", "/settings/workflows/stock.add", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)
r = batch([{"product_id": s1, "quantity": 7, "barcode": f"8{suffix}01"}, {"product_id": s2, "quantity": 5, "barcode": f"8{suffix}02"}])
check("with approval on, every line waits and stock stays", r["pending_approval"] == 2 and r["received"] == 0 and on_hand153(s1) == 8 and on_hand153(s2) == 3, r)
waiting = [x for x in call("GET", "/approvals?status=pending&limit=50", **DA)["items"] if x["action"] == "stock.add" and x["entity_id"] in (s1, s2)]
a1 = next(x["id"] for x in waiting if x["entity_id"] == s1)
a2 = next(x["id"] for x in waiting if x["entity_id"] == s2)
r = call("GET", f"/products/{s1}/tracking-check?individual=true", **DA)
check("a stock request waiting blocks changing the tracking model", any("waiting for approval" in m for m in r["blockers"] + r.get("review", [])), r)
body153 = {k: v for k, v in call("GET", f"/products/{s1}", **DA)["product"].items() if k in ("name", "code", "marked_price", "cost_price", "barcode")}
r = call("PUT", f"/products/{s1}", {**body153, "track_items": True}, **DA, expect=422)
check("the server refuses that change too", r["error"]["title"] == "Tracking cannot change yet", r)
call("POST", f"/approvals/{a1}/approve", {"comments": "ok"}, **DA)
call("POST", f"/approvals/{a2}/reject", {"comments": "short delivery"}, **DA)
check("final approval posts the exact quantity; rejection adds nothing", on_hand153(s1) == 15 and on_hand153(s2) == 3, (on_hand153(s1), on_hand153(s2)))
# Individual barcodes: registered only when posted; one unit each.
code_a, code_b = f"U{suffix}A1", f"U{suffix}B2"
r = call("POST", "/stock/receive", {"product_id": u1, "quantity": 1, "barcodes": [code_a]}, **DA)
check("an individual barcode waits for approval", r["pending_approval"] is True and on_hand153(u1) == 0, r)
call("GET", f"/products/lookup?code={code_a}", **DA, expect=404)
check("…and is not registered before approval", True)
call("POST", f"/approvals/{r['approval_id']}/approve", {"comments": "ok"}, **DA)
check("approved: exactly that one unit", on_hand153(u1) == 1 and call("GET", f"/products/lookup?code={code_a}", **DA)["stock_item"]["status"] == "in_stock")
call("PUT", "/settings/workflows/stock.add", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None}, **DA)
r = call("POST", "/stock/receive", {"product_id": u1, "quantity": 2, "barcodes": [code_b, code_b]}, **DA, expect=422)
check("the same individual barcode twice is one receipt refused", "twice" in r["error"]["message"] and on_hand153(u1) == 1, r)
r = call("POST", "/stock/receive", {"product_id": u1, "quantity": 1, "barcodes": [code_a]}, **DA, expect=422)
check("a barcode already in stock cannot be received again", "already in use" in r["error"]["message"], r)
call("POST", "/stock/receive", {"product_id": u1, "quantity": 1, "barcodes": [code_b]}, **DA)
r = call("POST", "/sales", {"items": [{"product_id": u1, "quantity": 1, "unit_price": 900, "barcode": code_a, "scan_source": "scanner"}, {"product_id": u1, "quantity": 1, "unit_price": 900, "barcode": code_a, "scan_source": "scanner"}], "payment": {"method": "cash"}}, **DA, expect=422)
check("one unit cannot be sold twice in a cart", on_hand153(u1) == 2, r)
# Overselling a shared barcode.
r = call("POST", "/sales", {"items": [{"product_id": s2, "quantity": 4, "unit_price": 200}], "payment": {"method": "cash"}}, **DA, expect=422)
check("a shared barcode cannot oversell what is on hand", on_hand153(s2) == 3, r)
# Stock take: corrections, comparison of identities.
r = call("POST", "/stock/count", {"reason": "t", "lines": [{"product_id": s2, "counted": -1}]}, **DA, expect=400)
check("a negative count is refused", "negative" in r["error"]["message"], r)
r = call("POST", "/stock/count", {"reason": "Corrected from 8 to 2", "lines": [{"product_id": s2, "counted": 2, "scanned": True}]}, **DA)
check("a corrected count posts the correction", r["applied"] == 1 and on_hand153(s2) == 2, r)
other_branch = call("POST", "/branches", {"name": f"Second {suffix}", "code": f"SB{suffix}"}, **DA)["id"]
code_m = f"U{suffix}M3"
call("POST", "/stock/receive", {"product_id": u1, "branch_id": other_branch, "quantity": 1, "barcodes": [code_m]}, **DA)
r = call("POST", "/stock/count/compare", {"product_id": u1, "barcodes": [code_a, code_m, "NO-SUCH-CODE"]}, **DA)
kinds = sorted(x["kind"] for x in r["unexpected"])
check("stock take compares identities: missing, misplaced and unknown", r["expected"] == 2 and r["found"] == 1 and len(r["missing"]) == 1 and kinds == ["misplaced", "unknown"], r)
check("compared barcodes stay masked", code_b not in json.dumps(r) and code_m not in json.dumps(r), r)
r = call("POST", "/stock/count/compare", {"product_id": watch, "barcodes": [f"W{suffix}0"]}, **DA)
check("another business's units are never revealed by a comparison", r["expected"] == 0 and r["unexpected"][0]["kind"] == "unknown", r)
r = call("POST", "/stock/count", {"reason": "t", "lines": [{"product_id": u1, "barcodes": [code_a, code_a]}]}, **DA, expect=422)
check("a unit counted twice is refused", r["error"]["title"] == "Scanned twice", r)
# Tracking model: controlled, both ways.
r = call("GET", f"/products/{u1}/tracking-check?individual=false", **DA)
check("roadmap 170: individual to shared is allowed with units in stock, and says their labels stay on record",
      not r["blockers"] and not r["review"] and any("keep their count" in m for m in r["notes"]), r)
r = call("GET", f"/products/{s1}/tracking-check?individual=true", **DA)
check("shared to individual warns about stock without labels", not r["blockers"] and any("Label existing stock" in m for m in r["notes"]), r)
fresh = call("POST", "/products", {"name": f"{sc} Fresh", "marked_price": 10, "cost_price": 5}, **DA)["result"]["id"]
call("PUT", f"/products/{fresh}", {"name": f"{sc} Fresh", "marked_price": 10, "cost_price": 5, "track_items": True}, **DA)
check("a product with nothing in the way changes model", call("GET", f"/products/{fresh}", **DA)["product"]["track_items"] is True)
call("GET", f"/products/{nduma}/tracking-check?individual=true", **DA, expect=404)
check("another business's product cannot be checked", True)
kept = call("GET", f"/products/{u1}", **DA)["product"]
check("existing tracking models are unchanged", kept["track_items"] is True and call("GET", f"/products/{s1}", **DA)["product"]["track_items"] is False)

step("Roadmap 154: filter products with a missing image")
mi = f"MI{suffix}"
with_photo = call("POST", "/products", {"name": f"{mi} photo", "marked_price": 10, "cost_price": 5})["result"]["id"]
no_photo = call("POST", "/products", {"name": f"{mi} bare", "marked_price": 10, "cost_price": 5})["result"]["id"]
no_photo_off = call("POST", "/products", {"name": f"{mi} bare inactive", "marked_price": 0, "cost_price": 5})["result"]["id"]
upload_file(f"/products/{with_photo}/photos", tiny_png(), "p.png", "image/png")
call("PUT", "/settings/workflows/product.deactivate", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
call("POST", f"/products/{no_photo_off}/status", {"is_active": False})
missing = lambda status: sorted(x["id"] for x in call("GET", f"/products?q={mi}&status={status}&price=missing_image&limit=50")["items"])
check("only products without a photo", missing("all") == sorted([no_photo, no_photo_off]), missing("all"))
check("combined with active and inactive", missing("active") == [no_photo] and missing("inactive") == [no_photo_off])
m = call("GET", f"/products/matching-ids?q={mi}&status=all&price=missing_image")
check("select all matching follows the filter", sorted(m["ids"]) == sorted([no_photo, no_photo_off]) and m["total"] == 2, m)
page = call("GET", "/products?status=all&price=missing_image&limit=1&offset=0")
check("paged across the whole catalogue", page["total"] >= 2 and len(page["items"]) == 1, page["total"])
upload_file(f"/products/{no_photo}/photos", tiny_png(), "p.png", "image/png")
check("once a photo is saved the product leaves the list", missing("all") == [no_photo_off], missing("all"))

step("Roadmap 164: switching stock taking on and off")
st = call("GET", "/settings")["settings"]
check("stock taking is on by default", st["stock"]["stock_taking"] is True)
st_prod = call("POST", "/products", {"name": f"Count Switch {suffix}", "marked_price": 50, "cost_price": 20})["result"]["id"]
call("POST", "/stock/receive", {"product_id": st_prod, "quantity": 5})
def st_level():
    return next(l for l in call("GET", f"/products/{st_prod}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
call("PUT", "/settings/workflows/stock.adjust", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": st_prod, "counted": 3}]})
held = next(a_ for a_ in call("GET", "/approvals?status=pending")["items"] if a_["action"] == "stock.adjust" and "Count Switch" in a_["summary"])
pend0 = call("GET", "/stock/count/pending")["pending"]
check("a count waiting for approval is counted for the warning", pend0 >= 1 and st_level() == 5, pend0)
call("PUT", "/settings", {**st, "stock": {**st["stock"], "stock_taking": False}}, token=clerk, expect=403)
check("only people who may change stock settings can switch it", call("GET", "/settings")["settings"]["stock"]["stock_taking"] is True)
call("PUT", "/settings", {**st, "stock": {**st["stock"], "stock_taking": False}})
check("switched off, and it stays off when read again", call("GET", "/settings")["settings"]["stock"]["stock_taking"] is False)
check("the profile every signed-in person loads says so", call("GET", "/auth/me")["settings"]["stock"]["stock_taking"] is False)
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": st_prod, "counted": 4}]}, expect=422)
check("off: a new stock take is refused by the server", r["error"]["title"] == "Stock taking is off", r)
r = call("POST", "/stock/count/compare", {"product_id": st_prod, "barcodes": []}, expect=422)
check("…and so is comparing scanned items", r["error"]["title"] == "Stock taking is off", r)
check("…the count waiting for approval is kept", call("GET", "/stock/count/pending")["pending"] == pend0 and st_level() == 5)
call("POST", f"/approvals/{held['id']}/approve", {"comments": ""})
check("…and can still be approved", st_level() == 3)
call("PUT", "/settings/workflows/stock.adjust", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
before_ = st_level()
wo = call("POST", "/stock/adjustments", {"product_id": st_prod, "kind": "write_off", "quantity": 1, "reason": "Broken"})
call("POST", "/stock/receive", {"product_id": st_prod, "quantity": 2})
check("receiving and adjustments still work", "error" not in wo and st_level() in (before_ + 1, before_ + 2), (before_, st_level()))
hist = call("GET", "/stock/adjustments?period=month&limit=100")["items"]
check("past counts stay in the history", any(h["product_name"] == f"Count Switch {suffix}" and h["kind"] == "count" for h in hist))
check("another business keeps its own setting", call("GET", "/settings", token=t2["token"], branch="none")["settings"]["stock"]["stock_taking"] is True)
call("PUT", "/settings", {**st, "stock": {**st["stock"], "stock_taking": True}})
r = call("POST", "/stock/count", {"reason": "Shelf count", "lines": [{"product_id": st_prod, "counted": 4}]})
check("switched back on, stock takes work again", call("GET", "/settings")["settings"]["stock"]["stock_taking"] is True and st_level() == 4)

step("Roadmap 165: one shared barcode, several items — received and sold by quantity")
ean165 = f"88806{suffix[-7:]}".ljust(12, "0")[:12]
perf = call("POST", "/products", {"name": f"Perfume 50ML {suffix}", "marked_price": 300, "cost_price": 150, "barcode": ean165})["result"]["id"]
def perf_level():
    return next(l for l in call("GET", f"/products/{perf}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
before165 = len(call("GET", f"/products?q=Perfume 50ML {suffix}&status=all")["items"])
call("POST", "/stock/receive", {"product_id": perf, "quantity": 5, "barcodes": [ean165], "barcode_sources": ["scanner"]})
check("scanned once, quantity 5: five units in stock", perf_level() == 5, perf_level())
check("…on the one product (no duplicate catalogue entries)", len(call("GET", f"/products?q=Perfume 50ML {suffix}&status=all")["items"]) == before165 == 1)
look = call("GET", f"/products/lookup?code={ean165}")
check("the shared barcode finds the product", look["product"]["id"] == perf and look.get("stock_item") is None, look)
call("POST", "/sales", {"items": [{"product_id": perf, "quantity": 3, "unit_price": 300, "barcode": ean165, "scan_source": "scanner"}],
                        "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("sold 3 with one scan: stock falls by exactly 3", perf_level() == 2, perf_level())
r = call("POST", "/sales", {"items": [{"product_id": perf, "quantity": 3, "unit_price": 300, "barcode": ean165, "scan_source": "scanner"}],
                            "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("more than in stock is refused (negative stock off)", "error" in r and perf_level() == 2, r.get("error"))
uniq = call("POST", "/products", {"name": f"Unique Watch {suffix}", "marked_price": 900, "cost_price": 400, "track_items": True})["result"]["id"]
u1 = f"UW{suffix}01"
r = call("POST", "/stock/receive", {"product_id": uniq, "quantity": 2, "barcodes": [u1, u1], "barcode_sources": ["scanner", "scanner"]}, expect=422)
check("one individual barcode never counts as two items", "error" in r and next(l for l in call("GET", f"/products/{uniq}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"] == 0, r)

step("Roadmap 168: the business's barcode tracking default (Settings → Products)")
s168 = call("GET", "/settings")["settings"]
check("Allow Shared Barcodes Across Multiple Items is on by default", s168["product"]["shared_barcodes"] is True)
trk = lambda pid: call("GET", f"/products/{pid}")["product"]["track_items"]
p_shared = call("POST", "/products", {"name": f"Default Shared {suffix}", "marked_price": 10})["result"]["id"]
check("a new product with no mode chosen gets a shared barcode", trk(p_shared) is False)
p_unit = call("POST", "/products", {"name": f"Chosen Unit {suffix}", "marked_price": 10, "track_items": True})["result"]["id"]
check("…unless a mode is chosen for it (an exception)", trk(p_unit) is True)
sum0 = call("GET", "/products/tracking-summary")
call("PUT", "/settings", {**s168, "product": {**s168["product"], "shared_barcodes": False}}, token=clerk, expect=403)
check("only people who may change product settings can switch it", call("GET", "/settings")["settings"]["product"]["shared_barcodes"] is True)
call("PUT", "/settings", {**s168, "product": {**s168["product"], "shared_barcodes": False}})
check("switched off, and it stays off", call("GET", "/settings")["settings"]["product"]["shared_barcodes"] is False)
p_default_unit = call("POST", "/products", {"name": f"Default Unit {suffix}", "marked_price": 10})["result"]["id"]
check("off: a new product gets individual barcodes", trk(p_default_unit) is True)
p_exc = call("POST", "/products", {"name": f"Exception Shared {suffix}", "marked_price": 10, "track_items": False})["result"]["id"]
check("…a shared barcode can still be chosen for one product", trk(p_exc) is False)
check("existing products keep their mode when the default changes", trk(p_shared) is False and trk(p_unit) is True)
call("PUT", f"/products/{p_unit}", {"name": f"Chosen Unit {suffix} renamed", "marked_price": 12})
check("an edit that does not mention tracking never changes it", trk(p_unit) is True)
call("PUT", f"/products/{p_shared}", {"name": f"Default Shared {suffix} renamed", "marked_price": 12})
check("…either way", trk(p_shared) is False)
sum1 = call("GET", "/products/tracking-summary")
check("the settings page counts products per mode", sum1["individual"] == sum0["individual"] + 1 and sum1["shared"] == sum0["shared"] + 1, (sum0, sum1))
check("another business keeps its own default", call("GET", "/settings", token=t2["token"], branch="none")["settings"]["product"]["shared_barcodes"] is True)
call("PUT", "/settings", {**s168, "stock": {**s168["stock"], "barcode_requirement": "disabled"}, "product": {**s168["product"], "shared_barcodes": False}})
p_nobarcodes = call("POST", "/products", {"name": f"No Barcodes {suffix}", "marked_price": 10})["result"]["id"]
check("with barcode management off every new product counts by quantity", trk(p_nobarcodes) is False)
call("PUT", "/settings", s168)
check("back on", call("GET", "/settings")["settings"]["product"]["shared_barcodes"] is True and trk(p_unit) is True)

step("Roadmap 169: Product Barcode Nature — see and change several products' tracking")
trk169 = lambda pid: call("GET", f"/products/{pid}")["product"]["track_items"]
n169 = f"NAT{suffix}"
ind_a = call("POST", "/products", {"name": f"{n169} Perfume A", "marked_price": 10, "track_items": True})["result"]["id"]
ind_b = call("POST", "/products", {"name": f"{n169} Watch B", "marked_price": 10, "track_items": True})["result"]["id"]
shr_c = call("POST", "/products", {"name": f"{n169} Soap C", "marked_price": 10})["result"]["id"]
# Watch B has a unit in stock carrying its own barcode (roadmap 170: it can still become shared — the unit is converted).
u169 = call("POST", "/barcodes/generate", {"product_id": ind_b, "quantity": 1})["codes"][0]
call("POST", "/stock/receive", {"product_id": ind_b, "quantity": 1, "barcodes": [u169], "labels_attached": True, "labels_verified": True})
summ = call("GET", "/products/tracking-summary")
check("the counts cover every product per mode", summ["individual"] >= 2 and summ["shared"] >= 1, summ)
lst = call("GET", f"/products?q={n169}&status=all&tracking=individual")["items"]
check("the list filters by tracking", sorted(x["id"] for x in lst) == sorted([ind_a, ind_b]), [x["name"] for x in lst])
call("GET", "/products?tracking=sideways", expect=400)
mm = call("GET", f"/products/matching-ids?q={n169}&status=all&tracking=individual")
check("select all matching follows the tracking filter", sorted(mm["ids"]) == sorted([ind_a, ind_b]), mm)
pv = call("POST", "/products/tracking/preview", {"ids": [ind_a, ind_b, shr_c], "individual": False})
st = {i["id"]: i for i in pv["items"]}
check("preview: products ready to convert (with stock too, explained) and one already shared",
      st[ind_a]["status"] == "eligible" and st[ind_b]["status"] == "eligible" and "keep their count" in " ".join(st[ind_b]["notes"]) and st[shr_c]["status"] == "already", pv)
check("…nothing changes on a preview", trk169(ind_a) is True)
role169 = next(r_ for r_ in call("GET", "/roles") if "products.edit" not in (r_.get("permissions") or []) and "*" not in (r_.get("permissions") or []))
mail169 = f"nature{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Nature Viewer", "email": mail169, "pin": "4321", "role_id": role169["id"], "all_branches": True, "branch_ids": []})
viewer169 = call("POST", "/auth/login", {"email": mail169, "pin": "4321"})["token"]
call("POST", "/products/tracking/apply", {"ids": [ind_a], "individual": False}, token=viewer169, expect=403)
check("only people who may edit products can change it", trk169(ind_a) is True)
r = call("POST", "/products/tracking/preview", {"ids": [ind_a], "individual": False}, token=t2["token"], branch="none")
check("another business cannot see these products", r["items"][0]["status"] == "not_found", r)
ap = call("POST", "/products/tracking/apply", {"ids": [ind_a, ind_b, shr_c], "individual": False})
out = {i["id"]: i["outcome"] for i in ap["items"]}
check("apply: the eligible product becomes shared", out[ind_a] == "changed" and trk169(ind_a) is False, ap["summary"])
check("…without being made to have a product barcode", call("GET", f"/products/{ind_a}")["product"]["barcode"] is None)
check("…the one with stock converts too", out[ind_b] == "changed" and trk169(ind_b) is False)
check("…its unit is kept on record as converted, its stock unchanged", call("GET", f"/stock/barcode/{u169}")["items"][0]["status"] == "converted"
      and next(l for l in call("GET", f"/products/{ind_b}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"] == 1)
check("…and the shared one is reported, not touched", out[shr_c] == "already")
again = call("POST", "/products/tracking/apply", {"ids": [ind_a], "individual": False})
check("applying again changes nothing more", again["items"][0]["outcome"] == "already")
back = call("POST", "/products/tracking/apply", {"ids": [ind_a], "individual": True})
check("and back to individual items", back["items"][0]["outcome"] == "changed" and trk169(ind_a) is True)
call("PUT", "/settings/workflows/product.edit", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
pend = call("POST", "/products/tracking/apply", {"ids": [ind_a], "individual": False})
check("with product edits under approval the change waits, the product unchanged", pend["items"][0]["outcome"] == "pending_approval" and trk169(ind_a) is True, pend)
call("POST", f"/approvals/{pend['items'][0]['approval_id']}/approve", {"comments": ""})
check("…and applies on approval", trk169(ind_a) is False)
call("PUT", "/settings/workflows/product.edit", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
# Excel: Update existing products now applies Stock Tracking (and a blank cell keeps the product's own)
ind_b = call("POST", "/products", {"name": f"{n169} Watch B2", "marked_price": 10, "track_items": True})["result"]["id"]
call("PUT", "/settings/workflows/stock.add", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
held169 = call("POST", "/stock/receive", {"product_id": ind_b, "quantity": 1, "barcodes": [call("POST", "/barcodes/generate", {"product_id": ind_b, "quantity": 1})["codes"][0]], "labels_attached": True, "labels_verified": True})
call("PUT", "/settings/workflows/stock.add", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
code_a = call("GET", f"/products/{ind_a}")["product"]["code"]
code_b = call("GET", f"/products/{ind_b}")["product"]["code"]
code_c = call("GET", f"/products/{shr_c}")["product"]["code"]
book = make_xlsx(["Product Code", "Product Name", "Category", "Stock Tracking"],
                 [[code_a, f"{n169} Perfume A", "Kitchen", "Individual items"], [code_b, f"{n169} Watch B", "Kitchen", "Product barcode"], [code_c, f"{n169} Soap C", "Kitchen", ""]])
upx = upload_xlsx("products", book, mode="update", name=f"nature-{suffix}.xlsx")
msgs = {r_["row_no"]: " | ".join(m["message"] for m in r_["messages"]) for r_ in upx["rows"]}
check("the import preview says which tracking changes and which cannot", any("changes to Individual items" in m for m in msgs.values()) and any("cannot change yet" in m for m in msgs.values()), msgs)
done = import_now(upx["batch"]["id"], {"skip_invalid": True})
check("posted: Perfume A is individual again from the file", trk169(ind_a) is True, done.get("status"))
check("…Watch B2 (a stock request waiting) and Soap C (blank cell) keep theirs", trk169(ind_b) is True and trk169(shr_c) is False)
call("POST", f"/approvals/{held169['approval_id']}/reject", {"comments": "test"})

step("Roadmap 170: products with stock switch to one shared barcode — stock and history kept")
p170 = call("POST", "/products", {"name": f"Creed Aventus {suffix}", "marked_price": 30000, "track_items": True})["result"]["id"]
units170 = call("POST", "/barcodes/generate", {"product_id": p170, "quantity": 3})["codes"]
call("POST", "/stock/receive", {"product_id": p170, "quantity": 3, "barcodes": units170, "labels_attached": True, "labels_verified": True})
lvl170 = lambda: next(l for l in call("GET", f"/products/{p170}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
moves170 = lambda: call("GET", f"/stock/movements?product_id={p170}&period=year&limit=100")["total"]
m0 = moves170()
pv170 = call("POST", "/products/tracking/preview", {"ids": [p170], "individual": False})["items"][0]
check("3 items in stock with their own barcodes: ready to convert, not blocked", pv170["status"] == "eligible", pv170)
ap170 = call("POST", "/products/tracking/apply", {"ids": [p170], "individual": False})
check("converted to one shared barcode", ap170["items"][0]["outcome"] == "changed" and call("GET", f"/products/{p170}")["product"]["track_items"] is False, ap170)
check("…3 still in stock, no stock movement added", lvl170() == 3 and moves170() == m0, (lvl170(), moves170(), m0))
check("…each unit kept on record as converted, its history traceable", all(call("GET", f"/stock/barcode/{c}")["items"][0]["status"] == "converted" for c in units170))
lk = call("GET", f"/products/lookup?code={units170[0]}")
check("an old unit label still scans to the product (by quantity)", lk["product"]["id"] == p170 and lk.get("stock_item") is None, lk.get("stock_item"))
call("POST", "/stock/receive", {"product_id": p170, "quantity": 5, "barcodes": [units170[0]], "barcode_sources": ["scanner"]})
check("receive 5 more with one shared barcode: 3 + 5 = 8, nothing lost or counted twice", lvl170() == 8, lvl170())
call("POST", "/stock/receive", {"product_id": p170, "quantity": 1, "barcodes": [units170[1]], "barcode_sources": ["scanner"]})
check("…another old label of it is accepted as the product too", lvl170() == 9, lvl170())
call("POST", "/sales", {"items": [{"product_id": p170, "quantity": 2, "unit_price": 30000, "barcode": units170[2], "scan_source": "scanner"}],
                        "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("sold 2 by scanning an old label: stock falls by 2", lvl170() == 7, lvl170())
r = call("POST", "/stock/receive", {"product_id": p170, "quantity": 1, "barcodes": [u169], "barcode_sources": ["scanner"]}, expect=422)
check("another product's old label is still refused, naming that product", r["error"]["title"] == "Barcode belongs to another product", r)
q170 = call("POST", "/products", {"name": f"Bvlgari Gemme {suffix}", "marked_price": 20000, "track_items": True})["result"]["id"]
call("PUT", "/settings/workflows/stock.add", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
held170 = call("POST", "/stock/receive", {"product_id": q170, "quantity": 1, "barcodes": [call("POST", "/barcodes/generate", {"product_id": q170, "quantity": 1})["codes"][0]], "labels_attached": True, "labels_verified": True})
call("PUT", "/settings/workflows/stock.add", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
pq = call("POST", "/products/tracking/preview", {"ids": [q170], "individual": False})["items"][0]
check("work in progress: Conversion requires review, with the reason", pq["status"] == "review" and "waiting for approval" in " ".join(pq["reasons"]), pq)
aq = call("POST", "/products/tracking/apply", {"ids": [q170, p170], "individual": False})
check("…left as it is in a bulk change, counted as review", aq["summary"]["review"] == 1 and aq["summary"]["already"] == 1 and call("GET", f"/products/{q170}")["product"]["track_items"] is True, aq["summary"])
call("POST", f"/approvals/{held170['approval_id']}/reject", {"comments": "test"})
back170 = call("POST", "/products/tracking/apply", {"ids": [p170], "individual": True})
check("back to individual items: the converted labels are not brought back as units", back170["items"][0]["outcome"] == "changed"
      and call("GET", f"/stock/barcode/{units170[0]}")["items"][0]["status"] == "converted")

step("Roadmap 171: stock adjustment type Others, with a direction and a written explanation")
o171 = call("POST", "/products", {"name": f"Others Jar {suffix}", "marked_price": 50, "cost_price": 20})["result"]["id"]
call("POST", "/stock/receive", {"product_id": o171, "quantity": 10})
lv171 = lambda: next(l for l in call("GET", f"/products/{o171}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
why = "Stock correction following physical verification and reconciliation."
r = call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "quantity": 2, "reason": why}, expect=400)
check("Others needs a direction (added or removed)", "added or removed" in r["error"]["message"], r)
r = call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "direction": "out", "quantity": 2, "reason": "   "}, expect=400)
check("…and an explanation, never only spaces", lv171() == 10, r)
r = call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "direction": "out", "quantity": 2, "reason": "fix it"}, expect=400)
check("…that says something (at least 10 characters)", "Specify the adjustment reason" in r["error"]["message"] and lv171() == 10, r)
call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "direction": "out", "quantity": 2, "reason": why})
check("Others, removed 2: stock 10 → 8", lv171() == 8, lv171())
call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "direction": "in", "quantity": 3, "reason": "Found 3 jars in the back store after a recount"})
check("Others, added 3: stock 8 → 11", lv171() == 11, lv171())
r = call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "direction": "out", "quantity": 50, "reason": why}, expect=422)
check("the usual quantity checks apply (no negative stock)", lv171() == 11, r["error"])
hist171 = [h for h in call("GET", "/stock/adjustments?period=month&limit=100")["items"] if h["product_name"] == f"Others Jar {suffix}"]
check("history keeps the type and the explanation with who, branch, quantity and time",
      any(h["kind"] == "other" and h["reason"] == why and h["delta"] == -2 and h["created_by_name"] and h["branch_name"] for h in hist171), hist171[:2])
call("PUT", "/settings/workflows/stock.adjust", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
pend171 = call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "direction": "out", "quantity": 1, "reason": "Sample given to a wholesale buyer for testing"})
req171 = next(a_ for a_ in call("GET", "/approvals?status=pending")["items"] if a_["id"] == pend171["approval_id"])
check("approvers see Others and the explanation before deciding; stock unchanged", req171["summary"].startswith("Others") and "wholesale buyer" in req171["summary"] and lv171() == 11, req171["summary"])
call("POST", f"/approvals/{pend171['approval_id']}/approve", {"comments": ""})
check("…applied on approval", lv171() == 10)
call("PUT", "/settings/workflows/stock.adjust", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
u171p = call("POST", "/products", {"name": f"Others Watch {suffix}", "marked_price": 900, "track_items": True})["result"]["id"]
u171 = call("POST", "/barcodes/generate", {"product_id": u171p, "quantity": 1})["codes"][0]
call("POST", "/stock/receive", {"product_id": u171p, "quantity": 1, "barcodes": [u171], "labels_attached": True, "labels_verified": True})
call("POST", "/stock/adjustments", {"product_id": u171p, "kind": "other", "direction": "out", "quantity": 1, "barcode": u171, "reason": "Unit kept as a display piece, not for sale"})
check("an item with its own barcode: Others removes that unit", call("GET", f"/stock/barcode/{u171}")["items"][0]["status"] == "written_off")
call("POST", "/stock/adjustments", {"product_id": o171, "kind": "other", "direction": "out", "quantity": 1, "reason": why}, token=t2["token"], branch="none", expect=404)
check("another business cannot adjust it", lv171() == 10)

step("Roadmap 172: deleting inventory captured in error — approval, reversal, barcode release")
v172 = call("POST", "/products", {"name": f"Void Soap {suffix}", "marked_price": 30, "cost_price": 10})["result"]["id"]
call("POST", "/stock/receive", {"product_id": v172, "quantity": 5})
lv172 = lambda pid=v172: next(l for l in call("GET", f"/products/{pid}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
mv = lambda pid: [m for m in call("GET", f"/stock/movements?product_id={pid}&period=year&limit=50")["items"]]
rec = next(m for m in mv(v172) if m["kind"] == "received")
chk = call("GET", f"/stock/movements/{rec['id']}/void")
check("the check shows product, branch, quantity and stock now", chk["eligible"] and chk["max_quantity"] == 5 and chk["on_hand"] == 5 and chk["product"] == f"Void Soap {suffix}", chk)
r = call("POST", f"/stock/movements/{rec['id']}/void", {"reason": "   ", "quantity": 2}, expect=400)
check("a written reason is required (spaces only refused)", "reason" in r["error"]["message"])
why172 = "Received twice by mistake on the same delivery note"
p1 = call("POST", f"/stock/movements/{rec['id']}/void", {"reason": why172, "quantity": 2})
check("inventory deletion goes to approval by default; stock unchanged meanwhile", p1.get("pending_approval") and lv172() == 5, p1)
r = call("POST", f"/stock/movements/{rec['id']}/void", {"reason": why172, "quantity": 1}, expect=422)
check("only one request may wait per receipt line", "already waiting" in r["error"]["message"], r)
row = next(m for m in mv(v172) if m["id"] == rec["id"])
check("the line shows the request is pending", row["void_status"] == "pending" and row["reversed_qty"] == 0, row)
req = next(a_ for a_ in call("GET", "/approvals?status=pending")["items"] if a_["id"] == p1["approval_id"])
check("approvers see product, quantity, branch and reason", req["action"] == "stock.void" and "2 × Void Soap" in req["summary"] and why172 in req["summary"], req["summary"])
call("POST", f"/approvals/{p1['approval_id']}/reject", {"comments": "Counted again, it was right"})
check("rejected: inventory unchanged", lv172() == 5 and next(m for m in mv(v172) if m["id"] == rec["id"])["void_status"] == "rejected")
p2 = call("POST", f"/stock/movements/{rec['id']}/void", {"reason": why172, "quantity": 2})
call("POST", f"/approvals/{p2['approval_id']}/approve", {"comments": ""})
check("approved: 2 removed from the branch's stock (5 → 3)", lv172() == 3, lv172())
ms = mv(v172)
check("a reversal movement is added; the original receipt stays, marked reversed",
      any(m["kind"] == "receipt_reversal" and m["quantity"] == -2 for m in ms) and next(m for m in ms if m["id"] == rec["id"])["reversed_qty"] == 2, [(m["kind"], m["quantity"]) for m in ms])
r = call("POST", f"/stock/movements/{rec['id']}/void", {"reason": why172, "quantity": 4}, expect=400)
check("cannot reverse more than the line still holds", "1 to 3" in r["error"]["message"], r)
# Items with their own barcode: release and reuse
w172 = call("POST", "/products", {"name": f"Void Watch {suffix}", "marked_price": 900, "track_items": True})["result"]["id"]
g172 = call("POST", "/barcodes/generate", {"product_id": w172, "quantity": 1})["codes"][0]
call("POST", "/stock/receive", {"product_id": w172, "quantity": 1, "barcodes": [g172], "labels_attached": True, "labels_verified": True})
it172 = call("GET", f"/stock/barcode/{g172}")["items"][0]["id"]
pi = call("POST", f"/stock/items/{it172}/void", {"reason": "Label scanned onto the wrong product box"})
check("an item's deletion waits too; the item stays in stock", pi.get("pending_approval") and call("GET", f"/stock/barcode/{g172}")["items"][0]["status"] == "in_stock")
call("POST", f"/approvals/{pi['approval_id']}/approve", {"comments": ""})
check("approved: the item is deleted from stock", call("GET", f"/stock/barcode/{g172}")["items"][0]["status"] == "voided" and lv172(w172) == 0)
call("POST", "/stock/receive", {"product_id": w172, "quantity": 1, "barcodes": [g172], "labels_attached": True, "labels_verified": True})
check("its barcode is released: received again on a new unit", lv172(w172) == 1 and any(i["status"] == "in_stock" for i in call("GET", f"/stock/barcode/{g172}")["items"]))
mcode = f"88{suffix[-6:]}0172"
call("POST", "/stock/receive", {"product_id": w172, "quantity": 1, "barcodes": [mcode], "barcode_sources": ["manual"]})
mit = next(i for i in call("GET", f"/stock/barcode/{mcode}")["items"] if i["status"] == "in_stock")["id"]
pm = call("POST", f"/stock/items/{mit}/void", {"reason": "Manufacturer barcode typed on the wrong product"})
call("POST", f"/approvals/{pm['approval_id']}/approve", {"comments": ""})
call("POST", "/stock/receive", {"product_id": w172, "quantity": 1, "barcodes": [mcode], "barcode_sources": ["manual"]})
check("a manufacturer's barcode is reusable once released", lv172(w172) == 2, lv172(w172))
# Consumed stock is not deleted
live = next(i for i in call("GET", f"/stock/barcode/{g172}")["items"] if i["status"] == "in_stock")["id"]
call("POST", "/sales", {"items": [{"product_id": w172, "quantity": 1, "unit_price": 900, "barcode": g172, "scan_source": "scanner"}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
cs = call("GET", f"/stock/items/{live}/void")
check("a sold item cannot be deleted (a return corrects it)", not cs["eligible"] and "no longer in stock" in cs["problem"], cs)
r = call("POST", f"/stock/items/{live}/void", {"reason": "Trying to delete a sold item"}, expect=422)
check("…refused by the server too", r["error"]["title"] == "Cannot delete this stock", r)
# A code still needed is not released
s172 = call("POST", "/products", {"name": f"Void Shared {suffix}", "marked_price": 10, "barcode": f"77{suffix[-6:]}172"})["result"]["id"]
call("POST", "/stock/receive", {"product_id": s172, "quantity": 2, "barcodes": [f"77{suffix[-6:]}172"]})
rs = next(m for m in mv(s172) if m["kind"] == "received")
ps = call("POST", f"/stock/movements/{rs['id']}/void", {"reason": "Received under the wrong product"})
call("POST", f"/approvals/{ps['approval_id']}/approve", {"comments": ""})
check("a shared product barcode is never released", lv172(s172) == 0 and call("GET", f"/products/{s172}")["product"]["barcode"] == f"77{suffix[-6:]}172")
# Who may, and where
role172 = next(r_ for r_ in call("GET", "/roles") if "stock.adjust" not in (r_.get("permissions") or []) and "*" not in (r_.get("permissions") or []))
mail172 = f"void{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Void Viewer", "email": mail172, "pin": "4321", "role_id": role172["id"], "all_branches": True, "branch_ids": []})
vt172 = call("POST", "/auth/login", {"email": mail172, "pin": "4321"})["token"]
call("POST", f"/stock/movements/{rec['id']}/void", {"reason": why172, "quantity": 1}, token=vt172, expect=403)
call("GET", f"/stock/movements/{rec['id']}/void", token=t2["token"], branch="none", expect=404)
check("only people who may adjust stock can ask; another business cannot see the line", lv172() == 3)
call("PUT", "/settings/workflows/stock.void", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
d172 = call("POST", f"/stock/movements/{rec['id']}/void", {"reason": why172, "quantity": 1})
check("with the approval switched off the deletion applies at once", not d172.get("pending_approval") and lv172() == 2, d172)
call("PUT", "/settings/workflows/stock.void", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})

step("Roadmap 175: a short deletion reason is enough")
v175 = call("POST", "/products", {"name": f"Void Short {suffix}", "marked_price": 5})["result"]["id"]
call("POST", "/stock/receive", {"product_id": v175, "quantity": 3})
rec175 = next(m for m in mv(v175) if m["kind"] == "received")
r = call("POST", f"/stock/movements/{rec175['id']}/void", {"reason": "", "quantity": 1}, expect=400)
check("an empty reason is refused", "reason" in r["error"]["message"])
p175 = call("POST", f"/stock/movements/{rec175['id']}/void", {"reason": "Error", "quantity": 1})
check("'Error' is accepted and goes to approval; stock unchanged until approved", p175.get("pending_approval") and lv172(v175) == 3, p175)
ap175 = next(a_ for a_ in call("GET", "/approvals?status=pending")["items"] if a_["id"] == p175["approval_id"])
check("the reason is kept in the approval request", "Error" in ap175["summary"], ap175["summary"])
call("POST", f"/approvals/{p175['approval_id']}/approve", {"comments": ""})
check("approved: then the stock changes (3 → 2)", lv172(v175) == 2)

step("Roadmap 173: one product with several shared barcodes")
bc1, bc2 = f"321{suffix[-6:]}6", f"321{suffix[-6:]}7"
pa = call("POST", "/products", {"name": f"Product A {suffix}", "marked_price": 100, "barcode": bc1})["result"]["id"]
pb = call("POST", "/products", {"name": f"Product B {suffix}", "marked_price": 50, "barcode": f"555{suffix[-6:]}0"})["result"]["id"]
lv173 = lambda pid=pa: next(l for l in call("GET", f"/products/{pid}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
r = call("POST", f"/products/{pa}/barcodes", {"barcode": bc2})
check("a second barcode is added to Product A", call("GET", f"/products/{pa}")["barcodes"] == [bc2] and call("GET", f"/products/{pa}")["product"]["barcode"] == bc1, r)
check("adding it again changes nothing", call("POST", f"/products/{pa}/barcodes", {"barcode": bc2}).get("already") is True)
r = call("POST", f"/products/{pa}/barcodes", {"barcode": f"555{suffix[-6:]}0"}, expect=422)
check("another product's barcode is refused, naming it", r["error"]["title"] == "Barcode already in use" and f"Product B {suffix}" in r["error"]["message"], r)
r = call("PUT", f"/products/{pb}", {"name": f"Product B {suffix}", "marked_price": 50, "barcode": bc2}, expect=422)
check("…and no other product may take it as its main barcode", "already belongs" in r["error"]["message"], r)
lk = call("GET", f"/products/lookup?code={bc2}")
check("either barcode identifies Product A", lk["product"]["id"] == pa and lk["barcode_match"] is True and call("GET", f"/products/lookup?code={bc1}")["barcode_match"] is True)
call("POST", "/stock/receive", {"product_id": pa, "quantity": 6, "barcodes": [bc1, bc2], "barcode_counts": {bc1: 3, bc2: 3}, "barcode_sources": ["scanner", "scanner"]})
check("received 3 under each barcode: 6 units of one product (counted once)", lv173() == 6, lv173())
rec173 = [m for m in call("GET", f"/stock/movements?product_id={pa}&period=year&limit=10")["items"] if m["kind"] == "received"]
mv173 = rec173[0]
# Roadmap 206: one ledger row per barcode (they add up to the receipt), each noting the whole delivery.
check("the movement notes which barcodes the units came under", f"{bc1} × 3" in mv173["notes"] and f"{bc2} × 3" in mv173["notes"]
      and sum(m["quantity"] for m in rec173) == 6 and sorted((m["barcode"], m["quantity"]) for m in rec173) == sorted([(bc1, 3), (bc2, 3)]), [(m["barcode"], m["quantity"]) for m in rec173])
r = call("POST", "/stock/receive", {"product_id": pa, "quantity": 5, "barcodes": [bc1, bc2], "barcode_counts": {bc1: 3, bc2: 3}}, expect=400)
check("counts that do not add up are refused", "add up" in r["error"]["message"], r)
r = call("POST", "/stock/receive", {"product_id": pa, "quantity": 1, "barcodes": [f"999{suffix[-6:]}1"]}, expect=422)
check("a barcode not on the product is refused, with the way to add it", r["error"]["title"] == "Barcode not on this product", r)
r = call("POST", "/stock/receive", {"product_id": pa, "quantity": 1, "barcodes": [f"555{suffix[-6:]}0"]}, expect=422)
check("another product's barcode is refused with its name", r["error"]["title"] == "Barcode belongs to another product" and f"Product B {suffix}" in r["error"]["message"], r)
s173 = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**s173, "sales": {**s173["sales"], "require_barcode_clearance": True}})
call("POST", "/sales", {"items": [{"product_id": pa, "quantity": 2, "unit_price": 100, "barcode": bc2, "scan_source": "scanner"}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("the till accepts the second barcode and takes 2 off the product (6 → 4)", lv173() == 4, lv173())
r = call("POST", "/sales", {"items": [{"product_id": pa, "quantity": 1, "unit_price": 100, "barcode": f"555{suffix[-6:]}0", "scan_source": "scanner"}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("…and refuses another product's barcode", r["error"]["title"] == "Barcode mismatch", r)
call("PUT", "/settings", s173)
call("DELETE", f"/products/{pa}/barcodes/{bc2}")
call("GET", f"/products/lookup?code={bc2}", expect=404)
check("removing the barcode releases it", call("GET", f"/products/{pa}")["barcodes"] == [])
call("POST", f"/products/{pb}/barcodes", {"barcode": bc2})
check("…so another product can take it", call("GET", f"/products/lookup?code={bc2}")["product"]["id"] == pb)
tp173 = call("POST", "/products", {"name": f"Unit Watch {suffix}", "marked_price": 900, "track_items": True})["result"]["id"]
r = call("POST", f"/products/{tp173}/barcodes", {"barcode": f"777{suffix[-6:]}3"}, expect=422)
check("a product with its own barcode per item does not take shared barcodes", r["error"]["title"] == "Barcodes are per item", r)
call("GET", f"/products/lookup?code={bc1}", token=t2["token"], branch="none", expect=404)
call("POST", f"/products/{pa}/barcodes", {"barcode": "123"}, token=t2["token"], branch="none", expect=404)
check("another business neither finds nor changes these barcodes", True)

step("Roadmap 174: Allow Multiple Barcodes per Product")
s174 = call("GET", "/settings")["settings"]
check("Allow Multiple Barcodes per Product is on by default", s174["product"]["multiple_barcodes"] is True)
m1, m2, m3 = f"41{suffix[-6:]}741", f"41{suffix[-6:]}742", f"41{suffix[-6:]}743"
pm = call("POST", "/products", {"name": f"Multi {suffix}", "marked_price": 40, "barcode": m1})["result"]["id"]
call("POST", f"/products/{pm}/barcodes", {"barcode": m2})
lv174 = lambda: next(l for l in call("GET", f"/products/{pm}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
call("PUT", "/settings", {**s174, "product": {**s174["product"], "multiple_barcodes": False}}, token=clerk, expect=403)
check("only people who may change product settings can switch it", call("GET", "/settings")["settings"]["product"]["multiple_barcodes"] is True)
call("PUT", "/settings", {**s174, "product": {**s174["product"], "multiple_barcodes": False}})
check("switched off, and it stays off", call("GET", "/settings")["settings"]["product"]["multiple_barcodes"] is False)
r = call("POST", f"/products/{pm}/barcodes", {"barcode": m3}, expect=422)
check("off: no new extra barcode on a product that has one", r["error"]["title"] == "One barcode per product", r)
fresh174 = call("POST", "/products", {"name": f"Multi Fresh {suffix}", "marked_price": 40})["result"]["id"]
call("POST", f"/products/{fresh174}/barcodes", {"barcode": m3})
check("…a product's first barcode is still allowed", call("GET", f"/products/{fresh174}")["product"]["barcode"] == m3)
check("existing extra barcodes are kept", call("GET", f"/products/{pm}")["barcodes"] == [m2])
check("…still found by a scan", call("GET", f"/products/lookup?code={m2}")["product"]["id"] == pm)
call("POST", "/stock/receive", {"product_id": pm, "quantity": 4, "barcodes": [m1, m2], "barcode_counts": {m1: 2, m2: 2}})
check("…still received under (2 + 2 = 4, stock untouched otherwise)", lv174() == 4, lv174())
call("POST", "/sales", {"items": [{"product_id": pm, "quantity": 1, "unit_price": 40, "barcode": m2, "scan_source": "scanner"}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("…still sold at the till", lv174() == 3)
summ174 = call("GET", "/products/tracking-summary")
check("the settings page counts products with more than one barcode", summ174["multiple"] >= 1, summ174)
call("DELETE", f"/products/{pm}/barcodes/{m2}")
check("an extra barcode can still be removed while off", call("GET", f"/products/{pm}")["barcodes"] == [])
r = call("POST", f"/products/{pm}/barcodes", {"barcode": m2}, expect=422)
check("…and not added back while off", r["error"]["title"] == "One barcode per product")
check("another business keeps its own setting", call("GET", "/settings", token=t2["token"], branch="none")["settings"]["product"]["multiple_barcodes"] is True)
call("PUT", "/settings", s174)
call("POST", f"/products/{pm}/barcodes", {"barcode": m2})
check("on again: extra barcodes can be added", call("GET", f"/products/{pm}")["barcodes"] == [m2])

step("Roadmap 176: one product, a price per branch; branch filters; transfer price confirmation")
bA = BRANCH
bB = call("POST", "/branches", {"name": f"Branch B {suffix}", "code": f"BB{suffix}"})["id"]
bC = call("POST", "/branches", {"name": f"Branch C {suffix}", "code": f"BC{suffix}"})["id"]
code176 = f"76{suffix[-6:]}176"
pA = call("POST", "/products", {"name": f"Product A {suffix} 176", "marked_price": 100000, "barcode": code176})["result"]["id"]
bp = lambda pid=pA: {x["branch_id"]: x for x in call("GET", f"/products/{pid}/branch-prices")["branches"]}
check("a new product has its default price at every branch", bp()[bA]["price"] == "100000.00" and bp()[bB]["uses_default"] is True, bp()[bB])
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bB, "price": 120000, "expected": None}]})
check("Branch B gets its own price (120,000); Branch A keeps 100,000 — one product record",
      bp()[bB]["price"] == "120000.00" and bp()[bB]["uses_default"] is False and bp()[bA]["price"] == "100000.00"
      and len(call("GET", f"/products?q=Product A {suffix} 176&status=all")["items"]) == 1)
r = call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bB, "price": 125000, "expected": None}]}, expect=422)
check("a change made on a stale price is refused (no silent overwrite)", r["error"]["title"] == "Price changed meanwhile" and "120,000" in r["error"]["message"] and bp()[bB]["price"] == "120000.00", r)
aud = call("GET", f"/audit?entity_id={pA}&limit=10")
row176 = next((e for e in aud["items"] if e["action"] == "branch_price"), None)
check("the change is audited: before, after, branch, person", row176 is not None and "100000" in json.dumps(row176) and "120000" in json.dumps(row176) and row176.get("branch_name"), row176)
mgrA = clerk  # a Manager at Branch A only
r = call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bB, "price": 1, "expected": 120000}]}, token=mgrA, expect=403)
check("a person cannot set the price at a branch that is not theirs", bp()[bB]["price"] == "120000.00")
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bA, "price": 101000, "expected": None}]}, token=mgrA)
check("…but can at their own branch, without touching Branch B", bp()[bA]["price"] == "101000.00" and bp()[bB]["price"] == "120000.00")
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bA, "price": None, "expected": 101000}]})
check("a branch can go back to the default price", bp()[bA]["price"] == "100000.00" and bp()[bA]["uses_default"] is True)
body176 = {"name": f"Product A {suffix} 176", "marked_price": 99000, "barcode": code176}
r = call("PUT", f"/products/{pA}", body176, token=mgrA, expect=422)
check("the default price (other branches use it) cannot be changed by someone without those branches", r["error"]["title"] == "Default price" and "not one of your branches" in r["error"]["message"], r)
smail = f"seller176{suffix.lower()}@sshop.test"
call("POST", "/users", {"name": "Seller 176", "email": smail, "pin": "4321", "role_id": next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Salesperson"), "all_branches": True, "branch_ids": []})
seller176 = call("POST", "/auth/login", {"email": smail, "pin": "4321"})["token"]
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bA, "price": 1, "expected": None}]}, token=seller176, expect=403)
check("without Set selling prices, no price can be changed", bp()[bA]["price"] == "100000.00")
check("Set selling prices is a permission of its own", any(p_[0] == "products.price" for g in call("GET", "/permissions") for p_ in g["permissions"]))

# The till prices by the transaction's branch
pos = lambda br: next(x for x in call("GET", f"/pos/products?q=Product A {suffix} 176&all=true", branch=br) if x["id"] == pA)
check("the till at Branch A shows 100,000; at Branch B 120,000", pos(bA)["marked_price"] == "100000.00" and pos(bB)["marked_price"] == "120000.00", (pos(bA)["marked_price"], pos(bB)["marked_price"]))
lk = lambda br: call("GET", f"/products/lookup?code={code176}", branch=br)["product"]
check("scanning the same barcode: the same product, each branch's price", lk(bA)["id"] == lk(bB)["id"] == pA and lk(bA)["marked_price"] == "100000.00" and lk(bB)["marked_price"] == "120000.00")
call("POST", "/stock/receive", {"product_id": pA, "quantity": 3, "branch_id": bA})
call("POST", "/stock/receive", {"product_id": pA, "quantity": 2, "branch_id": bB, "marked_price": 120000}, branch=bB)
check("receiving at Branch B at its own price changes no price", bp()[bB]["price"] == "120000.00" and bp()[bA]["price"] == "100000.00")
sB = call("POST", "/sales", {"items": [{"product_id": pA, "quantity": 1, "unit_price": 120000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, branch=bB)
sA = call("POST", "/sales", {"items": [{"product_id": pA, "quantity": 1, "unit_price": 100000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("a sale at Branch B is priced 120,000 with no discount; at Branch A 100,000", float(sB["items"][0]["marked_price"]) == 120000 and float(sB["items"][0]["discount"]) == 0
      and float(sA["items"][0]["marked_price"]) == 100000, (sB["items"][0], sA["items"][0]))
sB2 = call("POST", "/sales", {"items": [{"product_id": pA, "quantity": 1, "unit_price": 100000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, branch=bB)
check("…selling at Branch A's price in Branch B is a 20,000 discount, checked by the server", float(sB2["items"][0]["marked_price"]) - float(sB2["items"][0]["unit_price"]) == 20000, sB2["items"][0])
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bB, "price": 130000, "expected": 120000}]})
check("a later price change leaves completed sales at their recorded price", float(call("GET", f"/sales/{sB['sale']['id']}")["items"][0]["marked_price"]) == 120000)
call("POST", "/stock/receive", {"product_id": pA, "quantity": 1, "branch_id": bA, "marked_price": 98000})
check("a new price typed when receiving at Branch A changes Branch A only (several branches)", bp()[bA]["price"] == "98000.00" and bp()[bA]["uses_default"] is False
      and bp()[bB]["price"] == "130000.00" and bp()[bC]["price"] == "100000.00")
call("POST", "/stock/receive", {"product_id": pA, "quantity": 1, "branch_id": bA, "marked_price": 97000}, token=seller176, expect=403)
check("…and needs Set selling prices", bp()[bA]["price"] == "98000.00")
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bA, "price": None, "expected": 98000}, {"branch_id": bB, "price": 120000, "expected": 130000}]})
check("several branches' prices change together", bp()[bA]["price"] == "100000.00" and bp()[bB]["price"] == "120000.00")

# Branch filters: stock and catalogue
lvl = lambda **q: next((x for x in call("GET", "/stock?q=Product A " + suffix + " 176&" + "&".join(f"{k}={v}" for k, v in q.items()))["items"] if x["product_id"] == pA), None)
check("Stock: the Current Branch by default (Branch A: 3 − 1 sold + 1 = 3)", lvl()["on_hand"] == 3, lvl())
check("Stock: another branch without changing the working branch (Branch B: 2 − 2 sold = 0)", lvl(branch_id=bB)["on_hand"] == 0)
allv = lvl(all="true")
check("Stock: All accessible branches adds up and names the branches", allv["on_hand"] == 3 and any(b_["branch_id"] == bA for b_ in allv["branches"]), allv)
call("GET", f"/stock?branch_id={bB}", token=mgrA, expect=403)
check("a person restricted to Branch A cannot open Branch B's stock", True)
mine_all = next(x for x in call("GET", f"/stock?q=Product A {suffix} 176&all=true", token=mgrA)["items"] if x["product_id"] == pA)
check("…and All accessible branches means theirs only", [b_["branch_id"] for b_ in mine_all["branches"]] == [bA], mine_all["branches"])
mv176 = call("GET", f"/stock/movements?product_id={pA}&period=year&branch_id={bB}")["items"]
check("Movements filter by branch", mv176 and all(m["branch_name"] == f"Branch B {suffix}" for m in mv176))
pB = call("POST", "/products", {"name": f"Only B {suffix} 176", "marked_price": 50, "all_branches": False, "branch_ids": [bB]})["result"]["id"]
cat = lambda **q: [x["id"] for x in call("GET", "/products?q=176&status=all&" + "&".join(f"{k}={v}" for k, v in q.items()))["items"]]
check("Catalogue at Branch A: products sold there (Only B left out)", pA in cat(available_at="branch") and pB not in cat(available_at="branch"))
check("Catalogue at Branch B: Only B included, priced for Branch B", pB in cat(available_at="branch", branch_id=bB)
      and next(x for x in call("GET", f"/products?q=176&available_at=branch&branch_id={bB}")["items"] if x["id"] == pA)["marked_price"] == "120000.00")
row_all = next(x for x in call("GET", "/products?q=176&available_at=all")["items"] if x["id"] == pA)
check("Catalogue across branches: one row per product, each branch's price listed", pB in cat(available_at="all") and row_all["marked_price"] == "100000.00"
      and {b_["branch_id"]: b_["price"] for b_ in row_all["branches"]}[bB] == "120000.00", row_all)
check("…a person at Branch A only never sees Only B", pB not in [x["id"] for x in call("GET", "/products?q=176&available_at=all", token=mgrA)["items"]])
check("Select all matching follows the branch filter", pB not in call("GET", "/products/matching-ids?q=176&available_at=branch")["ids"] and pB in call("GET", "/products/matching-ids?q=176&available_at=all")["ids"])
check("without the filter other screens still find every product", pB in cat())

# Transfers: destination price confirmation
pc = call("GET", f"/transfers/prices?to_branch_id={bB}&products={pA}")
check("a transfer shows both branches' prices", pc["items"][0]["source_price"] == "100000.00" and pc["items"][0]["dest_price"] == "120000.00" and pc["may_set_price"] is True, pc)
call("PUT", "/settings/workflows/stock.transfer", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
tk = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1}], "submit": True})
apv = next(x for x in call("GET", "/approvals?status=pending")["items"] if x["id"] == tk["approval_id"])
check("the approval names the product, quantity and route — not only the number", f"1 × Product A {suffix} 176" in apv["summary"] and f"Branch B {suffix}" in apv["summary"], apv["summary"])
check("…with each line's prices and the proposed price action (Keep Destination Price by default)",
      apv["payload"]["lines"][0]["source_price"] == "100000.00" and apv["payload"]["lines"][0]["dest_price"] == "120000.00" and apv["payload"]["lines"][0]["price_action"] == "keep", apv["payload"])
call("POST", f"/approvals/{tk['approval_id']}/approve", {"comments": ""})
call("POST", f"/transfers/{tk['id']}/dispatch")
call("POST", f"/transfers/{tk['id']}/receive", branch=bB)
check("by default the destination keeps its price", bp()[bB]["price"] == "120000.00" and call("GET", f"/transfers/{tk['id']}")["prices"][0]["status"] == "unchanged")
call("PUT", "/settings/workflows/stock.transfer", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
r = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1, "price_action": "source"}], "submit": True}, expect=422)
check("changing the destination price needs explicit confirmation", r["error"]["title"] == "Confirm the price change", r)
ts = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1, "price_action": "source"}], "submit": True, "price_confirmed": True})
pl = call("GET", f"/transfers/{ts['id']}")["prices"][0]
check("Use Source Branch Price: authorised by someone allowed, not applied before the stock arrives", pl["status"] == "authorized" and pl["new_price"] == "100000.00" and bp()[bB]["price"] == "120000.00", pl)
call("POST", f"/transfers/{ts['id']}/dispatch")
call("POST", f"/transfers/{ts['id']}/receive", branch=bB)
check("…applied when received: Branch B now 100,000, Branch A unchanged", bp()[bB]["price"] == "100000.00" and bp()[bA]["price"] == "100000.00"
      and call("GET", f"/transfers/{ts['id']}")["prices"][0]["status"] == "applied")
call("POST", "/stock/receive", {"product_id": pA, "quantity": 5, "branch_id": bA})
tr_ = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1, "price_action": "custom", "new_price": 115000}], "submit": True, "price_confirmed": True}, token=mgrA)
check("someone without rights at the destination can only request the price change", call("GET", f"/transfers/{tr_['id']}")["prices"][0]["status"] == "requested")
call("POST", f"/transfers/{tr_['id']}/prices/{pA}", {"decision": "authorize"}, token=mgrA, expect=403)
call("POST", f"/transfers/{tr_['id']}/dispatch", token=mgrA)
call("POST", f"/transfers/{tr_['id']}/receive", branch=bB)
check("a requested change is not applied on receipt", bp()[bB]["price"] == "100000.00")
call("POST", f"/transfers/{tr_['id']}/prices/{pA}", {"decision": "authorize"})
check("authorised after receipt by someone allowed at Branch B: applied at once (115,000)", bp()[bB]["price"] == "115000.00" and call("GET", f"/transfers/{tr_['id']}")["prices"][0]["status"] == "applied")
td = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1, "price_action": "custom", "new_price": 90000}], "submit": True, "price_confirmed": True}, token=mgrA)
call("POST", f"/transfers/{td['id']}/prices/{pA}", {"decision": "decline"})
check("a declined change leaves the destination price", bp()[bB]["price"] == "115000.00" and call("GET", f"/transfers/{td['id']}")["prices"][0]["status"] == "declined")
tst = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1, "price_action": "custom", "new_price": 111000}], "submit": True, "price_confirmed": True})
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bB, "price": 116000, "expected": 115000}]})
call("POST", f"/transfers/{tst['id']}/dispatch")
call("POST", f"/transfers/{tst['id']}/receive", branch=bB)
pl = call("GET", f"/transfers/{tst['id']}")["prices"][0]
check("a destination price changed meanwhile is not overwritten: back to requested, with the reason", bp()[bB]["price"] == "116000.00" and pl["status"] == "requested" and "changed" in pl["note"], pl)
tc = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1, "price_action": "custom", "new_price": 1}], "submit": True, "price_confirmed": True})
call("POST", f"/transfers/{tc['id']}/cancel", {"reason": "Not needed"})
check("a cancelled transfer changes no price", call("GET", f"/transfers/{tc['id']}")["prices"][0]["status"] == "not_applied" and bp()[bB]["price"] == "116000.00")
same = call("POST", "/transfers", {"to_branch_id": bB, "items": [{"product_id": pA, "quantity": 1, "price_action": "custom", "new_price": 116000}], "submit": True})
check("a 'change' to the price the destination already has is no change", call("GET", f"/transfers/{same['id']}")["prices"][0]["status"] == "unchanged")
call("POST", f"/transfers/{same['id']}/cancel", {"reason": "Test"})

# Approval of branch prices follows Product edit; tenancy
call("PUT", "/settings/workflows/product.edit", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
pe = call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bB, "price": 117000, "expected": 116000}]})
check("with Product edit approval on, a branch price waits for approval", pe.get("pending_approval") and bp()[bB]["price"] == "116000.00", pe)
call("POST", f"/approvals/{pe['approval_id']}/approve", {"comments": ""})
check("…and applies once approved", bp()[bB]["price"] == "117000.00")
call("PUT", "/settings/workflows/product.edit", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
call("GET", f"/products/{pA}/branch-prices", token=t2["token"], branch="none", expect=404)
call("PUT", f"/products/{pA}/branch-prices", {"changes": [{"branch_id": bB, "price": 1, "expected": 117000}]}, token=t2["token"], branch="none", expect=403)
check("another business neither sees nor changes these prices", bp()[bB]["price"] == "117000.00")

step("Roadmap 178: a credit sale shows exactly what was sold")
p178 = call("POST", "/products", {"name": f"Credit Watch {suffix}", "marked_price": 1000, "code": f"CW{suffix}"})["result"]["id"]
call("POST", "/stock/receive", {"product_id": p178, "quantity": 2})
c178 = call("POST", "/customers", {"mobile": "07" + str(int(time.time() * 1000))[-8:], "first_name": "Titus"})["id"]
s178 = call("POST", "/sales", {"customer_id": c178, "items": [{"product_id": p178, "quantity": 1, "unit_price": 900}], "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
d178 = call("GET", f"/credit/{s178['credit']['id']}")
it178 = d178["items"][0]
check("the credit sale lists the product: name, code, quantity, price, discount and amount",
      it178["product_name"] == f"Credit Watch {suffix}" and it178["product_code"] == f"CW{suffix}" and it178["quantity"] == 1
      and float(it178["marked_price"]) == 1000 and float(it178["discount"]) == 100 and float(it178["line_total"]) == 900 and it178["product_id"] == p178, it178)
call("PUT", f"/products/{p178}", {"name": f"Renamed Watch {suffix}", "marked_price": 1500, "code": f"RW{suffix}"})
it178 = call("GET", f"/credit/{s178['credit']['id']}")["items"][0]
check("after renaming and repricing the product the credit sale still shows it as sold (and the new name)",
      it178["product_name"] == f"Credit Watch {suffix}" and it178["product_code"] == f"CW{suffix}" and float(it178["line_total"]) == 900
      and it178["current_name"] == f"Renamed Watch {suffix}", it178)
call("POST", f"/products/{p178}/status", {"is_active": False, "reason": "Discontinued line"})
it178 = call("GET", f"/credit/{s178['credit']['id']}")["items"][0]
check("…and after deactivating it", it178["product_name"] == f"Credit Watch {suffix}" and it178["product_active"] is False, it178)

step("Roadmap 179: one item per credit sale, settling with a returned item, swapping a credit item")
s179 = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**s179, "sales": {**s179["sales"], "credit_single_item": True}})
cust179 = call("POST", "/customers", {"mobile": "07" + str(int(time.time() * 1000))[-8:], "first_name": "Reseller"})["id"]
pa179 = call("POST", "/products", {"name": f"Perfume A {suffix}", "marked_price": 60000})["result"]["id"]
pb179 = call("POST", "/products", {"name": f"Perfume B {suffix}", "marked_price": 25000})["result"]["id"]
pc179 = call("POST", "/products", {"name": f"Perfume C {suffix}", "marked_price": 75000})["result"]["id"]
for p_ in (pa179, pb179, pc179):
    call("POST", "/stock/receive", {"product_id": p_, "quantity": 5})
lvl179 = lambda pid: next(l for l in call("GET", f"/products/{pid}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
def sell179(items, method="credit", expect=200):
    return call("POST", "/sales", {"customer_id": cust179, "items": items, "payment": {"method": method}, "client_ref": str(uuid.uuid4())}, expect=expect)
one = lambda pid, price: [{"product_id": pid, "quantity": 1, "unit_price": price}]
# Roadmap 196: several units on credit are one sale with one credit record per unit (no longer refused).
pd179 = call("POST", "/products", {"name": f"Perfume D {suffix}", "marked_price": 30000})["result"]["id"]
call("POST", "/stock/receive", {"product_id": pd179, "quantity": 2})
r = sell179([{"product_id": pd179, "quantity": 2, "unit_price": 30000}])
check("a credit sale of 2 units: one sale, one credit record per unit", len(r["credits"]) == 2 and all(float(c_["balance"]) == 30000 for c_ in r["credits"]), r.get("credits"))
cA = sell179(one(pa179, 60000))["credit"]["id"]
check("one item on credit is recorded (KES 60,000 owed)", float(call("GET", f"/credit/{cA}")["credit"]["balance"]) == 60000)
paidB = sell179(one(pb179, 25000), "cash")
lineB = paidB["items"][0]["id"]
src = call("GET", f"/credit/{cA}/return-sources?q={paidB['sale']['receipt_no']}")
check("the paid sale is found by its receipt, with its returnable item", any(x["sale_id"] == paidB["sale"]["id"] and x["lines"][0]["sale_item_id"] == lineB for x in src["sales"]), src)
pv = call("POST", f"/credit/{cA}/return-credit/preview", {"sale_id": paidB["sale"]["id"], "items": [{"sale_item_id": lineB, "quantity": 1}]})
check("preview: Product B worth 25,000, all of it paid — up to 25,000 can settle the credit (nothing changed yet)",
      float(pv["paid_value"]) == 25000 and float(pv["max_apply"]) == 25000 and lvl179(pb179) == 4, pv)
st = call("POST", f"/credit/{cA}/return-credit", {"source": {"sale_id": paidB["sale"]["id"], "items": [{"sale_item_id": lineB, "quantity": 1}], "reason": "Customer brought it back"}})
d179 = call("GET", f"/credit/{cA}")
check("returned Product B settles 25,000: 35,000 left, a return-credit payment, B back in stock",
      float(d179["credit"]["balance"]) == 35000 and any(p_["method"] == "return_credit" and float(p_["amount"]) == 25000 for p_ in d179["payments"]) and lvl179(pb179) == 5, (st, d179["credit"]))
r = call("POST", f"/credit/{cA}/return-credit", {"source": {"sale_id": paidB["sale"]["id"], "items": [{"sale_item_id": lineB, "quantity": 1}], "reason": "Again"}}, expect=422)
check("the same item cannot be returned twice", "at most 0" in r["error"]["message"] or "fully reversed" in r["error"]["message"], r)
call("POST", f"/credit/{cA}/payments", {"amount": 5000, "method": "cash"})
check("the rest is paid the usual way (mixed): 30,000 left", float(call("GET", f"/credit/{cA}")["credit"]["balance"]) == 30000)
unpaid = sell179(one(pb179, 25000))
r = call("POST", f"/credit/{cA}/return-credit", {"source": {"sale_id": unpaid["sale"]["id"], "items": [{"sale_item_id": unpaid["items"][0]["id"], "quantity": 1}], "reason": "Unpaid item back"}}, expect=422)
check("an item from an unpaid credit sale gives no credit (refused, nothing changed)",
      r["error"]["title"] == "Nothing was paid for this item" and float(call("GET", f"/credit/{cA}")["credit"]["balance"]) == 30000 and lvl179(pb179) == 4, r)
big = sell179(one(pc179, 75000), "cash")
bigsrc = {"sale_id": big["sale"]["id"], "items": [{"sale_item_id": big["items"][0]["id"], "quantity": 1}], "reason": "Return"}
r = call("POST", f"/credit/{cA}/return-credit", {"source": bigsrc, "amount": 40000}, expect=422)
check("never more than is owed (no overpayment)", "At most 30,000" in r["error"]["message"], r)
st = call("POST", f"/credit/{cA}/return-credit", {"source": bigsrc, "amount": 10000})
check("a partial use leaves the rest of the return credit available (65,000)", float(st["result"]["credit_left"]) == 65000 and float(st["result"]["balance"]) == 20000, st)
rc_id = st["result"]["return_credit_id"]
avail = call("GET", f"/credit/{cA}/return-sources")["credits"]
check("…listed with what is left", any(x["id"] == rc_id and float(x["remaining"]) == 65000 for x in avail), avail)
st = call("POST", f"/credit/{cA}/return-credit", {"return_credit_id": rc_id})
check("an available return credit settles the rest: paid", st["result"]["status"] == "paid" and float(st["result"]["credit_left"]) == 45000, st)
r = call("POST", f"/credit/{cA}/return-credit", {"return_credit_id": rc_id}, expect=422)
check("a paid credit takes no more", "paid" in r["error"]["message"], r)
other = sell179(one(pa179, 60000))["credit"]["id"]
call("POST", f"/return-credits/{rc_id}/refund", {"method": "cash"})
check("what is left of a return credit can be paid out (then it is used up)",
      not any(x["id"] == rc_id for x in call("GET", f"/credit/{other}/return-sources")["credits"]))
pay = call("GET", "/reports/payments_collected?period=today")
check("return credit settlements are not counted as money collected", not any(r_.get("method") == "return_credit" for r_ in pay.get("rows", [])), pay.get("rows"))
# Swap: Product A on credit comes back, Product C (or B) taken instead
swap = lambda cid, line, items, method, why: call("POST", f"/credit/{cid}/swap", {"return_items": [{"sale_item_id": line, "quantity": 1}], "items": items, "payment": {"method": method}, "reason": why, "client_ref": str(uuid.uuid4())})
cA2 = sell179(one(pa179, 60000))
before = (lvl179(pa179), lvl179(pc179))
sw = swap(cA2["credit"]["id"], cA2["items"][0]["id"], one(pc179, 75000), "credit", "Wants Perfume C")
check("swap, nothing paid: A's credit closed (recalled), C a new linked credit of 75,000 — no fictitious credit",
      call("GET", f"/credit/{cA2['credit']['id']}")["credit"]["status"] == "recalled" and float(sw["credit"]["balance"]) == 75000 and sw["sale"]["notes"].startswith("Replacement for")
      and lvl179(pa179) == before[0] + 1 and lvl179(pc179) == before[1] - 1, (sw["credit"], sw["sale"]["notes"]))
cA3 = sell179(one(pa179, 60000))
call("POST", f"/credit/{cA3['credit']['id']}/payments", {"amount": 20000, "method": "cash"})
sw = swap(cA3["credit"]["id"], cA3["items"][0]["id"], one(pc179, 75000), "credit", "Swap after paying 20,000")
check("swap after paying 20,000: that payment carries over — the new credit owes 55,000", float(sw["credit"]["balance"]) == 55000, sw["credit"])
cA4 = sell179(one(pa179, 60000))
call("POST", f"/credit/{cA4['credit']['id']}/payments", {"amount": 10000, "method": "cash"})
sw = swap(cA4["credit"]["id"], cA4["items"][0]["id"], one(pb179, 25000), "cash", "Cheaper one, pays now")
pays = {p_["method"]: float(p_["amount"]) for p_ in sw["payments"]}
check("swap paid now: the 10,000 paid counts first, 15,000 cash for the rest", pays.get("exchange") == 10000 and pays.get("cash") == 15000, sw["payments"])
call("PUT", "/settings/workflows/credit.recall", {"enabled": True, "levels": [{"approver_type": "role", "approver_role_id": mgr_role}], "min_amount": None})
cA5 = sell179(one(pa179, 60000))
a_ = lvl179(pa179)
sw = swap(cA5["credit"]["id"], cA5["items"][0]["id"], one(pc179, 75000), "credit", "Needs approval")
check("with recall approval on, a swap waits; nothing changes",
      sw.get("pending_approval") and lvl179(pa179) == a_ and float(call("GET", f"/credit/{cA5['credit']['id']}")["credit"]["balance"]) == 60000, sw)
call("POST", f"/approvals/{sw['approval_id']}/reject", {"comments": "No"}, token=mgr2)
check("rejected: the credit sale and stock unchanged", lvl179(pa179) == a_ and call("GET", f"/credit/{cA5['credit']['id']}")["credit"]["status"] == "outstanding")
sw = swap(cA5["credit"]["id"], cA5["items"][0]["id"], one(pc179, 75000), "credit", "Approved swap")
call("POST", f"/approvals/{sw['approval_id']}/approve", {"comments": ""}, token=mgr2)
check("approved: the swap is done", call("GET", f"/credit/{cA5['credit']['id']}")["credit"]["status"] == "recalled" and lvl179(pa179) == a_ + 1)
call("PUT", "/settings/workflows/credit.recall", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
call("GET", f"/credit/{cA5['credit']['id']}/return-sources", token=t2["token"], branch="none", expect=404)
check("another business cannot see or use these credits", True)
call("PUT", "/settings", {**s179, "sales": {**s179["sales"], "credit_single_item": False}})

step("Roadmap 181: website and ordering link — in-stock only, cart limited to stock, stock quantity")
PUB181 = {"token": "none", "branch": "none"}
slug181 = call("GET", "/website")["slug"] if call("GET", "/website").get("slug") else None
ov181 = call("GET", "/website")
check("defaults: in-stock only on, cart limited on, quantity hidden", ov181["stock"] == {"in_stock_only": True, "limit_cart_to_stock": True, "show_stock_quantity": False}, ov181.get("stock"))
call("PUT", "/website/stock", {"setting": "in_stock_only", "on": True})
psl = call("GET", "/settings")["settings"]["orders"]
check("…saved as the business's setting (shared with the ordering link)", psl["show_out_of_stock"] is False and psl["limit_cart_to_stock"] is True and psl["show_stock_quantity"] is False)
pin181 = call("POST", "/products", {"name": f"Web In {suffix}", "marked_price": 500})["result"]["id"]
pout181 = call("POST", "/products", {"name": f"Web Out {suffix}", "marked_price": 600})["result"]["id"]
call("POST", "/stock/receive", {"product_id": pin181, "quantity": 3})
ptoken181 = ptoken
portal = lambda: {x["id"]: x for x in call("GET", f"/portal/{slug}/catalogue", token=ptoken181)["products"]}
cat = portal()
check("ordering link: in-stock only — the out-of-stock product is not listed", pin181 in cat and pout181 not in cat)
check("…in stock, no number shown, the cart limited to 3", cat[pin181]["in_stock"] is True and "available" not in cat[pin181] and cat[pin181]["max_qty"] == 3, cat[pin181])
call("PUT", "/website/stock", {"setting": "show_stock_quantity", "on": True})
check("show quantity on: the number is shown", portal()[pin181].get("available") == 3)
call("PUT", "/website/stock", {"setting": "in_stock_only", "on": False})
cat = portal()
check("in-stock only off: out-of-stock products shown, marked out of stock, nothing can go in the cart", pout181 in cat and cat[pout181]["in_stock"] is False and cat[pout181]["max_qty"] == 0, cat.get(pout181))
call("PUT", "/website/stock", {"setting": "limit_cart_to_stock", "on": False})
check("cart limit off: no cart maximum from stock", portal()[pin181]["max_qty"] == 99)
r = call("POST", f"/portal/{slug}/orders", {"items": [{"product_id": pin181, "quantity": 4}], "delivery_location": "Desk"}, token=ptoken181, expect=422)
check("…but checkout still refuses more than is in stock (no overselling)", "Only 3" in r["error"]["message"], r)
r = call("POST", f"/portal/{slug}/orders", {"items": [{"product_id": pout181, "quantity": 1}], "delivery_location": "Desk"}, token=ptoken181, expect=422)
check("…and never sells an out-of-stock product", "Only 0" in r["error"]["message"] or "stock" in r["error"]["message"], r)
call("POST", "/stock/receive", {"product_id": pout181, "quantity": 2})
call("PUT", "/website/stock", {"setting": "in_stock_only", "on": True})
check("stock received: the product comes back by itself", pout181 in portal())
call("PUT", "/website/stock", {"setting": "show_stock_quantity", "on": False})
call("PUT", "/website/stock", {"setting": "limit_cart_to_stock", "on": True})
r = call("PUT", "/website/stock", {"setting": "nonsense", "on": True}, expect=400)
check("unknown settings refused", True)
call("PUT", "/website/stock", {"setting": "in_stock_only", "on": False}, token=t2["token"], branch="none")
check("another business's setting is its own", call("GET", "/settings")["settings"]["orders"]["show_out_of_stock"] is False)
call("PUT", "/website/stock", {"setting": "in_stock_only", "on": True}, token=t2["token"], branch="none")
# The public website of the other business (its own products, its own settings)
wb_in = call("POST", "/products", {"name": f"Site In {suffix}", "marked_price": 900}, **T2B)["result"]["id"]
wb_out = call("POST", "/products", {"name": f"Site Out {suffix}", "marked_price": 950}, **T2B)["result"]["id"]
call("POST", "/stock/receive", {"product_id": wb_in, "quantity": 2}, **T2B)
site_ids = lambda: {p_["id"]: p_ for p_ in call("GET", f"/site/products?slug={dk_slug}&limit=100", **PUB181)["items"]}
sp = site_ids()
check("website: in-stock only hides the out-of-stock product (search and categories alike)", wb_in in sp and wb_out not in sp
      and not any(p_["id"] == wb_out for p_ in call("GET", f"/site/products?slug={dk_slug}&q=Site Out&suggest=true", **PUB181)["items"]))
check("…no quantity shown by default, the cart limited to 2", "stock_qty" not in sp[wb_in] and sp[wb_in]["max_qty"] == 2, sp[wb_in])
call("PUT", "/website/stock", {"setting": "in_stock_only", "on": False}, token=t2["token"], branch="none")
call("PUT", "/website/stock", {"setting": "show_stock_quantity", "on": True}, token=t2["token"], branch="none")
sp = site_ids()
check("website off: the out-of-stock product shown as Out of Stock and not orderable; quantity shown when on",
      sp[wb_out]["in_stock"] is False and sp[wb_out]["action"] != "add_to_cart" and sp[wb_in]["stock_qty"] == 2, (sp[wb_out]["action"], sp[wb_in].get("stock_qty")))
chk = call("POST", f"/site/cart/check?slug={dk_slug}", {"items": [{"product_id": wb_in, "quantity": 5}, {"product_id": wb_out, "quantity": 1}]}, **PUB181)
by = {x["product_id"]: x for x in chk["items"]}
check("cart check: above stock comes down to the new maximum; out of stock must be removed", chk["ok"] is False and by[wb_in]["max"] == 2 and by[wb_out]["max"] == 0, chk)
check("…a cart within stock passes", call("POST", f"/site/cart/check?slug={dk_slug}", {"items": [{"product_id": wb_in, "quantity": 2}]}, **PUB181)["ok"] is True)
call("PUT", "/website/stock", {"setting": "show_stock_quantity", "on": False}, token=t2["token"], branch="none")
call("PUT", "/website/stock", {"setting": "in_stock_only", "on": True}, token=t2["token"], branch="none")
check("products, publication and stock untouched by the settings", call("GET", f"/products/{wb_out}", **T2B)["product"]["is_active"] is True)

step("Roadmap 183: the Tenant Administrator role — optional permissions (199: none locked)")
cat183 = [k for g in call("GET", "/permissions") for k, _ in g["permissions"]]
roles183 = call("GET", "/roles")
adm183 = next(r_ for r_ in roles183 if r_["is_system"])
LOCKED183 = {"users.manage", "roles.manage", "settings.manage", "branches.manage", "approvals.approve", "audit.view"}
check("the Tenant Administrator role is editable by its administrator, every permission on, the critical ones marked (not locked)",
      adm183["editable"] is True and adm183["excluded_permissions"] == [] and LOCKED183 == set(adm183["locked"]), {k: adm183[k] for k in ("editable", "excluded_permissions")})
r = call("PUT", f"/roles/{adm183['id']}", {"name": adm183["name"], "permissions": [k for k in cat183 if k != "users.manage"]}, expect=422)
check("roadmap 199: a critical permission is switched off only with the person's PIN", r["error"]["title"] == "Confirm with your PIN", r)
r = call("PUT", f"/roles/{adm183['id']}", {"name": adm183["name"], "permissions": [k for k in cat183 if k != "users.manage"], "confirm_pin": "0000"}, expect=422)
check("…a wrong PIN changes nothing", r["error"]["title"] == "PIN incorrect" and next(r_ for r_ in call("GET", "/roles") if r_["is_system"])["excluded_permissions"] == [], r)
call("PUT", f"/roles/{adm183['id']}", {"name": adm183["name"], "permissions": [k for k in cat183 if k not in ("expenses.view", "sales.backdate")]})
adm183b = next(r_ for r_ in call("GET", "/roles") if r_["is_system"])
me183 = call("GET", "/auth/me")
check("optional permissions switched off and saved; the role keeps full access and its name",
      sorted(adm183b["excluded_permissions"]) == ["expenses.view", "sales.backdate"] and adm183b["name"] == "Tenant Administrator"
      and "*" in me183["permissions"] and "-expenses.view" in me183["permissions"], adm183b["excluded_permissions"])
r = call("GET", "/expenses?period=today", expect=403)
check("a switched-off permission takes effect at once on the server", True)
check("…while administration still works (users, roles, settings, platform)", call("GET", "/users") is not None and call("GET", "/settings") and call("GET", "/platform/tenants")["items"])
au183 = next(a_ for a_ in call("GET", "/audit?period=today&module=roles&limit=20")["items"] if a_["entity_id"] == adm183["id"])
check("the change is in the audit trail with before and after", au183["before"]["switched_off"] == [] and sorted(au183["after"]["switched_off"]) == ["expenses.view", "sales.backdate"], au183)
sp183 = support_open(tb1)
SP183 = {"token": sp183["token"], "branch": "none"}
adm_tb1 = next(r_ for r_ in call("GET", "/roles", **SP183) if r_["is_system"])
check("other businesses keep their own Tenant Administrator role", adm_tb1["excluded_permissions"] == [], adm_tb1)
rm183 = call("POST", "/roles", {"name": f"Role keeper {suffix}", "description": "", "permissions": ["roles.manage", "users.manage"]})["id"]
keeper = make_user("keeper183", rm183)
kr = next(r_ for r_ in call("GET", "/roles", token=keeper) if r_["is_system"])
check("other roles do not get the Edit button for the Tenant Administrator role", kr["editable"] is False)
r = call("PUT", f"/roles/{adm183['id']}", {"name": "x", "permissions": cat183}, token=keeper, expect=403)
check("…and are refused through the API", "Tenant Administrator" in r["error"]["message"], r)
r = call("PUT", f"/roles/{adm_tb1['id']}", {"name": "x", "permissions": []}, **SP183, expect=422)
check("S'Shop support can never change a business's Tenant Administrator role", r["error"]["title"] == "Not from a support session", r)
call("POST", f"/platform/support/{sp183['id']}/end", None, **SP183)
call("PUT", f"/roles/{adm183['id']}", {"name": adm183["name"], "permissions": cat183})
check("switching everything back on restores the full role", next(r_ for r_ in call("GET", "/roles") if r_["is_system"])["excluded_permissions"] == []
      and not any(p_.startswith("-") for p_ in call("GET", "/auth/me")["permissions"]))

step("Roadmap 199: every Tenant Administrator permission editable, enforced, with a recovery path")
adm199 = next(r_ for r_ in call("GET", "/roles") if r_["is_system"])
put199 = lambda off, pin=None, expect=200: call("PUT", f"/roles/{adm199['id']}", {"name": adm199["name"], "permissions": [k for k in cat183 if k not in off], **({"confirm_pin": pin} if pin else {})}, expect=expect)
r = put199([], expect=422)
check("Save only when something changed", "Nothing to save" in r["error"]["message"], r)
put199(["settings.stock"])
check("a settings area switches off without a PIN (not critical) and is enforced at once", call("GET", "/auth/me")["permissions"].count("-settings.stock") == 1
      and next(r_ for r_ in call("GET", "/roles") if r_["is_system"])["excluded_permissions"] == ["settings.stock"])
put199(["settings.stock", "audit.view", "approvals.approve"], PIN)
call("GET", "/audit?period=today", expect=403)
check("View audit trail switched off (PIN confirmed): the audit trail is refused on the server", True)
pend199 = call("GET", "/approvals?status=pending")["items"]
check("Approve requests switched off: the Tenant Administrator decides nothing (full access does not override it)",
      all(not a_["can_decide"] for a_ in pend199) and call("GET", "/notifications")["pending_approvals"] == 0, [a_["summary"] for a_ in pend199 if a_["can_decide"]][:3])
put199(["settings.stock", "audit.view", "approvals.approve", "roles.manage", "users.manage"], PIN)
check("recovery: without Manage roles & permissions the Tenant Administrator still opens the roles — only its own role is editable",
      all((r_["editable"] is True) == bool(r_["is_system"]) for r_ in call("GET", "/roles")))
call("POST", "/roles", {"name": f"Blocked199 {suffix}", "description": "", "permissions": ["sales.view"]}, expect=403)
check("…other roles cannot be created or changed meanwhile", True)
put199([])
check("…and switching everything back on restores full access", next(r_ for r_ in call("GET", "/roles") if r_["is_system"])["excluded_permissions"] == []
      and not any(p_.startswith("-") for p_ in call("GET", "/auth/me")["permissions"]) and call("GET", "/audit?period=today")["total"] > 0)
au199 = [a_ for a_ in call("GET", "/audit?period=today&module=roles&limit=50")["items"] if a_["entity_id"] == adm199["id"]]
check("every change is in the audit trail: switched off / on, PIN confirmation", any(a_["after"].get("pin_confirmed") for a_ in au199)
      and any("roles.manage" in (a_["after"].get("turned_on") or []) for a_ in au199), [a_["after"] for a_ in au199][:2])
r = call("PUT", f"/roles/{adm199['id']}", {"name": "x", "permissions": cat183}, token=keeper, expect=403)
check("only the business's Tenant Administrators can change the role", "Tenant Administrator" in r["error"]["message"])

step("Roadmap 184: live customer search at the till, quick customer creation")
k184 = suffix.lower() + "q"
base184 = str(int(time.time() * 1000))[-6:]
c184 = {}
for i_, (fn_, on_) in enumerate([(f"Am{k184}ani", "Wanjiru"), (f"Am{k184}anda", "Otieno"), (f"Am{k184}os", "Kiprop"), (f"Zed{k184}", f"Am{k184}ina")]):
    mob_ = f"07{base184}{i_}{i_}"
    c184[fn_] = call("POST", "/customers", {"mobile": mob_, "first_name": fn_, "other_names": on_})["id"]
names = lambda q_, **kw: [f"{x['first_name']} {x['other_names']}" for x in call("GET", f"/customers/search?q={urllib.parse.quote(q_)}", **kw)["items"]]
r1 = names(f"am{k184}")
check("from the first letters: every customer whose name starts with or contains it, first names first (case-insensitive)",
      r1[:3] and all(n_.startswith(f"Am{k184}") for n_ in r1[:3]) and len(r1) == 4 and r1[3].startswith(f"Zed{k184}"), r1)
check("narrows as you type", names(f"AM{k184}AN") == [f"Am{k184}ani Wanjiru", f"Am{k184}anda Otieno"] or sorted(names(f"AM{k184}AN")) == sorted([f"Am{k184}ani Wanjiru", f"Am{k184}anda Otieno"]))
check("full name and surname", names(f"Am{k184}ani Wanjiru") == [f"Am{k184}ani Wanjiru"] and names(f"otieno am{k184}") == [f"Am{k184}anda Otieno"])
mob0 = f"07{base184}00"
def mobiles(q_): return [x["mobile"] for x in call("GET", f"/customers/search?q={urllib.parse.quote(q_)}")["items"]]
want = "254" + mob0[1:]
check("mobile numbers: partial, 07…, 254…, +254 … and digits in the middle",
      want in mobiles(mob0[:8]) and want in mobiles("254" + mob0[1:8]) and want in mobiles("+254 " + mob0[1:4] + " " + mob0[4:9]) and want in mobiles(mob0[4:10]), mobiles(mob0[:8]))
check("a complete number finds exactly that customer", mobiles(mob0) == [want])
check("nothing typed, nothing found", call("GET", "/customers/search?q=")["items"] == [])
check("no match: an empty list (the till offers Add new customer)", call("GET", f"/customers/search?q=nobody{k184}")["items"] == [])
r = call("GET", "/customers/search?q=0")
check("long lists are limited and say there are more", len(r["items"]) <= 8 and (r["more"] or len(r["items"]) < 8), len(r["items"]))
r = call("GET", "/customers/search?q=" + urllib.parse.quote("%_"))
check("wildcards are searched literally", r["items"] == [] or all("%" in (x["first_name"] + x["other_names"] + x["nickname"]) for x in r["items"]))
cashier184 = make_user("cashier184", roles14["Salesperson"]["id"])
check("a cashier (Record sales) can search", len(call("GET", f"/customers/search?q=am{k184}", token=cashier184)["items"]) == 4)
nope184 = make_user("nope184", call("POST", "/roles", {"name": f"Stock only {suffix}", "description": "", "permissions": ["stock.view"]})["id"])
call("GET", f"/customers/search?q=am{k184}", token=nope184, expect=403)
check("people who neither sell nor see customers cannot search them", True)
sp184 = support_open(tb1)
check("never another business's customers", call("GET", f"/customers/search?q=am{k184}", token=sp184["token"], branch="none")["items"] == [])
call("POST", f"/platform/support/{sp184['id']}/end", None, token=sp184["token"], branch="none")
r = call("POST", "/customers", {"mobile": "+254 " + mob0[1:], "first_name": "Duplicate"}, expect=422)
check("duplicate prevented: the same number in another format names the customer who has it", f"Am{k184}ani Wanjiru" in r["error"]["message"], r)
new184 = call("POST", "/customers", {"mobile": f"07{base184}77", "first_name": f"Ne{k184}w", "other_names": "Buyer"})
look = call("GET", f"/customers/lookup?mobile={new184['mobile']}")["customer"]
s184 = call("POST", "/sales", {"customer_id": look["id"], "items": [{"product_id": nduma, "quantity": 1, "unit_price": 400}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
prof184 = call("GET", f"/customers/{look['id']}")
check("a customer added at the till is attached to the sale: history, receipt and points", any(x["id"] == s184["sale"]["id"] for x in prof184["sales"]) and prof184["customer"]["purchase_count"] == 1, prof184["sales"][:1])
check("found by name straight after", names(f"ne{k184}w") == [f"Ne{k184}w Buyer"])

step("Roadmap 185: my profile — name and profile photo")
pr = call("GET", "/auth/profile")
check("My profile: name, email, role and branches", pr["email"] == "admin@sshop.test" and pr["role"] == "Tenant Administrator" and pr["avatar_url"] is None, pr)
old_name = pr["name"]
before_id = call("GET", "/audit?period=today&limit=1")["items"][0]["id"]
call("PUT", "/auth/profile", {"name": "A"}, expect=400)
call("PUT", "/auth/profile", {"name": "<b>x</b>"}, expect=400)
check("a name must be 2–80 characters, without markup", True)
call("PUT", "/auth/profile", {"name": f"  Admin   Renamed {suffix} ", "email": "hijack@sshop.test", "role_id": str(uuid.uuid4()), "all_branches": False})
me185 = call("GET", "/auth/me")
check("the name is saved (tidied); email, role and branches are never changed through the profile",
      me185["user"]["name"] == f"Admin Renamed {suffix}" and me185["user"]["email"] == "admin@sshop.test" and me185["user"]["role"] == "Tenant Administrator" and me185["user"]["all_branches"], me185["user"])
check("the new name shows in Settings → Users", any(u["name"] == f"Admin Renamed {suffix}" for u in call("GET", "/users")))
au185 = call("GET", "/audit?period=today&module=users&limit=20")["items"]
pu = next(a for a in au185 if a["action"] == "profile_updated")
check("audited with before and after", pu["before"]["name"] == old_name and pu["after"]["name"] == f"Admin Renamed {suffix}", pu)
olds = [a for a in call("GET", "/audit?period=today&limit=200")["items"] if a["id"] != pu["id"] and a["action"] != "profile_updated"]
check("earlier audit entries keep the name the person had then", any(a["user_name"] == old_name for a in olds), [a["user_name"] for a in olds[:5]])
# Photo
for bad_, why in [(b"\x89PNG\r\n\x1a\nnot an image at all " * 3, "fake PNG"), (b"hello world, not an image", "text"), (sized_png(200, 60), "not square"),
                  (sized_png(40, 40), "too small"), (b"\xff\xd8\xff" + b"\x00" * (1024 * 1024 + 10), "over 1 MB")]:
    r = upload_file("/auth/profile/avatar", bad_, "a.png", "image/png", expect=400)
    check(f"photo refused: {why}", "photo" in r["error"]["message"].lower() or "image" in r["error"]["message"].lower(), r)
up = upload_file("/auth/profile/avatar", sized_png(128, 128), "me.png", "image/png")
with urllib.request.urlopen(BASE + up["avatar_url"]) as r_:
    served = r_.read(); ctype = r_.headers["Content-Type"]; csp = r_.headers.get("Content-Security-Policy", "")
check("photo saved and served as an image (no script can run in it)", served[:4] == b"\x89PNG" and ctype == "image/png" and "sandbox" in csp, (ctype, csp))
check("the photo shows on the profile and in Settings → Users", call("GET", "/auth/me")["user"]["avatar_url"] == up["avatar_url"]
      and next(u for u in call("GET", "/users") if u["email"] == "admin@sshop.test")["avatar_url"] == up["avatar_url"])
up2 = upload_file("/auth/profile/avatar", sized_png(256, 256, (200, 30, 30)), "me2.png", "image/png")
check("replaced: a new address, the old one gone", up2["avatar_url"] != up["avatar_url"] and call("GET", up["avatar_url"].removeprefix("/api"), token="none", expect=404))
call("DELETE", "/auth/profile/avatar")
check("removed: back to initials, the photo gone", call("GET", "/auth/me")["user"]["avatar_url"] is None and call("GET", up2["avatar_url"].removeprefix("/api"), token="none", expect=404))
au185 = [a["action"] for a in call("GET", "/audit?period=today&module=users&limit=20")["items"]]
check("photo added, replaced and removed are audited (never the photo itself)", {"profile_photo_added", "profile_photo_replaced", "profile_photo_removed"} <= set(au185), au185)
# Every person edits only their own profile.
cash185 = make_user("cash185", roles14["Salesperson"]["id"])
call("PUT", "/auth/profile", {"name": f"Cashier Own {suffix}"}, token=cash185)
upload_file("/auth/profile/avatar", sized_png(96, 96), "c.png", "image/png", token=cash185)
check("any role edits their own profile — and only their own", call("GET", "/auth/me", token=cash185)["user"]["name"] == f"Cashier Own {suffix}"
      and call("GET", "/auth/me", token=cash185)["user"]["avatar_url"] and call("GET", "/auth/me")["user"]["avatar_url"] is None
      and call("GET", "/auth/me")["user"]["name"] == f"Admin Renamed {suffix}")
lb185 = call("GET", "/leaderboards/staff?period=month")["items"]
check("leaderboards carry the photo address", all("avatar_url" in x for x in lb185))
sp185 = support_open(tb1)
r = call("PUT", "/auth/profile", {"name": "Support rename"}, token=sp185["token"], branch="none", expect=422)
check("S'Shop support never changes anyone's profile", r["error"]["title"] == "Not from a support session", r)
call("POST", f"/platform/support/{sp185['id']}/end", None, token=sp185["token"], branch="none")
call("PUT", "/auth/profile", {"name": old_name})

step("Roadmap 186: out-of-stock products while selling; Manage branch prices")
sp_role = roles14["Salesperson"]["id"]
check("the Salesperson role does not see out-of-stock products while selling by default; other selling roles do",
      "sales.view_out_of_stock" not in roles14["Salesperson"]["permissions"] and "sales.view_out_of_stock" in roles14["Manager"]["permissions"])
in186 = call("POST", "/products", {"name": f"Sell186 In {suffix}", "marked_price": 15000, "barcode": f"86{suffix[-6:]}001"})["result"]["id"]
in186b = call("POST", "/products", {"name": f"Sell186 Two {suffix}", "marked_price": 15000})["result"]["id"]
out186 = call("POST", "/products", {"name": f"Sell186 Out {suffix}", "marked_price": 9000, "barcode": f"86{suffix[-6:]}002"})["result"]["id"]
for p_ in (in186, in186b):
    call("POST", "/stock/receive", {"product_id": p_, "quantity": 4})
grace = make_user("grace186", sp_role)
pos_names = lambda tok: [x["name"] for x in call("GET", f"/pos/products?all=true&q=Sell186", token=tok)]
check("permission OFF: only products with stock at the branch (out-of-stock hidden, not greyed)",
      f"Sell186 In {suffix}" in pos_names(grace) and f"Sell186 Out {suffix}" not in pos_names(grace), pos_names(grace))
r = call("GET", f"/products/lookup?code=86{suffix[-6:]}002&for_sale=true", token=grace, expect=422)
check("…and barcode lookup at the till says it is out of stock", r["error"]["title"] == "Out of stock", r)
check("permission ON (Manager): out-of-stock products shown as before", f"Sell186 Out {suffix}" in pos_names(clerk))
sp_full = next(r_ for r_ in call("GET", "/roles") if r_["id"] == sp_role)
call("PUT", f"/roles/{sp_role}", {"name": sp_full["name"], "description": sp_full["description"], "permissions": sp_full["permissions"] + ["sales.view_out_of_stock"]})
check("an administrator switches it on for the role: shown at once", f"Sell186 Out {suffix}" in pos_names(grace))
call("POST", "/sales", {"items": [{"product_id": out186, "quantity": 1, "unit_price": 9000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, token=grace, expect=422)
check("…which never allows selling stock that is not there", True)
call("PUT", f"/roles/{sp_role}", {"name": sp_full["name"], "description": sp_full["description"], "permissions": sp_full["permissions"]})
call("POST", "/stock/receive", {"product_id": out186, "quantity": 1})
check("switched off again; a product appears as soon as stock arrives", f"Sell186 Out {suffix}" in pos_names(grace))
# Manage branch prices
call("GET", f"/branch-prices?branch_id={bA}", token=clerk, expect=403)
call("POST", "/branch-prices", {"branch_id": bA, "action": "reset", "items": [{"product_id": in186, "price": 0, "expected": None}]}, token=clerk, expect=403)
check("Manage branch prices: Tenant Administrators only (also through the API)", True)
sold186 = call("POST", "/sales", {"items": [{"product_id": in186, "quantity": 1, "unit_price": 15000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
call("PUT", f"/products/{in186}/branch-prices", {"changes": [{"branch_id": bC, "price": 16000, "expected": None}]})
bpl = lambda b_=bA: {x["product_id"]: x for x in call("GET", f"/branch-prices?branch_id={b_}")["items"]}
row = bpl()[in186]
check("the branch's products with stock, default, own and effective price, and status", row["status"] == "default" and row["price"] == "15000.00"
      and row["available"] == 3 and row["default_price"] == "15000.00" and row["own_price"] is None, row)
r = call("POST", "/branch-prices", {"branch_id": bA, "action": "reset", "items": [{"product_id": in186, "price": 0, "expected": None}, {"product_id": in186b, "price": 0, "expected": 12345}]}, expect=422)
check("a stale price refuses the whole change (nothing applied)", r["error"]["title"] == "Price changed meanwhile" and bpl()[in186]["status"] == "default", r)
call("POST", "/branch-prices", {"branch_id": bA, "action": "reset", "items": [{"product_id": in186, "price": 15000, "expected": None}]}, expect=400)
call("POST", "/branch-prices", {"branch_id": bA, "action": "reset", "items": [{"product_id": in186, "price": 0}, {"product_id": in186, "price": 0}]}, expect=400)
check("prices must match the action; each product once", True)
rr = call("POST", "/branch-prices", {"branch_id": bA, "action": "reset", "items": [{"product_id": in186, "price": 0, "expected": None}, {"product_id": in186b, "price": 0, "expected": None}]})
lst = bpl()
check("reset selected to zero: both 0 at this branch (status Reset, not the default)", rr["result"]["changed"] == 2 and float(lst[in186]["price"]) == 0 and lst[in186]["status"] == "reset" and lst[in186b]["status"] == "reset", rr)
bpp = {x["branch_id"]: x for x in call("GET", f"/products/{in186}/branch-prices")["branches"]}
check("other branches untouched: Branch B default 15,000, Branch C its own 16,000", bpp[bB]["price"] == "15000.00" and bpp[bC]["price"] == "16000.00", bpp)
check("stock and the product are unchanged (still active, still 3 here)", lst[in186]["available"] == 3 and any(x_["id"] == in186 for x_ in call("GET", f"/products?q=Sell186 In {suffix}")["items"]))
r = call("POST", "/sales", {"items": [{"product_id": in186, "quantity": 1, "unit_price": 15000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("a reset price is never sold (not free, not the default): Price needed", r["error"]["title"] == "Price needed", r)
r = call("POST", "/sales", {"items": [{"product_id": in186, "quantity": 1, "unit_price": 0}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("…not even at 0", r["error"]["title"] == "Price needed")
check("the POS shows its price as 0 at this branch", float(next(x for x in call("GET", f"/pos/products?q=Sell186 In {suffix}") if x["id"] == in186)["marked_price"]) == 0)
check("historical sales keep their price", float(call("GET", f"/sales/{sold186['sale']['id']}")["items"][0]["unit_price"]) == 15000)
call("POST", "/branch-prices", {"branch_id": bA, "action": "set", "items": [{"product_id": in186, "price": 17000, "expected": 0}]})
check("a new branch price applies at once (17,000) — no extra activation", bpl()[in186]["price"] == "17000.00" and bpl()[in186]["status"] == "branch")
call("POST", "/sales", {"items": [{"product_id": in186, "quantity": 1, "unit_price": 17000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("…and it sells at 17,000", True)
call("POST", "/branch-prices", {"branch_id": bA, "action": "restore", "items": [{"product_id": in186b, "price": None, "expected": 0}]})
check("restore default pricing: inherits the current default (15,000)", bpl()[in186b]["status"] == "default" and bpl()[in186b]["price"] == "15000.00")
aud186 = call("GET", f"/audit?period=today&module=products&limit=60")["items"]
check("audited: each product's before/after at the branch, and the change as a whole",
      any(a_["action"] == "branch_price" and a_["entity_id"] == in186 and "17000" in json.dumps(a_["after"]) for a_ in aud186)
      and any(a_["action"] == "branch_prices_bulk" and a_["after"]["action"] == "reset" and a_["after"]["changed"] == 2 for a_ in aud186), [a_["action"] for a_ in aud186[:8]])
# Through the approval workflow when Product edit needs approval.
mgr_role186 = next(r_["id"] for r_ in call("GET", "/roles") if r_["name"] == "Manager")
call("PUT", "/settings/workflows/product.edit", {"enabled": True, "levels": [{"approver_type": "role", "approver_role_id": mgr_role186}], "min_amount": None})
pend = call("POST", "/branch-prices", {"branch_id": bA, "action": "reset", "items": [{"product_id": in186b, "price": 0, "expected": None}]})
check("with Product edit approval on: sent for approval, nothing changed yet, marked waiting", pend["pending_approval"] is True
      and bpl()[in186b]["status"] == "default" and bpl()[in186b]["pending"] is True, pend)
call("POST", f"/approvals/{pend['approval_id']}/approve", {"comments": "ok"}, token=mgr2)
check("approved: applied without another step", bpl()[in186b]["status"] == "reset")
call("PUT", "/settings/workflows/product.edit", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
sp186 = support_open(tb1)
call("GET", f"/branch-prices?branch_id={bA}", token=sp186["token"], branch="none", expect=403)
call("POST", f"/platform/support/{sp186['id']}/end", None, token=sp186["token"], branch="none")
check("S'Shop support never manages a business's branch prices", True)
call("POST", "/branch-prices", {"branch_id": bA, "action": "restore", "items": [{"product_id": in186, "price": None, "expected": 17000}, {"product_id": in186b, "price": None, "expected": 0}]})

step("Roadmap 187: Quick PIN for newly created users of every role")
roles187 = {r_["name"]: r_["id"] for r_ in call("GET", "/roles")}
custom187 = call("POST", "/roles", {"name": f"Custom187 {suffix}", "description": "", "permissions": ["sales.view"]})["id"]
for role_name, role_id in [("Manager", roles187["Manager"]), ("Salesperson", roles187["Salesperson"]), ("custom role", custom187)]:
    mail = f"qp187{role_name.split()[0].lower()}{suffix.lower()}@sshop.test"
    call("POST", "/users", {"name": f"New {role_name}", "email": mail, "pin": "7413", "role_id": role_id, "all_branches": True, "branch_ids": []})
    tok = call("POST", "/auth/login", {"email": mail, "pin": "7413"})["token"]
    T = {"token": tok, "branch": "none"}
    st = call("GET", "/auth/quick-pin", **T)
    check(f"{role_name}: a new user may create a Quick PIN (no administrative permission needed)", st["available"] and not st["enabled"], st)
    r = call("PUT", "/auth/quick-pin", {"current_pin": "0000", "quick_pin": "2580"}, **T, expect=400)
    check(f"{role_name}: a wrong current PIN is refused with a message", "incorrect" in r["error"]["message"], r)
    r = call("PUT", "/auth/quick-pin", {"current_pin": "7413", "quick_pin": "7413"}, **T, expect=400)
    check(f"{role_name}: the full PIN itself is refused as the Quick PIN, with a message", "differs from your full PIN" in r["error"]["message"], r)
    dev = call("PUT", "/auth/quick-pin", {"current_pin": "7413", "quick_pin": "2580", "device_name": ""}, **T)
    devices = call("GET", "/auth/quick-pin", **T)["devices"]
    check(f"{role_name}: saved with a blank device name — this device trusted (named after the browser)", dev["device_token"] and len(devices) == 1 and devices[0]["name"], devices)
    ql = call("POST", "/auth/quick-login", {"device_token": dev["device_token"], "pin": "2580"}, token="none", branch="none")
    check(f"{role_name}: the Quick PIN works at once on that device (a Quick PIN session)", ql["profile"]["quick"] is True and ql["profile"]["user"]["email"] == mail)
call("PUT", "/auth/quick-pin", {"current_pin": PIN, "quick_pin": "8642"}, expect=200)
check("Tenant Administrator: creates a Quick PIN the same way", call("GET", "/auth/quick-pin")["enabled"])
call("DELETE", "/auth/quick-pin")

step("Roadmap 188: website publication requests and approval")
if call("GET", "/website")["status"] != "active":
    call("POST", f"/platform/tenants/{home_t}/website", {"action": "activate"})
if call("GET", "/website").get("has_unpublished"):
    call("POST", "/website/publish", {"note": "Baseline 188"})
req_role = call("POST", "/roles", {"name": f"Web requester {suffix}", "description": "", "permissions": ["website.view", "website.content", "website.products", "website.request_publish"]})["id"]
edit_role = call("POST", "/roles", {"name": f"Web editor {suffix}", "description": "", "permissions": ["website.view", "website.content"]})["id"]
REQ = {"token": make_user("webreq188", req_role), "branch": "none"}
EDT = {"token": make_user("webedit188", edit_role), "branch": "none"}
v0 = call("GET", "/website")["version"]
def edit_draft(T, fn):
    ov_ = call("GET", "/website", **T)
    d_ = ov_["draft"]
    fn(d_)
    return call("PUT", "/website/draft", {"config": d_, "base_updated_at": ov_["draft_updated_at"]}, **T)
edit_draft(REQ, lambda d_: d_["about"].update({"intro": f"Request 188 intro {suffix}"}))
call("POST", "/website/publish", {}, **REQ, expect=403)
check("a requester cannot publish directly", call("GET", "/website")["version"] == v0)
cur = call("GET", "/website/publication", **REQ)
about = next((s for s in cur["summary"] if s["part"] == "about"), None)
check("the summary is generated from the real changes (About — Intro: before → proposed)", cur["status"] == "unpublished" and cur["can_request"] and not cur["can_publish"]
      and about and any(f["field"] == "Intro" and f["after"] == f"Request 188 intro {suffix}" for i in about["items"] for f in i["fields"]), cur)
call("POST", "/website/publication/requests", {"comments": "x"}, **EDT, expect=403)
check("without Request website publication nobody can submit", True)
r = call("PUT", "/website/prices", {"show_prices": False}, **REQ, expect=403)
call("PUT", "/website/stock", {"setting": "show_stock_quantity", "on": True}, **REQ, expect=403)
check("settings that change the live website at once are not a way around approval", True)
sub = call("POST", "/website/publication/requests", {"comments": "Please publish the new intro", "draft_updated_at": call("GET", "/website", **REQ)["draft_updated_at"]}, **REQ)
r = call("POST", "/website/publication/requests", {"comments": "again"}, **REQ, expect=422)
check("one request waits at a time (no duplicates)", r["error"]["title"] == "Already waiting", r)
check("submitted: the live website is unchanged", call("GET", "/website")["version"] == v0 and call("GET", "/website/publication", **REQ)["status"] == "awaiting")
pend188 = next(x for x in call("GET", "/approvals?status=pending")["items"] if x["id"] == sub["approval_id"])
check("waiting in Approvals for the Tenant Administrator (default chain), with a summary", pend188["action"] == "website.publish" and pend188["can_decide"] and "About" in pend188["summary"], pend188["summary"])
det = call("GET", f"/website/publication/requests/{sub['id']}")
check("the approver sees the sections, the comments and a preview of the exact snapshot", det["total"] >= 1 and det["comments"] == "Please publish the new intro" and det["preview_query"] == f"publication={sub['id']}")
snap = call("GET", f"/site?slug={call('GET', '/website')['slug']}&preview=true&publication={sub['id']}")
check("the snapshot preview shows the proposed change", snap["config"]["about"]["intro"] == f"Request 188 intro {suffix}")
edit_draft(REQ, lambda d_: d_["about"].update({"intro": f"Changed after submitting {suffix}"}))
call("POST", f"/approvals/{sub['approval_id']}/reject", {"comments": "Shorter intro please", "returned": True})
hist = call("GET", "/website/publication/requests", **REQ)["items"]
check("Return for correction: nothing published, the request shows Returned with the comment", call("GET", "/website")["version"] == v0
      and hist[0]["status"] == "returned" and hist[0]["decision_comments"] == "Shorter intro please" and call("GET", "/website/publication", **REQ)["status"] == "returned", hist[:1])
sub2 = call("POST", "/website/publication/requests", {"comments": "Corrected"}, **REQ)
edit_draft(REQ, lambda d_: d_["about"].update({"intro": f"Not part of the request {suffix}"}))
call("POST", f"/approvals/{sub2['approval_id']}/approve", {"comments": "Looks good"})
ov188 = call("GET", "/website")
pubd = call("GET", f"/site?slug={ov188['slug']}")
check("Approve & Publish: exactly the submitted snapshot goes live (a new version)", ov188["version"] == v0 + 1 and pubd["config"]["about"]["intro"] == f"Changed after submitting {suffix}", (ov188["version"], pubd["config"]["about"]["intro"]))
check("…and later changes stay unpublished in the draft", ov188["has_unpublished"] and ov188["draft"]["about"]["intro"] == f"Not part of the request {suffix}")
h2 = call("GET", "/website/publication/requests")["items"][0]
check("history: published, approver, version", h2["status"] == "published" and h2["published_version"] == v0 + 1 and h2["decided_by"], h2)
# Outdated: something was published after the request.
sub3 = call("POST", "/website/publication/requests", {"comments": "third"}, **REQ)
call("POST", "/website/publish", {"note": "Published by the administrator meanwhile"})
r = call("POST", f"/approvals/{sub3['approval_id']}/approve", {"comments": "late"}, expect=422)
check("an outdated request is detected before publishing (nothing published twice)", r["error"]["title"] == "Outdated request" and call("GET", "/website")["version"] == v0 + 2, r)
call("POST", f"/approvals/{sub3['approval_id']}/reject", {"comments": "Outdated", "returned": True})
# A configured chain: the final approver must be able to publish.
appr_role = call("POST", "/roles", {"name": f"Approver188 {suffix}", "description": "", "permissions": ["approvals.approve"]})["id"]
APPR = make_user("appr188", appr_role)
call("PUT", "/settings/workflows/website.publish", {"enabled": True, "levels": [{"approver_type": "role", "approver_role_id": appr_role}], "min_amount": None})
edit_draft(REQ, lambda d_: d_["about"].update({"intro": f"Chain {suffix}"}))
sub4 = call("POST", "/website/publication/requests", {"comments": "chain"}, **REQ)
r = call("POST", f"/approvals/{sub4['approval_id']}/approve", {"comments": "ok"}, token=APPR, expect=403)
check("the configured chain is used, but only someone who may publish can give the final approval", "publish" in r["error"]["message"] and call("GET", "/website")["version"] == v0 + 2, r)
call("POST", f"/approvals/{sub4['approval_id']}/reject", {"comments": "No"}, token=APPR)
check("Reject: nothing published, the request shows Rejected", call("GET", "/website/publication/requests")["items"][0]["status"] == "rejected" and call("GET", "/website")["version"] == v0 + 2)
call("PUT", "/settings/workflows/website.publish", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
aud188 = [a_["action"] for a_ in call("GET", "/audit?period=today&module=website&limit=50")["items"]]
check("audited: submissions, returns, rejections and publications", {"publication_requested", "publication_returned", "publication_rejected", "publish"} <= set(aud188), aud188[:10])
call("POST", "/website/discard", {})

step("Roadmap 190: product photos managed from Settings → Website → Products")
if call("GET", "/website")["status"] != "active":
    call("POST", f"/platform/tenants/{call('GET', '/auth/me')['tenant']['id']}/website", {"action": "activate"})
ph190 = call("POST", "/products", {"name": f"Photo190 {suffix}", "marked_price": 900, "cost_price": 400})["result"]["id"]
call("POST", "/stock/receive", {"product_id": ph190, "quantity": 3, "cost_price": 400})
img_a, img_b = sized_png(300, 300, (10, 20, 30)), sized_png(300, 300, (10, 20, 31))
upload_file(f"/products/{ph190}/photos", img_a, "a.png", "image/png")
upload_file(f"/products/{ph190}/photos", img_b, "b.png", "image/png")
r = upload_file(f"/products/{ph190}/photos", img_a, "a.png", "image/png", expect=422)
check("the catalogue refuses the same image twice on one product", r["error"]["title"] == "Already a photo of this product", r)
cur190 = call("GET", f"/website/products/{ph190}/photos")
base190 = [p_["id"] for p_ in cur190["photos"]]
check("the website editor shows the product's own photos, primary first, with the limit", len(base190) == 2 and cur190["photos"][0]["is_primary"]
      and cur190["max"] >= 2 and cur190["applies_directly"] is True and cur190["pending"] is None, cur190)
r190 = call("POST", "/roles", {"name": f"Web photos {suffix}", "description": "", "permissions": ["website.view", "website.photos"]})["id"]
PH = make_user("webphoto190", r190)
upload_file(f"/products/{ph190}/photos", sized_png(300, 300, (1, 2, 3)), "c.png", "image/png", token=PH, expect=403)
check("Manage website product photos grants no catalogue product editing", True)
check("…and its changes wait for approval (it cannot publish)", call("GET", f"/website/products/{ph190}/photos", token=PH)["applies_directly"] is False)
r = upload_file(f"/website/products/{ph190}/photos/stage", sized_png(120, 120), "s.png", "image/png", token=PH, expect=422)
check("a photo too small to look sharp is refused", r["error"]["title"] == "Photo too small", r)
r = upload_file(f"/website/products/{ph190}/photos/stage", img_a, "a.png", "image/png", token=PH, expect=422)
check("a photo already on the product is refused (no duplicates)", r["error"]["title"] == "Already a photo of this product", r)
upload_file(f"/website/products/{ph190}/photos/stage", b"GIF89a not really", "x.gif", "image/gif", token=PH, expect=422)
check("only JPEG, PNG or WebP are accepted", True)
VIEW190 = make_user("nophoto190", call("POST", "/roles", {"name": f"Web view {suffix}", "description": "", "permissions": ["website.view"]})["id"])
call("GET", f"/website/products/{ph190}/photos", token=VIEW190, expect=403)
check("without Manage website product photos the photos cannot be managed", True)
call("PUT", f"/website/products/{ph190}/photos", {"photos": [{"id": i} for i in base190], "base": base190}, token=PH, expect=422)
check("Save only when something changed", True)
new1 = upload_file(f"/website/products/{ph190}/photos/stage", sized_png(320, 320, (200, 10, 10)), "n.png", "image/png", token=PH)
# Limit: with at most 2 photos a third is refused.
_s190 = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**_s190, "product": {**_s190["product"], "max_photos": 2}})
r = call("PUT", f"/website/products/{ph190}/photos", {"photos": [{"id": new1["id"], "staged": True}] + [{"id": i} for i in base190], "base": base190}, token=PH, expect=422)
check("the configured photo limit applies", r["error"]["title"] == "Photo limit reached", r)
call("PUT", "/settings", _s190)
r = call("PUT", f"/website/products/{ph190}/photos", {"photos": [{"id": i} for i in reversed(base190)], "base": list(reversed(base190))}, token=PH, expect=422)
check("a change made on photos that changed meanwhile is refused", r["error"]["title"] == "Changed meanwhile", r)
# Replace the primary photo with the new one (the old primary removed).
r = call("PUT", f"/website/products/{ph190}/photos", {"photos": [{"id": new1["id"], "staged": True}, {"id": base190[1]}], "base": base190, "comments": "Sharper photo"}, token=PH)
check("saved as a request for approval", r["pending_approval"] and not r["applied"], r)
pd190 = call("GET", f"/products/{ph190}")
check("nothing changes before approval: catalogue, POS, website and ordering link keep the current photos",
      [x["id"] for x in pd190["photos"]] == base190 and call("GET", f"/website/catalogue")["products"] and
      next(x for x in call("GET", "/website/catalogue")["products"] if x["id"] == ph190)["photos"] == base190, pd190["photos"])
call("PUT", f"/website/products/{ph190}/photos", {"photos": [{"id": base190[1]}], "base": base190}, token=PH, expect=422)
check("one photo change per product waits at a time", True)
ap190 = next(x for x in call("GET", "/approvals?status=pending")["items"] if x["id"] == r["approval_id"])
check("waiting in Approvals (Product edit) for the Tenant Administrator, with a summary", ap190["action"] == "product.edit" and ap190["can_decide"]
      and "1 added" in ap190["summary"] and "1 removed" in ap190["summary"], ap190["summary"])
det190 = call("GET", f"/website/photo-requests/{r['request_id']}")
check("the approver sees the photos before and as proposed", len(det190["before"]) == 2 and det190["proposed"][0]["staged"] and det190["proposed"][0]["url"].startswith("/api/photos/staged/"), det190)
call("GET", f"/photos/staged/{new1['id']}")
call("POST", f"/approvals/{r['approval_id']}/reject", {"comments": "Use a brighter one", "returned": True})
call("GET", f"/photos/staged/{new1['id']}", expect=404)
check("returned for correction: nothing changes and the staged photo is discarded", [x["id"] for x in call("GET", f"/products/{ph190}")["photos"]] == base190)
new2 = upload_file(f"/website/products/{ph190}/photos/stage", sized_png(330, 330, (220, 200, 10)), "n2.png", "image/png", token=PH)
r = call("PUT", f"/website/products/{ph190}/photos", {"photos": [{"id": new2["id"], "staged": True}, {"id": base190[1]}], "base": base190}, token=PH)
call("POST", f"/approvals/{r['approval_id']}/approve", {"comments": "ok"})
after190 = [x["id"] for x in call("GET", f"/products/{ph190}")["photos"]]
check("approved: the new photo is the primary photo and the replaced one is gone — everywhere",
      len(after190) == 2 and after190[1] == base190[1] and base190[0] not in after190 and after190[0] not in base190
      and next(x for x in call("GET", "/website/catalogue")["products"] if x["id"] == ph190)["photos"] == after190
      and next(x for x in call("GET", f"/pos/products?q=Photo190 {suffix}") if x["id"] == ph190)["primary_photo_id"] == after190[0], after190)
call("GET", f"/photos/{after190[0]}")
check("the applied photo is served to the website and ordering link", True)
# Someone who may publish (and Product edit needs no approval): saved at once — here a reorder.
r = call("PUT", f"/website/products/{ph190}/photos", {"photos": [{"id": after190[1]}, {"id": after190[0]}], "base": after190})
check("someone who may publish applies at once (reorder = new primary)", r["applied"] and [x["id"] for x in call("GET", f"/products/{ph190}")["photos"]] == [after190[1], after190[0]], r)
aud190 = [a_["action"] for a_ in call("GET", "/audit?period=today&module=products&limit=60")["items"]]
check("audited: requested, returned, updated", {"photos_change_requested", "photos_change_returned", "photos_updated"} <= set(aud190), aud190[:12])

step("Roadmap 191: Edit Sale — corrections approved before they take effect")
_s191 = call("GET", "/settings")["settings"]
_pm = _s191["sales"]["payment_methods"]
for m_ in _pm:
    if m_["key"] in ("cash", "mpesa", "card"):
        m_["enabled"] = True
if not any(m_["key"] == "card" for m_ in _pm):
    _pm.append({**next(m_ for m_ in _pm if m_["key"] == "cash"), "key": "card", "label": "Card", "enabled": True})
call("PUT", "/settings", {**_s191, "sales": {**_s191["sales"], "payment_methods": _pm, "mpesa_manual_confirmation": True, "credit_single_item": False},
                          "loyalty": {**_s191["loyalty"], "enabled": True}})
e1 = call("POST", "/products", {"name": f"Afnan191 {suffix}", "marked_price": 5000, "cost_price": 3000})["result"]["id"]
e2 = call("POST", "/products", {"name": f"Mist191 {suffix}", "marked_price": 1200, "cost_price": 700})["result"]["id"]
call("POST", "/stock/receive", {"product_id": e1, "quantity": 20, "cost_price": 3000})
call("POST", "/stock/receive", {"product_id": e2, "quantity": 10, "cost_price": 700})
call("POST", "/stock/receive", {"product_id": e1, "quantity": 5, "cost_price": 3000}, branch=b2)
gitau = call("POST", "/customers", {"mobile": "07" + str(int(time.time() * 1000))[-8:], "first_name": "Gitau"})["id"]
time.sleep(0.01)
peter = call("POST", "/customers", {"mobile": "07" + str(int(time.time() * 1000) + 7)[-8:], "first_name": "Peter"})["id"]
roles191 = {r_["name"]: r_ for r_ in call("GET", "/roles")}
EVANS = make_user("evans191", roles191["Salesperson"]["id"])
evans_id = call("GET", "/auth/me", token=EVANS)["user"]["id"]
ed_role = call("POST", "/roles", {"name": f"Sale editor {suffix}", "description": "", "permissions": ["sales.view", "sales.create", "sales.edit", "scope.sales.all"]})["id"]
EDT = make_user("editor191", ed_role)
def stock_of(pid, br=None):
    q_ = f"Afnan191 {suffix}" if pid == e1 else f"Mist191 {suffix}"
    return next((x["on_hand"] for x in call("GET", f"/stock?q={urllib.parse.quote(q_)}", branch=br)["items"] if x["product_id"] == pid), 0)
sale191 = call("POST", "/sales", {"customer_id": gitau, "items": [{"product_id": e1, "quantity": 1, "unit_price": 5000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]
sid = sale191["id"]
check("setup: sale recorded (cash, Gitau)", float(sale191["total"]) == 5000)
ed = call("GET", f"/sales/{sid}/edit", token=EDT)
check("Edit Sale loads the sale as it stands", ed["editable"] and ed["revision"] == 0 and ed["lines"][0]["product_id"] == e1 and ed["payments"][0]["method"] == "cash"
      and not ed["payments"][0]["locked"] and ed["customer"]["id"] == gitau, ed)
def proposal(ed_, **kw):
    p_ = {"sale_date": ed_["sale_date"], "sale_time": ed_["sale_time"], "branch_id": ed_["branch_id"], "customer_id": (ed_["customer"] or {}).get("id"),
          "owner_id": ed_["owner_id"], "notes": ed_["notes"], "due_date": (ed_["credit"] or {}).get("due_date"),
          "lines": [{"sale_item_id": l_["sale_item_id"], "product_id": l_["product_id"], "quantity": l_["quantity"], "unit_price": l_["unit_price"]} for l_ in ed_["lines"]],
          "payments": [({"key": g_["key"]} if g_["locked"] else {}) | {"method": g_["method"], "amount": g_["amount"], "reference": g_["reference"]} for g_ in ed_["payments"]]}
    p_.update(kw)
    return p_
call("POST", f"/sales/{sid}/edit", {"proposal": proposal(ed), "reason": "x", "revision": 0}, token=EDT, expect=422)
check("Submit only when something changed", True)
call("GET", f"/sales/{sid}/edit", token=EVANS, expect=403)
check("Edit recorded sales is needed", True)
p1_ = proposal(ed, customer_id=peter, lines=[{**proposal(ed)["lines"][0], "unit_price": 5500}], payments=[{"method": "cash", "amount": 5500}])
call("POST", f"/sales/{sid}/edit", {"proposal": p1_, "reason": "  ", "revision": 0}, token=EDT, expect=400)
check("a reason is required (any length)", True)
pv = call("POST", f"/sales/{sid}/edit/preview", {"proposal": p1_, "revision": 0}, token=EDT)
labels = {c_["label"]: c_ for c_ in pv["changes"]}
check("the summary compares original and proposed values", labels["Customer"]["before"].startswith("Gitau") and labels["Customer"]["after"].startswith("Peter")
      and labels[f"Selling price — Afnan191 {suffix}"]["before"].endswith("5,000") and labels[f"Selling price — Afnan191 {suffix}"]["after"].endswith("5,500")
      and "Total" in labels and "Payment" in labels, list(labels))
check("…with the financial, inventory and loyalty implications", float(pv["implications"]["financial"]["difference"]) == 500 and pv["implications"]["stock"] == []
      and pv["implications"]["loyalty"]["customer_after"].startswith("Peter"), pv["implications"])
gitau_before = call("GET", f"/customers/{gitau}")["customer"]
stock_e1 = stock_of(e1)
sub = call("POST", f"/sales/{sid}/edit", {"proposal": p1_, "reason": "Wrong customer and price", "revision": 0}, token=EDT)
check("submitted for approval", sub["pending_approval"] and sub["approval_id"], sub)
same = call("GET", f"/sales/{sid}")
check("the sale stays unchanged while approval is pending", float(same["sale"]["total"]) == 5000 and same["sale"]["customer"]["id"] == gitau and stock_of(e1) == stock_e1)
call("POST", f"/sales/{sid}/edit", {"proposal": p1_, "reason": "again", "revision": 0}, token=EDT, expect=422)
check("one correction per sale waits at a time (no duplicate submissions)", True)
ap = next(x for x in call("GET", "/approvals?status=pending")["items"] if x["id"] == sub["approval_id"])
check("waiting for the Tenant Administrator (Sale edit), the comparison in the request", ap["action"] == "sale.edit" and ap["can_decide"]
      and any(c_["label"] == "Customer" for c_ in ap["payload"]["changes"]), ap["summary"])
call("POST", f"/approvals/{sub['approval_id']}/approve", {"comments": "self"}, token=EDT, expect=403)
check("the requester cannot approve their own correction", True)
call("POST", f"/approvals/{sub['approval_id']}/approve", {"comments": "Checked"})
d191 = call("GET", f"/sales/{sid}")
check("approved: customer and price corrected on the same sale (same receipt number, recorder, time)", float(d191["sale"]["total"]) == 5500
      and d191["sale"]["customer"]["id"] == peter and d191["sale"]["receipt_no"] == sale191["receipt_no"] and d191["sale"]["created_at"] == sale191["created_at"]
      and d191["sale"]["recorded_by_name"] == sale191["recorded_by_name"], d191["sale"])
net_cash = sum(float(p_["amount"]) for p_ in d191["payments"] if p_["method"] == "cash")
check("payments: the difference is a linked adjustment (no payment edited or duplicated)", net_cash == 5500 and len(d191["payments"]) == 2, d191["payments"])
check("stock unchanged (same product and quantity)", stock_of(e1) == stock_e1)
gitau_after, peter_after = call("GET", f"/customers/{gitau}")["customer"], call("GET", f"/customers/{peter}")["customer"]
check("customer history and loyalty move to the corrected customer", float(gitau_after["total_spend"]) == float(gitau_before["total_spend"]) - 5000
      and float(peter_after["total_spend"]) == 5500 and peter_after["purchase_count"] == 1 and gitau_after["points_available"] <= gitau_before["points_available"]
      and peter_after["own_points"] == d191["sale"]["points_earned"], (gitau_after, peter_after, d191["sale"]["points_earned"]))
rc191 = call("GET", f"/sales/{sid}/receipts")["items"]
orig = next(x for x in rc191 if x["kind"] == "original")
rev = next(x for x in rc191 if x["kind"] == "revision")
check("a corrected receipt RCP-…-R1 is issued; the original receipt is kept unchanged", rev["number"] == sale191["receipt_no"] + "-R1"
      and float(orig["snapshot"]["totals"]["total"]) == 5000 and float(rev["snapshot"]["totals"]["total"]) == 5500
      and rev["snapshot"]["revision"]["original_receipt"] == sale191["receipt_no"] and rev["snapshot"]["revision"]["reason"] == "Wrong customer and price", rev["number"])
hist = call("GET", f"/sales/{sid}/revisions")["items"]
check("revision history: applied, number, requester, approver", hist[0]["status"] == "applied" and hist[0]["revision_no"] == 1 and hist[0]["decided_by"] and hist[0]["requested_by"], hist[0])
# Quantities, an added product and a payment method change.
ed = call("GET", f"/sales/{sid}/edit", token=EDT)
l0 = proposal(ed)["lines"][0]
p2_ = proposal(ed, lines=[{**l0, "quantity": 2}, {"product_id": e2, "quantity": 1, "unit_price": 1200}], payments=[{"method": "card", "amount": 12200, "reference": "4321"}])
s2 = call("POST", f"/sales/{sid}/edit", {"proposal": p2_, "reason": "Two bottles and a mist", "revision": 1}, token=EDT)
e1_before, e2_before = stock_of(e1), stock_of(e2)
call("POST", f"/approvals/{s2['approval_id']}/approve", {"comments": "ok"})
d2 = call("GET", f"/sales/{sid}")
by_method = {}
for p_ in d2["payments"]:
    by_method[p_["method"]] = by_method.get(p_["method"], 0) + float(p_["amount"])
check("only the differences move stock (+1 Afnan, +1 Mist deducted)", stock_of(e1) == e1_before - 1 and stock_of(e2) == e2_before - 1, (stock_of(e1), e1_before))
check("payment moved from cash to card by linked adjustments", by_method.get("cash") == 0 and by_method.get("card") == 12200 and float(d2["sale"]["total"]) == 12200
      and d2["sale"]["payment_method"] == "card", by_method)
check("receipt R2 lists the corrected payment only", next(x for x in call("GET", f"/sales/{sid}/receipts")["items"] if x["number"].endswith("-R2"))["snapshot"]["payments"][0]["method"].lower().startswith("card"))
# Rejected: nothing changes.
ed = call("GET", f"/sales/{sid}/edit", token=EDT)
s3 = call("POST", f"/sales/{sid}/edit", {"proposal": proposal(ed, notes="should not apply"), "reason": "test", "revision": 2}, token=EDT)
call("POST", f"/approvals/{s3['approval_id']}/reject", {"comments": "No"})
check("rejected: the sale stays exactly as it was", call("GET", f"/sales/{sid}")["sale"]["notes"] == "" and call("GET", f"/sales/{sid}/revisions")["items"][0]["status"] == "rejected")
# Branch, owner, date and time; availability at the new branch.
ed = call("GET", f"/sales/{sid}/edit", token=EDT)
yday = (datetime.date.fromisoformat(ed["sale_date"]) - datetime.timedelta(days=1)).isoformat()
r = call("POST", f"/sales/{sid}/edit/preview", {"proposal": proposal(ed, branch_id=b2, owner_id=evans_id), "revision": 2}, token=EDT, expect=422)
check("a branch change checks availability at the new branch", r["error"]["title"] == "Not enough stock", r)
pb = proposal(ed, branch_id=b2, owner_id=evans_id, sale_time="10:30", lines=[proposal(ed)["lines"][0] if proposal(ed)["lines"][0]["product_id"] == e1 else proposal(ed)["lines"][1]],
              payments=[{"method": "card", "amount": 11000, "reference": "4321"}])
pb["lines"][0]["unit_price"] = 5500
main_e1, main_e2, b2_e1 = stock_of(e1), stock_of(e2), stock_of(e1, b2)
s4 = call("POST", f"/sales/{sid}/edit", {"proposal": pb, "reason": "Sold at Westlands by Evans", "revision": 2}, token=EDT)
call("POST", f"/approvals/{s4['approval_id']}/approve", {"comments": "ok"})
d4 = call("GET", f"/sales/{sid}")
check("branch, owner and time corrected", d4["sale"]["branch_id"] == b2 and d4["sale"]["owner_id"] == evans_id, d4["sale"])
check("both branches reconciled (Main back +2 / +1, Westlands −2)", stock_of(e1) == main_e1 + 2 and stock_of(e2) == main_e2 + 1 and stock_of(e1, b2) == b2_e1 - 2,
      (stock_of(e1), main_e1, stock_of(e1, b2), b2_e1))
check("the corrected receipt shows the corrected time", next(x for x in call("GET", f"/sales/{sid}/receipts")["items"] if x["number"].endswith("-R3"))["snapshot"]["sale_time"] == "10:30")
# A date before the stock was there is refused when it would be applied (nothing changes).
ed = call("GET", f"/sales/{sid}/edit", token=EDT)
# A month back: always before this run's stock arrived (whatever the time of day or business-day shift).
month_ago = (datetime.date.fromisoformat(ed["sale_date"]) - datetime.timedelta(days=30)).isoformat()
s5 = call("POST", f"/sales/{sid}/edit", {"proposal": proposal(ed, sale_date=month_ago), "reason": "Sold last month", "revision": 3}, token=EDT)
r = call("POST", f"/approvals/{s5['approval_id']}/approve", {"comments": "ok"}, expect=422)
check("an earlier date is checked against the stock history at both branches", r["error"]["title"] == "Not enough stock on that date" and call("GET", f"/sales/{sid}")["sale"]["business_date"] == ed["sale_date"], r)
call("POST", f"/approvals/{s5['approval_id']}/reject", {"comments": "No stock then", "returned": True})
check("returned for correction", call("GET", f"/sales/{sid}/revisions")["items"][0]["status"] == "returned")
# Verified payments stay.
code191 = f"QV{suffix}191X"[:10].upper()
vs = call("POST", "/sales", {"items": [{"product_id": e1, "quantity": 1, "unit_price": 5000}], "payment": {"method": "mpesa", "reference": code191}, "client_ref": str(uuid.uuid4())})["sale"]
ev = call("GET", f"/sales/{vs['id']}/edit", token=EDT)
check("an M-Pesa payment with its confirmation code is locked", ev["payments"][0]["locked"], ev["payments"])
r = call("POST", f"/sales/{vs['id']}/edit/preview", {"proposal": proposal(ev, payments=[{"method": "cash", "amount": 5000}]), "revision": 0}, token=EDT, expect=422)
check("a verified payment cannot be replaced", r["error"]["title"] == "Verified payment", r)
r = call("POST", f"/sales/{vs['id']}/edit/preview", {"proposal": proposal(ev, lines=[{**proposal(ev)["lines"][0], "unit_price": 4500}]), "revision": 0}, token=EDT, expect=422)
check("a lower total than verified payments needs a return instead", r["error"]["title"] in ("Verified payments exceed the total", "Verified payment"), r)
pv = call("POST", f"/sales/{vs['id']}/edit/preview", {"proposal": proposal(ev, lines=[{**proposal(ev)["lines"][0], "unit_price": 5300}], payments=proposal(ev)["payments"] + [{"method": "cash", "amount": 300}]), "revision": 0}, token=EDT)
check("a higher total keeps the verified payment and adds the difference", float(pv["total"]) == 5300)
# Credit sale: amount owed follows the total, never below what was paid; due date.
cr = call("POST", "/sales", {"customer_id": gitau, "items": [{"product_id": e2, "quantity": 1, "unit_price": 1200}], "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
ec = call("GET", f"/sales/{cr['sale']['id']}/edit", token=EDT)
due2 = (datetime.date.fromisoformat(ec["credit"]["due_date"]) + datetime.timedelta(days=30)).isoformat()
sc = call("POST", f"/sales/{cr['sale']['id']}/edit", {"proposal": proposal(ec, due_date=due2, lines=[{**proposal(ec)["lines"][0], "unit_price": 1000}], payments=[]), "reason": "Agreed price and terms", "revision": 0}, token=EDT)
call("POST", f"/approvals/{sc['approval_id']}/approve", {"comments": "ok"})
dc = call("GET", f"/sales/{cr['sale']['id']}")
check("credit sale: amount owed and due date follow the correction", float(dc["credit"]["original_amount"]) == 1000 and float(dc["credit"]["balance"]) == 1000 and dc["credit"]["due_date"] == due2, dc["credit"])
call("POST", f"/credit/{dc['credit']['id']}/payments", {"amount": 600, "method": "cash"})
ec = call("GET", f"/sales/{cr['sale']['id']}/edit", token=EDT)
r = call("POST", f"/sales/{cr['sale']['id']}/edit/preview", {"proposal": proposal(ec, lines=[{**proposal(ec)["lines"][0], "unit_price": 500}], payments=[]), "revision": 1}, token=EDT, expect=422)
check("never below what was already paid on credit", r["error"]["title"] == "Already paid", r)
# Concurrent change: a sale cancelled after the request makes the request outdated.
oc = call("POST", "/sales", {"items": [{"product_id": e2, "quantity": 1, "unit_price": 1200}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]
eo = call("GET", f"/sales/{oc['id']}/edit", token=EDT)
so = call("POST", f"/sales/{oc['id']}/edit", {"proposal": proposal(eo, notes="late"), "reason": "note", "revision": 0}, token=EDT)
db_exec(f"UPDATE sales SET notes = 'changed elsewhere' WHERE id = '{oc['id']}'")
r = call("POST", f"/approvals/{so['approval_id']}/approve", {"comments": "ok"}, expect=422)
check("a sale changed after the request is not overwritten (Outdated request)", r["error"]["title"] == "Outdated request", r)
call("POST", f"/approvals/{so['approval_id']}/reject", {"comments": "Outdated"})
r = call("GET", f"/sales/{oc['id']}/edit", token=EDT)
call("POST", f"/sales/{oc['id']}/cancel", {"reason": "test"})
check("a cancelled sale cannot be edited", call("GET", f"/sales/{oc['id']}/edit", token=EDT)["editable"] is False)
aud191 = [a_["action"] for a_ in call("GET", "/audit?period=today&module=sales&limit=80")["items"]]
check("audited: requested, applied (with every changed field), rejected", {"edit_requested", "edit", "edit_rejected"} <= set(aud191), aud191[:12])
call("PUT", "/settings", _s191)

step("Roadmap 192: Edit Sale — barcode restoration and stock reinstatement")
ed192_role = call("POST", "/roles", {"name": f"Sale editor 192 {suffix}", "description": "", "permissions": ["sales.view", "sales.create", "sales.edit", "scope.sales.all", "approvals.view_own", "notify.own_requests"]})["id"]
ED2 = make_user("editor192", ed192_role)
t192 = call("POST", "/products", {"name": f"Tracked192 {suffix}", "marked_price": 2000, "cost_price": 1200, "track_items": True})["result"]["id"]
codes192 = [f"T{suffix}192{i}" for i in range(4)]
call("POST", "/stock/receive", {"product_id": t192, "quantity": 4, "barcodes": codes192})
def st192(code):
    return call("GET", f"/stock/barcode/{code}")["items"][0]
def edit_and_approve(sale_id, change, reason="Correction", expect_approve=200):
    e_ = call("GET", f"/sales/{sale_id}/edit", token=ED2)
    s_ = call("POST", f"/sales/{sale_id}/edit", {"proposal": proposal(e_, **change(e_)), "reason": reason, "revision": e_["revision"]}, token=ED2)
    return s_, call("POST", f"/approvals/{s_['approval_id']}/approve", {"comments": "ok"}, expect=expect_approve)
sale192 = call("POST", "/sales", {"items": [{"product_id": t192, "quantity": 1, "unit_price": 2000, "barcode": c_} for c_ in codes192[:3]],
                                  "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]
item_b = st192(codes192[1])
check("setup: three tracked items sold", all(st192(c_)["status"] == "sold" for c_ in codes192[:3]))
on_hand0 = next(x for x in call("GET", f"/stock?q=Tracked192 {suffix}")["items"] if x["product_id"] == t192)["on_hand"]
e192 = call("GET", f"/sales/{sale192['id']}/edit", token=ED2)
line_b = next(l_ for l_ in e192["lines"] if l_["barcode"] == mask(codes192[1]))
s192 = call("POST", f"/sales/{sale192['id']}/edit", {"proposal": proposal(e192, lines=[l_ for l_ in proposal(e192)["lines"] if l_["sale_item_id"] != line_b["sale_item_id"]],
                                                                       payments=[{"method": "cash", "amount": 4000}]), "reason": "Product B was not taken", "revision": 0}, token=ED2)
check("pending: the removed item stays sold until approval", st192(codes192[1])["status"] == "sold")
call("POST", f"/approvals/{s192['approval_id']}/approve", {"comments": "ok"})
after_b = st192(codes192[1])
check("removed item: its original barcode is back in stock at the selling branch (same item, no new barcode)",
      after_b["status"] == "in_stock" and after_b["id"] == item_b["id"] and after_b["branch_id"] == sale192["branch_id"], after_b)
check("unchanged items keep their status (A and C sold)", st192(codes192[0])["status"] == "sold" and st192(codes192[2])["status"] == "sold")
check("stock reinstated +1, revised sale quantity 2", next(x for x in call("GET", f"/stock?q=Tracked192 {suffix}")["items"] if x["product_id"] == t192)["on_hand"] == on_hand0 + 1
      and sum(i_["quantity"] for i_ in call("GET", f"/sales/{sale192['id']}")["items"]) == 2)
hist192 = call("GET", f"/stock/items/{item_b['id']}/history")["history"]
check("barcode history links the sale, the approved correction and the reinstatement", any(m_["kind"] == "sale" for m_ in hist192)
      and any(m_["kind"] == "sale_reversal" and m_["ref_type"] == "sale_revision" and m_["ref_id"] == sale192["id"] and m_["notes"].endswith("-R1") for m_ in hist192), hist192)
resale = call("POST", "/sales", {"items": [{"product_id": t192, "quantity": 1, "unit_price": 2000, "barcode": codes192[1]}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
check("the reinstated barcode can be sold again", resale["sale"]["id"] and st192(codes192[1])["status"] == "sold")
# Replaced item: the removed one comes back, the replacement is sold.
e192 = call("GET", f"/sales/{sale192['id']}/edit", token=ED2)
line_a = next(l_ for l_ in e192["lines"] if l_["barcode"] == mask(codes192[0]))
s192 = call("POST", f"/sales/{sale192['id']}/edit", {"proposal": proposal(e192, lines=[l_ for l_ in proposal(e192)["lines"] if l_["sale_item_id"] != line_a["sale_item_id"]]
                                                                       + [{"product_id": t192, "quantity": 1, "unit_price": 2000, "barcode": codes192[3]}]), "reason": "Wrong unit scanned", "revision": 1}, token=ED2)
call("POST", f"/approvals/{s192['approval_id']}/approve", {"comments": "ok"})
check("replaced item: the removed unit is back in stock and the replacement marked sold", st192(codes192[0])["status"] == "in_stock" and st192(codes192[3])["status"] == "sold")
# Never reinstated twice: an item already back through another transaction is refused.
e192 = call("GET", f"/sales/{sale192['id']}/edit", token=ED2)
line_c = next(l_ for l_ in e192["lines"] if l_["barcode"] == mask(codes192[2]))
s192 = call("POST", f"/sales/{sale192['id']}/edit", {"proposal": proposal(e192, lines=[l_ for l_ in proposal(e192)["lines"] if l_["sale_item_id"] != line_c["sale_item_id"]],
                                                                       payments=[{"method": "cash", "amount": 2000}]), "reason": "C not taken", "revision": 2}, token=ED2)
db_exec(f"UPDATE stock_items SET status = 'in_stock' WHERE id = '{st192(codes192[2])['id']}'")
r = call("POST", f"/approvals/{s192['approval_id']}/approve", {"comments": "ok"}, expect=422)
check("an item already reinstated elsewhere is never reinstated twice", r["error"]["title"] == "Item already back", r)
call("POST", f"/approvals/{s192['approval_id']}/reject", {"comments": "Already back"})
db_exec(f"UPDATE stock_items SET status = 'sold' WHERE id = '{st192(codes192[2])['id']}'")
# Shared barcodes / quantities: reduced quantity restores only the difference; not resellable → not restocked.
q192 = call("POST", "/products", {"name": f"Shared192 {suffix}", "marked_price": 300, "cost_price": 150, "barcode": f"SB{suffix}192"})["result"]["id"]
call("POST", "/stock/receive", {"product_id": q192, "quantity": 10, "cost_price": 150})
qs = call("POST", "/sales", {"items": [{"product_id": q192, "quantity": 4, "unit_price": 300}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]
def oh192():
    return next(x for x in call("GET", f"/stock?q=Shared192 {suffix}")["items"] if x["product_id"] == q192)["on_hand"]
before = oh192()
edit_and_approve(qs["id"], lambda e_: {"lines": [{**proposal(e_)["lines"][0], "quantity": 3}], "payments": [{"method": "cash", "amount": 900}]})
check("reduced quantity: only the difference goes back to stock (shared product barcode untouched)", oh192() == before + 1
      and call("GET", f"/products/{q192}")["product"]["barcode"] == f"SB{suffix}192")
edit_and_approve(qs["id"], lambda e_: {"lines": [{**proposal(e_)["lines"][0], "quantity": 5}], "payments": [{"method": "cash", "amount": 1500}]})
check("increased quantity: only the extra is deducted", oh192() == before - 1)
e_ = call("GET", f"/sales/{qs['id']}/edit", token=ED2)
pv = call("POST", f"/sales/{qs['id']}/edit/preview", {"proposal": proposal(e_, lines=[{**proposal(e_)["lines"][0], "quantity": 4}], payments=[{"method": "cash", "amount": 1200}], restock=False), "revision": e_["revision"]}, token=ED2)
check("items that cannot be resold: the summary says they are not returned to stock", pv["implications"]["restock"] is False and pv["implications"]["stock"] == [], pv["implications"])
edit_and_approve(qs["id"], lambda e_: {"lines": [{**proposal(e_)["lines"][0], "quantity": 4}], "payments": [{"method": "cash", "amount": 1200}], "restock": False})
check("…and stock is not reinstated", oh192() == before - 1)

step("Roadmap 193: View own approval requests (My requests)")
noview_role = call("POST", "/roles", {"name": f"No own view {suffix}", "description": "", "permissions": ["sales.view", "sales.create", "sales.edit", "scope.sales.all"]})["id"]
NOV = make_user("noview193", noview_role)
call("GET", "/approvals?status=all&mine=true", token=NOV, expect=403)
call("GET", "/approvals/mine/summary", token=NOV, expect=403)
check("without View own approval requests, My requests is refused", True)
ms0 = call("GET", "/approvals/mine/summary", token=ED2)
check("with it: My requests by status", ms0["approved"] >= 4 and ms0["rejected"] >= 1 and "cancelled" in ms0, ms0)
e_ = call("GET", f"/sales/{qs['id']}/edit", token=ED2)
s193 = call("POST", f"/sales/{qs['id']}/edit", {"proposal": proposal(e_, notes="193"), "reason": "Track me", "revision": e_["revision"]}, token=ED2)
mine193 = call("GET", "/approvals?status=pending&mine=true", token=ED2)["items"]
own = next(x for x in mine193 if x["id"] == s193["approval_id"])
check("own pending request listed with status, level and assigned approver — no approve rights", own["status"] == "pending" and own["level"] == 1 and own["can_decide"] is False
      and own["assigned_to"] and all(x["requested_by"] == own["requested_by"] for x in mine193), own)
check("pending count of my requests", call("GET", "/approvals/mine/summary", token=ED2)["pending"] == ms0["pending"] + 1)
call("POST", f"/approvals/{s193['approval_id']}/approve", {}, token=ED2, expect=403)
check("viewing never grants approving", True)
call("POST", f"/approvals/{s193['approval_id']}/reject", {"comments": "Not needed"})
rej = next(x for x in call("GET", "/approvals?status=rejected&mine=true", token=ED2)["items"] if x["id"] == s193["approval_id"])
check("rejected with the approver's name and comment", rej["decided_by_name"] and rej["comments"] == "Not needed", rej)
check("the initiator is notified of the decision", any(n_["kind"] == "approval_decided" for n_ in call("GET", "/notifications", token=ED2)["items"]))
others = call("GET", "/approvals?status=all&mine=true", token=ED2)["items"]
check("only requests the person initiated", all(x["requested_by_name"] == others[0]["requested_by_name"] for x in others))
e_ = call("GET", f"/sales/{qs['id']}/edit", token=NOV)
snov = call("POST", f"/sales/{qs['id']}/edit", {"proposal": proposal(e_, notes="nov"), "reason": "x", "revision": e_["revision"]}, token=NOV)
check("without the permission the person's own request is not listed to them", all(x["id"] != snov["approval_id"] for x in call("GET", "/approvals?status=pending", token=NOV)["items"]))
call("POST", f"/approvals/{snov['approval_id']}/reject", {"comments": "x"})

step("Roadmap 194: notifications by role, permissions and branch")
lw = call("POST", "/products", {"name": f"Alert194 {suffix}", "marked_price": 100, "cost_price": 50})["result"]["id"]
call("POST", "/stock/receive", {"product_id": lw, "quantity": 1, "cost_price": 50})
r_b2 = call("POST", "/roles", {"name": f"Stock b2 {suffix}", "description": "", "permissions": ["stock.view", "stock.add", "notify.stock"]})["id"]
r_nonote = call("POST", "/roles", {"name": f"Stock quiet {suffix}", "description": "", "permissions": ["stock.view", "stock.add"]})["id"]
r_all = call("POST", "/roles", {"name": f"Stock all {suffix}", "description": "", "permissions": ["stock.view", "stock.add", "notify.stock"]})["id"]
def user194(tag, role, branches):
    mail = f"{tag}{suffix.lower()}@sshop.test"
    call("POST", "/users", {"name": tag.title(), "email": mail, "pin": "4321", "role_id": role, "all_branches": branches is None, "branch_ids": branches or []})
    return call("POST", "/auth/login", {"email": mail, "pin": "4321"})["token"]
B2U, QU, AU = user194("westonly194", r_b2, [b2]), user194("quiet194", r_nonote, None), user194("allstock194", r_all, None)
call("POST", "/sales", {"items": [{"product_id": lw, "quantity": 1, "unit_price": 100}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
time.sleep(1.5)
def alert194(tok, **q):
    qs_ = "&".join(f"{k}={v}" for k, v in q.items())
    return [n_ for n_ in call("GET", f"/notifications?limit=200&{qs_}", token=tok, branch=b2 if tok == B2U else None)["items"] if f"Alert194 {suffix}" in n_["title"]]
adm194 = alert194(TOKEN)
check("the out-of-stock alert reaches those responsible at that branch, with category and branch", len(adm194) == 1 and adm194[0]["category"] == "stock" and adm194[0]["branch_name"], adm194)
check("a user of another branch does not receive it", alert194(B2U) == [])
check("a role without Receive stock notifications does not receive it", alert194(QU) == [])
au = alert194(AU)
check("an all-branch role with the permission receives it", len(au) == 1)
cnt0 = call("GET", "/notifications", token=AU)["unread"]
call("PUT", f"/roles/{r_all}", {"name": f"Stock all {suffix}", "description": "", "permissions": ["stock.add", "notify.stock"], "is_active": True})
check("losing the module permission hides it at once and the unread count follows", alert194(AU) == [] and call("GET", "/notifications", token=AU)["unread"] == cnt0 - 1)
call("POST", f"/notifications/{au[0]['id']}/read", token=AU, expect=404)
check("…and it can no longer be opened", True)
call("PUT", f"/roles/{r_all}", {"name": f"Stock all {suffix}", "description": "", "permissions": ["stock.view", "stock.add", "notify.stock"], "is_active": True})
check("restored access shows it again (history kept)", len(alert194(AU)) == 1)
check("filters: category and status", len(alert194(AU, category="stock")) == 1 and alert194(AU, category="orders") == [] and len(alert194(AU, status="unread")) == 1)
call("POST", f"/notifications/{au[0]['id']}/read", token=AU)
check("marked read: Read shows it, Unread does not", len(alert194(AU, status="read")) == 1 and alert194(AU, status="unread") == [])
check("Mark all read only touches visible notifications", call("POST", "/notifications/read-all", {}, token=AU)["ok"])
cats = [c_["key"] for c_ in call("GET", "/notifications", token=AU)["categories"]]
check("the centre offers only categories the person has notifications in", cats == ["stock"], cats)
check("approval badge counts only requests the person may decide", call("GET", "/notifications", token=B2U, branch=b2)["pending_approvals"] == 0)
check("Notifications permission group in the catalogue", any(g_["module"] == "notify" and len(g_["permissions"]) == 10 for g_ in call("GET", "/permissions")))

step("Roadmap 196: split payment with the rest on credit — cheapest items paid first, a credit record per item owing")
_s196 = call("GET", "/settings")["settings"]
_pm196 = _s196["sales"]["payment_methods"]
for m_ in _pm196:
    if m_["key"] in ("cash", "mpesa", "credit"):
        m_["enabled"] = True
if not any(m_["key"] == "bank" for m_ in _pm196):
    _pm196.append({**next(m_ for m_ in _pm196 if m_["key"] == "cash"), "key": "bank", "label": "Bank Transfer", "enabled": True})
call("PUT", "/settings", {**_s196, "sales": {**_s196["sales"], "payment_methods": _pm196, "credit_single_item": True, "credit_enabled": True, "mpesa_manual_confirmation": True}})
c196 = call("POST", "/customers", {"mobile": "07" + str(int(time.time() * 1000) + 3)[-8:], "first_name": "Brian"})["id"]
amber = call("POST", "/products", {"name": f"Amber Prestige {suffix}", "marked_price": 27500, "cost_price": 15000})["result"]["id"]
pearl = call("POST", "/products", {"name": f"Classic Pearl {suffix}", "marked_price": 112000, "cost_price": 70000})["result"]["id"]
oil = call("POST", "/products", {"name": f"Oud Oil {suffix}", "marked_price": 5000, "cost_price": 2000, "barcode": f"OO{suffix}196"})["result"]["id"]
pearl_codes = [f"PL{suffix}196{i}" for i in range(3)]
ring196 = call("POST", "/products", {"name": f"Gold Ring {suffix}", "marked_price": 40000, "cost_price": 25000, "track_items": True})["result"]["id"]
call("POST", "/stock/receive", {"product_id": ring196, "quantity": 3, "barcodes": pearl_codes})
for p_ in (amber, pearl, oil):
    call("POST", "/stock/receive", {"product_id": p_, "quantity": 10})
def lvl196(pid):
    return next(l for l in call("GET", f"/products/{pid}")["stock_by_branch"] if l["branch_id"] == BRANCH)["on_hand"]
before196 = {p_: lvl196(p_) for p_ in (amber, pearl)}
sale = call("POST", "/sales", {"customer_id": c196, "items": [{"product_id": pearl, "quantity": 1, "unit_price": 112000}, {"product_id": amber, "quantity": 1, "unit_price": 27500}],
                               "payment": {"method": "split"}, "payments": [{"method": "mpesa", "amount": 50000}, {"method": "cash", "amount": 40000}],
                               "on_credit": True, "client_ref": str(uuid.uuid4())})
cr = sale["credits"]
check("the example completes: one sale, one receipt", sale["sale"]["receipt_no"] and float(sale["sale"]["total"]) == 139500 and len(call("GET", f"/sales/{sale['sale']['id']}/receipts")["items"]) == 1)
check("Amber Prestige (cheapest) fully paid — no credit; Classic Pearl owes 49,500 after 62,500 paid", len(cr) == 1 and cr[0]["product_name"].startswith("Classic Pearl")
      and float(cr[0]["balance"]) == 49500 and float(cr[0]["paid_at_sale"]) == 62500 and cr[0]["status"] == "partially_paid", cr)
check("payments recognised once (M-Pesa 50,000 + cash 40,000) and the sale shows partly paid", sorted(float(p_["amount"]) for p_ in sale["payments"]) == [40000, 50000]
      and sale["sale"]["payment_status"] == "partially_paid", sale["sale"]["payment_status"])
check("stock deducted once per item", lvl196(amber) == before196[amber] - 1 and lvl196(pearl) == before196[pearl] - 1)
cl = call("GET", f"/credit/{cr[0]['id']}")
check("the credit record names its item, price and what was paid at the sale", cl["credit"]["item_name"].startswith("Classic Pearl") and float(cl["credit"]["paid_at_sale"]) == 62500
      and len(cl["items"]) == 1 and float(cl["credit"]["balance"]) == 49500, cl["credit"])
check("receipt balance equals the credit owed", float(call("GET", f"/sales/{sale['sale']['id']}/receipts")["items"][0]["snapshot"]["totals"]["balance"]) == 49500)
r = call("POST", f"/credit/{cr[0]['id']}/payments", {"amount": 20000, "method": "cash"})
check("repaid on its own", float(r["balance"]) == 29500)
# Several items owing, quantities, a shared barcode and tracked items; bank + cash.
s2 = call("POST", "/sales", {"customer_id": c196, "items": [{"product_id": oil, "quantity": 3, "unit_price": 4500, "barcode": f"OO{suffix}196"},
                                                          {"product_id": ring196, "quantity": 1, "unit_price": 40000, "barcode": pearl_codes[0]},
                                                          {"product_id": ring196, "quantity": 1, "unit_price": 40000, "barcode": pearl_codes[1]}],
                             "payment": {"method": "split"}, "payments": [{"method": "bank", "amount": 10000, "reference": "BT196"}, {"method": "cash", "amount": 5000}],
                             "on_credit": True, "client_ref": str(uuid.uuid4())})
c2 = s2["credits"]
owed2 = sum(float(c_["balance"]) for c_ in c2)
check("discounted units first: 3 × 4,500 then rings; 15,000 pays the oil and 1,500 of a ring", owed2 == 13500 + 80000 - 15000 and len(c2) == 2
      and sorted(float(c_["paid_at_sale"]) for c_ in c2) == [0, 1500], [(c_["product_name"], c_["paid_at_sale"], c_["balance"]) for c_ in c2])
check("each tracked ring is its own credit, linked to its own barcode", sorted(c_["barcode"] for c_ in c2) == sorted([mask(pearl_codes[0]), mask(pearl_codes[1])]))
check("total owed = the unpaid part of the sale", float(s2["credit"]["balance"]) == float(s2["sale"]["total"]) - 15000)
e196 = call("GET", f"/sales/{s2['sale']['id']}/edit")
check("Edit Sale explains items on credit are corrected in Credit Sales", e196["editable"] is False and "credit" in (e196["blocked_reason"] or "").lower(), e196.get("blocked_reason"))
# Everything on credit, with a deposit and points redeemed.
s3 = call("POST", "/sales", {"customer_id": c196, "items": [{"product_id": oil, "quantity": 2, "unit_price": 5000}, {"product_id": amber, "quantity": 1, "unit_price": 25000}],
                             "payment": {"method": "credit"}, "deposit": {"amount": 6000, "method": "cash"}, "client_ref": str(uuid.uuid4())})
check("fully on credit with a deposit: the deposit pays the cheapest item first", len(s3["credits"]) == 2 and sorted(float(c_["paid_at_sale"]) for c_ in s3["credits"]) == [0, 1000]
      and float(s3["credit"]["balance"]) == 29000, [(c_["product_name"], c_["paid_at_sale"]) for c_ in s3["credits"]])
s4 = call("POST", "/sales", {"customer_id": c196, "items": [{"product_id": oil, "quantity": 1, "unit_price": 5000}, {"product_id": amber, "quantity": 1, "unit_price": 27500}],
                             "payment": {"method": "split"}, "payments": [{"method": "cash", "amount": 32500}], "client_ref": str(uuid.uuid4())})
check("a fully paid split payment creates no credit", s4["credit"] is None and s4["credits"] == [])
# Recall the unpaid ring: its stock and barcode come back; only that credit closes.
ring_credit = next(c_ for c_ in c2 if float(c_["paid_at_sale"]) == 0)
ring_line = next(i_ for i_ in s2["items"] if i_["barcode"] == ring_credit["barcode"])
code_back = pearl_codes[0] if mask(pearl_codes[0]) == ring_credit["barcode"] else pearl_codes[1]
r = call("POST", f"/credit/{ring_credit['id']}/recall",
         {"items": [{"sale_item_id": ring_line["id"], "quantity": 1, "barcodes": [code_back]}], "reason": "Customer cannot pay"})
check("recalling an unpaid item restores its barcode to stock and closes only its credit", call("GET", f"/stock/barcode/{code_back}")["items"][0]["status"] == "in_stock"
      and call("GET", f"/credit/{ring_credit['id']}")["credit"]["status"] == "recalled"
      and any(c_["status"] in ("outstanding", "partially_paid") for c_ in call("GET", f"/sales/{s2['sale']['id']}")["credits"]), r)
r = call("POST", f"/credit/{cr[0]['id']}/recall", {"items": [{"sale_item_id": next(i_["id"] for i_ in sale["items"] if i_["product_id"] == amber), "quantity": 1}], "reason": "Wrong item"}, expect=422)
check("a credit for one item cannot recall another item of the sale", r["error"]["title"] in ("One item", "Not on this sale"), r)
# Cancelling a sale closes all its credits and refunds only money actually received.
cx = call("POST", f"/sales/{s3['sale']['id']}/cancel", {"reason": "Cancelled", "refund_method": "cash"})
d3 = call("GET", f"/sales/{s3['sale']['id']}")
check("cancellation: every credit closed, only the 6,000 received refunded", all(c_["status"] == "cancelled" for c_ in d3["credits"])
      and float(cx["result"]["refunded"]) == 6000, (cx, [c_["status"] for c_ in d3["credits"]]))
# Returning the fully paid item refunds it; the owing item's credit is untouched.
ret = call("POST", f"/sales/{sale['sale']['id']}/return", {"items": [{"sale_item_id": next(i_["id"] for i_ in sale["items"] if i_["product_id"] == amber), "quantity": 1}],
                                                            "reason": "Returned", "refund_method": "cash"})
check("returning the paid item refunds its price; the credit still owes 29,500", float(ret["result"]["refunded"]) == 27500
      and float(call("GET", f"/credit/{cr[0]['id']}")["credit"]["balance"]) == 29500, ret)
check("credit list shows each item", sum(1 for x in call("GET", f"/credit?status=all&customer_id={c196}&limit=100")["items"] if x["item_name"]) >= 5)
call("PUT", "/settings", _s196)

step("Roadmap 197: receiving shared barcodes across branches; a new barcode for an existing product")
b197a = call("POST", "/branches", {"name": f"Karen {suffix}", "code": f"KR{suffix}"})["id"]
b197b = call("POST", "/branches", {"name": f"Thika {suffix}", "code": f"TK{suffix}"})["id"]
code197 = f"6161{suffix}197"
p197 = call("POST", "/products", {"name": f"Shared197 {suffix}", "marked_price": 900, "barcode": code197, "all_branches": False, "branch_ids": [BRANCH]})["result"]["id"]
def at197(br):
    return next((l_["on_hand"] for l_ in call("GET", f"/products/{p197}")["stock_by_branch"] if l_["branch_id"] == br), 0)
call("POST", "/stock/receive", {"product_id": p197, "quantity": 5, "barcodes": [code197], "barcode_counts": {code197: 5}})
look = call("GET", f"/products/lookup?code={code197}", branch=b197a)
check("the shared barcode is recognised at another branch", look["product"]["id"] == p197 and look["barcode_match"] is True)
r = call("POST", "/stock/receive", {"product_id": p197, "branch_id": b197a, "quantity": 3, "barcodes": [code197], "barcode_counts": {code197: 3}}, branch=b197a)
check("same shared barcode received into another branch (product was limited to the first branch)", not r["pending_approval"] and at197(b197a) == 3 and at197(BRANCH) == 5, r)
call("POST", "/stock/receive/batch", {"branch_id": b197b, "lines": [{"product_id": p197, "quantity": 2, "barcode": code197}]}, branch=b197b)
check("…and a third branch through a scanned delivery; every branch keeps its own quantity", at197(b197b) == 2 and at197(b197a) == 3 and at197(BRANCH) == 5)
check("the product is now available at the receiving branches, its barcode unchanged", call("GET", f"/products/{p197}")["product"]["barcode"] == code197
      and {b197a, b197b} <= set(call("GET", f"/products/{p197}")["branch_ids"]))
call("POST", "/stock/receive", {"product_id": p197, "branch_id": b197a, "quantity": 1, "barcodes": [code197]}, branch=b197a)
check("receiving the same barcode again in the same branch adds to it (no duplicate barcode record)", at197(b197a) == 4
      and len(call("GET", f"/products/{p197}")["barcodes"]) == 0)
# A new barcode for the existing product: registered only when the receipt is posted.
new197 = f"6262{suffix}197"
r = call("POST", "/stock/receive", {"product_id": p197, "branch_id": b197a, "quantity": 2, "barcodes": [new197], "barcode_counts": {new197: 2}}, branch=b197a, expect=422)
check("an unconfirmed new barcode is refused", r["error"]["title"] == "Barcode not on this product", r)
r = call("POST", "/stock/receive", {"product_id": p197, "branch_id": b197a, "quantity": 2, "barcodes": [new197], "barcode_counts": {new197: 2}, "add_barcodes": [new197]}, branch=b197a)
check("Add barcode & continue: received into this branch only and the barcode added to the product", not r["pending_approval"] and at197(b197a) == 6 and at197(BRANCH) == 5
      and new197 in call("GET", f"/products/{p197}")["barcodes"], r)
check("the new barcode is recognised across the business (lookup at another branch)", call("GET", f"/products/lookup?code={new197}", branch=b197b)["product"]["id"] == p197)
other197 = call("POST", "/products", {"name": f"Other197 {suffix}", "marked_price": 100, "barcode": f"6363{suffix}197"})["result"]["id"]
r = call("POST", "/stock/receive", {"product_id": p197, "quantity": 1, "barcodes": [f"6363{suffix}197"], "add_barcodes": [f"6363{suffix}197"]}, expect=422)
check("a barcode of another product is blocked with its name", r["error"]["title"] == "Barcode belongs to another product" and "Other197" in r["error"]["message"], r)
# Without Edit products the receipt (and its new barcode) waits for approval; rejection registers nothing.
rk = call("POST", "/roles", {"name": f"Receiver197 {suffix}", "description": "", "permissions": ["stock.view", "stock.add", "products.view"]})["id"]
RK = make_user("receiver197", rk)
pend = f"6464{suffix}197"
r = call("POST", "/stock/receive", {"product_id": p197, "quantity": 4, "barcodes": [pend], "barcode_counts": {pend: 4}, "add_barcodes": [pend]}, token=RK)
check("without Edit products: sent for approval, nothing received or registered yet", r["pending_approval"] and at197(BRANCH) == 5
      and pend not in call("GET", f"/products/{p197}")["barcodes"], r)
call("POST", f"/approvals/{r['approval_id']}/reject", {"comments": "Wrong label"})
check("rejected: the barcode is not registered and no stock added", pend not in call("GET", f"/products/{p197}")["barcodes"] and at197(BRANCH) == 5)
r = call("POST", "/stock/receive", {"product_id": p197, "quantity": 4, "barcodes": [pend], "barcode_counts": {pend: 4}, "add_barcodes": [pend]}, token=RK)
call("POST", f"/approvals/{r['approval_id']}/approve", {"comments": "ok"})
check("approved: the barcode is registered and the stock received", pend in call("GET", f"/products/{p197}")["barcodes"] and at197(BRANCH) == 9)
# One barcode per product: the business setting is respected.
_s197 = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**_s197, "product": {**_s197["product"], "multiple_barcodes": False}})
r = call("POST", "/stock/receive", {"product_id": p197, "quantity": 1, "barcodes": [f"6565{suffix}197"], "add_barcodes": [f"6565{suffix}197"]}, expect=422)
check("with one barcode per product, a further barcode is refused", r["error"]["title"] == "One barcode per product", r)
call("PUT", "/settings", _s197)
# Individual items stay unique.
tr197 = call("POST", "/products", {"name": f"Tracked197 {suffix}", "marked_price": 100, "track_items": True})["result"]["id"]
call("POST", "/stock/receive", {"product_id": tr197, "quantity": 1, "barcodes": [f"U{suffix}197"]})
call("POST", "/stock/receive", {"product_id": tr197, "branch_id": b197a, "quantity": 1, "barcodes": [f"U{suffix}197"]}, branch=b197a, expect=422)
check("an individual item's barcode already in stock cannot be received again elsewhere (transfers move it)", True)

step("Audit 198: follow-ups to 192–197")
# Transfers into a branch that does not offer the product yet: allowed; it becomes available there when received.
pt198 = call("POST", "/products", {"name": f"Scoped198 {suffix}", "marked_price": 300, "all_branches": False, "branch_ids": [BRANCH]})["result"]["id"]
call("POST", "/stock/receive", {"product_id": pt198, "quantity": 5})
t198 = call("POST", "/transfers", {"to_branch_id": b2, "items": [{"product_id": pt198, "quantity": 2}], "submit": True})
call("POST", f"/transfers/{t198['id']}/dispatch")
call("POST", f"/transfers/{t198['id']}/receive", branch=b2)
d198 = call("GET", f"/products/{pt198}")
check("a transfer into a branch that did not offer the product: received there and the product made available",
      b2 in d198["branch_ids"] and next(l_["on_hand"] for l_ in d198["stock_by_branch"] if l_["branch_id"] == b2) == 2, d198["branch_ids"])
# A per-item credit swaps its own item only.
_s198 = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**_s198, "sales": {**_s198["sales"], "credit_single_item": True, "credit_enabled": True}})
c198 = call("POST", "/customers", {"mobile": "07" + str(int(time.time() * 1000) + 11)[-8:], "first_name": "Audit"})["id"]
pa198 = call("POST", "/products", {"name": f"Cheap198 {suffix}", "marked_price": 1000})["result"]["id"]
pb198 = call("POST", "/products", {"name": f"Dear198 {suffix}", "marked_price": 9000})["result"]["id"]
for p_ in (pa198, pb198):
    call("POST", "/stock/receive", {"product_id": p_, "quantity": 5})
s198 = call("POST", "/sales", {"customer_id": c198, "items": [{"product_id": pa198, "quantity": 1, "unit_price": 1000}, {"product_id": pb198, "quantity": 1, "unit_price": 9000}],
                               "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
dear = next(c_ for c_ in s198["credits"] if c_["product_name"].startswith("Dear198"))
cheap_line = next(i_["id"] for i_ in s198["items"] if i_["product_id"] == pa198)
dear_line = next(i_["id"] for i_ in s198["items"] if i_["product_id"] == pb198)
r = call("POST", f"/credit/{dear['id']}/swap", {"return_items": [{"sale_item_id": cheap_line, "quantity": 1}], "items": [{"product_id": pa198, "quantity": 1, "unit_price": 1000}],
                                              "payment": {"method": "credit"}, "reason": "Wrong item", "client_ref": str(uuid.uuid4())}, expect=422)
check("a per-item credit cannot swap another item of the sale", r["error"]["title"] == "One item", r)
sw = call("POST", f"/credit/{dear['id']}/swap", {"return_items": [{"sale_item_id": dear_line, "quantity": 1}], "items": [{"product_id": pa198, "quantity": 1, "unit_price": 1000}],
                                               "payment": {"method": "credit"}, "reason": "Customer prefers the cheaper one", "client_ref": str(uuid.uuid4())})
after198 = call("GET", f"/sales/{s198['sale']['id']}")["credits"]
check("…its own item swaps: that credit closes, the other item's credit is untouched", next(c_ for c_ in after198 if c_["id"] == dear["id"])["status"] in ("recalled", "paid")
      and float(next(c_ for c_ in after198 if c_["id"] != dear["id"])["balance"]) == 1000, [(c_["product_name"], c_["status"], c_["balance"]) for c_ in after198])
call("GET", f"/customers/{c198}/credit-statement")
check("the customer's credit statement opens with per-item credits", True)
call("PUT", "/settings", _s198)

step("Roadmap 200: inactive products left out of operational searches; their barcodes known but refused")
INACTIVE200 = "This product is inactive and must be reactivated before use."
code200 = f"7070{suffix}200"
live200 = call("POST", "/products", {"name": f"Lalique200 Live {suffix}", "marked_price": 6000})["result"]["id"]
dead200 = call("POST", "/products", {"name": f"Lalique200 Old {suffix}", "marked_price": 6000, "barcode": code200})["result"]["id"]
call("POST", "/stock/receive", {"product_id": dead200, "quantity": 3, "barcodes": [code200], "barcode_counts": {code200: 3}})
sold200 = call("POST", "/sales", {"items": [{"product_id": dead200, "quantity": 1, "unit_price": 6000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
def deactivate200(pid, active=False):
    r_ = call("POST", f"/products/{pid}/status", {"is_active": active, "reason": "Duplicate listing"})
    if r_.get("pending_approval"):
        call("POST", f"/approvals/{r_['approval_id']}/approve", {"comments": "ok"})
    return call("GET", f"/products/{pid}")["product"]["is_active"] == active
check("the duplicate listing is deactivated", deactivate200(dead200))
names200 = lambda path: [x_["name"] for x_ in call("GET", path)["items"]]
q200 = f"Lalique200"
check("product searches (Stock Receiving, adjustments) list active products only — the active one with zero stock included",
      names200(f"/products?q={q200}") == [f"Lalique200 Live {suffix}"], names200(f"/products?q={q200}"))
check("…the catalogue's Inactive and All filters still show it", names200(f"/products?q={q200}&status=inactive") == [f"Lalique200 Old {suffix}"]
      and len(names200(f"/products?q={q200}&status=all")) == 2)
sell200 = call("POST", "/roles", {"name": f"Seller200 {suffix}", "description": "", "permissions": ["sales.create", "sales.view", "sales.view_out_of_stock"]})["id"]
S200 = make_user("seller200", sell200)
check("…people who may not manage products cannot reach inactive ones by asking for them",
      [x_["name"] for x_ in call("GET", f"/products?q={q200}&status=inactive", token=S200)["items"]] == [f"Lalique200 Live {suffix}"])
check("stock searches and listings leave it out (unless asked for)", f"Lalique200 Old {suffix}" not in names200(f"/stock?q={q200}")
      and f"Lalique200 Old {suffix}" in names200(f"/stock?q={q200}&include_inactive=true"))
check("the till's product list and the global search leave it out", all(x_["id"] != dead200 for x_ in call("GET", f"/pos/products?q={q200}"))
      and all(x_.get("id") != dead200 for x_ in call("GET", f"/search?q={q200}")["results"]))
r = call("GET", f"/products/lookup?code={code200}", expect=422)
check("scanning its barcode: known, refused with the inactive message (not 'not found')", r["error"]["title"] == "Product inactive" and INACTIVE200 in r["error"]["message"], r)
call("GET", f"/products/lookup?code={code200}&for_sale=true", token=S200, expect=422)
check("…also at the till", True)
check("…identified for returns and duplicate checks", call("GET", f"/products/lookup?code={code200}&include_inactive=true")["product"]["id"] == dead200)
r = call("POST", "/products", {"name": f"Lalique200 Again {suffix}", "marked_price": 1, "barcode": code200}, expect=422)
check("its barcode cannot start a duplicate product", "already belongs" in r["error"]["message"], r)
r = call("POST", "/stock/receive", {"product_id": dead200, "quantity": 1, "barcodes": [code200], "barcode_counts": {code200: 1}}, expect=422)
check("no stock received into it", r["error"]["title"] == "Product inactive" and INACTIVE200 in r["error"]["message"], r)
call("POST", "/sales", {"items": [{"product_id": dead200, "quantity": 1, "unit_price": 6000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, expect=422)
check("no sale recorded for it", True)
line200 = sold200["items"][0]["id"]
call("POST", f"/sales/{sold200['sale']['id']}/return", {"items": [{"sale_item_id": line200, "quantity": 1}], "reason": "Customer changed mind", "restock": True})
check("an earlier sale of it can still be returned; its history is kept", call("GET", f"/sales/{sold200['sale']['id']}")["items"][0]["returned_qty"] == 1
      and len(call("GET", f"/stock/movements?product_id={dead200}&period=today")["items"]) >= 2)
check("reactivated: back in every search, and its barcode works again", deactivate200(dead200, True)
      and f"Lalique200 Old {suffix}" in names200(f"/products?q={q200}") and call("GET", f"/products/lookup?code={code200}")["product"]["id"] == dead200)
r = call("POST", "/stock/receive", {"product_id": dead200, "quantity": 1, "barcodes": [code200], "barcode_counts": {code200: 1}})
check("…and stock can be received again", not r["pending_approval"], r)
deactivate200(dead200)
r = call("POST", "/stock/receive", {"product_id": dead200, "quantity": 1, "barcodes": [code200], "barcode_counts": {code200: 1}, "activate": True})
check("receiving with *Activate product* (deliberate, permitted) reactivates it", call("GET", f"/products/{dead200}")["product"]["is_active"] is True, r)

step("Roadmap 201: optional M-Pesa code on credit repayments; duplicates refused; manual vs verified")
_s201 = call("GET", "/settings")["settings"]
_pm201 = [dict(m_, enabled=True) if m_["key"] in ("cash", "mpesa", "credit") else m_ for m_ in _s201["sales"]["payment_methods"]]
call("PUT", "/settings", {**_s201, "sales": {**_s201["sales"], "payment_methods": _pm201, "credit_enabled": True, "mpesa_manual_confirmation": True}})
c201 = call("POST", "/customers", {"mobile": "07" + str(int(time.time() * 1000) + 21)[-8:], "first_name": "Fally"})["id"]
p201 = call("POST", "/products", {"name": f"Outlands201 {suffix}", "marked_price": 60000})["result"]["id"]
call("POST", "/stock/receive", {"product_id": p201, "quantity": 3})
def credit201():
    s_ = call("POST", "/sales", {"customer_id": c201, "items": [{"product_id": p201, "quantity": 1, "unit_price": 60000}], "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
    d_ = call("GET", f"/sales/{s_['sale']['id']}")
    return (d_.get("credits") or [d_["credit"]])[0]["id"], s_["sale"]["receipt_no"]
cr201, rcp201 = credit201()
r = call("POST", f"/credit/{cr201}/payments", {"amount": 10000, "method": "mpesa", "reference": ""})
check("an M-Pesa repayment without a confirmation code is recorded (partial)", r["balance"] in (50000, "50000", "50000.00") or float(r["balance"]) == 50000, r)
r = call("POST", f"/credit/{cr201}/payments", {"amount": 1000, "method": "mpesa", "reference": "ABC"}, expect=422)
check("a code that does not look like one is refused", r["error"]["title"] == "Check the M-Pesa code", r)
code201 = f"QR{suffix}201X"[:10].upper()
call("POST", f"/credit/{cr201}/payments", {"amount": 5000, "method": "mpesa", "reference": code201.lower()})
r = call("POST", f"/credit/{cr201}/payments", {"amount": 5000, "method": "mpesa", "reference": code201}, expect=422)
check("the same code cannot be posted twice", r["error"]["title"] == "M-Pesa code already used" and rcp201 in r["error"]["message"], r)
r = call("POST", "/sales", {"items": [{"product_id": p201, "quantity": 1, "unit_price": 60000}], "payment": {"method": "mpesa", "reference": code201}, "client_ref": str(uuid.uuid4())}, expect=422)
check("…nor on a sale (a code used on a repayment counts)", r["error"]["title"] == "M-Pesa code already used", r)
pays201 = call("GET", f"/credit/{cr201}")["payments"]
check("payment history keeps the code and marks both as recorded manually (not verified by M-Pesa)",
      [(p_["reference"], p_["verified"]) for p_ in pays201] == [("", False), (code201, False)], pays201)
au201 = [a_ for a_ in call("GET", "/audit?period=today&module=credit&limit=50")["items"] if a_["entity_id"] == cr201]
check("the audit records the repayment as manual", any((a_.get("after") or {}).get("verification") == "manual" for a_ in au201), [a_.get("after") for a_ in au201][:2])
r = call("POST", f"/credit/{cr201}/payments", {"amount": 45000, "method": "mpesa"})
check("…and the full balance settles without a code", r["status"] == "paid", r)
rcpts201 = call("GET", f"/sales/{call('GET', f'/credit/{cr201}')['credit']['sale_id']}/receipts")
check("the receipt's WhatsApp number is the sale customer's own", rcpts201["customer"]["mobile"].startswith("254"), rcpts201["customer"])

step("Roadmap 203: stock receiving checks receipts waiting for approval")
PENDING203 = "Stock Receiving Pending Approval"
import concurrent.futures as _cf
call("PUT", "/settings/workflows/stock.add", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None})
_s203 = call("GET", "/settings")["settings"]
def controls203(**kw):
    s_ = call("GET", "/settings")["settings"]
    call("PUT", "/settings", {**s_, "stock": {**s_["stock"], "receiving": {**{"check_pending": True, "block_duplicates": True, "block_pending_product": False, "notify_approvers": True}, **kw}}})
controls203()
code203 = f"5050{suffix}203"
p203 = call("POST", "/products", {"name": f"Pending203 {suffix}", "marked_price": 500, "barcode": code203})["result"]["id"]
rcv203 = lambda qty, ref="", token=None, branch=None, expect=200: call("POST", "/stock/receive", {"product_id": p203, "quantity": qty, "barcodes": [code203], "barcode_counts": {code203: qty}, "reference": ref, **({"branch_id": branch} if branch else {})}, token=token, branch=branch, expect=expect)
first203 = rcv203(3)
check("a receipt waits for approval (workflow on)", first203["pending_approval"])
pend = call("GET", f"/stock/receive/pending?product_id={p203}")["items"]
check("choosing the product shows the waiting receipt with its details", len(pend) == 1 and pend[0]["quantity"] == 3 and pend[0]["reference"].startswith("REQ-")
      and pend[0]["submitted_by"] and pend[0]["status"] == "pending" and pend[0]["approvers"] and pend[0]["branch_name"], pend)
r = rcv203(3, expect=422)
check("the same delivery again (same branch, quantity, barcode) is refused", r["error"]["title"] == PENDING203 and "REQ-" in r["error"]["message"], r)
rk203 = call("POST", "/roles", {"name": f"Receiver203 {suffix}", "description": "", "permissions": ["stock.view", "stock.add", "products.view", "approvals.view_own"]})["id"]
RK203 = make_user("receiver203", rk203)
r = rcv203(3, token=RK203, expect=422)
check("…also when another person submits it", r["error"]["title"] == PENDING203, r)
dup_view = call("GET", f"/stock/receive/pending?product_id={p203}&quantity=3&barcodes={code203}", token=RK203)["items"][0]
check("…who sees the request but not who approves it (not their request, not an approver)", dup_view["blocking"] and dup_view["approvers"] is None and dup_view["may_view"] is False, dup_view)
second203 = rcv203(2)
check("a genuine additional delivery (different quantity) is allowed and shown as a notice", second203["pending_approval"]
      and not any(i_["blocking"] for i_ in call("GET", f"/stock/receive/pending?product_id={p203}&quantity=5&barcodes={code203}")["items"]))
controls203(block_pending_product=True)
r = rcv203(7, expect=422)
check("Block additional receiving for products pending approval: another delivery is refused", r["error"]["title"] == PENDING203, r)
controls203(block_duplicates=False)
noted = rcv203(4, ref="DN-203")
r = rcv203(4, ref="dn-203 ", expect=422)
check("the same delivery note is always refused, even with duplicate blocking off", r["error"]["title"] == PENDING203, r)
again = rcv203(4)
check("…while without a delivery note it is allowed when duplicate blocking is off", again["pending_approval"])
controls203()
other = rcv203(3, branch=b2)
check("a waiting receipt in one branch never blocks the same shared barcode at another branch", other["pending_approval"])
# Individually tracked items: a unique label waiting anywhere is never captured again.
t203 = call("POST", "/products", {"name": f"Tracked203 {suffix}", "marked_price": 900, "track_items": True})["result"]["id"]
lab203 = call("POST", "/barcodes/generate", {"product_id": t203, "quantity": 1})["codes"][0]
item203 = lambda token=None, branch=None, expect=200: call("POST", "/stock/receive", {"product_id": t203, "quantity": 1, "barcodes": [lab203], "labels_attached": True, "labels_verified": True, **({"branch_id": branch} if branch else {})}, token=token, branch=branch, expect=expect)
held203 = item203()
r = item203(branch=b2, expect=422)
check("a unique item barcode already waiting is refused at any branch", r["error"]["title"] == PENDING203, r)
check("…and scanning it shows the waiting request", [i_["kind"] for i_ in call("GET", f"/stock/receive/pending?product_id={t203}&barcodes={lab203}", branch=b2)["items"]] == ["barcode"])
call("POST", f"/approvals/{held203['approval_id']}/reject", {"comments": "Wrong delivery"})
held203b = item203()
check("rejected: the barcode is released and can be submitted again", held203b["pending_approval"])
call("POST", f"/approvals/{held203b['approval_id']}/approve", {"comments": "ok"})
items203 = call("GET", f"/stock/items?product_id={t203}&status=in_stock")["items"]
check("approved: posted once (one unit, no duplicate ledger entry)", len(items203) == 1
      and len([m_ for m_ in call("GET", f"/stock/movements?product_id={t203}&period=today")["items"]]) == 1)
r = item203(expect=422)
check("…and the label is now in stock, so normal barcode validation applies", "already in use" in r["error"]["message"], r)
# Two people submitting the same delivery at the same moment: one waits, the other is refused.
p203c = call("POST", "/products", {"name": f"Race203 {suffix}", "marked_price": 100})["result"]["id"]
def race203(tok):
    try:
        return call("POST", "/stock/receive", {"product_id": p203c, "quantity": 6, "reference": ""}, token=tok, expect=None)
    except Exception as e:  # noqa
        return {"error": str(e)}
with _cf.ThreadPoolExecutor(2) as ex:
    races = list(ex.map(race203, [None, RK203]))
waiting203 = [a_ for a_ in call("GET", "/approvals?status=pending")["items"] if a_["action"] == "stock.add" and a_["entity_id"] == p203c]
check("simultaneous identical submissions: exactly one waits for approval", len(waiting203) == 1, [str(x_)[:120] for x_ in races])
# Notify approver: once every 10 minutes per request and person, audited.
r = call("POST", f"/stock/receive/pending/{first203['approval_id']}/notify", token=RK203)
check("Notify approver reminds the approvers", r["notified"] is True)
r = call("POST", f"/stock/receive/pending/{first203['approval_id']}/notify", token=RK203, expect=422)
check("…not again within 10 minutes", "few minutes" in r["error"]["message"], r)
check("…and the reminder is audited", any(a_["action"] == "approver_reminded" for a_ in call("GET", "/audit?period=today&module=stock&limit=100")["items"]))
controls203(notify_approvers=False)
call("POST", f"/stock/receive/pending/{second203['approval_id']}/notify", token=RK203, expect=422)
check("…refused when the business switched notifying off", True)
controls203(check_pending=False, block_duplicates=True)
check("Check pending off: only refusals are shown (a notice-only additional delivery is not)",
      call("GET", f"/stock/receive/pending?product_id={p203}&quantity=9&barcodes={code203}")["items"] == [])
# Clean up: nothing of this section stays waiting.
for a_ in call("GET", "/approvals?status=pending")["items"]:
    if a_["action"] == "stock.add" and a_["entity_id"] in (p203, t203, p203c):
        call("POST", f"/approvals/{a_['id']}/reject", {"comments": "Test clean-up"})
call("PUT", "/settings", {**call("GET", "/settings")["settings"], "stock": {**call("GET", "/settings")["settings"]["stock"], "receiving": _s203["stock"].get("receiving") or {}}})
call("PUT", "/settings/workflows/stock.add", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None})
check("after rejection everything is released", call("GET", f"/stock/receive/pending?product_id={p203}")["items"] == [])

step("Roadmap 204: Product Name Appearance (back office)")
_s204 = call("GET", "/settings")["settings"]
check("Automatic / full name is the default", _s204["product"].get("name_lines") == "auto")
call("PUT", "/settings", {**_s204, "product": {**_s204["product"], "name_lines": "2"}})
check("a line limit can be chosen and reaches every screen (the signed-in profile)", call("GET", "/auth/me")["settings"]["product"]["name_lines"] == "2")
call("PUT", "/settings", {**_s204, "product": {**_s204["product"], "name_lines": "9"}}, expect=400)
check("only automatic or one to three lines", True)
call("PUT", "/settings", {**_s204, "product": {**_s204["product"], "name_lines": "auto"}})

step("Roadmap 205: Tenant Administrator approval override — every approval type, own requests, later levels")
call("PUT", "/settings/approval-policy", {"admin_self_approval": True})
call("PUT", "/settings/workflows/sale.cancel", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}})
p205 = call("POST", "/products", {"name": f"Override205 {suffix}", "marked_price": 22000})["result"]["id"]
call("POST", "/stock/receive", {"product_id": p205, "quantity": 10})
def sale205(price=22000):
    return call("POST", "/sales", {"items": [{"product_id": p205, "quantity": 1, "unit_price": price}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})["sale"]
def find205(aid, status="pending"):
    return next(x for x in call("GET", f"/approvals?status={status}&limit=100")["items"] if x["id"] == aid)
# A request raised while the override was off becomes actionable as soon as it is on (no resubmission).
call("PUT", "/settings/approval-policy", {"admin_self_approval": False})
s1 = sale205()
c1 = call("POST", f"/sales/{s1['id']}/cancel", {"reason": "Customer returned product"})
it = find205(c1["approval_id"])
check("policy off: the Tenant Administrator's own cancellation follows maker-checker", not it["can_decide"] and it["why"] == "own_request" and it["admin_override"] is None, it)
call("POST", f"/approvals/{c1['approval_id']}/approve", {"comments": "self"}, expect=403)
call("PUT", "/settings/approval-policy", {"admin_self_approval": True})
it = find205(c1["approval_id"])
check("policy on: the same pending cancellation becomes actionable at once — no 'Nobody can approve' warning",
      it["can_decide"] and it["stuck"] is None and it["why"] is None and it["admin_override"] == "own_request" and it["next_approvers"], it)
stock_before = next(l_["on_hand"] for l_ in call("GET", f"/products/{p205}")["stock_by_branch"] if l_["branch_id"] == BRANCH)
call("POST", f"/approvals/{c1['approval_id']}/approve", {"comments": "Customer brought it back, checked"})
sale1 = call("GET", f"/sales/{s1['id']}")["sale"]
check("approved by the Tenant Administrator: the sale is cancelled and the stock returned once", sale1["status"] == "cancelled"
      and next(l_["on_hand"] for l_ in call("GET", f"/products/{p205}")["stock_by_branch"] if l_["branch_id"] == BRANCH) == stock_before + 1)
call("POST", f"/approvals/{c1['approval_id']}/approve", {"comments": "again"}, expect=422)
check("…and never twice", True)
au205 = next(a_ for a_ in call("GET", "/audit?period=today&module=approvals&limit=100")["items"] if a_.get("approval_id") == c1["approval_id"] or (a_.get("after") or {}).get("request", "").startswith(f"Cancel sale {s1['receipt_no']}"))
check("audited: requester, approver, self-approval, override and its reason, status before and outcome",
      au205["after"]["self_approved"] is True and au205["after"]["administrator_override"] is True and au205["after"]["override_reason"] == "Customer brought it back, checked"
      and au205["after"]["status_before"] == "pending" and au205["after"]["requester"] and au205["after"]["approver"], au205["after"])
# Bulk: two of the Tenant Administrator's own cancellations at once.
c2 = call("POST", f"/sales/{sale205(45000)['id']}/cancel", {"reason": "Returned by customer"})
c3 = call("POST", f"/sales/{sale205()['id']}/cancel", {"reason": "Returned by customer"})
r = call("POST", "/approvals/bulk", {"ids": [c2["approval_id"], c3["approval_id"]], "decision": "approve", "comment": "Both returned and checked"})
check("bulk: the Tenant Administrator approves their own requests together", r["summary"]["approved"] == 2, r["summary"])
# Their own rejection works too.
c4 = call("POST", f"/sales/{sale205()['id']}/cancel", {"reason": "Mistake"})
call("POST", f"/approvals/{c4['approval_id']}/reject", {"comments": "Raised by mistake"})
check("the Tenant Administrator rejects their own request", find205(c4["approval_id"], "rejected")["status"] == "rejected")
# Ordinary approvers remain under maker-checker.
ap205 = call("POST", "/roles", {"name": f"Approver205 {suffix}", "description": "", "permissions": ["sales.view", "sales.create", "sales.cancel", "approvals.approve", "approvals.view_own", "scope.sales.all"]})["id"]
AP205 = make_user("approver205", ap205)
s5 = call("POST", "/sales", {"items": [{"product_id": p205, "quantity": 1, "unit_price": 22000}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())}, token=AP205)["sale"]
c5 = call("POST", f"/sales/{s5['id']}/cancel", {"reason": "Wrong item"}, token=AP205)
it = next(x for x in call("GET", "/approvals?status=pending", token=AP205)["items"] if x["id"] == c5["approval_id"])
check("an ordinary approver never approves their own request", not it["can_decide"] and it["why"] == "own_request", it)
call("POST", f"/approvals/{c5['approval_id']}/approve", {"comments": "self"}, token=AP205, expect=403)
check("the Tenant Administrator approves another person's request", call("POST", f"/approvals/{c5['approval_id']}/approve", {"comments": "ok"}).get("status") == "approved")
# Multi-level: the configured order is kept; the Tenant Administrator may decide each level in turn.
call("PUT", "/settings/workflows/sale.cancel", {"enabled": True, "levels": [{"approver_type": "role", "approver_role_id": ap205}, {"approver_type": "admin"}], "min_amount": None, "conditions": {}})
c6 = call("POST", f"/sales/{sale205()['id']}/cancel", {"reason": "Two levels"})
it = find205(c6["approval_id"])
check("level 1 assigned to another role: the Tenant Administrator may override the assignment", it["can_decide"] and it["level"] == 1, it)
r = call("POST", f"/approvals/{c6['approval_id']}/approve", {"comments": "Level 1 override", "level": 1})
check("…it passes to level 2 only (sequence kept)", r.get("status") == "pending" and r.get("level") == 2, r)
it = find205(c6["approval_id"])
check("…and the same Tenant Administrator may decide level 2", it["can_decide"] and it["admin_override"] == "own_request", it)
call("POST", f"/approvals/{c6['approval_id']}/approve", {"comments": "Level 2", "level": 2})
d6 = find205(c6["approval_id"], "approved")["decisions"]
check("decisions record the assignment override and the repeated level", d6[0].get("assignment_override") is True and d6[1].get("repeated_level") is True, d6)
# An ordinary approver still cannot decide two levels.
c7 = call("POST", f"/sales/{sale205()['id']}/cancel", {"reason": "Ordinary approver"})
call("POST", f"/approvals/{c7['approval_id']}/approve", {"comments": "level 1", "level": 1}, token=AP205)
call("POST", f"/approvals/{c7['approval_id']}/approve", {"comments": "level 2", "level": 2}, token=AP205, expect=403)
check("an ordinary approver never decides two levels", True)
call("POST", f"/approvals/{c7['approval_id']}/reject", {"comments": "clean-up", "level": 2})
call("PUT", "/settings/workflows/sale.cancel", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}})

step("Roadmap 206: barcode-level stock for shared barcodes")
import concurrent.futures as _cf
SHORT206 = "Insufficient stock for this barcode"
_s206 = call("GET", "/settings")["settings"]
_pm206 = [dict(m_, enabled=True) if m_["key"] in ("cash", "credit") else m_ for m_ in _s206["sales"]["payment_methods"]]
call("PUT", "/settings", {**_s206, "sales": {**_s206["sales"], "payment_methods": _pm206, "quantity_entry": "editable"}, "stock": {**_s206["stock"], "allow_negative": False}})
for w_ in ("stock.add", "sale.cancel", "sale.return", "stock.transfer", "stock.adjust"):
    call("PUT", f"/settings/workflows/{w_}", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}})
c001, c002, c003 = (f"206{suffix}{n}" for n in ("001", "002", "003"))
pa = call("POST", "/products", {"name": f"Product A206 {suffix}", "marked_price": 1000, "barcode": c001})["result"]["id"]
for c_ in (c002, c003):
    call("POST", f"/products/{pa}/barcodes", {"barcode": c_})
call("POST", "/stock/receive", {"product_id": pa, "quantity": 7, "barcodes": [c001, c002, c003], "barcode_counts": {c001: 1, c002: 2, c003: 4}})
def bars206(branch=None):
    d_ = call("GET", f"/stock/barcodes/{pa}")
    return {r_["barcode"]: r_["available"] for r_ in d_["barcodes"] if r_["branch_id"] == (branch or BRANCH)}
def here206(branch=None):
    return next((b_ for b_ in call("GET", f"/stock/barcodes/{pa}")["branches"] if b_["branch_id"] == (branch or BRANCH)), {})
check("received under three barcodes: 1 + 2 + 4 = 7, nothing unassigned", bars206() == {c001: 1, c002: 2, c003: 4} and here206()["on_hand"] == 7 and here206()["unassigned"] == 0, (bars206(), here206()))
look = call("GET", f"/products/lookup?code={c002}&for_sale=true")
check("scanning a barcode shows that barcode's own units", look["barcode_stock"]["available"] == 2 and look["barcode_stock"]["own"] == 2, look.get("barcode_stock"))
def sell206(lines, expect=200, token=None, method="cash"):
    return call("POST", "/sales", {"items": [{"product_id": pa, "quantity": q_, "unit_price": 1000, "barcode": c_, "scan_source": "scanner"} for c_, q_ in lines],
                                   "payment": {"method": method}, "client_ref": str(uuid.uuid4())}, token=token, expect=expect)
r = sell206([(c002, 3)], expect=422)
check("three units under Barcode 002 (two available) are refused with the barcode message", r["error"]["title"] == SHORT206 and "Only 2 units are available under this barcode" in r["error"]["message"], r)
s206 = sell206([(c002, 2)])
r = sell206([(c002, 1)], expect=422)
check("a third scan of Barcode 002 is refused…", r["error"]["title"] == SHORT206, r)
check("…while the other five units stay available", bars206() == {c001: 1, c002: 0, c003: 4} and here206()["on_hand"] == 5, bars206())
mix = sell206([(c001, 1), (c003, 3)])
check("several barcodes of one product in one sale, each from its own units", bars206() == {c001: 0, c002: 0, c003: 1} and here206()["on_hand"] == 1, bars206())
r = sell206([(c001, 1)], expect=422)
check("Barcode 001 cannot sell a second unit (Barcode 003 is never used for it)", r["error"]["title"] == SHORT206 and bars206()[c003] == 1, r)
# Reversals restore the barcodes the units were sold under.
call("POST", f"/sales/{s206['sale']['id']}/cancel", {"reason": "Customer changed mind"})
check("cancelled: Barcode 002 gets its two units back", bars206() == {c001: 0, c002: 2, c003: 1}, bars206())
line003 = next(i_["id"] for i_ in mix["items"] if i_["quantity"] == 3)
call("POST", f"/sales/{mix['sale']['id']}/return", {"items": [{"sale_item_id": line003, "quantity": 1}], "reason": "Returned", "restock": True})
check("a returned unit goes back under the barcode of its line (003)", bars206() == {c001: 0, c002: 2, c003: 2} and here206()["on_hand"] == 4, bars206())
# Product-level and barcode-level stock reconcile with the ledger.
mv = call("GET", f"/stock/movements?product_id={pa}&period=today&limit=100")["items"]
by_code = {}
for m_ in mv:
    if m_["barcode"]:
        by_code[m_["barcode"]] = by_code.get(m_["barcode"], 0) + m_["quantity"]
check("the ledger rows per barcode add up to each barcode's balance and to the product", {k: v for k, v in by_code.items()} == bars206()
      and sum(m_["quantity"] for m_ in mv) == here206()["on_hand"], (by_code, bars206()))
check("one barcode's history", all(m_["barcode"] == c002 for m_ in call("GET", f"/stock/movements?product_id={pa}&barcode={c002}&period=today")["items"]))
# Transfers keep barcode identity: received at the destination under the barcodes that left.
tr206 = call("POST", "/transfers", {"to_branch_id": b2, "items": [{"product_id": pa, "quantity": 3}], "submit": True})
call("POST", f"/transfers/{tr206['id']}/dispatch")
call("POST", f"/transfers/{tr206['id']}/receive", branch=b2)
src, dst = bars206(), bars206(b2)
check("a transfer moves the units with their barcodes (here 2 × 002 and 1 × 003 → the same at the destination)", sum(dst.values()) == 3
      and all(src.get(k, 0) + v == {c001: 0, c002: 2, c003: 2}[k] for k, v in dst.items()), (src, dst))
# Branches are separate: the destination's 002 units are not sellable at the source.
r = sell206([(c002, 1)] if src.get(c002, 0) == 0 else [(c002, src[c002] + 1)], expect=422)
check("a branch never sells another branch's barcode units", r["error"]["title"] == SHORT206, r)
# Concurrent sales cannot oversell one barcode.
call("POST", "/stock/receive", {"product_id": pa, "quantity": 2, "barcodes": [c001], "barcode_counts": {c001: 2}})
def race206(_):
    try:
        return call("POST", "/sales", {"items": [{"product_id": pa, "quantity": 2, "unit_price": 1000, "barcode": c001, "scan_source": "scanner"}],
                                       "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
    except AssertionError as e:
        return {"error": str(e)}
with _cf.ThreadPoolExecutor(2) as ex:
    races = list(ex.map(race206, range(2)))
check("two simultaneous sales of the same barcode: one succeeds, the other is refused", sum(1 for x_ in races if "sale" in x_) == 1
      and bars206()[c001] == 0, [str(x_)[:80] for x_ in races])
# Units received before barcode tracking (unassigned) still sell under any of the product's barcodes.
call("POST", "/stock/receive", {"product_id": pa, "quantity": 3})
check("stock without a barcode is unassigned", here206()["unassigned"] == 3)
sell206([(c001, 2)])
check("a scanned barcode with no units of its own sells unassigned units (never another barcode's)", here206()["unassigned"] == 1 and bars206()[c001] == 0, (here206(), bars206()))
# Roadmap 207: a stock take per barcode accounts for every unit (a partial one is refused), then sets each barcode.
total_now = here206()["on_hand"]
r = call("POST", "/stock/count", {"lines": [{"product_id": pa, "counted": total_now, "scanned": True, "barcode_counts": {c001: 1}}], "reason": "Barcode stock take"}, expect=422)
check("a count that leaves units under no barcode is refused (roadmap 207)", "counted by barcode" in r["error"]["message"], r)
call("POST", "/stock/count", {"lines": [{"product_id": pa, "counted": total_now, "scanned": True, "barcode_counts": {c001: 1, c003: total_now - 1}}], "reason": "Barcode stock take"})
check("counting per barcode re-assigns units without changing the total", here206()["on_hand"] == total_now and bars206()[c001] == 1
      and bars206()[c002] == 0 and bars206()[c003] == total_now - 1 and here206()["unassigned"] == 0, (here206(), bars206()))
# A write-off under a named barcode.
call("POST", "/stock/adjustments", {"product_id": pa, "kind": "damage", "quantity": 1, "barcode": c001, "reason": "Broken bottle"})
check("a write-off under a barcode takes that barcode's unit", bars206()[c001] == 0)
# An approved sale edit that takes units off the sale puts them back under the barcode they were sold under.
before206 = bars206().get(c002, 0)
call("POST", "/stock/receive", {"product_id": pa, "quantity": 2, "barcodes": [c002], "barcode_counts": {c002: 2}})
se206 = sell206([(c002, 2)])["sale"]["id"]
ed206 = call("GET", f"/sales/{se206}/edit")
prop206 = {"sale_date": ed206["sale_date"], "sale_time": ed206["sale_time"], "branch_id": ed206["branch_id"], "customer_id": None, "owner_id": ed206["owner_id"],
           "notes": ed206["notes"], "due_date": None,
           "lines": [{"sale_item_id": l_["sale_item_id"], "product_id": l_["product_id"], "quantity": 1, "unit_price": l_["unit_price"]} for l_ in ed206["lines"]],
           "payments": [({"key": g_["key"]} if g_["locked"] else {}) | {"method": g_["method"], "amount": 1000, "reference": g_["reference"]} for g_ in ed206["payments"]]}
sub206 = call("POST", f"/sales/{se206}/edit", {"proposal": prop206, "reason": "Only one bottle taken", "revision": ed206["revision"]})
call("POST", f"/approvals/{sub206['approval_id']}/approve", {"comments": "ok"})
check("approved sale edit: the unit taken off returns under Barcode 002", bars206().get(c002, 0) == before206 + 1, (before206, bars206()))
# Removing a barcode from the product: its units stay in stock, unassigned (nothing stuck under a code it no longer has).
total206, held002 = here206()["on_hand"], bars206().get(c002, 0)
un206 = here206()["unassigned"]
call("DELETE", f"/products/{pa}/barcodes/{c002}")
check("a removed barcode's units become unassigned; the product's stock is unchanged", bars206().get(c002, 0) == 0
      and here206()["on_hand"] == total206 and here206()["unassigned"] == un206 + held002, (here206(), bars206()))
rec206 = call("GET", "/stock/barcode-reconciliation")
check("reconciliation: a counted product holding units under no barcode is listed with a recount action",
      any(x_["product_id"] == pa and x_["unassigned"] == held002 and "Count" in x_["action"] for x_ in rec206["positions"]), rec206["positions"][:3])

step("Roadmap 207: strict barcode stock — the reported case (3 units under 6161106400836, 9 in stock)")
A7, B7, C7 = f"6161106400836{suffix}", f"6161106400843{suffix}", f"6161106400850{suffix}"
p7 = call("POST", "/products", {"name": f"Aventus Creed For Her 75Ml {suffix}", "marked_price": 49500, "barcode": A7})["result"]["id"]
for c_ in (B7, C7):
    call("POST", f"/products/{p7}/barcodes", {"barcode": c_})
call("POST", "/stock/receive", {"product_id": p7, "quantity": 9})
def bars7(branch=None):
    d_ = call("GET", f"/stock/barcodes/{p7}")
    return {r_["barcode"]: r_["available"] for r_ in d_["barcodes"] if r_["branch_id"] == (branch or BRANCH)}
def sell7(lines, expect=200, method="cash"):
    return call("POST", "/sales", {"items": [dict({"product_id": p7, "quantity": q_, "unit_price": 49500}, **({"barcode": c_, "scan_source": src_} if c_ else {}))
                                             for c_, q_, src_ in lines], "payment": {"method": method}, "client_ref": str(uuid.uuid4())}, expect=expect)
look7 = call("GET", f"/products/lookup?code={A7}&for_sale=true")["barcode_stock"]
check("never counted by barcode: the 9 unassigned units still sell under any barcode (roadmap 206 behaviour kept)", look7["available"] == 9 and not look7["counted"], look7)
r = call("POST", "/stock/count", {"lines": [{"product_id": p7, "counted": 9, "scanned": True, "barcode_counts": {A7: 3}}], "reason": "Stock take"}, expect=422)
check("root cause closed: 3 scanned under A with a typed total of 9 (6 left under no barcode) is refused", "3 of 9" in r["error"]["message"], r)
call("POST", "/stock/count", {"lines": [{"product_id": p7, "counted": 9, "scanned": True, "barcode_counts": {A7: 3, B7: 4, C7: 2}}], "reason": "Stock take by barcode"})
check("stock take by barcode: A 3, B 4, C 2 (total 9)", bars7() == {A7: 3, B7: 4, C7: 2}, bars7())
look7 = call("GET", f"/products/lookup?code={A7}&for_sale=true")["barcode_stock"]
check("lookup returns the barcode's own balance (3), not the product's (9)", look7["available"] == 3 and look7["counted"], look7)
check("the till's product list marks it counted by barcode", next(x_ for x_ in call("GET", f"/pos/products?q=Aventus Creed For Her 75Ml {suffix}") if x_["id"] == p7)["barcode_counted"])
chk7 = call("POST", "/sales/check-barcode", {"product_id": p7, "barcode": A7})
check("the item sheet's scan check returns the barcode's cap", chk7["barcode_stock"]["available"] == 3, chk7)
r = sell7([(A7, 9, "scanner")], expect=422)
check("a request for 9 units under A is rejected with the exact message", r["error"]["message"].startswith("Only 3 units are available under this barcode in the selected branch. Additional units may be available under other barcodes."), r)
r = sell7([(A7, 4, None)], expect=422)
check("leaving out how the barcode was scanned does not widen it (4 refused)", r["error"]["title"] == SHORT206, r)
r = sell7([(A7, 2, "scanner"), (A7, 2, "camera")], expect=422)
check("split over two lines of the same barcode (2 + 2) is refused", r["error"]["title"] == SHORT206, r)
r = sell7([(None, 1, None)], expect=422)
check("a sale without a barcode is refused for a product counted by barcode", r["error"]["title"] == "Scan the barcode", r)
s7 = sell7([(A7, 3, "manual")])
check("three units under A sell; B and C untouched", bars7() == {A7: 0, B7: 4, C7: 2}, bars7())
r = sell7([(A7, 1, "scanner")], expect=422)
check("the fourth unit under A is refused (Only 0 units)", r["error"]["message"].startswith("Only 0 units are available under this barcode"), r)
call("POST", f"/sales/{s7['sale']['id']}/cancel", {"reason": "Wrong quantity"})
check("cancelling restores the three units to A", bars7() == {A7: 3, B7: 4, C7: 2}, bars7())
# Concurrent sales of the same barcode cannot oversell it.
def race7(_):
    try:
        return sell7([(A7, 2, "scanner")])
    except AssertionError as e:
        return {"error": str(e)}
with _cf.ThreadPoolExecutor(2) as ex:
    races7 = list(ex.map(race7, range(2)))
check("two simultaneous 2-unit sales under A (3 held): exactly one succeeds", sum(1 for x_ in races7 if "sale" in x_) == 1 and bars7()[A7] == 1, (bars7(), [str(x_)[:60] for x_ in races7]))
# An approved sale edit adding a unit takes it from the line's barcode.
se7 = sell7([(B7, 1, "scanner")])["sale"]["id"]
ed7 = call("GET", f"/sales/{se7}/edit")
prop7 = {"sale_date": ed7["sale_date"], "sale_time": ed7["sale_time"], "branch_id": ed7["branch_id"], "customer_id": None, "owner_id": ed7["owner_id"],
         "notes": ed7["notes"], "due_date": None,
         "lines": [{"sale_item_id": l_["sale_item_id"], "product_id": l_["product_id"], "quantity": 2, "unit_price": l_["unit_price"]} for l_ in ed7["lines"]],
         "payments": [({"key": g_["key"]} if g_["locked"] else {}) | {"method": g_["method"], "amount": 99000, "reference": g_["reference"]} for g_ in ed7["payments"]]}
sub7 = call("POST", f"/sales/{se7}/edit", {"proposal": prop7, "reason": "Customer took two", "revision": ed7["revision"]})
if sub7.get("approval_id"):
    call("POST", f"/approvals/{sub7['approval_id']}/approve", {"comments": "ok"})
check("approved sale edit: the added unit comes off B (4 → 2), A and C untouched", bars7() == {A7: 1, B7: 2, C7: 2}, bars7())
# Stock takes and receipts keep every unit under a barcode.
r = call("POST", "/stock/count", {"lines": [{"product_id": p7, "counted": 4, "scanned": False}], "reason": "Typed count"}, expect=422)
check("a counted product cannot be recounted by typing a total", r["error"]["title"] == "Count by barcode", r)
r = call("POST", "/stock/receive", {"product_id": p7, "quantity": 2}, expect=422)
check("receiving it without a barcode is refused (the units would belong to no barcode)", r["error"]["title"] == "Scan the barcode", r)
call("POST", "/stock/receive", {"product_id": p7, "quantity": 2, "barcodes": [C7]})
check("received under C: C 2 → 4", bars7()[C7] == 4, bars7())
# Branch isolation: the other branch has none of these barcode units.
try:
    look7b = (call("GET", f"/products/lookup?code={A7}&for_sale=true&branch_id={b2}").get("barcode_stock") or {}).get("available", 0)
except AssertionError as e:
    look7b = 0 if "Out of stock" in str(e) else str(e)
check("another branch never sells this branch's barcode units", look7b == 0, look7b)
rec7 = call("GET", "/stock/barcode-reconciliation")
check("reconciliation: no sale exceeded A's counted stock", not any(x_["product_id"] == p7 for x_ in rec7["sales"]), [x_ for x_ in rec7["sales"] if x_["product_id"] == p7])
check("reconciliation lists sales that drew on unassigned stock before a count, with an action", all("action" in x_ and x_["excess"] > 0 for x_ in rec7["sales"]))
call("PUT", "/settings", {**call("GET", "/settings")["settings"], "sales": _s206["sales"], "stock": _s206["stock"]})

step("Roadmap 208: transfers — the last unit, and barcode-level dispatch")
_s208 = call("GET", "/settings")["settings"]
call("PUT", "/settings", {**_s208, "stock": {**_s208["stock"], "allow_negative": False, "transfer_receipt_control": True}})
for w_ in ("stock.add", "stock.transfer", "stock.adjust", "sale.cancel"):
    call("PUT", f"/settings/workflows/{w_}", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}})
def trf208(items, expect=200, submit=True):
    return call("POST", "/transfers", {"to_branch_id": b2, "items": items, "submit": submit}, expect=expect)
def src208(pid, branch=None):
    return call("GET", f"/transfers/stock/{pid}" + (f"?from_branch_id={branch}" if branch else ""))
def bars208(pid, branch=None):
    return {r_["barcode"]: r_["available"] for r_ in call("GET", f"/stock/barcodes/{pid}")["barcodes"] if r_["branch_id"] == (branch or BRANCH)}
def onhand208(pid, branch=None):
    return next((b_["on_hand"] for b_ in call("GET", f"/stock/barcodes/{pid}")["branches"] if b_["branch_id"] == (branch or BRANCH)), 0)
# The last remaining unit of a product.
p1 = call("POST", "/products", {"name": f"Last unit 208 {suffix}", "marked_price": 500})["result"]["id"]
call("POST", "/stock/receive", {"product_id": p1, "quantity": 1})
t1 = trf208([{"product_id": p1, "quantity": 1}])
call("POST", f"/transfers/{t1['id']}/dispatch")
call("POST", f"/transfers/{t1['id']}/receive", branch=b2)
check("the last unit transfers: the source is left at zero (not refused), the destination has it", onhand208(p1) == 0 and onhand208(p1, b2) == 1, (onhand208(p1), onhand208(p1, b2)))
r = trf208([{"product_id": p1, "quantity": 1}], expect=422)
check("with no stock left the transfer is blocked", r["error"]["title"] == "Nothing to transfer", r)
trf208([{"product_id": p1, "quantity": 0}], expect=400)
trf208([{"product_id": p1, "quantity": -2}], expect=400)
check("zero and negative quantities are rejected", True)
# Product A: A1 1 · A2 2 · A3 4 (7).
A1, A2, A3 = (f"208{suffix}A{n}" for n in "123")
pa8 = call("POST", "/products", {"name": f"Product A 208 {suffix}", "marked_price": 1000, "barcode": A1})["result"]["id"]
for c_ in (A2, A3):
    call("POST", f"/products/{pa8}/barcodes", {"barcode": c_})
call("POST", "/stock/receive", {"product_id": pa8, "quantity": 7, "barcodes": [A1, A2, A3], "barcode_counts": {A1: 1, A2: 2, A3: 4}})
sv = src208(pa8)
check("preparing a transfer shows each barcode's transferable units (1 / 2 / 4 of 7)", sv["available"] == 7 and {b_["barcode"]: b_["available"] for b_ in sv["barcodes"]} == {A1: 1, A2: 2, A3: 4}, sv)
r = trf208([{"product_id": pa8, "quantity": 7, "barcode_counts": {A1: 7}}], expect=422)
check("7 units under A1 (1 held) are refused although the product has 7", r["error"]["message"].startswith("Only 1 unit is available under this barcode in the source branch."), r)
ta1 = trf208([{"product_id": pa8, "quantity": 1, "barcode_counts": {A1: 1}}])
check("the single remaining unit under A1 is accepted", ta1["status"] == "approved", ta1)
r = trf208([{"product_id": pa8, "quantity": 1, "barcode_counts": {A1: 1}}], expect=422)
check("A1's unit is not promised twice (already on a transfer awaiting dispatch)", r["error"]["message"].startswith("No stock is available for transfer under this barcode."), r)
ta2 = trf208([{"product_id": pa8, "quantity": 1, "barcode_counts": {A2: 1}}])
r = trf208([{"product_id": pa8, "quantity": 2, "barcode_counts": {A2: 2}}], expect=422)
check("A2: one unit on an open transfer leaves only 1 for another", r["error"]["message"].startswith("Only 1 unit is available"), r)
call("POST", f"/transfers/{ta2['id']}/cancel", {"reason": "Changed plan"})
ta3 = trf208([{"product_id": pa8, "quantity": 6, "barcode_counts": {A2: 2, A3: 4}}])
check("after cancelling, both A2 units and all four A3 units go on one transfer", ta3["status"] == "approved", ta3)
r = trf208([{"product_id": pa8, "quantity": 1, "barcode_counts": {A3: 0}}], expect=400)
check("a zero quantity under a barcode is rejected", "above zero" in r["error"]["message"], r)
d3 = call("GET", f"/transfers/{ta3['id']}")
check("the transfer lists each barcode with its units", sorted((i_["barcode"], i_["quantity"]) for i_ in d3["items"]) == [(A2, 2), (A3, 4)], d3["items"])
for t_ in (ta1, ta3):
    call("POST", f"/transfers/{t_['id']}/dispatch")
check("dispatched: the exact barcode units leave the source (all to zero)", bars208(pa8) == {A1: 0, A2: 0, A3: 0} and onhand208(pa8) == 0, bars208(pa8))
call("POST", f"/transfers/{ta1['id']}/receive", branch=b2)
line_a3 = next(i_["id"] for i_ in d3["items"] if i_["barcode"] == A3)
call("POST", f"/transfers/{ta3['id']}/receive", {"lines": [{"id": line_a3, "short": 1}], "reason": "One box missing"}, branch=b2)
check("received under the same barcodes at the destination (one A3 short): A1 1 · A2 2 · A3 3", bars208(pa8, b2) == {A1: 1, A2: 2, A3: 3} and onhand208(pa8, b2) == 6, bars208(pa8, b2))
# Transfer back: the destination already holds these barcodes — its balances grow, no new records.
tb = call("POST", "/transfers", {"from_branch_id": b2, "to_branch_id": BRANCH, "items": [{"product_id": pa8, "quantity": 3, "barcode_counts": {A2: 2, A3: 1}}], "submit": True}, branch=b2)
call("POST", f"/transfers/{tb['id']}/dispatch", branch=b2)
call("POST", f"/transfers/{tb['id']}/receive")
check("back to the source: its existing barcode balances increase (A2 2, A3 1)", bars208(pa8) == {A1: 0, A2: 2, A3: 1} and bars208(pa8, b2) == {A1: 1, A2: 0, A3: 2}, (bars208(pa8), bars208(pa8, b2)))
check("the other branch's units are reported per branch (isolation)", src208(pa8, b2)["available"] == 3 and src208(pa8)["available"] == 3)
# Approval: stock promised to a pending transfer is not given twice; approval checks again.
call("PUT", "/settings/workflows/stock.transfer", {"enabled": True, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}})
tp = trf208([{"product_id": pa8, "quantity": 2, "barcode_counts": {A2: 2}}])
check("with approval on, the transfer waits for approval", tp["status"] == "pending_approval", tp)
r = trf208([{"product_id": pa8, "quantity": 1, "barcode_counts": {A2: 1}}], expect=422)
check("units on a transfer pending approval are not double-allocated", r["error"]["title"] == "Insufficient stock for this barcode", r)
sold8 = call("POST", "/sales", {"items": [{"product_id": pa8, "quantity": 1, "unit_price": 1000, "barcode": A2, "scan_source": "scanner"}], "payment": {"method": "cash"}, "client_ref": str(uuid.uuid4())})
r = call("POST", f"/approvals/{tp['approval_id']}/approve", {"comments": "ok"}, expect=422)
check("a sale took one A2 unit meanwhile: approval is refused (only 1 left), nothing goes negative", "Only 1 unit is available" in r["error"]["message"], r)
call("POST", f"/approvals/{tp['approval_id']}/reject", {"comments": "Not enough stock"})
check("rejected: nothing moved", bars208(pa8)[A2] == 1 and call("GET", f"/transfers/{tp['id']}")["transfer"]["status"] == "rejected")
call("PUT", "/settings/workflows/stock.transfer", {"enabled": False, "levels": [{"approver_type": "admin"}], "min_amount": None, "conditions": {}})
# Concurrent transfers of the same last barcode unit: only one is accepted.
def race208(_):
    try:
        return trf208([{"product_id": pa8, "quantity": 1, "barcode_counts": {A3: 1}}])
    except AssertionError as e:
        return {"error": str(e)}
with _cf.ThreadPoolExecutor(2) as ex:
    races8 = list(ex.map(race208, range(2)))
check("two simultaneous transfers of A3's last unit: one accepted", sum(1 for x_ in races8 if "id" in x_) == 1, [str(x_)[:80] for x_ in races8])
for x_ in races8:
    if "id" in x_:
        call("POST", f"/transfers/{x_['id']}/cancel", {"reason": "test"})
# A product counted by barcode at the source must say which barcodes go.
C1, C2 = f"208{suffix}C1", f"208{suffix}C2"
pc8 = call("POST", "/products", {"name": f"Counted 208 {suffix}", "marked_price": 300, "barcode": C1})["result"]["id"]
call("POST", f"/products/{pc8}/barcodes", {"barcode": C2})
call("POST", "/stock/receive", {"product_id": pc8, "quantity": 3})
call("POST", "/stock/count", {"lines": [{"product_id": pc8, "counted": 3, "scanned": True, "barcode_counts": {C1: 2, C2: 1}}], "reason": "Count by barcode"})
r = trf208([{"product_id": pc8, "quantity": 3}], expect=422)
check("counted by barcode: a transfer without barcodes is refused", r["error"]["title"] == "Choose the barcodes", r)
tc = trf208([{"product_id": pc8, "quantity": 3, "barcode_counts": {C1: 2, C2: 1}}])
call("POST", f"/transfers/{tc['id']}/dispatch")
call("POST", f"/transfers/{tc['id']}/receive", branch=b2)
check("all units of a counted product transfer, each under its barcode; the source is left at zero", bars208(pc8) == {C1: 0, C2: 0} and bars208(pc8, b2) == {C1: 2, C2: 1}, (bars208(pc8), bars208(pc8, b2)))
call("PUT", "/settings", {**call("GET", "/settings")["settings"], "stock": _s208["stock"]})

step("Roadmap 209: Credit Sales — date recorded, product names on every record, search and date filters")
import datetime as _dt
_s209 = call("GET", "/settings")["settings"]
_pm209 = _s209["sales"]["payment_methods"]
for m_ in _pm209:
    if m_["key"] in ("cash", "credit"):
        m_["enabled"] = True
call("PUT", "/settings", {**_s209, "sales": {**_s209["sales"], "payment_methods": _pm209, "credit_single_item": True, "credit_enabled": True}})
today209 = _dt.date.fromisoformat(call("GET", "/dashboard?period=today")["today"])
mob209 = "07" + str(int(time.time() * 1000) + 9)[-8:]
cu209 = call("POST", "/customers", {"mobile": mob209, "first_name": "Ann", "other_names": f"Mulan{suffix}"})["id"]
serum = call("POST", "/products", {"name": f"LA ROCHE B3 RETINOL SERUM ANTI WRINKLE 30ml {suffix} with a deliberately long product name that must wrap", "marked_price": 3500, "code": f"LRB3{suffix}"})["result"]["id"]
gel = call("POST", "/products", {"name": f"LA ROCHE GEL MOUSSANT 400ml {suffix}", "marked_price": 3500})["result"]["id"]
cam = call("POST", "/products", {"name": f"Aventus Creed For Her 75Ml {suffix}", "marked_price": 28000, "barcode": f"AV{suffix}209"})["result"]["id"]
for p_ in (serum, gel, cam):
    call("POST", "/stock/receive", {"product_id": p_, "quantity": 20})
def credits209(**q):
    qs = "&".join(f"{k}={v}" for k, v in {"status": "all", "limit": 200, **q}.items())
    return call("GET", f"/credit?{qs}")
def mine209(**q):
    return [r_ for r_ in credits209(customer_id=cu209, **q)["items"]]
# One item on credit (the 196 design keeps one record for the whole sale): it still names its product.
s1 = call("POST", "/sales", {"customer_id": cu209, "items": [{"product_id": cam, "quantity": 1, "unit_price": 28000, "barcode": f"AV{suffix}209", "scan_source": "scanner"}],
                             "payment": {"method": "credit"}, "deposit": {"amount": 8000, "method": "cash"}, "client_ref": str(uuid.uuid4())})
c1 = next(r_ for r_ in mine209() if r_["sale_id"] == s1["sale"]["id"])
check("a one-item credit sale names its product, code and barcode (it had only the receipt number)", c1["item_name"].startswith("Aventus Creed For Her 75Ml") and c1["units"] == 1
      and c1["item_barcode"] == f"AV{suffix}209", (c1["item_name"], c1["item_barcode"], c1["units"]))
check("date recorded is the credit sale's date", c1["recorded_on"] == str(today209), c1["recorded_on"])
# Several items, one product twice: a record per unit owing, each named; balances add up to the sale's balance.
s2 = call("POST", "/sales", {"customer_id": cu209, "items": [{"product_id": serum, "quantity": 2, "unit_price": 3500}, {"product_id": gel, "quantity": 1, "unit_price": 3500}],
                             "payment": {"method": "split"}, "payments": [{"method": "cash", "amount": 4000}], "on_credit": True, "client_ref": str(uuid.uuid4())})
c2 = [r_ for r_ in mine209() if r_["sale_id"] == s2["sale"]["id"]]
check("split payment, rest on credit: every unit still owing is its own named record (one of three units fully paid)", len(c2) == 2 and all(r_["item_name"] and r_["units"] == 1 for r_ in c2)
      and all(r_["item_name"].startswith(("LA ROCHE B3", "LA ROCHE GEL")) for r_ in c2), [(r_["item_name"][:20], r_["balance"]) for r_ in c2])
check("item balances add up to the sale's outstanding balance (10,500 − 4,000)", sum(float(r_["balance"]) for r_ in c2) == 6500 == float(s2["credit"]["balance"]))
check("cheapest first: 4,000 clears one 3,500 unit and 500 of the next", sorted(float(r_["paid_at_sale"]) for r_ in c2) == [0, 500], sorted(float(r_["paid_at_sale"]) for r_ in c2))
# Backdated sale: date recorded is the sale's date; a repayment later does not move it.
d3 = today209 - _dt.timedelta(days=3)
old209 = call("POST", "/products", {"name": f"Old stock lotion {suffix}", "marked_price": 3500})["result"]["id"]
call("POST", "/stock/receive", {"product_id": old209, "quantity": 2, "date_received": str(today209 - _dt.timedelta(days=10))})
s3 = call("POST", "/sales", {"customer_id": cu209, "items": [{"product_id": old209, "quantity": 1, "unit_price": 3500}], "payment": {"method": "credit"},
                             "sale_date": str(d3), "client_ref": str(uuid.uuid4())})
c3 = next(r_ for r_ in mine209() if r_["sale_id"] == s3["sale"]["id"])
call("POST", f"/credit/{c3['id']}/payments", {"amount": 1000, "method": "cash"})
c3b = next(r_ for r_ in mine209() if r_["sale_id"] == s3["sale"]["id"])
check("a backdated credit sale shows its own date; a repayment does not change it", c3b["recorded_on"] == str(d3) and float(c3b["amount_paid"]) == 1000, (c3b["recorded_on"], str(d3)))
# Per-item credit switched off: one record for several items lists all its products and is flagged for review.
call("PUT", "/settings", {**call("GET", "/settings")["settings"], "sales": {**call("GET", "/settings")["settings"]["sales"], "credit_single_item": False}})
before_flag = credits209()["summary"].get("several_items", 0)
s4 = call("POST", "/sales", {"customer_id": cu209, "items": [{"product_id": serum, "quantity": 2, "unit_price": 3500}, {"product_id": gel, "quantity": 1, "unit_price": 3500}],
                             "payment": {"method": "credit"}, "client_ref": str(uuid.uuid4())})
call("PUT", "/settings", {**call("GET", "/settings")["settings"], "sales": {**call("GET", "/settings")["settings"]["sales"], "credit_single_item": True}})
c4 = [r_ for r_ in mine209() if r_["sale_id"] == s4["sale"]["id"]]
check("one record for several items names every product with its quantity", len(c4) == 1 and "LA ROCHE B3" in c4[0]["item_name"] and "× 2" in c4[0]["item_name"]
      and "GEL MOUSSANT" in c4[0]["item_name"] and c4[0]["units"] == 3 and c4[0]["item_code"] is None, c4[0]["item_name"] if c4 else c4)
check("it is flagged for review (not split automatically); balances unchanged", credits209()["summary"]["several_items"] == before_flag + 1 and float(c4[0]["balance"]) == 10500)
# Search: customer name (full), mobile, receipt, product name, product code.
def found209(term):
    return {r_["sale_id"] for r_ in credits209(q=urllib.parse.quote(term))["items"]}
check("search by full customer name", {s1["sale"]["id"], s2["sale"]["id"]} <= found209(f"Ann Mulan{suffix}"))
check("search by mobile (as typed locally)", s1["sale"]["id"] in found209(mob209))
check("digits inside a product name never match a customer's mobile", found209(f"Aventus Creed For Her 75Ml {suffix} {mob209[-6:]}") == set())
check("search by receipt number", found209(s3["sale"]["receipt_no"]) >= {s3["sale"]["id"]})
check("search by product name finds item records and whole-sale records", found209(f"Aventus Creed For Her 75Ml {suffix}") == {s1["sale"]["id"]}
      and {s4["sale"]["id"]} <= found209(f"RETINOL SERUM ANTI WRINKLE 30ml {suffix}"))
check("search by product code", {s4["sale"]["id"]} <= found209(f"LRB3{suffix}") and s1["sale"]["id"] not in found209(f"LRB3{suffix}"))
r_gel = [r_ for r_ in credits209(q=urllib.parse.quote(f"GEL MOUSSANT 400ml {suffix}"))["items"] if r_["sale_id"] == s2["sale"]["id"]]
check("a product search on a several-item sale lists only that product's item records", len(r_gel) == sum(1 for r_ in c2 if r_["item_name"].startswith("LA ROCHE GEL"))
      and all(r_["item_name"].startswith("LA ROCHE GEL") for r_ in r_gel), [r_["item_name"][:20] for r_ in r_gel])
# Date filters: date recorded and due date.
mine_rec = {r_["sale_id"] for r_ in mine209(recorded_from=str(d3), recorded_to=str(d3))}
check("date recorded filter", mine_rec == {s3["sale"]["id"]}, mine_rec)
mine_new = {r_["sale_id"] for r_ in mine209(recorded_from=str(today209))}
check("date recorded from today leaves out the backdated sale", s3["sale"]["id"] not in mine_new and s1["sale"]["id"] in mine_new)
due1 = c1["due_date"]
check("due date filter", all(r_["due_date"] == due1 for r_ in mine209(due_from=due1, due_to=due1)) and c1["id"] in {r_["id"] for r_ in mine209(due_from=due1, due_to=due1)})
check("filters keep status and visibility: open only", all(r_["status"] in ("outstanding", "partially_paid", "overdue") for r_ in credits209(status="open", recorded_from=str(d3))["items"]))
# Detail carries the same.
d1 = call("GET", f"/credit/{c1['id']}")["credit"]
check("credit detail has date recorded and the product", d1["recorded_on"] == str(today209) and d1["item_name"].startswith("Aventus"))
call("PUT", "/settings", {**call("GET", "/settings")["settings"], "sales": _s209["sales"]})

step("Roadmap 47: duplicate submissions refused by the server")
dup_body = {"name": f"Dup {suffix}"}
first_ = call("POST", "/categories", dup_body, repeat=True)
again_ = call("POST", "/categories", dup_body, repeat=True)
check("an immediate identical repeat returns the first result, nothing created twice", again_ == first_
      and sum(1 for c in call("GET", "/categories") if c["name"] == f"Dup {suffix}") == 1, (first_, again_))
import concurrent.futures as _cf
def _race():
    try:
        return call("POST", "/categories", {"name": f"Race {suffix}"}, repeat=True), 200
    except AssertionError as e:
        return str(e), int(str(e).split("→ ")[1].split(" ")[0])
with _cf.ThreadPoolExecutor(4) as ex:
    codes = sorted(r[1] for r in ex.map(lambda _: _race(), range(4)))
check("simultaneous duplicates: one runs, the rest are refused or answered with it", codes.count(200) >= 1
      and all(c in (200, 409) for c in codes) and sum(1 for c in call("GET", "/categories") if c["name"] == f"Race {suffix}") == 1, codes)
call("POST", "/categories", {"name": ""}, expect=400, repeat=True)
call("POST", "/categories", {"name": ""}, expect=400, repeat=True)
check("a failed request is not remembered: retrying runs it again", True)

step("Dashboard, reports, search, notifications, audit")
d = call("GET", "/dashboard?period=today")
check("dashboard has sales", float(d["kpis"]["sales"]) > 0, d["kpis"])
cat_r = call("GET", "/reports")["reports"]
bad = []
for rep in cat_r:
    try:
        call("GET", f"/reports/{rep['key']}?period=month")
    except AssertionError as e:
        bad.append(f"{rep['key']}: {e}")
check(f"all {len(cat_r)} reports run", not bad, "; ".join(bad))
req = urllib.request.Request(f"{BASE}/api/reports/sales?period=month&format=xlsx", headers={"Authorization": "Bearer " + TOKEN})
with urllib.request.urlopen(req) as r:
    check("Excel export", r.read()[:2] == b"PK")
check("search finds product", any(x["type"] == "product" for x in call("GET", f"/search?q=Nduma {suffix}")["results"]))
check("notifications endpoint", "unread" in call("GET", "/notifications"))
check("audit trail recorded", call("GET", "/audit?period=today")["total"] > 0)
check("loyalty overview", "totals" in call("GET", "/loyalty/overview"))
check("credit aging", len(call("GET", "/credit/aging")["buckets"]) == 5)

print(f"\n{'All checks passed ✔' if not FAILURES else str(len(FAILURES)) + ' check(s) failed: ' + ', '.join(FAILURES)}")
sys.exit(1 if FAILURES else 0)
