"""Thin client for the official WhatsApp Business Cloud API (Meta Graph API)."""
import mimetypes
import os

import requests

FRIENDLY = {
    "131026": "Number is not on WhatsApp, or cannot receive this message.",
    "131047": "More than 24h since this person last replied. Free-form messages are not allowed - use an approved template.",
    "131049": "Meta limited marketing messages to this person (user engagement/ecosystem limit). Try again later.",
    "131048": "Spam rate limit hit for your number. Slow down and review message quality.",
    "131056": "Too many messages to this same number in a short time. Try later.",
    "130429": "API throughput limit reached. The app slowed down and retried.",
    "131030": "Number is not in your allowed test recipient list (test numbers only reach people you add in Meta).",
    "131021": "Recipient is the same as the sending number.",
    "131042": "Payment problem on your WhatsApp Business account. Fix billing in Meta Business Manager.",
    "131031": "Your WhatsApp Business account is locked/restricted by Meta.",
    "131037": "Display name is awaiting approval at Meta.",
    "132000": "Template variable count does not match the approved template.",
    "132001": "Template name/language not found or not approved.",
    "132005": "Translated template text is too long.",
    "132007": "Template content violates WhatsApp policy.",
    "132012": "Template variable format is invalid (check the values/header).",
    "132015": "Template is paused due to low quality.",
    "132016": "Template is disabled due to low quality.",
    "190": "Access token is invalid or expired. Update it in Settings.",
    "100": "Invalid parameter in the request (check template, media and number).",
    "131009": "Parameter value not valid.",
    "131051": "Unsupported message type.",
    "131053": "Media could not be downloaded/uploaded.",
    "NOT_ON_WA": "This number is not on WhatsApp (or the number is invalid).",
    "WEB_DISCONNECTED": "WhatsApp Web is disconnected or its window was closed. Open WhatsApp in Settings and scan the QR code again.",
    "WEB_BROWSER": "Could not start Microsoft Edge / Google Chrome. Install one of them and try again.",
    "WEB_TIMEOUT": "WhatsApp Web did not respond (chat did not open in time).",
    "WEB_UNCONFIRMED": "The message is in the chat but never got a tick (slow or no internet?). Check that chat on your phone, then press Resume. This contact is marked failed so it is not sent twice.",
    "WEB_NOT_SENT": "The message was typed but could not be sent (slow internet?). Nothing was marked as sent. Check your connection and press Resume.",
}
RETRYABLE = {"WEB_TIMEOUT", "130429", "131056", "80007", "4", "17", "613", "131000", "131016"}
# These apply to the whole account, so the campaign is paused instead of failing every contact.
FATAL = {"WEB_UNCONFIRMED", "WEB_NOT_SENT", "WEB_DISCONNECTED", "WEB_BROWSER", "190", "131031", "131042", "132015", "132016", "10", "200"}
FATAL_ONLY_FOR_TEMPLATE = {"132015", "132016", "132001", "132007"}


class ApiError(Exception):
    def __init__(self, code, message, http=0, details=""):
        self.code = str(code)
        self.http = http
        self.details = details
        self.raw_message = message
        super().__init__(self.friendly)

    @property
    def friendly(self):
        base = FRIENDLY.get(self.code)
        extra = self.details or self.raw_message
        return f"{base} ({extra})" if base and extra else (base or extra or "Unknown error")

    @property
    def retryable(self):
        return self.code in RETRYABLE or self.http >= 500 or self.code == "NETWORK"

    @property
    def fatal(self):
        return self.code in FATAL or self.code in FATAL_ONLY_FOR_TEMPLATE or self.http == 401


class WhatsAppAPI:
    def __init__(self, token, phone_number_id, waba_id="", version="v23.0"):
        self.token = token
        self.phone_id = phone_number_id
        self.waba_id = waba_id
        self.base = f"https://graph.facebook.com/{version}"
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {token}"

    # ---- low level -------------------------------------------------
    def _request(self, method, path, **kw):
        try:
            r = self.session.request(method, f"{self.base}/{path}", timeout=60, **kw)
        except requests.RequestException as e:
            raise ApiError("NETWORK", f"Network error: {e.__class__.__name__}")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or "error" in data:
            err = data.get("error", {})
            details = (err.get("error_data") or {}).get("details", "")
            raise ApiError(err.get("code", r.status_code), err.get("message", r.text[:200]), r.status_code, details)
        return data

    # ---- account ---------------------------------------------------
    def phone_info(self):
        return self._request("GET", self.phone_id,
                             params={"fields": "display_phone_number,verified_name,quality_rating,code_verification_status"})

    def list_templates(self):
        if not self.waba_id:
            raise ApiError("CONFIG", "WhatsApp Business Account ID is not set in Settings.")
        out, url_params = [], {"fields": "name,language,status,category,components", "limit": 100}
        data = self._request("GET", f"{self.waba_id}/message_templates", params=url_params)
        out.extend(data.get("data", []))
        while data.get("paging", {}).get("next"):
            try:
                r = self.session.get(data["paging"]["next"], timeout=60)
                data = r.json()
                out.extend(data.get("data", []))
            except Exception:
                break
        return out

    # ---- media -----------------------------------------------------
    def upload_media(self, path):
        mime = mimetypes.guess_type(path)[0] or "image/jpeg"
        with open(path, "rb") as f:
            data = self._request("POST", f"{self.phone_id}/media",
                                 data={"messaging_product": "whatsapp", "type": mime},
                                 files={"file": (os.path.basename(path), f, mime)})
        return data["id"]

    # ---- messages --------------------------------------------------
    def _send(self, payload):
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", **payload}
        data = self._request("POST", f"{self.phone_id}/messages", json=payload)
        return data["messages"][0]["id"]

    def send_text(self, to, body):
        return self._send({"to": to, "type": "text", "text": {"body": body, "preview_url": True}})

    def send_image(self, to, media_id, caption=""):
        image = {"id": media_id}
        if caption:
            image["caption"] = caption
        return self._send({"to": to, "type": "image", "image": image})

    def send_template(self, to, name, language, body_params=None, header_image_id=None):
        components = []
        if header_image_id:
            components.append({"type": "header", "parameters": [{"type": "image", "image": {"id": header_image_id}}]})
        if body_params:
            components.append({"type": "body", "parameters": [{"type": "text", "text": p} for p in body_params]})
        tpl = {"name": name, "language": {"code": language}}
        if components:
            tpl["components"] = components
        return self._send({"to": to, "type": "template", "template": tpl})
