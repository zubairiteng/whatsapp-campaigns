"""QR-code mode: drives WhatsApp Web in the PC's own Microsoft Edge / Google Chrome (Playwright).

UNOFFICIAL: this automates WhatsApp Web, which WhatsApp's terms do not allow for bulk messaging.
Accounts can be restricted or banned. The engine therefore enforces pacing, daily limits and an
opt-out footer. WhatsApp Web's page layout changes from time to time: if sending stops working
after a WhatsApp update, only the SEL table below needs adjusting.
"""
import base64
import os
import logging
import queue
import re
import threading
import time

from .config import DATA_DIR
from .whatsapp_api import ApiError

log = logging.getLogger("webwa")
PROFILE_DIR = DATA_DIR / "browser_profile"   # keeps you logged in between runs

SEL = {
    "chat_list": ['#pane-side', 'div[aria-label="Chat list"]', '[data-testid="chat-list"]'],
    "qr": ['canvas[aria-label*="QR" i]', 'div[data-ref] canvas'],
    "composer": ['footer div[contenteditable="true"]', 'div[contenteditable="true"][data-tab="10"]'],
    "modal": ['div[role="dialog"]', 'div[data-animate-modal-popup="true"]'],
    "modal_btn": ['div[role="dialog"] button', 'div[data-animate-modal-popup="true"] button'],
    "attach": ['button[aria-label="Attach"]', '[aria-label="Attach"]', 'span[data-icon="plus"]',
               'span[data-icon="attach-menu-plus"]', 'span[data-icon="clip"]'],
    "file_input": ['input[type="file"][accept*="image"]'],
    "photos_item": ['text=Photos & videos', 'li:has-text("Photos")', '[aria-label="Photos & videos"]'],
    "caption": ['div[aria-label="Add a caption"][contenteditable="true"]',
                'div[aria-placeholder*="caption" i][contenteditable="true"]'],
    "send": ['[aria-label="Send"]', 'span[data-icon="send"]', 'span[data-icon="wds-ic-send-filled"]'],
    "pending": ['#main span[data-icon="msg-time"]'],
    "search": ['div[contenteditable="true"][data-tab="3"]', '[aria-label="Search input textbox"]',
               '#side div[contenteditable="true"]'],
}
ROW_SEL = ('#pane-side [role="listitem"], #pane-side [role="row"], '
           '#pane-side [data-testid="cell-frame-container"]')


JS_FOCUS_TOP_EDITABLE = """() => {
  const els = [...document.querySelectorAll('[contenteditable="true"]')].filter(e => {
    if (e.closest('#side') || e.closest('#pane-side')) return false;          // not the search box
    const r = e.getBoundingClientRect(), st = getComputedStyle(e);
    if (r.width < 50 || r.height < 8 || st.visibility === 'hidden' || st.display === 'none') return false;
    if (r.bottom <= 0 || r.top >= innerHeight) return false;
    const c = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return !!c && (e === c || e.contains(c) || c.contains(e));                // really on top, not covered
  });
  const el = els[els.length - 1];
  if (!el) return false;
  el.focus();
  const sel = getSelection(), rg = document.createRange();
  rg.selectNodeContents(el); rg.collapse(false); sel.removeAllRanges(); sel.addRange(rg);
  return true;
}"""
JS_ACTIVE_TEXT = "() => (document.activeElement && document.activeElement.innerText) || ''"
JS_CLICK_SEND = """() => {
  const c = [...document.querySelectorAll('[aria-label="Send"], [data-icon="send"], [data-icon="wds-ic-send-filled"]')];
  for (const x of c.reverse()) {
    const b = x.closest('button, [role="button"]') || x, r = b.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) { b.click(); return true; }
  }
  return false;
}"""


# The LAST message we sent = the bottom-most message that shows a status icon (clock / tick / double tick).
# Works without relying on WhatsApp's internal class names. state: 'pending' (clock), 'tick', or 'none'.
JS_LAST_MSG = """() => {
  const root = document.querySelector('#main') || document;
  const els = [...root.querySelectorAll('[data-icon], [aria-label]')].filter(e => {
    const di = (e.getAttribute('data-icon') || '').toLowerCase();
    const al = (e.getAttribute('aria-label') || '').toLowerCase().trim();
    return /^msg-(time|check|dblcheck)/.test(di) || ['pending', 'sent', 'delivered', 'read'].includes(al);
  });
  if (!els.length) return {state: 'none', text: '', n: 0, id: ''};
  const e = els[els.length - 1];
  const di = (e.getAttribute('data-icon') || '').toLowerCase();
  const al = (e.getAttribute('aria-label') || '').toLowerCase().trim();
  const row = e.closest('[data-id]') || e.closest('[role="row"]') || (() => { let x = e; for (let i = 0; i < 7 && x.parentElement; i++) x = x.parentElement; return x; })();
  return {state: (di.includes('time') || al === 'pending') ? 'pending' : 'tick',
          text: (row.innerText || '').slice(0, 2000), n: els.length, id: row.getAttribute('data-id') || ''};
}"""
JS_COMPOSER_TEXT = """() => { const e = document.querySelector('footer div[contenteditable="true"]'); return e ? e.innerText : ''; }"""
JS_HEADER_TEXT = """() => { const h = document.querySelector('#main header'); return h ? h.innerText : ''; }"""
JS_SEARCH_ROWS = """(sel) => [...document.querySelectorAll(sel)].map((e, i) => ({i, text: (e.innerText || '').trim()}))"""


def _find(page, key):
    for s in SEL[key]:
        loc = page.locator(s)
        try:
            if loc.count():
                return loc.first
        except Exception:
            continue
    return None


class WebSession:
    """All Playwright calls live in ONE worker thread (Playwright is not thread-safe)."""

    def __init__(self):
        self.q = queue.Queue()
        self.thread = None
        self.lock = threading.Lock()
        self.state = "closed"      # closed | loading | qr | connected
        self.qr_png = None         # base64 PNG of the QR code while state == 'qr'
        self.busy = False
        self.use_search = True      # open chats through WhatsApp's search bar (no page reload)
        self.t_send = 120           # seconds to wait for the message to appear in the chat
        self.t_tick = 180           # seconds to wait for a tick (slow internet)
        self.poke_every = 6         # re-press send every N seconds while the text is still in the box
        self.search_wait = 7
        self.t_fresh = 6            # after this many seconds we stop insisting that the bottom message changed
        self.t_noicon = 25          # no status icons found at all (layout changed): accept after this long
        self.t_mismatch = 20        # bottom message has a tick but different text: accept after this long
        self.step = ""              # what the bot is doing right now (shown in the app)
        self._pw = self._ctx = self._page = None

    # ------------------------------------------------ plumbing
    def call(self, fn, timeout=180):
        with self.lock:
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._loop, daemon=True, name="whatsapp-web")
                self.thread.start()
        job = {"ev": threading.Event(), "res": None, "err": None}
        self.q.put((fn, job))
        if not job["ev"].wait(timeout):
            raise ApiError("WEB_TIMEOUT", "WhatsApp Web did not respond in time.")
        if job["err"]:
            raise job["err"]
        return job["res"]

    def _loop(self):
        while True:
            try:
                fn, job = self.q.get(timeout=2)
            except queue.Empty:
                self._refresh()
                continue
            self.busy = True
            try:
                job["res"] = fn()
            except ApiError as e:
                log.warning("job failed: %s [%s]", e.raw_message if hasattr(e, "raw_message") else e, getattr(e, "code", ""))
                job["err"] = e
            except Exception as e:
                log.exception("job crashed")
                if self._page is None or self._page_closed():
                    job["err"] = ApiError("WEB_DISCONNECTED", "The WhatsApp window was closed.")
                else:
                    job["err"] = ApiError("WEB_TIMEOUT", f"{type(e).__name__}: {str(e)[:150]}")
            finally:
                self.busy = False
                job["ev"].set()
            self._refresh()

    def _page_closed(self):
        try:
            return self._page.is_closed()
        except Exception:
            return True

    # ------------------------------------------------ browser / connection (worker thread only)
    def open(self):
        if self._ctx and not self._page_closed():
            self._page.bring_to_front()
            return self.state
        self._teardown()
        from playwright.sync_api import sync_playwright
        if not self._pw:
            self._pw = sync_playwright().start()
        last = None
        for channel in ("msedge", "chrome", None):
            try:
                kw = dict(user_data_dir=str(PROFILE_DIR), headless=os.getenv("WACAMP_HEADLESS") == "1", no_viewport=True,
                          chromium_sandbox=True,                       # removes the "--no-sandbox" warning bar
                          ignore_default_args=["--enable-automation"],  # removes "controlled by automation" bar
                          args=["--start-maximized", "--disable-notifications",
                                "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
                                "--disable-background-timer-throttling",
                                "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling"])
                if channel:
                    kw["channel"] = channel
                self._ctx = self._pw.chromium.launch_persistent_context(**kw)
                break
            except Exception as e:
                last = e
        else:
            raise ApiError("WEB_BROWSER", f"Could not start Edge/Chrome ({str(last)[:120]})")
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._page.set_default_timeout(15000)
        self._page.on("dialog", lambda d: d.accept())   # "leave site?" prompts
        self._page.goto("https://web.whatsapp.com", wait_until="domcontentloaded", timeout=60000)
        self.state = "loading"
        return self.state

    def _teardown(self):
        try:
            if self._ctx:
                self._ctx.close()
        except Exception:
            pass
        self._ctx = self._page = None
        self.state, self.qr_png = "closed", None

    def close(self):
        self._teardown()

    def _detect(self):
        p = self._page
        if _find(p, "chat_list"):
            return "connected"
        if _find(p, "qr"):
            return "qr"
        return "loading"

    def _refresh(self):
        if not self._ctx:
            self.state = "closed"
            return
        try:
            if self._page_closed():
                self._teardown()
                return
            self.state = self._detect()
            self.qr_png = None
            if self.state == "qr":
                loc = _find(self._page, "qr")
                if loc:
                    self.qr_png = base64.b64encode(loc.screenshot(timeout=2500)).decode()
        except Exception:
            pass

    def ensure_connected(self):
        if not self._ctx or self._page_closed():
            raise ApiError("WEB_DISCONNECTED", "WhatsApp window is not open.")
        self.state = self._detect()
        if self.state != "connected":
            raise ApiError("WEB_DISCONNECTED", "WhatsApp Web is not logged in.")

    # ------------------------------------------------ sending (worker thread only)
    def _set_step(self, text):
        self.step = text
        log.info("step: %s", text)

    @staticmethod
    def _digits(text):
        return re.sub(r"\D", "", text or "")

    def _open_via_url(self, phone):
        """Reliable but slow: reloads WhatsApp Web (also detects numbers that are not on WhatsApp)."""
        p = self._page
        try:
            p.goto(f"https://web.whatsapp.com/send?phone={phone}", wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            raise ApiError("WEB_TIMEOUT", f"Could not open chat ({type(e).__name__})")
        deadline, modal_since = time.time() + 45, None
        while time.time() < deadline:
            if _find(p, "composer"):
                return
            if _find(p, "modal"):
                modal_since = modal_since or time.time()
                if time.time() - modal_since > 2.5:     # popup persists -> invalid number
                    btn = _find(p, "modal_btn")
                    if btn:
                        try:
                            btn.click(timeout=2000)
                        except Exception:
                            pass
                    raise ApiError("NOT_ON_WA", "WhatsApp showed a popup instead of opening the chat")
            else:
                modal_since = None
            if self._detect() == "qr":
                raise ApiError("WEB_DISCONNECTED", "Logged out of WhatsApp Web.")
            time.sleep(0.4)
        raise ApiError("WEB_TIMEOUT", "Chat did not open in 45 s")

    def _open_via_search(self, phone):
        """Fast: type the number into WhatsApp's own search bar and click the matching chat.
        Returns False (caller falls back to the URL way) when it cannot be sure it opened the RIGHT chat."""
        p, tail = self._page, phone[-9:]
        box = _find(p, "search")
        if not box:
            return False
        box.click()
        p.keyboard.press("Control+A")
        p.keyboard.press("Backspace")
        p.keyboard.type("+" + phone, delay=20)
        target, end = None, time.time() + self.search_wait
        while time.time() < end and target is None:
            for row in p.evaluate(JS_SEARCH_ROWS, ROW_SEL):
                title = (row["text"].split("\n")[0] if row["text"] else "")
                if tail in self._digits(title):          # the row's title shows this exact number
                    target = row["i"]
                    break
            if target is None:
                time.sleep(0.5)
        if target is None:                               # unknown/saved-under-a-name/not on WhatsApp
            p.keyboard.press("Control+A")
            p.keyboard.press("Backspace")
            return False
        p.locator(ROW_SEL).nth(target).click()
        end = time.time() + 8
        while time.time() < end:                         # verify the opened chat really is this number
            if tail in self._digits(p.evaluate(JS_HEADER_TEXT)) and _find(p, "composer"):
                return True
            time.sleep(0.4)
        return False

    def _open_chat(self, phone):
        self._set_step(f"opening chat {phone}")
        self.ensure_connected()
        if self.use_search:
            try:
                if self._open_via_search(phone):
                    log.info("chat opened via search bar")
                    return
            except Exception as e:
                log.warning("search-bar route failed (%s) - using page load", type(e).__name__)
        self._open_via_url(phone)
        log.info("chat opened via page load")

    def _type(self, text):
        p = self._page
        for i, line in enumerate(text.split("\n")):
            if i:
                p.keyboard.press("Shift+Enter")
            if line:
                p.keyboard.type(line, delay=6)

    @staticmethod
    def _norm(text):
        return re.sub(r"[\W_]+", "", (text or "").lower())

    def _last_msg(self):
        try:
            m = self._page.evaluate(JS_LAST_MSG) or {}
        except Exception:
            m = {}
        return {"state": m.get("state", "none"), "text": m.get("text", ""), "n": m.get("n", 0), "id": m.get("id", "")}

    @staticmethod
    def _sig(m):
        return (m["n"], m["text"], m["id"])

    def _wait_tick(self, probe=None, base_sig=None):
        """The bottom message of the chat must be OURS and show a tick (single, double or blue).
        Slow internet = we keep waiting. An older message's tick never counts."""
        t0, noicon, mismatch = time.time(), None, None
        want = self._norm(probe)[:10]
        while time.time() - t0 < self.t_tick:
            now = time.time()
            self.step = f"waiting for the tick ({int(now - t0)}s)"
            m = self._last_msg()
            if m["state"] == "none":                         # no status icons anywhere in the chat
                noicon = noicon or now
                if now - noicon > self.t_noicon:
                    log.warning("no status icon found - accepting (WhatsApp icons may have changed)")
                    return
            else:
                noicon = None
                fresh = base_sig is None or self._sig(m) != base_sig or now - t0 >= self.t_fresh
                mine = (not want) or want in self._norm(m["text"])
                if m["state"] == "tick" and fresh and mine:
                    return
                if m["state"] == "tick" and fresh and not mine:
                    mismatch = mismatch or now
                    if now - mismatch > self.t_mismatch:
                        log.warning("bottom message has a tick but its text did not match - accepting")
                        return
                else:
                    mismatch = None
            time.sleep(0.7)
        self._shot("debug_last_send_fail.png")
        raise ApiError("WEB_UNCONFIRMED", "message stayed on the clock icon")

    def _confirm_sent(self, probe, base_sig):
        """1) the text must leave the message box  2) our message must get a tick. Otherwise we do NOT move on."""
        p, start, last_poke, pokes = self._page, time.time(), time.time(), 0
        self._set_step("pressed send, checking that the text left the box")
        while probe in p.evaluate(JS_COMPOSER_TEXT):
            now = time.time()
            if now - start > self.t_send:
                self._shot("debug_last_send_fail.png")
                raise ApiError("WEB_NOT_SENT", "message never left the text box")
            if now - last_poke >= self.poke_every:       # slow page: press send again - only while the text is still waiting
                last_poke = now
                pokes += 1
                if pokes % 2:
                    box = _find(p, "composer")
                    if box:
                        box.click()
                    p.keyboard.press("Enter")
                else:
                    p.evaluate(JS_CLICK_SEND)
            time.sleep(0.4)
        self._wait_tick(probe, base_sig)

    def send_text(self, phone, text):
        self._open_chat(phone)
        p = self._page
        self._set_step("typing the message")
        probe = text.split("\n")[0][:12]
        for attempt in range(3):                         # type, and check it really is in the box
            box = _find(p, "composer")
            box.click()
            p.keyboard.press("Control+A")                # remove an old unsent draft of this chat
            p.keyboard.press("Backspace")
            self._type(text)
            time.sleep(0.4)
            if probe in p.evaluate(JS_COMPOSER_TEXT):
                break
        else:
            raise ApiError("WEB_TIMEOUT", "Could not type the message into the chat box")
        base = self._sig(self._last_msg())               # bottom message before we send (to tell ours apart)
        p.keyboard.press("Enter")
        self._confirm_sent(probe, base)

    def _menu_item_photos(self):
        p = self._page
        candidates = (
            p.get_by_text(re.compile(r"^\s*Photos\s*&\s*videos\s*$", re.I)),
            p.locator('li:has-text("Photos & videos")'),
            p.locator('[aria-label="Photos & videos"]'),
            p.locator('span[data-icon="media-multiple"], span[data-icon="attach-image"], '
                      'span[data-icon="ic-photo-library"], [data-testid="mi-attach-media"]'),
        )
        for loc in candidates:
            try:
                if loc.count():
                    return loc.first
            except Exception:
                continue
        return None

    def _choose_image(self, path):
        """Put the picture into WhatsApp's *photo* preview (never the sticker flow)."""
        p = self._page
        att = _find(p, "attach")
        if not att:
            raise ApiError("WEB_TIMEOUT", "Attach button not found (WhatsApp layout changed?)")
        att.click()
        time.sleep(0.9)
        try:   # for diagnosing layout changes: what file inputs exist and what do they accept?
            accepts = [(p.locator('input[type="file"]').nth(i).get_attribute("accept") or "")
                       for i in range(p.locator('input[type="file"]').count())]
            log.info("attach inputs accept=%s", accepts)
        except Exception:
            pass
        # 1) exactly what a person does: menu item "Photos & videos" -> native file chooser
        item = self._menu_item_photos()
        if item:
            try:
                with p.expect_file_chooser(timeout=8000) as fc:
                    item.click()
                fc.value.set_files(path)
                log.info("image chosen via Photos & videos menu")
                return
            except Exception as e:
                log.warning("file chooser route failed: %s", e)
        # 2) paste the picture into the chat box (opens the same photo preview)
        try:
            p.keyboard.press("Escape")
            time.sleep(0.4)
            import mimetypes, os
            mime = mimetypes.guess_type(path)[0] or "image/jpeg"
            b64 = base64.b64encode(open(path, "rb").read()).decode()
            p.evaluate("""([b64, mime, name]) => {
                const bin = atob(b64), arr = new Uint8Array(bin.length);
                for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
                const dt = new DataTransfer();
                dt.items.add(new File([arr], name, {type: mime}));
                const box = document.querySelector('footer div[contenteditable="true"]');
                box.focus();
                box.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
            }""", [b64, mime, os.path.basename(path)])
            log.info("image chosen via paste")
            return
        except Exception as e:
            log.warning("paste route failed: %s", e)
        raise ApiError("WEB_TIMEOUT", "Could not attach the image (WhatsApp layout changed?)")

    def _image_left_box(self, base_sig, seconds):
        """The picture has been sent when the bottom message changed, or the preview closed."""
        p, t0 = self._page, time.time()
        while time.time() - t0 < seconds:
            if self._sig(self._last_msg()) != base_sig:
                return True
            if time.time() - t0 > 4 and not _find(p, "send"):
                return True
            time.sleep(0.5)
        return False

    def _shot(self, name):
        try:
            self._page.screenshot(path=str(DATA_DIR / name))
        except Exception:
            pass

    def send_image(self, phone, path, caption=""):
        self._open_chat(phone)
        p = self._page
        self._choose_image(path)
        time.sleep(3.0)                           # let the photo preview open
        self._shot("debug_last_image_preview.png")
        focused = p.evaluate(JS_FOCUS_TOP_EDITABLE)
        if caption:
            probe = caption.split("\n")[0][:12]
            ok = False
            for attempt in range(3):
                if attempt:
                    p.evaluate(JS_FOCUS_TOP_EDITABLE)
                    p.keyboard.press("Control+A")
                    p.keyboard.press("Backspace")
                if attempt < 2:
                    self._type(caption)
                else:
                    p.keyboard.insert_text(caption)
                time.sleep(0.5)
                if probe in p.evaluate(JS_ACTIVE_TEXT):
                    ok = True
                    break
            if not ok:
                self._shot("debug_last_image_fail.png")
                raise ApiError("WEB_TIMEOUT", "Could not type the caption (WhatsApp layout changed?)")
        elif not focused:
            time.sleep(2)
            p.evaluate(JS_FOCUS_TOP_EDITABLE)
        base = self._sig(self._last_msg())
        p.keyboard.press("Enter")
        self._set_step("image: pressed send")
        if not self._image_left_box(base, 12):          # Enter did nothing -> click the green send button
            btn = _find(p, "send")
            try:
                if btn:
                    btn.click(timeout=4000)
            except Exception:
                pass
            if not self._image_left_box(base, 3):
                p.evaluate(JS_CLICK_SEND)
            if not self._image_left_box(base, 25):
                self._shot("debug_last_image_fail.png")
                raise ApiError("WEB_NOT_SENT", "image was not added to the chat")
        self._wait_tick(None, base)


session = WebSession()


class QRAdapter:
    """Same interface as WhatsAppAPI so the campaign engine works unchanged."""

    def __init__(self, settings):
        self.footer = (settings.get("qr_footer") or "").strip()
        session.use_search = str(settings.get("qr_use_search", "1")) == "1"
        if session.state != "connected":
            raise ApiError("WEB_DISCONNECTED", "Not connected")

    def _id(self):
        return f"web:{int(time.time() * 1000)}"

    def phone_info(self):
        return {"verified_name": "WhatsApp Web session", "display_phone_number": "", "quality_rating": "n/a"}

    def list_templates(self):
        raise ApiError("LOCAL", "Templates only exist in Official API mode.")

    def upload_media(self, path):
        return path

    def send_text(self, to, body):
        if self.footer:
            body = f"{body}\n\n{self.footer}"
        session.call(lambda: session.send_text(to, body), timeout=600)
        return self._id()

    def send_image(self, to, path, caption=""):
        if caption and self.footer:
            caption = f"{caption}\n\n{self.footer}"
        session.call(lambda: session.send_image(to, path, caption), timeout=600)
        return self._id()

    def send_template(self, *a, **k):
        raise ApiError("LOCAL", "Templates are only available in Official API mode.")
