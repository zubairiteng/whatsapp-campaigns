"""python -m tests.test_qr_multi - a campaign with SEVERAL contacts, through engine + adapter + browser thread (fake page)."""
import os, tempfile, time
os.environ["WACAMP_DATA_DIR"] = tempfile.mkdtemp()
from app import db, webwa
from app.server import create_app
from tests.test_qr_send import Page, KB, Loc
import tests.test_qr_send as base


class MultiKB(KB):
    def type(self, text, delay=0):
        if text.startswith("+") and text[1:].isdigit():                 # typed into WhatsApp's search bar
            n = text[1:]; shown = f"+{n[:2]} {n[2:5]} {n[5:]}"
            self.p.rows = [{"title": shown, "header": shown}]
            self.p.sent_to.append(n)
        else:
            self.p.composer += text


class ChatsPage(Page):
    """Long chats: the number of messages in the DOM never grows (old ones are dropped) - only the last id changes."""
    def __init__(self):
        super().__init__(); self.keyboard = MultiKB(self); self.sent_to = []


app = create_app(); c = app.test_client()
page = ChatsPage()
s = webwa.session; s._page, s._ctx, s.state = page, object(), "connected"
s.t_send, s.t_tick, s.poke_every, s.search_wait = 3, 3, 0.6, 1.0
db.set_settings({"connection_mode": "qr", "qr_min_delay": "0.1", "qr_max_delay": "0.2", "qr_batch_size": "0", "qr_daily_cap": "100", "qr_footer": ""})

cid = c.post("/api/campaigns", json={"name": "Multi"}).json["id"]
c.post(f"/api/campaigns/{cid}/contacts/manual", json={"text": "923211111111\n923222222222\n923233333333\n923244444444", "consent": True})
c.put(f"/api/campaigns/{cid}", json={"mode": "text", "body_text": "Hello friend, admissions are open"})
assert c.post(f"/api/campaigns/{cid}/start").status_code == 200
seen_activity = set()
for _ in range(200):
    d = c.get(f"/api/campaigns/{cid}").json
    if d["activity"]: seen_activity.add(d["activity"].split(" ")[0])
    if not d["running"]: break
    time.sleep(0.1)
print("result:", d["status"], d["stats"], "| live status words seen:", sorted(seen_activity))
assert d["status"] == "completed" and d["stats"]["sent"] == 4, d
assert page.out == 4 and page.sent_to == ["923211111111", "923222222222", "923233333333", "923244444444"] and page.gotos == []
print("MULTI-CONTACT TEST PASSED")
