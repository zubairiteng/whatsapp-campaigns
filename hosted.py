"""Single-client service behind a dedicated HTTPS reverse proxy."""
import os
import hmac
from flask import request, Response
from waitress import serve
from app.server import create_app
from app.sender import start_scheduler
from app import db


def hosted_app():
    password = os.environ["CLIENT_PASSWORD"].encode()
    if len(password) < 20:
        raise ValueError("Set a random CLIENT_PASSWORD of at least 20 bytes")
    app = create_app()

    @app.get("/healthz")
    def health():
        with db.conn() as conn:
            conn.execute("SELECT 1 FROM settings LIMIT 1").fetchone()
        return Response("ok", mimetype="text/plain")

    @app.before_request
    def protect():
        if request.endpoint == "health":
            return
        if request.endpoint == "webhook_verify":
            if not db.get_settings().get("verify_token"):
                return Response(status=403)
            return
        if request.endpoint == "webhook_receive":
            if not db.get_settings().get("app_secret"):
                return Response(status=403)
            return
        auth = request.authorization
        if not (auth and auth.type == "basic" and auth.username == "client"
                and hmac.compare_digest((auth.password or "").encode(), password)):
            return Response(status=401, headers={"WWW-Authenticate": 'Basic realm="Campaigns"'})
        if request.method not in ("GET", "HEAD") and request.headers.get("Origin") != "https://" + request.host:
            return Response(status=403)

    @app.after_request
    def private(response):
        if (os.getenv("TEMPORARY_DEMO") == "1" and request.endpoint == "index"
                and response.status_code == 200):
            notice = ('<body><aside role="status" style="padding:12px;background:#fff1c2;color:#432">'
                      'Temporary test only. Use test accounts and sample contacts. '
                      'After 15 minutes idle or a restart, data and linked sessions may be lost. '
                      'Scheduled sends and opt-outs may not persist.</aside>')
            response.set_data(response.get_data(as_text=True).replace("<body>", notice, 1))
        response.headers.update({"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                 "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
        return response

    return app


if __name__ == "__main__":
    application = hosted_app()
    start_scheduler()
    serve(application, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
