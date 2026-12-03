# WhatsApp Campaigns

A Windows-ready campaign tool built on the **official WhatsApp Business Cloud API**.
Import contacts, build separate campaigns (text, image, image + caption, approved template), send now or schedule, and track Sent / Delivered / Read / Failed per contact.

Every installation keeps its own credentials, contacts and history on that computer (`%APPDATA%\WhatsAppCampaigns`), so each client simply connects **their own** Meta account.

---

## 0. Read this first: two things that differ from a typical "WhatsApp bulk sender"

**1. There is no QR-code login, on purpose.**
Tools that open WhatsApp Web and ask you to scan a QR code are automating a personal/business *app* account. That breaks WhatsApp's terms and is the main reason numbers get banned. You asked for official, policy-compliant sending, so this tool connects through the **WhatsApp Business Platform (Cloud API)** instead. The "connect" step is: paste an access token + Phone Number ID (Step 3 of the Settings screen). Setup is done once per client, in Meta's dashboard (guide below).

**2. Marketing messages to people who haven't messaged you must be templates.**
- Text / image messages ("free-form") are only delivered to people who **messaged you in the last 24 hours**.
- To start a conversation (promotions, campaigns) you must use a **message template approved by Meta**. The app supports both; pick *Approved template* for real marketing campaigns. Templates can have an image header and variables like the customer's name.
- Only contact people who **opted in**. The app makes you confirm this on every import and automatically honours STOP/UNSUBSCRIBE replies.

---

## 1. Run locally

Requires Windows/macOS/Linux with **Python 3.10+**.

```bash
cd WhatsAppCampaigns
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

Your browser opens at `http://127.0.0.1:5055`. Go to **Settings**, enter the credentials from Section 3, click **Test connection**.

Optional self-check (uses a fake API, sends nothing): `python -m tests.test_flow`

**Storage:** SQLite file `app.db` in `%APPDATA%\WhatsAppCampaigns` (Linux/macOS: `~/.whatsapp_campaigns`). No database setup needed. Set `WACAMP_DATA_DIR` to change the location and `WACAMP_PORT` to change the port.

## 2. Project structure

```
WhatsAppCampaigns/
├─ run.py                  entry point (starts server + scheduler, opens browser)
├─ requirements.txt        runtime dependencies
├─ requirements-build.txt  + PyInstaller
├─ app/
│  ├─ config.py            paths, constants
│  ├─ db.py                SQLite schema + settings
│  ├─ contacts.py          CSV/XLS/XLSX/manual import, phone validation, dedupe
│  ├─ whatsapp_api.py      Cloud API client + error-code explanations
│  ├─ sender.py            campaign engine: rate limiting, retries, scheduler
│  ├─ server.py            REST API, webhook (delivery status, STOP replies)
│  └─ templates/index.html the user interface
├─ build/
│  ├─ build_exe.bat        creates dist\WhatsAppCampaigns.exe
│  └─ installer.iss        optional Inno Setup installer script
└─ tests/test_flow.py
```

---

## 3. Meta / WhatsApp Business setup (each client does this once)

**Are a Meta Business account and the API required?** Yes. Official sending is only possible through the WhatsApp Business Platform, which requires a Meta (Facebook) Business portfolio, a developer app, and a phone number registered to the API.

### Step 1 – Create a Meta Business portfolio
1. Go to **business.facebook.com** and log in with a Facebook account (create one if needed).
2. Click **Create account**, enter business name, your name and work email, and confirm the email.

### Step 2 – Verify the business (strongly recommended)
Business Settings → **Security Center** → **Start verification**. Upload company documents (registration/utility bill). Verification raises your daily messaging limit and is needed for some features. Review takes from a few minutes to several days.

### Step 3 – Create the developer app
1. Go to **developers.facebook.com** → **My Apps** → **Create App**.
2. Choose **Other → Business** (wording varies; pick the option that offers the WhatsApp product), name it, and **attach your Business portfolio**.
3. On the app dashboard, find **WhatsApp** and click **Set up**.

### Step 4 – Get the test credentials (to try things out)
In the app: **WhatsApp → API Setup**. You'll see:
- a free **test phone number**, its **Phone number ID**
- the **WhatsApp Business Account ID**
- a **temporary access token** (expires in about 24 hours)

Add up to 5 recipient numbers under "To" (they confirm via a code). The test number can only message those people. Paste Phone number ID, WABA ID and token into the app's **Settings** to verify everything works.

### Step 5 – Add the client's real phone number
API Setup → **Add phone number**. Enter the business display name, category, and number.
- The number must be able to receive an SMS or call for verification.
- A number already used in the regular WhatsApp/WhatsApp Business **app** must be removed from it first (or use Meta's coexistence option if offered for your account). Using a fresh number is simplest.
- The display name goes through Meta review.
Then copy the **new Phone number ID** (shown next to the number).

### Step 6 – Create a permanent access token
The API Setup token expires. For production:
1. **business.facebook.com → Business Settings → Users → System users → Add**. Name it, role **Admin**.
2. **Add assets**: select your app (full control) and your WhatsApp account (full control).
3. **Generate token**: choose your app, set expiry to **Never**, tick **`whatsapp_business_messaging`** and **`whatsapp_business_management`**, generate and **copy it immediately** (it's shown once).

### Step 7 – Add a payment method
**WhatsApp Manager → Payment settings** (or Business Settings → Payments). Without it, marketing/template messages beyond free allowances are blocked. Meta charges per delivered template message by category and country; check the current rate card at developers.facebook.com/docs/whatsapp/pricing.

### Step 8 – Create message templates
**business.facebook.com → WhatsApp Manager → Message templates → Create template**
- Category: **Marketing** (promotions) or **Utility** (order updates).
- Name: lowercase with underscores, e.g. `shirts_sale_nov`. Pick the language.
- Header: **Image** if you want a picture; body text with variables like `Hi {{1}}, our new shirts are here in {{2}}!`; optional footer and a **"Stop promotions"** quick-reply button (recommended).
- Submit. Approval usually takes minutes to 24 hours. Use the status column to see when it says **Approved**.

In the app: choose **Approved template**, click **Load my templates**, pick it, and list the contact fields for `{{1}}, {{2}}` (e.g. `first_name, city`).

### Step 9 – Connect the webhook (delivery status + STOP replies)
Without this, messages show only as **Sent**. With it you get Delivered, Read, Failed reasons, and automatic opt-outs.

Meta must reach the app over public HTTPS, so use a tunnel on the computer running it:
```bash
# Cloudflare (free, no account for quick tunnels)
cloudflared tunnel --url http://localhost:5055
# or ngrok
ngrok http 5055
```
Copy the `https://….` address it prints. Then in your Meta app: **WhatsApp → Configuration → Webhook → Edit**:
- **Callback URL:** `https://YOUR-ADDRESS/webhook`
- **Verify token:** shown in the app's **Settings** page
- Click **Verify and save**, then under *Webhook fields* **subscribe to `messages`**.
- In the app's Settings you can also paste the **App secret** (app dashboard → Settings → Basic) so webhook calls are cryptographically verified.

Quick tunnels get a new address on restart; for permanent use create a named Cloudflare tunnel or a paid ngrok domain. If statuses never arrive, make sure the app is subscribed to your WABA (an API call `POST /{waba-id}/subscribed_apps` with the permanent token does that) and the tunnel is running.

### Step 10 – Connect the credentials in the software
Settings screen:
| Field | Where it comes from |
|---|---|
| Access token | Step 6 (permanent token) |
| Phone number ID | Step 5 (API Setup, next to the number) |
| WhatsApp Business Account ID | API Setup page |
| Default country | Two-letter code, e.g. `PK`, so local numbers like `0300…` are accepted |
| Messages per second | Sending speed; 10 is a safe start |

Click **Test connection**; you should see the verified business name and quality rating.

### Client checklist
- [ ] Meta Business portfolio created (and verified)
- [ ] Developer app with WhatsApp added
- [ ] Real number registered, display name approved
- [ ] Permanent system-user token generated
- [ ] Payment method added
- [ ] At least one **Approved** template (for marketing)
- [ ] Contacts have **opted in**
- [ ] Webhook connected (recommended)

---

## 4. Using the app

1. **New campaign** (left panel). Each campaign has its own contacts, message, image, schedule and history.
2. **Message tab**: choose *Text only*, *Image* (caption optional), or *Approved template*. Use **Send test** to try it on one number.
3. **Contacts tab**: upload `.csv` / `.xls` / `.xlsx` or paste numbers. The app detects the phone and name columns; other columns become `{variables}`. It validates numbers, removes duplicates, reports invalid ones, and skips opted-out numbers.
4. Press **Send now**, or pick a date/time and press **Schedule**. **The app must be running (computer on) at the scheduled time.** If the app was closed, an overdue schedule starts as soon as you reopen it.
5. **History tab**: filter by status, search, **Export report (CSV)**. Use **Retry failed** after fixing problems, **Pause/Resume** anytime.

## 5. Build the Windows EXE

On a Windows PC with Python 3.10+ installed:
```bat
cd WhatsAppCampaigns
build\build_exe.bat
```
Result: `dist\WhatsAppCampaigns.exe`, a single file with no console window. Test it by double-clicking it on a clean machine.

Optional installer: install **Inno Setup**, open `build\installer.iss`, press Compile → `installer\WhatsAppCampaigns-Setup.exe` (adds Start-menu/desktop shortcuts and an uninstaller). Edit `AppPublisher`, version and add an icon as needed.

## 6. Distributing to clients

1. Send the installer (or EXE). Each client's data and credentials are stored in **their own** `%APPDATA%\WhatsAppCampaigns`; nothing of yours is included.
2. The client completes Section 3 (Meta setup) and enters their own credentials in Settings.
3. Windows may show a **SmartScreen "unknown publisher"** warning for unsigned EXEs. Buy a code-signing certificate and sign the installer with `signtool` to avoid it. Some antivirus tools also flag PyInstaller one-file EXEs; signing helps, and `--onedir` builds trigger fewer false positives.
4. Don't send your own token or share one Meta account between clients: each client's messaging limits, quality rating and billing belong to their own account.

*Future option:* a true "click to connect" experience uses Meta's **Embedded Signup**. That requires you to become a Meta **Tech Provider** (app review + business verification) and to host a small server, so it isn't included here.

## 7. Scale, limits and compliance

- **No software cap**: the app sends to any number of contacts. Speed is set by *Messages per second* (Meta's default API throughput is 80/s per number).
- **Meta's limits still apply**: a daily cap of unique recipients depends on your business verification and number quality (tiers of roughly 250 / 1K / 10K / 100K / unlimited; check Meta's current rules). Exceeding or poor quality leads to blocked sends, so ramp up gradually.
- **Handled by the app:** invalid / non-WhatsApp numbers (marked failed with reason), duplicate removal, opt-outs (STOP, UNSUBSCRIBE, etc.), rate-limit errors (auto back-off and retry), account-level problems such as expired token, billing or restrictions (campaign **pauses** with an explanation instead of failing every contact), delivery status via webhook.
- **Your responsibility:** collect consent, send relevant content, include an easy way to opt out, and keep the number's quality rating healthy. Meta's Commerce and Business policies apply.

## 8. Troubleshooting

| Message | Meaning |
|---|---|
| Access token is invalid or expired (190) | Generate a permanent token (Step 6) |
| Not in allowed test recipient list (131030) | You're on the test number; add recipients or use the real number |
| 24h window closed (131047) | Use an approved template instead of text/image |
| Template not found / not approved (132001) | Name or language doesn't match WhatsApp Manager exactly |
| Template variable mismatch (132000) | The number of fields listed must equal the `{{n}}` count |
| Meta limited marketing to this person (131049) | Meta chose not to deliver; can't be bypassed; try later |
| Statuses stay on "Sent" | Webhook not connected (Step 9) |
