"""AI voice writer: speech (audio) -> English transcript -> polished WhatsApp text/caption.
Uses Google's Gemini API (the free tier is enough)."""
import json
import re

import requests

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
FALLBACKS = ["gemini-3-flash-preview", "gemini-2.5-flash"]


class AIError(Exception):
    pass


def _post(s, parts, temperature=0.4):
    key = (s.get("ai_key") or "").strip()
    if not key:
        raise AIError("Add your free Gemini API key in Settings first.")
    models = [(s.get("ai_model") or "gemini-3.1-flash-lite").strip()] + FALLBACKS
    last = ""
    for m in dict.fromkeys(models):
        try:
            r = requests.post(f"{BASE}/{m}:generateContent",
                              headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                              json={"contents": [{"parts": parts}],
                                    "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"}},
                              timeout=90)
        except requests.RequestException as e:
            raise AIError(f"Could not reach Gemini ({type(e).__name__}). Check your internet.")
        if r.status_code == 429:
            raise AIError("Gemini free-tier limit reached. Wait a minute and try again.")
        if r.status_code in (401, 403):
            raise AIError("Gemini rejected the API key. Check it in Settings.")
        if r.status_code in (400, 404):
            last = r.text[:160]
            continue                                   # model not available -> try the next one
        if r.status_code >= 400:
            raise AIError(f"Gemini error {r.status_code}: {r.text[:160]}")
        try:
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, ValueError):
            raise AIError("Gemini returned an empty answer. Try again.")
    raise AIError(f"No Gemini model worked. Change the model name in Settings. {last}")


def _json(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        data = json.loads(text)
    except ValueError:
        raise AIError("The AI answer was not in the expected format. Try again.")
    return data if isinstance(data, dict) else {}


def voice_to_text(s, wav_b64, kind="message"):
    about = (s.get("ai_about") or "").strip()
    limit = "under 900 characters, ideally 1-3 short lines" if kind == "caption" else "short paragraphs, under 1500 characters"
    prompt = f"""You will hear a voice note from a business owner who wants to send a WhatsApp {kind} to customers.
1. Transcribe what they said into English (translate if they spoke Urdu, Hindi, Punjabi or a mix).
2. Rewrite it as a ready-to-send WhatsApp {kind} in English: clear, warm and professional, {limit}. Light emoji only where it fits.
Rules:
- Use ONLY facts the speaker said. Never invent prices, dates, offers, links or phone numbers.
- If the speaker refers to the customer's name, write the placeholder {{first_name}}. Keep any other {{placeholders}} they mention.
- Do not add a greeting or sign-off the speaker did not imply.
{('About the business: ' + about) if about else ''}
Return ONLY JSON: {{"transcript": "<English transcript>", "text": "<final {kind}>"}}.
If there is no clear speech, return {{"transcript": "", "text": ""}}."""
    out = _json(_post(s, [{"text": prompt}, {"inline_data": {"mime_type": "audio/wav", "data": wav_b64}}]))
    return {"transcript": str(out.get("transcript", "")).strip(), "text": str(out.get("text", "")).strip()}


def ping(s):
    out = _json(_post(s, [{"text": 'Reply with exactly this JSON: {"ok": "yes"}'}], temperature=0))
    return out.get("ok") == "yes"
