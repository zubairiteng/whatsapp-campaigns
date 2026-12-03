# WhatsApp Campaigns - Quick Start Guide

Menu names in Meta's dashboard change from time to time. If a name below doesn't match exactly, look for the closest one.

---
## PART A - Send your first message (about 10 minutes, free, no verification needed)

You already have the app running and a Meta app created. Continue here.

### A1. Get 3 values from Meta
1. Open **developers.facebook.com** -> **My Apps** -> your app.
2. In the left menu click **WhatsApp -> API Setup** (in newer dashboards: *Use cases -> Customize -> API Setup*).
3. Copy these three values:

| Value | Where to find it on the API Setup page |
|---|---|
| **Temporary access token** | Step 1, "Generate access token" button (lasts about 24 hours) |
| **Phone number ID** | Under the "From" dropdown, labelled *Phone number ID* (a long number, NOT the phone number itself) |
| **WhatsApp Business Account ID** | Right below the Phone number ID |

### A2. Add them in the software
1. Open the software -> **Settings** (bottom left).
2. Paste the token, Phone number ID and WhatsApp Business Account ID.
3. In **Default country** type your 2-letter country code (Pakistan = `PK`).
4. Click **Save**, then **Test connection**. You must see a green message with the business name. If you see a red error, fix this before going on.

### A3. Add a recipient in Meta (this is the step most people miss)
The free test number can only message people you approve.
1. Still on the API Setup page, find the **"To"** dropdown.
2. Click **Manage phone number list** -> **Add phone number**.
3. Enter the recipient's number (it can be your own phone).
4. Meta sends a verification code **to that WhatsApp**. Enter the code in Meta. The number now shows as verified.
You can add up to 5 recipients on the test number.

### A4. Create the campaign and send
1. In the software click **New campaign** and give it a name.
2. **Message tab** -> choose **Approved template**.
3. Click **Load my templates**, pick **hello_world**. (It fills the name and language, usually `en_US`. Leave "Contact fields" empty and header as "No header".) Click **Save message**.
4. **Contacts tab** -> in the box type the recipient number **with country code, no + and no spaces**, for example `923001234567`.
5. Tick **"I confirm these people opted in"** and click **Add numbers**.
6. Go up and press **Send now**.
The recipient receives the "Hello World" message within seconds. In **History** you will see Sent. (Delivered and Read only appear after you connect the webhook, see Part C.)

### A5. If it didn't send, check the red message
| Message in the app | Fix |
|---|---|
| Not in your allowed test recipient list (131030) | Do step A3 for that number |
| Access token invalid or expired (190) | Generate a new token on API Setup, paste into Settings, Save |
| 24-hour window / free-form not allowed (131047) | Use **Approved template** mode, or have the recipient send "hi" to your test number first, then Text mode works for 24 hours |
| Template not found (132001) | Template name or language doesn't match exactly (check `hello_world` / `en_US`) |
| Number is not on WhatsApp (131026) | Wrong number or missing country code |
| Test connection fails | Phone number ID is wrong (you may have pasted the phone number itself) |

---
## PART B - Sending real campaigns to real customers

The test number can't do this. You need all of the following (the client does this once):

1. **Own phone number** registered in Meta. API Setup -> **Add phone number**. It must be a number that is NOT currently registered in the normal WhatsApp or WhatsApp Business app (remove it from the app first). Enter the business display name and verify with the SMS/call code.
2. **Permanent token** (the 24-hour one will stop working):
   - **business.facebook.com -> Business Settings -> Users -> System users -> Add** (role Admin).
   - Click **Add assets**: choose your app (full control) and your WhatsApp account (full control).
   - Click **Generate token**: choose your app, expiry **Never**, tick `whatsapp_business_messaging` and `whatsapp_business_management`. Copy it immediately (shown once).
3. **Payment method**: WhatsApp Manager -> Payment settings -> add a card. Required for marketing messages.
4. **Approved template** for your campaign:
   - business.facebook.com -> **WhatsApp Manager -> Message templates -> Create template**.
   - Category **Marketing**. Name in lowercase with underscores, for example `shirts_sale`. Language: English or yours.
   - Optional: **Header -> Image**.
   - Body example: `Hi {{1}}, our new shirts are in! Visit us in {{2}}.` (`{{1}}` and `{{2}}` are variables.)
   - Submit. Wait for status **Approved** (minutes to 24 hours).
5. **Replace the Phone number ID** in Settings with the one of the real number, and paste the permanent token.
6. **Business verification** (Security Center) is recommended to raise your daily sending limit. Without it the limit is low (about 250 new customers per day to start).

### Campaign example: "Shirts"
1. **New campaign** -> name `Shirts`.
2. **Message** -> **Approved template** -> **Load my templates** -> choose `shirts_sale`.
3. **Contact fields** box: `first_name, city`. This means `{{1}}` = first name, `{{2}}` = the city column in your file.
4. If the template has an image header, set Header to **Image** and upload a JPG/PNG (max 5 MB). Click **Save message**.
5. **Contacts** -> upload your Excel/CSV. Example file:

| name | phone | city |
|---|---|---|
| Ali Khan | 923001234567 | Karachi |
| Sara Ahmed | 923331234567 | Lahore |

   The app finds the phone and name columns by itself. Every contact needs a value in each field you listed (here `city`), otherwise that contact is marked failed with a clear reason instead of sending a broken message.
6. Tick the opt-in box and upload.
7. Press **Send now**, or choose a date and time and press **Schedule**. For scheduled sending, the software must be open and the computer on at that time.
8. Make a second campaign (for example `Shoes`) the same way. Each campaign keeps its own contacts, message, image, schedule and history.

Use **Send test** (Message tab) to send to one number before running the whole list.

---
## PART C - Delivered/Read status and STOP replies (optional)

Without this, messages show as **Sent** only. To enable:
1. Install **cloudflared** (free) and run in a terminal: `cloudflared tunnel --url http://localhost:5055`. Copy the `https://....trycloudflare.com` address it prints. Keep this window open.
2. In Meta: **WhatsApp -> Configuration -> Webhook -> Edit**.
   - Callback URL: `https://YOUR-ADDRESS/webhook`
   - Verify token: copy from the software's **Settings** page.
   - Click **Verify and save**, then subscribe to the field **messages**.
The address changes each time you restart the tunnel; update it in Meta when it does.

---
## PART D - Giving the software to a client

What you send: the **installer or EXE** only. Never send your own token or IDs.

What the client does:
1. **Install** the EXE and open it. It opens in their browser.
2. **Meta setup in their own account**: they follow Part A (Steps A1-A2) to get Phone number ID, WABA ID and a token, then Part B for the real number, permanent token, payment method and templates. A screen-share call with them for the first time saves hours.
3. **Settings** in the software: paste **their own** access token, Phone number ID and WABA ID, set Default country, click **Test connection**.
4. **Import contacts** (only people who agreed to receive messages) -> create a campaign -> select template / write message -> add image -> **Send now** or **Schedule**.

The client's credentials and data stay on their own computer (`%APPDATA%\WhatsAppCampaigns`). Nothing is shared with you or other clients.

### One-page checklist to give the client
- [ ] Facebook account and Meta Business account
- [ ] App created on developers.facebook.com with WhatsApp added
- [ ] Phone number added and verified (not used in the WhatsApp app)
- [ ] Permanent token generated (System user)
- [ ] Payment method added
- [ ] Message template created and **Approved**
- [ ] Software installed, Settings filled in, **Test connection** is green
- [ ] First test message sent to their own number
- [ ] Contacts have agreed to receive messages
