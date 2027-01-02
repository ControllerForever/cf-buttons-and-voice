"""CF Voice for SteamOS: hold a button, speak, let go - the words go into WoW chat.

Runs in the plugin's own Python (see worker.py). It uses the Windows app's own
voice code (cf_voice.Voice: the same engines, languages, WoW words, always
listening) so both work the same way; only the buttons (deck_input) and the
typing (deck_inject) are the Deck's own.

Settings in $DECKY_SETTINGS_DIR/cf_voice.json; models in
$DECKY_USER_HOME/.cache/cf-voice (downloaded once each).
"""
import json
import os
import queue
import threading
import time

import deck_session

SETTINGS_DIR = os.environ.get("DECKY_SETTINGS_DIR") or os.path.expanduser("~/.config/cf-voice")
HOME = os.environ.get("DECKY_USER_HOME") or os.path.expanduser("~")
MODELS = os.path.join(HOME, ".cache", "cf-voice")
os.environ.setdefault("CFV_MODELS_DIR", MODELS)
os.environ.setdefault("CF_TALK_LOG", os.path.join(SETTINGS_DIR, "talk_log.txt"))
os.environ.setdefault("CF_HEARD_LOG", os.path.join(SETTINGS_DIR, "heard.log"))

import cf_backbuttons_core as core  # noqa: E402

GRACES = [0, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5]
# (the same names and defaults as the Windows app's talk_* settings)
DEFAULTS = {"enabled": True, "buttons": [{"combo": ["L4"], "channel": "group"}], "language": "en", "engine": "",
            "open_chat": True, "send": False, "close": True, "close_own": False, "toggle": False, "grace": 2, "always": False, "volume": "normal",
            "overlay": True, "wow_words": True, "custom_words": [], "mic": "",
            # (3.10, #cf-voice feedback: the same as the Windows app's talk_style / talk_digits /
            # talk_swaps / talk_translate / talk_wow_only)
            "style": "normal", "digits": True, "marks": True, "swaps": [], "translate": "", "wow_only": False,
            "letters": False,  # (3.16: typed with real keys, for a streamed PC)
            "commands": True, "own_commands": [],
            "send_commands": False}  # (3.14: voice commands)
RELEASES = "https://api.github.com/repos/ControllerForever/cf-buttons-and-voice/releases/latest"
ZIP_URL = "https://github.com/ControllerForever/cf-buttons-and-voice/releases/latest/download/cf-voice.zip"


def core_config(cfg):
    """(pure) Our settings under the Windows app's names, for the shared helpers."""
    return {"talk_language": cfg.get("language", "en"), "talk_model": cfg.get("engine"),
            "talk_translate": cfg.get("translate") or None, "talk_style": cfg.get("style", "normal"),
            "talk_digits": cfg.get("digits", True), "talk_marks": cfg.get("marks", True), "talk_swaps": cfg.get("swaps") or [],
            "talk_commands": cfg.get("commands", True), "talk_own_commands": cfg.get("own_commands") or []}


def newer(latest, mine):
    """(pure) "3.10" is newer than "3.9" (numbers, not letters)."""
    return core.newer(latest, mine)


def migrate(data):
    """(pure) Settings from the 0.1 test version: one combo + channel -> the buttons list."""
    out = dict(data)
    if "buttons" not in out and out.get("combo"):
        out["buttons"] = [{"combo": list(out["combo"]), "channel": out.get("channel", "group")}]
    out["volume"] = core.clean_volume(out.get("volume"), out.get("sounds"))  # (3.12.4: was sounds on / off)
    if "close_own" not in out:  # (3.21: closing chat after a line is on to start, once for older settings too)
        out["close_own"], out["close"] = out.get("close") is True, True
    return out


class PhoneHost:
    """(3.17) What cf_phone.Link needs from the Deck, the same as the Windows app's PhoneHost. Called from the
    phone's threads."""
    front = True  # (looked up by Service.watch: asking takes a moment here)

    def __init__(self, svc):
        self.svc = svc

    def config(self):
        return core_config(self.svc.cfg)

    def state(self):
        import cf_commands
        return {"wow": "front" if self.front else "running", "engine": "ready" if self.svc.ready() else "loading",
                "language": core.typed_language(self.config()) or "en", "device": "deck",
                "own": cf_commands.parse_custom(self.svc.cfg.get("own_commands") or [])}

    def _typed(self, *jobs):
        """Types them after whatever is waiting, and says why not when it didn't work."""
        svc, done = self.svc, threading.Event()
        before = svc.type_errors
        svc.do(*jobs, ("call", done.set))
        if not done.wait(8):
            return "Your Deck is still busy typing"
        return None if svc.type_errors == before else "Your Deck couldn't type it"

    def line(self, text):
        import deck_inject
        svc = self.svc
        self.front = deck_inject.wow_in_front()
        if not self.front:
            return "WoW isn't in front on your Deck"
        if svc.talking is not None:
            return "The talk button on your Deck is held right now"
        if svc.pending is not None or svc.waiting.waiting():
            svc.throw_away()  # (a line still in chat would go out in front of this one)
        jobs = [("chat", ("open",)), ("chat", ("words",)), ("sleep", 0.1), ("paste", text), ("keys", ("enter",))]
        if svc.cfg.get("close_own") or svc.slash_works():  # (3.18: WoW's "IM" chat stayed open, the Bags key was typed into it)
            jobs += [("sleep", 0.12), ("chat", ("close",))]
        return self._typed(*jobs)

    def window(self, what, name):
        import cf_commands
        line = cf_commands.addon_line(what, cf_commands.deck_accounts(HOME))
        if line:  # (Controller Forever's own window)
            return self.line(line)
        return self.svc.open_window(self.svc.cfg, what, name, opened=False)

    def talk_start(self):
        svc = self.svc
        if not svc.ready():
            return "The speech engine is still loading on your Deck"
        if svc.talking is not None or not svc.voice.start(remote=True):
            return "CF Voice is listening to your Deck's microphone right now"
        svc.set_state("listening", "Your phone")
        return None

    def talk_audio(self, sound):
        self.svc.voice.feed(sound)

    def talk_stop(self, done):
        svc = self.svc

        def heard(text):
            svc.last_heard = text or "(nothing)"
            svc.set_state("ready", "From your phone")
            done(text)

        svc.set_state("thinking", "")
        svc.voice.meant = lambda text: core.meant(core_config(svc.cfg), text)
        svc.voice.stop(heard)

    def talk_cancel(self):
        self.svc.voice.drop()
        self.svc.set_state("ready", "Cancelled")

    def changed(self):
        pass  # (the panel asks by itself)


class Service:
    type_errors = 0
    phone = None

    def __init__(self, log=print, emit=None):
        self.log = log
        self.emit = emit or (lambda event, *args: None)
        self.cfg = json.loads(json.dumps(DEFAULTS))
        self.state, self.message, self.last_heard, self.last_line = "starting", "", "", ""
        self.voice = None
        self.reader = None
        self.combos = []
        self.talking = None      # (index, channel) of the talk button held
        self.capture = None      # (index or None for a new one, best set) while learning a button
        self.pending = None      # a line waiting its "Wait before sending"
        self.cancel_until = 0
        self.waiting = core.WaitingLine()  # a line left in chat: a tap sends it, a hold deletes it
        self.tap_or_hold = core.TapOrHold()
        self.latch = core.Latch()  # (3.20: listening since a press, until the next one)
        self.announce = None     # a language just picked: greet it once it's ready
        self.typer = queue.Queue()
        self.update = None       # {"latest": "3.11"} when GitHub has a newer version
        self.load()

    # ---- settings
    def path(self):
        return os.path.join(SETTINGS_DIR, "cf_voice.json")

    def load(self):
        try:
            with open(self.path(), encoding="utf-8") as f:
                data = migrate(json.load(f))
            for k in DEFAULTS:
                if k in data:
                    self.cfg[k] = data[k]
        except Exception:
            pass
        if self.cfg["language"] not in core.LANGUAGE_NAME:
            self.cfg["language"] = "en"
        if self.cfg["engine"] not in core.engines_for(self.cfg["language"]):
            self.cfg["engine"] = core.best_engine(self.cfg["language"])
        if self.cfg["translate"] not in core.translate_targets(self.cfg["language"]):
            self.cfg["translate"] = ""
        if self.cfg["style"] not in ("normal", "nostop", "casual"):
            self.cfg["style"] = "normal"

    def save(self):
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        tmp = self.path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, indent=1)
        os.replace(tmp, self.path())

    # ---- life
    def start(self):
        user = deck_session.session_user()
        if user:
            os.environ.update(deck_session.audio_env(user[0]))
        import deck_audio  # noqa: F401  (points sounddevice at the bundled PortAudio)
        import cf_voice
        import deck_input
        self.cf_voice, self.deck_input = cf_voice, deck_input
        self.voice = cf_voice.Voice(self.on_voice_status, lambda text, took: None)
        self.voice.set_language(self.cfg["language"], self.cfg["translate"] or None)
        self.voice.set_words(self.cfg["wow_words"], self.cfg["custom_words"])
        self.voice.load(core.engine_to_load(core_config(self.cfg)))
        if self.cfg["always"]:
            self.voice.set_always(True, self.cfg["mic"] or None)
        self.rebuild_combos()
        self.reader = deck_input.PadReader(self.on_held, self.log)
        self.reader.start()
        threading.Thread(target=self.type_loop, daemon=True).start()
        self.start_phone()
        threading.Thread(target=self.watch, daemon=True).start()
        threading.Thread(target=self.update_loop, daemon=True).start()

    # ---- a phone (3.17): cf_phone, the same as on Windows
    def start_phone(self):
        import socket
        import cf_phone
        name = socket.gethostname()
        try:
            self.phone = cf_phone.Link(SETTINGS_DIR, PhoneHost(self), self.log, name="Steam Deck" if name.lower() == "steamdeck" else name)
            self.phone.start()
        except Exception as err:  # (talking on the Deck itself goes on without it)
            self.phone = None
            self.log("phone: %r" % (err,))

    def phone_status(self):
        import cf_phone
        import cf_web
        if self.phone is None:
            return None
        now = self.phone.pairing()
        looking = now["on"] and not now["digits"]
        page = self.phone.web.address() if looking else None  # (an iPhone: the code is the page itself)
        if page:
            return {"phones": self.phone.phones(), "pairing": now, "apple": True,
                    "qr": ["".join("1" if on else "0" for on in row) for row in cf_web.qr(page)]}
        return {"phones": self.phone.phones(), "pairing": now, "apple": False,
                "qr": [format(row, "0%db" % len(cf_phone.APP_QR)) for row in cf_phone.APP_QR] if looking else None}

    def phone_do(self, what, value=None):
        """The panel's phone buttons. Gives back None, or what's wrong."""
        if self.phone is None:
            return "The phone connection didn't start"
        if what == "pair":
            self.phone.pair(bool(value))
        elif what == "web":
            return self.phone.pair_web()
        elif what == "answer":
            self.phone.answer(bool(value))
        elif what == "forget":
            self.phone.forget(str(value))
        elif what == "call":
            return self.phone.call(str(value or ""))
        return None

    # ---- updates (3.10, roldion: "an auto update feature on Decky")
    def check_update(self):
        """Asks GitHub for the newest version; self.update = {"latest", "url"} when it's newer."""
        import urllib.request
        try:
            req = urllib.request.Request(RELEASES, headers={"User-Agent": "cf-voice-deck", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                tag = json.loads(r.read().decode("utf-8")).get("tag_name", "")
            self.update = {"latest": tag.lstrip("vV"), "url": ZIP_URL} if newer(tag, core.VERSION) else None
        except Exception as err:
            self.log("update check failed: %s" % (err,))
        return self.update

    def update_loop(self):
        time.sleep(20)  # (after the Deck has its network)
        while True:
            self.check_update()
            time.sleep(3600)

    def stop(self):
        if self.phone:
            self.phone.stop()
        if self.reader:
            self.reader.stop()
        if self.voice:
            try:
                self.voice.set_always(False)
            except Exception:
                pass

    def rebuild_combos(self):
        self.combos = [self.deck_input.Combo(b.get("combo")) for b in self.cfg["buttons"]]

    def set_state(self, state, message=None):
        self.state = state
        if message is not None:
            self.message = message
            if message:
                self.log("%s: %s" % (state, message))

    def on_voice_status(self, text):
        self.message = text.replace("Speech engine: ", "")
        self.log(text)

    def watch(self):
        """The engine's state -> ours; a language just picked is greeted once it's ready."""
        looked = 0
        while True:
            time.sleep(0.3)
            if self.phone and time.time() - looked > 2 and any(p["on"] for p in self.phone.phones()):
                looked = time.time()
                try:
                    import deck_inject
                    self.phone.host.front = deck_inject.wow_in_front()
                except Exception:
                    pass
            v = self.voice
            if v is None:
                continue
            if self.state in ("starting", "loading", "ready", "error"):
                if v.loading:
                    self.state = "loading"
                elif v.model is not None:
                    if self.state != "ready":
                        self.state = "ready"
                elif self.state == "loading":
                    self.state = "error"
            if self.announce and v.model is not None and not v.loading and (v.model_lang or (None,))[0] == self.announce:
                lang, self.announce = self.announce, None
                hello, sample, _color = core.LANG_INFO.get(lang, ("Hello", "", ""))
                self.cf_voice.beep("ready", self.cfg["volume"])
                self.emit("cfv_lang", core.LANGUAGE_NAME.get(lang, lang), hello, sample)

    def ready(self):
        return self.voice is not None and self.voice.model is not None and not self.voice.loading

    # ---- typing, in order, off the controller's thread
    def type_loop(self):
        import deck_inject
        while True:
            job = self.typer.get()
            try:
                kind, arg = job
                if kind == "keys":
                    deck_inject.keys(*arg)
                elif kind == "paste":
                    (deck_inject.letters if self.cfg.get("letters") else deck_inject.paste)(arg, self.log)
                elif kind == "chat":
                    self.chat(*arg)
                elif kind == "press":  # (3.14: a WoW key, as cf_commands.split_key gives it)
                    import cf_commands
                    if deck_inject.wow_in_front():
                        deck_inject.keys("press:" + "+".join([m.lower() for m in arg[0]] + [cf_commands.NAMED[arg[1]][1]]))
                elif kind == "sleep":
                    time.sleep(arg)
                elif kind == "call":
                    arg()
            except Exception as err:
                self.type_errors += 1
                self.set_state("error", "Couldn't type it: %s" % (err,))

    # (3.15, lunarwhaler: the game menu came up instead of chat) Nobody can see from here whether chat is
    # open, and Enter closes one that still was. WoW's "/" key opens it or only types a /, and a Backspace
    # takes that away: chat is open for sure. No such key: chat opens only once there are words.
    late = slashed = False

    def slash_works(self):
        import cf_commands
        import deck_inject
        return deck_inject.slash_key() and cf_commands.slash_key(cf_commands.saved_keys(cf_commands.deck_accounts(HOME)))

    def chat(self, what, letters=0):
        """(on the typing thread) "open"; "words": something gets typed now; "close": closed for sure and
        never the game menu, with that many letters deleted first; "sent": a line went out, Close chat after sending
        is on. (3.21) On to start, so without a "/" key or outside WoW only for who switched it on."""
        import deck_inject
        if what == "sent":
            if not (self.cfg.get("close_own") or (deck_inject.wow_in_front() and self.slash_works())):
                return
            what = "close"
        if what == "words":
            if self.late:
                self.late = False
                deck_inject.keys("enter")
                time.sleep(0.1)
            elif self.slashed:  # (3.16, rook4958) something may have closed chat while they were talking
                deck_inject.keys("press:slash", "erase:1")
            return
        if what == "close" and self.late:  # (it never opened)
            self.late = False
            return
        front = deck_inject.wow_in_front()
        sure = front and self.slash_works()
        if what == "open":
            self.late, self.slashed = front and not sure, sure
            if self.late:
                return
        if sure:
            deck_inject.keys("press:slash")
            time.sleep(0.1)
        elif what == "open":
            deck_inject.keys("enter")
        erase = letters if front else 0  # (never Backspaces in another window)
        if sure or erase:
            deck_inject.keys("erase:%d" % (erase + bool(sure)))
        if what == "close" and (front or not letters):
            deck_inject.keys("escape")

    def do(self, *jobs):
        for job in jobs:
            self.typer.put(job)

    def show(self, text):
        if self.cfg["overlay"]:
            self.emit("cfv_line", text)

    # ---- buttons
    def on_held(self, held):
        if self.capture is not None:
            index, best = self.capture
            if self.capture_wait:  # (the button that pressed + Add talk button is still down)
                self.capture_wait = bool(held)
            elif held and len(held) >= len(best):
                if not best:
                    self.capture_at = time.monotonic()
                self.capture = (index, set(held))
            elif not held and best and time.monotonic() - self.capture_at < self.HOLD:
                self.capture = (index, set())  # (3.12.3: a tap, like B closing the menu, isn't a talk button)
            elif not held and best:
                self.capture = None
                combo = sorted(best)
                if index is None or index >= len(self.cfg["buttons"]):
                    self.cfg["buttons"].append({"combo": combo, "channel": "group"})
                else:
                    self.cfg["buttons"][index]["combo"] = combo
                self.rebuild_combos()
                self.save()
                self.set_state("ready" if self.ready() else "loading", "Talk button: %s" % " + ".join(combo))
                self.emit("cfv_line", "Talk button: %s" % " + ".join(combo))
            return
        edges = [c.update(held) for c in self.combos]
        if self.b_letters and "B" not in held:  # (3.15: B is up, see throw_away)
            letters, self.b_letters = self.b_letters, 0
            self.do(("sleep", 0.1), ("chat", ("close", letters)))
        if not self.cfg["enabled"]:
            return
        if self.talking is None:
            # (the biggest combo wins: L1 + R1 over L1 alone)
            downs = [i for i, e in enumerate(edges) if e == "down"]
            if downs:
                i = max(downs, key=lambda k: len(self.combos[k].buttons))
                self.press(i)
            elif "A" in held:
                self.waiting.clear()  # (sent by hand)
            elif "B" in held and not held & {"L2", "R2"}:
                self.throw_away(by_b=True)
        elif self.latch.channel is not None:
            # (3.20: press once to start, again to stop. Only once the first press is let go: L1 + R1
            # goes down one by one)
            if not self.latch_let_go:
                self.latch_let_go = edges[self.talking[0]] == "up"
            elif "down" in edges:
                if self.latch.off() is not None:
                    self.release()
            elif "B" in held and not held & {"L2", "R2"} and not any("B" in c.buttons for c in self.combos):
                self.cancel_listening()
        elif edges[self.talking[0]] == "up":
            self.release()

    b_letters = 0
    latch_let_go = False

    def cancel_listening(self, close=False):
        """(3.20) Listening since one press: stopped, and nothing is typed. B closes chat in WoW by itself;
        close=True does it here."""
        if self.latch.off() is None:
            return
        self.talking = None
        self.voice.cancel()
        if close and self.cfg["open_chat"]:
            import deck_inject
            if deck_inject.wow_in_front():
                self.do(("chat", ("close",)))
        self.show("(cancelled)")
        self.set_state("ready", "Cancelled")

    def forgotten(self):
        self.cancel_listening(close=True)

    def throw_away(self, by_b=False):
        """(3.13) The line in chat, waiting or about to be sent: deleted, and chat closes. After B only once
        it's up: WoW leaves chat on B by itself, and an Escape after that opens the game menu (3.15)."""
        timer, self.pending = self.pending, None
        line = self.pending_line if timer is not None else self.waiting.line if self.waiting.waiting() else None
        if timer is not None:
            timer.cancel()
        self.waiting.clear()
        if line is None:
            return
        if by_b:
            self.b_letters = core.erase_count(line)
        else:
            self.do(("chat", ("close", core.erase_count(line))))
        self.show("(cancelled)")

    def press(self, index):
        cfg = self.cfg
        channel = cfg["buttons"][index].get("channel", "group")
        if self.pending is not None:
            # (a tap while a line waits to be sent: the line is thrown away)
            self.throw_away()
            self.cancel_until = time.time() + 1.0
            self.talking = (index, channel, False)
            return
        if cfg.get("wow_only"):
            import deck_inject
            if not deck_inject.wow_in_front():
                self.talking = (index, channel, False)
                self.show("(Not typed: WoW isn't in front. To allow other windows, turn off Only type into WoW)")
                return
        if self.waiting.waiting():
            # (the line left in chat: a tap sends it, a hold deletes it - no microphone)
            self.tap_or_hold.down(self.throw_away)
            self.talking = (index, channel, False)
            return
        started = self.voice.start(cfg["mic"] or None)
        self.talking = (index, channel, started)
        if started:
            if cfg["open_chat"]:
                self.do(("chat", ("open",)))
            self.cf_voice.beep("start", cfg["volume"])
            says = core.CHANNEL_LABEL.get(channel, channel)
            if cfg.get("toggle"):
                self.latch_let_go = False
                self.latch.on(channel, self.forgotten)
                says += ". Press again when you're done"
            self.set_state("listening", says)
        else:
            self.set_state("error", "The microphone didn't start")

    def release(self):
        index, channel, started = self.talking
        self.talking = None
        if self.tap_or_hold.up() and self.waiting.take():
            self.do(("keys", ("enter",)))
            if self.cfg["close"]:
                self.do(("sleep", 0.12), ("chat", ("sent",)))
            self.cf_voice.beep("done", self.cfg["volume"])
            self.show("(sent)")
        if not started or time.time() < self.cancel_until:
            return
        cfg = dict(self.cfg)
        self.set_state("thinking", "")
        t = time.time()

        def type_text(text):
            took = time.time() - t
            self.last_heard = text or "(nothing)"
            import cf_text
            how, digits, swaps, out_lang, marks = core.write_settings(core_config(cfg))
            # (3.14: "invite" -> /invite, "bags" -> WoW's own key for them)
            command = core.spoken_command(core_config(cfg), text) if text else None
            if command and command[0] == "window":
                self.open_window(cfg, command[1], command[2])
                return
            if command:
                line = command[1]
            else:
                line = core.route_text(text, channel, out_lang) if text else None
                line = cf_text.write_line(line, how, digits, swaps, out_lang, marks) if line else None
            if line and cfg.get("wow_only"):
                import deck_inject
                if not deck_inject.wow_in_front():
                    self.show("(Not typed: WoW isn't in front. To allow other windows, turn off Only type into WoW)")
                    self.set_state("ready", "WoW isn't in front: not typed")
                    return
            if not line:
                if cfg["open_chat"]:
                    self.do(("chat", ("close",)))
                self.show("(nothing)" if not text else "(cancelled)")
                self.set_state("ready", "Heard nothing to type" if not text else "Cancelled")
                return
            self.last_line = line
            # (3.15, weakdayz: commands can go right away while lines wait)
            now = bool(command and cfg.get("send_commands"))
            send_it = now or cfg["send"]
            grace = float(cfg["grace"] or 0) if send_it and not now else 0
            if not cfg["open_chat"]:
                self.do(("paste", line))
            else:
                self.do(("chat", ("words",)), ("sleep", 0.1), ("paste", line))
            if grace > 0:
                self.show("%s   (sending in %g s - tap or B to cancel)" % (line, grace))

                def go():
                    self.pending = None
                    self.do(("keys", ("enter",)))
                    if cfg["close"]:
                        self.do(("sleep", 0.12), ("chat", ("sent",)))
                    self.cf_voice.beep("done", cfg["volume"])
                    self.show(line)

                timer = threading.Timer(grace, go)
                timer.daemon = True
                self.pending_line = line
                self.pending = timer
                timer.start()
            else:
                if send_it:
                    self.do(("keys", ("enter",)))
                    if cfg["close"]:
                        self.do(("sleep", 0.12), ("chat", ("sent",)))
                waits = cfg["open_chat"] and not send_it
                if waits:
                    self.waiting.put(line)
                self.cf_voice.beep("done", cfg["volume"])
                self.show(line + "   (tap to send, hold to delete)" if waits else line)
            self.set_state("ready", "Heard in %.2f s" % took)

        self.voice.meant = lambda text: core.meant(core_config(cfg), text)
        self.voice.stop(type_text)

    def open_window(self, cfg, what, name, opened=True):
        """(3.14) "Bags": chat closes and WoW's own key for them is pressed. opened=False: no talk button opened
        chat (a phone's button, 3.17). Gives back None, or why not."""
        import cf_commands
        import deck_inject
        if not deck_inject.wow_in_front():  # (never a loose key in another program)
            self.show("(%s: WoW isn't in front)" % name)
            self.set_state("ready", "WoW isn't in front: nothing pressed")
            return "WoW isn't in front on your Deck"
        accounts = cf_commands.deck_accounts(HOME)
        line = cf_commands.addon_line(what, accounts)
        if line:  # (Controller Forever's own window: its command, sent at once)
            self.do(("chat", ("words",)), ("sleep", 0.1), ("paste", line), ("keys", ("enter",)))
            if cfg["close"]:
                self.do(("sleep", 0.12), ("chat", ("sent",)))
            self.cf_voice.beep("done", cfg["volume"])
            self.show("(%s)" % name)
            self.set_state("ready", name)
            return
        if cfg["open_chat"] and opened:
            self.do(("chat", ("close",)), ("sleep", 0.3))
        key = cf_commands.key_for(what, cf_commands.saved_keys(accounts))
        if key is None:
            self.show("(%s has no key in WoW. Set one in WoW's Options > Keybindings)" % name)
            self.set_state("ready", "%s has no key in WoW" % name)
            return "%s has no key in WoW. Set one in WoW's Options > Keybindings" % name
        self.do(("press", key))
        self.cf_voice.beep("done", cfg["volume"])
        self.show("(%s)" % name)
        self.set_state("ready", name)

    HOLD = 0.35  # seconds

    def start_capture(self, index=None):
        """Learn a talk button (index: replace that one; None: a new one): hold it, then let go (20 s)."""
        self.capture_wait, self.capture_at = bool(self.reader and self.reader.last), 0
        self.capture = (index, set())
        self.set_state("capture", "Hold the button (or buttons) to talk with, then let go")
        self.capture_run = getattr(self, "capture_run", 0) + 1
        t = threading.Timer(20, self._capture_timeout, (self.capture_run,))
        t.daemon = True  # (never keeps the worker alive on unload)
        t.start()
        return True

    def _capture_timeout(self, run=None):
        if self.capture is not None and run in (None, getattr(self, "capture_run", None)):
            self.capture = None
            names = self.reader.names() if self.reader else []
            text = "No button came in. " + (
                "I'm listening to: %s. Hold the button for a second, then let go." % ", ".join(names) if names
                else "I can't find a controller.")
            self.set_state("ready" if self.ready() else "loading", text)
            self.emit("cfv_line", text + " If it keeps happening, tell us on Discord in #steam-deck-support.")

    def set_button(self, index, channel):
        if 0 <= index < len(self.cfg["buttons"]) and channel in core.CHANNEL_LABEL:
            self.cfg["buttons"][index]["channel"] = channel
            self.save()
            return True
        return False

    def remove_button(self, index):
        if 0 <= index < len(self.cfg["buttons"]):
            del self.cfg["buttons"][index]
            self.rebuild_combos()
            self.save()
            return True
        return False

    # ---- tests
    def mic_test(self):
        self.cf_voice.mic_test(self.cfg["mic"] or None, 3, lambda text: self.set_state(self.state, text))
        return True

    def try_it(self):
        """The language's Try it: 3 s from the mic -> what the engine heard."""
        self.set_state(self.state, "Say something in %s (3 s)..." % core.LANGUAGE_NAME.get(self.cfg["language"], ""))

        def done(text, err):
            msg = ("Try it: %s" % err) if err else ('Heard: "%s"' % text if text else "Heard nothing")
            self.set_state(self.state, msg)
            if text:
                self.last_heard = text
                self.emit("cfv_line", text)

        self.cf_voice.try_phrase(self.voice, self.cfg["mic"] or None, 3, None, done)
        return True

    # ---- for the panel
    def status(self):
        lang = self.cfg["language"]
        mics = []
        try:
            mics = [name for _i, name in self.cf_voice.microphones()] if self.voice else []
        except Exception:
            pass
        import cf_text
        return {"phone": self.phone_status(),
                "update": self.update, "styles": [[k, n, sub] for k, n, sub in cf_text.STYLES],
                "targets": [[c, core.LANGUAGE_NAME[c]] for c in core.translate_targets(lang)],
                "engine_used": core.engine_to_load(core_config(self.cfg)),
                "state": self.state, "message": self.message, "heard": self.last_heard, "line": self.last_line,
                "controllers": self.reader.names() if self.reader else [], "config": self.cfg, "version": core.VERSION,
                "channels": [[k, label] for k, label, _p in core.CHANNELS],
                "languages": [[code, name, core.LANG_INFO.get(code, ("", "", ""))[0]] for code, name in core.LANGUAGES],
                "engines": [[e, core.engine_label(lang, e)] for e in core.ranked_engines(lang)],
                "best": core.best_engine(lang), "graces": GRACES, "mics": mics,
                "volumes": core.VOLUMES, "engine_now": self.voice.model_name if self.voice and self.voice.model else ""}

    def set_config(self, key, value):
        if key not in DEFAULTS or key == "buttons":
            return False
        self.cfg[key] = value
        if key == "close":
            self.cfg["close_own"] = bool(value)
        v = self.voice
        if key == "language":
            if value not in core.LANGUAGE_NAME:
                return False
            self.cfg["engine"] = core.best_engine(value)
            if self.cfg["translate"] not in core.translate_targets(value):
                self.cfg["translate"] = ""
            if v:
                v.set_language(value, self.cfg["translate"] or None)
                v.load(core.engine_to_load(core_config(self.cfg)))
                self.announce = value
                self.state = "loading"
        elif key == "engine":
            if value not in core.engines_for(self.cfg["language"]):
                return False
            if v:
                v.load(core.engine_to_load(core_config(self.cfg)))
                self.state = "loading"
        elif key == "translate":
            if value and value not in core.translate_targets(self.cfg["language"]):
                return False
            self.cfg["translate"] = value or ""
            if v:
                v.set_language(self.cfg["language"], value or None)
                v.load(core.engine_to_load(core_config(self.cfg)))
                self.state = "loading"
        elif key == "style" and value not in ("normal", "nostop", "casual"):
            return False
        elif key == "volume":
            self.cfg["volume"] = core.clean_volume(value)
            if v:
                self.cf_voice.beep("start", self.cfg["volume"])  # (so you hear it)
        elif key == "swaps":
            import cf_text
            self.cfg["swaps"] = ["%s = %s" % (a, b) for a, b in cf_text.parse_swaps(value if isinstance(value, list) else str(value or ""))]
        elif key == "own_commands":
            import cf_commands
            self.cfg["own_commands"] = ["%s = %s" % (a, b) for a, b in cf_commands.parse_custom(value if isinstance(value, list) else str(value or ""))]
        elif key in ("wow_words", "custom_words") and v:
            v.set_words(self.cfg["wow_words"], self.cfg["custom_words"])
        elif key in ("always", "mic") and v:
            v.set_always(bool(self.cfg["always"]), self.cfg["mic"] or None)
        self.save()
        return True
