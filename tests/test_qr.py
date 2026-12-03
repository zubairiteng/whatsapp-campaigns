"""Run: python -m tests.test_qr  - tests the QR-mode engine with a fake browser (no real WhatsApp)."""
import os, tempfile, time, json
os.environ["WACAMP_DATA_DIR"] = tempfile.mkdtemp()
from app import db, sender, webwa
from app.server import create_app
from app.whatsapp_api import ApiError

log = []
class FakeQR:
    footer = "Reply STOP to opt out."
    mode = "ok"
    def upload_media(self, p): return p
    def send_text(self, to, body):
        if self.mode == "disconnect" and len(log) >= 2: raise ApiError("WEB_DISCONNECTED", "x")
        if self.mode == "unconfirmed" and len(log) >= 1: raise ApiError("WEB_UNCONFIRMED", "x")
        if self.mode == "notsent" and len(log) >= 1: raise ApiError("WEB_NOT_SENT", "x")
        if to == "923009999999": raise ApiError("NOT_ON_WA", "popup")
        log.append((to, "text", body + "\n\n" + self.footer)); return f"web:{len(log)}"
    def send_image(self, to, path, caption=""):
        log.append((to, "image", caption)); return f"web:{len(log)}"
fake = FakeQR()
sender.build_api = lambda settings=None: fake

app = create_app(); c = app.test_client()
# validation rules
assert c.post("/api/settings", json={"connection_mode": "qr", "qr_min_delay": "2"}).status_code == 400
assert c.post("/api/settings", json={"connection_mode": "qr", "qr_daily_cap": "9999"}).status_code == 400
assert c.post("/api/settings", json={"connection_mode": "qr", "qr_min_delay": "8", "qr_max_delay": "20", "qr_daily_cap": "150", "default_region": "PK"}).status_code == 200
# not connected -> refuses to start
cid = c.post("/api/campaigns", json={"name": "Shirts"}).json["id"]
c.post(f"/api/campaigns/{cid}/contacts/manual", json={"text": "923009999999\n923001111111, Ali Khan\n923002222222\n923003333333\n923004444444", "consent": True})
c.put(f"/api/campaigns/{cid}", json={"mode": "text", "body_text": "Hi {first_name}!"})
r = c.post(f"/api/campaigns/{cid}/start"); print("not connected:", r.json["error"]); assert r.status_code == 400
webwa.session.state = "connected"
# fast pacing for the test (server enforces >=5 s; engine itself just obeys settings)
db.set_settings({"qr_min_delay": "0.05", "qr_max_delay": "0.1", "qr_batch_size": "0", "qr_daily_cap": "3"})
assert c.post(f"/api/campaigns/{cid}/start").status_code == 200
for _ in range(100):
    if not c.get(f"/api/campaigns/{cid}").json["running"]: break
    time.sleep(0.2)
camp = c.get(f"/api/campaigns/{cid}").json
print("daily cap:", camp["status"], camp["stats"], camp["scheduled_at"], "|", camp["last_error"])
assert camp["status"] == "scheduled" and camp["stats"]["sent"] == 3 and camp["stats"]["failed"] == 1 and camp["stats"]["pending"] == 1
assert log[0][2].startswith("Hi Ali!") and log[0][2].endswith("Reply STOP to opt out.")
bad = c.get(f"/api/campaigns/{cid}/contacts?status=failed").json["rows"][0]; print("invalid number:", bad["error_text"])
# templates are refused in QR mode
cid2 = c.post("/api/campaigns", json={"name": "T", "mode": "template"}).json["id"]
c.post(f"/api/campaigns/{cid2}/contacts/manual", json={"text": "923005555555", "consent": True})
c.put(f"/api/campaigns/{cid2}", json={"template_name": "x"})
assert "Official API" in c.post(f"/api/campaigns/{cid2}/start").json["error"]
# disconnect mid-run pauses the campaign (does not fail every contact)
db.set_settings({"qr_daily_cap": "500"}); fake.mode = "disconnect"; log.clear()
cid3 = c.post("/api/campaigns", json={"name": "D"}).json["id"]
c.post(f"/api/campaigns/{cid3}/contacts/manual", json={"text": "923011111111\n923012222222\n923013333333\n923014444444", "consent": True})
c.put(f"/api/campaigns/{cid3}", json={"mode": "text", "body_text": "x"})
c.post(f"/api/campaigns/{cid3}/start")
for _ in range(100):
    if not c.get(f"/api/campaigns/{cid3}").json["running"]: break
    time.sleep(0.2)
camp = c.get(f"/api/campaigns/{cid3}").json; print("disconnect:", camp["status"], camp["stats"]); assert camp["status"] == "paused" and camp["stats"]["failed"] == 0 and camp["stats"]["pending"] >= 1
# no tick / not sent: the campaign STOPS instead of moving on
def run_mode(mode):
    fake.mode = mode; log.clear()
    cid = c.post("/api/campaigns", json={"name": mode}).json["id"]
    c.post(f"/api/campaigns/{cid}/contacts/manual", json={"text": "923021111111\n923022222222\n923023333333", "consent": True})
    c.put(f"/api/campaigns/{cid}", json={"mode": "text", "body_text": "x"}); c.post(f"/api/campaigns/{cid}/start")
    for _ in range(100):
        if not c.get(f"/api/campaigns/{cid}").json["running"]: break
        time.sleep(0.2)
    return c.get(f"/api/campaigns/{cid}").json
camp = run_mode("unconfirmed"); print("no tick:", camp["status"], camp["stats"]); assert camp["status"] == "paused" and camp["stats"]["sent"] == 1 and camp["stats"]["failed"] == 1 and camp["stats"]["pending"] == 1
camp = run_mode("notsent"); print("not sent:", camp["status"], camp["stats"]); assert camp["status"] == "paused" and camp["stats"]["sent"] == 1 and camp["stats"]["failed"] == 0 and camp["stats"]["pending"] == 2
# pacer timing
import threading
p = sender.Pacer(threading.Event(), 0.2, 0.2, 0, 0); t = time.time(); p.wait(); p.wait(); p.wait(); assert 0.35 < time.time() - t < 0.8
print("QR TESTS PASSED")
