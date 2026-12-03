"""python -m tests.test_qr_send - 'move on only after a tick' + search-bar logic, with a fake WhatsApp page."""
import os, tempfile, time
os.environ.setdefault("WACAMP_DATA_DIR", tempfile.mkdtemp())
from app.webwa import (WebSession, JS_LAST_MSG, JS_COMPOSER_TEXT, JS_CLICK_SEND, JS_HEADER_TEXT, JS_SEARCH_ROWS, ROW_SEL)
from app.whatsapp_api import ApiError


class Loc:
    def __init__(self, page, n=1, idx=None): self.page, self.n, self.idx = page, n, idx
    def count(self): return self.n
    @property
    def first(self): return self
    def nth(self, i): return Loc(self.page, 1, i)
    def click(self, **k):
        if self.idx is not None: self.page.header = self.page.rows[self.idx]["header"]; self.page.clicked_row = self.idx
    def screenshot(self, **k): return b""


class KB:
    def __init__(self, page): self.p, self.sel_all = page, False
    def type(self, text, delay=0): self.p.composer += text
    def insert_text(self, t): self.p.composer += t
    def press(self, key):
        p = self.p
        if key == "Control+A": self.sel_all = True
        elif key == "Backspace":
            if self.sel_all: p.composer = ""
            self.sel_all = False
        elif key == "Enter":
            p.enters += 1
            if p.enters >= p.enter_works_at: p.send()
        elif key == "Shift+Enter": p.composer += "\n"


class Page:
    def __init__(self):
        self.composer, self.enters, self.enter_works_at, self.send_btn_works = "", 0, 1, True
        self.out, self.sent_text, self.sent_at, self.appear_after = 0, "", 0.0, 0.0
        self.states = ["tick"]                      # status of OUR newest message, one value per poll (last one repeats)
        self.old = ("tick", "Previous message")      # bottom message before we send; None = chat shows no status icons
        self.force_text, self.same_sig = None, False
        self.before = None
        self.rows, self.header, self.gotos, self.clicked_row = [], "", [], None
        self.keyboard = KB(self)
    def _old(self):
        if self.old is None: return {"state": "none", "text": "", "n": 0, "id": ""}
        return {"state": self.old[0], "text": self.old[1], "n": 1, "id": "old"}
    def current(self, pop=False):
        if self.before is None: self.before = self._old()
        """What the bottom message of the chat looks like right now."""
        if self.out and self.visible():
            st = (self.states.pop(0) if pop and len(self.states) > 1 else self.states[0])
            if st == "none": return {"state": "none", "text": "", "n": 0, "id": ""}
            if self.same_sig: return {"state": st, "text": self.sent_text, "n": 1, "id": "old"}
            return {"state": st, "text": self.force_text or self.sent_text, "n": 1 + self.out, "id": f"id{self.out}"}
        return dict(self.before)
    def send(self):
        self.before = self.current()               # the bottom message that is visible until ours shows up
        self.out += 1; self.sent_text = self.composer; self.composer = ""; self.sent_at = time.time()
    def visible(self): return self.out > 0 and time.time() - self.sent_at >= self.appear_after
    def last_msg(self): return self.current(pop=True)
    def evaluate(self, js, arg=None):
        if js == JS_LAST_MSG: return self.last_msg()
        if js == JS_COMPOSER_TEXT: return self.composer
        if js == JS_CLICK_SEND:
            if self.send_btn_works: self.send()
            return True
        if js == JS_HEADER_TEXT: return self.header
        if js == JS_SEARCH_ROWS: return [{"i": i, "text": r["title"]} for i, r in enumerate(self.rows)]
        return None
    def locator(self, sel):
        if sel == ROW_SEL: return Loc(self, len(self.rows))
        if sel in ('footer div[contenteditable="true"]', 'div[contenteditable="true"][data-tab="3"]', '#pane-side'): return Loc(self, 1)
        return Loc(self, 0)
    def goto(self, url, **k): self.gotos.append(url); self.header = "+92 300 1111111"
    def is_closed(self): return False
    def screenshot(self, **k): pass


def make(page, **kw):
    s = WebSession(); s._page, s._ctx, s.state = page, object(), "connected"
    s.t_send, s.t_tick, s.poke_every, s.search_wait = 2.5, 2.0, 0.6, 1.0
    for k, v in kw.items(): setattr(s, k, v)
    s._open_chat = lambda ph: None
    return s

def expect(fn, code):
    try: fn()
    except ApiError as e: assert e.code == code, (e.code, code); return
    raise AssertionError("expected " + code)

MSG = "Hello there friend"
def send(s): t = time.time(); s.send_text("923001111111", MSG); return time.time() - t

if __name__ == "__main__" or True:
    p = Page(); s = make(p); send(s); assert p.out == 1 and p.enters == 1; print("1 normal ok")
    p = Page(); p.enter_works_at = 2; s = make(p); send(s); assert p.out == 1 and p.enters >= 2; print("2 slow page: pressed send again, never moved on early ok")
    p = Page(); p.enter_works_at = 999; p.send_btn_works = False; s = make(p); expect(lambda: send(s), "WEB_NOT_SENT"); print("3 text never leaves the box -> stops (nothing marked sent) ok")
    p = Page(); p.states = ["pending"]; s = make(p); expect(lambda: send(s), "WEB_UNCONFIRMED"); print("4 stuck on the clock -> stops, flagged ok")
    p = Page(); p.states = ["pending"] * 4 + ["tick"]; s = make(p, t_tick=8); send(s); print("5 slow internet: waited for the tick ok")
    p = Page(); p.appear_after = 1.6; s = make(p, t_tick=6); send(s); assert p.enters == 1; print("6 message shows up late, no second press ok")
    p = Page(); p.old = None; p.states = ["none"]; s = make(p, t_tick=6, t_noicon=1.5); send(s); print("10 chat shows no status icons at all -> accepted after a wait ok")
    p = Page(); p.force_text = "Something else"; s = make(p, t_tick=6, t_mismatch=1.0); send(s); print("11 tick but text could not be matched -> accepted after a wait ok")
    p = Page(); p.appear_after = 1.2; p.states = ["pending", "pending", "tick"]; s = make(p, t_tick=8, t_mismatch=9); el = send(s)
    assert el >= 1.2; print("12 an OLD message's tick is not accepted (waited %.1fs for the new one) ok" % el)
    p = Page(); p.old = ("tick", MSG); p.appear_after = 1.2; p.states = ["pending", "tick"]; s = make(p, t_tick=8, t_mismatch=9); el = send(s)
    assert el >= 1.2; print("13 old message with the SAME text and tick is not accepted either ok")
    p = Page(); p.old = ("tick", MSG); p.same_sig = True; s = make(p, t_tick=8, t_fresh=1.0); el = send(s)
    assert el >= 1.0; print("14 chat where nothing visibly changes -> accepted only after %.1fs ok" % el)
    # search bar
    p = Page(); p.rows = [{"title": "Sir Ahmed", "header": "Sir Ahmed"}, {"title": "+92 300 1111111", "header": "+92 300 1111111"}]; s = WebSession(); s._page, s._ctx, s.state = p, object(), "connected"
    s.search_wait = 1.0; assert s._open_via_search("923001111111") and p.clicked_row == 1 and p.gotos == []; print("7 search opened the right row, no reload ok")
    p = Page(); p.rows = [{"title": "Sir Ahmed", "header": "Sir Ahmed"}]; s = WebSession(); s._page, s._ctx, s.state = p, object(), "connected"; s.search_wait = 1.0; s._open_chat("923001111111")
    assert p.gotos and p.clicked_row is None; print("8 no safe match -> fell back to page load ok")
    p = Page(); p.rows = [{"title": "+92 300 1111111", "header": "Someone else"}]; s = WebSession(); s._page, s._ctx, s.state = p, object(), "connected"; s.search_wait = 0.5
    assert s._open_via_search("923001111111") is False; print("9 wrong chat opened -> rejected ok")
    print("QR SEND TESTS PASSED")
