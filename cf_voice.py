"""Voice chat for CF Back Buttons: hold a talk button, speak, let go - the
words are put into WoW's chat box.

Speech is turned into text on this PC (faster-whisper, or NVIDIA's
Parakeet through onnx-asr); nothing is sent anywhere. The model stays
loaded so a line comes back in a fraction of a second. The microphone is
open only while a talk button is held, or all the time with "always
listening" (the last 0.4 s before the press is kept, so the first word
isn't clipped).
"""
import collections
import os
import threading
import time

import cf_backbuttons_core as core

RATE = 16000
TAIL = 0.4      # (3.15.1) at most this long after letting go: people let go before the word is out
TAIL_MIN = 0.15  # (a wireless mic's sound comes in a little late)
SHORT_LINE = 1.8  # seconds of speech: a line that may be one spoken mark
SHORTEST = 0.3  # seconds: a quicker tap is a slip, nothing is typed
PREROLL = 0.4   # seconds kept from before the press when always listening


def models_dir():
    if os.environ.get("CFV_MODELS_DIR"):  # (12-16: the Steam Deck plugin keeps them in ~/.cache/cf-voice)
        return os.environ["CFV_MODELS_DIR"]
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "CFBackButtons", "models")


def clean_mic_name(name):
    """One line; Bluetooth headsets' driver strings cut down to their name."""
    import re
    name = " ".join(str(name).split())
    if "@System32" in name:
        found = re.findall(r"\(([^()]*)\)\)?$", name)
        kind = name.split("(", 1)[0].strip() or "Headset"
        if found:
            name = "%s (%s)" % (kind, found[-1])
    return name


def heard_log_path():
    if os.environ.get("CF_HEARD_LOG"):
        return os.environ["CF_HEARD_LOG"]
    return os.path.join(os.path.dirname(models_dir()), "heard.log")


def heard_line(raw, text, seconds, engine=None, wow_words=None, last=None, dropped=None, took=None, counter=None):
    """(pure) One heard.log line: when, how long, the engine, WoW words on /
    off, the prompt used (its size and start), what came back, what was
    typed, and why nothing was / what was tried again."""
    import datetime
    parts = ["%s  %.1fs" % (datetime.datetime.now().strftime("%m-%d %H:%M:%S"), seconds)]
    if engine:
        parts.append("engine=%s" % engine)
    if wow_words is not None:
        parts.append("wow=%s" % ("on" if wow_words else "off"))
    last = last or {}
    if engine:
        prompt = last.get("prompt")
        if prompt:
            try:
                size = "%d tok" % counter(prompt) if counter else "%d ch" % len(prompt)
            except Exception:
                size = "%d ch" % len(prompt)
            parts.append("prompt=%s %r" % (size, prompt[:40] + ("..." if len(prompt) > 40 else "")))
        else:
            parts.append("prompt=none" if engine in (core.PARAKEET, core.MOONWOW) else "prompt=old hint")
        if last.get("hotwords"):
            parts.append("hot=%r" % last["hotwords"][:60])
        if last.get("speech") is not None:
            parts.append("speech=%.1fs" % last["speech"])
        if last.get("logprob") is not None:
            parts.append("lp=%.2f" % last["logprob"])
    parts.append("raw=%r" % (raw,))
    if last.get("heard_as") is not None:
        parts.append("before=%r (a command fits the sound)" % last["heard_as"])
    parts.append("typed=%r" % (text,))
    if last.get("retry"):
        parts.append("retry=%s without_prompt=%r kept=%s" % (last["retry"], last.get("without_prompt"), last.get("kept")))
    if dropped:
        parts.append("dropped=%s" % dropped)
    if took is not None:
        parts.append("took=%.2fs" % took)
    return "  ".join(parts)


def log_heard(raw, text, seconds, **more):
    """Every press, always: into %APPDATA%/CFBackButtons/heard.log (the newest
    2000 lines kept). A failure to write goes in the talk log."""
    try:
        path = heard_log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        line = heard_line(raw, text, seconds, **more)
        if os.path.exists(path) and os.path.getsize(path) > 600000:
            with open(path, encoding="utf-8", errors="replace") as f:
                keep = f.read().splitlines()[-2000:]
            with open(path, "w", encoding="utf-8") as f:
                f.write(chr(10).join(keep) + chr(10))
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + chr(10))
    except Exception as err:
        core.note("heard.log not written: %r" % (err,))


def microphones():
    """Input devices: [(index, name)], each once (Windows' WASAPI list,
    which has full names, when there is one)."""
    try:
        import sounddevice as sd
        apis = sd.query_hostapis()
        wasapi = [i for i, a in enumerate(apis) if "WASAPI" in a["name"]]
        out, seen = [], set()
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_input_channels", 0) <= 0:
                continue
            if wasapi and d["hostapi"] not in wasapi:
                continue
            name = clean_mic_name(d["name"])
            if name not in seen:
                seen.add(name)
                out.append((i, name))
        return out
    except Exception:
        return []


def normalize(audio, target=0.9):
    """A quiet voice turned up: the recording scaled so its loudest moment
    sits at `target` (nothing done to silence or noise-only takes)."""
    import numpy as np
    if audio.size == 0:
        return audio
    peak = float(np.max(np.abs(audio)))
    if peak < 0.005 or peak >= target:
        return audio
    return (audio * (target / peak)).astype(np.float32)


def to_rate(audio, rate):
    """Recorded at the mic's own rate -> the 16 kHz the engine wants."""
    import numpy as np
    if rate == RATE or audio.size == 0:
        return audio.astype(np.float32)
    n = int(round(audio.size * RATE / float(rate)))
    return np.interp(np.linspace(0, audio.size - 1, n), np.arange(audio.size), audio).astype(np.float32)


NOTES = {"start": [(880, 0.06)], "done": [(660, 0.06)],
         "ready": [(523, 0.07), (659, 0.07), (784, 0.07)]}  # (ready = a language is set up)
LOUDNESS = {"quiet": 0.03, "normal": 0.1, "loud": 0.3}


def tones(kind, volume="normal", rate=48000):
    """(pure) The cue as samples (-1..1), each note faded in and out so it doesn't click."""
    import numpy as np
    parts = []
    for hz, secs in NOTES.get(kind, NOTES["done"]):
        t = np.arange(int(rate * secs)) / rate
        fade = np.minimum(1, np.minimum(t, secs - t) / 0.008)
        parts.append((LOUDNESS.get(volume, LOUDNESS["normal"]) * np.sin(2 * np.pi * hz * t) * fade).astype(np.float32))
    return np.concatenate(parts)


def gone_quiet(chunks, rate):
    """(pure) The last 0.12 s are quiet next to the loudest moment of the line."""
    import numpy as np
    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    n = max(int(rate * 0.02), 1)
    if audio.size < n * 12:
        return False
    frames = audio[audio.size % n:].reshape(-1, n)
    level = np.sqrt((frames ** 2).mean(axis=1))
    return float(level[-6:].max()) < 0.06 * float(level.max())


def spoken_seconds(audio):
    """(pure) From the first loud moment to the last: the button may be held far longer."""
    import numpy as np
    n = int(RATE * 0.02)
    if audio.size < n:
        return 0.0
    level = np.sqrt((audio[: audio.size // n * n].reshape(-1, n) ** 2).mean(axis=1))
    loud = np.nonzero(level > 0.06 * float(level.max()))[0]
    return (loud[-1] - loud[0] + 1) * 0.02 if loud.size else 0.0


def beep(kind, volume="normal"):
    """A short cue: "start" (listening) or "done" (the words are in). On
    its own thread; nothing if the PC can't. (3.12.4: our own soft notes -
    Windows' Beep has no volume)"""
    if volume == "off":
        return

    def work():
        try:
            rate = 48000
            sound = tones(kind, volume, rate)
            try:
                import winsound
            except ImportError:  # (Steam Deck)
                import sounddevice as sd
                sd.play(sound, rate, blocking=True)
                return
            import io
            import wave
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes((sound * 32767).astype("<i2").tobytes())
            winsound.PlaySound(buf.getvalue(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()


def finish_why(raw, prompt=None, hotwords=None, wow_words=True, custom=(), lang="en"):
    """(pure) What an engine heard -> (the line to type, why nothing / None).
    Whisper's prompt echoed back word for word is dropped, then clean_text,
    then (WoW words on) the game's words put right - for every engine. A line
    that came out in the wrong script (12-17: Russian heard as English) is dropped."""
    import cf_text
    import wow_vocab
    if prompt and wow_vocab.is_prompt_echo(raw, prompt, hotwords):
        return "", "the prompt heard back (not speech)"
    text = core.clean_text(raw, lang)
    if not text:
        return "", ("nothing recognised" if not str(raw or "").strip() else "only noise tags / symbols")
    if cf_text.wrong_script(text, lang):
        return "", "came out in another language, not %s" % core.LANGUAGE_NAME.get(lang, lang)
    if wow_words and lang == "en":  # (the WoW word fixes are English)
        text = core.clean_text(wow_vocab.correct(text, custom))
    elif wow_words:
        text = core.clean_text(wow_vocab.correct_other(text, lang, custom), lang)
    return text, None


def finish(raw, prompt=None, hotwords=None, wow_words=True, custom=(), lang="en"):
    return finish_why(raw, prompt, hotwords, wow_words, custom, lang)[0]


def _words(text):
    import re
    return re.findall(r"[A-Za-z0-9']+", str(text or ""))


def suspicious(text, speech, prompt, hotwords=None):
    """(pure) Why a line heard with the WoW words prompt may have lost words
    to it, or None. (10-24, owner on Whisper small: 6.4 s of talking came
    back as "Stormwind, Arthas,"; 6.0 s as "Stormwind, Stormwind, Arthas, Quest.")"""
    words = [w.lower() for w in _words(text)]
    if speech and speech >= 2.5 and len(words) < 0.7 * speech:
        return "%d words for %.1f s of speech" % (len(words), speech)
    for a, b in zip(words, words[1:]):
        if a == b and len(a) > 3:
            return "%r twice in a row" % a
    if len(words) >= 2:
        pool = set(w.lower() for w in _words(str(prompt or "") + " " + str(hotwords or "")))
        small = {"a", "the", "and", "or", "to", "of", "in", "on", "for", "i", "is", "it", "me", "my"}
        big = [w for w in words if w not in small]
        if big and sum(w in pool for w in big) >= 0.8 * len(big) and len(big) >= 2:
            return "nearly all prompt words"
    return None


def better(with_prompt, with_prob, plain, plain_prob):
    """(pure) (the line to keep, why it isn't the prompt's / None): the one
    the model is surer of. (10-24, measured on 80 spoken clips with tiny.en:
    every time the prompt made a line worse - "Is that a Tauren or a night
    elf?" heard as "Is that a tour in Oranite Elf?" - the model was less sure
    of it than of the line without the prompt; every time the prompt helped,
    it was surer.) Without the numbers: the fuller line, if clearly fuller."""
    if with_prob is not None and plain_prob is not None:
        if plain_prob > with_prob:
            return plain, "surer without the prompt (%.2f vs %.2f)" % (plain_prob, with_prob)
        return with_prompt, None
    a, b = len(_words(with_prompt)), len(_words(plain))
    if b >= max(a + 2, 1.5 * a):
        return plain, "%d words without the prompt, %d with" % (b, a)
    return with_prompt, None


class Engine:
    """One loaded speech model. recognize(audio16k) -> raw text."""

    def __init__(self, name, report=None, lang="en", target=None):
        self.name = name
        # (English-only engines always hear English)
        self.lang = "en" if (name.endswith(".en") or name == core.MOONWOW) else (lang or "en")
        # (3.10: live translation - the language the words are typed in; Whisper
        # translates into English, Canary between English and the European languages)
        self.target = target if core.can_translate(self.lang, target, name) else None
        self.out_lang = self.target or self.lang
        self.report = report  # (status lines while a model downloads)
        self.kind = {core.PARAKEET: "parakeet", core.MOONWOW: "moonshine", "canary": "onnx_asr",
                     "gigaam": "onnx_asr", "moonshine-ja": "moonshine_lang", "moonshine-zh": "moonshine_lang"}.get(name, "whisper")
        self.hotwords_ok = False
        self._prompts = {}
        if self.kind == "moonshine":
            import cf_moonwow
            from cf_moonwow import WholeLine
            folder = os.path.join(models_dir(), core.MOONWOW)
            if not cf_moonwow.model_ready(folder):
                cf_moonwow.download_model(folder, report=getattr(self, "report", None))
            # (4 threads: more fight the game for the CPU and are 4x slower, measured 12-15)
            self.model = WholeLine(folder, threads=4)
        elif self.kind == "moonshine_lang":
            # (12-16: Moonshine's own Japanese / Chinese models - Moonshine Community License,
            # free under $1M revenue; streamed like the app's engine reads them)
            from pathlib import Path
            from moonshine_voice import get_model_for_language
            from moonshine_voice.transcriber import Transcriber
            path, arch = get_model_for_language(name.split("-")[1], cache_root=Path(models_dir()) / "moonshine")
            self.model = Transcriber(path, arch)
        elif self.kind == "onnx_asr":
            # (12-16: NVIDIA Canary for European languages, GigaAM for Russian - via onnx-asr like Parakeet)
            os.environ.setdefault("HF_HOME", os.path.join(models_dir(), "hf"))
            os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
            import onnx_asr
            self.model = (onnx_asr.load_model("nemo-canary-1b-v2", quantization="int8") if name == "canary"
                          else onnx_asr.load_model("gigaam-v3-e2e-rnnt"))
        elif self.kind == "parakeet":
            os.environ.setdefault("HF_HOME", os.path.join(models_dir(), "hf"))
            os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
            import onnx_asr
            self.model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", quantization="int8")
        else:
            from faster_whisper import WhisperModel
            self.model = WhisperModel(name, device="cpu", compute_type="int8", download_root=models_dir())
            # (hotwords came in faster-whisper 1.0; an older one gets the words in the prompt instead)
            try:
                import inspect
                self.hotwords_ok = "hotwords" in inspect.signature(self.model.transcribe).parameters
            except Exception:
                self.hotwords_ok = False

    def count_tokens(self, text):
        """Whisper's own token count (a careful guess if the tokenizer can't say)."""
        try:
            return len(self.model.hf_tokenizer.encode(" " + text.strip(), add_special_tokens=False).ids)
        except Exception:
            import wow_vocab
            return wow_vocab.estimate_tokens(text)

    def prompt(self, wow_words=True, custom=()):
        """(initial_prompt, hotwords) for these settings, made once. Parakeet takes none: (None, None)."""
        if self.kind != "whisper" or getattr(self, "target", None):
            return None, None
        if getattr(self, "lang", "en") != "en":
            # (3.10: the WoW words for other languages - a short prompt of the English
            # game words players say inside their own language)
            import wow_vocab
            return wow_vocab.other_prompt(self.lang, custom if wow_words else ()) if wow_words else None, None
        key = (bool(wow_words), tuple(custom or ()))
        if key not in self._prompts:
            import wow_vocab
            try:
                self._prompts[key] = wow_vocab.build_prompt(custom, wow_words, self.hotwords_ok, self.count_tokens)
            except Exception:
                self._prompts[key] = (core.WOW_WORDS, None)
        return self._prompts[key]

    def _takes(self):
        """The options this model's transcribe() takes (None: any)."""
        if not hasattr(self, "_params"):
            try:
                import inspect
                sig = inspect.signature(self.model.transcribe).parameters
                self._params = None if any(p.kind == p.VAR_KEYWORD for p in sig.values()) else set(sig)
            except Exception:
                self._params = None
        return self._params

    def _decode(self, audio, prompt, hotwords):
        """One Whisper pass: (text, mean log-probability or None, seconds of speech or None)."""
        options = dict(language=getattr(self, "lang", "en"), beam_size=1,
                       task="translate" if getattr(self, "target", None) == "en" else "transcribe", without_timestamps=True, condition_on_previous_text=False,
                       initial_prompt=prompt, no_speech_threshold=0.5, log_prob_threshold=-1.2,
                       # (a pass the model isn't sure of is tried again warmer; the last try, at
                       # 0.6, drops the prompt - so a prompt that confuses it can't win)
                       temperature=(0.0, 0.2, 0.4, 0.6), compression_ratio_threshold=2.4)
        if getattr(self, "vad_ok", True):
            # (10-24: the silence before and after the words - always listening, a key held
            # after speaking - is cut out first: on silence Whisper makes words up)
            options["vad_filter"] = True
            options["vad_parameters"] = {"min_silence_duration_ms": 700, "speech_pad_ms": 400}
        if hotwords and self.hotwords_ok:
            options["hotwords"] = hotwords
        takes = self._takes()
        if takes is not None:
            options = {k: v for k, v in options.items() if k in takes}
        try:
            segments, info = self.model.transcribe(audio, **options)
            segments = list(segments)
        except TypeError:
            if "hotwords" not in options:
                raise
            # (this faster-whisper doesn't take hotwords after all: the words go first in the prompt)
            self.hotwords_ok = False
            options.pop("hotwords")
            options["initial_prompt"] = hotwords + ". " + (prompt or "")
            segments, info = self.model.transcribe(audio, **options)
            segments = list(segments)
        except Exception as err:
            if "vad_filter" not in options:
                raise
            core.note("speech: cutting the silence failed (%s) - turned off" % (err,))
            self.vad_ok = False
            return self._decode(audio, prompt, hotwords)
        text = "".join(s.text for s in segments)
        probs = [s.avg_logprob for s in segments if isinstance(getattr(s, "avg_logprob", None), (int, float))]
        speech = getattr(info, "duration_after_vad", None) or getattr(info, "duration", None)
        return text, (sum(probs) / len(probs) if probs else None), speech

    def recognize(self, audio, prompt=None, hotwords=None):
        """Raw text. With a WoW words prompt, a line that looks like the prompt
        got in the way (too few words for the speech, a word over and over,
        nearly all prompt words) is heard again without it, and the better of
        the two is kept. self.last says what happened (for heard.log)."""
        self.last = {"engine": self.name, "prompt": prompt, "hotwords": hotwords}
        if self.kind == "parakeet":
            return self.model.recognize(audio, sample_rate=RATE) or ""
        if self.kind == "moonshine_lang":
            st = self.model.create_stream()
            st.start()
            for i in range(0, len(audio), 1600):
                st.add_audio(audio[i:i + 1600].tolist(), RATE)
            r = st.stop()
            text = " ".join(l.text for l in r.lines)
            st.close()
            return text
        if self.kind == "onnx_asr":
            if self.name == "canary":
                lang = getattr(self, "lang", "en")
                return self.model.recognize(audio, sample_rate=RATE, language=lang,
                                            target_language=getattr(self, "out_lang", lang), pnc=True) or ""
            return self.model.recognize(audio, sample_rate=RATE) or ""
        if self.kind == "moonshine":
            return self.model.transcribe(audio, sample_rate=RATE) or ""
        english = getattr(self, "lang", "en") == "en" and not getattr(self, "target", None)
        text, prob, speech = self._decode(audio, prompt or (core.WOW_WORDS if english else None), hotwords)
        self.last.update(logprob=prob, speech=speech)
        if not prompt or prompt == core.WOW_WORDS or not english:
            return text
        why = suspicious(text, speech, prompt, hotwords)
        if not why and not self.cross_always():
            return text
        plain, plain_prob, _ = self._decode(audio, core.WOW_WORDS, None)
        pick, reason = better(text, prob, plain, plain_prob)
        self.last.update(retry=why or "always checked", without_prompt=plain, without_prompt_logprob=plain_prob,
                         kept=("without prompt: %s" % reason) if reason else "with prompt")
        return pick

    def cross_always(self):
        """Every line is heard twice, with and without the prompt (the quick
        engines: it costs a few tenths of a second); Whisper small only when
        a line looks wrong."""
        return getattr(self, "cross", self.name in ("tiny.en", "base.en"))


def mic_test(mic_name, seconds, report):
    """Records for `seconds` from the chosen mic and reports what arrived:
    the device opened, its rate, how much audio came, how loud. No engine,
    no keys. report(text) is called from a worker thread."""
    def work():
        import numpy as np
        import sounddevice as sd
        try:
            device = None
            for index, name in microphones():
                if name == mic_name:
                    device = index
            info = sd.query_devices(device if device is not None else sd.default.device[0])
            rate = int(info.get("default_samplerate") or RATE)
            chunks = []
            stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32", device=device,
                                    callback=lambda data, frames, when, flags: chunks.append(data[:, 0].copy()))
            stream.start()
            report("Mic test: recording %d s from %s at %d Hz - speak now..." % (seconds, info.get("name"), rate))
            time.sleep(seconds)
            stream.stop()
            stream.close()
            audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
            got = audio.size / float(rate) if rate else 0
            peak = float(np.max(np.abs(audio))) if audio.size else 0.0
            if audio.size == 0:
                verdict = "NOTHING arrived - this mic sends no audio to the app"
            elif peak < 0.005:
                verdict = "audio arrived but it is silent (level %.3f) - the mic is muted or its Windows level is 0" % peak
            elif peak < 0.05:
                verdict = "very quiet (level %.3f) - turn the mic up in Windows; the app boosts it but this is low" % peak
            else:
                verdict = "fine (level %.2f)" % peak
            report("Mic test: %.1f s of audio, %s" % (got, verdict))
            log_heard("MIC TEST %s rate=%d got=%.1fs peak=%.4f" % (info.get("name"), rate, got, peak), "", got)
        except Exception as err:
            report("Mic test failed: %s" % err)
    threading.Thread(target=work, daemon=True).start()


def record(mic_name, seconds, level=None):
    """Records `seconds` from the chosen mic; level(0..1) is called as it goes
    (for a meter). -> mono float32 at 16 kHz. Raises if the mic won't open."""
    import numpy as np
    import sounddevice as sd
    device = None
    for index, name in microphones():
        if name == mic_name:
            device = index
    info = sd.query_devices(device if device is not None else sd.default.device[0])
    rate = int(info.get("default_samplerate") or RATE)
    chunks = []

    def cb(data, frames, when, flags):
        chunks.append(data[:, 0].copy())
        if level:
            try:
                level(min(1.0, float(np.sqrt(np.mean(data[:, 0] ** 2))) * 6))
            except Exception:
                pass

    stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32", device=device, callback=cb)
    stream.start()
    time.sleep(seconds)
    stream.stop()
    stream.close()
    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    return normalize(to_rate(audio, rate))


def try_phrase(voice, mic_name, seconds, level, done):
    """The language picker's Try it: records, then the loaded engine says what
    it heard. done(text, error) on a worker thread."""
    def work():
        try:
            audio = record(mic_name, seconds, level)
            engine = voice.model
            if engine is None:
                done("", "the speech engine is still loading")
                return
            raw = engine.recognize(audio, None, None)
            text, _why = finish_why(raw, None, None, voice.wow_words, voice.custom_words, getattr(engine, "out_lang", getattr(engine, "lang", "en")))
            done(text, None)
        except Exception as err:
            done("", str(err))
    threading.Thread(target=work, daemon=True).start()


class Voice:
    """status(text) and heard(text, seconds) are called from worker threads."""

    def __init__(self, status, heard):
        # (10-20: the engine's lines go in the talk log too - a new PC has to
        # download it first, and talking before it's ready types nothing)
        def status_and_log(text):
            core.note(text)
            self.last_status = text
            status(text)
        self.last_status = ""
        self.status, self.heard = status_and_log, heard
        self.model = None
        self.model_name = None
        self.loading = False
        self.loading_name = None
        self.loading_since = 0
        self.stream = None       # the open microphone stream
        self.held = False        # a talk button held: chunks are kept
        self.ending = None       # (3.15.1) let go, but the word may not be out yet
        self.meant = None        # (3.15.1) text -> the commands it may have been (core.meant), or None
        self.always = False      # the stream stays open between presses
        self.remote = False      # (3.17) this recording comes from a phone: feed(), not the microphone
        self.chunks = []
        self.preroll = collections.deque()
        self.preroll_frames = 0
        self.rate = RATE
        self.mic_name = None
        self.started = 0
        self.lock = threading.Lock()
        self.wow_words = True    # the game's words: Whisper's prompt + the fix pass
        self.custom_words = ()   # the player's own (character, guild, friends)
        self.lang = "en"         # the language spoken (12-16)
        self.model_lang = None
        self.target = None       # 3.10: typed in another language (live translation)

    def set_words(self, on, custom=()):
        """WoW words on / off and the player's own words (from the settings)."""
        import wow_vocab
        self.wow_words = bool(on)
        self.custom_words = tuple(wow_vocab.clean_custom(list(custom or ())))

    def set_language(self, lang, target=None):
        self.lang = lang if lang in core.LANGUAGE_NAME else "en"
        self.target = target if target in core.LANGUAGE_NAME and target != self.lang else None

    def load(self, name, fallback=True):
        """Loads the engine on a worker thread. A load that fails falls back
        to Fastest; a load stuck for over 4 minutes (10-18: the first
        Parakeet download hung and nothing ever retried) is retried once,
        then Fastest."""
        if self.model is not None and self.model_name == name and self.model_lang == (self.lang, self.target) and not self.loading:
            return
        if self.loading and self.loading_name == name and time.time() - self.loading_since < 240:
            return
        self.loading, self.loading_name, self.loading_since = True, name, time.time()
        attempt = self.loading_since

        def work():
            ok = False
            try:
                self.status("Speech engine: loading %s (the first time it downloads, 75 MB - 600 MB; keep the app open)..." % core.MODELS.get(name, name))
                import numpy as np
                lang, target = self.lang, self.target
                engine = Engine(name, self.status, lang, target)
                engine.recognize(np.zeros(RATE, dtype=np.float32))  # warm-up
                if self.loading_since != attempt:
                    return  # (a newer load took over)
                self.model, self.model_name, self.model_lang = engine, name, (lang, target)
                self.status("Speech engine: ready (%s)" % core.MODELS.get(name, name))
                ok = True
            except Exception as err:
                self.status("Speech engine %s didn't load: %s" % (core.MODELS.get(name, name), err))
            finally:
                if self.loading_since == attempt:
                    self.loading = False
            safe = "tiny.en" if self.lang == "en" else "small"
            if not ok and fallback and name != safe:
                self.status("Speech engine: %s didn't load - using %s instead." % (core.MODELS.get(name, name), core.MODELS[safe]))
                self.load(safe, fallback=False)

        threading.Thread(target=work, daemon=True).start()

    def ensure_loaded(self, name):
        """Called now and then: a load stuck past 4 minutes is retried, then Fastest."""
        if self.loading and time.time() - self.loading_since >= 240:
            retry = self.loading_name if self.loading_name != name or not getattr(self, "retried", False) else "tiny.en"
            self.retried = True
            self.loading = False
            self.load(retry, fallback=True)
        elif not self.loading and (self.model is None or self.model_name != name or self.model_lang != (self.lang, self.target)):
            self.load(name)

    # ---- the microphone ----
    def _open(self, mic_name):
        import sounddevice as sd
        self.mic_name = mic_name
        device = None
        if mic_name:
            for index, name in microphones():
                if name == mic_name:
                    device = index

        def callback(data, frames, when, flags):
            block = data[:, 0].copy()
            if self.held and not self.remote:
                self.chunks.append(block)
            elif self.always:
                self.preroll.append(block)
                self.preroll_frames += block.size
                while self.preroll_frames > PREROLL * self.rate and len(self.preroll) > 1:
                    self.preroll_frames -= self.preroll.popleft().size

        info = sd.query_devices(device if device is not None else sd.default.device[0])
        self.rate = int(info.get("default_samplerate") or RATE)
        try:
            stream = sd.InputStream(samplerate=self.rate, channels=1, dtype="float32", device=device, callback=callback)
        except Exception:
            # (12-16: some mics open in stereo only - the first channel is kept)
            stream = sd.InputStream(samplerate=self.rate, channels=2, dtype="float32", device=device, callback=callback)
        stream.start()
        return stream

    def _close(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def set_always(self, on, mic_name=None):
        """Always listening on / off (a wired or USB mic; a Bluetooth headset
        would stay in its call mode)."""
        with self.lock:
            self.always = bool(on)
            if self.always and self.stream is None and not self.held:
                try:
                    self.stream = self._open(mic_name)
                except Exception as err:
                    self.always = False
                    self.status("Microphone didn't open: %s" % err)
            elif not self.always and self.stream is not None and not self.held:
                self._close()
            self.preroll.clear()
            self.preroll_frames = 0

    def start(self, mic_name=None, remote=False):
        ending = self.ending
        if ending:  # (pressed again right away: the line before goes first)
            self._finish(ending)
        with self.lock:
            if self.held:
                return False
            self.remote = remote
            if remote:
                self.chunks, self.held, self.started = [], True, time.time()
                return True
            if self.stream is None:
                try:
                    self.stream = self._open(mic_name)
                except Exception as err:
                    self.stream = None
                    self.status("Microphone didn't open: %s" % err)
                    return False
            # (always listening: the moment before the press is kept)
            self.chunks = list(self.preroll)
            self.preroll.clear()
            self.preroll_frames = 0
            self.held = True
            self.started = time.time()
            return True

    def feed(self, sound):
        """(3.17) Sound from the phone: 16 kHz, mono, 16 bit."""
        import numpy as np
        if self.held and self.remote and sum(c.size for c in self.chunks) < RATE * 120:
            self.chunks.append(np.frombuffer(sound, dtype="<i2").astype(np.float32) / 32768.0)

    def drop(self):
        """(3.17) Forget what the phone is sending: it left in the middle of a word."""
        with self.lock:
            if self.held and self.remote:
                self.held, self.ending, self.chunks = False, None, []

    def cancel(self):
        """(3.20) Stop listening on this device's own microphone and forget what was said."""
        with self.lock:
            if self.held and not self.remote and not self.ending:
                self.held, self.chunks = False, []
                if not self.always:
                    self._close()

    def stop(self, type_text):
        """Stops keeping audio (closes the mic unless always listening); turns
        what was said into text on a worker thread and hands it to
        type_text(text) (None when nothing was heard). The microphone stays on
        until the word is out (3.15.1): cut off, "Skull" came back as "Smash"."""
        with self.lock:
            if not self.held or self.ending:
                return
            held = time.time() - self.started
            ending = self.ending = (type_text, held)
        if self.remote or held < SHORTEST or self.model is None or not self.chunks:
            self._finish(ending)
            return

        def wait():
            end = time.time() + TAIL
            time.sleep(TAIL_MIN)
            try:
                while self.ending is ending and time.time() < end and not gone_quiet(list(self.chunks), self.rate):
                    time.sleep(0.03)
            except Exception as err:
                core.note("listening for the end: %r" % (err,))
            self._finish(ending)  # (always: or the words never come)

        threading.Thread(target=wait, daemon=True).start()

    def command_meant(self, engine, audio, raw):
        """(3.15.1) A short line that is no command, but sounds like one: that command's words."""
        if self.meant is None or getattr(engine, "kind", "") != "moonshine" or spoken_seconds(audio) > SHORT_LINE:
            return None
        try:
            asked = self.meant(raw)
            name = asked and engine.model.fit(*asked)
            return name[:1].upper() + name[1:] + "." if name else None
        except Exception as err:
            core.note("command check: %r" % (err,))
            return None

    def _finish(self, ending):
        """The recording ends here and becomes text."""
        import numpy as np
        type_text, held = ending
        with self.lock:
            if self.ending is not ending:
                return  # (done already)
            self.ending = None
            self.held = False
            if not self.always:
                self._close()
            try:
                audio = np.concatenate(self.chunks) if self.chunks else np.zeros(0, dtype=np.float32)
                audio = to_rate(audio, RATE if self.remote else self.rate)
            except Exception as err:
                core.note("the recording couldn't be read: %r" % (err,))
                audio = np.zeros(0, dtype=np.float32)
            self.chunks = []
        if held < SHORTEST or audio.size < RATE * SHORTEST:
            why = "held %.2f s, %.2f s of audio (rate %d, always=%s): too short or no audio" % (held, audio.size / float(RATE), self.rate, self.always)
            log_heard("EARLY " + why, "", audio.size / float(RATE))
            self.heard("", 0)
            self.status("Nothing to hear: " + why)
            type_text(None)
            return
        if self.model is None:
            log_heard("EARLY engine not loaded (loading=%s %s)" % (self.loading, self.loading_name), "", audio.size / float(RATE))
            self.status("Speech engine still loading - try again in a moment.")
            type_text(None)
            return
        engine = self.model
        wow_words, custom = self.wow_words, self.custom_words

        def work():
            t = time.time()
            raw, text, why, last = "", "", None, {}
            try:
                prompt, hotwords = engine.prompt(wow_words, custom)
                raw = engine.recognize(audio, prompt, hotwords)
                last = dict(getattr(engine, "last", {}) or {})
                command = self.command_meant(engine, audio, raw)
                if command:
                    last["heard_as"], raw = raw, command
                text, why = finish_why(raw, prompt, hotwords, wow_words, custom, getattr(engine, "out_lang", getattr(engine, "lang", "en")))
            except Exception as err:
                self.status("Couldn't turn that into text: %s" % err)
                why = "error: %r" % (err,)
            took = time.time() - t
            log_heard(raw, text, audio.size / float(RATE), engine=engine.name, wow_words=wow_words,
                      last=last, dropped=why, took=took, counter=getattr(engine, "count_tokens", None))
            type_text(text or None)
            self.heard(text, took)

        threading.Thread(target=work, daemon=True).start()
