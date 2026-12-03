import csv
import datetime as dt
import hashlib
import hmac
import io
import json
import os
import uuid

from flask import Flask, Response, jsonify, request, send_file

from . import db
from .config import BRAND, MAX_IMAGE_BYTES, MEDIA_DIR, resource_path
from .contacts import insert_contacts, normalize_phone, parse_manual, parse_rows, read_table
from . import webwa
from . import ai
from .sender import activity_text, build_api, manager, send_to_contact
from .whatsapp_api import ApiError

OPTOUT_WORDS = {"STOP", "UNSUBSCRIBE", "CANCEL", "END", "QUIT", "OPT OUT", "OPTOUT", "STOP ALL",
                "STOP PROMOTIONS", "STOP PROMOTIONAL MESSAGES"}
EDITABLE = ["name", "mode", "body_text", "caption", "template_name", "template_language",
            "template_header"]
PREV = {"sent": ("pending",), "delivered": ("pending", "sent"), "read": ("pending", "sent", "delivered")}


def create_app():
    app = Flask(__name__, static_folder=None, template_folder=str(resource_path("app/templates")))
    app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024
    db.init()

    # ------------------------------------------------------------ helpers
    def err(msg, code=400):
        return jsonify({"error": msg}), code

    def campaign_or_404(cid):
        with db.conn() as c:
            r = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
        return dict(r) if r else None

    def stats(cid):
        with db.conn() as c:
            rows = c.execute("SELECT status, COUNT(*) n FROM contacts WHERE campaign_id=? GROUP BY status", (cid,)).fetchall()
        s = {"pending": 0, "sent": 0, "delivered": 0, "read": 0, "failed": 0, "skipped": 0}
        for r in rows:
            s[r["status"]] = r["n"]
        s["total"] = sum(s.values())
        return s

    def public(camp):
        camp = dict(camp)
        camp["template_vars"] = json.loads(camp.get("template_vars") or "[]")
        camp["has_image"] = bool(camp.get("image_path") and os.path.exists(camp["image_path"]))
        camp.pop("image_path", None)
        camp["stats"] = stats(camp["id"])
        camp["running"] = manager.is_running(camp["id"])
        camp["activity"] = activity_text(camp["id"]) if camp["running"] else ""
        return camp

    def validate_ready(camp):
        s = stats(camp["id"])
        if s["pending"] == 0:
            return "There are no pending contacts. Add contacts or use 'Retry failed'."
        m = camp["mode"]
        if m == "text" and not camp["body_text"].strip():
            return "Write the message text first."
        if m == "image" and not (camp["image_path"] and os.path.exists(camp["image_path"])):
            return "Upload an image first."
        if m == "template":
            if not camp["template_name"]:
                return "Choose an approved template first."
            if camp["template_header"] == "image" and not (camp["image_path"] and os.path.exists(camp["image_path"])):
                return "This template has an image header. Upload an image first."
        st = db.get_settings()
        if st["connection_mode"] == "qr":
            if m == "template":
                return "Templates only work with the Official API. Choose Text or Image."
            if webwa.session.state != "connected":
                return "WhatsApp is not connected. Open Settings, click 'Open WhatsApp' and scan the QR code."
        elif not st["access_token"] or not st["phone_number_id"]:
            return "Connect your WhatsApp Business account in Settings first."
        return None

    # ------------------------------------------------------------ pages
    @app.get("/")
    def index():
        html = resource_path("app/templates/index.html").read_text(encoding="utf-8")
        for key, val in (("__BRAND_NAME__", BRAND["name"]), ("__BRAND_EMAIL__", BRAND["email"]),
                         ("__BRAND_PHONE__", BRAND["phone_display"]), ("__BRAND_TEL__", BRAND["phone_tel"])):
            html = html.replace(key, val)
        return Response(html, mimetype="text/html")

    @app.get("/logo.png")
    @app.get("/favicon.ico")
    def logo():
        return send_file(resource_path("app/assets/logo.png"), mimetype="image/png", max_age=86400)

    # ------------------------------------------------------------ settings
    @app.get("/api/settings")
    def get_settings():
        s = db.get_settings()
        token = s.get("access_token", "")
        return jsonify({
            "has_token": bool(token), "token_hint": ("••••" + token[-4:]) if token else "",
            "phone_number_id": s["phone_number_id"], "waba_id": s["waba_id"],
            "api_version": s["api_version"], "default_region": s["default_region"],
            "rate_per_second": s["rate_per_second"], "verify_token": s["verify_token"],
            "has_app_secret": bool(s["app_secret"]),
            "connection_mode": s["connection_mode"], "qr_min_delay": s["qr_min_delay"],
            "qr_max_delay": s["qr_max_delay"], "qr_daily_cap": s["qr_daily_cap"],
            "qr_batch_size": s["qr_batch_size"], "qr_batch_pause_min": s["qr_batch_pause_min"],
            "qr_footer": s["qr_footer"], "qr_use_search": s["qr_use_search"],
            "has_ai_key": bool(s["ai_key"]), "ai_model": s["ai_model"], "ai_about": s["ai_about"],
        })

    @app.post("/api/settings")
    def save_settings():
        d = request.get_json(force=True)
        upd = {}
        for k in ("phone_number_id", "waba_id", "api_version", "default_region", "rate_per_second",
                  "connection_mode", "qr_min_delay", "qr_max_delay", "qr_daily_cap", "qr_batch_size",
                  "qr_batch_pause_min", "qr_use_search", "ai_model", "ai_about"):
            if k in d:
                upd[k] = str(d[k]).strip()
        if "qr_footer" in d:
            upd["qr_footer"] = str(d["qr_footer"]).strip()
        for k in ("access_token", "app_secret", "ai_key"):
            if d.get(k):  # blank = keep existing
                upd[k] = d[k].strip()
        try:
            if "rate_per_second" in upd and not (0.1 <= float(upd["rate_per_second"]) <= 1000):
                return err("Messages per second must be between 0.1 and 1000.")
            if upd.get("connection_mode", "api") not in ("api", "qr"):
                return err("Unknown connection mode.")
            cur = db.get_settings()
            mn = float(upd.get("qr_min_delay", cur["qr_min_delay"]))
            mx = float(upd.get("qr_max_delay", cur["qr_max_delay"]))
            cap = int(float(upd.get("qr_daily_cap", cur["qr_daily_cap"])))
            if mn < 5:
                return err("For account safety the minimum delay between messages is 5 seconds.")
            if mx < mn:
                return err("Maximum delay must be at least the minimum delay.")
            if not (1 <= cap <= 500):
                return err("QR mode daily limit must be between 1 and 500 messages (a higher volume gets accounts banned).")
            upd["qr_daily_cap"] = str(cap)
        except ValueError:
            return err("Please enter numbers in the speed/limit fields.")
        db.set_settings(upd)
        return jsonify({"ok": True})

    # ---- AI voice writer ----
    @app.post("/api/ai/voice")
    def ai_voice():
        d = request.get_json(force=True)
        if not d.get("audio"):
            return err("No audio received. Allow the microphone and try again.")
        try:
            r = ai.voice_to_text(db.get_settings(), d["audio"], "caption" if d.get("kind") == "caption" else "message")
        except ai.AIError as e:
            return err(str(e))
        if not r["text"]:
            return err("I could not hear any clear speech. Try again, closer to the microphone.")
        return jsonify(r)

    @app.post("/api/ai/test")
    def ai_test():
        try:
            ai.ping(db.get_settings())
        except ai.AIError as e:
            return err(str(e))
        return jsonify({"ok": True})

    # ---- QR mode (WhatsApp Web) ----
    @app.post("/api/qr/open")
    def qr_open():
        try:
            webwa.session.call(webwa.session.open, timeout=120)
        except ApiError as e:
            return err(e.friendly)
        return jsonify({"state": webwa.session.state})

    @app.get("/api/qr/status")
    def qr_status():
        return jsonify({"state": webwa.session.state, "qr": webwa.session.qr_png, "busy": webwa.session.busy})

    @app.post("/api/qr/close")
    def qr_close():
        try:
            webwa.session.call(webwa.session.close, timeout=30)
        except ApiError as e:
            return err(e.friendly)
        return jsonify({"ok": True})

    @app.post("/api/settings/test")
    def test_connection():
        try:
            info = build_api().phone_info()
            return jsonify({"ok": True, "info": info})
        except ApiError as e:
            return err(f"{e.friendly} [code {e.code}]", 400)

    @app.get("/api/templates")
    def templates():
        try:
            items = build_api().list_templates()
        except ApiError as e:
            return err(f"{e.friendly} [code {e.code}]")
        out = []
        for t in items:
            comps = t.get("components", [])
            body = next((c for c in comps if c["type"] == "BODY"), {})
            header = next((c for c in comps if c["type"] == "HEADER"), {})
            import re
            nvars = len(set(re.findall(r"\{\{(\d+)\}\}", body.get("text", ""))))
            out.append({"name": t["name"], "language": t["language"], "status": t.get("status"),
                        "category": t.get("category"), "body": body.get("text", ""), "vars": nvars,
                        "header": (header.get("format") or "NONE").lower()})
        return jsonify(out)

    # ------------------------------------------------------------ campaigns
    @app.get("/api/campaigns")
    def list_campaigns():
        with db.conn() as c:
            rows = c.execute("SELECT * FROM campaigns ORDER BY id DESC").fetchall()
        return jsonify([public(r) for r in rows])

    @app.post("/api/campaigns")
    def create_campaign():
        d = request.get_json(force=True)
        name = (d.get("name") or "").strip()
        if not name:
            return err("Give the campaign a name.")
        now = db.utcnow()
        with db.conn() as c:
            cur = c.execute("INSERT INTO campaigns(name,mode,created_at,updated_at) VALUES(?,?,?,?)",
                            (name, d.get("mode", "text"), now, now))
            cid = cur.lastrowid
        return jsonify(public(campaign_or_404(cid)))

    @app.get("/api/campaigns/<int:cid>")
    def get_campaign(cid):
        camp = campaign_or_404(cid)
        return jsonify(public(camp)) if camp else err("Campaign not found", 404)

    @app.put("/api/campaigns/<int:cid>")
    def update_campaign(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        if camp["status"] == "running":
            return err("Pause the campaign before editing it.")
        d = request.get_json(force=True)
        sets, vals = [], []
        for k in EDITABLE:
            if k in d:
                sets.append(f"{k}=?")
                vals.append((d[k] or "").strip() if isinstance(d[k], str) else d[k])
        if "template_vars" in d:
            sets.append("template_vars=?")
            vals.append(json.dumps([str(x).strip() for x in d["template_vars"] if str(x).strip()]))
        if "name" in d and not str(d["name"]).strip():
            return err("The campaign needs a name.")
        sets.append("updated_at=?")
        vals.append(db.utcnow())
        with db.conn() as c:
            c.execute(f"UPDATE campaigns SET {', '.join(sets)} WHERE id=?", (*vals, cid))
        return jsonify(public(campaign_or_404(cid)))

    @app.delete("/api/campaigns/<int:cid>")
    def delete_campaign(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        if camp["status"] == "running":
            return err("Pause the campaign before deleting it.")
        with db.conn() as c:
            c.execute("DELETE FROM campaigns WHERE id=?", (cid,))
        if camp["image_path"] and os.path.exists(camp["image_path"]):
            os.remove(camp["image_path"])
        return jsonify({"ok": True})

    @app.post("/api/campaigns/<int:cid>/duplicate")
    def duplicate(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        now = db.utcnow()
        with db.conn() as c:
            cur = c.execute(
                "INSERT INTO campaigns(name,mode,body_text,caption,image_path,template_name,template_language,template_vars,template_header,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (camp["name"] + " (copy)", camp["mode"], camp["body_text"], camp["caption"], "",
                 camp["template_name"], camp["template_language"], camp["template_vars"], camp["template_header"], now, now))
            new = cur.lastrowid
            c.execute("INSERT INTO contacts(campaign_id,phone,name,fields,status,updated_at) "
                      "SELECT ?,phone,name,fields,CASE WHEN error_code='OPTED_OUT' THEN 'skipped' ELSE 'pending' END,? FROM contacts WHERE campaign_id=?",
                      (new, now, cid))
        if camp["image_path"] and os.path.exists(camp["image_path"]):
            dest = MEDIA_DIR / f"{new}_{uuid.uuid4().hex[:8]}{os.path.splitext(camp['image_path'])[1]}"
            dest.write_bytes(open(camp["image_path"], "rb").read())
            with db.conn() as c:
                c.execute("UPDATE campaigns SET image_path=? WHERE id=?", (str(dest), new))
        return jsonify(public(campaign_or_404(new)))

    # ------------------------------------------------------------ image
    @app.post("/api/campaigns/<int:cid>/image")
    def upload_image(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        f = request.files.get("file")
        if not f:
            return err("Choose an image file.")
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in (".jpg", ".jpeg", ".png"):
            return err("WhatsApp supports JPG and PNG images only.")
        data = f.read()
        if len(data) > MAX_IMAGE_BYTES:
            return err("Image is larger than 5 MB (WhatsApp limit). Compress it and try again.")
        dest = MEDIA_DIR / f"{cid}_{uuid.uuid4().hex[:8]}{ext}"
        dest.write_bytes(data)
        if camp["image_path"] and os.path.exists(camp["image_path"]):
            os.remove(camp["image_path"])
        with db.conn() as c:
            c.execute("UPDATE campaigns SET image_path=?, updated_at=? WHERE id=?", (str(dest), db.utcnow(), cid))
        return jsonify(public(campaign_or_404(cid)))

    @app.get("/api/campaigns/<int:cid>/image")
    def get_image(cid):
        camp = campaign_or_404(cid)
        if not camp or not camp["image_path"] or not os.path.exists(camp["image_path"]):
            return err("No image", 404)
        return send_file(camp["image_path"])

    @app.delete("/api/campaigns/<int:cid>/image")
    def delete_image(cid):
        camp = campaign_or_404(cid)
        if camp and camp["image_path"] and os.path.exists(camp["image_path"]):
            os.remove(camp["image_path"])
        with db.conn() as c:
            c.execute("UPDATE campaigns SET image_path='' WHERE id=?", (cid,))
        return jsonify(public(campaign_or_404(cid)))

    # ------------------------------------------------------------ contacts
    def _add(cid, contacts, invalid, dupes):
        with db.conn() as c:
            added, existing, optout = insert_contacts(c, cid, contacts)
        return jsonify({"added": added, "already_in_campaign": existing, "duplicates_in_file": dupes,
                        "invalid": len(invalid), "invalid_samples": invalid[:10], "opted_out": optout,
                        "stats": stats(cid)})

    @app.post("/api/campaigns/<int:cid>/contacts/upload")
    def upload_contacts(cid):
        if not campaign_or_404(cid):
            return err("Campaign not found", 404)
        if request.form.get("consent") != "true":
            return err("Please confirm that these contacts have opted in to receive your messages.")
        f = request.files.get("file")
        if not f:
            return err("Choose a CSV, XLS or XLSX file.")
        try:
            rows = read_table(f.filename, f.read())
        except ValueError as e:
            return err(str(e))
        except Exception as e:
            return err(f"Could not read the file: {e}")
        contacts, invalid, dupes = parse_rows(rows, db.get_settings()["default_region"])
        if not contacts:
            return err("No valid phone numbers found. Include country codes (e.g. 9230...) or set a default country in Settings.")
        return _add(cid, contacts, invalid, dupes)

    @app.post("/api/campaigns/<int:cid>/contacts/manual")
    def manual_contacts(cid):
        if not campaign_or_404(cid):
            return err("Campaign not found", 404)
        d = request.get_json(force=True)
        if not d.get("consent"):
            return err("Please confirm that these contacts have opted in to receive your messages.")
        contacts, invalid, dupes = parse_manual(d.get("text", ""), db.get_settings()["default_region"])
        if not contacts:
            return err("No valid phone numbers found. Include country codes (e.g. 9230...) or set a default country in Settings.")
        return _add(cid, contacts, invalid, dupes)

    @app.get("/api/campaigns/<int:cid>/contacts")
    def list_contacts(cid):
        status = request.args.get("status", "")
        q = request.args.get("q", "").strip()
        page = max(1, int(request.args.get("page", 1)))
        size = 50
        where, args = ["campaign_id=?"], [cid]
        if status:
            where.append("status=?")
            args.append(status)
        if q:
            where.append("(phone LIKE ? OR name LIKE ?)")
            args += [f"%{q}%", f"%{q}%"]
        with db.conn() as c:
            total = c.execute(f"SELECT COUNT(*) FROM contacts WHERE {' AND '.join(where)}", args).fetchone()[0]
            rows = c.execute(
                f"SELECT phone,name,status,error_code,error_text,sent_at,updated_at FROM contacts WHERE {' AND '.join(where)} ORDER BY id LIMIT ? OFFSET ?",
                (*args, size, (page - 1) * size)).fetchall()
        return jsonify({"total": total, "page": page, "pages": max(1, -(-total // size)), "rows": [dict(r) for r in rows]})

    @app.delete("/api/campaigns/<int:cid>/contacts")
    def clear_contacts(cid):
        camp = campaign_or_404(cid)
        if camp and camp["status"] == "running":
            return err("Pause the campaign first.")
        with db.conn() as c:
            c.execute("DELETE FROM contacts WHERE campaign_id=?", (cid,))
        return jsonify({"ok": True})

    @app.get("/api/campaigns/<int:cid>/export.csv")
    def export(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["phone", "name", "status", "error_code", "error", "sent_at_utc", "last_update_utc"])
        with db.conn() as c:
            for r in c.execute("SELECT phone,name,status,error_code,error_text,sent_at,updated_at FROM contacts WHERE campaign_id=? ORDER BY id", (cid,)):
                w.writerow(list(r))
        fname = "".join(ch if ch.isalnum() else "_" for ch in camp["name"]) + "_report.csv"
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={fname}"})

    # ------------------------------------------------------------ run control
    @app.post("/api/campaigns/<int:cid>/start")
    def start(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        if manager.is_running(cid):
            return err("Already running.")
        problem = validate_ready(camp)
        if problem:
            return err(problem)
        manager.start(cid)
        return jsonify(public(campaign_or_404(cid)))

    @app.post("/api/campaigns/<int:cid>/schedule")
    def schedule(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        problem = validate_ready(camp)
        if problem:
            return err(problem)
        try:
            when = dt.datetime.fromisoformat(request.get_json(force=True)["scheduled_at"].replace("Z", "+00:00"))
        except Exception:
            return err("Pick a valid date and time.")
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        when = when.astimezone(dt.timezone.utc)
        if when <= dt.datetime.now(dt.timezone.utc):
            return err("The scheduled time must be in the future.")
        with db.conn() as c:
            c.execute("UPDATE campaigns SET status='scheduled', scheduled_at=?, last_error='' WHERE id=?",
                      (when.isoformat(timespec="seconds"), cid))
        return jsonify(public(campaign_or_404(cid)))

    @app.post("/api/campaigns/<int:cid>/pause")
    def pause(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        if camp["status"] == "scheduled":
            with db.conn() as c:
                c.execute("UPDATE campaigns SET status='draft', scheduled_at=NULL WHERE id=?", (cid,))
        else:
            manager.pause(cid)
        return jsonify(public(campaign_or_404(cid)))

    @app.post("/api/campaigns/<int:cid>/retry-failed")
    def retry_failed(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        if manager.is_running(cid):
            return err("Pause the campaign first.")
        with db.conn() as c:
            c.execute("UPDATE contacts SET status='pending',error_code=NULL,error_text=NULL WHERE campaign_id=? AND status='failed'", (cid,))
        return jsonify(public(campaign_or_404(cid)))

    @app.post("/api/campaigns/<int:cid>/test")
    def test_send(cid):
        camp = campaign_or_404(cid)
        if not camp:
            return err("Campaign not found", 404)
        phone = normalize_phone(request.get_json(force=True).get("phone", ""), db.get_settings()["default_region"])
        if not phone:
            return err("Enter a valid number with country code.")
        try:
            api = build_api()
            media_id = api.upload_media(camp["image_path"]) if camp["image_path"] and os.path.exists(camp["image_path"]) else None
            fake = {"phone": phone, "name": "Test", "fields": json.dumps({"name": "Test"})}
            send_to_contact(api, camp, fake, media_id)
        except ApiError as e:
            return err(f"{e.friendly} [code {e.code}]")
        return jsonify({"ok": True})

    # ------------------------------------------------------------ opt-outs
    @app.get("/api/optouts")
    def optouts():
        with db.conn() as c:
            rows = c.execute("SELECT phone,reason,created_at FROM optouts ORDER BY created_at DESC").fetchall()
        return jsonify([dict(r) for r in rows])

    @app.post("/api/optouts")
    def add_optouts():
        text = request.get_json(force=True).get("text", "")
        contacts, _, _ = parse_manual(text, db.get_settings()["default_region"])
        with db.conn() as c:
            for ct in contacts:
                c.execute("INSERT OR IGNORE INTO optouts VALUES(?,?,?)", (ct["phone"], "added manually", db.utcnow()))
                c.execute("UPDATE contacts SET status='skipped',error_code='OPTED_OUT',error_text='Contact has opted out of messages' WHERE phone=? AND status='pending'", (ct["phone"],))
        return jsonify({"added": len(contacts)})

    @app.delete("/api/optouts/<phone>")
    def remove_optout(phone):
        with db.conn() as c:
            c.execute("DELETE FROM optouts WHERE phone=?", (phone,))
        return jsonify({"ok": True})

    # ------------------------------------------------------------ webhook (delivery status + STOP replies)
    @app.get("/webhook")
    def webhook_verify():
        if request.args.get("hub.mode") == "subscribe" and \
                request.args.get("hub.verify_token") == db.get_settings()["verify_token"]:
            return Response(request.args.get("hub.challenge", ""), mimetype="text/plain")
        return Response("Forbidden", status=403)

    @app.post("/webhook")
    def webhook_receive():
        secret = db.get_settings().get("app_secret", "")
        if secret:
            sig = request.headers.get("X-Hub-Signature-256", "")
            expected = "sha256=" + hmac.new(secret.encode(), request.get_data(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected):
                return Response("Bad signature", status=403)
        payload = request.get_json(silent=True) or {}
        now = db.utcnow()
        with db.conn() as c:
            for entry in payload.get("entry", []):
                for change in entry.get("changes", []):
                    value = change.get("value", {})
                    for st in value.get("statuses", []):
                        mid, status = st.get("id"), st.get("status")
                        if status in PREV:
                            marks = ",".join("?" * len(PREV[status]))
                            c.execute(f"UPDATE contacts SET status=?, updated_at=? WHERE wa_message_id=? AND status IN ({marks})",
                                      (status, now, mid, *PREV[status]))
                        elif status == "failed":
                            e = (st.get("errors") or [{}])[0]
                            code = str(e.get("code", ""))
                            from .whatsapp_api import FRIENDLY
                            text = FRIENDLY.get(code) or (e.get("error_data") or {}).get("details") or e.get("title") or "Delivery failed"
                            c.execute("UPDATE contacts SET status='failed', error_code=?, error_text=?, updated_at=? "
                                      "WHERE wa_message_id=? AND status IN ('pending','sent')", (code, text, now, mid))
                    for msg in value.get("messages", []):
                        text = ""
                        if msg.get("type") == "text":
                            text = msg["text"].get("body", "")
                        elif msg.get("type") == "button":
                            text = msg["button"].get("text", "")
                        elif msg.get("type") == "interactive":
                            text = (msg["interactive"].get("button_reply") or {}).get("title", "")
                        if text.strip().upper().rstrip(".!") in OPTOUT_WORDS:
                            phone = msg.get("from", "")
                            c.execute("INSERT OR IGNORE INTO optouts VALUES(?,?,?)", (phone, f"replied '{text.strip()[:30]}'", now))
                            c.execute("UPDATE contacts SET status='skipped',error_code='OPTED_OUT',error_text='Contact has opted out of messages' WHERE phone=? AND status='pending'", (phone,))
        return jsonify({"ok": True})

    return app
