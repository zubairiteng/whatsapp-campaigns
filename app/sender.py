"""Campaign execution engine + scheduler (runs inside the app, in background threads)."""
import datetime as dt
import json
import logging
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import db
from .whatsapp_api import ApiError, WhatsAppAPI

log = logging.getLogger("sender")


def build_api(settings=None):
    s = settings or db.get_settings()
    if s.get("connection_mode") == "qr":
        from .webwa import QRAdapter
        return QRAdapter(s)
    if not s.get("access_token") or not s.get("phone_number_id"):
        raise ApiError("CONFIG", "Connect your WhatsApp Business account in Settings first.")
    return WhatsAppAPI(s["access_token"], s["phone_number_id"], s.get("waba_id", ""), s.get("api_version") or "v23.0")


def render(text: str, contact: dict) -> str:
    values = {"phone": contact["phone"], "name": contact.get("name", "")}
    values.update({k: v for k, v in json.loads(contact.get("fields") or "{}").items()})
    values["first_name"] = (values.get("name") or "").split(" ")[0]
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1).lower(), "")), text).strip()


def clean_param(v: str) -> str:
    return re.sub(r"\s+", " ", str(v)).strip()


class RateLimiter:
    def __init__(self, per_second: float):
        self.interval = 1.0 / max(per_second, 0.1)
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.interval
        if t > now:
            time.sleep(t - now)

    def backoff(self, seconds):
        with self.lock:
            self.next = max(self.next, time.monotonic() + seconds)


ACTIVITY = {}      # campaign id -> short text shown live in the app


def activity_text(cid):
    text = ACTIVITY.get(cid, "")
    try:
        from .webwa import session
        if session.busy and session.step:
            text = f"{text} - {session.step}" if text else session.step
    except Exception:
        pass
    return text


class Pacer:
    """QR mode: random human-like gap between messages + a rest after every batch."""

    def __init__(self, stop, min_d, max_d, batch, batch_pause_min, cid=None):
        self.stop, self.min_d, self.max_d = stop, float(min_d), max(float(max_d), float(min_d))
        self.batch, self.batch_pause = int(batch), float(batch_pause_min) * 60
        self.count, self.first, self.cid = 0, True, cid

    def _sleep(self, seconds, label="Next message in"):
        end = time.monotonic() + seconds
        while not self.stop.is_set() and time.monotonic() < end:
            if self.cid is not None:
                left = int(end - time.monotonic()) + 1
                ACTIVITY[self.cid] = f"{label} {left // 60}:{left % 60:02d}" if left >= 60 else f"{label} {left}s"
            time.sleep(min(0.5, max(0.0, end - time.monotonic())))

    def wait(self):
        if self.first:
            self.first = False
            return
        self.count += 1
        if self.batch and self.count % self.batch == 0:
            self._sleep(self.batch_pause, "Resting between batches, continuing in")
        self._sleep(random.uniform(self.min_d, self.max_d))

    def backoff(self, seconds):
        self._sleep(seconds)


def sent_last_24h():
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)).isoformat(timespec="seconds")
    with db.conn() as c:
        r = c.execute("SELECT COUNT(*) n, MIN(sent_at) m FROM contacts WHERE sent_at>=?", (since,)).fetchone()
    return r["n"], r["m"]


def send_to_contact(api, camp, contact, media_id):
    """Send one message according to the campaign type. Returns WhatsApp message id."""
    mode = camp["mode"]
    if mode == "text":
        return api.send_text(contact["phone"], render(camp["body_text"], contact))
    if mode == "image":
        return api.send_image(contact["phone"], media_id, render(camp["caption"], contact))
    if mode == "template":
        params = []
        values = {**json.loads(contact.get("fields") or "{}"), "name": contact.get("name", ""),
                  "first_name": (contact.get("name") or "").split(" ")[0]}
        for key in json.loads(camp["template_vars"] or "[]"):
            v = clean_param(values.get(key.lower(), ""))
            if not v:
                raise ApiError("LOCAL", f"Missing value for template variable '{key}'")
            params.append(v)
        header = media_id if camp["template_header"] == "image" else None
        return api.send_template(contact["phone"], camp["template_name"], camp["template_language"], params, header)
    raise ApiError("LOCAL", f"Unknown campaign type {mode}")


class Manager:
    def __init__(self):
        self.lock = threading.Lock()
        self.stops = {}      # campaign id -> Event
        self.threads = {}

    def is_running(self, cid):
        t = self.threads.get(cid)
        return bool(t and t.is_alive())

    def start(self, cid):
        with self.lock:
            if self.is_running(cid):
                return False
            ev = threading.Event()
            self.stops[cid] = ev
            with db.conn() as c:
                c.execute("UPDATE campaigns SET status='running', last_error='', started_at=COALESCE(started_at,?), finished_at=NULL WHERE id=?",
                          (db.utcnow(), cid))
            t = threading.Thread(target=self._run, args=(cid, ev), daemon=True, name=f"campaign-{cid}")
            self.threads[cid] = t
            t.start()
            return True

    def pause(self, cid):
        ev = self.stops.get(cid)
        if ev:
            ev.set()

    # ---------------------------------------------------------------
    def _finish(self, cid, status, error=""):
        ACTIVITY.pop(cid, None)
        with db.conn() as c:
            c.execute("UPDATE campaigns SET status=?, last_error=?, finished_at=? WHERE id=?",
                      (status, error, db.utcnow() if status == "completed" else None, cid))

    def _run(self, cid, stop):
        try:
            with db.conn() as c:
                camp = dict(c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone())
            settings = db.get_settings()
            api = build_api(settings)
            media_id = None
            if camp["mode"] == "image" or (camp["mode"] == "template" and camp["template_header"] == "image"):
                media_id = api.upload_media(camp["image_path"])
            qr = settings.get("connection_mode") == "qr"
            fatal, capped, streak = {}, {}, [0]
            if qr:
                cap = int(float(settings.get("qr_daily_cap") or 150))
                limiter = Pacer(stop, settings.get("qr_min_delay") or 8, settings.get("qr_max_delay") or 20,
                                settings.get("qr_batch_size") or 30, settings.get("qr_batch_pause_min") or 5, cid)
                workers = 1          # one browser window = one message at a time
            else:
                rate = max(0.1, float(settings.get("rate_per_second") or 10))
                limiter = RateLimiter(rate)
                workers = max(1, min(10, int(rate)))

            def task(contact):
                if stop.is_set():
                    return
                with db.conn() as c:  # honour opt-outs that arrived while the campaign was running
                    if c.execute("SELECT 1 FROM optouts WHERE phone=?", (contact["phone"],)).fetchone():
                        c.execute("UPDATE contacts SET status='skipped',error_code='OPTED_OUT',error_text='Contact has opted out of messages',updated_at=? WHERE id=?",
                                  (db.utcnow(), contact["id"]))
                        return
                for attempt in range(1, 4):
                    if stop.is_set():
                        return
                    if qr:
                        n, oldest = sent_last_24h()
                        if n >= cap:
                            capped["oldest"] = oldest
                            stop.set()
                            return
                    limiter.wait()
                    if stop.is_set():
                        return
                    ACTIVITY[cid] = f"Sending to +{contact['phone']}"
                    log.info("campaign %s: sending to %s (attempt %s)", cid, contact["phone"], attempt)
                    try:
                        mid = send_to_contact(api, camp, contact, media_id)
                        log.info("campaign %s: %s done", cid, contact["phone"])
                        with db.conn() as c:
                            c.execute("UPDATE contacts SET status='sent',wa_message_id=?,attempts=attempts+1,sent_at=?,updated_at=?,error_code=NULL,error_text=NULL WHERE id=?",
                                      (mid, db.utcnow(), db.utcnow(), contact["id"]))
                        streak[0] = 0
                        return
                    except ApiError as e:
                        if e.code == "WEB_UNCONFIRMED":      # it IS in the chat: never send it again automatically
                            with db.conn() as c:
                                c.execute("UPDATE contacts SET status='failed',error_code=?,error_text=?,attempts=attempts+1,updated_at=? WHERE id=?",
                                          (e.code, e.friendly[:500], db.utcnow(), contact["id"]))
                        if e.code == "WEB_TIMEOUT":
                            streak[0] += 1
                            if streak[0] >= 5:   # WhatsApp layout probably changed / page stuck
                                fatal["error"] = "5 chats in a row failed to open. WhatsApp Web may have changed or be stuck. Reload WhatsApp in Settings, then Resume."
                                stop.set()
                                return
                        if e.fatal:
                            fatal["error"] = f"{e.friendly} [code {e.code}]"
                            stop.set()
                            return
                        if e.retryable and attempt < 3:
                            limiter.backoff(5 * attempt * attempt)
                            continue
                        with db.conn() as c:
                            c.execute("UPDATE contacts SET status='failed',error_code=?,error_text=?,attempts=attempts+1,updated_at=? WHERE id=?",
                                      (e.code, e.friendly[:500], db.utcnow(), contact["id"]))
                        return

            with ThreadPoolExecutor(max_workers=workers) as pool:
                while not stop.is_set():
                    with db.conn() as c:
                        batch = [dict(r) for r in c.execute(
                            "SELECT * FROM contacts WHERE campaign_id=? AND status='pending' ORDER BY id LIMIT 200", (cid,))]
                    if not batch:
                        break
                    list(pool.map(task, batch))

            if fatal:
                self._finish(cid, "paused", fatal["error"])
            elif capped:
                oldest = dt.datetime.fromisoformat(capped["oldest"]) if capped.get("oldest") else dt.datetime.now(dt.timezone.utc)
                resume = (oldest + dt.timedelta(hours=24, minutes=1)).isoformat(timespec="seconds")
                with db.conn() as c:
                    c.execute("UPDATE campaigns SET status='scheduled', scheduled_at=?, last_error=? WHERE id=?",
                              (resume, f"Daily limit of {cap} messages reached. It resumes automatically when the app is open at the time shown.", cid))
            elif stop.is_set():
                self._finish(cid, "paused", "")
            else:
                self._finish(cid, "completed")
        except ApiError as e:
            self._finish(cid, "paused", f"{e.friendly} [code {e.code}]")
        except Exception as e:  # never let the thread die silently
            log.exception("Campaign %s crashed", cid)
            self._finish(cid, "paused", f"Unexpected error: {e}")


manager = Manager()


def scheduler_loop():
    """Every 10 s start campaigns whose scheduled time has arrived."""
    while True:
        try:
            with db.conn() as c:
                due = [r["id"] for r in c.execute(
                    "SELECT id FROM campaigns WHERE status='scheduled' AND scheduled_at<=?", (db.utcnow(),))]
            for cid in due:
                manager.start(cid)
        except Exception:
            log.exception("scheduler error")
        time.sleep(10)


def start_scheduler():
    threading.Thread(target=scheduler_loop, daemon=True, name="scheduler").start()
