# QR Mode (WhatsApp Web) - Guide

No Meta account, no templates, no payment. You link your own WhatsApp by scanning a QR code.
Everything else (campaigns, contacts, text / image / caption, send now / schedule, history) works the same.

## Honest warning (please read)
This is **unofficial**. It automates WhatsApp Web, which WhatsApp's terms do not allow for bulk messaging. Your number can be restricted or **permanently banned**, and Meta can change WhatsApp Web at any time and break the tool. The risk goes up with volume, brand-new numbers, and people who report or block you.
To keep the risk as low as it can be, the tool enforces: at least **5 seconds** between messages (random 8-20 s by default), a rest after every batch, a **daily limit (max 500)**, an opt-out footer, and an opt-in confirmation on every import. Do not send to people who have not agreed to hear from you. For real, large-scale marketing the Official API is the only safe way.

## 1. First-time setup (2 minutes)
1. Install requirements and run: `pip install -r requirements.txt` then `python run.py` (or open the EXE).
2. You need **Microsoft Edge or Google Chrome** installed (Windows has Edge already). Nothing else to download.
3. In the software click **Settings -> Connection method -> Scan QR code**.
4. Click **Open WhatsApp**. A browser window opens and the QR code also appears in the software.
5. On your phone: **WhatsApp -> Settings -> Linked devices -> Link a device** and scan the QR code.
6. The status turns to **Connected**. You stay logged in the next time you open the app.
7. Set **Default country** (for example `PK`) and click **Save settings**.

Keep the WhatsApp browser window open while campaigns run (you can minimise it, but do not close it). Do not use that window for anything else while sending.

## 2. Send a campaign
1. **New campaign** -> **Message** tab -> choose **Text only** or **Image**.
   - Text: use `{first_name}`, `{name}` or any column of your file such as `{city}`.
   - Image: upload JPG/PNG; the caption is optional.
2. **Send test** to your own number first (for example `923001234567`, no + or spaces).
3. **Contacts** tab: upload CSV / XLS / XLSX or type numbers, tick the opt-in box.
4. **Send now**, or pick date and time and **Schedule** (the app and the WhatsApp window must be open at that time).
5. **History** tab: Sent / Failed / invalid numbers, search, export CSV.

## 3. Safe settings (Settings -> Safety pacing)
| Setting | Default | Advice |
|---|---|---|
| Delay between messages | 8-20 s | Do not go below this for new numbers |
| Daily limit | 150 | Start a new number at 20-50 per day, add about 20% every few days |
| Rest after N messages | 30, for 5 min | Keep it |
| Footer | "Reply STOP to opt out." | Keep it |

When the daily limit is reached the campaign **schedules itself** to continue when slots free up (the app must be open). Example: 150 per day means 1,500 contacts take about 10 days.

## 4. What is different from API mode
- **Status** is only Sent or Failed. Delivered / Read are not tracked.
- **Invalid numbers** are detected when WhatsApp refuses to open the chat; they are marked failed with "not on WhatsApp".
- **STOP replies are not detected automatically.** If someone replies STOP, add them under **Opt-outs**.
- **Templates** are not used (they exist only in the Official API).
- **One message at a time**, so it is slower by design.
- If sending stops after a WhatsApp update, the page layout changed. Only the `SEL` table at the top of `app/webwa.py` needs updating (selectors for the chat box, attach button and so on).

## 5. Troubleshooting
| Problem | Fix |
|---|---|
| "Could not start Microsoft Edge / Google Chrome" | Install Edge or Chrome |
| Status stuck on Loading | Wait 20 s, or click Disconnect browser then Open WhatsApp again |
| Campaign paused: "WhatsApp Web is disconnected" | You closed the window or logged out. Open WhatsApp, scan again, press Resume |
| Paused: "5 chats in a row failed to open" | WhatsApp changed or the page is stuck; reopen WhatsApp, press Resume; if it persists, update `SEL` |
| Failed: "could not be confirmed" | Check that chat on your phone before retrying, to avoid sending twice |
| Number marked "not on WhatsApp" | Wrong number or missing country code |

---
## Update: tick check, faster chat opening, AI voice

### Sending is now confirmed by a tick
After the app presses send it checks two things before it moves to the next number:
1. The text left the message box. If it is still sitting in the box (slow internet) the app presses send again, only while the text is still there, so nothing is sent twice.
2. The newest message at the bottom of the chat is the one just sent and shows a tick (single, double or blue). An older message's tick never counts. On a slow connection the app keeps waiting (up to 3 minutes). The Delivery box shows the live step and the seconds waited.

If either check fails, the campaign **pauses** with a clear message and does not move on:
| Message | What it means | What happens to that contact |
|---|---|---|
| "typed but could not be sent" | Nothing left the text box | Stays **pending**; Resume tries it again |
| "never got a tick" | The message is in the chat but is stuck on the clock | Marked **failed** (so it is never sent twice). Check the chat on your phone, then Resume |

Screenshots of a failed send are saved as `debug_last_send_fail.png` in `%APPDATA%\WhatsAppCampaigns`.

### WhatsApp opens once, chats open through the search bar
The app no longer reloads WhatsApp for every number. It types the number in WhatsApp's own search bar and clicks the matching chat. It checks that the chat header shows the same number. If the number cannot be matched safely (it is saved in your phone under a name, is not on WhatsApp, or the search shows nothing) it opens that one chat the old way, with a page load, so it never guesses. Settings -> Safety pacing has a switch to turn this off.

### AI voice writer
1. Get a free API key at **aistudio.google.com -> Get API key**.
2. Settings -> **AI voice writer**: paste the key, add a line about your business, click **Test AI key**.
3. A **Voice** button now appears beside the Message and Caption boxes. Click it, speak (English, Urdu, Hindi or mixed), click Stop.
4. The AI writes clean English text into the box and shows what it heard. Read it, press **Undo** if you do not like it, then **Save message**.
If you say the customer's name the AI writes `{first_name}`, which the app fills in for each contact. It uses only facts you said. Your recording is sent to Google; on the free tier Google may use it to improve its products, so do not record private details. Your browser asks once for microphone permission.

### Live status line
While a campaign runs, the Delivery box shows what the bot is doing right now, for example "Next message in 14s", "Sending to +9232... - opening chat", "waiting for the tick (6s)". If the bot ever looks silent, read this line first.
If a campaign stops, the red message in the Delivery box says why. `app.log` in `%APPDATA%\WhatsAppCampaigns` has a line for every step (which chat it opened, whether it used the search bar, when it pressed send).
