"""python -m tests.test_voice  - AI voice writer with a fake Gemini."""
import json, os, tempfile
os.environ["WACAMP_DATA_DIR"] = tempfile.mkdtemp()
from app import ai
from app.server import create_app

class R:
    def __init__(self, status=200, text=None): self.status_code, self._t = status, text; self.text = text or ""
    def json(self): return {"candidates": [{"content": {"parts": [{"text": self._t}]}}]}
calls = []
def fake_post(url, headers=None, json=None, timeout=0):
    calls.append((url, json))
    if "gemini-3.1-flash-lite" in url: return R(404, "model not found")                 # falls back to the next model
    parts = json["contents"][0]["parts"]
    assert parts[1]["inline_data"]["mime_type"] == "audio/wav" and parts[1]["inline_data"]["data"] == "QUJD"
    assert headers["x-goog-api-key"] == "KEY"
    return R(200, '{"transcript": "tell students admissions are open", "text": "Hi {first_name}, admissions are open! \\ud83c\\udf93"}')
ai.requests.post = fake_post
c = create_app().test_client()
assert c.post("/api/ai/voice", json={"audio": "QUJD"}).json["error"].startswith("Add your free Gemini")   # no key yet
assert c.get("/api/settings").json["has_ai_key"] is False
c.post("/api/settings", json={"ai_key": "KEY", "ai_about": "A university in Gujranwala"})
assert c.get("/api/settings").json["has_ai_key"] is True and "ai_key" not in c.get("/api/settings").json
r = c.post("/api/ai/voice", json={"audio": "QUJD", "kind": "caption"}).json; print(r)
assert r["text"].startswith("Hi {first_name}") and "admissions" in r["transcript"]
assert "University in Gujranwala".lower() in json.dumps(calls[-1][1]).lower() and "caption" in json.dumps(calls[-1][1])
assert len(calls) == 2 and "gemini-3-flash-preview" in calls[-1][0]
# silence -> friendly error; rate limit; bad key
ai.requests.post = lambda *a, **k: R(200, '{"transcript": "", "text": ""}'); assert "could not hear" in c.post("/api/ai/voice", json={"audio": "QUJD"}).json["error"]
ai.requests.post = lambda *a, **k: R(429, "x"); assert "limit" in c.post("/api/ai/voice", json={"audio": "QUJD"}).json["error"]
ai.requests.post = lambda *a, **k: R(403, "x"); assert "rejected" in c.post("/api/ai/voice", json={"audio": "QUJD"}).json["error"]
assert c.post("/api/ai/voice", json={}).status_code == 400
print("VOICE TESTS PASSED")
