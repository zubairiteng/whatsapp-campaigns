"""Run:  python -m tests.test_flow   (uses a fake WhatsApp API, sends nothing real)"""
import io, json, os, tempfile, time, datetime as dt
os.environ["WACAMP_DATA_DIR"] = tempfile.mkdtemp()

import openpyxl
from app import db, whatsapp_api
from app.server import create_app
from app.whatsapp_api import ApiError, WhatsAppAPI

sent = []
def fake_request(self, method, path, **kw):
    if path.endswith("/media"):
        return {"id": "MEDIA1"}
    if path.endswith("/messages"):
        to = kw["json"]["to"]
        if to == "923009999999":
            raise ApiError("131026", "not on whatsapp", 400)
        if to == "923008888888" and not any(s[0] == to for s in sent):
            sent.append((to, "ratelimited")); raise ApiError("130429", "slow", 429)
        sent.append((to, kw["json"]["type"], kw["json"]))
        return {"messages": [{"id": f"wamid.{to}"}]}
    if path.endswith("message_templates"):
        return {"data": [{"name": "promo", "language": "en", "status": "APPROVED", "category": "MARKETING",
                          "components": [{"type": "HEADER", "format": "IMAGE"}, {"type": "BODY", "text": "Hi {{1}}, {{2}}"}]}]}
    return {"display_phone_number": "+92 300 1", "verified_name": "Shop", "quality_rating": "GREEN"}
WhatsAppAPI._request = fake_request

app = create_app(); c = app.test_client()
c.post("/api/settings", json={"access_token": "T", "phone_number_id": "1", "waba_id": "2", "default_region": "PK", "rate_per_second": "50"})
assert c.post("/api/settings/test").json["ok"]

# xlsx with numeric phones + local format + invalid + duplicate
wb = openpyxl.Workbook(); ws = wb.active
ws.append(["Full Name", "Mobile", "City"])
ws.append(["Ali Khan", 923001111111, "Karachi"]); ws.append(["Sara", "0300-2222222", "Lahore"])
ws.append(["Bad", "12", "x"]); ws.append(["Dup", "+92 300 1111111", "Y"]); ws.append(["Gone", "923009999999", "Z"])
ws.append(["Slow", "923008888888", "Q"])
buf = io.BytesIO(); wb.save(buf)

cid = c.post("/api/campaigns", json={"name": "Shirts"}).json["id"]
r = c.post(f"/api/campaigns/{cid}/contacts/upload", data={"file": (io.BytesIO(buf.getvalue()), "x.xlsx")})
assert r.status_code == 400, "consent required"
r = c.post(f"/api/campaigns/{cid}/contacts/upload", data={"file": (io.BytesIO(buf.getvalue()), "x.xlsx"), "consent": "true"}).json
print("xlsx import:", {k: r[k] for k in ("added", "invalid", "duplicates_in_file")}); assert r["added"] == 4 and r["invalid"] == 1 and r["duplicates_in_file"] == 1
r = c.post(f"/api/campaigns/{cid}/contacts/upload", data={"file": (io.BytesIO(b"phone,name\n923331234567,Zed\n"), "a.csv"), "consent": "true"}).json
assert r["added"] == 1
r = c.post(f"/api/campaigns/{cid}/contacts/manual", json={"text": "923441234567, Omar\n923551234567", "consent": True}).json
assert r["added"] == 2

# text campaign with personalisation
c.put(f"/api/campaigns/{cid}", json={"mode": "text", "body_text": "Hi {first_name} from {city}!"})
assert c.post(f"/api/campaigns/{cid}/start").status_code == 200
for _ in range(100):
    if not c.get(f"/api/campaigns/{cid}").json["running"]: break
    time.sleep(0.2)
camp = c.get(f"/api/campaigns/{cid}").json
print("after run:", camp["status"], camp["stats"]); assert camp["status"] == "completed" and camp["stats"]["failed"] == 1 and camp["stats"]["sent"] == 6
assert any("Hi Ali from Karachi!" in json.dumps(s) for s in sent)
failed = c.get(f"/api/campaigns/{cid}/contacts?status=failed").json["rows"][0]; print("failed row:", failed["phone"], failed["error_text"])

# webhook: delivered/read + STOP
sec = "s3"; c.post("/api/settings", json={"app_secret": sec})
import hmac, hashlib
def hook(payload):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(sec.encode(), body, hashlib.sha256).hexdigest()
    return c.post("/webhook", data=body, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
assert c.post("/webhook", json={}).status_code == 403
hook({"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.923001111111", "status": "delivered"}, {"id": "wamid.923002222222", "status": "read"}],
                                          "messages": [{"from": "923331234567", "type": "text", "text": {"body": "Stop"}}]}}]}]})
camp = c.get(f"/api/campaigns/{cid}").json; print("after webhook:", camp["stats"])
assert camp["stats"]["delivered"] == 1 and camp["stats"]["read"] == 1
assert c.get("/api/optouts").json[0]["phone"] == "923331234567"
tok = db.get_settings()["verify_token"]
assert c.get(f"/webhook?hub.mode=subscribe&hub.verify_token={tok}&hub.challenge=42").data == b"42"

# opt-out honoured in new campaign + template campaign with image header
cid2 = c.post("/api/campaigns", json={"name": "Shoes", "mode": "template"}).json["id"]
c.post(f"/api/campaigns/{cid2}/contacts/manual", json={"text": "923331234567\n923061234567, Nida", "consent": True})
tp = c.get("/api/templates").json; print("templates:", tp)
c.put(f"/api/campaigns/{cid2}", json={"template_name": "promo", "template_language": "en", "template_vars": ["first_name", "city"], "template_header": "image"})
assert c.post(f"/api/campaigns/{cid2}/start").status_code == 400  # no image yet
c.post(f"/api/campaigns/{cid2}/image", data={"file": (io.BytesIO(b"\x89PNG fake"), "p.png")})
c.post(f"/api/campaigns/{cid2}/start")
time.sleep(1.5)
camp2 = c.get(f"/api/campaigns/{cid2}").json; print("template run:", camp2["status"], camp2["stats"])
assert camp2["stats"]["skipped"] == 1 and camp2["stats"]["failed"] == 1  # nida has no city -> clear local error
print("error:", c.get(f"/api/campaigns/{cid2}/contacts?status=failed").json["rows"][0]["error_text"])

# schedule
cid3 = c.post(f"/api/campaigns/{cid}/duplicate").json["id"]
c.put(f"/api/campaigns/{cid3}", json={"body_text": "later"})
past = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat()
assert c.post(f"/api/campaigns/{cid3}/schedule", json={"scheduled_at": past}).status_code == 400
fut = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=2)).isoformat()
assert c.post(f"/api/campaigns/{cid3}/schedule", json={"scheduled_at": fut}).status_code == 200
from app.sender import scheduler_loop, manager
import threading; threading.Thread(target=scheduler_loop, daemon=True).start()
time.sleep(15)
print("scheduled:", c.get(f"/api/campaigns/{cid3}").json["status"])
assert c.get(f"/api/campaigns/{cid3}").json["status"] == "completed"
assert c.get(f"/api/campaigns/{cid}/export.csv").data.startswith(b"phone,name")
assert b"WhatsApp Campaigns" in c.get("/").data
print("ALL TESTS PASSED")
