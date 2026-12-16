"""CF Voice for SteamOS: hold a button, speak, let go - the words go into WoW chat.

Runs in the plugin's own Python (see worker.py). Settings in
$DECKY_SETTINGS_DIR/cf_voice.json; the Fast WoW model in
$DECKY_USER_HOME/.cache/cf-voice/moonshine-wow (downloaded once).
"""
import json
import os
import threading
import time

import deck_session

SETTINGS_DIR = os.environ.get("DECKY_SETTINGS_DIR") or os.path.expanduser("~/.config/cf-voice")
HOME = os.environ.get("DECKY_USER_HOME") or os.path.expanduser("~")
MODEL_DIR = os.path.join(HOME, ".cache", "cf-voice", "moonshine-wow")
SHORTEST = 0.3

CHANNELS = [("group", "Group (auto)"), ("target", "Whisper target"), ("say", "Say"), ("party", "Party"),
            ("raid", "Raid"), ("guild", "Guild"), ("instance", "Instance"), ("yell", "Yell"),
            ("reply", "Reply"), ("general", "General"), ("default", "Chat's own channel")]
DEFAULTS = {"enabled": True, "combo": ["L4"], "channel": "group", "send": True, "close": False,
            "wow_words": True, "custom_words": [], "threads": 3, "sounds": True}


class Service:
    def __init__(self, log=print):
        self.log = log
        self.cfg = dict(DEFAULTS)
        self.state, self.message, self.last_heard, self.last_line = "starting", "", "", ""
        self.engine = None
        self.recorder = None
        self.reader = None
        self.combo = None
        self.capture = None  # (deadline, best set) while learning a button combo
        self.pressed_at = 0
        self.busy = threading.Lock()
        self.load()

    # ---- settings
    def path(self):
        return os.path.join(SETTINGS_DIR, "cf_voice.json")

    def load(self):
        try:
            with open(self.path(), encoding="utf-8") as f:
                data = json.load(f)
            for k in DEFAULTS:
                if k in data:
                    self.cfg[k] = data[k]
        except Exception:
            pass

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
        import deck_input
        self.combo = deck_input.Combo(self.cfg["combo"])
        self.reader = deck_input.DeckReader(self.on_held, self.log)
        self.reader.start()
        threading.Thread(target=self.load_engine, daemon=True).start()

    def stop(self):
        if self.reader:
            self.reader.stop()
        if self.recorder:
            try:
                self.recorder.stop()
            except Exception:
                pass

    def set_state(self, state, message=""):
        self.state, self.message = state, message
        if message:
            self.log("%s: %s" % (state, message))

    def load_engine(self):
        try:
            import cf_moonwow
            if not cf_moonwow.model_ready(MODEL_DIR):
                self.set_state("downloading", "Getting the Fast WoW model (about 300 MB, once)...")
                cf_moonwow.download_model(MODEL_DIR, report=lambda m: self.set_state("downloading", m.replace("Speech engine: ", "")))
            self.set_state("loading", "Loading the speech engine...")
            self.engine = cf_moonwow.WholeLine(MODEL_DIR, threads=int(self.cfg.get("threads") or 3))
            self.engine.transcribe(__import__("numpy").zeros(16000, "float32") + 1e-3)  # (warm up)
        except Exception as err:
            self.set_state("error", "Speech engine didn't load: %s" % (err,))
            return
        try:
            import deck_audio
            self.recorder = deck_audio.Recorder(self.log)
        except Exception as err:
            self.set_state("error", "Microphone didn't load: %s" % (err,))
            return
        self.set_state("ready", "")

    # ---- buttons
    def on_held(self, held):
        if self.capture is not None:
            deadline, best = self.capture
            if held and len(held) >= len(best):
                self.capture = (deadline, set(held))
            elif not held and best:
                self.cfg["combo"] = sorted(best)
                self.combo.buttons, self.combo.active = set(best), False
                self.capture = None
                self.save()
                self.set_state("ready" if self.engine else self.state, "Talk button: %s" % " + ".join(sorted(best)))
            return
        if not self.cfg.get("enabled") or self.engine is None or self.recorder is None:
            return
        edge = self.combo.update(held)
        if edge == "down":
            self.pressed_at = time.time()
            if self.recorder.start():
                self.set_state("listening")
            else:
                self.set_state("error", "The microphone didn't start")
        elif edge == "up":
            audio = self.recorder.stop()
            held_for = time.time() - self.pressed_at
            if held_for < SHORTEST or audio.size < 16000 * SHORTEST:
                self.set_state("ready")
                return
            threading.Thread(target=self.hear, args=(audio,), daemon=True).start()

    def start_capture(self):
        """Learn a new talk button: hold the button(s), then let go (20 s)."""
        self.capture = (time.time() + 20, set())
        self.set_state("capture", "Hold the button (or buttons) to talk with, then let go")
        t = threading.Timer(20, self._capture_timeout)
        t.daemon = True  # (never keeps the worker alive on unload)
        t.start()
        return True

    def _capture_timeout(self):
        if self.capture is not None:
            self.capture = None
            self.set_state("ready" if self.engine else self.state, "No button came in")

    # ---- words
    def hear(self, audio):
        with self.busy:
            self.set_state("thinking")
            t = time.time()
            try:
                import cf_voice
                import cf_backbuttons_core as core
                raw = self.engine.transcribe(audio)
                text = cf_voice.finish(raw, None, None, bool(self.cfg.get("wow_words", True)),
                                       tuple(self.cfg.get("custom_words") or ()))
                self.last_heard = text or "(nothing)"
                line = core.route_text(text, self.cfg.get("channel", "group")) if text else None
                took = time.time() - t
                if not line:
                    self.set_state("ready", "Heard nothing to type" if not text else "Cancelled")
                    return
                import deck_inject
                deck_inject.say(line, send=bool(self.cfg.get("send", True)), close=bool(self.cfg.get("close")), log=self.log)
                self.last_line = line
                self.set_state("ready", "Typed in %.2f s" % took)
            except Exception as err:
                self.set_state("error", "Couldn't type it: %s" % (err,))

    # ---- for the panel
    def status(self):
        return {"state": self.state, "message": self.message, "heard": self.last_heard, "line": self.last_line,
                "controller": bool(self.reader and self.reader.path), "config": self.cfg, "channels": CHANNELS}

    def set_config(self, key, value):
        if key not in DEFAULTS:
            return False
        self.cfg[key] = value
        if key == "combo" and self.combo:
            self.combo.buttons, self.combo.active = set(value or ()), False
        self.save()
        return True
