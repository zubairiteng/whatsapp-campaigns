import os
import tempfile
import hmac
import secrets
os.environ["WACAMP_DATA_DIR"] = tempfile.mkdtemp()
os.environ["CLIENT_PASSWORD"] = secrets.token_urlsafe(32)
from hosted import hosted_app, db

client = hosted_app().test_client()
auth = ("client", os.environ["CLIENT_PASSWORD"])
for path in ["/", "/api/settings", "/api/qr/status", "/api/campaigns"]:
    assert client.get(path).status_code == 401
    assert client.get(path, auth=auth).status_code == 200
assert client.post("/api/settings", auth=auth, json={}).status_code == 403
assert client.post("/api/settings", auth=auth, headers={"Origin":"https://localhost"},
                   json={"connection_mode":"qr"}).status_code == 200
assert client.post("/webhook", json={}).status_code == 403
db.set_settings({"app_secret":"test", "verify_token":"verify"})
assert client.get("/webhook?hub.mode=subscribe&hub.verify_token=verify&hub.challenge=321").data == b"321"
assert client.post("/webhook", json={}).status_code == 403
sig = hmac.digest(b"test", b"{}", "sha256").hex()
assert client.post("/webhook", data=b"{}", content_type="application/json",
                   headers={"X-Hub-Signature-256":"sha256="+sig}).status_code == 200
print("Hosted tests passed")
assert client.get("/healthz").data == b"ok"
assert b"Temporary test only" not in client.get("/", auth=auth).data
os.environ["TEMPORARY_DEMO"] = "1"
assert b"Temporary test only" in client.get("/", auth=auth).data
assert client.get("/api/settings").status_code == 401
